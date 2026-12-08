"""3D fitness style: a faceless training mannequin performs each exercise rep by rep in a dark studio, the
trained muscles glow orange, and bold pop-up captions follow the AI voice-over.

Works for Shorts/Reels/TikTok (9:16, title on top, captions under the figure) and YouTube (16:9, figure on
the left, an exercise card with form tips on the right). Everything is drawn locally with Pillow + NumPy and
encoded with FFmpeg, so it runs on a small CPU-only server at zero cost.
"""
from __future__ import annotations

import math
import re
import subprocess
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..providers.tts.engine import synthesize
from . import exercises as X
from . import mannequin as m
from .doodle import _load_pcm, _write_wav
from .frames import FrameWriter
from .media import FPS, SIZES, MediaError, ffmpeg, font_path, hex_to_rgb
from .subtitles import Cue, scene_cues

BG_TOP = (22, 25, 34)
BG_BOT = (9, 10, 14)
WHITE = (255, 255, 255)
YELLOW = (255, 214, 0)
ORANGE = (255, 106, 28)
MUTED = (150, 156, 172)
LEAD = 0.35      # scene shows before the voice starts
GAP = 0.16       # breath between sentences
TAIL = 0.45      # hold after the last sentence
FLASH = 0.16     # white flash at each cut
KINDS = ("hook", "exercise", "tip", "outro")

MUSCLE_LABEL = {"lower_back": "LOWER BACK"}


# ------------------------------------------------------------------------------------------- fonts
@lru_cache(maxsize=8)
def _heavy_path(language: str) -> str | None:
    if language in {"en", "fr", "es", "de", "it", "pt", "nl", "id", "ms", "tr", "pl", "ro", "sv", "da", "no", "fi"}:
        for pat in ("Noto Sans:style=Black", "Noto Sans:style=ExtraBold", "Inter:style=Black",
                    "Inter:style=ExtraBold"):
            try:
                r = subprocess.run(["fc-match", "-f", "%{file}", pat], capture_output=True, text=True, timeout=10)
                p = r.stdout.strip()
                if p and any(w in p for w in ("Black", "ExtraBold")) and Path(p).exists():
                    return p
            except (FileNotFoundError, subprocess.TimeoutExpired):
                break
    return font_path(language, True)


@lru_cache(maxsize=64)
def font(size: int, language: str = "en", heavy: bool = True) -> ImageFont.FreeTypeFont:
    p = _heavy_path(language) if heavy else font_path(language, True)
    try:
        return ImageFont.truetype(p, size) if p else ImageFont.load_default(size)
    except OSError:
        return ImageFont.load_default(size)


def _wrap(d: ImageDraw.ImageDraw, text: str, f, max_w: int) -> list[str]:
    lines, cur = [], ""
    for w in text.split():
        trial = (cur + " " + w).strip()
        if cur and d.textlength(trial, font=f) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def _fit_title(text: str, max_w: int, max_lines: int, size: int, language: str):
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    while size > 28:
        f = font(size, language)
        lines = _wrap(d, text, f, max_w)
        if len(lines) <= max_lines and all(d.textlength(ln, font=f) <= max_w for ln in lines):
            return f, lines
        size = int(size * 0.9)
    f = font(size, language)
    return f, _wrap(d, text, f, max_w)[:max_lines]


def text_img(lines: list[str], f, fill=WHITE, stroke=0, stroke_fill=(0, 0, 0), align="left", line_gap=1.08,
             colors: list | None = None) -> Image.Image:
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    asc, desc = f.getmetrics()
    lh = int((asc + desc) * line_gap)
    w = int(max(d.textlength(ln, font=f) for ln in lines)) + 2 * stroke + 4
    h = lh * len(lines) + 2 * stroke + 4
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dd = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        lw = d.textlength(ln, font=f)
        x = stroke + 2 + ((w - 4 - 2 * stroke - lw) / 2 if align == "center" else 0)
        dd.text((x, stroke + 2 + i * lh), ln, font=f, fill=(colors[i] if colors else fill), stroke_width=stroke,
                stroke_fill=stroke_fill)
    return img


def pill(text: str, f, bg, fg=WHITE, pad=(26, 12), dot=None, radius=None) -> Image.Image:
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    tw = int(d.textlength(text, font=f))
    asc, desc = f.getmetrics()
    th = asc + desc
    dot_w = int(th * 0.55) if dot else 0
    gap = int(th * 0.3) if dot else 0
    w, h = tw + 2 * pad[0] + dot_w + gap, th + 2 * pad[1]
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dd = ImageDraw.Draw(img)
    dd.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius or h // 2, fill=bg)
    x = pad[0]
    if dot:
        cy = h / 2
        dd.ellipse((x, cy - dot_w / 2, x + dot_w, cy + dot_w / 2), fill=dot)
        x += dot_w + gap
    dd.text((x, pad[1]), text, font=f, fill=fg)
    return img


# ------------------------------------------------------------------------------------------- scenes
@dataclass
class Line:
    say: str
    start: float = 0.0
    dur: float = 0.0
    wav: Path | None = None


@dataclass
class FScene:
    kind: str
    title: str
    exercise: str
    muscles: list
    reps: str
    tips: list
    lines: list
    index: int = 0               # exercise number (1-based) for exercise scenes
    start: float = 0.0
    dur: float = 0.0


_SENT = re.compile(r"(?<=[.!?؟۔])\s+")


def _clean(x) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()


def split_lines(text: str, max_words: int = 22) -> list[str]:
    out = []
    for s in _SENT.split(_clean(text)):
        words = s.split()
        while len(words) > max_words:
            cut = max_words
            for k in range(max_words, max_words // 2, -1):
                if words[k - 1].endswith((",", ";", ":")):
                    cut = k
                    break
            out.append(" ".join(words[:cut]))
            words = words[cut:]
        if words:
            out.append(" ".join(words))
    return out


def normalize_scenes(scenes: list[dict]) -> list[FScene]:
    out: list[FScene] = []
    n_ex = 0
    all_muscles: list[str] = []
    for i, sc in enumerate(scenes or []):
        narration = _clean(sc.get("narration"))
        if not narration:
            continue
        kind = _clean(sc.get("kind") or sc.get("section")).lower()
        name = _clean(sc.get("name") or sc.get("exercise_name"))
        ex_key = X.resolve(sc.get("exercise"), name) if (sc.get("exercise") or name) else "showcase"
        if kind not in KINDS:
            kind = "exercise" if ex_key not in ("showcase", "flex") else ("hook" if i == 0 else "tip")
        if kind == "exercise" and ex_key in ("showcase", "flex"):
            kind = "tip"
        muscles = m.norm_muscles(sc.get("muscles") or []) or list(X.EX[ex_key].muscles)
        if kind == "exercise":
            n_ex += 1
            all_muscles += [mm for mm in muscles if mm not in all_muscles]
            title = name or X.EX[ex_key].name
        else:
            title = _clean(sc.get("on_screen_text")) or ""
        tips = [_clean(t)[:60] for t in (sc.get("tips") or []) if _clean(t)][:4]
        out.append(FScene(kind=kind, title=title[:60], exercise=ex_key, muscles=muscles,
                          reps=_clean(sc.get("reps"))[:24], tips=tips,
                          lines=[Line(s) for s in split_lines(narration)], index=n_ex if kind == "exercise" else 0))
    # intro/outro scenes show the whole workout's muscles on a posing mannequin
    for sc in out:
        if sc.kind != "exercise":
            if sc.exercise not in ("showcase", "flex"):
                sc.exercise = "showcase"
            if sc.kind == "outro":
                sc.exercise = "flex"
            if not sc.muscles or sc.muscles == list(X.EX[sc.exercise].muscles):
                sc.muscles = all_muscles[:5] or ["chest", "abs", "shoulders"]
    return out


# ------------------------------------------------------------------------------------------- layout
@dataclass
class Layout:
    W: int
    H: int
    vertical: bool
    box: tuple        # figure area (x0, y0, x1, y1)
    floor_y: int
    u: float          # UI unit (1.0 at 1080 px short side)
    caption_y: int
    panel: tuple | None = None   # 16:9 info card


def layout(size: tuple[int, int]) -> Layout:
    W, H = size
    u = min(W, H) / 1080
    if H > W:
        box = (40, int(H * .25), W - 40, int(H * .735))
        return Layout(W, H, True, box, box[3] - int(20 * u), u, int(H * .80))
    box = (int(W * .03), int(H * .12), int(W * .56), int(H * .86))
    return Layout(W, H, False, box, box[3] - int(10 * u), u, int(H * .905), panel=(int(W * .585), int(H * .12),
                                                                                      int(W * .965), int(H * .84)))


@lru_cache(maxsize=4)
def background(size: tuple[int, int], accent: tuple) -> Image.Image:
    lay = layout(size)
    W, H = size
    y = np.linspace(0, 1, H)[:, None]
    col = np.array(BG_TOP)[None, None] * (1 - y[..., None]) + np.array(BG_BOT)[None, None] * y[..., None]
    img = np.repeat(col, W, axis=1)
    # spotlight behind the figure
    cx = (lay.box[0] + lay.box[2]) / 2
    cy = (lay.box[1] + lay.floor_y) / 2
    xx = np.arange(W)[None, :]
    yy = np.arange(H)[:, None]
    r = np.sqrt(((xx - cx) / (W * (.55 if lay.vertical else .32))) ** 2 + ((yy - cy) / (H * (.33 if lay.vertical else .55))) ** 2)
    img += (np.clip(1 - r, 0, 1) ** 1.6)[..., None] * np.array([46, 52, 70])[None, None]
    # floor: slightly lighter below the floor line
    fl = lay.floor_y
    img[fl:] += np.array([10, 11, 14])[None, None]
    out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    d = ImageDraw.Draw(out)
    # perspective grid on the floor
    vx = cx
    for k in range(-14, 15):
        x_far = vx + k * W * .035
        x_near = vx + k * W * .14
        d.line((x_far, fl, x_near, H), fill=(60, 66, 84, 70), width=max(1, int(2 * lay.u)))
    for k in range(1, 9):
        yk = fl + (H - fl) * (k / 9) ** 1.8
        d.line((0, yk, W, yk), fill=(60, 66, 84, 60), width=max(1, int(2 * lay.u)))
    glow = Image.new("RGBA", size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.line((lay.box[0] + 30, fl, lay.box[2] - 30, fl), fill=(*accent, 200), width=max(2, int(4 * lay.u)))
    glow = glow.filter(ImageFilter.GaussianBlur(6 * lay.u))
    out.alpha_composite(glow)
    d.line((lay.box[0] + 60, fl, lay.box[2] - 60, fl), fill=(*accent, 255), width=max(1, int(2 * lay.u)))
    # vignette
    vig = Image.new("L", size, 0)
    ImageDraw.Draw(vig).ellipse((-W * .25, -H * .15, W * 1.25, H * 1.15), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(min(W, H) * .12))
    dark = Image.new("RGBA", size, (0, 0, 0, 255))
    dark.putalpha(Image.eval(vig, lambda p: int((255 - p) * .55)))
    out.alpha_composite(dark)
    return out


@dataclass
class Stage:
    """Everything that stays fixed during one scene."""
    ex: X.Exercise
    placer: X.Placer
    sprites: m.Sprites
    scale: float
    origin: tuple
    base: Image.Image


def make_stage(sc: FScene, lay: Layout, accent: tuple, brand_name: str, language: str, total_ex: int,
               handle: str, disclaimer: str, watermark: str) -> Stage:
    ex = X.EX[sc.exercise]
    x0, y0, x1, y1 = X.bounds(ex)
    bx0, by0, bx1, by1 = lay.box
    if sc.kind == "outro" and lay.vertical and total_ex:
        bx0 = int(lay.W * .46)  # recap list on the left, mannequin on the right
    avail_w, avail_h = bx1 - bx0, (lay.floor_y - by0) if not ex.bar else (by1 - by0 - 80 * lay.u)
    scale = min(avail_w / (x1 - x0), avail_h / (y1 - y0))
    if (y1 - y0) > 0.6:  # upright moves: same body size from scene to scene
        scale = min(scale, avail_h / 1.12)
    else:                # floor moves (push-up, plank...) may grow, but not into a giant
        scale = min(scale, avail_h / 0.75)
    if ex.view == "front":
        scale = min(scale, avail_h / 1.08)
    cx = (bx0 + bx1) / 2
    ox = cx - (x0 + x1) / 2 * scale
    if ex.bar:
        oy = by0 + 70 * lay.u
    else:
        oy = lay.floor_y
    sprites = m.Sprites(ex.view, scale, sc.muscles)
    base = background((lay.W, lay.H), accent).copy()
    d = ImageDraw.Draw(base)
    if ex.bar:
        d.rounded_rectangle((bx0 + 40, oy - 12 * lay.u, bx1 - 40, oy + 12 * lay.u), radius=int(12 * lay.u),
                            fill=(150, 156, 170, 255))
        d.line((bx0 + 40, oy - 6 * lay.u, bx1 - 40, oy - 6 * lay.u), fill=(220, 224, 232, 255), width=max(2, int(4 * lay.u)))
    else:
        # contact shadow
        sh = Image.new("RGBA", base.size, (0, 0, 0, 0))
        sw = (x1 - x0) * scale * .48
        ImageDraw.Draw(sh).ellipse((ox + (x0 + x1) / 2 * scale - sw, oy - 14 * lay.u, ox + (x0 + x1) / 2 * scale + sw,
                                    oy + 14 * lay.u), fill=(0, 0, 0, 150))
        base.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10 * lay.u)))
    _static_ui(base, sc, lay, accent, brand_name, language, total_ex, handle, disclaimer, watermark)
    return Stage(ex, X.Placer(ex), sprites, scale, (ox, oy), base)


def _chips(sc: FScene, lay: Layout, language: str) -> list[Image.Image]:
    f = font(int(30 * lay.u), language, heavy=False)
    out = []
    for mm in sc.muscles[:3]:
        label = MUSCLE_LABEL.get(mm, mm.replace("_", " ").upper())
        out.append(pill(label, f, (255, 106, 28, 235), dot=(255, 236, 200)))
    return out


def _static_ui(base: Image.Image, sc: FScene, lay: Layout, accent, brand_name, language, total_ex, handle,
               disclaimer, watermark) -> None:
    W, H, u = lay.W, lay.H, lay.u
    d = ImageDraw.Draw(base)
    small = font(int(26 * u), language, heavy=False)
    if handle:
        hw = d.textlength(handle, font=small)
        d.text(((W - hw) / 2 if lay.vertical else W - hw - 40 * u, H - 60 * u), handle, font=small, fill=(*MUTED, 255))
    if disclaimer:
        d.text((40 * u, H - 60 * u) if not lay.vertical else (40 * u, H - 100 * u), disclaimer[:70],
               font=font(int(22 * u), language, heavy=False), fill=(*MUTED, 200))
    if watermark:
        d.text((40 * u, 40 * u), watermark[:60], font=small, fill=(*MUTED, 220))
    if not lay.vertical and lay.panel:
        px0, py0, px1, py1 = lay.panel
        card = Image.new("RGBA", base.size, (0, 0, 0, 0))
        ImageDraw.Draw(card).rounded_rectangle(lay.panel, radius=int(28 * u), fill=(255, 255, 255, 14),
                                               outline=(255, 255, 255, 40), width=max(1, int(2 * u)))
        base.alpha_composite(card)


def _title_block(sc: FScene, lay: Layout, accent, language, total_ex) -> list[tuple[Image.Image, tuple[int, int]]]:
    """Kicker + title + chips (+ reps), positioned; animated in by the frame loop."""
    u = lay.u
    items = []
    if lay.vertical:
        x0, x1, y = 60 * u, lay.W - 60 * u, lay.H * .085
        center = True
    else:
        px0, py0, px1, py1 = lay.panel
        x0, x1, y = px0 + 48 * u, px1 - 48 * u, py0 + 44 * u
        center = False
    max_w = int(x1 - x0)
    if sc.kind == "exercise":
        kicker = f"EXERCISE {sc.index}" + (f" / {total_ex}" if total_ex > 1 else "")
    elif sc.kind == "outro":
        kicker = "WORKOUT RECAP" if total_ex else ""
    else:
        kicker = ""
    if kicker:
        k = pill(kicker, font(int(30 * u), language), (*accent, 255), fg=(15, 15, 18), pad=(int(22 * u), int(9 * u)))
        items.append((k, (int((lay.W - k.width) / 2 if center else x0), int(y))))
        y += k.height + 20 * u
    title = (sc.title or "").upper()
    if title:
        size = int((92 if lay.vertical else 78) * u)
        f, lines = _fit_title(title, max_w, 2, size, language)
        stroke = max(2, int(5 * u))
        t = text_img(lines, f, stroke=stroke, align="center" if center else "left")
        items.append((t, (int((lay.W - t.width) / 2 if center else x0), int(y))))
        y += t.height + 18 * u
    chips = _chips(sc, lay, language)
    if sc.kind == "exercise" and sc.reps:
        chips.append(pill(sc.reps.upper(), font(int(30 * u), language, heavy=False), (255, 255, 255, 34),
                          fg=WHITE))
    if chips:
        gap = int(14 * u)
        total = sum(c.width for c in chips) + gap * (len(chips) - 1)
        while total > max_w and len(chips) > 2:  # drop muscle tags first, keep the sets x reps chip
            chips.pop(len(chips) - 2 if (sc.kind == "exercise" and sc.reps) else len(chips) - 1)
            total = sum(c.width for c in chips) + gap * (len(chips) - 1)
        cx = (lay.W - total) / 2 if center else x0
        for c in chips:
            items.append((c, (int(cx), int(y))))
            cx += c.width + gap
        y += chips[0].height + 18 * u
    return items


def _panel_tips(sc: FScene, lay: Layout, language: str, y_start: float) -> list[Image.Image]:
    u = lay.u
    px0, _, px1, _ = lay.panel
    f = font(int(36 * u), language, heavy=False)
    imgs = []
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    for tip in sc.tips:
        lines = _wrap(d, tip, f, int(px1 - px0 - 150 * u))[:2]
        t = text_img(lines, f, fill=(232, 236, 244))
        row = Image.new("RGBA", (int(px1 - px0 - 96 * u), t.height + int(16 * u)), (0, 0, 0, 0))
        rd = ImageDraw.Draw(row)
        r = int(16 * u)
        rd.ellipse((0, int(10 * u), 2 * r, int(10 * u) + 2 * r), fill=(255, 106, 28, 255))
        rd.line((r * .55, int(10 * u) + r, r * .9, int(10 * u) + r * 1.4), fill=WHITE, width=max(2, int(4 * u)))
        rd.line((r * .9, int(10 * u) + r * 1.4, r * 1.5, int(10 * u) + r * .6), fill=WHITE, width=max(2, int(4 * u)))
        row.alpha_composite(t, (int(2 * r + 18 * u), 0))
        imgs.append(row)
    return imgs


def _recap_rows(names: list[str], lay: Layout, language: str) -> list[Image.Image]:
    u = lay.u
    f = font(int((40 if lay.vertical else 36) * u), language)
    rows = []
    for i, nm in enumerate(names[:8], start=1):
        num = pill(str(i), font(int(30 * u), language), (255, 106, 28, 255), pad=(int(16 * u), int(6 * u)))
        t = text_img([nm.upper()], f)
        row = Image.new("RGBA", (num.width + int(18 * u) + t.width, max(num.height, t.height)), (0, 0, 0, 0))
        row.alpha_composite(num, (0, (row.height - num.height) // 2))
        row.alpha_composite(t, (num.width + int(18 * u), (row.height - t.height) // 2))
        rows.append(row)
    return rows


# ------------------------------------------------------------------------------------------- captions
class Captions:
    """Word-by-word pop captions: 2-4 words on screen, the spoken word in yellow."""

    def __init__(self, cues: list[Cue], lay: Layout, language: str):
        self.cues = cues
        self.lay = lay
        self.language = language
        self.f = font(int((64 if lay.vertical else 54) * lay.u), language)
        self.cache: dict = {}

    def _img(self, ci: int, wi: int) -> Image.Image:
        key = (ci, wi)
        if key in self.cache:
            return self.cache[key]
        words = self.cues[ci].text.upper().split()
        stroke = max(3, int(7 * self.lay.u))
        d = ImageDraw.Draw(Image.new("L", (1, 1)))
        space = d.textlength(" ", font=self.f)
        widths = [d.textlength(w, font=self.f) for w in words]
        asc, desc = self.f.getmetrics()
        maxw = self.lay.W * (.86 if self.lay.vertical else .7)
        # wrap into at most 2 rows
        rows, cur, cw = [], [], 0.0
        for k, w in enumerate(words):
            add = widths[k] + (space if cur else 0)
            if cur and cw + add > maxw:
                rows.append(cur)
                cur, cw = [], 0.0
                add = widths[k]
            cur.append(k)
            cw += add
        rows.append(cur)
        lh = int((asc + desc) * 1.05)
        W = int(min(maxw, max(sum(widths[k] for k in r) + space * (len(r) - 1) for r in rows))) + 2 * stroke + 8
        img = Image.new("RGBA", (W, lh * len(rows) + 2 * stroke + 8), (0, 0, 0, 0))
        dd = ImageDraw.Draw(img)
        for ri, r in enumerate(rows):
            rw = sum(widths[k] for k in r) + space * (len(r) - 1)
            x = (W - rw) / 2
            for k in r:
                dd.text((x, stroke + 4 + ri * lh), words[k], font=self.f, fill=YELLOW if k == wi else WHITE,
                        stroke_width=stroke, stroke_fill=(0, 0, 0))
                x += widths[k] + space
        if len(self.cache) > 400:
            self.cache.clear()
        self.cache[key] = img
        return img

    def at(self, t: float) -> tuple[Image.Image, float] | None:
        for ci, c in enumerate(self.cues):
            if c.start <= t < c.end:
                words = c.text.split()
                weights = [len(w) + 2 for w in words]
                pos = (t - c.start) / max(1e-3, c.end - c.start) * sum(weights)
                acc, wi = 0, 0
                for k, wgt in enumerate(weights):
                    acc += wgt
                    if pos < acc:
                        wi = k
                        break
                return self._img(ci, wi), min(1.0, (t - c.start) / 0.12)
        return None


# ------------------------------------------------------------------------------------------- audio
def _beat(out: Path, duration: float, bpm: int = 100) -> Path:
    """Original generated workout beat (kick + hat + soft bass), royalty-free."""
    b = 60.0 / bpm
    kick = f"sin(2*PI*52*mod(t,{b})*(1+3*exp(-mod(t,{b})*28)))*exp(-mod(t,{b})*9)"
    hat = f"(random(0)*2-1)*exp(-mod(t+{b / 2},{b})*70)*0.25"
    bass = (f"0.18*sin(2*PI*if(lt(mod(t,{8 * b}),{4 * b}),55,49)*t)*(0.6+0.4*sin(2*PI*t/{b}))"
            f"*exp(-mod(t+{b / 2},{b})*3)")
    ffmpeg("-f", "lavfi", "-i", f"aevalsrc='0.55*({kick})+{hat}+{bass}':s=48000:d={duration + 1:.2f}",
           "-af", "highpass=f=30,lowpass=f=9000,volume=0.8", "-ac", "2", str(out))
    return out


def _whoosh_pcm(rate: int = 48000) -> np.ndarray:
    n = int(0.45 * rate)
    rng = np.random.default_rng(7)
    noise = rng.standard_normal(n).astype(np.float32)
    # crude band-pass sweep via moving average differences
    k = np.linspace(0, 1, n)
    env = np.sin(np.pi * k) ** 2
    sm = np.convolve(noise, np.ones(9) / 9, mode="same")
    return (noise - sm) * env * 0.10


# ------------------------------------------------------------------------------------------- render
@dataclass
class FitnessResult:
    video_only: Path
    narration: Path
    cues: list
    duration: float
    tts_seconds: float
    scenes: list


def _ease_out(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def render_fitness(scenes_in: list[dict], language: str, aspect: str, voice_id: str, speed: float, workdir: Path,
                   brand: dict, disclaimer: str = "", seed: int = 0,
                   progress: Callable[[str, float], None] | None = None, watermark: str = "",
                   max_frames: int | None = None) -> FitnessResult:
    size = SIZES[aspect]
    lay = layout(size)
    W, H, u = lay.W, lay.H, lay.u
    accent = hex_to_rgb(brand.get("accent_color") or "", (255, 196, 0))
    if sum(accent) < 200:
        accent = (255, 196, 0)
    handle = "@" + re.sub(r"[^A-Za-z0-9_.]", "", (brand.get("handle") or brand.get("name") or ""))[:30]
    handle = handle if len(handle) > 1 else ""
    scenes = normalize_scenes(scenes_in)
    if not scenes:
        raise MediaError("Script has no scenes")
    total_ex = sum(1 for s in scenes if s.kind == "exercise")
    ex_names = [s.title for s in scenes if s.kind == "exercise"]

    # 1) voice, sentence by sentence
    t_tts = time.monotonic()
    t = 0.0
    n_lines = sum(len(s.lines) for s in scenes)
    done = 0
    for si, sc in enumerate(scenes):
        sc.start = t
        cur = t + LEAD
        for li, ln in enumerate(sc.lines):
            ln.wav = workdir / f"fl_{si:03d}_{li:02d}.wav"
            ln.dur = synthesize(ln.say, voice_id, ln.wav, speed)
            ln.start = cur
            cur += ln.dur + GAP
            done += 1
            if progress:
                progress("voice", done / n_lines)
        end = cur - GAP + TAIL
        if sc.kind == "exercise":  # always show at least one and a half reps
            ex = X.EX[sc.exercise]
            end = max(end, t + ex.tempo * len(ex.cycle()) / 2 * 1.5)
        sc.dur = end - t
        t = end
    total = t
    tts_seconds = time.monotonic() - t_tts
    rate = 48000
    pcm = np.zeros(int((total + 1) * rate), dtype=np.float32)
    cues: list[Cue] = []
    wh = _whoosh_pcm(rate)
    for si, sc in enumerate(scenes):
        if si:
            i0 = int(max(0, sc.start - 0.2) * rate)
            pcm[i0:i0 + len(wh)] += wh[: max(0, len(pcm) - i0)]
        for ln in sc.lines:
            a = _load_pcm(ln.wav, rate)
            i0 = int(ln.start * rate)
            pcm[i0:i0 + len(a)] += a[: max(0, len(pcm) - i0)]
            cues += scene_cues(ln.say, ln.start, ln.dur, max_words=3)
    narration = workdir / "narration.wav"
    _write_wav(narration, pcm[: int(total * rate)], rate)

    # 2) frames
    caps = Captions(cues, lay, language)
    out = workdir / "fitness_video.mp4"
    writer = FrameWriter(out, size)
    n_frames = int(round(total * FPS))
    if max_frames:
        n_frames = min(n_frames, max_frames)
    bar_h = max(6, int(8 * u))
    try:
        si = -1
        stage = title_items = tips = recap = None
        for fi in range(n_frames):
            ft = fi / FPS
            while si < len(scenes) - 1 and (si < 0 or ft >= scenes[si].start + scenes[si].dur):
                si += 1
                sc = scenes[si]
                stage = make_stage(sc, lay, accent, brand.get("name") or "", language, total_ex, handle, disclaimer,
                                   watermark)
                title_items = _title_block(sc, lay, accent, language, total_ex)
                tips = _panel_tips(sc, lay, language, 0) if (not lay.vertical and sc.tips) else []
                recap = _recap_rows(ex_names, lay, language) if sc.kind == "outro" and ex_names else []
            sc = scenes[si]
            lt = ft - sc.start
            frame = stage.base.copy()
            # figure
            pose, reps = X.pose_at(stage.ex, lt)
            j = stage.placer.place(pose)
            m.draw_figure(frame, stage.sprites, j, stage.scale, stage.origin, stage.ex.props)
            # title block slides up and fades in
            for k, (img, (x, y)) in enumerate(title_items):
                p = _ease_out((lt - 0.05 * k) / 0.35)
                if p <= 0:
                    continue
                dy = int((1 - p) * 40 * u)
                if p < 1:
                    img = img.copy()
                    img.putalpha(img.getchannel("A").point(lambda a, p=p: int(a * p)))
                frame.alpha_composite(img, (x, y + dy))
            ty = (title_items[-1][1][1] + title_items[-1][0].height + int(30 * u)) if title_items else int(H * .2)
            # 16:9 tips: one appears with each spoken sentence after the first
            if tips:
                y = ty + int(10 * u)
                for k, row in enumerate(tips):
                    li = min(len(sc.lines) - 1, k + 1)
                    show = (sc.lines[li].start - sc.start) - 0.1 if len(sc.lines) > 1 else 0.6 + 0.8 * k
                    p = _ease_out((lt - show) / 0.3)
                    if p > 0:
                        r = row if p >= 1 else row.copy()
                        if p < 1:
                            r.putalpha(r.getchannel("A").point(lambda a, p=p: int(a * p)))
                        frame.alpha_composite(r, (lay.panel[0] + int(48 * u) - int((1 - p) * 30 * u), y))
                    y += row.height + int(14 * u)
            if recap:
                y = ty + int(6 * u)
                if lay.vertical:
                    hsum = sum(r.height + int(12 * u) for r in recap)
                    y = int((lay.box[1] + lay.floor_y) / 2 - hsum / 2)
                for k, row in enumerate(recap):
                    p = _ease_out((lt - 0.3 - 0.18 * k) / 0.3)
                    if p <= 0:
                        continue
                    x = (W - row.width) // 2 if lay.vertical else lay.panel[0] + int(48 * u)
                    if lay.vertical:  # list sits over the dimmed studio, above the figure's head
                        x = int(60 * u)
                    r = row if p >= 1 else row.copy()
                    if p < 1:
                        r.putalpha(r.getchannel("A").point(lambda a, p=p: int(a * p)))
                    frame.alpha_composite(r, (x, y))
                    y += row.height + int(12 * u)
            # live rep counter
            if sc.kind == "exercise" and not stage.ex.hold and reps > 0:
                cnt = pill(f"x{reps}", font(int(54 * u), language), (0, 0, 0, 150), fg=YELLOW,
                           pad=(int(24 * u), int(8 * u)), radius=int(18 * u))
                frame.alpha_composite(cnt, (int(lay.box[2] - cnt.width - 20 * u), int(lay.box[1] + 10 * u)))
            elif sc.kind == "exercise" and stage.ex.hold:
                secs = int(lt)
                cnt = pill(f"{secs}s", font(int(54 * u), language), (0, 0, 0, 150), fg=YELLOW,
                           pad=(int(24 * u), int(8 * u)), radius=int(18 * u))
                frame.alpha_composite(cnt, (int(lay.box[2] - cnt.width - 20 * u), int(lay.box[1] + 10 * u)))
            # captions
            cap = caps.at(ft)
            if cap:
                img, p = cap
                if p < 1:
                    sc_ = 0.86 + 0.14 * _ease_out(p)
                    img = img.resize((max(1, int(img.width * sc_)), max(1, int(img.height * sc_))), Image.BILINEAR)
                cx = (W / 2) if lay.vertical else (W / 2)
                frame.alpha_composite(img, (int(cx - img.width / 2), int(lay.caption_y - img.height / 2)))
            rgb = frame.convert("RGB")
            ImageDraw.Draw(rgb).rectangle((0, 0, int(W * ft / total), bar_h), fill=accent)
            if si > 0 and lt < FLASH:
                rgb = Image.blend(rgb, Image.new("RGB", size, (255, 255, 255)), 0.55 * (1 - lt / FLASH))
            writer.write(rgb)
            if progress and fi % 15 == 0:
                progress("drawing", fi / max(1, n_frames))
    finally:
        writer.close()
    return FitnessResult(video_only=out, narration=narration, cues=cues, duration=n_frames / FPS if max_frames else total,
                         tts_seconds=tts_seconds, scenes=scenes)


# ------------------------------------------------------------------------------------------- thumbnail
def render_thumbnail(kind_size: tuple[int, int], title: str, scenes_in: list[dict], out: Path, language: str = "en",
                     brand: dict | None = None, variant: int = 0) -> Path:
    """Dark studio, a big mannequin with the glowing muscle, and the hook in heavy letters."""
    W, H = kind_size
    brand = brand or {}
    accent = hex_to_rgb(brand.get("accent_color") or "", (255, 196, 0))
    if sum(accent) < 200:
        accent = (255, 196, 0)
    scenes = normalize_scenes(scenes_in)
    exs = [s for s in scenes if s.kind == "exercise"]
    pick = exs[variant % len(exs)] if exs else (scenes[0] if scenes else None)
    muscles = (pick.muscles if pick else []) or ["chest", "shoulders"]
    vertical = H > W
    u = min(W, H) / 1080
    base = (1920, 1080) if W > H else (1080, 1920)
    img = background(base, accent).resize((W, H)).copy() if (W, H) != base else background(base, accent).copy()
    # hero close-up: the posing mannequin from the hips up, trained muscles glowing
    ex = X.EX["flex" if variant % 2 == 0 else "showcase"]
    j = X.Placer(ex).place(ex.keys[0])
    top = min(p[1] for p in j.pts.values()) - .07
    hip = j.pts["hip"][1]
    if vertical:
        cx, top_px, hip_px = W * .5, H * .40, H * .93
    elif W == H:
        cx, top_px, hip_px = W * .74, H * .30, H * 1.0
    else:
        cx, top_px, hip_px = W * .73, H * .14, H * 1.04
    sc = (hip_px - top_px) / (hip - top)
    ox, oy = cx, top_px - top * sc
    spr = m.Sprites(ex.view, sc, muscles)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gr = (hip_px - top_px) * .55
    ImageDraw.Draw(glow).ellipse((cx - gr, (top_px + hip_px) / 2 - gr, cx + gr, (top_px + hip_px) / 2 + gr),
                                 fill=(*ORANGE, 80))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(min(W, H) * .1)))
    m.draw_figure(img, spr, j, sc, (ox, oy), ())
    # text
    text = (title or (pick.title if pick else "")).upper()
    tx0 = int(W * .05)
    max_w = int((W * .9) if vertical else (W * .5 if W > H else W * .5))
    size = int((150 if vertical else 120) * u)
    f, lines = _fit_title(text, max_w, 3, size, language)
    colors = [WHITE] * len(lines)
    if lines:
        colors[-1] = accent
    t = text_img(lines, f, stroke=max(3, int(8 * u)), colors=colors, line_gap=1.02)
    ty = int(H * .06) if vertical else int((H - t.height) / 2)
    img.alpha_composite(t, (tx0, ty))
    if muscles:
        chip = pill(muscles[0].replace("_", " ").upper(), font(int(44 * u), language), (*ORANGE, 255),
                    dot=(255, 236, 200), pad=(int(26 * u), int(12 * u)))
        img.alpha_composite(chip, (tx0, min(H - chip.height - 20, ty + t.height + int(16 * u))))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out, quality=92)
    return out
