"""Webcam + MediaPipe HandLandmarker: every visible hand's 21 points per frame. Frames never leave memory.

HandTracker.read_all() returns (hands, frame, t_capture):
- hands: [RawHand] with label (the person's real hand), handedness score, normalised image
  landmarks, metric world landmarks and a position-continuity track id;
- frame: the analysed BGR frame (mirrored, cropped to 16:9, 640x360);
- t_capture: time.monotonic() when the grabber received the frame. It is the timestamp given
  to MediaPipe and the one every later stage must use (it excludes the inference delay).
"""
from __future__ import annotations

import logging
import math
import threading
import time
from pathlib import Path

from . import i18n
from .types import RawHand

log = logging.getLogger("gesturescroll.tracker")

# Later mediapipe releases send usage telemetry to Google with no opt-out:
# only this version, checked to contain no telemetry client, is allowed to run.
PINNED_MEDIAPIPE = "0.10.21"
ASPECT = 16 / 9


class CameraError(Exception):
    pass


def _installed_mediapipe_version():
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("mediapipe")
    except PackageNotFoundError:
        return None


DARK_MEAN, TARGET_MEAN = 90.0, 120.0


def brighten(frame):
    """Gamma-lift dark frames so the hand model still finds the hand; bright frames are returned as is."""
    import numpy as np

    mean = float(frame.mean())
    if mean >= DARK_MEAN or mean <= 1:
        return frame
    gamma = np.log(TARGET_MEAN / 255.0) / np.log(mean / 255.0)
    lut = (np.linspace(0, 1, 256) ** gamma * 255).clip(0, 255).astype(np.uint8)
    return lut[frame]


def crop_16_9(frame):
    """The centre of the frame with a 16:9 shape (never stretched): a 4:3 or other mode would
    otherwise distort every angle and the palm detector."""
    h, w = frame.shape[:2]
    if h <= 0 or w <= 0:
        return frame
    if abs(w / h - ASPECT) < 0.01:
        return frame
    if w / h > ASPECT:                       # too wide: crop the sides
        nw = int(round(h * ASPECT))
        x0 = (w - nw) // 2
        return frame[:, x0:x0 + nw]
    nh = int(round(w / ASPECT))              # too tall: crop top and bottom
    y0 = (h - nh) // 2
    return frame[y0:y0 + nh, :]


_REAL_HAND = {"Left": "Right", "Right": "Left"}


def _hand_parts(h):
    """(label, score, lm) of a RawHand or of an old-style (label, score, lm) tuple."""
    if isinstance(h, RawHand):
        return h.label, h.score, h.lm
    return h[0], h[1], h[2]


def select_hand(hands, wanted: str):
    """hands: [RawHand] or [(label, score, landmarks)]. The wanted hand's landmarks or None."""
    if not hands:
        return None
    parts = [_hand_parts(h) for h in hands]
    if wanted == "any":
        return max(parts, key=lambda h: h[1])[2]
    match = [h for h in parts if h[0].lower() == wanted.lower()]
    return max(match, key=lambda h: h[1])[2] if match else None


# --- position continuity ------------------------------------------------------------------

def hand_geometry(lm, aspect=ASPECT):
    """(centre (x*A, y) of the knuckles 5/9/13/17, knuckle-row width |5-17| in the same units)."""
    pts = [lm[i] for i in (5, 9, 13, 17)]
    cx = sum(p[0] for p in pts) / 4.0 * aspect
    cy = sum(p[1] for p in pts) / 4.0
    a, b = lm[5], lm[17]
    za, zb = (a[2] if len(a) > 2 else 0.0), (b[2] if len(b) > 2 else 0.0)
    width = math.sqrt(((a[0] - b[0]) * aspect) ** 2 + (a[1] - b[1]) ** 2 + ((za - zb) * aspect) ** 2)
    return (cx, cy), max(width, 1e-6)


class HandIdentity:
    """Gives each hand a track id by position, smooths short handedness flips and drops
    duplicate detections of the same hand.

    - track: the nearest previous hand whose centre is within `match_widths` widths;
      a track unseen for longer than `keep_s` is forgotten;
    - a label that differs from the track's label for less than `flip_s` keeps the track's label;
    - two detections whose centres are closer than `dup_widths` widths are one hand: the larger
      one (knuckle width) is kept.
    """

    def __init__(self, match_widths=1.5, flip_s=0.3, dup_widths=0.6, keep_s=0.3):
        self.match_widths, self.flip_s, self.dup_widths, self.keep_s = match_widths, flip_s, dup_widths, keep_s
        self.tracks = {}   # id -> dict(center, width, label, flip_label, flip_since, seen)
        self._next = 1

    def reset(self):
        self.tracks.clear()

    def update(self, hands: list, t: float) -> list:
        geo = [hand_geometry(h.lm) for h in hands]
        # duplicates: keep the larger detection of any close pair
        kept = []
        for i in sorted(range(len(hands)), key=lambda i: -geo[i][1]):
            (cx, cy), w = geo[i]
            if any(math.hypot(cx - geo[j][0][0], cy - geo[j][0][1]) < self.dup_widths * max(w, geo[j][1])
                   for j in kept):
                continue
            kept.append(i)
        kept.sort()

        for tid in [k for k, tr in self.tracks.items() if t - tr["seen"] > self.keep_s]:
            del self.tracks[tid]

        # greedy nearest matching, shortest distance first
        pairs = []
        for i in kept:
            (cx, cy), w = geo[i]
            for tid, tr in self.tracks.items():
                d = math.hypot(cx - tr["center"][0], cy - tr["center"][1])
                if d <= self.match_widths * max(w, tr["width"]):
                    pairs.append((d, i, tid))
        pairs.sort()
        assigned, used = {}, set()
        for _, i, tid in pairs:
            if i not in assigned and tid not in used:
                assigned[i] = tid
                used.add(tid)

        out = []
        for i in kept:
            h = hands[i]
            center, width = geo[i]
            tid = assigned.get(i)
            if tid is None:
                tid, self._next = self._next, self._next + 1
                self.tracks[tid] = dict(center=center, width=width, label=h.label, flip_label=None,
                                        flip_since=t, seen=t)
            tr = self.tracks[tid]
            label = h.label
            if label != tr["label"]:
                if tr["flip_label"] != label:
                    tr["flip_label"], tr["flip_since"] = label, t
                if t - tr["flip_since"] >= self.flip_s:
                    tr["label"], tr["flip_label"] = label, None
                else:
                    label = tr["label"]
            else:
                tr["flip_label"] = None
            tr.update(center=center, width=width, seen=t)
            out.append(RawHand(label=label, score=h.score, lm=h.lm, world=h.world, track_id=tid))
        return out


# --- webcam reader thread ----------------------------------------------------------------

class _Grabber:
    """Reads the webcam on its own thread, so waiting for the camera overlaps with hand
    detection instead of adding to it (2026-12-13: 21 -> ~30 fps).

    Each frame is stamped with its capture time. A failed read is not fatal: the camera is
    reported dead only after `dead_after_s` of consecutive failures (MSMF hiccups, another app
    briefly opening the camera). stop() joins the thread before the capture may be released;
    if the thread is stuck inside cap.read(), it releases the capture itself when it returns.
    """

    def __init__(self, cap, dead_after_s=1.5, clock=time.monotonic, retry_sleep=0.05):
        self.cap, self.clock, self.dead_after_s, self.retry_sleep = cap, clock, dead_after_s, retry_sleep
        self.frame, self.t, self.seq = None, 0.0, 0
        self.dead = False
        self.fail_since = None
        self.release_on_exit = False
        self.cond = threading.Condition()
        self.running = True
        self.thread = threading.Thread(target=self._loop, name="webcam", daemon=True)
        self.thread.start()

    def _loop(self):
        try:
            while self.running:
                try:
                    ok, frame = self.cap.read()
                except Exception:  # a driver exception counts as a failed read
                    log.exception("lettura webcam fallita")
                    ok, frame = False, None
                now = self.clock()
                with self.cond:
                    if ok and frame is not None:
                        self.frame, self.t, self.seq = frame, now, self.seq + 1
                        self.fail_since, self.dead = None, False
                    else:
                        ok = False
                        if self.fail_since is None:
                            self.fail_since = now
                        if now - self.fail_since >= self.dead_after_s and not self.dead:
                            self.dead = True
                            log.warning("la webcam non risponde da %.1f s", now - self.fail_since)
                    self.cond.notify_all()
                if not ok and self.running:
                    time.sleep(self.retry_sleep)
        finally:
            if self.release_on_exit:
                try:
                    self.cap.release()
                except Exception:
                    pass

    def read(self, last_seq, timeout=2.0):
        """The newest frame after last_seq: (ok, frame, seq, t_capture). ok is False only when
        the camera is dead or no new frame arrived within `timeout`."""
        with self.cond:
            if not self.cond.wait_for(lambda: self.seq > last_seq or self.dead, timeout):
                return False, None, last_seq, 0.0
            if self.seq > last_seq:
                return True, self.frame, self.seq, self.t
            return False, None, last_seq, 0.0

    def stop(self, join_s=3.0) -> bool:
        """Stops the thread. True if it has exited (the capture may then be released);
        False if it is still blocked in cap.read() (it will release the capture itself)."""
        self.running = False
        with self.cond:
            self.cond.notify_all()
        self.thread.join(join_s)
        if self.thread.is_alive():
            self.release_on_exit = True
            log.warning("il thread della webcam non si ferma: rilascio la webcam quando esce")
            return False
        return True


def _fourcc_text(value):
    """'MJPG' for a real FOURCC; Media Foundation reports its output format as a small number
    instead (22 = 32-bit RGB, measured 2026-12-14), which is shown as 'codice 22'."""
    try:
        v = int(value)
    except (TypeError, ValueError):
        return "?"
    text = "".join(chr((v >> (8 * i)) & 0xFF) for i in range(4)).rstrip("\x00")
    if text and all(32 <= ord(c) < 127 for c in text) and len(text) == 4:
        return text
    return f"codice {v}" if v else "?"


class HandTracker:
    # Full 16:9 field of view (640x480 cropped the sides, where the hand often is);
    # MJPG keeps ~15 fps on this webcam, 1280x720 raw fell to 10 fps.
    WIDTH, HEIGHT = 640, 360
    ANALYSIS = (640, 360)

    def __init__(self, cfg, model_path: Path):
        self.cfg, self.model_path = cfg, Path(model_path)
        self.cap = self.landmarker = self.grabber = None
        self.faceguard = None
        self._last_ts = 0
        self._seq = 0
        self.identity = HandIdentity()
        self.info = {}

    def open(self):
        installed = _installed_mediapipe_version()  # read from metadata: native code is never loaded if wrong
        if installed != PINNED_MEDIAPIPE:
            raise CameraError(i18n.t("mediapipe {found} is not the version verified offline ({needed}): webcam not started",
                                found=installed, needed=PINNED_MEDIAPIPE))
        import cv2  # heavy imports only when the camera is actually used
        from mediapipe.tasks.python import BaseOptions, vision

        if not self.model_path.exists():
            raise CameraError(i18n.t("Hand model missing: {path}", path=self.model_path))
        # Media Foundation: 30 fps at normal brightness on the development webcam;
        # DirectShow capped it at 15 fps (measured 2026-12-13). DirectShow is the fallback.
        self.cap = cv2.VideoCapture(self.cfg.camera_index, cv2.CAP_MSMF)
        if not self.cap.isOpened():
            self.cap = cv2.VideoCapture(self.cfg.camera_index, cv2.CAP_DSHOW)
        if not self.cap.isOpened():
            self.close()
            raise CameraError(i18n.t("the webcam cannot be opened (another app may be using it)"))
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.WIDTH)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.HEIGHT)
        self.cap.set(cv2.CAP_PROP_FPS, 30)
        if getattr(self.cfg, "fast_camera", False):
            # The webcam gives 30 fps only with a short exposure (auto exposure stays at 15 fps
            # indoors): the image gets ~4x darker, partly made up by gain and brighten().
            # Measured 2026-12-13: exposure -5 + gain 128 -> 30 fps; gain 255 -> 8 fps.
            self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25)
            self.cap.set(cv2.CAP_PROP_EXPOSURE, -5)
            self.cap.set(cv2.CAP_PROP_GAIN, 128)

        ok, first = self.cap.read()
        if not ok or first is None:
            self.close()
            raise CameraError(i18n.t("the webcam gives no images"))
        self.info = self._camera_info(cv2, first)
        log.info("webcam: backend %(backend)s, %(width)dx%(height)d a %(fps).1f fps, fourcc %(fourcc)s, "
                 "esposizione %(exposure)s, guadagno %(gain)s, primo fotogramma %(first_shape)s",
                 self.info)
        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(self.model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=2,  # both hands tracked, so the resting one can't capture the tracker
            min_hand_detection_confidence=self.cfg.detection_confidence,
            min_hand_presence_confidence=self.cfg.detection_confidence,
            min_tracking_confidence=self.cfg.detection_confidence,
        )
        self.landmarker = vision.HandLandmarker.create_from_options(options)
        self.identity.reset()
        self.grabber = _Grabber(self.cap)
        from .faceguard import FaceGuard, haar_detector
        self.faceguard = FaceGuard(haar_detector()) if getattr(self.cfg, "face_guard", False) else None

    def _camera_info(self, cv2, first):
        def prop(p):
            try:
                return self.cap.get(p)
            except Exception:
                return 0.0
        try:
            backend = self.cap.getBackendName()
        except Exception:
            backend = "?"
        return {"backend": backend, "width": int(prop(cv2.CAP_PROP_FRAME_WIDTH) or 0),
                "height": int(prop(cv2.CAP_PROP_FRAME_HEIGHT) or 0), "fps": float(prop(cv2.CAP_PROP_FPS) or 0.0),
                "fourcc": _fourcc_text(prop(cv2.CAP_PROP_FOURCC)), "exposure": prop(cv2.CAP_PROP_EXPOSURE),
                "gain": prop(cv2.CAP_PROP_GAIN), "first_shape": tuple(first.shape)}

    def read(self):
        """Old API: (landmarks of the configured hand or None, frame)."""
        hands, frame, _ = self.read_all()
        return select_hand(hands, self.cfg.hand), frame

    def _grab(self):
        if self.grabber is not None:
            ok, frame, self._seq, t = self.grabber.read(self._seq)
            if not ok:
                raise CameraError(i18n.t("the webcam stopped responding"))
            return frame, t
        ok, frame = self.cap.read()
        if not ok:
            raise CameraError(i18n.t("the webcam stopped responding"))
        return frame, time.monotonic()

    def prepare(self, frame):
        """Raw camera frame -> analysed frame: 16:9 centre crop, 640x360, mirrored, brightened."""
        import cv2

        frame = crop_16_9(frame)
        if (frame.shape[1], frame.shape[0]) != self.ANALYSIS:
            frame = cv2.resize(frame, self.ANALYSIS, interpolation=cv2.INTER_AREA)
        frame = cv2.flip(frame, 1)
        return brighten(frame)

    def read_all(self):
        """(hands: [RawHand], frame, t_capture). See the module docstring."""
        import cv2
        import mediapipe as mp

        frame, t_cap = self._grab()
        frame = self.prepare(frame)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        ts = max(self._last_ts + 1, int(t_cap * 1000))
        self._last_ts = ts
        result = self.landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
        hands = []
        worlds = getattr(result, "hand_world_landmarks", None) or []
        for i, pts in enumerate(result.hand_landmarks):
            cat = result.handedness[i][0] if i < len(result.handedness) and result.handedness[i] else None
            # We mirror the frame, so MediaPipe's label is the opposite of the person's real hand
            # (checked live 2026-12-12: the user's moving right hand came back as "Left").
            label = _REAL_HAND.get(cat.category_name, "?") if cat else "?"
            world = [(p.x, p.y, p.z) for p in worlds[i]] if i < len(worlds) else None
            hands.append(RawHand(label=label, score=cat.score if cat else 0.0,
                                 lm=[(p.x, p.y, p.z) for p in pts], world=world))
        if self.faceguard is not None and hands:
            # the face guard works on (label, score, lm) tuples
            kept = self.faceguard.filter([(h.label, h.score, h.lm) for h in hands], frame, t_cap)
            keep = {id(k[2]) for k in kept}
            hands = [h for h in hands if id(h.lm) in keep]
        hands = self.identity.update(hands, t_cap)
        return hands, frame, t_cap

    def close(self):
        released_by_thread = False
        if self.grabber is not None:
            released_by_thread = not self.grabber.stop()
            self.grabber = None
        if self.landmarker is not None:
            self.landmarker.close()
            self.landmarker = None
        if self.cap is not None:
            if not released_by_thread:
                self.cap.release()
            self.cap = None
