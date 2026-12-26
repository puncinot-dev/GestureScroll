"""Overlay, preview text, diag line and action log, all from FrameReports."""
import dataclasses
import logging
import unittest

from gesturescroll import features, theme
from gesturescroll.diag import ActionLogger, Diagnostics
from gesturescroll.overlay import HINT, OverlayModel, action_label, draw_panel
from gesturescroll.profile import Profile
from gesturescroll.types import FrameContext, FrameObs, FrameReport, GestureStatus, StablePose
from tests.fakes import pose_hand, raw_hand

FIST = features.compute(raw_hand(pose_hand("fist")), model=False)
LEFT = features.compute(raw_hand(pose_hand("open", center=(0.25, 0.7)), "Left"), model=False)


def report(t, primary=FIST, label="none", candidate="", progress=0.0, actions=(), suppressed=(),
           state="on", statuses=(), wrist_y=None, others=()):
    if primary is not None and wrist_y is not None:
        primary = dataclasses.replace(primary, wrist_y=wrist_y)
    hands = ([primary] if primary is not None else []) + list(others)
    pose = StablePose(label, 0.0, candidate, progress, primary is not None, 0.0 if primary is not None else 0.5)
    obs = FrameObs(t=t, frame=None, hands=[h.raw for h in hands], fps=26.0)
    ctx = FrameContext(t=t, hands=hands, primary=primary, pose=pose, poseframe=None, profile=Profile())
    return FrameReport(obs, ctx, list(statuses), list(actions), list(suppressed), state)


class OverlayModelTests(unittest.TestCase):
    def setUp(self):
        self.m = OverlayModel()

    def test_states(self):
        self.assertEqual(self.m.update(report(0, state="on")).state_text, "On")
        self.assertEqual(self.m.update(report(0, state="paused")).state_text, "Paused")
        v = self.m.state_only("lost")
        self.assertEqual(v.state_text, "Webcam lost, retrying…")
        self.assertEqual(v.color, theme.ORANGE)
        self.assertEqual(self.m.state_only("off").state_text, "Off")

    def test_hand_seen_and_stable_pose(self):
        v = self.m.update(report(0, label="fist"))
        self.assertEqual((v.hand_text, v.pose_text, v.progress), ("hand seen", "fist", 1.0))
        v = self.m.update(report(0.1, primary=None))
        self.assertEqual(v.hand_text, "hand not seen")

    def test_candidate_progress(self):
        v = self.m.update(report(0, candidate="two_up", progress=0.6))
        self.assertEqual((v.pose_text, v.pose), ("two fingers up…", "two_up"))
        self.assertAlmostEqual(v.progress, 0.6)

    def test_last_action_shown_for_1_2_s(self):
        self.assertEqual(self.m.update(report(0, actions=["app_next"])).action_text, "Next app")
        self.assertEqual(self.m.update(report(1.1)).action_text, "Next app")
        self.assertEqual(self.m.update(report(1.3)).action_text, "")
        self.assertEqual(action_label("volume_down"), "Volume down")
        self.assertEqual(action_label("hold_up"), "Scrolling up")

    def test_hint_when_the_wrist_is_at_the_bottom_edge(self):
        v = None
        for k in range(30):                       # 1.2 s at the bottom edge
            v = self.m.update(report(k * 0.04, wrist_y=0.99))
        self.assertEqual(v.hint, HINT)
        m2 = OverlayModel()
        for k in range(30):
            v = m2.update(report(k * 0.04, wrist_y=0.85))
        self.assertEqual(v.hint, "")

    def test_hint_after_three_losses_in_five_seconds(self):
        t, v = 0.0, None
        for _ in range(3):
            self.m.update(report(t, wrist_y=0.8))
            v = self.m.update(report(t + 0.1, primary=None))
            t += 1.0
        self.assertEqual(v.hint, HINT)
        v = self.m.update(report(t + 6.0, wrist_y=0.8))   # losses are old now
        self.assertEqual(v.hint, "")


class PanelTests(unittest.TestCase):
    def test_every_view_can_be_drawn(self):
        m = OverlayModel()
        views = [m.state_only(s) for s in ("on", "paused", "off", "lost", "retrying")]
        views += [m.update(report(0, label=p)) for p in ("fist", "timeout", "pinch", "other")]
        views.append(m.update(report(1, primary=None, candidate="thumb_up", progress=0.4)))
        for v in views:
            self.assertEqual(draw_panel(v, 1.25).size, (380, 90))


class DiagTests(unittest.TestCase):
    def test_line_every_period(self):
        d = Diagnostics(debug=True, period=2.0)
        st = [GestureStatus("scroll", "active", 1.0)]
        with self.assertLogs("gesturescroll", "INFO") as cm:
            for k in range(53):
                d.on_report(report(k * 0.04, label="fist", others=[LEFT], statuses=st))
        line = cm.output[-1]
        self.assertIn("25.0 fps", line)
        self.assertIn("mani L51 R51", line)
        self.assertIn("principale 100%", line)
        self.assertIn("posa fist", line)
        self.assertIn("flessione I/M/R/P", line)
        self.assertIn("stato on", line)
        self.assertIn("gesti scroll=active", line)

    def test_debug_off_logs_at_debug_level(self):
        d = Diagnostics(debug=False, period=0.5)
        logger = logging.getLogger("gesturescroll")
        with self.assertLogs(logger, "DEBUG") as cm:
            for k in range(20):
                d.on_report(report(k * 0.04, primary=None))
        self.assertTrue(all(r.levelno == logging.DEBUG for r in cm.records))
        self.assertIn("principale 0%", cm.output[0])


class ActionLoggerTests(unittest.TestCase):
    def test_hold_logged_at_start_and_end_with_duration(self):
        a = ActionLogger(lambda: "destinazione 'tesi.pdf'")
        with self.assertLogs("gesturescroll", "INFO") as cm:
            for k in range(81):                    # 3.2 s of hold_up
                a.on_report(report(k * 0.04, actions=["hold_up"]))
            a.on_report(report(3.3))
            a.on_report(report(3.7))
        self.assertEqual(len(cm.output), 2)
        self.assertIn("hold_up inizio | destinazione 'tesi.pdf'", cm.output[0])
        self.assertIn("hold_up 3.2 s", cm.output[1])

    def test_short_gap_keeps_one_hold(self):
        a = ActionLogger()
        with self.assertLogs("gesturescroll", "INFO") as cm:
            a.on_report(report(0.0, actions=["hold_down"]))
            a.on_report(report(0.2))
            a.on_report(report(0.25, actions=["hold_down"]))
            a.flush()
        self.assertEqual([m.split(":", 2)[-1] for m in cm.output], ["hold_down inizio", "hold_down 0.2 s"])

    def test_volume_steps_counted_on_release(self):
        a = ActionLogger()
        with self.assertLogs("gesturescroll", "INFO") as cm:
            for t in (0.0, 0.3, 0.6):
                a.on_report(report(t, actions=["volume_down"]))
            a.on_report(report(2.0))
        self.assertEqual(len(cm.output), 1)
        self.assertIn("volume_down: 3 passi", cm.output[0])

    def test_discrete_actions_and_suppressed_once(self):
        a = ActionLogger()
        with self.assertLogs("gesturescroll", "DEBUG") as cm:
            a.on_report(report(0.0, actions=["app_next"]))
            a.on_report(report(0.1, suppressed=[("hold_up", "pausa")]))
            a.on_report(report(0.2, suppressed=[("hold_up", "pausa")]))
        msgs = [r.getMessage() for r in cm.records]
        self.assertEqual(msgs, ["app_next", "soppressa hold_up: pausa"])

    def test_dry_run_actions_are_logged_as_prova(self):
        a = ActionLogger(lambda: "destinazione 'tesi.pdf'")
        with self.assertLogs("gesturescroll", "DEBUG") as cm:
            for k in range(26):                    # 1.0 s of a held-back hold_up
                a.on_report(report(k * 0.04, suppressed=[("hold_up", "prova")]))
            a.on_report(report(1.5, suppressed=[("app_next", "prova")]))
            for t in (2.0, 2.3):
                a.on_report(report(t, suppressed=[("volume_up", "prova")]))
            a.on_report(report(4.0))
        msgs = [r.getMessage() for r in cm.records]
        self.assertEqual(msgs, ["hold_up inizio | prova", "hold_up 1.0 s", "app_next | prova",
                                "volume_up: 2 passi (prova)"])
        self.assertTrue(all(r.levelno == logging.INFO for r in cm.records))


class WindowClassesTests(unittest.TestCase):
    """The Overlay constructs and takes reports without any display loop."""

    def test_overlay_without_its_tk_thread(self):
        from gesturescroll.overlay import Overlay

        o = Overlay(start=False)
        o.set_state("on")
        o.show()
        o.update(report(0.0, label="fist", actions=["hold_up"]))
        o.update(None)                       # end of stream: ignored
        self.assertEqual((o.view.state_text, o.view.pose_text, o.view.action_text), ("On", "fist", "Scrolling up"))
        o.hide()
        o.close()


if __name__ == "__main__":
    unittest.main()
