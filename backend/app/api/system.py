from __future__ import annotations

import datetime as dt
import shutil
import uuid
from decimal import Decimal

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..services import billing, queue
from ..core.config import get_settings
from ..db.session import system_session
from ..core.security import encrypt_secret, mask, decrypt_secret
from ..db.models import (AIProvider, Analytics, ApiUsage, AuditLog, Channel, Notification, Organization,
                         PublishingJob, SocialAccount, SystemHeartbeat, Task, Video)
from ..pipeline.media import ffmpeg_available
from ..providers.llm.base import LLMError
from ..providers.llm.claude import CLAUDE_PRICING
from ..providers.llm.ollama import OllamaProvider
from ..providers.tts import engine as tts
from ..providers.tts.catalog import KOKORO_VOICES, all_voices
from ..services.analytics import recommendations
from ..services.common import (DEFAULT_ORG_SETTINGS, audit, day_bounds_utc, dir_size, org_dir, org_settings,
                               org_today, storage_root)
from ..services.oauth import redirect_uri
from ..services.platform import (PLATFORMS, is_platform_admin, org_is_trusted, platform_app, save_platform_app,
                                   strip_server_urls)
from ..services.providers import month_spend
from ..services.scheduling import plan_production
from .deps import Ctx, RateLimiter, admin, editor, get_ctx
from .serialize import row

router = APIRouter(tags=["system"])


def _org(ctx: Ctx) -> Organization:
    return ctx.db.get(Organization, ctx.org_id)


def _worker_status(ctx: Ctx) -> dict:
    hb = ctx.db.get(SystemHeartbeat, "worker")
    if not hb:
        return {"online": False, "last_seen": None}
    age = (dt.datetime.now(dt.UTC) - hb.last_seen).total_seconds()
    return {"online": age < max(180, get_settings().scheduler_tick_seconds * 3), "last_seen": hb.last_seen.isoformat(),
            "busy": sorted(set((hb.info or {}).get("running", {}).values()))}


# ------------------------------------------------------------------------------ dashboard
@router.get("/dashboard")
def dashboard(ctx: Ctx = Depends(get_ctx)):
    org = _org(ctx)
    db = ctx.db
    start, end = day_bounds_utc(org, org_today(org))
    count = lambda q: db.scalar(q) or 0  # noqa: E731
    latest = (select(Analytics.publishing_job_id, func.max(Analytics.id).label("mid"))
              .where(Analytics.scope == "post").group_by(Analytics.publishing_job_id).subquery())
    totals = db.execute(select(func.sum(Analytics.views), func.sum(Analytics.likes), func.sum(Analytics.comments),
                               func.count(Analytics.views)).join(latest, latest.c.mid == Analytics.id)).one()
    acct_latest = (select(Analytics.social_account_id, func.max(Analytics.id).label("mid"))
                   .where(Analytics.scope == "account").group_by(Analytics.social_account_id).subquery())
    followers = db.execute(select(func.sum(Analytics.followers), func.count(Analytics.followers))
                           .join(acct_latest, acct_latest.c.mid == Analytics.id)).one()
    month_start = dt.datetime.now(dt.UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    ai_calls = count(select(func.count()).select_from(ApiUsage).where(ApiUsage.kind == "llm",
                                                                      ApiUsage.created_at >= month_start))
    storage = dir_size(storage_root() / "orgs" / str(ctx.org_id))
    return {
        "organization": {"name": org.name, "timezone": org.timezone, "automation_paused": org.automation_paused,
                         "paused_reason": org.paused_reason},
        "worker": _worker_status(ctx),
        "channels": count(select(func.count()).select_from(Channel)),
        "active_channels": count(select(func.count()).select_from(Channel).where(Channel.is_active.is_(True))),
        "connected_accounts": count(select(func.count()).select_from(SocialAccount).where(SocialAccount.status == "connected")),
        "videos_generated_today": count(select(func.count()).select_from(Video).where(
            Video.created_at >= start, Video.created_at < end, Video.file_path.isnot(None))),
        "videos_published_today": count(select(func.count()).select_from(PublishingJob).where(
            PublishingJob.status == "published", PublishingJob.published_at >= start, PublishingJob.published_at < end)),
        "queue_waiting": count(select(func.count()).select_from(PublishingJob).where(
            PublishingJob.status.in_(("scheduled", "processing", "held", "awaiting_manual")))),
        "production_queue": count(select(func.count()).select_from(Task).where(Task.status.in_(("queued", "running")))),
        "failed_jobs": count(select(func.count()).select_from(PublishingJob).where(PublishingJob.status == "failed")),
        "held_videos": count(select(func.count()).select_from(Video).where(Video.status == "held")),
        "metrics": {"views": totals[0], "likes": totals[1], "comments": totals[2], "posts_with_data": totals[3],
                    "followers": followers[0], "accounts_with_data": followers[1]},
        "ai_calls_month": ai_calls,
        "storage_bytes": storage,
        "paid_spend_month_usd": float(month_spend(db, ctx.org_id)),
        "daily_target": count(select(func.sum(Channel.daily_target)).where(Channel.is_active.is_(True))),
        "daily_limit": org_settings(org)["daily_video_limit"],
    }


# ------------------------------------------------------------------------------ analytics
@router.get("/analytics")
def analytics(platform: str | None = None, channel_id: uuid.UUID | None = None, niche: str | None = None,
              start: dt.date | None = None, end: dt.date | None = None, video_id: uuid.UUID | None = None,
              ctx: Ctx = Depends(get_ctx)):
    org = _org(ctx)
    db = ctx.db
    end = end or org_today(org)
    start = start or end - dt.timedelta(days=30)
    s_utc, _ = day_bounds_utc(org, start)
    _, e_utc = day_bounds_utc(org, end)
    q = (select(Analytics, PublishingJob, Video, Channel)
         .join(PublishingJob, PublishingJob.id == Analytics.publishing_job_id)
         .join(Video, Video.id == PublishingJob.video_id).join(Channel, Channel.id == Video.channel_id)
         .where(Analytics.scope == "post", Analytics.captured_at >= s_utc, Analytics.captured_at < e_utc))
    if platform:
        q = q.where(Analytics.platform == platform)
    if channel_id:
        q = q.where(Video.channel_id == channel_id)
    if niche:
        q = q.where(Channel.niche == niche)
    if video_id:
        q = q.where(Video.id == video_id)
    rows = db.execute(q.order_by(Analytics.captured_at)).all()
    # Daily series = per-post latest snapshot each day, summed (cumulative counters as reported).
    per_day_post: dict = {}
    latest: dict = {}
    tz = org.timezone
    from zoneinfo import ZoneInfo
    zi = ZoneInfo(tz)
    for a, j, v, ch in rows:
        day = a.captured_at.astimezone(zi).date().isoformat()
        per_day_post[(day, j.id)] = a
        latest[j.id] = (a, j, v, ch)
    days: dict = {}
    for (day, _), a in per_day_post.items():
        d = days.setdefault(day, {"date": day, "views": 0, "likes": 0, "comments": 0, "shares": 0, "has": False})
        for k in ("views", "likes", "comments", "shares"):
            if getattr(a, k) is not None:
                d[k] += getattr(a, k)
                d["has"] = True
    series = sorted(days.values(), key=lambda x: x["date"])
    # daily gains from cumulative totals
    prev = None
    for d in series:
        d["views_gain"] = None if prev is None else max(0, d["views"] - prev["views"])
        prev = d
    videos = []
    by_channel: dict = {}
    for a, j, v, ch in latest.values():
        videos.append({"job_id": str(j.id), "video_id": str(v.id), "title": v.title, "platform": j.platform,
                       "channel": ch.name, "url": j.external_url, "published_at": j.published_at.isoformat() if j.published_at else None,
                       "views": a.views, "likes": a.likes, "comments": a.comments, "shares": a.shares,
                       "captured_at": a.captured_at.isoformat()})
        c = by_channel.setdefault(ch.name, {"channel": ch.name, "views": 0, "likes": 0, "posts": 0})
        c["views"] += a.views or 0
        c["likes"] += a.likes or 0
        c["posts"] += 1
    videos.sort(key=lambda x: x["views"] or 0, reverse=True)
    return {"start": start.isoformat(), "end": end.isoformat(), "series": series, "top_videos": videos[:20],
            "channels": sorted(by_channel.values(), key=lambda x: x["views"], reverse=True),
            "has_data": bool(rows)}


@router.post("/analytics/refresh")
def refresh_analytics(ctx: Ctx = Depends(editor)):
    t = Task(org_id=ctx.org_id, kind="collect_analytics", priority=1, idempotency_key=f"analytics-manual:{uuid.uuid4().hex}",
             max_attempts=1)
    ctx.db.add(t)
    return {"queued": True}


@router.get("/analytics/recommendations")
def get_recommendations(ctx: Ctx = Depends(get_ctx)):
    return recommendations(ctx.db, _org(ctx))


# ------------------------------------------------------------------------------ AI providers
class ProviderIn(BaseModel):
    enabled: bool
    config: dict = {}
    secret: str | None = Field(default=None, max_length=500)   # write-only; omitted = keep
    clear_secret: bool = False


def _prov_out(p: AIProvider) -> dict:
    return row(p, exclude={"secret_enc"}, has_secret=bool(p.secret_enc),
               secret_hint=mask(decrypt_secret(p.secret_enc)) if p.secret_enc else None)


@router.get("/providers")
def list_providers(ctx: Ctx = Depends(get_ctx)):
    from ..services.bootstrap import ensure_default_providers
    ensure_default_providers(ctx.db, _org(ctx))  # adds providers introduced by updates (e.g. Kokoro) to existing orgs
    ctx.db.flush()
    trusted = org_is_trusted(ctx.db, ctx.org_id)
    out = []
    for p in ctx.db.scalars(select(AIProvider).where(AIProvider.kind != "platform")
                            .order_by(AIProvider.kind, AIProvider.priority)):
        o = _prov_out(p)
        if not trusted:
            o["config"] = strip_server_urls(o.get("config") or {})
        o["server_managed"] = not trusted
        out.append(o)
    return out


@router.put("/providers/{provider_id}")
def update_provider(provider_id: uuid.UUID, body: ProviderIn, ctx: Ctx = Depends(admin)):
    p = ctx.db.get(AIProvider, provider_id)
    if not p:
        raise HTTPException(404, "Provider not found")
    st = org_settings(_org(ctx))
    if body.enabled and p.is_paid and st["zero_paid_mode"]:
        raise HTTPException(409, "Zero-paid mode is on. Turn it off in Budget Management before enabling a paid provider.")
    safe_cfg = {k: v for k, v in body.config.items() if k not in ("api_key", "secret", "client_secret")}
    if not org_is_trusted(ctx.db, ctx.org_id):
        # Server addresses are platform-wide: a customer must never make the server call an address of
        # their choosing (SSRF into the database, cloud metadata, other containers).
        safe_cfg = strip_server_urls(safe_cfg)
    p.enabled, p.config = body.enabled, {**(p.config or {}), **safe_cfg}
    if body.clear_secret:
        p.secret_enc = None
    elif body.secret:
        p.secret_enc = encrypt_secret(body.secret.strip())
    audit(ctx.db, ctx.org_id, "provider.update", user_id=ctx.user_id, entity="ai_provider", entity_id=p.id,
          detail={"name": p.name, "enabled": p.enabled})
    out = _prov_out(p)
    if not org_is_trusted(ctx.db, ctx.org_id):
        out["config"] = strip_server_urls(out.get("config") or {})
    return out


@router.post("/providers/{provider_id}/test")
def test_provider(provider_id: uuid.UUID, ctx: Ctx = Depends(admin)):
    p = ctx.db.get(AIProvider, provider_id)
    if not p:
        raise HTTPException(404, "Provider not found")
    try:
        trusted = org_is_trusted(ctx.db, ctx.org_id)
        cfg_url = (p.config or {}).get("url") if trusted else None
        if p.name == "ollama":
            models = OllamaProvider(cfg_url or get_settings().ollama_url, p.config.get("model", "")).list_models()
            ok = (p.config.get("model") or get_settings().ollama_model) in models
            return {"ok": ok, "models": models, "message": "Model installed" if ok else
                    f"Ollama is running but '{p.config.get('model')}' is not pulled. Run: ollama pull {p.config.get('model')}"}
        if p.name == "pexels":
            r = httpx.get("https://api.pexels.com/v1/search", params={"query": "city", "per_page": 1},
                          headers={"Authorization": decrypt_secret(p.secret_enc) or ""}, timeout=15)
            return {"ok": r.status_code == 200, "message": f"HTTP {r.status_code}",
                    "remaining": r.headers.get("X-Ratelimit-Remaining")}
        if p.name == "pixabay":
            r = httpx.get("https://pixabay.com/api/", params={"key": decrypt_secret(p.secret_enc) or "", "q": "city",
                                                             "per_page": 3}, timeout=15)
            return {"ok": r.status_code == 200, "message": f"HTTP {r.status_code}"}
        if p.name == "local_sd":
            if not trusted:
                return {"ok": False, "message": "Image generation servers are managed by the platform administrator"}
            r = httpx.get(f"{(cfg_url or '').rstrip('/')}/sdapi/v1/sd-models", timeout=10)
            return {"ok": r.status_code == 200, "message": f"HTTP {r.status_code}"}
        if p.name == "claude":
            import anthropic
            m = anthropic.Anthropic(api_key=decrypt_secret(p.secret_enc) or "").models.retrieve(
                p.config.get("model", "claude-opus-5-5"))
            return {"ok": True, "message": f"Key valid, model {m.id} available (no tokens used)"}
        if p.name == "kokoro":
            st_ = tts.kokoro_status()
            return {"ok": st_["state"] == "installed",
                    "message": "Kokoro voices ready" if st_["state"] == "installed"
                    else f"Kokoro not ready ({st_['state']}). Click Download Kokoro voices."}
        if p.name == "piper":
            return {"ok": True, "message": f"{len(tts.installed_piper_voices())} Piper voice(s) installed"}
        if p.name == "espeak":
            return {"ok": tts.espeak_available(), "message": "espeak-ng found" if tts.espeak_available() else "espeak-ng missing"}
    except (httpx.HTTPError, LLMError, Exception) as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc)[:300]}
    return {"ok": False, "message": "No test available"}


@router.get("/providers/claude/pricing")
def claude_pricing():
    return {k: {"input_per_mtok": v[0], "output_per_mtok": v[1]} for k, v in CLAUDE_PRICING.items()}


# ------------------------------------------------------------------------------ voices
preview_limiter = RateLimiter(limit=20, window_sec=600)


def platform_owner(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    """Actions that change the shared server (downloads into the common voice folder)."""
    if not is_platform_admin(ctx.db, ctx.user_id):
        raise HTTPException(403, "Only the platform administrator can install voices on the server")
    return ctx


@router.get("/voices")
def voices(ctx: Ctx = Depends(get_ctx)):
    installed = set(tts.installed_piper_voices())
    kokoro = tts.kokoro_installed()
    ack = org_settings(_org(ctx)).get("acknowledged_voices", [])
    out = []
    for vid, v in all_voices().items():
        inst = {"piper": vid in installed, "kokoro": kokoro}.get(v["engine"], tts.espeak_available())
        out.append({"id": vid, **v, "installed": inst, "acknowledged": vid in ack})
    return out


@router.get("/voices/engines/kokoro")
def kokoro_status(ctx: Ctx = Depends(get_ctx)):
    return tts.kokoro_status()


@router.post("/voices/engines/kokoro/download")
def kokoro_download(ctx: Ctx = Depends(platform_owner)):
    """Starts the one-time ~350 MB download in the background; poll GET /voices/engines/kokoro."""
    started = tts.start_kokoro_download()
    audit(ctx.db, ctx.org_id, "voice.kokoro_download", user_id=ctx.user_id, entity="voice", entity_id="kokoro",
          detail={"started": started})
    return {"started": started, **tts.kokoro_status()}


@router.post("/voices/{voice_id}/download")
def download_voice(voice_id: str, ctx: Ctx = Depends(platform_owner)):
    if voice_id in KOKORO_VOICES:
        return {"ok": True, "started": tts.start_kokoro_download(), **tts.kokoro_status()}
    try:
        tts.download_piper_voice(voice_id)
    except (tts.TTSError, httpx.HTTPError) as exc:
        raise HTTPException(502, f"Download failed: {exc}")
    return {"ok": True}


class AckIn(BaseModel):
    acknowledged: bool


@router.post("/voices/{voice_id}/acknowledge")
def acknowledge_voice(voice_id: str, body: AckIn, ctx: Ctx = Depends(admin)):
    v = all_voices().get(voice_id)
    if not v or v["commercial"] == "no":
        raise HTTPException(409, "This voice cannot be used commercially")
    org = _org(ctx)
    ack = set(org_settings(org).get("acknowledged_voices", []))
    ack.add(voice_id) if body.acknowledged else ack.discard(voice_id)
    org.settings = {**org.settings, "acknowledged_voices": sorted(ack)}
    audit(ctx.db, ctx.org_id, "voice.licence_ack", user_id=ctx.user_id, entity="voice", entity_id=voice_id,
          detail={"acknowledged": body.acknowledged, "license": v["license"]})
    return {"ok": True}


@router.post("/voices/preview")
def preview_voice(body: dict, ctx: Ctx = Depends(get_ctx)):
    preview_limiter.check(f"preview:{ctx.user_id}")
    from fastapi.responses import FileResponse
    vid, text = str(body.get("voice_id", "")), str(body.get("text", "Hello! This is a voice preview."))[:300]
    out = org_dir(ctx.org_id, "previews") / f"{uuid.uuid4().hex}.wav"
    try:
        tts.synthesize(text, vid, out, float(body.get("speed", 1.0)))
    except tts.TTSError as exc:
        raise HTTPException(422, str(exc))
    from starlette.background import BackgroundTask
    return FileResponse(out, media_type="audio/wav", background=BackgroundTask(out.unlink, missing_ok=True))


# ------------------------------------------------------------------------------ platform app credentials
class PlatformIn(BaseModel):
    client_id: str = Field(default="", max_length=300)
    client_secret: str | None = Field(default=None, max_length=300)


@router.get("/platform-config")
def platform_config(ctx: Ctx = Depends(get_ctx)):
    """Platform-wide developer apps. Everyone sees whether a platform is ready; only the platform owner
    sees the client id and can change it."""
    owner = is_platform_admin(ctx.db, ctx.user_id)
    out = {}
    for name in PLATFORMS:
        app_ = platform_app(name)
        out[name] = {"configured": app_.configured, "source": app_.source, "editable": owner,
                     "client_id": app_.client_id if owner else "", "has_secret": owner and app_.configured,
                     "from_env": app_.source == "env", "redirect_uri": redirect_uri(name)}
    return out


@router.put("/platform-config/{name}")
def set_platform_config(name: str, body: PlatformIn, ctx: Ctx = Depends(get_ctx)):
    if not is_platform_admin(ctx.db, ctx.user_id):
        raise HTTPException(403, "Only the platform administrator can change platform app keys")
    if name not in PLATFORMS:
        raise HTTPException(404, "Unknown platform")
    app_ = save_platform_app(name, body.client_id, body.client_secret)
    audit(ctx.db, ctx.org_id, "platform.config", user_id=ctx.user_id, entity="platform", entity_id=name)
    return {"ok": True, "enabled": app_.configured}


# ------------------------------------------------------------------------------ budget
@router.get("/budget")
def budget(ctx: Ctx = Depends(get_ctx)):
    org = _org(ctx)
    st = org_settings(org)
    month_start = dt.datetime.now(dt.UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = ctx.db.execute(select(ApiUsage.provider, ApiUsage.kind, func.count(), func.sum(ApiUsage.tokens_in),
                                 func.sum(ApiUsage.tokens_out), func.sum(ApiUsage.seconds), func.sum(ApiUsage.bytes),
                                 func.sum(ApiUsage.est_cost_usd))
                          .where(ApiUsage.created_at >= month_start).group_by(ApiUsage.provider, ApiUsage.kind)).all()
    spend = month_spend(ctx.db, ctx.org_id)
    today = org_today(org)
    from ..services.scheduling import month_video_count, videos_counted
    return {
        "settings": {k: st[k] for k in ("zero_paid_mode", "daily_video_limit", "monthly_video_limit", "monthly_budget_usd",
                                         "budget_warning_pct", "max_render_minutes_per_day", "storage_limit_gb")},
        "month_spend_usd": float(spend),
        "budget_used_pct": float(spend / Decimal(str(st["monthly_budget_usd"])) * 100) if st["monthly_budget_usd"] else None,
        "videos_today": videos_counted(ctx.db, org, today), "videos_month": month_video_count(ctx.db, org, today),
        "storage_bytes": dir_size(storage_root() / "orgs" / str(ctx.org_id)),
        "disk_free_bytes": shutil.disk_usage(storage_root()).free,
        "usage": [{"provider": r[0], "kind": r[1], "calls": r[2], "tokens_in": r[3], "tokens_out": r[4],
                   "seconds": float(r[5]) if r[5] is not None else None, "bytes": r[6],
                   "cost_usd": float(r[7] or 0)} for r in rows],
        "paid_providers_enabled": [p.name for p in ctx.db.scalars(select(AIProvider).where(
            AIProvider.is_paid.is_(True), AIProvider.enabled.is_(True)))],
    }


class BudgetIn(BaseModel):
    zero_paid_mode: bool
    daily_video_limit: int = Field(ge=0, le=500)
    monthly_video_limit: int = Field(ge=0, le=15000)
    monthly_budget_usd: float = Field(ge=0, le=100000)
    budget_warning_pct: int = Field(ge=10, le=100)
    max_render_minutes_per_day: int = Field(ge=0, le=1440)
    storage_limit_gb: int = Field(ge=1, le=10000)


@router.put("/budget")
def set_budget(body: BudgetIn, ctx: Ctx = Depends(admin)):
    org = _org(ctx)
    org.settings = {**org_settings(org), **body.model_dump()}
    if body.zero_paid_mode:  # switching zero-paid mode on disables every paid provider immediately
        for p in ctx.db.scalars(select(AIProvider).where(AIProvider.is_paid.is_(True))):
            p.enabled = False
    audit(ctx.db, ctx.org_id, "budget.update", user_id=ctx.user_id, detail=body.model_dump())
    return budget(ctx)


# ------------------------------------------------------------------------------ notifications
@router.get("/notifications")
def notifications(unread: bool = False, ctx: Ctx = Depends(get_ctx)):
    q = select(Notification).order_by(Notification.created_at.desc()).limit(200)
    if unread:
        q = q.where(Notification.read_at.is_(None))
    items = [row(n) for n in ctx.db.scalars(q)]
    count = ctx.db.scalar(select(func.count()).select_from(Notification).where(Notification.read_at.is_(None)))
    return {"items": items, "unread": count}


@router.post("/notifications/read")
def mark_read(body: dict, ctx: Ctx = Depends(get_ctx)):
    ids = body.get("ids")
    q = select(Notification).where(Notification.read_at.is_(None))
    if ids:
        q = q.where(Notification.id.in_([uuid.UUID(i) for i in ids]))
    now = dt.datetime.now(dt.UTC)
    for n in ctx.db.scalars(q):
        n.read_at = now
    return {"ok": True}


# ------------------------------------------------------------------------------ system settings & control
class OrgSettingsIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    timezone: str = Field(default="Asia/Riyadh")
    default_llm: str = Field(default="ollama", pattern="^(ollama|claude)$")
    production_start_time: str = Field(default="06:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    auto_publish: bool = True
    analytics_refresh_hours: int = Field(default=6, ge=1, le=72)


@router.get("/settings")
def get_org_settings(ctx: Ctx = Depends(get_ctx)):
    org = _org(ctx)
    st = org_settings(org)
    return {"name": org.name, "timezone": org.timezone, **{k: st[k] for k in
            ("default_llm", "production_start_time", "auto_publish", "analytics_refresh_hours")},
            "automation_paused": org.automation_paused, "paused_reason": org.paused_reason,
            "defaults": DEFAULT_ORG_SETTINGS}


@router.put("/settings")
def put_org_settings(body: OrgSettingsIn, ctx: Ctx = Depends(admin)):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        ZoneInfo(body.timezone)
    except ZoneInfoNotFoundError:
        raise HTTPException(422, "Unknown timezone")
    org = _org(ctx)
    if body.auto_publish and not org_settings(org).get("auto_publish"):
        billing.require_feature(ctx.db, ctx.org_id, "auto_publishing")
    org.name, org.timezone = body.name, body.timezone
    org.settings = {**org_settings(org), **body.model_dump(exclude={"name", "timezone"})}
    audit(ctx.db, ctx.org_id, "settings.update", user_id=ctx.user_id, detail=body.model_dump())
    return get_org_settings(ctx)


class PauseIn(BaseModel):
    paused: bool
    reason: str = Field(default="", max_length=300)


@router.post("/automation/pause")
def pause(body: PauseIn, ctx: Ctx = Depends(editor)):
    """Emergency stop: the worker stops starting renders and uploads for this organization immediately."""
    org = _org(ctx)
    org.automation_paused = body.paused
    org.paused_reason = body.reason or ("Emergency stop" if body.paused else None)
    audit(ctx.db, ctx.org_id, "automation.pause" if body.paused else "automation.resume", user_id=ctx.user_id,
          detail={"reason": body.reason})
    return {"automation_paused": org.automation_paused, "paused_reason": org.paused_reason}


class RunIn(BaseModel):
    channel_id: uuid.UUID | None = None


@router.post("/automation/run-now")
def run_now(body: RunIn, ctx: Ctx = Depends(editor)):
    """Queue today's remaining quota immediately (ignores the daily start time, respects limits)."""
    org = _org(ctx)
    if org.automation_paused:
        raise HTTPException(409, "Automation is paused")
    tasks = plan_production(ctx.db, org, force=True, channel_id=body.channel_id)
    return {"queued": len(tasks)}


@router.get("/tasks")
def tasks(ctx: Ctx = Depends(get_ctx)):
    """This workspace's background tasks, with each waiting task's place in the shared line."""
    items = ctx.db.scalars(select(Task).order_by(Task.created_at.desc()).limit(100)).all()
    pos: dict = {}
    if any(t.status == "queued" for t in items):
        with system_session() as s:          # the line is shared by all workspaces; only positions leave here
            pos = {**queue.positions(s, "heavy"), **queue.positions(s, "light")}
    now = dt.datetime.now(dt.UTC)
    return [row(t, exclude={"payload", "locked_by"}, label=queue.LABELS.get(t.kind, t.kind), lane=queue.lane_of(t.kind),
                position=pos.get(t.id), waiting_until=t.run_at.isoformat() if t.status == "queued" and t.run_at > now else None,
                error=(t.last_error or "").split("\n")[0][:300] or None)
            for t in items]


def _task(ctx: Ctx, task_id: uuid.UUID) -> Task:
    t = ctx.db.get(Task, task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    return t


@router.post("/tasks/{task_id}/retry")
def retry_task(task_id: uuid.UUID, ctx: Ctx = Depends(editor)):
    t = _task(ctx, task_id)
    if t.kind == "produce_video":
        billing.check(ctx.db, ctx.org_id, "videos")
    try:
        queue.retry(t)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    audit(ctx.db, ctx.org_id, "task.retry", user_id=ctx.user_id, entity="task", entity_id=t.id)
    return row(t, exclude={"payload", "locked_by"})


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: uuid.UUID, ctx: Ctx = Depends(editor)):
    t = _task(ctx, task_id)
    try:
        queue.cancel(t)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    audit(ctx.db, ctx.org_id, "task.cancel", user_id=ctx.user_id, entity="task", entity_id=t.id)
    return row(t, exclude={"payload", "locked_by"})


@router.get("/health")
def health(ctx: Ctx = Depends(get_ctx)):
    st = get_settings()
    org = _org(ctx)
    ollama_row = ctx.db.scalar(select(AIProvider).where(AIProvider.kind == "llm", AIProvider.name == "ollama"))
    url = (ollama_row.config or {}).get("url") if ollama_row and org_is_trusted(ctx.db, ctx.org_id) else None
    try:
        models = OllamaProvider(url or st.ollama_url, "").list_models()
        ollama = {"ok": True, "models": models}
    except LLMError as exc:
        ollama = {"ok": False, "error": str(exc)}
    out = {"database": True, "ffmpeg": ffmpeg_available(), "espeak": tts.espeak_available(),
           "piper_voices": tts.installed_piper_voices(), "kokoro": tts.kokoro_status(), "ollama": ollama,
           "worker": _worker_status(ctx), "kill_switch": st.global_kill_switch,
           "automation_paused": org.automation_paused}
    if is_platform_admin(ctx.db, ctx.user_id):  # server details only for the platform administrator
        out.update(storage_dir=str(storage_root()), disk_free_bytes=shutil.disk_usage(storage_root()).free)
    return out


@router.get("/audit-logs")
def audit_logs(ctx: Ctx = Depends(admin)):
    return [row(a) for a in ctx.db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(300))]


# ------------------------------------------------------------------------------ music library
def _music_path(ctx: Ctx, name: str):
    d = org_dir(ctx.org_id, "music").resolve()
    p = (d / name).resolve()
    if p.parent != d or name.startswith(".") or not name.lower().endswith((".mp3", ".wav", ".m4a", ".ogg")):
        raise HTTPException(400, "Invalid track name (use mp3, wav, m4a or ogg)")
    return p


@router.get("/music")
def list_music(ctx: Ctx = Depends(get_ctx)):
    d = org_dir(ctx.org_id, "music")
    return [{"name": p.name, "bytes": p.stat().st_size} for p in sorted(d.iterdir()) if p.is_file()]


@router.post("/music")
async def upload_music(file: UploadFile = File(...), ctx: Ctx = Depends(editor)):
    name = (file.filename or "track").replace("/", "_").replace("\\", "_").lstrip(".")
    dest = _music_path(ctx, name)
    data = await file.read()
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(413, "Max 50 MB")
    dest.write_bytes(data)
    audit(ctx.db, ctx.org_id, "music.upload", user_id=ctx.user_id, detail={"name": name})
    return {"ok": True}


@router.delete("/music/{name}")
def delete_music(name: str, ctx: Ctx = Depends(editor)):
    _music_path(ctx, name).unlink(missing_ok=True)
    return {"ok": True}
