"""Thumb up held = volume up, thumb down held = volume down.

Uses the stable pose (thumb_up / thumb_down), whose direction comes from geometry, never from
the model's like/dislike label (audit: the model says "dislike" whichever way the thumb points).
One step when the pose becomes stable, then one every REPEAT_S, at most `max_steps` per hold.
A short hand loss inside the temporal grace continues the same hold (no new first step); the
output stops 0.15 s into the loss. Opposite directions are at least OPPOSITE_S apart.
"""
from __future__ import annotations

from .base import LOST_STOP_S, Gesture

REPEAT_S = 0.3
OPPOSITE_S = 1.0
ACTIONS = {"thumb_up": ("up", "volume_up"), "thumb_down": ("down", "volume_down")}


class Volume(Gesture):
    name = "volume"
    group = "system"

    def reset(self):
        super().reset()
        self.hold = None          # (direction, since) of the current hold
        self.steps = 0
        self.next_t = 0.0
        self.last_dir, self.last_step_t = None, float("-inf")

    def update(self, ctx):
        self._use_profile(ctx)
        t, pose = ctx.t, ctx.pose
        if pose.label not in ACTIONS:
            self.hold = None
            if pose.candidate in ACTIONS:
                self._set("candidate", pose.progress, f"pollice {pose.progress:.0%}")
            else:
                self._set("idle")
            return []
        d, action = ACTIONS[pose.label]
        key = (d, pose.since)
        if key != self.hold:
            self.hold, self.steps, self.next_t = key, 0, t
        if not pose.hand_present and pose.lost_for > LOST_STOP_S:
            self._set("active", 1.0, "mano persa")
            return []
        max_steps = int(self.profile.param("volume", "max_steps", 10))
        sign = "+" if d == "up" else "−"
        if self.steps >= max_steps:
            self._set("cooldown", 1.0, f"volume {sign} (max {max_steps})")
            return []
        if self.last_dir not in (None, d) and t - self.last_step_t < OPPOSITE_S:
            self._set("candidate", 0.5, f"volume {sign}")
            return []
        if t + 1e-9 < self.next_t:
            self._set("active", 1.0, f"volume {sign} ({self.steps})")
            return []
        self.steps += 1
        # a steady rhythm on the schedule; after a pause (loss, opposite wait) restart from now
        self.next_t = max(self.next_t, t - REPEAT_S / 2) + REPEAT_S
        self.last_dir, self.last_step_t = d, t
        self._set("active", 1.0, f"volume {sign} ({self.steps})")
        return [self._intent(action)]
