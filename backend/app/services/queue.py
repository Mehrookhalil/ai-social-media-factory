"""Background task queue rules: lanes, fair ordering between workspaces, plan priority, leases.

Ordering ("score", higher first) for a queued task that is due:

    30 x workspace plan priority (plans.limits.priority; Free 0 ... Agency 3)
  + 30 x task priority          (1 when a person asked for it now, 0 for automatic work)
  +  1 per minute it has waited (up to 240)
  - 20 per task of the same lane this workspace started in the last hour

So a higher plan or a button press moves work forward by about half an hour each, nobody waits forever
(waiting time catches up), and one busy workspace cannot keep the render slot to itself.
Heavy work (video renders) runs in its own lane, so a long render never blocks analytics or account checks.
"""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..db.models import Organization, Task
from .common import notify

HEAVY_KINDS = ("produce_video",)
# light work that still runs while a workspace has paused its automation
ALWAYS_KINDS = ("collect_analytics", "channel_analysis", "check_accounts")
TOP_PRIORITY = 10           # the platform owner's own workspace
MANUAL = 1                  # tasks.priority for work a person asked for right now
LABELS = {"produce_video": "Video production", "collect_analytics": "Analytics refresh",
          "channel_analysis": "Channel analysis", "content_batch": "Script batch", "check_accounts": "Account check"}

SCORE_SQL = """
    o.queue_priority * 30 + t.priority * 30
    + least(extract(epoch from (now() - t.run_at)) / 60.0, 240)
    - 20 * (select count(*) from tasks h where h.org_id = t.org_id and h.started_at > now() - interval '1 hour'
            and (h.kind = any(:heavy)) = (t.kind = any(:heavy)))
"""


def lane_of(kind: str) -> str:
    return "heavy" if kind in HEAVY_KINDS else "light"


def _lane_filter(lane: str) -> str:
    return "t.kind = any(:heavy)" if lane == "heavy" else "not (t.kind = any(:heavy))"


def sync_priority(s: Session, org: Organization) -> int:
    """Copy the plan's queue priority onto the workspace (called by the scheduler and on plan changes)."""
    from . import billing
    if billing.unlimited(s, org.id):
        want = TOP_PRIORITY
    else:
        want = int((billing.plan_of(s, org.id).limits or {}).get("priority") or 0)
    if org.queue_priority != want:
        org.queue_priority = want
    return want


def claim(s: Session, lane: str, worker_id: str) -> Task | None:
    """Pick the best due task of a lane and lease it to this worker (row lock, skip locked)."""
    env = get_settings()
    per_org = ""
    if lane == "heavy":
        per_org = (" and (select count(*) from tasks r where r.org_id = t.org_id and r.status = 'running' "
                   "and r.kind = any(:heavy)) < :per_org")
    row = s.execute(text(f"""
        select t.id from tasks t join organizations o on o.id = t.org_id
        where t.status = 'queued' and t.run_at <= now() and {_lane_filter(lane)}
          and (o.automation_paused = false or t.kind = any(:always)) {per_org}
        order by {SCORE_SQL} desc, t.run_at
        limit 1 for update of t skip locked"""),
        {"heavy": list(HEAVY_KINDS), "always": list(ALWAYS_KINDS), "per_org": env.renders_per_workspace}).first()
    if not row:
        return None
    t = s.get(Task, row[0])
    now = dt.datetime.now(dt.UTC)
    t.status, t.locked_at, t.locked_by, t.started_at = "running", now, worker_id, now
    t.attempts += 1
    s.flush()
    return t


def renew_lease(s: Session, task_id) -> None:
    s.execute(text("update tasks set locked_at = now() where id = :id and status = 'running'"), {"id": task_id})


def recover_stale(s: Session) -> int:
    """Tasks whose worker stopped renewing the lease (crash, restart, power cut) go back to the queue."""
    minutes = get_settings().task_lease_minutes
    stale = s.execute(text("""
        update tasks set status = case when attempts >= max_attempts then 'failed' else 'queued' end,
               locked_at = null, run_at = now(),
               finished_at = case when attempts >= max_attempts then now() else finished_at end,
               last_error = coalesce(last_error || E'\\n', '') || 'The worker stopped while running this task.'
        where status = 'running' and locked_at < now() - (:m * interval '1 second')
        returning id, org_id, kind, status"""), {"m": minutes * 60}).all()
    for _id, org_id, kind, status in stale:
        if status == "failed" and kind not in HEAVY_KINDS:
            notify(s, org_id, f"{LABELS.get(kind, kind)} failed", "The worker stopped while running it.", "error",
                   "/settings")
    return len(stale)


def release_own(s: Session, worker_id: str) -> int:
    """On shutdown: give this worker's unfinished tasks back without counting the attempt."""
    res = s.execute(text("""update tasks set status = 'queued', locked_at = null, run_at = now(),
                            attempts = greatest(attempts - 1, 0)
                            where status = 'running' and locked_by = :w"""), {"w": worker_id})
    return res.rowcount or 0


def positions(s: Session, lane: str, limit: int = 500) -> dict[uuid.UUID, int]:
    """Place in line (1 = next) of every due queued task in a lane, across all workspaces."""
    rows = s.execute(text(f"""
        select t.id from tasks t join organizations o on o.id = t.org_id
        where t.status = 'queued' and t.run_at <= now() and {_lane_filter(lane)}
          and (o.automation_paused = false or t.kind = any(:always))
        order by {SCORE_SQL} desc, t.run_at limit :lim"""),
        {"heavy": list(HEAVY_KINDS), "always": list(ALWAYS_KINDS), "lim": limit}).all()
    return {r[0]: i + 1 for i, r in enumerate(rows)}


def retry(t: Task) -> None:
    if t.status not in ("failed", "cancelled"):
        raise ValueError("Only failed or cancelled tasks can be run again")
    t.status, t.attempts, t.last_error, t.finished_at = "queued", 0, None, None
    t.run_at, t.locked_at, t.priority = dt.datetime.now(dt.UTC), None, max(t.priority, MANUAL)


def cancel(t: Task) -> None:
    if t.status != "queued":
        raise ValueError("Only waiting tasks can be cancelled" if t.status == "running"
                         else f"This task is already {t.status}")
    t.status, t.finished_at = "cancelled", dt.datetime.now(dt.UTC)
