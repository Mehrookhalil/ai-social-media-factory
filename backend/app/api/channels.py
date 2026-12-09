from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from ..services import billing
from ..db.models import (Channel, ChannelSettings, ChannelSocialAccount, PublishingJob, SocialAccount, Video)
from ..providers.tts.catalog import DEFAULT_VOICE_BY_LANG
from ..services.common import audit, org_dir, rel
from ..pipeline import templates as video_templates
from ..services.niches import NICHES
from ..services.platform import org_is_trusted
from ..services.providers import get_provider_row
from ..services.scheduling import DEFAULT_SCHEDULE
from .deps import Ctx, editor, get_ctx
from .serialize import row

router = APIRouter(prefix="/channels", tags=["channels"])
HEX = r"^#[0-9A-Fa-f]{6}$"


class BrandIn(BaseModel):
    primary_color: str = Field(default="#6D28D9", pattern=HEX)
    secondary_color: str = Field(default="#0F172A", pattern=HEX)
    accent_color: str = Field(default="#FACC15", pattern=HEX)
    tagline: str = Field(default="", max_length=120)


class VoiceIn(BaseModel):
    voice_id: str | None = None
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


class ChannelIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    niche: str = Field(min_length=1, max_length=80)
    sub_niche: str = Field(default="", max_length=80)
    country: str = Field(default="", pattern=r"^([A-Z]{2})?$")
    tone: str = Field(default="", max_length=60)
    description: str = Field(default="", max_length=2000)
    target_audience: str = Field(default="", max_length=500)
    language: str = Field(default="en", pattern=r"^[a-z]{2}$")
    brand: BrandIn = BrandIn()
    default_voice: VoiceIn = VoiceIn()
    video_style: str = Field(default="faceless", pattern="^(faceless|animated|realistic|doodle|fitness3d)$")
    content_strategy: str = Field(default="", max_length=4000)
    daily_target: int = Field(default=1, ge=0, le=100)
    is_active: bool = True


class SettingsIn(BaseModel):
    duration_min_sec: int = Field(default=30, ge=5, le=1800)
    duration_max_sec: int = Field(default=60, ge=5, le=1800)
    aspect_ratio: str = Field(default="9:16", pattern=r"^(9:16|16:9|1:1)$")
    publish_schedule: dict[str, list[str]] = {}
    publish_days: list[int] = [0, 1, 2, 3, 4, 5, 6]
    default_hashtags: list[str] = []
    disclaimer: str = Field(default="", max_length=1000)
    cta: str = Field(default="", max_length=300)
    rss_sources: list[str] = []
    music_enabled: bool = True
    subtitles_enabled: bool = True
    subtitle_style: dict = {}
    thumbnail_template: str = Field(default="bold", pattern="^(bold|split|minimal|headline|cartoon|fitness3d)$")
    llm_provider: str | None = None
    auto_publish: bool = True
    require_review: bool = False

    @field_validator("publish_schedule")
    @classmethod
    def _sched(cls, v):
        import re
        for platform, times in v.items():
            if platform not in ("youtube", "tiktok", "facebook", "instagram"):
                raise ValueError(f"unknown platform {platform}")
            for t in times:
                if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", t):
                    raise ValueError(f"bad time {t}, use HH:MM")
        return v

    @field_validator("rss_sources")
    @classmethod
    def _rss(cls, v):
        for u in v:
            if not u.startswith(("http://", "https://")):
                raise ValueError("RSS sources must be http(s) URLs")
        return v[:20]


def _get(ctx: Ctx, channel_id: uuid.UUID) -> Channel:
    ch = ctx.db.get(Channel, channel_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


def _out(ctx: Ctx, ch: Channel) -> dict:
    cs = ctx.db.get(ChannelSettings, ch.id)
    links = ctx.db.scalars(select(ChannelSocialAccount).where(ChannelSocialAccount.channel_id == ch.id)).all()
    accounts = {a.id: a for a in ctx.db.scalars(select(SocialAccount).where(
        SocialAccount.id.in_([l.social_account_id for l in links])))} if links else {}
    stats = ctx.db.execute(select(Video.status, func.count()).where(Video.channel_id == ch.id)
                           .group_by(Video.status)).all()
    return row(ch, settings=row(cs) if cs else None,
               accounts=[{"id": str(l.social_account_id), "enabled": l.enabled,
                          "platform": accounts[l.social_account_id].platform,
                          "name": accounts[l.social_account_id].name,
                          "status": accounts[l.social_account_id].status} for l in links if l.social_account_id in accounts],
               video_counts={k: v for k, v in stats})


@router.get("/niches")
def niches():
    return list(NICHES)


@router.get("")
def list_channels(ctx: Ctx = Depends(get_ctx)):
    return [_out(ctx, c) for c in ctx.db.scalars(select(Channel).order_by(Channel.created_at))]


@router.post("")
def create_channel(body: ChannelIn, ctx: Ctx = Depends(editor)):
    billing.check(ctx.db, ctx.org_id, "channels")
    if ctx.db.scalar(select(Channel.id).where(Channel.name == body.name)):
        raise HTTPException(409, "A channel with this name already exists")
    data = body.model_dump()
    if not data["default_voice"].get("voice_id"):
        data["default_voice"]["voice_id"] = DEFAULT_VOICE_BY_LANG.get(body.language, f"espeak:{body.language}")
    ch = Channel(org_id=ctx.org_id, **data)
    ctx.db.add(ch)
    ctx.db.flush()
    ctx.db.add(ChannelSettings(channel_id=ch.id, org_id=ctx.org_id, publish_schedule=DEFAULT_SCHEDULE,
                               disclaimer=""))
    audit(ctx.db, ctx.org_id, "channel.create", user_id=ctx.user_id, entity="channel", entity_id=ch.id)
    ctx.db.flush()
    return _out(ctx, ch)


@router.get("/{channel_id}")
def get_channel(channel_id: uuid.UUID, ctx: Ctx = Depends(get_ctx)):
    return _out(ctx, _get(ctx, channel_id))


@router.put("/{channel_id}")
def update_channel(channel_id: uuid.UUID, body: ChannelIn, ctx: Ctx = Depends(editor)):
    ch = _get(ctx, channel_id)
    data = body.model_dump()
    data["brand"] = {**(ch.brand or {}), **data["brand"]}  # keep logo_path
    for k, v in data.items():
        setattr(ch, k, v)
    if video_templates.get(ch.video_template).get("mode") not in (None, ch.video_style):
        ch.video_template = ""
    audit(ctx.db, ctx.org_id, "channel.update", user_id=ctx.user_id, entity="channel", entity_id=ch.id)
    ctx.db.flush()
    return _out(ctx, ch)


class StyleIn(BaseModel):
    video_style: str = Field(pattern="^(faceless|animated|realistic|doodle|fitness3d)$")


@router.put("/{channel_id}/style")
def update_style(channel_id: uuid.UUID, body: StyleIn, ctx: Ctx = Depends(editor)):
    """Quick style switch (used by the AI Content Generator). The whiteboard style also turns on the
    matching cartoon thumbnail."""
    ch = _get(ctx, channel_id)
    ch.video_style = body.video_style
    if video_templates.get(ch.video_template).get("mode") != body.video_style:
        ch.video_template = ""  # a different engine than the template's: the template no longer applies
    cs = ctx.db.get(ChannelSettings, channel_id)
    if cs and body.video_style == "doodle":
        cs.thumbnail_template = "cartoon"
    if cs and body.video_style == "fitness3d":
        cs.thumbnail_template = "fitness3d"
    audit(ctx.db, ctx.org_id, "channel.style", user_id=ctx.user_id, entity="channel", entity_id=ch.id)
    ctx.db.flush()
    return _out(ctx, ch)


# The look of the Bodyscribe sample videos: hand-drawn pencil sketches on cream paper, 16:9 YouTube
# length (3-5 min, chaptered), cartoon thumbnail, and the same male narrator (Kokoro "Michael").
PRESETS = {
    "pencil_sketch": {"video_style": "doodle", "aspect_ratio": "16:9", "duration_min_sec": 180,
                      "duration_max_sec": 300, "thumbnail_template": "cartoon", "voice_id": "kokoro:am_michael",
                      "template": "health_explainer"},
    # 3D workout mannequin (like the faceless 3D fitness Shorts): 9:16, 30-60 s, punchy male narrator
    "fitness_3d": {"video_style": "fitness3d", "aspect_ratio": "9:16", "duration_min_sec": 30,
                   "duration_max_sec": 60, "thumbnail_template": "fitness3d", "voice_id": "kokoro:am_michael",
                   "template": "fitness_3d_short"},
    "fitness_3d_long": {"video_style": "fitness3d", "aspect_ratio": "16:9", "duration_min_sec": 240,
                        "duration_max_sec": 480, "thumbnail_template": "fitness3d", "voice_id": "kokoro:am_michael",
                        "template": "fitness_3d_long"},
}


def _has_image_generator(ctx: Ctx) -> bool:
    row = get_provider_row(ctx.db, ctx.org_id, "image", "local_sd")
    return bool(row and row.enabled and org_is_trusted(ctx.db, ctx.org_id))


@router.get("/templates/list")
def list_templates(ctx: Ctx = Depends(get_ctx)):
    """Reusable video templates (cinematic documentary, news style, podcast style, ...)."""
    gen = _has_image_generator(ctx)
    return [video_templates.public(k, gen) for k in video_templates.TEMPLATES]


class TemplateIn(BaseModel):
    template: str = Field(max_length=40)
    keep_length: bool = False


@router.put("/{channel_id}/template")
def apply_template(channel_id: uuid.UUID, body: TemplateIn, ctx: Ctx = Depends(editor)):
    """Switch a channel to a video template: engine, format, length, thumbnail and the template's look."""
    ch = _get(ctx, channel_id)
    if body.template not in video_templates.TEMPLATES:
        raise HTTPException(404, "Unknown template")
    ok, reason = video_templates.availability(body.template, _has_image_generator(ctx))
    if not ok:
        raise HTTPException(409, reason)
    t = video_templates.TEMPLATES[body.template]
    cs = ctx.db.get(ChannelSettings, channel_id)
    ch.video_template, ch.video_style = body.template, t["mode"]
    cs.aspect_ratio, cs.thumbnail_template = t["aspect"], t["thumbnail"]
    if not body.keep_length:
        cs.duration_min_sec, cs.duration_max_sec = t["duration"]
    audit(ctx.db, ctx.org_id, "channel.template", user_id=ctx.user_id, entity="channel", entity_id=ch.id,
          detail={"template": body.template})
    ctx.db.flush()
    return _out(ctx, ch)


class PresetIn(BaseModel):
    preset: str = Field(pattern="^(pencil_sketch|fitness_3d|fitness_3d_long)$")
    keep_voice: bool = False


@router.put("/{channel_id}/preset")
def apply_preset(channel_id: uuid.UUID, body: PresetIn, ctx: Ctx = Depends(editor)):
    """One click: switch a channel to a complete look (style, format, length, thumbnail, voice)."""
    ch = _get(ctx, channel_id)
    p = PRESETS[body.preset]
    cs = ctx.db.get(ChannelSettings, channel_id)
    ch.video_style = p["video_style"]
    ch.video_template = p["template"]
    if not body.keep_voice:
        ch.default_voice = {**(ch.default_voice or {}), "voice_id": p["voice_id"]}
    cs.aspect_ratio, cs.thumbnail_template = p["aspect_ratio"], p["thumbnail_template"]
    cs.duration_min_sec, cs.duration_max_sec = p["duration_min_sec"], p["duration_max_sec"]
    audit(ctx.db, ctx.org_id, "channel.preset", user_id=ctx.user_id, entity="channel", entity_id=ch.id,
          detail={"preset": body.preset})
    ctx.db.flush()
    return _out(ctx, ch)


@router.put("/{channel_id}/settings")
def update_settings(channel_id: uuid.UUID, body: SettingsIn, ctx: Ctx = Depends(editor)):
    _get(ctx, channel_id)
    if body.duration_min_sec > body.duration_max_sec:
        raise HTTPException(422, "Minimum duration must not exceed maximum")
    cs = ctx.db.get(ChannelSettings, channel_id)
    for k, v in body.model_dump().items():
        setattr(cs, k, v)
    audit(ctx.db, ctx.org_id, "channel.settings", user_id=ctx.user_id, entity="channel", entity_id=channel_id)
    return row(cs)


@router.delete("/{channel_id}")
def delete_channel(channel_id: uuid.UUID, ctx: Ctx = Depends(editor)):
    ch = _get(ctx, channel_id)
    ctx.require("admin")
    audit(ctx.db, ctx.org_id, "channel.delete", user_id=ctx.user_id, entity="channel", entity_id=ch.id,
          detail={"name": ch.name})
    ctx.db.delete(ch)
    return {"ok": True}


class LinkIn(BaseModel):
    social_account_ids: list[uuid.UUID]


@router.put("/{channel_id}/accounts")
def link_accounts(channel_id: uuid.UUID, body: LinkIn, ctx: Ctx = Depends(editor)):
    _get(ctx, channel_id)
    valid = set(ctx.db.scalars(select(SocialAccount.id).where(SocialAccount.id.in_(body.social_account_ids))))
    for l in ctx.db.scalars(select(ChannelSocialAccount).where(ChannelSocialAccount.channel_id == channel_id)):
        if l.social_account_id not in valid:
            ctx.db.delete(l)
    existing = set(ctx.db.scalars(select(ChannelSocialAccount.social_account_id)
                                  .where(ChannelSocialAccount.channel_id == channel_id)))
    for aid in valid - existing:
        ctx.db.add(ChannelSocialAccount(channel_id=channel_id, social_account_id=aid, org_id=ctx.org_id))
    ctx.db.flush()
    return _out(ctx, _get(ctx, channel_id))


@router.post("/{channel_id}/logo")
async def upload_logo(channel_id: uuid.UUID, file: UploadFile = File(...), ctx: Ctx = Depends(editor)):
    ch = _get(ctx, channel_id)
    data = await file.read()
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "Logo must be under 5 MB")
    try:
        import io
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise HTTPException(400, "Unsupported image file")
    img = img.convert("RGBA")
    img.thumbnail((800, 800))
    dest = org_dir(ctx.org_id, "brand") / f"{ch.id}.png"
    img.save(dest, "PNG")
    ch.brand = {**(ch.brand or {}), "logo_path": rel(dest)}
    return _out(ctx, ch)


@router.get("/{channel_id}/history")
def channel_history(channel_id: uuid.UUID, ctx: Ctx = Depends(get_ctx), limit: int = 100):
    _get(ctx, channel_id)
    vids = ctx.db.scalars(select(Video).where(Video.channel_id == channel_id).order_by(Video.created_at.desc())
                          .limit(min(limit, 500))).all()
    jobs = ctx.db.scalars(select(PublishingJob).where(PublishingJob.video_id.in_([v.id for v in vids]))).all() if vids else []
    by_v: dict = {}
    for j in jobs:
        by_v.setdefault(j.video_id, []).append({"platform": j.platform, "status": j.status, "url": j.external_url,
                                                "scheduled_at": j.scheduled_at.isoformat()})
    return [row(v, exclude={"qc", "attributions"}, jobs=by_v.get(v.id, [])) for v in vids]
