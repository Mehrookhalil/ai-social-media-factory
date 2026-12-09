"""End-to-end production of one video: topic -> script -> checks -> voice/render -> thumbnails ->
metadata -> QC -> schedule. Uses short DB transactions so a long render never holds a connection."""
from __future__ import annotations

import datetime as dt
import shutil
import uuid
from decimal import Decimal

from sqlalchemy import select

from ..db.models import (Channel, ChannelSettings, ContentTopic, Organization, Script, Thumbnail, Video)
from ..db.session import system_session
from ..core.config import get_settings
from ..providers.tts.engine import TTSError, natural_voice_exists, pick_voice
from ..services import billing, content
from ..services.common import abs_path, notify, org_dir, org_settings, record_usage, rel
from ..services.scheduling import schedule_video
from ..services.progress import Progress
from ..services.visuals import DBVisualSource
from .media import MediaError
from .quality import check_captions, check_package, check_video
from . import templates as video_templates
from .render import RenderSpec, render_video
from .thumbnails import KINDS, alternate_visuals, extract_frame, pick_visual, render_cartoon_thumbnail, render_thumbnail


class ProductionHeld(Exception):
    pass


def _music_file(org_id):
    lib = org_dir(org_id, "music")
    tracks = sorted(p for p in lib.iterdir() if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"})
    return tracks


def _footer_disclaimer(custom: str, niche: str) -> str:
    if custom:
        return custom.split("\n")[0][:80]
    n = (niche or "").lower()
    if any(w in n for w in ("health", "fitness", "medical", "nutrition", "body", "sleep", "diet")):
        return "Educational only, not medical advice"
    if any(w in n for w in ("finance", "money", "invest", "stock", "crypto", "trading")):
        return "Educational only, not financial advice"
    return ""


def _first_icon(scenes: list[dict]) -> str:
    for sc in scenes:
        for ic in sc.get("icons") or []:
            if not str(ic).startswith("character"):
                return str(ic)
    return (scenes[0].get("visual_query") if scenes else "") or "bulb"


def _thumb_args(sc: Script) -> dict:
    th = dict((sc.meta or {}).get("thumbnail") or {})
    return {"text": th.get("text") or sc.title[:40], "icon": th.get("icon") or _first_icon(sc.scenes),
            "good_label": th.get("good_label", ""), "bad_label": th.get("bad_label", ""),
            "pill": th.get("pill", ""), "highlight": th.get("highlight", ""), "visual": th.get("visual", ""),
            "expression": th.get("expression", "")}


def _thumbnail_variants(thumb_dir, sc: Script, language: str, seed: int) -> list[dict]:
    """Two extra YouTube thumbnails in the same look with a different drawing, for YouTube's "Test & Compare"."""
    a = _thumb_args(sc)
    main = pick_visual(a["icon"], a["good_label"], a["bad_label"], a["visual"])
    out = []
    for k, vis in enumerate(alternate_visuals(main), start=1):
        name = f"alt-{k}"
        path = thumb_dir / f"youtube-{name}.jpg"
        try:
            render_cartoon_thumbnail("youtube", a["text"], a["icon"], a["good_label"], a["bad_label"], path, language,
                                     variant=seed + k, pill=a["pill"], highlight=a["highlight"], visual=vis,
                                     expression=a["expression"])
            out.append({"name": name, "file_path": rel(path), "visual": vis})
        except Exception:  # noqa: BLE001 - a variant is optional
            continue
    return out


def create_video_row(org_id, channel_id, production_date: dt.date | None, slot_index: int | None,
                     script_id=None) -> uuid.UUID | None:
    """Reserve the (channel, day, slot). Returns None if another worker already owns it."""
    with system_session() as s:
        if production_date is not None:
            existing = s.scalar(select(Video).where(Video.channel_id == channel_id, Video.production_date == production_date,
                                                    Video.slot_index == slot_index))
            if existing:
                if existing.status == "failed":
                    existing.status, existing.error = "queued", None
                    return existing.id
                return None
        ch = s.get(Channel, channel_id)
        cs = s.get(ChannelSettings, channel_id)
        v = Video(org_id=org_id, channel_id=channel_id, script_id=script_id, status="queued",
                  production_mode=ch.video_style, aspect_ratio=cs.aspect_ratio,
                  target_duration_sec=(cs.duration_min_sec + cs.duration_max_sec) // 2,
                  production_date=production_date, slot_index=slot_index)
        s.add(v)
        s.flush()
        return v.id


def ensure_script(video_id, progress=None) -> uuid.UUID:
    """Pick/generate topic and script for the video. Raises ProductionHeld if the script needs review."""
    progress = progress or (lambda stage, frac=0.0, detail=None: None)
    progress("script", 0.0)
    with system_session() as s:
        v = s.get(Video, video_id)
        if v.script_id:
            sc = s.get(Script, v.script_id)
            if sc.status in ("needs_review", "rejected"):
                raise ProductionHeld("; ".join(sc.checks.get("hold_reasons") or ["Script needs review"]))
            return v.script_id
        org = s.get(Organization, v.org_id)
        ch = s.get(Channel, v.channel_id)
        cs = s.get(ChannelSettings, v.channel_id)
        topic = s.scalar(select(ContentTopic).where(ContentTopic.channel_id == ch.id, ContentTopic.status == "new")
                         .order_by(ContentTopic.source.desc(), ContentTopic.created_at).limit(1))
        if not topic:
            new = content.generate_topics(s, org, ch, cs, count=5)
            if not new:
                raise content.ContentError("Could not find a new, non-duplicate topic")
            topic = new[0]
        script = content.generate_script(s, org, ch, cs, topic, on_step=lambda f: progress("script", f))
        v.script_id, v.title = script.id, script.title
        if script.status == "needs_review":
            s.flush()
            raise ProductionHeld("; ".join(script.checks.get("hold_reasons") or ["Script needs review"]))
        return script.id


def render_and_package(video_id, progress=None) -> None:
    progress = progress or (lambda stage, frac=0.0, detail=None: None)
    with system_session() as s:
        v = s.get(Video, video_id)
        org = s.get(Organization, v.org_id)
        ch = s.get(Channel, v.channel_id)
        cs = s.get(ChannelSettings, v.channel_id)
        sc = s.get(Script, v.script_id)
        st = org_settings(org)
        v.status, v.title = "rendering", sc.title
        voice_cfg = ch.default_voice or {}
        acknowledged = st.get("acknowledged_voices", [])
        language = ch.language
    # outside the DB session: the first use of a voice may download it (Kokoro is ~350 MB)
    progress("voice", 0.0, "Loading the voice")
    try:
        choice = pick_voice(voice_cfg, language, acknowledged)
    except TTSError as exc:
        raise ProductionHeld(str(exc)) from exc
    voice = choice.voice_id
    with system_session() as s:
        v = s.get(Video, video_id)
        org = s.get(Organization, v.org_id)
        ch = s.get(Channel, v.channel_id)
        cs = s.get(ChannelSettings, v.channel_id)
        sc = s.get(Script, v.script_id)
        v.voice = choice.as_dict()
        # Render with the channel's current settings and record them on the video, so the quality check
        # compares against the format that was actually rendered (settings may change after queueing).
        v.aspect_ratio, v.production_mode = cs.aspect_ratio, ch.video_style
        v.target_duration_sec = (cs.duration_min_sec + cs.duration_max_sec) // 2
        if choice.fallback_reason:
            notify(s, org.id, f"Voice fallback: {ch.name}", choice.fallback_reason, "warning", f"/studio?video={v.id}")
        tracks = _music_file(org.id) if cs.music_enabled else []
        seed = int(uuid.UUID(str(video_id)).int % 10_000)
        spec = RenderSpec(scenes=sc.scenes, language=ch.language, aspect=cs.aspect_ratio, mode=ch.video_style,
                          voice_id=voice, speed=float(voice_cfg.get("speed", 1.0)), brand={**ch.brand, "name": ch.name},
                          logo_file=abs_path(ch.brand["logo_path"]) if ch.brand.get("logo_path") else None,
                          subtitles=cs.subtitles_enabled, subtitle_style=cs.subtitle_style or {},
                          music_file=tracks[seed % len(tracks)] if tracks else None,
                          synth_music=cs.music_enabled and not tracks, seed=seed,
                          disclaimer=_footer_disclaimer(cs.disclaimer, ch.niche),
                          template=video_templates.get(ch.video_template),
                          watermark=f"Made with {get_settings().app_name}" if billing.needs_watermark(s, org.id) else "")
        org_id, channel_id = org.id, ch.id

    out_dir = org_dir(org_id, "videos", str(channel_id))
    out = out_dir / f"{video_id}.mp4"
    work = org_dir(org_id, "work", str(video_id))
    try:
        with system_session() as s:
            visuals = DBVisualSource(s, org_id, seed)
            result = render_video(spec, work, out, visuals, progress=progress)
            progress("thumbnails", 0.0)
            if visuals.errors:
                notify(s, org_id, "Stock footage issues", "\n".join(visuals.errors[:5]), level="warning")
            record_usage(s, org_id, "ffmpeg", "render", "render_video", seconds=result.render_seconds,
                         nbytes=out.stat().st_size)
            record_usage(s, org_id, choice.engine, "tts", "synthesize",
                         seconds=result.tts_seconds)
            # thumbnails from a clean (text-free) footage frame when available
            bg = None
            if result.clean_scenes:
                bg = extract_frame(result.clean_scenes[0], 0.8, work / "thumb_bg.jpg")
            v = s.get(Video, video_id)
            ch = s.get(Channel, channel_id)
            cs = s.get(ChannelSettings, channel_id)
            sc = s.get(Script, v.script_id)
            thumb_dir = org_dir(org_id, "thumbnails", str(video_id))
            for kind in KINDS:
                path = thumb_dir / f"{kind}.jpg"
                bg_keep = None
                if bg:
                    bg_keep = thumb_dir / "background.jpg"
                    shutil.copyfile(bg, bg_keep)
                text = (sc.scenes[0].get("on_screen_text") or sc.title) if kind != "youtube" else sc.title
                template = cs.thumbnail_template
                if ch.video_style == "fitness3d":
                    from .fitness3d import render_thumbnail as render_fitness_thumbnail
                    template = "fitness3d"
                    text = ((sc.meta or {}).get("thumbnail") or {}).get("text") or sc.title
                    render_fitness_thumbnail(KINDS[kind], text, sc.scenes, path, ch.language,
                                             {**ch.brand, "name": ch.name}, variant=seed)
                elif ch.video_style == "doodle" or template == "cartoon":
                    template = "cartoon"
                    a = _thumb_args(sc)
                    text = a["text"]
                    render_cartoon_thumbnail(kind, text, a["icon"], a["good_label"], a["bad_label"], path, ch.language,
                                             variant=seed, pill=a["pill"], highlight=a["highlight"],
                                             visual=a["visual"], expression=a["expression"])
                else:
                    render_thumbnail(kind, template, text, ch.language, {**ch.brand, "name": ch.name}, path,
                                     background=bg_keep, subtext=ch.name,
                                     logo=abs_path(ch.brand["logo_path"]) if ch.brand.get("logo_path") else None)
                for old in s.scalars(select(Thumbnail).where(Thumbnail.video_id == video_id, Thumbnail.kind == kind)):
                    s.delete(old)
                w, h = KINDS[kind]
                s.add(Thumbnail(org_id=org_id, video_id=video_id, kind=kind, template=template,
                                params={"text": text, "background": rel(bg_keep) if bg_keep else None},
                                file_path=rel(path), width=w, height=h))
            meta = dict(v.meta or {})
            meta["chapters"] = result.chapters
            if template == "cartoon":
                meta["thumbnail_variants"] = _thumbnail_variants(thumb_dir, sc, ch.language, seed)
            v.meta = meta
            v.file_path, v.subtitle_path = rel(out), rel(result.srt_path)
            v.duration_sec = Decimal(str(round(result.duration, 2)))
            v.render_seconds = Decimal(str(round(result.render_seconds, 2)))
            v.attributions, v.file_size = result.attributions, out.stat().st_size
    finally:
        shutil.rmtree(work, ignore_errors=True)


def finalize(video_id, progress=None) -> str:
    if progress:
        progress("checks", 0.0)
    with system_session() as s:
        v = s.get(Video, video_id)
        org = s.get(Organization, v.org_id)
        ch = s.get(Channel, v.channel_id)
        cs = s.get(ChannelSettings, v.channel_id)
        sc = s.get(Script, v.script_id)
        content.build_metadata(s, org, ch, cs, sc, v)
        qc = check_video(abs_path(v.file_path), v.aspect_ratio, cs.duration_min_sec, cs.duration_max_sec)
        cap_err, cap_warn = check_captions(abs_path(v.subtitle_path) if v.subtitle_path else None, qc["duration"])
        thumbs = [abs_path(t.file_path) for t in s.scalars(select(Thumbnail).where(Thumbnail.video_id == v.id))]
        # whiteboard scripts are re-grouped into scenes by the renderer, so only stock/animated are counted
        rendered = (v.meta or {}).get("chapters") or [] if ch.video_style != "doodle" else []
        qc["errors"] += cap_err + check_package(thumbs, len(sc.scenes or []), rendered)
        qc["warnings"] += cap_warn
        qc["passed"] = not qc["errors"]
        v.qc = qc
        v.width, v.height = qc["width"], qc["height"]
        vv = v.voice or {}
        # hold only when eSpeak was a fallback, not when the operator deliberately chose an eSpeak voice
        robotic = (vv.get("engine") == "espeak" and not str(vv.get("requested") or "").startswith("espeak:")
                   and get_settings().hold_on_robotic_voice and natural_voice_exists(ch.language))
        if not qc["passed"] or robotic:
            v.status, v.hold_reasons = "held", [f"Quality: {e}" for e in qc["errors"]]
            if robotic:
                v.hold_reasons.append("Voice: robotic eSpeak fallback was used ("
                                      + ((v.voice or {}).get("fallback_reason") or "no natural voice available")
                                      + "). Download Kokoro in AI Provider Settings, then re-render, or approve as is.")
            notify(s, org.id, f"Video held: {v.title[:80]}", "\n".join(v.hold_reasons), "warning", f"/studio?video={v.id}")
            return v.status
        sc.status = "used"
        v.status, v.hold_reasons = "ready", []
        if cs.auto_publish and org_settings(org).get("auto_publish", True) and not cs.require_review:
            schedule_video(s, org, v)
        return v.status


def produce(org_id, channel_id, production_date: dt.date | None = None, slot_index: int | None = None,
            script_id=None, video_id=None) -> uuid.UUID | None:
    if video_id is None:
        video_id = create_video_row(org_id, channel_id, production_date, slot_index, script_id)
        if video_id is None:
            return None  # duplicate job: this slot is already produced or in progress
    progress = Progress(video_id)
    try:
        ensure_script(video_id, progress)
        render_and_package(video_id, progress)
        finalize(video_id, progress)
        progress("done", 1.0)
    except ProductionHeld as exc:
        with system_session() as s:
            v = s.get(Video, video_id)
            v.status, v.hold_reasons = "held", [str(exc)]
            notify(s, org_id, f"Video held for review: {v.title[:80] or 'untitled'}", str(exc), "warning",
                   f"/studio?video={video_id}")
    except (content.ContentError, MediaError, TTSError, Exception) as exc:
        with system_session() as s:
            v = s.get(Video, video_id)
            v.status, v.error = "failed", str(exc)[:2000]
            notify(s, org_id, "Video production failed", str(exc)[:1000], "error", f"/studio?video={video_id}")
        raise
    return video_id
