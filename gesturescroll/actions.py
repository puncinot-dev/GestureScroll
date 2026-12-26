"""Executors: turn action strings into Windows input.

- Scrolling (hold_*/glide_*) goes through ScrollWorker, a 60 Hz stream of small wheel deltas
  computed by the pure Scroller (deadman, speed ease, ease-out, triangular glide).
- app_next/app_prev drive AppSwitcher, a held Alt+Tab switcher whose Alt is always released
  (repeated swipes walk the Alt+Tab list).
- task_view, show_desktop and volume_* are key presses (scan codes, extended flags).
- zoom_* is Ctrl + one wheel notch, sent as one SendInput array and routed like scrolling.

Wheel and zoom go to `TargetTracker.target()`: the last foreground window that is neither one
of GestureScroll's own windows (matched by process id) nor a shell surface (taskbar, flyouts,
the Alt+Tab switcher). Windows delivers the wheel to the window under the pointer, so the pointer
is parked on a point where the target itself is on top (never on the webcam preview covering
it; if no such point is found nothing is sent) and put back afterwards, unless the user moved it.

Every send goes through one lock (INPUT_LOCK), so a Ctrl-down/wheel/Ctrl-up sequence can never
interleave with the scroll thread's wheel deltas. Executor.perform() never raises: errors are
logged with a traceback.
"""
from __future__ import annotations

import atexit
import ctypes
import logging
import os
import sys
import threading
import time
from ctypes import wintypes

log = logging.getLogger("gesturescroll.actions")

WIN = sys.platform == "win32"
WHEEL_NOTCH = 120
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_WHEEL = 0x0800
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x0001, 0x0002
MAPVK_VK_TO_VSC_EX = 4
GA_ROOT = 2

# One lock for every injected input (keys, zoom, scroll thread).
INPUT_LOCK = threading.RLock()

VK = {"alt": 0x12, "shift": 0x10, "ctrl": 0x11, "win": 0x5B, "tab": 0x09, "d": 0x44,
      "volume_up": 0xAF, "volume_down": 0xAE}

KEY_ACTIONS = {
    "task_view": ("win", "tab"),           # swipe up
    "show_desktop": ("win", "d"),          # swipe down
    "volume_up": ("volume_up",),
    "volume_down": ("volume_down",),
}
SWITCH_ACTIONS = ("app_next", "app_prev")
SCROLL_ACTIONS = ("hold_up", "hold_down", "glide_up", "glide_down")
ZOOM_ACTIONS = ("zoom_in", "zoom_out")
ALL_ACTIONS = SCROLL_ACTIONS + SWITCH_ACTIONS + tuple(KEY_ACTIONS) + ZOOM_ACTIONS

# Keys that need KEYEVENTF_EXTENDEDKEY: Win keys, volume/media, arrows, the navigation block,
# right Ctrl/Alt, numpad divide, NumLock.
EXTENDED_VKS = frozenset({0x5B, 0x5C, 0x5D, 0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3,
                          0x25, 0x26, 0x27, 0x28, 0x21, 0x22, 0x23, 0x24, 0x2D, 0x2E,
                          0xA3, 0xA5, 0x6F, 0x90})

_DIRECTION = {"hold_up": 1, "hold_down": -1, "glide_up": 1, "glide_down": -1}


# --- SendInput structures -----------------------------------------------------------------
class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260)]


def parent_pids() -> dict:
    """{pid: parent pid} of every running process (Toolhelp snapshot; {} if unavailable)."""
    if not WIN:
        return {}
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)   # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return {}
    out = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            out[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return out


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG),
                ("bottom", wintypes.LONG)]


_USER32 = None


def user32():
    """Our own user32 handle with argtypes/restype declared (independent of ctypes.windll)."""
    global _USER32
    if _USER32 is None:
        u = ctypes.WinDLL("user32", use_last_error=True)
        H = wintypes.HWND
        sig = {
            "SendInput": ((wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int), wintypes.UINT),
            "MapVirtualKeyW": ((wintypes.UINT, wintypes.UINT), wintypes.UINT),
            "GetForegroundWindow": ((), H),
            "GetAncestor": ((H, wintypes.UINT), H),
            "GetWindowThreadProcessId": ((H, ctypes.POINTER(wintypes.DWORD)), wintypes.DWORD),
            "GetClassNameW": ((H, wintypes.LPWSTR, ctypes.c_int), ctypes.c_int),
            "GetWindowTextW": ((H, wintypes.LPWSTR, ctypes.c_int), ctypes.c_int),
            "IsWindow": ((H,), wintypes.BOOL),
            "IsIconic": ((H,), wintypes.BOOL),
            "GetCursorPos": ((ctypes.POINTER(POINT),), wintypes.BOOL),
            "SetCursorPos": ((ctypes.c_int, ctypes.c_int), wintypes.BOOL),
            "WindowFromPoint": ((POINT,), H),
            "GetWindowRect": ((H, ctypes.POINTER(RECT)), wintypes.BOOL),
        }
        for name, (args, res) in sig.items():
            fn = getattr(u, name)
            fn.argtypes, fn.restype = args, res
        _USER32 = u
    return _USER32


# --- keys ---------------------------------------------------------------------------------
def key_events(combo):
    """Press in order, release in reverse: [(vk, is_up)]."""
    codes = [VK[k] for k in combo]
    return [(c, False) for c in codes] + [(c, True) for c in reversed(codes)]


def keys(events):
    """[(vk, up)] -> sender events [("key", vk, up)]."""
    return [("key", vk, up) for vk, up in events]


def scan_code(vk: int) -> int:
    """MapVirtualKeyW(vk, MAPVK_VK_TO_VSC_EX): the scan code, 0xE0xx for extended keys."""
    if not WIN:
        return 0
    return int(user32().MapVirtualKeyW(vk, MAPVK_VK_TO_VSC_EX))


def key_fields(vk: int, up: bool, scan_of=scan_code):
    """(wVk, wScan, dwFlags) for one key event."""
    sc = scan_of(vk)
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in EXTENDED_VKS or (sc >> 8) in (0xE0, 0xE1):
        flags |= KEYEVENTF_EXTENDEDKEY
    return vk, sc & 0xFF, flags


def build_inputs(events, scan_of=scan_code):
    """events: [("key", vk, up) | ("wheel", delta)] -> ctypes INPUT array."""
    arr = (INPUT * len(events))()
    for i, ev in enumerate(events):
        if ev[0] == "key":
            vk, sc, flags = key_fields(ev[1], ev[2], scan_of)
            arr[i].type = INPUT_KEYBOARD
            arr[i].u.ki = KEYBDINPUT(vk, sc, flags, 0, 0)
        elif ev[0] == "wheel":
            arr[i].type = INPUT_MOUSE
            arr[i].u.mi = MOUSEINPUT(0, 0, ctypes.c_uint32(int(ev[1])).value, MOUSEEVENTF_WHEEL, 0, 0)
        else:
            raise ValueError(f"evento sconosciuto: {ev!r}")
    return arr


class WinSender:
    """Sends a list of events as ONE SendInput call under INPUT_LOCK and checks the result."""

    def __init__(self, send_input=None):
        self._send_input = send_input  # tests: (count, array, size) -> inserted

    def send(self, events) -> bool:
        if not events:
            return True
        if self._send_input is None and not WIN:
            return False
        arr = build_inputs(events, scan_code if self._send_input is None else (lambda vk: 0))
        fn = self._send_input or user32().SendInput
        with INPUT_LOCK:
            n = fn(len(events), arr, ctypes.sizeof(INPUT))
        if n != len(events):
            log.warning("SendInput ha inserito %d eventi su %d (errore Windows %d): %s",
                        n, len(events), ctypes.get_last_error(), events)
            return False
        return True


# --- target window ------------------------------------------------------------------------
SHELL_CLASS_PREFIXES = ("Shell_",)
SHELL_CLASSES = frozenset({
    "Windows.UI.Core.CoreWindow", "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland",
    "XamlExplorerHostIslandWindow",
    # also never a scroll target: the desktop and the Alt+Tab / Task View surfaces
    "Progman", "WorkerW", "MultitaskingViewFrame", "TaskSwitcherWnd", "ForegroundStaging",
})


def is_shell_class(cls: str) -> bool:
    return cls in SHELL_CLASSES or cls.startswith(SHELL_CLASS_PREFIXES)


class WinWindows:
    """The few window queries TargetTracker and PointerRouter need (faked in tests)."""

    def foreground(self) -> int:
        return user32().GetForegroundWindow() or 0

    def root(self, hwnd) -> int:
        return (user32().GetAncestor(hwnd, GA_ROOT) or 0) if hwnd else 0

    def pid(self, hwnd) -> int:
        pid = wintypes.DWORD(0)
        user32().GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def class_name(self, hwnd) -> str:
        buf = ctypes.create_unicode_buffer(256)
        user32().GetClassNameW(hwnd, buf, 256)
        return buf.value

    def title(self, hwnd) -> str:
        buf = ctypes.create_unicode_buffer(160)
        user32().GetWindowTextW(hwnd, buf, 160)
        return buf.value

    def is_window(self, hwnd) -> bool:
        return bool(hwnd) and bool(user32().IsWindow(hwnd))

    def is_minimized(self, hwnd) -> bool:
        return bool(user32().IsIconic(hwnd))

    def cursor(self):
        pt = POINT()
        user32().GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def set_cursor(self, x, y):
        user32().SetCursorPos(int(x), int(y))

    def under_cursor_root(self) -> int:
        pt = POINT()
        user32().GetCursorPos(ctypes.byref(pt))
        return self.root(user32().WindowFromPoint(pt) or 0)

    def root_at(self, x, y) -> int:
        """The top-level window that a click (or the wheel) at screen point x, y would reach."""
        return self.root(user32().WindowFromPoint(POINT(int(x), int(y))) or 0)

    def rect(self, hwnd):
        r = RECT()
        if not user32().GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        return r.left, r.top, r.right, r.bottom


class NoWindows:
    """Window queries where there are no windows (non-Windows test runs): nothing is a target."""

    def foreground(self):
        return 0

    def root(self, hwnd):
        return 0

    def pid(self, hwnd):
        return 0

    def class_name(self, hwnd):
        return ""

    def title(self, hwnd):
        return ""

    def is_window(self, hwnd):
        return False


class TargetTracker:
    """Remembers the last foreground window that can receive our wheel input.

    poll() is cheap and is called every frame. A window is skipped if it belongs to one of our
    own processes (GestureScroll itself, the calibration window) or is a shell surface.
    """

    def __init__(self, windows=None, own_pids=(), parents=parent_pids):
        self.windows = windows or (WinWindows() if WIN else NoWindows())
        self.own_pids = {os.getpid(), *own_pids}
        self.own_trees = set()     # pids whose descendants are ours too (the calibration launcher)
        self.parents = parents     # () -> {pid: parent pid}
        self.last_target = 0
        self.last_title = ""
        self._lock = threading.Lock()

    def add_own_pid(self, pid, tree=False):
        """tree=True: the process's children count as ours too (.venv's pythonw.exe is a
        launcher that runs the real interpreter, and its window, as a child process)."""
        with self._lock:
            self.own_pids.add(int(pid))
            if tree:
                self.own_trees.add(int(pid))

    def remove_own_pid(self, pid):
        with self._lock:
            self.own_trees.discard(int(pid))
            if int(pid) != os.getpid():
                self.own_pids.discard(int(pid))

    def is_own_pid(self, pid) -> bool:
        with self._lock:
            if pid in self.own_pids:
                return True
            trees = set(self.own_trees)
        if not trees:
            return False
        try:
            table = self.parents()
        except Exception:
            log.exception("elenco dei processi non letto")
            return False
        for _ in range(4):               # child, grandchild ... of a launcher
            pid = table.get(pid, 0)
            if not pid:
                return False
            if pid in trees:
                return True
        return False

    def eligible(self, hwnd) -> bool:
        if not hwnd:
            return False
        own = self.is_own_pid(self.windows.pid(hwnd))
        return not own and not is_shell_class(self.windows.class_name(hwnd))

    def poll(self) -> int:
        w = self.windows
        fg = w.foreground()
        root = w.root(fg) or fg
        if root and root != self.last_target and self.eligible(root):
            self.last_target = root
            self.last_title = w.title(root)
        return self.last_target

    def target(self) -> int:
        """The window to scroll (0 = none known, or it was closed)."""
        t = self.last_target
        if t and not self.windows.is_window(t):
            self.last_target, self.last_title = 0, ""
            return self.poll()
        return t

    def describe(self) -> str:
        return f"destinazione {self.last_title!r}" if self.last_target else "nessuna destinazione"


COVERED = "coperta"     # route(): the target is covered where we could put the pointer: send nothing
_GRID = (0.5, 0.3, 0.7, 0.15, 0.85)


def candidate_points(rect):
    """Points inside rect to try, the centre first, then a grid going outwards."""
    left, top, right, bottom = rect
    pts = [(left + int((right - left) * fx), top + int((bottom - top) * fy))
           for fy in _GRID for fx in _GRID]
    cx, cy = (left + right) // 2, (top + bottom) // 2
    return sorted(dict.fromkeys(pts), key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)


def reroute_point(fg_rect, under_cursor_root, target_root, hits=None):
    """Where to put the pointer so the wheel reaches target_root: a point, None to leave the
    pointer where it is, or COVERED when no sampled point of the target is visible.

    Windows delivers wheel input to the window under the pointer, not the focused one, so the
    point must be one where the target itself is on top: hits(x, y) -> bool says so (None =
    trust the centre). Another window on top (the webcam preview shown without activation,
    the fullscreen preview) would otherwise swallow the wheel.
    """
    if not target_root or under_cursor_root == target_root:
        return None
    points = candidate_points(fg_rect)
    if hits is None:
        return points[0]
    return next((p for p in points if hits(*p)), COVERED)


class PointerRouter:
    """Parks the pointer over a visible point of the target window; restore() puts it back,
    unless the user has moved it since (the user's own movement wins)."""

    def __init__(self, windows=None):
        self.windows = windows or WinWindows()
        self.parked = None          # where route() last put the pointer

    def route(self, hwnd):
        """The position to restore later; None if nothing was moved; COVERED if the target
        is hidden under other windows wherever we looked (then nothing must be sent)."""
        w = self.windows
        if not hwnd or w.is_minimized(hwnd):
            return None
        rect = w.rect(hwnd)
        if rect is None:
            return None
        point = reroute_point(rect, w.under_cursor_root(), hwnd, lambda x, y: w.root_at(x, y) == hwnd)
        if point is None or point == COVERED:
            return point
        before = w.cursor()
        w.set_cursor(*point)
        self.parked = point
        return before

    def restore(self, pos):
        parked, self.parked = self.parked, None
        if not pos:
            return
        if parked is not None and tuple(self.windows.cursor()) != tuple(parked):
            log.debug("puntatore spostato a mano: non lo rimetto a posto")
            return
        self.windows.set_cursor(*pos)


class NoRouter:
    """Never moves the pointer (tests, non-Windows)."""

    def route(self, hwnd):
        return None

    def restore(self, pos):
        pass


# --- continuous scrolling -----------------------------------------------------------------
DEADMAN_S = 0.12      # a hold keeps going this long after its last refresh (3 frames at 26 fps)
EASE_OUT_S = 0.15     # then slows to zero over this long
RAMP_S = 1.5          # hold speed eases from speed_min to speed_max over this much hold time
GLIDE_NOTCHES = 4     # one beckon
GRACE_S = 1.0         # a hold resumed within this long keeps its speed (LOST -> resume)


def _smoothstep(u):
    u = min(max(u, 0.0), 1.0)
    return u * u * (3.0 - 2.0 * u)


class Scroller:
    """Turns hold/glide requests into small wheel deltas (pure logic, no Windows calls).

    hold(action, t): scroll while refreshed (every frame); speed eases from speed_min to
      speed_max notches/s over RAMP_S of continuous hold; after the last refresh it continues
      DEADMAN_S, then eases out over EASE_OUT_S. A hold resumed in the same direction within
      GRACE_S keeps the speed it had reached.
    glide(action, t): GLIDE_NOTCHES notches with a triangular speed profile peaking at
      speed_max; a glide opposite to a running hold is dropped (returns False).
    step(t) -> int: wheel delta to send now (0 = nothing).
    """

    def __init__(self, speed_min=4.0, speed_max=10.0, ramp_s=RAMP_S, deadman_s=DEADMAN_S,
                 ease_out_s=EASE_OUT_S, glide_notches=GLIDE_NOTCHES, grace_s=GRACE_S):
        self.speed_min, self.speed_max = 0.0, 0.0
        self.set_speeds(speed_min, speed_max)
        self.ramp_s, self.deadman_s, self.ease_out_s = ramp_s, deadman_s, ease_out_s
        self.glide_notches, self.grace_s = glide_notches, grace_s
        self.last_t = None
        self.stop()

    def set_speeds(self, speed_min, speed_max):
        lo, hi = float(speed_min), float(speed_max)
        self.speed_min, self.speed_max = min(lo, hi), max(lo, hi)

    # --- requests ---
    def hold(self, action, t):
        d = _DIRECTION[action]
        if d == self.hold_dir and t <= self.hold_last + self.deadman_s:
            self.hold_last = t                            # refresh of a running hold
            return
        if d == self.hold_dir and t - self.hold_last <= self.grace_s:
            held = self.hold_last - self.hold_start       # resume: keep the ramp reached so far
            self.hold_start = t - held
        else:
            self.hold_start = t
            if self.glide_total and self.glide_dir != d:
                self._end_glide()                         # a hold the other way cancels a glide
        self.hold_dir, self.hold_last = d, t
        self.release_v = None

    def glide(self, action, t) -> bool:
        d = _DIRECTION[action]
        if self.hold_dir and self.hold_dir != d:
            if t <= self.hold_last + self.deadman_s:
                return False                              # opposite to a running hold: dropped
            self._end_hold()                              # cut an ease-out the other way
        remaining = 0.0
        if self.glide_total and self.glide_dir == d:
            remaining = self.glide_total - self.glide_done
        self.glide_dir, self.glide_total, self.glide_t0 = d, remaining + self.glide_notches, t
        self.glide_done = 0.0
        return True

    def stop(self):
        """Immediate stop (pause, off, another action): no ease-out, no resume."""
        self._end_hold()
        self._end_glide()
        self.acc = 0.0

    def _end_hold(self):
        self.hold_dir = 0
        self.hold_start = self.hold_last = float("-inf")
        self.release_v, self.release_t0 = None, 0.0

    def _end_glide(self):
        self.glide_dir, self.glide_total, self.glide_t0, self.glide_done = 0, 0.0, 0.0, 0.0

    # --- state ---
    def hold_speed(self, t):
        """Notches/s of the hold at time t (before any release)."""
        u = (t - self.hold_start) / self.ramp_s if self.ramp_s > 0 else 1.0
        return self.speed_min + (self.speed_max - self.speed_min) * _smoothstep(u)

    def _glide_duration(self):
        return 2.0 * self.glide_total / self.speed_max if self.speed_max > 0 else 0.0

    def _glide_pos(self, t):
        """Notches delivered by the glide's triangular profile at time t (0..glide_total)."""
        T = self._glide_duration()
        if T <= 0:
            return self.glide_total
        tau = min(max(t - self.glide_t0, 0.0), T)
        peak = self.speed_max
        if tau <= T / 2:
            return peak * tau * tau / T
        return self.glide_total - peak * (T - tau) ** 2 / T

    @property
    def holding(self):
        """A hold is running (refreshed within the deadman)."""
        return bool(self.hold_dir) and self.last_t is not None and self.last_t <= self.hold_last + self.deadman_s

    @property
    def moving(self):
        if self.glide_total:
            return True
        if not self.hold_dir or self.last_t is None:
            return False
        return self.last_t < self.hold_last + self.deadman_s + self.ease_out_s

    def _hold_velocity(self, t):
        """Signed notches/s of the hold at time t, including the ease-out."""
        if not self.hold_dir:
            return 0.0
        stop_t = self.hold_last + self.deadman_s
        if t <= stop_t:
            return self.hold_dir * self.hold_speed(t)
        if self.release_v is None:
            self.release_v, self.release_t0 = self.hold_speed(stop_t), stop_t
        if self.ease_out_s <= 0:
            return 0.0
        frac = 1.0 - (t - self.release_t0) / self.ease_out_s
        return self.hold_dir * self.release_v * max(0.0, frac)

    def step(self, t):
        dt = 0.0 if self.last_t is None else min(max(t - self.last_t, 0.0), 0.1)
        self.last_t = t
        v = self._hold_velocity(t) * WHEEL_NOTCH * dt
        if self.glide_total:
            pos = self._glide_pos(t)
            v += self.glide_dir * (pos - self.glide_done) * WHEEL_NOTCH
            self.glide_done = pos
            if t - self.glide_t0 >= self._glide_duration():
                self._end_glide()
        self.acc += v
        out = int(self.acc + (1e-6 if self.acc > 0 else -1e-6))   # 0.9999999 is a whole unit
        self.acc -= out
        if not self.moving and abs(self.acc) < 1:
            self.acc = 0.0
        return out


class ScrollWorker:
    """Runs a Scroller at ~60 Hz on its own thread and sends the deltas to the target window."""
    TICK = 1 / 60
    RESTORE_AFTER_S = 0.3

    def __init__(self, sender=None, router=None, target=lambda: 0, speed_min=4.0, speed_max=10.0,
                 clock=time.monotonic, start_thread=True):
        self.scroller = Scroller(speed_min, speed_max)
        self.sender = sender or WinSender()
        self.router = router or (PointerRouter() if WIN else NoRouter())
        self.target, self.clock = target, clock
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.restore = None        # None = pointer not moved; False = routed without moving
        self.routed_to = 0
        self.covered_logged = 0
        self.idle_since = None
        self._closed = False
        self.thread = None
        if start_thread:
            self.thread = threading.Thread(target=self._run, name="scroll", daemon=True)
            self.thread.start()

    def submit(self, action) -> bool:
        t = self.clock()
        with self.lock:
            if action.startswith("hold_"):
                self.scroller.hold(action, t)
                ok = True
            else:
                ok = self.scroller.glide(action, t)
        self.wake.set()
        return ok

    def set_speeds(self, speed_min, speed_max):
        with self.lock:
            self.scroller.set_speeds(speed_min, speed_max)

    def stop(self):
        with self.lock:
            self.scroller.stop()
        self.wake.set()

    def tick(self, now=None) -> bool:
        """One step: send the due delta. Returns True while there is still work to do."""
        now = self.clock() if now is None else now
        with self.lock:
            delta = self.scroller.step(now)
            moving = self.scroller.moving
        if delta:
            target = self.target()
            covered = False
            if target and target != self.routed_to:
                moved = self.router.route(target)
                if moved == COVERED:
                    covered = True            # try again next tick; never scroll what is on top
                    if self.covered_logged != target:
                        self.covered_logged = target
                        log.info("destinazione coperta da un'altra finestra: non scorro")
                else:
                    if not self.restore:      # keep the first position we moved away from
                        self.restore = moved or False
                    self.routed_to, self.covered_logged = target, 0
            if not covered:
                self.sender.send([("wheel", delta)])
        if moving:
            self.idle_since = None
            return True
        if self.restore is not None:   # put the pointer back once the scrolling has settled
            self.idle_since = self.idle_since or now
            if now - self.idle_since < self.RESTORE_AFTER_S:
                return True
            self._restore_pointer()
        return False

    def _restore_pointer(self):
        restore, self.restore, self.routed_to, self.idle_since = self.restore, None, 0, None
        if restore:
            self.router.restore(restore)

    def _run(self):
        while not self._closed:
            try:
                busy = self.tick()
            except Exception:
                log.exception("errore nello scorrimento")
                with self.lock:
                    self.scroller.stop()
                try:
                    self._restore_pointer()
                except Exception:
                    log.exception("errore rimettendo a posto il puntatore")
                    self.restore, self.routed_to, self.idle_since = None, 0, None
                busy = False
            if busy:
                time.sleep(self.TICK)
                continue
            self.wake.wait()
            self.wake.clear()
            with self.lock:
                self.scroller.last_t = self.clock()  # no catch-up for the idle time

    def close(self):
        """Stop, end the thread and put the pointer back now (quitting mid-scroll must not
        leave it parked in the target window)."""
        self.stop()
        self._closed = True
        self.wake.set()
        if self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join(timeout=1.0)
        try:
            self._restore_pointer()
        except Exception:
            log.exception("errore rimettendo a posto il puntatore")


# --- held Alt+Tab switcher ----------------------------------------------------------------
class AppSwitcher:
    """app_next/app_prev as a held Alt+Tab switcher.

    The first swipe (either direction) presses Alt and Tab and keeps Alt down: a fresh Alt+Tab
    selects the previous app, which is what both "next" and "back" mean from a standing start
    (a fresh Alt+Shift+Tab would select the least recently used window). While Alt is held,
    app_next sends Tab and app_prev Shift+Tab, so repeated swipes walk the list instead of
    ping-ponging between two apps. Alt is released RELEASE_S after the last swipe (that is
    when Windows switches), and always on release() (stop, pause, exit, any other action).
    RELEASE_S must outlast the closest swipes the gesture layer lets through (Swipe
    REFRACTORY_S and Arbiter RATE_S, 0.8 s), or every swipe would be a fresh Alt+Tab.
    """
    RELEASE_S = 1.4

    def __init__(self, sender=None, clock=time.monotonic, start_thread=True):
        self.sender = sender or WinSender()
        self.clock = clock
        self.alt_down = False
        self.last = float("-inf")
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._start_thread = start_thread
        self._thread = None
        self._closed = False
        atexit.register(self.release)

    @staticmethod
    def _tab(shift):
        tab = [("key", VK["tab"], False), ("key", VK["tab"], True)]
        if shift:
            return [("key", VK["shift"], False)] + tab + [("key", VK["shift"], True)]
        return tab

    def swipe(self, action):
        shift = action == "app_prev"
        with self._lock:
            now = self.clock()
            if self.alt_down and now - self.last < self.RELEASE_S:
                events = self._tab(shift)
            else:
                self.release()
                events = [("key", VK["alt"], False)] + self._tab(False)
            self.alt_down = True     # before sending: whatever happens next, release() sends Alt up
            self.last = now
            try:
                self.sender.send(events)
            except Exception:
                self.release()
                raise
        self._ensure_thread()

    def tick(self, now=None):
        with self._lock:
            now = self.clock() if now is None else now
            if self.alt_down and now - self.last >= self.RELEASE_S:
                self.release()

    def release(self):
        with self._lock:
            if not self.alt_down:
                return
            self.alt_down = False
            ok = False
            try:
                ok = self.sender.send([("key", VK["alt"], True)])
            except Exception:
                log.exception("rilascio di Alt fallito")
            if ok is False:
                try:   # one more try: a stuck Alt is the worst possible outcome
                    self.sender.send([("key", VK["alt"], True)])
                except Exception:
                    log.exception("secondo rilascio di Alt fallito")

    def _ensure_thread(self):
        if not self._start_thread or self._closed:
            return
        self._wake.set()
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="alt-tab", daemon=True)
            self._thread.start()

    def _run(self):
        while not self._closed:
            with self._lock:
                down = self.alt_down
            if not down:
                self._wake.wait(1.0)
                self._wake.clear()
                continue
            time.sleep(0.03)
            try:
                self.tick()
            except Exception:
                log.exception("errore nel commutatore di app")

    def close(self):
        self.release()
        self._closed = True
        self._wake.set()


# --- the executor -------------------------------------------------------------------------
class Executor:
    """Maps action strings to the executors. perform() never raises."""

    def __init__(self, sender=None, windows=None, router=None, clock=time.monotonic,
                 speed_min=4.0, speed_max=10.0, start_threads=True):
        if windows is None:
            windows = WinWindows() if WIN else NoWindows()
        self.sender = sender or WinSender()
        self.targets = TargetTracker(windows)
        if router is None:
            router = PointerRouter(windows) if isinstance(windows, WinWindows) else NoRouter()
        self.router = router
        self.scroll = ScrollWorker(self.sender, self.router, self.targets.target, speed_min, speed_max,
                                   clock=clock, start_thread=start_threads)
        self.switcher = AppSwitcher(self.sender, clock, start_thread=start_threads)
        self.zoom_restore_delay = 0.05

    def set_speeds(self, speed_min, speed_max):
        self.scroll.set_speeds(speed_min, speed_max)

    def poll(self, *_):
        """Every frame: remember the window to scroll. (Accepts and ignores a FrameReport.)"""
        try:
            self.targets.poll()
        except Exception:
            log.exception("errore leggendo la finestra in primo piano")

    def describe_target(self) -> str:
        return self.targets.describe()

    def perform(self, action: str) -> bool:
        try:
            return self._perform(action)
        except Exception:
            log.exception("errore eseguendo %s", action)
            return False

    def _perform(self, action):
        if action in SCROLL_ACTIONS:
            self.switcher.release()
            return self.scroll.submit(action)
        if action in SWITCH_ACTIONS:
            self.scroll.stop()      # a pending glide must not scroll into the next app
            self.switcher.swipe(action)
            return True
        if action in KEY_ACTIONS:
            self.switcher.release()
            if not action.startswith("volume_"):
                self.scroll.stop()
            return self.sender.send(keys(key_events(KEY_ACTIONS[action]))) is not False
        if action in ZOOM_ACTIONS:
            self.switcher.release()
            self.scroll.stop()
            return self._zoom(action)
        log.warning("azione sconosciuta: %s", action)
        return False

    def _zoom(self, action):
        """Ctrl down, one wheel notch, Ctrl up: one SendInput array, routed to the target."""
        delta = WHEEL_NOTCH if action == "zoom_in" else -WHEEL_NOTCH
        events = [("key", VK["ctrl"], False), ("wheel", delta), ("key", VK["ctrl"], True)]
        with INPUT_LOCK:
            restore = self.router.route(self.targets.target())
            if restore == COVERED:
                log.info("destinazione coperta da un'altra finestra: niente zoom")
                return False
            try:
                ok = self.sender.send(events)
            finally:
                if restore:
                    time.sleep(self.zoom_restore_delay)  # let Windows route the wheel first
                    self.router.restore(restore)
        return ok is not False

    def stop_all(self):
        """Pause, off, exit: stop scrolling and release Alt."""
        for fn in (self.scroll.stop, self.switcher.release):
            try:
                fn()
            except Exception:
                log.exception("errore fermando le azioni")

    def close(self):
        self.stop_all()
        self.scroll.close()
        self.switcher.close()
