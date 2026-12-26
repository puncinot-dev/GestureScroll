import unittest

from gesturescroll.actions import WHEEL_NOTCH, Scroller, ScrollWorker

TICK = 1 / 60


def run(s, start, seconds, refresh=None):
    """Steps the scroller from start for seconds; refresh(t) is called each tick before stepping.
    Returns [(t, delta)] of non-zero deltas."""
    out, t, end = [], start, start + seconds
    while t < end - 1e-9:
        if refresh:
            refresh(t)
        d = s.step(t)
        if d:
            out.append((t, d))
        t += TICK
    return out


def total(out):
    return sum(d for _, d in out)


def notches(out):
    return total(out) / WHEEL_NOTCH


class ScrollerHoldTests(unittest.TestCase):
    def test_hold_starts_at_speed_min(self):
        s = Scroller(4, 10)
        out = run(s, 0.0, 0.25, refresh=lambda t: s.hold("hold_down", t))
        self.assertAlmostEqual(notches(out) / 0.25, -4.0, delta=0.5)
        self.assertTrue(all(abs(d) < WHEEL_NOTCH for _, d in out))   # many small steps

    def test_hold_eases_to_speed_max_over_1_5_s(self):
        s = Scroller(4, 10)
        out = run(s, 0.0, 2.5, refresh=lambda t: s.hold("hold_up", t))
        late = [(t, d) for t, d in out if t >= 1.5]
        self.assertAlmostEqual(notches(late) / 1.0, 10.0, delta=0.5)
        mid = [(t, d) for t, d in out if 0.6 <= t < 0.9]
        self.assertTrue(4.5 < notches(mid) / 0.3 < 9.5)
        self.assertGreater(total(out), 0)

    def test_deadman_then_ease_out(self):
        s = Scroller(4, 10)
        run(s, 0.0, 2.0, refresh=lambda t: s.hold("hold_down", t))
        last = 2.0 - TICK
        after = run(s, 2.0, 1.0)
        # 0.12 s at full speed, then a linear ease-out over 0.15 s (half of it): 10 * 0.195 notches
        self.assertAlmostEqual(-notches(after), 10 * (0.12 - TICK + 0.075), delta=0.35)
        self.assertTrue(all(t <= last + 0.12 + 0.15 + 2 * TICK for t, _ in after))
        self.assertFalse(s.moving)

    def test_ease_out_slows_down(self):
        s = Scroller(10, 10)
        run(s, 0.0, 1.0, refresh=lambda t: s.hold("hold_up", t))
        after = run(s, 1.0, 0.5)
        tail = [d for t, d in after if t > 1.0 - TICK + 0.12]
        self.assertGreater(len(tail), 3)
        self.assertGreaterEqual(tail[0], tail[-1])

    def test_resume_within_grace_keeps_the_speed(self):
        s = Scroller(4, 10)
        run(s, 0.0, 2.0, refresh=lambda t: s.hold("hold_down", t))
        run(s, 2.0, 0.5)                       # hand lost: no refresh
        out = run(s, 2.5, 0.25, refresh=lambda t: s.hold("hold_down", t))
        self.assertAlmostEqual(-notches(out) / 0.25, 10.0, delta=0.8)

    def test_resume_after_grace_restarts_slow(self):
        s = Scroller(4, 10)
        run(s, 0.0, 2.0, refresh=lambda t: s.hold("hold_down", t))
        run(s, 2.0, 1.5)
        out = run(s, 3.5, 0.25, refresh=lambda t: s.hold("hold_down", t))
        self.assertAlmostEqual(-notches(out) / 0.25, 4.0, delta=0.6)

    def test_direction_change_restarts_the_ramp(self):
        s = Scroller(4, 10)
        run(s, 0.0, 2.0, refresh=lambda t: s.hold("hold_down", t))
        out = run(s, 2.0, 0.25, refresh=lambda t: s.hold("hold_up", t))
        self.assertGreater(total(out), 0)
        self.assertLess(notches(out) / 0.25, 5.0)

    def test_stop_is_immediate(self):
        s = Scroller(4, 10)
        run(s, 0.0, 1.0, refresh=lambda t: s.hold("hold_down", t))
        s.stop()
        self.assertEqual(run(s, 1.0, 0.5), [])
        self.assertFalse(s.moving)

    def test_set_speeds(self):
        s = Scroller(4, 10)
        s.set_speeds(12, 2)
        self.assertEqual((s.speed_min, s.speed_max), (2.0, 12.0))


class ScrollerGlideTests(unittest.TestCase):
    def test_glide_is_exactly_4_notches_with_a_triangular_profile(self):
        s = Scroller(4, 10)
        self.assertTrue(s.glide("glide_down", 0.0))
        out = run(s, 0.0, 1.5)
        self.assertEqual(total(out), -4 * WHEEL_NOTCH)
        self.assertAlmostEqual(out[-1][0], 0.8, delta=0.05)      # 2 * 4 notches / 10 notches/s
        speeds = [abs(d) for _, d in out]
        peak = speeds.index(max(speeds))
        self.assertTrue(0.3 < out[peak][0] < 0.5)                 # fastest in the middle
        self.assertLess(speeds[0], max(speeds) / 2)
        self.assertLess(speeds[-1], max(speeds) / 2)

    def test_glide_opposite_to_running_hold_is_dropped(self):
        s = Scroller(4, 10)
        run(s, 0.0, 0.5, refresh=lambda t: s.hold("hold_up", t))
        self.assertFalse(s.glide("glide_down", 0.5))
        out = run(s, 0.5, 1.0)
        self.assertTrue(all(d > 0 for _, d in out))

    def test_glide_after_hold_ended_is_accepted(self):
        s = Scroller(4, 10)
        run(s, 0.0, 0.5, refresh=lambda t: s.hold("hold_up", t))
        run(s, 0.5, 0.5)
        self.assertTrue(s.glide("glide_down", 1.0))
        self.assertEqual(total(run(s, 1.0, 1.5)), -4 * WHEEL_NOTCH)

    def test_hold_the_other_way_cancels_a_glide(self):
        s = Scroller(4, 10)
        s.glide("glide_down", 0.0)
        run(s, 0.0, 0.2)
        out = run(s, 0.2, 0.3, refresh=lambda t: s.hold("hold_up", t))
        self.assertGreater(total(out), 0)
        self.assertFalse(s.glide_total)

    def test_second_glide_adds_up(self):
        s = Scroller(4, 10)
        s.glide("glide_down", 0.0)
        out = run(s, 0.0, 0.3)
        s.glide("glide_down", 0.3)
        out += run(s, 0.3, 2.0)
        self.assertEqual(total(out), -8 * WHEEL_NOTCH)


class FakeSender:
    def __init__(self):
        self.deltas = []

    def send(self, events):
        self.deltas += [e[1] for e in events if e[0] == "wheel"]
        return True


class FakeRouter:
    def __init__(self):
        self.routed, self.restored = [], []

    def route(self, hwnd):
        self.routed.append(hwnd)
        return (1, 2)

    def restore(self, pos):
        self.restored.append(pos)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class ScrollWorkerTests(unittest.TestCase):
    def setUp(self):
        self.sender, self.router, self.clock = FakeSender(), FakeRouter(), Clock()
        self.target = [42]
        self.w = ScrollWorker(self.sender, self.router, lambda: self.target[0], clock=self.clock,
                              start_thread=False)

    def advance(self, seconds, hold=None):
        end = self.clock.t + seconds
        while self.clock.t < end - 1e-9:
            if hold:
                self.w.submit(hold)
            self.w.tick()
            self.clock.t += TICK

    def test_hold_routes_once_and_restores_after_settling(self):
        self.advance(0.5, hold="hold_down")
        self.assertLess(sum(self.sender.deltas), 0)
        self.assertEqual(self.router.routed, [42])
        self.advance(0.2)
        self.assertEqual(self.router.restored, [])
        self.advance(0.6)
        self.assertEqual(self.router.restored, [(1, 2)])

    def test_new_target_mid_scroll_is_followed(self):
        self.advance(0.3, hold="hold_up")
        self.target[0] = 7
        self.advance(0.3, hold="hold_up")
        self.assertEqual(self.router.routed, [42, 7])
        self.advance(1.0)
        self.assertEqual(self.router.restored, [(1, 2)])

    def test_deadman_without_refresh(self):
        self.w.submit("hold_down")
        self.advance(1.0)
        sent = -sum(self.sender.deltas) / WHEEL_NOTCH
        self.assertLess(sent, 4 * (0.12 + 0.075) + 0.3)

    def test_stop(self):
        self.advance(0.3, hold="hold_down")
        n = len(self.sender.deltas)
        self.w.stop()
        self.advance(0.5)
        self.assertEqual(len(self.sender.deltas), n)

    def test_glide_through_worker(self):
        self.assertTrue(self.w.submit("glide_down"))
        self.advance(1.5)
        self.assertEqual(sum(self.sender.deltas), -4 * WHEEL_NOTCH)


if __name__ == "__main__":
    unittest.main()
