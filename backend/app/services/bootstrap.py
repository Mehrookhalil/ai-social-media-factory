"""Creates the default (free-first) provider configuration for a new organization."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..db.models import AIProvider, Organization
from .common import DEFAULT_ORG_SETTINGS

# kind, name, enabled, is_paid, config, priority
DEFAULT_PROVIDERS = [
    ("llm", "ollama", True, False, {"model": None, "temperature": 0.8}, 10),
    ("llm", "claude", False, True, {"model": "claude-opus-5-5", "max_tokens": 16000}, 50),
    ("tts", "kokoro", True, False, {}, 5),
    ("tts", "piper", True, False, {}, 10),
    ("tts", "espeak", True, False, {}, 90),
    ("stock", "pexels", False, False, {}, 10),
    ("stock", "pixabay", False, False, {}, 20),
    ("image", "local_sd", False, False, {"url": "http://localhost:7860", "api": "automatic1111", "steps": 20}, 10),
    ("platform", "youtube", False, False, {}, 10),
    ("platform", "meta", False, False, {}, 10),
    ("platform", "tiktok", False, False, {}, 10),
]


def bootstrap_org(s: Session, org: Organization) -> None:
    org.settings = {**DEFAULT_ORG_SETTINGS, **(org.settings or {})}
    ensure_default_providers(s, org)
    from .billing import subscription
    subscription(s, org.id)  # every workspace starts on the Free plan


def ensure_default_providers(s: Session, org: Organization) -> None:
    """Add any default provider this org lacks (new providers ship with app updates)."""
    existing = {(p.kind, p.name) for p in s.scalars(select(AIProvider).where(AIProvider.org_id == org.id))}
    cfg = get_settings()
    for kind, name, enabled, paid, config, prio in DEFAULT_PROVIDERS:
        if (kind, name) in existing:
            continue
        config = dict(config)
        if kind == "llm" and name == "ollama":
            config.update(url=cfg.ollama_url, model=cfg.ollama_model)
        s.add(AIProvider(org_id=org.id, kind=kind, name=name, enabled=enabled, is_paid=paid, config=config,
                         priority=prio))
