import unittest

from gesturescroll import features, poses
from gesturescroll.profile import Profile
from tests.fakes import hand3d, pose_hand, raw_hand


def pose(lm, probs=None, profile=None, label="Right"):
    f = features.compute(raw_hand(lm, label=label), model=False)
    if probs:
        f.probs = probs
    return poses.classify(f, profile or Profile())


class GeometryRuleTests(unittest.TestCase):
    def test_each_synthetic_pose_at_any_tilt(self):
        expected = {"fist": "fist", "two_up": "two_up", "open": "open", "pinch": "pinch",
                    "thumb_up": "thumb_up", "thumb_down": "thumb_down", "hook": "other", "reading": "other"}
        for name, label in expected.items():
            for roll in (0, -30, 30):
                if name.startswith("thumb") and roll:
                    continue  # direction is image-space by design, see test_thumb_direction_bounds
                with self.subTest(name=name, roll=roll):
                    self.assertEqual(pose(pose_hand(name, roll=roll)).label, label)

    def test_thumb_direction_bounds(self):
        # up when dy <= -0.5 (60 deg either side of vertical), down when dy >= 0.2
        self.assertEqual(pose(pose_hand("thumb_up", roll=55)).label, "thumb_up")
        self.assertEqual(pose(pose_hand("thumb_up", roll=-55)).label, "thumb_up")
        self.assertEqual(pose(pose_hand("thumb_down", roll=75)).label, "thumb_down")
        sideways = pose(pose_hand("thumb_up", roll=90))
        self.assertNotIn(sideways.label, ("thumb_up", "thumb_down", "fist"))

    def test_thumb_out_is_never_a_fist(self):
        self.assertEqual(pose(pose_hand("thumb_up", roll=90)).label, "other")

    def test_loose_fist_is_not_a_thumb_up(self):
        # 13-12 fist at 70% of its bend: thumb resting along the side (out 0.98), pointing up-ish
        from tests.gesture_fakes import feat
        f = feat((156, 185, 190, 196))
        f.thumb_ext, f.thumb_out, f.thumb_dir = 0.95, 0.98, (0.3, -0.55)
        self.assertNotIn(poses.classify(f, Profile()).label, ("thumb_up", "thumb_down", "fist"))
        f.thumb_out = 1.11                         # the user's real thumb-down's p10
        f.thumb_dir = (0.3, 0.42)
        self.assertEqual(poses.classify(f, Profile()).label, "thumb_down")

    def test_fist_needs_tucked_thumb_and_palm_towards_camera(self):
        loose = hand3d("fist", thumb="side")
        self.assertNotEqual(pose(loose).label, "fist")
        back = [(1.0 - x, y, z) for x, y, z in pose_hand("fist")]   # right hand seen from the back
        self.assertNotEqual(pose(back).label, "fist")
        self.assertEqual(pose(back, label="Left").label, "fist")

    def test_back_of_hand_thumb_shape_needs_the_model(self):
        back = [(1.0 - x, y, z) for x, y, z in pose_hand("thumb_up")]
        self.assertNotEqual(pose(back).label, "thumb_up")
        self.assertEqual(pose(back, {"like": 0.8}).label, "thumb_up")

    def test_thresholds_come_from_the_profile(self):
        p = Profile()
        p.poses["ext_deg"] = 20.0   # two_up index/middle are ~31-42 deg: no longer "extended"
        self.assertNotEqual(pose(pose_hand("two_up"), profile=p).label, "two_up")
        self.assertEqual(pose(pose_hand("two_up"), profile={"ext_deg": 55.0}).label, "two_up")


class ModelVoteTests(unittest.TestCase):
    def test_two_up_vote_catches_curled_ring_pinky(self):
        lm = hand3d({"index": (8, 15, 8), "middle": (10, 20, 10), "ring": (50, 40, 10), "pinky": (50, 40, 10)},
                    thumb="tucked")
        self.assertNotEqual(pose(lm).label, "two_up")
        self.assertEqual(pose(lm, {"two_up": 0.3, "peace": 0.3}).label, "two_up")

    def test_two_up_vote_needs_ring_pinky_somewhat_folded(self):
        self.assertEqual(pose(pose_hand("open"), {"peace": 0.9}).label, "open")

    def test_fist_vote(self):
        lm = hand3d({f: (60, 50, 20) for f in ("index", "middle", "ring", "pinky")}, thumb="tucked")
        self.assertNotEqual(pose(lm).label, "fist")   # all four ~130 deg: not a geometric fist
        self.assertEqual(pose(lm, {"fist": 0.7}).label, "fist")
        weak = hand3d({f: (40, 40, 10) for f in ("index", "middle", "ring", "pinky")}, thumb="tucked")
        self.assertNotEqual(pose(weak, {"fist": 0.9}).label, "fist")

    def test_like_dislike_presence_but_direction_from_geometry(self):
        # the model says "dislike" for a thumb that points up: geometry decides the direction
        self.assertEqual(pose(pose_hand("thumb_up"), {"dislike": 0.99}).label, "thumb_up")
        # a sideways thumb is not a thumb gesture whatever the model says
        self.assertNotIn(pose(pose_hand("thumb_up", roll=90), {"like": 0.99}).label, ("thumb_up", "thumb_down"))

    def test_timeout_vote_beats_open(self):
        self.assertEqual(pose(pose_hand("open"), {"timeout": 0.85, "xsign": 0.1}).label, "timeout")
        self.assertEqual(pose(pose_hand("open"), {"timeout": 0.8}).label, "open")

    def test_evidence_is_reported(self):
        ev = pose(pose_hand("fist"), {"fist": 0.2}).evidence
        self.assertTrue(ev["fist_geo"])
        self.assertEqual(ev["fist_model"], 0.2)
        self.assertEqual(len(ev["flex"]), 4)


if __name__ == "__main__":
    unittest.main()
