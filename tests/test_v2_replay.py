"""The v2 bench itself (recorder v3 format, loading, resampling, rotation, pipeline)."""
import json
import tempfile
import unittest
from pathlib import Path

from gesturescroll import features
from gesturescroll.recorder import FORMAT_VERSION, frame_entry, recording_dict
from gesturescroll.types import Intent, RawHand
from tests import replay
from tests.fakes import pose_hand


def synthetic_frames(fps=15.0):
    """1 s other, 2 s fist, 0.5 s no hand, 2 s two_up (right hand), a left hand throughout."""
    frames, t = [], 100.0
    plan = [("reading", 1.0), ("fist", 2.0), (None, 0.5), ("two_up", 2.0)]
    for name, secs in plan:
        for _ in range(int(round(secs * fps))):
            hands = [RawHand("Left", 0.95, pose_hand("open", center=(0.25, 0.6)), None)]
            if name:
                hands.append(RawHand("Right", 0.98, pose_hand(name, center=(0.7, 0.62)),
                                     [(0.001 * i, 0.0, 0.0) for i in range(21)]))
            frames.append((t, hands))
            t += 1.0 / fps
    segments = [{"name": "lettura", "start": 100.0, "end": 101.0, "cues": []},
                {"name": "pugno", "start": 101.0, "end": 103.0, "cues": [101.0]},
                {"name": "dita_su", "start": 103.5, "end": 105.5, "cues": [103.5]}]
    return frames, segments


class RecordingFormatTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def save_v3(self):
        frames, segments = synthetic_frames()
        rec = recording_dict([frame_entry(t, hs) for t, hs in frames], segments,
                             {"backend": "MSMF", "width": 640, "height": 360, "first_shape": (360, 640, 3)})
        path = self.root / "rec_v3.json"
        path.write_text(json.dumps(rec), encoding="utf-8")
        return path, rec

    def test_v3_fields(self):
        _, rec = self.save_v3()
        self.assertEqual(rec["version"], FORMAT_VERSION)
        self.assertEqual(rec["backend"], "MSMF")
        self.assertAlmostEqual(rec["fps"], 15.0, delta=0.1)
        presence = {s["name"]: s["presence"] for s in rec["segments"]}
        self.assertEqual(presence, {"lettura": 1.0, "pugno": 1.0, "dita_su": 1.0})
        hand = rec["frames"][0][1][1]
        self.assertEqual(set(hand), {"label", "score", "lm", "world", "track_id"})

    def test_v3_roundtrip(self):
        path, _ = self.save_v3()
        r = replay.load_recording(path)
        self.assertEqual(r.version, 3)
        self.assertAlmostEqual(r.fps, 15.0, delta=0.1)
        right = [h for h in r.frames[20][1] if h.label == "Right"][0]
        self.assertEqual(len(right.world), 21)
        self.assertEqual(r.meta["backend"], "MSMF")

    def test_v2_still_loads(self):
        frames, segments = synthetic_frames()
        v2 = {"version": 2, "segments": segments,
              "frames": [[t, [{"label": h.label, "score": h.score, "lm": h.lm} for h in hs]] for t, hs in frames]}
        path = self.root / "rec_v2.json"
        path.write_text(json.dumps(v2), encoding="utf-8")
        r = replay.load_recording(path)
        self.assertEqual(r.version, 2)
        self.assertAlmostEqual(r.fps, 15.0, delta=0.5)
        self.assertTrue(all(h.world is None and h.track_id == 0 for _, hs in r.frames for h in hs))


class TransformTests(unittest.TestCase):
    def test_resample_rate_and_interpolation(self):
        frames, _ = synthetic_frames(15.0)
        out = replay.resample(frames, 26.0)
        span = frames[-1][0] - frames[0][0]
        self.assertAlmostEqual(len(out), span * 26 + 1, delta=1)
        steps = {round(b[0] - a[0], 6) for a, b in zip(out, out[1:])}
        self.assertEqual(len(steps), 1)
        # halfway between two frames of a moving point
        a = (0.0, [RawHand("Right", 1.0, [(0.0, 0.0, 0.0)] * 21)])
        b = (0.1, [RawHand("Right", 1.0, [(0.2, 0.4, 0.0)] * 21)])
        mid = replay.resample([a, b], 20.0)[1][1][0].lm[0]
        self.assertAlmostEqual(mid[0], 0.1)
        self.assertAlmostEqual(mid[1], 0.2)

    def test_resample_keeps_hand_loss(self):
        frames, _ = synthetic_frames(15.0)
        out = replay.resample(frames, 26.0)
        gap = [hs for t, hs in out if 103.05 < t < 103.45]
        self.assertTrue(gap)
        self.assertTrue(all(all(h.label == "Left" for h in hs) for hs in gap))

    def test_rotation_keeps_the_shape(self):
        h = RawHand("Right", 1.0, pose_hand("two_up"), [(0.01 * i, 0.02 * i, 0.0) for i in range(21)])
        a = features.compute(h, model=False)
        r = replay.rotate_hand(h, 30)
        b = features.compute(r, model=False)
        for f in a.flex:
            self.assertAlmostEqual(a.flex[f], b.flex[f], places=4)
        self.assertAlmostEqual(a.center[0], b.center[0], places=6)
        self.assertAlmostEqual(a.center[1], b.center[1], places=6)
        self.assertNotAlmostEqual(a.thumb_dir[0], b.thumb_dir[0], places=2)
        self.assertAlmostEqual(r.world[1][0] ** 2 + r.world[1][1] ** 2, 0.01 ** 2 + 0.02 ** 2)


class PipelineTests(unittest.TestCase):
    def setUp(self):
        frames, segments = synthetic_frames()
        self.rec = replay.Recording(frames, segments, 3, 15.0, {}, "synthetic")

    def test_pose_level_pipeline(self):
        res = replay.run_pipeline(self.rec, gestures_factory=False, model=False)
        self.assertFalse(res.gestures_ran)
        shares = replay.pose_shares(res)
        self.assertEqual(shares["lettura"]["shares"]["none"], 1.0)
        self.assertGreater(shares["pugno"]["shares"]["fist"], 0.8)
        self.assertGreater(shares["dita_su"]["shares"]["two_up"], 0.8)
        self.assertTrue(all(s["valid"] for s in shares.values()))
        frame_level = replay.pose_shares(res, frame_level=True)
        self.assertEqual(frame_level["pugno"]["shares"]["fist"], 1.0)
        from_cue = replay.pose_shares(res, from_cue=0.4)
        self.assertEqual(from_cue["pugno"]["shares"]["fist"], 1.0)

    def test_pipeline_at_other_rates_and_tilts(self):
        for fps, rot in ((26, 0), (None, 30), (26, -30)):
            res = replay.run_pipeline(self.rec, fps=fps, rotate=rot, gestures_factory=False, model=False)
            shares = replay.pose_shares(res, from_cue=0.4)
            self.assertEqual(shares["pugno"]["shares"]["fist"], 1.0, (fps, rot))
            self.assertEqual(shares["dita_su"]["shares"]["two_up"], 1.0, (fps, rot))

    def test_gestures_plug_in_and_actions_are_counted(self):
        seen = []

        class FistHold:
            name, group = "scroll", "scroll"

            def update(self, ctx):
                seen.append(ctx)
                if ctx.pose.label == "fist" and ctx.pose.hand_present:
                    return [Intent("scroll", "hold_up", True, "scroll")]
                return []

        class Arbiter:
            def __init__(self, profile):
                pass

            def decide(self, intents, ctx, t):
                return [i.action for i in intents], []

        old = replay._default_arbiter
        replay._default_arbiter = lambda: Arbiter
        try:
            res = replay.run_pipeline(self.rec, gestures_factory=lambda p: [FistHold()], model=False)
        finally:
            replay._default_arbiter = old
        self.assertTrue(res.gestures_ran)
        seg = res.per_segment()
        self.assertGreater(seg["pugno"]["hold_s"]["hold_up"], 1.4)
        self.assertNotIn("hold_up", seg["dita_su"]["hold_s"])
        ctx = seen[20]
        self.assertEqual(ctx.primary.raw.label, "Right")
        self.assertEqual(len(ctx.hands), 2)
        self.assertTrue(hasattr(ctx, "tracker"))

    def test_without_arbiter_intents_pass_through(self):
        class Always:
            def update(self, ctx):
                return [Intent("x", "task_view", False, "system")]

        old = replay._default_arbiter
        replay._default_arbiter = lambda: None
        try:
            res = replay.run_pipeline(self.rec, gestures_factory=lambda p: [Always()], model=False)
        finally:
            replay._default_arbiter = old
        seg = self.rec.segments[0]
        expected = len(res.in_segment(seg, replay.SEGMENT_TAIL_S))   # actions just after a segment count too
        self.assertEqual(res.per_segment()["lettura"]["actions"]["task_view"], expected)


if __name__ == "__main__":
    unittest.main()
