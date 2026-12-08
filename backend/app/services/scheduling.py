"""Publishing-slot assignment and production quota planning."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db.models import (Channel, ChannelSettings, ChannelSocialAccount, Organization, PublishingHistory,
                         PublishingJob, SocialAccount, Task, Video)
from .common import org_settings, org_tz, org_today

DEFAULT_SCHEDULE = {"youtube": ["09:00", "12:00", "15:00", "18:00"], "tiktok": ["10:00", "13:00", "16:00"],
                    "facebook": ["11:00", "14:00", "19:00"], "instagram": ["10:30", "14:30", "20:00"]}
PLATFORM_OF_ACCOUNT = {"youtube": "youtube", "tiktok": "tiktok", "facebook": "facebook", "instagram": "instagram"}


def _parse_hhmm(v: str) -> dt.time | None:
    try:
        h, m = v.strip().split(":")
        return dt.time(int(h), int(m))
    except (ValueError, AttributeError):
        return None


def candidate_slots(org: Organization, cs: ChannelSettings, platform: str, after: dt.datetime, days: int = 21
                    ) -> list[dt.datetime]:
    tz = org_tz(org)
    times = [t for t in (_parse_hhmm(x) for x in (cs.publish_schedule or {}).get(platform, [])) if t]
    if not times:
        return []
    allowed = set(cs.publish_days or range(7))
    start_day = after.astimezone(tz).date()
    out = []
    for d in range(days):
        day = start_day + dt.timedelta(days=d)
        if day.weekday() not in allowed:
            continue
        for t in sorted(times):
            slot = dt.datetime.combine(day, t, tzinfo=tz).astimezone(dt.UTC)
            if slot > after:
                out.append(slot)
    return out


def history(s: Session, job: PublishingJob, event: str, **detail) -> None:
    s.add(PublishingHistory(org_id=job.org_id, job_id=job.id, event=event, detail=detail))


def schedule_video(s: Session, org: Organization, video: Video, now: dt.datetime | None = None) -> list[PublishingJob]:
    """Create one publishing job per platform account linked to the video's channel (idempotent)."""
    now = now or dt.datetime.now(dt.UTC)
    from .billing import has_feature
    if not has_feature(s, org.id, "scheduled_publishing"):
        return []  # plan without scheduled publishing: the video waits for Post now / manual export
    cs = s.get(ChannelSettings, video.channel_id)
    eligible = (video.qc or {}).get("platforms", {})
    links = s.execute(select(SocialAccount).join(ChannelSocialAccount,
                                                 ChannelSocialAccount.social_account_id == SocialAccount.id)
                      .where(ChannelSocialAccount.channel_id == video.channel_id,
                             ChannelSocialAccount.enabled.is_(True))).scalars().all()
    by_platform: dict[str, list[SocialAccount]] = {}
    for acc in links:
        by_platform.setdefault(acc.platform, []).append(acc)
    jobs = []
    earliest = now + dt.timedelta(minutes=10)
    for platform in ("youtube", "tiktok", "facebook", "instagram"):
        if not (cs.publish_schedule or {}).get(platform):
            continue
        if eligible and not eligible.get(platform, {}).get("ok", True):
            continue
        targets: list[SocialAccount | None] = by_platform.get(platform) or [None]  # None -> manual export
        for acc in targets:
            key = f"{video.id}:{platform}:{acc.id if acc else 'manual'}"
            if s.scalar(select(PublishingJob.id).where(PublishingJob.idempotency_key == key)):
                continue
            taken_q = select(PublishingJob.scheduled_at).where(
                PublishingJob.org_id == org.id, PublishingJob.platform == platform,
                PublishingJob.status.in_(("scheduled", "processing", "published", "awaiting_manual")),
                PublishingJob.scheduled_at > now)
            taken_q = taken_q.where(PublishingJob.social_account_id == acc.id) if acc else \
                taken_q.where(PublishingJob.social_account_id.is_(None))
            taken = {t for t in s.scalars(taken_q)}
            slot = next((c for c in candidate_slots(org, cs, platform, earliest) if c not in taken), None)
            if not slot:
                continue
            usable = acc is not None and acc.status == "connected"
            status = "scheduled" if usable else "awaiting_manual"
            note = None
            if usable and platform == "tiktok" and (acc.meta or {}).get("require_confirmation", True):
                # TikTok's sharing guidelines: the creator chooses privacy per post.
                status, note = "held", "Confirm TikTok privacy to post"
            job = PublishingJob(org_id=org.id, video_id=video.id, social_account_id=acc.id if acc else None,
                                platform=platform, scheduled_at=slot, idempotency_key=key, status=status,
                                last_error=note)
            s.add(job)
            s.flush()
            history(s, job, "scheduled", at=slot.isoformat(), manual=not usable)
            jobs.append(job)
    if jobs and video.status == "ready":
        video.status = "scheduled"
    return jobs


# ------------------------------------------------------------------------------ production planning
def videos_counted(s: Session, org: Organization, day: dt.date, channel_id=None) -> int:
    q = select(func.count()).select_from(Video).where(Video.org_id == org.id, Video.production_date == day,
                                                      Video.status != "cancelled")
    if channel_id:
        q = q.where(Video.channel_id == channel_id)
    return s.scalar(q) or 0


def month_video_count(s: Session, org: Organization, day: dt.date) -> int:
    start = day.replace(day=1)
    return s.scalar(select(func.count()).select_from(Video).where(
        Video.org_id == org.id, Video.production_date >= start, Video.status != "cancelled")) or 0


def plan_production(s: Session, org: Organization, now: dt.datetime | None = None, force: bool = False,
                    channel_id=None) -> list[Task]:
    """Queue production tasks for today's unfilled channel quotas. Idempotent per channel/day/slot."""
    now = now or dt.datetime.now(dt.UTC)
    st = org_settings(org)
    if org.automation_paused:
        return []
    local = now.astimezone(org_tz(org))
    start = _parse_hhmm(st.get("production_start_time", "06:00")) or dt.time(6)
    if not force and local.time() < start:
        return []
    today = org_today(org, now)
    remaining_day = int(st["daily_video_limit"]) - videos_counted(s, org, today) - _queued_count(s, org, today)
    remaining_month = int(st["monthly_video_limit"]) - month_video_count(s, org, today)
    from .billing import videos_remaining_for_scheduler
    budget = min(remaining_day, remaining_month,
                 videos_remaining_for_scheduler(s, org, _queued_count(s, org, today)))  # plan quota
    q = select(Channel).where(Channel.org_id == org.id, Channel.is_active.is_(True), Channel.daily_target > 0)
    if channel_id:
        q = q.where(Channel.id == channel_id)
    tasks = []
    for ch in s.scalars(q.order_by(Channel.created_at)):
        for slot in range(ch.daily_target):
            if budget <= 0:
                s.flush()
                return tasks
            key = f"produce:{ch.id}:{today.isoformat()}:{slot}"
            if s.scalar(select(Task.id).where(Task.idempotency_key == key)):
                continue
            exists = s.scalar(select(Video.id).where(Video.channel_id == ch.id, Video.production_date == today,
                                                     Video.slot_index == slot))
            if exists:
                continue
            t = Task(org_id=org.id, kind="produce_video", idempotency_key=key, max_attempts=2,
                     payload={"channel_id": str(ch.id), "production_date": today.isoformat(), "slot_index": slot})
            s.add(t)
            tasks.append(t)
            budget -= 1
    s.flush()
    return tasks


def _queued_count(s: Session, org: Organization, day: dt.date) -> int:
    """Production tasks for `day` still queued (not yet turned into video rows)."""
    return s.scalar(select(func.count()).select_from(Task).where(
        Task.org_id == org.id, Task.kind == "produce_video", Task.status == "queued",
        Task.payload["production_date"].astext == day.isoformat())) or 0
