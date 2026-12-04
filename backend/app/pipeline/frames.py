"""Pillow-based motion graphics (Mode B "animated"): kinetic typography, animated bar charts,
branded backgrounds. Frames are streamed straight into ffmpeg as raw RGB, nothing touches disk."""
from __future__ import annotations

import math
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..core.config import get_settings
from .media import FPS, MediaError, encode_args, font_path, hex_to_rgb, is_rtl


def _tl(draw, text, font, rtl: bool) -> int:
    try:
        return int(draw.textlength(text, font=font, direction="rtl" if rtl else None))
    except (KeyError, ValueError):
        return int(draw.textlength(text, font=font))


@lru_cache(maxsize=128)
def load_font(language: str, size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    p = font_path(language, bold)
    if p:
        try:
            return ImageFont.truetype(p, size, layout_engine=ImageFont.Layout.RAQM)
        except (OSError, KeyError):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size)


def gradient(size: tuple[int, int], c1: str, c2: str, angle_deg: float = 135) -> Image.Image:
    w, h = size
    small = Image.new("RGB", (64, 64))
    a, b = hex_to_rgb(c1), hex_to_rgb(c2)
    ang = math.radians(angle_deg)
    dx, dy = math.cos(ang), math.sin(ang)
    px = small.load()
    for y in range(64):
        for x in range(64):
            t = ((x / 63 - 0.5) * dx + (y / 63 - 0.5) * dy) / math.sqrt(0.5) * 0.5 + 0.5
            t = max(0.0, min(1.0, t))
            px[x, y] = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
    return small.resize((w, h), Image.BICUBIC)


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, language: str = "en") -> list[str]:
    words, lines, cur = text.split(), [], ""
    direction = "rtl" if is_rtl(language) else None
    for w in words:
        trial = f"{cur} {w}".strip()
        try:
            width = draw.textlength(trial, font=font, direction=direction)
        except (KeyError, ValueError):
            width = draw.textlength(trial, font=font)
        if width <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit_text(draw, text: str, language: str, box_w: int, box_h: int, max_size: int, min_size: int = 28,
             spacing: float = 1.15):
    size = max_size
    while size >= min_size:
        font = load_font(language, size)
        lines = wrap_text(draw, text, font, box_w, language)
        if len(lines) * size * spacing <= box_h:
            return font, lines, size
        size -= 4
    font = load_font(language, min_size)
    return font, wrap_text(draw, text, font, box_w, language), min_size


def draw_text_block(img: Image.Image, text: str, language: str, box: tuple[int, int, int, int], color: str,
                    max_size: int, stroke: int = 0, stroke_color: str = "#000000", align: str = "center",
                    shadow: bool = True) -> None:
    x0, y0, x1, y1 = box
    draw = ImageDraw.Draw(img)
    font, lines, size = fit_text(draw, text, language, x1 - x0, y1 - y0, max_size)
    line_h = int(size * 1.15)
    total = line_h * len(lines)
    y = y0 + (y1 - y0 - total) // 2
    direction = "rtl" if is_rtl(language) else None
    for line in lines:
        try:
            lw = draw.textlength(line, font=font, direction=direction)
        except (KeyError, ValueError):
            lw = draw.textlength(line, font=font)
            direction = None
        x = x0 + ((x1 - x0 - lw) // 2 if align == "center" else 0)
        kw = {"direction": direction} if direction else {}
        if shadow:
            draw.text((x + 4, y + 5), line, font=font, fill=(0, 0, 0), **kw)
        draw.text((x, y), line, font=font, fill=hex_to_rgb(color, (255, 255, 255)), stroke_width=stroke,
                  stroke_fill=hex_to_rgb(stroke_color, (0, 0, 0)), **kw)
        y += line_h


class FrameWriter:
    """Pipes raw RGB frames into ffmpeg -> H.264 mp4."""

    def __init__(self, out: Path, size: tuple[int, int]):
        self.size = size
        cmd = [get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
               "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}", "-r", str(FPS), "-i", "-", *encode_args(20),
               "-an", str(out)]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    def write(self, img: Image.Image) -> None:
        self.proc.stdin.write(img.tobytes())

    def close(self) -> None:
        self.proc.stdin.close()
        err = self.proc.stderr.read().decode(errors="replace")
        if self.proc.wait() != 0:
            raise MediaError(f"frame encoder failed: {err[-500:]}")


def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def render_kinetic(out: Path, size: tuple[int, int], duration: float, headline: str, body: str, language: str,
                   colors: tuple[str, str, str], seed: int = 0) -> Path:
    """Animated text scene: drifting branded background, shapes, headline slide-in, body word reveal."""
    w, h = size
    primary, secondary, accent = colors
    base = gradient((w, h), secondary, primary, 120 + seed * 37 % 90)
    frames = max(1, int(round(duration * FPS)))
    words = body.split()
    rtl = is_rtl(language)
    writer = FrameWriter(out, size)
    try:
        # Pre-render text layers once; animate with position/alpha only (fast).
        head_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        if headline:
            draw_text_block(head_layer, headline, language, (int(w * .08), int(h * .12), int(w * .92), int(h * .34)),
                            accent, int(min(w, h) * .11), stroke=3)
        body_box = (int(w * .08), int(h * .40), int(w * .92), int(h * .80))
        body_font, body_lines, body_size = fit_text(ImageDraw.Draw(base), body, language, body_box[2] - body_box[0],
                                                    body_box[3] - body_box[1], int(min(w, h) * .075))
        body_line_h = int(body_size * 1.15)
        body_y = body_box[1] + (body_box[3] - body_box[1] - body_line_h * len(body_lines)) // 2
        for i in range(frames):
            t = i / FPS
            frame = base.copy()
            ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            for k in range(5):  # slow floating circles
                r = int(min(w, h) * (0.10 + 0.05 * ((k + seed) % 3)))
                cx = int(w * ((0.15 + 0.2 * k + 0.03 * math.sin(t * 0.6 + k)) % 1.0))
                cy = int(h * ((0.2 + 0.17 * k + 0.04 * math.cos(t * 0.5 + k * 1.7)) % 1.0))
                d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*hex_to_rgb(accent), 28))
            frame = Image.alpha_composite(frame.convert("RGBA"), ov)
            p = _ease(t / 0.6)
            if headline:
                shifted = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                shifted.paste(head_layer, (0, int((1 - p) * -h * 0.08)))
                if p < 1:
                    a = shifted.getchannel("A").point(lambda v, p=p: int(v * p))
                    shifted.putalpha(a)
                frame = Image.alpha_composite(frame, shifted)
            if words:
                n = max(1, min(len(words), int(len(words) * min(1.0, (t + 0.3) / max(0.6, duration * 0.75)))))
                fd = ImageDraw.Draw(frame)
                y = body_y
                remaining = n
                for line in body_lines:
                    lw = line.split()
                    part = " ".join(lw[:remaining]) if remaining < len(lw) else line
                    remaining -= len(lw)
                    if part:
                        full_w = _tl(fd, line, body_font, rtl)
                        x = (w - full_w) // 2
                        if rtl:  # right-aligned reveal for RTL scripts
                            x = x + full_w - _tl(fd, part, body_font, rtl)
                        kw = {"direction": "rtl"} if rtl else {}
                        fd.text((x + 3, y + 4), part, font=body_font, fill=(0, 0, 0), **kw)
                        fd.text((x, y), part, font=body_font, fill=(255, 255, 255), stroke_width=2,
                                stroke_fill=(0, 0, 0), **kw)
                    if remaining <= 0:
                        break
                    y += body_line_h
            writer.write(frame.convert("RGB"))
    finally:
        writer.close()
    return out


def render_chart(out: Path, size: tuple[int, int], duration: float, chart: dict, language: str,
                 colors: tuple[str, str, str]) -> Path:
    """Animated bar chart. Only used with figures that came from cited sources."""
    w, h = size
    primary, secondary, accent = colors
    base = gradient((w, h), secondary, "#020617", 160).convert("RGBA")
    labels = [str(x)[:18] for x in chart["labels"]]
    values = [float(v) for v in chart["values"]]
    vmax = max(max(values), 1e-9)
    all_int = all(float(v).is_integer() for v in values)
    title = str(chart.get("title", ""))[:80]
    src = str(chart.get("source", ""))[:90]
    small = load_font("en", int(min(w, h) * .028), bold=False)
    lab_font = load_font(language, int(min(w, h) * .034))
    frames = max(1, int(round(duration * FPS)))
    left, right, top, bottom = int(w * .12), int(w * .90), int(h * .30), int(h * .80)
    n = len(values)
    gap = (right - left) / n
    bw = gap * 0.62
    static = base.copy()
    draw_text_block(static, title, language, (int(w * .06), int(h * .08), int(w * .94), int(h * .24)), "#FFFFFF",
                    int(min(w, h) * .07), stroke=2)
    sd = ImageDraw.Draw(static)
    sd.line((left, bottom, right, bottom), fill=(255, 255, 255, 160), width=3)
    sd.text((int(w * .06), int(h * .93)), f"Source: {src}", font=small, fill=(203, 213, 225))
    writer = FrameWriter(out, size)
    try:
        for i in range(frames):
            t = i / FPS
            frame = static.copy()
            d = ImageDraw.Draw(frame)
            for k, (lab, val) in enumerate(zip(labels, values)):
                p = _ease((t - k * 0.15) / 1.0)
                bh = (bottom - top) * (val / vmax) * p
                x = left + gap * k + (gap - bw) / 2
                d.rounded_rectangle((x, bottom - bh, x + bw, bottom), radius=12,
                                    fill=hex_to_rgb(accent if k == values.index(max(values)) else primary))
                d.text((x + bw / 2, bottom + 18), lab, font=lab_font, fill=(226, 232, 240), anchor="ma")
                if p > 0.05:
                    txt = f"{val * p:,.0f}" if all_int else f"{val * p:,.1f}"
                    d.text((x + bw / 2, bottom - bh - 14), txt, font=lab_font, fill=(255, 255, 255), anchor="md")
            writer.write(frame.convert("RGB"))
    finally:
        writer.close()
    return out


def soft_vignette(img: Image.Image, strength: int = 140) -> Image.Image:
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rectangle((0, int(h * .45), w, h), fill=strength)
    mask = mask.filter(ImageFilter.GaussianBlur(h // 8))
    dark = Image.new("RGB", (w, h), (0, 0, 0))
    return Image.composite(dark, img.convert("RGB"), mask)
