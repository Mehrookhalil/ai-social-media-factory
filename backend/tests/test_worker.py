"""Worker queue semantics: a claim is persisted, and a failing task backs off instead of hot-looping."""
import datetime as dt

from app.db.models import Organization, Task
from app.db.session import system_session
from app.workers.run import claim_task, finish_task


def test_claim_persists_and_failure_backs_off(uid):
    with system_session() as s:
        org = Organization(name="Wk")
        s.add(org)
        s.flush()
        s.add(Task(org_id=org.id, kind="produce_video", idempotency_key=f"wk:{uid()}", max_attempts=3,
                   run_at=dt.datetime(2000, 1, 1, tzinfo=dt.UTC), payload={"marker": "wk"}))
    t = claim_task()
    while t and t.payload.get("marker") != "wk":
        finish_task(t, None)
        t = claim_task()
    assert t is not None
    with system_session() as s:
        row = s.get(Task, t.id)
        assert row.status == "running" and row.attempts == 1 and row.locked_by
    finish_task(t, "boom")
    with system_session() as s:
        row = s.get(Task, t.id)
        assert row.status == "queued" and row.run_at > dt.datetime.now(dt.UTC) + dt.timedelta(minutes=4)
