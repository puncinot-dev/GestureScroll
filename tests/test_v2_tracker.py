import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from gesturescroll.config import Config
from gesturescroll.tracker import HandIdentity, HandTracker, _Grabber, _fourcc_text, crop_16_9, select_hand
from gesturescroll.types import RawHand
from tests.fakes import hand3d

ROOT = Path(__file__).resolve().parent.parent


class CropTests(unittest.TestCase):
    def test_16_9_is_untouched(self):
        f = np.zeros((360, 640, 3), np.uint8)
        self.assertIs(crop_16_9(f), f)

    def test_4_3_loses_top_and_bottom_not_stretched(self):
        f = np.zeros((480, 640, 3), np.uint8)
        f[60, :] = 1          # first kept row
        f[59, :] = 2          # last dropped row
        c = crop_16_9(f)
        self.assertEqual(c.shape[:2], (360, 640))
        self.assertEqual(c[0, 0, 0], 1)

    def test_too_wide_loses_the_sides(self):
        f = np.zeros((360, 800, 3), np.uint8)
        c = crop_16_9(f)
        self.assertEqual(c.shape[:2], (360, 640))
        f2 = np.arange(800)[None, :].repeat(360, 0)
        self.assertEqual(crop_16_9(f2)[0, 0], 80)


def rh(center, label="Right", width=0.16, score=0.9):
    return RawHand(label=label, score=score, lm=hand3d("open", center=center, width=width))


class IdentityTests(unittest.TestCase):
    def test_moving_hand_keeps_its_track(self):
        ident = HandIdentity()
        ids = []
        for k in range(20):
            out = ident.update([rh((0.5 + 0.01 * k, 0.6))], k / 26)
            ids.append(out[0].track_id)
        self.assertEqual(len(set(ids)), 1)
        self.assertGreater(ids[0], 0)

    def test_two_hands_two_tracks(self):
        ident = HandIdentity()
        for k in range(5):
            out = ident.update([rh((0.7, 0.6)), rh((0.3, 0.6), "Left")], k / 26)
        self.assertEqual(len({h.track_id for h in out}), 2)
        self.assertEqual({h.label for h in out}, {"Right", "Left"})

    def test_far_jump_is_a_new_track(self):
        ident = HandIdentity()
        a = ident.update([rh((0.2, 0.6))], 0.0)[0].track_id
        b = ident.update([rh((0.8, 0.6))], 0.04)[0].track_id
        self.assertNotEqual(a, b)

    def test_short_label_flip_is_smoothed(self):
        ident = HandIdentity()
        t = 0.0
        for _ in range(10):
            ident.update([rh((0.6, 0.6))], t)
            t += 1 / 26
        labels = []
        for _ in range(5):      # 0.19 s of "Left" on the same track
            labels.append(ident.update([rh((0.6, 0.6), "Left")], t)[0].label)
            t += 1 / 26
        self.assertEqual(set(labels), {"Right"})
        self.assertEqual(ident.update([rh((0.6, 0.6))], t)[0].label, "Right")

    def test_long_label_flip_is_accepted(self):
        ident = HandIdentity()
        t = 0.0
        for _ in range(10):
            ident.update([rh((0.6, 0.6))], t)
            t += 1 / 26
        labels = []
        for _ in range(12):     # 0.46 s
            labels.append(ident.update([rh((0.6, 0.6), "Left")], t)[0].label)
            t += 1 / 26
        self.assertEqual(labels[0], "Right")
        self.assertEqual(labels[-1], "Left")
        first_left = labels.index("Left")
        self.assertAlmostEqual(first_left / 26, 0.3, delta=1 / 26 + 1e-9)

    def test_duplicate_detection_dropped_keeping_the_larger(self):
        ident = HandIdentity()
        big = rh((0.6, 0.6), width=0.18)
        dup = rh((0.62, 0.61), width=0.14, label="Left")
        out = ident.update([dup, big], 0.0)
        self.assertEqual(len(out), 1)
        self.assertIs(out[0].lm, big.lm)
        far = rh((0.2, 0.6), label="Left")
        self.assertEqual(len(ident.update([big, far], 0.04)), 2)

    def test_world_landmarks_pass_through(self):
        h = RawHand("Right", 0.9, hand3d("open"), world=[(0.0, 0.0, 0.0)] * 21)
        self.assertEqual(HandIdentity().update([h], 0.0)[0].world, h.world)

    def test_select_hand_accepts_rawhands_and_tuples(self):
        r, l = rh((0.7, 0.6)), rh((0.3, 0.6), "Left", score=0.95)
        self.assertIs(select_hand([l, r], "right"), r.lm)
        self.assertIs(select_hand([("Left", 0.9, l.lm), ("Right", 0.8, r.lm)], "right"), r.lm)
        self.assertIs(select_hand([l, r], "any"), l.lm)


class FakeCap:
    """read() returns frames, failures (False) or raises, from a script; then frames forever."""

    def __init__(self, script=(), delay=0.0):
        self.script, self.delay = list(script), delay
        self.released = False
        self.reads = 0
        self.lock = threading.Lock()

    def read(self):
        time.sleep(self.delay)
        with self.lock:
            self.reads += 1
            step = self.script.pop(0) if self.script else "ok"
        if step == "fail":
            return False, None
        if step == "raise":
            raise RuntimeError("driver hiccup")
        return True, np.full((360, 640, 3), self.reads % 255, np.uint8)

    def release(self):
        self.released = True


class GrabberTests(unittest.TestCase):
    def test_transient_failures_are_tolerated(self):
        cap = FakeCap(["fail", "raise", "fail", "ok"], delay=0.005)
        with self.assertLogs("gesturescroll.tracker", "ERROR"):   # the exception is logged
            g = _Grabber(cap, dead_after_s=1.5, retry_sleep=0.005)
            ok, frame, seq, t = g.read(0, timeout=2.0)
        try:
            self.assertTrue(ok)
            self.assertIsNotNone(frame)
            self.assertFalse(g.dead)
            self.assertGreater(t, 0)
            ok2, _, seq2, t2 = g.read(seq, timeout=2.0)
            self.assertTrue(ok2)
            self.assertGreater(seq2, seq)
            self.assertGreaterEqual(t2, t)
        finally:
            self.assertTrue(g.stop())

    def test_dead_only_after_continuous_failures(self):
        clock = [0.0]
        cap = FakeCap(["fail"] * 1000, delay=0.002)

        def fake_clock():
            clock[0] += 0.01     # each failed read "takes" 10 ms
            return clock[0]

        with self.assertLogs("gesturescroll.tracker", "WARNING"):
            g = _Grabber(cap, dead_after_s=1.5, clock=fake_clock, retry_sleep=0.0)
            ok, frame, seq, _ = g.read(0, timeout=5.0)
        try:
            self.assertFalse(ok)
            self.assertTrue(g.dead)
            self.assertGreaterEqual(cap.reads, 150)
        finally:
            g.stop()

    def test_stop_joins_before_release(self):
        cap = FakeCap(delay=0.01)
        g = _Grabber(cap)
        g.read(0, timeout=2.0)
        self.assertTrue(g.stop())
        self.assertFalse(g.thread.is_alive())
        self.assertFalse(cap.released)   # the owner releases it, after the join

    def test_stuck_read_releases_itself(self):
        gate = threading.Event()

        class StuckCap(FakeCap):
            def read(self):
                gate.wait(5)
                return True, np.zeros((360, 640, 3), np.uint8)

        cap = StuckCap()
        g = _Grabber(cap)
        with self.assertLogs("gesturescroll.tracker", "WARNING"):
            self.assertFalse(g.stop(join_s=0.1))
        gate.set()
        g.thread.join(2)
        self.assertTrue(cap.released)


class FakeLandmarker:
    def __init__(self, hands):
        self.hands, self.calls = hands, []

    def detect_for_video(self, image, ts):
        self.calls.append((image.width, image.height, ts))
        pts = lambda lm: [SimpleNamespace(x=x, y=y, z=z) for x, y, z in lm]  # noqa: E731
        return SimpleNamespace(
            hand_landmarks=[pts(lm) for _, lm in self.hands],
            hand_world_landmarks=[pts([(0.01 * i, 0.0, 0.0) for i in range(21)]) for _ in self.hands],
            handedness=[[SimpleNamespace(category_name=lab, score=0.97)] for lab, _ in self.hands])

    def close(self):
        pass


class ReadAllTests(unittest.TestCase):
    def make(self, frame_shape=(480, 640, 3)):
        tr = HandTracker(Config(), ROOT / "models" / "hand_landmarker.task")
        tr.cap = SimpleNamespace(read=lambda: (True, np.full(frame_shape, 120, np.uint8)), release=lambda: None)
        # MediaPipe says "Left" for the person's right hand (the frame is mirrored)
        tr.landmarker = FakeLandmarker([("Left", hand3d("open", center=(0.7, 0.6))),
                                        ("Right", hand3d("open", center=(0.25, 0.6)))])
        return tr

    def test_read_all_returns_rawhands_frame_and_capture_time(self):
        tr = self.make()
        before = time.monotonic()
        hands, frame, t = tr.read_all()
        self.assertTrue(all(isinstance(h, RawHand) for h in hands))
        self.assertEqual({h.label for h in hands}, {"Right", "Left"})
        self.assertTrue(all(h.world is not None and len(h.world) == 21 for h in hands))
        self.assertTrue(all(h.track_id > 0 for h in hands))
        self.assertEqual(frame.shape, (360, 640, 3))          # 4:3 cropped to 16:9
        self.assertGreaterEqual(t, before)
        self.assertEqual(tr.landmarker.calls[0][:2], (640, 360))
        self.assertEqual(tr.landmarker.calls[0][2], max(1, int(t * 1000)))

    def test_timestamps_strictly_increase(self):
        tr = self.make()
        for _ in range(3):
            tr.read_all()
        ts = [c[2] for c in tr.landmarker.calls]
        self.assertEqual(ts, sorted(set(ts)))

    def test_old_read_api(self):
        tr = self.make()
        lm, frame = tr.read()
        self.assertAlmostEqual(lm[9][0], tr.landmarker.hands[0][1][9][0])


class FourccTests(unittest.TestCase):
    def test_real_fourcc_and_media_foundation_code(self):
        mjpg = ord("M") | ord("J") << 8 | ord("P") << 16 | ord("G") << 24
        self.assertEqual(_fourcc_text(float(mjpg)), "MJPG")
        self.assertEqual(_fourcc_text(22.0), "codice 22")   # MSMF: no control characters in the log
        self.assertEqual(_fourcc_text(0), "?")
        self.assertEqual(_fourcc_text(None), "?")


if __name__ == "__main__":
    unittest.main()
