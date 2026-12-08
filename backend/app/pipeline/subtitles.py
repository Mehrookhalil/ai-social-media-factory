"""Subtitle generation. Timing comes from the real synthesized audio length of each scene, so
captions stay in sync without speech recognition."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .media import ass_color, font_family


@dataclass
class Cue:
    start: float
    end: float
    text: str


def chunk_words(text: str, max_words: int = 4, max_chars: int = 26) -> list[str]:
    chunks, cur = [], []
    for w in text.split():
        if cur and (len(cur) >= max_words or len(" ".join(cur + [w])) > max_chars):
            chunks.append(" ".join(cur))
            cur = []
        cur.append(w)
        if w.endswith((".", "!", "?", ",", "؟", "،", "۔")) and len(cur) >= 2:
            chunks.append(" ".join(cur))
            cur = []
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def scene_cues(text: str, start: float, duration: float, max_words: int = 4) -> list[Cue]:
    chunks = chunk_words(text, max_words)
    weights = [max(1, len(c)) + 3 for c in chunks]  # +3: per-chunk pause overhead
    total = sum(weights)
    cues, t = [], start
    for c, wgt in zip(chunks, weights):
        d = duration * wgt / total
        cues.append(Cue(t, t + d, c))
        t += d
    return cues


def _ts_ass(t: float) -> str:
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ts_srt(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


def write_ass(path: Path, size: tuple[int, int], cues: list[Cue], headlines: list[Cue], language: str,
              style: dict, colors: tuple[str, str, str], lower_third: str = "", watermark: str = "",
              total: float = 0.0) -> Path:
    """style: font_size, color, highlight_color, plus template keys scale (caption size factor),
    position ("bottom" | "center") and box (captions on a dark box, news style)."""
    w, h = size
    base = min(w, h)
    fam = font_family(language)
    sub_size = int(style.get("font_size") or base * 0.075 * float(style.get("scale") or 1))
    head_size = int(base * 0.085)
    primary_text = style.get("color") or "#FFFFFF"
    highlight = style.get("highlight_color") or colors[2]
    margin_v = int(h * (0.22 if h > w else 0.10))
    align = 5 if style.get("position") == "center" else 2
    border_style, outline = (3, max(8, sub_size // 5)) if style.get("box") else (1, max(3, sub_size // 14))
    small = max(18, int(base * 0.032))
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0",
        "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Sub,{fam},{sub_size},{ass_color(primary_text)},{ass_color(highlight)},"
        f"{'&H40000000' if style.get('box') else '&H00000000'},&H80000000,1,0,0,0,"
        f"100,100,0,0,{border_style},{outline},2,{align},{int(w * .07)},{int(w * .07)},{margin_v},1",
        f"Style: Lower,{fam},{int(small * 1.3)},&H00FFFFFF,&H00FFFFFF,{ass_color(colors[0])},&H00000000,1,0,0,0,"
        f"100,100,1,0,3,{max(6, small // 3)},0,7,{int(w * .04)},{int(w * .04)},{int(h * .05)},1",
        f"Style: Mark,{fam},{small},&H60FFFFFF,&H60FFFFFF,&H90000000,&H00000000,1,0,0,0,"
        f"100,100,0,0,1,1,0,1,{int(w * .03)},{int(w * .03)},{int(h * .025)},1",
        f"Style: Head,{fam},{head_size},{ass_color(highlight)},&H00FFFFFF,&H00000000,&H90000000,1,0,0,0,"
        f"100,100,0,0,3,{max(6, head_size // 6)},0,8,{int(w * .08)},{int(w * .08)},{int(h * .09)},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    pop = r"{\fad(60,40)\fscx108\fscy108\t(0,140,\fscx100\fscy100)}"
    for c in cues:
        lines.append(f"Dialogue: 0,{_ts_ass(c.start)},{_ts_ass(c.end)},Sub,,0,0,0,,{pop}{_esc(c.text)}")
    for hl in headlines:
        lines.append(f"Dialogue: 1,{_ts_ass(hl.start)},{_ts_ass(hl.end)},Head,,0,0,0,,{{\\fad(200,200)}}{_esc(hl.text)}")
    end = total or max([c.end for c in cues + headlines] or [0])
    if lower_third and end:
        lines.append(f"Dialogue: 2,{_ts_ass(0.3)},{_ts_ass(end)},Lower,,0,0,0,,{{\\fad(300,300)}}{_esc(lower_third.upper())}")
    if watermark and end:
        lines.append(f"Dialogue: 3,{_ts_ass(0)},{_ts_ass(end)},Mark,,0,0,0,,{_esc(watermark)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_srt(path: Path, cues: list[Cue]) -> Path:
    out = []
    for i, c in enumerate(cues, 1):
        out += [str(i), f"{_ts_srt(c.start)} --> {_ts_srt(c.end)}", c.text, ""]
    path.write_text("\n".join(out), encoding="utf-8")
    return path
