"""Built-in niches, content languages and tones for the AI content generator.

Niches and sub-niches are suggestions: a channel's niche is free text, and each workspace can add its own
niches (custom_niches table). The language list can be extended by the platform administrator
(system_settings 'content:languages'), so adding a language needs no code change.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import CustomNiche, SystemSetting
from ..db.session import system_session

NICHES: dict[str, list[str]] = {
    "Health and Fitness": ["Sleep", "Nutrition", "Weight loss", "Home workouts", "Mental health", "Healthy ageing",
                           "Body facts"],
    "Finance": ["Personal budgeting", "Saving and investing basics", "Credit and debt", "Retirement",
                "Islamic finance", "Side income"],
    "Cryptocurrency": ["Crypto basics", "Blockchain explained", "Security and scams", "Crypto history"],
    "Technology": ["Gadgets", "How it works", "Software tips", "Cybersecurity", "Tech history"],
    "Artificial Intelligence": ["AI tools", "AI explained", "AI news explainers", "AI for business"],
    "Education": ["Study tips", "Languages", "Math explained", "Exam preparation"],
    "Motivation": ["Habits", "Discipline", "Success stories", "Mindset"],
    "Business": ["Entrepreneurship", "Marketing", "Small business", "Productivity", "Case studies"],
    "Travel": ["Destinations", "Budget travel", "Travel tips", "Culture"],
    "Food": ["Recipes", "Food science", "Healthy eating", "World cuisine"],
    "History": ["Ancient history", "Islamic history", "Wars and empires", "Mysteries", "Biographies"],
    "Science": ["Space", "Physics explained", "Biology", "Earth and climate", "Inventions"],
    "Facts": ["Did you know", "Myths debunked", "Weird facts", "Top lists"],
    "Lifestyle": ["Minimalism", "Self-improvement", "Home and organisation", "Relationships"],
    "Animals": ["Wildlife", "Pets", "Ocean life", "Animal facts"],
    "Entertainment": ["Movies explained", "Games", "Pop culture", "Trivia"],
    "News and Current Affairs": ["World news explainers", "Economy explained", "Tech news", "Local news"],
}

# Narration speed (words per second) drives script length for a target duration.
BUILTIN_LANGUAGES: dict[str, dict] = {
    "en": {"name": "English", "wps": 2.5},
    "ar": {"name": "Arabic", "wps": 2.0},
    "ur": {"name": "Urdu", "wps": 2.2},
    "hi": {"name": "Hindi", "wps": 2.3},
    "es": {"name": "Spanish", "wps": 2.6},
    "fr": {"name": "French", "wps": 2.5},
}
LANG_SETTING = "content:languages"

TONES = ["Friendly and clear", "Calm and reassuring", "Energetic", "Serious and factual", "Storytelling",
         "Humorous", "Inspirational", "Professional"]

DURATIONS = [  # presets offered in the generator; any value 15-1800 s is accepted
    {"key": "short", "label": "Short (30-60 s)", "seconds": 45},
    {"key": "medium", "label": "Medium (about 3 min)", "seconds": 180},
    {"key": "long", "label": "Long (5-8 min)", "seconds": 390},
]


def extra_languages() -> dict[str, dict]:
    with system_session() as s:
        row = s.get(SystemSetting, LANG_SETTING)
        items = (row.value or {}).get("languages", []) if row else []
    out = {}
    for it in items:
        code = str(it.get("code", "")).lower()
        if re.fullmatch(r"[a-z]{2}", code) and it.get("name"):
            out[code] = {"name": str(it["name"])[:40], "wps": float(it.get("wps") or 2.3)}
    return out


def languages() -> dict[str, dict]:
    return {**extra_languages(), **BUILTIN_LANGUAGES}


def save_extra_languages(items: list[dict]) -> dict[str, dict]:
    clean = []
    for it in items[:40]:
        code = str(it.get("code", "")).strip().lower()
        name = str(it.get("name", "")).strip()[:40]
        if not re.fullmatch(r"[a-z]{2}", code) or not name or code in BUILTIN_LANGUAGES:
            continue
        wps = min(4.0, max(1.0, float(it.get("wps") or 2.3)))
        clean.append({"code": code, "name": name, "wps": wps})
    with system_session() as s:
        row = s.get(SystemSetting, LANG_SETTING)
        if not row:
            row = SystemSetting(key=LANG_SETTING, value={})
            s.add(row)
        row.value = {"languages": clean}
    return languages()


def language_name(code: str) -> str:
    return languages().get(code, {}).get("name", code)


def words_per_second(code: str) -> float:
    return languages().get(code, {}).get("wps", 2.3)


def workspace_niches(s: Session) -> dict[str, list[str]]:
    """Built-in niches plus the workspace's own (the session is a tenant session, so RLS scopes it)."""
    out = {k: list(v) for k, v in NICHES.items()}
    for n in s.scalars(select(CustomNiche).order_by(CustomNiche.name)):
        out[n.name] = list(n.sub_niches or [])
    return out
