"""The window: its pictures, its thread-safe face and the calibration run it drives (no Tk loop)."""
import threading
import time
import unittest
from unittest import mock

import numpy as np

from gesturescroll import calibration, glyphs, theme, window
from gesturescroll.gestures import GESTURE_NAMES
from gesturescroll.profile import Profile
from gesturescroll.recorder import STEPS_CALIBRAZIONE
from tests.fakes import pose_hand, raw_hand


class PictureTests(unittest.TestCase):
    def test_every_gesture_has_a_card_and_a_picture(self):
        self.assertEqual(set(window.CARDS), set(GESTURE_NAMES))
        for name in GESTURE_NAMES:
            for dim in (False, True):
                img = glyphs.gesture_art(name, 200, 80, dim)
                self.assertEqual(img.size, (200, 80))
                self.assertIsNotNone(img.getbbox())

    def test_every_calibration_step_has_a_pose(self):
        for step in STEPS_CALIBRAZIONE:
            self.assertIsNotNone(glyphs.pose_art(window.STEP_POSE[step[0]], 60).getbbox())

    def test_live_picture(self):
        hand = raw_hand(pose_hand("open"))
        frame = np.zeros((360, 640, 3), np.uint8)
        img = window.compose(frame, [hand, raw_hand(pose_hand("fist"))], hand, 800, 450)
        self.assertEqual(img.size, (800, 450))
        self.assertGreater(np.asarray(img).max(), 200)      # the hand is drawn ...
        self.assertEqual(frame.max(), 0)                    # ... on a copy
        window.compose(frame, [], None, 320, 180)

    def test_fit_keeps_the_shape(self):
        self.assertEqual(window.fit(1600, 1000), (1600, 900))
        self.assertEqual(window.fit(1600, 450), (800, 450))

    def test_icons(self):
        for state in ("on", "paused", "lost", "off"):
            self.assertEqual(theme.app_icon(32, state).size, (32, 32))


class FaceTests(unittest.TestCase):
    def test_no_thread_until_opened_and_no_frame_kept_while_hidden(self):
        w = window.Window(app=None)
        self.assertFalse(w.enabled)
        self.assertIsNone(w._thread)
        w.on_report(object())                # hidden: the image is not even held
        self.assertIsNone(w.report)
        w.on_report(None)
        w.close()

    def test_enabled_is_the_live_page(self):
        w = window.Window(app=None)
        with mock.patch.object(w, "_run"):
            w.enabled = True
            self.assertTrue(w.enabled)
            w.open("guida")
            self.assertFalse(w.enabled)
            w.enabled = False
            self.assertFalse(w.visible)


class FakeRecorder:
    def __init__(self, error=None):
        self.hand, self.error, self.live = "right", error, None
        self.frames, self.segments = [], []
        self.ready, self.stop = threading.Event(), threading.Event()

    def capture(self):
        if not self.error:
            self.ready.set()
            self.stop.wait(5)

    def save(self, suffix=None):
        return "registrazione.json"


class CalibrationRunTests(unittest.TestCase):
    def finish(self, fit):
        run = calibration.CalibrationRun(FakeRecorder(), Profile(), steps=[("lettura", "Leggi", 1, None, 0)])
        run.start()
        run.rec.ready.wait(2)
        self.assertEqual(run.tick(0.0).title, "Framing")
        run.session.choose("continua", 1.0)
        for t in (2.0, 9.0, 11.0):
            run.tick(t)
        self.assertEqual(run.session.phase, "check")       # no hand seen: redo or go on
        run.session.choose("avanti", 12.0)
        with mock.patch.object(calibration, "fit_profile", fit), \
                mock.patch.object(calibration, "format_report", lambda r: ""):
            self.assertIsNone(run.tick(12.1))
            deadline = time.monotonic() + 3
            while run.stage == "analysis" and time.monotonic() < deadline:
                time.sleep(0.01)
        run.close()
        self.assertFalse(run._camera.is_alive())           # the webcam is free again
        return run

    def test_whole_run(self):
        run = self.finish(lambda path, base: (base, {"gestures": {}}))
        self.assertEqual(run.stage, "result")

    def test_analysis_failure_is_an_error_not_a_crash(self):
        with self.assertLogs("gesturescroll.calibration", "ERROR"):
            run = self.finish(mock.Mock(side_effect=ValueError("dati vuoti")))
        self.assertEqual(run.stage, "error")
        self.assertIn("dati vuoti", run.error)

    def test_webcam_failure(self):
        run = calibration.CalibrationRun(FakeRecorder(error="occupata"), Profile())
        run.start()
        self.assertIsNone(run.tick(0.0))
        self.assertEqual((run.stage, run.error), ("error", "occupata"))
        run.close()


if __name__ == "__main__":
    unittest.main()
