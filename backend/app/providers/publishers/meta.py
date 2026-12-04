"""Meta Graph API: Facebook Page Reels and Instagram Reels (resumable upload, no public URL needed).

Facebook Page Reels: 3-90s, 9:16, max 30 API-published reels per Page per 24h.
Instagram: 50 API-published posts per rolling 24h (GET /{ig-user-id}/content_publishing_limit).
"""
from __future__ import annotations

import httpx

from ...core.config import get_settings
from .base import FatalError, PublishContext, PublishOutcome, RetryableError, raise_for

GRAPH = "https://graph.facebook.com"
RUPLOAD = "https://rupload.facebook.com"


def _v() -> str:
    return get_settings().meta_graph_version


def _graph_error(r: httpx.Response, platform: str) -> None:
    if r.status_code < 400:
        return
    try:
        err = r.json().get("error", {})
    except ValueError:
        err = {}
    code = err.get("code")
    msg = f"{platform}: {err.get('message', r.text[:300])} (code {code})"
    if code in (190, 102):
        from .base import AuthError
        raise AuthError(msg)
    if code in (4, 17, 32, 613) or err.get("is_transient") or r.status_code >= 500:
        raise RetryableError(msg)
    if code == 9 or "limit" in msg.lower():
        raise RetryableError(msg + " — publishing limit reached, retrying later")
    raise FatalError(msg)


# ------------------------------------------------------------------------------------ Facebook Reels
def publish_facebook(ctx: PublishContext) -> PublishOutcome:
    page_id, token, st = ctx.account_external_id, ctx.access_token, ctx.state
    if st.get("phase") == "finished":
        return _fb_check(ctx)
    if not st.get("video_id"):
        r = httpx.post(f"{GRAPH}/{_v()}/{page_id}/video_reels", json={"upload_phase": "start", "access_token": token},
                       timeout=60)
        _graph_error(r, "Facebook")
        st["video_id"] = r.json()["video_id"]
        st["offset"] = 0
    total = ctx.video_path.stat().st_size
    if st.get("phase") != "uploaded":
        with open(ctx.video_path, "rb") as f:
            f.seek(st.get("offset", 0))
            data = f.read()
        try:
            r = httpx.post(f"{RUPLOAD}/video-upload/{_v()}/{st['video_id']}", content=data, timeout=900,
                           headers={"Authorization": f"OAuth {token}", "offset": str(st.get("offset", 0)),
                                    "file_size": str(total), "Content-Type": "application/octet-stream"})
        except httpx.HTTPError as exc:
            raise RetryableError(f"Facebook upload interrupted: {exc}") from exc
        if r.status_code >= 400:
            _resume_offset(ctx)
            _graph_error(r, "Facebook")
        st["phase"] = "uploaded"
    r = httpx.post(f"{GRAPH}/{_v()}/{page_id}/video_reels", timeout=60, params={
        "access_token": token, "video_id": st["video_id"], "upload_phase": "finish", "video_state": "PUBLISHED",
        "description": ctx.description[:5000], "title": ctx.title[:250]})
    _graph_error(r, "Facebook")
    if not r.json().get("success"):
        raise RetryableError(f"Facebook finish step not confirmed: {r.text[:200]}")
    st["phase"] = "finished"
    return _fb_check(ctx)


def _resume_offset(ctx: PublishContext) -> None:
    try:
        r = httpx.get(f"{GRAPH}/{_v()}/{ctx.state['video_id']}", params={"fields": "status",
                                                                         "access_token": ctx.access_token}, timeout=30)
        ctx.state["offset"] = int(r.json()["status"]["uploading_phase"].get("bytes_transfered", 0))
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        pass


def _fb_check(ctx: PublishContext) -> PublishOutcome:
    vid = ctx.state["video_id"]
    r = httpx.get(f"{GRAPH}/{_v()}/{vid}", params={"fields": "status,permalink_url",
                                                   "access_token": ctx.access_token}, timeout=30)
    _graph_error(r, "Facebook")
    j = r.json()
    status = j.get("status", {})
    if status.get("video_status") == "error" or (status.get("processing_phase") or {}).get("status") == "error":
        raise FatalError(f"Facebook processing failed: {status}")
    pub = (status.get("publishing_phase") or {}).get("status")
    if pub == "complete":
        link = j.get("permalink_url")
        url = f"https://www.facebook.com{link}" if link and link.startswith("/") else link
        return PublishOutcome("published", vid, url or f"https://www.facebook.com/reel/{vid}", state=ctx.state)
    return PublishOutcome("processing", vid, None, state=ctx.state, check_after_sec=60,
                          note=f"Facebook status: {status.get('video_status')}/{pub}")


# ------------------------------------------------------------------------------------ Instagram Reels
def publish_instagram(ctx: PublishContext) -> PublishOutcome:
    ig_id, token, st = ctx.account_external_id, ctx.access_token, ctx.state
    if st.get("media_id"):
        return _ig_permalink(ctx)
    if not st.get("container_id"):
        params = {"media_type": "REELS", "upload_type": "resumable", "caption": ctx.description[:2200],
                  "share_to_feed": "true", "access_token": token, "thumb_offset": "800"}
        r = httpx.post(f"{GRAPH}/{_v()}/{ig_id}/media", params=params, timeout=60)
        _graph_error(r, "Instagram")
        j = r.json()
        st["container_id"], st["upload_uri"] = j["id"], j.get("uri")
    if not st.get("uploaded"):
        total = ctx.video_path.stat().st_size
        uri = st.get("upload_uri") or f"{RUPLOAD}/ig-api-upload/{_v()}/{st['container_id']}"
        try:
            r = httpx.post(uri, content=ctx.video_path.read_bytes(), timeout=900,
                           headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(total)})
        except httpx.HTTPError as exc:
            raise RetryableError(f"Instagram upload interrupted: {exc}") from exc
        _graph_error(r, "Instagram")
        st["uploaded"] = True
    r = httpx.get(f"{GRAPH}/{_v()}/{st['container_id']}", params={"fields": "status_code,status",
                                                                   "access_token": token}, timeout=30)
    _graph_error(r, "Instagram")
    code = r.json().get("status_code")
    if code in ("ERROR", "EXPIRED"):
        st.clear()
        raise FatalError(f"Instagram container {code}: {r.json().get('status')}")
    if code != "FINISHED":
        return PublishOutcome("processing", None, None, state=st, check_after_sec=60,
                              note=f"Instagram processing ({code})")
    r = httpx.post(f"{GRAPH}/{_v()}/{ig_id}/media_publish", params={"creation_id": st["container_id"],
                                                                     "access_token": token}, timeout=60)
    _graph_error(r, "Instagram")
    st["media_id"] = r.json()["id"]
    return _ig_permalink(ctx)


def _ig_permalink(ctx: PublishContext) -> PublishOutcome:
    mid = ctx.state["media_id"]
    r = httpx.get(f"{GRAPH}/{_v()}/{mid}", params={"fields": "permalink", "access_token": ctx.access_token},
                  timeout=30)
    url = r.json().get("permalink") if r.status_code == 200 else None
    return PublishOutcome("published", mid, url, state=ctx.state)


# ------------------------------------------------------------------------------------ insights
def fb_video_stats(token: str, video_id: str) -> dict:
    r = httpx.get(f"{GRAPH}/{_v()}/{video_id}", timeout=30, params={
        "fields": "likes.summary(true).limit(0),comments.summary(true).limit(0)", "access_token": token})
    _graph_error(r, "Facebook")
    j = r.json()
    out = {"likes": j.get("likes", {}).get("summary", {}).get("total_count"),
           "comments": j.get("comments", {}).get("summary", {}).get("total_count"), "views": None, "raw": {}}
    ins = httpx.get(f"{GRAPH}/{_v()}/{video_id}/video_insights", params={"access_token": token}, timeout=30)
    if ins.status_code == 200:
        for m in ins.json().get("data", []):
            val = (m.get("values") or [{}])[0].get("value")
            out["raw"][m.get("name")] = val
            if m.get("name") in ("blue_reels_play_count", "fb_reels_total_plays", "total_video_views") and \
                    isinstance(val, (int, float)) and out["views"] is None:
                out["views"] = int(val)
    return out


def fb_page_stats(token: str, page_id: str) -> dict:
    r = httpx.get(f"{GRAPH}/{_v()}/{page_id}", params={"fields": "followers_count,fan_count",
                                                       "access_token": token}, timeout=30)
    _graph_error(r, "Facebook")
    j = r.json()
    return {"followers": j.get("followers_count", j.get("fan_count")), "raw": j}


def ig_media_stats(token: str, media_id: str) -> dict:
    r = httpx.get(f"{GRAPH}/{_v()}/{media_id}", params={"fields": "like_count,comments_count",
                                                        "access_token": token}, timeout=30)
    _graph_error(r, "Instagram")
    j = r.json()
    out = {"likes": j.get("like_count"), "comments": j.get("comments_count"), "views": None, "shares": None,
           "saves": None, "raw": dict(j)}
    ins = httpx.get(f"{GRAPH}/{_v()}/{media_id}/insights", params={"metric": "views,reach,saved,shares",
                                                                   "access_token": token}, timeout=30)
    if ins.status_code == 200:
        for m in ins.json().get("data", []):
            val = (m.get("values") or [{}])[0].get("value", m.get("total_value", {}).get("value"))
            out["raw"][m["name"]] = val
            key = {"views": "views", "saved": "saves", "shares": "shares"}.get(m["name"])
            if key and isinstance(val, (int, float)):
                out[key] = int(val)
    return out


def ig_account_stats(token: str, ig_id: str) -> dict:
    r = httpx.get(f"{GRAPH}/{_v()}/{ig_id}", params={"fields": "followers_count,username",
                                                     "access_token": token}, timeout=30)
    _graph_error(r, "Instagram")
    return {"followers": r.json().get("followers_count"), "raw": r.json()}


__all__ = ["publish_facebook", "publish_instagram", "fb_video_stats", "fb_page_stats", "ig_media_stats",
           "ig_account_stats", "raise_for"]
