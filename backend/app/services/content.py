"""Topic research, script writing and platform metadata, using the configured LLM provider."""
from __future__ import annotations

import datetime as dt
import json
import re
import time

import feedparser
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Caption, Channel, ChannelSettings, ContentTopic, Organization, Script, Video
from ..providers.llm.base import LLMError, LLMResult
from . import content_checks as cc
from . import doodle_script, fitness_script
from . import metadata_rich as mr
from . import niches
from .common import record_usage
from .providers import get_llm

PLATFORMS = ("youtube", "tiktok", "facebook", "instagram")


class _LangNames:
    """Language code -> name, including languages the platform administrator added."""

    def get(self, code, default=None):
        name = niches.language_name(code)
        return name if name != code or default is None else default


LANG_NAMES = _LangNames()


class ContentError(RuntimeError):
    pass


def _llm_call(s: Session, org: Organization, channel_settings: ChannelSettings | None, system: str, prompt: str,
              operation: str, schema: dict | None = None) -> LLMResult:
    llm = get_llm(s, org, channel_settings.llm_provider if channel_settings else None)
    t0 = time.monotonic()
    try:
        res = llm.generate_json(system, prompt, schema=schema) if schema else llm.generate_json(system, prompt)
    except LLMError as exc:
        raise ContentError(str(exc)) from exc
    record_usage(s, org.id, res.provider, "llm", operation, units=1, tokens_in=res.tokens_in,
                 tokens_out=res.tokens_out, seconds=time.monotonic() - t0, cost_usd=res.cost_usd)
    return res


# ----------------------------------------------------------------------------- research sources
def fetch_rss_items(urls: list[str], limit: int = 12, max_age_days: int = 7) -> list[dict]:
    """Recent items from operator-chosen RSS/Atom feeds, with dates and links (free, no API key)."""
    items: list[dict] = []
    cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=max_age_days)
    for url in urls:
        try:
            r = httpx.get(url, timeout=15, follow_redirects=True,
                          headers={"User-Agent": "AI-Social-Media-Factory/1.0 (+rss reader)"})
            r.raise_for_status()
        except httpx.HTTPError:
            continue
        feed = feedparser.parse(r.content)
        for e in feed.entries[:limit]:
            ts = e.get("published_parsed") or e.get("updated_parsed")
            published = dt.datetime(*ts[:6], tzinfo=dt.UTC) if ts else None
            if published and published < cutoff:
                continue
            summary = re.sub(r"<[^>]+>", " ", e.get("summary", ""))[:500]
            items.append({"title": e.get("title", "").strip(), "url": e.get("link"), "summary": summary.strip(),
                          "published_at": published.isoformat() if published else None,
                          "feed": feed.feed.get("title", url)})
    items.sort(key=lambda i: i["published_at"] or "", reverse=True)
    return items[: limit * 2]


# ----------------------------------------------------------------------------- topics
TOPIC_SYSTEM = ("You are a content strategist for short-form social video. You propose original, specific, "
                "useful video topics. Never invent news, statistics or market events. If you are given source "
                "articles, base timely topics only on them. Output JSON only.")


def generate_topics(s: Session, org: Organization, channel: Channel, cs: ChannelSettings, count: int = 5
                    ) -> list[ContentTopic]:
    recent = s.scalars(select(ContentTopic.title).where(ContentTopic.channel_id == channel.id)
                       .order_by(ContentTopic.created_at.desc()).limit(80)).all()
    sources = fetch_rss_items(cs.rss_sources) if cs.rss_sources else []
    src_txt = "\n".join(f"- [{i}] {it['title']} ({it['published_at'] or 'undated'}): {it['summary'][:200]}"
                        for i, it in enumerate(sources)) or "(none)"
    prompt = f"""Channel: {channel.name}
Niche: {channel.niche}{' / ' + channel.sub_niche if channel.sub_niche else ''}
Audience: {channel.target_audience or 'general'}
Country: {channel.country or 'worldwide'}
Language: {LANG_NAMES.get(channel.language, channel.language)}
Strategy: {channel.content_strategy or 'educational, engaging'}
Today: {dt.date.today().isoformat()}
Recent topics to AVOID repeating:
{chr(10).join('- ' + t for t in recent[:40]) or '(none)'}
Source articles (use their index in "source_ids" if a topic is based on them):
{src_txt}

Propose {count + 3} distinct video topics. JSON: {{"topics":[{{"title":"...","angle":"one-sentence hook/angle","source_ids":[]}}]}}"""
    res = _llm_call(s, org, cs, TOPIC_SYSTEM, prompt, "topics")
    created: list[ContentTopic] = []
    for t in res.data.get("topics", []):
        title = str(t.get("title", "")).strip()[:200]
        if not title:
            continue
        if any(cc.topic_similarity(title, r) >= 0.6 for r in list(recent) + [c.title for c in created]):
            continue
        fp = cc.fingerprint(title)
        if s.scalar(select(ContentTopic.id).where(ContentTopic.channel_id == channel.id,
                                                  ContentTopic.fingerprint == fp)):
            continue
        used_sources = [sources[i] for i in t.get("source_ids", []) if isinstance(i, int) and 0 <= i < len(sources)]
        topic = ContentTopic(org_id=org.id, channel_id=channel.id, title=title,
                             angle=str(t.get("angle", ""))[:500], source="rss" if used_sources else "ai",
                             sources=used_sources, fingerprint=fp)
        s.add(topic)
        created.append(topic)
        if len(created) >= count:
            break
    s.flush()
    return created


def add_manual_topic(s: Session, org_id, channel_id, title: str, angle: str = "") -> ContentTopic:
    fp = cc.fingerprint(title)
    existing = s.scalar(select(ContentTopic).where(ContentTopic.channel_id == channel_id,
                                                   ContentTopic.fingerprint == fp))
    if existing:
        raise ContentError("This topic already exists for the channel")
    t = ContentTopic(org_id=org_id, channel_id=channel_id, title=title.strip(), angle=angle, source="manual",
                     fingerprint=fp)
    s.add(t)
    s.flush()
    return t


# ----------------------------------------------------------------------------- scripts
SCRIPT_SYSTEM = """You write original narration scripts for faceless short-form videos.
Rules:
- Start with a strong hook in the first sentence.
- Plain spoken language, short sentences, no stage directions, no emojis in narration.
- NEVER invent statistics, prices, dates, market events or quotes. Only use figures that appear in the
  provided sources; otherwise speak qualitatively.
- No promises of profit, no "guaranteed", no "risk-free". Educational tone for finance topics.
- Each scene has narration plus a short English stock-footage search query describing the visuals.
- A scene may include a simple chart ONLY when its numbers come from the provided sources.
- Structure, in this order, each scene labelled with its "section": hook (grab attention in the first
  sentence), intro (what the viewer will get), main (the core points, answering real viewer questions),
  facts (supporting facts from the sources), example (a concrete, relatable example), engagement (one
  question for the audience to answer in the comments), conclusion (a natural wrap-up), cta (optional).
Output JSON only."""

SECTIONS = ("hook", "intro", "main", "facts", "example", "engagement", "conclusion", "cta")


def _target_words(cs: ChannelSettings, language: str, target_sec: int | None = None) -> tuple[int, int]:
    wps = niches.words_per_second(language)
    secs = target_sec or (cs.duration_min_sec + cs.duration_max_sec) / 2
    return int(secs * wps), int(secs)


def ensure_research(s: Session, org: Organization, channel: Channel, cs: ChannelSettings,
                    topic: ContentTopic) -> str | None:
    """Research the topic once before its first script. Returns an error text when research failed; the
    script is then written without the brief (never with invented facts)."""
    if (topic.research or {}).get("generated_at"):
        return None
    from . import research
    try:
        research.research_topic(s, org, channel, cs, topic)
        return None
    except (ContentError, httpx.HTTPError) as exc:
        return f"Research skipped: {exc}"[:300]


def _guidance(topic: ContentTopic, tone: str | None, instruction: str | None) -> str:
    from .research import brief_text
    parts = [brief_text(topic)]
    if tone:
        parts.append(f"Tone of voice: {tone}")
    if instruction:
        parts.append(f"Reviewer's instruction for this version (follow it): {instruction}")
    return "\n".join(p for p in parts if p)


def generate_doodle_script(s: Session, org: Organization, channel: Channel, cs: ChannelSettings,
                           topic: ContentTopic, on_step=None, target_sec: int | None = None,
                           tone: str | None = None, instruction: str | None = None) -> Script:
    """Whiteboard explainer: hook, sections with line-by-line bullets, recap, end card, thumbnail idea."""
    _, secs = _target_words(cs, channel.language, target_sec)
    sources = topic.sources or []
    src_txt = "\n".join(f"- {x.get('title')} ({x.get('published_at') or 'undated'}): {(x.get('summary') or '')[:300]}"
                        for x in sources) or "(no sources: avoid specific figures)"
    guidance = _guidance(topic, tone, instruction)
    if guidance:
        src_txt += "\n\nResearch brief:\n" + guidance
    previous = s.scalars(select(Script.full_text).where(Script.org_id == org.id)
                         .order_by(Script.created_at.desc()).limit(200)).all()

    def call(system, prompt, schema, operation):
        return _llm_call(s, org, cs, system, prompt, operation, schema=schema)

    writer = fitness_script if channel.video_style == "fitness3d" else doodle_script
    last_err = None
    for attempt in range(2):
        try:
            d = writer.generate(call, channel, cs, topic, LANG_NAMES.get(channel.language, channel.language),
                                       src_txt, secs, on_step=on_step)
        except ValueError as exc:
            last_err = str(exc)
            continue
        full = " ".join(sc["narration"] for sc in d["scenes"])
        script = Script(org_id=org.id, channel_id=channel.id, topic_id=topic.id, language=channel.language,
                        title=d["title"][:200], hook=d["hook"], body=full, cta=d["cta"], full_text=full,
                        scenes=d["scenes"], sources=sources, provider=d["provider"], model=d["model"],
                        meta=d["meta"], fingerprint=cc.fingerprint(full))
        checks = cc.check_script(full, channel.niche, sources, list(previous))
        script.checks = checks
        if checks["duplicate_similarity"] >= 0.45 and attempt == 0:
            last_err = "duplicate"
            continue
        script.status = "approved" if checks["passed"] and not cs.require_review else "needs_review"
        s.add(script)
        topic.status = "used"
        s.flush()
        return script
    raise ContentError(f"Could not write a {'workout' if writer is fitness_script else 'whiteboard'} script "
                       f"({last_err})")


def generate_script(s: Session, org: Organization, channel: Channel, cs: ChannelSettings,
                    topic: ContentTopic, on_step=None, target_sec: int | None = None, tone: str | None = None,
                    instruction: str | None = None, research: bool = True) -> Script:
    """Research the topic (once), then write the script. on_step(fraction) reports progress (Studio bar).
    target_sec overrides the channel's length; tone overrides the channel's tone."""
    research_note = ensure_research(s, org, channel, cs, topic) if research else None
    tone = tone or channel.tone or None
    if channel.video_style in ("doodle", "fitness3d"):
        script = generate_doodle_script(s, org, channel, cs, topic, on_step=on_step, target_sec=target_sec,
                                        tone=tone, instruction=instruction)
    else:
        script = _generate_scene_script(s, org, channel, cs, topic, target_sec, tone, instruction)
    script.meta = {**(script.meta or {}), "target_sec": _target_words(cs, channel.language, target_sec)[1],
                   **({"tone": tone} if tone else {}), **({"instruction": instruction} if instruction else {}),
                   **({"research_note": research_note} if research_note else {})}
    return script


def _generate_scene_script(s: Session, org: Organization, channel: Channel, cs: ChannelSettings,
                           topic: ContentTopic, target_sec: int | None, tone: str | None,
                           instruction: str | None) -> Script:
    words, secs = _target_words(cs, channel.language, target_sec)
    scenes_n = max(3, min(14, secs // 6))
    sources = topic.sources or []
    src_txt = "\n".join(f"- {x.get('title')} ({x.get('published_at') or 'undated'}) {x.get('url')}: "
                        f"{(x.get('summary') or '')[:300]}" for x in sources) or "(no sources: avoid specific figures)"
    previous = s.scalars(select(Script.full_text).where(Script.org_id == org.id)
                         .order_by(Script.created_at.desc()).limit(200)).all()
    prompt = f"""Channel: {channel.name} | Niche: {channel.niche} | Audience: {channel.target_audience or 'general'}
Language for narration, title and on-screen text: {LANG_NAMES.get(channel.language, channel.language)}
Topic: {topic.title}
Angle: {topic.angle}
Target length: about {words} words of narration (~{secs} seconds), split into {scenes_n} scenes.
Call to action to end with: {cs.cta or channel.content_strategy[:120] or 'Follow for more.'}
Sources:
{src_txt}
{_guidance(topic, tone, instruction)}

JSON schema:
{{"title":"...", "hook":"first sentence", "scenes":[{{"section":"hook|intro|main|facts|example|engagement|conclusion|cta",
"narration":"...", "visual_query":"english stock footage query", "on_screen_text":"max 6 words", "chart": null}}],
"cta":"..."}}
A chart, when used, is {{"type":"bar","title":"...","labels":["..."],"values":[1,2],"source":"source url"}}."""
    last_err = None
    for attempt in range(3):
        res = _llm_call(s, org, cs, SCRIPT_SYSTEM, prompt + ("" if attempt == 0 else
                        "\nIMPORTANT: Write a clearly different script from the earlier attempt."),
                        "script")
        script = _script_from_llm(org.id, channel, topic, res)
        checks = cc.check_script(script.full_text, channel.niche, sources, list(previous))
        script.checks = checks
        if checks["duplicate_similarity"] >= 0.45 and attempt < 2:
            last_err = "duplicate"
            continue
        script.status = "approved" if checks["passed"] and not cs.require_review else "needs_review"
        s.add(script)
        topic.status = "used"
        s.flush()
        return script
    raise ContentError(f"Could not produce a unique script ({last_err})")


def _clean(x) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()


def _script_from_llm(org_id, channel: Channel, topic: ContentTopic, res: LLMResult) -> Script:
    d = res.data
    scenes = []
    for sc in d.get("scenes", []) or []:
        if not isinstance(sc, dict):
            continue
        narration = _clean(sc.get("narration"))
        if not narration:
            continue
        chart = sc.get("chart") if isinstance(sc.get("chart"), dict) else None
        if chart:
            vals = chart.get("values") or []
            labels = chart.get("labels") or []
            if not (len(vals) == len(labels) and 1 < len(vals) <= 8 and all(isinstance(v, (int, float)) for v in vals)
                    and chart.get("source")):
                chart = None  # charts without a source or with malformed data are dropped
        section = _clean(sc.get("section")).lower()
        scenes.append({"narration": narration, "visual_query": _clean(sc.get("visual_query"))[:80] or channel.niche,
                       "on_screen_text": _clean(sc.get("on_screen_text"))[:60], "chart": chart,
                       "section": section if section in SECTIONS else "main"})
    if not scenes:
        raise ContentError("The model returned a script with no scenes")
    hook = _clean(d.get("hook")) or scenes[0]["narration"]
    cta = _clean(d.get("cta"))
    if cta and cta not in scenes[-1]["narration"]:
        scenes.append({"narration": cta, "visual_query": channel.niche, "on_screen_text": "", "chart": None,
                       "section": "cta"})
    full = " ".join(sc["narration"] for sc in scenes)
    return Script(org_id=org_id, channel_id=channel.id, topic_id=topic.id, language=channel.language,
                  title=_clean(d.get("title"))[:200] or topic.title, hook=hook, body=full, cta=cta, full_text=full,
                  scenes=scenes, sources=topic.sources or [], provider=res.provider, model=res.model,
                  fingerprint=cc.fingerprint(full))


def split_into_scenes(text: str, max_words: int = 22) -> list[dict]:
    """Split a manually written script into scenes at sentence boundaries."""
    sentences = [x.strip() for x in re.split(r"(?<=[.!?؟۔])\s+", text.strip()) if x.strip()]
    scenes, cur = [], []
    for sent in sentences:
        cur.append(sent)
        if sum(len(c.split()) for c in cur) >= max_words:
            scenes.append(" ".join(cur))
            cur = []
    if cur:
        scenes.append(" ".join(cur))
    return [{"narration": sc, "visual_query": "", "on_screen_text": "", "chart": None} for sc in scenes]


def create_manual_script(s: Session, org_id, channel: Channel, cs: ChannelSettings, title: str, text: str,
                         scenes: list[dict] | None = None, topic_id=None) -> Script:
    text = text.strip()
    if len(text.split()) < 5:
        raise ContentError("Script is too short")
    scenes = scenes or split_into_scenes(text)
    for sc in scenes:
        sc.setdefault("visual_query", "")
        if not sc["visual_query"]:
            words = cc.tokens(sc["narration"])
            sc["visual_query"] = " ".join(words[:3]) or channel.niche
        sc.setdefault("on_screen_text", "")
        sc.setdefault("chart", None)
    previous = s.scalars(select(Script.full_text).where(Script.org_id == org_id)
                         .order_by(Script.created_at.desc()).limit(200)).all()
    checks = cc.check_script(text, channel.niche, [], list(previous))
    # Manual scripts are written by the operator: figures are their responsibility, so only duplicates
    # and safety issues hold them.
    checks["hold_reasons"] = [r for r in checks["hold_reasons"] if not r.startswith("Unverified")]
    checks["passed"] = not checks["hold_reasons"]
    sc_obj = Script(org_id=org_id, channel_id=channel.id, topic_id=topic_id, language=channel.language,
                    title=title[:200], hook=scenes[0]["narration"], body=text, full_text=text, scenes=scenes,
                    provider="manual", status="approved" if checks["passed"] else "needs_review", checks=checks,
                    fingerprint=cc.fingerprint(text))
    s.add(sc_obj)
    s.flush()
    return sc_obj


def regenerate_script(s: Session, org: Organization, channel: Channel, cs: ChannelSettings, old: Script,
                      instruction: str | None = None, target_sec: int | None = None, tone: str | None = None) -> Script:
    """Write a new version of a script from the same topic (and research). The old version is rejected."""
    if old.status == "used":
        raise ContentError("This script was already used for a video")
    topic = s.get(ContentTopic, old.topic_id) if old.topic_id else None
    if not topic:
        raise ContentError("Only scripts written from a topic can be regenerated. Edit this one instead.")
    new = generate_script(s, org, channel, cs, topic, target_sec=target_sec or (old.meta or {}).get("target_sec"),
                          tone=tone or (old.meta or {}).get("tone"), instruction=instruction)
    old.status = "rejected"
    new.meta = {**(new.meta or {}), "replaces": str(old.id)}
    s.flush()
    return new


# ----------------------------------------------------------------------------- metadata
META_SYSTEM = """You write platform-specific social media metadata for a video. Different wording per platform.
No clickbait lies, no invented facts, no profit promises. Output JSON only."""

LIMITS = {"youtube_title": 100, "youtube_desc": 5000, "caption": 2200, "ig_hashtags": 5, "yt_tags_chars": 480}


def _hashtag(t: str) -> str:
    t = re.sub(r"[^\w]", "", t.replace("#", ""), flags=re.UNICODE)
    return f"#{t}" if t else ""


def build_metadata(s: Session, org: Organization, channel: Channel, cs: ChannelSettings, script: Script,
                   video: Video) -> dict[str, dict]:
    """Returns {platform: {...}} and stores Caption rows. Creator-style YouTube/Facebook metadata: 3 title
    ideas, hook, "you'll learn" checklist, chapters from the real render timings, engagement lines, real
    sources only, disclaimer, hashtags and US search tags. Falls back to script-derived text if the LLM fails."""
    recent = s.scalars(select(Video.title).where(Video.channel_id == channel.id, Video.id != video.id)
                       .order_by(Video.created_at.desc()).limit(15)).all()
    data: dict = {}
    try:
        data = _llm_call(s, org, cs, mr.SYSTEM,
                         mr.prompt(script.title, channel.name, channel.niche, channel.target_audience,
                                   LANG_NAMES.get(script.language, script.language), script.full_text,
                                   script.scenes or [], [t for t in recent if t]),
                         "metadata", schema=mr.SCHEMA).data or {}
    except ContentError:
        data = {}

    disclaimer = cs.disclaimer or (cc.DEFAULT_FINANCE_DISCLAIMER if (script.checks or {}).get("needs_disclaimer") else "")
    if not disclaimer and (script.meta or {}).get("style") in ("doodle", "fitness3d"):
        n = (channel.niche or "").lower()
        if any(w in n for w in ("health", "body", "medical", "fitness", "nutrition", "sleep", "diet")):
            disclaimer = ("This video is for educational purposes only and is not medical advice. "
                          "Talk to a doctor about your own health.")
    credits = _credits(video.attributions or [])
    chapter_list = mr.chapters((video.meta or {}).get("chapters") or [], float(video.duration_sec or 0) or None)
    m = mr.assemble(data, title_fallback=script.title, hook_fallback=script.hook, channel_name=channel.name,
                    chapter_list=chapter_list, sources=script.sources or [], disclaimer=disclaimer,
                    default_hashtags=cs.default_hashtags, cta="")
    if credits:
        m["youtube_description"] = (m["youtube_description"] + "\n\n" + credits)[: LIMITS["youtube_desc"]]
    keywords = m["tags"][:8] or [str(k)[:40] for k in cc.tokens(script.title)[:8]]
    hashtags = m["hashtags"]
    tt = m["tiktok"] or script.hook
    ig = _clean(data.get("facebook_caption")) or script.hook
    out = {
        "youtube": {"title": m["titles"][0][: LIMITS["youtube_title"]], "description": m["youtube_description"],
                    "hashtags": hashtags[:8], "tags": m["tags"] or keywords, "keywords": keywords,
                    "category": m["category"] or "Education"},
        "tiktok": {"title": "", "description": _join(tt, disclaimer, " ".join(hashtags[:6]))[: LIMITS["caption"]],
                   "hashtags": hashtags[:6], "tags": [], "keywords": keywords, "category": None},
        "instagram": {"title": "", "description": _join(ig, disclaimer, credits, " ".join(hashtags[: LIMITS["ig_hashtags"]]))[: LIMITS["caption"]],
                      "hashtags": hashtags[: LIMITS["ig_hashtags"]], "tags": [], "keywords": keywords, "category": None},
        "facebook": {"title": m["titles"][0][:250], "description": m["facebook_description"],
                     "hashtags": m["fb_hashtags"], "tags": [], "keywords": keywords, "category": None},
    }
    meta = dict(video.meta or {})
    meta["title_ideas"] = m["titles"]
    video.meta = meta
    for platform, md in out.items():
        row = s.scalar(select(Caption).where(Caption.video_id == video.id, Caption.platform == platform))
        if not row:
            row = Caption(org_id=org.id, video_id=video.id, platform=platform)
            s.add(row)
        row.title, row.description, row.hashtags = md["title"], md["description"], md["hashtags"]
        row.tags, row.keywords, row.category, row.language = md["tags"], md["keywords"], md["category"], script.language
    s.flush()
    return out


def _join(*parts: str) -> str:
    return "\n\n".join(p for p in parts if p)


def _credits(attributions: list[dict]) -> str:
    seen, lines = set(), []
    for a in attributions:
        key = (a.get("provider"), a.get("author"))
        if key in seen or not a.get("author"):
            continue
        seen.add(key)
        lines.append(f"{a.get('kind', 'Footage').title()} by {a['author']} on {a.get('provider', '').title()}")
    return ("Credits: " + "; ".join(lines[:8])) if lines else ""


def scenes_json(script: Script) -> str:
    return json.dumps(script.scenes, ensure_ascii=False)
