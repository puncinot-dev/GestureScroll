import ctypes
import os
import sys
import unittest

from gesturescroll import actions as A
from gesturescroll.actions import (INPUT, KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, VK, Executor, NoRouter,
                                   TargetTracker, WinSender, build_inputs, is_shell_class, key_events,
                                   key_fields, keys)

OWN = os.getpid()


class FakeWindows:
    """hwnd -> (pid, class, title); the foreground is settable; windows can be closed."""

    def __init__(self, windows, fg=0):
        self.windows, self.fg = dict(windows), fg

    def foreground(self):
        return self.fg

    def root(self, hwnd):
        return hwnd

    def pid(self, hwnd):
        return self.windows[hwnd][0]

    def class_name(self, hwnd):
        return self.windows[hwnd][1]

    def title(self, hwnd):
        return self.windows[hwnd][2]

    def is_window(self, hwnd):
        return hwnd in self.windows


class FakeSender:
    def __init__(self, fail=False, result=True):
        self.calls, self.fail, self.result = [], fail, result

    def send(self, events):
        if self.fail:
            raise OSError("SendInput rotto")
        self.calls.append(list(events))
        return self.result


class FakeRouter:
    def __init__(self):
        self.routed, self.restored = [], []

    def route(self, hwnd):
        self.routed.append(hwnd)
        return (5, 5) if hwnd else None

    def restore(self, pos):
        self.restored.append(pos)


WINDOWS = {
    10: (4242, "AcrobatSDIWindow", "tesi.pdf - Adobe Acrobat"),
    11: (OWN, "Main HighGUI class", "GestureScroll - anteprima (solo sul tuo PC)"),
    12: (5000, "Shell_TrayWnd", ""),
    13: (5000, "Windows.UI.Core.CoreWindow", "Impostazioni rapide"),
    14: (6000, "Chrome_WidgetWin_1", "Google Chrome"),
    15: (7777, "TkTopLevel", "GestureScroll - calibrazione"),
    16: (5000, "XamlExplorerHostIslandWindow", ""),
}


class TargetTrackerTests(unittest.TestCase):
    def setUp(self):
        self.w = FakeWindows(WINDOWS)
        self.t = TargetTracker(self.w)

    def poll(self, fg):
        self.w.fg = fg
        return self.t.poll()

    def test_normal_window_becomes_target(self):
        self.assertEqual(self.poll(10), 10)
        self.assertIn("Acrobat", self.t.describe())

    def test_own_preview_is_skipped(self):
        self.poll(10)
        self.assertEqual(self.poll(11), 10)   # the preview got focus: still the PDF

    def test_shell_surfaces_are_skipped(self):
        self.poll(14)
        for hwnd in (12, 13, 16):
            self.assertEqual(self.poll(hwnd), 14)

    def test_no_target_before_any_eligible_window(self):
        self.assertEqual(self.poll(11), 0)
        self.assertEqual(self.t.target(), 0)
        self.assertEqual(self.t.describe(), "nessuna destinazione")

    def test_switching_between_apps_follows_the_foreground(self):
        self.poll(10)
        self.assertEqual(self.poll(14), 14)
        self.assertEqual(self.poll(10), 10)

    def test_calibration_process_is_skipped_while_registered(self):
        self.poll(10)
        self.t.add_own_pid(7777)
        self.assertEqual(self.poll(15), 10)
        self.t.remove_own_pid(7777)
        self.assertEqual(self.poll(15), 15)

    def test_child_of_a_registered_launcher_is_skipped(self):
        # .venv's pythonw.exe (pid 7000) runs the real interpreter (7777) as its child
        t = TargetTracker(self.w, parents=lambda: {7777: 7000, 7000: 1})
        self.w.fg = 10
        t.poll()
        t.add_own_pid(7000, tree=True)
        self.w.fg = 15
        self.assertEqual(t.poll(), 10)
        t.remove_own_pid(7000)
        self.assertEqual(t.poll(), 15)

    def test_tree_lookup_only_when_needed(self):
        def boom():
            raise AssertionError("snapshot not needed")
        t = TargetTracker(self.w, parents=boom)
        self.w.fg = 10
        self.assertEqual(t.poll(), 10)

    def test_own_pid_cannot_be_removed(self):
        self.t.remove_own_pid(OWN)
        self.assertIn(OWN, self.t.own_pids)

    def test_closed_target_is_forgotten(self):
        self.poll(14)
        del self.w.windows[14]
        self.w.fg = 11
        self.assertEqual(self.t.target(), 0)

    def test_shell_class_names(self):
        self.assertTrue(is_shell_class("Shell_SecondaryTrayWnd"))
        self.assertTrue(is_shell_class("NotifyIconOverflowWindow"))
        self.assertTrue(is_shell_class("TopLevelWindowForOverflowXamlIsland"))
        self.assertFalse(is_shell_class("Chrome_WidgetWin_1"))


class KeyInputTests(unittest.TestCase):
    def test_volume_and_win_are_extended(self):
        for vk in (VK["volume_up"], VK["volume_down"], VK["win"]):
            _, _, flags = key_fields(vk, False, scan_of=lambda v: 0x20)
            self.assertTrue(flags & KEYEVENTF_EXTENDEDKEY, hex(vk))

    def test_tab_is_not_extended_and_keyup_flag(self):
        vk, sc, flags = key_fields(VK["tab"], True, scan_of=lambda v: 0x0F)
        self.assertEqual((vk, sc), (VK["tab"], 0x0F))
        self.assertEqual(flags, KEYEVENTF_KEYUP)

    def test_e0_scan_code_marks_extended(self):
        _, sc, flags = key_fields(0x2E, False, scan_of=lambda v: 0xE053)
        self.assertEqual(sc, 0x53)
        self.assertTrue(flags & KEYEVENTF_EXTENDEDKEY)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_real_scan_codes(self):
        self.assertEqual(A.scan_code(VK["tab"]), 0x0F)
        self.assertEqual(A.scan_code(VK["d"]), 0x20)

    def test_struct_sizes(self):
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(INPUT), 40)

    def test_build_inputs_keys_and_wheel(self):
        arr = build_inputs([("key", VK["ctrl"], False), ("wheel", -120), ("key", VK["ctrl"], True)],
                           scan_of=lambda v: 0x1D)
        self.assertEqual(len(arr), 3)
        self.assertEqual((arr[0].type, arr[0].u.ki.wVk, arr[0].u.ki.wScan), (A.INPUT_KEYBOARD, VK["ctrl"], 0x1D))
        self.assertEqual(arr[1].type, A.INPUT_MOUSE)
        self.assertEqual(ctypes.c_int32(arr[1].u.mi.mouseData).value, -120)
        self.assertEqual(arr[2].u.ki.dwFlags, KEYEVENTF_KEYUP)

    def test_key_events_press_then_release_in_reverse(self):
        self.assertEqual(key_events(("win", "tab")),
                         [(VK["win"], False), (VK["tab"], False), (VK["tab"], True), (VK["win"], True)])

    def test_sendinput_short_count_is_logged_and_reported(self):
        sender = WinSender(send_input=lambda n, arr, size: n - 1)
        with self.assertLogs("gesturescroll.actions", "WARNING"):
            self.assertFalse(sender.send(keys(key_events(("volume_up",)))))

    def test_sendinput_full_count_is_ok(self):
        seen = []
        sender = WinSender(send_input=lambda n, arr, size: seen.append((n, size)) or n)
        self.assertTrue(sender.send([("wheel", 120)]))
        self.assertEqual(seen, [(1, ctypes.sizeof(INPUT))])


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.sender = FakeSender()
        self.router = FakeRouter()
        self.w = FakeWindows(WINDOWS, fg=10)
        self.ex = Executor(sender=self.sender, windows=self.w, router=self.router, start_threads=False)
        self.ex.zoom_restore_delay = 0
        self.ex.poll()

    def test_zoom_is_one_array_routed_to_the_target(self):
        self.w.fg = 11            # the preview has the focus: zoom still goes to the PDF
        self.ex.poll()
        self.assertTrue(self.ex.perform("zoom_in"))
        self.assertEqual(self.sender.calls, [[("key", VK["ctrl"], False), ("wheel", 120), ("key", VK["ctrl"], True)]])
        self.assertEqual(self.router.routed, [10])
        self.assertEqual(self.router.restored, [(5, 5)])

    def test_zoom_out_is_negative(self):
        self.ex.perform("zoom_out")
        self.assertEqual(self.sender.calls[0][1], ("wheel", -120))

    def test_key_actions(self):
        self.ex.perform("task_view")
        self.ex.perform("volume_down")
        self.ex.perform("show_desktop")
        self.assertEqual(self.sender.calls, [keys(key_events(("win", "tab"))), keys(key_events(("volume_down",))),
                                             keys(key_events(("win", "d")))])

    def test_app_switch_stops_scrolling(self):
        self.ex.perform("hold_down")
        self.assertTrue(self.ex.scroll.scroller.hold_dir)
        self.ex.perform("app_next")
        self.assertFalse(self.ex.scroll.scroller.hold_dir)
        self.assertTrue(self.ex.switcher.alt_down)

    def test_other_actions_release_alt(self):
        self.ex.perform("app_next")
        self.ex.perform("volume_up")
        self.assertFalse(self.ex.switcher.alt_down)
        self.assertIn([("key", VK["alt"], True)], self.sender.calls)

    def test_errors_are_logged_never_raised(self):
        ex = Executor(sender=FakeSender(fail=True), windows=self.w, router=NoRouter(), start_threads=False)
        with self.assertLogs("gesturescroll.actions", "ERROR"):
            self.assertFalse(ex.perform("volume_up"))
        with self.assertLogs("gesturescroll.actions", "ERROR"):
            self.assertFalse(ex.perform("app_prev"))
        self.assertFalse(ex.switcher.alt_down)

    def test_unknown_action(self):
        with self.assertLogs("gesturescroll.actions", "WARNING"):
            self.assertFalse(self.ex.perform("teletrasporto"))

    def test_glide_opposite_to_running_hold_is_dropped(self):
        self.assertTrue(self.ex.perform("hold_up"))
        self.assertFalse(self.ex.perform("glide_down"))

    def test_stop_all_stops_scroll_and_releases_alt(self):
        self.ex.perform("hold_up")
        self.ex.perform("app_next")
        self.ex.stop_all()
        self.assertFalse(self.ex.scroll.scroller.hold_dir)
        self.assertFalse(self.ex.switcher.alt_down)

    def test_poll_errors_are_isolated(self):
        class Broken(FakeWindows):
            def foreground(self):
                raise OSError("boom")
        ex = Executor(sender=self.sender, windows=Broken(WINDOWS), router=NoRouter(), start_threads=False)
        with self.assertLogs("gesturescroll.actions", "ERROR"):
            ex.poll()


if __name__ == "__main__":
    unittest.main()
