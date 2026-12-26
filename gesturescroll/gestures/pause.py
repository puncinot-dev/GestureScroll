"""Pause / resume every gesture ("pause_toggle") with the T (time-out) sign.

In a T the hands overlap and MediaPipe usually sees only one of them (1 two-hand frame in 180,
audit 2026-12-13), but that single hand is classified "timeout" at p >= 0.9, which never
happens in any other recorded movement. So:
- one hand (any hand, not only the primary) with p(timeout)+p(xsign) >= `timeout_p` (0.9)
  for ONE_S; gaps up to GAP_S between qualifying frames are tolerated;
- or two hands both >= TWO_P (0.7) for TWO_S.
After a toggle it re-arms only after REARM_S without any timeout frame (p >= TWO_P on any hand).
The open palm no longer pauses (it is the swipe's start pose and paused the user by accident).
The hotkey (Ctrl+Alt+P) and the tray also toggle pause, through the arbiter.
"""
from __future__ import annotations

from .base import Gesture, timeout_p

ONE_S = 0.25
TWO_S = 0.4
TWO_P = 0.7
GAP_S = 0.25        # at 15 fps two weaker frames in a row leave 0.21 s between good ones
REARM_S = 0.8


class _Run:
    """How long a condition has held, tolerating gaps up to GAP_S."""

    def __init__(self):
        self.since = self.last = None

    def feed(self, ok, t):
        if ok:
            if self.since is None or t - self.last > GAP_S:
                self.since = t
            self.last = t
        elif self.since is not None and t - self.last > GAP_S:
            self.since = self.last = None

    def held(self, t):
        return 0.0 if self.since is None or t - self.last > 1e-9 else t - self.since


class Pause(Gesture):
    name = "pause"
    group = "control"

    def reset(self):
        super().reset()
        self.one, self.two = _Run(), _Run()
        self.armed = True
        self.last_t_frame = float("-inf")

    def update(self, ctx):
        self._use_profile(ctx)
        t = ctx.t
        ps = sorted((timeout_p(h) for h in ctx.hands), reverse=True)
        one_p = self.profile.pose("timeout_p") if hasattr(self.profile, "pose") else 0.9
        self.one.feed(bool(ps) and ps[0] >= one_p, t)
        self.two.feed(len(ps) >= 2 and ps[1] >= TWO_P, t)
        if ps and ps[0] >= TWO_P:
            self.last_t_frame = t

        if not self.armed:
            if t - self.last_t_frame >= REARM_S:
                self.armed = True
            else:
                self._set("cooldown", 0.0, "")
                return []
        progress = max(self.one.held(t) / ONE_S, self.two.held(t) / TWO_S)
        if progress >= 1.0 - 1e-9:
            self.armed = False
            self.one, self.two = _Run(), _Run()
            self._set("cooldown", 1.0, "pausa ⇄")
            return [self._intent("pause_toggle")]
        if progress > 0:
            self._set("candidate", progress, f"T {min(progress, 1.0):.0%}")
        else:
            self._set("idle")
        return []
