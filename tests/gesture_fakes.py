"""Synthetic FrameContext streams for the v2 gesture and arbiter tests.

feat() builds a HandFeatures directly (no landmarks needed); Driver feeds frames through a
real PoseTracker, the gestures and (optionally) the Arbiter, like run_pipeline does live.
"""
from __future__ import annotations

from gesturescroll.profile import Profile
from gesturescroll.temporal import PoseTracker
from gesturescroll.types import FrameContext, HandFeatures, PoseFrame, RawHand

FLEX = {"open": (25, 20, 20, 25), "reading": (95, 95, 180, 180), "fist": (230, 245, 255, 255),
        "two_up": (30, 40, 180, 180), "ok": (60, 30, 30, 30)}


def feat(flex="reading", center=(1.0, 0.6), width=0.15, pinch=1.0, probs=None, label="Right", track=1):
    if isinstance(flex, str):
        flex = FLEX[flex]
    names = ("index", "middle", "ring", "pinky")
    raw = RawHand(label=label, score=0.99, lm=[(0.5, 0.5, 0.0)] * 21, track_id=track)
    return HandFeatures(raw=raw, flex=dict(zip(names, map(float, flex))),
                        flex_parts={n: (v / 3.0,) * 3 for n, v in zip(names, flex)},
                        thumb_ext=0.5, thumb_out=0.5, thumb_dir=(-1.0, 0.0), width=width,
                        center=tuple(center), pinch=pinch, wrist_y=0.9, facing=0.9,
                        probs=dict(probs or {}))


class Driver:
    """Runs gestures (and an arbiter) over synthetic frames with a real PoseTracker."""

    def __init__(self, gestures, profile=None, arbiter=None, t0=100.0):
        self.profile = profile or Profile()
        self.gestures = gestures if isinstance(gestures, list) else [gestures]
        for g in self.gestures:
            g.profile = self.profile
        self.arbiter = arbiter
        self.tracker = PoseTracker(self.profile)
        self.t = t0
        self.log = []          # (t, [actions or intents' actions], suppressed)
        self.last_ctx = None

    def step(self, primary, label=None, dt=1 / 15, others=()):
        """One frame. primary: HandFeatures or None; label: its per-frame pose."""
        self.t += dt
        pf = PoseFrame(label or "other") if primary is not None else None
        stable = self.tracker.update(self.t, pf)
        hands = ([primary] if primary is not None else []) + list(others)
        ctx = FrameContext(t=self.t, hands=hands, primary=primary, pose=stable, poseframe=pf,
                           profile=self.profile)
        self.last_ctx = ctx
        intents = []
        for g in self.gestures:
            intents.extend(g.update(ctx))
        if self.arbiter is not None:
            actions, suppressed = self.arbiter.decide(intents, ctx, self.t)
        else:
            actions, suppressed = [i.action for i in intents], []
        self.log.append((self.t, actions, suppressed))
        return actions

    def run(self, seconds, fps, make, label=None, others=()):
        """make: HandFeatures, None, or a function k/n -> HandFeatures (k = 0..n-1)."""
        n = max(1, int(round(seconds * fps)))
        out = []
        for k in range(n):
            f = make(k / n) if callable(make) else make
            out.append(self.step(f, label if f is not None else None, 1.0 / fps, others))
        return out

    def actions(self, since=None):
        return [a for t, acts, _ in self.log if since is None or t > since for a in acts]

    def count(self, action, since=None):
        return self.actions(since).count(action)

    def first(self, action):
        return next((t for t, acts, _ in self.log if action in acts), None)
