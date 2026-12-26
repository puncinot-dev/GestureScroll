import unittest

from gesturescroll.gestures import CLASSES, GESTURE_NAMES, Pause, Swipe, Volume, Zoom, build
from gesturescroll.profile import DEFAULT_GESTURES, Profile
from gesturescroll.types import GestureStatus
from tests.gesture_fakes import Driver, feat

W = 0.15     # knuckle width of the fake hands


def stroke(d, fps, dx, dy, secs=0.25, start=(1.0, 0.6), flex="open", label="open"):
    """Hand still, then moving dx, dy widths in `secs`, then still again."""
    x0, y0 = start
    d.run(0.6, fps, feat(flex, (x0, y0)), label)
    d.run(secs, fps, lambda k: feat(flex, (x0 + dx * W * k, y0 + dy * W * k)), label)
    d.run(0.6, fps, feat(flex, (x0 + dx * W, y0 + dy * W)), label)
    return x0 + dx * W, y0 + dy * W


class BuildTests(unittest.TestCase):
    def test_build_gives_every_gesture(self):
        gs = build(Profile())
        self.assertEqual([type(g) for g in gs], list(CLASSES))
        for g in gs:
            self.assertIn(g.group, ("scroll", "system", "control"))
            self.assertIsInstance(g.status(), GestureStatus)
            self.assertEqual(g.update(Driver([]).last_ctx or _empty_ctx()), [])
            g.reset()

    def test_names_cover_the_profile(self):
        self.assertEqual(set(GESTURE_NAMES), set(DEFAULT_GESTURES))
        self.assertTrue(all(isinstance(v, str) and v for v in GESTURE_NAMES.values()))


def _empty_ctx():
    d = Driver([])
    d.step(None)
    return d.last_ctx


class SwipeTests(unittest.TestCase):
    def test_four_directions(self):
        for dx, dy, want in ((3, 0, "app_next"), (-3, 0, "app_prev"), (0, -3, "task_view"), (0, 3, "show_desktop")):
            for fps in (15, 26):
                with self.subTest(want=want, fps=fps):
                    d = Driver(Swipe())
                    stroke(d, fps, dx, dy)
                    self.assertEqual(d.actions(), [want])
                    self.assertEqual(d.log[-1][1], [])

    def test_intents_carry_the_direction_key(self):
        d = Driver(Swipe())
        d.run(0.6, 26, feat("open", (1.0, 0.6)), "open")
        out = []
        g = d.gestures[0]
        for k in range(8):
            d.t += 1 / 26
            from gesturescroll.types import FrameContext, PoseFrame
            f = feat("open", (1.0 + 3 * W * k / 7, 0.6))
            ctx = FrameContext(d.t, [f], f, d.tracker.update(d.t, PoseFrame("open")), PoseFrame("open"), d.profile)
            out += g.update(ctx)
        self.assertEqual([(i.gesture, i.action, i.group, i.continuous) for i in out],
                         [("swipe_right", "app_next", "system", False)])

    def test_slow_drift_is_not_a_swipe(self):
        d = Driver(Swipe())
        stroke(d, 26, 4, 0, secs=3.0)
        self.assertEqual(d.actions(), [])

    def test_short_or_diagonal_strokes_are_not_swipes(self):
        for dx, dy in ((1.8, 0), (3, 2)):
            d = Driver(Swipe())
            stroke(d, 26, dx, dy)
            self.assertEqual(d.actions(), [], (dx, dy))

    def test_a_moving_fist_is_not_a_swipe(self):
        d = Driver(Swipe())
        stroke(d, 26, 3, 0, flex="fist", label="fist")
        self.assertEqual(d.actions(), [])

    def test_tracking_gap_is_bridged(self):
        # fast strokes blur: the hand is lost for 0.33 s and comes back displaced
        for fps in (15, 26):
            with self.subTest(fps=fps):
                d = Driver(Swipe())
                d.run(0.6, fps, feat("open", (1.0, 0.6)), "open")
                d.run(0.33, fps, None)
                d.run(0.5, fps, feat("open", (1.0 + 3 * W, 0.6), track=2), "open")
                self.assertEqual(d.actions(), ["app_next"])

    def test_leaving_through_the_bottom_edge_and_coming_back_aside_is_not_a_swipe(self):
        # the hand drops out of the frame, then comes back about 20% of the frame to one side
        for fps in (15, 26):
            for dx in (2.5, -2.5):
                with self.subTest(fps=fps, dx=dx):
                    d = Driver(Swipe())
                    d.run(0.6, fps, feat("open", (1.0, 0.8)), "open")
                    d.run(0.25, fps, lambda k: feat("open", (1.0, 0.8 + 0.85 * W * k)), "open")
                    d.run(0.3, fps, None)
                    d.run(0.3, fps, lambda k: feat("open", (1.0 + dx * W, 0.8 + 0.85 * W * (1 - k)), track=2), "open")
                    d.run(0.5, fps, feat("open", (1.0 + dx * W, 0.8), track=2), "open")
                    self.assertEqual(d.actions(), [])

    def test_rising_hand_across_a_gap_is_not_a_swipe(self):
        # abbassa_mano: the hand rises from below the frame, is lost, reappears up and to the side
        for fps in (15, 26):
            with self.subTest(fps=fps):
                d = Driver(Swipe())
                d.run(0.6, fps, feat("open", (1.0, 0.96)), "open")
                d.run(0.3, fps, lambda k: feat("open", (1.0 + 0.43 * W * k, 0.96 - 0.75 * W * k)), "open")
                d.run(0.27, fps, None)
                x, y = 1.0 + 0.43 * W, 0.96 - 0.75 * W
                d.run(0.5, fps, feat("open", (x + 2.33 * W, y - 0.8 * W), track=2), "open")
                self.assertEqual(d.actions(), [])

    def test_long_gap_is_not_a_swipe(self):
        d = Driver(Swipe())
        d.run(0.6, 26, feat("open", (1.0, 0.6)), "open")
        d.run(0.6, 26, None)
        d.run(0.5, 26, feat("open", (1.0 + 3 * W, 0.6)), "open")
        self.assertEqual(d.actions(), [])

    def test_return_stroke_does_not_fire_the_opposite(self):
        d = Driver(Swipe())
        x, y = stroke(d, 26, 3, 0)
        d.run(0.3, 26, lambda k: feat("open", (x - 3 * W * k, y)), "open")
        d.run(0.5, 26, feat("open", (x - 3 * W, y)), "open")
        self.assertEqual(d.actions(), ["app_next"])

    def test_no_swipe_right_after_a_scroll_hold(self):
        d = Driver(Swipe())
        d.run(1.0, 26, feat("fist", (1.0, 0.6)), "fist")
        d.run(0.3, 26, lambda k: feat("open", (1.0 + 3 * W * k, 0.6)), "open")
        self.assertEqual(d.actions(), [])

    def test_no_swipe_during_a_T(self):
        d = Driver(Swipe())
        other = feat("open", (0.5, 0.6), probs={"timeout": 0.95}, label="Left", track=9)
        d.run(0.6, 26, feat("open", (1.0, 0.6)), "open", others=[other])
        d.run(0.3, 26, lambda k: feat("open", (1.0 + 3 * W * k, 0.6)), "open")
        self.assertEqual(d.actions(), [])

    def test_the_swiping_hand_turning_edge_on_is_not_a_T(self):
        # mid-stroke the hand goes edge-on and the model gives it p(T) 0.74-0.93 for a few frames
        d = Driver(Swipe())
        d.run(0.6, 26, feat("open", (1.0, 0.6)), "open")
        d.run(0.25, 26, lambda k: feat("open", (1.0 + 3 * W * k, 0.6), probs={"timeout": 0.9 if k > 0.5 else 0.2}), "open")
        d.run(0.5, 26, feat("open", (1.0 + 3 * W, 0.6)), "open")
        self.assertEqual(d.actions(), ["app_next"])

    def test_a_held_T_on_the_primary_blocks(self):
        d = Driver(Swipe())
        d.run(0.4, 26, feat("open", (1.0, 0.6), probs={"timeout": 0.95}), "open")
        d.run(0.25, 26, lambda k: feat("open", (1.0 + 3 * W * k, 0.6)), "open")
        d.run(0.5, 26, feat("open", (1.0 + 3 * W, 0.6)), "open")
        self.assertEqual(d.actions(), [])

    def test_a_passive_second_hand_does_not_matter(self):
        d = Driver(Swipe())
        other = feat("reading", (0.4, 0.7), label="Left", track=9)
        d.run(0.6, 26, feat("open", (1.0, 0.6)), "open", others=[other])
        d.run(0.25, 26, lambda k: feat("open", (1.0 + 3 * W * k, 0.6)), "open", others=[other])
        d.run(0.5, 26, feat("open", (1.0 + 3 * W, 0.6)), "open", others=[other])
        self.assertEqual(d.actions(), ["app_next"])

    def test_travel_comes_from_the_profile(self):
        p = Profile()
        p.gestures["swipe_right"]["travel"] = 4.0
        d = Driver(Swipe(), profile=p)
        stroke(d, 26, 3, 0)
        self.assertEqual(d.actions(), [])


def thumb(d, fps, secs, label="thumb_down"):
    d.run(secs, fps, feat("fist"), label)


class VolumeTests(unittest.TestCase):
    def test_step_on_activation_then_every_0_3_s(self):
        for fps in (15, 26, 30):
            with self.subTest(fps=fps):
                d = Driver(Volume())
                d.run(0.5, fps, feat("reading"))
                start = d.t + 1.0 / fps                                  # the first thumb frame
                thumb(d, fps, 1.4)
                times = [t - start for t, acts, _ in d.log if "volume_down" in acts]
                self.assertGreaterEqual(times[0], 0.35 - 1e-9)           # enter_s_thumb
                self.assertLessEqual(times[0], 0.35 + 1.0 / fps)
                self.assertEqual(len(times), 4)                          # 0.35, 0.65, 0.95, 1.25
                gaps = [b - a for a, b in zip(times, times[1:])]
                self.assertTrue(all(abs(g - 0.3) <= 1.0 / fps + 1e-9 for g in gaps), gaps)

    def test_at_most_max_steps_per_hold(self):
        d = Driver(Volume())
        thumb(d, 26, 6.0, "thumb_up")
        self.assertEqual(d.count("volume_up"), 10)
        d.profile.gestures["volume"]["max_steps"] = 3
        d2 = Driver(Volume(), profile=d.profile)
        thumb(d2, 26, 6.0, "thumb_up")
        self.assertEqual(d2.count("volume_up"), 3)

    def test_short_loss_continues_the_same_hold(self):
        d = Driver(Volume())
        thumb(d, 26, 1.0)
        n = d.count("volume_down")
        lost = d.t
        d.run(0.5, 26, None)
        self.assertTrue(all(not acts for t, acts, _ in d.log if t > lost + 0.15))
        back = d.t
        thumb(d, 26, 0.1)
        self.assertLessEqual(d.count("volume_down", since=back), 1)
        self.assertGreater(n, 1)

    def test_opposite_direction_waits_one_second(self):
        d = Driver(Volume())
        thumb(d, 26, 0.6, "thumb_up")
        last_up = max(t for t, acts, _ in d.log if "volume_up" in acts)
        thumb(d, 26, 2.0, "thumb_down")
        first_down = d.first("volume_down")
        self.assertGreaterEqual(first_down - last_up, 1.0 - 1e-9)

    def test_nothing_without_a_stable_thumb(self):
        d = Driver(Volume())
        thumb(d, 26, 0.3)              # never stable (needs 0.35 s)
        d.run(1.0, 26, feat("reading"))
        self.assertEqual(d.actions(), [])


def t_hand(p, label="Right", track=1):
    return feat("open", probs={"timeout": p}, label=label, track=track)


class PauseTests(unittest.TestCase):
    def test_one_hand_T_toggles_once(self):
        for fps in (15, 26):
            with self.subTest(fps=fps):
                d = Driver(Pause())
                d.run(0.5, fps, feat("reading"))
                d.run(1.5, fps, t_hand(0.95), "timeout")
                self.assertEqual(d.count("pause_toggle"), 1)

    def test_any_hand_counts_not_only_the_primary(self):
        d = Driver(Pause())
        d.run(1.0, 26, None, others=[t_hand(0.95, "Left", 7)])
        self.assertEqual(d.count("pause_toggle"), 1)

    def test_brief_or_weak_T_does_nothing(self):
        d = Driver(Pause())
        d.run(0.15, 26, t_hand(0.95), "timeout")
        d.run(1.0, 26, feat("reading"))
        d.run(1.0, 26, t_hand(0.8), "other")
        self.assertEqual(d.actions(), [])

    def test_gaps_inside_the_T_are_tolerated(self):
        d = Driver(Pause())
        for p in (0.93, 0.92, 0.87, 0.88, 0.95):       # due_mani_T, first cue, 15 fps
            d.step(t_hand(p), "timeout", 1 / 15)
        self.assertEqual(d.count("pause_toggle"), 1)

    def test_re_arms_only_after_0_8_s_without_T(self):
        d = Driver(Pause())
        d.run(0.5, 26, t_hand(0.95), "timeout")
        d.run(0.5, 26, feat("reading"))
        d.run(0.5, 26, t_hand(0.95), "timeout")
        self.assertEqual(d.count("pause_toggle"), 1)
        d.run(1.0, 26, feat("reading"))
        d.run(0.5, 26, t_hand(0.95), "timeout")
        self.assertEqual(d.count("pause_toggle"), 2)

    def test_two_hands_at_0_7(self):
        d = Driver(Pause())
        d.run(0.6, 26, t_hand(0.75), "other", others=[t_hand(0.72, "Left", 5)])
        self.assertEqual(d.count("pause_toggle"), 1)

    def test_open_palm_never_pauses(self):
        d = Driver(Pause())
        d.run(5.0, 26, feat("open"), "open")
        self.assertEqual(d.actions(), [])


def zoom_move(d, fps, a, b, secs=0.3, flex="ok"):
    d.run(0.3, fps, feat(flex, pinch=a))
    d.run(secs, fps, lambda k: feat(flex, pinch=a + (b - a) * k))
    d.run(0.3, fps, feat(flex, pinch=b))


class ZoomTests(unittest.TestCase):
    def test_spread_zooms_in_and_pinch_zooms_out(self):
        for fps in (15, 26):
            with self.subTest(fps=fps):
                d = Driver(Zoom())
                zoom_move(d, fps, 0.15, 0.9)
                self.assertEqual(d.actions(), ["zoom_in"])
                d.run(1.0, fps, feat("ok", pinch=0.9))
                zoom_move(d, fps, 0.9, 0.15)
                self.assertEqual(d.actions(), ["zoom_in", "zoom_out"])

    def test_closing_right_after_a_spread_is_not_zoom_out(self):
        d = Driver(Zoom())
        d.run(0.3, 26, feat("ok", pinch=0.15))
        d.run(0.2, 26, lambda k: feat("ok", pinch=0.15 + 0.75 * k))
        d.run(0.2, 26, lambda k: feat("ok", pinch=0.9 - 0.75 * k))
        d.run(0.3, 26, feat("ok", pinch=0.15))
        self.assertEqual(d.actions(), ["zoom_in"])

    def test_grip_with_curled_fingers_never_zooms(self):
        d = Driver(Zoom())
        zoom_move(d, 26, 0.15, 0.9, flex=(120, 130, 135, 140))
        self.assertEqual(d.actions(), [])

    def test_slow_spread_is_not_a_zoom(self):
        d = Driver(Zoom())
        zoom_move(d, 26, 0.15, 0.9, secs=1.5)
        self.assertEqual(d.actions(), [])

    def test_zoom_is_off_by_default(self):
        self.assertFalse(Profile().enabled("zoom"))
        self.assertEqual(Zoom().status().phase, "off")


if __name__ == "__main__":
    unittest.main()
