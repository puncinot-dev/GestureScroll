"""PoseTracker: turns the noisy per-frame pose of the primary hand into a debounced StablePose.

Everything is time-based (seconds, never frame counts), so it behaves the same at 15 and at
26-30 fps:
- a candidate X becomes stable when X is at least `enter_share` of the frames in the last
  `enter_window_s` AND X has been the candidate for its `enter_s_*` time;
- a stable X ends when X falls below `exit_share` of the frames in the last `exit_window_s`;
- when the hand is lost the stable label is kept for `grace_s`: if the same pose comes back in
  time it simply continues (same `since`); after the grace it becomes "none".
"other" is never a stable pose: with nothing recognised the stable label is "none".
"""
from __future__ import annotations

from collections import deque

from .types import PoseFrame, StablePose

NONE = "none"
_HISTORY_S = 3.0  # frames kept for recent()


def _enter_key(label):
    if label == "fist":
        return "enter_s_fist"
    if label == "two_up":
        return "enter_s_two_up"
    if label in ("thumb_up", "thumb_down"):
        return "enter_s_thumb"
    return "enter_s_other"


class PoseTracker:
    def __init__(self, profile=None):
        if profile is None:
            from .profile import Profile
            profile = Profile()
        self.profile = profile
        self.reset()

    def reset(self):
        self.frames = deque()          # (t, label) of frames with the hand present
        self.label, self.since = NONE, 0.0
        self.candidate, self.cand_since = "", 0.0
        self.last_seen = None
        self.present = False
        self.state = StablePose(NONE, 0.0, "", 0.0, False, 0.0)

    def _g(self, key):
        return self.profile.pose(key)

    def _share(self, label, t, window):
        n = hit = 0
        for ft, fl in reversed(self.frames):
            if ft < t - window - 1e-9:
                break
            n += 1
            hit += fl == label
        return (hit / n) if n else None

    def _first(self, label, t, window):
        first = t
        for ft, fl in reversed(self.frames):
            if ft < t - window - 1e-9:
                break
            if fl == label:
                first = ft
        return first

    def _shares(self, t, window):
        counts, n = {}, 0
        for ft, fl in reversed(self.frames):
            if ft < t - window - 1e-9:
                break
            n += 1
            counts[fl] = counts.get(fl, 0) + 1
        return {k: v / n for k, v in counts.items()} if n else {}

    def recent(self, label: str, seconds: float, t: float | None = None) -> float:
        """Fraction of the hand-present frames in the last `seconds` whose per-frame pose was
        `label` (0.0 if there were none)."""
        if not self.frames:
            return 0.0
        if t is None:
            t = self.frames[-1][0]
        s = self._share(label, t, seconds)
        return s or 0.0

    def update(self, t: float, pose: PoseFrame | str | None) -> StablePose:
        """Feed one frame: the primary hand's PoseFrame (or its label), or None if not seen."""
        label = pose.label if isinstance(pose, PoseFrame) else pose
        while self.frames and self.frames[0][0] < t - _HISTORY_S:
            self.frames.popleft()

        if label is None:
            self.present = False
            lost_for = 0.0 if self.last_seen is None else t - self.last_seen
            if self.label != NONE and lost_for > self._g("grace_s"):
                self.label, self.since = NONE, t
            if lost_for > self._g("grace_s"):
                self.frames.clear()
            self.candidate, self.cand_since = "", t
            self.state = StablePose(self.label, self.since, "", 0.0, False, lost_for)
            return self.state

        self.present, self.last_seen = True, t
        self.frames.append((t, label))

        # exit: the stable pose has faded
        if self.label != NONE:
            share = self._share(self.label, t, self._g("exit_window_s"))
            if share is not None and share < self._g("exit_share"):
                self.label, self.since = NONE, t

        # candidate: the pose (not "other", not the stable one) with the largest share of the
        # entry window; a single odd frame never resets one that is building up
        shares = self._shares(t, self._g("enter_window_s"))
        best = max((k for k in shares if k not in ("other", self.label)), key=shares.get, default="")
        if not best:
            self.candidate, self.cand_since = "", t
        elif best != self.candidate and shares[best] > shares.get(self.candidate, 0.0):
            # it has been building up since its first frame in the entry window
            self.candidate, self.cand_since = best, self._first(best, t, self._g("enter_window_s"))

        progress = 0.0
        if self.candidate:
            share = self._share(self.candidate, t, self._g("enter_window_s")) or 0.0
            need_t = self._g(_enter_key(self.candidate))
            held = t - self.cand_since
            progress = min(1.0, held / need_t if need_t > 0 else 1.0, share / self._g("enter_share"))
            if share >= self._g("enter_share") and held >= need_t - 1e-9:
                self.label, self.since = self.candidate, t
                self.candidate, self.cand_since, progress = "", t, 0.0

        self.state = StablePose(self.label, self.since, self.candidate, max(0.0, progress), True, 0.0)
        return self.state
