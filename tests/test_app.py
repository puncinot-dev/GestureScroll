"""The App's state machine with fake executors, a fake camera and fake gestures/arbiter."""
import json
import logging
import tempfile
import threading
import time
import unittest
from logging.handlers import RotatingFileHandler
from pathlib import Path
from unittest import mock

from gesturescroll import app as app_mod
from gesturescroll.app import App, setup_logging, start_line, version_string
from gesturescroll.config import Config
from gesturescroll.engine import Engine
from gesturescroll.profile import Profile
from gesturescroll.types import GestureStatus, Intent
from tests.fakes import pose_hand, raw_hand
from tests.test_engine import FakeArbiter

ROOT = Path(__file__).resolve().parent.parent


class LiveTracker:
    """An endless camera at ~200 fps showing the user's right fist."""

    def __init__(self):
        self.lm = pose_hand("fist")

    def open(self):
        pass

    def read_all(self):
        time.sleep(0.005)
        return [raw_hand(self.lm)], "frame", time.monotonic()

    def close(self):
        pass


class HoldGesture:
    name, group = "scroll", "scroll"

    def __init__(self):
        self.pause_next = False

    def update(self, ctx):
        out = [Intent("scroll", "hold_up", True, "scroll")]
        if self.pause_next:
            self.pause_next = False
            out.append(Intent("pause", "pause_toggle", False, "control"))
        return out

    def status(self):
        return GestureStatus("scroll", "active", 1.0)

    def reset(self):
        pass


class FakeTargets:
    def __init__(self):
        self.own = set()

    def add_own_pid(self, pid, tree=False):
        self.own.add(pid)
        self.tree = tree

    def remove_own_pid(self, pid):
        self.own.discard(pid)


class FakeExecutor:
    def __init__(self):
        self.performed, self.stops, self.speeds = [], 0, None
        self.targets = FakeTargets()
        self.lock = threading.Lock()

    def perform(self, action):
        with self.lock:
            self.performed.append(action)
        return True

    def count(self):
        with self.lock:
            return len(self.performed)

    def stop_all(self):
        self.stops += 1

    def poll(self, *_):
        pass

    def describe_target(self):
        return "destinazione 'test'"

    def set_speeds(self, lo, hi):
        self.speeds = (lo, hi)

    def close(self):
        pass


class FakeOverlay:
    def __init__(self):
        self.states, self.updates, self.shown = [], 0, False

    def set_state(self, s):
        self.states.append(s)

    def update(self, report):
        self.updates += 1

    def show(self):
        self.shown = True

    def hide(self):
        self.shown = False

    def close(self):
        pass


class FakePreview:
    """The window as the App sees it."""

    def __init__(self):
        self.enabled = False
        self.opened = []

    def on_report(self, report):
        pass

    def open(self, page=None):
        self.opened.append(page)

    def close(self):
        pass


def wait_for(cond, timeout=3.0):
    deadline = time.monotonic() + timeout
    while not cond() and time.monotonic() < deadline:
        time.sleep(0.01)
    return cond()


class AppTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.profile_path = self.dir / "profile.json"
        self.ex = FakeExecutor()
        self.overlay = FakeOverlay()
        self.gesture = HoldGesture()

        def factory(**kw):
            return Engine(tracker_factory=LiveTracker, gestures=[self.gesture],
                          arbiter=FakeArbiter(kw["profile"], toggles=True), model=False, **kw)

        self.app = App(cfg=Config(hand="right"), profile=Profile(), executor=self.ex, engine_factory=factory,
                       overlay=self.overlay, preview=FakePreview(), root=self.dir,
                       profile_path=self.profile_path)

    def tearDown(self):
        if self.app.running:
            self.app.toggle()

    def test_on_and_off(self):
        self.assertEqual(self.app.state, "off")
        self.app.toggle()
        self.assertTrue(self.app.running)
        self.assertTrue(wait_for(lambda: self.ex.count() > 5))
        self.assertEqual(set(self.ex.performed), {"hold_up"})
        self.assertTrue(self.overlay.shown)
        self.assertGreater(self.overlay.updates, 0)
        self.assertEqual(self.app.state, "on")
        stops = self.ex.stops
        self.app.toggle()
        self.assertFalse(self.app.running)
        self.assertGreater(self.ex.stops, stops)
        self.assertEqual(self.overlay.states[-1], "off")

    def test_pause_hotkey_suppresses_actions_and_stops_scrolling(self):
        self.app.toggle()
        self.assertTrue(wait_for(lambda: self.ex.count() > 3))
        stops = self.ex.stops
        self.app.toggle_pause()
        self.assertTrue(self.app.paused)
        self.assertEqual(self.app.state, "paused")
        self.assertGreater(self.ex.stops, stops)
        time.sleep(0.05)
        n = self.ex.count()
        time.sleep(0.15)
        self.assertEqual(self.ex.count(), n)          # nothing executed while paused
        self.assertIn("paused", self.overlay.states)
        self.app.toggle_pause()
        self.assertFalse(self.app.paused)
        self.assertTrue(wait_for(lambda: self.ex.count() > n + 3))

    def test_pause_while_off_is_ignored(self):
        self.app.toggle_pause()
        self.assertFalse(self.app.paused)
        self.assertEqual(self.app.state, "off")

    def test_pause_by_gesture_stops_the_executors(self):
        self.app.toggle()
        self.assertTrue(wait_for(lambda: self.ex.count() > 3))
        stops = self.ex.stops
        self.gesture.pause_next = True
        self.assertTrue(wait_for(lambda: self.app.paused))
        self.assertTrue(wait_for(lambda: self.ex.stops > stops))

    def test_disabled_gesture_is_suppressed_live_and_saved(self):
        self.app.toggle()
        self.assertTrue(wait_for(lambda: self.ex.count() > 3))
        self.app.set_gesture_enabled("scroll", False)
        time.sleep(0.05)
        n = self.ex.count()
        time.sleep(0.15)
        self.assertEqual(self.ex.count(), n)
        saved = json.loads(self.profile_path.read_text(encoding="utf-8"))
        self.assertFalse(saved["gestures"]["scroll"]["enabled"])
        self.app.set_gesture_enabled("scroll", True)
        self.assertTrue(wait_for(lambda: self.ex.count() > n + 3))

    def test_tray_menu_builds_and_follows_the_state(self):
        import pystray

        from gesturescroll.gestures import GESTURE_NAMES

        menu = self.app.build_menu(pystray)        # built only: no Icon, nothing shown
        items = {it.text.split("  (")[0]: it for it in menu.items}
        self.assertEqual(list(items), ["Open GestureScroll", "Gestures on", "Pause", "Show webcam", "Gestures",
                                       "Calibrate…", "Guide", "Settings", "Quit"])
        for name in ("Open GestureScroll", "Calibrate…", "Guide", "Settings"):
            items[name](None)
        self.assertEqual(self.app.preview.opened, [None, "calibra", "guida", "impostazioni"])
        self.assertFalse(self.app.calibrating)      # opening the page starts nothing
        self.assertFalse(items["Gestures on"].checked)
        self.assertFalse(items["Pause"].enabled)    # nothing to pause while off
        gesti = items["Gestures"].submenu.items
        self.assertEqual([g.text for g in gesti], list(GESTURE_NAMES.values()))
        self.assertEqual([g.checked for g in gesti], [self.app.profile.enabled(n) for n in GESTURE_NAMES])
        zoom = gesti[list(GESTURE_NAMES).index("zoom")]
        zoom(None)                                  # the checkbox click
        self.assertTrue(self.app.profile.enabled("zoom"))
        self.assertTrue(zoom.checked)
        self.assertTrue(json.loads(self.profile_path.read_text(encoding="utf-8"))["gestures"]["zoom"]["enabled"])
        items["Gestures on"](None)
        self.assertTrue(items["Gestures on"].checked)
        self.assertTrue(items["Pause"].enabled)
        items["Pause"](None)
        self.assertTrue(items["Pause"].checked)
        items["Gestures on"](None)
        self.assertFalse(items["Gestures on"].checked)

    def test_hand_from_config_until_a_calibration_records_one(self):
        app = App(cfg=Config(hand="left"), profile=Profile(), executor=FakeExecutor(), overlay=FakeOverlay(),
                  preview=FakePreview(), root=self.dir, profile_path=self.dir / "nessuno.json")
        self.assertEqual(app.profile.hand, "left")
        app.set_gesture_enabled("zoom", True)            # the "Gesti" menu saves a profile ...
        app.reload_profile()
        self.assertEqual(app.profile.hand, "left")       # ... which does not take the hand over
        p = self.dir / "p.json"
        Profile(hand="right").save(p)                    # saved by the menu while config said right
        app = App(cfg=Config(hand="left"), profile=Profile(hand="right"), executor=FakeExecutor(),
                  overlay=FakeOverlay(), preview=FakePreview(), root=self.dir, profile_path=p)
        self.assertEqual(app.profile.hand, "left")       # config.json changed since: it wins
        Profile(hand="right", source="calibration:2026-12-14_1000_calib").save(p)
        app = App(cfg=Config(hand="left"), profile=Profile(hand="right", source="calibration:x"),
                  executor=FakeExecutor(), overlay=FakeOverlay(), preview=FakePreview(), root=self.dir,
                  profile_path=p)
        self.assertEqual(app.profile.hand, "right")

    def test_scroll_speeds_from_profile(self):
        self.assertEqual(self.ex.speeds, (4.0, 10.0))

    def test_calibration_switches_off_and_back_on_with_the_new_profile(self):
        self.app.toggle()
        self.assertTrue(wait_for(lambda: self.ex.count() > 1))
        self.assertTrue(self.app.begin_calibration())
        self.assertFalse(self.app.running)               # the webcam is the calibration's now
        self.assertFalse(self.app.begin_calibration())   # already on
        self.app.toggle()                                # Ctrl+Alt+S: the webcam is busy
        self.assertFalse(self.app.running)
        p = Profile()
        p.disable("volume")
        p.save(self.profile_path)
        self.app.end_calibration()
        self.assertTrue(self.app.running)
        self.assertFalse(self.app.calibrating)
        self.assertFalse(self.app.profile.enabled("volume"))   # new profile loaded in place

    def test_calibration_while_off_leaves_it_off(self):
        self.assertTrue(self.app.begin_calibration())
        self.app.end_calibration()
        self.app.end_calibration()                       # twice is harmless
        self.assertFalse(self.app.running)

    def test_settings_apply_at_once_and_keep_the_rest_of_the_file(self):
        path = self.dir / "config.json"
        path.write_text('{"hotkey": "ctrl+alt+g", "nota": 1}', encoding="utf-8")
        self.app.profile.source = "calibration:x"
        self.app.change_setting("hand", "left")
        self.assertEqual(self.app.profile.hand, "left")
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved, {"hotkey": "ctrl+alt+g", "nota": 1, "hand": "left"})
        self.app.reload_profile()                        # a calibrated profile keeps the choice too
        self.assertEqual(self.app.profile.hand, "left")

    def test_choosing_the_language_changes_menu_and_messages_at_once(self):
        import pystray
        from gesturescroll import i18n
        self.addCleanup(i18n.set_language, "en")
        self.app.icon = mock.Mock()
        self.app.change_setting("language", "it")
        texts = [i.text for i in self.app.icon.menu.items]
        self.assertEqual((texts[0], texts[-1]), ("Apri GestureScroll", "Esci"))
        self.assertIn("spento", self.app.icon.title)
        self.assertEqual(json.loads((self.dir / "config.json").read_text(encoding="utf-8"))["language"], "it")
        self.app.change_setting("language", "en")
        self.assertEqual(self.app.icon.menu.items[-1].text, "Quit")

    def test_hiding_the_overlay_while_running(self):
        self.app.toggle()
        self.assertTrue(self.overlay.shown)
        self.app.change_setting("show_dot", False)
        self.assertFalse(self.overlay.shown)
        self.app.toggle()
        self.app.toggle()
        self.assertFalse(self.overlay.shown)             # still hidden after off and on
        self.app.change_setting("show_dot", True)
        self.assertTrue(self.overlay.shown)

    def test_changing_the_webcam_restarts_it(self):
        self.app.toggle()
        first = self.app.engine
        self.app.change_setting("camera_index", 1)
        self.assertTrue(self.app.running)
        self.assertIsNot(self.app.engine, first)

    def test_guide_missing_is_reported(self):
        with self.assertLogs("gesturescroll", "INFO") as cm:
            self.app.open_guide()
        self.assertTrue(any("guide" in m for m in cm.output))

    def test_engine_creation_failure_is_reported(self):
        def broken(**kw):
            raise RuntimeError("Modello della mano mancante")
        self.app.engine_factory = broken
        with self.assertLogs("gesturescroll", "INFO") as cm:
            self.app.toggle()
        self.assertFalse(self.app.running)
        self.assertTrue(any("Modello della mano mancante" in m for m in cm.output))

    def test_pause_while_the_webcam_is_lost_keeps_the_overlay_on_lost(self):
        from tests.test_engine import FakeTracker

        def factory(**kw):
            return Engine(tracker_factory=lambda: FakeTracker(fail_open=True), gestures=[self.gesture],
                          arbiter=FakeArbiter(kw["profile"], toggles=True), model=False, backoff=(30.0,), **kw)
        self.app.engine_factory = factory
        self.app.toggle()
        self.assertTrue(wait_for(lambda: self.app.state == "lost"))
        self.app.toggle_pause()
        self.app.toggle_pause()
        self.assertEqual(self.app.state, "lost")
        self.assertEqual(self.overlay.states[-1], "lost")

    def test_show_webcam_while_off_switches_on(self):
        self.app.toggle_preview()
        self.assertTrue(self.app.preview.enabled)
        self.assertTrue(self.app.running)
        self.app.toggle_preview()
        self.assertFalse(self.app.preview.enabled)
        self.assertTrue(self.app.running)

    def test_dry_run_second_launch_does_not_switch_the_running_copy_on(self):
        signals, messages = [], []
        app_mod.second_launch(["GestureScroll.pyw", "--dry-run"], signals.append, messages.append)
        self.assertEqual(signals, [])
        self.assertEqual(messages, [app_mod.DRY_RUN_BUSY])
        self.assertIn("already running", app_mod.DRY_RUN_BUSY)
        self.assertNotIn("Ã", app_mod.DRY_RUN_BUSY)
        app_mod.second_launch(["GestureScroll.pyw"], signals.append, messages.append)
        app_mod.second_launch(["GestureScroll.pyw", "--preview"], signals.append, messages.append)
        self.assertEqual(signals, [app_mod._EVENT, app_mod._PREVIEW_EVENT])

    def test_dry_run_flag_reaches_the_arbiter(self):
        self.app.dry_run = True
        self.app.toggle()
        self.assertTrue(self.app.engine.arbiter.dry_run)


class LoggingTests(unittest.TestCase):
    def test_rotating_file_handler(self):
        path = Path(tempfile.mkdtemp()) / "logs" / "g.log"
        root = logging.getLogger()
        ours = logging.getLogger("gesturescroll")
        level, our_level = root.level, ours.level
        h = setup_logging(path, "debug")
        try:
            self.assertIsInstance(h, RotatingFileHandler)
            self.assertEqual((h.maxBytes, h.backupCount), (1_000_000, 3))
            self.assertEqual(ours.level, logging.DEBUG)
            self.assertEqual(root.level, logging.INFO)     # other libraries' debug stays out
            ours.debug("prova")
            logging.getLogger("matplotlib.font_manager").debug("rumore")
            h.flush()
            text = path.read_text(encoding="utf-8")
            self.assertIn("prova", text)
            self.assertNotIn("rumore", text)
        finally:
            root.removeHandler(h)
            h.close()
            root.setLevel(level)
            ours.setLevel(our_level)

    def test_log_rotates_at_1_mb_and_keeps_3(self):
        path = Path(tempfile.mkdtemp()) / "logs" / "g.log"
        root = logging.getLogger()
        ours = logging.getLogger("gesturescroll")
        level, our_level = root.level, ours.level
        h = setup_logging(path, "info")
        try:
            ours.info(start_line(Config(), Profile(), ROOT))
            for i in range(9000):            # ~4.2 MB: enough to fill all three backups
                ours.info("riga %05d %s", i, "x" * 400)
            h.flush()
            files = sorted(p.name for p in path.parent.iterdir())
            self.assertEqual(files, ["g.log", "g.log.1", "g.log.2", "g.log.3"])
            self.assertTrue(all((path.parent / f).stat().st_size <= 1_000_000 for f in files))
        finally:
            root.removeHandler(h)
            h.close()
            root.setLevel(level)
            ours.setLevel(our_level)

    def test_start_line_is_the_first_line_written(self):
        path = Path(tempfile.mkdtemp()) / "logs" / "g.log"
        root = logging.getLogger()
        ours = logging.getLogger("gesturescroll")
        level, our_level = root.level, ours.level
        h = setup_logging(path, "info")
        try:
            ours.info(start_line(Config(), Profile(), ROOT))
            h.flush()
            first = path.read_text(encoding="utf-8").splitlines()[0]
            self.assertIn("GestureScroll avviato: versione v2", first)
            self.assertIn("gesti attivi:", first)
        finally:
            root.removeHandler(h)
            h.close()
            root.setLevel(level)
            ours.setLevel(our_level)

    def test_version_and_start_line(self):
        v = version_string(ROOT)
        self.assertTrue(v.startswith("v2"))
        line = start_line(Config(), Profile(), ROOT, dry_run=True)
        self.assertIn("pid", line)
        self.assertIn("mediapipe", line)
        self.assertIn("gesti attivi: scroll, beckon", line)
        self.assertIn("prova a secco", line)

    def test_version_without_git(self):
        self.assertEqual(version_string(Path(tempfile.mkdtemp())), "v2")


class IconTests(unittest.TestCase):
    def test_icon_per_state(self):
        for state in ("on", "paused", "lost", "off"):
            img = app_mod._icon_image(state)
            self.assertEqual(img.size, (64, 64))


if __name__ == "__main__":
    unittest.main()
