from __future__ import annotations

import datetime as dt
import io
import uuid
import zipfile

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..services import billing
from ..db.models import (Caption, Channel, ChannelSettings, ChannelSocialAccount, Organization, PublishingJob, Script,
                         SocialAccount, Task, Thumbnail, Video)
from ..pipeline.media import SIZES
from ..pipeline.quality import check_video
from ..pipeline.thumbnails import KINDS, TEMPLATES, render_thumbnail
from ..services.common import abs_path, audit, org_dir, path_belongs_to_org, rel
from ..services.scheduling import history, schedule_video
from .deps import Ctx, editor, get_ctx, publisher
from .serialize import row

router = APIRouter(tags=["videos"])


def _video(ctx: Ctx, vid: uuid.UUID) -> Video:
    v = ctx.db.get(Video, vid)
    if not v:
        raise HTTPException(404, "Video not found")
    return v


def _video_out(ctx: Ctx, v: Video, full: bool = False) -> dict:
    d = row(v)
    d["channel_name"] = (ctx.db.get(Channel, v.channel_id) or Channel(name="?")).name
    thumbs = ctx.db.scalars(select(Thumbnail).where(Thumbnail.video_id == v.id)).all()
    d["thumbnails"] = [row(t) for t in thumbs]
    if full:
        d["captions"] = [row(c) for c in ctx.db.scalars(select(Caption).where(Caption.video_id == v.id))]
        d["jobs"] = [row(j, exclude={"platform_state"}) for j in ctx.db.scalars(
            select(PublishingJob).where(PublishingJob.video_id == v.id).order_by(PublishingJob.scheduled_at))]
        s = ctx.db.get(Script, v.script_id) if v.script_id else None
        d["script"] = row(s) if s else None
    return d


@router.get("/videos")
def list_videos(status: str | None = None, channel_id: uuid.UUID | None = None, limit: int = 100,
                ctx: Ctx = Depends(get_ctx)):
    q = select(Video).order_by(Video.created_at.desc()).limit(min(limit, 500))
    if status:
        q = q.where(Video.status.in_(status.split(",")))
    if channel_id:
        q = q.where(Video.channel_id == channel_id)
    return [_video_out(ctx, v) for v in ctx.db.scalars(q)]


@router.get("/videos/{video_id}")
def get_video(video_id: uuid.UUID, ctx: Ctx = Depends(get_ctx)):
    return _video_out(ctx, _video(ctx, video_id), full=True)


class ProduceIn(BaseModel):
    channel_id: uuid.UUID
    script_id: uuid.UUID | None = None


@router.post("/videos")
def produce_video(body: ProduceIn, ctx: Ctx = Depends(editor)):
    """Queue a video now (from an approved script, or with an AI-generated one). The worker renders it."""
    billing.check(ctx.db, ctx.org_id, "videos")
    billing.check(ctx.db, ctx.org_id, "storage_gb")
    ch = ctx.db.get(Channel, body.channel_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    cs = ctx.db.get(ChannelSettings, ch.id)
    if body.script_id:
        sc = ctx.db.get(Script, body.script_id)
        if not sc or sc.channel_id != ch.id:
            raise HTTPException(404, "Script not found for this channel")
        if sc.status not in ("approved",):
            raise HTTPException(409, f"Script is '{sc.status}'. Approve it first.")
    v = Video(org_id=ctx.org_id, channel_id=ch.id, script_id=body.script_id, status="queued",
              production_mode=ch.video_style, aspect_ratio=cs.aspect_ratio,
              target_duration_sec=(cs.duration_min_sec + cs.duration_max_sec) // 2)
    ctx.db.add(v)
    ctx.db.flush()
    ctx.db.add(Task(org_id=ctx.org_id, kind="produce_video", idempotency_key=f"produce-manual:{v.id}", max_attempts=1, priority=1,
                    payload={"channel_id": str(ch.id), "video_id": str(v.id)}))
    audit(ctx.db, ctx.org_id, "video.queue", user_id=ctx.user_id, entity="video", entity_id=v.id)
    return _video_out(ctx, v)


@router.post("/videos/{video_id}/retry")
def retry_video(video_id: uuid.UUID, ctx: Ctx = Depends(editor)):
    v = _video(ctx, video_id)
    if v.status not in ("failed", "held"):
        raise HTTPException(409, "Only failed or held videos can be retried")
    if v.script_id:
        sc = ctx.db.get(Script, v.script_id)
        if sc and sc.status == "needs_review":
            raise HTTPException(409, "The script is waiting for review. Approve or edit it first.")
    v.status, v.error, v.hold_reasons, v.progress = "queued", None, [], {}
    ctx.db.add(Task(org_id=ctx.org_id, kind="produce_video", idempotency_key=f"produce-retry:{v.id}:{uuid.uuid4().hex[:6]}", priority=1,
                    max_attempts=1, payload={"channel_id": str(v.channel_id), "video_id": str(v.id)}))
    return _video_out(ctx, v)


@router.post("/videos/{video_id}/approve")
def approve_video(video_id: uuid.UUID, ctx: Ctx = Depends(publisher)):
    """Release a rendered video that was held (e.g. channel requires review) and schedule it."""
    billing.require_feature(ctx.db, ctx.org_id, "scheduled_publishing")
    v = _video(ctx, video_id)
    if not v.file_path or v.status not in ("held", "ready"):
        raise HTTPException(409, "Only rendered held/ready videos can be approved")
    _recheck_format(ctx, v)
    if not (v.qc or {}).get("passed"):
        raise HTTPException(409, "This video failed quality checks; re-render it instead")
    v.status, v.hold_reasons = "ready", []
    org = ctx.db.get(Organization, ctx.org_id)
    jobs = schedule_video(ctx.db, org, v)
    audit(ctx.db, ctx.org_id, "video.approve", user_id=ctx.user_id, entity="video", entity_id=v.id)
    out = {"video": _video_out(ctx, v), "jobs_created": len(jobs)}
    if not jobs:
        out["note"] = ("Approved. No publishing times are set for this channel, so nothing was scheduled. "
                       "Use Post now, or add times in Channels > Settings.")
    return out


def _recheck_format(ctx: Ctx, v: Video) -> None:
    """A video held only because its stored format tag disagreed with the real file (e.g. the channel
    format changed after it was queued): re-tag it from the file and re-run the quality check."""
    qc = v.qc or {}
    if qc.get("passed") or not v.file_path:
        return
    if not all(e.startswith("Resolution") for e in qc.get("errors") or []):
        return
    real = next((a for a, size in SIZES.items() if size == (v.width, v.height)), None)
    if not real or real == v.aspect_ratio:
        return
    cs = ctx.db.get(ChannelSettings, v.channel_id)
    v.aspect_ratio = real
    v.qc = check_video(abs_path(v.file_path), real, cs.duration_min_sec, cs.duration_max_sec)
    v.hold_reasons = [] if v.qc.get("passed") else [f"Quality: {e}" for e in v.qc["errors"]]


class PostNowIn(BaseModel):
    account_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)
    # per-post choices; empty = the account's own default (Social Accounts settings)
    youtube_privacy: str | None = Field(default=None, pattern="^(public|unlisted|private)$")
    tiktok_mode: str | None = Field(default=None, pattern="^(direct|inbox)$")


@router.get("/videos/{video_id}/targets")
def publish_targets(video_id: uuid.UUID, ctx: Ctx = Depends(get_ctx)):
    """Connected accounts this video can be posted to (the channel's linked accounts first)."""
    v = _video(ctx, video_id)
    linked = {l.social_account_id for l in ctx.db.scalars(
        select(ChannelSocialAccount).where(ChannelSocialAccount.channel_id == v.channel_id,
                                           ChannelSocialAccount.enabled.is_(True)))}
    eligible = (v.qc or {}).get("platforms") or {}
    out = []
    for a in ctx.db.scalars(select(SocialAccount).where(SocialAccount.org_id == ctx.org_id)
                            .order_by(SocialAccount.platform, SocialAccount.name)):
        e = eligible.get(a.platform) or {}
        out.append({"id": str(a.id), "platform": a.platform, "name": a.name, "handle": a.handle, "status": a.status,
                    "linked": a.id in linked, "eligible": e.get("ok", True), "reasons": e.get("reasons", [])})
    out.sort(key=lambda x: (not x["linked"], x["platform"]))
    return out


class ScheduleIn(PostNowIn):
    scheduled_at: dt.datetime   # ISO time with time zone (the browser sends the user's local time)


@router.post("/videos/{video_id}/post-now")
def post_now(video_id: uuid.UUID, body: PostNowIn, ctx: Ctx = Depends(publisher)):
    """Publish right away to the chosen connected accounts (the worker uploads within a minute)."""
    return _queue_post(ctx, video_id, body.account_ids, dt.datetime.now(dt.UTC), "post_now", body)


@router.post("/videos/{video_id}/schedule")
def schedule_post(video_id: uuid.UUID, body: ScheduleIn, ctx: Ctx = Depends(publisher)):
    """Schedule the video for a chosen time on the chosen accounts. The server's worker uploads it at
    that time by itself: the website does not need to be open. Needs a plan with scheduled publishing
    (Post now stays available on every plan)."""
    billing.require_feature(ctx.db, ctx.org_id, "scheduled_publishing")
    when = body.scheduled_at
    if when.tzinfo is None:
        raise HTTPException(422, "scheduled_at needs a time zone")
    when = when.astimezone(dt.UTC)
    now = dt.datetime.now(dt.UTC)
    if when < now - dt.timedelta(minutes=2):
        raise HTTPException(422, "That time is in the past. Pick a future time, or use Post now.")
    if when > now + dt.timedelta(days=180):
        raise HTTPException(422, "Pick a time within the next 6 months")
    return _queue_post(ctx, video_id, body.account_ids, max(when, now), "scheduled_by_user", body)


def _post_options(acc: SocialAccount, body: PostNowIn | None) -> dict:
    if body is None:
        return {}
    if acc.platform == "youtube" and body.youtube_privacy:
        return {"privacy": body.youtube_privacy}
    if acc.platform == "tiktok" and body.tiktok_mode:
        return {"tiktok_mode": body.tiktok_mode}
    return {}


def _queue_post(ctx: Ctx, video_id: uuid.UUID, account_ids: list[uuid.UUID], when: dt.datetime, event: str,
                body: PostNowIn | None = None) -> dict:
    v = _video(ctx, video_id)
    if not v.file_path or v.status not in ("held", "ready", "scheduled", "published"):
        raise HTTPException(409, "Only rendered videos can be posted")
    _recheck_format(ctx, v)
    if not (v.qc or {}).get("passed"):
        raise HTTPException(409, "This video failed quality checks; re-render it first")
    now = when
    created = []
    for acc_id in account_ids:
        acc = ctx.db.get(SocialAccount, acc_id)
        if not acc or acc.org_id != ctx.org_id:
            raise HTTPException(404, "Account not found")
        if acc.status != "connected":
            raise HTTPException(409, f"{acc.name} needs to be reconnected in Social Accounts first")
        e = ((v.qc or {}).get("platforms") or {}).get(acc.platform) or {}
        if e and not e.get("ok", True):
            raise HTTPException(409, f"Not eligible for {acc.platform}: {'; '.join(e.get('reasons') or [])}")
        busy = ctx.db.scalar(select(PublishingJob).where(
            PublishingJob.video_id == v.id, PublishingJob.social_account_id == acc.id,
            PublishingJob.status.in_(("processing", "published", "awaiting_user"))))
        if busy:
            raise HTTPException(409, f"Already {busy.status} on {acc.name}")
        # reuse a pending job for this account (move it to now), otherwise create one
        job = ctx.db.scalar(select(PublishingJob).where(
            PublishingJob.video_id == v.id, PublishingJob.social_account_id == acc.id,
            PublishingJob.status.in_(("scheduled", "held", "failed", "cancelled", "awaiting_manual"))))
        status, note = "scheduled", None
        opts = _post_options(acc, body)
        mode = opts.get("tiktok_mode") or (acc.meta or {}).get("post_mode") or "direct"
        # Direct Post: TikTok's guidelines want the creator to pick privacy per post. A draft ("inbox")
        # is finished in the TikTok app, so it needs no confirmation here.
        if acc.platform == "tiktok" and mode == "direct" and (acc.meta or {}).get("require_confirmation", True):
            status, note = "held", "Confirm TikTok privacy to post"
        if job:
            job.scheduled_at, job.status, job.last_error, job.next_attempt_at = now, status, note, None
            if opts:
                state = dict(job.platform_state or {})
                job.platform_state = {**state, "options": {**state.get("options", {}), **opts}}
        else:
            job = PublishingJob(org_id=ctx.org_id, video_id=v.id, social_account_id=acc.id, platform=acc.platform,
                                scheduled_at=now, status=status, last_error=note,
                                platform_state={"options": opts} if opts else {},
                                idempotency_key=f"{v.id}:{acc.platform}:{acc.id}:now:{uuid.uuid4().hex[:6]}")
            ctx.db.add(job)
        ctx.db.flush()
        history(ctx.db, job, event, by=str(ctx.user_id), at=when.isoformat())
        created.append(job)
    if v.status in ("held", "ready"):
        v.status, v.hold_reasons = "scheduled", []
    audit(ctx.db, ctx.org_id, f"video.{event}", user_id=ctx.user_id, entity="video", entity_id=v.id)
    return {"video": _video_out(ctx, v, full=True), "jobs": [row(j, exclude={"platform_state"}) for j in created]}


@router.post("/videos/{video_id}/cancel")
def cancel_video(video_id: uuid.UUID, ctx: Ctx = Depends(editor)):
    v = _video(ctx, video_id)
    if v.status == "published":
        raise HTTPException(409, "Already published")
    v.status = "cancelled"
    for j in ctx.db.scalars(select(PublishingJob).where(PublishingJob.video_id == v.id,
                                                        PublishingJob.status.in_(("scheduled", "held", "awaiting_manual", "awaiting_user")))):
        j.status = "cancelled"
    return _video_out(ctx, v)


@router.delete("/videos/{video_id}")
def delete_video(video_id: uuid.UUID, ctx: Ctx = Depends(editor)):
    v = _video(ctx, video_id)
    if ctx.db.scalar(select(PublishingJob.id).where(PublishingJob.video_id == v.id, PublishingJob.status == "published")):
        raise HTTPException(409, "Published videos are kept for history; cancel instead")
    for p in [v.file_path, v.subtitle_path] + [t.file_path for t in ctx.db.scalars(
            select(Thumbnail).where(Thumbnail.video_id == v.id))]:
        if p and path_belongs_to_org(p, ctx.org_id):
            abs_path(p).unlink(missing_ok=True)
    audit(ctx.db, ctx.org_id, "video.delete", user_id=ctx.user_id, entity="video", entity_id=v.id)
    ctx.db.delete(v)
    return {"ok": True}


# ------------------------------------------------------------------------- captions (metadata)
class CaptionIn(BaseModel):
    title: str = Field(default="", max_length=250)
    description: str = Field(default="", max_length=5000)
    hashtags: list[str] = []
    tags: list[str] = []
    category: str | None = None


@router.put("/videos/{video_id}/captions/{platform}")
def update_caption(video_id: uuid.UUID, platform: str, body: CaptionIn, ctx: Ctx = Depends(editor)):
    _video(ctx, video_id)
    c = ctx.db.scalar(select(Caption).where(Caption.video_id == video_id, Caption.platform == platform))
    if not c:
        raise HTTPException(404, "No metadata for this platform")
    for k, val in body.model_dump().items():
        setattr(c, k, val)
    return row(c)


# ------------------------------------------------------------------------- thumbnails
class ThumbIn(BaseModel):
    kind: str = Field(pattern="^(youtube|vertical|square)$")
    template: str = Field(pattern="^(bold|split|minimal|headline|cartoon)$")
    text: str = Field(min_length=1, max_length=90)
    use_background: bool = True
    primary_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    accent_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")


@router.get("/thumbnails/templates")
def thumb_templates():
    return {"templates": TEMPLATES, "kinds": {k: list(v) for k, v in KINDS.items()}}


@router.post("/videos/{video_id}/thumbnails")
def edit_thumbnail(video_id: uuid.UUID, body: ThumbIn, ctx: Ctx = Depends(editor)):
    v = _video(ctx, video_id)
    ch = ctx.db.get(Channel, v.channel_id)
    old = ctx.db.scalar(select(Thumbnail).where(Thumbnail.video_id == v.id, Thumbnail.kind == body.kind))
    bg_rel = (old.params or {}).get("background") if old else None
    bg = abs_path(bg_rel) if (bg_rel and body.use_background and path_belongs_to_org(bg_rel, ctx.org_id)) else None
    brand = {**ch.brand, "name": ch.name}
    if body.primary_color:
        brand["primary_color"] = body.primary_color
    if body.accent_color:
        brand["accent_color"] = body.accent_color
    out = org_dir(ctx.org_id, "thumbnails", str(v.id)) / f"{body.kind}-{uuid.uuid4().hex[:6]}.jpg"
    cartoon = None
    if body.template == "cartoon" and v.script_id:
        sc = ctx.db.get(Script, v.script_id)
        cartoon = dict(((sc.meta or {}).get("thumbnail") or {})) if sc else None
    render_thumbnail(body.kind, body.template, body.text, ch.language, brand, out, background=bg, subtext=ch.name,
                     logo=abs_path(ch.brand["logo_path"]) if ch.brand.get("logo_path") else None, cartoon=cartoon)
    if old:
        if path_belongs_to_org(old.file_path, ctx.org_id) and "background" not in old.file_path:
            abs_path(old.file_path).unlink(missing_ok=True)
        ctx.db.delete(old)
    w, h = KINDS[body.kind]
    t = Thumbnail(org_id=ctx.org_id, video_id=v.id, kind=body.kind, template=body.template,
                  params={"text": body.text, "background": bg_rel, "primary_color": body.primary_color,
                          "accent_color": body.accent_color}, file_path=rel(out), width=w, height=h)
    ctx.db.add(t)
    ctx.db.flush()
    return row(t)


class VariantIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)


@router.post("/videos/{video_id}/thumbnails/use-variant")
def use_thumbnail_variant(video_id: uuid.UUID, body: VariantIn, ctx: Ctx = Depends(editor)):
    """Swap the main YouTube thumbnail with one of the generated variants (the old main becomes a variant)."""
    v = _video(ctx, video_id)
    meta = dict(v.meta or {})
    variants = [dict(x) for x in meta.get("thumbnail_variants") or []]  # new objects so the JSON change is saved
    var = next((x for x in variants if x.get("name") == body.name), None)
    if not var or not path_belongs_to_org(var["file_path"], ctx.org_id):
        raise HTTPException(404, "Variant not found")
    main = ctx.db.scalar(select(Thumbnail).where(Thumbnail.video_id == v.id, Thumbnail.kind == "youtube"))
    if not main:
        raise HTTPException(404, "This video has no YouTube thumbnail")
    var["file_path"], main.file_path = main.file_path, var["file_path"]
    meta["thumbnail_variants"] = variants
    v.meta = meta
    audit(ctx.db, ctx.org_id, "thumbnail.variant", user_id=ctx.user_id, entity="video", entity_id=v.id)
    return _video_out(ctx, v, full=True)


# ------------------------------------------------------------------------- files
@router.get("/files/{path:path}")
def get_file(path: str, ctx: Ctx = Depends(get_ctx)):
    if not path_belongs_to_org(path, ctx.org_id):
        raise HTTPException(404, "Not found")
    p = abs_path(path)
    if not p.exists():
        raise HTTPException(404, "File missing")
    # User files are served from the site's own address: never let one run as a web page.
    return FileResponse(p, headers={"Content-Security-Policy": "default-src 'none'; media-src 'self'; sandbox",
                                    "X-Content-Type-Options": "nosniff"})


@router.get("/videos/{video_id}/export")
def export_package(video_id: uuid.UUID, platform: str = "youtube", ctx: Ctx = Depends(get_ctx)):
    """Manual-publishing fallback: video + thumbnail + caption text in one zip."""
    v = _video(ctx, video_id)
    if not v.file_path:
        raise HTTPException(409, "Video not rendered yet")
    cap = ctx.db.scalar(select(Caption).where(Caption.video_id == v.id, Caption.platform == platform))
    kind = "youtube" if platform == "youtube" else "vertical"
    th = ctx.db.scalar(select(Thumbnail).where(Thumbnail.video_id == v.id, Thumbnail.kind == kind))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.write(abs_path(v.file_path), "video.mp4")
        if th:
            z.write(abs_path(th.file_path), "thumbnail.jpg")
        if v.subtitle_path and abs_path(v.subtitle_path).exists():
            z.write(abs_path(v.subtitle_path), "subtitles.srt")
        txt = f"TITLE:\n{cap.title if cap else v.title}\n\nCAPTION / DESCRIPTION:\n{cap.description if cap else ''}\n\n" \
              f"TAGS: {', '.join(cap.tags) if cap else ''}\nHASHTAGS: {' '.join(cap.hashtags) if cap else ''}\n"
        z.writestr("caption.txt", txt)
    buf.seek(0)
    name = f"{platform}-{dt.date.today().isoformat()}-{str(v.id)[:8]}.zip"
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})
