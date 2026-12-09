"""Reusable video templates: a named look built on one of the four render engines.

A template fixes the engine (faceless stock footage, animated motion graphics, realistic AI images, or the
whiteboard pencil sketch), the default format and length, the transitions and their speed, the caption
style, colour grade, music level and optional effects (letterbox, news lower third, podcast waveform,
transition whooshes). Templates are data: adding one needs no change to the renderer.

Honest limits: every template renders at Full HD (1080p). "AI character storytelling" needs an image
generator (local Stable Diffusion) and cannot be chosen without one.
"""
from __future__ import annotations

TEMPLATES: dict[str, dict] = {
    "cinematic_documentary": {
        "label": "Cinematic documentary",
        "description": "Stock footage with a film look: letterbox bars, soft colour grade, slow dissolves.",
        "mode": "faceless", "aspect": "16:9", "duration": (240, 480), "thumbnail": "minimal",
        "transitions": ["fade", "dissolve", "fadeblack"], "xfade": 0.8,
        "grade": "eq=contrast=1.06:saturation=0.86:gamma=0.97,vignette=PI/5", "letterbox": True,
        "subtitle_style": {"scale": 0.8}, "music_volume": 0.30,
    },
    "professional_educational": {
        "label": "Professional educational",
        "description": "Clean animated text and charts with calm transitions, for lessons and explainers.",
        "mode": "animated", "aspect": "16:9", "duration": (180, 360), "thumbnail": "split",
        "transitions": ["fade", "smoothleft", "slideup"], "xfade": 0.5, "music_volume": 0.25,
    },
    "animated_explainer": {
        "label": "Animated explainer (whiteboard)",
        "description": "Hand-drawn pencil sketches on paper, drawn while the narrator speaks.",
        "mode": "doodle", "aspect": "16:9", "duration": (180, 300), "thumbnail": "cartoon",
    },
    "motion_graphics": {
        "label": "Motion graphics",
        "description": "Bold kinetic typography and charts with fast slides and whoosh effects.",
        "mode": "animated", "aspect": "9:16", "duration": (30, 60), "thumbnail": "bold",
        "transitions": ["slideup", "smoothup", "circleopen", "wiperight"], "xfade": 0.3, "sfx": True,
        "music_volume": 0.4,
    },
    "faceless_storytelling": {
        "label": "Faceless storytelling",
        "description": "Moody stock footage with large centred captions, made for stories.",
        "mode": "faceless", "aspect": "9:16", "duration": (45, 90), "thumbnail": "bold",
        "transitions": ["fade", "dissolve"], "xfade": 0.6, "grade": "eq=contrast=1.05:saturation=0.9",
        "subtitle_style": {"position": "center", "scale": 1.15}, "music_volume": 0.35,
    },
    "news_style": {
        "label": "News-style presentation",
        "description": "Boxed captions, a channel lower third and quick wipes, like a news explainer.",
        "mode": "faceless", "aspect": "16:9", "duration": (60, 180), "thumbnail": "headline",
        "transitions": ["wiperight", "slideleft"], "xfade": 0.35, "sfx": True, "lower_third": True,
        "subtitle_style": {"box": True}, "music_volume": 0.2,
    },
    "podcast_style": {
        "label": "Podcast-style video",
        "description": "Calm branded background with a live audio waveform and key points on screen.",
        "mode": "animated", "aspect": "16:9", "duration": (300, 900), "thumbnail": "split",
        "transitions": ["fade"], "xfade": 0.6, "waveform": True, "music_volume": 0.15,
    },
    "finance_explainer": {
        "label": "Finance explainer",
        "description": "Animated charts from sourced figures and clear on-screen numbers.",
        "mode": "animated", "aspect": "16:9", "duration": (120, 300), "thumbnail": "split",
        "transitions": ["smoothleft", "fade", "slideup"], "xfade": 0.4, "music_volume": 0.25,
    },
    "health_explainer": {
        "label": "Health explainer (pencil sketch)",
        "description": "The Bodyscribe look: whiteboard sketches, chapters, a calm narrator.",
        "mode": "doodle", "aspect": "16:9", "duration": (180, 300), "thumbnail": "cartoon",
    },
    "short_viral_storytelling": {
        "label": "Short-form viral story",
        "description": "Fast cuts, big punchy captions and whooshes for Shorts, Reels and TikTok.",
        "mode": "faceless", "aspect": "9:16", "duration": (20, 45), "thumbnail": "bold",
        "transitions": ["smoothup", "circleopen", "slideup", "wiperight"], "xfade": 0.25, "sfx": True,
        "subtitle_style": {"position": "center", "scale": 1.25}, "music_volume": 0.4,
    },
    "stock_footage_documentary": {
        "label": "Stock-footage documentary",
        "description": "Longer documentary made from licensed stock footage with gentle dissolves.",
        "mode": "faceless", "aspect": "16:9", "duration": (240, 600), "thumbnail": "minimal",
        "transitions": ["dissolve", "fade"], "xfade": 0.7, "grade": "eq=contrast=1.04:saturation=0.95",
        "music_volume": 0.28,
    },
    "fitness_3d_short": {
        "label": "3D fitness Short",
        "description": "A 3D training mannequin does each exercise rep by rep, the worked muscle glows, "
                       "bold pop-up captions and a punchy voice-over. For Shorts, Reels and TikTok.",
        "mode": "fitness3d", "aspect": "9:16", "duration": (30, 60), "thumbnail": "fitness3d",
    },
    "fitness_3d_long": {
        "label": "3D fitness workout (long)",
        "description": "The same 3D mannequin for YouTube: a full workout with form tips on screen, "
                       "sets and reps, and a recap at the end.",
        "mode": "fitness3d", "aspect": "16:9", "duration": (240, 480), "thumbnail": "fitness3d",
    },
    "ai_character_storytelling": {
        "label": "AI-generated character story",
        "description": "Scenes illustrated by your image generator (local Stable Diffusion).",
        "mode": "realistic", "aspect": "9:16", "duration": (45, 90), "thumbnail": "bold",
        "transitions": ["fade", "dissolve"], "xfade": 0.5, "needs": "image_generator",
        "subtitle_style": {"position": "center"}, "music_volume": 0.35,
    },
}


def get(key: str | None) -> dict:
    return TEMPLATES.get(key or "", {})


def availability(key: str, has_image_generator: bool) -> tuple[bool, str]:
    t = TEMPLATES[key]
    if t.get("needs") == "image_generator" and not has_image_generator:
        return False, ("Needs an image generator. Local Stable Diffusion is not set up for this workspace, "
                       "so this template is not available yet.")
    return True, ""


def public(key: str, has_image_generator: bool) -> dict:
    t = TEMPLATES[key]
    ok, reason = availability(key, has_image_generator)
    return {"key": key, "label": t["label"], "description": t["description"], "engine": t["mode"],
            "aspect": t["aspect"], "duration_min_sec": t["duration"][0], "duration_max_sec": t["duration"][1],
            "thumbnail": t["thumbnail"], "available": ok, "reason": reason,
            "effects": [k for k in ("letterbox", "lower_third", "waveform", "sfx") if t.get(k)]}
