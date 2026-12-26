"""Personal calibration: the step list, the guided session (no window, no camera) and
fit_profile() on the two real recordings (their segments mapped to calibration roles)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gesturescroll import calibration as cal
from gesturescroll import recorder
from gesturescroll.gestures import GESTURE_NAMES
from gesturescroll.profile import DEFAULT_POSES, GESTURE_RANGES, POSE_RANGES, Profile, from_dict
from tests.fakes import pose_hand
from tests.replay import GESTI_RECORDINGS, RECORDINGS

RESULTS = {cal.RESULT_OK, cal.RESULT_FAIL, cal.RESULT_UNTESTED}


class StepListTests(unittest.TestCase):
    def test_total_length_is_four_to_six_minutes(self):
        total = cal.schedule_seconds()
        self.assertGreaterEqual(total, 240)
        self.assertLessEqual(total, 360)

    def test_every_step_has_a_role_and_every_role_a_step(self):
        roles = [cal.ROLES.get(name) for name, *_ in cal.STEPS]
        self.assertNotIn(None, roles)
        self.assertEqual(set(roles), set(cal.ROLE_NAMES))
        self.assertEqual(len({name for name, *_ in cal.STEPS}), len(cal.STEPS))

    def test_design_counts(self):
        by = {name: (dur, every, n) for name, _, dur, every, n in cal.STEPS}
        self.assertEqual(sum(1 for n, *_ in cal.STEPS if cal.ROLES[n] == "fist"), 2)
        self.assertEqual(sum(1 for n, *_ in cal.STEPS if cal.ROLES[n] == "two_up"), 2)
        self.assertEqual(by["richiamo"][2], 5)
        self.assertEqual(by["colpo_destra"][2], 3)
        self.assertEqual(by["colpo_sinistra"][2], 3)
        self.assertEqual(by["mani_T"][2], 2)
        self.assertEqual(by["pizzico"][2], 3)
        self.assertGreaterEqual(by["lettura"][0], 15)
        self.assertGreaterEqual(by["lettura_libera"][0], 20)
        for name, _, dur, every, n in cal.STEPS:
            if cal.ROLES[name] in ("fist", "two_up", "thumb_up", "thumb_down"):
                self.assertGreaterEqual(dur - 1.0, 4.0, name)       # 4 s held after the cue
            if n:
                self.assertLessEqual(1.0 + every * (n - 1) + 1.0, dur, name)   # room after the last cue

    def test_instructions_are_italian_tu(self):
        for name, instr, *_ in cal.STEPS:
            self.assertTrue(instr.strip(), name)
            self.assertNotRegex(instr.lower(), r"\b(lei|sua|faccia|tenga)\b", name)

    def test_recorder_sets(self):
        self.assertIs(recorder.SETS["calibrazione"], cal.STEPS)
        self.assertIs(recorder.SETS["lettura"], recorder.STEPS)
        self.assertIs(recorder.SETS["gesti"], recorder.STEPS_GESTI)
        self.assertIs(recorder.SETS["pollice"], recorder.STEPS_POLLICE)


class RecorderEntryTests(unittest.TestCase):
    def test_calibrazione_points_to_the_window(self):
        with mock.patch.object(recorder.offline, "install"), \
                mock.patch.object(recorder, "_error_box") as box, \
                mock.patch.object(recorder.Recorder, "run") as run:
            recorder.main(["--set", "calibrazione"])
        self.assertIn("Calibrate", box.call_args[0][0])
        run.assert_not_called()

    def test_other_sets_still_record(self):
        for name in ("lettura", "gesti", "pollice"):
            with mock.patch.object(recorder.offline, "install"), \
                    mock.patch.object(recorder.Recorder, "run") as run:
                recorder.main(["--set", name])
            run.assert_called_once_with()

    def test_unknown_set_is_reported(self):
        with mock.patch.object(recorder.offline, "install"), \
                mock.patch.object(recorder, "_error_box") as box, \
                mock.patch.object(recorder.Recorder, "run") as run:
            recorder.main(["--set", "boh"])
        box.assert_called_once()
        run.assert_not_called()

    def test_save_with_calib_suffix(self):
        with tempfile.TemporaryDirectory() as d:
            r = recorder.Recorder("calibrazione")
            r.segments = [{"name": "lettura", "start": 1.0, "end": 2.0, "cues": []}]
            path = r.save(suffix="_calib", out=d)
            self.assertTrue(path.name.endswith("_calib.json"))
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["version"], recorder.FORMAT_VERSION)


def _hand(y=0.6, label="Right"):
    lm = [[0.5, 0.5, 0.0]] * 21
    lm = [list(p) for p in lm]
    lm[0] = [0.5, y, 0.0]
    return {"label": label, "score": 0.99, "lm": lm, "world": None, "track_id": 1}


class SessionTests(unittest.TestCase):
    STEPS = [("uno", "Fai uno.", 3, 1.0, 1), ("due", "Fai due.", 2, None, 0)]

    def drive(self, s, frames, t, until, dt=0.05, hand=True, y=0.6):
        while t < until:
            frames.append([t, [_hand(y)] if hand else []])
            s.tick(t)
            t = round(t + dt, 6)
        return t

    def test_framing_needs_the_wrist_above_the_line_for_two_seconds(self):
        frames = []
        s = cal.Session(frames, "right", steps=self.STEPS, pause_s=1.0)
        t = self.drive(s, frames, 0.0, 3.0, hand=False)
        self.assertEqual(s.phase, "framing")
        self.assertIn("cannot see", s.tick(t).text)
        t = self.drive(s, frames, t, 6.0, y=0.97)
        self.assertEqual(s.phase, "framing")
        self.assertIn("Raise your hand", s.tick(t).text)
        t = self.drive(s, frames, t, t + 1.5)
        self.assertEqual(s.phase, "framing")
        self.drive(s, frames, t, t + 0.6)
        self.assertEqual(s.phase, "pause")

    def test_continue_anyway_after_a_while(self):
        frames = []
        s = cal.Session(frames, "right", steps=self.STEPS, pause_s=1.0)
        self.assertEqual(s.tick(0.0).buttons, ())
        v = s.tick(cal.FRAMING_HELP_S + 0.1)
        self.assertIn("continua", [k for k, _ in v.buttons])
        s.choose("continua", cal.FRAMING_HELP_S + 0.2)
        self.assertEqual(s.phase, "pause")

    def test_steps_record_segments_with_cues(self):
        frames = []
        s = cal.Session(frames, "right", steps=self.STEPS, pause_s=1.0)
        t = self.drive(s, frames, 0.0, 2.2)          # framing done at ~2.0
        self.assertEqual(s.phase, "pause")
        cue_seen = False
        while not s.done and t < 30:
            frames.append([t, [_hand()]])
            v = s.tick(t)
            cue_seen = cue_seen or v.cue == "NOW!"
            t = round(t + 0.05, 6)
        self.assertTrue(s.done)
        self.assertTrue(cue_seen)
        self.assertEqual([x["name"] for x in s.segments], ["uno", "due"])
        uno = s.segments[0]
        self.assertAlmostEqual(uno["end"] - uno["start"], 3.0, places=3)
        self.assertAlmostEqual(uno["cues"][0] - uno["start"], 1.0, places=3)
        self.assertEqual(s.segments[1]["cues"], [])
        self.assertGreaterEqual(uno["presence"], 0.95)

    def test_low_presence_offers_a_redo(self):
        frames = []
        s = cal.Session(frames, "right", steps=self.STEPS, pause_s=1.0)
        t = self.drive(s, frames, 0.0, 2.2)
        t = self.drive(s, frames, t, t + 1.0)          # the pause
        self.assertEqual(s.phase, "step")
        t = self.drive(s, frames, t, t + 3.1, hand=False)
        self.assertEqual(s.phase, "check")
        v = s.tick(t)
        self.assertEqual([k for k, _ in v.buttons], ["rifai", "avanti"])
        self.assertRegex(v.text, r"only \d+% of the time")
        s.choose("rifai", t)
        self.assertEqual(s.phase, "pause")
        self.assertEqual(s.segments, [])
        self.assertIn("Again", s.tick(t).title)
        t = self.drive(s, frames, t, t + 4.2)          # pause + the step again, hand seen
        self.assertEqual([x["name"] for x in s.segments], ["uno"])
        self.assertEqual(s.phase, "pause")
        self.assertEqual(s.i, 1)

    def test_skip_keeps_the_weak_step(self):
        frames = []
        s = cal.Session(frames, "right", steps=self.STEPS, pause_s=1.0)
        t = self.drive(s, frames, 0.0, 2.2)
        t = self.drive(s, frames, t, t + 1.0)
        t = self.drive(s, frames, t, t + 3.1, hand=False)
        s.choose("avanti", t)
        self.assertEqual(s.i, 1)
        self.assertLess(s.segments[0]["presence"], cal.REDO_BELOW)

    def test_full_schedule_runs_in_the_planned_time(self):
        frames = []
        s = cal.Session(frames, "right")
        t = 0.0
        while not s.done and t < 600:
            frames.append([t, [_hand()]])
            s.tick(t)
            t = round(t + 0.1, 6)
        self.assertTrue(s.done)
        self.assertAlmostEqual(t, cal.schedule_seconds() + cal.FRAMING_S, delta=2.0)
        self.assertEqual([x["name"] for x in s.segments], [n for n, *_ in cal.STEPS])


class FitThresholdTests(unittest.TestCase):
    def test_midpoint_between_gesture_and_negatives(self):
        new, note, p, n = cal.fit_threshold("fist_min_deg", True, [210.0] * 20, [180.0] * 20, 10, 90, 190.0)
        self.assertAlmostEqual(new, 195.0)
        self.assertEqual((p, n), (210.0, 180.0))

    def test_overlap_keeps_the_old_value(self):
        new, note, *_ = cal.fit_threshold("fist_min_deg", True, [180.0] * 20, [200.0] * 20, 10, 90, 190.0)
        self.assertEqual(new, 190.0)
        self.assertIn("sovrappongono", note)

    def test_few_frames_keep_the_old_value(self):
        new, note, *_ = cal.fit_threshold("ext_deg", False, [40.0] * 3, [120.0] * 50, 90, 10, 55.0)
        self.assertEqual(new, 55.0)
        self.assertIn("pochi dati", note)

    def test_clamped_to_safe_bounds(self):
        new, note, *_ = cal.fit_threshold("ext_deg", False, [40.0] * 20, [160.0] * 20, 90, 10, 55.0)
        self.assertEqual(new, cal.FIT_BOUNDS["ext_deg"][1])
        self.assertIn("intervallo sicuro", note)

    def test_without_negatives_it_only_loosens(self):
        tight, *_ = cal.fit_threshold("two_up_rp_deg", True, [185.0] * 20, [], 10, 90, 120.0)
        self.assertEqual(tight, 120.0)
        loose, *_ = cal.fit_threshold("two_up_rp_deg", True, [115.0] * 20, [], 10, 90, 120.0)
        self.assertEqual(loose, 105.0)

    def test_bounds_are_inside_the_profile_ranges(self):
        for key, (lo, hi) in cal.FIT_BOUNDS.items():
            rlo, rhi = POSE_RANGES[key]
            self.assertTrue(rlo <= lo < hi <= rhi, key)
            self.assertTrue(lo <= DEFAULT_POSES[key] <= hi, key)
        for (g, k), values in cal.SEARCH.items():
            lo, hi = GESTURE_RANGES[(g, k)]
            self.assertTrue(all(lo <= v <= hi for v in values), (g, k))


def _synthetic_recording():
    """lettura (reading pose), pugno_1 (fist), due_dita_fronte (two up): 15 fps, right hand."""
    frames, segments, t = [], [], 100.0
    for name, pose, secs, cues in (("lettura", "reading", 6.0, []), ("pugno_1", "fist", 6.0, [1.0]),
                                   ("due_dita_fronte", "two_up", 6.0, [1.0])):
        start = t
        for k in range(int(secs * 15)):
            shape = pose if (not cues or t - start >= 0.9) else "reading"
            lm = pose_hand(shape, center=(0.6, 0.6))
            frames.append([round(t, 4), [{"label": "Right", "score": 0.99, "lm": [list(p) for p in lm],
                                          "world": None, "track_id": 1}]])
            t += 1.0 / 15
        segments.append({"name": name, "start": start, "end": t, "cues": [start + c for c in cues]})
        t += 2.0
    return {"version": 3, "hand": "right", "segments": segments, "frames": frames}


class FitSyntheticTests(unittest.TestCase):
    def test_dict_input_and_report_shape(self):
        base = Profile()
        before = base.to_dict()
        prof, rep = cal.fit_profile(_synthetic_recording(), base)
        self.assertEqual(base.to_dict(), before)                 # the base is not modified
        self.assertTrue(prof.source.startswith("calibration:"))
        self.assertEqual(set(rep["gestures"]), set(GESTURE_NAMES))
        self.assertEqual({s["name"] for s in rep["steps"]}, {"lettura", "pugno_1", "due_dita_fronte"})
        self.assertEqual(rep["gestures"]["scroll"]["result"], cal.RESULT_OK, rep["gestures"]["scroll"])
        self.assertTrue(prof.enabled("scroll"))
        # nothing recorded for these: they keep the base state
        for key in ("swipe_right", "volume", "pause", "zoom", "swipe_up"):
            self.assertEqual(rep["gestures"][key]["result"], cal.RESULT_UNTESTED, key)
            self.assertEqual(prof.enabled(key), base.enabled(key), key)
        text = cal.format_report(rep)
        self.assertIn(GESTURE_NAMES["scroll"], text)

    def test_untested_gestures_keep_a_switched_on_state(self):
        base = Profile()
        base.enable("swipe_up")
        base.disable("volume")
        prof, _ = cal.fit_profile(_synthetic_recording(), base)
        self.assertTrue(prof.enabled("swipe_up"))
        self.assertFalse(prof.enabled("volume"))

    def test_profile_roundtrip_and_previous_kept(self):
        prof, _ = cal.fit_profile(_synthetic_recording(), Profile())
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "profile.json"
            Profile().save(path)
            prof.save(path, keep_previous=True)
            self.assertTrue((Path(d) / "profile.prev.json").exists())
            again = from_dict(json.loads(path.read_text(encoding="utf-8")))
            self.assertEqual(again.poses, prof.poses)
            self.assertEqual(again.gestures, prof.gestures)


@unittest.skipUnless(RECORDINGS and GESTI_RECORDINGS, "no recordings")
class FitRecordingTests(unittest.TestCase):
    """The two real sessions, their segment names mapped to calibration roles (calibration.ROLES)."""

    @classmethod
    def setUpClass(cls):
        cls.fits = {p.name: cal.fit_profile(p, Profile()) for p in (RECORDINGS[-1], GESTI_RECORDINGS[0])}

    def test_thresholds_within_bounds(self):
        for name, (prof, rep) in self.fits.items():
            keys = {t["key"] for t in rep["thresholds"]}
            self.assertEqual(keys, set(cal.FIT_BOUNDS), name)
            for t in rep["thresholds"]:
                lo, hi = cal.FIT_BOUNDS[t["key"]]
                self.assertTrue(lo <= t["new"] <= hi, (name, t))
                self.assertEqual(prof.pose(t["key"]), t["new"])
                self.assertTrue(t["note"])
            for key, value in prof.poses.items():
                lo, hi = POSE_RANGES[key]
                self.assertTrue(lo <= value <= hi, (name, key, value))
            for p in rep["params"]:
                lo, hi = GESTURE_RANGES[(p["gesture"], p["key"])]
                self.assertTrue(lo <= p["new"] <= hi, (name, p))

    def test_report_card(self):
        for name, (prof, rep) in self.fits.items():
            self.assertEqual(set(rep["gestures"]), set(GESTURE_NAMES), name)
            for key, g in rep["gestures"].items():
                self.assertIn(g["result"], RESULTS, (name, key))
                self.assertTrue(g["detail"], (name, key))
                self.assertEqual(prof.enabled(key), g["enabled"], (name, key))
                if g["result"] == cal.RESULT_OK:
                    self.assertTrue(g["enabled"], (name, key))
                if g["result"] == cal.RESULT_FAIL:
                    self.assertFalse(g["enabled"], (name, key))
            self.assertTrue(rep["steps"])

    def test_known_outcomes(self):
        lettura = self.fits[RECORDINGS[-1].name][1]["gestures"]
        gesti = self.fits[GESTI_RECORDINGS[0].name][1]["gestures"]
        self.assertEqual(lettura["scroll"]["result"], cal.RESULT_OK, lettura["scroll"])
        self.assertEqual(lettura["beckon"]["result"], cal.RESULT_OK, lettura["beckon"])
        self.assertEqual(gesti["swipe_right"]["result"], cal.RESULT_OK, gesti["swipe_right"])
        self.assertEqual(gesti["pause"]["result"], cal.RESULT_OK, gesti["pause"])
        # the user's recorded zoom is a two-hand grip: the one-hand pinch-spread is not recognised
        self.assertEqual(gesti["zoom"]["result"], cal.RESULT_FAIL, gesti["zoom"])
        self.assertFalse(self.fits[GESTI_RECORDINGS[0].name][0].enabled("zoom"))
        # steps with the hand seen too little are "non provato", never "da rifare"
        self.assertEqual(gesti["swipe_left"]["result"], cal.RESULT_UNTESTED)
        self.assertEqual(gesti["volume"]["result"], cal.RESULT_UNTESTED)

    def test_fitted_profile_is_a_valid_profile_file(self):
        for prof, _ in self.fits.values():
            again = from_dict(json.loads(json.dumps(prof.to_dict())))
            self.assertEqual(again.poses, prof.poses)
            self.assertEqual(again.gestures, prof.gestures)


if __name__ == "__main__":
    unittest.main()
