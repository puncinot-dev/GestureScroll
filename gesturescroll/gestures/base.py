"""What every v2 gesture has in common.

A gesture is a small state machine fed once per frame with a FrameContext:
    update(ctx) -> [Intent]      what it wants to do this frame (the arbiter decides)
    status()   -> GestureStatus  its phase and progress, for the overlay and the preview
    reset()                      back to idle (pause, profile change, camera restart)
Gestures never execute anything and do not read the enable flags to decide what they see:
the arbiter suppresses disabled gestures ("disattivato"), so the overlay can still explain
what happened. Every timing is in seconds (never frame counts): 15 and 30 fps behave the same.
"""
from __future__ import annotations

from ..types import GestureStatus, Intent

LOST_STOP_S = 0.15   # a gesture stops its output after the hand has been lost this long


class Gesture:
    name = "gesture"     # shown in the overlay; also the profile key of its intents unless `keys` says more
    group = "system"     # "scroll" | "system" | "control"
    keys = ()            # the profile gesture keys this gesture produces intents for

    def __init__(self, profile=None):
        if profile is None:
            from ..profile import Profile
            profile = Profile()
        self.profile = profile
        self.reset()

    # --- the interface ---------------------------------------------------------------------
    def reset(self) -> None:
        self._phase, self._progress, self._detail = "idle", 0.0, ""

    def update(self, ctx) -> list:
        raise NotImplementedError

    def status(self) -> GestureStatus:
        keys = self.keys or (self.name,)
        if not any(self.profile.enabled(k) for k in keys):
            return GestureStatus(self.name, "off", 0.0, "disattivato")
        return GestureStatus(self.name, self._phase, round(max(0.0, min(1.0, self._progress)), 3), self._detail)

    # --- helpers -----------------------------------------------------------------------------
    def _set(self, phase, progress=0.0, detail=""):
        self._phase, self._progress, self._detail = phase, progress, detail

    def _intent(self, action, gesture=None, continuous=False):
        return Intent(gesture or self.name, action, continuous, self.group)

    def _use_profile(self, ctx):
        """The live profile comes with every frame (the tray can change it at any time)."""
        if getattr(ctx, "profile", None) is not None:
            self.profile = ctx.profile


def timeout_p(f) -> float:
    """Model probability of the T (timeout or crossed hands) for one HandFeatures."""
    probs = getattr(f, "probs", None) or {}
    return probs.get("timeout", 0.0) + probs.get("xsign", 0.0)
