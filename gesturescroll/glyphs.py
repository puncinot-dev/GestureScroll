"""Hand drawings: the poses GestureScroll recognises, drawn from the same 21 points it tracks.

The points are synthetic (generated from a geometric hand model), not anyone's recording.
Unit: knuckle-row width, centred on the hand. draw_hand() paints a soft hand shape with the
skeleton on top; gesture_art() composes the picture of a whole gesture (hands plus arrows).
Everything is drawn at 4x and scaled down, because Tk itself cannot antialias.
"""
from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw

from . import theme

FINGERS = ((1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16), (17, 18, 19, 20))
CHAINS = [(0,) + f for f in FINGERS] + [(5, 9, 13, 17)]
SS = 4

POSE_POINTS = {
    "fist": ((0.01, 0.73), (-0.41, 0.38), (-0.53, 0.08), (-0.42, -0.3), (-0.24, -0.61), (-0.49, -0.47), (-0.57, -0.67), (-0.48, -0.44), (-0.4, -0.27), (-0.16, -0.52), (-0.19, -0.73), (-0.15, -0.44), (-0.12, -0.26), (0.18, -0.47), (0.2, -0.65), (0.17, -0.38), (0.14, -0.22), (0.51, -0.37), (0.57, -0.51), (0.49, -0.32), (0.42, -0.18)),
    "two_up": ((0.14, 1.12), (-0.28, 0.77), (-0.4, 0.47), (-0.31, -0.06), (-0.15, -0.5), (-0.36, -0.08), (-0.53, -0.49), (-0.64, -0.74), (-0.71, -0.91), (-0.03, -0.13), (-0.1, -0.62), (-0.14, -0.91), (-0.17, -1.12), (0.31, -0.08), (0.34, -0.3), (0.3, -0.04), (0.28, 0.15), (0.64, 0.02), (0.71, -0.14), (0.63, 0.05), (0.55, 0.2)),
    "hook": ((0.03, 0.83), (-0.39, 0.48), (-0.51, 0.18), (-0.41, -0.3), (-0.24, -0.68), (-0.47, -0.37), (-0.6, -0.69), (-0.61, -0.71), (-0.59, -0.66), (-0.14, -0.42), (-0.19, -0.8), (-0.19, -0.83), (-0.18, -0.77), (0.2, -0.37), (0.24, -0.59), (0.2, -0.34), (0.17, -0.15), (0.53, -0.27), (0.61, -0.43), (0.52, -0.25), (0.45, -0.09)),
    "open": ((0.2, 1.13), (-0.22, 0.78), (-0.54, 0.54), (-0.79, 0.35), (-1.01, 0.18), (-0.3, -0.07), (-0.47, -0.49), (-0.58, -0.74), (-0.65, -0.92), (0.03, -0.12), (-0.04, -0.62), (-0.08, -0.91), (-0.11, -1.13), (0.37, -0.07), (0.44, -0.54), (0.47, -0.81), (0.5, -1.01), (0.7, 0.03), (0.85, -0.31), (0.94, -0.51), (1.01, -0.67)),
    "pinch": ((-0.04, 1.12), (-0.46, 0.77), (-0.71, 0.47), (-0.77, 0.02), (-0.7, -0.44), (-0.54, -0.08), (-0.68, -0.42), (-0.71, -0.48), (-0.7, -0.47), (-0.21, -0.13), (-0.28, -0.62), (-0.32, -0.91), (-0.35, -1.12), (0.13, -0.08), (0.19, -0.54), (0.23, -0.81), (0.26, -1.0), (0.46, 0.02), (0.61, -0.32), (0.7, -0.51), (0.77, -0.67)),
    "thumb_up": ((-0.6, 0.63), (-0.37, 0.14), (-0.37, -0.26), (-0.37, -0.57), (-0.37, -0.85), (0.44, -0.14), (0.5, -0.19), (0.29, -0.03), (0.16, 0.06), (0.57, 0.16), (0.57, 0.16), (0.29, 0.27), (0.21, 0.31), (0.6, 0.51), (0.56, 0.51), (0.29, 0.54), (0.24, 0.54), (0.59, 0.85), (0.55, 0.84), (0.34, 0.81), (0.3, 0.8)),
    "thumb_down": ((0.6, -0.63), (0.37, -0.14), (0.37, 0.26), (0.37, 0.57), (0.37, 0.85), (-0.44, 0.14), (-0.5, 0.19), (-0.29, 0.03), (-0.16, -0.06), (-0.57, -0.16), (-0.57, -0.16), (-0.29, -0.27), (-0.21, -0.31), (-0.6, -0.51), (-0.56, -0.51), (-0.29, -0.54), (-0.24, -0.54), (-0.59, -0.85), (-0.55, -0.84), (-0.34, -0.81), (-0.3, -0.8)),
}


def _rotated(points, deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [(c * x - s * y, s * x + c * y) for x, y in points]


def _line(d, pts, width, fill):
    """A polyline with round joints and ends."""
    d.line(pts, fill=fill, width=max(1, round(width)), joint="curve")
    r = width / 2
    for x, y in pts:
        d.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def draw_hand(d, pose, cx, cy, unit, flesh=theme.FLESH, bone=theme.TEXT, joint=theme.RED_HI, rotate=0.0,
              squeeze=1.0):
    """Paints one hand on an ImageDraw. unit: pixels per knuckle width; squeeze narrows the hand
    (a hand seen almost edge-on)."""
    pts = [(cx + x * unit, cy + y * unit) for x, y in
           _rotated([(x * squeeze, y) for x, y in POSE_POINTS[pose]], rotate)]
    d.polygon([pts[i] for i in (0, 1, 5, 9, 13, 17)], fill=flesh)
    _line(d, [pts[i] for i in (0, 1, 5, 9, 13, 17, 0)], unit * 0.36, flesh)
    for f in FINGERS:
        _line(d, [pts[i] for i in f], unit * 0.34, flesh)
    for chain in CHAINS:
        d.line([pts[i] for i in chain], fill=bone, width=max(1, round(unit * 0.05)), joint="curve")
    r = unit * 0.065
    for x, y in pts:
        d.ellipse((x - r, y - r, x + r, y + r), fill=joint)


def draw_arrow(d, x, y, length, deg, color, width):
    """A straight arrow centred on (x, y); deg 0 = right, 90 = down."""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    a, b = (x - c * length / 2, y - s * length / 2), (x + c * length / 2, y + s * length / 2)
    _line(d, [a, b], width, color)
    for turn in (145, -145):
        k = math.radians(deg + turn)
        _line(d, [b, (b[0] + math.cos(k) * width * 3.2, b[1] + math.sin(k) * width * 3.2)], width, color)


@lru_cache(maxsize=128)
def pose_art(pose, size, dim=False):
    """One pose in a size x size transparent image ("timeout" = the T made with two hands)."""
    n = size * SS
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    colors = dict(flesh=theme.LINE, bone=theme.OFF, joint=theme.OFF) if dim else {}
    if pose == "timeout":
        draw_hand(d, "open", n * 0.5, n * 0.68, n * 0.27, squeeze=0.45, **colors)
        draw_hand(d, "open", n * 0.52, n * 0.25, n * 0.27, rotate=90, squeeze=0.45, **colors)
    elif pose in POSE_POINTS:
        pts = POSE_POINTS[pose]
        span = max(max(abs(x) for x, _ in pts), max(abs(y) for _, y in pts)) * 2 + 0.5
        draw_hand(d, pose, n / 2, n / 2, min(n * 0.92 / span, n * 0.36), **colors)
    return img.resize((size, size), Image.LANCZOS)


# gesture key -> [(pose, x, arrow degrees or None)], x as a share of the width
_ART = {
    "scroll": [("fist", 0.27, -90), ("two_up", 0.73, 90)],
    "beckon": [("two_up", 0.27, None), ("hook", 0.73, 90)],
    "swipe_right": [("open", 0.40, 0)], "swipe_left": [("open", 0.60, 180)],
    "swipe_up": [("open", 0.42, -90)], "swipe_down": [("open", 0.42, 90)],
    "volume": [("thumb_up", 0.27, None), ("thumb_down", 0.73, None)],
    "pause": [("timeout", 0.5, None)],
    "zoom": [("pinch", 0.42, None)],
}


@lru_cache(maxsize=64)
def gesture_art(gesture, w, h, dim=False):
    """The picture of a gesture for its card."""
    W, H = w * SS, h * SS
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    color = theme.OFF if dim else theme.RED_HI
    parts = _ART[gesture]
    for pose, x, arrow in parts:
        art = pose_art(pose, h, dim).resize((H, H), Image.LANCZOS)
        img.alpha_composite(art, (max(0, min(W - H, int(x * W - H / 2))), 0))
        if arrow is None:
            continue
        side = x * W + H * (0.52 if len(parts) > 1 or arrow != 180 else -0.62)
        draw_arrow(d, side, H * 0.5, H * 0.34, arrow, color, H * 0.035)
    if gesture == "zoom":
        for deg in (-45, 135):
            k = math.radians(deg)
            draw_arrow(d, W * 0.78 + math.cos(k) * H * 0.17, H * 0.5 + math.sin(k) * H * 0.17, H * 0.22, deg,
                       color, H * 0.035)
    return img.resize((w, h), Image.LANCZOS)
