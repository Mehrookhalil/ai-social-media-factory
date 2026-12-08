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
from ..services import channel_insights, content_batch, integrations
from ..services.analytics import collect_for_org
from ..services.common import notify, org_settings
from ..services.publishing import claim_due_jobs, publish_job
from ..services.scheduling import plan_production

log = logging.getLogger("factory.worker")
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"
stop = threading.Event()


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


def claim_task() -> Task | None:
    with system_session() as s:
        s.execute(text("update tasks set status='queued', locked_at=null where status='running' "
                       "and locked_at < now() - interval '3 hours'"))
        q = (select(Task).join(Organization, Organization.id == Task.org_id)
             .where(Task.status == "queued", Task.run_at <= dt.datetime.now(dt.UTC),
                    or_(Organization.automation_paused.is_(False),
                        Task.kind.in_(("collect_analytics", "channel_analysis", "check_accounts"))))
             .order_by(Task.run_at).limit(1).with_for_update(skip_locked=True, of=Task))
        t = s.scalar(q)
        if not t:
            return None
        t.status, t.locked_at, t.locked_by = "running", dt.datetime.now(dt.UTC), WORKER_ID
        t.attempts += 1
        s.flush()          # persist the claim before detaching, or it is silently discarded
        s.expunge(t)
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
        if error is None:
            row.status, row.finished_at, row.last_error = "done", dt.datetime.now(dt.UTC), None
        elif row.attempts < row.max_attempts:
            row.status, row.last_error = "queued", error[:4000]
            row.run_at = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5 * max(1, row.attempts))
        else:
            row.status, row.last_error, row.finished_at = "failed", error[:4000], dt.datetime.now(dt.UTC)
        row.locked_at = None


def production_loop() -> None:
    while not stop.is_set():
        try:
            t = claim_task()
        except Exception:  # noqa: BLE001
            log.exception("claim failed")
            stop.wait(10)
            continue
        if not t:
            stop.wait(get_settings().worker_poll_seconds)
            continue
        log.info("task %s %s", t.kind, t.id)
        err = None
        try:
            run_task(t)
        except Exception as exc:  # noqa: BLE001
            err = f"{exc}\n{traceback.format_exc(limit=4)}"
            log.error("task %s failed: %s", t.id, exc)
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
            heartbeat("worker", threads=["scheduler", "production", "publishing"])
        except Exception:  # noqa: BLE001
            log.exception("scheduler tick failed")
        stop.wait(get_settings().scheduler_tick_seconds)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    threads = [threading.Thread(target=f, name=f.__name__, daemon=True)
               for f in (scheduler_loop, production_loop, publishing_loop)]
    for th in threads:
        th.start()
    log.info("worker %s started", WORKER_ID)
    while not stop.is_set():
        time.sleep(1)
    log.info("stopping (finishing current step)...")
    for th in threads:
        th.join(timeout=30)


if __name__ == "__main__":
    main()
