"""Provider registry with zero-paid-mode and budget enforcement."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.security import decrypt_secret
from ..db.models import AIProvider, ApiUsage, Organization
from ..providers.llm.base import LLMError, LLMProvider
from ..providers.llm.claude import ClaudeProvider
from ..providers.llm.ollama import OllamaProvider
from .common import notify, org_settings


class ProviderBlocked(RuntimeError):
    pass


def get_provider_row(s: Session, org_id, kind: str, name: str) -> AIProvider | None:
    return s.scalar(select(AIProvider).where(AIProvider.org_id == org_id, AIProvider.kind == kind,
                                             AIProvider.name == name))


def month_spend(s: Session, org_id, now: dt.datetime | None = None) -> Decimal:
    now = now or dt.datetime.now(dt.UTC)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return s.scalar(select(func.coalesce(func.sum(ApiUsage.est_cost_usd), 0))
                    .where(ApiUsage.org_id == org_id, ApiUsage.created_at >= start)) or Decimal(0)


def assert_paid_allowed(s: Session, org: Organization, provider_name: str) -> None:
    st = org_settings(org)
    if st["zero_paid_mode"]:
        raise ProviderBlocked(f"{provider_name} is a paid provider and Zero-paid mode is on. "
                              "Turn off Zero-paid mode in Budget Management to allow it.")
    budget = Decimal(str(st.get("monthly_budget_usd") or 0))
    spent = month_spend(s, org.id)
    if budget <= 0 or spent >= budget:
        raise ProviderBlocked(f"Monthly paid budget reached (${spent:.2f} of ${budget:.2f}).")
    if spent >= budget * Decimal(st["budget_warning_pct"]) / 100:
        notify(s, org.id, "Budget warning", f"Paid usage is at ${spent:.2f} of ${budget:.2f} this month.",
               level="warning", link="/budget")


def get_llm(s: Session, org: Organization, preferred: str | None = None) -> LLMProvider:
    name = preferred or org_settings(org).get("default_llm") or "ollama"
    row = get_provider_row(s, org.id, "llm", name)
    if not row or not row.enabled:
        if name != "ollama":
            raise ProviderBlocked(f"LLM provider '{name}' is disabled. Enable it in AI Provider Settings.")
        row = row or AIProvider(name="ollama", kind="llm", config={})
    if name == "ollama":
        cfg = row.config or {}
        from .platform import org_is_trusted
        url = cfg.get("url") if org_is_trusted(s, org.id) else None  # customers use the platform's server
        return OllamaProvider(url or get_settings().ollama_url,
                              cfg.get("model") or get_settings().ollama_model,
                              float(cfg.get("temperature", 0.8)))
    if name == "claude":
        assert_paid_allowed(s, org, "Claude")
        cfg = row.config or {}
        return ClaudeProvider(decrypt_secret(row.secret_enc) or "", cfg.get("model", "claude-opus-5-5"),
                              int(cfg.get("max_tokens", 16000)))
    raise LLMError(f"Unknown LLM provider {name}")


def provider_secret(s: Session, org_id, kind: str, name: str) -> str | None:
    row = get_provider_row(s, org_id, kind, name)
    if not row or not row.enabled:
        return None
    return decrypt_secret(row.secret_enc)
