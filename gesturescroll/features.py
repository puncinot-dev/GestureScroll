"""HandFeatures from a RawHand: every measure the poses and gestures use, computed once per frame.

All geometry is in aspect-corrected 3D, (x*A, y, z*A) with A = W/H = 640/360: MediaPipe
normalises x by the width and y by the height, so angles in raw coordinates change with the
hand's tilt (audit 2026-12-13). Rotating the hand in the image plane leaves every angle and
every width-relative distance here unchanged.

Finger flexion is the total bend MCP+PIP+DIP in degrees: it lands each pose in the same place
in both recorded sessions, whether the user folds a finger at the knuckle or at the middle
joints (fist ~220-270, two_up ring/pinky ~170-190, open ~15-30).
"""
from __future__ import annotations

import math

from .types import HandFeatures, RawHand

ASPECT = 640 / 360
FINGERS = {"index": (5, 6, 7, 8), "middle": (9, 10, 11, 12), "ring": (13, 14, 15, 16), "pinky": (17, 18, 19, 20)}
WRIST = 0
_KNUCKLES = (5, 9, 13, 17)


def _p3(lm, aspect=ASPECT):
    return [(p[0] * aspect, p[1], (p[2] if len(p) > 2 else 0.0) * aspect) for p in lm]


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _norm(v):
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _angle(u, v):
    """Angle between two vectors in degrees (0 = same direction)."""
    nu, nv = _norm(u), _norm(v)
    if nu < 1e-12 or nv < 1e-12:
        return 0.0
    c = (u[0] * v[0] + u[1] * v[1] + u[2] * v[2]) / (nu * nv)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def _cross(u, v):
    return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])


def finger_flexion(p, finger):
    """(mcp, pip, dip) bend in degrees for one finger of aspect-corrected points p."""
    a, b, c, d = FINGERS[finger]
    mcp = _angle(_sub(p[a], p[WRIST]), _sub(p[b], p[a]))
    pip = _angle(_sub(p[b], p[a]), _sub(p[c], p[b]))
    dip = _angle(_sub(p[c], p[b]), _sub(p[d], p[c]))
    return mcp, pip, dip


def compute(raw: RawHand, aspect: float = ASPECT, model: bool = True) -> HandFeatures:
    """Every measure of one hand. model=False skips the HaGRID probabilities (probs = {})."""
    lm = raw.lm
    p = _p3(lm, aspect)
    parts = {f: finger_flexion(p, f) for f in FINGERS}
    flex = {f: sum(v) for f, v in parts.items()}

    width = _norm(_sub(p[17], p[5])) or 1e-6
    center = (sum(p[i][0] for i in _KNUCKLES) / 4.0, sum(p[i][1] for i in _KNUCKLES) / 4.0)

    bones = _norm(_sub(p[2], p[1])) + _norm(_sub(p[3], p[2])) + _norm(_sub(p[4], p[3]))
    thumb_ext = _norm(_sub(p[4], p[1])) / bones if bones > 1e-12 else 0.0
    thumb_out = _norm(_sub(p[4], p[10])) / width
    dx, dy = p[4][0] - p[2][0], p[4][1] - p[2][1]
    n2 = math.hypot(dx, dy)
    thumb_dir = (dx / n2, dy / n2) if n2 > 1e-12 else (0.0, 0.0)

    # palm normal from the knuckle row (5->17) and the palm axis (0->9); for a right hand in the
    # mirrored frame its z is negative when the palm faces the webcam (MediaPipe z grows away
    # from the camera), so facing = -n_z; a left hand is the mirror image.
    n = _cross(_sub(p[17], p[5]), _sub(p[9], p[WRIST]))
    nn = _norm(n)
    facing = (-n[2] / nn) if nn > 1e-12 else 0.0
    if raw.label == "Left":
        facing = -facing

    probs = {}
    if model:
        from .posemodel import probs as model_probs
        probs = model_probs(lm)

    return HandFeatures(raw=raw, flex=flex, flex_parts=parts, thumb_ext=thumb_ext, thumb_out=thumb_out,
                        thumb_dir=thumb_dir, width=width, center=center,
                        pinch=_norm(_sub(p[4], p[8])) / width, wrist_y=float(lm[WRIST][1]),
                        facing=facing, probs=probs)


def compute_all(hands, aspect: float = ASPECT, model: bool = True) -> list:
    return [compute(h, aspect, model) for h in hands]


def select_primary(hands: list, wanted: str = "right", prev_track_id: int = 0):
    """The hand the gestures follow: the wanted label ("right"/"left"; "any" = every hand),
    preferring the one that continues the previous primary's track, then the larger hand
    (knuckle width), then the handedness score. hands: [HandFeatures]. None if no match."""
    if not hands:
        return None
    if wanted == "any":
        pool = list(hands)
    else:
        pool = [h for h in hands if h.raw.label.lower() == wanted.lower()]
    if not pool:
        return None
    if prev_track_id:
        same = [h for h in pool if h.raw.track_id == prev_track_id]
        if same:
            return same[0]
    return max(pool, key=lambda h: (h.width, h.raw.score))
