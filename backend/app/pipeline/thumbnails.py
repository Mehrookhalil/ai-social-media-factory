"""Thumbnail / cover generator (Pillow). Templates are deterministic and editable from the UI."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from .frames import draw_text_block, gradient, soft_vignette
from .media import brand_colors, ffmpeg, hex_to_rgb

KINDS = {"youtube": (1280, 720), "vertical": (1080, 1920), "square": (1080, 1080)}
TEMPLATES = ("bold", "split", "minimal", "headline", "cartoon")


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
                     background: Path | None = None, logo: Path | None = None, subtext: str = "",
                     cartoon: dict | None = None) -> Path:
    if template == "cartoon":
        c = cartoon or {}
        icon = c.get("icon") or ""
        if not icon:
            from .doodle import keyword_icons
            icon = keyword_icons(text, 1)[0]
        return render_cartoon_thumbnail(kind, text, icon, c.get("good_label", ""), c.get("bad_label", ""), out,
                                        language, variant=int(c.get("variant", 0)))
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


# ------------------------------------------------------------------------------ cartoon (doodle style)
def _sunburst(size: tuple[int, int], c1=(247, 170, 40), c2=(250, 205, 80), rays: int = 22) -> Image.Image:
    from PIL import ImageDraw as _D
    import math as _m

    w, h = size
    img = Image.new("RGB", size, c2)
    d = _D.Draw(img)
    cx, cy, R = w / 2, h * 0.55, max(w, h) * 1.2
    for k in range(rays):
        a0 = 2 * _m.pi * k / rays
        a1 = a0 + _m.pi / rays
        d.polygon([(cx, cy), (cx + R * _m.cos(a0), cy + R * _m.sin(a0)), (cx + R * _m.cos(a1), cy + R * _m.sin(a1))],
                  fill=c1)
    img = img.filter(ImageFilter.GaussianBlur(2))
    return soft_radial(img, 0.45)


def soft_radial(img: Image.Image, strength: float) -> Image.Image:
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).ellipse((-w * .15, -h * .25, w * 1.15, h * 1.25), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(min(w, h) // 5))
    dark = ImageEnhance.Brightness(img).enhance(1 - strength)
    return Image.composite(img, dark, mask)


def _dark_glow(size: tuple[int, int]) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size, (22, 20, 28))
    for cx, col in ((0.12, (40, 150, 90)), (0.88, (190, 50, 50))):
        layer = Image.new("RGB", size, col)
        m = Image.new("L", size, 0)
        ImageDraw.Draw(m).ellipse((w * cx - w * .35, h * .1, w * cx + w * .35, h * 1.3), fill=150)
        img = Image.composite(layer, img, m.filter(ImageFilter.GaussianBlur(min(w, h) // 5)))
    return img


def _glow(sprite: Image.Image, color, radius: int) -> Image.Image:
    a = sprite.getchannel("A").filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(radius))
    g = Image.new("RGBA", sprite.size, (*color, 0))
    g.putalpha(a.point(lambda v: min(255, int(v * 1.6))))
    out = Image.new("RGBA", sprite.size, (0, 0, 0, 0))
    out.alpha_composite(g)
    out.alpha_composite(sprite)
    return out


def _outlined_text(canvas: Image.Image, text: str, font, center_x: int, top: int, fill=(255, 255, 255),
                   stroke=(30, 30, 40), sw: int = 10) -> int:
    d = ImageDraw.Draw(canvas)
    tw = d.textlength(text, font=font)
    x = int(center_x - tw / 2)
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((x + sw // 2 + 4, top + sw // 2 + 6), text, font=font, fill=(0, 0, 0, 150),
                            stroke_width=sw, stroke_fill=(0, 0, 0, 150))
    canvas.alpha_composite(sh.filter(ImageFilter.GaussianBlur(4)))
    d.text((x, top), text, font=font, fill=fill, stroke_width=sw, stroke_fill=stroke)
    asc, desc = font.getmetrics()
    return top + asc + desc


def _pill_badge(text: str, font, fill) -> Image.Image:
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = int(probe.textlength(text, font=font))
    asc, desc = font.getmetrics()
    ph = asc + desc + 24
    w, h = tw + ph, ph
    img = Image.new("RGBA", (w + 16, h + 16), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 12, w + 8, h + 12), radius=h // 2, fill=(0, 0, 0, 110))
    d.rounded_rectangle((4, 4, w + 4, h + 4), radius=h // 2, fill=(*fill, 255), outline=(30, 30, 40, 255), width=6)
    d.text((4 + ph // 2, 4 + 10), text, font=font, fill=(255, 255, 255), stroke_width=3, stroke_fill=(30, 30, 40))
    return img


def render_cartoon_thumbnail(kind: str, text: str, icon: str, good_label: str, bad_label: str, out: Path,
                             language: str = "en", variant: int = 0) -> Path:
    """Cartoon thumbnail: bold outlined title, a big doodle, good-vs-bad labels and two characters."""
    from . import doodle_art as art
    from .doodle import dfont

    size = KINDS[kind]
    w, h = size
    u = min(w, h) / 720
    bg = (_sunburst(size) if variant % 2 == 0 else _dark_glow(size)).convert("RGBA")
    canvas = bg.copy()
    text = (text or "").upper().strip()[:40]
    vertical = h > w
    # title (shrink to fit width)
    fs = int((112 if not vertical else 120) * u)
    while fs > 40:
        f = dfont("title", fs, language)
        if ImageDraw.Draw(canvas).textlength(text, font=f) <= w * 0.9:
            break
        fs -= 6
    y_text = int(h * (0.02 if not vertical else 0.05))
    bottom = _outlined_text(canvas, text, dfont("title", fs, language), w // 2, y_text, sw=max(6, int(10 * u)))
    comparison = bool(good_label and bad_label)
    name = art.find_icon(icon or "bulb")
    isz = int(min(w * (0.50 if not vertical else 0.80), (h - bottom) * (0.80 if not vertical else 0.45)))
    tile, _ = art.render_shape(art.icon_shape(name), isz, stroke_px=max(6, isz / 40), seed=3)
    if comparison:  # healthy colour on the left half, grey and cracked on the right half
        grey = ImageOps.grayscale(tile.convert("RGB")).convert("RGBA")
        grey.putalpha(tile.getchannel("A"))
        grey = ImageEnhance.Brightness(grey).enhance(0.8)
        half = tile.copy()
        half.paste(grey.crop((isz // 2, 0, isz, isz)), (isz // 2, 0))
        d = ImageDraw.Draw(half)
        crack = [(isz * .56, isz * .12), (isz * .66, isz * .32), (isz * .56, isz * .52), (isz * .68, isz * .72),
                 (isz * .62, isz * .9)]
        d.line(crack, fill=(20, 20, 24, 255), width=max(4, isz // 60), joint="curve")
        d.line([(isz // 2, isz * .06), (isz // 2, isz * .94)], fill=(255, 255, 255, 120), width=2)
        tile = half
    tile = _glow(tile, (255, 255, 255), int(18 * u))
    ix = (w - tile.width) // 2
    iy = bottom + int(((h - bottom) * (0.78 if not vertical else 0.55) - tile.height) / 2)
    canvas.alpha_composite(tile, (ix, max(bottom, iy)))
    for sx, sy in ((ix - 20 * u, iy + 30 * u), (ix + 40 * u, iy - 10 * u), (ix - 40 * u, iy + tile.height * .5)):
        ImageDraw.Draw(canvas).regular_polygon((sx, sy, 12 * u), 4, rotation=45, fill=(255, 236, 120))
    # labels
    pf = dfont("title", int(52 * u), language)
    py = min(h - int(110 * u), max(bottom, iy) + tile.height - int(20 * u))
    if comparison:
        g, b = _pill_badge(good_label.upper(), pf, (40, 168, 90)), _pill_badge(bad_label.upper(), pf, (216, 44, 40))
        gap = int(30 * u)
        canvas.alpha_composite(g, (w // 2 - gap // 2 - g.width, py))
        canvas.alpha_composite(b, (w // 2 + gap // 2, py))
    elif bad_label or good_label:
        p = _pill_badge((bad_label or good_label).upper(), pf, (216, 44, 40) if bad_label else (40, 168, 90))
        canvas.alpha_composite(p, ((w - p.width) // 2, py))
    # characters at the bottom corners
    csz = int(min(w * (0.34 if not vertical else 0.5), h * (0.62 if not vertical else 0.32)))
    chars = [("happy", (60, 200, 110), 0), ("tired", (235, 70, 60), 1)] if comparison else [("shocked", (235, 70, 60), 1)]
    for expr, glow, side in chars:
        spr, _ = art.render_shape(art.character_shape(expr), csz, stroke_px=max(4, csz / 70), seed=side)
        spr = _glow(spr, glow, int(16 * u))
        x = int(-csz * 0.06) if side == 0 else int(w - csz * 0.94)
        canvas.alpha_composite(spr, (x, h - spr.height + int(csz * 0.02)))
        if expr == "tired":
            zf = dfont("title", int(58 * u), "en")
            for k, zz in enumerate("zZZ"):
                zx, zy = x + int(csz * (0.1 + 0.13 * k)), h - csz - int(20 * u) - int(k * 36 * u)
                ImageDraw.Draw(canvas).text((zx, zy), zz, font=zf, fill=(120, 190, 255), stroke_width=max(3, int(5 * u)),
                                            stroke_fill=(25, 40, 80))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
    return out
