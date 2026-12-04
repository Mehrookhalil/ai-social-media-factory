"""Collects real metrics from platform APIs and computes recommendations from actual history.
A metric a platform does not return stays NULL; nothing is estimated or invented."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Analytics, PublishingJob, SocialAccount, Video
from ..providers.publishers import meta, tiktok, youtube
from ..providers.publishers.base import PublishError
from .common import org_tz, record_usage
from .oauth import OAuthError, refresh_if_needed


def collect_for_org(s: Session, org_id, max_age_days: int = 60) -> dict:
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=max_age_days)
    jobs = s.scalars(select(PublishingJob).where(PublishingJob.org_id == org_id, PublishingJob.status == "published",
                                                 PublishingJob.external_id.isnot(None),
                                                 PublishingJob.social_account_id.isnot(None),
                                                 PublishingJob.published_at >= since)).all()
    by_acc: dict = defaultdict(list)
    for j in jobs:
        by_acc[j.social_account_id].append(j)
    accounts = s.scalars(select(SocialAccount).where(SocialAccount.org_id == org_id,
                                                     SocialAccount.status == "connected")).all()
    summary = {"posts": 0, "accounts": 0, "errors": []}
    for acc in accounts:
        try:
            token = refresh_if_needed(s, acc)
        except (PublishError, OAuthError) as exc:
            summary["errors"].append(f"{acc.name}: {exc}")
            continue
        acc_jobs = by_acc.get(acc.id, [])
        try:
            stats = _fetch_posts(acc, token, acc_jobs)
            for j in acc_jobs:
                st = stats.get(j.external_id)
                if st is None:
                    continue
                video = s.get(Video, j.video_id)
                s.add(Analytics(org_id=org_id, channel_id=video.channel_id if video else None,
                                social_account_id=acc.id, publishing_job_id=j.id, platform=acc.platform, scope="post",
                                external_id=j.external_id, views=st.get("views"), likes=st.get("likes"),
                                comments=st.get("comments"), shares=st.get("shares"), saves=st.get("saves"),
                                raw=st.get("raw") or {}))
                summary["posts"] += 1
            acct = _fetch_account(acc, token)
            if acct:
                s.add(Analytics(org_id=org_id, social_account_id=acc.id, platform=acc.platform, scope="account",
                                external_id=acc.external_id, followers=acct.get("followers"), raw=acct.get("raw") or {}))
                summary["accounts"] += 1
            record_usage(s, org_id, acc.platform, "platform", "analytics", units=max(1, len(acc_jobs)))
        except PublishError as exc:
            summary["errors"].append(f"{acc.name}: {exc}")
    return summary


def _fetch_posts(acc: SocialAccount, token: str, jobs: list[PublishingJob]) -> dict[str, dict]:
    ids = [j.external_id for j in jobs]
    if not ids:
        return {}
    if acc.platform == "youtube":
        return youtube.fetch_stats(token, ids)
    if acc.platform == "tiktok":
        numeric = [i for i in ids if i.isdigit()]   # private posts have no public id
        return tiktok.video_stats(token, numeric) if numeric else {}
    out = {}
    for i in ids:
        try:
            out[i] = meta.fb_video_stats(token, i) if acc.platform == "facebook" else meta.ig_media_stats(token, i)
        except PublishError:
            continue
    return out


def _fetch_account(acc: SocialAccount, token: str) -> dict | None:
    if acc.platform == "youtube":
        return youtube.fetch_channel(token)
    if acc.platform == "tiktok":
        u = tiktok.user_info(token)
        return {"followers": u.get("follower_count"), "raw": u}
    if acc.platform == "facebook":
        return meta.fb_page_stats(token, acc.external_id)
    if acc.platform == "instagram":
        return meta.ig_account_stats(token, acc.external_id)
    return None


# ------------------------------------------------------------------------------ optimisation
def latest_post_metrics(s: Session, org_id) -> list[dict]:
    """Latest snapshot per published job joined with production facts."""
    rows = s.execute(select(Analytics, PublishingJob, Video).join(
        PublishingJob, PublishingJob.id == Analytics.publishing_job_id).join(Video, Video.id == PublishingJob.video_id)
        .where(Analytics.org_id == org_id, Analytics.scope == "post")
        .order_by(Analytics.publishing_job_id, Analytics.captured_at.desc())).all()
    seen, out = set(), []
    for a, j, v in rows:
        if j.id in seen:
            continue
        seen.add(j.id)
        out.append({"job": j, "video": v, "views": a.views, "likes": a.likes, "comments": a.comments,
                    "shares": a.shares})
    return out


def recommendations(s: Session, org, min_samples: int = 5) -> dict:
    data = [d for d in latest_post_metrics(s, org.id) if d["views"] is not None]
    if len(data) < min_samples:
        return {"enough_data": False, "samples": len(data), "needed": min_samples, "items": []}
    tz = org_tz(org)
    items = []
    overall = median(d["views"] for d in data)

    def group(key):
        g = defaultdict(list)
        for d in data:
            k = key(d)
            if k is not None:
                g[k].append(d["views"])
        return {k: (median(v), len(v)) for k, v in g.items() if len(v) >= 2}

    def best(name, groups, fmt):
        if len(groups) < 2:
            return
        k, (med, n) = max(groups.items(), key=lambda kv: kv[1][0])
        if overall and med > overall * 1.15:
            items.append({"area": name, "recommendation": fmt(k), "evidence":
                          f"median {med:,.0f} views over {n} posts vs {overall:,.0f} overall"})

    best("Posting time", group(lambda d: d["job"].published_at.astimezone(tz).hour if d["job"].published_at else None),
         lambda h: f"Posts published around {h:02d}:00 ({tz.key}) perform best; add more slots near that hour.")
    best("Duration", group(lambda d: _dur_bucket(float(d["video"].duration_sec or 0))),
         lambda b: f"Videos of {b} perform best; adjust channel duration targets toward it.")
    best("Video style", group(lambda d: d["video"].production_mode), lambda m: f"The '{m}' production mode performs best.")
    best("Platform", group(lambda d: d["job"].platform), lambda p: f"{p.title()} gives the most views per post.")
    best("Channel", group(lambda d: str(d["video"].channel_id)), lambda c: f"Channel {c[:8]} leads; consider raising its daily quota.")
    eng = [((d["likes"] or 0) + (d["comments"] or 0)) / d["views"] for d in data if d["views"]]
    if eng:
        items.append({"area": "Engagement", "recommendation": "Median engagement rate across posts.",
                      "evidence": f"{median(eng) * 100:.2f}% (likes+comments / views)"})
    return {"enough_data": True, "samples": len(data), "items": items,
            "note": "Recommendations are suggestions only; settings are never changed automatically."}


def _dur_bucket(sec: float) -> str:
    for lim, label in ((30, "15-30s"), (60, "30-60s"), (180, "1-3 min"), (300, "3-5 min"), (600, "5-10 min")):
        if sec <= lim:
            return label
    return "10+ min"
