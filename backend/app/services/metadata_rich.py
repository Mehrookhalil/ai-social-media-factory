"""YouTube / Facebook metadata in a proven creator format:

    Title (+ 2 alternatives) · hook with emojis · "In this video you'll learn" checklist ·
    chapters timed from the real render · comment question · subscribe / save / share ·
    sources (only real ones) · disclaimer · hashtags · US-English search tags.

The LLM writes the creative parts (titles, hook, checklist, question, hashtags, tags) as JSON;
everything factual (chapters, sources, disclaimer, limits) is assembled here, so nothing is invented.
"""
from __future__ import annotations

import re

SCHEMA = {
    "type": "object",
    "properties": {
        "titles": {"type": "array", "items": {"type": "string"}},
        "hook": {"type": "string"},
        "learn": {"type": "array", "items": {"type": "string"}},
        "question": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "facebook_hashtags": {"type": "array", "items": {"type": "string"}},
        "tags": {"type": "array", "items": {"type": "string"}},
        "facebook_caption": {"type": "string"},
        "tiktok_caption": {"type": "string"},
        "category": {"type": "string"},
    },
    "required": ["titles", "hook", "learn", "question", "hashtags", "facebook_hashtags", "tags", "facebook_caption"],
}

SYSTEM = """You are a YouTube growth expert writing metadata for an educational explainer video.
Titles: 3 different options, each under 70 characters, the main search keyword in the first words,
curiosity-driven, honest (no clickbait lies), may end with ONE fitting emoji or a short "(A, B, C)" list of
what it covers. Hook: 2 short sentences with 1-2 emojis that make people click "more".
Learn: 5 to 7 checklist points, each under 80 characters, in the order the video covers them.
Question: one friendly question that invites comments. Hashtags: 8 for YouTube (no spaces, start with #).
facebook_hashtags: 3 extra hashtags that suit Facebook Reels. Tags: 12 to 15 search phrases people in the
United States actually type into YouTube (US English spelling, lowercase, 2-6 words each, most important
first). facebook_caption: 2-3 short lines for a Facebook post with 1-2 emojis. tiktok_caption: under 150
characters. NEVER invent statistics, studies or sources. Output JSON only."""


def _has_emoji(t: str) -> bool:
    return any(ord(ch) >= 0x2600 for ch in t)


def _c(x) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()


def ts(sec: float) -> str:
    sec = int(max(0, sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def chapters(raw: list[dict], duration: float | None) -> list[tuple[float, str]]:
    """YouTube chapter rules: first at 0:00, at least 3, each at least 10 s long."""
    items: list[tuple[float, str]] = []
    for ch in raw or []:
        layout = ch.get("layout")
        if layout == "cta":
            continue
        title = "Intro" if layout == "hook" or not items else ("Recap" if layout == "recap" else _c(ch.get("title")))
        if not title:
            continue
        start = 0.0 if not items else float(ch.get("start") or 0)
        if items and start - items[-1][0] < 10:  # too short: fold into the previous chapter
            continue
        items.append((start, title[:60]))
    if duration and items and duration - items[-1][0] < 10 and len(items) > 1:
        items.pop()
    return items if len(items) >= 3 else []


def section_outline(scenes: list[dict]) -> str:
    out = []
    for sc in scenes:
        title = _c(sc.get("title") or sc.get("on_screen_text"))
        bullets = [_c(ln.get("bullet")) for ln in sc.get("lines") or [] if isinstance(ln, dict) and _c(ln.get("bullet"))]
        if title or bullets:
            out.append(f"- {title}: {', '.join(bullets)}".strip())
    return "\n".join(out[:20])


def prompt(title: str, channel_name: str, niche: str, audience: str, language: str, script_text: str,
           scenes: list[dict], recent_titles: list[str]) -> str:
    return f"""Channel: {channel_name} | Niche: {niche} | Audience: {audience or 'general'} | Language: {language}
Working title: {title}
Sections of the video:
{section_outline(scenes) or '(none)'}
Script (excerpt): {script_text[:2500]}
Titles this channel already used (write different ones):
{chr(10).join('- ' + t for t in recent_titles[:15]) or '(none)'}"""


def hashtag(t: str) -> str:
    t = re.sub(r"[^\w]", "", str(t).replace("#", ""), flags=re.UNICODE)
    return f"#{t}" if t else ""


def assemble(d: dict, *, title_fallback: str, hook_fallback: str, channel_name: str, chapter_list,
             sources: list[dict], disclaimer: str, default_hashtags: list[str], cta: str,
             sketch: bool = False) -> dict:
    """Returns {"titles", "youtube_description", "facebook_description", "hashtags", "fb_hashtags",
    "tags", "tiktok", "category"}."""
    titles = [t for t in (_c(x)[:100] for x in (d.get("titles") or [])) if t][:3] or [title_fallback[:100]]
    hook = _c(d.get("hook")) or hook_fallback
    if sketch:  # the Bodyscribe signature: a pencil at the end of every title and the hook
        titles = [t if _has_emoji(t) or len(t) > 96 else f"{t} ✏️" for t in titles]
        hook = hook if "✏" in hook else f"{hook} ✏️"
    learn = [_c(x).lstrip("✅-• ").strip() for x in (d.get("learn") or []) if _c(x)][:7]
    question = _c(d.get("question"))
    channel_tag = hashtag(channel_name)
    tags_yt: list[str] = []
    for h in [hashtag(x) for x in (d.get("hashtags") or [])] + [hashtag(x) for x in default_hashtags] + [channel_tag]:
        if h and h.lower() not in [x.lower() for x in tags_yt]:
            tags_yt.append(h)
    tags_yt = tags_yt[:10]
    fb = tags_yt[:8] + [h for h in (hashtag(x) for x in (d.get("facebook_hashtags") or [])) if h and h not in tags_yt][:3]

    real_sources = [x for x in sources or [] if x.get("url") and x.get("title")]
    parts = [hook]
    if learn:
        parts.append("In this video you'll learn:\n" + "\n".join(f"✅ {x}" for x in learn))
    if chapter_list:
        parts.append("⏱ Chapters\n" + "\n".join(f"{ts(st)} {name}" for st, name in chapter_list))
    engage = []
    if question:
        engage.append(f"💬 {question} 👇")
    if sketch:
        engage.append(f"🔔 Subscribe to {channel_name or 'the channel'} for a new sketch every week")
    else:
        engage.append(f"🔔 Subscribe to {channel_name} for more" if channel_name else "🔔 Subscribe for more")
    engage.append("📌 Save this and share it with someone who needs it")
    if cta:
        engage.append(cta)
    parts.append("\n".join(engage))
    if real_sources:
        parts.append("📚 Sources:\n" + "\n".join(f"- {x['title']}: {x['url']}" for x in real_sources[:6]))
    if disclaimer:
        parts.append(f"⚠ Disclaimer: {disclaimer}")
    parts.append(" ".join(tags_yt[:5]))
    yt_desc = "\n\n".join(p for p in parts if p)[:5000]

    fb_caption = _c(d.get("facebook_caption")) or hook
    fb_parts = [fb_caption]
    if learn:
        fb_parts.append("\n".join(f"✅ {x}" for x in learn[:4]))
    if question:
        fb_parts.append(f"💬 {question}")
    if disclaimer:
        fb_parts.append(f"⚠ {disclaimer}")
    fb_parts.append(" ".join(fb))
    fb_desc = "\n\n".join(fb_parts)[:5000]

    tags, total = [], 0
    extra = ["whiteboard animation", "explained in sketches", _c(channel_name).lower()] if sketch else []
    for t in list(d.get("tags") or []) + extra:
        t = _c(t).lower().strip("#")[:60]
        if t and t not in tags and total + len(t) + 1 <= 480:
            tags.append(t)
            total += len(t) + 1
    return {"titles": titles, "youtube_description": yt_desc, "facebook_description": fb_desc, "hashtags": tags_yt,
            "fb_hashtags": fb, "tags": tags, "tiktok": _c(d.get("tiktok_caption"))[:150],
            "category": _c(d.get("category"))}
