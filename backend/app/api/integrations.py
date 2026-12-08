"""Integration status page, platform approval flags (platform administrator) and the TikTok webhook."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select, text

from ..db.models import PublishingJob, SocialAccount
from ..db.session import system_session
from ..services import integrations
from ..services.common import audit, notify
from ..services.platform import platform_app
from ..services.scheduling import history
from .billing import platform_admin
from .deps import Ctx, RateLimiter, get_ctx

log = logging.getLogger("factory.integrations")
router = APIRouter(tags=["integrations"])
webhook_limiter = RateLimiter(limit=300, window_sec=60)
SIGNATURE_TOLERANCE_SEC = 300


@router.get("/integrations")
def integration_status(ctx: Ctx = Depends(get_ctx)):
    return integrations.overview(ctx.db)


class ApprovalsIn(BaseModel):
    google_verified: bool | None = None
    meta_app_review: bool | None = None
    tiktok_audited: bool | None = None


@router.get("/admin/integrations/approvals")
def get_approvals(ctx: Ctx = Depends(platform_admin)):
    return {"values": integrations.approvals(), "approvals": integrations.APPROVALS}


@router.put("/admin/integrations/approvals")
def put_approvals(body: ApprovalsIn, ctx: Ctx = Depends(platform_admin)):
    values = integrations.save_approvals(body.model_dump(exclude_none=True))
    audit(ctx.db, ctx.org_id, "admin.integration_approvals", user_id=ctx.user_id, detail=values)
    return {"values": values, "approvals": integrations.APPROVALS}


def verify_tiktok_signature(header: str | None, raw: bytes, secret: str, now: float | None = None) -> bool:
    """TikTok-Signature: t=<unix>,s=<hex HMAC-SHA256 of "<t>.<raw body>" keyed with the client secret>."""
    if not header or not secret:
        return False
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    t, sig = parts.get("t", ""), parts.get("s", "")
    if not t.isdigit() or not sig:
        return False
    if abs((now or time.time()) - int(t)) > SIGNATURE_TOLERANCE_SEC:
        return False
    expected = hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


@router.post("/webhooks/tiktok")
async def tiktok_webhook(request: Request):
    """TikTok events. A post event only makes the worker ask TikTok for the real status right away: the
    webhook alone never marks anything published."""
    webhook_limiter.check(f"tt:{request.client.host if request.client else '-'}")
    raw = await request.body()
    app = platform_app("tiktok")
    if not verify_tiktok_signature(request.headers.get("tiktok-signature"), raw, app.client_secret):
        raise HTTPException(401, "Bad signature")
    try:
        body = json.loads(raw)
        content = body.get("content") or "{}"
        content = json.loads(content) if isinstance(content, str) else content
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid JSON")
    if app.client_id and body.get("client_key") and body["client_key"] != app.client_id:
        return {"ok": True, "ignored": "other app"}
    event = body.get("event") or ""
    with system_session() as s:
        if event.startswith("post.publish."):
            pid = str(content.get("publish_id") or "")
            if not pid:
                return {"ok": True, "ignored": "no publish_id"}
            jobs = s.scalars(select(PublishingJob).where(
                PublishingJob.platform == "tiktok",
                text("publishing_jobs.platform_state->>'publish_id' = :pid").bindparams(pid=pid))).all()
            for job in jobs:
                history(s, job, "webhook", tiktok_event=event, reason=content.get("reason"))
                if job.status in ("processing", "awaiting_user"):
                    job.next_attempt_at = dt.datetime.now(dt.UTC)   # re-check now through the API
            return {"ok": True, "jobs": len(jobs)}
        if event == "authorization.removed":
            accs = s.scalars(select(SocialAccount).where(SocialAccount.platform == "tiktok",
                                                         SocialAccount.external_id == body.get("user_openid"),
                                                         SocialAccount.status == "connected")).all()
            for acc in accs:
                acc.status, acc.last_error = "expired", "Access was removed in TikTok. Reconnect to keep posting."
                notify(s, acc.org_id, f"Reconnect TikTok account {acc.name}", acc.last_error, "error", "/accounts")
            return {"ok": True, "accounts": len(accs)}
    return {"ok": True, "ignored": event}
