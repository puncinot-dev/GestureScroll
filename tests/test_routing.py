import os
import unittest

from gesturescroll.actions import (COVERED, Executor, PointerRouter, ScrollWorker, TargetTracker,
                                   candidate_points, reroute_point)

BROWSER, PREVIEW = 100, 200


class RoutingTests(unittest.TestCase):
    RECT = (100, 50, 900, 650)  # left, top, right, bottom of the foreground window

    def test_pointer_already_on_foreground_window(self):
        self.assertIsNone(reroute_point(self.RECT, under_cursor_root=7, target_root=7))

    def test_pointer_elsewhere_goes_to_window_centre(self):
        self.assertEqual(reroute_point(self.RECT, under_cursor_root=3, target_root=7), (500, 350))

    def test_no_foreground_window(self):
        self.assertIsNone(reroute_point(self.RECT, under_cursor_root=3, target_root=0))

    def test_covered_centre_uses_another_visible_point(self):
        hits = lambda x, y: not (300 <= x < 700 and 200 <= y < 500)
        p = reroute_point(self.RECT, 3, 7, hits)
        self.assertTrue(hits(*p))
        left, top, right, bottom = self.RECT
        self.assertTrue(left <= p[0] < right and top <= p[1] < bottom)

    def test_fully_covered(self):
        self.assertEqual(reroute_point(self.RECT, 3, 7, lambda x, y: False), COVERED)

    def test_candidates_start_at_the_centre_and_stay_inside(self):
        pts = candidate_points(self.RECT)
        self.assertEqual(pts[0], (500, 350))
        self.assertEqual(len(pts), 25)
        self.assertTrue(all(100 <= x < 900 and 50 <= y < 650 for x, y in pts))


class Screen:
    """A maximised browser (1536x816) and, on top without focus, GestureScroll's webcam preview
    at (0, 0, 976, 579) as OpenCV saved it. The pointer starts on the taskbar."""

    def __init__(self, preview=(0, 0, 976, 579)):
        self.cur = (1400, 850)
        self.preview = preview
        self.moves = []

    def foreground(self):
        return BROWSER

    def root(self, h):
        return h

    def pid(self, h):
        return 1 if h == BROWSER else os.getpid()

    def class_name(self, h):
        return "Chrome_WidgetWin_1" if h == BROWSER else "Main HighGUI class"

    def title(self, h):
        return "browser"

    def is_window(self, h):
        return True

    def is_minimized(self, h):
        return False

    def rect(self, h):
        return (0, 0, 1536, 816) if h == BROWSER else self.preview

    def cursor(self):
        return self.cur

    def set_cursor(self, x, y):
        self.cur = (x, y)
        self.moves.append((x, y))

    def root_at(self, x, y):
        if self.preview:
            l, t, r, b = self.preview
            if l <= x < r and t <= y < b:
                return PREVIEW
        return BROWSER if 0 <= x < 1536 and 0 <= y < 816 else 0

    def under_cursor_root(self):
        return self.root_at(*self.cur)


class Sender:
    def __init__(self):
        self.calls = []

    def send(self, events):
        self.calls.append(list(events))
        return True


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class PointerRouterTests(unittest.TestCase):
    def test_preview_over_the_centre_is_avoided(self):
        s = Screen()
        r = PointerRouter(s)
        before = r.route(BROWSER)
        self.assertEqual(before, (1400, 850))
        self.assertEqual(s.under_cursor_root(), BROWSER)

    def test_fullscreen_preview_means_no_route(self):
        s = Screen(preview=(0, 0, 1536, 864))
        self.assertEqual(PointerRouter(s).route(BROWSER), COVERED)
        self.assertEqual(s.moves, [])

    def test_restore_puts_the_pointer_back(self):
        s = Screen()
        r = PointerRouter(s)
        r.restore(r.route(BROWSER))
        self.assertEqual(s.cur, (1400, 850))

    def test_restore_does_not_yank_a_pointer_he_moved(self):
        s = Screen()
        r = PointerRouter(s)
        before = r.route(BROWSER)
        s.cur = (1500, 30)              # the user grabbed the mouse
        r.restore(before)
        self.assertEqual(s.cur, (1500, 30))


class WorkerRoutingTests(unittest.TestCase):
    def _worker(self, screen):
        sender, clock = Sender(), Clock()
        tt = TargetTracker(screen)
        tt.poll()
        w = ScrollWorker(sender, PointerRouter(screen), tt.target, clock=clock, start_thread=False)
        return w, sender, clock

    def _hold(self, w, clock, secs):
        end = clock.t + secs
        while clock.t < end:
            w.submit("hold_down")
            w.tick()
            clock.t += 1 / 60

    def test_covered_target_gets_no_wheel(self):
        s = Screen(preview=(0, 0, 1536, 864))
        w, sender, clock = self._worker(s)
        self._hold(w, clock, 0.5)
        self.assertEqual([c for c in sender.calls if c[0][0] == "wheel"], [])
        self.assertEqual(s.moves, [])

    def test_wheel_lands_on_the_target_not_the_preview(self):
        s = Screen()
        w, sender, clock = self._worker(s)
        self._hold(w, clock, 0.5)
        self.assertTrue(sender.calls)
        self.assertEqual(s.under_cursor_root(), BROWSER)

    def test_close_restores_the_pointer_right_away(self):
        s = Screen()
        w, sender, clock = self._worker(s)
        self._hold(w, clock, 0.3)
        self.assertNotEqual(s.cur, (1400, 850))
        w.close()
        self.assertEqual(s.cur, (1400, 850))

    def test_settled_scroll_does_not_yank_a_moved_pointer(self):
        s = Screen()
        w, sender, clock = self._worker(s)
        self._hold(w, clock, 0.3)
        s.cur = (1500, 30)
        for _ in range(60):
            w.tick()
            clock.t += 1 / 60
        self.assertEqual(s.cur, (1500, 30))

    def test_zoom_on_a_covered_target_sends_nothing(self):
        s = Screen(preview=(0, 0, 1536, 864))
        sender = Sender()
        ex = Executor(sender=sender, windows=s, router=PointerRouter(s), start_threads=False)
        ex.poll()
        self.assertFalse(ex.perform("zoom_in"))
        self.assertEqual(sender.calls, [])


if __name__ == "__main__":
    unittest.main()
