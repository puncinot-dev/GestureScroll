import unittest

from gesturescroll.faceguard import FaceGuard, on_face


def square_hand(cx, cy, r=0.05):
    """21 normalized landmarks spread in a small square around (cx, cy)."""
    return [(cx + r * ((i % 5) / 2 - 1), cy + r * ((i // 5) / 2 - 1), 0.0) for i in range(21)]


class FaceGuardTests(unittest.TestCase):
    FACE = (200, 50, 120, 120)  # x, y, w, h in pixels of a 640x360 frame

    def test_hand_on_face_is_flagged(self):
        lm = square_hand(260 / 640, 110 / 360)
        self.assertTrue(on_face(lm, [self.FACE], 640, 360))

    def test_hand_away_from_face_passes(self):
        lm = square_hand(0.8, 0.8)
        self.assertFalse(on_face(lm, [self.FACE], 640, 360))

    def test_no_faces_nothing_flagged(self):
        self.assertFalse(on_face(square_hand(0.5, 0.5), [], 640, 360))

    def test_guard_filters_and_remembers_faces_between_detections(self):
        calls = []

        def detect(frame):
            calls.append(1)
            return [self.FACE]

        g = FaceGuard(detect=detect, every=3, keep_s=0.6)
        face_hand = ("Right", 0.9, square_hand(260 / 640, 110 / 360))
        real_hand = ("Right", 0.9, square_hand(0.8, 0.8))
        frame = type("F", (), {"shape": (360, 640, 3)})()
        for k in range(6):
            out = g.filter([face_hand, real_hand], frame, t=k * 0.07)
            self.assertEqual(out, [real_hand])
        self.assertEqual(len(calls), 2)   # detector runs every 3rd frame only

    def test_old_faces_expire(self):
        g = FaceGuard(detect=lambda f: [self.FACE], every=100, keep_s=0.5)
        frame = type("F", (), {"shape": (360, 640, 3)})()
        hand = ("Right", 0.9, square_hand(260 / 640, 110 / 360))
        self.assertEqual(g.filter([hand], frame, t=0.0), [])
        self.assertEqual(g.filter([hand], frame, t=1.0), [hand])


if __name__ == "__main__":
    unittest.main()
