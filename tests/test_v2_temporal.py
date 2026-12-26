import unittest

from gesturescroll.profile import Profile
from gesturescroll.temporal import PoseTracker
from gesturescroll.types import PoseFrame


def run(seq, fps, tracker=None, t0=10.0):
    """seq: [(label or None, seconds)]. Returns (tracker, [(t, StablePose)])."""
    tr = tracker or PoseTracker(Profile())
    out, t, dt = [], t0, 1.0 / fps
    for label, secs in seq:
        n = int(round(secs * fps))
        for _ in range(n):
            out.append((t, tr.update(t, None if label is None else PoseFrame(label))))
            t += dt
    return tr, out


def first_stable(out, label):
    return next((t for t, s in out if s.label == label), None)


class TemporalTests(unittest.TestCase):
    FPS = (15, 26, 30)

    def test_enter_time_is_the_same_at_any_fps(self):
        for fps in self.FPS:
            with self.subTest(fps=fps):
                _, out = run([("other", 1.0), ("fist", 1.0)], fps)
                start = out[int(round(1.0 * fps))][0]
                delay = first_stable(out, "fist") - start
                self.assertGreaterEqual(delay, 0.25 - 1e-9)
                self.assertLessEqual(delay, 0.25 + 1.0 / fps + 1e-9)

    def test_pose_specific_enter_times(self):
        for label, need in (("two_up", 0.3), ("thumb_up", 0.35), ("open", 0.3)):
            _, out = run([("other", 0.5), (label, 1.0)], 26)
            start = out[13][0]
            self.assertAlmostEqual(first_stable(out, label) - start, need, delta=1.0 / 26 + 1e-9)

    def test_other_never_becomes_stable(self):
        _, out = run([("other", 2.0)], 26)
        self.assertTrue(all(s.label == "none" and s.candidate == "" for _, s in out))

    def test_exit_when_the_pose_fades(self):
        for fps in self.FPS:
            with self.subTest(fps=fps):
                _, out = run([("fist", 1.0), ("other", 0.5)], fps)
                end = out[int(round(1.0 * fps))][0]
                gone = next(t for t, s in out if t >= end and s.label == "none")
                self.assertLessEqual(gone - end, 0.2 + 1e-9)

    def test_isolated_odd_frames_do_not_break_a_hold(self):
        tr = PoseTracker(Profile())
        t, labels = 0.0, []
        for i in range(60):          # 26 fps, every 5th frame misread
            s = tr.update(t, "other" if i % 5 == 4 else "fist")
            labels.append(s.label)
            t += 1 / 26
        first = labels.index("fist")
        self.assertTrue(all(l == "fist" for l in labels[first:]))

    def test_noise_frame_does_not_restart_the_candidate(self):
        tr = PoseTracker(Profile())
        tr.update(0.00, "fist")
        tr.update(0.04, "fist")
        tr.update(0.08, "pinch")    # one odd frame
        tr.update(0.12, "fist")
        tr.update(0.16, "fist")
        tr.update(0.20, "fist")
        s = tr.update(0.25, "fist")
        self.assertEqual(s.label, "fist")

    def test_progress_grows_towards_one(self):
        _, out = run([("two_up", 0.25)], 26)
        prog = [s.progress for _, s in out]
        self.assertEqual(out[-1][1].candidate, "two_up")
        self.assertTrue(all(b >= a for a, b in zip(prog, prog[1:])))
        self.assertGreater(prog[-1], 0.6)
        self.assertLessEqual(max(prog), 1.0)

    def test_grace_keeps_the_pose_and_resumes_at_once(self):
        for fps in self.FPS:
            with self.subTest(fps=fps):
                tr, out = run([("fist", 1.0)], fps)
                since = out[-1][1].since
                _, lost = run([(None, 0.6)], fps, tr, t0=out[-1][0] + 1 / fps)
                self.assertTrue(all(s.label == "fist" and not s.hand_present for _, s in lost))
                self.assertGreater(lost[-1][1].lost_for, 0.5)
                _, back = run([("fist", 0.1)], fps, tr, t0=lost[-1][0] + 1 / fps)
                self.assertEqual(back[0][1].label, "fist")      # first frame back: still the same hold
                self.assertEqual(back[0][1].since, since)
                self.assertTrue(back[0][1].hand_present)
                self.assertEqual(back[0][1].lost_for, 0.0)

    def test_after_the_grace_the_pose_is_gone(self):
        for fps in self.FPS:
            with self.subTest(fps=fps):
                tr, out = run([("fist", 1.0), (None, 1.2)], fps)
                self.assertEqual(out[-1][1].label, "none")
                _, back = run([("fist", 0.1)], fps, tr, t0=out[-1][0] + 1 / fps)
                self.assertEqual(back[0][1].label, "none")       # must build up again

    def test_a_different_pose_after_a_loss_ends_the_old_one(self):
        tr, out = run([("fist", 1.0), (None, 0.4)], 26)
        _, back = run([("two_up", 0.5)], 26, tr, t0=out[-1][0] + 1 / 26)
        self.assertEqual(back[0][1].label, "none")
        self.assertEqual(back[-1][1].label, "two_up")

    def test_recent(self):
        tr, out = run([("other", 1.0), ("fist", 0.2)], 26)
        t = out[-1][0]
        self.assertAlmostEqual(tr.recent("fist", 0.19, t), 1.0)
        self.assertAlmostEqual(tr.recent("fist", 0.4, t), 5 / 11, delta=0.1)
        self.assertEqual(tr.recent("two_up", 1.0, t), 0.0)
        self.assertEqual(PoseTracker(Profile()).recent("fist", 1.0), 0.0)

    def test_thresholds_come_from_the_profile(self):
        p = Profile()
        p.poses["enter_s_fist"] = 0.6
        _, out = run([("fist", 1.0)], 26, PoseTracker(p))
        self.assertAlmostEqual(first_stable(out, "fist") - out[0][0], 0.6, delta=1 / 26 + 1e-9)


if __name__ == "__main__":
    unittest.main()
