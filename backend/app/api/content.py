from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..services import billing
from ..db.models import Channel, ChannelSettings, ContentTopic, Organization, Script
from ..services import content as svc
from ..services import content_checks as cc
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


class GenScriptIn(BaseModel):
    topic_id: uuid.UUID


@router.post("/scripts/generate")
def generate_script(body: GenScriptIn, ctx: Ctx = Depends(editor)):
    topic = ctx.db.get(ContentTopic, body.topic_id)
    if not topic:
        raise HTTPException(404, "Topic not found")
    ch, cs = _channel(ctx, topic.channel_id)
    org = ctx.db.get(Organization, ctx.org_id)
    billing.check(ctx.db, ctx.org_id, "ai_generations")
    script = _wrap(lambda: svc.generate_script(ctx.db, org, ch, cs, topic))
    billing.consume(ctx.db, ctx.org_id, "ai_generations")
    return row(script)


class SceneIn(BaseModel):
    narration: str = Field(min_length=1, max_length=2000)
    visual_query: str = Field(default="", max_length=100)
    on_screen_text: str = Field(default="", max_length=80)
    chart: dict | None = None


class ManualScriptIn(BaseModel):
    channel_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=10, max_length=20000)
    scenes: list[SceneIn] | None = None
    topic_id: uuid.UUID | None = None


@router.post("/scripts")
def create_script(body: ManualScriptIn, ctx: Ctx = Depends(editor)):
    ch, cs = _channel(ctx, body.channel_id)
    scenes = [s.model_dump() for s in body.scenes] if body.scenes else None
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
    s.title, s.scenes = body.title, [x.model_dump() for x in body.scenes]
    s.full_text = s.body = " ".join(x.narration for x in body.scenes)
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
