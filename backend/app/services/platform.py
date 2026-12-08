"""Platform-wide settings owned by the installation administrator (the "platform owner").

In a public SaaS every customer workspace must use the same developer apps (Google, Meta, TikTok) and the
same server-side AI services. Those live here, in `system_settings`, which customer sessions cannot read
(row-level security, no grant to factory_app). Customers can never point the server at an address of
their choosing (SSRF); only workspaces that the platform owner belongs to may override a server URL.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.security import decrypt_secret, encrypt_secret
from ..db.models import Membership, SystemSetting, User
from ..db.session import system_session

PLATFORMS = ("youtube", "meta", "tiktok")


def _key(platform: str) -> str:
    return f"platform_app:{platform}"


@dataclass
class PlatformApp:
    client_id: str
    client_secret: str
    source: str  # "dashboard" | "env" | "none"

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)


def _env_app(platform: str) -> tuple[str, str]:
    env = get_settings()
    return {"youtube": (env.google_client_id, env.google_client_secret),
            "meta": (env.meta_app_id, env.meta_app_secret),
            "tiktok": (env.tiktok_client_key, env.tiktok_client_secret)}[platform]


def platform_app(platform: str) -> PlatformApp:
    """Developer-app credentials for a platform: platform owner's dashboard settings first, then .env."""
    if platform not in PLATFORMS:
        raise ValueError(f"unknown platform {platform}")
    with system_session() as s:
        row = s.get(SystemSetting, _key(platform))
        cid = ((row.value or {}).get("client_id") or "").strip() if row else ""
        secret = decrypt_secret(row.secret_enc) if row and row.secret_enc else ""
    if cid and secret:
        return PlatformApp(cid, secret, "dashboard")
    env_id, env_secret = _env_app(platform)
    if env_id and env_secret:
        return PlatformApp(env_id, env_secret, "env")
    return PlatformApp(cid, "", "none")


def save_platform_app(platform: str, client_id: str, client_secret: str | None) -> PlatformApp:
    with system_session() as s:
        row = s.get(SystemSetting, _key(platform))
        if not row:
            row = SystemSetting(key=_key(platform), value={})
            s.add(row)
        row.value = {**(row.value or {}), "client_id": client_id.strip()}
        if client_secret:
            row.secret_enc = encrypt_secret(client_secret.strip())
    return platform_app(platform)


def is_platform_admin(s: Session, user_id) -> bool:
    user = s.get(User, user_id)
    return bool(user and user.is_superadmin and user.is_active)


def org_is_trusted(s: Session, org_id) -> bool:
    """True when the platform owner is a member of this workspace (their own workspace).

    Only such workspaces may point server-side providers (Ollama, Stable Diffusion) at custom URLs."""
    if org_id is None:
        return False
    q = (select(User.id).join(Membership, Membership.user_id == User.id)
         .where(Membership.org_id == uuid.UUID(str(org_id)), User.is_superadmin.is_(True)).limit(1))
    return s.scalar(q) is not None


# Provider config keys that make the server open a network connection to an address.
SERVER_URL_KEYS = ("url",)


def strip_server_urls(config: dict) -> dict:
    return {k: v for k, v in (config or {}).items() if k not in SERVER_URL_KEYS}
