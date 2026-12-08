from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..core.config import get_settings
from ..db.models import SocialAccount
from ..db.session import system_session
from ..providers.publishers.base import PublishError
from ..services import oauth
from ..services.common import audit
from .deps import Ctx, admin, get_ctx
from .serialize import row

router = APIRouter(tags=["accounts"])
PERMISSIONS_EXPLAINED = {
    "youtube": ["youtube.upload: upload videos", "youtube.readonly: read channel & video statistics"],
    "facebook": ["pages_manage_posts: publish Reels", "pages_read_engagement: metrics",
                 "pages_show_list: list your Pages"],
    "instagram": ["instagram_content_publish: publish Reels", "instagram_manage_insights: metrics",
                  "instagram_basic: account info"],
    "tiktok": ["video.publish: direct post", "video.upload: send drafts to your TikTok inbox", "video.list: video metrics", "user.info.basic/stats: profile & followers"],
}


def _out(a: SocialAccount) -> dict:
    meta = {k: v for k, v in (a.meta or {}).items() if not k.endswith("_enc")}
    return row(a, exclude={"meta"}, meta=meta, permissions=PERMISSIONS_EXPLAINED.get(a.platform, []))


@router.get("/accounts")
def list_accounts(ctx: Ctx = Depends(get_ctx)):
    return [_out(a) for a in ctx.db.scalars(select(SocialAccount).order_by(SocialAccount.platform, SocialAccount.name))]


@router.post("/accounts/connect/{platform}")
def connect(platform: str, ctx: Ctx = Depends(admin)):
    if platform not in ("youtube", "meta", "facebook", "instagram", "tiktok"):
        raise HTTPException(404, "Unknown platform")
    try:
        return {"url": oauth.start(ctx.db, ctx.org_id, ctx.user_id, platform)}
    except oauth.OAuthError as exc:
        raise HTTPException(422, str(exc))


@router.get("/oauth/{platform}/callback")
def callback(platform: str, code: str | None = None, state: str | None = None, error: str | None = None,
             error_description: str | None = None):
    web = get_settings().public_web_url.rstrip("/")
    if error or not code or not state:
        return RedirectResponse(f"{web}/accounts?error={error_description or error or 'cancelled'}")
    try:
        with system_session() as s:
            _, accounts = oauth.complete(s, platform, code, state)
            n = len(accounts)
    except (oauth.OAuthError, PublishError) as exc:
        return RedirectResponse(f"{web}/accounts?error={str(exc)[:200]}")
    return RedirectResponse(f"{web}/accounts?connected={platform}&count={n}")


@router.post("/accounts/{account_id}/refresh")
def refresh(account_id: uuid.UUID, ctx: Ctx = Depends(admin)):
    a = ctx.db.get(SocialAccount, account_id)
    if not a:
        raise HTTPException(404, "Account not found")
    try:
        oauth.refresh_if_needed(ctx.db, a, force=a.platform in ("youtube", "tiktok"))
    except (oauth.OAuthError, PublishError) as exc:
        raise HTTPException(409, str(exc))
    return _out(a)


class AccountSettingsIn(BaseModel):
    privacy: str | None = Field(default=None, pattern="^(public|unlisted|private)$")              # YouTube
    privacy_level: str | None = Field(default=None, pattern="^(PUBLIC_TO_EVERYONE|MUTUAL_FOLLOW_FRIENDS|FOLLOWER_OF_CREATOR|SELF_ONLY)$")
    require_confirmation: bool | None = None                                                      # TikTok
    post_mode: str | None = Field(default=None, pattern="^(direct|inbox)$")                       # TikTok
    audited: bool | None = None


@router.put("/accounts/{account_id}/settings")
def account_settings(account_id: uuid.UUID, body: AccountSettingsIn, ctx: Ctx = Depends(admin)):
    a = ctx.db.get(SocialAccount, account_id)
    if not a:
        raise HTTPException(404, "Account not found")
    a.meta = {**(a.meta or {}), **{k: v for k, v in body.model_dump().items() if v is not None}}
    audit(ctx.db, ctx.org_id, "social.settings", user_id=ctx.user_id, entity="social_account", entity_id=a.id,
          detail=body.model_dump(exclude_none=True))
    return _out(a)


@router.delete("/accounts/{account_id}")
def disconnect(account_id: uuid.UUID, ctx: Ctx = Depends(admin)):
    a = ctx.db.get(SocialAccount, account_id)
    if not a:
        raise HTTPException(404, "Account not found")
    oauth.revoke(ctx.db, a)
    audit(ctx.db, ctx.org_id, "social.disconnected", user_id=ctx.user_id, entity="social_account", entity_id=a.id)
    return _out(a)


@router.get("/accounts/redirect-uris")
def redirect_uris(ctx: Ctx = Depends(get_ctx)):
    return {p: oauth.redirect_uri(p) for p in ("youtube", "meta", "tiktok")}
