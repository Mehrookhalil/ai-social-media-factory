"""Exercise library for the 3D mannequin: keyframe poses, anchoring and planted hands/feet.

Each exercise loops through its keyframes (A -> B -> A, or A -> B -> A -> C for alternating moves). The body is
placed every frame by an anchor joint (fixed x) and floor contacts (lowest contact touches the floor), and
planted limbs (hands on the floor in a push-up, feet in a bridge) are solved with two-bone IK so they never slide.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from . import mannequin as m

STAND = {"torso": 180, "head": 180, "ua_n": 4, "fa_n": 10, "ua_f": -3, "fa_f": 4, "th_n": 2, "sh_n": 0,
         "th_f": -2, "sh_f": -1, "ft_n": 90, "ft_f": 90}
FSTAND = {"torso": 180, "head": 180, "ua_l": -10, "fa_l": -6, "ua_r": 10, "fa_r": 6, "th_l": -4, "sh_l": -2,
          "th_r": 4, "sh_r": 2}


def P(base: dict, **kw) -> dict:
    out = dict(base)
    for k, v in kw.items():
        if k in ("ua", "fa", "th", "sh", "ft", "hd"):
            out[f"{k}_n"] = v
            out[f"{k}_f"] = v
        else:
            out[k] = v
    return out


def F(base: dict, **kw) -> dict:
    """Front-view pose; ua=30 means both arms 30 deg out (mirrored)."""
    out = dict(base)
    for k, v in kw.items():
        if k in ("ua", "fa", "th", "sh"):
            out[f"{k}_l"] = -v
            out[f"{k}_r"] = v
        else:
            out[k] = v
    return out


@dataclass
class Exercise:
    key: str
    name: str
    view: str                     # side | front
    keys: list                    # keyframe poses
    muscles: list
    anchor: str = "ankle_n"       # joint kept at a fixed x
    floor: list = field(default_factory=lambda: [("ankle_n", .035), ("toe_n", .012)])
    plant: list = field(default_factory=list)   # [("arm_n", bend)], [("leg_n", bend)] ...
    props: tuple = ()
    tempo: float = 2.0            # seconds per rep
    hold: bool = False            # isometric: breathe instead of reps
    bar: bool = False             # hangs from a bar at the anchor (pull-up)
    alternate: bool = False       # A -> B -> A -> C -> A

    def cycle(self) -> list:
        if self.alternate and len(self.keys) >= 3:
            return [self.keys[0], self.keys[1], self.keys[0], self.keys[2]]
        return [self.keys[0], self.keys[1]]


PLANK_TOP = P(STAND, torso=109.5, head=108, th=-70.5, sh=-70.5, ft=12, ua=0, fa=0, hd=90)
BACK = P(STAND, torso=90, head=92, ua=-90, fa=-90, hd=-90, th=-135, sh=12, ft=-80)  # lying, knees bent

EX: dict[str, Exercise] = {}


def _add(e: Exercise):
    EX[e.key] = e


_add(Exercise("push_up", "Push-Up", "side", [PLANK_TOP, P(PLANK_TOP, torso=97, head=95, th=-83, sh=-83, ft=6)],
              ["chest", "triceps", "shoulders"], anchor="toe_n", floor=[("toe_n", .012)],
              plant=[("arm_n", -1), ("arm_f", -1)], tempo=1.9))
_add(Exercise("pike_push_up", "Pike Push-Up", "side",
              [P(STAND, torso=53, head=43, th=-28, sh=-28, ft=10, ua=0, fa=0, hd=90),
               P(STAND, torso=40, head=28, th=-40, sh=-40, ft=10, ua=0, fa=0, hd=90)],
              ["shoulders", "triceps"], anchor="toe_n", floor=[("toe_n", .012)],
              plant=[("arm_n", -1), ("arm_f", -1)], tempo=2.0))
_add(Exercise("squat", "Squat", "side", [P(STAND, ua=82, fa=86, hd=86),
                                          P(STAND, torso=148, head=160, th=80, sh=-28, ua=95, fa=95, hd=95)],
              ["quads", "glutes"], tempo=2.2))
_add(Exercise("lunge", "Lunge", "side",
              [P(STAND, ua=6, fa=6, th_n=22, sh_n=0, th_f=-20, sh_f=-34, ft_f=20),
               P(STAND, ua=4, fa=4, th_n=78, sh_n=2, th_f=-12, sh_f=-76, ft_f=-2)],
              ["quads", "glutes", "hamstrings"], floor=[("ankle_n", .035), ("toe_f", .012)], tempo=2.2))
_add(Exercise("glute_bridge", "Glute Bridge", "side", [BACK, P(BACK, torso=67, head=80)],
              ["glutes", "hamstrings"], anchor="shoulder", floor=[("shoulder", .062)], plant=[("leg_n", -1), ("leg_f", -1)],
              tempo=2.0))
_add(Exercise("plank", "Plank", "side",
              [P(STAND, torso=101, head=100, th=-79, sh=-79, ft=8, ua=0, fa=90, hd=90),
               P(STAND, torso=102, head=101, th=-78, sh=-78, ft=8, ua=0, fa=90, hd=90)],
              ["abs", "shoulders"], anchor="toe_n", floor=[("toe_n", .012), ("elbow_n", .035)], tempo=3.0, hold=True))
_add(Exercise("mountain_climber", "Mountain Climber", "side",
              [PLANK_TOP, P(PLANK_TOP, th_n=100, sh_n=-68, ft_n=20), P(PLANK_TOP, th_f=100, sh_f=-68, ft_f=20)],
              ["abs", "shoulders", "quads"], anchor="wrist_n", floor=[("wrist_n", .024)],
              plant=[("arm_n", -1), ("arm_f", -1)], tempo=0.9, alternate=True))
_add(Exercise("crunch", "Crunch", "side", [P(BACK, ua=-105, fa=-105, hd=-105),
                                         P(BACK, torso=118, head=132, ua=-77, fa=-77, hd=-77)],
              ["abs"], anchor="hip", floor=[("hip", .07)], plant=[("leg_n", -1), ("leg_f", -1)], tempo=1.8))
_add(Exercise("leg_raise", "Leg Raise", "side",
              [P(BACK, th=-89, sh=-89, ft=-170), P(BACK, th=-178, sh=-178, ft=-260)],
              ["abs"], anchor="hip", floor=[("hip", .07), ("shoulder", .062)], tempo=2.4))
_add(Exercise("deadlift", "Romanian Deadlift", "side",
              [P(STAND, ua=0, fa=0, hd=0), P(STAND, torso=128, head=122, th=12, sh=-10, ua=0, fa=0, hd=0)],
              ["hamstrings", "glutes", "lower_back"], props=("dumbbell",), tempo=2.4))
_add(Exercise("bent_over_row", "Bent-Over Row", "side",
              [P(STAND, torso=128, head=122, th=16, sh=-12, ua=0, fa=0, hd=0),
               P(STAND, torso=128, head=122, th=16, sh=-12, ua=-62, fa=4, hd=4)],
              ["back", "biceps"], props=("dumbbell",), tempo=1.9))
_add(Exercise("bicep_curl", "Bicep Curl", "side", [P(STAND, ua=2, fa=4, hd=4), P(STAND, ua=10, fa=152, hd=152)],
              ["biceps", "forearms"], props=("dumbbell",), tempo=2.0))
_add(Exercise("tricep_extension", "Overhead Tricep Extension", "side",
              [P(STAND, ua=172, fa=176, hd=176), P(STAND, ua=168, fa=338, hd=338)],
              ["triceps"], props=("dumbbell",), tempo=2.0))
_add(Exercise("calf_raise", "Calf Raise", "side", [STAND, P(STAND, ft=40)], ["calves"], anchor="toe_n",
              floor=[("toe_n", .012), ("ankle_n", .035)], tempo=1.5))
_add(Exercise("pull_up", "Pull-Up", "side",
              [P(STAND, ua=178, fa=178, hd=178, th=-4, sh=-24, ft=40),
               P(STAND, ua=22, fa=166, hd=166, th=-4, sh=-28, ft=40)],
              ["back", "biceps"], anchor="hand_n", bar=True, tempo=2.4))
_add(Exercise("lateral_raise", "Lateral Raise", "front", [F(FSTAND, ua=10, fa=8), F(FSTAND, ua=86, fa=92)],
              ["shoulders"], anchor="hip", floor=[("ankle_l", .03), ("ankle_r", .03)], props=("dumbbell",), tempo=2.0))
_add(Exercise("shoulder_press", "Shoulder Press", "front", [F(FSTAND, ua=96, fa=176), F(FSTAND, ua=158, fa=178)],
              ["shoulders", "triceps"], anchor="hip", floor=[("ankle_l", .03), ("ankle_r", .03)], props=("dumbbell",),
              tempo=2.0))
_add(Exercise("jumping_jack", "Jumping Jacks", "front", [F(FSTAND, ua=12, fa=10, th=3, sh=2),
                                                          F(FSTAND, ua=158, fa=168, th=17, sh=14)],
              ["calves", "shoulders"], anchor="hip", floor=[("ankle_l", .03), ("ankle_r", .03)], tempo=0.85))
_add(Exercise("showcase", "", "front", [F(FSTAND, ua=14, fa=10), F(FSTAND, ua=15, fa=12, torso=180.6)],
              [], anchor="hip", floor=[("ankle_l", .03), ("ankle_r", .03)], tempo=3.2, hold=True))
_add(Exercise("flex", "", "front", [F(FSTAND, ua=94, fa=168), F(FSTAND, ua=98, fa=160)],
              ["biceps"], anchor="hip", floor=[("ankle_l", .03), ("ankle_r", .03)], tempo=2.6, hold=True))

# words in an exercise name -> library key (first match wins)
NAME_MAP = [
    (r"pike", "pike_push_up"), (r"mountain", "mountain_climber"), (r"push[\s-]?up|press[\s-]?up", "push_up"),
    (r"pull[\s-]?up|chin[\s-]?up|lat pull", "pull_up"), (r"jumping jack|star jump", "jumping_jack"),
    (r"lateral|side raise|lat raise", "lateral_raise"), (r"overhead press|shoulder press|military|arnold", "shoulder_press"),
    (r"tricep|skull|dip|kickback", "tricep_extension"), (r"curl", "bicep_curl"), (r"calf", "calf_raise"),
    (r"row|reverse fly|rear delt", "bent_over_row"), (r"deadlift|rdl|good morning|hinge", "deadlift"),
    (r"bridge|hip thrust", "glute_bridge"), (r"lunge|split squat|bulgarian|step[\s-]?up", "lunge"),
    (r"squat", "squat"), (r"leg raise|flutter|scissor", "leg_raise"), (r"crunch|sit[\s-]?up|bicycle", "crunch"),
    (r"plank|hollow", "plank"), (r"flex|pose|muscle", "flex"),
]


def resolve(key: str | None, name: str = "") -> str:
    k = (key or "").strip().lower().replace("-", "_").replace(" ", "_")
    if k in EX:
        return k
    text = f"{key or ''} {name or ''}".lower()
    for pat, target in NAME_MAP:
        if re.search(pat, text):
            return target
    return "showcase"


# ------------------------------------------------------------------------------------------ placement
def _ease(x: float) -> float:
    return x * x * (3 - 2 * x)


def pose_at(ex: Exercise, t: float) -> tuple[dict, int]:
    """Pose at time t (seconds into the scene) and how many full reps were completed."""
    cyc = ex.cycle()
    n = len(cyc)
    period = ex.tempo * (n / 2)
    ph = (t / period) % 1.0 if period > 0 else 0
    reps = int(t / period) if not ex.hold else 0
    if ex.hold:
        x = 0.5 - 0.5 * math.cos(2 * math.pi * ph)
        return m.lerp_pose(cyc[0], cyc[1], x), 0
    seg = ph * n
    i = int(seg) % n
    x = seg - int(seg)
    # move 75% of the segment, hold 25% at each end
    x = _ease(min(1.0, x / 0.75))
    return m.lerp_pose(cyc[i], cyc[(i + 1) % n], x), reps * (1 if not ex.alternate else 2)


def joints_for(ex: Exercise, pose: dict) -> m.Joints:
    return m.side_joints(pose) if ex.view == "side" else m.front_joints(pose)


def _shift(j: m.Joints, dx: float, dy: float) -> None:
    j.pts = {k: (p[0] + dx, p[1] + dy) for k, p in j.pts.items()}


def _place(ex: Exercise, j: m.Joints) -> None:
    """World coords: anchor at x=0, floor at y=0 (up is negative); bar exercises hang the anchor at y=0."""
    ax, ay = j.pts[ex.anchor]
    if ex.bar:
        _shift(j, -ax, -ay)
        return
    low = max(j.pts[name][1] + r for name, r in ex.floor)
    _shift(j, -ax, -low)


def _limb_ids(ex: Exercise, limb: str):
    kind, side = limb.split("_")
    if kind == "arm":
        root = "shoulder" if ex.view == "side" else f"shoulder_{side}"
        return root, f"wrist_{side}", ("ua", "fa"), (.17, .15)
    root = "hip" if ex.view == "side" else f"hipj_{side}"
    return root, f"ankle_{side}", ("th", "sh"), (.245, .245)


class Placer:
    """Places poses in world coords and keeps planted hands/feet where they were in the first keyframe."""

    def __init__(self, ex: Exercise):
        self.ex = ex
        self.targets = {}
        j0 = joints_for(ex, ex.keys[0])
        _place(ex, j0)
        for limb, _bend in ex.plant:
            _, end, _, _ = _limb_ids(ex, limb)
            x, y = j0.pts[end]
            if limb.startswith("arm"):
                y = -0.024  # wrist just above the floor, hand flat
            else:
                y = -0.035
            self.targets[limb] = (x, y)

    def place(self, pose: dict) -> m.Joints:
        ex = self.ex
        j = joints_for(ex, pose)
        _place(ex, j)
        if not ex.plant:
            return j
        for limb, bend in ex.plant:
            root, end, (a1n, a2n), (l1, l2) = _limb_ids(ex, limb)
            side = limb.split("_")[1]
            a1, a2 = m.ik2(j.pts[root], self.targets[limb], l1, l2, bend)
            pose = {**pose, f"{a1n}_{side}": a1, f"{a2n}_{side}": a2}
        j = joints_for(ex, pose)
        _place_keep(ex, j, self)
        return j


def _place_keep(ex: Exercise, j: m.Joints, placer: Placer) -> None:
    """After IK the floor contact may be a planted limb; keep the same anchor/floor rule but ignore drift."""
    ax, _ = j.pts[ex.anchor]
    low = max(j.pts[name][1] + r for name, r in ex.floor)
    _shift(j, -ax, -low)


def bounds(ex: Exercise, samples: int = 16) -> tuple[float, float, float, float]:
    """World-space bounding box of the whole rep (joints padded by body thickness)."""
    pl = Placer(ex)
    xs, ys = [], []
    period = ex.tempo * len(ex.cycle()) / 2
    for i in range(samples):
        j = pl.place(pose_at(ex, period * i / samples)[0])
        for p in j.pts.values():
            xs.append(p[0])
            ys.append(p[1])
    pad = .09
    return min(xs) - pad, min(ys) - pad * 1.2, max(xs) + pad, max(ys) + .02
