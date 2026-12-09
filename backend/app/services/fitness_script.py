"""Script writer for the 3D fitness mannequin style (Shorts and long workouts).

Short (under ~90 s): punchy list format - a one-line hook, "Number one: <exercise>" with one cue each, and a
"save this workout" ending. Long: a full workout - a hook, why it works, each exercise explained (how to do
it, form tips, a common mistake), then a recap.

Exercises must come from the mannequin's library so every one can be animated; the model picks keys from an
enum. A local 3B model (Ollama) stays on format thanks to the JSON schemas; anything missing gets a safe
default, so a weak reply never breaks a video.
"""
from __future__ import annotations

import re
from typing import Callable

from ..db.models import Channel, ChannelSettings, ContentTopic
from ..pipeline import exercises as X
from ..pipeline import mannequin as m
from ..providers.llm.base import LLMResult

LIB = [k for k in X.EX if k not in ("showcase", "flex")]
ORDINALS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "hook_text": {"type": "string"},
        "hook_say": {"type": "array", "items": {"type": "string"}},
        "exercises": {"type": "array", "items": {"type": "object", "properties": {
            "exercise": {"type": "string", "enum": LIB},
            "name": {"type": "string"},
            "muscles": {"type": "array", "items": {"type": "string", "enum": list(m.GROUPS)}},
            "reps": {"type": "string"},
            "cue": {"type": "string"},
            "tips": {"type": "array", "items": {"type": "string"}}},
            "required": ["exercise", "name", "muscles", "reps", "cue", "tips"]}},
        "outro_text": {"type": "string"},
        "outro_say": {"type": "string"},
        "thumbnail_text": {"type": "string"},
    },
    "required": ["title", "hook_text", "hook_say", "exercises", "outro_text", "outro_say", "thumbnail_text"],
}

DETAIL_SCHEMA = {
    "type": "object",
    "properties": {"say": {"type": "array", "items": {"type": "string"}}},
    "required": ["say"],
}

PLAN_SYSTEM = """You plan faceless fitness videos in which a 3D training mannequin performs each exercise while a
narrator speaks. Style: confident, energetic, short sentences, talk to the viewer as "you". The hook names a
problem the viewer feels (e.g. "Your chest looks flat in a T-shirt?") and promises a fix. Each exercise gets
one clear form cue. Give safe, widely accepted training advice; NEVER invent statistics, studies or
guarantees (no "grow 2 inches in 7 days"). Pick exercises ONLY from the allowed list. Output JSON only."""

DETAIL_SYSTEM = """You write the narration for ONE exercise in a fitness video with a 3D mannequin demonstrating it.
Short spoken sentences (6 to 16 words), energetic but calm, "you" voice. Cover: how to do it step by step,
what to feel, one common mistake and how to fix it. Safe, widely accepted advice only, no invented numbers or
studies. Output JSON only."""

WORDS_PER_SEC = 2.6


def _c(x) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()


def _sentence(x: str) -> str:
    x = _c(x)
    return x if not x or x.endswith((".", "!", "?")) else x + "."


def exercise_count(seconds: int) -> int:
    if seconds <= 75:
        return 3 if seconds < 50 else 4
    return max(4, min(10, round((seconds - 40) / 40)))


def generate(call: Callable[[str, str, dict, str], LLMResult], channel: Channel, cs: ChannelSettings,
             topic: ContentTopic, language_name: str, sources_txt: str, seconds: int, on_step=None) -> dict:
    """Returns {"title", "hook", "cta", "scenes", "meta", "provider", "model"}."""
    step = on_step or (lambda frac: None)
    step(0.02)
    n = exercise_count(seconds)
    short = seconds <= 90
    names = ", ".join(f"{k} ({X.EX[k].name})" for k in LIB)
    prompt = f"""Channel: {channel.name} | Niche: {channel.niche} | Audience: {channel.target_audience or 'general'}
Language for everything spoken or written on screen: {language_name}
Topic: {topic.title}
Angle: {topic.angle or '-'}
Notes:
{sources_txt}

Plan a {seconds}-second {'Short' if short else 'YouTube workout video'} with exactly {n} exercises.
Allowed exercises (use the key in "exercise"): {names}
- title: a scroll-stopping title about the topic (max 70 characters).
- hook_text: 2-5 punchy words shown huge on screen.
- hook_say: {'1-2' if short else '2-3'} short spoken sentences: the problem, then the promise.
- exercises: exactly {n}, all different, in a sensible order for this goal. For each: exercise (key),
  name (what the narrator calls it, may be a variation, e.g. "Diamond Push-Up"), muscles it trains (1-3),
  reps (e.g. "3 x 12" or "3 x 30 sec"), cue (one spoken form cue, 6-14 words),
  tips ({'1' if short else '2-3'} very short on-screen form tips, 2-5 words each).
- outro_text: 2-4 words on screen (e.g. "Save this workout").
- outro_say: one or two spoken sentences asking to save and follow.
- thumbnail_text: 3-6 words in capitals, the curiosity hook."""
    res = call(PLAN_SYSTEM, prompt, PLAN_SCHEMA, "script_outline")
    o = res.data or {}
    step(0.3)
    title = _c(o.get("title"))[:120] or topic.title
    exs = []
    seen = set()
    for e in o.get("exercises") or []:
        if not isinstance(e, dict):
            continue
        key = X.resolve(_c(e.get("exercise")), _c(e.get("name")))
        if key in ("showcase", "flex") or key in seen:
            continue
        seen.add(key)
        exs.append({"exercise": key, "name": _c(e.get("name"))[:40] or X.EX[key].name,
                    "muscles": m.norm_muscles(e.get("muscles") or []) or list(X.EX[key].muscles),
                    "reps": _c(e.get("reps"))[:20] or ("3 x 30 sec" if X.EX[key].hold else "3 x 12"),
                    "cue": _c(e.get("cue")),
                    "tips": [_c(t)[:48] for t in (e.get("tips") or []) if _c(t)][:3]})
        if len(exs) >= n:
            break
    if len(exs) < 2:
        raise ValueError("The model did not return enough exercises")

    hook_say = [_sentence(x) for x in (o.get("hook_say") or []) if _c(x)][:3] or [_sentence(title)]
    scenes: list[dict] = [{"kind": "hook", "on_screen_text": _c(o.get("hook_text"))[:40] or title[:40],
                           "narration": " ".join(hook_say), "muscles": [], "exercise": "showcase"}]
    words_each = max(30, int((seconds - 30) / len(exs) * WORDS_PER_SEC))
    for i, e in enumerate(exs):
        ordinal = ORDINALS[i] if i < len(ORDINALS) else str(i + 1)
        if short:
            say = f"Number {ordinal}. {e['name']}. {_sentence(e['cue'])}"
        else:
            step(0.3 + 0.65 * i / len(exs))
            detail_prompt = f"""Video: {title}
Language: {language_name}
Exercise {i + 1} of {len(exs)}: {e['name']} (muscles: {', '.join(e['muscles'])}; {e['reps']})
Form cue: {e['cue']}
Write about {words_each} spoken words in 4 to 8 sentences. Do not start with the exercise number."""
            lines: list[str] = []
            try:
                d = call(DETAIL_SYSTEM, detail_prompt, DETAIL_SCHEMA, "script_section").data or {}
                lines = [_sentence(x) for x in (d.get("say") or []) if _c(x)][:9]
            except Exception:  # noqa: BLE001 - one weak exercise should not lose the whole script
                lines = []
            if not lines:
                lines = [_sentence(e["cue"])] + [_sentence(t) for t in e["tips"]]
            say = f"Exercise {ordinal}: {e['name']}. " + " ".join(lines)
        scenes.append({"kind": "exercise", "exercise": e["exercise"], "name": e["name"], "muscles": e["muscles"],
                       "reps": e["reps"], "tips": e["tips"], "narration": _c(say), "on_screen_text": e["name"]})
    cta = _c(cs.cta) or _c(o.get("outro_say")) or "Save this workout and follow for more."
    scenes.append({"kind": "outro", "on_screen_text": _c(o.get("outro_text"))[:30] or "Save this workout",
                   "narration": cta, "muscles": [], "exercise": "flex"})
    for sc in scenes:  # fields the other renderers and the metadata writer read
        sc.setdefault("visual_query", sc.get("name") or channel.niche)
        sc["section"] = {"hook": "hook", "exercise": "main", "outro": "cta"}[sc["kind"]]
        sc["chart"] = None
    step(1.0)
    meta = {"style": "fitness3d", "thumbnail": {"text": _c(o.get("thumbnail_text"))[:40] or title[:30].upper()}}
    return {"title": title, "hook": " ".join(hook_say), "cta": cta, "scenes": scenes, "meta": meta,
            "provider": res.provider, "model": res.model}
