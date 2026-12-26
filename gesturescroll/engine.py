"""The gesture engine: camera -> features -> poses -> temporal -> gestures -> arbiter -> actions.

One background thread runs the pipeline on every frame and publishes a FrameReport to the
observers (overlay, preview, diag, action log, target-window poll). The thread also supervises
the camera: on a CameraError (unplugged, busy, a frame timeout after sleep) it closes the
tracker and reopens it with a 1/2/5/10/30 s backoff for as long as the app is on; app_state is
"lost" while waiting and "retrying" while reopening, and after 2 minutes without a camera
on_error() is called once (the tray shows a toast).

Everything is isolated: an exception in a gesture, an executor or an observer is logged with
its traceback and never stops the engine. The timestamp of every stage is the frame's capture
time (tracker.read_all), not the time the frame was processed.
"""
from __future__ import annotations

import logging
import sys
import threading
import time

from . import i18n
from . import features, poses
from .temporal import PoseTracker
from .tracker import CameraError
from .types import FrameContext, FrameObs, FrameReport

log = logging.getLogger("gesturescroll.engine")

BACKOFF_S = (1.0, 2.0, 5.0, 10.0, 30.0)
TOAST_AFTER_S = 120.0
CONTROL_ACTIONS = ("pause_toggle",)


def action_name(a) -> str:
    """The arbiter may return action strings, Intents or (action, ...) tuples."""
    if isinstance(a, str):
        return a
    if isinstance(a, tuple) and a and isinstance(a[0], str):
        return a[0]
    return getattr(a, "action", str(a))


def build_gestures(profile):
    from .gestures import build  # lazy: the engine itself does not depend on the gesture set
    return build(profile)


def build_arbiter(profile):
    from .arbiter import Arbiter
    return Arbiter(profile)


def _name(obj):
    return getattr(obj, "name", None) or getattr(obj, "__name__", None) or type(obj).__name__


class Engine:
    """perform(action) executes one action (pause_toggle is handled here, never passed on).
    observers: callables taking a FrameReport (and None once, when the stream ends).
    on_state(app_state): "on" | "paused" | "lost" | "retrying" | "off".
    on_pause(paused): the T gesture toggled pause (the App stops the executors, updates the UI).
    on_error(message): the camera has been missing for toast_after_s."""

    def __init__(self, cfg, profile, tracker_factory, perform, observers=(), gestures=None,
                 arbiter=None, on_state=None, on_pause=None, on_error=None, on_stopped=None,
                 backoff=BACKOFF_S, toast_after_s=TOAST_AFTER_S, clock=time.monotonic, model=True):
        self.cfg, self.profile, self.tracker_factory = cfg, profile, tracker_factory
        self.perform = perform
        self.observers = list(observers)
        self.gestures = build_gestures(profile) if gestures is None else list(gestures)
        self.arbiter = build_arbiter(profile) if arbiter is None else arbiter
        self.on_state, self.on_pause, self.on_error, self.on_stopped = on_state, on_pause, on_error, on_stopped
        self.backoff, self.toast_after_s, self.clock, self.model = tuple(backoff), toast_after_s, clock, model
        self.pose_tracker = PoseTracker(profile)
        self.app_state = "off"
        self.camera_info = {}
        self.fps = 0.0
        self._prev_t = None
        self._prev_track = 0
        self._stop = threading.Event()
        self._thread = None
        self.running = False
        self._attempt = 0
        self._lost_since = None
        self._toasted = False
        self._errors = {}   # where -> count: a repeating error is logged with its traceback once

    # --- control -------------------------------------------------------------------------
    def start(self):
        if self.running:
            return
        self._stop.clear()
        self.running = True
        self._thread = threading.Thread(target=self._run, name="gesture-engine", daemon=True)
        self._thread.start()

    def stop(self, timeout=5.0) -> bool:
        """Stops the thread; True if it ended within the timeout."""
        self._stop.set()
        self.join(timeout)
        return self._thread is None or not self._thread.is_alive()

    def join(self, timeout=None):
        if self._thread is not None:
            self._thread.join(timeout)

    @property
    def paused(self) -> bool:
        return bool(getattr(self.arbiter, "paused", False))

    def set_paused(self, paused: bool):
        if paused:
            self.arbiter.pause()
        else:
            self.arbiter.resume()
        if self.app_state in ("on", "paused"):
            self._set_state("paused" if paused else "on")

    def _set_state(self, state):
        if state == self.app_state:
            return
        self.app_state = state
        if self.on_state:
            self._safe(self.on_state, "on_state", state)

    def _error(self, where):
        """Call inside an except block: logs the traceback the first time (then every 500th)."""
        n = self._errors.get(where, 0) + 1
        self._errors[where] = n
        if n == 1 or n % 500 == 0:
            log.exception("errore in %s (volta %d)", where, n)

    def _safe(self, fn, where, *args):
        try:
            return fn(*args)
        except Exception:
            self._error(where)
            return None

    def _publish(self, report):
        for obs in self.observers:
            self._safe(obs, f"osservatore {_name(obs)}", report)

    # --- the thread ----------------------------------------------------------------------
    def _run(self):
        self._set_state("paused" if self.paused else "on")
        try:
            while not self._stop.is_set():
                tracker, err = None, None
                try:
                    if self._attempt:
                        self._set_state("retrying")
                    tracker = self.tracker_factory()
                    tracker.open()
                    self.camera_info = dict(getattr(tracker, "info", {}) or {})
                    log.info("webcam aperta%s", f" (tentativo {self._attempt + 1})" if self._attempt else "")
                    self._frames(tracker)
                except CameraError as e:
                    err = e
                except Exception as e:   # anything else from the camera stack: same treatment
                    log.exception("errore della webcam")
                    err = e
                finally:
                    if tracker is not None:
                        try:
                            tracker.close()
                        except Exception:
                            log.exception("errore chiudendo la webcam")
                if self._stop.is_set():
                    break
                self._camera_lost(err)
        finally:
            self._publish(None)            # stream ended: the preview closes its window
            self.running = False
            self._set_state("off")
            if self.on_stopped:
                self._safe(self.on_stopped, "on_stopped")

    def _camera_lost(self, err):
        now = self.clock()
        if self._lost_since is None:
            self._lost_since = now
        delay = self.backoff[min(self._attempt, len(self.backoff) - 1)] if self.backoff else 1.0
        self._attempt += 1
        self._set_state("lost")
        log.warning("webcam persa (%s): riprovo tra %.0f s", err, delay)
        if not self._toasted and now - self._lost_since >= self.toast_after_s:
            self._toasted = True
            if self.on_error:
                minutes = max(1, int(now - self._lost_since) // 60)
                self._safe(self.on_error, "on_error",
                           i18n.t("Webcam unavailable for {minutes} min: still retrying. ({error})", minutes=minutes, error=err))
        self._stop.wait(delay)

    def _frames(self, tracker):
        while not self._stop.is_set():
            hands, frame, t_cap = tracker.read_all()
            if frame is None:
                time.sleep(0.005)
                continue
            if self._attempt or self.app_state not in ("on", "paused"):
                if self._attempt:
                    log.info("webcam di nuovo disponibile")
                self._attempt, self._lost_since, self._toasted = 0, None, False
                self._set_state("paused" if self.paused else "on")
            report = self._safe(self.process, "pipeline", hands, frame, t_cap)
            if report is not None:
                self._publish(report)

    # --- one frame -----------------------------------------------------------------------
    def process(self, raw_hands, frame, t) -> FrameReport:
        """Runs the whole pipeline on one frame captured at time t and executes the actions."""
        if self._prev_t is not None and t > self._prev_t:
            inst = 1.0 / (t - self._prev_t)
            self.fps = inst if self.fps <= 0 else 0.9 * self.fps + 0.1 * inst
        self._prev_t = t
        profile = self.profile
        obs = FrameObs(t=t, frame=frame, hands=list(raw_hands), fps=self.fps)
        hands = features.compute_all(obs.hands, model=self.model)
        primary = features.select_primary(hands, profile.hand, self._prev_track)
        if primary is not None:
            self._prev_track = primary.raw.track_id
        pf = poses.classify(primary, profile) if primary is not None else None
        stable = self.pose_tracker.update(t, pf)
        ctx = FrameContext(t=t, hands=hands, primary=primary, pose=stable, poseframe=pf, profile=profile)
        ctx.tracker = self.pose_tracker   # for gestures that need recent()

        intents = []
        for g in self.gestures:
            try:
                intents.extend(g.update(ctx) or [])
            except Exception:
                self._error(f"gesto {_name(g)}")
                self._safe(g.reset, f"reset {_name(g)}")

        paused_before = self.paused
        decided, suppressed = self.arbiter.decide(intents, ctx, t)
        dry = bool(getattr(profile, "dry_run", False) or getattr(self.arbiter, "dry_run", False))
        executed = []
        for a in decided:
            name = action_name(a)
            if name in CONTROL_ACTIONS:
                if self.paused == paused_before:   # the arbiter did not toggle it itself
                    self.arbiter.resume() if paused_before else self.arbiter.pause()
                executed.append(name)
                continue
            if dry:                                # reported, not executed
                executed.append(name)
                continue
            try:
                ok = self.perform(name)
            except Exception:
                self._error(f"azione {name}")
                continue
            if ok is not False:
                executed.append(name)
        if self.paused != paused_before:           # the T gesture paused or resumed
            self._set_state("paused" if self.paused else "on")
            if self.on_pause:
                self._safe(self.on_pause, "on_pause", self.paused)

        statuses = []
        for g in self.gestures:
            st = self._safe(g.status, f"stato {_name(g)}")
            if st is not None:
                statuses.append(st)
        return FrameReport(obs=obs, ctx=ctx, statuses=statuses, actions=executed,
                           suppressed=list(suppressed), app_state="paused" if self.paused else "on")


def _debug():
    """py -m gesturescroll.engine --debug : prints the actions instead of executing them."""
    from pathlib import Path
    from . import offline
    from .config import load_config
    from .profile import load_profile
    from .tracker import HandTracker

    offline.install()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    root = Path(__file__).resolve().parent.parent
    cfg = load_config(root / "config.json")
    profile = load_profile()

    def show(report):
        if report is not None and (report.actions or report.suppressed):
            print(f"{report.obs.t:9.2f} {report.ctx.pose.label:10} azioni={report.actions} "
                  f"soppresse={report.suppressed}", flush=True)

    e = Engine(cfg, profile, lambda: HandTracker(cfg, root / "models" / "hand_landmarker.task"),
               perform=lambda a: print("azione", a, flush=True), observers=[show],
               on_error=lambda m: print(m, flush=True))
    e.start()
    print("In ascolto. Ctrl+C per uscire.", flush=True)
    try:
        while e.running:
            time.sleep(0.2)
    except KeyboardInterrupt:
        e.stop()


if __name__ == "__main__" and "--debug" in sys.argv:
    _debug()
