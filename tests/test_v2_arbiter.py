import unittest

from gesturescroll.arbiter import Arbiter
from gesturescroll.profile import Profile
from gesturescroll.types import Intent

HOLD_UP = Intent("scroll", "hold_up", True, "scroll")
HOLD_DOWN = Intent("scroll", "hold_down", True, "scroll")
GLIDE = Intent("beckon", "glide_down", False, "scroll")
NEXT = Intent("swipe_right", "app_next", False, "system")
PREV = Intent("swipe_left", "app_prev", False, "system")
TASKS = Intent("swipe_up", "task_view", False, "system")
VOL = Intent("volume", "volume_up", False, "system")
ZOOM = Intent("zoom", "zoom_in", False, "system")
PAUSE = Intent("pause", "pause_toggle", False, "control")


class Stream:
    """Feeds the arbiter a timed stream of intents."""

    def __init__(self, arbiter=None, fps=26):
        self.a = arbiter or Arbiter(Profile())
        self.t, self.dt = 50.0, 1.0 / fps
        self.out = []

    def frame(self, *intents):
        self.t += self.dt
        actions, suppressed = self.a.decide(list(intents), None, self.t)
        self.out.append((self.t, actions, suppressed))
        return actions, suppressed

    def for_(self, secs, *intents):
        for _ in range(int(round(secs / self.dt))):
            self.frame(*intents)

    def actions(self):
        return [a for _, acts, _ in self.out for a in acts]


class ArbiterTests(unittest.TestCase):
    def test_disabled_gestures_are_suppressed(self):
        s = Stream()
        acts, sup = s.frame(TASKS, ZOOM)           # swipe_up and zoom are off by default
        self.assertEqual(acts, [])
        self.assertEqual(sup, [("task_view", "disattivato"), ("zoom_in", "disattivato")])
        s.a.profile.enable("zoom")
        self.assertEqual(s.frame(ZOOM)[0], ["zoom_in"])

    def test_pause_blocks_everything_but_pause_toggle(self):
        s = Stream()
        acts, _ = s.frame(PAUSE)
        self.assertEqual(acts, ["pause_toggle"])
        self.assertTrue(s.a.paused)
        acts, sup = s.frame(HOLD_UP, NEXT)
        self.assertEqual(acts, [])
        self.assertEqual({r for _, r in sup}, {"pausa"})
        s.for_(0.2)
        acts, _ = s.frame(PAUSE, HOLD_UP)
        self.assertEqual(acts, ["pause_toggle"])        # the resume frame starts clean
        self.assertFalse(s.a.paused)
        self.assertEqual(s.frame(HOLD_UP)[0], ["hold_up"])

    def test_pause_methods_and_disabled_pause(self):
        a = Arbiter(Profile())
        a.pause()
        self.assertTrue(a.paused)
        a.resume()
        self.assertFalse(a.paused)
        self.assertTrue(a.toggle())
        self.assertFalse(a.toggle())
        a.profile.disable("pause")
        acts, sup = a.decide([PAUSE], None, 1.0)
        self.assertEqual((acts, sup), ([], [("pause_toggle", "disattivato")]))
        self.assertFalse(a.paused)

    def test_scrolling_blocks_system_actions_until_0_3_s_after(self):
        s = Stream()
        s.for_(1.0, HOLD_UP)
        acts, sup = s.frame(NEXT)
        self.assertEqual(acts, [])
        self.assertEqual(sup, [("app_next", "scorrimento in corso")])
        s.for_(0.35)
        self.assertEqual(s.frame(NEXT)[0], ["app_next"])

    def test_global_refractory_after_a_system_action(self):
        s = Stream()
        s.frame(NEXT)
        acts, sup = s.frame(GLIDE)
        self.assertEqual(sup, [("glide_down", "attesa")])
        s.for_(0.5)
        self.assertEqual(s.frame(VOL)[1], [("volume_up", "attesa")])
        s.for_(0.35)
        self.assertEqual(s.frame(GLIDE)[0], ["glide_down"])

    def test_volume_repeats_are_not_blocked_by_their_own_refractory(self):
        s = Stream()
        steps = 0
        for _ in range(5):
            steps += len(s.frame(VOL)[0])
            s.for_(0.3)
        self.assertEqual(steps, 5)

    def test_one_system_action_per_rate_s(self):
        s = Stream()
        self.assertEqual(s.frame(NEXT)[0], ["app_next"])
        s.for_(0.65)
        self.assertEqual(s.frame(NEXT)[1], [("app_next", "troppo presto")])
        s.for_(0.2)
        self.assertEqual(s.frame(NEXT)[0], ["app_next"])

    def test_one_owner_per_group(self):
        s = Stream()
        s.for_(0.5, HOLD_UP)
        acts, sup = s.frame(HOLD_UP, GLIDE)
        self.assertEqual(acts, ["hold_up"])
        self.assertEqual(sup, [("glide_down", "occupato")])
        self.assertEqual(s.a.owner("scroll", s.t), "scroll")
        s.for_(0.35)
        self.assertIsNone(s.a.owner("scroll", s.t))
        self.assertEqual(s.frame(GLIDE)[0], ["glide_down"])

    def test_system_action_wins_over_a_new_hold_in_the_same_frame(self):
        s = Stream()
        acts, sup = s.frame(HOLD_DOWN, NEXT)
        self.assertEqual(acts, ["app_next"])
        self.assertEqual(sup, [("hold_down", "attesa")])
        self.assertEqual(s.frame(HOLD_DOWN)[0], ["hold_down"])

    def test_dry_run_reports_without_executing(self):
        p = Profile()
        p.dry_run = True
        s = Stream(Arbiter(p))
        acts, sup = s.frame(NEXT)
        self.assertEqual((acts, sup), ([], [("app_next", "prova")]))
        self.assertEqual(s.a.last["action"], "app_next")
        # the decision state still moves: a second swipe is too early
        self.assertEqual(s.frame(PREV)[1], [("app_prev", "attesa")])
        self.assertEqual(s.frame(PAUSE)[0], ["pause_toggle"])   # pausing still works
        self.assertTrue(s.a.paused)
        s.a.resume()
        s.a.dry_run = False
        s.for_(1.1)
        self.assertEqual(s.frame(PREV)[0], ["app_prev"])

    def test_last_action_for_the_overlay(self):
        s = Stream()
        self.assertIsNone(s.a.last)
        s.frame(HOLD_UP)
        self.assertEqual((s.a.last["action"], s.a.last["gesture"]), ("hold_up", "scroll"))
        self.assertAlmostEqual(s.a.last["t"], s.t)

    def test_reset_forgets_owners_and_refractory_but_not_pause(self):
        s = Stream()
        s.frame(NEXT)
        s.frame(HOLD_UP)
        s.a.pause()
        s.a.reset()
        self.assertTrue(s.a.paused)
        s.a.resume()
        self.assertEqual(s.frame(PREV)[0], ["app_prev"])


if __name__ == "__main__":
    unittest.main()
