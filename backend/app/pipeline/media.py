"""FFmpeg/ffprobe helpers, fonts and colour utilities."""
from __future__ import annotations

import json
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from ..core.config import get_settings

SIZES = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}
FPS = 30


class MediaError(RuntimeError):
    pass


def ffmpeg(*args: str, timeout: int = 1800) -> None:
    cmd = [get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y", *args]
    r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    if r.returncode != 0:
        raise MediaError(f"ffmpeg failed: {r.stderr.decode(errors='replace')[-800:]}")


def ffmpeg_available() -> bool:
    return shutil.which(get_settings().ffmpeg_bin) is not None and shutil.which(get_settings().ffprobe_bin) is not None


def probe(path: Path) -> dict:
    r = subprocess.run([get_settings().ffprobe_bin, "-v", "error", "-show_format", "-show_streams", "-of", "json",
                        str(path)], capture_output=True, timeout=60)
    if r.returncode != 0:
        raise MediaError(f"ffprobe failed for {path.name}")
    return json.loads(r.stdout)


def media_duration(path: Path) -> float:
    return float(probe(path)["format"]["duration"])


def encode_args(crf: int = 21) -> list[str]:
    s = get_settings()
    args = ["-c:v", "libx264", "-preset", s.render_preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-g", str(FPS * 2)]
    if s.render_threads:
        args += ["-threads", str(s.render_threads)]
    return args


@lru_cache(maxsize=32)
def font_path(language: str = "en", bold: bool = True) -> str | None:
    family = {"ar": "Noto Sans Arabic", "ur": "Noto Nastaliq Urdu", "fa": "Noto Sans Arabic"}.get(language, "Noto Sans")
    for fam in (family, "Noto Sans", "DejaVu Sans"):
        pattern = f"{fam}:bold" if bold else fam
        try:
            r = subprocess.run(["fc-match", "-f", "%{file}", pattern], capture_output=True, timeout=10, text=True)
            p = r.stdout.strip()
            if p and Path(p).exists():
                return p
        except (FileNotFoundError, subprocess.TimeoutExpired):
            break
    return None


def font_family(language: str) -> str:
    return {"ar": "Noto Sans Arabic", "ur": "Noto Nastaliq Urdu", "fa": "Noto Sans Arabic"}.get(language, "Noto Sans")


def is_rtl(language: str) -> bool:
    return language in {"ar", "ur", "fa", "he"}


def hex_to_rgb(h: str, default=(20, 20, 30)) -> tuple[int, int, int]:
    try:
        h = h.lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except (ValueError, AttributeError, IndexError):
        return default


def ass_color(h: str, alpha: int = 0) -> str:
    r, g, b = hex_to_rgb(h, (255, 255, 255))
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def brand_colors(brand: dict) -> tuple[str, str, str]:
    return (brand.get("primary_color") or "#6D28D9", brand.get("secondary_color") or "#0F172A",
            brand.get("accent_color") or "#FACC15")
