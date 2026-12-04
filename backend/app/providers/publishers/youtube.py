"""YouTube Data API v3: resumable upload + custom thumbnail + statistics.

Quota (Dec 2026 docs): videos.insert has its own bucket of 100 uploads/day per project;
thumbnails.set costs 50 units and videos.list 1 unit out of the default 10,000 units/day.
"""
from __future__ import annotations

import httpx

from .base import (FatalError, PublishContext, PublishOutcome, RetryableError, raise_for)

UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
API = "https://www.googleapis.com/youtube/v3"
CHUNK = 8 * 1024 * 1024  # must be a multiple of 256 KiB

CATEGORY_IDS = {"film & animation": "1", "people & blogs": "22", "comedy": "23", "entertainment": "24",
                "news & politics": "25", "howto & style": "26", "education": "27", "science & technology": "28",
                "sports": "17", "music": "10", "gaming": "20"}


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def publish(ctx: PublishContext) -> PublishOutcome:
    total = ctx.video_path.stat().st_size
    session = ctx.state.get("session_url")
    if not session:
        body = {
            "snippet": {"title": ctx.title[:100] or "Untitled", "description": ctx.description[:5000],
                        "tags": ctx.tags[:30], "categoryId": CATEGORY_IDS.get((ctx.category or "").lower(), "27"),
                        "defaultLanguage": ctx.language, "defaultAudioLanguage": ctx.language},
            "status": {"privacyStatus": ctx.account_meta.get("privacy", "public"),
                       "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True},
        }
        r = httpx.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"}, json=body,
                       headers={**_h(ctx.access_token), "X-Upload-Content-Length": str(total),
                                "X-Upload-Content-Type": "video/mp4"}, timeout=60)
        raise_for(r, "YouTube")
        session = r.headers.get("Location")
        if not session:
            raise RetryableError("YouTube did not return an upload session")
        ctx.state["session_url"] = session
        offset = 0
    else:  # resume: ask how much YouTube already has
        r = httpx.put(session, headers={**_h(ctx.access_token), "Content-Range": f"bytes */{total}"}, timeout=60)
        if r.status_code in (200, 201):
            return _done(ctx, r.json())
        if r.status_code == 404:
            ctx.state.pop("session_url", None)
            raise RetryableError("YouTube upload session expired; restarting")
        rng = r.headers.get("Range")
        offset = int(rng.split("-")[1]) + 1 if rng else 0

    while offset < total:
        end = min(offset + CHUNK, total) - 1
        with open(ctx.video_path, "rb") as f:
            f.seek(offset)
            data = f.read(end - offset + 1)
        try:
            r = httpx.put(session, content=data, timeout=300,
                          headers={**_h(ctx.access_token), "Content-Length": str(len(data)),
                                   "Content-Range": f"bytes {offset}-{end}/{total}", "Content-Type": "video/mp4"})
        except httpx.HTTPError as exc:
            raise RetryableError(f"YouTube upload interrupted at byte {offset}: {exc}") from exc
        if r.status_code == 308:
            rng = r.headers.get("Range")
            offset = int(rng.split("-")[1]) + 1 if rng else 0
            continue
        if r.status_code in (200, 201):
            return _done(ctx, r.json())
        raise_for(r, "YouTube")
    raise RetryableError("YouTube upload ended without confirmation")


def _done(ctx: PublishContext, video: dict) -> PublishOutcome:
    vid = video.get("id")
    if not vid:
        raise FatalError(f"YouTube returned no video id: {video}")
    note = ""
    if ctx.thumbnail_path and ctx.thumbnail_path.exists():
        try:
            r = httpx.post(f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set", params={"videoId": vid},
                           content=ctx.thumbnail_path.read_bytes(), timeout=60,
                           headers={**_h(ctx.access_token), "Content-Type": "image/jpeg"})
            if r.status_code >= 400:
                note = f"Custom thumbnail not set ({r.status_code}): the channel may need phone verification."
        except httpx.HTTPError as exc:
            note = f"Custom thumbnail upload failed: {exc}"
    short = ctx.aspect_ratio == "9:16" and ctx.duration <= 180
    url = f"https://www.youtube.com/shorts/{vid}" if short else f"https://www.youtube.com/watch?v={vid}"
    status = (video.get("status") or {}).get("uploadStatus")
    return PublishOutcome("published", vid, url, state={"upload_status": status}, note=note)


def fetch_stats(token: str, video_ids: list[str]) -> dict[str, dict]:
    out = {}
    for i in range(0, len(video_ids), 50):
        r = httpx.get(f"{API}/videos", params={"part": "statistics", "id": ",".join(video_ids[i:i + 50])},
                      headers=_h(token), timeout=30)
        raise_for(r, "YouTube")
        for it in r.json().get("items", []):
            s = it.get("statistics", {})
            out[it["id"]] = {"views": _int(s.get("viewCount")), "likes": _int(s.get("likeCount")),
                             "comments": _int(s.get("commentCount")), "raw": s}
    return out


def fetch_channel(token: str) -> dict:
    r = httpx.get(f"{API}/channels", params={"part": "snippet,statistics", "mine": "true"}, headers=_h(token),
                  timeout=30)
    raise_for(r, "YouTube")
    items = r.json().get("items", [])
    if not items:
        raise FatalError("This Google account has no YouTube channel")
    it = items[0]
    st = it.get("statistics", {})
    return {"id": it["id"], "title": it["snippet"]["title"], "handle": it["snippet"].get("customUrl"),
            "followers": None if st.get("hiddenSubscriberCount") else _int(st.get("subscriberCount")), "raw": st}


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None
