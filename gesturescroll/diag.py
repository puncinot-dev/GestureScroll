"""Log observers fed by the engine's FrameReport.

Diagnostics: every 2 s, one line with what the pipeline saw (fps, hands per label, primary
presence, wrist height, finger flexion, stable pose, the model's top class, app state, gesture
phases). Logged at INFO while log_level is "debug", otherwise at DEBUG.

ActionLogger: every executed action at INFO (with the target window); holds once at start and
once at the end with their duration ("hold_up 3.2 s"); volume steps as one line with the count
when the thumb is released; suppressed actions at DEBUG with the arbiter's reason, once per
change rather than once per frame. In a dry run (the arbiter suppresses every action with the
reason "prova") the would-be actions are logged at INFO like real ones, marked "prova", so a
dry run still shows in the log what would have happened.
"""
from __future__ import annotations

import logging
from collections import Counter
from statistics import median

log = logging.getLogger("gesturescroll")

FINGERS = ("index", "middle", "ring", "pinky")
DRY_REASON = "prova"     # the arbiter's reason for an action held back by a dry run


def _top(probs):
    if not probs:
        return ""
    k = max(probs, key=probs.get)
    return k


def _name(a):
    if isinstance(a, str):
        return a
    if isinstance(a, tuple) and a:
        return str(a[0])
    return getattr(a, "action", str(a))


class Diagnostics:
    def __init__(self, debug=False, period=2.0):
        self.debug, self.period = debug, period
        self._reset(None)

    def _reset(self, t):
        self.t0 = t
        self.frames = 0
        self.labels = Counter()
        self.present = 0
        self.wrist, self.flex = [], {f: [] for f in FINGERS}
        self.stable = Counter()
        self.top = Counter()
        self.state = ""
        self.phases = []
        self.t_last = t

    def on_report(self, report):
        if report is None:
            return
        t = report.obs.t
        if self.t0 is None:
            self.t0 = t
        self.frames += 1
        self.t_last = t
        for h in report.obs.hands:
            self.labels[h.label] += 1
        p = report.ctx.primary
        if p is not None:
            self.present += 1
            self.wrist.append(p.wrist_y)
            for f in FINGERS:
                self.flex[f].append(p.flex.get(f, 0.0))
            top = _top(p.probs)
            if top:
                self.top[top] += 1
        self.stable[report.ctx.pose.label] += 1
        self.state = report.app_state
        self.phases = [(s.name, s.phase) for s in report.statuses]
        if t - self.t0 >= self.period:
            log.log(logging.INFO if self.debug else logging.DEBUG, "%s", self.line())
            self._reset(t)

    __call__ = on_report

    def line(self) -> str:
        span = (self.t_last - self.t0) if self.t_last is not None and self.t0 is not None else 0.0
        fps = (self.frames - 1) / span if span > 0 and self.frames > 1 else 0.0
        hands = " ".join(f"{k[0]}{v}" for k, v in sorted(self.labels.items())) or "nessuna"
        pres = 100.0 * self.present / self.frames if self.frames else 0.0
        parts = [f"diag: {fps:.1f} fps", f"{self.frames} frame", f"mani {hands}", f"principale {pres:.0f}%"]
        if self.wrist:
            parts.append(f"polso y {median(self.wrist):.2f}")
            parts.append("flessione I/M/R/P " + "/".join(f"{median(self.flex[f]):.0f}" for f in FINGERS))
        stable = self.stable.most_common(1)[0][0] if self.stable else "none"
        parts.append(f"posa {stable}")
        if self.top:
            parts.append(f"modello {self.top.most_common(1)[0][0]}")
        parts.append(f"stato {self.state or '?'}")
        if self.phases:
            parts.append("gesti " + " ".join(f"{n}={ph}" for n, ph in self.phases))
        return " | ".join(parts)


class ActionLogger:
    HOLD_GAP_S = 0.3     # a hold missing for longer than this has ended
    VOLUME_GAP_S = 1.0   # volume steps further apart than this are separate series

    def __init__(self, describe=lambda: ""):
        self.describe = describe
        self.hold = None
        self.hold_start = self.hold_last = 0.0
        self.vol, self.vol_count, self.vol_last, self.vol_dry = None, 0, 0.0, False
        self.suppressed = set()

    def _target(self, dry=False):
        if dry:
            return " | prova"
        try:
            d = self.describe()
        except Exception:
            d = ""
        return f" | {d}" if d else ""

    def _end_hold(self):
        if self.hold:
            log.info("%s %.1f s", self.hold, max(0.0, self.hold_last - self.hold_start))
        self.hold = None

    def _end_volume(self):
        if self.vol:
            log.info("%s: %d %s%s", self.vol, self.vol_count, "passo" if self.vol_count == 1 else "passi",
                     " (prova)" if self.vol_dry else "")
        self.vol, self.vol_count, self.vol_dry = None, 0, False

    def on_report(self, report):
        if report is None:
            self.flush()
            return
        t = report.obs.t
        pairs = [_pair(s) for s in report.suppressed]
        dry = [_name(a) for a, r in pairs if r == DRY_REASON]
        names = [_name(a) for a in report.actions]
        if self.hold and self.hold not in names + dry and t - self.hold_last > self.HOLD_GAP_S:
            self._end_hold()
        if self.vol and t - self.vol_last > self.VOLUME_GAP_S:
            self._end_volume()
        for a, is_dry in [(n, False) for n in names] + [(n, True) for n in dry]:
            if a.startswith("hold_"):
                if a != self.hold:
                    self._end_hold()
                    self.hold, self.hold_start = a, t
                    log.info("%s inizio%s", a, self._target(is_dry))
                self.hold_last = t
            elif a.startswith("volume_"):
                if a != self.vol or t - self.vol_last > self.VOLUME_GAP_S:
                    self._end_volume()
                    self.vol = a
                self.vol_count += 1
                self.vol_last = t
                self.vol_dry = is_dry
            else:
                log.info("%s%s", a, self._target(is_dry))
        now = {(_name(a), str(r)) for a, r in pairs if r != DRY_REASON}
        for a, r in sorted(now - self.suppressed):
            log.debug("soppressa %s: %s", a, r)
        self.suppressed = now

    __call__ = on_report

    def flush(self):
        self._end_hold()
        self._end_volume()
        self.suppressed = set()


def _pair(s):
    if isinstance(s, (tuple, list)) and len(s) >= 2:
        return s[0], s[1]
    return s, ""
