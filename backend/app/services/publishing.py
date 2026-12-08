"""Publishing executor: claims due jobs, uploads through official APIs, retries with backoff and only
marks a job published after the platform confirms it."""
from __future__ import annotations

import datetime as dt
import logging
import uuid

from sqlalchemy import or_, select, text

from ..core.config import get_settings
from ..db.models import Caption, Organization, PublishingJob, SocialAccount, Thumbnail, Video
from ..db.session import system_session
from ..providers.publishers import meta, tiktok, youtube
from ..providers.publishers.base import AuthError, PublishContext, PublishError
from .common import abs_path, notify, record_usage
from .oauth import OAuthError, refresh_if_needed
from .scheduling import history

log = logging.getLogger("factory.publishing")

PUBLISHERS = {"youtube": youtube.publish, "facebook": meta.publish_facebook, "instagram": meta.publish_instagram,
              "tiktok": tiktok.publish}
BACKOFF_MIN = [2, 10, 30, 120, 360]
STALE_LOCK = dt.timedelta(minutes=45)
# A TikTok draft waits in the creator's inbox; stop checking after this and ask for the post link instead.
AWAITING_USER_MAX = dt.timedelta(days=7)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class CheckpointState(dict):
    """Publisher state that is saved to the job the moment it changes.

    Upload sessions (YouTube session URL, Meta video id, TikTok publish id) must survive a worker crash
    mid-upload; otherwise the retry starts a brand-new upload and the video is posted twice."""

    def __init__(self, job_id, options: dict, *args, **kw):
        super().__init__(*args, **kw)
        self.pop("options", None)
        self._job_id, self._options = job_id, options

    def _save(self) -> None:
        try:
            with system_session() as s:
                job = s.get(PublishingJob, self._job_id)
                if job is not None:
                    job.platform_state = {**dict(self), "options": self._options}
        except Exception:  # noqa: BLE001 - a failed checkpoint must not break the upload itself
            log.exception("could not checkpoint publishing state for job %s", self._job_id)

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self._save()

    def __delitem__(self, key):
        super().__delitem__(key)
        self._save()

    def pop(self, key, *default):
        had = key in self
        value = super().pop(key, *default)
        if had and hasattr(self, "_job_id"):
            self._save()
        return value

    def update(self, *args, **kw):
        super().update(*args, **kw)
        self._save()

    def clear(self):
        super().clear()
        self._save()


def claim_due_jobs(limit: int = 3) -> list[uuid.UUID]:
    now = _now()
    with system_session() as s:
        if get_settings().global_kill_switch:
            return []
        # recover jobs stuck in "processing" because a worker died mid-upload
        s.execute(text("update publishing_jobs set locked_at = null where status='processing' and locked_at < :t"),
                  {"t": now - STALE_LOCK})
        q = (select(PublishingJob).join(Organization, Organization.id == PublishingJob.org_id)
             .where(Organization.automation_paused.is_(False),
                    or_(PublishingJob.status == "scheduled",
                        PublishingJob.status.in_(("processing", "awaiting_user")) & PublishingJob.locked_at.is_(None)),
                    PublishingJob.scheduled_at <= now,
                    or_(PublishingJob.next_attempt_at.is_(None), PublishingJob.next_attempt_at <= now))
             .order_by(PublishingJob.scheduled_at).limit(limit).with_for_update(skip_locked=True, of=PublishingJob))
        jobs = s.scalars(q).all()
        for j in jobs:
            j.status, j.locked_at = "processing", now
        return [j.id for j in jobs]


def publish_job(job_id) -> str:
    with system_session() as s:
        job = s.get(PublishingJob, job_id)
        if job.status == "published":
            return job.status
        video = s.get(Video, job.video_id)
        acc = s.get(SocialAccount, job.social_account_id) if job.social_account_id else None
        if not acc or acc.status != "connected":
            job.status, job.locked_at = "awaiting_manual", None
            job.last_error = "Account not connected: export and publish manually, or reconnect"
            history(s, job, "manual_required", reason=job.last_error)
            return job.status
        if video.status in ("held", "failed", "cancelled") or not video.file_path:
            job.status, job.locked_at, job.last_error = "held", None, f"Video is {video.status}"
            history(s, job, "held", reason=job.last_error)
            return job.status
        cap = s.scalar(select(Caption).where(Caption.video_id == video.id, Caption.platform == job.platform))
        kind = "youtube" if job.platform == "youtube" else "vertical"
        thumb = s.scalar(select(Thumbnail).where(Thumbnail.video_id == video.id, Thumbnail.kind == kind,
                                                 Thumbnail.is_selected.is_(True)))
        try:
            token = refresh_if_needed(s, acc)
        except (AuthError, OAuthError) as exc:
            _fail(s, job, acc, str(exc), retryable=False, auth=True)
            return job.status
        ctx = PublishContext(
            platform=job.platform, account_external_id=acc.external_id, account_meta=acc.meta or {},
            access_token=token, video_path=abs_path(video.file_path), title=(cap.title if cap else video.title),
            description=(cap.description if cap else video.title), tags=(cap.tags if cap else []),
            hashtags=(cap.hashtags if cap else []), category=(cap.category if cap else None),
            language=(cap.language if cap else "en"),
            thumbnail_path=abs_path(thumb.file_path) if thumb else None, aspect_ratio=video.aspect_ratio,
            duration=float(video.duration_sec or 0),
            state=CheckpointState(job.id, (job.platform_state or {}).get("options", {}), job.platform_state or {}),
            options=dict((job.platform_state or {}).get("options", {})))
        job.attempts += 1
        history(s, job, "attempt", attempt=job.attempts)
        acc_id, platform = acc.id, job.platform
    # Upload outside any DB transaction (can take minutes).
    outcome, error = None, None
    try:
        outcome = PUBLISHERS[platform](ctx)
    except Exception as exc:  # noqa: BLE001 - handled below
        error = exc
    with system_session() as s:
        job = s.get(PublishingJob, job_id)
        acc = s.get(SocialAccount, acc_id)
        video = s.get(Video, job.video_id)
        if isinstance(error, PublishError):
            exc = error
            job.platform_state = {**ctx.state, "options": ctx.options}
            _fail(s, job, acc, str(exc), retryable=exc.retryable, auth=isinstance(exc, AuthError))
            return job.status
        if error is not None:  # network bugs etc. are retried, never silently "published"
            job.platform_state = {**ctx.state, "options": ctx.options}
            _fail(s, job, acc, f"Unexpected error: {error}", retryable=True)
            return job.status
        job.platform_state = {**outcome.state, "options": ctx.options}
        record_usage(s, job.org_id, job.platform, "platform", "publish_step")
        if outcome.status == "published":
            job.status, job.locked_at, job.published_at = "published", None, _now()
            job.external_id, job.external_url, job.last_error = outcome.external_id, outcome.url, None
            acc.last_published_at = job.published_at
            history(s, job, "published", external_id=outcome.external_id, url=outcome.url, note=outcome.note)
            if outcome.note:
                notify(s, job.org_id, f"{job.platform.title()} note", outcome.note, "warning", "/published")
            others = s.scalars(select(PublishingJob.status).where(PublishingJob.video_id == video.id)).all()
            if all(x in ("published", "cancelled") for x in others):
                v = s.get(Video, video.id)
                v.status = "published"
        elif outcome.status == "awaiting_user":
            job.attempts -= 1  # waiting for the creator is not a failed attempt
            first = (job.platform_state or {}).get("awaiting_since")
            since = dt.datetime.fromisoformat(first) if first else _now()
            job.platform_state = {**job.platform_state, "awaiting_since": since.isoformat()}
            job.locked_at = None
            if _now() - since > AWAITING_USER_MAX:
                job.status, job.next_attempt_at = "awaiting_manual", None
                job.last_error = ("The TikTok draft was not posted within 7 days. Post it in the TikTok app, "
                                  "then paste the post link here to mark it published.")
                history(s, job, "awaiting_user_expired")
                notify(s, job.org_id, "TikTok draft still waiting", job.last_error, "warning", "/queue")
            else:
                job.status, job.last_error = "awaiting_user", outcome.note or None
                job.next_attempt_at = _now() + dt.timedelta(seconds=outcome.check_after_sec)
                if not first:
                    history(s, job, "awaiting_user", note=outcome.note)
                    notify(s, job.org_id, f"Finish your {job.platform.title()} post", outcome.note, "info", "/queue")
        else:
            job.status, job.locked_at = "processing", None
            job.next_attempt_at = _now() + dt.timedelta(seconds=outcome.check_after_sec)
            job.attempts -= 1  # status polling is not a failed attempt
            history(s, job, "platform_processing", note=outcome.note)
        return job.status


def _fail(s, job: PublishingJob, acc: SocialAccount | None, err: str, retryable: bool, auth: bool = False) -> None:
    job.last_error, job.locked_at = err[:2000], None
    history(s, job, "error", error=err[:1000], attempt=job.attempts, retryable=retryable)
    if auth and acc:
        acc.status, acc.last_error = "expired", err[:500]
    if retryable and job.attempts < job.max_attempts:
        job.status = "scheduled"
        job.next_attempt_at = _now() + dt.timedelta(minutes=BACKOFF_MIN[min(job.attempts, len(BACKOFF_MIN) - 1)])
        return
    job.status = "failed"
    notify(s, job.org_id, f"Publishing failed on {job.platform}", err[:800], "error", "/queue")


def retry_job(s, job: PublishingJob) -> None:
    if job.status not in ("failed", "held", "awaiting_manual", "cancelled"):
        raise ValueError("Only failed, held, manual or cancelled jobs can be retried")
    job.status, job.attempts, job.next_attempt_at, job.last_error = "scheduled", 0, None, None
    if job.scheduled_at < _now():
        job.scheduled_at = _now()
    history(s, job, "retry_requested")


def confirm_manual(s, job: PublishingJob, url: str, external_id: str | None = None) -> None:
    """Operator published by hand and supplies the real post URL."""
    job.status, job.external_url, job.external_id = "published", url, external_id
    job.published_at, job.last_error = _now(), None
    history(s, job, "manual_published", url=url)
    others = s.scalars(select(PublishingJob.status).where(PublishingJob.video_id == job.video_id)).all()
    if all(x in ("published", "cancelled") for x in others):
        s.get(Video, job.video_id).status = "published"

