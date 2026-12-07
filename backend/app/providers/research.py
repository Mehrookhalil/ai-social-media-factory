"""Free data sources for channel research. Every function returns only what the source returned.

- YouTube Data API v3 (free daily quota, Dec 2026 docs): channels.list / playlistItems.list / videos.list cost
  1 unit each per call; search.list costs 100 units. Default project quota is 10,000 units per day.
- YouTube search suggestions: Google's public autocomplete endpoint (suggestqueries.google.com, ds=yt). It is
  free and keyless but unofficial, so it can change or rate-limit; callers treat failure as "unavailable".
- Google Trends "Trending now" RSS (trends.google.com/trending/rss): public daily trending searches per country.
- Facebook Graph API (Page videos with the Page token) and TikTok Display API (video.list scope).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time

import feedparser
import httpx

from .publishers.base import FatalError, raise_for

YT_API = "https://www.googleapis.com/youtube/v3"
UA = {"User-Agent": "Mozilla/5.0 (compatible; AI-Social-Media-Factory/1.0; channel research)"}


class SourceUnavailable(RuntimeError):
    """A free source could not be reached or refused the request; the UI shows the reason."""


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


_DUR = re.compile(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")


def iso_duration_sec(v: str | None) -> int | None:
    m = _DUR.fullmatch(v or "")
    if not m or not any(m.groups()):
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


# ------------------------------------------------------------------------------------------- YouTube
def yt_my_channel(token: str) -> dict:
    r = httpx.get(f"{YT_API}/channels", params={"part": "snippet,statistics,contentDetails", "mine": "true"},
                  headers=_h(token), timeout=30)
    raise_for(r, "YouTube")
    items = r.json().get("items", [])
    if not items:
        raise FatalError("This Google account has no YouTube channel")
    it = items[0]
    st = it.get("statistics", {})
    return {"id": it["id"], "title": it["snippet"].get("title"), "description": it["snippet"].get("description", ""),
            "created_at": it["snippet"].get("publishedAt"), "country": it["snippet"].get("country"),
            "subscribers": None if st.get("hiddenSubscriberCount") else _int(st.get("subscriberCount")),
            "total_views": _int(st.get("viewCount")), "video_count": _int(st.get("videoCount")),
            "uploads_playlist": (it.get("contentDetails", {}).get("relatedPlaylists") or {}).get("uploads")}


def yt_videos(token: str, ids: list[str]) -> list[dict]:
    out = []
    for i in range(0, len(ids), 50):
        r = httpx.get(f"{YT_API}/videos", params={"part": "snippet,statistics,contentDetails",
                                                  "id": ",".join(ids[i:i + 50])}, headers=_h(token), timeout=30)
        raise_for(r, "YouTube")
        for it in r.json().get("items", []):
            sn, st = it.get("snippet", {}), it.get("statistics", {})
            out.append({"id": it["id"], "title": sn.get("title", ""), "published_at": sn.get("publishedAt"),
                        "channel": sn.get("channelTitle"), "tags": (sn.get("tags") or [])[:30],
                        "duration_sec": iso_duration_sec(it.get("contentDetails", {}).get("duration")),
                        "views": _int(st.get("viewCount")), "likes": _int(st.get("likeCount")),
                        "comments": _int(st.get("commentCount")),
                        "url": f"https://www.youtube.com/watch?v={it['id']}"})
    return out


def yt_my_videos(token: str, uploads_playlist: str | None, limit: int = 200) -> tuple[list[dict], int]:
    """Returns (videos, quota units used). Up to `limit` most recent uploads, each with real statistics."""
    if not uploads_playlist:
        return [], 0
    ids: list[str] = []
    page, units = None, 0
    while len(ids) < limit:
        params = {"part": "contentDetails", "playlistId": uploads_playlist, "maxResults": 50}
        if page:
            params["pageToken"] = page
        r = httpx.get(f"{YT_API}/playlistItems", params=params, headers=_h(token), timeout=30)
        units += 1
        if r.status_code == 404:  # a brand-new channel can have no uploads playlist yet
            break
        raise_for(r, "YouTube")
        j = r.json()
        ids += [it["contentDetails"]["videoId"] for it in j.get("items", []) if it.get("contentDetails")]
        page = j.get("nextPageToken")
        if not page:
            break
    ids = ids[:limit]
    units += (len(ids) + 49) // 50
    return yt_videos(token, ids), units


def yt_niche_search(token: str, query: str, days: int = 30, max_results: int = 15,
                    language: str | None = None) -> list[dict]:
    """Most-viewed videos published in the last `days` for a search term (search.list = 100 units)."""
    after = (dt.datetime.now(dt.UTC) - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    params = {"part": "snippet", "q": query, "type": "video", "order": "viewCount", "publishedAfter": after,
              "maxResults": max_results}
    if language:
        params["relevanceLanguage"] = language
    r = httpx.get(f"{YT_API}/search", params=params, headers=_h(token), timeout=30)
    raise_for(r, "YouTube")
    ids = [it["id"]["videoId"] for it in r.json().get("items", []) if it.get("id", {}).get("videoId")]
    return yt_videos(token, ids) if ids else []


# --------------------------------------------------------------------------------- search suggestions
def youtube_suggestions(query: str, language: str = "en", country: str = "US") -> list[str]:
    try:
        r = httpx.get("https://suggestqueries.google.com/complete/search", timeout=10, headers=UA,
                      params={"client": "firefox", "ds": "yt", "hl": language, "gl": country, "q": query})
    except httpx.HTTPError as exc:
        raise SourceUnavailable(f"YouTube suggestions not reachable: {exc}") from exc
    if r.status_code != 200:
        raise SourceUnavailable(f"YouTube suggestions returned HTTP {r.status_code}")
    return parse_suggestions(r.text)


def parse_suggestions(text: str) -> list[str]:
    """Accepts the JSON form ["q", ["s1", ...]] and the JSONP form window.google.ac.h(["q", [["s1",0], ...]])."""
    t = text.strip()
    m = re.match(r"^[\w.$]+\((.*)\)\s*;?$", t, re.S)
    if m:
        t = m.group(1)
    try:
        data = json.loads(t)
    except json.JSONDecodeError as exc:
        raise SourceUnavailable("YouTube suggestions returned an unexpected format") from exc
    if not isinstance(data, list) or len(data) < 2 or not isinstance(data[1], list):
        raise SourceUnavailable("YouTube suggestions returned an unexpected format")
    out = []
    for item in data[1]:
        s = item[0] if isinstance(item, list) and item else item
        if isinstance(s, str) and s.strip():
            out.append(s.strip())
    return out


def expand_suggestions(seeds: list[str], language: str = "en", max_requests: int = 15) -> tuple[list[dict], str | None]:
    """Autocomplete for each seed and a few question forms. Returns ([{query, suggestions}], error or None)."""
    out, err, n = [], None, 0
    for seed in seeds:
        for q in (seed, f"how to {seed}", f"why {seed}", f"{seed} for beginners", f"best {seed}"):
            if n >= max_requests:
                return out, err
            n += 1
            try:
                sug = youtube_suggestions(q, language)
            except SourceUnavailable as exc:
                return out, str(exc)
            if sug:
                out.append({"query": q, "suggestions": sug[:10]})
            time.sleep(0.2)  # be polite to a free endpoint
    return out, err


# -------------------------------------------------------------------------------------- Google Trends
def google_trending_now(geo: str = "US") -> list[dict]:
    try:
        r = httpx.get("https://trends.google.com/trending/rss", params={"geo": geo}, timeout=15, headers=UA,
                      follow_redirects=True)
    except httpx.HTTPError as exc:
        raise SourceUnavailable(f"Google Trends not reachable: {exc}") from exc
    if r.status_code != 200:
        raise SourceUnavailable(f"Google Trends returned HTTP {r.status_code}")
    feed = feedparser.parse(r.content)
    return [{"query": e.get("title", "").strip(), "approx_traffic": e.get("ht_approx_traffic"),
             "published_at": e.get("published")} for e in feed.entries if e.get("title")]


# ------------------------------------------------------------------------------------------- Facebook
def fb_page_videos(token: str, page_id: str, graph_version: str, limit: int = 60) -> list[dict]:
    base = f"https://graph.facebook.com/{graph_version}"
    fields = ("id,title,description,created_time,length,permalink_url,"
              "likes.summary(true).limit(0),comments.summary(true).limit(0)")
    r = httpx.get(f"{base}/{page_id}/videos", params={"fields": fields, "limit": min(limit, 100),
                                                     "access_token": token}, timeout=30)
    if r.status_code >= 400:
        raise_for(r, "Facebook")
    out = []
    for v in r.json().get("data", []):
        title = (v.get("title") or (v.get("description") or "").split("\n")[0])[:150]
        item = {"id": v["id"], "title": title, "published_at": v.get("created_time"),
                "duration_sec": int(v["length"]) if v.get("length") else None,
                "likes": (v.get("likes") or {}).get("summary", {}).get("total_count"),
                "comments": (v.get("comments") or {}).get("summary", {}).get("total_count"),
                "views": None, "url": ("https://www.facebook.com" + v["permalink_url"])
                if str(v.get("permalink_url", "")).startswith("/") else v.get("permalink_url")}
        ins = httpx.get(f"{base}/{v['id']}/video_insights", params={"access_token": token}, timeout=30)
        if ins.status_code == 200:
            for m in ins.json().get("data", []):
                val = (m.get("values") or [{}])[0].get("value")
                if m.get("name") in ("total_video_views", "fb_reels_total_plays", "blue_reels_play_count") \
                        and isinstance(val, (int, float)) and item["views"] is None:
                    item["views"] = int(val)
        out.append(item)
    return out


def fb_page_info(token: str, page_id: str, graph_version: str) -> dict:
    r = httpx.get(f"https://graph.facebook.com/{graph_version}/{page_id}",
                  params={"fields": "name,about,category,followers_count,fan_count", "access_token": token}, timeout=30)
    raise_for(r, "Facebook")
    j = r.json()
    return {"title": j.get("name"), "description": j.get("about") or "", "category": j.get("category"),
            "subscribers": j.get("followers_count", j.get("fan_count")), "total_views": None, "video_count": None}


# --------------------------------------------------------------------------------------------- TikTok
def tiktok_videos(token: str, limit: int = 100) -> list[dict]:
    fields = "id,title,video_description,create_time,duration,view_count,like_count,comment_count,share_count,share_url"
    out, cursor = [], None
    while len(out) < limit:
        body = {"max_count": 20}
        if cursor:
            body["cursor"] = cursor
        r = httpx.post("https://open.tiktokapis.com/v2/video/list/", params={"fields": fields}, json=body,
                       headers=_h(token), timeout=30)
        j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        code = (j.get("error") or {}).get("code")
        if r.status_code >= 400 or code not in (None, "ok"):
            msg = (j.get("error") or {}).get("message") or r.text[:300]
            if code in ("scope_not_authorized", "access_token_invalid") or r.status_code in (401, 403):
                raise FatalError(f"TikTok: {code or r.status_code} ({msg}). Reconnect TikTok with the video.list scope.")
            raise_for(r, "TikTok")
            raise FatalError(f"TikTok: {code} ({msg})")
        data = j.get("data") or {}
        for v in data.get("videos", []):
            ts = v.get("create_time")
            out.append({"id": str(v["id"]), "title": (v.get("title") or v.get("video_description") or "")[:150],
                        "published_at": dt.datetime.fromtimestamp(ts, dt.UTC).isoformat() if ts else None,
                        "duration_sec": v.get("duration"), "views": v.get("view_count"), "likes": v.get("like_count"),
                        "comments": v.get("comment_count"), "shares": v.get("share_count"), "url": v.get("share_url")})
        if not data.get("has_more"):
            break
        cursor = data.get("cursor")
    return out[:limit]
