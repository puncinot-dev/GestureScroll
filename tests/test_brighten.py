import unittest

import numpy as np

from gesturescroll.tracker import brighten


class BrightenTests(unittest.TestCase):
    def test_dark_frame_is_brightened(self):
        dark = np.full((36, 64, 3), 40, np.uint8)
        self.assertGreater(brighten(dark).mean(), 70)

    def test_normal_frame_untouched(self):
        ok = np.full((36, 64, 3), 130, np.uint8)
        self.assertIs(brighten(ok), ok)


if __name__ == "__main__":
    unittest.main()
