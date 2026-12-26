import unittest
from pathlib import Path
from unittest import mock

from gesturescroll.config import Config
from gesturescroll.tracker import PINNED_MEDIAPIPE, CameraError, HandTracker

ROOT = Path(__file__).resolve().parent.parent


class PinTests(unittest.TestCase):
    def test_pin_matches_requirements(self):
        self.assertIn(f"mediapipe=={PINNED_MEDIAPIPE}", (ROOT / "requirements.txt").read_text())

    def test_version_checked_before_import(self):
        import sys
        saved = sys.modules.pop("mediapipe", None)
        try:
            with mock.patch("gesturescroll.tracker._installed_mediapipe_version", return_value="1.4.0"), \
                 mock.patch("cv2.VideoCapture") as cap:
                with self.assertRaises(CameraError):
                    HandTracker(Config(), ROOT / "models" / "hand_landmarker.task").open()
            self.assertNotIn("mediapipe", sys.modules)
            cap.assert_not_called()
        finally:
            if saved is not None:
                sys.modules["mediapipe"] = saved

    def test_unverified_mediapipe_version_refused_before_camera(self):
        import mediapipe
        with mock.patch("gesturescroll.tracker._installed_mediapipe_version", return_value="1.4.0"), \
             mock.patch("cv2.VideoCapture") as cap:
            with self.assertRaises(CameraError) as ctx:
                HandTracker(Config(), ROOT / "models" / "hand_landmarker.task").open()
        self.assertIn("version", str(ctx.exception))
        cap.assert_not_called()


if __name__ == "__main__":
    unittest.main()
