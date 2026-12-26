"""The v2 gestures. build(profile) gives one instance of each, in priority order
(control, scroll, system); every one has name, group, update(ctx) -> [Intent], status(), reset().

GESTURE_NAMES maps every profile gesture key (what the tray's "Gesti" menu switches on and off,
and Intent.gesture) to its English label (translated where shown).
"""
from .base import Gesture
from .pause import Pause
from .scroll import ScrollController
from .swipe import Swipe
from .volume import Volume
from .zoom import Zoom

GESTURE_NAMES = {
    "scroll": "Scroll (fist up, two fingers down)",
    "beckon": "Beckon (scroll down a bit)",
    "swipe_right": "Swipe right (next app)",
    "swipe_left": "Swipe left (previous app)",
    "swipe_up": "Swipe up (task view)",
    "swipe_down": "Swipe down (show desktop)",
    "volume": "Thumb up/down (volume)",
    "pause": "T with both hands (pause)",
    "zoom": "Pinch (zoom)",
}

CLASSES = (Pause, ScrollController, Swipe, Volume, Zoom)


def build(profile=None) -> list:
    """One instance of every gesture, sharing the profile."""
    if profile is None:
        from ..profile import Profile
        profile = Profile()
    return [cls(profile) for cls in CLASSES]


__all__ = ["GESTURE_NAMES", "CLASSES", "Gesture", "Pause", "ScrollController", "Swipe", "Volume", "Zoom", "build"]
