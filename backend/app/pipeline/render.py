"""The video engine: narration -> per-scene visuals -> transitions -> subtitles -> mix -> MP4.

Everything runs locally with FFmpeg + Pillow. No paid rendering service is used.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from ..providers.tts.engine import synthesize
from . import frames
from .media import FPS, SIZES, MediaError, brand_colors, encode_args, ffmpeg, media_duration
from .subtitles import Cue, scene_cues, write_ass, write_srt

TRANSITIONS = ["fade", "smoothleft", "circleopen", "slideup", "dissolve", "wiperight", "smoothup", "fadeblack"]
XFADE = 0.4          # seconds of overlap between scenes
SCENE_PAUSE = 0.30   # breath after each scene's narration
END_PAD = 0.8


class VisualSource(Protocol):
    def find_video(self, query: str, aspect: str, min_duration: float) -> tuple[Path, dict] | None: ...
    def find_image(self, query: str, aspect: str) -> tuple[Path, dict] | None: ...
    def generate_image(self, prompt: str, size: tuple[int, int]) -> tuple[Path, dict] | None: ...


class NoVisuals:
    def find_video(self, *a, **k):
        return None

    def find_image(self, *a, **k):
        return None

    def generate_image(self, *a, **k):
        return None


@dataclass
class RenderSpec:
    scenes: list[dict]
    language: str
    aspect: str
    mode: str                       # faceless | animated | realistic | doodle | fitness3d
    voice_id: str
    speed: float = 1.0
    brand: dict = field(default_factory=dict)
    logo_file: Path | None = None
    subtitles: bool = True
    subtitle_style: dict = field(default_factory=dict)
    music_file: Path | None = None  # operator-supplied licensed track
    synth_music: bool = True        # generated pad when no track (copyright-free)
    seed: int = 0
    disclaimer: str = ""            # small footer text in the doodle style
    template: dict = field(default_factory=dict)  # pipeline.templates entry (transitions, grade, effects)
    watermark: str = ""             # e.g. the Free plan's "Made with ..." mark; empty = none


@dataclass
class RenderResult:
    path: Path
    srt_path: Path
    duration: float
    render_seconds: float
    tts_seconds: float
    attributions: list[dict]
    scene_durations: list[float]
    clean_scenes: list[Path] = field(default_factory=list)  # scenes with stock/AI footage and no text
    chapters: list[dict] = field(default_factory=list)      # [{"start": sec, "title": str, "layout": str}]


def _cover_filter(w: int, h: int) -> str:
    return (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={FPS},"
            f"format=yuv420p")


def _video_scene(src: Path, out: Path, size, length: float, seed: int) -> None:
    w, h = size
    src_len = media_duration(src)
    start = 0.0
    if src_len > length + 1:
        start = random.Random(seed).uniform(0, min(src_len - length - 0.5, 8))
    ffmpeg("-ss", f"{start:.2f}", "-stream_loop", "-1", "-i", str(src), "-t", f"{length:.3f}",
           "-vf", _cover_filter(w, h) + ",eq=saturation=1.08:contrast=1.04", "-an", *encode_args(20), str(out))


def _image_scene(src: Path, out: Path, size, length: float, seed: int) -> None:
    """Ken Burns pan/zoom on a still image."""
    w, h = size
    frames_n = int(round(length * FPS))
    zoom_in = seed % 2 == 0
    z = f"min(1+0.0009*on,1.25)" if zoom_in else f"max(1.25-0.0009*on,1.0)"
    vf = (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
          f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames_n}:s={w}x{h}:fps={FPS},"
          f"setsar=1,format=yuv420p")
    ffmpeg("-loop", "1", "-i", str(src), "-t", f"{length:.3f}", "-vf", vf, "-an", *encode_args(20), str(out))


def _gradient_scene(out: Path, size, length: float, colors, seed: int) -> None:
    """Procedural animated brand background (used when no stock footage is configured)."""
    w, h = size
    c0, c1, c2 = (c.replace("#", "0x") for c in colors)
    ffmpeg("-f", "lavfi", "-i",
           f"gradients=s={w}x{h}:c0={c0}:c1={c1}:c2={c2}:n=3:speed=0.012:seed={seed}:duration={length:.3f}:r={FPS}",
           "-vf", "vignette=PI/5,format=yuv420p", "-t", f"{length:.3f}", *encode_args(22), str(out))


def _whoosh(out: Path) -> Path:
    """Generated transition whoosh (filtered pink noise with a swept band; original, royalty-free)."""
    if not out.exists():
        ffmpeg("-f", "lavfi", "-i", "anoisesrc=d=0.6:c=pink:a=0.6:r=48000",
               "-af", "highpass=f=300,lowpass=f=4000,afade=t=in:d=0.25,afade=t=out:st=0.25:d=0.35,volume=0.35",
               "-ac", "2", str(out))
    return out


def _synth_pad(out: Path, duration: float, seed: int) -> Path:
    """Generated ambient chord pad (original, royalty-free). Chords change every 4s with click-free envelopes."""
    progressions = [[(220.0, 277.18, 329.63), (196.0, 246.94, 293.66), (174.61, 220.0, 261.63), (196.0, 246.94, 329.63)],
                    [(261.63, 329.63, 392.0), (220.0, 261.63, 329.63), (174.61, 220.0, 261.63), (196.0, 246.94, 293.66)]]
    prog = progressions[seed % len(progressions)]

    def chord_expr(ch):
        return "+".join(f"sin(2*PI*{f}*t)" for f in ch)

    expr = "0"
    for i, ch in enumerate(prog):
        expr = f"if(eq(floor(mod(t,16)/4),{i}),{chord_expr(ch)},{expr})"
    env = "(0.5-0.5*cos(2*PI*mod(t,4)/4))"
    ffmpeg("-f", "lavfi", "-i", f"aevalsrc='0.05*{env}*({expr})':s=48000:d={duration + 1:.2f}",
           "-af", "lowpass=f=1200,aecho=0.8:0.7:60:0.3,volume=0.9", "-ac", "2", str(out))
    return out


def render_video(spec: RenderSpec, workdir: Path, out_path: Path, visuals: VisualSource | None = None,
                 progress: Callable[[str, float], None] | None = None) -> RenderResult:
    """progress(stage, fraction): stage is "voice", "drawing" (visuals) or "mixing"; fraction 0..1."""
    progress = progress or (lambda stage, frac: None)
    t_start = time.monotonic()
    visuals = visuals or NoVisuals()
    workdir.mkdir(parents=True, exist_ok=True)
    size = SIZES[spec.aspect]
    colors = brand_colors(spec.brand)
    rnd = random.Random(spec.seed)
    tpl = spec.template or {}
    xf = float(tpl.get("xfade", XFADE))
    transitions = tpl.get("transitions") or TRANSITIONS
    if not spec.scenes:
        raise MediaError("Script has no scenes")
    if spec.mode == "doodle":
        return _render_doodle(spec, workdir, out_path, t_start, progress)
    if spec.mode == "fitness3d":
        return _render_fitness(spec, workdir, out_path, t_start, progress)

    # 1) narration per scene
    tts_t = time.monotonic()
    wavs, durs = [], []
    for i, sc in enumerate(spec.scenes):
        wav = workdir / f"narration_{i:03d}.wav"
        d = synthesize(sc["narration"], spec.voice_id, wav, spec.speed)
        wavs.append(wav)
        durs.append(d + (END_PAD if i == len(spec.scenes) - 1 else SCENE_PAUSE))
        progress("voice", (i + 1) / len(spec.scenes))
    tts_seconds = time.monotonic() - tts_t

    # 2) visuals per scene
    attributions: list[dict] = []
    scene_files: list[Path] = []
    used_ids: set[str] = set()
    clean: list[Path] = []
    n = len(spec.scenes)
    for i, sc in enumerate(spec.scenes):
        length = durs[i] + (xf if i < n - 1 else 0)
        out = workdir / f"scene_{i:03d}.mp4"
        query = sc.get("visual_query") or ""
        seed = spec.seed + i
        done = False
        if spec.mode == "animated":
            if sc.get("chart"):
                frames.render_chart(out, size, length, sc["chart"], spec.language, colors)
            else:
                frames.render_kinetic(out, size, length, sc.get("on_screen_text") or "", sc["narration"],
                                      spec.language, colors, seed)
            done = True
        elif spec.mode == "realistic":
            if sc.get("chart"):
                frames.render_chart(out, size, length, sc["chart"], spec.language, colors)
                done = True
            for getter in (lambda: visuals.generate_image(query, size), lambda: visuals.find_image(query, spec.aspect)):
                if done:
                    break
                found = getter()
                if found and found[1].get("id") not in used_ids:
                    _image_scene(found[0], out, size, length, seed)
                    clean.append(out)
                    attributions.append(found[1])
                    used_ids.add(found[1].get("id"))
                    done = True
        if not done and spec.mode in ("faceless", "realistic"):
            if sc.get("chart"):
                frames.render_chart(out, size, length, sc["chart"], spec.language, colors)
                done = True
            else:
                found = visuals.find_video(query, spec.aspect, min(length, 30))
                if found and found[1].get("id") not in used_ids:
                    _video_scene(found[0], out, size, length, seed)
                    clean.append(out)
                    attributions.append(found[1])
                    used_ids.add(found[1].get("id"))
                    done = True
        if not done:  # no stock/AI visual available: animated branded motion background
            frames.render_kinetic(out, size, length, "", "", spec.language, colors, seed)
        scene_files.append(out)
        progress("drawing", (i + 1) / n)

    # 3) subtitles (timed from real audio)
    cues: list[Cue] = []
    heads: list[Cue] = []
    t = 0.0
    for i, sc in enumerate(spec.scenes):
        speech = durs[i] - (END_PAD if i == n - 1 else SCENE_PAUSE)
        cues += scene_cues(sc["narration"], t + 0.05, speech)
        if sc.get("on_screen_text") and spec.mode != "animated" and not sc.get("chart"):
            heads.append(Cue(t + 0.1, t + min(durs[i], 3.5), sc["on_screen_text"]))
        t += durs[i]
    total = t
    ass = workdir / "subs.ass"
    burn_subs = spec.subtitles and spec.mode != "animated"
    sub_style = {**(tpl.get("subtitle_style") or {}), **(spec.subtitle_style or {})}
    write_ass(ass, size, cues if burn_subs else [], heads, spec.language, sub_style, colors,
              lower_third=(spec.brand.get("name") or "") if tpl.get("lower_third") else "",
              watermark=spec.watermark, total=total)
    srt = out_path.with_suffix(".srt")
    write_srt(srt, cues)

    # 4) music bed
    music = None
    if spec.music_file and spec.music_file.exists():
        music = spec.music_file
    elif spec.synth_music:
        music = _synth_pad(workdir / "pad.wav", total, spec.seed)

    progress("mixing", 0.0)
    # 5) final composition: xfade chain + subtitles + logo + audio mix + loudness normalisation
    args: list[str] = []
    for f in scene_files:
        args += ["-i", str(f)]
    for wv in wavs:
        args += ["-i", str(wv)]
    idx = len(scene_files) + len(wavs)
    if music:
        args += ["-stream_loop", "-1", "-i", str(music)]
        music_idx = idx
        idx += 1
    logo_idx = None
    if spec.logo_file and spec.logo_file.exists():
        args += ["-i", str(spec.logo_file)]
        logo_idx = idx
        idx += 1

    fg = []
    for i in range(n):
        fg.append(f"[{i}:v]settb=AVTB,fps={FPS},format=yuv420p[s{i}]")
    prev, offset = "s0", 0.0
    for i in range(1, n):
        offset += durs[i - 1]
        tr = transitions[rnd.randrange(len(transitions))]
        fg.append(f"[{prev}][s{i}]xfade=transition={tr}:duration={xf}:offset={offset:.3f}[x{i}]")
        prev = f"x{i}"
    # template look before the text layer, so captions stay crisp
    if tpl.get("grade"):
        fg.append(f"[{prev}]{tpl['grade']}[gr]")
        prev = "gr"
    if tpl.get("letterbox") and size[0] > size[1]:
        bar = int(size[1] * 0.09)
        fg.append(f"[{prev}]drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,"
                  f"drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill[lb]")
        prev = "lb"
    ass_path = str(ass).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    fg.append(f"[{prev}]ass='{ass_path}'[vs]")
    vlabel = "vs"
    if logo_idx is not None:
        lw = int(size[0] * 0.14)
        fg.append(f"[{logo_idx}:v]scale={lw}:-1,format=rgba,colorchannelmixer=aa=0.85[lg]")
        fg.append(f"[vs][lg]overlay=W-w-{int(size[0] * .04)}:{int(size[1] * .03)}[vl]")
        vlabel = "vl"
    for i in range(n):
        fg.append(f"[{n + i}:a]aresample=48000,aformat=channel_layouts=mono,apad=whole_dur={durs[i]:.3f}[a{i}]")
    fg.append("".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1,aformat=channel_layouts=stereo[narr]")
    if tpl.get("waveform"):
        ww, wh = int(size[0] * 0.8), int(size[1] * 0.16)
        fg.append("[narr]asplit=2[narrw][wvsrc]")
        fg.append(f"[wvsrc]showwaves=s={ww}x{wh}:mode=cline:rate={FPS}:colors=white@0.85,format=rgba[wv]")
        fg.append(f"[{vlabel}][wv]overlay=(W-w)/2:H-h-{int(size[1] * 0.2)}:shortest=1[vw]")
        vlabel = "vw"
        nl = "narrw"
    else:
        nl = "narr"
    if tpl.get("sfx") and n > 1:
        whoosh = _whoosh(workdir / "whoosh.wav")
        args += ["-i", str(whoosh)]
        w_idx = idx
        idx += 1
        offs, acc = [], 0.0
        for i in range(1, n):
            acc += durs[i - 1]
            offs.append(max(0.0, acc - 0.3))
        fg.append(f"[{w_idx}:a]aresample=48000,aformat=channel_layouts=stereo,asplit={len(offs)}"
                  + "".join(f"[w{k}]" for k in range(len(offs))))
        for k, o in enumerate(offs):
            fg.append(f"[w{k}]adelay={int(o * 1000)}|{int(o * 1000)}[wd{k}]")
        fg.append(f"[{nl}]" + "".join(f"[wd{k}]" for k in range(len(offs)))
                  + f"amix=inputs={len(offs) + 1}:duration=first:normalize=0[narrs]")
        nl = "narrs"
    if music:
        fg.append(f"[{nl}]asplit=2[narr1][narr2]")
        fg.append(f"[{music_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={float(tpl.get('music_volume', 0.35)):.2f},"
                  f"atrim=0:{total:.3f},afade=t=in:d=1,afade=t=out:st={max(0, total - 1.5):.3f}:d=1.5[mus]")
        fg.append("[mus][narr2]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck]")
        fg.append("[narr1][duck]amix=inputs=2:duration=first:normalize=0[mix]")
        alabel = "mix"
    else:
        alabel = nl
    fg.append(f"[{alabel}]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(*args, "-filter_complex", ";".join(fg), "-map", f"[{vlabel}]", "-map", "[aout]",
           *encode_args(21), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", f"{total:.3f}",
           "-movflags", "+faststart", str(out_path))
    starts, acc = [], 0.0
    for d in durs:
        starts.append(acc)
        acc += d
    chapters = [{"start": round(st, 2), "title": sc.get("on_screen_text") or "", "layout": "section"}
                for st, sc in zip(starts, spec.scenes)]
    return RenderResult(path=out_path, srt_path=srt, duration=media_duration(out_path),
                        render_seconds=time.monotonic() - t_start, tts_seconds=tts_seconds,
                        attributions=attributions, scene_durations=durs, clean_scenes=clean, chapters=chapters)


def _render_doodle(spec: RenderSpec, workdir: Path, out_path: Path, t_start: float, progress) -> RenderResult:
    """Whiteboard explainer: one continuous hand-drawn frame stream + line-timed narration."""
    from . import doodle

    res = doodle.render_doodle(spec.scenes, spec.language, spec.aspect, spec.voice_id, spec.speed, workdir,
                               spec.brand, spec.disclaimer, spec.seed, progress=progress, watermark=spec.watermark)
    music = None
    if spec.music_file and spec.music_file.exists():
        music = spec.music_file
    elif spec.synth_music:
        music = _synth_pad(workdir / "pad.wav", res.duration, spec.seed)
    progress("mixing", 0.0)
    doodle.mux(res.video_only, res.narration, music, res.duration, out_path, encode_args(21))
    srt = out_path.with_suffix(".srt")
    write_srt(srt, res.cues)
    durs = [sc.dur for sc in res.scenes]
    return RenderResult(path=out_path, srt_path=srt, duration=media_duration(out_path),
                        render_seconds=time.monotonic() - t_start, tts_seconds=res.tts_seconds, attributions=[],
                        scene_durations=durs, clean_scenes=[],
                        chapters=[{"start": round(sc.start, 2), "title": sc.title, "layout": sc.layout}
                                  for sc in res.scenes])


def _render_fitness(spec: RenderSpec, workdir: Path, out_path: Path, t_start: float, progress) -> RenderResult:
    """3D fitness mannequin: exercises animated rep by rep, pop-up captions, generated workout beat."""
    from . import doodle, fitness3d

    res = fitness3d.render_fitness(spec.scenes, spec.language, spec.aspect, spec.voice_id, spec.speed, workdir,
                                   spec.brand, spec.disclaimer, spec.seed, progress=progress,
                                   watermark=spec.watermark)
    music = None
    if spec.music_file and spec.music_file.exists():
        music = spec.music_file
    elif spec.synth_music:
        music = fitness3d._beat(workdir / "beat.wav", res.duration, bpm=96 + spec.seed % 12)
    progress("mixing", 0.0)
    doodle.mux(res.video_only, res.narration, music, res.duration, out_path, encode_args(21))
    srt = out_path.with_suffix(".srt")
    write_srt(srt, res.cues)
    return RenderResult(path=out_path, srt_path=srt, duration=media_duration(out_path),
                        render_seconds=time.monotonic() - t_start, tts_seconds=res.tts_seconds, attributions=[],
                        scene_durations=[sc.dur for sc in res.scenes], clean_scenes=[],
                        chapters=[{"start": round(sc.start, 2), "title": sc.title or sc.kind.title(),
                                   "layout": sc.kind} for sc in res.scenes])
