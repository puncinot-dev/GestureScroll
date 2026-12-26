"""Guided recording of the user's real movements: saves only the 21 hand points per frame (no images).

Sets: lettura, gesti, pollice (test-bench recordings) and calibrazione (the personal
calibration, run by calibration.py with the same window, cues and camera thread).

The recordings become a test bench: gestures are tuned and checked against them
without asking the user to repeat the movements.
"""
import json
import threading
import time
from datetime import datetime
from pathlib import Path

from . import offline
from .config import load_config
from .tracker import CameraError, HandTracker

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "recordings"

# (name, instruction, duration_s, cue_every_s or None, n_cues)
STEPS = [
    ("riposo", "Mano in posa da lettura: anulare e mignolo piegati,\nindice e medio uniti. Tienila FERMA.", 8, None, 0),
    ("richiamo_calmo", "Richiamo CALMO con indice e medio\nogni volta che compare ORA.", 12, 2.2, 5),
    ("dita_su_ferme", "Indice e medio ALZATI e FERMI.\nNon fare nessun gesto.", 8, None, 0),
    ("pugno", "Chiudi il PUGNO quando compare ORA,\ntienilo un secondo, poi riapri.", 14, 3.0, 4),
    ("pugno_tenuto", "Al primo ORA chiudi il PUGNO\ne tienilo chiuso fino alla fine.", 6, 1.0, 1),
    ("richiamo_veloce", "Richiamo VELOCE ogni volta che compare ORA.", 9, 1.6, 5),
    ("gesti_liberi", "Muovi la mano come mentre leggi: grattati, prendi il bicchiere,\ngesticola. NIENTE richiami e NIENTE pugni.", 12, None, 0),
    ("fuori_dentro", "Togli la mano dall'inquadratura e rimettila,\nun paio di volte, con calma.", 8, None, 0),
]
# Second session (2026-12-13): the touchpad-style gestures, plus the movements that must NOT trigger them.
STEPS_GESTI = [
    ("riposo", "Mano destra in posa da lettura, FERMA.", 8, None, 0),
    ("dita_su_tenute", "Al primo ORA alza indice e medio\ne tienili su fino alla fine.", 8, 1.0, 1),
    ("pugno_tenuto", "Al primo ORA chiudi il PUGNO\ne tienilo chiuso fino alla fine.", 8, 1.0, 1),
    ("mano_aperta_ferma", "A ogni ORA apri la mano destra verso lo schermo\ne tienila FERMA finché non ricompare ORA.", 12, 5.0, 2),
    ("colpo_destra", "A ogni ORA: mano aperta, un colpo deciso verso DESTRA,\npoi torna con calma.", 15, 3.0, 4),
    ("colpo_sinistra", "A ogni ORA: mano aperta, un colpo deciso verso SINISTRA,\npoi torna con calma.", 15, 3.0, 4),
    ("colpo_su", "A ogni ORA: mano aperta, un colpo deciso verso l'ALTO,\npoi torna con calma.", 15, 3.0, 4),
    ("colpo_giu", "A ogni ORA: mano aperta, un colpo deciso verso il BASSO,\npoi torna con calma.", 15, 3.0, 4),
    ("pollice_su", "Al primo ORA fai POLLICE SU (like)\ne tienilo fino alla fine.", 8, 1.0, 1),
    ("pollice_giu", "Al primo ORA fai POLLICE GIÙ\ne tienilo fino alla fine.", 8, 1.0, 1),
    ("due_mani_T", "A ogni ORA fai una T con le due mani (time-out),\ntienila un secondo, poi abbassa.", 12, 4.0, 3),
    ("zoom_allarga", "A ogni ORA: pizzico pollice-indice con TUTTE E DUE le mani,\nvicine, poi ALLONTANALE. Poi abbassa.", 15, 5.0, 3),
    ("zoom_stringi", "A ogni ORA: pizzico con tutte e due le mani,\nlontane, poi AVVICINALE. Poi abbassa.", 15, 5.0, 3),
    ("abbassa_mano", "A ogni ORA abbassa la mano in modo NATURALE, come per riposarla,\npoi rimettila su con calma. (NON è un gesto)", 12, 4.0, 3),
    ("lettura_naturale", "Fai finta di leggere: aggiusta la posizione, gratta il naso,\nprendi il telefono. NIENTE gesti.", 20, None, 0),
    ("mani_vicino_viso", "Appoggia il mento sulla mano, toccati il viso,\nsistemati i capelli. NIENTE gesti.", 15, None, 0),
]
# Thumb up / down from the front and in profile (about 1 minute).
STEPS_POLLICE = [
    ("pollice_su_fronte", "Al primo ORA: POLLICE SU con la mano rivolta verso lo schermo.\nTienilo fino alla fine.", 6, 1.0, 1),
    ("pollice_su_profilo", "Al primo ORA: POLLICE SU con la mano DI PROFILO,\ncome ti viene naturale. Tienilo.", 6, 1.0, 1),
    ("pollice_giu_fronte", "Al primo ORA: POLLICE GIÙ verso lo schermo. Tienilo.", 6, 1.0, 1),
    ("pollice_giu_profilo", "Al primo ORA: POLLICE GIÙ DI PROFILO. Tienilo.", 6, 1.0, 1),
    ("pugno", "Al primo ORA chiudi il PUGNO (pollice chiuso). Tienilo.", 6, 1.0, 1),
    ("lettura_naturale", "Mano come quando leggi, muovila con naturalezza.\nNIENTE gesti.", 10, None, 0),
]
# Personal calibration (calibration.py, started only from the page "Calibrate" of the
# window): about 4 minutes with the pauses (calibration.PAUSE_S). English, translated when shown.
# The names are the calibration roles (calibration.ROLES).
STEPS_CALIBRAZIONE = [
    ("lettura", "Hold your hand the way you do when reading.\nMove it naturally, but make NO gestures.", 20, None, 0),
    ("pugno_1", "At the first NOW make a FIST (thumb tucked in)\nand hold it until the end.", 6, 1.0, 1),
    ("pugno_2", "Again: at the first NOW make a FIST\nand hold it until the end.", 6, 1.0, 1),
    ("due_dita_fronte", "At the first NOW raise INDEX and MIDDLE finger towards the screen\nand keep them up until the end.", 6, 1.0, 1),
    ("due_dita_inclinate", "At the first NOW raise INDEX and MIDDLE finger with the hand slightly TILTED,\nas it feels comfortable. Keep them up.", 6, 1.0, 1),
    ("richiamo", "Beckon SLOWLY with index and middle finger\nevery time NOW appears.", 13, 2.2, 5),
    ("pollice_su_fronte", "At the first NOW: THUMB UP with the hand facing the screen.\nHold it until the end.", 6, 1.0, 1),
    ("pollice_su_profilo", "At the first NOW: THUMB UP with the hand SIDEWAYS,\nas it comes naturally. Hold it.", 6, 1.0, 1),
    ("pollice_giu_fronte", "At the first NOW: THUMB DOWN facing the screen.\nHold it until the end.", 6, 1.0, 1),
    ("pollice_giu_profilo", "At the first NOW: THUMB DOWN SIDEWAYS.\nHold it until the end.", 6, 1.0, 1),
    ("colpo_destra", "At every NOW: open hand, one firm swipe to the RIGHT,\nthen come back slowly.", 11, 3.0, 3),
    ("colpo_sinistra", "At every NOW: open hand, one firm swipe to the LEFT,\nthen come back slowly.", 11, 3.0, 3),
    ("mani_T", "At every NOW make a T with both hands (time-out),\nhold it for a second, then lower them.", 10, 4.0, 2),
    ("pizzico", "At every NOW, with ONE hand: thumb and index together, then SPREAD them.\nThe other three fingers stay straight.", 11, 3.0, 3),
    ("lettura_libera", "Pretend to read: scratch, take your glass,\nget comfortable. NO gestures.", 25, None, 0),
]
SETS = {"lettura": STEPS, "gesti": STEPS_GESTI, "pollice": STEPS_POLLICE, "calibrazione": STEPS_CALIBRAZIONE}
PAUSE_S = 4
CUE_SHOW_S = 0.6


FORMAT_VERSION = 3


def _r(v, nd=4):
    return round(float(v), nd)


def frame_entry(t, hands):
    """One recorded frame: [t_capture, [{label, score, lm, world, track_id}]]."""
    return [_r(t), [{"label": h.label, "score": _r(h.score, 3),
                     "lm": [[_r(v) for v in p] for p in h.lm],
                     "world": None if h.world is None else [[_r(v, 5) for v in p] for p in h.world],
                     "track_id": int(h.track_id)} for h in hands]]


def segment_presence(frames, segment, hand="right"):
    """Share of the segment's frames in which the wanted hand was seen."""
    inside = [hs for t, hs in frames if segment["start"] <= t < segment["end"]]
    if not inside:
        return 0.0
    want = hand.lower()
    seen = sum(1 for hs in inside if any(want == "any" or h["label"].lower() == want for h in hs))
    return round(seen / len(inside), 3)


def recording_dict(frames, segments, camera=None, hand="right"):
    """The JSON v3 recording: v2 plus world landmarks, track ids, fps, camera backend and
    per-segment presence. replay.py still reads v2 files (no world, no fps)."""
    camera = dict(camera or {})
    ts = [f[0] for f in frames]
    fps = (len(ts) - 1) / (ts[-1] - ts[0]) if len(ts) > 1 and ts[-1] > ts[0] else 0.0
    segs = [dict(s, presence=segment_presence(frames, s, hand)) for s in segments]
    return {"created": datetime.now().isoformat(timespec="seconds"),
            "points": "mediapipe hand landmarks, mirrored, normalized; all hands, label = the person's real hand; "
                      "world = metric world landmarks; t = capture time",
            "version": FORMAT_VERSION, "fps": round(fps, 2), "backend": str(camera.get("backend", "?")),
            "camera": {k: (list(v) if isinstance(v, tuple) else v) for k, v in camera.items()},
            "hand": hand, "segments": segs, "frames": frames}


def wanted_hand(cfg_hand="right"):
    """The hand to record and calibrate: the profile's once data/profile.json exists (as the app
    does), otherwise config.json's."""
    from .profile import PROFILE_PATH, load_profile
    return load_profile().hand if PROFILE_PATH.exists() else (cfg_hand or "right")


def make_window(title_text, height=360):
    """The recorder's dark window: (root, title, text, cue, status) labels, packed top to bottom."""
    import tkinter as tk
    from . import theme

    theme.load_fonts()
    root = tk.Tk()
    root.title(title_text)
    root.attributes("-topmost", True)
    root.geometry(f"760x{height}+60+60")
    root.configure(bg="#111")
    title = tk.Label(root, font=(theme.HEAD, 20), fg="white", bg="#111")
    text = tk.Label(root, font=(theme.BODY, 15), fg="#ddd", bg="#111", justify="center")
    cue = tk.Label(root, font=(theme.HEAD, 54), fg="#2ecc71", bg="#111")
    status = tk.Label(root, font=(theme.BODY, 11), fg="#888", bg="#111")
    for w in (title, text, cue, status):
        w.pack(pady=6)
    return root, title, text, cue, status


class Recorder:
    def __init__(self, set_name="lettura", steps=None, hand=None):
        if steps is None and set_name not in SETS:
            raise KeyError(f"set di registrazione sconosciuto: {set_name}")
        self.set_name, self.steps = set_name, (steps if steps is not None else SETS[set_name])
        self.cfg = load_config(ROOT / "config.json")
        self.hand = hand or self.cfg.hand
        self.frames, self.segments = [], []
        self.stop = threading.Event()
        self.error = None
        self.last_hand = False
        self.last_wrist = None      # (t_capture, wrist y) of the wanted hand in the latest frame
        self.live = None            # (image, hands) of the latest frame, for the window only: never saved
        self.ready = threading.Event()
        self.camera = {}

    def capture(self):
        tracker = HandTracker(self.cfg, ROOT / "models" / "hand_landmarker.task")
        try:
            tracker.open()
            self.camera = dict(tracker.info)
            self.ready.set()
            while not self.stop.is_set():
                hands, frame, t_cap = tracker.read_all()
                mine = [h for h in hands if self.hand == "any" or h.label.lower() == self.hand.lower()]
                self.last_hand = bool(mine)
                if mine:
                    self.last_wrist = (t_cap, float(max(mine, key=lambda h: h.score).lm[0][1]))
                self.live = (frame, hands)
                self.frames.append(frame_entry(t_cap, hands))
        except CameraError as e:
            self.error = str(e)
        finally:
            tracker.close()

    def save(self, suffix=None, out=None):
        out = Path(out or OUT)
        out.mkdir(parents=True, exist_ok=True)
        if suffix is None:
            suffix = "" if self.steps is STEPS else f"_{self.set_name}"
        path = out / f"{datetime.now():%Y-%m-%d_%H%M}{suffix}.json"
        path.write_text(json.dumps(recording_dict(list(self.frames), self.segments, self.camera, self.hand)),
                        encoding="utf-8")
        return path

    def run(self):
        root, title, text, cue, status = make_window("GestureScroll - registrazione movimenti")

        threading.Thread(target=self.capture, daemon=True).start()
        plan, t = [], 0.0  # schedule relative to start
        for name, instr, dur, every, n in self.steps:
            plan.append(("pause", name, instr, t, t + PAUSE_S, []))
            t += PAUSE_S
            cues = [t + 1.0 + every * k for k in range(n)] if every else []
            plan.append(("step", name, instr, t, t + dur, cues))
            t += dur
        total = t
        start = None
        recorded_steps = set()

        def tick():
            nonlocal start
            if start is None and not self.error:
                if not self.ready.is_set():
                    title.config(text="Accendo la webcam...")
                    root.after(100, tick)
                    return
                start = time.monotonic()
            if self.error:
                title.config(text="Webcam non disponibile")
                text.config(text=self.error + "\nSpegni GestureScroll (Ctrl+Alt+S) e riapri questa finestra.")
                return
            now = time.monotonic() - start
            if now >= total:
                self.stop.set()
                time.sleep(0.2)
                path = self.save()
                title.config(text="Finito, grazie!")
                text.config(text=f"Salvato: {path.name}\n{len(self.frames)} fotogrammi, solo punti della mano.\nPuoi chiudere la finestra.")
                cue.config(text="")
                status.config(text="")
                return
            for kind, name, instr, a, b, cues in plan:
                if a <= now < b:
                    if kind == "pause":
                        title.config(text=f"Prossimo: {name.replace('_', ' ')}")
                        text.config(text=instr)
                        cue.config(text=f"{int(b - now) + 1}", fg="#888")
                    else:
                        if name not in recorded_steps:
                            recorded_steps.add(name)
                            self.segments.append({"name": name, "start": round(start + a, 4), "end": round(start + b, 4),
                                                  "cues": [round(start + c, 4) for c in cues]})
                        title.config(text=name.replace("_", " ").upper())
                        text.config(text=instr)
                        showing = any(c <= now < c + CUE_SHOW_S for c in cues)
                        cue.config(text="ORA!" if showing else "", fg="#2ecc71")
                    break
            status.config(text=f"{'mano vista' if self.last_hand else 'mano NON vista'}  |  "
                               f"{int(total - now)} s alla fine")
            root.after(50, tick)

        root.protocol("WM_DELETE_WINDOW", lambda: (self.stop.set(), root.destroy()))
        root.after(50, tick)
        root.mainloop()
        self.stop.set()


def main(argv=None):
    """Registra.pyw [--set lettura|gesti|pollice]: test-bench recordings, a tool for development.
    The personal calibration lives in the GestureScroll window (page "Calibra")."""
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    offline.install()
    set_name = argv[argv.index("--set") + 1] if "--set" in argv and argv.index("--set") + 1 < len(argv) else "lettura"
    if set_name == "calibrazione":
        _error_box("Calibration is now inside GestureScroll: open it and choose Calibrate.")
        return
    if set_name not in SETS:
        _error_box(f"Set di registrazione sconosciuto: {set_name}\nSet disponibili: {', '.join(SETS)}")
        return
    Recorder(set_name).run()


def _error_box(msg):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, "GestureScroll", 0x10)
    except (AttributeError, OSError):
        print(msg)


if __name__ == "__main__":
    main()
