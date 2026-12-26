"""ScrollController: the one owner of the scroll direction.

Fist = scroll up, two fingers up = scroll down, both continuous ("hold_up"/"hold_down", sent
every frame while active); a beckon of index+middle = one short "glide_down".

    IDLE -> ARMING_x (a stable-pose candidate is building up, or the stable pose is younger
            than `confirm_s`) -> SCROLL_x (hold every frame)
    SCROLL_x -> hand lost > 0.15 s -> LOST_x (no output) -> the same pose back within the
            temporal grace -> SCROLL_x at once; otherwise the hold ends
    SCROLL_x -> pose ends -> RELEASED (no beckon for 0.8 s) -> IDLE
    IDLE -> beckon swing -> PENDING (0.3 s; a fist or two-up candidate cancels it)
            -> "glide_down" -> COOLDOWN (0.5 s) -> IDLE
Exactly one direction at a time: switching always passes through IDLE.

The beckon is a relative swing (audit 2026-12-13): within `beckon_window_s` the mean flexion
of index+middle rises by at least `beckon_rel_deg` more than that of ring+pinky, then within
RETURN_S of leaving the peak it drops back by at least half the rise. The user's calm beckon is curl -
hold - release (the fingers stay curled 0.3-0.7 s), so the peak is a plateau, not a point.
Closing the whole hand (a fist forming, a grasp while reading) moves all four fingers together
and is not a beckon.
"""
from __future__ import annotations

from collections import deque

from .base import LOST_STOP_S, Gesture

IDLE, ARMING, SCROLL, LOST, RELEASED, PENDING, COOLDOWN = (
    "idle", "arming", "scroll", "lost", "released", "pending", "cooldown")
POSE_DIR = {"fist": "up", "two_up": "down"}
DIR_POSE = {"up": "fist", "down": "two_up"}
POSE_IT = {"fist": "pugno", "two_up": "due dita"}

RELEASE_BLOCK_S = 0.8   # no beckon this long after a hold ended (lowering the fingers is not a beckon)
APPEAR_BLOCK_S = 0.5    # ... nor in the first half second after the hand (re)appears
APPEAR_GAP_S = 0.3      # a loss longer than this makes the next sighting an "appearance"
PENDING_S = 0.3         # a beckon waits this long: a fist or two-up forming meanwhile cancels it
COOLDOWN_S = 0.5        # after a glide
HISTORY_GAP_S = 0.25    # a longer tracking gap restarts the beckon history
PEAK_MAX_DEG = 210.0    # index+middle curled further than this is a fist closing, not a beckon
                        # (beckon peaks 116-186; fists/grasps 218-241 in the recordings)
PLATEAU_DEG = 10.0      # samples this close to the highest one are the same (held) peak ...
PLATEAU_MAX_S = 0.8     # ... held at most this long (the user's calm beckons: 0.3-0.7 s)
RETURN_S = 0.4          # the fingers leave the peak plateau at most this long before they are
                        # back (beckons 0.06-0.27 s; a zoom spread 0.50, a drift in gesti_liberi 0.73)


class ScrollController(Gesture):
    name = "scroll"
    group = "scroll"
    keys = ("scroll", "beckon")

    def reset(self):
        super().reset()
        self.state, self.dir = IDLE, None
        self.hold_since = None
        self.block_until = float("-inf")       # beckon blocked (release, appearance, cooldown)
        self.pending_t = None
        self.last_seen = None
        self.hist = deque()                    # (t, index+middle mean flex, ring+pinky mean flex)

    # --- profile values ------------------------------------------------------------------
    def _confirm_s(self):
        return float(self.profile.param("scroll", "confirm_s", 0.0) or 0.0)

    def _rel_deg(self):
        return float(self.profile.param("beckon", "beckon_rel_deg", 25.0))

    def _window_s(self):
        return float(self.profile.param("beckon", "beckon_window_s", 0.6))

    # --- per frame -----------------------------------------------------------------------
    def update(self, ctx):
        self._use_profile(ctx)
        t, pose, f = ctx.t, ctx.pose, ctx.primary
        present = bool(pose.hand_present) and f is not None

        if present:
            if self.last_seen is None or t - self.last_seen > APPEAR_GAP_S:
                self.block_until = max(self.block_until, t + APPEAR_BLOCK_S)
            if self.last_seen is not None and t - self.last_seen > HISTORY_GAP_S:
                self.hist.clear()
            self.last_seen = t
            im = (f.flex["index"] + f.flex["middle"]) / 2.0
            rp = (f.flex["ring"] + f.flex["pinky"]) / 2.0
            self.hist.append((t, im, rp))
        while self.hist and self.hist[0][0] < t - self._window_s() - PLATEAU_MAX_S - RETURN_S - 1e-9:
            self.hist.popleft()

        if self.state in (SCROLL, LOST):
            out = self._holding(t, pose, present)
            if out is not None:
                return out
        return self._idle(t, pose, present)

    def _holding(self, t, pose, present):
        """SCROLL_x / LOST_x. Returns the intents, or None once the hold has ended."""
        want = DIR_POSE[self.dir]
        if pose.label != want:                       # the pose ended (or the grace ran out)
            self._end_hold(t)
            return None
        if not present and pose.lost_for > LOST_STOP_S:
            self.state = LOST
            self._set("active", 1.0, "mano persa")
            return []
        self.state = SCROLL
        held = t - self.hold_since
        self._set("active", 1.0, ("scorro su" if self.dir == "up" else "scorro giù") + f" {held:.1f} s")
        return [self._intent("hold_" + self.dir, "scroll", continuous=True)]

    def _end_hold(self, t):
        self.state, self.dir, self.hold_since = RELEASED, None, None
        self.block_until = max(self.block_until, t + RELEASE_BLOCK_S)
        self.hist.clear()

    def _idle(self, t, pose, present):
        # a stable scroll pose: arm (confirm_s) then hold
        d = POSE_DIR.get(pose.label)
        if d is not None and present:
            self.pending_t = None
            age = t - pose.since
            confirm = self._confirm_s()
            if age + 1e-9 >= confirm:
                self.state, self.dir, self.hold_since = SCROLL, d, t
                self.hist.clear()
                return self._holding(t, pose, present)
            self.state = ARMING
            self._set("candidate", 0.5 + 0.5 * (age / confirm if confirm else 1.0), f"{POSE_IT[pose.label]}")
            return []
        if d is not None and not present:
            # the stable pose survives a short loss but never starts a hold without the hand
            self.state = ARMING
            self._set("candidate", 0.5, "mano persa")
            return []

        # a candidate scroll pose is building up
        if pose.candidate in POSE_DIR and present:
            self.pending_t = None
            self.state = ARMING
            self._set("candidate", 0.5 * pose.progress, f"{POSE_IT[pose.candidate]} {pose.progress:.0%}")
            return []

        # beckon: pending -> glide
        if self.state == PENDING:
            if t - self.pending_t >= PENDING_S - 1e-9:
                self.state, self.pending_t = COOLDOWN, None
                self.block_until = max(self.block_until, t + COOLDOWN_S)
                self._set("cooldown", 0.0, "richiamo ↓")
                return [self._intent("glide_down", "beckon")]
            self._set("candidate", 0.5 + 0.5 * (t - self.pending_t) / PENDING_S, "richiamo")
            return []

        if t < self.block_until:
            # a swing that starts while blocked (hand appearing, fingers lowered after a hold)
            # is not a beckon: keep only the latest sample
            while len(self.hist) > 1:
                self.hist.popleft()
            if self.state not in (COOLDOWN, RELEASED):
                self.state = IDLE
            self._set("cooldown" if self.state in (COOLDOWN, RELEASED) else "idle", 0.0, "")
            return []
        self.state = IDLE

        if present and self._beckon():
            self.state, self.pending_t = PENDING, t
            self.hist.clear()
            self._set("candidate", 0.5, "richiamo")
            return []
        self._set("idle", 0.0, "")
        return []

    def _beckon(self):
        """True when the history holds an index+middle swing that rose and came back. The peak
        is a plateau (the samples around the highest one within PLATEAU_DEG of it: a held curl
        is flat and its single highest sample is noise): the rise up to the plateau's first
        sample happened within beckon_window_s, the plateau lasted at most PLATEAU_MAX_S, its
        last sample is at most RETURN_S old, and the fingers are now back by at least half the
        rise (and by at least beckon_rel_deg)."""
        h = self.hist
        if len(h) < 3:
            return False
        p = max(range(len(h)), key=lambda i: (h[i][1], i))
        top = h[p][1]
        first = last = p
        while first > 0 and h[first - 1][1] >= top - PLATEAU_DEG:
            first -= 1
        while last < len(h) - 1 and h[last + 1][1] >= top - PLATEAU_DEG:
            last += 1
        if last == len(h) - 1 or top > PEAK_MAX_DEG or h[-1][0] - h[last][0] > RETURN_S + 1e-9:
            return False                    # still curled / a fist closing / a slow drift back
        if h[last][0] - h[first][0] > PLATEAU_MAX_S + 1e-9:
            return False                    # curled and kept there: a grip, not a beckon
        rise_from = h[first][0] - self._window_s() - 1e-9
        s = min((i for i in range(first + 1) if h[i][0] >= rise_from), key=lambda i: h[i][1])
        rise = top - h[s][1]
        rel = rise - (h[p][2] - h[s][2])
        back = top - h[-1][1]
        rel_deg = self._rel_deg()
        return rise >= rel_deg and rel >= rel_deg and back >= max(rise / 2.0, rel_deg)
