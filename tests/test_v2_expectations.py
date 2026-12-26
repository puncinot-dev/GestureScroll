"""Every recording with a tests/expectations/<name>.json meets it through the full v2 pipeline
(features -> poses -> temporal -> gestures -> arbiter), natively and resampled to 26 fps, with
the landmarks as recorded and turned by +-30 degrees. Segments where the primary hand was seen
in less than their min_presence are INVALID: skipped and printed, never passed."""
import unittest

from gesturescroll.profile import Profile
from tests.replay import (CONDITIONS, GESTI_RECORDINGS, RECORDINGS, check_expectations,
                          condition_name, known_failures, load_expectations, load_recording,
                          run_pipeline)

PATHS = [p for p in RECORDINGS + GESTI_RECORDINGS if load_expectations(p) is not None]


@unittest.skipUnless(PATHS, "no recordings with expectations")
class ExpectationTests(unittest.TestCase):
    def test_every_recording_at_every_condition(self):
        for path in PATHS:
            exp = load_expectations(path)
            rec = load_recording(path)
            for fps, rot in CONDITIONS:
                with self.subTest(recording=path.name, condition=condition_name(fps, rot)):
                    res = run_pipeline(rec, fps=fps, rotate=rot, unpause_segments=True)
                    failures, invalid = check_expectations(res, exp)
                    for line in known_failures(res, exp):
                        print(f"\n  NOTO (non superato, tollerato) {path.name}: {line}", end="")
                    if invalid:
                        names = ", ".join(x.split(":")[0].split(" ", 1)[1] for x in invalid)
                        print(f"\n  INVALID (saltati) {path.name} {condition_name(fps, rot)}: {names}", end="")
                    self.assertEqual(failures, [], "\n".join(failures))

    def test_every_expected_segment_exists(self):
        for path in PATHS:
            exp = load_expectations(path)
            names = {s["name"] for s in load_recording(path).segments}
            self.assertEqual(set(exp["segments"]) - names, set(), path.name)
            for segs in exp.get("variants", {}).values():
                self.assertEqual(set(segs) - names, set(), path.name)


class KnownFailureTests(unittest.TestCase):
    """A variant marked known_failure still checks its own floor, and the missed real rule is
    reported (not silently passed)."""

    class Result:
        resampled, rotate = None, 30

        def __init__(self, steps):
            self.steps = steps

        def per_segment(self):
            return {"pollice_giu": {"presence": 1.0, "actions": {"volume_down": self.steps},
                                    "hold_s": {}, "hold_max_s": {}}}

    EXP = {"segments": {"pollice_giu": {"expect": {"volume_down": [3, 10]}}},
           "variants": {"rot+30": {"pollice_giu": {"expect": {"volume_down": [1, 10]},
                                                   "known_failure": "geometria"}}}}

    def test_known_failure_is_reported_not_passed(self):
        res = self.Result(2)
        self.assertEqual(check_expectations(res, self.EXP), ([], []))
        known = known_failures(res, self.EXP)
        self.assertEqual(len(known), 1)
        self.assertIn("volume_down=2", known[0])
        self.assertIn("geometria", known[0])

    def test_the_variant_floor_still_fails(self):
        self.assertEqual(len(check_expectations(self.Result(0), self.EXP)[0]), 1)

    def test_met_requirement_is_not_reported(self):
        self.assertEqual(known_failures(self.Result(10), self.EXP), [])


@unittest.skipUnless(RECORDINGS and GESTI_RECORDINGS, "no recordings")
class ZoomEnabledTests(unittest.TestCase):
    """Zoom is off by default; switched on, it must still never fire on reading, free movement
    or the other gestures."""

    def test_no_zoom_outside_the_zoom_segments(self):
        p = Profile()
        p.enable("zoom")
        for path in (RECORDINGS[-1], GESTI_RECORDINGS[0]):
            per = run_pipeline(path, profile=p).per_segment()
            for name, seg in per.items():
                if name.startswith("zoom_"):
                    continue
                zooms = {k: v for k, v in seg["actions"].items() if k.startswith("zoom_")}
                self.assertEqual(zooms, {}, (path.name, name))


if __name__ == "__main__":
    unittest.main()
