"""Global hotkeys via Win32 RegisterHotKey (no admin, no keyboard hook).

One thread with a message loop registers every hotkey (on/off and pause); each one that is
invalid or already taken by another app is reported back, the others keep working.
"""
import ctypes
import logging
import threading
from ctypes import wintypes

log = logging.getLogger("gesturescroll.hotkey")

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
_MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}


def parse_hotkey(s: str) -> tuple[int, int]:
    """"ctrl+alt+s" -> (modifiers, virtual-key). Needs at least one modifier and exactly one key."""
    parts = [p.strip().lower() for p in s.split("+") if p.strip()]
    mods, keys = 0, []
    for p in parts:
        if p in _MODS:
            mods |= _MODS[p]
        else:
            keys.append(p)
    if not mods or len(keys) != 1:
        raise ValueError(f"scorciatoia non valida: {s!r}")
    k = keys[0]
    if len(k) == 1 and k.isalnum() and k.isascii():
        return mods, ord(k.upper())
    if k.startswith("f") and k[1:].isdigit() and 1 <= int(k[1:]) <= 24:
        return mods, 0x70 + int(k[1:]) - 1
    raise ValueError(f"scorciatoia non valida: {s!r}")


class HotkeyListener:
    """Registers hotkeys on its own thread with a message loop.

    HotkeyListener([(spec, callback), ...]) or, as before, HotkeyListener(spec, callback).
    Invalid specs raise ValueError here; specs taken by another app end up in `failed`."""

    def __init__(self, bindings, callback=None):
        if isinstance(bindings, str):
            bindings = [(bindings, callback)]
        self.bindings = [(spec, parse_hotkey(spec), cb) for spec, cb in bindings]
        if len({key for _, key, _ in self.bindings}) != len(self.bindings):
            raise ValueError("due scorciatoie uguali")
        self._thread_id = None
        self._ready = threading.Event()
        self.registered, self.failed = [], []

    @property
    def ok(self):
        return bool(self.registered) and not self.failed

    def start(self) -> bool:
        """True if at least one hotkey is registered."""
        threading.Thread(target=self._run, name="hotkey", daemon=True).start()
        self._ready.wait(3)
        return bool(self.registered)

    def _run(self):
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        callbacks = {}
        for i, (spec, (mods, vk), cb) in enumerate(self.bindings, start=1):
            if user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, vk):
                callbacks[i] = cb
                self.registered.append(spec)
            else:
                self.failed.append(spec)
        self._ready.set()
        if not callbacks:
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in callbacks:
                try:
                    callbacks[msg.wParam]()
                except Exception:
                    log.exception("errore nella scorciatoia")
        for i in callbacks:
            user32.UnregisterHotKey(None, i)

    def stop(self):
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)


def register_hotkeys(bindings):
    """[(spec, callback)] -> (listener or None, [specs that could not be registered])."""
    valid, failed = [], []
    for spec, cb in bindings:
        try:
            parse_hotkey(spec)
        except ValueError:
            failed.append(spec)
            continue
        if any(parse_hotkey(s) == parse_hotkey(spec) for s, _ in valid):
            failed.append(spec)
            continue
        valid.append((spec, cb))
    if not valid:
        return None, failed
    listener = HotkeyListener(valid)
    listener.start()
    failed += listener.failed
    return (listener if listener.registered else None), failed


def register_hotkey(spec: str, callback):
    """Returns the running listener, or None if the hotkey is invalid or taken by another app."""
    listener, failed = register_hotkeys([(spec, callback)])
    return listener if not failed else None
