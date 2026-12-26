import json
import tempfile
import unittest
from pathlib import Path

from gesturescroll import profile as P


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "profile.json"

    def tearDown(self):
        self.dir.cleanup()

    def write(self, data):
        self.path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")

    def test_defaults_when_missing(self):
        p = P.load_profile(self.path)
        self.assertEqual(p.hand, "right")
        self.assertEqual(p.source, "default")
        self.assertEqual(p.pose("fold_deg"), 140.0)
        self.assertTrue(p.enabled("scroll"))
        self.assertFalse(p.enabled("zoom"))
        self.assertFalse(p.enabled("swipe_down"))
        self.assertFalse(p.dry_run)

    def test_default_path_is_data_profile_json(self):
        self.assertEqual(P.PROFILE_PATH, P.ROOT / "data" / "profile.json")

    def test_corrupt_file_gives_defaults(self):
        self.write("{not json")
        with self.assertLogs("gesturescroll.profile", "WARNING"):
            p = P.load_profile(self.path)
        self.assertEqual(p.poses, P.DEFAULT_POSES)
        self.write("[1, 2]")
        with self.assertLogs("gesturescroll.profile", "WARNING"):
            self.assertEqual(P.load_profile(self.path).poses, P.DEFAULT_POSES)

    def test_values_are_read_and_clamped(self):
        self.write({"hand": "Left", "poses": {"fold_deg": 150, "ext_deg": 500, "grace_s": -3},
                    "gestures": {"scroll": {"speed_max": 12}, "zoom": {"enabled": True}}, "dry_run": True,
                    "source": "calibration:x.json"})
        with self.assertLogs("gesturescroll.profile", "WARNING") as logs:
            p = P.load_profile(self.path)
        self.assertEqual(p.hand, "left")
        self.assertEqual(p.pose("fold_deg"), 150.0)
        self.assertEqual(p.pose("ext_deg"), P.POSE_RANGES["ext_deg"][1])
        self.assertEqual(p.pose("grace_s"), 0.0)
        self.assertEqual(p.param("scroll", "speed_max"), 12.0)
        self.assertEqual(p.param("scroll", "speed_min"), 4.0)
        self.assertTrue(p.enabled("zoom"))
        self.assertTrue(p.dry_run)
        self.assertEqual(p.source, "calibration:x.json")
        self.assertEqual(sum("fuori intervallo" in m for m in logs.output), 2)

    def test_unknown_keys_warn_and_are_ignored(self):
        self.write({"colour": "blue", "poses": {"magic": 1}, "gestures": {"teleport": {"enabled": True},
                                                                         "scroll": {"turbo": 3}}})
        with self.assertLogs("gesturescroll.profile", "WARNING") as logs:
            p = P.load_profile(self.path)
        text = "\n".join(logs.output)
        for key in ("colour", "magic", "teleport", "turbo"):
            self.assertIn(key, text)
        self.assertNotIn("magic", p.poses)
        self.assertNotIn("teleport", p.gestures)

    def test_wrong_types_fall_back(self):
        self.write({"hand": "both", "poses": {"fold_deg": "high"}, "gestures": {"pause": {"enabled": "yes"}}})
        with self.assertLogs("gesturescroll.profile", "WARNING"):
            p = P.load_profile(self.path)
        self.assertEqual(p.hand, "right")
        self.assertEqual(p.pose("fold_deg"), 140.0)
        self.assertTrue(p.enabled("pause"))

    def test_enable_disable_helpers(self):
        p = P.Profile()
        p.disable("scroll")
        self.assertFalse(p.enabled("scroll"))
        p.enable("zoom")
        self.assertTrue(p.enabled("zoom"))
        p.set_enabled("swipe_up", True)
        self.assertIn("swipe_up", p.enabled_gestures())
        with self.assertRaises(KeyError):
            p.enable("teleport")

    def test_profiles_do_not_share_defaults(self):
        a, b = P.Profile(), P.Profile()
        a.disable("scroll")
        a.poses["fold_deg"] = 100.0
        self.assertTrue(b.enabled("scroll"))
        self.assertEqual(b.pose("fold_deg"), 140.0)
        self.assertTrue(P.DEFAULT_GESTURES["scroll"]["enabled"])

    def test_save_and_reload(self):
        p = P.Profile(hand="left", source="calibration:test")
        p.poses["fold_deg"] = 150.0
        p.disable("volume")
        p.save(self.path)
        q = P.load_profile(self.path)
        self.assertEqual(q.to_dict(), p.to_dict())

    def test_save_keeps_previous(self):
        P.Profile(source="first").save(self.path)
        P.Profile(source="second").save(self.path, keep_previous=True)
        prev = json.loads((self.path.parent / "profile.prev.json").read_text(encoding="utf-8"))
        self.assertEqual(prev["source"], "first")
        self.assertEqual(P.load_profile(self.path).source, "second")

    def test_every_default_has_a_range(self):
        self.assertEqual(set(P.DEFAULT_POSES), set(P.POSE_RANGES))
        for k, v in P.DEFAULT_POSES.items():
            lo, hi = P.POSE_RANGES[k]
            self.assertLessEqual(lo, v, k)
            self.assertLessEqual(v, hi, k)


if __name__ == "__main__":
    unittest.main()
