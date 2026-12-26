import unittest

from gesturescroll.tracker import select_hand

L, R = "LEFT_LM", "RIGHT_LM"


class SelectHandTests(unittest.TestCase):
    def test_picks_wanted_hand_when_both_visible(self):
        self.assertEqual(select_hand([("Left", 0.9, L), ("Right", 0.8, R)], "right"), R)

    def test_ignores_other_hand_alone(self):
        self.assertIsNone(select_hand([("Left", 0.9, L)], "right"))

    def test_any_takes_most_confident(self):
        self.assertEqual(select_hand([("Left", 0.6, L), ("Right", 0.9, R)], "any"), R)

    def test_no_hands(self):
        self.assertIsNone(select_hand([], "right"))


if __name__ == "__main__":
    unittest.main()
