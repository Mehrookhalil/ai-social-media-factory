"""Thumbnail / cover generator (Pillow). Templates are deterministic and editable from the UI."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from .frames import draw_text_block, gradient, soft_vignette
from .media import brand_colors, ffmpeg, hex_to_rgb

KINDS = {"youtube": (1280, 720), "vertical": (1080, 1920), "square": (1080, 1080)}
TEMPLATES = ("bold", "split", "minimal", "headline")


def extract_frame(video: Path, at: float, out: Path) -> Path:
    ffmpeg("-ss", f"{max(0, at):.2f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out))
    return out


def _cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    return ImageOps.fit(img.convert("RGB"), size, Image.LANCZOS)


def _logo(canvas: Image.Image, logo: Path | None, pos: str = "tr") -> None:
    if not logo or not logo.exists():
        return
    lg = Image.open(logo).convert("RGBA")
    lw = int(canvas.width * 0.13)
    lg = lg.resize((lw, max(1, int(lg.height * lw / lg.width))), Image.LANCZOS)
    m = int(canvas.width * 0.03)
    x = canvas.width - lw - m if pos.endswith("r") else m
    canvas.paste(lg, (x, m), lg)


def render_thumbnail(kind: str, template: str, text: str, language: str, brand: dict, out: Path,
                     background: Path | None = None, logo: Path | None = None, subtext: str = "") -> Path:
    size = KINDS[kind]
    w, h = size
    primary, secondary, accent = brand_colors(brand)
    bg = _cover(Image.open(background), size) if background and background.exists() else gradient(size, secondary, primary)
    text = (text or "").strip()[:90]
    if template == "split":
        bg = ImageEnhance.Brightness(bg).enhance(0.9)
        canvas = bg.copy()
        panel_w = int(w * (0.55 if w > h else 1.0))
        panel_h = h if w > h else int(h * 0.42)
        panel = Image.new("RGB", (panel_w, panel_h), hex_to_rgb(secondary))
        canvas.paste(panel, (0, 0 if w > h else h - panel_h))
        d = ImageDraw.Draw(canvas)
        if w > h:
            d.rectangle((panel_w - 14, 0, panel_w, h), fill=hex_to_rgb(accent))
            box = (int(w * .05), int(h * .12), panel_w - int(w * .05), int(h * .88))
        else:
            d.rectangle((0, h - panel_h - 14, w, h - panel_h), fill=hex_to_rgb(accent))
            box = (int(w * .07), h - panel_h + int(h * .04), int(w * .93), h - int(h * .05))
        draw_text_block(canvas, text, language, box, "#FFFFFF", int(min(w, h) * .16), stroke=0, shadow=False)
    elif template == "minimal":
        canvas = ImageEnhance.Brightness(bg.filter(ImageFilter.GaussianBlur(18))).enhance(0.55)
        d = ImageDraw.Draw(canvas, "RGBA")
        bw, bh = int(w * .84), int(h * (.5 if w > h else .3))
        x0, y0 = (w - bw) // 2, (h - bh) // 2
        d.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=36, fill=(*hex_to_rgb(secondary), 215),
                            outline=hex_to_rgb(accent), width=6)
        draw_text_block(canvas, text, language, (x0 + 40, y0 + 30, x0 + bw - 40, y0 + bh - 30), "#FFFFFF",
                        int(min(w, h) * .13), shadow=False)
    elif template == "headline":
        canvas = soft_vignette(ImageEnhance.Contrast(bg).enhance(1.15), 170)
        d = ImageDraw.Draw(canvas)
        band_h = int(h * (.12 if w > h else .07))
        d.rectangle((0, 0, w, band_h), fill=hex_to_rgb(accent))
        draw_text_block(canvas, (subtext or brand.get("name") or "").upper()[:40], "en",
                        (int(w * .04), 0, int(w * .8), band_h), secondary, int(band_h * .6), shadow=False)
        draw_text_block(canvas, text, language, (int(w * .06), int(h * .55), int(w * .94), int(h * .94)),
                        "#FFFFFF", int(min(w, h) * .15), stroke=4)
    else:  # bold
        canvas = soft_vignette(ImageEnhance.Color(bg).enhance(1.25), 190)
        d = ImageDraw.Draw(canvas)
        d.rectangle((0, h - int(h * .025), w, h), fill=hex_to_rgb(primary))
        top = int(h * (.45 if w > h else .55))
        draw_text_block(canvas, text, language, (int(w * .05), top, int(w * .95), int(h * .95)), accent,
                        int(min(w, h) * .17), stroke=6)
    _logo(canvas, logo)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
    # YouTube custom thumbnails must be under 2 MB.
    q = 85
    while out.stat().st_size > 2 * 1024 * 1024 and q > 40:
        canvas.convert("RGB").save(out, "JPEG", quality=q, optimize=True)
        q -= 10
    return out
