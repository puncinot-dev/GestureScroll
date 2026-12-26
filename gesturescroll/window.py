"""The GestureScroll window: everything in one place.

Pages: Live (webcam with the hand drawn on it, on/off, pause), Gestures (one card per gesture),
Calibrate (the guided calibration), Guide, Settings. Closing the window leaves GestureScroll in
the tray.

Window is the thread-safe face the App sees (open, close, enabled, on_report); it starts Tk on its
own thread the first time it is opened, so a start with Windows costs nothing. _Ui is the Tk side
and is touched only by that thread. Commands to scroll keep going to the last window of another
program (actions.TargetTracker), so having this one in front is harmless. The webcam image is only
drawn on screen, never saved.
"""
from __future__ import annotations

import ctypes
import gc
import logging
import queue
import sys
import threading
import time

from PIL import Image, ImageDraw

from . import glyphs, theme
from .i18n import t
from .overlay import OverlayModel, crisp_thread

log = logging.getLogger("gesturescroll.window")

GUIDE_Y = 0.88                  # keep the wrist above this share of the image height
PAGES = (("vivo", "Live"), ("gesti", "Gestures"), ("calibra", "Calibrate"), ("guida", "Guide"),
         ("impostazioni", "Settings"))
STATE_NAME = {"on": "On", "paused": "Paused", "off": "Off", "lost": "Webcam lost",
              "retrying": "Webcam lost", "calibrating": "Calibrating"}

# gesture key -> (title, what it does)
CARDS = {
    "scroll": ("Scroll", "Fist: up. Two raised fingers: down. It goes on as long as you hold it."),
    "beckon": ("Beckon", 'Bend and reopen two fingers, like "come here": moves down a bit.'),
    "volume": ("Volume", "Thumb up is louder, thumb down is quieter. Hold it to continue."),
    "swipe_right": ("Next app", "Open hand, one firm swipe to the right (Alt+Tab)."),
    "swipe_left": ("Previous app", "Open hand, one firm swipe to the left."),
    "pause": ("Pause", "A T with both hands pauses. Another one resumes."),
    "swipe_up": ("All windows", "Open hand, swipe up (Win+Tab)."),
    "swipe_down": ("Show the desktop", "Open hand, swipe down (Win+D)."),
    "zoom": ("Zoom", "Thumb and index finger together, then spreading or closing."),
}
STEP_POSE = {"lettura": "hook", "lettura_libera": "hook", "pugno_1": "fist", "pugno_2": "fist",
             "due_dita_fronte": "two_up", "due_dita_inclinate": "two_up", "richiamo": "hook",
             "pollice_su_fronte": "thumb_up", "pollice_su_profilo": "thumb_up",
             "pollice_giu_fronte": "thumb_down", "pollice_giu_profilo": "thumb_down",
             "colpo_destra": "open", "colpo_sinistra": "open", "mani_T": "timeout", "pizzico": "pinch"}
HELP = (
    ("Nothing happens",
     "Look at the state at the bottom left: if it is off turn it on, if it is paused resume. Then check that the gesture is on in the Gestures page."),
    ("Your hand is not seen",
     "Raise it a few centimetres: the wrist must stay above the dashed line. More light helps."),
    ("It scrolls or changes app by itself",
     "Turn that gesture off in the Gestures page, or calibrate again."),
    ("It stays paused",
     "You made a T without meaning to. Make it again, or use the pause shortcut."),
    ("Webcam lost",
     "Another app is using it (Teams, Zoom, Camera). Close it: GestureScroll retries by itself."),
    ("Volume does not follow the thumb",
     "Point the thumb straight up or down: sideways the gesture stops."),
)


def _bgr(color):
    return tuple(int(color[i:i + 2], 16) for i in (5, 3, 1))


def fit(w, h, ratio=16 / 9):
    """The largest ratio-shaped rectangle inside w x h."""
    return (w, round(w / ratio)) if w / ratio <= h else (round(h * ratio), h)


_corners = {}


def _corner(r):
    if r not in _corners:
        n = r * 2 * theme.SS
        mask = Image.new("L", (n, n), 255)
        ImageDraw.Draw(mask).ellipse((0, 0, n - 1, n - 1), fill=0)
        mask = mask.resize((r * 2, r * 2), Image.LANCZOS)
        _corners[r] = [((x, y), mask.crop((x * r, y * r, x * r + r, y * r + r))) for x in (0, 1) for y in (0, 1)]
    return _corners[r]


def compose(frame, hands, primary, w, h, radius=14):
    """The live picture: the webcam frame (BGR array) with every hand and the wrist line."""
    import cv2

    img = cv2.resize(frame, (w, h), interpolation=cv2.INTER_LINEAR)
    k = h / 460
    gy = int(GUIDE_Y * h)
    for x in range(int(14 * k), w, max(6, int(18 * k))):
        cv2.line(img, (x, gy), (min(w, x + int(9 * k)), gy), _bgr(theme.GOLD), max(1, round(k)), cv2.LINE_AA)
    for hand in hands:
        mine = hand is primary
        pts = [(int(p[0] * w), int(p[1] * h)) for p in hand.lm]
        bone, joint = (theme.TEXT, theme.RED_HI) if mine else (theme.OFF, theme.OFF)
        for chain in glyphs.CHAINS:
            for a, b in zip(chain, chain[1:]):
                cv2.line(img, pts[a], pts[b], _bgr(bone), max(1, round((3 if mine else 1.5) * k)), cv2.LINE_AA)
        for p in pts:
            cv2.circle(img, p, max(2, round((5 if mine else 3) * k)), _bgr(joint), -1, cv2.LINE_AA)
    out = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    for (x, y), mask in _corner(radius):
        out.paste(theme.PANEL, (x * (w - radius), y * (h - radius)), mask)
    return out


# --- what the App sees -------------------------------------------------------------------------
class Window:
    def __init__(self, app):
        self.app = app
        self.commands = queue.Queue()
        self.model = OverlayModel()
        self.visible, self.page = False, "vivo"
        self.report = self.view = None       # latest FrameReport and its texts
        self._thread = None
        self._lock = threading.Lock()

    @property
    def enabled(self):
        """The live view is on screen (the tray's "Mostra webcam")."""
        return self.visible and self.page == "vivo"

    @enabled.setter
    def enabled(self, on):
        self.open("vivo") if on else self.hide()

    def open(self, page=None):
        """Shows the window, on a page or on the one it was on."""
        self.page, self.visible = page or self.page, True
        self.commands.put(("open", self.page))
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="finestra", daemon=True)
                self._thread.start()

    def hide(self):
        self.visible = False
        self.commands.put(("hide", None))

    def close(self):
        self.visible = False
        self.commands.put(("quit", None))
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(3)

    def on_report(self, report):
        if report is None:                   # the camera closed
            self.report = self.view = None
            self.model.reset()
        elif self.visible:
            self.view = self.model.update(report)
            self.report = report

    __call__ = on_report

    def _run(self):
        try:
            crisp_thread()
            ui = _Ui(self)
            ui.root.mainloop()
        except Exception:
            log.exception("finestra chiusa per un errore")
        self.visible = False
        ui = None            # Tk objects must die on the thread that made them
        gc.collect()


# --- Tk side -----------------------------------------------------------------------------------
class _Ui:
    def __init__(self, win):
        import tkinter as tk

        theme.load_fonts()
        self.tk, self.win, self.app = tk, win, win.app
        self.root = root = tk.Tk()
        root.withdraw()
        self.scale = root.winfo_fpixels("1i") / 96
        root.title("GestureScroll")
        root.configure(bg=theme.BG)
        px = self.px
        w, h = min(px(1040), root.winfo_screenwidth() - 20), min(px(700), root.winfo_screenheight() - px(80))
        root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{max(0, (root.winfo_screenheight() - h) // 2 - px(20))}")
        root.minsize(min(w, px(1040)), min(h, px(660)))
        self.photos, self.icon_state, self.shown_page, self.full = {}, None, None, False
        self.last_state, self.run = None, None
        self.busy = False            # an on/off request is still being carried out
        self._build()
        self.set_icon()              # before the window first shows: the taskbar keeps the icon it sees then
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.bind("<Escape>", lambda e: self.full and self.fullscreen(False))
        root.bind("<F11>", lambda e: self.fullscreen(not self.full))
        root.after(10, self.tick)

    def _build(self):
        self._build_nav()
        self.body = self.tk.Frame(self.root, bg=theme.BG)
        self.body.pack(side="left", fill="both", expand=True, padx=self.px(24), pady=self.px(20))
        self.pages = {k: getattr(self, f"_page_{k}")() for k, _ in PAGES}

    def rebuild(self):
        """Everything again, in the language just chosen (a running calibration goes on)."""
        page = self.shown_page or "vivo"
        self.nav.destroy()
        self.body.destroy()
        self.shown_page = self.last_state = self.drawn = None
        self._build()
        self.show(page)

    # --- small tools ---
    def px(self, n):
        return round(n * self.scale)

    def font(self, size, family=theme.BODY):
        return (family, -self.px(size))

    def img(self, make, *args):
        """A PhotoImage of a theme/glyphs picture, made once and kept."""
        from PIL import ImageTk
        key = (make.__name__, args)
        if key not in self.photos:
            self.photos[key] = ImageTk.PhotoImage(make(*args), master=self.root)
        return self.photos[key]

    def background(self, fn, *args):
        """App calls can wait for the webcam: never on the Tk thread."""
        def go():
            try:
                fn(*args)
            except Exception:
                log.exception("comando della finestra non riuscito")
        threading.Thread(target=go, name="comando", daemon=True).start()

    def label(self, parent, text="", size=14, color=theme.TEXT, head=False, bg=theme.BG, wrap=0, **kw):
        return self.tk.Label(parent, text=text, fg=color, bg=bg, justify="left", anchor="w", bd=0, padx=0, pady=0,
                             wraplength=self.px(wrap), font=self.font(size, theme.HEAD if head else theme.BODY), **kw)

    def button(self, parent, text, command, kind="quiet", width=150, bg=theme.BG):
        """A rounded button (canvas), usable with the mouse and with Tab + Space/Enter."""
        px = self.px
        w, h, r = px(width), px(40), px(10)
        c = self.tk.Canvas(parent, width=w, height=h, bg=bg, highlightthickness=0, cursor="hand2", takefocus=1)
        fills = {"quiet": (theme.PANEL_HI, theme.LINE, theme.TEXT), "main": (theme.RED, theme.RED_HI, theme.TEXT),
                 "off": (theme.PANEL, theme.PANEL, theme.OFF)}
        pic = c.create_image(0, 0, anchor="nw")
        txt = c.create_text(w // 2, h // 2, text=text, font=self.font(14))
        c.hot = c.focused = False

        def paint(new_text=None, new_kind=None):
            if new_text is not None:
                c.itemconfigure(txt, text=new_text)
            c.kind = new_kind or c.kind
            normal, hover, ink = fills[c.kind]
            c.itemconfigure(pic, image=self.img(theme.rounded, w, h, r, hover if c.hot else normal,
                                                theme.GOLD if c.focused else None, 2 if c.focused else 0))
            c.itemconfigure(txt, fill=ink, font=self.font(14, theme.HEAD if c.kind == "main" else theme.BODY))

        def flag(name, value):
            def on(_):
                setattr(c, name, value)
                paint()
            return on

        c.kind, c.paint = kind, paint
        c.bind("<Enter>", flag("hot", True))
        c.bind("<Leave>", flag("hot", False))
        c.bind("<FocusIn>", flag("focused", True))
        c.bind("<FocusOut>", flag("focused", False))
        for ev in ("<ButtonRelease-1>", "<space>", "<Return>"):
            c.bind(ev, lambda e: command())
        paint()
        return c

    def heading(self, page, title, text):
        self.label(page, title, 26, head=True).pack(anchor="w")
        self.label(page, text, 14, theme.DIM, wrap=780).pack(anchor="w", pady=(self.px(4), self.px(16)))

    # --- navigation ---
    def _build_nav(self):
        px, tk = self.px, self.tk
        self.nav = nav = tk.Canvas(self.root, width=px(190), bg=theme.PANEL, highlightthickness=0)
        nav.pack(side="left", fill="y")
        self.nav_icon = nav.create_image(px(20), px(24), anchor="nw")
        nav.create_text(px(62), px(40), anchor="w", text="GestureScroll", fill=theme.TEXT,
                        font=self.font(17, theme.HEAD))
        self.nav_items = {}
        for i, (key, name) in enumerate(PAGES):
            y = px(92 + i * 44)
            box = nav.create_image(px(12), y, anchor="nw", image=self.img(theme.rounded, px(166), px(38), px(9), theme.PANEL_HI),
                                   state="hidden")
            bar = nav.create_image(px(12), y + px(9), anchor="nw", state="hidden",
                                   image=self.img(theme.rounded, px(4), px(20), px(2), theme.RED_HI))
            txt = nav.create_text(px(26), y + px(19), anchor="w", text=t(name), font=self.font(14), fill=theme.DIM)
            hit = nav.create_rectangle(px(12), y, px(178), y + px(38), fill="", outline="")
            nav.tag_bind(hit, "<Button-1>", lambda e, k=key: self.show(k))
            nav.tag_bind(hit, "<Enter>", lambda e: nav.configure(cursor="hand2"))
            nav.tag_bind(hit, "<Leave>", lambda e: nav.configure(cursor=""))
            self.nav_items[key] = (box, bar, txt)
            self.root.bind(f"<Control-Key-{i + 1}>", lambda e, k=key: self.show(k))
        self.nav_dot = nav.create_oval(0, 0, 0, 0, outline="")
        self.nav_state = nav.create_text(0, 0, anchor="w", font=self.font(14, theme.HEAD), fill=theme.TEXT)
        self.nav_net = nav.create_text(0, 0, anchor="w", font=self.font(12), fill=theme.DIM,
                                       text=t("Offline: network blocked"))

        def place(e):
            y = e.height - px(56)
            nav.coords(self.nav_dot, px(22), y - px(5), px(32), y + px(5))
            nav.coords(self.nav_state, px(42), y)
            nav.coords(self.nav_net, px(22), y + px(26))
        nav.bind("<Configure>", place)

    def show(self, key):
        self.win.page = key
        if key != "vivo" and self.full:
            self.fullscreen(False)
        if key == self.shown_page:
            return
        if self.shown_page:
            self.pages[self.shown_page].pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        self.shown_page = key
        for k, (box, bar, txt) in self.nav_items.items():
            for item in (box, bar):
                self.nav.itemconfigure(item, state="normal" if k == key else "hidden")
            self.nav.itemconfigure(txt, fill=theme.TEXT if k == key else theme.DIM)
        if key in ("gesti", "impostazioni"):
            self.sync_choices()
        self.app._refresh()

    def hide(self):
        if self.full:
            self.fullscreen(False)
        self.win.visible = False
        self.root.withdraw()
        self.app._refresh()

    def fullscreen(self, on):
        if on and self.shown_page != "vivo":
            return
        self.full = on
        self.root.attributes("-fullscreen", on)
        self.nav.pack_forget() if on else self.nav.pack(side="left", fill="y", before=self.body)

    # --- page: live ---
    def stage(self, parent):
        c = self.tk.Canvas(parent, bg=theme.BG, highlightthickness=0, width=10, height=10)
        c.back, c.pic = c.create_image(0, 0), c.create_image(0, 0)
        c.photo, c.kind = None, None
        c.create_image(0, 0, tags="msg")
        c.create_text(0, 0, tags=("msg", "title"), font=self.font(24, theme.HEAD), fill=theme.TEXT)
        c.create_text(0, 0, tags=("msg", "text"), font=self.font(15), fill=theme.DIM, justify="center")
        return c

    def draw_stage(self, c, frame, hands, primary):
        from PIL import ImageTk
        w, h = c.winfo_width(), c.winfo_height()
        if w < 50 or h < 50:
            return
        iw, ih = fit(w, h, frame.shape[1] / frame.shape[0])
        pic = compose(frame, hands, primary, iw, ih, self.px(14))
        if c.photo is None or (c.photo.width(), c.photo.height()) != (iw, ih):
            c.photo = ImageTk.PhotoImage(pic, master=self.root)
        else:
            c.photo.paste(pic)
        if c.kind != "video":
            c.itemconfigure("msg", state="hidden")
        c.kind = "video"
        c.itemconfigure(c.pic, image=c.photo, state="normal")
        c.coords(c.pic, w // 2, h // 2)
        self.stage_back(c, w, h)

    def stage_back(self, c, w, h):
        if getattr(c, "back_size", None) != (w, h):      # not through img(): resizing would fill its cache
            from PIL import ImageTk
            c.back_size = (w, h)
            c.back_photo = ImageTk.PhotoImage(theme.rounded.__wrapped__(w, h, self.px(14), theme.PANEL), master=self.root)
        c.itemconfigure(c.back, image=c.back_photo)
        c.coords(c.back, w // 2, h // 2)

    def message(self, c, title, text, pose):
        """What the stage says when there is no image."""
        w, h = c.winfo_width(), c.winfo_height()
        key = (title, text, pose, w, h)
        if c.kind == key or w < 50 or h < 50:
            return
        c.kind, c.photo = key, None
        c.itemconfigure(c.pic, state="hidden")
        self.stage_back(c, w, h)
        art, title_id, text_id = c.find_withtag("msg")
        c.itemconfigure("msg", state="normal")
        c.itemconfigure(art, image=self.img(glyphs.pose_art, pose, self.px(170), True))
        c.coords(art, w // 2, h // 2 - self.px(60))
        c.itemconfigure(title_id, text=title)
        c.coords(title_id, w // 2, h // 2 + self.px(60))
        c.itemconfigure(text_id, text=text, width=min(w - self.px(60), self.px(480)))
        c.coords(text_id, w // 2, h // 2 + self.px(104))

    def _page_vivo(self):
        px, tk = self.px, self.tk
        page = tk.Frame(self.body, bg=theme.BG)
        strip = tk.Frame(page, bg=theme.BG)
        strip.pack(side="bottom", fill="x", pady=(px(16), 0))
        self.live = self.stage(page)
        self.live.pack(side="top", fill="both", expand=True)
        self.live.bind("<Double-Button-1>", lambda e: self.fullscreen(not self.full))

        self.badge = tk.Canvas(strip, width=px(84), height=px(84), bg=theme.BG, highlightthickness=0)
        self.badge.pack(side="left")
        self.badge_ring = self.badge.create_image(0, 0, anchor="nw")
        self.badge_hand = self.badge.create_image(px(42), px(42))
        words = tk.Frame(strip, bg=theme.BG)
        words.pack(side="left", padx=px(16))
        self.pose_name = self.label(words, "", 22, head=True)
        self.pose_name.pack(anchor="w")
        self.pose_info = self.label(words, "", 14, theme.DIM)
        self.pose_info.pack(anchor="w", pady=(px(4), 0))

        side = tk.Frame(strip, bg=theme.BG)
        side.pack(side="right")
        self.power = self.button(side, t("Turn on"), self._power, "main", 130)
        self.power.grid(row=0, column=1, padx=(px(10), 0))
        self.pause = self.button(side, t("Pause"), lambda: self.background(self.app.toggle_pause), width=130)
        self.pause.grid(row=0, column=0)
        for col, key in enumerate((self.app.cfg.pause_hotkey, self.app.cfg.hotkey)):
            self.label(side, pretty_hotkey(key), 12, theme.DIM).grid(row=1, column=col, pady=(px(6), 0))
        return page

    def _power(self):
        if self.busy:
            return
        self.power.paint(t("Turning off…") if self.app.running else t("Turning on…"))
        self.busy = True

        def go():
            try:
                self.app.toggle()
            finally:
                self.last_state, self.busy = None, False     # redraw the button, whatever happened
        self.background(go)

    def update_live(self, state):
        report, view = self.win.report, self.win.view
        if state == "calibrating":
            self.message(self.live, t("Calibration in progress"), t("The webcam comes back here when you are done."), "hook")
        elif state == "off":
            self.message(self.live, t("The webcam is off"), t("Turn it on and hold your hand comfortably, as when you read, with the wrist above the bottom edge of the picture."), "two_up")
        elif state in ("lost", "retrying"):
            self.message(self.live, t("The webcam is not responding"), t("Another app may be using it. I keep retrying."), "open")
        elif report is None or report.obs.frame is None:
            self.message(self.live, t("Starting the webcam…"), t("It takes a few seconds."), "two_up")
        elif report is not self.drawn:
            self.drawn = report
            primary = report.ctx.primary.raw if report.ctx.primary is not None else None
            self.draw_stage(self.live, report.obs.frame, report.obs.hands, primary)

        pose, progress, name, info, color = None, 0, "", "", theme.DIM
        if state in ("on", "paused") and view is not None and report is not None:
            stable = report.ctx.pose
            pose = stable.label if stable.label not in ("none", "other", "") else (stable.candidate or None)
            progress = round(view.progress * 20) * 5
            name = view.pose_text[:1].upper() + view.pose_text[1:] or \
                (t("Hand seen") if report.ctx.primary is not None else t("No hand"))
            info = view.action_text or (t("Paused: make a T to resume") if state == "paused" else t("Ready"))
            if view.action_text:
                color = theme.GREEN
            elif view.hint:
                info, color = t("Raise your hand a little: the wrist is too low"), theme.GOLD
        elif state == "off":
            name, info = t("Ready when you are"), t("Gestures also work with this window closed")
        else:
            name, info = t(STATE_NAME[state]), t("One moment…")
        self.set_badge(pose, progress, theme.GOLD if state == "paused" else theme.GREEN)
        self.pose_name.configure(text=name)
        self.pose_info.configure(text=info, fg=color)

    drawn = None

    def set_badge(self, pose, progress, color):
        px = self.px
        self.badge.itemconfigure(self.badge_ring, image=self.img(theme.ring, px(84), progress, color, px(4)))
        if pose in glyphs.POSE_POINTS or pose == "timeout":
            self.badge.itemconfigure(self.badge_hand, image=self.img(glyphs.pose_art, pose, px(56)), state="normal")
        else:
            self.badge.itemconfigure(self.badge_hand, image=self.img(glyphs.pose_art, "open", px(52), True), state="normal")

    # --- page: gestures ---
    def _page_gesti(self):
        px, tk = self.px, self.tk
        page = tk.Frame(self.body, bg=theme.BG)
        self.heading(page, t("Gestures"), t("Click a card to turn the gesture on or off. It applies at once."))
        grid = tk.Frame(page, bg=theme.BG)
        grid.pack(anchor="w")
        self.cards = {}
        for i, (key, (title, text)) in enumerate(CARDS.items()):
            c = self._card(grid, key, t(title), t(text))
            c.grid(row=i // 3, column=i % 3, padx=(0, px(12)), pady=(0, px(12)))
            self.cards[key] = c
        return page

    def _card(self, parent, key, title, text):
        px = self.px
        w, h = px(254), px(176)
        c = self.tk.Canvas(parent, width=w, height=h, bg=theme.BG, highlightthickness=0, cursor="hand2", takefocus=1)
        box = c.create_image(0, 0, anchor="nw")
        art = c.create_image(px(14), px(10), anchor="nw")
        name = c.create_text(px(16), px(106), anchor="w", text=title, font=self.font(16, theme.HEAD))
        info = c.create_text(px(16), px(122), anchor="nw", text=text, font=self.font(12.5), fill=theme.DIM,
                             width=w - px(30))
        knob = c.create_image(w - px(14), px(106), anchor="e")
        c.hot = c.focused = False

        def paint():
            on = self.app.profile.enabled(key)
            c.itemconfigure(box, image=self.img(theme.rounded, w, h, px(14), theme.PANEL_HI if c.hot else theme.PANEL,
                                                theme.GOLD if c.focused else None, 2 if c.focused else 0))
            c.itemconfigure(art, image=self.img(glyphs.gesture_art, key, w - px(28), px(82), not on))
            c.itemconfigure(name, fill=theme.TEXT if on else theme.DIM)
            c.itemconfigure(knob, image=self.img(theme.switch, px(38), px(21), on))

        def flip(_):
            c.focus_set()
            self.app.set_gesture_enabled(key, not self.app.profile.enabled(key))
            paint()

        def flag(attr, value):
            def on(_):
                setattr(c, attr, value)
                paint()
            return on
        for ev, attr, value in (("<Enter>", "hot", True), ("<Leave>", "hot", False), ("<FocusIn>", "focused", True),
                                ("<FocusOut>", "focused", False)):
            c.bind(ev, flag(attr, value))
        for ev in ("<ButtonRelease-1>", "<space>", "<Return>"):
            c.bind(ev, flip)
        c.info, c.paint = info, paint
        paint()
        return c

    # --- page: calibration ---
    def _page_calibra(self):
        px, tk = self.px, self.tk
        page = tk.Frame(self.body, bg=theme.BG)
        self.cal_head = self.label(page, "", 26, head=True)
        self.cal_head.pack(anchor="w")
        self.cal_text = self.label(page, "", 15, theme.DIM, wrap=780)
        self.cal_text.pack(anchor="w", pady=(px(4), px(14)))
        self.cal_bar = tk.Frame(page, bg=theme.BG)
        self.cal_buttons = None
        self.cal_steps = tk.Canvas(page, height=px(8), bg=theme.BG, highlightthickness=0)
        self.cal_live = tk.Frame(page, bg=theme.BG)
        self.cal_stage = self.stage(self.cal_live)
        self.cal_stage.pack(side="left", fill="both", expand=True)
        self.cal_side = tk.Canvas(self.cal_live, width=px(220), height=px(100), bg=theme.BG, highlightthickness=0)
        self.cal_side.pack(side="right", fill="y", padx=(px(16), 0))
        self.cal_pose = self.cal_side.create_image(px(110), px(110))
        self.cal_cue = self.cal_side.create_text(px(110), px(262), font=self.font(54, theme.HEAD), fill=theme.GREEN)
        self.cal_status = self.cal_side.create_text(px(110), px(330), font=self.font(13), fill=theme.DIM,
                                                    width=px(210), justify="center")
        self.cal_intro = tk.Frame(page, bg=theme.BG)
        for i, (pose, text) in enumerate((("hook", t("First read calmly, making no gestures.")),
                                          ("fist", t("Then repeat the gestures, one at a time, when NOW appears.")),
                                          ("open", t("Rest your hand between gestures.")))):
            c = tk.Canvas(self.cal_intro, width=px(254), height=px(236), bg=theme.BG, highlightthickness=0)
            c.create_image(0, 0, anchor="nw", image=self.img(theme.rounded, px(254), px(236), px(14), theme.PANEL))
            c.create_image(px(127), px(84), image=self.img(glyphs.pose_art, pose, px(120)))
            c.create_text(px(18), px(154), anchor="nw", text=text, font=self.font(14), fill=theme.TEXT, width=px(220))
            c.grid(row=0, column=i, padx=(0, px(12)))
        self.cal_result = tk.Frame(page, bg=theme.BG)
        self.cal_mode = None
        self.cal_note = ""
        self.cal_set("intro")
        return page

    def cal_set(self, mode):
        """intro | live | wait | result | error: which parts of the page are on."""
        if mode == self.cal_mode:
            return
        self.cal_mode = mode
        px = self.px
        for w in (self.cal_steps, self.cal_live, self.cal_intro, self.cal_result, self.cal_bar):
            w.pack_forget()
        if mode == "intro":
            self.cal_intro.pack(anchor="w")
        self.cal_bar.pack(side="top" if mode == "intro" else "bottom", anchor="w", pady=(px(16), 0))
        if mode == "intro":
            source = str(self.app.profile.source)
            now = (t("GestureScroll is using your calibration.") if source.startswith("calibration")
                   else t("GestureScroll is using the factory settings."))
            self.cal_head.configure(text=t("Calibrate to your hand"))
            self.cal_text.configure(text=self.cal_note or
                                    t("About 5 minutes. Useful if some gesture is recognised badly.") + " " + now)
            self.cal_actions(((t("Start"), self.cal_start, "main"),))
        elif mode == "live":
            self.cal_steps.pack(fill="x", pady=(0, px(14)))
            self.cal_live.pack(fill="both", expand=True)
        elif mode == "wait":
            self.cal_head.configure(text=t("Analysing your gestures…"))
            self.cal_text.configure(text=t("Replaying the recording to pick the best thresholds. It can take a minute."))
            self.cal_actions(())
        elif mode == "error":
            self.cal_head.configure(text=t("Calibration stopped"))
            self.cal_text.configure(text=self.run.error + "\n" + t("Your previous settings have not changed."))
            self.cal_actions(((t("Close"), lambda: self.cal_end(""), "main"),))
        elif mode == "result":
            self.cal_show_result()

    def cal_actions(self, buttons):
        key = tuple(b[0] for b in buttons)
        if key == self.cal_buttons:
            return
        self.cal_buttons = key
        for w in self.cal_bar.winfo_children():
            w.destroy()
        for text, command, kind in buttons:
            self.button(self.cal_bar, text, command, kind, 190).pack(side="left", padx=(0, self.px(10)))

    def cal_start(self):
        """Stopping the gestures waits for the webcam: do it aside, then start the run."""
        from .calibration import CalibrationRun
        self.cal_note = ""
        self.cal_actions(())
        self.cal_text.configure(text=t("Preparing the webcam…"))

        def go():
            if not self.app.begin_calibration():
                return
            try:
                run = CalibrationRun(base_profile=self.app.profile, profile_path=self.app.profile_path)
                run.start()
            except Exception:
                self.app.end_calibration()
                raise
            self.run = run
        self.background(go)

    def cal_end(self, note, save=False):
        run, self.run = self.run, None
        self.cal_note = note
        self.cal_set("intro")

        def go():
            try:
                if save:
                    run.save()
            finally:
                run.close()
                self.app.end_calibration()
        self.background(go)

    def update_calibration(self):
        run = self.run
        if run is None:
            return
        now = time.monotonic()
        view = run.tick(now)
        if run.stage in ("camera", "session"):
            self.cal_set("live")
            cancel = (t("Cancel"), lambda: self.cal_end(t("Calibration cancelled. Nothing has changed.")), "quiet")
            if view is None:
                self.cal_head.configure(text=t("Starting the webcam…"))
                self.cal_text.configure(text=t("It takes a few seconds."))
                self.message(self.cal_stage, "", "", "hook")
                self.cal_actions((cancel,))
                return
            ses = run.session
            self.cal_head.configure(text=view.title)
            self.cal_text.configure(text=view.text.replace("\n", " "))
            step = ses.steps[min(ses.i, len(ses.steps) - 1)][0]
            pose = "hook" if ses.phase == "framing" else STEP_POSE.get(step, "open")
            side = self.cal_side
            side.itemconfigure(self.cal_pose, image=self.img(glyphs.pose_art, pose, self.px(190), ses.phase == "pause"))
            side.itemconfigure(self.cal_cue, text=view.cue,
                               fill=theme.GREEN if ses.phase == "step" else theme.DIM)
            side.itemconfigure(self.cal_status, text=view.status.replace("  |  ", "\n"))
            self.draw_steps(ses)
            self.cal_actions(tuple((text, lambda k=key: ses.choose(k, time.monotonic()), "main")
                                   for key, text in view.buttons) + (cancel,))
            live = run.rec.live
            if live is not None and live is not self.drawn and live[0] is not None:
                self.drawn = live
                frame, hands = live
                mine = [h for h in hands if run.rec.hand == "any" or h.label.lower() == run.rec.hand]
                self.draw_stage(self.cal_stage, frame, hands, max(mine, key=lambda h: h.score) if mine else None)
        else:
            self.cal_set({"analysis": "wait", "result": "result", "error": "error"}[run.stage])

    def draw_steps(self, ses):
        c, n = self.cal_steps, len(ses.steps)
        w, h, gap = c.winfo_width(), self.px(8), self.px(4)
        done = ses.i if ses.phase != "framing" else -1
        key = (w, done, ses.phase == "step")
        if getattr(c, "key", None) == key:
            return
        c.key = key
        c.delete("all")
        sw = (w - gap * (n - 1)) / n
        for i in range(n):
            color = theme.GREEN if i < done else theme.GOLD if i == done else theme.LINE
            c.create_rectangle(i * (sw + gap), 0, i * (sw + gap) + sw, h, fill=color, outline="")

    def cal_show_result(self):
        px, tk = self.px, self.tk
        results = self.run.report["gestures"]
        good = sum(g["result"] == "ok" for g in results.values())
        self.cal_head.configure(text=t("{n} gestures recognised well", n=good) if good != 1 else t("1 gesture recognised well"))
        self.cal_text.configure(text=t("The new calibration turns on the gestures that worked and turns off those to redo. The others stay as they are."))
        for w in self.cal_result.winfo_children():
            w.destroy()
        looks = {"ok": (t("Passed"), theme.GREEN), "da rifare": (t("Redo"), theme.ORANGE),
                 "non provato": (t("Not tested"), theme.OFF)}
        for key, (title, _) in CARDS.items():
            g = results[key]
            word, color = looks[g["result"]]
            row = tk.Frame(self.cal_result, bg=theme.BG)
            row.pack(anchor="w", pady=(0, px(6)))
            tk.Label(row, image=self.img(glyphs.gesture_art, key, px(96), px(38), g["result"] != "ok"), bg=theme.BG).pack(side="left")
            for text, width, tone in ((t(title), 16, theme.TEXT), (word, 11, color)):
                self.label(row, text, 15, tone, width=width).pack(side="left", padx=(px(12), 0))
            self.label(row, g["detail"], 13, theme.DIM, wrap=400).pack(side="left", padx=(px(12), 0))
        self.cal_result.pack(anchor="w")
        self.cal_actions(((t("Use this one"), lambda: self.cal_end(t("Done: GestureScroll is using the new calibration."), True), "main"),
                          (t("Keep the previous one"), lambda: self.cal_end(t("The previous calibration was kept.")), "quiet")))

    # --- page: guide ---
    def _page_guida(self):
        px, tk = self.px, self.tk
        page = tk.Frame(self.body, bg=theme.BG)
        hk, phk = pretty_hotkey(self.app.cfg.hotkey), pretty_hotkey(self.app.cfg.pause_hotkey)
        self.heading(page, t("Guide"), t(
            "{toggle} turns it on and off, {pause} pauses. It scrolls the window you were working in, even with "
            "GestureScroll in front. Double-click the webcam for full screen.", toggle=hk, pause=phk))
        self.label(page, t("If something goes wrong"), 18, head=True).pack(anchor="w", pady=(0, px(10)))
        grid = tk.Frame(page, bg=theme.BG)
        grid.pack(anchor="w")
        for i, (title, text) in enumerate(HELP):
            c = tk.Canvas(grid, width=px(387), height=px(118), bg=theme.BG, highlightthickness=0)
            c.create_image(0, 0, anchor="nw", image=self.img(theme.rounded, px(387), px(118), px(14), theme.PANEL))
            c.create_text(px(18), px(26), anchor="w", text=t(title), font=self.font(15, theme.HEAD), fill=theme.TEXT)
            c.create_text(px(18), px(44), anchor="nw", text=t(text), font=self.font(13), fill=theme.DIM, width=px(352))
            c.grid(row=i // 2, column=i % 2, padx=(0, px(12)), pady=(0, px(12)))
        self.button(page, t("Open the full guide"), self.app.open_guide, width=200).pack(anchor="w", pady=(px(6), 0))
        return page

    # --- page: settings ---
    def _page_impostazioni(self):
        from .app import version_string
        page = self.tk.Frame(self.body, bg=theme.BG)
        self.heading(page, t("Settings"), t("Every choice applies at once."))
        self.choices = []
        cfg = self.app.cfg
        self._choice(page, t("Language"), t("The language of the whole program."), (("en", "English"), ("it", "Italiano")),
                     lambda: cfg.language, "language")
        self._choice(page, t("Hand"), t("The hand that makes the gestures."), (("right", t("Right")), ("left", t("Left")), ("any", t("Both"))),
                     lambda: self.app.profile.hand, "hand")
        self._choice(page, "Webcam", t("If you have more than one, try another number."), ((0, "1"), (1, "2"), (2, "3")),
                     lambda: cfg.camera_index, "camera_index")
        self._choice(page, t("On-screen panel"), t("Bottom right: state, gesture and last action."),
                     ((True, t("Shown")), (False, t("Hidden"))), lambda: cfg.show_dot, "show_dot")
        self._row(page, t("Shortcuts"), t("Change them in the file config.json."),
                  lambda box: self.label(box, f"{pretty_hotkey(cfg.hotkey)}   {t('on and off')}\n"
                                              f"{pretty_hotkey(cfg.pause_hotkey)}   {t('pause')}", 14, bg=theme.PANEL))
        self._row(page, "Privacy", t("Webcam images are never saved."),
                  lambda box: self.label(box, t("Network connections blocked"), 14, theme.GREEN, bg=theme.PANEL))
        self.label(page, f"GestureScroll {version_string()}", 12, theme.DIM).pack(anchor="w", pady=(self.px(8), 0))
        return page

    def _row(self, page, title, text, make):
        px, tk = self.px, self.tk
        w, h = px(786), px(78)
        c = tk.Canvas(page, width=w, height=h, bg=theme.BG, highlightthickness=0)
        c.pack(anchor="w", pady=(0, px(10)))
        c.create_image(0, 0, anchor="nw", image=self.img(theme.rounded, w, h, px(14), theme.PANEL))
        c.create_text(px(20), px(28), anchor="w", text=title, font=self.font(16, theme.HEAD), fill=theme.TEXT)
        c.create_text(px(20), px(52), anchor="w", text=text, font=self.font(13), fill=theme.DIM)
        c.create_window(w - px(20), h // 2, anchor="e", window=make(c))

    def _choice(self, page, title, text, options, current, key):
        """A row of buttons, one of them chosen."""
        def make(box):
            f = self.tk.Frame(box, bg=theme.PANEL)
            buttons = []

            def sync():
                now = current()
                for value, b in buttons:
                    b.paint(new_kind="main" if value == now else "quiet")

            def pick(value):
                if value != current():
                    def apply():
                        self.app.change_setting(key, value)
                        self.win.commands.put(("rebuild" if key == "language" else "sync", None))
                    self.background(apply)
            for value, name in options:
                b = self.button(f, name, lambda v=value: pick(v), width=62 if len(name) < 3 else 104, bg=theme.PANEL)
                b.pack(side="left", padx=(self.px(8), 0))
                buttons.append((value, b))
            self.choices.append(sync)
            return f
        self._row(page, title, text, make)

    def sync_choices(self):
        for c in self.cards.values():
            c.paint()
        for sync in self.choices:
            sync()

    # --- the clock ---
    def tick(self):
        delay = 60
        try:
            while True:
                try:
                    name, arg = self.win.commands.get_nowait()
                except queue.Empty:
                    break
                if name == "quit":
                    if self.run is not None:
                        self.run.rec.stop.set()
                    self.root.destroy()
                    return
                if name == "open":
                    self.show(arg)
                    self.root.deiconify()
                    self.dress()
                    self.root.lift()
                    self.root.focus_force()
                elif name == "hide":
                    self.hide()
                elif name == "rebuild":
                    self.rebuild()
                elif name == "sync":
                    self.sync_choices()
            self.update_calibration()        # goes on even if the window is hidden
            if self.win.visible:
                state = "calibrating" if self.app.calibrating else self.app.state
                if state != self.last_state and not self.busy:
                    self.show_state(state)
                if self.shown_page == "vivo" and self.root.state() != "iconic":
                    self.update_live(state)
            else:
                delay = 200
        except Exception:
            log.exception("errore nella finestra")
            delay = 500
        self.root.after(delay, self.tick)

    def show_state(self, state):
        self.last_state = state
        self.nav.itemconfigure(self.nav_dot, fill=theme.STATE_COLOR[state])
        self.nav.itemconfigure(self.nav_state, text=t(STATE_NAME[state]))
        self.nav.itemconfigure(self.nav_icon, image=self.img(theme.app_icon, self.px(34)))
        on = state not in ("off", "calibrating")
        self.power.paint(t("Turn off") if on else t("Turn on"), "quiet" if on else "main")
        self.pause.paint(t("Resume") if state == "paused" else t("Pause"), "main" if state == "paused" else "quiet" if on else "off")
        self.sync_choices()

    def set_icon(self):
        """Our icon on this window, not only as Tk's default: the taskbar showed Tk's feather."""
        try:
            if sys.platform == "win32":
                ico = str(theme.ASSETS / "icon.ico")
                self.root.iconbitmap(ico)
                self.root.update_idletasks()
                # Tk hands out one small size for everything, blurred in the taskbar: give both sizes
                u = ctypes.WinDLL("user32")
                ptr = ctypes.c_void_p
                u.GetParent.restype, u.GetParent.argtypes = ptr, [ptr]
                u.LoadImageW.restype = ptr
                u.LoadImageW.argtypes = [ptr, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
                u.SendMessageW.argtypes = [ptr, ctypes.c_uint, ptr, ptr]
                hwnd = u.GetParent(self.root.winfo_id())
                for which, size in ((1, 64), (0, self.px(16))):              # ICON_BIG, ICON_SMALL
                    handle = u.LoadImageW(None, ico, 1, size, size, 0x10)    # IMAGE_ICON, LR_LOADFROMFILE
                    if handle:
                        u.SendMessageW(hwnd, 0x80, which, handle)            # WM_SETICON
            else:
                self.root.iconphoto(False, self.img(theme.app_icon, 64), self.img(theme.app_icon, 20))
        except self.tk.TclError:
            log.warning("icona della finestra non caricata", exc_info=True)

    def dress(self):
        """Title bar in the window's colour (Windows 11; ignored elsewhere)."""
        if self.icon_state or sys.platform != "win32":
            return
        self.icon_state = True
        self.root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
        r, g, b = (int(theme.PANEL[i:i + 2], 16) for i in (1, 3, 5))
        for attr, value in ((20, 1), (35, r | g << 8 | b << 16)):   # dark mode, caption colour
            v = ctypes.c_int(value)
            try:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(v), 4)
            except OSError:
                pass


def pretty_hotkey(spec):
    return "+".join(p.strip().capitalize() for p in spec.split("+"))
