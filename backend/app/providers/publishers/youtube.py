"""YouTube Data API v3: resumable upload + custom thumbnail + statistics.

Quota (Dec 2026 docs): videos.insert has its own bucket of 100 uploads/day per project;
thumbnails.set costs 50 units and videos.list 1 unit out of the default 10,000 units/day.
"""
from __future__ import annotations

import datetime as dt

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


PRIVACY = ("public", "unlisted", "private")
# YouTube's reasons for refusing an upload, in words a creator understands.
REJECTIONS = {"duplicate": "YouTube rejected it as a duplicate of a video already on this channel",
              "copyright": "YouTube rejected it for copyright", "length": "the video is longer than this channel allows "
              "(verify the channel to upload videos over 15 minutes)", "termsOfUse": "YouTube rejected it under its "
              "Terms of Service", "inappropriate": "YouTube rejected it as inappropriate",
              "uploaderAccountSuspended": "the YouTube account is suspended", "uploaderAccountClosed":
              "the YouTube account is closed", "trademark": "YouTube rejected it for trademark reasons",
              "legal": "YouTube rejected it for legal reasons", "claim": "YouTube rejected it after a claim"}
PROCESSING_GIVE_UP = dt.timedelta(minutes=45)


def privacy_for(ctx: PublishContext) -> str:
    """Per-post choice first (Studio post dialog), then the account's default."""
    p = ctx.options.get("privacy") or ctx.account_meta.get("privacy") or "public"
    return p if p in PRIVACY else "public"


def publish(ctx: PublishContext) -> PublishOutcome:
    if ctx.state.get("video_id"):          # uploaded already: only check YouTube's processing result
        return check_processing(ctx)
    total = ctx.video_path.stat().st_size
    session = ctx.state.get("session_url")
    if not session:
        body = {
            "snippet": {"title": ctx.title[:100] or "Untitled", "description": ctx.description[:5000],
                        "tags": ctx.tags[:30], "categoryId": CATEGORY_IDS.get((ctx.category or "").lower(), "27"),
                        "defaultLanguage": ctx.language, "defaultAudioLanguage": ctx.language},
            "status": {"privacyStatus": privacy_for(ctx),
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
    """Upload finished. The video only counts as published once YouTube has processed it (or at least
    accepted it): a duplicate or copyright rejection arrives after the upload."""
    vid = video.get("id")
    if not vid:
        raise FatalError(f"YouTube returned no video id: {video}")
    note = ""
    if ctx.thumbnail_path and ctx.thumbnail_path.exists():
        try:
            r = httpx.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set", params={"videoId": vid},
                           content=ctx.thumbnail_path.read_bytes(), timeout=60,
                           headers={**_h(ctx.access_token), "Content-Type": "image/jpeg"})
            if r.status_code >= 400:
                note = f"Custom thumbnail not set ({r.status_code}): the channel may need phone verification."
        except httpx.HTTPError as exc:
            note = f"Custom thumbnail upload failed: {exc}"
    ctx.state.pop("session_url", None)
    ctx.state.update({"video_id": vid, "uploaded_at": dt.datetime.now(dt.UTC).isoformat(), "thumb_note": note,
                      "upload_status": (video.get("status") or {}).get("uploadStatus")})
    return PublishOutcome("processing", vid, None, state=ctx.state, check_after_sec=60,
                          note="Uploaded; waiting for YouTube to process the video")


def _url(ctx: PublishContext, vid: str) -> str:
    short = ctx.aspect_ratio == "9:16" and ctx.duration <= 180
    return f"https://www.youtube.com/shorts/{vid}" if short else f"https://www.youtube.com/watch?v={vid}"


def check_processing(ctx: PublishContext) -> PublishOutcome:
    st = ctx.state
    vid = st["video_id"]
    r = httpx.get(f"{API}/videos", params={"part": "status,processingDetails", "id": vid},
                  headers=_h(ctx.access_token), timeout=30)
    raise_for(r, "YouTube")
    items = r.json().get("items", [])
    try:
        age = dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(st.get("uploaded_at", ""))
    except ValueError:
        age = PROCESSING_GIVE_UP
    note = st.get("thumb_note") or ""
    if not items:
        if age < dt.timedelta(minutes=10):   # the API can lag a little right after an upload
            return PublishOutcome("processing", vid, None, state=st, check_after_sec=60)
        st.clear()
        raise FatalError(f"YouTube video {vid} no longer exists (it was deleted or removed)")
    status = items[0].get("status") or {}
    up = status.get("uploadStatus")
    st["upload_status"] = up
    if up in ("rejected", "failed", "deleted"):
        st.clear()   # a retry must upload again, not keep re-checking a refused video
    if up == "rejected":
        reason = status.get("rejectionReason") or "unknown"
        raise FatalError(f"YouTube did not accept the video: {REJECTIONS.get(reason, reason)}")
    if up in ("failed", "deleted"):
        raise FatalError(f"YouTube processing {up}: {status.get('failureReason') or 'no reason given'}")
    if up == "processed":
        if status.get("privacyStatus") and status["privacyStatus"] != "public":
            note = (note + " " if note else "") + f"Posted as {status['privacyStatus']} on YouTube."
        return PublishOutcome("published", vid, _url(ctx, vid), state=st, note=note)
    if age >= PROCESSING_GIVE_UP:   # accepted and live at its URL; YouTube may still be making HD versions
        return PublishOutcome("published", vid, _url(ctx, vid), state=st,
                              note=(note + " " if note else "") + "YouTube is still processing the video; "
                                   "it may take a while before it plays in high quality.")
    return PublishOutcome("processing", vid, None, state=st, check_after_sec=90,
                          note=f"YouTube processing ({up or 'uploaded'})")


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
