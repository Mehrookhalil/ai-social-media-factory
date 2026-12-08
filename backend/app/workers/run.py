"""Background worker: scheduler + production queue + publisher, in one process.

Run:  python -m app.workers.run
Automation only runs while this process (and the computer) is running.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import signal
import socket
import threading
import time
import traceback
import uuid

from sqlalchemy import or_, select, text

from ..core.config import get_settings
from ..db.models import Organization, SocialAccount, SystemHeartbeat, Task
from ..db.session import system_session
from ..pipeline.produce import produce
from ..services import channel_insights, content_batch, integrations, queue
from ..services.analytics import collect_for_org
from ..services.common import notify, org_settings
from ..services.publishing import claim_due_jobs, publish_job
from ..services.scheduling import plan_production

log = logging.getLogger("factory.worker")
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"
stop = threading.Event()
current: dict[str, str] = {}      # thread name -> task kind it is running (shown in the heartbeat)


def heartbeat(name: str, **info) -> None:
    with system_session() as s:
        hb = s.get(SystemHeartbeat, name)
        if not hb:
            hb = SystemHeartbeat(name=name)
            s.add(hb)
        hb.last_seen, hb.info = dt.datetime.now(dt.UTC), {"worker": WORKER_ID, **info}


def scheduler_tick(now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(dt.UTC)
    planned = 0
    with system_session() as s:
        s.execute(text("delete from oauth_states where created_at < now() - interval '1 hour'"))
        for org in s.scalars(select(Organization)):
            queue.sync_priority(s, org)      # plan upgrades/downgrades reach the queue order
            if org.automation_paused or get_settings().global_kill_switch:
                continue
            planned += len(plan_production(s, org, now))
            hours = int(org_settings(org).get("analytics_refresh_hours", 6))
            bucket = int(now.timestamp() // (hours * 3600))
            key = f"analytics:{org.id}:{bucket}"
            if not s.scalar(select(Task.id).where(Task.idempotency_key == key)):
                s.add(Task(org_id=org.id, kind="collect_analytics", idempotency_key=key, max_attempts=1))
        # Once a day per workspace with connected accounts: refresh tokens, catch revoked access early.
        day = now.date().isoformat()
        has_accounts = select(SocialAccount.org_id).where(SocialAccount.status == "connected").distinct()
        for org_id in s.scalars(has_accounts):
            key = f"check_accounts:{org_id}:{day}"
            if not s.scalar(select(Task.id).where(Task.idempotency_key == key)):
                s.add(Task(org_id=org_id, kind="check_accounts", idempotency_key=key, max_attempts=1))
    return {"planned": planned}


def claim_task(lane: str = "heavy") -> Task | None:
    with system_session() as s:
        queue.recover_stale(s)
        t = queue.claim(s, lane, WORKER_ID)
        if not t:
            return None
        s.expunge(t)       # the claim is committed when this block ends
        return t


def run_task(t: Task) -> None:
    p = t.payload or {}
    if t.kind == "produce_video":
        produce(t.org_id, uuid.UUID(p["channel_id"]),
                dt.date.fromisoformat(p["production_date"]) if p.get("production_date") else None,
                p.get("slot_index"), script_id=uuid.UUID(p["script_id"]) if p.get("script_id") else None,
                video_id=uuid.UUID(p["video_id"]) if p.get("video_id") else None)
    elif t.kind == "channel_analysis":
        iid = uuid.UUID(p["insight_id"])
        try:
            with system_session() as s:
                channel_insights.run_analysis(s, iid)
        except Exception as exc:
            channel_insights.mark_failed(iid, f"Unexpected error: {exc}")
            raise
    elif t.kind == "content_batch":
        content_batch.run(t.id, t.org_id, p)
    elif t.kind == "check_accounts":
        with system_session() as s:
            res = integrations.check_accounts(s, t.org_id)
            log.info("account check %s: %s", t.org_id, res)
    elif t.kind == "collect_analytics":
        with system_session() as s:
            res = collect_for_org(s, t.org_id)
            if res["errors"]:
                notify(s, t.org_id, "Analytics collection issues", "\n".join(res["errors"][:6]), "warning", "/analytics")
    else:
        raise ValueError(f"Unknown task kind {t.kind}")


def finish_task(t: Task, error: str | None) -> None:
    with system_session() as s:
        row = s.get(Task, t.id)
        if row.status != "running" or row.locked_by != WORKER_ID:
            return       # the lease expired and someone else owns it now: don't overwrite their result
        if error is None:
            row.status, row.finished_at, row.last_error = "done", dt.datetime.now(dt.UTC), None
        elif row.attempts < row.max_attempts:
            row.status, row.last_error = "queued", error[:4000]
            row.run_at = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5 * max(1, row.attempts))
        else:
            row.status, row.last_error, row.finished_at = "failed", error[:4000], dt.datetime.now(dt.UTC)
            if row.kind not in queue.HEAVY_KINDS:    # video production sends its own, more specific notice
                notify(s, row.org_id, f"{queue.LABELS.get(row.kind, row.kind)} failed",
                       error.split("\n")[0][:500], "error", "/settings")
        row.locked_at = None


class Lease:
    """Renews a running task's lease every minute so a crashed worker's tasks can be told apart from long ones."""

    def __init__(self, task_id):
        self.task_id, self.done = task_id, threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self.done.wait(60):
            try:
                with system_session() as s:
                    queue.renew_lease(s, self.task_id)
            except Exception:  # noqa: BLE001
                log.exception("lease renewal failed for %s", self.task_id)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.done.set()


def production_loop(lane: str = "heavy") -> None:
    while not stop.is_set():
        try:
            t = claim_task(lane)
        except Exception:  # noqa: BLE001
            log.exception("claim failed")
            stop.wait(10)
            continue
        if not t:
            stop.wait(get_settings().worker_poll_seconds)
            continue
        log.info("task %s %s (lane %s)", t.kind, t.id, lane)
        current[threading.current_thread().name] = t.kind
        err = None
        try:
            with Lease(t.id):
                run_task(t)
        except Exception as exc:  # noqa: BLE001
            err = f"{exc}\n{traceback.format_exc(limit=4)}"
            log.error("task %s failed: %s", t.id, exc)
        finally:
            current.pop(threading.current_thread().name, None)
        finish_task(t, err)


def publishing_loop() -> None:
    while not stop.is_set():
        try:
            ids = claim_due_jobs()
            for jid in ids:
                log.info("publishing job %s", jid)
                try:
                    publish_job(jid)
                except Exception:  # noqa: BLE001
                    log.exception("publish job %s crashed", jid)
            if not ids:
                stop.wait(get_settings().worker_poll_seconds)
        except Exception:  # noqa: BLE001
            log.exception("publishing loop error")
            stop.wait(15)


def scheduler_loop() -> None:
    while not stop.is_set():
        try:
            scheduler_tick()
            heartbeat("worker", threads=[t.name for t in threading.enumerate() if t.name.startswith(("heavy", "light",
                      "scheduler", "publishing"))], running=dict(current))
        except Exception:  # noqa: BLE001
            log.exception("scheduler tick failed")
        stop.wait(get_settings().scheduler_tick_seconds)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    env = get_settings()
    threads = [threading.Thread(target=scheduler_loop, name="scheduler", daemon=True),
               threading.Thread(target=publishing_loop, name="publishing", daemon=True)]
    threads += [threading.Thread(target=production_loop, args=("heavy",), name=f"heavy-{i}", daemon=True)
                for i in range(max(1, env.worker_heavy_threads))]
    threads += [threading.Thread(target=production_loop, args=("light",), name=f"light-{i}", daemon=True)
                for i in range(max(1, env.worker_light_threads))]
    for th in threads:
        th.start()
    log.info("worker %s started (%d render, %d light threads)", WORKER_ID, env.worker_heavy_threads,
             env.worker_light_threads)
    while not stop.is_set():
        time.sleep(1)
    log.info("stopping (finishing current step)...")
    for th in threads:
        th.join(timeout=30)
    try:   # anything still running goes straight back to the queue for the next worker start
        with system_session() as s:
            n = queue.release_own(s, WORKER_ID)
        if n:
            log.info("returned %d unfinished task(s) to the queue", n)
    except Exception:  # noqa: BLE001
        log.exception("could not release tasks on shutdown")


if __name__ == "__main__":
    main()
