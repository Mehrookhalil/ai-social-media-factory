"""Thumbnail / cover generator (Pillow). Templates are deterministic and editable from the UI."""
from __future__ import annotations

import re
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
                                        language, variant=int(c.get("variant", 0)), pill=c.get("pill", ""),
                                        highlight=c.get("highlight", ""), visual=c.get("visual", ""),
                                        expression=c.get("expression", ""))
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


# ------------------------------------------------------------------------------ cartoon (sketch panel style)
# The channel look: a cream paper panel with a hand-drawn sketch on the left, a slanted mustard-yellow panel
# with big hand-lettered words on the right (key words in red), and a small dark "teaser" pill at the bottom.
PAPER = (244, 228, 194)
MUSTARD = (250, 190, 62)
RED = (214, 50, 40)
CREAM = (253, 242, 218)
INK_DARK = (44, 30, 26)
VISUALS = ("person", "object", "crossed", "before_after")
EXPRESSIONS = ("tired", "shocked", "happy", "sad", "thinking", "neutral", "angry")
_PERSON_WORDS = {"person", "man", "woman", "people", "face", "head", "user", "character", "body", "boy", "girl"}


def _textured(size: tuple[int, int], rgb: tuple[int, int, int], seed: int, amount: float = 0.10) -> Image.Image:
    """Flat colour with a soft paper grain."""
    import random

    random.seed(seed)
    base = Image.new("RGB", size, rgb)
    noise = Image.effect_noise(size, 40).filter(ImageFilter.GaussianBlur(0.8))
    tint = Image.merge("RGB", (noise, noise, noise.point(lambda v: int(v * 0.85))))
    return Image.blend(base, tint, amount)


def pick_visual(icon: str, good_label: str, bad_label: str, visual: str = "") -> str:
    if visual in VISUALS:
        return visual
    words = set(re.findall(r"[a-z]+", (icon or "").lower()))
    if words & _PERSON_WORDS:
        return "person"
    if good_label and bad_label:
        return "before_after"
    return "object"


def alternate_visuals(main: str) -> list[str]:
    """Two other illustration ideas for YouTube's Test & Compare, in the same look."""
    order = {"person": ["object", "before_after"], "object": ["person", "crossed"],
             "crossed": ["person", "object"], "before_after": ["object", "person"]}
    return order.get(main, ["person", "object"])


def _wrap(text: str, font, max_w: int, d: ImageDraw.ImageDraw) -> list[list[str]]:
    lines: list[list[str]] = []
    for word in text.split():
        if lines and d.textlength(" ".join(lines[-1] + [word]), font=font) <= max_w:
            lines[-1].append(word)
        else:
            lines.append([word])
    return lines


def _norm(word: str) -> str:
    return re.sub(r"[^\w]", "", word.lower())


def _lettering(canvas: Image.Image, text: str, box: tuple[int, int, int, int], language: str, highlight: str,
               u: float) -> int:
    """Big hand-lettered words, left aligned in box, key words red. Returns the bottom y."""
    from .doodle import dfont

    x0, y0, x1, y1 = box
    d = ImageDraw.Draw(canvas)
    max_w, max_h = x1 - x0, y1 - y0
    fs = int(150 * u)
    while True:
        f = dfont("title", fs, language)
        lines = _wrap(text, f, max_w, d)
        asc, desc = f.getmetrics()
        lh = int((asc + desc) * 0.86)
        widest = max(d.textlength(" ".join(ln), font=f) for ln in lines) if lines else 0
        if (len(lines) <= 4 and lh * len(lines) <= max_h and widest <= max_w) or fs <= 40:
            break
        fs -= 6
    hl = {_norm(w) for w in (highlight or "").split() if _norm(w)}
    red_from = len(lines) - max(1, len(lines) // 2) if len(lines) > 1 else 0
    sw = max(4, int(fs * 0.075))
    y = y0 + max(0, (max_h - lh * len(lines)) // 3)
    for i, ln in enumerate(lines):
        x = x0
        for word in ln:
            red = (_norm(word) in hl) if hl else i >= red_from
            fill = RED if red else CREAM
            # chunky offset shadow, then the outlined letters
            d.text((x + sw // 2 + 2, y + sw // 2 + 3), word, font=f, fill=INK_DARK, stroke_width=sw, stroke_fill=INK_DARK)
            d.text((x, y), word, font=f, fill=fill, stroke_width=sw, stroke_fill=INK_DARK)
            x += int(d.textlength(word + " ", font=f))
        y += lh
    return y


def _pill(canvas: Image.Image, text: str, right: int, bottom: int, language: str, u: float) -> None:
    from .doodle import dfont

    if not text:
        return
    f = dfont("body", int(46 * u), language)
    d = ImageDraw.Draw(canvas)
    tw = int(d.textlength(text, font=f))
    asc, desc = f.getmetrics()
    ph = asc + desc + int(18 * u)
    x0, y0 = right - tw - ph, bottom - ph
    d.rounded_rectangle((x0, y0, right, bottom), radius=ph // 2, fill=(38, 32, 30))
    d.text((x0 + ph // 2, y0 + int(9 * u)), text, font=f, fill=(252, 226, 150))


def _red_x(tile: Image.Image) -> Image.Image:
    t = tile.copy()
    d = ImageDraw.Draw(t)
    s, wdt = t.width, max(8, t.width // 26)
    col = (*RED, 225)
    d.line([(s * .06, s * .08), (s * .94, s * .92)], fill=col, width=wdt)
    d.line([(s * .94, s * .08), (s * .06, s * .92)], fill=col, width=wdt)
    return t


def _bold_colour(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    px = Image.new("RGB", (1, 1), tuple(rgb))
    px = ImageEnhance.Brightness(ImageEnhance.Color(px).enhance(2.2)).enhance(0.9)
    return px.getpixel((0, 0))


def _filled_icon(name: str, size: int, seed: int) -> Image.Image:
    """Icon line art with a bold flat colour inside every closed area (like a marker sketch)."""
    from . import doodle_art as art

    shape = art.icon_shape(name)
    lines, _ = art.render_shape(shape, size, stroke_px=max(6, size / 45), seed=seed, fill_alpha=0)
    ink = lines.getchannel("A").point(lambda v: 255 if v > 90 else 0)
    for closing in (1, 5, 11):  # close tiny gaps in the outline before flood filling the outside
        wall = ink.filter(ImageFilter.MaxFilter(closing)) if closing > 1 else ink.copy()
        probe = wall.copy()
        ImageDraw.floodfill(probe, (0, 0), 128)
        inside = probe.point(lambda v: 255 if v == 0 else 0)
        if closing > 1:
            inside = inside.filter(ImageFilter.MaxFilter(closing))
        if sum(inside.histogram()[255:]) > size * size * 0.04:
            break
    col = _bold_colour(shape.silhouette or (242, 139, 130))
    layer = Image.new("RGBA", lines.size, (*col, 0))
    layer.putalpha(inside)
    layer.alpha_composite(lines)
    return layer


def _person(expr: str, size: int, seed: int) -> Image.Image:
    from . import doodle_art as art

    spr, _ = art.render_shape(art.character_shape(expr), size, stroke_px=max(4, size / 75), seed=seed)
    return spr


def _illustrate(canvas: Image.Image, area: tuple[int, int, int, int], visual: str, icon: str, expression: str,
                language: str, u: float, seed: int) -> None:
    """Draw the sketch into area (x0, y0, x1, y1) of the paper panel."""
    from . import doodle_art as art
    from .doodle import dfont

    x0, y0, x1, y1 = area
    aw, ah = x1 - x0, y1 - y0
    d = ImageDraw.Draw(canvas)
    if visual == "person":
        expr = expression if expression in EXPRESSIONS else "shocked"
        sz = int(min(aw * 1.05, ah * 1.0))
        spr = _person(expr, sz, seed)
        px = x0 + (aw - sz) // 2
        canvas.alpha_composite(spr, (px, y1 - sz + int(sz * 0.02)))
        if expr == "tired":
            zf = dfont("title", int(46 * u), "en")
            d.text((px + int(sz * 0.80), y0 + int(ah * 0.16)), "zzz", font=zf, fill=(120, 110, 100))
        return
    if visual == "before_after":
        small, big = int(min(aw * 0.62, ah * 0.70)), int(min(aw * 0.80, ah * 0.92))
        canvas.alpha_composite(_person("tired", small, seed), (x0 - int(small * 0.08), y1 - small))
        canvas.alpha_composite(_person("happy", big, seed + 1), (x1 - big + int(big * 0.04), y1 - big))
        lf = dfont("title", int(44 * u), language)
        d.text((x0 + int(16 * u), y1 - small - int(50 * u)), "BEFORE", font=lf, fill=(120, 104, 90))
        ax, ay = x1 - big + int(big * 0.30), y1 - big - int(30 * u)
        d.line([(ax - int(80 * u), ay + int(40 * u)), (ax, ay + int(14 * u))], fill=(226, 110, 50), width=max(4, int(6 * u)))
        d.polygon([(ax + int(8 * u), ay + int(10 * u)), (ax - int(14 * u), ay + int(4 * u)), (ax - int(6 * u), ay + int(28 * u))],
                  fill=(226, 110, 50))
        d.text((ax + int(16 * u), ay - int(14 * u)), "AFTER", font=lf, fill=(40, 140, 70))
        return
    name = art.find_icon(icon or "bulb")
    sz = int(min(aw * 0.92, ah * 0.92))
    tile = _filled_icon(name, sz, seed)
    if visual == "crossed":
        tile = _red_x(tile)
    canvas.alpha_composite(tile, (x0 + (aw - sz) // 2, y0 + (ah - sz) // 2))


LAYOUTS = ("sunburst", "compare", "panel")


def pick_layout(good_label: str, bad_label: str, layout: str = "") -> str:
    """The channel's current looks: "compare" for a good-vs-bad topic, otherwise "sunburst".
    "panel" is the earlier cream-paper / mustard-panel look."""
    if layout in LAYOUTS:
        return layout
    return "compare" if (good_label or "").strip() and (bad_label or "").strip() else "sunburst"


def alternate_layouts(main: str) -> list[tuple[str, str]]:
    """(layout, visual) for two extra Test & Compare thumbnails in the channel's other looks."""
    if main == "compare":
        return [("sunburst", "person"), ("panel", "before_after")]
    if main == "panel":
        return [("sunburst", "person"), ("sunburst", "crossed")]
    return [("sunburst", "crossed"), ("panel", "object")]


def render_cartoon_thumbnail(kind: str, text: str, icon: str, good_label: str, bad_label: str, out: Path,
                             language: str = "en", variant: int = 0, pill: str = "", highlight: str = "",
                             visual: str = "", expression: str = "", layout: str = "") -> Path:
    """Bodyscribe thumbnail in one of the channel's looks (see pick_layout)."""
    lay = pick_layout(good_label, bad_label, layout)
    if lay == "sunburst":
        return _render_sunburst(kind, text, icon, out, language, variant, pill, highlight, visual, expression)
    if lay == "compare":
        return _render_compare(kind, text, icon, good_label, bad_label, out, language, variant)
    return _render_panel(kind, text, icon, good_label, bad_label, out, language, variant, pill, highlight, visual,
                         expression)


def _save(canvas: Image.Image, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
    return out


def _expression_for(text: str, expression: str) -> str:
    if expression in ("shocked", "tired", "happy", "sad", "thinking", "neutral", "angry", "yawn"):
        return expression
    t = (text or "").lower()
    if "yawn" in t:
        return "yawn"
    if any(w in t for w in ("tired", "sleep", "exhaust", "fatigue")):
        return "tired"
    return "shocked"


def _render_sunburst(kind, text, icon, out, language, variant, pill_text, highlight, visual, expression) -> Path:
    from . import doodle_art as art
    from . import thumb_style as ts

    w, h = KINDS[kind]
    u = min(w, h) / 720
    vertical = h > w * 1.2
    expr = _expression_for(text, expression)
    text = re.sub(r"\s+", " ", (text or "").upper()).strip()[:48] or "WATCH THIS"
    if vertical:
        canvas = ts.sunburst((w, h), (w * 0.45, h * 0.70), variant)
        psz = int(w * 0.88)
        man = ts.person(expr, psz)
        ts.clip_paste(canvas, man, int(w * 0.02), h - man.height + int(psz * 0.12))
        icon_y = h * 0.52
        icon_x = w * 0.80
        text_box = (int(w * 0.06), int(h * 0.04), int(w * 0.88), int(h * 0.30))
        pill_xy = (w * 0.5, h * 0.37)
    else:
        canvas = ts.sunburst((w, h), (w * 0.24, h * 0.62), variant)
        psz = int(h * 0.70)
        man = ts.person(expr, psz)
        ts.clip_paste(canvas, man, int(w * 0.03), h - man.height + int(psz * 0.04))
        icon_x, icon_y = w * 0.43, h * 0.58
        text_box = (int(w * 0.51), int(h * 0.04), int(w * 0.45), int(h * 0.52))
        pill_xy = (w * 0.75, h * 0.68)
    # the topic drawing as a white sticker next to the head
    name = art.find_icon(icon or "bulb")
    isz = int((w * 0.30 if vertical else h * 0.34))
    tile = _filled_icon(name, isz, variant)
    if visual == "crossed":
        tile = _red_x(tile)
    ts.paste_center(canvas, ts.sticker(tile, max(6, int(10 * u))), icon_x, icon_y)
    # lettering, slightly tilted like hand-made thumbnails
    tx, ty, tw, th = text_box
    lt = ts.lettering(text, (highlight or "").upper(), tw, th, language, int(170 * u),
                      align="center" if vertical else "right")
    lt = ts.rotate(lt, 3 if not vertical else 2)
    lx = (w - lt.width - int(18 * u)) if not vertical else (w - lt.width) // 2
    canvas.alpha_composite(lt, (max(int(w * 0.50) if not vertical else 0, lx), ty))
    teaser = (pill_text or "").strip()[:30]
    if teaser:
        pl = ts.rotate(ts.pill(teaser, int(66 * u), language), 3)
        ts.paste_center(canvas, pl, *pill_xy)
    return _save(canvas, out)


def _render_compare(kind, text, icon, good_label, bad_label, out, language, variant) -> Path:
    from . import doodle_art as art
    from . import thumb_style as ts

    w, h = KINDS[kind]
    u = min(w, h) / 720
    vertical = h > w * 1.2
    canvas = ts.split_dark((w, h))
    text = re.sub(r"\s+", " ", (text or "").upper()).strip()[:40] or "YOUR BODY ON..."
    lt = ts.lettering(text, "", int(w * 0.90), int(h * (0.18 if vertical else 0.24)), language, int(120 * u),
                      align="center", max_lines=2, all_white=True)
    canvas.alpha_composite(lt, ((w - lt.width) // 2, int(h * 0.02)))
    name = art.find_icon(icon or "brain")
    isz = int(w * 0.52) if vertical else int(h * 0.50)
    obj = ts.split_grey(_filled_icon(name, isz, variant), variant)
    obj = ts.glow(obj, (255, 255, 255), max(8, int(16 * u)), 1.3)
    ocy = h * (0.42 if vertical else 0.50)
    ts.paste_center(canvas, obj, w / 2, ocy)
    ts.sparkles(canvas, [(int(w * 0.33), int(h * 0.30)), (int(w * 0.38), int(h * 0.25)), (int(w * 0.32), int(h * 0.55))],
                int(14 * u))
    psz = int(w * 0.46) if vertical else int(h * 0.62)
    happy = ts.glow(ts.person("happy", psz, sweat=False), (60, 220, 110), int(14 * u))
    tired = ts.glow(ts.person("tired", psz, sweat=False), (240, 70, 60), int(14 * u))
    ts.clip_paste(canvas, happy, -int(psz * 0.06), h - happy.height + int(psz * 0.14))
    ts.clip_paste(canvas, tired, w - tired.width + int(psz * 0.06), h - tired.height + int(psz * 0.14))
    ts.zzz(canvas, int(w - psz * 0.75), int(h - psz * 1.05), u)
    ph = int(78 * u)
    g = ts.pill((good_label or "GOOD").upper()[:14], ph, language, fill=GREEN_PILL_RGB, color=(255, 255, 255), kind="title")
    b = ts.pill((bad_label or "BAD").upper()[:14], ph, language, fill=RED_PILL_RGB, color=(255, 255, 255), kind="title")
    py = h * (0.66 if vertical else 0.85)
    ts.paste_center(canvas, g, w * (0.30 if vertical else 0.355), py)
    ts.paste_center(canvas, b, w * (0.70 if vertical else 0.645), py)
    return _save(canvas, out)


GREEN_PILL_RGB = (42, 160, 84)
RED_PILL_RGB = (214, 48, 44)


def _render_panel(kind: str, text: str, icon: str, good_label: str, bad_label: str, out: Path,
                  language: str = "en", variant: int = 0, pill: str = "", highlight: str = "",
                  visual: str = "", expression: str = "") -> Path:
    """Sketch-panel thumbnail: paper sketch on one side, yellow panel with big hand lettering, teaser pill."""
    size = KINDS[kind]
    w, h = size
    u = min(w, h) / 720
    vertical = h > w * 1.2
    canvas = _textured(size, PAPER, variant).convert("RGBA")
    panel = _textured(size, MUSTARD, variant + 7, 0.07).convert("RGBA")
    mask = Image.new("L", size, 0)
    md = ImageDraw.Draw(mask)
    if vertical:  # sketch on top, lettering below
        top_l, top_r = int(h * 0.53), int(h * 0.49)
        md.polygon([(0, top_l), (w, top_r), (w, h), (0, h)], fill=255)
        art_box = (int(w * 0.06), int(h * 0.04), int(w * 0.94), int(h * 0.48))
        text_box = (int(w * 0.07), int(h * 0.55), int(w * 0.93), int(h * 0.88))
        pill_pos = (int(w * 0.93), int(h * 0.95))
    else:
        split = 0.55 if w > h else 0.50
        md.polygon([(int(w * split), 0), (w, 0), (w, h), (int(w * (split - 0.06)), h)], fill=255)
        art_box = (int(w * 0.02), int(h * 0.05), int(w * (split - 0.07)), h)
        text_box = (int(w * (split + 0.005)) + int(10 * u), int(h * 0.05), w - int(28 * u), int(h * 0.80))
        pill_pos = (w - int(70 * u), h - int(30 * u))
    canvas = Image.composite(panel, canvas, mask)
    text = re.sub(r"\s+", " ", (text or "").upper()).strip()[:48] or "WATCH THIS"
    vis = pick_visual(icon, good_label, bad_label, visual)
    _illustrate(canvas, art_box, vis, icon, expression, language, u, seed=variant)
    _lettering(canvas, text, text_box, language, (highlight or "").upper(), u)
    _pill(canvas, (pill or "").strip()[:28], pill_pos[0], pill_pos[1], language, u)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
    return out
