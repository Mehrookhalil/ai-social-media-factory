"""TikTok Content Posting API (Direct Post, FILE_UPLOAD).

* Scope video.publish (approved app). Unaudited apps can only post SELF_ONLY (private).
* Init is limited to 6 requests/minute per user token; status fetch to 30/minute.
* Chunks: 5-64 MB (last chunk up to 128 MB); files < 5 MB upload whole; sequential.
* TikTok's content-sharing guidelines require the user to choose the privacy level for each post,
  so the factory asks for a one-click confirmation in the Publishing Queue by default.

Two posting modes (account setting "post_mode", or per post option "tiktok_mode"):
* "direct": Direct Post (scope video.publish). Public posting needs TikTok's Direct Post audit.
* "inbox":  Upload as a draft (scope video.upload). The video lands in the creator's TikTok inbox; they
  finish the caption, privacy and posting inside the TikTok app. No privacy confirmation here.
  The job waits ("awaiting_user") until TikTok reports the post as complete.
"""
from __future__ import annotations

import httpx

from .base import FatalError, PublishContext, PublishOutcome, RetryableError, raise_for

API = "https://open.tiktokapis.com/v2"
MIN_CHUNK, MAX_CHUNK = 5 * 1024 * 1024, 64 * 1024 * 1024
CHUNK = 10 * 1024 * 1024
INBOX_POLL_SEC = 30 * 60


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}


def _check(r: httpx.Response) -> dict:
    try:
        j = r.json()
    except ValueError:
        raise_for(r, "TikTok")
        raise RetryableError(f"TikTok returned non-JSON ({r.status_code})")
    err = j.get("error", {}) or {}
    code = err.get("code", "ok")
    if code not in ("ok", "", None):
        msg = f"TikTok: {code}: {err.get('message', '')}"
        if code in ("access_token_invalid", "scope_not_authorized", "scope_permission_missed"):
            from .base import AuthError
            raise AuthError(msg)
        if code in ("rate_limit_exceeded", "spam_risk_too_many_posts", "internal_error"):
            raise RetryableError(msg)
        if code == "unaudited_client_can_only_post_to_private_accounts":
            raise FatalError(msg + " — your TikTok app is not audited yet: post with privacy 'SELF_ONLY' or use "
                                   "manual export until TikTok approves the app.")
        raise FatalError(msg)
    raise_for(r, "TikTok")
    return j.get("data", {})


def creator_info(token: str) -> dict:
    return _check(httpx.post(f"{API}/post/publish/creator_info/query/", headers=_h(token), timeout=30))


def chunk_plan(size: int) -> tuple[int, int]:
    if size < MIN_CHUNK:
        return size, 1
    chunk = min(CHUNK, MAX_CHUNK)
    count = max(1, size // chunk)          # TikTok: floor(video_size / chunk_size); last chunk takes the rest
    return chunk, count


def post_mode(ctx: PublishContext) -> str:
    mode = ctx.options.get("tiktok_mode") or ctx.account_meta.get("post_mode") or "direct"
    return mode if mode in ("direct", "inbox") else "direct"


def publish(ctx: PublishContext) -> PublishOutcome:
    st = ctx.state
    if st.get("publish_id") and st.get("uploaded"):
        return _status(ctx)
    size = ctx.video_path.stat().st_size
    chunk, count = chunk_plan(size)
    source = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}
    if post_mode(ctx) == "inbox":
        data = _check(httpx.post(f"{API}/post/publish/inbox/video/init/", headers=_h(ctx.access_token),
                                 json={"source_info": source}, timeout=60))
        st["mode"] = "inbox"
        privacy = None
    else:
        info = creator_info(ctx.access_token)
        privacy = ctx.options.get("privacy_level") or ctx.account_meta.get("privacy_level") or "SELF_ONLY"
        if privacy not in info.get("privacy_level_options", []):
            raise FatalError(f"TikTok privacy '{privacy}' not allowed for this creator; options: "
                             f"{info.get('privacy_level_options')}")
        max_dur = info.get("max_video_post_duration_sec")
        if max_dur and ctx.duration > max_dur:
            raise FatalError(f"Video is {ctx.duration:.0f}s but this TikTok account allows {max_dur}s")
        body = {"post_info": {"title": ctx.description[:2200], "privacy_level": privacy,
                              "disable_comment": bool(info.get("comment_disabled")) or bool(ctx.options.get("disable_comment")),
                              "disable_duet": bool(info.get("duet_disabled")), "disable_stitch": bool(info.get("stitch_disabled")),
                              "video_cover_timestamp_ms": 800, "is_aigc": True,
                              "brand_content_toggle": False, "brand_organic_toggle": False},
                "source_info": source}
        data = _check(httpx.post(f"{API}/post/publish/video/init/", headers=_h(ctx.access_token), json=body, timeout=60))
        st["mode"] = "direct"
    st["publish_id"], upload_url = data["publish_id"], data["upload_url"]
    _upload(ctx, upload_url, size, chunk, count)
    st["uploaded"] = True
    if privacy:
        st["privacy_level"] = privacy
    return _status(ctx)


def _upload(ctx: PublishContext, upload_url: str, size: int, chunk: int, count: int) -> None:
    st = ctx.state
    with open(ctx.video_path, "rb") as f:
        for i in range(count):
            start = i * chunk
            end = size - 1 if i == count - 1 else start + chunk - 1
            f.seek(start)
            payload = f.read(end - start + 1)
            try:
                r = httpx.put(upload_url, content=payload, timeout=600, headers={
                    "Content-Type": "video/mp4", "Content-Length": str(len(payload)),
                    "Content-Range": f"bytes {start}-{end}/{size}"})
            except httpx.HTTPError as exc:
                st.pop("publish_id", None)
                raise RetryableError(f"TikTok chunk {i + 1}/{count} failed: {exc}") from exc
            if r.status_code not in (200, 201, 206):
                st.pop("publish_id", None)
                raise_for(r, "TikTok")
                raise RetryableError(f"TikTok chunk upload returned {r.status_code}")


def _status(ctx: PublishContext) -> PublishOutcome:
    st = ctx.state
    data = _check(httpx.post(f"{API}/post/publish/status/fetch/", headers=_h(ctx.access_token),
                             json={"publish_id": st["publish_id"]}, timeout=30))
    status = data.get("status")
    if status == "FAILED":
        st.clear()
        raise FatalError(f"TikTok publishing failed: {data.get('fail_reason')}")
    if status == "PUBLISH_COMPLETE":
        ids = data.get("publicaly_available_post_id") or []
        post_id = str(ids[0]) if ids else None
        user = ctx.account_meta.get("username")
        url = f"https://www.tiktok.com/@{user}/video/{post_id}" if post_id and user else None
        return PublishOutcome("published", post_id or st["publish_id"], url, state=st,
                              note="" if url else "Published privately (no public post id returned).")
    if status == "SEND_TO_USER_INBOX":
        # The draft is in the creator's TikTok inbox. Only they can post it, from the TikTok app.
        return PublishOutcome("awaiting_user", None, None, state=st, check_after_sec=INBOX_POLL_SEC,
                              note="Draft sent to your TikTok inbox. Open the TikTok app (notifications) to "
                                   "finish and post it.")
    return PublishOutcome("processing", None, None, state=st, check_after_sec=45, note=f"TikTok status {status}")


def video_stats(token: str, video_ids: list[str]) -> dict[str, dict]:
    out = {}
    for i in range(0, len(video_ids), 20):
        data = _check(httpx.post(f"{API}/video/query/", headers=_h(token), timeout=30,
                                 params={"fields": "id,view_count,like_count,comment_count,share_count"},
                                 json={"filters": {"video_ids": video_ids[i:i + 20]}}))
        for v in data.get("videos", []):
            out[str(v["id"])] = {"views": v.get("view_count"), "likes": v.get("like_count"),
                                 "comments": v.get("comment_count"), "shares": v.get("share_count"), "raw": v}
    return out


def user_info(token: str) -> dict:
    r = httpx.get(f"{API}/user/info/", headers=_h(token), timeout=30,
                  params={"fields": "open_id,display_name,username,avatar_url,follower_count"})
    if r.status_code >= 400 or (r.json().get("error", {}).get("code") not in ("ok", None)):
        r = httpx.get(f"{API}/user/info/", headers=_h(token), timeout=30,
                      params={"fields": "open_id,display_name,username"})
    return _check(r).get("user", {})

