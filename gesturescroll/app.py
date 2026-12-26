"""GestureScroll tray app.

States: SPENTO (off) -> ON <-> PAUSA, and while on "webcam persa" (the engine retries the camera).
- Ctrl+Alt+S (config "hotkey") turns it on and off; Ctrl+Alt+P ("pause_hotkey"), the tray item
  and the T gesture pause and resume. Pausing goes through the arbiter (only pause_toggle passes)
  and stops scrolling and releases Alt at once.
- One window (window.py) holds everything: live webcam view, gestures, calibration, guide and
  settings. Closing it leaves GestureScroll in the tray; the tray menu opens its pages.
- Log: logs/gesturescroll.log, rotating 1 MB x 3, with a start line (version, pid, mediapipe,
  camera, enabled gestures), every action, hold durations and volume counts.
"""
from __future__ import annotations

import ctypes
import dataclasses
import logging
import os
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import offline
from .i18n import set_language, t

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "models" / "hand_landmarker.task"
LOG_FILE = ROOT / "logs" / "gesturescroll.log"
log = logging.getLogger("gesturescroll")

STATE_TITLES = {"on": "on", "paused": "paused", "lost": "webcam lost, retrying",
                "retrying": "webcam lost, retrying", "off": "off"}


# --- logging --------------------------------------------------------------------------------
def setup_logging(log_file: Path = LOG_FILE, level: str = "info") -> logging.Handler:
    """Rotating log file (1 MB x 3) on the root logger; returns the handler."""
    log_file = Path(log_file)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    for h in list(root.handlers):
        if isinstance(h, RotatingFileHandler) and Path(h.baseFilename) == log_file.resolve():
            root.removeHandler(h)
            h.close()
    handler = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.addHandler(handler)
    set_log_level(level)
    return handler


def set_log_level(level: str):
    """'debug' applies to GestureScroll's own loggers only: the root stays at INFO, so other
    libraries' debug chatter (matplotlib, pulled in by mediapipe) stays out of the log."""
    logging.getLogger().setLevel(logging.INFO)
    logging.getLogger("gesturescroll").setLevel(logging.DEBUG if str(level).lower() == "debug" else logging.INFO)


def version_string(root: Path = ROOT) -> str:
    """'v2 <git short hash>' read from .git without running git ('v2' if unavailable)."""
    try:
        git = Path(root) / ".git"
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref:"):
            ref = head[4:].strip()
            p = git / ref
            if p.exists():
                sha = p.read_text(encoding="utf-8").strip()
            else:
                sha = ""
                packed = git / "packed-refs"
                if packed.exists():
                    for line in packed.read_text(encoding="utf-8").splitlines():
                        if line.endswith(" " + ref):
                            sha = line.split()[0]
                            break
        else:
            sha = head
        return f"v2 {sha[:7]}" if sha else "v2"
    except OSError:
        return "v2"


def start_line(cfg, profile, root: Path = ROOT, dry_run: bool = False) -> str:
    try:
        from .tracker import _installed_mediapipe_version
        mp = _installed_mediapipe_version() or "?"
    except Exception:
        mp = "?"
    camera = f"indice {cfg.camera_index}" + (", 30 fps veloce" if cfg.fast_camera else "")
    gestures = ", ".join(profile.enabled_gestures()) or "nessuno"
    return (f"GestureScroll avviato: versione {version_string(root)}, pid {os.getpid()}, mediapipe {mp}, "
            f"webcam {camera}, mano {profile.hand}, profilo {profile.source}, gesti attivi: {gestures}"
            + (", prova a secco (nessuna azione eseguita)" if (profile.dry_run or dry_run) else ""))


def _icon_image(state: str):
    from .theme import app_icon
    return app_icon(64, state)


# --- the app --------------------------------------------------------------------------------
class App:
    def __init__(self, cfg=None, profile=None, executor=None, engine_factory=None, overlay=None,
                 preview=None, root: Path = ROOT, profile_path: Path | None = None, dry_run=False):
        from .config import load_config
        from .diag import ActionLogger, Diagnostics
        from .profile import PROFILE_PATH, load_profile

        self.root = Path(root)
        self.cfg = cfg if cfg is not None else load_config(self.root / "config.json")
        set_language(self.cfg.language)
        self.profile_path = Path(profile_path or PROFILE_PATH)
        self.profile = profile if profile is not None else load_profile(self.profile_path)
        self._reconcile_hand()
        if executor is None:
            from .actions import Executor
            executor = Executor()
        self.executor = executor
        self._apply_speeds()
        self.engine_factory = engine_factory
        self.dry_run = dry_run
        if overlay is None and self.cfg.show_dot:
            from .overlay import Overlay
            overlay = Overlay()
        self.overlay = overlay
        if preview is None:
            from .window import Window
            preview = Window(self)
        self.preview = preview
        self.diag = Diagnostics(debug=self.cfg.log_level == "debug")
        self.action_log = ActionLogger(self.executor.describe_target)
        self.engine = None
        self.calibrating = False
        self._resume_after_calibration = False
        self.lock = threading.RLock()
        self.icon = None
        self.hotkeys = None

    # --- profile ---------------------------------------------------------------------------
    def _reconcile_hand(self):
        """config.json's hand applies until a calibration has recorded one in the profile (a
        profile saved by the "Gesti" menu alone does not take the hand over)."""
        if not str(self.profile.source).startswith("calibration"):
            self.profile.hand = self.cfg.hand
        elif self.profile.hand != self.cfg.hand:
            log.info("mano: uso '%s' della calibrazione (config.json dice '%s')", self.profile.hand, self.cfg.hand)

    def _apply_speeds(self):
        try:
            self.executor.set_speeds(self.profile.param("scroll", "speed_min"),
                                     self.profile.param("scroll", "speed_max"))
        except Exception:
            log.exception("velocità di scorrimento non applicate")

    def set_gesture_enabled(self, name: str, on: bool):
        """Tray checkbox: applied live (the engine shares this Profile) and saved."""
        self.profile.set_enabled(name, on)
        log.info("gesto %s %s", name, "attivato" if on else "disattivato")
        try:
            self.profile.save(self.profile_path)
        except OSError as e:
            log.warning("profilo non salvato: %s", e)
            self._notify(t("The profile cannot be saved ({error}). The change lasts until you quit.", error=e))
        self._refresh()

    def reload_profile(self):
        """Re-reads data/profile.json into the shared Profile object (after a calibration)."""
        from .profile import load_profile

        new = load_profile(self.profile_path)
        for f in dataclasses.fields(new):
            setattr(self.profile, f.name, getattr(new, f.name))
        self._reconcile_hand()
        self._apply_speeds()
        log.info("profilo ricaricato (%s): gesti attivi %s", self.profile.source,
                 ", ".join(self.profile.enabled_gestures()) or "nessuno")

    # --- state -----------------------------------------------------------------------------
    @property
    def running(self):
        return self.engine is not None and self.engine.running

    @property
    def paused(self):
        return self.running and self.engine.paused

    @property
    def state(self):
        if not self.running:
            return "off"
        return self.engine.app_state if self.engine.app_state != "off" else "on"

    def toggle(self, *_):
        log.info("richiesta on/off (ora %s)", STATE_TITLES[self.state])
        with self.lock:
            if not self.running and self.calibrating:
                self._notify(t("The calibration is using the webcam: finish or cancel it first."))
                return
            self._stop() if self.running else self._start()
        self._refresh()

    def _observers(self):
        obs = [self.executor.poll, self.action_log.on_report, self.diag.on_report]
        if self.overlay is not None:
            obs.append(self.overlay.update)
        obs.append(self.preview.on_report)
        return obs

    def _engine_kwargs(self):
        return dict(cfg=self.cfg, profile=self.profile, perform=self.executor.perform,
                    observers=self._observers(), on_state=self._on_state, on_pause=self._on_gesture_pause,
                    on_error=self._notify, on_stopped=self._refresh)

    def _make_engine(self):
        if self.engine_factory is not None:
            return self.engine_factory(**self._engine_kwargs())
        from .engine import Engine
        from .tracker import PINNED_MEDIAPIPE, HandTracker, _installed_mediapipe_version

        if not MODEL.exists():
            raise RuntimeError(t("Hand model missing: {path}", path=MODEL))
        if _installed_mediapipe_version() != PINNED_MEDIAPIPE:
            raise RuntimeError(t("mediapipe {found} is not the version verified offline ({needed}): webcam not started",
                                 found=_installed_mediapipe_version(), needed=PINNED_MEDIAPIPE))
        return Engine(tracker_factory=lambda: HandTracker(self.cfg, MODEL), **self._engine_kwargs())

    def _start(self):
        if self.engine is not None and self.engine._thread is not None and self.engine._thread.is_alive():
            self._notify(t("The webcam is still closing: try again in a few seconds."))
            return
        try:
            self.engine = self._make_engine()
        except Exception as e:
            log.exception("avvio non riuscito")
            self.engine = None
            self._notify(str(e) if isinstance(e, RuntimeError) else t("Start failed: {error}", error=e))
            return
        if self.dry_run:
            self.engine.arbiter.dry_run = True
        self.action_log.flush()
        if self.overlay is not None:
            self.overlay.set_state("on")
            if self.cfg.show_dot:
                self.overlay.show()
        self.engine.start()
        log.info("attivato")

    def _stop(self):
        t0 = time.monotonic()
        if self.engine is not None:
            if not self.engine.stop():
                log.warning("il motore non si è fermato entro 5 s")
        self.executor.stop_all()
        self.action_log.flush()
        if self.overlay is not None:
            self.overlay.set_state("off")
        log.info("disattivato in %.1f s", time.monotonic() - t0)

    def toggle_pause(self, *_):
        with self.lock:
            if not self.running:
                log.info("pausa ignorata: GestureScroll è spento")
                return
            paused = not self.engine.paused
            self.engine.set_paused(paused)   # the overlay follows through on_state ("webcam persa" stays)
            if paused:
                self.executor.stop_all()
        log.info("gesti %s (tasto o menu)", "in pausa" if paused else "ripresi")
        self._refresh()

    def _on_gesture_pause(self, paused):
        if paused:
            self.executor.stop_all()
        log.info("gesti %s (gesto T)", "in pausa" if paused else "ripresi")
        self._refresh()

    def _on_state(self, state):
        if self.overlay is not None and state in ("lost", "retrying", "on", "paused"):
            self.overlay.set_state(state)
        if state in ("lost", "retrying", "off"):
            self.executor.stop_all()
        self._refresh()

    def activate(self):
        """Switch on (never off) and say so: what a double-click on the shortcut means."""
        if not self.running:
            self.toggle()
        self._notify(t("On. {toggle} to turn off, {pause} to pause.",
                       toggle=self.cfg.hotkey.upper(), pause=self.cfg.pause_hotkey.upper()))

    def show_preview(self):
        self.preview.enabled = True
        self.activate()

    def toggle_preview(self, *_):
        """Tray "Show webcam": while off, showing the live view also switches on (the image
        comes from the running camera)."""
        if not self.preview.enabled and not self.running:
            self.show_preview()
            return
        self.preview.enabled = not self.preview.enabled
        self._refresh()

    def open_page(self, page):
        return lambda *_: self.preview.open(page)

    # --- calibration -------------------------------------------------------------------------
    def begin_calibration(self) -> bool:
        """Hands the webcam over to the calibration (only one user at a time): the gestures are
        switched off meanwhile. Called only by the "Start" button of the window."""
        with self.lock:
            if self.calibrating:
                return False
            self._resume_after_calibration = self.running
            if self.running:
                self._stop()
            self.calibrating = True
        log.info("calibrazione avviata")
        self._refresh()
        return True

    def end_calibration(self):
        """The calibration closed the webcam: load the profile (new or not) and, if the gestures
        were on before, switch them back on."""
        with self.lock:
            if not self.calibrating:
                return
            self.calibrating = False
            log.info("calibrazione chiusa")
            try:
                self.reload_profile()
            except Exception:
                log.exception("profilo non ricaricato")
            if self._resume_after_calibration and not self.running:
                self._start()
        self._refresh()

    # --- settings ----------------------------------------------------------------------------
    def change_setting(self, key, value):
        """A choice made in the window: applied at once and written to config.json."""
        from .config import save_setting

        setattr(self.cfg, key, value)
        log.info("impostazione %s: %s", key, value)
        try:
            save_setting(self.root / "config.json", key, value)
            if key == "hand":            # after a calibration the profile's hand is the one in use
                self.profile.hand = value
                if str(self.profile.source).startswith("calibration"):
                    self.profile.save(self.profile_path)
        except (OSError, ValueError) as e:
            log.warning("impostazione non salvata: %s", e)
            self._notify(t("The setting cannot be saved ({error}). It lasts until you quit.", error=e))
        if key == "camera_index":
            with self.lock:
                if self.running:
                    self._stop()
                    self._start()
        elif key == "show_dot":
            self._apply_overlay()
        elif key == "language":
            self._apply_language()
        self._refresh()

    def _apply_language(self):
        """Tray menu and overlay follow at once; the window rebuilds itself."""
        set_language(self.cfg.language)
        if self.icon is not None:
            import pystray
            self.icon.menu = self.build_menu(pystray)
        if self.overlay is not None and self.running:
            self.overlay.set_state(self.state)

    def _apply_overlay(self):
        if self.cfg.show_dot and self.overlay is None:
            from .overlay import Overlay
            self.overlay = Overlay()
            if self.running:
                self.engine.observers.append(self.overlay.update)
        if self.overlay is None:
            return
        if self.cfg.show_dot and self.running:
            self.overlay.set_state(self.state)
            self.overlay.show()
        elif not self.cfg.show_dot:
            self.overlay.hide()

    def open_guide(self, *_):
        guide = self.root / "docs" / ("Guida.md" if self.cfg.language == "it" else "Guide.md")
        if not guide.exists():
            self._notify(t("The guide file is missing."))
            return
        try:
            os.startfile(str(guide))  # noqa: S606 - opens the local file with its default app
        except (OSError, AttributeError) as e:
            log.warning("guida non aperta: %s", e)
            self._notify(t("The guide cannot be opened: {error}", error=e))

    # --- tray --------------------------------------------------------------------------------
    def _notify(self, msg):
        log.info("avviso: %s", msg)
        if self.icon is not None:
            try:
                self.icon.notify(msg, "GestureScroll")
            except Exception:
                log.exception("notifica non mostrata")

    def _refresh(self):
        if self.icon is None:
            return
        state = self.state
        try:
            self.icon.icon = _icon_image(state)
            self.icon.title = f"GestureScroll: {t(STATE_TITLES[state])}"
            self.icon.update_menu()
        except Exception:
            log.exception("icona non aggiornata")

    def quit(self, *_):
        with self.lock:
            self._stop()
        self.executor.close()
        if self.hotkeys is not None:
            self.hotkeys.stop()
        if self.overlay is not None:
            self.overlay.close()
        self.preview.close()
        if self.icon is not None:
            self.icon.stop()

    def _gesture_menu(self, pystray):
        from .gestures import GESTURE_NAMES   # profile key -> English label

        items = []
        for name, label in GESTURE_NAMES.items():
            def action(n=name):
                return lambda: self.set_gesture_enabled(n, not self.profile.enabled(n))

            def checked(n=name):
                return lambda item: self.profile.enabled(n)

            items.append(pystray.MenuItem(t(label), action(), checked=checked()))
        return pystray.Menu(*items)

    def build_menu(self, pystray):
        """The tray menu (built without showing anything, so it can be checked in tests)."""
        hk, phk = self.cfg.hotkey.upper(), self.cfg.pause_hotkey.upper()
        return pystray.Menu(
            pystray.MenuItem(t("Open GestureScroll"), self.open_page(None), default=True),
            pystray.MenuItem(f"{t('Gestures on')}  ({hk})", self.toggle, checked=lambda i: self.running),
            pystray.MenuItem(f"{t('Pause')}  ({phk})", self.toggle_pause, checked=lambda i: self.paused,
                             enabled=lambda i: self.running),
            pystray.MenuItem(t("Show webcam"), self.toggle_preview, checked=lambda i: self.preview.enabled),
            pystray.MenuItem(t("Gestures"), self._gesture_menu(pystray)),
            pystray.MenuItem(t("Calibrate…"), self.open_page("calibra")),
            pystray.MenuItem(t("Guide"), self.open_page("guida")),
            pystray.MenuItem(t("Settings"), self.open_page("impostazioni")),
            pystray.MenuItem(t("Quit"), self.quit),
        )

    def run(self, show_window=False):
        """Blocks until Esci. show_window: open the window too (a start by hand, not with Windows)."""
        import pystray
        from .hotkey import register_hotkeys

        hk, phk = self.cfg.hotkey.upper(), self.cfg.pause_hotkey.upper()
        self.icon = pystray.Icon("GestureScroll", _icon_image("off"), f"GestureScroll: {t(STATE_TITLES['off'])}",
                                 self.build_menu(pystray))

        def setup(icon):
            icon.visible = True
            self.hotkeys, failed = register_hotkeys([(self.cfg.hotkey, self.toggle),
                                                     (self.cfg.pause_hotkey, self.toggle_pause)])
            if failed:
                self._notify(t("Shortcut {keys} not available (already used, or not valid). Use the icon's menu or change it in config.json.",
                               keys=", ".join(s.upper() for s in failed)))
            elif not MODEL.exists():
                self._notify(t("Hand model missing: {path}", path=MODEL))
            else:
                self._notify(t("Ready. {toggle} to turn the gestures on, {pause} to pause.", toggle=hk, pause=phk))

        if show_window:
            self.preview.open(None)
        self.icon.run(setup=setup)


_EVENT = "Local\\GestureScrollActivate"
_PREVIEW_EVENT = "Local\\GestureScrollPreview"


def _single_instance() -> bool:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW(None, False, "Local\\GestureScrollSingleInstance")
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def _signal_running_instance(name=_EVENT):
    """Second launch (e.g. the Desktop shortcut): ask the running copy to switch on (or show the preview)."""
    k32 = ctypes.windll.kernel32
    h = k32.OpenEventW(0x0002, False, name)  # EVENT_MODIFY_STATE
    if h:
        k32.SetEvent(h)
        k32.CloseHandle(h)


def _listen_for_activation(app):
    k32 = ctypes.windll.kernel32
    def activate():
        app.preview.open(None)
        app.activate()

    for name, action in ((_EVENT, activate), (_PREVIEW_EVENT, app.show_preview)):
        h = k32.CreateEventW(None, False, False, name)  # auto-reset

        def loop(h=h, action=action):
            while k32.WaitForSingleObject(h, 0xFFFFFFFF) == 0:
                try:
                    action()
                except Exception:
                    log.exception("attivazione non riuscita")

        threading.Thread(target=loop, name="activate", daemon=True).start()


DRY_RUN_BUSY = ("GestureScroll is already running, and there the gestures act for real: close it (Quit, in the "
                "icon's menu) and then start the dry run again.")


def _message(text):
    """A plain Windows message box (a second launch has no tray icon to notify from)."""
    try:
        ctypes.windll.user32.MessageBoxW(None, text, "GestureScroll", 0x40)  # MB_ICONINFORMATION
    except Exception:
        log.exception("messaggio non mostrato")


def second_launch(argv, signal=None, message=None):
    """Another copy is running. --dry-run must not switch that copy on (it would act for real):
    say so instead. Otherwise ask it to switch on (or to show the preview)."""
    signal = signal or _signal_running_instance
    message = message or _message
    if "--dry-run" in argv:
        log.info("prova a secco non avviata: GestureScroll è già in esecuzione")
        message(t(DRY_RUN_BUSY))
        return
    signal(_PREVIEW_EVENT if "--preview" in argv else _EVENT)


def main():
    offline.install()  # before anything else: this program never talks to the network
    try:   # its own taskbar button and icon, instead of Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GestureScroll")
    except (AttributeError, OSError):
        pass
    setup_logging(LOG_FILE, "info")
    wants_preview = "--preview" in sys.argv
    from .config import load_config
    cfg = load_config(ROOT / "config.json")
    set_language(cfg.language)
    if not _single_instance():
        second_launch(sys.argv)
        return
    try:
        set_log_level(cfg.log_level)
        app = App(cfg=cfg, dry_run="--dry-run" in sys.argv)
        log.info(start_line(cfg, app.profile, dry_run=app.dry_run))
        _listen_for_activation(app)
        if wants_preview:
            threading.Timer(2.0, app.show_preview).start()
        app.run(show_window="--tray" not in sys.argv and not wants_preview)
    except Exception:
        log.exception("crash")
        raise


if __name__ == "__main__":
    sys.exit(main())
