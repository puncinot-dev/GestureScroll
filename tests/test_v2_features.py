import math
import unittest

from gesturescroll import features
from tests.fakes import hand3d, pose_hand, raw_hand


def feats(lm, label="Right", aspect=features.ASPECT):
    return features.compute(raw_hand(lm, label=label), aspect=aspect, model=False)


class FeatureTests(unittest.TestCase):
    def assertSameShape(self, a, b, places=6):
        for f in features.FINGERS:
            self.assertAlmostEqual(a.flex[f], b.flex[f], places=places - 3, msg=f)
        for k in ("thumb_ext", "thumb_out", "pinch", "facing"):
            self.assertAlmostEqual(getattr(a, k), getattr(b, k), places=places - 3, msg=k)

    def test_total_flexion_is_the_sum_of_the_three_joints(self):
        f = feats(pose_hand("fist"))
        for finger, (mcp, pip, dip) in f.flex_parts.items():
            self.assertAlmostEqual(f.flex[finger], mcp + pip + dip, places=6)
        # the synthetic fist bends 80+95+45 at the index
        self.assertAlmostEqual(f.flex["index"], 220, delta=1)

    def test_classes_land_where_the_recordings_put_them(self):
        fist, two, opn = feats(pose_hand("fist")), feats(pose_hand("two_up")), feats(pose_hand("open"))
        self.assertTrue(all(v > 200 for v in fist.flex.values()))
        self.assertLess(max(two.flex["index"], two.flex["middle"]), 55)
        self.assertGreater(min(two.flex["ring"], two.flex["pinky"]), 140)
        self.assertTrue(all(v < 30 for v in opn.flex.values()))

    def test_tilt_in_the_image_plane_changes_nothing_but_direction(self):
        for name in ("fist", "two_up", "open", "pinch", "thumb_up"):
            base = feats(pose_hand(name))
            for roll in (-30, 30, 75):
                with self.subTest(name=name, roll=roll):
                    self.assertSameShape(base, feats(pose_hand(name, roll=roll)))
                    self.assertAlmostEqual(base.width, feats(pose_hand(name, roll=roll)).width, places=6)

    def test_thumb_direction_turns_with_the_hand(self):
        up = feats(pose_hand("thumb_up"))
        self.assertLess(up.thumb_dir[1], -0.95)
        down = feats(pose_hand("thumb_down"))
        self.assertGreater(down.thumb_dir[1], 0.95)
        tilted = feats(pose_hand("thumb_down", roll=30))
        self.assertAlmostEqual(math.degrees(math.atan2(tilted.thumb_dir[1], tilted.thumb_dir[0])), 120, delta=0.5)

    def test_aspect_correction(self):
        """The same 3D hand seen through a 4:3 frame gives the same features once the right
        aspect is used, and wrong ones if a 16:9 aspect is assumed."""
        lm43 = pose_hand("two_up", roll=40, aspect=4 / 3)
        right = feats(lm43, aspect=4 / 3)
        self.assertSameShape(feats(pose_hand("two_up", roll=40)), right)
        wrong = feats(lm43, aspect=16 / 9)
        self.assertGreater(abs(wrong.flex["index"] - right.flex["index"]), 3)

    def test_width_and_center_units(self):
        f = feats(hand3d("open", center=(0.6, 0.5), width=0.2))
        self.assertAlmostEqual(f.center[0], 0.6 * features.ASPECT, places=6)
        self.assertAlmostEqual(f.center[1], 0.5, places=6)
        self.assertAlmostEqual(f.width, 0.2 * math.hypot(1.0, 0.1), places=6)

    def test_facing_sign_and_left_hand_mirror(self):
        self.assertGreater(feats(pose_hand("open")).facing, 0.9)
        mirrored = [(1.0 - x, y, z) for x, y, z in pose_hand("open")]
        self.assertGreater(feats(mirrored, label="Left").facing, 0.9)
        self.assertLess(feats(mirrored, label="Right").facing, -0.9)

    def test_fist_thumb_is_tucked_and_thumb_pose_is_out(self):
        self.assertLess(feats(pose_hand("fist")).thumb_out, 0.9)
        t = feats(pose_hand("thumb_up"))
        self.assertGreater(t.thumb_out, 0.9)
        self.assertGreater(t.thumb_ext, 0.95)
        self.assertLess(feats(pose_hand("pinch")).pinch, 0.2)

    def test_wrist_y_is_raw(self):
        lm = pose_hand("open")
        self.assertEqual(feats(lm).wrist_y, lm[0][1])

    def test_model_probabilities_optional(self):
        lm = pose_hand("two_up")
        self.assertEqual(features.compute(raw_hand(lm), model=False).probs, {})
        probs = features.compute(raw_hand(lm)).probs
        if probs:  # models/pose_mlp.npz present
            self.assertAlmostEqual(sum(probs.values()), 1.0, places=5)
            self.assertIn("two_up", probs)


class SelectPrimaryTests(unittest.TestCase):
    def hands(self):
        right_small = features.compute(raw_hand(hand3d("open", width=0.12), track_id=3), model=False)
        right_big = features.compute(raw_hand(hand3d("open", center=(0.3, 0.6), width=0.2), track_id=4),
                                     model=False)
        left = features.compute(raw_hand(hand3d("open", center=(0.2, 0.6)), label="Left", track_id=5),
                                model=False)
        return right_small, right_big, left

    def test_wanted_label_and_larger_hand(self):
        small, big, left = self.hands()
        self.assertIs(features.select_primary([small, big, left], "right"), big)
        self.assertIs(features.select_primary([small, big, left], "left"), left)
        self.assertIsNone(features.select_primary([left], "right"))
        self.assertIsNone(features.select_primary([], "right"))

    def test_previous_track_wins(self):
        small, big, left = self.hands()
        self.assertIs(features.select_primary([small, big, left], "right", prev_track_id=3), small)
        self.assertIs(features.select_primary([small, big, left], "any", prev_track_id=5), left)


if __name__ == "__main__":
    unittest.main()


class PoseModelCacheTests(unittest.TestCase):
    def test_probs_computed_once_per_frame_and_classify_agrees(self):
        from gesturescroll import posemodel
        if posemodel._model() is None:
            self.skipTest("models/pose_mlp.npz missing")
        lm = pose_hand("fist")
        p1 = posemodel.probs(lm)
        self.assertIs(posemodel.probs(lm), p1)               # cached for the same landmarks object
        label, p = posemodel.classify(lm)
        self.assertEqual(label, max(p1, key=p1.get))
        self.assertAlmostEqual(p, p1[label])
        other = pose_hand("open")
        self.assertIsNot(posemodel.probs(other), p1)
        self.assertEqual(posemodel.probs(None), {})
        self.assertEqual(posemodel.top({}), (None, 0.0))
