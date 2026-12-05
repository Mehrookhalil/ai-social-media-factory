"""Build backend/app/assets/icons/doodle_icons.json.gz from the Tabler Icons npm package (MIT).

The doodle renderer draws icons stroke by stroke, so each icon is stored as polylines (outline strokes)
plus optional filled polygons (from Tabler's "filled" variant, used as the colour layer).
Coordinates are in a 0..240 grid (Tabler's 24x24 viewBox x10), rounded to integers.

Usage (one-off, needs `pip install svg.path`):
    curl -sL https://registry.npmjs.org/@tabler/icons/-/icons-3.55.0.tgz | tar xz -C /tmp/tabler
    python scripts/build_doodle_icons.py /tmp/tabler/package
"""
from __future__ import annotations

import gzip
import json
import math
import sys
from pathlib import Path

from svg.path import Close, Move, parse_path

STEP = 0.35      # sampling step in viewBox units
TOL = 0.06       # Ramer-Douglas-Peucker tolerance


def rdp(pts, tol):
    if len(pts) < 3:
        return pts
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    dx, dy = x1 - x0, y1 - y0
    norm = math.hypot(dx, dy)
    best, idx = -1.0, 0
    for i in range(1, len(pts) - 1):
        px, py = pts[i]
        d = abs(dy * px - dx * py + x1 * y0 - y1 * x0) / norm if norm else math.hypot(px - x0, py - y0)
        if d > best:
            best, idx = d, i
    if best <= tol:
        return [pts[0], pts[-1]]
    return rdp(pts[: idx + 1], tol)[:-1] + rdp(pts[idx:], tol)


def path_polylines(d: str) -> list[list[tuple[float, float]]]:
    out, cur = [], []
    for seg in parse_path(d):
        if isinstance(seg, Move):
            if len(cur) > 1:
                out.append(cur)
            cur = [(seg.end.real, seg.end.imag)]
            continue
        length = seg.length() if not isinstance(seg, Close) else abs(seg.end - seg.start)
        n = max(1, math.ceil(length / STEP))
        for k in range(1, n + 1):
            p = seg.point(k / n)
            cur.append((p.real, p.imag))
    if len(cur) > 1:
        out.append(cur)
    return out


def node_to_d(tag: str, a: dict) -> str | None:
    f = lambda k, dflt=0.0: float(a.get(k, dflt))  # noqa: E731
    if tag == "path":
        return a["d"]
    if tag == "line":
        return f"M{f('x1')} {f('y1')}L{f('x2')} {f('y2')}"
    if tag in ("polyline", "polygon"):
        nums = a["points"].replace(",", " ").split()
        pts = [f"{nums[i]} {nums[i + 1]}" for i in range(0, len(nums) - 1, 2)]
        return "M" + "L".join(pts) + ("Z" if tag == "polygon" else "")
    if tag in ("circle", "ellipse"):
        cx, cy = f("cx"), f("cy")
        rx = f("r") if tag == "circle" else f("rx")
        ry = f("r") if tag == "circle" else f("ry")
        return (f"M{cx - rx} {cy}A{rx} {ry} 0 1 0 {cx + rx} {cy}A{rx} {ry} 0 1 0 {cx - rx} {cy}Z")
    if tag == "rect":
        x, y, w, h = f("x"), f("y"), f("width"), f("height")
        r = min(f("rx", a.get("ry", 0)), w / 2, h / 2)
        if r <= 0:
            return f"M{x} {y}H{x + w}V{y + h}H{x}Z"
        return (f"M{x + r} {y}H{x + w - r}A{r} {r} 0 0 1 {x + w} {y + r}V{y + h - r}"
                f"A{r} {r} 0 0 1 {x + w - r} {y + h}H{x + r}A{r} {r} 0 0 1 {x} {y + h - r}V{y + r}"
                f"A{r} {r} 0 0 1 {x + r} {y}Z")
    return None


def encode(polys) -> list[list[int]]:
    res = []
    for p in polys:
        p = rdp(p, TOL)
        flat = []
        for x, y in p:
            flat += [round(x * 10), round(y * 10)]
        if len(flat) >= 4:
            res.append(flat)
    return res


def convert(nodes) -> list[list[int]]:
    polys = []
    for tag, attrs in nodes:
        d = node_to_d(tag, attrs)
        if d and "M0 0h24v24H0z" not in d.replace(" ", ""):
            polys += path_polylines(d)
    return encode(polys)


def main(pkg: Path, out: Path) -> None:
    outline = json.loads((pkg / "tabler-nodes-outline.json").read_text())
    filled = json.loads((pkg / "tabler-nodes-filled.json").read_text())
    meta = json.loads((pkg / "icons.json").read_text())
    version = json.loads((pkg / "package.json").read_text())["version"]
    icons = {}
    for name, nodes in outline.items():
        m = meta.get(name, {})
        entry = {"s": convert(nodes), "k": " ".join(str(t) for t in m.get("tags", [])), "c": m.get("category", "")}
        if name in filled:
            entry["f"] = convert(filled[name])
        if entry["s"]:
            icons[name] = entry
    out.parent.mkdir(parents=True, exist_ok=True)
    data = {"source": f"Tabler Icons {version} (MIT) https://tabler.io/icons", "grid": 240, "icons": icons}
    with gzip.open(out, "wt", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    print(f"{len(icons)} icons -> {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    main(Path(sys.argv[1]), root / "backend" / "app" / "assets" / "icons" / "doodle_icons.json.gz")
