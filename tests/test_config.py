import json
import tempfile
import unittest
from pathlib import Path

from gesturescroll.config import Config, load_config

ROOT = Path(__file__).resolve().parent.parent


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def write(self, data):
        p = self.dir / "config.json"
        p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return p

    def test_missing_file_gives_defaults(self):
        self.assertEqual(load_config(self.dir / "nope.json"), Config())

    def test_defaults(self):
        c = Config()
        self.assertEqual((c.hotkey, c.pause_hotkey, c.hand, c.log_level), ("ctrl+alt+s", "ctrl+alt+p", "right", "info"))
        self.assertTrue(c.show_dot)

    def test_partial_override(self):
        c = load_config(self.write({"pause_hotkey": "ctrl+alt+q", "log_level": "DEBUG"}))
        self.assertEqual(c.pause_hotkey, "ctrl+alt+q")
        self.assertEqual(c.log_level, "debug")
        self.assertEqual(c.hotkey, "ctrl+alt+s")

    def test_old_gesture_keys_are_ignored_with_an_info_line(self):
        with self.assertLogs("gesturescroll.config", "INFO") as cm:
            c = load_config(self.write({"notches_per_gesture": 6, "swing": 0.25, "fist_min": 1.38, "hand": "left"}))
        self.assertEqual(c.hand, "left")
        self.assertFalse(hasattr(c, "notches_per_gesture"))
        self.assertTrue(any("ignorate" in m and "swing" in m for m in cm.output))

    def test_bad_values_fall_back(self):
        with self.assertLogs("gesturescroll.config", "WARNING"):
            c = load_config(self.write({"hand": "piede", "camera_index": "x", "detection_confidence": 5,
                                        "show_dot": 1, "log_level": "verbose"}))
        self.assertEqual(c, Config())

    def test_int_accepted_for_float(self):
        with self.assertLogs("gesturescroll.config", "WARNING"):
            c = load_config(self.write({"detection_confidence": 0}))
        self.assertEqual(c.detection_confidence, 0.3)        # out of range
        c = load_config(self.write({"detection_confidence": 0.5}))
        self.assertEqual(c.detection_confidence, 0.5)

    def test_invalid_json_gives_defaults(self):
        with self.assertLogs("gesturescroll.config", "WARNING"):
            self.assertEqual(load_config(self.write("{oops")), Config())

    def test_repo_config_has_only_app_settings(self):
        data = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        known = set(Config.__dataclass_fields__)
        self.assertLessEqual(set(data), known)
        self.assertEqual(load_config(ROOT / "config.json").pause_hotkey, "ctrl+alt+p")


if __name__ == "__main__":
    unittest.main()
