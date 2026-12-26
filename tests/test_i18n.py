"""Every text of the interface has its Italian version, with the same blanks to fill in."""
import ast
import string
import unittest
from pathlib import Path

from gesturescroll import app, calibration, i18n, overlay, window
from gesturescroll.config import CHOICES
from gesturescroll.gestures import GESTURE_NAMES
from gesturescroll.recorder import STEPS_CALIBRAZIONE

PACKAGE = Path(app.__file__).parent


def literals():
    """The texts passed to t(...) / tr(...) / i18n.t(...) in the code."""
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str) \
                    and (getattr(node.func, "id", None) in ("t", "tr") or getattr(node.func, "attr", None) == "t"):
                yield node.args[0].value


def tables():
    yield from (name for _, name in window.PAGES)
    yield from window.STATE_NAME.values()
    for pair in list(window.CARDS.values()) + list(window.HELP):
        yield from pair
    yield from (v for v in overlay.POSES.values() if v)
    yield from overlay.ACTIONS.values()
    yield from (text for text, _ in overlay.STATE_VIEW.values())
    yield overlay.HINT
    yield from GESTURE_NAMES.values()
    yield from app.STATE_TITLES.values()
    yield app.DRY_RUN_BUSY
    yield from calibration.ROLE_NAMES.values()
    yield from calibration.STEP_TITLES.values()
    yield from (step[1] for step in STEPS_CALIBRAZIONE)


def blanks(text):
    return sorted(name for _, name, _, _ in string.Formatter().parse(text) if name)


class LanguageTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "en")

    def test_nothing_is_missing_in_italian(self):
        texts = set(literals()) | set(tables())
        self.assertGreater(len(texts), 150)
        self.assertEqual(sorted(texts - set(i18n.ITALIAN)), [])
        self.assertEqual(sorted(set(i18n.ITALIAN) - texts), [])      # and nothing is left over

    def test_same_blanks(self):
        for en, it in i18n.ITALIAN.items():
            self.assertEqual(blanks(en), blanks(it), en)

    def test_english_is_the_base(self):
        self.assertEqual(i18n.t("Turn on"), "Turn on")
        i18n.set_language("it")
        self.assertEqual(i18n.t("Turn on"), "Accendi")
        self.assertEqual(i18n.t("{n} s left", n=3), "3 s alla fine")
        i18n.set_language("xx")
        self.assertEqual(i18n.language(), "en")

    def test_every_language_can_be_chosen(self):
        self.assertEqual(set(CHOICES["language"]), set(i18n.LANGUAGES))


if __name__ == "__main__":
    unittest.main()
