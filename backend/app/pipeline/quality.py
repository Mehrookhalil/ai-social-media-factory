"""Automated quality control of a rendered video, plus per-platform eligibility."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from ..core.config import get_settings
from .media import SIZES, probe

# Platform constraints for API publishing (verified against official docs, Dec 2026).
PLATFORM_RULES = {
    "youtube": {"min": 1, "max": 12 * 3600, "max_bytes": 256 * 1024 ** 3},
    "tiktok": {"min": 3, "max": 600, "max_bytes": 4 * 1024 ** 3},
    # 9:16 up to 90 s goes up as a Reel, anything else (e.g. 16:9, 3-5 min) as a normal Page video
    "facebook": {"min": 3, "max": 20 * 60, "max_bytes": 1024 ** 3},
    "instagram": {"min": 3, "max": 15 * 60, "max_bytes": 300 * 1024 ** 2},         # Reels
}


def _run_filter(path: Path, af: str | None = None, vf: str | None = None) -> str:
    cmd = [get_settings().ffmpeg_bin, "-hide_banner", "-nostats", "-i", str(path)]
    if vf:
        cmd += ["-vf", vf, "-an"]
    if af:
        cmd += ["-af", af, "-vn"]
    cmd += ["-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=900)
    return r.stderr.decode(errors="replace")


def check_video(path: Path, aspect: str, min_sec: float, max_sec: float) -> dict:
    errors, warnings = [], []
    info = probe(path)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    duration = float(info["format"].get("duration", 0))
    size_b = int(info["format"].get("size", 0))
    if not v:
        errors.append("No video stream")
    if not a:
        errors.append("No audio stream")
    w, h = (int(v["width"]), int(v["height"])) if v else (0, 0)
    if v and (w, h) != SIZES[aspect]:
        errors.append(f"Resolution {w}x{h} does not match {aspect} target {SIZES[aspect]}")
    if v and v.get("pix_fmt") != "yuv420p":
        errors.append(f"Pixel format {v.get('pix_fmt')} is not yuv420p")
    if duration < 3:
        errors.append("Video shorter than 3 seconds")
    elif duration < min_sec * 0.75:
        warnings.append(f"Duration {duration:.1f}s is well below the {min_sec}s target")
    elif duration > max_sec * 1.35:
        warnings.append(f"Duration {duration:.1f}s is well above the {max_sec}s target")

    black = _run_filter(path, vf="blackdetect=d=0.5:pix_th=0.08")
    black_total = sum(float(x) for x in re.findall(r"black_duration:([\d.]+)", black))
    if duration and black_total / duration > 0.3:
        errors.append(f"{black_total:.1f}s of black frames")

    loud = _run_filter(path, af="ebur128=framelog=quiet:peak=true")
    m = re.search(r"Integrated loudness:\s+I:\s+(-?[\d.]+)\s+LUFS", loud)
    lufs = float(m.group(1)) if m else None
    if lufs is None or lufs < -30:
        errors.append("Audio is silent or far too quiet")
    elif not -20 <= lufs <= -9:
        warnings.append(f"Loudness {lufs} LUFS outside the -20..-9 range")
    pm = re.search(r"True peak:\s+Peak:\s+(-?[\d.]+|-inf)\s+dBFS", loud)
    peak = float(pm.group(1)) if pm and pm.group(1) != "-inf" else None
    if peak is not None and peak > 0.0:
        errors.append(f"Audio clipping (true peak {peak:+.1f} dBFS)")
    elif peak is not None and peak > -0.5:
        warnings.append(f"Audio peaks close to clipping ({peak:+.1f} dBFS)")
    sil = _run_filter(path, af="silencedetect=n=-45dB:d=2.5")
    gaps = [float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", sil)]
    long_gaps = [g for g in gaps if g > 4.0]
    if long_gaps:
        errors.append(f"{len(long_gaps)} silent section(s), the longest {max(long_gaps):.1f}s")
    elif gaps:
        warnings.append(f"{len(gaps)} silent gap(s) longer than 2.5s")
    frz = _run_filter(path, vf="freezedetect=n=0.002:d=10")
    frozen = [float(x) for x in re.findall(r"freeze_duration:\s*([\d.]+)", frz)]
    if frozen:
        warnings.append(f"Picture does not move for {max(frozen):.0f}s in {len(frozen)} place(s)")

    eligible = {}
    for platform, rule in PLATFORM_RULES.items():
        reasons = []
        if not rule["min"] <= duration <= rule["max"]:
            reasons.append(f"duration must be {rule['min']}-{rule['max']}s")
        if size_b > rule["max_bytes"]:
            reasons.append("file too large")
        if rule.get("aspect") and rule["aspect"] != aspect:
            reasons.append(f"needs {rule['aspect']}")
        eligible[platform] = {"ok": not reasons, "reasons": reasons}
    return {"passed": not errors, "errors": errors, "warnings": warnings, "duration": round(duration, 2),
            "width": w, "height": h, "size_bytes": size_b, "loudness_lufs": lufs, "true_peak_dbfs": peak,
            "black_seconds": round(black_total, 2), "platforms": eligible}


_SRT_TIME = re.compile(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)")


def parse_srt(text: str) -> list[tuple[float, float, str]]:
    cues = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.strip().splitlines()
        for i, ln in enumerate(lines):
            m = _SRT_TIME.search(ln)
            if m:
                g = [int(x) for x in m.groups()]
                start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
                end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
                cues.append((start, end, " ".join(lines[i + 1:]).strip()))
                break
    return cues


def check_captions(srt_path: Path | None, duration: float) -> tuple[list[str], list[str]]:
    """Captions exist, are in order, are not empty and stay inside the video."""
    errors, warnings = [], []
    if not srt_path or not srt_path.exists():
        return ["Caption file is missing"], []
    cues = parse_srt(srt_path.read_text(encoding="utf-8", errors="replace"))
    if not cues:
        return ["Captions are empty"], []
    bad = sum(1 for st, en, tx in cues if en <= st or not tx)
    out_of_order = sum(1 for a, b in zip(cues, cues[1:]) if b[0] < a[0] - 0.01)
    if bad:
        errors.append(f"{bad} caption(s) with no text or no duration")
    if out_of_order:
        errors.append(f"{out_of_order} caption(s) out of order")
    if cues[-1][1] > duration + 1.0:
        errors.append(f"Captions run {cues[-1][1] - duration:.1f}s past the end of the video")
    covered = sum(min(en, duration) - st for st, en, _ in cues if st < duration)
    if duration and covered / duration < 0.4:
        warnings.append(f"Captions cover only {100 * covered / duration:.0f}% of the video")
    return errors, warnings


def check_package(thumbnail_files: list[Path], scene_count: int, rendered: list[dict]) -> list[str]:
    """Everything that must exist around the video: a thumbnail and every scene of the script."""
    errors = []
    if not any(p.exists() and p.stat().st_size > 1000 for p in thumbnail_files):
        errors.append("No thumbnail was produced")
    if rendered and len(rendered) < scene_count:
        errors.append(f"Only {len(rendered)} of {scene_count} scenes were rendered")
    return errors
