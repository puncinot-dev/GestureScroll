"""Synthetic MediaPipe-style hands (21 points) for tests."""
import math

_BASES = {"index": (0.44, 5), "middle": (0.48, 9), "ring": (0.52, 13), "pinky": (0.56, 17)}
SEG = 0.05


def make_hand(index, middle, ring, pinky, spread=0.0):
    curls = {"index": index, "middle": middle, "ring": ring, "pinky": pinky}
    tilt = {"index": -spread * 40.0, "middle": spread * 40.0, "ring": 0.0, "pinky": 0.0}
    pts = [None] * 21
    pts[0] = (0.48, 0.80, 0.0)
    for name, (x, i) in _BASES.items():
        p = (x, 0.60)
        # straight finger continues the wrist -> knuckle line, so knuckle bend == curl
        heading = math.atan2(p[1] - pts[0][1], p[0] - pts[0][0]) + math.radians(tilt[name])
        pts[i] = (p[0], p[1], 0.0)
        for k in range(1, 4):
            if k == 1:  # bend at the knuckle (MCP): ~curl in knuckle units (x90 deg)
                heading += math.radians(curls[name] * 90.0)
            else:       # bend at PIP and DIP
                heading += math.radians(curls[name] * 100.0)
            p = (p[0] + SEG * math.cos(heading), p[1] + SEG * math.sin(heading))
            pts[i + k] = (p[0], p[1], 0.0)
    for j in range(1, 5):  # thumb, unused, tucked near the palm
        pts[j] = (0.40, 0.75 - 0.02 * j, 0.0)
    return pts


def shift(lm, dx, dy):
    return [(x + dx, y + dy, z) for x, y, z in lm]


def open_hand(dx=0.0, dy=0.0):
    return shift(make_hand(0.0, 0.0, 0.0, 0.0), dx, dy)


def pinch_hand(dx=0.0, dy=0.0):
    """Index bent a little toward the thumb, thumb tip on the index tip, other fingers open."""
    lm = make_hand(0.3, 0.0, 0.0, 0.0)
    lm[4] = (lm[8][0] + 0.005, lm[8][1] + 0.005, 0.0)
    return shift(lm, dx, dy)


# --- v2: realistic 3D hands ---------------------------------------------------------------
# Built in a local frame of the right hand, palm towards the webcam, fingers up, in the
# mirrored image (index on the left, as in the user's recordings): x right, y down, z away from
# the camera, unit = knuckle-row width. Fingers flex towards the camera. The hand is then
# scaled, rolled in the image plane and returned as MediaPipe-normalised landmarks
# (x / aspect, y, z / aspect), so the aspect-corrected geometry sees the true 3D shape.

A16_9 = 640 / 360
_MCP = {"index": (-0.5, 0.0), "middle": (-0.17, -0.05), "ring": (0.17, 0.0), "pinky": (0.5, 0.1)}
_BONES = {"index": (0.45, 0.27, 0.20), "middle": (0.50, 0.30, 0.22), "ring": (0.47, 0.28, 0.20),
          "pinky": (0.37, 0.22, 0.18)}
_IDX = {"index": 5, "middle": 9, "ring": 13, "pinky": 17}
_WRIST = (0.0, 1.2, 0.0)
_CMC = (-0.42, 0.85, -0.05)

# (MCP, PIP, DIP) bends in degrees per finger
FLEX = {
    "open": {f: (3, 6, 4) for f in _IDX},
    "fist": {"index": (80, 95, 45), "middle": (90, 100, 55), "ring": (95, 100, 60), "pinky": (95, 100, 60)},
    "two_up": {"index": (8, 15, 8), "middle": (10, 20, 12), "ring": (80, 85, 20), "pinky": (80, 85, 22)},
    "hook": {"index": (60, 30, 10), "middle": (65, 30, 10), "ring": (80, 85, 15), "pinky": (80, 85, 15)},
    "reading": {"index": (45, 40, 15), "middle": (50, 45, 20), "ring": (70, 70, 20), "pinky": (70, 65, 20)},
    "pinch": {"index": (35, 40, 20), "middle": (5, 8, 5), "ring": (5, 8, 5), "pinky": (5, 8, 5)},
}


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v)


def _add(a, b, k=1.0):
    return tuple(x + k * y for x, y in zip(a, b))


def _local_hand(flex, thumb="side", thumb_dir=(-1.0, -0.25, -0.15)):
    pts = [None] * 21
    pts[0] = _WRIST
    toward = (0.0, 0.0, -1.0)
    for f, (x, y) in _MCP.items():
        mcp = (x, y, 0.0)
        i = _IDX[f]
        pts[i] = mcp
        d = _unit(_add(mcp, _WRIST, -1.0))   # straight finger continues the wrist -> knuckle line
        angle, p = 0.0, mcp
        for k, (bend, length) in enumerate(zip(flex[f], _BONES[f])):
            angle += math.radians(bend)
            seg = tuple(math.cos(angle) * a + math.sin(angle) * b for a, b in zip(d, toward))
            p = _add(p, seg, length)
            pts[i + 1 + k] = p
    pts[1] = _CMC
    if thumb == "tucked":           # across the folded fingers, tip in front of the middle PIP
        tip = _add(pts[10], (-0.05, 0.12, -0.18))
        pts[2] = _add(_CMC, (-0.12, -0.30, -0.15))
        pts[3] = _add(pts[2], _add(tip, pts[2], -1.0), 0.55)
        pts[3] = _add(pts[3], (-0.05, 0.0, -0.05))
        pts[4] = tip
    elif thumb == "pinch":          # tip on the index tip
        tip = _add(pts[8], (0.0, 0.03, -0.02))
        pts[2] = _add(_CMC, (-0.25, -0.30, -0.10))
        pts[3] = _add(pts[2], _add(tip, pts[2], -1.0), 0.5)
        pts[3] = _add(pts[3], (-0.06, 0.0, 0.0))
        pts[4] = tip
    else:                           # straight thumb along thumb_dir ("side" / "out")
        d = _unit(thumb_dir)
        pts[2] = _add(_CMC, d, 0.40)
        pts[3] = _add(pts[2], d, 0.32)
        pts[4] = _add(pts[3], d, 0.28)
    return pts


def hand3d(flex="open", thumb="side", roll=0.0, center=(0.65, 0.62), width=0.16, aspect=A16_9,
           thumb_dir=(-1.0, -0.25, -0.15)):
    """21 normalised landmarks. flex: a FLEX name or {finger: (mcp, pip, dip)}; roll: degrees
    in the image plane (positive = clockwise on screen); center: knuckle centre (x, y) in
    normalised image coordinates; width: knuckle-row width in frame heights."""
    flex = FLEX[flex] if isinstance(flex, str) else flex
    pts = _local_hand(flex, thumb, thumb_dir)
    kx = sum(pts[i][0] for i in (5, 9, 13, 17)) / 4.0
    ky = sum(pts[i][1] for i in (5, 9, 13, 17)) / 4.0
    a = math.radians(roll)
    c, s = math.cos(a), math.sin(a)
    out = []
    for x, y, z in pts:
        x, y = (x - kx) * width, (y - ky) * width
        x, y = c * x - s * y, s * x + c * y
        out.append(((center[0] * aspect + x) / aspect, center[1] + y, (z - pts[0][2]) * width / aspect))
    return out


def thumb_hand(direction="up", roll=0.0, **kw):
    """Fist with the thumb straight out, rolled so the thumb points up or down on screen
    (plus `roll` degrees)."""
    d = (-1.0, -0.25, -0.15)
    current = math.degrees(math.atan2(d[1], d[0]))
    target = -90.0 if direction == "up" else 90.0
    return hand3d("fist", thumb="out", roll=target - current + roll, thumb_dir=d, **kw)


def pose_hand(name, **kw):
    """A synthetic hand in one of the v2 poses: open, fist, two_up, hook, reading, pinch,
    thumb_up, thumb_down."""
    if name == "thumb_up":
        return thumb_hand("up", **kw)
    if name == "thumb_down":
        return thumb_hand("down", **kw)
    thumb = {"fist": "tucked", "two_up": "tucked", "hook": "tucked", "reading": "tucked",
             "pinch": "pinch"}.get(name, "side")
    return hand3d(name, thumb=thumb, **kw)


def raw_hand(lm, label="Right", score=0.99, track_id=0, world=None):
    from gesturescroll.types import RawHand
    return RawHand(label=label, score=score, lm=lm, world=world, track_id=track_id)
