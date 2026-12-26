"""Pose level on the user's recordings: per segment, the share of hand-present frames per stable
pose, at the native frame rate, resampled to 26 fps and with the hands rotated +-30 degrees.
Segments counted from the first cue + 0.5 s. Segments under 60% hand presence are not evidence
and are skipped (the 13-12 recording lost many frames to the old face filter)."""
import unittest

from tests.replay import GESTI_RECORDINGS, RECORDINGS, pose_shares, run_pipeline

CONDITIONS = {"native": (None, 0), "26fps": (26, 0), "+30": (None, 30), "-30": (None, -30)}
NEGATIVE_LABELS = ("fist", "two_up", "thumb_up", "thumb_down", "timeout")


def shares_for(paths):
    if not paths:
        return {}
    out = {}
    for name, (fps, rot) in CONDITIONS.items():
        res = run_pipeline(paths[0], fps=fps, rotate=rot, gestures_factory=False)
        out[name] = pose_shares(res, from_cue=0.5)
    return out


class _Base(unittest.TestCase):
    SHARES = {}

    def share(self, cond, seg, label):
        r = self.SHARES[cond][seg]
        if not r["valid"]:
            self.skipTest(f"{seg}: presenza {r['presence']:.0%}")
        return r["shares"][label]

    def expect(self, seg, label, at_least, conditions=CONDITIONS):
        for cond in conditions:
            with self.subTest(cond=cond):
                self.assertGreaterEqual(self.share(cond, seg, label), at_least, (cond, seg, self.SHARES[cond][seg]))

    def quiet(self, seg, allow=0.05):
        for cond in CONDITIONS:
            for label in NEGATIVE_LABELS:
                with self.subTest(cond=cond, label=label):
                    self.assertLessEqual(self.share(cond, seg, label), allow, (cond, seg, label))


@unittest.skipUnless(RECORDINGS, "no reading recordings")
class ReadingRecordingPoses(_Base):
    @classmethod
    def setUpClass(cls):
        cls.SHARES = shares_for(RECORDINGS[-1:])

    def test_two_fingers_held_up(self):
        self.expect("dita_su_ferme", "two_up", 0.85)

    def test_held_fist(self):
        self.expect("pugno_tenuto", "fist", 0.85)

    def test_short_fists_are_seen_and_nothing_else(self):
        self.expect("pugno", "fist", 0.15)
        for cond in CONDITIONS:
            self.assertEqual(self.share(cond, "pugno", "two_up"), 0.0)

    def test_reading_and_beckons_have_no_scroll_pose(self):
        for seg in ("riposo", "richiamo_calmo", "richiamo_veloce", "gesti_liberi"):
            with self.subTest(seg=seg):
                self.quiet(seg)
                for cond in CONDITIONS:
                    self.assertGreaterEqual(self.share(cond, seg, "none"), 0.6, (cond, seg))


@unittest.skipUnless(GESTI_RECORDINGS, "no gesture recordings")
class GestureRecordingPoses(_Base):
    @classmethod
    def setUpClass(cls):
        cls.SHARES = shares_for(GESTI_RECORDINGS[:1])

    def test_held_fist(self):
        self.expect("pugno_tenuto", "fist", 0.9)

    def test_open_palm_until_he_lowers_it(self):
        # open from the first cue to ~6.6 s of the 12 s segment, then a resting hand
        self.expect("mano_aperta_ferma", "open", 0.4)
        for cond in CONDITIONS:
            self.assertEqual(self.share(cond, "mano_aperta_ferma", "fist"), 0.0)

    def test_thumb_down(self):
        # direction is image-space: the user's thumb-down points only ~25 deg below horizontal, so
        # rolling the hand 30 deg clockwise makes it horizontal (not a thumb-down any more)
        self.expect("pollice_giu", "thumb_down", 0.75, ("native", "26fps", "-30"))
        for cond in CONDITIONS:
            self.assertEqual(self.share(cond, "pollice_giu", "thumb_up"), 0.0)
            self.assertEqual(self.share(cond, "pollice_giu", "fist"), 0.0)

    def test_two_hand_T_gives_a_timeout(self):
        # only 52% presence: weak evidence, but the timeout must at least show up
        for cond in CONDITIONS:
            r = self.SHARES[cond]["due_mani_T"]
            self.assertGreater(r["shares"]["timeout"], 0.0, cond)

    def test_reading_has_almost_no_scroll_pose(self):
        self.quiet("lettura_naturale", allow=0.05)

    def test_swipe_right_is_not_a_static_pose(self):
        self.quiet("colpo_destra", allow=0.0)


if __name__ == "__main__":
    unittest.main()
