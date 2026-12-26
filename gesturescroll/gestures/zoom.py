"""One-hand pinch-spread zoom (Ctrl + wheel). Disabled by default.

On the primary hand, with middle, ring and pinky extended (each flexed at most OTHERS_DEG):
thumb-index distance going from <= CLOSED to >= OPEN (in knuckle widths) within WINDOW_S
= "zoom_in"; from >= OPEN to <= CLOSED = "zoom_out". One step per movement, REFRACTORY_S
between steps, and the opposite direction is blocked for OPPOSITE_S after a step (closing the
fingers again after a spread is not a zoom out).
Requiring the other three fingers extended rejects the reading "grip" (all four fingers at
120-140 deg with thumb on index), which the old two-hand zoom took for a pinch.
"""
from __future__ import annotations

from collections import deque

from .base import Gesture

CLOSED = 0.25
OPEN = 0.7
WINDOW_S = 0.5
OTHERS_DEG = 60.0
REFRACTORY_S = 0.4
OPPOSITE_S = 0.8
OTHERS = ("middle", "ring", "pinky")


class Zoom(Gesture):
    name = "zoom"
    group = "system"

    def reset(self):
        super().reset()
        self.hist = deque()     # (t, pinch) of frames with the other three fingers extended
        self.refractory_until = float("-inf")
        self.block = {"zoom_in": float("-inf"), "zoom_out": float("-inf")}

    def update(self, ctx):
        self._use_profile(ctx)
        t, f = ctx.t, ctx.primary
        if f is None or any(f.flex[k] > OTHERS_DEG for k in OTHERS):
            self.hist.clear()
            self._set("idle")
            return []
        self.hist.append((t, f.pinch))
        while self.hist and self.hist[0][0] < t - WINDOW_S - 1e-9:
            self.hist.popleft()
        now = f.pinch
        action = None
        if now >= OPEN and any(p <= CLOSED for _, p in self.hist):
            action = "zoom_in"
        elif now <= CLOSED and any(p >= OPEN for _, p in self.hist):
            action = "zoom_out"
        if action and t >= self.refractory_until and t >= self.block[action]:
            self.hist.clear()
            self.hist.append((t, now))
            self.refractory_until = t + REFRACTORY_S
            other = "zoom_out" if action == "zoom_in" else "zoom_in"
            self.block[other] = t + OPPOSITE_S
            self._set("cooldown", 1.0, "zoom +" if action == "zoom_in" else "zoom −")
            return [self._intent(action)]
        if now <= CLOSED:
            self._set("candidate", 0.5, "pizzico")
        else:
            self._set("idle")
        return []
