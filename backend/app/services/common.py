"""Shared helpers: org settings, audit log, notifications, usage accounting, storage paths."""
from __future__ import annotations

import datetime as dt
import re
import uuid
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..db.models import ApiUsage, AuditLog, Notification, Organization

DEFAULT_ORG_SETTINGS: dict = {
    "zero_paid_mode": True,            # blocks every paid provider, regardless of other settings
    "daily_video_limit": 10,           # hard cap across all channels per org-local day
    "monthly_video_limit": 300,
    "monthly_budget_usd": 0,           # paid-provider spend cap; 0 = no paid usage allowed
    "budget_warning_pct": 80,
    "default_llm": "ollama",
    "production_start_time": "06:00", # when the daily production run starts (org timezone)
    "max_render_minutes_per_day": 240,
    "storage_limit_gb": 50,
    "auto_publish": True,
    "analytics_refresh_hours": 6,
}


def org_settings(org: Organization) -> dict:
    merged = dict(DEFAULT_ORG_SETTINGS)
    merged.update(org.settings or {})
    return merged


def org_tz(org: Organization) -> ZoneInfo:
    return ZoneInfo(org.timezone or "Asia/Riyadh")


def org_today(org: Organization, now: dt.datetime | None = None) -> dt.date:
    now = now or dt.datetime.now(dt.UTC)
    return now.astimezone(org_tz(org)).date()


def day_bounds_utc(org: Organization, day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    tz = org_tz(org)
    start = dt.datetime.combine(day, dt.time(0), tzinfo=tz)
    return start.astimezone(dt.UTC), (start + dt.timedelta(days=1)).astimezone(dt.UTC)


def audit(s: Session, org_id, action: str, *, user_id=None, entity: str | None = None, entity_id=None,
          detail: dict | None = None, ip: str | None = None) -> None:
    s.add(AuditLog(org_id=org_id, user_id=user_id, action=action, entity=entity,
                   entity_id=str(entity_id) if entity_id else None, detail=detail or {}, ip=ip))


def notify(s: Session, org_id, title: str, body: str = "", level: str = "info", link: str | None = None) -> None:
    """Add a notification, skipping an identical unread one from the last hour (no floods on repeated failures)."""
    from sqlalchemy import select
    recent = dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)
    if s.scalar(select(Notification.id).where(Notification.org_id == org_id, Notification.title == title[:300],
                                              Notification.body == body[:4000], Notification.read_at.is_(None),
                                              Notification.created_at >= recent).limit(1)):
        return
    s.add(Notification(org_id=org_id, title=title[:300], body=body[:4000], level=level, link=link))


def record_usage(s: Session, org_id, provider: str, kind: str, operation: str, *, units: float = 1,
                 tokens_in: int | None = None, tokens_out: int | None = None, seconds: float | None = None,
                 nbytes: int | None = None, cost_usd: float = 0.0) -> None:
    s.add(ApiUsage(org_id=org_id, provider=provider, kind=kind, operation=operation, units=Decimal(str(units)),
                   tokens_in=tokens_in, tokens_out=tokens_out,
                   seconds=Decimal(str(round(seconds, 2))) if seconds is not None else None,
                   bytes=nbytes, est_cost_usd=Decimal(str(cost_usd))))


# ---------------------------------------------------------------------------- storage
def storage_root() -> Path:
    root = Path(get_settings().storage_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


def org_dir(org_id, *parts: str) -> Path:
    p = storage_root().joinpath("orgs", str(org_id), *parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


def rel(path: Path) -> str:
    return str(Path(path).resolve().relative_to(storage_root().resolve()))


def abs_path(relpath: str) -> Path:
    root = storage_root().resolve()
    p = (root / relpath).resolve()
    if root not in p.parents and p != root:
        raise ValueError("path escapes storage root")
    return p


def path_belongs_to_org(relpath: str, org_id) -> bool:
    return relpath.startswith(f"orgs/{org_id}/") and ".." not in relpath


def dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


_slug_re = re.compile(r"[^a-z0-9]+")


def slugify(value: str, maxlen: int = 60) -> str:
    return _slug_re.sub("-", value.lower()).strip("-")[:maxlen] or uuid.uuid4().hex[:8]
