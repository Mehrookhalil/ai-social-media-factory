"""Bulk script writing on the background worker ("Generate N scripts" in the AI Content Generator).

The web request only queues a `content_batch` task. The worker then, one script at a time and each in its
own transaction (so finished scripts are kept even if a later one fails): picks an unused topic (or
researches new ones), researches it, writes the script and counts one AI generation against the plan.
Progress is stored on the task's payload for the page to show.
"""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select

from ..db.models import Channel, ChannelSettings, ContentTopic, Organization, Task
from ..db.session import system_session
from . import billing
from . import content as svc
from .common import notify

MAX_BATCH = 20


def queue(s, org_id, channel_id, count: int, duration_sec: int | None, tone: str | None, user_id=None) -> Task:
    t = Task(org_id=org_id, kind="content_batch", max_attempts=1, priority=1, idempotency_key=f"batch:{uuid.uuid4()}",
             payload={"channel_id": str(channel_id), "count": count, "duration_sec": duration_sec, "tone": tone,
                      "requested_by": str(user_id) if user_id else None, "done": 0, "failed": 0,
                      "script_ids": [], "errors": [], "stopped": None})
    s.add(t)
    s.flush()
    return t


def _progress(task_id, **changes) -> None:
    with system_session() as s:
        t = s.get(Task, task_id)
        p = dict(t.payload or {})
        for k, v in changes.items():
            if k == "error":
                p["errors"] = (p.get("errors") or [])[-9:] + [v[:300]]
            elif k == "script_id":
                p["script_ids"] = (p.get("script_ids") or []) + [v]
            else:
                p[k] = v
        p["updated_at"] = dt.datetime.now(dt.UTC).isoformat()
        t.payload = p


def _next_topic(s, org: Organization, ch: Channel, cs: ChannelSettings) -> ContentTopic:
    topic = s.scalar(select(ContentTopic).where(ContentTopic.org_id == org.id, ContentTopic.channel_id == ch.id,
                                                ContentTopic.status == "new")
                     .order_by(ContentTopic.created_at).limit(1))
    if topic:
        return topic
    created = svc.generate_topics(s, org, ch, cs, 3)
    if not created:
        raise svc.ContentError("Could not find a new topic that is different from earlier ones")
    return created[0]


def run(task_id, org_id, payload: dict) -> dict:
    channel_id = uuid.UUID(payload["channel_id"])
    count = max(1, min(MAX_BATCH, int(payload.get("count") or 1)))
    done = failed = 0
    for i in range(count):
        try:
            with system_session() as s:
                org = s.get(Organization, org_id)
                ch = s.get(Channel, channel_id)
                if not org or not ch or ch.org_id != org.id:
                    _progress(task_id, stopped="The channel no longer exists")
                    break
                left = billing.remaining(s, org.id, "ai_generations")
                if left is not None and left <= 0:
                    _progress(task_id, stopped="The plan's AI generations for this month are used up")
                    notify(s, org.id, "AI quota used up", "Bulk script writing stopped: this month's AI "
                           "generations are used up. Upgrade the plan on the Billing page to continue.",
                           "warning", "/billing")
                    break
                cs = s.get(ChannelSettings, ch.id)
                topic = _next_topic(s, org, ch, cs)
                script = svc.generate_script(s, org, ch, cs, topic, target_sec=payload.get("duration_sec"),
                                             tone=payload.get("tone"))
                billing.consume(s, org.id, "ai_generations")
                sid = str(script.id)
            done += 1
            _progress(task_id, done=done, script_id=sid)
        except Exception as exc:  # noqa: BLE001 - one bad script should not stop the batch
            failed += 1
            _progress(task_id, failed=failed, error=f"Script {i + 1}: {exc}")
            if failed >= 3 and done == 0:
                _progress(task_id, stopped="Stopped after 3 failures in a row. Check the AI provider.")
                break
    with system_session() as s:
        ch = s.get(Channel, channel_id)
        name = ch.name if ch else "the channel"
        notify(s, org_id, "Scripts ready" if done else "Bulk script writing failed",
               f"{done} script(s) written for {name}" + (f", {failed} failed" if failed else "") + ".",
               "success" if done and not failed else "warning", "/generator")
    return {"done": done, "failed": failed}
