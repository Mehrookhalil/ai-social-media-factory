"""Topic research before a script is written.

Steps (each source is optional; a source that cannot be reached is recorded, never faked):
  1. Wikipedia (official MediaWiki API, free, no key): intro text of the best-matching articles, in the
     channel's language with English as fallback. Used as reliable background and to verify figures.
  2. The channel's own RSS feeds: recent articles that mention the topic.
  3. YouTube search suggestions (public autocomplete, unofficial): real questions people type.
  4. The LLM turns those into a brief: audience interest, frequently asked questions, unique angles and
     key facts. A fact is kept only when it names a source and every figure in it appears in that source.

The brief is stored on content_topics.research and the sources on content_topics.sources, so a person can
review them, and the script writer may only use figures from those sources.
"""
from __future__ import annotations

import datetime as dt
import re

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Channel, ChannelSettings, ContentTopic, Organization
from ..providers import research as free_sources
from . import content_checks as cc
from . import niches

UA = {"User-Agent": "AI-Social-Media-Factory/1.0 (topic research; MediaWiki API)"}
MAX_SOURCES = 8

BRIEF_SYSTEM = """You are a careful video researcher. From the material given, write a short research brief.
Rules:
- Use ONLY the numbered sources for facts. Every key fact must give the number of the source it comes from,
  and any figure in it must be copied exactly from that source. If the sources have no facts, return none.
- Questions should be what real viewers ask. Prefer the real search questions given.
- Angles must be specific and different from the channel's recent topics.
- Do not invent trends, statistics, dates or quotes. Output JSON only."""

BRIEF_SCHEMA = {
    "type": "object",
    "properties": {
        "audience_interest": {"type": "string"},
        "faqs": {"type": "array", "items": {"type": "object", "properties": {
            "question": {"type": "string"}, "source_ids": {"type": "array", "items": {"type": "integer"}}},
            "required": ["question"]}},
        "angles": {"type": "array", "items": {"type": "string"}},
        "key_facts": {"type": "array", "items": {"type": "object", "properties": {
            "fact": {"type": "string"}, "source_id": {"type": "integer"}}, "required": ["fact", "source_id"]}},
    },
    "required": ["audience_interest", "faqs", "angles", "key_facts"],
}


# ------------------------------------------------------------------------------------------ sources
def wikipedia(query: str, lang: str = "en", limit: int = 3) -> list[dict]:
    """Intro extracts of the best-matching Wikipedia articles. Raises SourceUnavailable on network errors."""
    params = {"action": "query", "format": "json", "formatversion": "2", "generator": "search",
              "gsrsearch": query, "gsrlimit": str(limit), "prop": "extracts|info", "exintro": "1",
              "explaintext": "1", "exlimit": str(limit), "inprop": "url", "redirects": "1"}
    try:
        r = httpx.get(f"https://{lang}.wikipedia.org/w/api.php", params=params, headers=UA, timeout=15)
    except httpx.HTTPError as exc:
        raise free_sources.SourceUnavailable(f"Wikipedia not reachable: {exc}") from exc
    if r.status_code != 200:
        raise free_sources.SourceUnavailable(f"Wikipedia returned HTTP {r.status_code}")
    return parse_wikipedia(r.json())


def parse_wikipedia(data: dict) -> list[dict]:
    pages = sorted((data.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 99))
    out = []
    for p in pages:
        text = re.sub(r"\s+", " ", p.get("extract") or "").strip()
        if len(text) < 80 or "may refer to" in text[:200]:
            continue  # stubs and disambiguation pages are not useful sources
        out.append({"title": f"{p.get('title')} (Wikipedia)", "url": p.get("fullurl"),
                    "summary": text[:1500], "published_at": None, "kind": "wikipedia"})
    return out


def _relevant(item: dict, topic_tokens: set[str]) -> bool:
    words = set(cc.tokens(f"{item.get('title', '')} {item.get('summary', '')}"))
    return len(words & topic_tokens) >= min(2, len(topic_tokens))


def _seed(title: str) -> str:
    toks = cc.tokens(title)
    return " ".join(toks[:4]) or title


def gather(channel: Channel, cs: ChannelSettings | None, topic: ContentTopic) -> tuple[list[dict], list[str], dict]:
    """Returns (sources, real search questions, status per source)."""
    from .content import fetch_rss_items  # avoid an import cycle

    status: dict[str, str] = {}
    query = _seed(topic.title)
    topic_tokens = set(cc.tokens(topic.title))
    sources: list[dict] = list(topic.sources or [])

    wiki: list[dict] = []
    for lang in dict.fromkeys([channel.language or "en", "en"]):
        try:
            wiki = wikipedia(query, lang)
        except free_sources.SourceUnavailable as exc:
            status["wikipedia"] = str(exc)
            break
        if wiki:
            status["wikipedia"] = f"{len(wiki)} article(s) ({lang})"
            break
    else:
        status["wikipedia"] = "no matching article"
    sources += wiki

    if cs and cs.rss_sources:
        items = [i for i in fetch_rss_items(cs.rss_sources, max_age_days=30) if _relevant(i, topic_tokens)]
        status["news_feeds"] = f"{len(items)} matching article(s)"
        sources += [{**i, "kind": "rss"} for i in items[:3]]
    else:
        status["news_feeds"] = "no feeds set for this channel"

    questions: list[str] = []
    for q in (f"how {query}", f"why {query}", f"what {query}", f"is {query}"):
        try:
            questions += free_sources.youtube_suggestions(q, channel.language or "en", (channel.country or "US"))[:5]
        except free_sources.SourceUnavailable as exc:
            status["search_questions"] = str(exc)
            break
    else:
        status["search_questions"] = f"{len(set(questions))} real question(s)"

    seen, unique = set(), []
    for src in sources:
        key = src.get("url") or src.get("title")
        if key and key not in seen:
            seen.add(key)
            unique.append(src)
    return unique[:MAX_SOURCES], list(dict.fromkeys(questions))[:15], status


# ------------------------------------------------------------------------------------------ brief
def verify_facts(raw: list, sources: list[dict]) -> list[dict]:
    """Keep facts that cite an existing source and whose figures all appear in that source."""
    out = []
    for f in raw or []:
        if not isinstance(f, dict):
            continue
        fact = re.sub(r"\s+", " ", str(f.get("fact") or "")).strip()
        sid = f.get("source_id")
        if not fact or not isinstance(sid, int) or not 0 <= sid < len(sources):
            continue
        if cc.unsupported_claims(fact, [sources[sid]]):
            continue  # a figure the source does not contain
        if not set(cc.tokens(fact)) & set(cc.tokens(sources[sid].get("summary", "") + " " + sources[sid].get("title", ""))):
            continue  # nothing in common with the source it claims to come from
        out.append({"fact": fact[:300], "source": sources[sid].get("title"), "url": sources[sid].get("url")})
    return out[:8]


def build_brief(data: dict, sources: list[dict], questions: list[str], recent: list[str]) -> dict:
    real = {q.lower() for q in questions}
    faqs = []
    for f in data.get("faqs") or []:
        q = re.sub(r"\s+", " ", str(f.get("question") if isinstance(f, dict) else f or "")).strip()
        if q and q.lower() not in {x["question"].lower() for x in faqs}:
            faqs.append({"question": q[:200], "from_search": q.lower() in real})
    for q in questions:  # the real questions are always shown, even if the model skipped them
        if len(faqs) >= 8:
            break
        if q.lower() not in {x["question"].lower() for x in faqs}:
            faqs.append({"question": q, "from_search": True})
    angles = []
    for a in data.get("angles") or []:
        a = re.sub(r"\s+", " ", str(a)).strip()[:200]
        if a and not any(cc.topic_similarity(a, r) >= 0.6 for r in recent):
            angles.append(a)
    return {"audience_interest": str(data.get("audience_interest") or "")[:600], "faqs": faqs[:8],
            "angles": angles[:5], "key_facts": verify_facts(data.get("key_facts"), sources)}


def research_topic(s: Session, org: Organization, channel: Channel, cs: ChannelSettings | None,
                   topic: ContentTopic) -> ContentTopic:
    from .content import _llm_call  # avoid an import cycle

    sources, questions, status = gather(channel, cs, topic)
    if not sources and not questions:
        # Nothing real to build on: no brief rather than an invented one.
        topic.research = {"sources_checked": status, "generated_at": dt.datetime.now(dt.UTC).isoformat(),
                          "note": "No research source returned anything for this topic, so no brief was made. "
                                  "The script avoids specific figures."}
        s.flush()
        return topic
    recent = s.scalars(select(ContentTopic.title).where(ContentTopic.channel_id == channel.id,
                                                        ContentTopic.id != topic.id)
                       .order_by(ContentTopic.created_at.desc()).limit(40)).all()
    src_txt = "\n".join(f"[{i}] {x.get('title')}: {(x.get('summary') or '')[:900]}" for i, x in enumerate(sources)) \
        or "(no sources found)"
    prompt = f"""Channel: {channel.name} | Niche: {channel.niche}{' / ' + channel.sub_niche if channel.sub_niche else ''}
Audience: {channel.target_audience or 'general'} | Country: {channel.country or 'worldwide'}
Language of the brief: {niches.language_name(channel.language)}
Topic: {topic.title}
Angle so far: {topic.angle or '-'}
Recent topics on this channel (angles must differ):
{chr(10).join('- ' + t for t in recent[:20]) or '(none)'}
Real search questions people type:
{chr(10).join('- ' + q for q in questions) or '(not available)'}
Sources:
{src_txt}

Write the brief: audience_interest (2 sentences: who cares and why), faqs (up to 6), angles (3 unique ones),
key_facts (up to 6, each with source_id)."""
    data = _llm_call(s, org, cs, BRIEF_SYSTEM, prompt, "research", schema=BRIEF_SCHEMA).data or {}
    brief = build_brief(data, sources, questions, list(recent))
    brief["sources_checked"] = status
    brief["generated_at"] = dt.datetime.now(dt.UTC).isoformat()
    topic.research = brief
    topic.sources = sources
    s.flush()
    return topic


def brief_text(topic: ContentTopic) -> str:
    """Research brief as prompt text for the script writer."""
    r = topic.research or {}
    if not r:
        return ""
    parts = []
    if r.get("audience_interest"):
        parts.append(f"Audience interest: {r['audience_interest']}")
    if r.get("faqs"):
        parts.append("Questions viewers ask (answer the best ones):\n" + "\n".join(f"- {f['question']}" for f in r["faqs"]))
    if r.get("angles"):
        parts.append("Possible angles:\n" + "\n".join(f"- {a}" for a in r["angles"]))
    if r.get("key_facts"):
        parts.append("Verified facts you may use (with their source):\n"
                     + "\n".join(f"- {f['fact']} [{f['source']}]" for f in r["key_facts"]))
    return "\n".join(parts)
