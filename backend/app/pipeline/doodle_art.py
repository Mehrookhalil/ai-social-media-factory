"""Art for the whiteboard "doodle" explainer style: a hand-drawn icon library, simple cartoon
characters and the pencil-holding hand. Everything is vector data drawn with Pillow, so it is free,
offline and original.

Icons come from Tabler Icons (MIT, https://tabler.io/icons), pre-converted to polylines by
scripts/build_doodle_icons.py. Shapes use a 0..240 grid.
"""
from __future__ import annotations

import gzip
import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ASSETS = Path(__file__).resolve().parents[1] / "assets"
GRID = 240

INK = (38, 38, 44)
PASTELS = {
    "pink": (242, 167, 195), "yellow": (247, 211, 107), "blue": (156, 201, 238), "green": (168, 217, 154),
    "orange": (245, 176, 122), "purple": (201, 179, 230), "red": (242, 139, 130), "grey": (196, 196, 200),
    "brown": (205, 160, 120), "skin": (247, 214, 186), "teal": (140, 214, 205),
}
CYCLE = ["pink", "yellow", "blue", "green", "orange", "purple", "red", "teal"]

# Words an LLM is likely to use -> Tabler icon names.
SYNONYMS = {
    "sleep": "zzz", "sleeping": "bed", "night": "moon", "nighttime": "moon", "day": "sun", "morning": "sun",
    "money": "cash", "dollar": "currency-dollar", "dollars": "currency-dollar", "savings": "pig-money",
    "saving": "pig-money", "bank": "building-bank", "stock": "chart-line", "stocks": "chart-line",
    "market": "chart-candle", "invest": "chart-arrows-vertical", "investing": "chart-arrows-vertical",
    "investment": "chart-arrows-vertical", "growth": "trending-up", "loss": "trending-down", "debt": "credit-card",
    "inflation": "trending-up", "budget": "calculator", "tax": "receipt-tax", "taxes": "receipt-tax",
    "salary": "wallet", "income": "wallet", "crypto": "currency-bitcoin", "bitcoin": "currency-bitcoin",
    "gold": "coin", "house": "home", "rent": "home", "mortgage": "home-dollar", "insurance": "shield-check",
    "food": "tools-kitchen-2", "junk": "burger", "fastfood": "burger", "snack": "cookie", "donut": "cookie",
    "sugar": "candy", "sweets": "candy", "fruit": "apple", "vegetables": "salad", "vegetable": "salad",
    "water": "droplet", "drink": "glass-full", "alcohol": "glass-cocktail", "coffee": "coffee", "caffeine": "coffee",
    "tea": "cup", "doctor": "stethoscope", "medicine": "pill", "medication": "pills", "vaccine": "vaccine",
    "insulin": "vaccine", "injection": "vaccine", "hospital": "building-hospital", "blood": "droplet",
    "pressure": "gauge", "heartrate": "heartbeat", "pulse": "heartbeat", "cardio": "heartbeat",
    "exercise": "run", "workout": "barbell", "gym": "barbell", "walking": "walk", "walk": "walk", "running": "run",
    "weight": "scale", "fat": "scale", "obesity": "scale", "stress": "mood-nervous", "anxiety": "mood-nervous",
    "angry": "mood-angry", "anger": "mood-angry", "happy": "mood-happy", "sad": "mood-sad", "mood": "mood-smile",
    "depression": "mood-sad", "tired": "mood-sad", "memory": "brain", "mind": "brain", "focus": "focus-2",
    "thinking": "bulb", "idea": "bulb", "tip": "bulb", "learn": "school", "study": "book", "immune": "shield",
    "immunity": "shield", "defence": "shield", "defense": "shield", "germ": "virus", "germs": "virus",
    "bacteria": "virus", "infection": "virus", "cold": "virus", "flu": "virus", "time": "clock", "hours": "clock",
    "hour": "clock", "alarm": "alarm", "wake": "alarm", "screen": "device-mobile", "phone": "device-mobile",
    "screens": "device-mobile", "computer": "device-laptop", "temperature": "temperature", "cool": "temperature",
    "driving": "steering-wheel", "drive": "steering-wheel", "danger": "alert-triangle", "warning": "alert-triangle",
    "risk": "alert-triangle", "hunger": "tools-kitchen-2", "hungry": "tools-kitchen-2", "hormone": "flask",
    "hormones": "flask", "science": "flask", "study-results": "report-analytics", "research": "microscope",
    "gut": "bowl", "stomach": "bowl", "skin": "hand-stop", "hair": "comb", "eyes": "eye", "vision": "eye",
    "lungs": "lungs", "breathing": "lungs", "smoking": "smoking", "bones": "bone", "muscle": "barbell",
    "energy": "bolt", "battery": "battery-2", "calendar": "calendar", "week": "calendar", "plan": "checklist",
    "list": "list-check", "goal": "target-arrow", "target": "target-arrow", "success": "trophy", "win": "trophy",
    "question": "help-circle", "secret": "lock", "security": "lock", "people": "users", "person": "user",
    "family": "users", "kids": "baby-carriage", "love": "heart", "relationship": "hearts", "work": "briefcase",
    "job": "briefcase", "business": "briefcase", "shopping": "shopping-cart", "car": "car", "travel": "plane",
    "world": "world", "earth": "world", "news": "news", "fire": "flame", "inflammation": "flame", "key": "key",
    "lock": "lock", "fix": "tool", "repair": "tool", "check": "circle-check", "yes": "circle-check",
    "no": "circle-x", "stop": "hand-stop", "nap": "zzz", "rest": "bed", "dream": "cloud", "music": "music",
    "light": "bulb", "dark": "moon", "growth-chart": "chart-bar", "chart": "chart-bar", "graph": "chart-line",
}
SKIP_CATEGORIES = {"Brand", "Letters", "Numbers"}


@dataclass
class Shape:
    """Strokes are drawn in order (draw-on animation); fills are painted underneath once drawn."""
    strokes: list[list[tuple[float, float]]]
    fills: list[tuple[list[tuple[float, float]], tuple[int, int, int]]] = field(default_factory=list)
    stroke_scale: float = 1.0
    silhouette: tuple[int, int, int] | None = None  # fill the inside of the drawn outline with this colour

    def length(self) -> float:
        return sum(_poly_len(p) for p in self.strokes)


def _poly_len(p) -> float:
    return sum(math.dist(p[i], p[i + 1]) for i in range(len(p) - 1))


@lru_cache(maxsize=1)
def library() -> dict[str, dict]:
    with gzip.open(ASSETS / "icons" / "doodle_icons.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)["icons"]


def _slug(q: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (q or "").lower()).strip("-")


@lru_cache(maxsize=2048)
def find_icon(query: str, strict: bool = False) -> str:
    """Best Tabler icon name for a word or phrase (never fails: falls back to a light bulb).
    strict: only exact names and known synonyms (no fuzzy prefix/tag matches)."""
    lib = library()
    raw = (query or "").strip().lower()
    if raw.startswith("character"):
        expr = re.split(r"[:\-\s]+", raw, maxsplit=1)
        return f"character:{expr[1]}" if len(expr) > 1 and expr[1] else "character:neutral"
    q = _slug(query)
    if not q:
        return "bulb"
    usable = lambda n: n in lib and lib[n].get("c") not in SKIP_CATEGORIES and not n.startswith("brand-")  # noqa
    if usable(q):
        return q
    if q in SYNONYMS and usable(SYNONYMS[q]):
        return SYNONYMS[q]
    words = [w for w in q.split("-") if len(w) > 1]
    for w in words:  # whole words first
        if usable(w):
            return w
        if w in SYNONYMS and usable(SYNONYMS[w]):
            return SYNONYMS[w]
        if w.endswith("s") and usable(w[:-1]):
            return w[:-1]
    if strict:
        return "bulb"
    for w in words:  # prefix match on names, then tags
        cands = sorted((n for n in lib if n.startswith(w + "-") and usable(n)), key=len)
        if cands:
            return cands[0]
    for w in words:
        cands = sorted((n for n in lib if usable(n) and w in lib[n].get("k", "").split()), key=len)
        if cands:
            return cands[0]
    return "bulb"


def default_color(name: str, index: int = 0) -> str:
    n = name.lower()
    table = [("brain", "pink"), ("heart", "red"), ("moon", "yellow"), ("sun", "yellow"), ("zzz", "blue"),
             ("virus", "green"), ("shield", "blue"), ("cash", "green"), ("coin", "yellow"), ("dollar", "green"),
             ("pig", "pink"), ("chart", "blue"), ("trending-up", "green"), ("trending-down", "red"),
             ("flame", "orange"), ("droplet", "blue"), ("apple", "red"), ("salad", "green"), ("coffee", "brown"),
             ("pizza", "orange"), ("burger", "orange"), ("cookie", "brown"), ("candy", "pink"), ("pill", "orange"),
             ("alert", "yellow"), ("bulb", "yellow"), ("clock", "yellow"), ("alarm", "orange"), ("lungs", "pink"),
             ("bone", "grey"), ("mood", "yellow"), ("bed", "blue"), ("trophy", "yellow"), ("temperature", "blue"),
             ("bolt", "yellow"), ("home", "orange"), ("car", "red"), ("lock", "yellow"), ("key", "yellow")]
    for key, col in table:
        if key in n:
            return col
    return CYCLE[index % len(CYCLE)]


def _decode(flat: list[int]) -> list[tuple[float, float]]:
    return [(flat[i], flat[i + 1]) for i in range(0, len(flat) - 1, 2)]


def _closed(p) -> bool:
    return len(p) > 3 and math.dist(p[0], p[-1]) < 6


def icon_shape(name: str, color: str | None = None, index: int = 0) -> Shape:
    if name.startswith("character"):
        expr = name.split(":", 1)[1] if ":" in name else "neutral"
        return character_shape(expr)
    entry = library().get(name) or library()["bulb"]
    rgb = PASTELS.get(color or "", None) or PASTELS[default_color(name, index)]
    strokes = [_decode(f) for f in entry["s"]]
    return Shape(strokes=strokes, fills=[], silhouette=rgb)


# ------------------------------------------------------------------------------ characters
def _ellipse(cx, cy, rx, ry, a0=0.0, a1=360.0, n=48, squash_chin=0.0):
    pts = []
    for k in range(n + 1):
        a = math.radians(a0 + (a1 - a0) * k / n)
        x, y = math.cos(a), math.sin(a)
        if squash_chin and y > 0:
            x *= 1 - squash_chin * y
        pts.append((cx + rx * x, cy + ry * y))
    return pts


def character_shape(expression: str = "neutral", shirt: str = "#4A6FA5") -> Shape:
    """A simple, original cartoon person (head and shoulders). Expressions: neutral, happy, shocked,
    tired, sad, angry, thinking."""
    e = expression if expression in {"neutral", "happy", "shocked", "tired", "sad", "angry", "thinking"} else "neutral"
    head = _ellipse(120, 104, 58, 70, squash_chin=0.22)
    hair = [(62, 96), (64, 62), (80, 40), (98, 30), (102, 44), (116, 26), (124, 42), (140, 28), (146, 44),
            (166, 40), (178, 64), (178, 96)]
    hair_fill = hair + list(reversed(_ellipse(120, 104, 58, 70, 180, 360, 24)))
    ear_l = _ellipse(60, 112, 9, 15, 90, 270, 12)
    ear_r = _ellipse(180, 112, 9, 15, -90, 90, 12)
    shoulders = [(8, 240), (16, 214), (40, 198), (90, 188), (96, 170)]
    shoulders_r = [(144, 170), (150, 188), (200, 198), (224, 214), (232, 240)]
    shirt_fill = [(8, 240), (16, 214), (40, 198), (90, 188), (120, 196), (150, 188), (200, 198), (224, 214), (232, 240)]
    strokes = [head, hair, ear_l, ear_r, shoulders, shoulders_r]
    eyes: list = []
    if e == "happy":
        eyes = [_ellipse(98, 104, 9, 7, 200, 340, 10), _ellipse(142, 104, 9, 7, 200, 340, 10)]
        mouth = [_ellipse(120, 132, 22, 16, 10, 170, 18)]
    elif e == "shocked":
        eyes = [_ellipse(98, 102, 8, 9, n=16), _ellipse(142, 102, 8, 9, n=16)]
        eyes += [[(86, 84), (108, 80)], [(132, 80), (154, 84)]]
        mouth = [_ellipse(120, 144, 10, 14, n=18)]
    elif e == "tired":
        eyes = [[(88, 104), (108, 104)], [(132, 104), (152, 104)],
                _ellipse(98, 108, 10, 5, 20, 160, 8), _ellipse(142, 108, 10, 5, 20, 160, 8)]
        mouth = [[(108, 146), (114, 142), (120, 146), (126, 142), (132, 146)]]
    elif e == "sad":
        eyes = [_ellipse(98, 104, 4, 4, n=10), _ellipse(142, 104, 4, 4, n=10), [(86, 90), (106, 84)],
                [(134, 84), (154, 90)]]
        mouth = [_ellipse(120, 152, 18, 10, 200, 340, 14)]
    elif e == "angry":
        eyes = [_ellipse(98, 106, 4, 4, n=10), _ellipse(142, 106, 4, 4, n=10), [(86, 88), (108, 96)],
                [(132, 96), (154, 88)]]
        mouth = [[(106, 146), (134, 146)]]
    elif e == "thinking":
        eyes = [_ellipse(100, 100, 4, 4, n=10), _ellipse(144, 100, 4, 4, n=10), [(88, 86), (108, 84)]]
        mouth = [[(108, 144), (130, 140)]]
    else:
        eyes = [_ellipse(98, 104, 4, 4, n=10), _ellipse(142, 104, 4, 4, n=10)]
        mouth = [_ellipse(120, 134, 14, 8, 20, 160, 12)]
    nose = [[(120, 108), (114, 126), (122, 126)]]
    strokes += eyes + nose + mouth
    fills = [(shirt_fill, _rgb(shirt)), (head, PASTELS["skin"]), (hair_fill, (52, 44, 40)),
             (ear_l, PASTELS["skin"]), (ear_r, PASTELS["skin"])]
    if e in ("happy", "shocked"):
        fills += [(_ellipse(82, 124, 10, 6), (240, 170, 160)), (_ellipse(158, 124, 10, 6), (240, 170, 160))]
    if e == "tired":
        fills += [(_ellipse(98, 112, 12, 6), (186, 160, 200)), (_ellipse(142, 112, 12, 6), (186, 160, 200))]
    return Shape(strokes=strokes, fills=fills, stroke_scale=0.8)


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


# ------------------------------------------------------------------------------ rendering
def _wobble(p: list[tuple[float, float]], seed: int, amp: float) -> list[tuple[float, float]]:
    if amp <= 0:
        return p
    out = []
    for i, (x, y) in enumerate(p):
        out.append((x + amp * math.sin(i * 0.9 + seed * 1.7), y + amp * math.cos(i * 0.7 + seed * 2.3)))
    return out


def _partial(strokes, frac: float):
    """Strokes truncated to `frac` of total length; also returns the pen tip."""
    total = sum(_poly_len(p) for p in strokes) or 1.0
    budget = total * max(0.0, min(1.0, frac))
    out, tip = [], None
    for p in strokes:
        if budget <= 0:
            break
        seg_out = [p[0]]
        for i in range(len(p) - 1):
            d = math.dist(p[i], p[i + 1])
            if d <= budget:
                seg_out.append(p[i + 1])
                budget -= d
            else:
                r = budget / d if d else 0
                seg_out.append((p[i][0] + (p[i + 1][0] - p[i][0]) * r, p[i][1] + (p[i + 1][1] - p[i][1]) * r))
                budget = 0
                break
        out.append(seg_out)
        tip = seg_out[-1]
    return out, tip


def render_shape(shape: Shape, size: int, draw_frac: float = 1.0, fill_alpha: float = 1.0, seed: int = 0,
                 stroke_px: float | None = None, ink=INK, supersample: int = 2,
                 draw_strokes: bool = True) -> tuple[Image.Image, tuple | None]:
    """Render a shape into a size x size RGBA tile. Returns (tile, pen tip in tile pixels or None)."""
    ss = supersample
    S = size * ss
    k = S / GRID
    sw = max(2, int(round((stroke_px or max(3.0, size / 70)) * ss * shape.stroke_scale)))
    pad = sw
    scale = (S - 2 * pad) / S

    def tx(p):
        return [(pad + x * k * scale, pad + y * k * scale) for x, y in p]

    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    if fill_alpha > 0 and shape.fills:
        for poly, rgb in shape.fills:
            if len(poly) < 3:
                continue
            m = Image.new("L", (S, S), 0)
            ImageDraw.Draw(m).polygon(tx(poly), fill=255)
            layer = Image.new("RGBA", (S, S), (*rgb, 0))
            layer.putalpha(m.point(lambda v: int(v * fill_alpha)))
            img = Image.alpha_composite(img, layer)
    strokes = [tx(_wobble(p, seed + i, 1.1)) for i, p in enumerate(shape.strokes)]
    if fill_alpha > 0 and shape.silhouette:
        m = silhouette_mask(strokes, (S, S), sw)
        layer = Image.new("RGBA", (S, S), (*shape.silhouette, 0))
        layer.putalpha(m.point(lambda v: int(v * fill_alpha)))
        img = Image.alpha_composite(img, layer)
    part, tip = _partial(strokes, draw_frac) if draw_strokes else ([], None)
    d = ImageDraw.Draw(img)
    r = sw / 2
    for p in part:
        if len(p) >= 2:
            d.line(p, fill=(*ink, 255), width=sw, joint="curve")
            for x, y in (p[0], p[-1]):
                d.ellipse((x - r, y - r, x + r, y + r), fill=(*ink, 255))
    if ss != 1:
        img = img.resize((size, size), Image.LANCZOS)
    if tip is not None:
        tip = (tip[0] / ss, tip[1] / ss)
    return img, (tip if draw_frac < 1.0 else None)


def silhouette_mask(strokes, size, sw: int) -> Image.Image:
    """Area enclosed by the strokes: draw them thick (closing small gaps), flood the outside, invert,
    then shrink back so the colour sits inside the ink line."""
    W, H = size
    grow = sw * 3
    m = Image.new("L", (W + 2, H + 2), 0)
    d = ImageDraw.Draw(m)
    for p in strokes:
        if len(p) >= 2:
            d.line([(x + 1, y + 1) for x, y in p], fill=255, width=grow, joint="curve")
    ImageDraw.floodfill(m, (0, 0), 128)
    inside = m.point(lambda v: 0 if v == 128 else 255)
    # morphological opening via blur + threshold (fast): drop thin lines, keep enclosed areas
    r = grow / 2
    inside = inside.filter(ImageFilter.BoxBlur(r)).point(lambda v: 255 if v > 250 else 0)
    inside = inside.filter(ImageFilter.BoxBlur(max(1.0, r - sw / 2))).point(lambda v: 255 if v > 4 else 0)
    return inside.crop((1, 1, W + 1, H + 1))


def fill_xor_mask(polys, size) -> Image.Image:
    """Even-odd fill of several polygons (keeps holes open)."""
    m = Image.new("1", size, 0)
    for poly in polys:
        layer = Image.new("1", size, 0)
        ImageDraw.Draw(layer).polygon(poly, fill=1)
        m = ImageChops.logical_xor(m, layer)
    return m.convert("L")


@lru_cache(maxsize=4)
def pencil_hand(scale: float = 1.0) -> tuple[Image.Image, tuple[int, int]]:
    """An original cartoon hand holding a pencil. Returns (RGBA sprite, pencil-tip offset)."""
    ss = 2 * scale
    W, H = int(200 * ss), int(400 * ss)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    S = lambda *v: tuple(int(x * ss) for x in v)  # noqa: E731
    ink = (*INK, 255)
    lw = max(2, int(3 * ss))
    skin = (247, 214, 186, 255)
    d.polygon([S(100, 392), S(86, 352), S(114, 352)], fill=(240, 214, 170, 255), outline=ink)       # wood tip
    d.polygon([S(100, 392), S(95, 378), S(105, 378)], fill=(60, 60, 66, 255))                       # lead
    d.rectangle(S(86, 200, 114, 352), fill=(247, 190, 50, 255), outline=ink, width=lw)              # pencil body
    d.line([S(100, 200), S(100, 352)], fill=(222, 158, 30, 255), width=lw)
    d.rectangle(S(36, 0, 164, 120), fill=(70, 110, 180, 255), outline=ink, width=lw)                # sleeve
    d.rounded_rectangle(S(46, 110, 154, 250), radius=int(40 * ss), fill=skin, outline=ink, width=lw)  # fist
    for k in range(3):                                                                              # fingers
        cy = 196 + k * 22
        d.ellipse(S(50, cy - 12, 82, cy + 12), fill=skin, outline=ink, width=lw)
    theta = -32.0
    rot = img.rotate(theta, resample=Image.BICUBIC, expand=True)
    a = math.radians(theta)
    cx, cy = W / 2, H / 2
    x, y = 100 * ss - cx, 392 * ss - cy
    tx = rot.width / 2 + x * math.cos(a) + y * math.sin(a)
    ty = rot.height / 2 - x * math.sin(a) + y * math.cos(a)
    shadow = Image.new("RGBA", rot.size, (0, 0, 0, 0))
    shadow.putalpha(rot.getchannel("A").point(lambda v: v // 5))
    shadow = shadow.filter(ImageFilter.GaussianBlur(8 * ss))
    out = Image.new("RGBA", rot.size, (0, 0, 0, 0))
    out.alpha_composite(shadow, (int(10 * ss), int(10 * ss)))
    out.alpha_composite(rot)
    out = out.resize((out.width // 2, out.height // 2), Image.LANCZOS)
    return out, (int(tx / 2), int(ty / 2))
