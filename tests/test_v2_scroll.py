import unittest

from gesturescroll.gestures.scroll import ScrollController
from tests.gesture_fakes import Driver, feat

FPS = (15, 26, 30)


def beckon(d, fps, peak=160.0, rp=180.0, rp_peak=None, hold=0.4, base=95.0):
    """Reading pose, index+middle curl to `peak`, held, then back (ring/pinky at rp)."""
    rp_peak = rp if rp_peak is None else rp_peak

    def ramp(a, b, ra, rb):
        return lambda x: feat((a + (b - a) * x, a + (b - a) * x, ra + (rb - ra) * x, ra + (rb - ra) * x))
    d.run(0.15, fps, ramp(base, peak, rp, rp_peak))
    d.run(hold, fps, feat((peak, peak, rp_peak, rp_peak)))
    d.run(0.15, fps, ramp(peak, base, rp_peak, rp))


class HoldTests(unittest.TestCase):
    def test_fist_scrolls_up_every_frame_at_any_fps(self):
        for fps in FPS:
            with self.subTest(fps=fps):
                d = Driver(ScrollController())
                d.run(1.0, fps, feat("reading"))
                start = d.t
                d.run(2.0, fps, feat("fist"), "fist")
                first = d.first("hold_up")
                self.assertIsNotNone(first)
                # stable after 0.25 s, then confirm_s 0.1
                self.assertGreaterEqual(first - start, 0.3)
                self.assertLessEqual(first - start, 0.35 + 2.0 / fps)
                after = [acts for t, acts, _ in d.log if t >= first]
                self.assertTrue(all(a == ["hold_up"] for a in after))
                self.assertEqual(d.count("hold_down"), 0)

    def test_two_fingers_up_scroll_down(self):
        d = Driver(ScrollController())
        d.run(1.0, 26, feat("reading"))
        d.run(2.0, 26, feat("two_up"), "two_up")
        self.assertGreater(d.count("hold_down"), 40)
        self.assertEqual(d.count("hold_up"), 0)

    def test_a_grasp_shorter_than_confirm_does_not_scroll(self):
        d = Driver(ScrollController())
        d.profile.gestures["scroll"]["confirm_s"] = 0.5
        d.run(1.0, 26, feat("reading"))
        d.run(0.5, 26, feat("fist"), "fist")      # stable for ~0.35 s only
        d.run(1.0, 26, feat("reading"))
        self.assertEqual(d.count("hold_up"), 0)

    def test_short_loss_stops_output_then_resumes_at_once(self):
        for fps in (15, 26):
            with self.subTest(fps=fps):
                d = Driver(ScrollController())
                d.run(1.0, fps, feat("reading"))
                d.run(1.0, fps, feat("fist"), "fist")
                lost = d.t
                d.run(0.6, fps, None)
                during = [(t - lost, acts) for t, acts, _ in d.log if t > lost]
                self.assertTrue(all(acts == ["hold_up"] for dt, acts in during if dt <= 0.15 - 1e-9))
                self.assertTrue(all(acts == [] for dt, acts in during if dt > 0.15 + 1e-9))
                back = d.t
                d.step(feat("fist"), "fist", 1.0 / fps)
                self.assertEqual(d.log[-1][1], ["hold_up"])    # no re-arming inside the grace
                self.assertEqual(d.count("hold_up", since=back), 1)

    def test_loss_beyond_grace_ends_the_hold(self):
        d = Driver(ScrollController())
        d.run(1.0, 26, feat("reading"))
        d.run(1.0, 26, feat("fist"), "fist")
        d.run(1.3, 26, None)
        back = d.t
        d.step(feat("fist"), "fist", 1 / 26)
        self.assertEqual(d.log[-1][1], [])                    # must arm again
        d.run(0.5, 26, feat("fist"), "fist")
        self.assertGreater(d.count("hold_up", since=back), 0)

    def test_direction_switch_passes_through_idle(self):
        d = Driver(ScrollController())
        d.run(1.0, 26, feat("reading"))
        d.run(1.0, 26, feat("fist"), "fist")
        d.run(1.0, 26, feat("two_up"), "two_up")
        seq = [acts for _, acts, _ in d.log]
        self.assertTrue(all(len(a) <= 1 for a in seq))
        last_up = max(i for i, a in enumerate(seq) if a == ["hold_up"])
        first_down = min(i for i, a in enumerate(seq) if a == ["hold_down"])
        self.assertLess(last_up, first_down)
        self.assertTrue(all(a == [] for a in seq[last_up + 1:first_down]))

    def test_status_reports_phase(self):
        g = ScrollController()
        d = Driver(g)
        d.run(1.0, 26, feat("reading"))
        self.assertEqual(g.status().phase, "idle")
        d.run(0.15, 26, feat("fist"), "fist")
        self.assertEqual(g.status().phase, "candidate")
        d.run(1.0, 26, feat("fist"), "fist")
        st = g.status()
        self.assertEqual((st.name, st.phase), ("scroll", "active"))
        self.assertIn("scorro su", st.detail)
        d.profile.disable("scroll")
        d.profile.disable("beckon")
        self.assertEqual(g.status().phase, "off")


class BeckonTests(unittest.TestCase):
    def test_one_glide_per_beckon_at_any_fps(self):
        for fps in FPS:
            with self.subTest(fps=fps):
                d = Driver(ScrollController())
                d.run(1.0, fps, feat("reading"))
                for _ in range(3):
                    beckon(d, fps)
                    d.run(1.0, fps, feat("reading"))
                self.assertEqual(d.count("glide_down"), 3)
                self.assertEqual(d.count("hold_up") + d.count("hold_down"), 0)

    def test_glide_waits_for_the_pending_window(self):
        d = Driver(ScrollController())
        d.run(1.0, 26, feat("reading"))
        beckon(d, 26)
        back = d.t
        d.run(1.0, 26, feat("reading"))
        delay = d.first("glide_down") - back
        self.assertGreater(delay, 0.2)
        self.assertLess(delay, 0.45)

    def test_whole_hand_closing_is_not_a_beckon(self):
        d = Driver(ScrollController())
        d.run(1.0, 26, feat((95, 95, 140, 140)))
        beckon(d, 26, peak=160.0, rp=140.0, rp_peak=205.0)
        d.run(1.0, 26, feat("reading"))
        self.assertEqual(d.count("glide_down"), 0)

    def test_curl_into_a_fist_is_not_a_beckon(self):
        d = Driver(ScrollController())
        d.run(1.0, 26, feat("reading"))
        beckon(d, 26, peak=235.0)
        d.run(1.0, 26, feat("reading"))
        self.assertEqual(d.count("glide_down"), 0)

    def test_calm_beckon_held_curled_is_one_glide(self):
        # curl, hold ~0.7 s (the top of the user's range), release; the held curl creeps by a few
        # degrees, so the single highest sample is at the end (or the start) of the plateau
        for fps in FPS:
            for creep in (8.0, -8.0):
                with self.subTest(fps=fps, creep=creep):
                    d = Driver(ScrollController())
                    d.run(1.0, fps, feat("reading"))
                    up = lambda x: feat((95 + 60 * x, 95 + 60 * x, 180, 180))   # noqa: E731
                    d.run(0.2, fps, up)
                    d.run(0.7, fps, lambda x: feat((155 + creep * x, 155 + creep * x, 180, 180)))
                    end = 155 + creep
                    d.run(0.2, fps, lambda x: feat((end + (95 - end) * x, end + (95 - end) * x, 180, 180)))
                    d.run(1.0, fps, feat("reading"))
                    self.assertEqual(d.count("glide_down"), 1)

    def test_slow_return_is_not_a_beckon(self):
        d = Driver(ScrollController())
        d.run(1.0, 26, feat("reading"))
        beckon(d, 26, hold=1.2)
        d.run(1.0, 26, feat("reading"))
        self.assertEqual(d.count("glide_down"), 0)

    def test_no_beckon_right_after_a_hold(self):
        d = Driver(ScrollController())
        d.run(1.0, 26, feat("reading"))
        d.run(1.0, 26, feat("two_up"), "two_up")
        beckon(d, 26, hold=0.1)          # lowering the fingers after a hold
        d.run(1.0, 26, feat("reading"))
        self.assertEqual(d.count("glide_down"), 0)

    def test_no_beckon_as_the_hand_appears(self):
        d = Driver(ScrollController())
        d.run(0.5, 26, None)
        beckon(d, 26, hold=0.05)
        d.run(1.0, 26, feat("reading"))
        self.assertEqual(d.count("glide_down"), 0)

    def test_fist_forming_cancels_the_pending_glide(self):
        d = Driver(ScrollController())
        d.run(1.0, 26, feat("reading"))
        beckon(d, 26)
        d.run(1.0, 26, feat("fist"), "fist")
        self.assertEqual(d.count("glide_down"), 0)
        self.assertGreater(d.count("hold_up"), 0)


if __name__ == "__main__":
    unittest.main()
