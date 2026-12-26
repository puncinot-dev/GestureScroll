import time
import unittest

from gesturescroll import arbiter
from gesturescroll.actions import VK, AppSwitcher
from gesturescroll.arbiter import Arbiter
from gesturescroll.gestures import Swipe, swipe
from tests.gesture_fakes import Driver, feat

ALT_DOWN, ALT_UP = ("key", VK["alt"], False), ("key", VK["alt"], True)
TAB = [("key", VK["tab"], False), ("key", VK["tab"], True)]
SHIFT_TAB = [("key", VK["shift"], False)] + TAB + [("key", VK["shift"], True)]


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class Sender:
    def __init__(self):
        self.calls = []
        self.fail_next = 0
        self.false_next = 0

    def send(self, events):
        self.calls.append(list(events))
        if self.fail_next:
            self.fail_next -= 1
            raise OSError("SendInput rotto")
        if self.false_next:
            self.false_next -= 1
            return False
        return True

    def alt_ups(self):
        return sum(c.count(ALT_UP) for c in self.calls)


class AppSwitcherTests(unittest.TestCase):
    def setUp(self):
        self.clock, self.sender = Clock(), Sender()
        self.sw = AppSwitcher(self.sender, self.clock, start_thread=False)

    def test_first_swipe_presses_alt_and_tab_and_holds_alt(self):
        self.sw.swipe("app_next")
        self.assertEqual(self.sender.calls, [[ALT_DOWN] + TAB])
        self.assertTrue(self.sw.alt_down)

    def test_fresh_app_prev_goes_back_to_the_previous_app(self):
        # a fresh Alt+Shift+Tab would select the least recently used window
        self.sw.swipe("app_prev")
        self.assertEqual(self.sender.calls, [[ALT_DOWN] + TAB])

    def test_swipes_within_window_send_tab_again(self):
        self.sw.swipe("app_next")
        self.clock.t += 0.5
        self.sw.swipe("app_next")
        self.clock.t += 0.5
        self.sw.swipe("app_prev")
        self.assertEqual(self.sender.calls, [[ALT_DOWN] + TAB, TAB, SHIFT_TAB])
        self.assertEqual(self.sender.alt_ups(), 0)

    def test_alt_released_after_release_s(self):
        self.sw.swipe("app_next")
        self.clock.t += AppSwitcher.RELEASE_S - 0.05
        self.sw.tick()
        self.assertTrue(self.sw.alt_down)
        self.clock.t += 0.1
        self.sw.tick()
        self.assertFalse(self.sw.alt_down)
        self.assertEqual(self.sender.alt_ups(), 1)

    def test_swipe_after_release_starts_again(self):
        self.sw.swipe("app_next")
        self.clock.t += AppSwitcher.RELEASE_S + 0.1
        self.sw.tick()
        self.sw.swipe("app_next")
        self.assertEqual(self.sender.calls[-1], [ALT_DOWN] + TAB)

    def test_alt_hold_outlasts_the_swipe_refractory(self):
        self.assertGreater(AppSwitcher.RELEASE_S, swipe.REFRACTORY_S + 0.25)
        self.assertGreater(AppSwitcher.RELEASE_S, arbiter.RATE_S + 0.25)

    def test_release_is_idempotent(self):
        self.sw.swipe("app_next")
        self.sw.release()
        self.sw.release()
        self.sw.close()
        self.assertEqual(self.sender.alt_ups(), 1)

    def test_release_without_swipe_sends_nothing(self):
        self.sw.release()
        self.assertEqual(self.sender.calls, [])

    def test_failed_send_still_releases_alt(self):
        self.sender.fail_next = 1
        with self.assertRaises(OSError):
            self.sw.swipe("app_next")
        self.assertFalse(self.sw.alt_down)
        self.assertEqual(self.sender.alt_ups(), 1)

    def test_rejected_release_is_retried(self):
        self.sw.swipe("app_next")
        self.sender.false_next = 1
        self.sw.release()
        self.assertEqual(self.sender.alt_ups(), 2)

    def test_background_thread_releases_alt(self):
        sender = Sender()
        sw = AppSwitcher(sender, time.monotonic, start_thread=True)
        sw.RELEASE_S = 0.1
        sw.swipe("app_next")
        deadline = time.monotonic() + 2.0
        while sw.alt_down and time.monotonic() < deadline:
            time.sleep(0.02)
        sw.close()
        self.assertFalse(sw.alt_down)
        self.assertEqual(sender.alt_ups(), 1)


class LiveTimingTests(unittest.TestCase):
    """Swipes as fast as the real Swipe gesture and Arbiter let them through, into the
    AppSwitcher with its tick() running every frame: the switcher must cycle, not ping-pong."""

    W = 0.15

    def _run(self, plan, fps=26):
        clock, sender = Clock(), Sender()
        sw = AppSwitcher(sender, clock, start_thread=False)
        d = Driver(Swipe(), arbiter=Arbiter())
        x = 1.0

        def frame(cx):
            for a in d.step(feat("open", (cx, 0.6)), "open", 1.0 / fps):
                if a in ("app_next", "app_prev"):
                    sw.swipe(a)
            clock.t = d.t
            sw.tick()

        def hold(secs):
            for _ in range(int(round(secs * fps))):
                frame(x)

        def move(widths, secs):
            nonlocal x
            n = int(round(secs * fps))
            x0 = x
            for k in range(1, n + 1):
                x = x0 + widths * self.W * k / n
                frame(x)

        clock.t = d.t
        hold(0.6)
        for step in plan:
            move(*step)
            hold(0.05)
        hold(AppSwitcher.RELEASE_S + 0.3)
        return d, sender

    def test_three_quick_right_swipes_cycle_in_one_switcher(self):
        # stroke right, bring the hand back (blocked as a return stroke), stroke right again
        d, sender = self._run([(3, 0.25), (-3, 0.45), (3, 0.25), (-3, 0.45), (3, 0.25)])
        self.assertEqual(d.count("app_next"), 3)
        self.assertEqual(d.count("app_prev"), 0)
        self.assertEqual(sender.calls[:3], [[ALT_DOWN] + TAB, TAB, TAB])
        self.assertEqual(sum(c.count(ALT_DOWN) for c in sender.calls), 1)
        self.assertEqual(sender.alt_ups(), 1)

    def test_left_swipe_inside_the_switcher_steps_back(self):
        d, sender = self._run([(3, 0.25), (-1.0, 1.0), (-3, 0.25)])
        self.assertEqual((d.count("app_next"), d.count("app_prev")), (1, 1))
        self.assertEqual(sender.calls[:2], [[ALT_DOWN] + TAB, SHIFT_TAB])
        self.assertEqual(sender.alt_ups(), 1)


if __name__ == "__main__":
    unittest.main()
