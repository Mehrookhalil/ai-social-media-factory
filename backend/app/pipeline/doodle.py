"""Whiteboard "doodle" explainer videos: cream paper, a pencil hand drawing cartoon icons stroke by
stroke, a handwritten title, bullet points that pop in exactly when the narrator says them, a recap
and a subscribe end card. 100% local (Pillow + FFmpeg), no paid service.

Script scenes for this style (Script.scenes) look like:
    {"layout": "hook|section|recap|cta", "kicker": "THE NIGHT SHIFT", "title": "Your brain's night shift",
     "lines": [{"say": "spoken sentence", "bullet": "short on-screen point"}], "icons": ["brain", "moon"],
     "label": "clean + save", "stat": "", "narration": "all lines joined"}
Older or hand-written scenes with only "narration" still render: lines, title and icons are derived.
"""
from __future__ import annotations

import random
import re
import subprocess
import time
import wave
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..core.config import get_settings
from ..providers.tts.engine import synthesize
from . import doodle_art as art
from .frames import FrameWriter, load_font, wrap_text
from .media import FPS, SIZES, MediaError, ffmpeg, is_rtl
from .subtitles import Cue, scene_cues

FONTS = art.ASSETS / "fonts"
LATIN = {"en", "fr", "es", "de", "it", "pt", "nl", "id", "ms", "tr", "sw", "pl", "ro", "tl", "da", "sv", "no", "fi"}

PAPER = (243, 239, 231)
INK = (34, 34, 40)
ORANGE = (226, 112, 44)
RED = (214, 58, 58)
GREEN = (46, 140, 70)
BLUE = (60, 110, 190)
PURPLE = (150, 70, 150)
YELLOW = (247, 206, 70)
MUTED = (150, 146, 138)
RECAP_COLORS = [PURPLE, ORANGE, RED, BLUE, (30, 130, 130)]

LEAD = 0.45      # paper is blank, title + drawing start before the voice
GAP = 0.22       # breath between lines
TAIL = 0.6       # hold after the last line
FADE = 0.3       # clear the page before the next scene
HAND_EXIT = 0.25


# ------------------------------------------------------------------------------ fonts
@lru_cache(maxsize=64)
def dfont(kind: str, size: int, language: str = "en") -> ImageFont.FreeTypeFont:
    """kind: 'title' (marker handwriting) or 'body' (casual handwriting)."""
    if language in LATIN or not language:
        name = "Kalam-Bold.ttf" if kind == "title" else "PatrickHand-Regular.ttf"
        try:
            return ImageFont.truetype(str(FONTS / name), size)
        except OSError:
            pass
    return load_font(language, size, bold=kind == "title")


def _text_w(d: ImageDraw.ImageDraw, text: str, font, rtl: bool = False) -> int:
    try:
        return int(d.textlength(text, font=font, direction="rtl" if rtl else None))
    except (KeyError, ValueError):
        return int(d.textlength(text, font=font))


def text_tile(text: str, font, color, max_w: int, language: str, line_gap: float = 1.12,
              align: str = "left") -> Image.Image:
    rtl = is_rtl(language)
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    lines = wrap_text(probe, text, font, max_w, language) or [""]
    asc, desc = font.getmetrics()
    lh = int((asc + desc) * line_gap)
    w = max(4, min(max_w, max(_text_w(probe, ln, font, rtl) for ln in lines)) + 8)
    tile = Image.new("RGBA", (w, lh * len(lines) + 6), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    for i, ln in enumerate(lines):
        lw = _text_w(d, ln, font, rtl)
        x = (w - lw) if (rtl or align == "right") else ((w - lw) // 2 if align == "center" else 0)
        kw = {"direction": "rtl"} if rtl else {}
        try:
            d.text((x, i * lh), ln, font=font, fill=(*color, 255), **kw)
        except (KeyError, ValueError):
            d.text((x, i * lh), ln, font=font, fill=(*color, 255))
    return tile


# ------------------------------------------------------------------------------ script -> scenes
@dataclass
class Line:
    say: str
    bullet: str = ""
    start: float = 0.0
    dur: float = 0.0
    wav: Path | None = None


@dataclass
class DScene:
    layout: str
    kicker: str
    title: str
    lines: list[Line]
    icons: list[str]
    colors: list[str | None] = field(default_factory=list)
    label: str = ""
    stat: str = ""
    stat_line: int = 1
    start: float = 0.0
    dur: float = 0.0


_SENT = re.compile(r"(?<=[.!?؟۔])\s+")
_STOP = {"the", "a", "an", "and", "but", "so", "or", "of", "to", "in", "on", "for", "with", "your", "you", "is",
         "are", "it", "this", "that", "be", "can", "will", "just", "also", "when", "what", "how", "why", "at",
         "as", "by", "from", "about", "into", "more", "most", "very", "than", "then", "they", "their", "we",
         "our", "my", "me", "i", "if", "not", "no", "do", "does", "has", "have", "was", "were", "these", "those"}


def _clean(x) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()


def short_point(sentence: str, max_words: int = 5, capital: bool = False) -> str:
    """A short on-screen bullet from a spoken sentence (fallback when the script has no bullets)."""
    words = re.sub(r"[\"“”]", "", sentence).rstrip(".!?").split()
    while words and words[0].lower().strip(",") in {"and", "but", "so", "also", "now", "then", "plus", "first",
                                                    "second", "finally", "next"}:
        words = words[1:]
    words = words[:max_words]
    while len(words) > 2 and words[-1].lower().strip(",") in _STOP:
        words = words[:-1]
    out = " ".join(words).strip(",;:")
    if capital:
        return out[:1].upper() + out[1:]
    return out if out[:2].isupper() else out[:1].lower() + out[1:]


def keyword_icons(text: str, limit: int = 2) -> list[str]:
    words = [w for w in dict.fromkeys(re.findall(r"[A-Za-z]+", text.lower())) if w not in _STOP and len(w) > 2]
    found: list[str] = []
    for strict in (True, False):
        for w in (words if strict else sorted(words, key=len, reverse=True)):
            name = art.find_icon(w, strict=strict)
            if name != "bulb" and name not in found:
                found.append(name)
            if len(found) >= limit:
                return found
        if found:
            return found
    return found or ["bulb"]


def normalize_scenes(scenes: list[dict], handle: str = "") -> list[DScene]:
    out: list[DScene] = []
    n = len(scenes)
    for i, sc in enumerate(scenes):
        narration = _clean(sc.get("narration"))
        lines: list[Line] = []
        raw = sc.get("lines") if isinstance(sc.get("lines"), list) else []
        for ln in raw:
            if isinstance(ln, dict) and _clean(ln.get("say")):
                lines.append(Line(_clean(ln.get("say")), _clean(ln.get("bullet"))[:60]))
        joined = " ".join(ln.say for ln in lines)
        if narration and (not lines or _clean(joined) != narration):
            # Narration was edited (or never split): rebuild lines from it.
            sents = [s.strip() for s in _SENT.split(narration) if s.strip()]
            lines = [Line(s) for s in sents]
        if not lines:
            continue
        layout = sc.get("layout") if sc.get("layout") in ("hook", "section", "recap", "cta") else None
        if layout is None:
            layout = "hook" if i == 0 and n > 2 else "section"
        if layout == "section" and not any(ln.bullet for ln in lines):
            for k, ln in enumerate(lines):
                if k > 0 or len(lines) == 1:
                    ln.bullet = short_point(ln.say)
        title = _clean(sc.get("title") or sc.get("on_screen_text")) or short_point(lines[0].say, 5, capital=True)
        icons = [art.find_icon(_clean(x)) for x in (sc.get("icons") or []) if _clean(x)][:3]
        if not icons and _clean(sc.get("visual_query")):
            icons = [art.find_icon(sc["visual_query"])]
            icons = icons if icons != ["bulb"] else []
        if not icons:
            icons = [] if layout == "cta" else keyword_icons(" ".join(ln.say for ln in lines) + " " + title)
        if layout == "hook" and not any(x.startswith("character") for x in icons):
            icons = ["character:shocked"] + icons[:1]
        if layout == "cta" and not any(x.startswith("character") for x in icons):
            icons = ["character:happy"] + icons[:1]
        colors = [c if c in art.PASTELS else None for c in (sc.get("colors") or [])]
        stat = _clean(sc.get("stat"))[:14]
        stat_line = 1
        if stat:
            for k, ln in enumerate(lines):
                if stat.split()[0].strip("%+x") and stat.split()[0].strip("+") in ln.say:
                    stat_line = k
                    break
        out.append(DScene(layout=layout, kicker=_clean(sc.get("kicker"))[:40].upper(), title=title[:70],
                          lines=lines, icons=icons, colors=colors, label=_clean(sc.get("label"))[:40], stat=stat,
                          stat_line=min(stat_line, len(lines) - 1)))
    return out


# ------------------------------------------------------------------------------ audio
def _load_pcm(path: Path, rate: int = 48000) -> np.ndarray:
    r = subprocess.run([get_settings().ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-i", str(path), "-ac", "1",
                        "-ar", str(rate), "-f", "s16le", "-"], capture_output=True, timeout=300)
    if r.returncode != 0:
        raise MediaError(f"could not read narration audio: {r.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def _write_wav(path: Path, pcm: np.ndarray, rate: int = 48000) -> None:
    data = (np.clip(pcm, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())


# ------------------------------------------------------------------------------ elements
@dataclass
class El:
    start: float
    dur: float
    kind: str                       # wipe | fade | slide | pop | icon | static
    pos: tuple[int, int]
    tile: Image.Image | None = None
    hand: bool = False
    # icon fields
    shape: art.Shape | None = None
    size: int = 0
    seed: int = 0
    fill_dur: float = 0.35
    _final: Image.Image | None = None
    _fill: Image.Image | None = None

    def total(self) -> float:
        return self.dur + (self.fill_dur if self.kind == "icon" else 0)

    def prog(self, t: float) -> float:
        if t <= self.start:
            return 0.0
        tot = self.total()
        return 1.0 if tot <= 0 else min(1.0, (t - self.start) / tot)

    def final_tile(self) -> Image.Image:
        if self._final is None:
            self._final, _ = art.render_shape(self.shape, self.size, 1.0, 1.0, self.seed)
        return self._final

    def fill_tile(self) -> Image.Image:
        if self._fill is None:
            self._fill, _ = art.render_shape(self.shape, self.size, 1.0, 1.0, self.seed, draw_strokes=False)
        return self._fill


def _ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def _back(x: float) -> float:
    x = max(0.0, min(1.0, x))
    c1 = 1.70158
    return 1 + (c1 + 1) * (x - 1) ** 3 + c1 * (x - 1) ** 2


def _with_alpha(tile: Image.Image, a: float) -> Image.Image:
    if a >= 0.999:
        return tile
    t = tile.copy()
    t.putalpha(tile.getchannel("A").point(lambda v: int(v * a)))
    return t


def draw_el(frame: Image.Image, el: El, t: float) -> tuple[float, float] | None:
    """Composite one element at scene time t. Returns the pen tip if the hand should be shown."""
    if t < el.start:
        return None
    x, y = el.pos
    if el.kind == "icon":
        draw_p = min(1.0, (t - el.start) / el.dur) if el.dur > 0 else 1.0
        if draw_p < 1.0:
            tile, tip = art.render_shape(el.shape, el.size, draw_p, 0.0, el.seed)
            frame.alpha_composite(tile, (x, y))
            return (x + tip[0], y + tip[1]) if tip else None
        fp = min(1.0, (t - el.start - el.dur) / el.fill_dur) if el.fill_dur > 0 else 1.0
        if fp >= 1.0:
            frame.alpha_composite(el.final_tile(), (x, y))
        else:
            frame.alpha_composite(_with_alpha(el.fill_tile(), _ease(fp)), (x, y))
            strokes, _ = art.render_shape(el.shape, el.size, 1.0, 0.0, el.seed)
            frame.alpha_composite(strokes, (x, y))
        return None
    p = el.prog(t)
    tile = el.tile
    if el.kind == "static" or p >= 1.0:
        frame.alpha_composite(tile, (x, y))
        return None
    if el.kind == "wipe":
        w = max(1, int(tile.width * _ease(p) if not el.hand else tile.width * p))
        frame.alpha_composite(tile.crop((0, 0, w, tile.height)), (x, y))
        return (x + w, y + tile.height * 0.75) if el.hand else None
    if el.kind == "fade":
        frame.alpha_composite(_with_alpha(tile, _ease(p)), (x, y))
    elif el.kind == "slide":
        dx = int((1 - _ease(p)) * -40)
        frame.alpha_composite(_with_alpha(tile, _ease(p)), (max(0, x + dx), y))
    elif el.kind == "pop":
        s = max(0.05, _back(p))
        tw, th = max(1, int(tile.width * s)), max(1, int(tile.height * s))
        small = tile.resize((tw, th), Image.BILINEAR)
        frame.alpha_composite(_with_alpha(small, min(1.0, p * 3)),
                              (int(x + (tile.width - tw) / 2), int(y + (tile.height - th) / 2)))
    return None


def _highlight(w: int, h: int, color=YELLOW, seed: int = 0) -> Image.Image:
    """A marker-pen swipe to sit behind a word."""
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rnd = random.Random(seed)
    top = [(0, h * 0.30 + rnd.uniform(-3, 3))] + [(w * k / 6, h * 0.25 + rnd.uniform(-4, 4)) for k in range(1, 6)] \
        + [(w, h * 0.32)]
    bot = [(w, h * 0.92)] + [(w * k / 6, h * 0.95 + rnd.uniform(-4, 4)) for k in range(5, 0, -1)] + [(0, h * 0.9)]
    d.polygon(top + bot, fill=(*color, 200))
    return img


def _pill(text: str, font, fill, fg=(255, 255, 255), pad=(44, 14)) -> Image.Image:
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = int(probe.textlength(text, font=font))
    asc, desc = font.getmetrics()
    w, h = tw + pad[0] * 2, asc + desc + pad[1] * 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=(*fill, 255))
    d.text((pad[0], pad[1]), text, font=font, fill=(*fg, 255))
    return img


# ------------------------------------------------------------------------------ layout
@dataclass
class Frame:
    W: int
    H: int
    vertical: bool
    illo: tuple[int, int, int, int]
    text: tuple[int, int, int, int]
    u: float


def frame_geometry(size: tuple[int, int]) -> Frame:
    W, H = size
    u = min(W, H) / 1080
    if W > H:
        return Frame(W, H, False, (int(W * .03), int(H * .12), int(W * .50), int(H * .88)),
                     (int(W * .53), int(H * .16), int(W * .96), int(H * .88)), u)
    if W == H:
        return Frame(W, H, True, (int(W * .08), int(H * .08), int(W * .92), int(H * .46)),
                     (int(W * .08), int(H * .48), int(W * .92), int(H * .90)), u * 0.9)
    return Frame(W, H, True, (int(W * .06), int(H * .09), int(W * .94), int(H * .45)),
                 (int(W * .08), int(H * .47), int(W * .92), int(H * .88)), u * 1.08)


def _icon_boxes(g: Frame, count: int, layout: str) -> list[tuple[int, int, int]]:
    x0, y0, x1, y1 = g.illo
    iw, ih = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    if layout in ("hook", "cta"):
        main = int(min(iw * .78, ih * .92))
        boxes = [(x0 + int(iw * .02), cy - main // 2, main)] if not g.vertical else [(cx - main // 2, cy - main // 2, main)]
        if count > 1:
            s = int(main * .38)
            boxes.append((x1 - s, y0 + int(ih * .02), s))
        return boxes
    main = int(min(iw, ih) * (.72 if count > 1 else .84))
    if count == 1:
        return [(cx - main // 2, cy - main // 2 - int(ih * .04), main)]
    boxes = [(x0 + int(iw * .06), cy - main // 2 - int(ih * .06), main)]
    s2 = int(main * .42)
    boxes.append((x1 - s2 - int(iw * .02), cy + int(ih * .02), s2))
    if count > 2:
        s3 = int(main * .36)
        boxes.append((x1 - s3 - int(iw * .04), y0 + int(ih * .02), s3))
    return boxes


def build_scene(sc: DScene, g: Frame, language: str, seed: int, handle: str) -> list[El]:
    els: list[El] = []
    u = g.u
    tx0, ty0, tx1, ty1 = g.text
    tw = tx1 - tx0
    hand_free = 0.1  # when the hand is next available (one hand draws one thing at a time)

    # icons
    boxes = _icon_boxes(g, len(sc.icons), sc.layout)
    for k, (name, box) in enumerate(zip(sc.icons, boxes)):
        bx, by, bs = box
        shape = art.icon_shape(name, sc.colors[k] if k < len(sc.colors) else None, k + seed)
        if k == 0:
            start, dur = 0.55, max(1.1, min(2.4, shape.length() / 1400))
        else:
            ln_i = min(k, len(sc.lines) - 1)
            start = max(hand_free, sc.lines[ln_i].start - sc.start - 0.1)
            dur = max(0.7, min(1.4, shape.length() / 1800))
        if start + dur > sc.dur - FADE - 0.4:  # scene too short to draw: appear quickly
            start, dur = max(0.2, sc.dur - FADE - 1.2), 0.5
        stroke_px = max(3.0, 5.2 * u * (bs / (420 * u)) ** 0.35)
        el = El(start, dur, "icon", (bx, by), shape=shape, size=bs, seed=seed + k, hand=True)
        el.shape = shape
        art_stroke = stroke_px
        el.shape.stroke_scale = shape.stroke_scale * art_stroke / max(3.0, bs / 70)
        els.append(el)
        hand_free = start + dur + 0.1
        if k == 0 and sc.label:
            lab = text_tile(sc.label, dfont("body", int(46 * u), language), RED if sc.layout != "section" else BLUE,
                            int(bs * 1.2), language, align="center")
            els.append(El(start + dur + 0.2, 0.4, "wipe", (bx + bs // 2 - lab.width // 2, by + bs + int(6 * u)), lab))

    if sc.layout == "hook":
        k_font = dfont("title", int(66 * u), language)
        t_font = dfont("title", int((150 if not g.vertical else 140) * u), language)
        y = ty0 + int((ty1 - ty0) * (.18 if not g.vertical else .12))
        if sc.kicker:
            kt = text_tile(sc.kicker.title() if len(sc.kicker) > 3 else sc.kicker, k_font, INK, tw, language)
            els.append(El(0.15, 0.35, "wipe", (tx0, y), kt))
            y += kt.height + int(6 * u)
        tt = text_tile(sc.title.upper(), t_font, RED, tw, language)
        hl = _highlight(min(tw, tt.width + int(20 * u)), tt.height, seed=seed)
        els.append(El(0.5, 0.45, "wipe", (tx0 - int(10 * u), y + int(4 * u)), hl))
        els.append(El(0.55, 0.6, "wipe", (tx0, y), tt, hand=True))
        y += tt.height + int(30 * u)
        b_font = dfont("body", int(56 * u), language)
        for ln in sc.lines[1:]:
            if ln.bullet and y < ty1 - 60 * u:
                bt = text_tile(ln.bullet, b_font, INK, tw, language)
                els.append(El(ln.start - sc.start, 0.35, "slide", (tx0, y), bt))
                y += bt.height + int(10 * u)
        return els

    if sc.layout == "cta":
        y = ty0 + int((ty1 - ty0) * (.12 if not g.vertical else .02))
        tt = text_tile(sc.title or "Liked it?", dfont("title", int(104 * u), language), INK, tw, language)
        els.append(El(0.2, 0.55, "wipe", (tx0, y), tt, hand=False))
        y += tt.height + int(4 * u)
        sub = sc.lines[0].bullet or "Share it with a friend"
        st = text_tile(sub, dfont("body", int(58 * u), language), INK, tw, language)
        els.append(El(0.6, 0.4, "fade", (tx0, y), st))
        y += st.height + int(28 * u)
        pill = _pill("SUBSCRIBE", dfont("title", int(52 * u), "en"), (214, 40, 40))
        pill_t = (sc.lines[1].start - sc.start) if len(sc.lines) > 1 else 1.2
        els.append(El(pill_t, 0.45, "pop", (tx0, y), pill))
        y += pill.height + int(26 * u)
        if handle:
            ht = text_tile(handle, dfont("title", int(50 * u), "en"), ORANGE, tw, "en")
            els.append(El(pill_t + 0.4, 0.4, "fade", (tx0, y), ht))
        return els

    if sc.layout == "recap":
        y = ty0 + int(10 * u)
        if sc.title:
            tt = text_tile(sc.title, dfont("title", int(84 * u), language), INK, tw, language)
            els.append(El(0.15, 0.5, "wipe", (tx0, y), tt))
            y += tt.height + int(24 * u)
        f = dfont("title", int(64 * u), language)
        items = [ln for ln in sc.lines if ln.bullet]
        for k, ln in enumerate(items):
            last = k == len(items) - 1 and len(items) > 2
            col = GREEN if last else RECAP_COLORS[k % len(RECAP_COLORS)]
            txt = ln.bullet.upper() if last else ln.bullet
            bt = text_tile(txt, f, col, tw, language)
            t0 = ln.start - sc.start
            if last:
                hl = _highlight(min(tw, bt.width + int(16 * u)), bt.height, seed=seed + 7)
                els.append(El(t0, 0.4, "wipe", (tx0 - int(8 * u), y + int(4 * u)), hl))
            els.append(El(t0, 0.45, "wipe", (tx0, y), bt))
            y += bt.height + int(14 * u)
        return els

    # section
    y = ty0
    if sc.kicker:
        kt = text_tile(sc.kicker, dfont("title", int(44 * u), language), ORANGE, tw, language)
        els.append(El(0.05, 0.3, "fade", (tx0, y), kt))
        y += kt.height + int(2 * u)
    t_size = 96 if not g.vertical else 92
    while True:
        tfont = dfont("title", int(t_size * u), language)
        tt = text_tile(sc.title, tfont, INK, tw, language)
        if tt.height <= (ty1 - ty0) * .36 or t_size <= 48:
            break
        t_size -= 6
    els.append(El(0.12, 0.5, "wipe", (tx0, y), tt))
    y += tt.height + int(26 * u)
    bullets = [ln for ln in sc.lines if ln.bullet]
    b_size = 56 if not g.vertical else 58
    while True:
        bfont = dfont("body", int(b_size * u), language)
        tiles = [text_tile(ln.bullet, bfont, INK, tw - int(56 * u), language) for ln in bullets]
        need = sum(t.height + int(16 * u) for t in tiles)
        if need <= ty1 - y or b_size <= 26:
            break
        b_size -= 4
    sq = int(b_size * u * 0.5)
    for ln, bt in zip(bullets, tiles):
        row = Image.new("RGBA", (tw, max(bt.height, sq + 10)), (0, 0, 0, 0))
        rd = ImageDraw.Draw(row)
        top = int(bt.height / max(1, round(bt.height / (b_size * u * 1.12))) * 0.32)
        rd.rounded_rectangle((0, top, sq, top + sq), radius=max(2, sq // 5), fill=(*YELLOW, 255))
        row.alpha_composite(bt, (int(56 * u), 0))
        els.append(El(max(0.3, ln.start - sc.start), 0.35, "slide", (tx0, y), row))
        y += row.height + int(16 * u)
    if sc.stat:
        st = text_tile(sc.stat, dfont("title", int(130 * u), language), RED, int(g.W * .3), language)
        x0, _, x1, y1 = g.illo
        pos = (x0 + int(20 * u), y1 - st.height - int(10 * u))
        line = sc.lines[min(sc.stat_line, len(sc.lines) - 1)]
        els.append(El(line.start - sc.start + 0.2, 0.45, "pop", pos, st))
    return els


def paper(size: tuple[int, int], seed: int = 0) -> Image.Image:
    W, H = size
    rng = np.random.default_rng(seed)
    base = np.empty((H, W, 3), dtype=np.float32)
    base[:] = PAPER
    grain = rng.normal(0, 4.0, (H, W, 1)).astype(np.float32)
    low = rng.normal(0, 1.0, (H // 60 + 2, W // 60 + 2)).astype(np.float32)
    low_img = Image.fromarray(((low - low.min()) / (np.ptp(low) + 1e-6) * 255).astype(np.uint8)).resize((W, H),
                                                                                                         Image.BICUBIC)
    blotch = (np.asarray(low_img, dtype=np.float32)[..., None] / 255.0 - 0.5) * 6
    yy, xx = np.mgrid[0:H, 0:W]
    vig = (((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)[..., None] * 7
    arr = np.clip(base + grain + blotch - vig, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGB").convert("RGBA")


# ------------------------------------------------------------------------------ main entry
@dataclass
class DoodleResult:
    video_only: Path
    narration: Path
    cues: list[Cue]
    duration: float
    tts_seconds: float
    scenes: list[DScene]


def render_doodle(scenes_in: list[dict], language: str, aspect: str, voice_id: str, speed: float, workdir: Path,
                  brand: dict, disclaimer: str = "", seed: int = 0) -> DoodleResult:
    size = SIZES[aspect]
    W, H = size
    g = frame_geometry(size)
    handle = "@" + re.sub(r"[^A-Za-z0-9_.]", "", (brand.get("handle") or brand.get("name") or ""))[:30]
    handle = handle if len(handle) > 1 else ""
    scenes = normalize_scenes(scenes_in, handle)
    if not scenes:
        raise MediaError("Script has no scenes")

    # 1) narration, line by line, so bullets appear exactly when they are spoken
    t_tts = time.monotonic()
    t = 0.0
    for si, sc in enumerate(scenes):
        sc.start = t
        cur = t + LEAD
        for li, ln in enumerate(sc.lines):
            ln.wav = workdir / f"line_{si:03d}_{li:02d}.wav"
            ln.dur = synthesize(ln.say, voice_id, ln.wav, speed)
            ln.start = cur
            cur += ln.dur + GAP
        sc.dur = (cur - GAP + TAIL) - t
        t += sc.dur
    total = t
    tts_seconds = time.monotonic() - t_tts
    pcm = np.zeros(int((total + 0.5) * 48000), dtype=np.float32)
    cues: list[Cue] = []
    for sc in scenes:
        for ln in sc.lines:
            a = _load_pcm(ln.wav)
            i0 = int(ln.start * 48000)
            pcm[i0:i0 + len(a)] += a[: max(0, len(pcm) - i0)]
            cues += scene_cues(ln.say, ln.start, ln.dur)
    narration = workdir / "narration.wav"
    _write_wav(narration, pcm[: int(total * 48000)])

    # 2) frames
    bg = paper(size, seed)
    bd = ImageDraw.Draw(bg)
    foot = dfont("body", int(30 * g.u), "en")
    if disclaimer:
        bd.text((int(W * .03), int(H - 52 * g.u)), disclaimer[:80], font=foot, fill=(*MUTED, 255))
    if handle:
        hw = int(bd.textlength(handle, font=foot))
        bd.text((W - hw - int(W * .03), int(H - 52 * g.u)), handle, font=foot, fill=(*MUTED, 255))
    bar_h = max(6, int(9 * g.u))
    bd.rectangle((0, 0, W, bar_h), fill=(229, 221, 208, 255))
    hand, hand_tip = art.pencil_hand(g.u)
    out = workdir / "doodle_video.mp4"
    writer = FrameWriter(out, size)
    n_frames = int(round(total * FPS))
    bg_rgb = bg.convert("RGB")
    try:
        si = 0
        els: list[El] = build_scene(scenes[0], g, language, seed, handle)
        cache_key, cache_img = None, None
        for fi in range(n_frames):
            ft = fi / FPS
            while si < len(scenes) - 1 and ft >= scenes[si].start + scenes[si].dur:
                si += 1
                els = build_scene(scenes[si], g, language, seed + si * 13, handle)
                cache_key, cache_img = None, None
            sc = scenes[si]
            lt = ft - sc.start
            fade = 1.0 - max(0.0, min(1.0, (lt - (sc.dur - FADE)) / FADE)) if si < len(scenes) - 1 else 1.0
            key = tuple(round(e.prog(lt), 3) for e in els) + (round(fade, 3),)
            animating = any(0.0 < k < 1.0 for k in key[:-1]) or fade < 1.0
            if animating or key != cache_key:
                frame = bg.copy()
                tip = None
                for e in els:
                    tp = draw_el(frame, e, lt)
                    if tp is not None and e.hand:
                        tip = tp
                if tip is not None:
                    frame.alpha_composite(hand, (int(tip[0] - hand_tip[0]), int(tip[1] - hand_tip[1])))
                rgb = frame.convert("RGB")
                if fade < 1.0:
                    rgb = Image.blend(bg_rgb, rgb, fade)
                if not animating:
                    cache_key, cache_img = key, rgb
            else:
                rgb = cache_img
            out_img = rgb.copy()
            ImageDraw.Draw(out_img).rectangle((0, 0, int(W * ft / total), bar_h), fill=ORANGE)
            writer.write(out_img)
    finally:
        writer.close()
    return DoodleResult(video_only=out, narration=narration, cues=cues, duration=total, tts_seconds=tts_seconds,
                        scenes=scenes)


def mux(video: Path, narration: Path, music: Path | None, total: float, out_path: Path,
        encode: list[str] | None = None) -> None:
    args = ["-i", str(video), "-i", str(narration)]
    fg = ["[1:a]aresample=48000,aformat=channel_layouts=stereo[narr]"]
    alabel = "narr"
    if music:
        args += ["-stream_loop", "-1", "-i", str(music)]
        fg += ["[narr]asplit=2[narr1][narr2]",
               f"[2:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.30,atrim=0:{total:.3f},"
               f"afade=t=in:d=1,afade=t=out:st={max(0, total - 1.5):.3f}:d=1.5[mus]",
               "[mus][narr2]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck]",
               "[narr1][duck]amix=inputs=2:duration=first:normalize=0[mix]"]
        alabel = "mix"
    fg.append(f"[{alabel}]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(*args, "-filter_complex", ";".join(fg), "-map", "0:v", "-map", "[aout]", "-c:v", "copy",
           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", f"{total:.3f}", "-movflags", "+faststart",
           str(out_path))




