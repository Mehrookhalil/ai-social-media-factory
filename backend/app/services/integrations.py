"""Social integration health: per-platform setup status, per-account connection health, daily checks and
platform approval notes (Google verification, Meta App Review, TikTok audit).

Nothing here pretends: an account is "connected" only while its token works, and every problem comes with
the action that fixes it.
"""
from __future__ import annotations

import datetime as dt
import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db.models import OAuthToken, PublishingJob, SocialAccount, SystemSetting
from ..db.session import system_session
from ..providers.publishers import meta, tiktok
from ..providers.publishers.base import AuthError, PublishError
from .common import notify
from .oauth import OAuthError, refresh_if_needed
from .platform import platform_app

log = logging.getLogger("factory.integrations")

PLATFORMS = ("youtube", "facebook", "instagram", "tiktok")
APP_OF = {"youtube": "youtube", "facebook": "meta", "instagram": "meta", "tiktok": "tiktok"}
# Scopes without which publishing cannot work (checked only when the platform told us what it granted).
REQUIRED_SCOPES = {
    "youtube": [["https://www.googleapis.com/auth/youtube.upload"]],
    "facebook": [["pages_manage_posts"]],
    "instagram": [["instagram_content_publish"]],
    "tiktok": [["video.publish", "video.upload"]],   # either one: direct post or drafts
}
EXPIRY_WARN = dt.timedelta(days=7)
APPROVALS_KEY = "integrations:approvals"

# What each platform requires before strangers (not just the app's own developers/testers) can connect.
APPROVALS = {
    "youtube": {
        "flag": "google_verified", "label": "Google OAuth app published and verified",
        "without": "While the Google consent screen is in Testing, only listed test users (max 100) can "
                   "connect, and their connection expires every 7 days.",
        "how": "Google Cloud console > OAuth consent screen: Publish app, then submit verification for the "
               "youtube.upload scope (privacy policy, homepage, demo video). Free. Upload quota: 10,000 "
               "units/day per project; ask for more through the YouTube API audit form.",
    },
    "meta": {
        "flag": "meta_app_review", "label": "Meta App Review + Business Verification approved",
        "without": "In Development mode only people with a role on the Meta app can connect their Pages and "
                   "Instagram accounts.",
        "how": "Meta app dashboard: complete Business Verification, then App Review for pages_manage_posts, "
               "pages_read_engagement, pages_show_list, business_management and (for Instagram) "
               "instagram_basic, instagram_content_publish, instagram_manage_insights. Switch the app to Live.",
    },
    "tiktok": {
        "flag": "tiktok_audited", "label": "TikTok Content Posting API audit passed",
        "without": "Unaudited apps can only Direct Post as private (SELF_ONLY), and only to a few accounts. "
                   "\"Send as draft\" (inbox) posting still lets the creator publish from the TikTok app.",
        "how": "TikTok developer portal: app review for Login Kit + Content Posting API, then the Direct Post "
               "audit (UX must let users choose privacy and confirm each post; this app does that).",
    },
}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def approvals() -> dict:
    with system_session() as s:
        row = s.get(SystemSetting, APPROVALS_KEY)
        return dict(row.value or {}) if row else {}


def save_approvals(values: dict) -> dict:
    allowed = {a["flag"] for a in APPROVALS.values()}
    with system_session() as s:
        row = s.get(SystemSetting, APPROVALS_KEY)
        if not row:
            row = SystemSetting(key=APPROVALS_KEY, value={})
            s.add(row)
        row.value = {**(row.value or {}), **{k: bool(v) for k, v in values.items() if k in allowed}}
        return dict(row.value)


def _missing_scopes(acc: SocialAccount) -> list[str]:
    granted = set(acc.scopes or [])
    if not granted:
        return []
    missing = []
    for options in REQUIRED_SCOPES.get(acc.platform, []):
        if not granted.intersection(options):
            missing.append(" or ".join(options))
    return missing


def account_health(s: Session, acc: SocialAccount, flags: dict | None = None) -> dict:
    """state: connected | expiring | expired | action_required | disconnected | error, with what to do."""
    tok = s.scalar(select(OAuthToken).where(OAuthToken.social_account_id == acc.id))
    now = _now()
    since = now - dt.timedelta(days=7)
    failed = s.scalar(select(func.count(PublishingJob.id)).where(
        PublishingJob.social_account_id == acc.id, PublishingJob.status == "failed",
        PublishingJob.updated_at >= since)) or 0
    waiting = s.scalar(select(func.count(PublishingJob.id)).where(
        PublishingJob.social_account_id == acc.id, PublishingJob.status == "awaiting_user")) or 0
    out = {"state": "connected", "message": "", "action": None, "expires_at": None,
           "failed_last_7_days": failed, "awaiting_you": waiting,
           "last_published_at": acc.last_published_at.isoformat() if acc.last_published_at else None,
           "last_checked_at": (acc.meta or {}).get("checked_at")}
    if acc.status == "revoked":
        return {**out, "state": "disconnected", "message": "Disconnected.", "action": "connect"}
    if acc.status == "expired":
        return {**out, "state": "expired", "message": acc.last_error or "Access expired.", "action": "reconnect"}
    if acc.status == "error" or not tok:
        return {**out, "state": "error", "message": acc.last_error or "No access token stored.",
                "action": "reconnect"}
    missing = _missing_scopes(acc)
    if missing:
        return {**out, "state": "action_required", "action": "reconnect",
                "message": "Permission not granted: " + ", ".join(missing)
                           + ". Reconnect and allow every permission asked."}
    # When does the connection end for good? (A refresh token keeps it alive until that one expires.)
    end = tok.refresh_expires_at if tok.refresh_token_enc else tok.expires_at
    if end:
        out["expires_at"] = end.isoformat()
        if end - now < EXPIRY_WARN:
            days = max(0, (end - now).days)
            return {**out, "state": "expiring", "action": "reconnect",
                    "message": f"Access ends in {days} day(s). Reconnect to keep posting."}
    if acc.platform == "tiktok" and (acc.meta or {}).get("post_mode", "direct") == "direct" \
            and not (approvals() if flags is None else flags).get("tiktok_audited") and not (acc.meta or {}).get("audited"):
        out["message"] = ("TikTok app not audited yet: direct posts are private (only you can see them). "
                          "Use \"Send as draft\" to post publicly from the TikTok app.")
    return out


def overview(s: Session) -> dict:
    """Integration status for the current workspace (tenant session)."""
    flags = approvals()
    accounts = s.scalars(select(SocialAccount).order_by(SocialAccount.platform, SocialAccount.name)).all()
    platforms = []
    for p in PLATFORMS:
        app = platform_app(APP_OF[p])
        appr = APPROVALS[APP_OF[p]]
        accs = []
        for a in accounts:
            if a.platform != p:
                continue
            accs.append({"id": str(a.id), "name": a.name, "handle": a.handle, **account_health(s, a, flags)})
        platforms.append({
            "platform": p, "app_configured": app.configured,
            "approved": bool(flags.get(appr["flag"])), "approval": {**appr, "approved": bool(flags.get(appr["flag"]))},
            "accounts": accs,
            "needs_attention": sum(1 for x in accs if x["state"] in ("expired", "expiring", "action_required", "error")),
        })
    return {"platforms": platforms}


def _probe(s: Session, acc: SocialAccount) -> None:
    """Make one cheap authenticated call so a revoked or expired grant shows up before a post fails."""
    token = refresh_if_needed(s, acc, force=acc.platform in ("youtube", "tiktok"))
    if acc.platform == "facebook":
        meta.fb_page_stats(token, acc.external_id)
    elif acc.platform == "instagram":
        meta.ig_account_stats(token, acc.external_id)
    elif acc.platform == "tiktok":
        tiktok.user_info(token)


def check_accounts(s: Session, org_id) -> dict:
    """Daily: refresh tokens, detect revoked access, warn about connections that will end soon."""
    res = {"checked": 0, "expired": 0, "expiring": 0, "errors": []}
    accounts = s.scalars(select(SocialAccount).where(SocialAccount.org_id == org_id,
                                                     SocialAccount.status == "connected")).all()
    for acc in accounts:
        res["checked"] += 1
        try:
            _probe(s, acc)
            acc.meta = {**(acc.meta or {}), "checked_at": _now().isoformat()}
        except (AuthError, OAuthError) as exc:
            if acc.status != "expired":
                acc.status, acc.last_error = "expired", str(exc)[:500]
                notify(s, org_id, f"Reconnect {acc.platform} account {acc.name}", str(exc)[:500], "error", "/accounts")
            res["expired"] += 1
            continue
        except PublishError as exc:      # temporary platform trouble: report, do not disconnect
            res["errors"].append(f"{acc.platform} {acc.name}: {exc}")
            continue
        except Exception as exc:  # noqa: BLE001 - one bad account must not stop the others
            log.exception("account check failed for %s", acc.id)
            res["errors"].append(f"{acc.platform} {acc.name}: {exc}")
            continue
        h = account_health(s, acc)
        if h["state"] in ("expiring", "action_required"):
            res["expiring"] += h["state"] == "expiring"
            notify(s, org_id, f"{acc.platform.title()} account {acc.name} needs attention", h["message"],
                   "warning", "/accounts")
    return res
