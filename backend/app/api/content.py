from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..services import billing
from ..db.models import Channel, ChannelSettings, ContentTopic, CustomNiche, Organization, Script, Task
from ..services import content as svc
from ..services import content_checks as cc
from ..services import content_batch, niches, research
from ..services.common import audit
from .billing import platform_admin
from ..services.providers import ProviderBlocked
from .deps import Ctx, editor, get_ctx
from .serialize import row

router = APIRouter(tags=["content"])


def _channel(ctx: Ctx, cid: uuid.UUID) -> tuple[Channel, ChannelSettings]:
    ch = ctx.db.get(Channel, cid)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch, ctx.db.get(ChannelSettings, cid)


def _wrap(fn):
    try:
        return fn()
    except (svc.ContentError, ProviderBlocked) as exc:
        raise HTTPException(422, str(exc))


@router.get("/topics")
def list_topics(channel_id: uuid.UUID | None = None, status: str | None = None, ctx: Ctx = Depends(get_ctx)):
    q = select(ContentTopic).order_by(ContentTopic.created_at.desc()).limit(300)
    if channel_id:
        q = q.where(ContentTopic.channel_id == channel_id)
    if status:
        q = q.where(ContentTopic.status == status)
    return [row(t) for t in ctx.db.scalars(q)]


class GenTopicsIn(BaseModel):
    channel_id: uuid.UUID
    count: int = Field(default=5, ge=1, le=15)


@router.post("/topics/generate")
def generate_topics(body: GenTopicsIn, ctx: Ctx = Depends(editor)):
    ch, cs = _channel(ctx, body.channel_id)
    org = ctx.db.get(Organization, ctx.org_id)
    billing.check(ctx.db, ctx.org_id, "ai_generations")
    topics = _wrap(lambda: svc.generate_topics(ctx.db, org, ch, cs, body.count))
    billing.consume(ctx.db, ctx.org_id, "ai_generations")
    return [row(t) for t in topics]


class TopicIn(BaseModel):
    channel_id: uuid.UUID
    title: str = Field(min_length=3, max_length=200)
    angle: str = Field(default="", max_length=500)


@router.post("/topics")
def add_topic(body: TopicIn, ctx: Ctx = Depends(editor)):
    _channel(ctx, body.channel_id)
    return row(_wrap(lambda: svc.add_manual_topic(ctx.db, ctx.org_id, body.channel_id, body.title, body.angle)))


class TopicStatusIn(BaseModel):
    status: str = Field(pattern="^(new|used|rejected)$")


@router.patch("/topics/{topic_id}")
def set_topic_status(topic_id: uuid.UUID, body: TopicStatusIn, ctx: Ctx = Depends(editor)):
    t = ctx.db.get(ContentTopic, topic_id)
    if not t:
        raise HTTPException(404, "Topic not found")
    t.status = body.status
    return row(t)


@router.get("/scripts")
def list_scripts(channel_id: uuid.UUID | None = None, status: str | None = None, ctx: Ctx = Depends(get_ctx)):
    q = select(Script).order_by(Script.created_at.desc()).limit(200)
    if channel_id:
        q = q.where(Script.channel_id == channel_id)
    if status:
        q = q.where(Script.status == status)
    return [row(s) for s in ctx.db.scalars(q)]


@router.get("/scripts/{script_id}")
def get_script(script_id: uuid.UUID, ctx: Ctx = Depends(get_ctx)):
    s = ctx.db.get(Script, script_id)
    if not s:
        raise HTTPException(404, "Script not found")
    return row(s)


@router.post("/topics/{topic_id}/research")
def research_topic(topic_id: uuid.UUID, ctx: Ctx = Depends(editor)):
    """(Re)run the research brief for a topic: sources, real viewer questions, angles, verified facts."""
    topic = ctx.db.get(ContentTopic, topic_id)
    if not topic:
        raise HTTPException(404, "Topic not found")
    ch, cs = _channel(ctx, topic.channel_id)
    org = ctx.db.get(Organization, ctx.org_id)
    billing.check(ctx.db, ctx.org_id, "ai_generations")
    _wrap(lambda: research.research_topic(ctx.db, org, ch, cs, topic))
    billing.consume(ctx.db, ctx.org_id, "ai_generations")
    return row(topic)


class GenScriptIn(BaseModel):
    topic_id: uuid.UUID
    duration_sec: int | None = Field(default=None, ge=15, le=1800)
    tone: str | None = Field(default=None, max_length=60)
    instruction: str | None = Field(default=None, max_length=500)


@router.post("/scripts/generate")
def generate_script(body: GenScriptIn, ctx: Ctx = Depends(editor)):
    topic = ctx.db.get(ContentTopic, body.topic_id)
    if not topic:
        raise HTTPException(404, "Topic not found")
    ch, cs = _channel(ctx, topic.channel_id)
    org = ctx.db.get(Organization, ctx.org_id)
    billing.check(ctx.db, ctx.org_id, "ai_generations")
    script = _wrap(lambda: svc.generate_script(ctx.db, org, ch, cs, topic, target_sec=body.duration_sec,
                                               tone=body.tone, instruction=body.instruction))
    billing.consume(ctx.db, ctx.org_id, "ai_generations")
    return row(script)


class RegenerateIn(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    duration_sec: int | None = Field(default=None, ge=15, le=1800)
    tone: str | None = Field(default=None, max_length=60)


@router.post("/scripts/{script_id}/regenerate")
def regenerate_script(script_id: uuid.UUID, body: RegenerateIn, ctx: Ctx = Depends(editor)):
    """A new version from the same topic and research, following the reviewer's instruction."""
    old = ctx.db.get(Script, script_id)
    if not old:
        raise HTTPException(404, "Script not found")
    ch, cs = _channel(ctx, old.channel_id)
    org = ctx.db.get(Organization, ctx.org_id)
    billing.check(ctx.db, ctx.org_id, "ai_generations")
    new = _wrap(lambda: svc.regenerate_script(ctx.db, org, ch, cs, old, body.instruction, body.duration_sec,
                                              body.tone))
    billing.consume(ctx.db, ctx.org_id, "ai_generations")
    return row(new)


class LineIn(BaseModel):
    say: str = Field(min_length=1, max_length=600)
    bullet: str = Field(default="", max_length=60)


class SceneIn(BaseModel):
    narration: str = Field(default="", max_length=2000)
    visual_query: str = Field(default="", max_length=100)
    on_screen_text: str = Field(default="", max_length=80)
    chart: dict | None = None
    section: str | None = Field(default=None, max_length=20)
    # Whiteboard (doodle) scenes: narration is the spoken lines, so they are edited line by line.
    layout: str | None = Field(default=None, pattern="^(hook|section|recap|cta)$")
    kicker: str | None = Field(default=None, max_length=40)
    title: str | None = Field(default=None, max_length=80)
    icons: list[str] | None = Field(default=None, max_length=4)
    lines: list[LineIn] | None = Field(default=None, max_length=12)
    label: str | None = Field(default=None, max_length=40)
    # 3D fitness scenes: which exercise the mannequin performs and what is shown with it.
    kind: str | None = Field(default=None, pattern="^(hook|exercise|tip|outro)$")
    exercise: str | None = Field(default=None, max_length=40)
    name: str | None = Field(default=None, max_length=60)
    muscles: list[str] | None = Field(default=None, max_length=6)
    reps: str | None = Field(default=None, max_length=30)
    tips: list[str] | None = Field(default=None, max_length=6)

    def to_scene(self) -> dict:
        d = self.model_dump(exclude_none=True)
        if self.lines:
            d["lines"] = [ln.model_dump() for ln in self.lines]
            d["narration"] = " ".join(ln.say.strip() for ln in self.lines)
        if not d.get("narration", "").strip():
            raise HTTPException(422, "Every scene needs some narration")
        return d


class ManualScriptIn(BaseModel):
    channel_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=10, max_length=20000)
    scenes: list[SceneIn] | None = None
    topic_id: uuid.UUID | None = None


@router.post("/scripts")
def create_script(body: ManualScriptIn, ctx: Ctx = Depends(editor)):
    ch, cs = _channel(ctx, body.channel_id)
    scenes = [s.to_scene() for s in body.scenes] if body.scenes else None
    return row(_wrap(lambda: svc.create_manual_script(ctx.db, ctx.org_id, ch, cs, body.title, body.text, scenes,
                                                      body.topic_id)))


class ScriptEditIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    scenes: list[SceneIn] = Field(min_length=1, max_length=200)


@router.put("/scripts/{script_id}")
def edit_script(script_id: uuid.UUID, body: ScriptEditIn, ctx: Ctx = Depends(editor)):
    s = ctx.db.get(Script, script_id)
    if not s:
        raise HTTPException(404, "Script not found")
    if s.status == "used":
        raise HTTPException(409, "This script was already used for a video")
    ch = ctx.db.get(Channel, s.channel_id)
    scenes = [x.to_scene() for x in body.scenes]
    s.title, s.scenes = body.title, scenes
    s.full_text = s.body = " ".join(x["narration"] for x in scenes)
    s.fingerprint = cc.fingerprint(s.full_text)
    prev = ctx.db.scalars(select(Script.full_text).where(Script.id != s.id).order_by(Script.created_at.desc())
                          .limit(200)).all()
    s.checks = cc.check_script(s.full_text, ch.niche, s.sources or [], list(prev))
    s.status = "approved" if s.checks["passed"] else "needs_review"
    return row(s)


class ReviewIn(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")


@router.post("/scripts/{script_id}/review")
def review_script(script_id: uuid.UUID, body: ReviewIn, ctx: Ctx = Depends(editor)):
    """Human sign-off overrides automatic holds (the reviewer takes responsibility for flagged figures)."""
    s = ctx.db.get(Script, script_id)
    if not s:
        raise HTTPException(404, "Script not found")
    s.status = "approved" if body.action == "approve" else "rejected"
    s.checks = {**(s.checks or {}), "reviewed_by": str(ctx.user_id)}
    return row(s)


# ============================================================================== options, niches, languages
@router.get("/content/options")
def content_options(ctx: Ctx = Depends(get_ctx)):
    """Everything the generator and channel forms offer: niches (built-in + this workspace's), languages,
    tones, length presets and script sections."""
    custom = {n.name: {"id": str(n.id), "sub_niches": n.sub_niches} for n in
              ctx.db.scalars(select(CustomNiche).order_by(CustomNiche.name))}
    return {"niches": [{"name": k, "sub_niches": v, "custom": k in custom, "id": custom.get(k, {}).get("id")}
                       for k, v in niches.workspace_niches(ctx.db).items()],
            "languages": [{"code": k, **v, "builtin": k in niches.BUILTIN_LANGUAGES}
                          for k, v in niches.languages().items()],
            "tones": niches.TONES, "durations": niches.DURATIONS, "sections": list(svc.SECTIONS)}


class NicheIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    sub_niches: list[str] = Field(default_factory=list, max_length=20)


@router.post("/niches")
def add_niche(body: NicheIn, ctx: Ctx = Depends(editor)):
    name = " ".join(body.name.split())
    if name.lower() in {n.lower() for n in niches.NICHES} or ctx.db.scalar(
            select(CustomNiche.id).where(func.lower(CustomNiche.name) == name.lower())):
        raise HTTPException(409, "This niche already exists")
    n = CustomNiche(org_id=ctx.org_id, name=name,
                    sub_niches=[x.strip()[:60] for x in body.sub_niches if x.strip()])
    ctx.db.add(n)
    ctx.db.flush()
    audit(ctx.db, ctx.org_id, "niche.create", user_id=ctx.user_id, entity="niche", entity_id=n.id)
    return {"id": str(n.id), "name": n.name, "sub_niches": n.sub_niches}


@router.delete("/niches/{niche_id}")
def delete_niche(niche_id: uuid.UUID, ctx: Ctx = Depends(editor)):
    n = ctx.db.get(CustomNiche, niche_id)
    if not n:
        raise HTTPException(404, "Niche not found")
    ctx.db.delete(n)
    return {"ok": True}


class LanguageIn(BaseModel):
    code: str = Field(pattern=r"^[a-z]{2}$")
    name: str = Field(min_length=2, max_length=40)
    wps: float = Field(default=2.3, ge=1.0, le=4.0)


class LanguagesIn(BaseModel):
    languages: list[LanguageIn] = Field(max_length=40)


@router.put("/admin/content-languages")
def save_languages(body: LanguagesIn, ctx: Ctx = Depends(platform_admin)):
    """Platform administrator: extra content languages offered to every workspace."""
    langs = niches.save_extra_languages([x.model_dump() for x in body.languages])
    audit(ctx.db, ctx.org_id, "admin.content_languages", user_id=ctx.user_id)
    return [{"code": k, **v, "builtin": k in niches.BUILTIN_LANGUAGES} for k, v in langs.items()]


# ============================================================================== bulk generation
class BatchIn(BaseModel):
    channel_id: uuid.UUID
    count: int = Field(ge=1, le=content_batch.MAX_BATCH)
    duration_sec: int | None = Field(default=None, ge=15, le=1800)
    tone: str | None = Field(default=None, max_length=60)


def _batch_out(t: Task) -> dict:
    p = t.payload or {}
    return {"id": str(t.id), "status": t.status, "channel_id": p.get("channel_id"), "count": p.get("count"),
            "done": p.get("done", 0), "failed": p.get("failed", 0), "errors": p.get("errors", []),
            "stopped": p.get("stopped"), "script_ids": p.get("script_ids", []),
            "created_at": t.created_at.isoformat() if t.created_at else None, "error": t.last_error}


@router.post("/content/batch")
def queue_batch(body: BatchIn, ctx: Ctx = Depends(editor)):
    """Queue N scripts (research + writing) on the background worker."""
    _channel(ctx, body.channel_id)
    billing.check(ctx.db, ctx.org_id, "ai_generations", body.count)
    running = ctx.db.scalar(select(func.count()).select_from(Task).where(
        Task.kind == "content_batch", Task.status.in_(("queued", "running"))))
    if running >= 3:
        raise HTTPException(429, "Three batches are already waiting. Let them finish first.")
    t = content_batch.queue(ctx.db, ctx.org_id, body.channel_id, body.count, body.duration_sec, body.tone,
                            ctx.user_id)
    audit(ctx.db, ctx.org_id, "content.batch", user_id=ctx.user_id, entity="task", entity_id=t.id,
          detail={"count": body.count})
    return _batch_out(t)


@router.get("/content/batches")
def list_batches(channel_id: uuid.UUID | None = None, ctx: Ctx = Depends(get_ctx)):
    q = select(Task).where(Task.kind == "content_batch").order_by(Task.created_at.desc()).limit(10)
    rows = [_batch_out(t) for t in ctx.db.scalars(q)]
    return [r for r in rows if not channel_id or r["channel_id"] == str(channel_id)]
