"""App settings loaded from config.json; anything missing or invalid falls back to defaults.

Only app settings live here (hotkeys, camera, hand, overlay, log level). Gesture switches and
thresholds live in the profile (data/profile.json, see profile.py); the v1 gesture keys that an
older config.json may still contain are ignored, with an info line in the log.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, fields
from pathlib import Path

from .i18n import t

log = logging.getLogger("gesturescroll.config")


@dataclass
class Config:
    hotkey: str = "ctrl+alt+s"          # on / off
    pause_hotkey: str = "ctrl+alt+p"    # pause / resume
    camera_index: int = 0
    hand: str = "right"                 # right / left / any (the profile's hand wins if it exists)
    show_dot: bool = True               # the on-screen overlay
    language: str = "en"                # en / it
    log_level: str = "info"             # info / debug (debug also logs the 2 s diag lines)
    detection_confidence: float = 0.3
    fast_camera: bool = False           # 30 fps with a short exposure (darker image, see tracker.py)
    face_guard: bool = False            # OpenCV face filter: off, it took the user's own hand for a face


CHOICES = {"hand": ("right", "left", "any"), "log_level": ("info", "debug"),
           "language": ("en", "it")}
RANGES = {"detection_confidence": (0.1, 0.9), "camera_index": (0, 9)}

# v1 settings that moved to the profile or no longer exist
LEGACY_KEYS = frozenset({
    "notches_per_gesture", "swing", "flick_up", "fist_min", "up_max", "scroll_speed", "glide_s",
    "pose_model", "max_gesture_s", "cooldown_s", "rest_s", "together_max", "fold_min",
})


def _accept(default, value):
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(default, bool) and isinstance(value, bool)
    if isinstance(default, float):
        return isinstance(value, (int, float))
    return isinstance(value, type(default))


def save_setting(path: Path, key: str, value) -> None:
    """Writes one setting to config.json, leaving everything else in the file as it is."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    if not isinstance(data, dict):
        raise ValueError(t("config.json is not a JSON object"))
    data[key] = value
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_config(path: Path) -> Config:
    cfg = Config()
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return cfg
    except (OSError, ValueError) as e:
        log.warning("config.json illeggibile (%s): uso i valori predefiniti", e)
        return cfg
    if not isinstance(data, dict):
        log.warning("config.json non è un oggetto JSON: uso i valori predefiniti")
        return cfg
    known = {f.name for f in fields(Config)}
    old = sorted(k for k in data if k in LEGACY_KEYS)
    if old:
        log.info("config.json: impostazioni dei gesti ignorate (ora sono nel profilo): %s", ", ".join(old))
    for k in sorted(k for k in data if k not in known and k not in LEGACY_KEYS):
        log.info("config.json: chiave sconosciuta '%s' ignorata", k)
    for f in fields(Config):
        if f.name not in data:
            continue
        default, value = getattr(cfg, f.name), data[f.name]
        if not _accept(default, value):
            log.warning("config.json: %s=%r non valido, uso %r", f.name, value, default)
            continue
        if f.name in CHOICES:
            value = str(value).lower()
            if value not in CHOICES[f.name]:
                log.warning("config.json: %s=%r non valido, uso %r", f.name, data[f.name], default)
                continue
        if f.name in RANGES:
            lo, hi = RANGES[f.name]
            if not lo <= value <= hi:
                log.warning("config.json: %s=%r fuori intervallo [%s, %s], uso %r", f.name, value, lo, hi, default)
                continue
        setattr(cfg, f.name, float(value) if isinstance(default, float) else value)
    return cfg
