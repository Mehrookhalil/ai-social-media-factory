from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import select

from ..services import billing
from ..db.models import Channel, PublishingHistory, PublishingJob, SocialAccount, Video
from ..providers.publishers import tiktok
from ..providers.publishers.base import PublishError
from ..services.oauth import OAuthError, refresh_if_needed
from ..services.publishing import confirm_manual, retry_job
from ..services.scheduling import history
from .deps import Ctx, get_ctx, publisher
from .serialize import row

router = APIRouter(prefix="/publishing", tags=["publishing"])


def _job(ctx: Ctx, jid: uuid.UUID) -> PublishingJob:
    j = ctx.db.get(PublishingJob, jid)
    if not j:
        raise HTTPException(404, "Job not found")
    return j


def _out(ctx: Ctx, j: PublishingJob, video: Video | None = None, acc: SocialAccount | None = None) -> dict:
    video = video or ctx.db.get(Video, j.video_id)
    acc = acc or (ctx.db.get(SocialAccount, j.social_account_id) if j.social_account_id else None)
    ch = ctx.db.get(Channel, video.channel_id) if video else None
    return row(j, exclude={"platform_state"}, video_title=video.title if video else None,
               channel_name=ch.name if ch else None, channel_id=str(video.channel_id) if video else None,
               account_name=acc.name if acc else None,
               options=(j.platform_state or {}).get("options", {}))


@router.get("/jobs")
def list_jobs(status: str | None = None, platform: str | None = None, start: dt.datetime | None = None,
              end: dt.datetime | None = None, limit: int = 300, ctx: Ctx = Depends(get_ctx)):
    q = select(PublishingJob).order_by(PublishingJob.scheduled_at.desc()).limit(min(limit, 1000))
    if status:
        q = q.where(PublishingJob.status.in_(status.split(",")))
    if platform:
        q = q.where(PublishingJob.platform == platform)
    if start:
        q = q.where(PublishingJob.scheduled_at >= start)
    if end:
        q = q.where(PublishingJob.scheduled_at < end)
    return [_out(ctx, j) for j in ctx.db.scalars(q)]


@router.get("/jobs/{job_id}/history")
def job_history(job_id: uuid.UUID, ctx: Ctx = Depends(get_ctx)):
    _job(ctx, job_id)
    return [row(h) for h in ctx.db.scalars(select(PublishingHistory).where(PublishingHistory.job_id == job_id)
                                           .order_by(PublishingHistory.created_at))]


@router.post("/jobs/{job_id}/retry")
def retry(job_id: uuid.UUID, ctx: Ctx = Depends(publisher)):
    j = _job(ctx, job_id)
    try:
        retry_job(ctx.db, j)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return _out(ctx, j)


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: uuid.UUID, ctx: Ctx = Depends(publisher)):
    j = _job(ctx, job_id)
    if j.status in ("published", "processing"):
        raise HTTPException(409, f"Job is {j.status}")
    j.status = "cancelled"
    history(ctx.db, j, "cancelled", by=str(ctx.user_id))
    return _out(ctx, j)


class RescheduleIn(BaseModel):
    scheduled_at: dt.datetime


@router.post("/jobs/{job_id}/reschedule")
def reschedule(job_id: uuid.UUID, body: RescheduleIn, ctx: Ctx = Depends(publisher)):
    billing.require_feature(ctx.db, ctx.org_id, "scheduled_publishing")
    j = _job(ctx, job_id)
    if j.status not in ("scheduled", "held", "awaiting_manual", "failed"):
        raise HTTPException(409, f"Job is {j.status}")
    when = body.scheduled_at if body.scheduled_at.tzinfo else body.scheduled_at.replace(tzinfo=dt.UTC)
    j.scheduled_at, j.next_attempt_at = when, None
    history(ctx.db, j, "rescheduled", at=when.isoformat())
    return _out(ctx, j)


class ManualIn(BaseModel):
    url: HttpUrl
    external_id: str | None = Field(default=None, max_length=200)


@router.post("/jobs/{job_id}/manual-published")
def manual_published(job_id: uuid.UUID, body: ManualIn, ctx: Ctx = Depends(publisher)):
    j = _job(ctx, job_id)
    if j.status == "published":
        raise HTTPException(409, "Already published")
    confirm_manual(ctx.db, j, str(body.url), body.external_id)
    return _out(ctx, j)


@router.get("/jobs/{job_id}/tiktok-options")
def tiktok_options(job_id: uuid.UUID, ctx: Ctx = Depends(get_ctx)):
    """Live creator info so the operator can choose privacy per post (TikTok sharing guidelines)."""
    j = _job(ctx, job_id)
    acc = ctx.db.get(SocialAccount, j.social_account_id) if j.social_account_id else None
    if j.platform != "tiktok" or not acc:
        raise HTTPException(409, "Not a TikTok job with a connected account")
    try:
        return tiktok.creator_info(refresh_if_needed(ctx.db, acc))
    except (PublishError, OAuthError) as exc:
        raise HTTPException(502, str(exc))


class ConfirmIn(BaseModel):
    privacy_level: str = Field(pattern="^(PUBLIC_TO_EVERYONE|MUTUAL_FOLLOW_FRIENDS|FOLLOWER_OF_CREATOR|SELF_ONLY)$")
    disable_comment: bool = False
    consent: bool


@router.post("/jobs/{job_id}/confirm")
def confirm(job_id: uuid.UUID, body: ConfirmIn, ctx: Ctx = Depends(publisher)):
    j = _job(ctx, job_id)
    if not body.consent:
        raise HTTPException(422, "You must agree to TikTok's Music Usage Confirmation to post")
    if j.status != "held":
        raise HTTPException(409, f"Job is {j.status}")
    state = dict(j.platform_state or {})
    j.platform_state = {**state, "options": {**state.get("options", {}), "privacy_level": body.privacy_level,
                                             "disable_comment": body.disable_comment}}
    j.status, j.last_error = "scheduled", None
    history(ctx.db, j, "confirmed", privacy=body.privacy_level, by=str(ctx.user_id))
    return _out(ctx, j)


@router.get("/published")
def published(platform: str | None = None, channel_id: uuid.UUID | None = None, ctx: Ctx = Depends(get_ctx)):
    q = (select(PublishingJob).where(PublishingJob.status == "published")
         .order_by(PublishingJob.published_at.desc()).limit(500))
    if platform:
        q = q.where(PublishingJob.platform == platform)
    jobs = ctx.db.scalars(q).all()
    out = [_out(ctx, j) for j in jobs]
    if channel_id:
        out = [o for o in out if o["channel_id"] == str(channel_id)]
    return out
