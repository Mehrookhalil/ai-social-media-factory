"""Channel research: analyze a connected channel first, then suggest keywords and ranking title ideas.

Order of work (each step is saved so the UI can show progress):
  1. Own channel: every recent upload with its real views / likes / comments (platform APIs).
  2. Patterns: top performers by views per day, formats, cadence, title patterns, the channel's own keywords.
  3. Niche demand (free): most-viewed recent YouTube videos for the niche keywords, YouTube search
     suggestions, Google Trends daily trending searches filtered to the niche.
  4. Gaps: searched / trending terms the channel has not covered yet.
  5. Title ideas: the local LLM writes titles from steps 1-4 only; each idea lists the real signals behind it.

Nothing is estimated. A source that fails is reported as unavailable with its reason.
"""
from __future__ import annotations

import datetime as dt
import re
import time
import uuid
from collections import Counter, defaultdict
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..db.models import (Channel, ChannelInsight, ChannelSettings, ChannelSocialAccount, ContentTopic, Organization,
                         SocialAccount, Task)
from ..providers import research as rs
from ..providers.llm.base import LLMError
from ..providers.publishers.base import PublishError
from . import content_checks as cc
from .common import notify, org_tz, record_usage
from .oauth import OAuthError, refresh_if_needed
from .providers import ProviderBlocked, get_llm

ANALYZABLE = ("youtube", "facebook", "tiktok")
SHORT_MAX_SEC = 180
MAX_SEEDS = 3

STOP = set("""a about above after again against all am an and any are as at be because been before being below between
both but by can could did do does doing down during each few for from further had has have having he her here hers
herself him himself his how i if in into is it its itself just me more most my myself no nor not now of off on once
only or other our ours ourselves out over own same she should so some such than that the their theirs them themselves
then there these they this those through to too under until up very was we were what when where which while who whom
why will with would you your yours yourself yourselves vs via get got gets make makes made new video videos shorts short
full part episode ep official watch day days one two 1 2 3 4 5 6 7 8 9 10 really thing things way ways
""".split())
WORD = re.compile(r"[a-z0-9][a-z0-9'’-]*")


class InsightError(RuntimeError):
    pass


# --------------------------------------------------------------------------------------------- text
def words(text: str) -> list[str]:
    toks = [w.strip("'’-") for w in WORD.findall((text or "").lower().replace("#", " "))]
    return [w for w in toks if w and w not in STOP and not w.isdigit() and len(w) > 2]


def terms(text: str) -> list[str]:
    """Single keywords plus adjacent two-word phrases (stop words removed)."""
    w = words(text)
    return list(dict.fromkeys(w + [f"{a} {b}" for a, b in zip(w, w[1:])]))


def _parse_ts(v) -> dt.datetime | None:
    if not v:
        return None
    try:
        t = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=dt.UTC)
    except ValueError:
        return None


def _views_per_day(v: dict, now: dt.datetime) -> float | None:
    ts = _parse_ts(v.get("published_at"))
    if v.get("views") is None or not ts:
        return None
    return round(v["views"] / max(1.0, (now - ts).total_seconds() / 86400), 1)


def _med(vals) -> float | None:
    vals = [x for x in vals if x is not None]
    return round(median(vals), 1) if vals else None


# ----------------------------------------------------------------------------------------- analysis
def analyze_videos(videos: list[dict], now: dt.datetime | None = None, tz=dt.UTC) -> dict:
    """Pure statistics over real per-video numbers. Groups smaller than 3 videos are not compared."""
    now = now or dt.datetime.now(dt.UTC)
    vids = []
    for v in videos:
        v = dict(v)
        v["views_per_day"] = _views_per_day(v, now)
        if v.get("views"):
            eng = (v.get("likes") or 0) + (v.get("comments") or 0)
            v["engagement_rate"] = round(100 * eng / v["views"], 2)
        else:
            v["engagement_rate"] = None
        v["format"] = None if v.get("duration_sec") is None else ("short" if v["duration_sec"] <= SHORT_MAX_SEC else "long")
        vids.append(v)
    with_views = [v for v in vids if v.get("views") is not None]
    out: dict = {
        "video_count": len(vids),
        "videos_with_views": len(with_views),
        "total_views": sum(v["views"] for v in with_views) if with_views else None,
        "median_views": _med(v["views"] for v in with_views),
        "median_engagement_rate": _med(v["engagement_rate"] for v in vids),
        "total_likes": sum(v.get("likes") or 0 for v in vids) if any(v.get("likes") is not None for v in vids) else None,
        "total_comments": sum(v.get("comments") or 0 for v in vids) if any(v.get("comments") is not None for v in vids) else None,
        "notes": [],
    }
    if not vids:
        out["notes"].append("No videos yet. The ideas below come from niche research only.")
    elif len(vids) < 5:
        out["notes"].append(f"Only {len(vids)} video(s) so far, so patterns are not reliable yet. "
                            "Niche research carries more weight for now.")
    if vids and not with_views:
        out["notes"].append("The platform did not return view counts for these videos, so ranking uses likes and comments.")

    def rank_key(v):
        return (v["views_per_day"] if v["views_per_day"] is not None else -1,
                (v.get("likes") or 0) + (v.get("comments") or 0))
    ranked = sorted(vids, key=rank_key, reverse=True)
    keep = ("id", "title", "url", "published_at", "views", "likes", "comments", "views_per_day", "engagement_rate",
            "format", "duration_sec")
    out["top"] = [{k: v.get(k) for k in keep} for v in ranked[:5]]
    out["weakest"] = [{k: v.get(k) for k in keep} for v in ranked[-3:][::-1]] if len(vids) >= 6 else []
    out["recent"] = [{k: v.get(k) for k in keep} for v in sorted(
        vids, key=lambda v: v.get("published_at") or "", reverse=True)[:10]]

    # formats
    fm = {}
    for f in ("short", "long"):
        g = [v for v in vids if v["format"] == f]
        if g:
            fm[f] = {"count": len(g), "median_views": _med(v.get("views") for v in g),
                     "median_views_per_day": _med(v["views_per_day"] for v in g)}
    out["formats"] = fm

    # cadence
    dates = sorted(t for t in (_parse_ts(v.get("published_at")) for v in vids) if t)
    cad = {"last_30_days": sum(1 for t in dates if t >= now - dt.timedelta(days=30)),
           "last_90_days": sum(1 for t in dates if t >= now - dt.timedelta(days=90)),
           "first_upload": dates[0].isoformat() if dates else None,
           "last_upload": dates[-1].isoformat() if dates else None}
    if len(dates) >= 3:
        gaps = [(b - a).total_seconds() / 86400 for a, b in zip(dates, dates[1:])]
        cad["median_days_between_uploads"] = round(median(gaps), 1)
    out["cadence"] = cad

    # weekday (local time) – only with enough uploads
    if len(with_views) >= 8:
        by_day = defaultdict(list)
        for v in with_views:
            t = _parse_ts(v.get("published_at"))
            if t:
                by_day[t.astimezone(tz).strftime("%A")].append(v["views_per_day"])
        out["weekdays"] = sorted(({"day": d, "videos": len(x), "median_views_per_day": _med(x)}
                                  for d, x in by_day.items() if len(x) >= 2),
                                 key=lambda r: r["median_views_per_day"] or 0, reverse=True)

    # title patterns – compare groups only when both sides have 3+ videos
    pats = []
    def compare(label, pred):
        a = [v for v in with_views if pred(v["title"])]
        b = [v for v in with_views if not pred(v["title"])]
        if len(a) >= 3 and len(b) >= 3:
            pats.append({"pattern": label, "with": len(a), "without": len(b),
                         "median_views_per_day_with": _med(v["views_per_day"] for v in a),
                         "median_views_per_day_without": _med(v["views_per_day"] for v in b)})
    compare("Number in title", lambda t: bool(re.search(r"\d", t or "")))
    compare("Question title", lambda t: "?" in (t or "") or (t or "").lower().split(" ")[0] in
            ("why", "how", "what", "when", "which", "who", "is", "are", "can", "does", "do", "should"))
    compare("“You/your” in title", lambda t: bool(re.search(r"\byou(r)?\b", (t or "").lower())))
    out["title_patterns"] = pats
    if vids:
        out["median_title_length"] = _med(len(v["title"] or "") for v in vids)

    # the channel's own keywords, with the median views/day of the videos that use them
    kw = defaultdict(list)
    for v in vids:
        for t in terms(v["title"]) + [w.lower() for w in (v.get("tags") or [])[:15]]:
            kw[t].append(v["views_per_day"])
    rows = [{"term": t, "videos": len(x), "median_views_per_day": _med(x)} for t, x in kw.items()
            if len(x) >= 2 or (len(vids) < 5 and " " in t)]
    rows.sort(key=lambda r: (r["videos"], r["median_views_per_day"] or 0), reverse=True)
    out["keywords"] = rows[:25]
    return out


def analyze_niche(niche: list[dict], own_titles: list[str], now: dt.datetime | None = None) -> dict:
    """Recent most-viewed videos in the niche (other channels) and the terms they share."""
    now = now or dt.datetime.now(dt.UTC)
    seen, vids = set(), []
    for v in niche:
        if v["id"] in seen:
            continue
        seen.add(v["id"])
        vids.append({**v, "views_per_day": _views_per_day(v, now)})
    vids.sort(key=lambda v: v["views_per_day"] or 0, reverse=True)
    weight, count = Counter(), Counter()
    for v in vids:
        for t in terms(v["title"]):
            count[t] += 1
            weight[t] += v["views_per_day"] or 0
    own = set(t for title in own_titles for t in terms(title))
    rows = [{"term": t, "videos": count[t], "views_per_day": round(weight[t]), "covered_by_you": t in own}
            for t in count if count[t] >= 2]
    rows.sort(key=lambda r: r["views_per_day"], reverse=True)
    keep = ("id", "title", "channel", "url", "published_at", "views", "likes", "comments", "views_per_day",
            "duration_sec")
    return {"videos": [{k: v.get(k) for k in keep} for v in vids[:15]], "keywords": rows[:30]}


def find_gaps(own_titles: list[str], niche_keywords: list[dict], suggestions: list[dict]) -> list[dict]:
    """Searched or high-view terms that none of the channel's titles cover yet."""
    own_words = set(w for t in own_titles for w in words(t))
    gaps, seen = [], set()
    for row in niche_keywords:
        if " " in row["term"] and not set(row["term"].split()) <= own_words and row["term"] not in seen:
            seen.add(row["term"])
            gaps.append({"term": row["term"], "signal": f"{row['videos']} recent top videos, "
                                                         f"{row['views_per_day']:,} views/day combined",
                         "source": "youtube_niche"})
    for grp in suggestions:
        for sug in grp["suggestions"]:
            ws = set(words(sug))
            if len(ws) >= 2 and not ws <= own_words and sug not in seen:
                seen.add(sug)
                gaps.append({"term": sug, "signal": f"YouTube suggests it for “{grp['query']}”",
                             "source": "youtube_suggest"})
    return gaps[:40]


# ------------------------------------------------------------------------------------------- seeds
def pick_seeds(user_seeds: list[str], channel: Channel | None, own: dict) -> list[str]:
    seeds = [s.strip().lower() for s in user_seeds if s and s.strip()]
    if channel and channel.niche:
        seeds += [x.strip().lower() for x in re.split(r"[,/;|]", channel.niche) if x.strip()]
    phrases = [r["term"] for r in own.get("keywords", []) if " " in r["term"]]
    singles = [r["term"] for r in own.get("keywords", []) if " " not in r["term"]]
    seeds += phrases[:2] + singles[:2]
    return list(dict.fromkeys(s for s in seeds if len(s) >= 3))[:MAX_SEEDS]


# -------------------------------------------------------------------------------------------- ideas
IDEA_SYSTEM = ("You are a YouTube strategist. Write video titles that match what people actually search for. "
               "Use ONLY the search phrases, niche titles and channel data you are given. Never invent statistics, "
               "numbers of views, studies, prices or news. No clickbait that the video cannot deliver. "
               "No medical or financial promises. Output JSON only.")
IDEA_SCHEMA = {"type": "object", "properties": {"ideas": {"type": "array", "items": {
    "type": "object", "properties": {"title": {"type": "string"}, "keyword": {"type": "string"},
                                     "why": {"type": "string"}, "format": {"type": "string"}},
    "required": ["title", "keyword", "why"]}}}, "required": ["ideas"]}


def build_idea_prompt(channel_name: str, niche: str, language: str, own: dict, niche_data: dict,
                      suggestions: list[dict], gaps: list[dict], trends: list[dict], count: int) -> str:
    top = "\n".join(f"- {v['title']} ({v['views'] if v['views'] is not None else 'n/a'} views)"
                    for v in own.get("top", [])) or "(no videos yet)"
    nv = "\n".join(f"- {v['title']} — {v.get('channel') or ''} ({v['views']:,} views)"
                   for v in niche_data.get("videos", [])[:12] if v.get("views") is not None) or "(not available)"
    sug = "\n".join(f"- {s}" for g in suggestions for s in g["suggestions"][:6])[:3000] or "(not available)"
    gp = "\n".join(f"- {g['term']}" for g in gaps[:20]) or "(none found)"
    tr = "\n".join(f"- {t['query']}" for t in trends[:8]) or "(none matched the niche today)"
    fmt = ", ".join(f"{k}: {v['count']} videos" for k, v in own.get("formats", {}).items()) or "unknown"
    return f"""Channel: {channel_name}
Niche: {niche or '(not set)'}
Language: {language}
Existing formats: {fmt}

The channel's best-performing videos so far:
{top}

Most-viewed videos in this niche from the last 30 days (other channels):
{nv}

Real YouTube search suggestions (what people type):
{sug}

Searched topics this channel has NOT covered yet:
{gp}

Google daily trending searches related to the niche:
{tr}

Write {count} distinct video titles for this channel. Each title must target one real search phrase from the lists
above (put it in "keyword"), stay under 70 characters, and be specific. Prefer the uncovered topics. In "why" give one
short sentence that names the signal from the lists above. "format": "short" or "long".
JSON: {{"ideas":[{{"title":"...","keyword":"...","why":"...","format":"long"}}]}}"""


def evidence_for(title: str, keyword: str, suggestions: list[dict], niche_data: dict, gaps: list[dict]) -> list[str]:
    tw = set(words(title)) | set(words(keyword))
    ev = []
    for g in suggestions:
        for s in g["suggestions"]:
            sw = set(words(s))
            if len(sw) >= 2 and len(sw & tw) >= max(2, -(-len(sw) * 3 // 5)):  # 2+ words and >= 60% shared
                ev.append(f"YouTube search suggestion: “{s}”")
                break
        if len(ev) >= 2:
            break
    for v in niche_data.get("videos", []):
        vw = set(words(v["title"]))
        if len(vw & tw) >= 2 and v.get("views") is not None:
            ev.append(f"Similar recent video: “{v['title'][:70]}” ({v['views']:,} views)")
            break
    for g in gaps:
        if set(words(g["term"])) and set(words(g["term"])) <= tw:
            ev.append("Not covered on your channel yet")
            break
    return ev


def make_ideas(s: Session, org: Organization, cs: ChannelSettings | None, prompt_args: dict, count: int = 15
               ) -> tuple[list[dict], str | None]:
    try:
        llm = get_llm(s, org, cs.llm_provider if cs else None)
        t0 = time.monotonic()
        res = llm.generate_json(IDEA_SYSTEM, build_idea_prompt(**prompt_args, count=count), schema=IDEA_SCHEMA)
        record_usage(s, org.id, res.provider, "llm", "channel_ideas", units=1, tokens_in=res.tokens_in,
                     tokens_out=res.tokens_out, seconds=time.monotonic() - t0, cost_usd=res.cost_usd)
    except (LLMError, ProviderBlocked) as exc:
        return [], f"The AI writer is not available, so no titles were written: {exc}"
    ideas, seen = [], []
    for it in res.data.get("ideas", []):
        title = re.sub(r"\s+", " ", str(it.get("title", ""))).strip().strip('"')[:100]
        if len(title) < 8 or any(cc.topic_similarity(title, x) >= 0.75 for x in seen):
            continue
        seen.append(title)
        kw = str(it.get("keyword", "")).strip()[:80]
        ev = evidence_for(title, kw, prompt_args["suggestions"], prompt_args["niche_data"], prompt_args["gaps"])
        ideas.append({"title": title, "keyword": kw, "why": str(it.get("why", "")).strip()[:300],
                      "format": it.get("format") if it.get("format") in ("short", "long") else None,
                      "evidence": ev, "provider": res.provider, "model": res.model})
    ideas.sort(key=lambda i: len(i["evidence"]), reverse=True)
    return ideas, None if ideas else "The AI writer returned no usable titles. Try “Analyze again”."


# ---------------------------------------------------------------------------------------- pipeline
def linked_channel(s: Session, acc: SocialAccount) -> Channel | None:
    cid = s.scalar(select(ChannelSocialAccount.channel_id).where(ChannelSocialAccount.social_account_id == acc.id)
                   .limit(1))
    return s.get(Channel, cid) if cid else None


def queue_analysis(s: Session, org_id, acc: SocialAccount, channel_id=None, seeds: list[str] | None = None
                   ) -> ChannelInsight | None:
    if acc.platform not in ANALYZABLE:
        return None
    if not channel_id:
        ch = linked_channel(s, acc)
        channel_id = ch.id if ch else None
    ins = ChannelInsight(org_id=org_id, social_account_id=acc.id, channel_id=channel_id, platform=acc.platform,
                         status="queued", step="Waiting for the worker", seeds=[x.strip()[:60] for x in (seeds or [])
                                                                              if x.strip()][:MAX_SEEDS])
    s.add(ins)
    s.flush()
    s.add(Task(org_id=org_id, kind="channel_analysis", idempotency_key=f"insight:{ins.id}", max_attempts=1, priority=1,
               payload={"insight_id": str(ins.id)}))
    return ins


def _step(s: Session, ins: ChannelInsight, text: str) -> None:
    """Progress is written in its own short transaction so the UI sees it while the next step runs."""
    from ..db.session import system_session
    with system_session() as s2:
        row = s2.get(ChannelInsight, ins.id)
        if row:
            row.status, row.step = "running", text


def _youtube_token_for_research(s: Session, org_id, acc: SocialAccount) -> tuple[str | None, str | None]:
    yt_acc = acc if acc.platform == "youtube" else s.scalar(
        select(SocialAccount).where(SocialAccount.org_id == org_id, SocialAccount.platform == "youtube",
                                    SocialAccount.status == "connected").limit(1))
    if not yt_acc:
        return None, "Connect a YouTube account to research what is ranking in your niche (free YouTube API quota)."
    try:
        return refresh_if_needed(s, yt_acc), None
    except (PublishError, OAuthError) as exc:
        return None, f"YouTube niche research skipped: {exc}"


def run_analysis(s: Session, insight_id: uuid.UUID) -> ChannelInsight:
    ins = s.get(ChannelInsight, insight_id)
    if not ins:
        raise InsightError("Analysis not found")
    acc = s.get(SocialAccount, ins.social_account_id)
    org = s.get(Organization, ins.org_id)
    channel = s.get(Channel, ins.channel_id) if ins.channel_id else linked_channel(s, acc)
    cs = s.get(ChannelSettings, channel.id) if channel else None
    language = (channel.language if channel else None) or "en"
    now = dt.datetime.now(dt.UTC)
    report: dict = {"generated_at": now.isoformat(), "account": {"name": acc.name, "platform": acc.platform},
                    "sources": {}, "notes": []}
    try:
        # 1. own channel ---------------------------------------------------------------------------------
        _step(s, ins, "Reading your channel and every recent video")
        token = refresh_if_needed(s, acc)
        if acc.platform == "youtube":
            info = rs.yt_my_channel(token)
            videos, units = rs.yt_my_videos(token, info.pop("uploads_playlist", None))
            record_usage(s, org.id, "youtube", "platform", "research_channel", units=units + 1)
            report["sources"]["channel"] = {"ok": True, "label": "YouTube Data API (your channel)",
                                            "detail": f"{len(videos)} videos read, {units + 1} quota units"}
        elif acc.platform == "facebook":
            v = get_settings().meta_graph_version
            info = rs.fb_page_info(token, acc.external_id, v)
            videos = rs.fb_page_videos(token, acc.external_id, v)
            report["sources"]["channel"] = {"ok": True, "label": "Facebook Graph API (your Page videos)",
                                            "detail": f"{len(videos)} videos read"}
        else:
            info = {"title": acc.name, "subscribers": None, "total_views": None, "video_count": None}
            videos = rs.tiktok_videos(token)
            info["video_count"] = len(videos)
            report["sources"]["channel"] = {"ok": True, "label": "TikTok Display API (video.list)",
                                            "detail": f"{len(videos)} videos read"}
        report["channel"] = info

        # 2. patterns ------------------------------------------------------------------------------------
        _step(s, ins, "Finding your top performers and patterns")
        own = analyze_videos(videos, now, org_tz(org))
        report["own"] = own
        own_titles = [v["title"] for v in videos]

        # 3. niche demand --------------------------------------------------------------------------------
        seeds = pick_seeds(list(ins.seeds or []), channel, own)
        report["seeds"] = seeds
        niche_raw: list[dict] = []
        if not seeds:
            report["notes"].append("No niche keywords yet: link this account to a channel with a niche, or type "
                                   "2–3 keywords and press “Analyze again”.")
        _step(s, ins, "Checking what ranks in your niche on YouTube")
        yt_token, why = _youtube_token_for_research(s, org.id, acc) if seeds else (None, None)
        if seeds and yt_token:
            errs = []
            for q in seeds:
                try:
                    niche_raw += rs.yt_niche_search(yt_token, q, language=language)
                    record_usage(s, org.id, "youtube", "platform", "research_search", units=101)
                except PublishError as exc:
                    errs.append(str(exc)[:200])
                    break
            report["sources"]["niche"] = {"ok": bool(niche_raw) or not errs,
                                          "label": "YouTube search, most viewed in the last 30 days",
                                          "detail": errs[0] if errs else f"{len(seeds)} searches, ~{101 * len(seeds)} quota units"}
        elif seeds:
            report["sources"]["niche"] = {"ok": False, "label": "YouTube niche search", "detail": why}
        niche_data = analyze_niche(niche_raw, own_titles, now)
        report["niche"] = niche_data

        _step(s, ins, "Collecting real YouTube search suggestions")
        suggestions, sug_err = rs.expand_suggestions(seeds, language) if seeds else ([], None)
        report["suggestions"] = suggestions
        if seeds:
            report["sources"]["suggestions"] = {
                "ok": bool(suggestions), "label": "YouTube search suggestions (free, unofficial endpoint)",
                "detail": sug_err or f"{sum(len(g['suggestions']) for g in suggestions)} phrases"}

        _step(s, ins, "Checking Google Trends")
        try:
            trending = rs.google_trending_now("US")
            niche_words = set(w for q in seeds for w in words(q)) | set(
                r["term"] for r in niche_data["keywords"][:15] if " " not in r["term"])
            related = [t for t in trending if set(words(t["query"])) & niche_words]
            report["trends"] = related[:10]
            report["sources"]["trends"] = {"ok": True, "label": "Google Trends “Trending now” (US, daily RSS)",
                                           "detail": f"{len(trending)} trending searches today, {len(related)} match your niche"}
        except rs.SourceUnavailable as exc:
            report["trends"] = []
            report["sources"]["trends"] = {"ok": False, "label": "Google Trends", "detail": str(exc)}

        # 4. gaps ----------------------------------------------------------------------------------------
        gaps = find_gaps(own_titles, niche_data["keywords"], suggestions)
        report["gaps"] = gaps
        # keyword list for the UI: searched phrases first, then high-view niche terms
        kws, seen = [], set()
        for g in suggestions:
            for sug in g["suggestions"][:5]:
                if sug not in seen:
                    seen.add(sug)
                    kws.append({"keyword": sug, "source": "YouTube search suggestion",
                                "covered_by_you": set(words(sug)) <= set(w for t in own_titles for w in words(t))})
        for r in niche_data["keywords"][:15]:
            if r["term"] not in seen:
                seen.add(r["term"])
                kws.append({"keyword": r["term"], "source": f"{r['videos']} top niche videos · "
                                                            f"{r['views_per_day']:,} views/day",
                            "covered_by_you": r["covered_by_you"]})
        report["keywords"] = kws[:40]

        # 5. ideas ---------------------------------------------------------------------------------------
        _step(s, ins, "Writing title ideas with your AI writer")
        if not (suggestions or niche_data["videos"] or own["video_count"]):
            ideas, idea_err = [], "Not enough real data to base titles on yet. Add niche keywords and analyze again."
        else:
            ideas, idea_err = make_ideas(s, org, cs, {
                "channel_name": info.get("title") or acc.name, "niche": channel.niche if channel else ", ".join(seeds),
                "language": language, "own": own, "niche_data": niche_data, "suggestions": suggestions,
                "gaps": gaps, "trends": report["trends"]})
        report["ideas"] = ideas
        if idea_err:
            report["ideas_error"] = idea_err
        s.refresh(ins)
        ins.error = None
        ins.report, ins.status, ins.step, ins.finished_at = report, "done", "Finished", dt.datetime.now(dt.UTC)
        notify(s, org.id, f"Channel analysis ready: {acc.name}",
               f"{own['video_count']} videos analyzed, {len(ideas)} title ideas.", "info", f"/research?account={acc.id}")
    except (PublishError, OAuthError) as exc:
        report["notes"].append(str(exc))
        s.refresh(ins)
        ins.report, ins.status, ins.error = report, "failed", str(exc)[:1000]
        ins.step, ins.finished_at = "Stopped", dt.datetime.now(dt.UTC)
        notify(s, org.id, f"Channel analysis failed: {acc.name}", str(exc)[:500], "warning", "/research")
    return ins


def add_titles_as_topics(s: Session, org_id, channel: Channel, titles: list[dict]) -> list[ContentTopic]:
    created = []
    existing = list(s.scalars(select(ContentTopic.title).where(ContentTopic.channel_id == channel.id)))
    for t in titles:
        title = str(t.get("title", "")).strip()[:200]
        if len(title) < 3:
            continue
        fp = cc.fingerprint(title)
        if s.scalar(select(ContentTopic.id).where(ContentTopic.channel_id == channel.id,
                                                  ContentTopic.fingerprint == fp)) or title in existing:
            continue
        angle = "; ".join(x for x in [f"Target search: {t.get('keyword')}" if t.get("keyword") else "",
                                      str(t.get("why") or "")] if x)[:500]
        # topic.sources stays empty: scripts treat it as factual citations, and search signals are not facts.
        topic = ContentTopic(org_id=org_id, channel_id=channel.id, title=title, angle=angle, source="research",
                             fingerprint=fp)
        s.add(topic)
        created.append(topic)
        existing.append(title)
    s.flush()
    return created


def mark_failed(insight_id, message: str) -> None:
    from ..db.session import system_session
    with system_session() as s:
        row = s.get(ChannelInsight, insight_id)
        if row and row.status in ("queued", "running"):
            row.status, row.error, row.step = "failed", message[:1000], "Stopped"
            row.finished_at = dt.datetime.now(dt.UTC)
