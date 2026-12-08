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

    loud = _run_filter(path, af="ebur128=framelog=quiet")
    m = re.search(r"Integrated loudness:\s+I:\s+(-?[\d.]+)\s+LUFS", loud)
    lufs = float(m.group(1)) if m else None
    if lufs is None or lufs < -30:
        errors.append("Audio is silent or far too quiet")
    elif not -20 <= lufs <= -9:
        warnings.append(f"Loudness {lufs} LUFS outside the -20..-9 range")
    sil = _run_filter(path, af="silencedetect=n=-45dB:d=2.5")
    long_silences = len(re.findall(r"silence_end", sil))
    if long_silences:
        warnings.append(f"{long_silences} silent gap(s) longer than 2.5s")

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
            "width": w, "height": h, "size_bytes": size_b, "loudness_lufs": lufs, "black_seconds": round(black_total, 2),
            "platforms": eligible}
