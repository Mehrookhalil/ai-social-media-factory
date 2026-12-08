"""Script writer for the whiteboard "doodle" explainer style.

Two small steps so a local 3B model (Ollama llama3.2) stays on format:
1. an outline: title, hook, 4-12 sections (kicker, title, icon), recap points, thumbnail idea;
2. one short call per section: what the narrator says line by line, with a short on-screen bullet
   for each line, plus icons and an optional label.
Each call uses a JSON schema (enforced by Ollama). Anything missing gets a safe default, so a weak
reply never breaks a video.
"""
from __future__ import annotations

import re
from typing import Callable

from ..db.models import Channel, ChannelSettings, ContentTopic
from ..providers.llm.base import LLMResult

OUTLINE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "hook": {"type": "object", "properties": {
            "small_text": {"type": "string"}, "big_text": {"type": "string"},
            "say": {"type": "array", "items": {"type": "string"}}, "icon": {"type": "string"}},
            "required": ["small_text", "big_text", "say", "icon"]},
        "sections": {"type": "array", "items": {"type": "object", "properties": {
            "kicker": {"type": "string"}, "title": {"type": "string"}, "icon": {"type": "string"},
            "point": {"type": "string"}}, "required": ["kicker", "title", "icon", "point"]}},
        "recap": {"type": "array", "items": {"type": "string"}},
        "takeaway": {"type": "string"},
        "thumbnail": {"type": "object", "properties": {
            "text": {"type": "string"}, "icon": {"type": "string"}, "good_label": {"type": "string"},
            "bad_label": {"type": "string"}, "highlight": {"type": "string"}, "pill": {"type": "string"},
            "visual": {"type": "string", "enum": ["person", "object", "crossed", "before_after"]},
            "expression": {"type": "string", "enum": ["tired", "shocked", "happy", "sad", "thinking", "neutral"]}},
            "required": ["text", "icon", "good_label", "bad_label", "highlight", "pill", "visual", "expression"]},
    },
    "required": ["title", "hook", "sections", "recap", "takeaway", "thumbnail"],
}

SECTION_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {"type": "array", "items": {"type": "object", "properties": {
            "say": {"type": "string"}, "bullet": {"type": "string"}}, "required": ["say", "bullet"]}},
        "icons": {"type": "array", "items": {"type": "string"}},
        "label": {"type": "string"},
    },
    "required": ["lines", "icons", "label"],
}

OUTLINE_SYSTEM = """You plan short, friendly whiteboard explainer videos (hand-drawn doodles, one idea per scene).
Style: curious hook, then clear sections that each explain ONE thing in plain words, a quick recap and a
single practical takeaway. Speak to the viewer as "you". No jargon without explaining it.
NEVER invent statistics, study results, prices or quotes. Only use numbers that appear in the given
sources or that are widely accepted public guidance; otherwise describe things without numbers.
Icons are ONE simple English noun that can be drawn as a doodle (any everyday object, body part, food,
animal, tool, money item or symbol). Output JSON only."""

SECTION_SYSTEM = """You write the narration for ONE scene of a whiteboard explainer video.
Each line is one short spoken sentence (6 to 16 words) in a warm, simple, conversational voice.
Each line has a matching on-screen bullet of 2 to 5 words that summarises it (the first line may have an
empty bullet if it only introduces the scene). Do not repeat other scenes. NEVER invent statistics,
study results or quotes; only use numbers given in the sources or widely accepted public guidance.
Icons: 1 to 3 simple English nouns that can be drawn as doodles. Label: 1 to 3 words written under the main
doodle, or empty. Output JSON only."""


def _c(x) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()


WORDS_PER_SEC = 2.5


def section_count(seconds: int) -> int:
    # Short videos: ~15-20 s per section. Long (3-5 min) videos: fewer, fuller chapters of ~25-30 s,
    # like "Reason 1 ... Reason 6, The fix". Plus hook, recap and end card (~25 s).
    if seconds >= 150:
        return max(6, min(10, round((seconds - 30) / 26)))
    return max(2, min(20, round((seconds - 25) / 18)))


def _words(lines: list[dict]) -> int:
    return sum(len(ln["say"].split()) for ln in lines)


def generate(call: Callable[[str, str, dict, str], LLMResult], channel: Channel, cs: ChannelSettings,
             topic: ContentTopic, language_name: str, sources_txt: str, seconds: int, on_step=None) -> dict:
    """Returns {"title", "hook", "cta", "scenes", "meta", "provider", "model"}."""
    n = section_count(seconds)
    step = on_step or (lambda frac: None)
    step(0.02)

    outline_prompt = f"""Channel: {channel.name} | Niche: {channel.niche} | Audience: {channel.target_audience or 'general'}
Language for everything spoken or written on screen: {language_name} (icons stay in English)
Topic: {topic.title}
Angle: {topic.angle or '-'}
Sources:
{sources_txt}

Plan a {seconds}-second whiteboard explainer with exactly {n} sections.
Every word must be about THIS topic. The formats below are shapes, not words to reuse.
- title: a curiosity-driven video title about the topic (max 70 characters).
- hook: small_text (1-3 small words), big_text (1-3 punchy words from the topic, shown huge),
  say: 2 short spoken sentences that make the viewer want to keep watching, icon: one doodle noun.
- sections: exactly {n}, each one different: kicker (1-3 word category in capitals), title (2-5 words),
  icon (one doodle noun), point (one sentence: what this section explains). Go from the cause, through
  what happens step by step, to what the viewer can do.
- recap: {min(4, n)} very short "Thing: effect" lines summarising the sections.
- takeaway: the one action to remember, 2-5 words.
- thumbnail: text (3-7 words in capitals, the curiosity hook, e.g. a question or "I STOPPED X FOR 30 DAYS"),
  highlight (the 1-2 key words of text to paint red), pill (2-4 lowercase teaser words for a small badge,
  e.g. "6 hidden reasons" or "THIS happens"), icon (the main doodle noun), visual ("person" for a face
  showing a feeling, "object" for one thing, "crossed" for something to stop or avoid with a red X,
  "before_after" for a change over time), expression (the person's face), good_label and bad_label
  (1-2 words each, a good-vs-bad comparison from this topic; empty strings if no comparison fits)."""
    res = call(OUTLINE_SYSTEM, outline_prompt, OUTLINE_SCHEMA, "script_outline")
    o = res.data if isinstance(res.data, dict) else {}
    secs = [s for s in (o.get("sections") or []) if isinstance(s, dict) and _c(s.get("title"))][:20]
    if len(secs) < 2:
        raise ValueError("The model did not return enough sections")
    title = _c(o.get("title"))[:120] or topic.title
    # size each section from the sections we actually got, so the video reaches the target length
    words_per_section = max(25, int((seconds - 25) / len(secs) * WORDS_PER_SEC))
    lines_per_section = max(3, min(7, round(words_per_section / 12)))
    scenes: list[dict] = []

    hook = o.get("hook") if isinstance(o.get("hook"), dict) else {}
    hook_says = [_c(x) for x in (hook.get("say") or []) if _c(x)][:3] or [f"{title}?"]
    scenes.append({"layout": "hook", "kicker": _c(hook.get("small_text"))[:24], "title": _c(hook.get("big_text"))[:24]
                   or title[:24], "icons": ["character:shocked", _c(hook.get("icon")) or "bulb"],
                   "lines": [{"say": s, "bullet": ""} for s in hook_says], "label": ""})

    outline_txt = "\n".join(f"{i + 1}. {_c(s.get('title'))}: {_c(s.get('point'))}" for i, s in enumerate(secs))
    for i, sec in enumerate(secs):
        step(0.1 + 0.9 * i / len(secs))
        prompt = f"""Video: {title}
Language: {language_name}
All scenes:
{outline_txt}
Sources:
{sources_txt}

Write scene {i + 1}: "{_c(sec.get('title'))}" - {_c(sec.get('point'))}
Write {lines_per_section} lines, about {words_per_section} spoken words in total. Explain clearly, with
a concrete everyday example. Main icon idea: {_c(sec.get('icon')) or 'any'}."""
        try:
            d = call(SECTION_SYSTEM, prompt, SECTION_SCHEMA, "script_section").data
        except Exception:  # noqa: BLE001 - one weak section should not lose the whole script
            d = {}
        lines = [{"say": _c(ln.get("say")), "bullet": _c(ln.get("bullet"))[:48]}
                 for ln in (d.get("lines") or []) if isinstance(ln, dict) and _c(ln.get("say"))][:8]
        if lines and _words(lines) < words_per_section * 0.6:  # small models write short: ask once for more
            more_prompt = (prompt + "\nAlready written:\n" + "\n".join(ln["say"] for ln in lines)
                           + f"\nAdd {max(2, lines_per_section - len(lines))} NEW lines that continue this scene "
                             "with more detail. Do not repeat the lines above.")
            try:
                extra = call(SECTION_SYSTEM, more_prompt, SECTION_SCHEMA, "script_section").data
                seen = {ln["say"].lower() for ln in lines}
                for ln in extra.get("lines") or []:
                    if isinstance(ln, dict) and _c(ln.get("say")) and _c(ln.get("say")).lower() not in seen:
                        lines.append({"say": _c(ln.get("say")), "bullet": _c(ln.get("bullet"))[:48]})
            except Exception:  # noqa: BLE001
                pass
            lines = lines[:8]
        if not lines:
            point = _c(sec.get("point"))
            if not point:
                continue
            lines = [{"say": point, "bullet": ""}]
        icons = [_c(x) for x in (d.get("icons") or []) if _c(x)][:3]
        main = _c(sec.get("icon"))
        if main and main.lower() not in [x.lower() for x in icons]:
            icons = [main] + icons[:2]
        scenes.append({"layout": "section", "kicker": _c(sec.get("kicker")).upper()[:28],
                       "title": _c(sec.get("title"))[:60], "icons": icons or ["bulb"], "lines": lines,
                       "label": _c(d.get("label"))[:30]})

    recap = [_c(x)[:44] for x in (o.get("recap") or []) if _c(x)][:4]
    takeaway = _c(o.get("takeaway"))[:40]
    if recap or takeaway:
        items = recap + ([takeaway] if takeaway else [])
        rec_lines = []
        for k, item in enumerate(items):
            say = item.replace(":", ",")
            if k == 0:
                say = "So, quick recap. " + say
            if takeaway and k == len(items) - 1:
                say = "The fix: " + takeaway.lower() + "."
            rec_lines.append({"say": say if say.endswith((".", "!", "?")) else say + ".", "bullet": item})
        scenes.append({"layout": "recap", "kicker": "", "title": "Quick recap",
                       "icons": [scenes[1]["icons"][0] if len(scenes) > 1 else "bulb"], "lines": rec_lines,
                       "label": ""})

    cta_text = _c(cs.cta) or "If this helped, share it with a friend and subscribe for more."
    cta_parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", cta_text) if p.strip()]
    scenes.append({"layout": "cta", "kicker": "", "title": "Liked it?",
                   "icons": ["character:happy"],
                   "lines": [{"say": p, "bullet": "Share it with a friend" if k == 0 else ""}
                             for k, p in enumerate(cta_parts[:2])], "label": ""})

    for sc in scenes:
        sc["narration"] = " ".join(ln["say"] for ln in sc["lines"])
        sc["on_screen_text"] = sc["title"]
        sc["visual_query"] = (sc["icons"] or [""])[0] if not str((sc["icons"] or [""])[0]).startswith("character") \
            else ((sc["icons"] + [""])[1])
        sc["chart"] = None

    th = o.get("thumbnail") if isinstance(o.get("thumbnail"), dict) else {}
    meta = {"style": "doodle", "thumbnail": {
        "text": _c(th.get("text"))[:40] or title[:30].upper(),
        "icon": _c(th.get("icon")) or (secs[0].get("icon") if secs else "bulb"),
        "good_label": _c(th.get("good_label"))[:14], "bad_label": _c(th.get("bad_label"))[:14],
        "highlight": _c(th.get("highlight"))[:30], "pill": _c(th.get("pill"))[:28],
        "visual": _c(th.get("visual")), "expression": _c(th.get("expression"))}}
    return {"title": title, "hook": " ".join(hook_says), "cta": cta_text, "scenes": scenes, "meta": meta,
            "provider": res.provider, "model": res.model}
