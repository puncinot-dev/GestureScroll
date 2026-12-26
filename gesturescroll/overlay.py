"""On-screen feedback: a small click-through panel in the bottom-right corner (replaces the dot).

It shows, from the engine's FrameReport:
- the state: on (green), paused (gold), off (grey), webcam lost (orange);
- whether the hand is seen;
- the drawing of the stable pose, or of the pose building up inside a progress ring;
- the last action for 1.2 s ("Scrolling up", "Next app", "Volume down", …);
- the hint to raise the hand when the wrist sits at the bottom edge (wrist_y ≥ 0.97 in 70% of
  the last 2 s) or the hand was lost 3 times in 5 s.

OverlayModel (pure, tested) turns reports into an OverlayView. Overlay runs Tk on its own thread
and draws the latest view; update() only stores it (latest-value slot), so the engine never waits.
"""
from __future__ import annotations

import ctypes
import gc
import sys
import threading
from collections import deque
from dataclasses import dataclass

from . import theme
from .i18n import t

# English texts, translated when shown (i18n.t)
POSES = {
    "fist": "fist", "two_up": "two fingers up", "open": "open hand", "thumb_up": "thumb up",
    "thumb_down": "thumb down", "pinch": "pinch", "timeout": "T with both hands", "other": "", "none": "",
}
ACTIONS = {
    "hold_up": "Scrolling up", "hold_down": "Scrolling down", "glide_up": "Glide up", "glide_down": "Glide down",
    "app_next": "Next app", "app_prev": "Previous app", "task_view": "Task view",
    "show_desktop": "Show desktop", "volume_up": "Volume up", "volume_down": "Volume down",
    "zoom_in": "Zoom in", "zoom_out": "Zoom out", "pause_toggle": "Pause / resume",
}
STATE_VIEW = {
    "on": ("On", theme.GREEN),
    "paused": ("Paused", theme.GOLD),
    "off": ("Off", theme.OFF),
    "lost": ("Webcam lost, retrying…", theme.ORANGE),
    "retrying": ("Webcam lost, retrying…", theme.ORANGE),
}
HINT = "raise your hand a little"
ACTION_SHOW_S = 1.2
WRIST_EDGE = 0.97
WRIST_WINDOW_S, WRIST_SHARE = 2.0, 0.7
LOSS_WINDOW_S, LOSS_COUNT = 5.0, 3


@dataclass
class OverlayView:
    state: str
    state_text: str
    color: str
    hand_text: str = ""
    pose_text: str = ""
    progress: float = 0.0
    action_text: str = ""
    hint: str = ""
    pose: str = ""          # label of the pose shown, for its drawing


def action_label(action) -> str:
    return t(ACTIONS.get(action, action))


class OverlayModel:
    def __init__(self):
        self.reset()

    def reset(self):
        self.wrist = deque()        # (t, at_bottom) for frames with the primary hand
        self.losses = deque()       # times the primary hand was lost
        self.was_present = False
        self.action, self.action_t = "", float("-inf")
        self.state = "off"

    def state_only(self, state) -> OverlayView:
        """A view without frames: off, lost, retrying (and on/paused before the first frame)."""
        self.state = state
        text, color = STATE_VIEW.get(state, STATE_VIEW["off"])
        if state in ("off", "lost", "retrying"):
            self.wrist.clear()
            self.losses.clear()
            self.was_present = False
        return OverlayView(state, t(text), color)

    def update(self, report) -> OverlayView:
        now = report.obs.t
        state = report.app_state
        self.state = state
        text, color = STATE_VIEW.get(state, STATE_VIEW["on"])
        pose = report.ctx.pose
        primary = report.ctx.primary
        present = primary is not None

        # framing hints
        if present:
            self.wrist.append((now, primary.wrist_y >= WRIST_EDGE))
        elif self.was_present:
            self.losses.append(now)
        self.was_present = present
        while self.wrist and self.wrist[0][0] < now - WRIST_WINDOW_S:
            self.wrist.popleft()
        while self.losses and self.losses[0] < now - LOSS_WINDOW_S:
            self.losses.popleft()
        low = bool(self.wrist) and sum(b for _, b in self.wrist) / len(self.wrist) >= WRIST_SHARE \
            and self.wrist[-1][0] - self.wrist[0][0] >= 0.5
        hint = t(HINT) if (low or len(self.losses) >= LOSS_COUNT) else ""

        # pose
        pose_text, progress = "", 0.0
        if pose.label not in ("none", "other", ""):
            pose_text, progress = t(POSES.get(pose.label, pose.label)), 1.0
        elif pose.candidate and POSES.get(pose.candidate, pose.candidate):
            pose_text, progress = t(POSES.get(pose.candidate, pose.candidate)) + "…", float(pose.progress)

        # last action
        for a in report.actions:
            self.action, self.action_t = a, now
        action_text = action_label(self.action) if self.action and now - self.action_t <= ACTION_SHOW_S else ""

        return OverlayView(state, t(text), color, t("hand seen") if present else t("hand not seen"),
                           pose_text, max(0.0, min(1.0, progress)), action_text, hint,
                           (pose.label if progress == 1.0 and not pose_text.endswith("…") else pose.candidate)
                           if pose_text else "")


# --- the window ---------------------------------------------------------------------------
GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x20, 0x80, 0x08000000
W, H, MARGIN = 304, 72, 14          # at 100% scaling


def crisp_thread():
    """Windows created by this thread are drawn at the screen's real resolution instead of being
    stretched (blurry text at 125%). Only this thread: the rest of the program is unaffected."""
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-2))   # system aware
        except (AttributeError, OSError):
            pass


def draw_panel(view, scale=1.0):
    """The whole panel as one picture: pose in its progress ring, state, last action or hint."""
    from PIL import Image, ImageDraw

    from . import glyphs, theme

    def px(n):
        return round(n * scale)

    color = theme.STATE_COLOR.get(view.state, theme.OFF)
    img = Image.new("RGBA", (px(W), px(H)), theme.BG)
    d = ImageDraw.Draw(img)
    size = px(H - 16)
    img.alpha_composite(theme.ring(size, round(view.progress * 20) * 5, color, px(3)), (px(8), px(8)))
    pose = view.pose if view.pose in glyphs.POSE_POINTS or view.pose == "timeout" else ""
    hand = px(38)
    art = glyphs.pose_art(pose or "open", hand, not pose)
    img.alpha_composite(art, (px(8) + (size - hand) // 2, px(8) + (size - hand) // 2))
    x = px(76)
    d.text((x, px(25)), view.state_text, font=theme.pil_font(theme.HEAD, px(16)), fill=color, anchor="lm")
    if view.hint:
        line, tone = view.hint[:1].upper() + view.hint[1:], theme.GOLD
    elif view.action_text:
        line, tone = view.action_text, theme.TEXT
    else:
        line = view.pose_text or view.hand_text
        line, tone = line[:1].upper() + line[1:], theme.DIM
    d.text((x, px(49)), line, font=theme.pil_font(theme.BODY, px(13)), fill=tone, anchor="lm")
    return img


def _work_area():
    """(left, top, right, bottom) of the primary screen without the taskbar, or None."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    r = wintypes.RECT()
    if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):  # SPI_GETWORKAREA
        return r.left, r.top, r.right, r.bottom
    return None


class Overlay:
    """Tk on its own thread. update(report) / set_state(state) store the latest view."""
    OFF_HIDE_MS = 2000

    def __init__(self, start=True):
        self.model = OverlayModel()
        self._lock = threading.Lock()
        self._view = None
        self._visible = False
        self._quit = False
        self._version = 0
        if start:
            threading.Thread(target=self._run, name="overlay", daemon=True).start()

    # --- called from the engine / app threads ---
    def update(self, report):
        if report is None:
            return
        view = self.model.update(report)
        self._store(view)

    __call__ = update

    def set_state(self, state):
        self._store(self.model.state_only(state))

    def show(self):
        with self._lock:
            self._visible = True
            self._version += 1

    def hide(self):
        with self._lock:
            self._visible = False
            self._version += 1

    def close(self):
        with self._lock:
            self._quit = True

    def _store(self, view):
        with self._lock:
            if view != self._view:
                self._view = view
                self._version += 1

    @property
    def view(self):
        with self._lock:
            return self._view

    # --- Tk thread ---
    def _run(self):
        self._loop()
        gc.collect()     # Tk objects must die on the thread that made them, or Tcl aborts the program

    def _loop(self):
        try:
            import tkinter as tk
        except Exception:
            return
        from PIL import ImageTk

        crisp_thread()
        root = tk.Tk()
        root.withdraw()
        root.overrideredirect(True)
        scale = root.winfo_fpixels("1i") / 96
        w, h, margin = round(W * scale), round(H * scale), round(MARGIN * scale)
        root.attributes("-topmost", True)
        try:
            root.attributes("-alpha", 0.95)
        except tk.TclError:
            pass
        area = _work_area()
        if area:
            x, y = area[2] - w - margin, area[3] - h - margin
        else:
            x, y = root.winfo_screenwidth() - w - margin, root.winfo_screenheight() - h - 60
        root.geometry(f"{w}x{h}+{x}+{y}")
        photo = ImageTk.PhotoImage("RGB", (w, h), master=root)
        tk.Label(root, image=photo, bd=0, highlightthickness=0, bg=theme.BG).pack()
        styled = [False]
        seen = [-1]
        shown = [False]
        hide_job = [None]

        def make_click_through():
            if sys.platform != "win32":
                return
            u = ctypes.windll.user32
            hwnd = u.GetParent(root.winfo_id())
            style = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
            u.SetWindowLongW(hwnd, GWL_EXSTYLE,
                             style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
            corner = ctypes.c_int(2)                 # rounded corners (Windows 11)
            try:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33, ctypes.byref(corner), 4)
            except OSError:
                pass

        def hide_now():
            hide_job[0] = None
            root.withdraw()
            shown[0] = False

        def draw(v):
            photo.paste(draw_panel(v, scale).convert("RGB"))

        def poll():
            with self._lock:
                quit_, version, view, visible = self._quit, self._version, self._view, self._visible
            if quit_:
                root.destroy()
                return
            if version != seen[0]:
                seen[0] = version
                if view is not None:
                    draw(view)
                if visible and not shown[0]:
                    root.deiconify()
                    root.attributes("-topmost", True)
                    if not styled[0]:
                        root.update_idletasks()
                        make_click_through()
                        styled[0] = True
                    shown[0] = True
                if hide_job[0] is not None and (not view or view.state != "off"):
                    root.after_cancel(hide_job[0])
                    hide_job[0] = None
                if not visible and shown[0]:
                    hide_now()
                elif visible and view is not None and view.state == "off" and hide_job[0] is None:
                    hide_job[0] = root.after(self.OFF_HIDE_MS, hide_now)   # "SPENTO" then gone
            root.after(80, poll)

        root.after(80, poll)
        root.mainloop()
