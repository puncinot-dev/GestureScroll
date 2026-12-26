"""Personal profile: which gestures are on, and every pose/gesture threshold.

Stored in data/profile.json. Every value has a built-in default, so a missing or broken
file simply means "defaults". The loader clamps out-of-range numbers and warns about keys
it does not know (with a log line, never an exception): a hand-edited profile can never
stop the app.
"""
from __future__ import annotations

import copy
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger("gesturescroll.profile")

ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = ROOT / "data" / "profile.json"
VERSION = 1

# Per-frame pose rules and the temporal layer (poses.py, temporal.py). Angles are total
# finger flexion (MCP+PIP+DIP) in degrees, distances are in knuckle-row widths.
DEFAULT_POSES = {
    # finger states
    "fold_deg": 140.0,          # a finger is folded at or above this total flexion
    "ext_deg": 55.0,            # a finger is extended at or below this
    # thumb up / down
    "thumb_fold_deg": 150.0,    # the four fingers must all be at least this folded
    "thumb_ext_min": 0.85,      # thumb straightness (chord / bone length)
    "thumb_out_min": 1.05,      # thumb tip away from the middle PIP, in widths: the user's thumb-down
                                # p5 1.04 / p10 1.11, a loose fist's resting thumb 0.93-1.01
                                # (at 0.9 a loose fist held 0.35 s became thumb_up = volume)
    "thumb_facing_min": -0.5,   # geometric thumb only: the back of the hand not turned to the webcam
    "thumb_model_p": 0.6,       # p(like)+p(dislike) that also counts as a thumb
    "thumb_model_fold_deg": 120.0,  # ... but only with the four fingers at least this folded
    "thumb_up_dy": -0.5,        # thumb direction dy at or below this = up
    "thumb_down_dy": 0.2,       # thumb direction dy at or above this = down (the user's thumb-down
                                # points only ~25 deg below horizontal: dy median 0.42, p10 0.24)
    # fist
    "fist_min_deg": 190.0,      # the least folded finger of a geometric fist
    "fist_thumb_out_max": 0.9,  # thumb tucked: tip closer than this to the middle PIP
    "fist_facing_min": 0.5,     # palm towards the webcam (the user's fists: 0.82-0.92; grasps while
                                # reading go down to ~0.4)
    "fist_model_p": 0.5,        # model p(fist) that also counts ...
    "fist_model_deg": 110.0,    # ... when the four fingers are all at least this folded
    # two fingers up
    "two_up_rp_deg": 120.0,     # ring and pinky at least this folded
    "two_up_model_p": 0.5,      # p(two_up)+p(peace)+p(two_up_inverted) that also counts ...
    "two_up_model_rp_deg": 80.0,   # ... with ring/pinky at least this folded
    "two_up_model_im_deg": 90.0,   # ... and index/middle at most this folded
    # open palm, pinch, timeout
    "open_deg": 60.0,           # all four at most this folded
    "pinch_max": 0.5,           # thumb tip to index tip, in widths
    "pinch_fold_sum_deg": 420.0,  # middle+ring+pinky flexion below this (not a fist)
    "timeout_p": 0.9,           # p(timeout)+p(xsign)
    # temporal layer
    "enter_window_s": 0.25,     # a candidate needs enter_share of the frames in this window ...
    "enter_share": 0.75,
    "enter_s_fist": 0.25,       # ... and to have been the candidate this long
    "enter_s_two_up": 0.3,
    "enter_s_thumb": 0.35,
    "enter_s_other": 0.3,
    "exit_window_s": 0.2,       # a stable pose ends below exit_share in this window
    "exit_share": 0.4,
    "grace_s": 1.0,             # the stable pose survives a hand loss this long
}

POSE_RANGES = {
    "fold_deg": (90.0, 220.0), "ext_deg": (20.0, 100.0),
    "thumb_fold_deg": (90.0, 250.0), "thumb_ext_min": (0.5, 1.0), "thumb_out_min": (0.3, 2.0),
    "thumb_facing_min": (-1.0, 1.0),
    "thumb_model_p": (0.3, 1.01), "thumb_model_fold_deg": (60.0, 250.0),
    "thumb_up_dy": (-1.0, 0.0), "thumb_down_dy": (0.0, 1.0),
    "fist_min_deg": (100.0, 260.0), "fist_thumb_out_max": (0.3, 2.0), "fist_facing_min": (-1.0, 1.0),
    "fist_model_p": (0.3, 1.01), "fist_model_deg": (60.0, 250.0),
    "two_up_rp_deg": (60.0, 250.0), "two_up_model_p": (0.3, 1.01),
    "two_up_model_rp_deg": (40.0, 250.0), "two_up_model_im_deg": (20.0, 150.0),
    "open_deg": (20.0, 120.0), "pinch_max": (0.1, 1.5), "pinch_fold_sum_deg": (150.0, 750.0),
    "timeout_p": (0.5, 1.01),
    "enter_window_s": (0.1, 1.0), "enter_share": (0.3, 1.0),
    "enter_s_fist": (0.05, 2.0), "enter_s_two_up": (0.05, 2.0), "enter_s_thumb": (0.05, 2.0),
    "enter_s_other": (0.05, 2.0),
    "exit_window_s": (0.05, 1.0), "exit_share": (0.0, 0.9), "grace_s": (0.0, 5.0),
}

# Gestures (gestures/*.py). Every key is a profile gesture name (Intent.gesture); the tray's
# "Gesti" menu switches "enabled". Distances in knuckle widths, times in seconds.
DEFAULT_GESTURES = {
    # confirm_s: a stable fist / two-up must last this long before the hold starts
    # (absorbs the short grasps of reading)
    "scroll": {"enabled": True, "speed_min": 4.0, "speed_max": 10.0, "confirm_s": 0.1},
    # beckon_window_s: the rise of index+middle must happen within this
    "beckon": {"enabled": True, "beckon_rel_deg": 25.0, "beckon_window_s": 0.6},
    "swipe_right": {"enabled": True, "travel": 2.3},
    "swipe_left": {"enabled": True, "travel": 2.3},
    "swipe_up": {"enabled": False, "travel": 2.3},
    "swipe_down": {"enabled": False, "travel": 2.3},
    "volume": {"enabled": True, "max_steps": 10},
    "pause": {"enabled": True},
    "zoom": {"enabled": False},
}

GESTURE_RANGES = {
    ("scroll", "speed_min"): (0.5, 30.0), ("scroll", "speed_max"): (0.5, 60.0),
    ("scroll", "confirm_s"): (0.0, 1.0),
    ("beckon", "beckon_rel_deg"): (5.0, 90.0), ("beckon", "beckon_window_s"): (0.2, 2.0),
    ("swipe_right", "travel"): (0.5, 8.0), ("swipe_left", "travel"): (0.5, 8.0),
    ("swipe_up", "travel"): (0.5, 8.0), ("swipe_down", "travel"): (0.5, 8.0),
    ("volume", "max_steps"): (1, 50),
}

HANDS = ("right", "left", "any")


def _now():
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class Profile:
    version: int = VERSION
    created: str = field(default_factory=_now)
    hand: str = "right"
    source: str = "default"
    poses: dict = field(default_factory=lambda: dict(DEFAULT_POSES))
    gestures: dict = field(default_factory=lambda: copy.deepcopy(DEFAULT_GESTURES))
    dry_run: bool = False

    # --- helpers -------------------------------------------------------------------------
    def pose(self, key):
        """A pose/temporal threshold (falls back to the built-in default)."""
        return self.poses.get(key, DEFAULT_POSES[key])

    def enabled(self, gesture: str) -> bool:
        return bool(self.gestures.get(gesture, {}).get("enabled", False))

    def set_enabled(self, gesture: str, on: bool) -> None:
        if gesture not in DEFAULT_GESTURES:
            raise KeyError(f"gesto sconosciuto: {gesture}")
        self.gestures.setdefault(gesture, {})["enabled"] = bool(on)

    def enable(self, gesture: str) -> None:
        self.set_enabled(gesture, True)

    def disable(self, gesture: str) -> None:
        self.set_enabled(gesture, False)

    def param(self, gesture: str, key: str, default=None):
        """A gesture setting, e.g. param("scroll", "speed_max")."""
        value = self.gestures.get(gesture, {}).get(key)
        if value is None:
            value = DEFAULT_GESTURES.get(gesture, {}).get(key, default)
        return value

    def enabled_gestures(self) -> list:
        return [g for g in self.gestures if self.enabled(g)]

    def to_dict(self) -> dict:
        return {"version": self.version, "created": self.created, "hand": self.hand,
                "source": self.source, "poses": dict(self.poses),
                "gestures": copy.deepcopy(self.gestures), "dry_run": self.dry_run}

    def save(self, path: Path | None = None, keep_previous: bool = False) -> Path:
        """Writes the profile atomically. keep_previous copies the old file to profile.prev.json."""
        path = Path(path or PROFILE_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        if keep_previous and path.exists():
            prev = path.with_name(path.stem + ".prev" + path.suffix)
            prev.write_bytes(path.read_bytes())
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        return path


def default_profile() -> Profile:
    return Profile()


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _clamp(name, value, lo, hi, default):
    if not _number(value):
        log.warning("profilo: %s=%r non è un numero, uso %r", name, value, default)
        return default
    if value < lo or value > hi:
        clamped = min(max(value, lo), hi)
        log.warning("profilo: %s=%r fuori intervallo [%s, %s], uso %r", name, value, lo, hi, clamped)
        value = clamped
    return type(default)(value) if isinstance(default, int) else float(value)


def from_dict(data: dict) -> Profile:
    """Builds a validated Profile from parsed JSON (anything wrong falls back to defaults)."""
    p = Profile()
    if not isinstance(data, dict):
        log.warning("profilo non valido (non è un oggetto JSON): uso i valori predefiniti")
        return p
    known = {"version", "created", "hand", "source", "poses", "gestures", "dry_run"}
    for key in data:
        if key not in known:
            log.warning("profilo: chiave sconosciuta '%s' ignorata", key)
    if isinstance(data.get("created"), str):
        p.created = data["created"]
    if isinstance(data.get("source"), str):
        p.source = data["source"]
    hand = data.get("hand")
    if hand is not None:
        if isinstance(hand, str) and hand.lower() in HANDS:
            p.hand = hand.lower()
        else:
            log.warning("profilo: mano %r non valida, uso 'right'", hand)
    if isinstance(data.get("dry_run"), bool):
        p.dry_run = data["dry_run"]

    poses = data.get("poses", {})
    if isinstance(poses, dict):
        for key, value in poses.items():
            if key not in DEFAULT_POSES:
                log.warning("profilo: soglia sconosciuta poses.%s ignorata", key)
                continue
            lo, hi = POSE_RANGES[key]
            p.poses[key] = _clamp(f"poses.{key}", value, lo, hi, DEFAULT_POSES[key])
    elif poses is not None:
        log.warning("profilo: 'poses' non è un oggetto, uso i valori predefiniti")

    gestures = data.get("gestures", {})
    if isinstance(gestures, dict):
        for name, settings in gestures.items():
            if name not in DEFAULT_GESTURES:
                log.warning("profilo: gesto sconosciuto '%s' ignorato", name)
                continue
            if not isinstance(settings, dict):
                log.warning("profilo: impostazioni di '%s' non valide, uso i valori predefiniti", name)
                continue
            for key, value in settings.items():
                if key not in DEFAULT_GESTURES[name]:
                    log.warning("profilo: chiave sconosciuta gestures.%s.%s ignorata", name, key)
                    continue
                default = DEFAULT_GESTURES[name][key]
                if isinstance(default, bool):
                    if isinstance(value, bool):
                        p.gestures[name][key] = value
                    else:
                        log.warning("profilo: gestures.%s.%s=%r non è vero/falso", name, key, value)
                    continue
                lo, hi = GESTURE_RANGES.get((name, key), (float("-inf"), float("inf")))
                p.gestures[name][key] = _clamp(f"gestures.{name}.{key}", value, lo, hi, default)
    elif gestures is not None:
        log.warning("profilo: 'gestures' non è un oggetto, uso i valori predefiniti")
    return p


def load_profile(path: Path | None = None) -> Profile:
    """The profile at path (default data/profile.json); defaults if missing or unreadable."""
    path = Path(path or PROFILE_PATH)
    if not path.exists():
        log.info("profilo %s assente: uso i valori predefiniti", path.name)
        return Profile()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.warning("profilo %s illeggibile (%s): uso i valori predefiniti", path.name, e)
        return Profile()
    return from_dict(data)
