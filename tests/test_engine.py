"""Engine wiring with fake trackers, gestures and arbiters (no camera, no real input)."""
import threading
import time
import unittest

from gesturescroll.config import Config
from gesturescroll.engine import Engine
from gesturescroll.profile import Profile
from gesturescroll.tracker import CameraError
from gesturescroll.types import FrameReport, GestureStatus, Intent
from tests.fakes import pose_hand, raw_hand


def two_hands(t):
    """The user's right hand making a fist and the left hand resting further left."""
    return [raw_hand(pose_hand("fist", center=(0.65, 0.6)), "Right", track_id=1),
            raw_hand(pose_hand("open", center=(0.25, 0.7), width=0.12), "Left", track_id=2)]


class FakeTracker:
    """read_all() yields `frames` items: (hands, frame, t_capture); then fails or ends."""

    def __init__(self, n=20, start=1000.0, dt=1 / 26, hands=two_hands, fail_after=None, fail_open=False):
        self.n, self.t, self.dt, self.hands = n, start, dt, hands
        self.fail_after, self.fail_open = fail_after, fail_open
        self.opened = self.closed = False
        self.reads = 0
        self.done = threading.Event()

    def open(self):
        if self.fail_open:
            raise CameraError("webcam occupata")
        self.opened = True

    def read_all(self):
        if self.fail_after is not None and self.reads >= self.fail_after:
            raise CameraError("la webcam ha smesso di rispondere")
        if self.reads >= self.n:
            self.done.set()
            time.sleep(0.01)
            return [], None, self.t
        self.reads += 1
        self.t += self.dt
        return self.hands(self.t), "frame", self.t

    def close(self):
        self.closed = True


class FakeGesture:
    def __init__(self, name="scroll", group="scroll", script=None, boom=False):
        self.name, self.group = name, group
        self.script = script or (lambda ctx: [])
        self.boom = boom
        self.ctxs = []
        self.resets = 0

    def update(self, ctx):
        self.ctxs.append(ctx)
        if self.boom:
            raise RuntimeError("gesto rotto")
        return self.script(ctx)

    def status(self):
        return GestureStatus(self.name, "active" if self.ctxs else "idle", 1.0, "pugno")

    def reset(self):
        self.resets += 1


class FakeArbiter:
    """Spec rules 1-2 only: disabled -> "disattivato", paused -> "pausa"; pause_toggle passes.
    toggles=True flips `paused` itself on pause_toggle (as the real arbiter does)."""

    def __init__(self, profile, toggles=False):
        self.profile, self.toggles = profile, toggles
        self.paused = False
        self.dry_run = False

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def decide(self, intents, ctx, t):
        actions, suppressed = [], []
        for i in intents:
            if not self.profile.enabled(i.gesture):
                suppressed.append((i.action, "disattivato"))
            elif i.action == "pause_toggle":
                if self.toggles:
                    self.paused = not self.paused
                actions.append(i.action)
            elif self.paused:
                suppressed.append((i.action, "pausa"))
            else:
                actions.append(i.action)
        return actions, suppressed


def hold(ctx):
    return [Intent("scroll", "hold_up", True, "scroll")] if ctx.primary is not None else []


class EngineTestBase(unittest.TestCase):
    def make(self, tracker_factory, gestures=None, arbiter=None, perform=None, **kw):
        self.profile = Profile()
        self.performed, self.reports, self.states, self.errors, self.pauses = [], [], [], [], []
        self.gestures = gestures if gestures is not None else [FakeGesture(script=hold)]
        self.arbiter = arbiter or FakeArbiter(self.profile)
        e = Engine(Config(), self.profile, tracker_factory, perform=perform or self.performed.append,
                   observers=[self.reports.append], gestures=self.gestures, arbiter=self.arbiter,
                   on_state=self.states.append, on_error=self.errors.append, on_pause=self.pauses.append,
                   model=False, **kw)
        return e

    def run_until(self, e, cond, timeout=3.0):
        e.start()
        deadline = time.monotonic() + timeout
        while not cond() and time.monotonic() < deadline:
            time.sleep(0.01)
        e.stop()
        self.assertTrue(cond(), "condizione non raggiunta in tempo")


class EnginePipelineTests(EngineTestBase):
    def test_reports_reach_observers_with_actions_and_statuses(self):
        tr = FakeTracker(n=15)
        e = self.make(lambda: tr)
        self.run_until(e, tr.done.is_set)
        frames = [r for r in self.reports if r is not None]
        self.assertEqual(len(frames), 15)
        self.assertIsNone(self.reports[-1])                  # end of stream
        self.assertTrue(all(isinstance(r, FrameReport) for r in frames))
        self.assertEqual(self.performed, ["hold_up"] * 15)
        self.assertEqual(frames[0].actions, ["hold_up"])
        self.assertEqual(frames[0].statuses[0].name, "scroll")
        self.assertEqual(frames[0].app_state, "on")
        self.assertTrue(tr.closed)
        self.assertFalse(e.running)
        self.assertEqual(self.states[0], "on")
        self.assertEqual(self.states[-1], "off")

    def test_capture_time_is_the_timestamp(self):
        tr = FakeTracker(n=5, start=500.0, dt=0.04)
        e = self.make(lambda: tr)
        self.run_until(e, tr.done.is_set)
        ts = [c.t for c in self.gestures[0].ctxs]
        self.assertEqual(len(ts), 5)
        self.assertAlmostEqual(ts[0], 500.04)
        self.assertAlmostEqual(ts[-1], 500.2)
        frames = [r for r in self.reports if r is not None]
        self.assertAlmostEqual(frames[-1].obs.t, 500.2)
        self.assertAlmostEqual(frames[-1].obs.fps, 25.0, delta=0.5)

    def test_two_hands_all_seen_primary_is_the_right_one(self):
        tr = FakeTracker(n=10)
        e = self.make(lambda: tr)
        self.run_until(e, tr.done.is_set)
        ctx = self.gestures[0].ctxs[-1]
        self.assertEqual(len(ctx.hands), 2)
        self.assertEqual(ctx.primary.raw.label, "Right")
        self.assertIs(ctx.tracker, e.pose_tracker)
        self.assertEqual(ctx.poseframe.label, "fist")
        frames = [r for r in self.reports if r is not None]
        self.assertEqual(frames[-1].ctx.pose.label, "fist")    # stable after 0.25 s
        self.assertEqual(len(frames[-1].obs.hands), 2)

    def test_left_hand_profile_follows_the_left_hand(self):
        tr = FakeTracker(n=5)
        e = self.make(lambda: tr)
        self.profile.hand = "left"
        self.run_until(e, tr.done.is_set)
        self.assertEqual(self.gestures[0].ctxs[-1].primary.raw.label, "Left")

    def test_no_hand_no_primary(self):
        tr = FakeTracker(n=5, hands=lambda t: [])
        e = self.make(lambda: tr)
        self.run_until(e, tr.done.is_set)
        self.assertIsNone(self.gestures[0].ctxs[-1].primary)
        self.assertFalse(self.gestures[0].ctxs[-1].pose.hand_present)
        self.assertEqual(self.performed, [])


class EngineIsolationTests(EngineTestBase):
    def test_perform_errors_do_not_stop_the_engine(self):
        def boom(action):
            raise OSError("SendInput rotto")
        tr = FakeTracker(n=10)
        e = self.make(lambda: tr, perform=boom)
        with self.assertLogs("gesturescroll.engine", "ERROR"):
            self.run_until(e, tr.done.is_set)
        frames = [r for r in self.reports if r is not None]
        self.assertEqual(len(frames), 10)
        self.assertTrue(all(r.actions == [] for r in frames))   # not executed, not reported

    def test_perform_false_is_not_reported_as_executed(self):
        tr = FakeTracker(n=3)
        e = self.make(lambda: tr, perform=lambda a: False)
        self.run_until(e, tr.done.is_set)
        self.assertTrue(all(r.actions == [] for r in self.reports if r is not None))

    def test_gesture_error_is_isolated_and_resets_it(self):
        bad = FakeGesture("swipe", "system", boom=True)
        good = FakeGesture(script=hold)
        tr = FakeTracker(n=6)
        e = self.make(lambda: tr, gestures=[bad, good])
        with self.assertLogs("gesturescroll.engine", "ERROR"):
            self.run_until(e, tr.done.is_set)
        self.assertEqual(bad.resets, 6)
        self.assertEqual(self.performed, ["hold_up"] * 6)

    def test_observer_error_is_isolated(self):
        tr = FakeTracker(n=5)
        e = self.make(lambda: tr)
        seen = []

        def broken(report):
            raise ValueError("anteprima rotta")
        e.observers = [broken, seen.append]
        with self.assertLogs("gesturescroll.engine", "ERROR"):
            self.run_until(e, tr.done.is_set)
        self.assertEqual(len([r for r in seen if r is not None]), 5)


class EnginePauseTests(EngineTestBase):
    def pause_once(self, ctx):
        if len(self._g.ctxs) == 3:
            return [Intent("pause", "pause_toggle", False, "control")]
        return []

    def run_pause(self, toggles):
        self._g = FakeGesture("pause", "control")
        self._g.script = self.pause_once
        tr = FakeTracker(n=8)
        e = self.make(lambda: tr, gestures=[self._g, FakeGesture(script=hold)])
        e.arbiter.toggles = toggles
        self.run_until(e, tr.done.is_set)
        return e

    def test_pause_gesture_with_arbiter_that_toggles(self):
        e = self.run_pause(True)
        self.assertTrue(e.paused)
        self.assertEqual(self.pauses, [True])
        self.assertEqual(self.performed, ["hold_up"] * 2)   # frames 1-2; from frame 3 paused
        frames = [r for r in self.reports if r is not None]
        self.assertEqual(frames[2].actions, ["pause_toggle"])
        self.assertEqual(frames[-1].app_state, "paused")
        self.assertIn(("hold_up", "pausa"), frames[-1].suppressed)

    def test_pause_gesture_with_arbiter_that_does_not_toggle(self):
        e = self.run_pause(False)
        self.assertTrue(e.paused)            # the engine flipped it, exactly once
        self.assertEqual(self.pauses, [True])

    def test_set_paused_from_hotkey(self):
        tr = FakeTracker(n=4)
        e = self.make(lambda: tr)
        e.set_paused(True)
        self.run_until(e, tr.done.is_set)
        self.assertEqual(self.performed, [])
        self.assertIn("paused", self.states)

    def test_disabled_gesture_is_suppressed(self):
        tr = FakeTracker(n=4)
        e = self.make(lambda: tr)
        self.profile.disable("scroll")
        self.run_until(e, tr.done.is_set)
        self.assertEqual(self.performed, [])
        self.assertIn(("hold_up", "disattivato"), [r for r in self.reports if r is not None][-1].suppressed)

    def test_dry_run_reports_without_executing(self):
        tr = FakeTracker(n=4)
        e = self.make(lambda: tr)
        self.profile.dry_run = True
        self.run_until(e, tr.done.is_set)
        self.assertEqual(self.performed, [])
        self.assertEqual([r for r in self.reports if r is not None][-1].actions, ["hold_up"])


class SupervisorTests(EngineTestBase):
    def test_retries_until_the_camera_opens(self):
        trackers = [FakeTracker(fail_open=True), FakeTracker(fail_open=True), FakeTracker(n=5)]
        made = []

        def factory():
            made.append(trackers[len(made)])
            return made[-1]
        e = self.make(factory, backoff=(0.01, 0.02))
        with self.assertLogs("gesturescroll.engine", "WARNING"):
            self.run_until(e, trackers[2].done.is_set)
        self.assertEqual(len(made), 3)
        self.assertEqual(self.performed, ["hold_up"] * 5)
        self.assertEqual(self.states[:5], ["on", "lost", "retrying", "lost", "retrying"])
        self.assertIn("on", self.states[5:])
        self.assertEqual(self.errors, [])        # not 2 minutes yet: no toast

    def test_camera_lost_mid_stream_is_reopened(self):
        first, second = FakeTracker(n=50, fail_after=3), FakeTracker(n=4)
        made = []

        def factory():
            made.append(first if not made else second)
            return made[-1]
        e = self.make(factory, backoff=(0.01,))
        with self.assertLogs("gesturescroll.engine", "WARNING"):
            self.run_until(e, second.done.is_set)
        self.assertTrue(first.closed)
        self.assertEqual(len([r for r in self.reports if r is not None]), 7)

    def test_toast_after_two_minutes(self):
        clock = [0.0]

        def factory():
            clock[0] += 50.0            # every attempt "takes" 50 s
            return FakeTracker(fail_open=True)
        e = self.make(factory, backoff=(0.001,), clock=lambda: clock[0])
        with self.assertLogs("gesturescroll.engine", "WARNING"):
            self.run_until(e, lambda: bool(self.errors))
        self.assertEqual(len(self.errors), 1)
        self.assertIn("Webcam unavailable", self.errors[0])

    def test_stop_during_backoff_is_quick(self):
        e = self.make(lambda: FakeTracker(fail_open=True), backoff=(30.0,))
        with self.assertLogs("gesturescroll.engine", "WARNING"):
            e.start()
            time.sleep(0.1)
            t0 = time.monotonic()
            self.assertTrue(e.stop())
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertFalse(e.running)
        self.assertEqual(self.states[-1], "off")

    def test_unexpected_tracker_error_is_retried_too(self):
        class Weird(FakeTracker):
            def read_all(self):
                raise RuntimeError("mediapipe in crisi")
        good = FakeTracker(n=3)
        made = []

        def factory():
            made.append(Weird() if not made else good)
            return made[-1]
        e = self.make(factory, backoff=(0.01,))
        with self.assertLogs("gesturescroll.engine", "ERROR"):
            self.run_until(e, good.done.is_set)
        self.assertEqual(self.performed, ["hold_up"] * 3)


class LazyImportTests(unittest.TestCase):
    def test_engine_module_does_not_import_gestures_or_arbiter(self):
        import gesturescroll.engine as eng
        from pathlib import Path
        src = Path(eng.__file__).read_text(encoding="utf-8")
        top = src.split("def build_gestures")[0]
        self.assertNotIn("from .gestures", top)
        self.assertNotIn("from .arbiter", top)


if __name__ == "__main__":
    unittest.main()
