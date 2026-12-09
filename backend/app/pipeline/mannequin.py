"""A faceless 3D-look training mannequin drawn with Pillow + NumPy (no GPU, no paid tools).

The figure is a cut-out puppet: every body part is a pre-shaded sprite (cylinder lighting, muscle plates
with relief, a glowing orange plate for the muscles being trained). Each frame the parts are rotated to the
pose's joint angles and composited, so the mannequin can really perform the exercise rep by rep.

Angles are absolute, in degrees, measured from "straight down" and positive towards the front (screen
right). In the side view the mannequin faces right; in the front view it faces the camera.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SKIN = np.array([226, 229, 236], dtype=np.float32)     # pearl grey
SHADOW = np.array([58, 63, 78], dtype=np.float32)
MUSCLE = np.array([255, 104, 28], dtype=np.float32)     # trained muscle
MUSCLE_DEEP = np.array([168, 34, 10], dtype=np.float32)
SS = 2  # supersampling of part sprites

# muscle groups the script may name -> plates on the body
GROUPS = ("chest", "shoulders", "biceps", "triceps", "forearms", "abs", "obliques", "back", "lower_back",
          "traps", "glutes", "quads", "hamstrings", "calves")
ALIASES = {"pecs": "chest", "pectorals": "chest", "delts": "shoulders", "deltoids": "shoulders",
           "shoulder": "shoulders", "rear delts": "shoulders", "side delts": "shoulders", "arms": "biceps",
           "bicep": "biceps", "tricep": "triceps", "core": "abs", "abdominals": "abs", "stomach": "abs",
           "belly": "abs", "six pack": "abs", "lats": "back", "upper back": "back", "lat": "back",
           "lower back": "lower_back", "trapezius": "traps", "glute": "glutes", "butt": "glutes", "hips": "glutes",
           "quadriceps": "quads", "thighs": "quads", "legs": "quads", "hamstring": "hamstrings", "calf": "calves",
           "oblique": "obliques", "waist": "obliques", "forearm": "forearms", "grip": "forearms"}


def norm_muscles(items) -> list[str]:
    out = []
    for m in items or []:
        k = str(m).strip().lower().replace("-", " ")
        k = ALIASES.get(k, k).replace(" ", "_")
        if k in GROUPS and k not in out:
            out.append(k)
    return out


# ----------------------------------------------------------------------------------------- part sprites
@dataclass(frozen=True)
class Part:
    length: float                       # joint to joint, model units (standing height ~1.0)
    prof: tuple                         # ((t, up_half_width, down_half_width), ...) along the axis
    cap0: float
    cap1: float
    plates: tuple = ()                  # ((group, t_centre, v_centre, t_radius, v_radius), ...)


# Side view, facing right. Sprite x runs along the part; sprite +y is the "down" side of the profile.
# Torso points up when standing, so its +y side is the chest. Limbs point down, so their -y side is the front.
SIDE_PARTS = {
    "torso": Part(0.33, ((0, .080, .060), (.14, .084, .056), (.32, .062, .054), (.52, .064, .062), (.70, .070, .078),
                         (.86, .072, .070), (1.0, .046, .040)), .055, .02,
                  (("glutes", .06, -.5, .16, .5), ("lower_back", .36, -.55, .13, .35), ("back", .68, -.5, .2, .45),
                   ("traps", .95, -.4, .08, .45), ("abs", .40, .55, .2, .38), ("obliques", .44, .05, .15, .33),
                   ("chest", .77, .48, .13, .5))),
    "head": Part(.10, ((0, .036, .042), (.3, .056, .060), (.62, .062, .058), (.88, .056, .050), (1, .050, .044)),
                 .018, .05),
    "neck": Part(.05, ((0, .032, .032), (1, .030, .030)), .02, .02, (("traps", .2, -.5, .5, .5),)),
    "uarm": Part(.17, ((0, .040, .040), (.25, .038, .040), (.6, .034, .034), (1, .026, .028)), .038, .026,
                 (("shoulders", .08, 0, .26, .95), ("biceps", .58, -.45, .3, .55), ("triceps", .52, .45, .32, .55))),
    "farm": Part(.15, ((0, .030, .030), (.3, .031, .029), (1, .021, .021)), .024, .02,
                 (("forearms", .3, 0, .36, .8),)),
    "hand": Part(.045, ((0, .022, .022), (.6, .026, .024), (1, .02, .02)), .012, .018),
    "thigh": Part(.245, ((0, .062, .060), (.35, .056, .054), (.8, .044, .040), (1, .038, .036)), .05, .036,
                  (("quads", .48, -.42, .4, .55), ("hamstrings", .5, .45, .38, .55))),
    "shin": Part(.245, ((0, .040, .044), (.25, .036, .048), (.7, .028, .030), (1, .022, .024)), .034, .024,
                 (("calves", .3, .45, .26, .55),)),
    "foot": Part(.075, ((0, .026, .022), (.5, .02, .018), (1, .013, .012)), .02, .012),
}

# Front view: the figure faces the camera; plates sit on the visible face.
FRONT_PARTS = {
    "torso": Part(0.33, ((0, .070, .070), (.12, .094, .094), (.34, .084, .084), (.6, .108, .108), (.84, .128, .128),
                         (1.0, .062, .062)), .07, .02,
                  (("chest", .79, -.42, .11, .44), ("chest", .79, .42, .11, .44),
                   ("abs", .615, -.2, .06, .2), ("abs", .615, .2, .06, .2), ("abs", .49, -.2, .06, .2),
                   ("abs", .49, .2, .06, .2), ("abs", .365, -.19, .06, .19), ("abs", .365, .19, .06, .19),
                   ("obliques", .43, -.72, .15, .2), ("obliques", .43, .72, .15, .2),
                   ("traps", .97, -.55, .06, .3), ("traps", .97, .55, .06, .3))),
    "head": Part(.10, ((0, .036, .036), (.35, .050, .050), (.7, .055, .055), (1, .046, .046)), .018, .05),
    "neck": Part(.05, ((0, .036, .036), (1, .034, .034)), .02, .02),
    "uarm": Part(.17, ((0, .044, .044), (.3, .038, .038), (1, .028, .028)), .042, .026,
                 (("shoulders", .06, 0, .26, .95), ("biceps", .56, 0, .3, .62))),
    "farm": Part(.15, ((0, .031, .031), (.3, .032, .032), (1, .021, .021)), .024, .02, (("forearms", .3, 0, .36, .8),)),
    "hand": Part(.045, ((0, .021, .021), (.6, .025, .025), (1, .019, .019)), .012, .018),
    "thigh": Part(.245, ((0, .064, .064), (.35, .058, .058), (.8, .045, .045), (1, .038, .038)), .04, .036,
                  (("quads", .5, 0, .42, .7),)),
    "shin": Part(.245, ((0, .040, .040), (.25, .042, .042), (.7, .029, .029), (1, .022, .022)), .034, .024,
                 (("calves", .3, -.55, .24, .4), ("calves", .3, .55, .24, .4))),
    "foot": Part(.05, ((0, .024, .024), (1, .02, .02)), .02, .02),
}


def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


BULK = {"uarm": 1.14, "farm": 1.1, "thigh": 1.1, "shin": 1.08}


def build_sprite(part: Part, scale: float, hi: frozenset, dim: float = 1.0, bulk: float = 1.0) -> tuple[Image.Image, tuple[float, float]]:
    """Shaded RGBA sprite of one part along +x, and the pixel position of its start joint."""
    s = scale * SS
    if bulk != 1.0:
        part = Part(part.length, tuple((t, u * bulk, d * bulk) for t, u, d in part.prof), part.cap0 * bulk,
                    part.cap1 * bulk, part.plates)
    maxw = max(max(p[1], p[2]) for p in part.prof)
    glow = 0.06 if hi else 0.0
    x0, x1 = -part.cap0 - glow, part.length + part.cap1 + glow
    y0, y1 = -maxw - glow, maxw + glow
    W, H = max(4, int((x1 - x0) * s)), max(4, int((y1 - y0) * s))
    xs = x0 + (np.arange(W) + .5) / s
    ys = y0 + (np.arange(H) + .5) / s
    X, Y = np.meshgrid(xs, ys)
    L = part.length
    t = np.clip(X / L, 0, 1)
    tp = np.array([p[0] for p in part.prof])
    up = np.interp(t, tp, [p[1] for p in part.prof])
    dn = np.interp(t, tp, [p[2] for p in part.prof])
    f = np.ones_like(X)
    m0 = X < 0
    f[m0] = np.sqrt(np.clip(1 - (X[m0] / part.cap0) ** 2, 0, 1))
    m1 = X > L
    f[m1] = np.sqrt(np.clip(1 - ((X[m1] - L) / part.cap1) ** 2, 0, 1))
    top, bot = -up * f, dn * f
    centre = (top + bot) / 2
    half = np.maximum((bot - top) / 2, 1e-6)
    v = (Y - centre) / half
    inside = (np.abs(v) <= 1) & (f > 0)
    # soft edge for anti-aliasing (in supersampled pixels)
    edge_px = (1 - np.abs(v)) * half * s
    alpha = np.clip(edge_px, 0, 1) * inside
    z = np.sqrt(np.clip(1 - v ** 2, 0, 1)) * np.sqrt(np.clip(f, 0, 1))
    light = 0.30 + 0.62 * z + 0.20 * np.exp(-((v + 0.42) / 0.26) ** 2) * z
    col = SHADOW[None, None] + (SKIN - SHADOW)[None, None] * np.clip(light, 0, 1.15)[..., None]
    hot = np.zeros_like(X)
    for (g, tc, vc, rt, rv) in part.plates:
        pd = ((t - tc) / rt) ** 2 + ((v - vc) / rv) ** 2
        inp = (pd < 1) & inside
        if not inp.any():
            continue
        zp = np.sqrt(np.clip(1 - pd, 0, 1))
        relief = 0.90 + 0.14 * zp - 0.10 * _smoothstep(0.78, 1.0, pd)
        col[inp] *= relief[inp][..., None]
        if g in hi:
            k = _smoothstep(1.0, 0.7, pd) * inside
            fib = 0.92 + 0.08 * np.sin((X * 0.6 + Y) * s * 0.55)
            mus = MUSCLE_DEEP + (MUSCLE - MUSCLE_DEEP) * np.clip(0.25 + 0.85 * z * (0.6 + 0.4 * zp), 0, 1.1)[..., None]
            mus = mus * fib[..., None] + 60 * np.exp(-((v + 0.35) / 0.2) ** 2)[..., None] * zp[..., None]
            col = col * (1 - k[..., None]) + mus * k[..., None]
            hot = np.maximum(hot, k)
    col = np.clip(col * dim, 0, 255)
    rgba = np.dstack([col, alpha[..., None] * 255]).astype(np.uint8)
    img = Image.fromarray(rgba, "RGBA")
    if hot.any():
        gl = Image.fromarray((np.clip(hot, 0, 1) * 255).astype(np.uint8), "L").filter(
            ImageFilter.GaussianBlur(max(2, int(0.022 * s))))
        glow_img = Image.new("RGBA", img.size, (255, 120, 40, 0))
        glow_img.putalpha(gl.point(lambda p: int(p * 0.85)))
        glow_img.alpha_composite(img)
        img = glow_img
    img = img.resize((max(2, W // SS), max(2, H // SS)), Image.LANCZOS)
    return img, (-x0 * scale, -y0 * scale)


class Sprites:
    """Pre-shaded parts at one scale, with a cache of rotated copies (angles repeat every rep)."""

    def __init__(self, view: str, scale: float, hi: list[str]):
        parts = SIDE_PARTS if view == "side" else FRONT_PARTS
        hiset = frozenset(hi)
        self.view = view
        self.base = {}
        for name, p in parts.items():
            b = BULK.get(name, 1.0)
            self.base[(name, False)] = build_sprite(p, scale, hiset, bulk=b)
            if view == "side" and name not in ("torso", "head", "neck"):
                self.base[(name, True)] = build_sprite(p, scale, hiset, dim=0.74, bulk=b)  # far-side limb
        self.cache: dict = {}

    def rotated(self, name: str, far: bool, angle_deg: float) -> tuple[Image.Image, tuple[int, int]]:
        q = int(round(angle_deg * 2)) % 720  # half-degree steps
        key = (name, far, q)
        hit = self.cache.get(key)
        if hit:
            return hit
        img, (px, py) = self.base[(name, far)]
        # square canvas centred on the pivot, rotate, crop
        r = int(math.ceil(max(math.hypot(px, py), math.hypot(img.width - px, py), math.hypot(px, img.height - py),
                              math.hypot(img.width - px, img.height - py)))) + 2
        canvas = Image.new("RGBA", (2 * r, 2 * r), (0, 0, 0, 0))
        canvas.paste(img, (int(round(r - px)), int(round(r - py))))
        theta = q / 2 - 90  # sprite +x -> direction of the absolute angle
        rot = canvas.rotate(theta, resample=Image.BICUBIC)
        bb = rot.getbbox() or (0, 0, 1, 1)
        out = (rot.crop(bb), (r - bb[0], r - bb[1]))
        if len(self.cache) > 2500:
            self.cache.clear()
        self.cache[key] = out
        return out


# ----------------------------------------------------------------------------------------- skeleton
def dirv(a: float) -> tuple[float, float]:
    r = math.radians(a)
    return math.sin(r), math.cos(r)


def add(p, a, length):
    d = dirv(a)
    return p[0] + d[0] * length, p[1] + d[1] * length


def ang(p, q) -> float:
    return math.degrees(math.atan2(q[0] - p[0], q[1] - p[1]))


def ik2(root, target, l1, l2, bend: int) -> tuple[float, float]:
    """Two-bone IK: angles of the upper and lower bone from root towards target. bend=+1/-1 picks the side."""
    dx, dy = target[0] - root[0], target[1] - root[1]
    d = max(1e-6, min(math.hypot(dx, dy), l1 + l2 - 1e-4))
    base = ang(root, target)
    cos_a = max(-1, min(1, (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d)))
    a1 = base + bend * math.degrees(math.acos(cos_a))
    e = add(root, a1, l1)
    return a1, ang(e, target)


Pose = dict  # joint-angle dict


@dataclass
class Joints:
    pts: dict = field(default_factory=dict)
    angles: dict = field(default_factory=dict)


def side_joints(p: Pose) -> Joints:
    j = Joints(angles=dict(p))
    P = (0.0, 0.0)
    pts = {"hip": P}
    pts["shoulder"] = add(P, p["torso"], .285)
    pts["neck"] = add(P, p["torso"], .33)
    pts["head"] = add(pts["neck"], p.get("head", p["torso"]), .045)
    for side in ("n", "f"):
        e = add(pts["shoulder"], p[f"ua_{side}"], .17)
        w = add(e, p[f"fa_{side}"], .15)
        k = add(P, p[f"th_{side}"], .245)
        a = add(k, p[f"sh_{side}"], .245)
        pts.update({f"elbow_{side}": e, f"wrist_{side}": w, f"knee_{side}": k, f"ankle_{side}": a,
                    f"hand_{side}": add(w, p.get(f"hd_{side}", p[f"fa_{side}"]), .04),
                    f"toe_{side}": add(a, p.get(f"ft_{side}", 90), .075)})
    j.pts = pts
    return j


def front_joints(p: Pose) -> Joints:
    j = Joints(angles=dict(p))
    P = (0.0, 0.0)
    t = p.get("torso", 180)
    pts = {"hip": P, "neck": add(P, t, .33)}
    pts["head"] = add(pts["neck"], p.get("head", t), .045)
    sc = add(P, t, .27)
    for side, sgn in (("l", -1), ("r", 1)):
        perp = t - 90 * sgn  # l: t+90 (screen left when upright), r: t-90
        sh = add(sc, perp, .118)
        hp = add(P, perp, .062)
        e = add(sh, p[f"ua_{side}"], .17)
        w = add(e, p[f"fa_{side}"], .15)
        k = add(hp, p[f"th_{side}"], .245)
        a = add(k, p[f"sh_{side}"], .245)
        pts.update({f"shoulder_{side}": sh, f"hipj_{side}": hp, f"elbow_{side}": e, f"wrist_{side}": w,
                    f"knee_{side}": k, f"ankle_{side}": a, f"hand_{side}": add(w, p[f"fa_{side}"], .04),
                    f"toe_{side}": add(a, p[f"sh_{side}"], .05)})
    j.pts = pts
    return j


def lerp_pose(a: Pose, b: Pose, x: float) -> Pose:
    out = {}
    for k in a:
        va, vb = a[k], b.get(k, a[k])
        out[k] = va + (vb - va) * x
    return out


# ----------------------------------------------------------------------------------------- drawing
def _paste(frame: Image.Image, spr: Sprites, name: str, far: bool, at, angle: float, scale: float, origin) -> None:
    img, (px, py) = spr.rotated(name, far, angle)
    x = int(round(origin[0] + at[0] * scale - px))
    y = int(round(origin[1] + at[1] * scale - py))
    frame.alpha_composite(img, (x, y)) if 0 <= x and 0 <= y and x + img.width <= frame.width and \
        y + img.height <= frame.height else _paste_clipped(frame, img, x, y)


def _paste_clipped(frame, img, x, y):
    tmp = Image.new("RGBA", frame.size, (0, 0, 0, 0))
    tmp.paste(img, (x, y))
    frame.alpha_composite(tmp)


def draw_dumbbell(d: ImageDraw.ImageDraw, c, r, far=False):
    col = (44, 46, 54) if not far else (34, 36, 42)
    d.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), fill=col, outline=(92, 96, 110), width=max(2, int(r * .12)))
    d.ellipse((c[0] - r * .35, c[1] - r * .35, c[0] + r * .35, c[1] + r * .35), fill=(120, 124, 138))


def draw_figure(frame: Image.Image, spr: Sprites, j: Joints, scale: float, origin, props: tuple = ()) -> None:
    a = j.angles
    P = j.pts
    d = ImageDraw.Draw(frame)
    if spr.view == "side":
        def limb_set(side, far):
            _paste(frame, spr, "thigh", far, P["hip"], a[f"th_{side}"], scale, origin)
            _paste(frame, spr, "foot", far, P[f"ankle_{side}"], a.get(f"ft_{side}", 90), scale, origin)
            _paste(frame, spr, "shin", far, P[f"knee_{side}"], a[f"sh_{side}"], scale, origin)

        def arm_set(side, far):
            _paste(frame, spr, "uarm", far, P["shoulder"], a[f"ua_{side}"], scale, origin)
            _paste(frame, spr, "farm", far, P[f"elbow_{side}"], a[f"fa_{side}"], scale, origin)
            _paste(frame, spr, "hand", far, P[f"wrist_{side}"], a.get(f"hd_{side}", a[f"fa_{side}"]), scale, origin)
            if "dumbbell" in props:
                h = P[f"hand_{side}"]
                draw_dumbbell(d, (origin[0] + h[0] * scale, origin[1] + h[1] * scale), .052 * scale, far)

        off = (-.014, -.010)  # far-side limbs: slightly shifted and darker, for depth
        far_origin = (origin[0] + off[0] * scale, origin[1] + off[1] * scale)
        _paste(frame, spr, "uarm", True, P["shoulder"], a["ua_f"], scale, far_origin)
        _paste(frame, spr, "farm", True, P["elbow_f"], a["fa_f"], scale, far_origin)
        _paste(frame, spr, "hand", True, P["wrist_f"], a.get("hd_f", a["fa_f"]), scale, far_origin)
        if "dumbbell" in props:
            h = P["hand_f"]
            draw_dumbbell(d, (far_origin[0] + h[0] * scale, far_origin[1] + h[1] * scale), .052 * scale, True)
        _paste(frame, spr, "thigh", True, P["hip"], a["th_f"], scale, far_origin)
        _paste(frame, spr, "foot", True, P["ankle_f"], a.get("ft_f", 90), scale, far_origin)
        _paste(frame, spr, "shin", True, P["knee_f"], a["sh_f"], scale, far_origin)
        _paste(frame, spr, "neck", False, add(P["neck"], a["torso"], -.02), a.get("head", a["torso"]), scale, origin)
        _paste(frame, spr, "head", False, P["head"], a.get("head", a["torso"]), scale, origin)
        _paste(frame, spr, "torso", False, P["hip"], a["torso"], scale, origin)
        limb_set("n", False)
        arm_set("n", False)
    else:
        for side in ("l", "r"):
            _paste(frame, spr, "foot", False, P[f"ankle_{side}"], a[f"sh_{side}"], scale, origin)
            _paste(frame, spr, "shin", False, P[f"knee_{side}"], a[f"sh_{side}"], scale, origin)
            _paste(frame, spr, "thigh", False, P[f"hipj_{side}"], a[f"th_{side}"], scale, origin)
        _paste(frame, spr, "neck", False, add(P["neck"], a.get("torso", 180), -.02), a.get("head", a.get("torso", 180)),
               scale, origin)
        _paste(frame, spr, "torso", False, P["hip"], a.get("torso", 180), scale, origin)
        _paste(frame, spr, "head", False, P["head"], a.get("head", a.get("torso", 180)), scale, origin)
        for side in ("l", "r"):
            _paste(frame, spr, "uarm", False, P[f"shoulder_{side}"], a[f"ua_{side}"], scale, origin)
            _paste(frame, spr, "farm", False, P[f"elbow_{side}"], a[f"fa_{side}"], scale, origin)
            _paste(frame, spr, "hand", False, P[f"wrist_{side}"], a[f"fa_{side}"], scale, origin)
            if "dumbbell" in props:
                h = P[f"hand_{side}"]
                c = (origin[0] + h[0] * scale, origin[1] + h[1] * scale)
                r = .05 * scale
                d.rounded_rectangle((c[0] - r * 1.5, c[1] - r * .9, c[0] + r * 1.5, c[1] + r * .9), radius=r * .3,
                                    fill=(44, 46, 54), outline=(92, 96, 110), width=max(2, int(r * .1)))
