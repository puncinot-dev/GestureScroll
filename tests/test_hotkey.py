import unittest

from gesturescroll.hotkey import MOD_ALT, MOD_CONTROL, MOD_SHIFT, HotkeyListener, parse_hotkey, register_hotkeys


class HotkeyTests(unittest.TestCase):
    def test_parse_hotkey_default(self):
        self.assertEqual(parse_hotkey("ctrl+alt+s"), (MOD_CONTROL | MOD_ALT, 0x53))

    def test_parse_hotkey_case_and_spaces(self):
        self.assertEqual(parse_hotkey(" Ctrl + Shift + F9 "), (MOD_CONTROL | MOD_SHIFT, 0x78))

    def test_parse_hotkey_digit(self):
        self.assertEqual(parse_hotkey("alt+1"), (MOD_ALT, 0x31))

    def test_parse_hotkey_invalid_raises(self):
        for bad in ("", "ctrl+alt", "ctrl+banana", "s", "ctrl+s+d"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_hotkey(bad)


class TwoHotkeysTests(unittest.TestCase):
    """No real RegisterHotKey here: only what happens before the listener thread starts."""

    def test_listener_takes_several_bindings(self):
        f, g = (lambda: None), (lambda: None)
        h = HotkeyListener([("ctrl+alt+s", f), ("ctrl+alt+p", g)])
        self.assertEqual([spec for spec, _, _ in h.bindings], ["ctrl+alt+s", "ctrl+alt+p"])
        self.assertEqual(h.bindings[1][1], (MOD_CONTROL | MOD_ALT, ord("P")))

    def test_old_single_signature_still_works(self):
        h = HotkeyListener("ctrl+alt+s", lambda: None)
        self.assertEqual(len(h.bindings), 1)

    def test_duplicate_hotkeys_rejected(self):
        with self.assertRaises(ValueError):
            HotkeyListener([("ctrl+alt+p", None), ("Alt+Ctrl+P", None)])

    def test_only_invalid_specs_register_nothing(self):
        listener, failed = register_hotkeys([("ctrl+banana", lambda: None), ("p", lambda: None)])
        self.assertIsNone(listener)
        self.assertEqual(failed, ["ctrl+banana", "p"])


if __name__ == "__main__":
    unittest.main()
