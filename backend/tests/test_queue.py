"""Stage 8: queue order (plan priority, manual boost, fair share), per-workspace render limit, leases."""
import datetime as dt
import uuid

from sqlalchemy import select

from app.db.models import Organization, Task
from app.db.session import system_session
from app.services import queue
from app.workers import run as worker


def _org(prio=0, name="Q"):
    with system_session() as s:
        o = Organization(name=name, queue_priority=prio)
        s.add(o)
        s.flush()
        return o.id


def _task(org_id, kind="produce_video", **kw):
    with system_session() as s:
        t = Task(org_id=org_id, kind=kind, idempotency_key=f"q:{uuid.uuid4().hex}",
                 run_at=kw.pop("run_at", dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)), **kw)
        s.add(t)
        s.flush()
        return t.id


def _pos(lane="heavy"):
    with system_session() as s:
        return queue.positions(s, lane, limit=5000)


def test_higher_plan_and_manual_tasks_go_first():
    free, agency = _org(0), _org(3)
    a, b = _task(free), _task(agency)
    p = _pos()
    assert p[b] < p[a]
    boosted = _task(free, priority=1)
    p = _pos()
    assert p[boosted] < p[a]


def test_waiting_time_catches_up():
    free, pro = _org(0), _org(2)
    old = _task(free, run_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=3))   # waited 180 min > 60 points
    new = _task(pro)
    p = _pos()
    assert p[old] < p[new]


def test_busy_workspace_yields_to_others():
    busy, quiet = _org(0), _org(0)
    now = dt.datetime.now(dt.UTC)
    for _ in range(3):
        _task(busy, status="done", started_at=now - dt.timedelta(minutes=10))
    a = _task(busy, run_at=now - dt.timedelta(minutes=5))
    b = _task(quiet, run_at=now - dt.timedelta(minutes=1))
    p = _pos()
    assert p[b] < p[a]


def test_light_work_has_its_own_lane():
    org = _org(0)
    light = _task(org, kind="check_accounts")
    assert light in _pos("light") and light not in _pos("heavy")


def _drain(lane, until):
    """Claim tasks of a lane until `until` is claimed or nothing is left; finish the others."""
    for _ in range(500):
        t = worker.claim_task(lane)
        if t is None:
            return None
        if t.id == until:
            return t
        worker.finish_task(t, None)
    return None


def test_one_render_at_a_time_per_workspace():
    org = _org(5)
    first, second = _task(org), _task(org)
    t = _drain("heavy", first)
    assert t is not None
    # while the first renders, the same workspace's second render is not handed out
    assert _drain("heavy", second) is None
    worker.finish_task(t, None)
    t2 = _drain("heavy", second)
    assert t2 is not None
    worker.finish_task(t2, None)


def test_stale_lease_goes_back_to_queue_and_shutdown_release():
    org = _org(0)
    stale = _task(org, kind="check_accounts", status="running", attempts=1, max_attempts=2,
                  locked_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=1), locked_by="dead:1")
    dead = _task(org, kind="check_accounts", status="running", attempts=2, max_attempts=2,
                 locked_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=1), locked_by="dead:1")
    mine = _task(org, kind="check_accounts", status="running", attempts=1, locked_at=dt.datetime.now(dt.UTC),
                 locked_by="me:1")
    with system_session() as s:
        assert queue.recover_stale(s) >= 2
    with system_session() as s:
        assert s.get(Task, stale).status == "queued"
        assert s.get(Task, dead).status == "failed"
        assert s.get(Task, mine).status == "running"          # fresh lease: left alone
        assert queue.release_own(s, "me:1") == 1
    with system_session() as s:
        t = s.get(Task, mine)
        assert t.status == "queued" and t.attempts == 0


def test_finish_ignored_after_losing_the_lease():
    org = _org(0)
    tid = _task(org, kind="check_accounts")
    t = _drain("light", tid)
    assert t is not None
    with system_session() as s:      # lease expired and another worker took it over
        s.get(Task, tid).locked_by = "other:2"
    worker.finish_task(t, "boom")
    with system_session() as s:
        row = s.get(Task, tid)
        assert row.status == "running" and row.last_error is None
        row.status = "done"


def test_sync_priority_follows_the_plan(roomy_free_plan):
    from app.db.models import Plan, Subscription
    org = _org(0)
    with system_session() as s:
        s.merge(Plan(id="qprio", name="Q", price_monthly=100, price_yearly=1000, limits={"priority": 2}, is_public=False))
        s.flush()
        s.add(Subscription(org_id=org, plan_id="qprio", status="active",
                           current_period_end=dt.datetime.now(dt.UTC) + dt.timedelta(days=20)))
        s.flush()
        assert queue.sync_priority(s, s.get(Organization, org)) == 2


def test_tasks_api_position_cancel_retry(uid):
    from test_api_flow import H, new_client
    c = new_client(uid)
    me = c.get("/api/auth/me", headers=H).json()
    org = uuid.UUID(me["organization"]["id"])
    waiting = _task(org, kind="collect_analytics")
    failed = _task(org, kind="collect_analytics", status="failed", attempts=1, last_error="Boom\ntrace")
    items = {t["id"]: t for t in c.get("/api/tasks", headers=H).json()}
    assert items[str(waiting)]["position"] >= 1 and items[str(waiting)]["label"] == "Analytics refresh"
    assert items[str(failed)]["error"] == "Boom" and "payload" not in items[str(failed)]
    assert c.post(f"/api/tasks/{failed}/cancel", headers=H).status_code == 409
    assert c.post(f"/api/tasks/{waiting}/cancel", headers=H).json()["status"] == "cancelled"
    r = c.post(f"/api/tasks/{failed}/retry", headers=H).json()
    assert r["status"] == "queued" and r["attempts"] == 0 and r["priority"] == 1
