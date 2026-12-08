"""Channel research API: analyze a connected account, then pick title ideas to send to the generator."""
from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..services import billing
from ..db.models import Channel, ChannelInsight, SocialAccount
from ..services import channel_insights as svc
from ..services.common import audit
from .deps import Ctx, editor, get_ctx
from .serialize import row

router = APIRouter(tags=["insights"])


def _summary(ins: ChannelInsight | None) -> dict | None:
    if not ins:
        return None
    r = ins.report or {}
    own = r.get("own") or {}
    return row(ins, exclude={"report"}, video_count=own.get("video_count"), idea_count=len(r.get("ideas") or []),
               keyword_count=len(r.get("keywords") or []))


@router.get("/insights/overview")
def overview(ctx: Ctx = Depends(get_ctx)):
    """Every analyzable connected account with its latest analysis."""
    out = []
    accounts = ctx.db.scalars(select(SocialAccount).where(SocialAccount.platform.in_(svc.ANALYZABLE),
                                                          SocialAccount.status == "connected")
                              .order_by(SocialAccount.platform, SocialAccount.name)).all()
    for a in accounts:
        latest = ctx.db.scalar(select(ChannelInsight).where(ChannelInsight.social_account_id == a.id)
                               .order_by(ChannelInsight.created_at.desc()).limit(1))
        ch = svc.linked_channel(ctx.db, a)
        out.append({"account": {"id": str(a.id), "name": a.name, "platform": a.platform, "handle": a.handle},
                    "linked_channel": {"id": str(ch.id), "name": ch.name, "niche": ch.niche} if ch else None,
                    "latest": _summary(latest)})
    return out


@router.get("/insights")
def list_insights(social_account_id: uuid.UUID, ctx: Ctx = Depends(get_ctx)):
    q = (select(ChannelInsight).where(ChannelInsight.social_account_id == social_account_id)
         .order_by(ChannelInsight.created_at.desc()).limit(20))
    return [_summary(i) for i in ctx.db.scalars(q)]


@router.get("/insights/{insight_id}")
def get_insight(insight_id: uuid.UUID, ctx: Ctx = Depends(get_ctx)):
    ins = ctx.db.get(ChannelInsight, insight_id)
    if not ins:
        raise HTTPException(404, "Analysis not found")
    return row(ins)


class RunIn(BaseModel):
    social_account_id: uuid.UUID
    channel_id: uuid.UUID | None = None
    seeds: list[str] = Field(default_factory=list, max_length=3)


@router.post("/insights/run")
def run(body: RunIn, ctx: Ctx = Depends(editor)):
    billing.check(ctx.db, ctx.org_id, "ai_generations")
    billing.consume(ctx.db, ctx.org_id, "ai_generations")  # the analysis runs in the background
    acc = ctx.db.get(SocialAccount, body.social_account_id)
    if not acc or acc.status != "connected":
        raise HTTPException(404, "Connected account not found")
    if acc.platform not in svc.ANALYZABLE:
        raise HTTPException(422, f"Channel analysis is not available for {acc.platform} yet")
    if body.channel_id and not ctx.db.get(Channel, body.channel_id):
        raise HTTPException(404, "Channel not found")
    busy = ctx.db.scalar(select(ChannelInsight).where(
        ChannelInsight.social_account_id == acc.id, ChannelInsight.status.in_(("queued", "running")),
        ChannelInsight.created_at > dt.datetime.now(dt.UTC) - dt.timedelta(minutes=30)).limit(1))
    if busy:
        return _summary(busy)
    ins = svc.queue_analysis(ctx.db, ctx.org_id, acc, body.channel_id, [s for s in body.seeds if s.strip()])
    audit(ctx.db, ctx.org_id, "insight.run", user_id=ctx.user_id, entity="social_account", entity_id=acc.id)
    return _summary(ins)


class TitleIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    keyword: str = ""
    why: str = ""
    evidence: list[str] = Field(default_factory=list)


class UseTitlesIn(BaseModel):
    channel_id: uuid.UUID
    titles: list[TitleIn] = Field(min_length=1, max_length=30)


@router.post("/insights/{insight_id}/use-titles")
def use_titles(insight_id: uuid.UUID, body: UseTitlesIn, ctx: Ctx = Depends(editor)):
    ins = ctx.db.get(ChannelInsight, insight_id)
    ch = ctx.db.get(Channel, body.channel_id)
    if not ins or not ch:
        raise HTTPException(404, "Analysis or channel not found")
    created = svc.add_titles_as_topics(ctx.db, ctx.org_id, ch, [t.model_dump() for t in body.titles])
    audit(ctx.db, ctx.org_id, "insight.use_titles", user_id=ctx.user_id, entity="channel", entity_id=ch.id,
          detail={"count": len(created)})
    return {"added": len(created), "skipped": len(body.titles) - len(created), "topics": [row(t) for t in created]}
