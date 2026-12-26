"""Swipe = touchpad three-finger swipe, with the primary hand.

right -> "app_next" (Alt+Tab), left -> "app_prev", up -> "task_view" (Win+Tab),
down -> "show_desktop" (Win+D). The frame is mirrored: right on screen = the user's right.

The knuckle centre is followed in units of the knuckle width, so the distance to the webcam
does not matter. The unit is the LARGEST width in the window: a hand turning edge-on mid-stroke
shrinks its width (0.21 -> 0.08 in gesti_liberi) and would inflate a median-based travel.
A swipe fires when, within WINDOW_S, the hand travels at least `travel` widths (per
direction, from the profile) and the motion is straight (main >= STRAIGHT x other).
Recordings (native, 26 fps, +-30 deg): right swipes 2.7-3.2 widths with ratio >= 2.7; the
longest negatives are 2.4 at ratio 2.0 (hand near the face), 2.7 at ratio 1.7 (hand coming
in), 1.9 straight (free movement).
Fast strokes blur and MediaPipe drops the hand for 0.28-0.36 s (audit): a tracking gap up to
GAP_S counts as one frame, so the last-seen and the re-acquired positions are compared.
A bridged gap is weaker evidence (the hand may have left through the bottom edge and come
back a little to the side): a stroke across a gap must also be straight (>= STRAIGHT_GAP)
from the earliest position in the window and must not start with the hand moving towards the
bottom edge. Recordings: real right swipes 2.44-3.5 from the earliest point, downward motion
before the gap <= 0.16 widths; abbassa_mano (hand rising from below the frame) 1.78.

Not a swipe: a fist moving; any motion within 1.0 s of a stable scroll pose (fist/two up);
any motion within 1.0 s of a T or two-hand gesture (the other hand at p(T) >= 0.7, or any hand
at p >= timeout_p for 0.25 s, as Pause reads it). After a swipe nothing fires
for REFRACTORY_S, and after any stroke of >= RETURN_TRAVEL widths the opposite direction is
blocked for OPPOSITE_BLOCK_S even when nothing fired (the return stroke).
A second, passive hand in the frame does not matter: only the primary hand is followed.
"""
from __future__ import annotations

from collections import deque

from .base import Gesture, timeout_p
from .pause import ONE_S as T_ONE_S, _Run

DIRS = {"right": "app_next", "left": "app_prev", "up": "task_view", "down": "show_desktop"}
OPPOSITE = {"right": "left", "left": "right", "up": "down", "down": "up"}
ARROW = {"right": "→", "left": "←", "up": "↑", "down": "↓"}
DEFAULT_TRAVEL = 2.3   # widths; overridden per direction by profile gestures.swipe_<dir>.travel

WINDOW_S = 0.35        # the stroke must happen within this much (tracked) time
GAP_S = 0.4            # a tracking gap up to this long is bridged ...
GAP_AS_S = 0.07        # ... and counts as this much time in the window
STRAIGHT = 2.2         # main axis at least this many times the other one
STRAIGHT_GAP = 2.1     # across a gap, also from the earliest position in the window
EXIT_DOWN = 0.4        # widths: moving down this much in the EXIT_S before a gap ...
EXIT_S = 0.3           # ... means the hand left through the bottom edge (no bridge)
REFRACTORY_S = 0.8     # one stroke cannot fire twice (the history is cleared and strokes are
                       # < 2x travel); kept short so repeated swipes chain in the held
                       # Alt+Tab switcher (AppSwitcher.RELEASE_S 1.4 s)
RETURN_TRAVEL = 1.2    # widths: a stroke this long blocks the opposite direction ...
OPPOSITE_BLOCK_S = 1.2  # ... for this long
SCROLL_BLOCK_S = 1.0   # no swipe within this long of a stable fist / two up
TWO_HAND_BLOCK_S = 1.0  # no swipe within this long of a T / two-hand gesture: ...
TWO_HAND_P = 0.7        # ... a non-primary hand at p >= this (a zoom spread shows 0.73-0.86),
                        # or any hand at p >= timeout_p for T_ONE_S (the Pause evidence).
                        # The primary's own frames at 0.7 do not count: the swiping hand
                        # reaches 0.74-0.93 when it turns edge-on mid-stroke.
SWITCH_GAP_S = 0.1     # a track change without a gap is another hand
FIST_SHARE = 0.5       # the stroke is a fist moving if this share of its frames is a fist


class Swipe(Gesture):
    name = "swipe"
    group = "system"
    keys = ("swipe_right", "swipe_left", "swipe_up", "swipe_down")

    def reset(self):
        super().reset()
        self.hist = deque()           # (vt, t, cx, cy, width, is_fist, bridge)
        self.recent = deque()         # (t, cy, width) over the last EXIT_S of real time
        self.vt = 0.0                 # tracked time: gaps are compressed to GAP_AS_S
        self.last_seen = None
        self.track = None
        self.refractory_until = float("-inf")
        self.block = {d: float("-inf") for d in DIRS}
        self.last_scroll_t = float("-inf")
        self.last_two_t = float("-inf")
        self.t_one = _Run()           # one hand at p >= timeout_p, tolerating short gaps
        self.best = 0.0

    def travel(self, direction):
        return float(self.profile.param("swipe_" + direction, "travel", DEFAULT_TRAVEL) or DEFAULT_TRAVEL)

    def update(self, ctx):
        self._use_profile(ctx)
        t, f = ctx.t, ctx.primary
        if ctx.pose.label in ("fist", "two_up"):
            self.last_scroll_t = t
        ps = [timeout_p(h) for h in ctx.hands]
        self.t_one.feed(any(p >= self.profile.pose("timeout_p") for p in ps), t)
        other_t = any(timeout_p(h) >= TWO_HAND_P for h in ctx.hands if h is not f)
        if other_t or self.t_one.held(t) >= T_ONE_S - 1e-9:
            self.last_two_t = t

        if f is None:
            if self.last_seen is not None and t - self.last_seen > GAP_S:
                self.hist.clear()
            self._set("idle")
            return []

        if (self.track is not None and f.raw.track_id != self.track
                and self.last_seen is not None and t - self.last_seen <= SWITCH_GAP_S):
            self.hist.clear()     # the primary switched to another hand that was in view
            self.recent.clear()
        # (after a tracking gap the same hand comes back with a new track id: keep the history)
        self.track = f.raw.track_id
        bridge = None                 # on the first frame after a bridged gap: (exit_down, x, y)
        if self.last_seen is not None:
            gap = t - self.last_seen
            if gap > GAP_S:
                self.hist.clear()
                self.recent.clear()
            elif gap > 0.1 and self.recent and self.hist:
                # what the hand did before it was lost, fixed now: the window slides on
                bridge = (self._down_before_gap(), self.hist[0][2], self.hist[0][3])
            self.vt += gap if gap <= 0.1 else GAP_AS_S
        self.last_seen = t
        is_fist = ctx.poseframe is not None and ctx.poseframe.label == "fist"
        self.hist.append((self.vt, t, f.center[0], f.center[1], f.width, is_fist, bridge))
        self.recent.append((t, f.center[1], f.width))
        while self.recent and self.recent[0][0] < t - EXIT_S - 1e-9:
            self.recent.popleft()
        while self.hist and self.hist[0][0] < self.vt - WINDOW_S - 1e-9:
            self.hist.popleft()

        fired = self._check(t)
        if fired:
            self.hist.clear()
            return [self._intent(DIRS[fired], "swipe_" + fired)]
        if t < self.refractory_until:
            self._set("cooldown", 0.0, "")
        elif self.best > 0.3:
            self._set("candidate", self.best, "colpo")
        else:
            self._set("idle")
        return []

    def _check(self, t):
        """The direction of a complete swipe ending now, or None. Also records long strokes."""
        self.best = 0.0
        if len(self.hist) < 2:
            return None
        x1, y1 = self.hist[-1][2], self.hist[-1][3]
        w = max(h[4] for h in self.hist) or 1e-6
        found = None
        for i in range(len(self.hist) - 1):
            x0, y0 = self.hist[i][2], self.hist[i][3]
            dx, dy = (x1 - x0) / w, (y1 - y0) / w
            if abs(dx) >= abs(dy):
                d, main, other = ("right" if dx > 0 else "left"), abs(dx), abs(dy)
            else:
                d, main, other = ("down" if dy > 0 else "up"), abs(dy), abs(dx)
            straight = main >= STRAIGHT * other
            if straight and main >= RETURN_TRAVEL:
                o = OPPOSITE[d]
                if t >= self.block[d]:    # a stroke that is itself blocked does not block back
                    self.block[o] = max(self.block[o], t + OPPOSITE_BLOCK_S)
            need = self.travel(d)
            if straight:
                self.best = max(self.best, min(1.0, main / need))
            if found is None and straight and main >= need:
                span = list(self.hist)[i:]
                if sum(h[5] for h in span) >= FIST_SHARE * len(span):
                    continue
                if not self._bridge_ok(i, d, w):
                    continue
                found = d
        if found is None:
            return None
        if (t < self.refractory_until or t < self.block[found]
                or t - self.last_scroll_t < SCROLL_BLOCK_S or t - self.last_two_t < TWO_HAND_BLOCK_S):
            return None
        self.refractory_until = t + REFRACTORY_S
        return found

    def _down_before_gap(self):
        """Widths the hand moved down over the last EXIT_S before it was lost."""
        w = max(r[2] for r in self.recent) or 1e-6
        return (self.recent[-1][1] - self.recent[0][1]) / w

    def _bridge_ok(self, i, d, w):
        """A stroke from hist[i] that crosses a bridged tracking gap must also be a stroke from
        the earliest position in the window when the hand was lost, and the hand must not have
        been heading out through the bottom edge just before the gap."""
        h = list(self.hist)
        x1, y1 = h[-1][2], h[-1][3]
        for g in range(i + 1, len(h)):
            if h[g][6] is None:
                continue
            exit_down, ax, ay = h[g][6]
            if d != "down" and exit_down >= EXIT_DOWN:
                return False
            dx, dy = (x1 - ax) / w, (y1 - ay) / w
            along, other = {"right": (dx, dy), "left": (-dx, dy), "down": (dy, dx), "up": (-dy, dx)}[d]
            if along <= 0 or along < STRAIGHT_GAP * abs(other):
                return False
        return True
