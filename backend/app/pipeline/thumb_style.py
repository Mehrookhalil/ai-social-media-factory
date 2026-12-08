"""The current Bodyscribe thumbnail looks (youtube.com/@Bodyscribe), drawn locally with Pillow.

"sunburst": yellow-orange sunburst rays, a big bold-outlined cartoon person on the left (sweat drop,
            tired eye bags, open mouth), the topic drawing as a white-bordered sticker beside the head,
            chunky tilted lettering on the right (first words white, key words red, both with a dark 3D
            edge) and a dark teaser pill with yellow script.
"compare":  "YOUR BRAIN ON..." look: dark green-to-red split background, the drawing in the middle half
            in colour and half grey and cracked, a happy person (green glow) and a tired person (red
            glow) in the bottom corners, and green / red label pills.

Everything is original artwork in the same spirit as the channel, not copied images.
"""
from __future__ import annotations

import math
import random
import re

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

INK = (26, 22, 24)
SKIN = (246, 211, 184)
SKIN_SHADE = (232, 186, 160)
HAIR = (43, 34, 32)
SHIRT = (63, 109, 176)
WHITE = (255, 255, 255)
RED = (222, 62, 58)
RED_EDGE = (120, 24, 28)
PILL = (34, 36, 44)
PILL_TEXT = (247, 202, 74)
SWEAT = (110, 180, 240)
GREEN_PILL = (42, 160, 84)
RED_PILL = (214, 48, 44)


# ------------------------------------------------------------------------------ backgrounds
def sunburst(size: tuple[int, int], center: tuple[float, float], seed: int = 0, rays: int = 22) -> Image.Image:
    """Yellow (top-left) to orange (bottom-right) with alternating lighter rays and a glow at the centre."""
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = center
    ang = np.arctan2(yy - cy, xx - cx) + (seed % 7) * 0.05
    ray = (np.sin(ang * rays / 2) > 0).astype(np.float32)
    t = np.clip((xx / w) * 0.65 + (yy / h) * 0.35, 0, 1)[..., None]
    yellow, orange = np.array([250, 205, 72], np.float32), np.array([240, 128, 34], np.float32)
    base = yellow * (1 - t) + orange * t
    light = np.minimum(base + np.array([14, 16, 26], np.float32), 255)
    img = base * (1 - ray[..., None]) + light * ray[..., None]
    d = np.sqrt(((xx - cx) / w) ** 2 + ((yy - cy) / h) ** 2)[..., None]
    glow = np.clip(1 - d / 0.45, 0, 1) ** 2
    img = img * (1 - glow * 0.35) + np.array([255, 240, 190], np.float32) * glow * 0.35
    vig = np.clip(d - 0.55, 0, 1) * 60
    img = np.clip(img - vig, 0, 255).astype(np.uint8)
    return Image.fromarray(img, "RGB").convert("RGBA")


def split_dark(size: tuple[int, int]) -> Image.Image:
    """Dark green on the left fading through near-black to dark red on the right."""
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t = (xx / w)[..., None]
    green, mid, red = (np.array(c, np.float32) for c in ((28, 92, 58), (30, 28, 32), (118, 30, 34)))
    img = np.where(t < 0.5, green * (1 - t * 2) + mid * (t * 2), mid * (2 - t * 2) + red * (t * 2 - 1))
    d = np.sqrt(((xx - w / 2) / w) ** 2 + ((yy - h * 0.45) / h) ** 2)[..., None]
    img = img * (1 - np.clip(d - 0.35, 0, 1) * 0.8) + np.clip(0.25 - d, 0, 1)[..., :1] * 40
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB").convert("RGBA")


# ------------------------------------------------------------------------------ the person
def _egg(cx, cy, rx, ry, n=90, jaw=0.2):
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        s = math.sin(t)
        k = 1 - jaw * max(0.0, s) ** 2
        pts.append((cx + rx * math.cos(t) * k, cy + ry * s))
    return pts


def person(expression: str = "shocked", size: int = 600, sweat: bool = True, shirt=SHIRT) -> Image.Image:
    """Bold-outlined cartoon person (head and shoulders), drawn on a 1000x1100 grid then scaled.
    Expressions: shocked, tired, yawn, happy, sad, thinking, neutral, angry."""
    e = expression
    S = 2  # supersample
    W, H = 1000 * S, 1100 * S
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    lw = 13 * S
    P = lambda pts: [(x * S, y * S) for x, y in pts]  # noqa: E731

    def poly(pts, fill, outline=True):
        d.polygon(P(pts), fill=(*fill, 255))
        if outline:
            d.line(P(pts + pts[:1]), fill=(*INK, 255), width=lw, joint="curve")

    def ell(cx, cy, rx, ry, fill=None, width=lw, outline=INK):
        box = [(cx - rx) * S, (cy - ry) * S, (cx + rx) * S, (cy + ry) * S]
        d.ellipse(box, fill=(*fill, 255) if fill else None, outline=(*outline, 255) if outline else None,
                  width=width if outline else 0)

    # shirt and neck
    poly([(40, 1100), (70, 960), (160, 905), (330, 860), (410, 845), (590, 845), (670, 860), (840, 905),
          (930, 960), (960, 1100)], shirt)
    poly([(405, 690), (595, 690), (600, 860), (500, 905), (400, 860)], SKIN)
    d.line(P([(400, 860), (500, 930), (600, 860)]), fill=(*INK, 255), width=lw, joint="curve")
    # ears, head
    for cx in (228, 772):
        ell(cx, 505, 46, 72, SKIN)
    head = _egg(500, 470, 272, 335, jaw=0.24)
    poly(head, SKIN)
    # hair: spiky top, hairline inside the head
    hair = [(232, 480), (222, 330), (262, 222), (250, 140), (320, 158), (350, 70), (420, 130), (470, 40),
            (530, 118), (600, 52), (628, 140), (712, 110), (720, 190), (782, 230), (770, 360), (775, 480),
            (735, 360), (690, 300), (600, 262), (500, 282), (400, 268), (320, 300), (270, 380)]
    poly(hair, HAIR)
    for x0, y0 in ((470, 175), (530, 160), (590, 170)):  # shine
        d.line(P([(x0, y0 + 45), (x0 + 38, y0)]), fill=(120, 110, 108, 255), width=8 * S)
    # cheeks
    if e in ("shocked", "happy", "yawn"):
        blush = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bd = ImageDraw.Draw(blush)
        for cx in (330, 670):
            bd.ellipse([(cx - 55) * S, 600 * S, (cx + 55) * S, 650 * S], fill=(240, 150, 140, 120))
        img.alpha_composite(blush.filter(ImageFilter.GaussianBlur(12 * S)))
    # eyes
    eyes = (395, 505), (605, 505)
    if e == "happy":
        for cx, cy in eyes:
            d.arc([(cx - 52) * S, (cy - 30) * S, (cx + 52) * S, (cy + 40) * S], 200, 340, fill=(*INK, 255), width=lw)
    else:
        rx, ry = (66, 58) if e in ("shocked",) else (60, 46)
        for cx, cy in eyes:
            if e in ("tired", "yawn", "sad"):  # purple bags
                bag = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                ImageDraw.Draw(bag).ellipse([(cx - 70) * S, (cy + 5) * S, (cx + 70) * S, (cy + 70) * S],
                                            fill=(150, 110, 170, 150))
                img.alpha_composite(bag.filter(ImageFilter.GaussianBlur(9 * S)))
            ell(cx, cy, rx, ry, WHITE)
            ir = 30 if e != "shocked" else 26
            ell(cx, cy + 4, ir, ir, (122, 74, 42), width=4 * S)
            ell(cx, cy + 4, ir * 0.48, ir * 0.48, INK, outline=None)
            ell(cx + 9, cy - 6, 7, 7, WHITE, outline=None)
            if e in ("tired", "yawn"):
                for k in (-1, 1):  # red veins
                    d.line(P([(cx + k * (rx - 6), cy + 4), (cx + k * (rx - 26), cy - 4), (cx + k * (rx - 34), cy + 8)]),
                           fill=(220, 70, 70, 255), width=3 * S)
                # heavy upper lid
                d.chord([(cx - rx) * S, (cy - ry) * S, (cx + rx) * S, (cy + ry) * S], 180, 360, fill=(*SKIN_SHADE, 255))
                d.line(P([(cx - rx, cy), (cx + rx, cy)]), fill=(*INK, 255), width=lw)
    # brows
    brows = {"shocked": ((-1, -12), (1, -12)), "sad": ((1, 14), (-1, 14)), "tired": ((0, 6), (0, 6)),
             "yawn": ((0, -6), (0, -6)), "angry": ((-1, 22), (1, 22))}
    tilt = brows.get(e, ((0, 0), (0, 0)))
    for (cx, cy), (dirn, lift) in zip(eyes, tilt):
        y = cy - 92 - (lift if e != "angry" else -lift)
        side = -1 if cx < 500 else 1
        d.line(P([(cx - 58, y + side * dirn * 10), (cx + 58, y - side * dirn * 10)]), fill=(*HAIR, 255), width=16 * S)
    # nose
    d.line(P([(505, 540), (470, 650), (520, 655)]), fill=(*INK, 255), width=lw, joint="curve")
    # mouth
    if e in ("shocked", "yawn"):
        rx, ry = (52, 64) if e == "shocked" else (66, 84)
        cy = 770 if e == "shocked" else 780
        ell(500, cy, rx, ry, (110, 28, 40))
        d.chord([(500 - rx * 0.7) * S, (cy + ry * 0.15) * S, (500 + rx * 0.7) * S, (cy + ry * 0.95) * S], 0, 180,
                fill=(236, 128, 140, 255))
    elif e == "happy":
        d.chord([430 * S, 700 * S, 570 * S, 820 * S], 0, 180, fill=(110, 28, 40, 255), outline=(*INK, 255), width=lw)
        d.chord([460 * S, 760 * S, 540 * S, 815 * S], 0, 180, fill=(236, 128, 140, 255))
    elif e == "sad":
        d.arc([440 * S, 760 * S, 560 * S, 840 * S], 200, 340, fill=(*INK, 255), width=lw)
    elif e == "angry":
        d.line(P([(445, 780), (555, 780)]), fill=(*INK, 255), width=lw)
    elif e == "thinking":
        d.line(P([(450, 780), (545, 765)]), fill=(*INK, 255), width=lw)
    else:  # neutral, tired
        d.arc([450 * S, 740 * S, 550 * S, 800 * S], 20, 160, fill=(*INK, 255), width=lw)
    # sweat drop
    if sweat and e in ("shocked", "tired", "yawn", "sad", "thinking"):
        drop = [(860, 250)] + [(860 + 42 * math.cos(t), 345 + 42 * math.sin(t)) for t in
                               [math.radians(a) for a in range(-60, 241, 15)]]
        poly(drop, SWEAT)
        d.line(P([(842, 330), (846, 365)]), fill=(*WHITE, 255), width=8 * S)
    out = img.resize((size, int(size * 1.1)), Image.LANCZOS)
    return out


# ------------------------------------------------------------------------------ stickers, glow, text
def sticker(tile: Image.Image, border: int) -> Image.Image:
    """White die-cut border and a soft shadow around an RGBA drawing."""
    pad = border + 12
    t = ImageOps.expand(tile, pad, fill=(0, 0, 0, 0))
    grown = t.getchannel("A").point(lambda v: 255 if v > 40 else 0)
    left = border
    while left > 0:
        step = min(left, 6)
        grown = grown.filter(ImageFilter.MaxFilter(step * 2 + 1))
        left -= step
    white = Image.new("RGBA", t.size, (*WHITE, 0))
    white.putalpha(grown)
    shadow = Image.new("RGBA", t.size, (0, 0, 0, 0))
    shadow.putalpha(grown.point(lambda v: v // 3).filter(ImageFilter.GaussianBlur(6)))
    out = Image.new("RGBA", t.size, (0, 0, 0, 0))
    out.alpha_composite(shadow, (4, 6))
    out.alpha_composite(white)
    out.alpha_composite(t)
    return out


def glow(tile: Image.Image, color, radius: int, strength: float = 1.6) -> Image.Image:
    a = tile.getchannel("A").filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(radius))
    a = a.point(lambda v: min(255, int(v * strength)))
    g = Image.new("RGBA", tile.size, (*color, 0))
    g.putalpha(a)
    out = Image.new("RGBA", tile.size, (0, 0, 0, 0))
    out.alpha_composite(g)
    out.alpha_composite(tile)
    return out


def split_grey(tile: Image.Image, seed: int = 0) -> Image.Image:
    """Left half in colour, right half grey with a zig-zag crack (healthy vs damaged)."""
    w, h = tile.size
    grey = ImageOps.grayscale(tile.convert("RGB")).point(lambda v: int(v * 0.75 + 30)).convert("RGBA")
    grey.putalpha(tile.getchannel("A"))
    out = tile.copy()
    out.paste(grey.crop((w // 2, 0, w, h)), (w // 2, 0))
    d = ImageDraw.Draw(out)
    rnd = random.Random(seed)
    x = w * 0.58
    pts = [(x, h * 0.05)]
    for k in range(1, 7):
        x += rnd.choice((-1, 1)) * w * 0.05
        pts.append((x, h * (0.05 + 0.9 * k / 6)))
    d.line(pts, fill=(*INK, 255), width=max(3, w // 70), joint="curve")
    d.line([(w // 2, h * 0.02), (w // 2, h * 0.98)], fill=(255, 255, 255, 200), width=max(2, w // 200))
    return out


def chunky_lines(text: str, font, max_w: int) -> list[str]:
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    lines: list[str] = []
    for word in text.split():
        if lines and probe.textlength(lines[-1] + " " + word, font=font) <= max_w:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines


def _norm(w: str) -> str:
    return re.sub(r"[^\w]", "", w.lower())


def lettering(text: str, highlight: str, box_w: int, box_h: int, language: str, base: int,
              align: str = "right", max_lines: int = 4, all_white: bool = False) -> Image.Image:
    """Chunky outlined words with a dark 3D edge: white first, highlighted (or last) words red."""
    from .doodle import dfont

    fs = base
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    while True:
        f = dfont("title", fs, language)
        lines = chunky_lines(text, f, box_w)
        asc, desc = f.getmetrics()
        lh = int((asc + desc) * 0.84)
        widest = max(probe.textlength(ln, font=f) + int(fs * 0.25) for ln in lines)
        if (len(lines) <= max_lines and lh * len(lines) <= box_h and widest <= box_w) or fs <= 36:
            break
        fs -= 4
    hl = {_norm(w) for w in (highlight or "").split() if _norm(w)}
    red_from = len(lines) - max(1, len(lines) // 2) if len(lines) > 1 else 99
    sw = max(4, int(fs * 0.085))
    depth = max(3, int(fs * 0.07))
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    img = Image.new("RGBA", (box_w + sw * 4 + depth, lh * len(lines) + sw * 4 + depth), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        words = ln.split()
        widths = [probe.textlength(wd + " ", font=f) for wd in words]
        total = sum(widths) - probe.textlength(" ", font=f)
        x = sw * 2 + (box_w - total if align == "right" else (box_w - total) / 2 if align == "center" else 0)
        y = sw * 2 + i * lh
        for wd, ww in zip(words, widths):
            red = False if all_white else (_norm(wd) in hl) if hl else i >= red_from
            fill, edge = (RED, RED_EDGE) if red else (WHITE, INK)
            for k in range(depth, 0, -1):
                d.text((x + k, y + k), wd, font=f, fill=(*edge, 255), stroke_width=sw, stroke_fill=(*INK, 255))
            d.text((x, y), wd, font=f, fill=(*fill, 255), stroke_width=sw, stroke_fill=(*INK, 255))
            x += ww
    return img


def pill(text: str, height: int, language: str, fill=PILL, color=PILL_TEXT, kind: str = "body") -> Image.Image:
    from .doodle import dfont

    f = dfont(kind, int(height * 0.58), language)
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = int(probe.textlength(text, font=f))
    w = tw + height
    img = Image.new("RGBA", (w + 10, height + 12), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((6, 10, w + 6, height + 10), radius=height // 2, fill=(0, 0, 0, 90))  # shadow
    d.rounded_rectangle((0, 2, w, height + 2), radius=height // 2, fill=(*fill, 255), outline=(*INK, 255),
                        width=max(2, height // 18))
    asc, desc = f.getmetrics()
    d.text((height // 2, 2 + (height - asc - desc) // 2), text, font=f, fill=(*color, 255))
    return img


def sparkles(canvas: Image.Image, pts: list[tuple[int, int]], r: int, color=(250, 220, 110)) -> None:
    d = ImageDraw.Draw(canvas)
    for x, y in pts:
        d.polygon([(x, y - r), (x + r * 0.45, y), (x, y + r), (x - r * 0.45, y)], fill=(*color, 255))


def zzz(canvas: Image.Image, x: int, y: int, u: float) -> None:
    from .doodle import dfont

    d = ImageDraw.Draw(canvas)
    for k, s in enumerate((44, 58, 72)):
        f = dfont("title", int(s * u), "en")
        d.text((x + int(k * 52 * u), y - int(k * 50 * u)), "Z", font=f, fill=(130, 190, 250, 255),
               stroke_width=max(3, int(5 * u)), stroke_fill=(*INK, 255))


def rotate(tile: Image.Image, deg: float) -> Image.Image:
    return tile.rotate(deg, resample=Image.BICUBIC, expand=True)


def paste_center(canvas: Image.Image, tile: Image.Image, cx: float, cy: float) -> None:
    canvas.alpha_composite(tile, (int(cx - tile.width / 2), int(cy - tile.height / 2)))


def clip_paste(canvas: Image.Image, tile: Image.Image, x: int, y: int) -> None:
    """alpha_composite that tolerates tiles hanging off the canvas edge."""
    W, H = canvas.size
    sx, sy = max(0, -x), max(0, -y)
    ex, ey = min(tile.width, W - x), min(tile.height, H - y)
    if ex <= sx or ey <= sy:
        return
    canvas.alpha_composite(tile.crop((sx, sy, ex, ey)), (x + sx, y + sy))


__all__ = ["sunburst", "split_dark", "person", "sticker", "glow", "split_grey", "lettering", "pill", "sparkles",
           "zzz", "rotate", "paste_center", "clip_paste", "ImageChops"]
