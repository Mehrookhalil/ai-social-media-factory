"""Plans, subscriptions and usage quotas.

Quotas are enforced here, on the server, never only in the browser. All limits come from the `plans` table,
which the platform administrator edits; nothing is hardcoded. The platform administrator's own workspaces
are never limited.

Subscription periods are applied lazily: whenever a workspace's subscription is read, an ended trial, an
ended cancelled period or an unpaid renewal past its grace days is moved to Free. So no background job is
needed for correctness.
"""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..db.models import (Channel, Invitation, Membership, Organization, Plan, SocialAccount, Subscription,
                         UsageCounter, Video)
from .common import dir_size, notify, org_dir, org_today, org_tz

FREE = "free"
GRACE_DAYS = 3          # a paid plan keeps working this long after its period ends without payment
RENEW_NOTICE_DAYS = 7   # the Billing page offers "Renew now" this long before the end

# metric -> (limit key in plans.limits, human label)
METRICS = {
    "videos": ("videos_per_month", "videos this month"),
    "ai_generations": ("ai_generations_per_month", "AI generations this month"),
    "channels": ("channels", "channels"),
    "social_accounts": ("social_accounts", "connected social accounts"),
    "team_members": ("team_members", "team members"),
    "storage_gb": ("storage_gb", "GB of storage"),
}
FEATURES = {"scheduled_publishing": "Scheduled publishing", "auto_publishing": "Automatic publishing"}


class QuotaExceeded(HTTPException):
    def __init__(self, message: str):
        super().__init__(402, message)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def add_months(d: dt.datetime, months: int) -> dt.datetime:
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


# ------------------------------------------------------------------------------------- subscription state
def unlimited(s: Session, org_id) -> bool:
    from .platform import org_is_trusted
    return org_is_trusted(s, org_id)


def subscription(s: Session, org_id, now: dt.datetime | None = None) -> Subscription:
    now = now or _now()
    sub = s.get(Subscription, org_id)
    if not sub:
        sub = Subscription(org_id=org_id, plan_id=FREE, status="active", current_period_start=now)
        s.add(sub)
        s.flush()
    end = sub.current_period_end
    if end and now >= end and sub.plan_id != FREE:
        if sub.status == "trialing" or sub.cancel_at_period_end:
            _to_free(s, sub, now, "Your trial ended" if sub.status == "trialing" else "Your plan ended")
        elif now >= end + dt.timedelta(days=GRACE_DAYS):
            _to_free(s, sub, now, "Your plan was not renewed")
        elif sub.status != "past_due":
            sub.status = "past_due"
            notify(s, org_id, "Payment needed", "Your plan period has ended. Renew within "
                   f"{GRACE_DAYS} days on the Billing page to keep your plan.", level="warning", link="/billing")
    return sub


def _to_free(s: Session, sub: Subscription, now: dt.datetime, why: str) -> None:
    old = sub.plan_id
    sub.plan_id, sub.status, sub.billing_period = FREE, "active", "monthly"
    sub.current_period_start, sub.current_period_end = now, None
    sub.cancel_at_period_end, sub.pending_plan_id = False, None
    notify(s, sub.org_id, "You are now on the Free plan", f"{why}, so the workspace moved from {old} to Free. "
           "Nothing was deleted; upgrade any time on the Billing page.", level="warning", link="/billing")


def plan_of(s: Session, org_id) -> Plan:
    sub = subscription(s, org_id)
    return s.get(Plan, sub.plan_id) or s.get(Plan, FREE)


def limit(s: Session, org_id, metric: str) -> int | None:
    """None = unlimited."""
    if unlimited(s, org_id):
        return None
    value = (plan_of(s, org_id).limits or {}).get(METRICS[metric][0])
    return None if value is None or value < 0 else int(value)


def has_feature(s: Session, org_id, feature: str) -> bool:
    if unlimited(s, org_id):
        return True
    return bool((plan_of(s, org_id).limits or {}).get(feature))


def needs_watermark(s: Session, org_id) -> bool:
    """The plan's "watermark" flag is a restriction, so the platform owner's workspace never gets it."""
    if unlimited(s, org_id):
        return False
    return bool((plan_of(s, org_id).limits or {}).get("watermark"))


def require_feature(s: Session, org_id, feature: str) -> None:
    if not has_feature(s, org_id, feature):
        raise QuotaExceeded(f"{FEATURES.get(feature, feature)} is not included in your plan. "
                            "Upgrade on the Billing page to use it.")


# ------------------------------------------------------------------------------------- usage
def period_key(s: Session, org_id) -> str:
    org = s.get(Organization, org_id)
    return org_today(org).strftime("%Y-%m")


def used(s: Session, org_id, metric: str) -> float:
    if metric == "videos":
        org = s.get(Organization, org_id)
        start = org_today(org).replace(day=1)
        return s.scalar(select(func.count()).select_from(Video).where(
            Video.org_id == org_id, Video.production_date >= start, Video.status != "cancelled")) or 0
    if metric == "channels":
        return s.scalar(select(func.count()).select_from(Channel).where(Channel.org_id == org_id)) or 0
    if metric == "social_accounts":
        return s.scalar(select(func.count()).select_from(SocialAccount).where(
            SocialAccount.org_id == org_id, SocialAccount.status != "disconnected")) or 0
    if metric == "team_members":
        members = s.scalar(select(func.count()).select_from(Membership).where(Membership.org_id == org_id)) or 0
        pending = s.scalar(select(func.count()).select_from(Invitation).where(
            Invitation.org_id == org_id, Invitation.accepted_at.is_(None), Invitation.revoked_at.is_(None),
            Invitation.expires_at > _now())) or 0
        return members + pending
    if metric == "storage_gb":
        return round(dir_size(org_dir(org_id)) / 1024 ** 3, 2)
    row = s.get(UsageCounter, (org_id, period_key(s, org_id), metric))
    return row.used if row else 0


def remaining(s: Session, org_id, metric: str) -> float | None:
    lim = limit(s, org_id, metric)
    return None if lim is None else max(0, lim - used(s, org_id, metric))


def check(s: Session, org_id, metric: str, amount: int = 1) -> None:
    """Raise 402 if `amount` more of `metric` would go over the plan."""
    lim = limit(s, org_id, metric)
    if lim is None:
        return
    current = used(s, org_id, metric)
    over = current >= lim if metric == "storage_gb" else current + amount > lim
    if over:
        plan = plan_of(s, org_id)
        raise QuotaExceeded(f"Your {plan.name} plan includes {lim} {METRICS[metric][1]} and you have used "
                            f"{current:g}. Upgrade on the Billing page for more.")


def consume(s: Session, org_id, metric: str, amount: int = 1) -> None:
    """Count usage for monthly counters (AI generations), after the work succeeded (call check() before).
    Count-based metrics (channels, accounts, ...) need no consume."""
    if metric not in ("ai_generations",):
        return
    stmt = insert(UsageCounter).values(org_id=org_id, period=period_key(s, org_id), metric=metric, used=amount)
    s.execute(stmt.on_conflict_do_update(index_elements=["org_id", "period", "metric"],
                                         set_={"used": UsageCounter.used + amount}))
    lim = limit(s, org_id, metric)
    if lim is not None and used(s, org_id, metric) == lim:
        notify(s, org_id, "Monthly AI allowance used up", f"You have used all {lim} {METRICS[metric][1]} "
               "in your plan. It resets at the start of next month, or upgrade on the Billing page.",
               level="warning", link="/billing")


def videos_remaining_for_scheduler(s: Session, org: Organization, queued_today: int) -> int:
    """How many more videos automatic production may queue this month under the plan."""
    rem = remaining(s, org.id, "videos")
    return 10 ** 6 if rem is None else max(0, int(rem) - queued_today)


@dataclass
class UsageRow:
    metric: str
    label: str
    used: float
    limit: int | None


def usage_summary(s: Session, org_id) -> list[UsageRow]:
    return [UsageRow(m, METRICS[m][1], used(s, org_id, m), limit(s, org_id, m)) for m in METRICS]


def tz_of(s: Session, org_id):
    return org_tz(s.get(Organization, org_id))
