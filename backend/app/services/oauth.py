"""OAuth 2.0 connection flows for YouTube (Google), Meta (Facebook Pages + Instagram) and TikTok.

Tokens are encrypted with Fernet before they touch the database and never leave the backend.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import secrets
import urllib.parse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.security import decrypt_secret, encrypt_secret
from ..db.models import AIProvider, OAuthState, OAuthToken, SocialAccount
from ..providers.publishers import tiktok as tt
from ..providers.publishers import youtube as yt
from ..providers.publishers.base import AuthError
from .common import audit, notify

GOOGLE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]
# Meta only accepts scopes that belong to the use cases added to the app. A Business app with just the
# "Manage everything on your Page" use case rejects any instagram_* scope, so Facebook and Instagram are
# requested separately. (read_insights is not offered to Business apps; pages_read_engagement covers
# Page video insights.)
META_FACEBOOK_SCOPES = ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "business_management"]
META_INSTAGRAM_SCOPES = ["instagram_basic", "instagram_content_publish", "instagram_manage_insights"]
# Connect targets on the Social Accounts page; all of them use the single "meta" OAuth redirect URI.
META_TARGETS = ("facebook", "instagram")
TIKTOK_SCOPES = ["user.info.basic", "user.info.stats", "video.publish", "video.upload", "video.list"]


class OAuthError(RuntimeError):
    pass


def redirect_uri(platform: str) -> str:
    env = get_settings()
    if platform == "tiktok" and env.tiktok_redirect_uri.strip():
        # TikTok only accepts https redirects; a static bridge page forwards the code to this backend.
        return env.tiktok_redirect_uri.strip()
    return f"{env.public_api_url.rstrip('/')}/api/oauth/{platform}/callback"


def app_credentials(s: Session, org_id, platform: str) -> tuple[str, str]:
    """Operator's own developer-app credentials: API Configuration page first, then environment."""
    row = s.scalar(select(AIProvider).where(AIProvider.org_id == org_id, AIProvider.kind == "platform",
                                            AIProvider.name == platform))
    cid = (row.config or {}).get("client_id") if row else None
    secret = decrypt_secret(row.secret_enc) if row and row.secret_enc else None
    env = get_settings()
    fallback = {"youtube": (env.google_client_id, env.google_client_secret),
                "meta": (env.meta_app_id, env.meta_app_secret),
                "tiktok": (env.tiktok_client_key, env.tiktok_client_secret)}[platform]
    cid, secret = cid or fallback[0], secret or fallback[1]
    if not cid or not secret:
        raise OAuthError(f"{platform} app credentials are missing. Add them in API Configuration.")
    return cid, secret


def meta_scopes(target: str = "facebook") -> list[str]:
    """Scopes for a Meta connect. META_FACEBOOK_SCOPES / META_INSTAGRAM_SCOPES in .env override the defaults."""
    env = get_settings()

    def parse(raw: str, default: list[str]) -> list[str]:
        items = [x.strip() for x in (raw or "").replace(" ", ",").split(",") if x.strip()]
        return items or default

    fb = parse(env.meta_facebook_scopes, META_FACEBOOK_SCOPES)
    if target == "instagram":
        # Instagram publishing goes through the linked Page, so the Page scopes are still needed.
        return list(dict.fromkeys(fb + parse(env.meta_instagram_scopes, META_INSTAGRAM_SCOPES)))
    return fb


def start(s: Session, org_id, user_id, platform: str) -> str:
    target = platform if platform in META_TARGETS else ("facebook" if platform == "meta" else None)
    if target:
        platform = "meta"
    cid, _ = app_credentials(s, org_id, platform)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    s.add(OAuthState(state=state, org_id=org_id, user_id=user_id, platform=platform, code_verifier=verifier))
    if platform == "youtube":
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        q = {"client_id": cid, "redirect_uri": redirect_uri(platform), "response_type": "code",
             "scope": " ".join(GOOGLE_SCOPES), "access_type": "offline", "prompt": "consent select_account",
             "include_granted_scopes": "true", "state": state, "code_challenge": challenge,
             "code_challenge_method": "S256"}
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(q)
    if platform == "meta":
        q = {"client_id": cid, "redirect_uri": redirect_uri(platform), "state": state, "response_type": "code",
             "scope": ",".join(meta_scopes(target))}
        return f"https://www.facebook.com/{get_settings().meta_graph_version}/dialog/oauth?" + urllib.parse.urlencode(q)
    if platform == "tiktok":
        q = {"client_key": cid, "redirect_uri": redirect_uri(platform), "state": state, "response_type": "code",
             "scope": ",".join(TIKTOK_SCOPES)}
        return "https://www.tiktok.com/v2/auth/authorize/?" + urllib.parse.urlencode(q)
    raise OAuthError(f"Unknown platform {platform}")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _save_account(s: Session, org_id, platform: str, external_id: str, name: str, handle: str | None,
                  scopes: list[str], access: str, refresh: str | None, expires_in: int | None,
                  refresh_expires_in: int | None = None, meta: dict | None = None) -> SocialAccount:
    acc = s.scalar(select(SocialAccount).where(SocialAccount.org_id == org_id, SocialAccount.platform == platform,
                                               SocialAccount.external_id == external_id))
    if not acc:
        acc = SocialAccount(org_id=org_id, platform=platform, external_id=external_id, name=name)
        s.add(acc)
    acc.name, acc.handle, acc.status, acc.scopes, acc.last_error = name, handle, "connected", scopes, None
    acc.meta = {**(acc.meta or {}), **(meta or {})}
    expires_at = _now() + dt.timedelta(seconds=expires_in) if expires_in else None
    acc.token_expires_at = expires_at
    s.flush()
    tok = s.scalar(select(OAuthToken).where(OAuthToken.social_account_id == acc.id))
    if not tok:
        tok = OAuthToken(org_id=org_id, social_account_id=acc.id, access_token_enc="")
        s.add(tok)
    tok.access_token_enc = encrypt_secret(access)
    if refresh:
        tok.refresh_token_enc = encrypt_secret(refresh)
    tok.expires_at = expires_at
    tok.refresh_expires_at = _now() + dt.timedelta(seconds=refresh_expires_in) if refresh_expires_in else None
    return acc


def complete(s: Session, platform: str, code: str, state: str) -> tuple[object, list[SocialAccount]]:
    st = s.get(OAuthState, state)
    if not st or st.platform != platform or (_now() - st.created_at) > dt.timedelta(minutes=15):
        raise OAuthError("This connection link expired. Start again from Social Accounts.")
    org_id = st.org_id
    cid, secret = app_credentials(s, org_id, platform)
    s.delete(st)
    accounts: list[SocialAccount] = []
    if platform == "youtube":
        r = httpx.post("https://oauth2.googleapis.com/token", timeout=30, data={
            "code": code, "client_id": cid, "client_secret": secret, "redirect_uri": redirect_uri(platform),
            "grant_type": "authorization_code", "code_verifier": st.code_verifier})
        if r.status_code != 200:
            raise OAuthError(f"Google token exchange failed: {r.text[:300]}")
        j = r.json()
        ch = yt.fetch_channel(j["access_token"])
        accounts.append(_save_account(s, org_id, "youtube", ch["id"], ch["title"], ch.get("handle"),
                                      j.get("scope", "").split(), j["access_token"], j.get("refresh_token"),
                                      j.get("expires_in"), meta={"privacy": "public"}))
    elif platform == "meta":
        v = get_settings().meta_graph_version
        r = httpx.get(f"https://graph.facebook.com/{v}/oauth/access_token", timeout=30, params={
            "client_id": cid, "client_secret": secret, "redirect_uri": redirect_uri(platform), "code": code})
        if r.status_code != 200:
            raise OAuthError(f"Meta token exchange failed: {r.text[:300]}")
        short = r.json()["access_token"]
        r = httpx.get(f"https://graph.facebook.com/{v}/oauth/access_token", timeout=30, params={
            "grant_type": "fb_exchange_token", "client_id": cid, "client_secret": secret, "fb_exchange_token": short})
        long_user = r.json().get("access_token", short) if r.status_code == 200 else short
        user_exp = r.json().get("expires_in") if r.status_code == 200 else None
        perms = httpx.get(f"https://graph.facebook.com/{v}/me/permissions", params={"access_token": long_user},
                          timeout=30).json().get("data", [])
        granted = [p["permission"] for p in perms if p.get("status") == "granted"]
        with_ig = "instagram_content_publish" in granted
        fields = "id,name,access_token,tasks" + (",instagram_business_account{id,username}" if with_ig else "")
        pages = httpx.get(f"https://graph.facebook.com/{v}/me/accounts", timeout=30, params={
            "fields": fields,
            "access_token": long_user, "limit": 100}).json().get("data", [])
        if not pages:
            raise OAuthError("No Facebook Pages were shared. Re-connect and select at least one Page.")
        for p in pages:
            # Page tokens derived from a long-lived user token do not expire unless revoked.
            accounts.append(_save_account(s, org_id, "facebook", p["id"], p["name"], None, granted,
                                          p["access_token"], None, None,
                                          meta={"tasks": p.get("tasks", []), "user_token_expires_in": user_exp}))
            ig = p.get("instagram_business_account") if with_ig else None
            if ig:
                accounts.append(_save_account(s, org_id, "instagram", ig["id"], ig.get("username") or p["name"],
                                              ig.get("username"), granted, p["access_token"], None, None,
                                              meta={"page_id": p["id"]}))
        for acc in accounts:
            acc.meta = {**acc.meta, "user_token_enc": encrypt_secret(long_user)}
    elif platform == "tiktok":
        r = httpx.post("https://open.tiktokapis.com/v2/oauth/token/", timeout=30, data={
            "client_key": cid, "client_secret": secret, "code": code, "grant_type": "authorization_code",
            "redirect_uri": redirect_uri(platform)}, headers={"Content-Type": "application/x-www-form-urlencoded"})
        j = r.json()
        if r.status_code != 200 or "access_token" not in j:
            raise OAuthError(f"TikTok token exchange failed: {str(j)[:300]}")
        user = tt.user_info(j["access_token"])
        accounts.append(_save_account(s, org_id, "tiktok", j["open_id"], user.get("display_name") or "TikTok",
                                      user.get("username"), j.get("scope", "").split(","), j["access_token"],
                                      j.get("refresh_token"), j.get("expires_in"), j.get("refresh_expires_in"),
                                      meta={"username": user.get("username"), "privacy_level": "SELF_ONLY",
                                            "require_confirmation": True, "audited": False}))
    # Analyze each newly connected channel first (videos, performance, niche demand, title ideas).
    from .channel_insights import queue_analysis
    for acc in accounts:
        queue_analysis(s, org_id, acc)
    audit(s, org_id, "social.connected", user_id=st.user_id, entity="platform", entity_id=platform,
          detail={"accounts": [a.name for a in accounts]})
    return org_id, accounts


def refresh_if_needed(s: Session, acc: SocialAccount, force: bool = False) -> str:
    """Return a valid access token, refreshing it when it expires within 5 minutes."""
    tok = s.scalar(select(OAuthToken).where(OAuthToken.social_account_id == acc.id))
    if not tok:
        raise AuthError("No token stored; reconnect the account")
    if not force and (tok.expires_at is None or tok.expires_at > _now() + dt.timedelta(minutes=5)):
        return decrypt_secret(tok.access_token_enc)
    refresh = decrypt_secret(tok.refresh_token_enc)
    if not refresh:
        if tok.expires_at and tok.expires_at < _now():
            _mark_expired(s, acc, "Access expired and no refresh token is available")
            raise AuthError("Access expired; reconnect the account")
        return decrypt_secret(tok.access_token_enc)
    key = {"youtube": "youtube", "tiktok": "tiktok"}.get(acc.platform)
    cid, secret = app_credentials(s, acc.org_id, key)
    if acc.platform == "youtube":
        r = httpx.post("https://oauth2.googleapis.com/token", timeout=30, data={
            "client_id": cid, "client_secret": secret, "refresh_token": refresh, "grant_type": "refresh_token"})
    else:
        r = httpx.post("https://open.tiktokapis.com/v2/oauth/token/", timeout=30, data={
            "client_key": cid, "client_secret": secret, "refresh_token": refresh, "grant_type": "refresh_token"},
            headers={"Content-Type": "application/x-www-form-urlencoded"})
    j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or "access_token" not in j:
        _mark_expired(s, acc, f"Token refresh failed: {str(j)[:200] or r.status_code}")
        raise AuthError("Token refresh failed; reconnect the account")
    tok.access_token_enc = encrypt_secret(j["access_token"])
    if j.get("refresh_token"):
        tok.refresh_token_enc = encrypt_secret(j["refresh_token"])
    tok.expires_at = _now() + dt.timedelta(seconds=int(j.get("expires_in", 3600)))
    acc.token_expires_at, acc.status = tok.expires_at, "connected"
    return j["access_token"]


def _mark_expired(s: Session, acc: SocialAccount, reason: str) -> None:
    acc.status, acc.last_error = "expired", reason
    notify(s, acc.org_id, f"Reconnect {acc.platform} account {acc.name}", reason, "error", "/accounts")


def revoke(s: Session, acc: SocialAccount) -> None:
    tok = s.scalar(select(OAuthToken).where(OAuthToken.social_account_id == acc.id))
    access = decrypt_secret(tok.access_token_enc) if tok else None
    try:
        if acc.platform == "youtube" and tok:
            httpx.post("https://oauth2.googleapis.com/revoke", params={"token": decrypt_secret(tok.refresh_token_enc) or access},
                       timeout=15)
        elif acc.platform == "tiktok" and access:
            cid, secret = app_credentials(s, acc.org_id, "tiktok")
            httpx.post("https://open.tiktokapis.com/v2/oauth/revoke/", timeout=15,
                       data={"client_key": cid, "client_secret": secret, "token": access})
        elif acc.platform in ("facebook", "instagram") and acc.meta.get("user_token_enc"):
            ut = decrypt_secret(acc.meta["user_token_enc"])
            others = s.scalars(select(SocialAccount).where(SocialAccount.org_id == acc.org_id,
                                                          SocialAccount.platform.in_(("facebook", "instagram")),
                                                          SocialAccount.id != acc.id,
                                                          SocialAccount.status == "connected")).all()
            if not others:  # only revoke the app grant when no other Meta account still uses it
                httpx.delete(f"https://graph.facebook.com/{get_settings().meta_graph_version}/me/permissions",
                             params={"access_token": ut}, timeout=15)
    except (httpx.HTTPError, OAuthError):
        pass  # local deletion still happens; the operator can also revoke from the platform's settings
    if tok:
        s.delete(tok)
    acc.status = "revoked"
