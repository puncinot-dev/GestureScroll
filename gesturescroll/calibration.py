"""Personal calibration: a guided recording that fits data/profile.json to the user's hands.

It runs ONLY when asked (page "Calibra" of the window); the app never starts it by itself. About 4 minutes:

1. framing check: the wrist must stay above y 0.92 for 2 s ("alza un po' la mano");
2. the steps of recorder.STEPS_CALIBRAZIONE (reading, fist x2, two fingers x2, beckon x5,
   thumb up/down front and profile, swipe right x3 and left x3, T x2, pinch-spread x3, free
   reading), each after a pause that shows the next instruction. After each step the share of
   frames with the user's hand seen is checked: below 70% the user can redo it;
3. the recording is saved as JSON v3 (data/recordings/<date>_calib.json);
4. fit_profile() fits the pose thresholds from the feature distributions (midpoint between the
   gesture's p10 and the normal movements' p90, kept inside safe bounds), picks the beckon and
   swipe settings by replaying the recording through the v2 pipeline, and replays it once more
   to give each gesture a card: OK / da rifare / non provato;
5. on "Usa questo profilo" only the gestures that passed are switched on (untested ones keep
   their previous state) and data/profile.json is written, the old one kept as profile.prev.json.

fit_profile() and Session are pure (no window, no camera) and unit-tested.

    .venv/Scripts/python.exe -m gesturescroll.calibration --fit data/recordings/<file>.json [--save]
"""
from __future__ import annotations

import json
import logging
import math
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .i18n import t as tr      # "t" is a time in this module
from .recorder import STEPS_CALIBRAZIONE, segment_presence

log = logging.getLogger("gesturescroll.calibration")

STEPS = STEPS_CALIBRAZIONE
PAUSE_S = 7.0            # between steps: time to read the next instruction and rest the hand
REDO_BELOW = 0.7         # a step with the hand seen less than this can be redone
FRAMING_Y = 0.92         # wrist above this line (normalised y, 1 = bottom edge) ...
FRAMING_S = 2.0          # ... for this long
FRAMING_HELP_S = 30.0    # after this long the framing check offers "Continue anyway"
LIVE_S = 0.3             # a frame older than this does not count as "hand seen now"
CUE_SHOW_S = 0.6
TAIL_S = 0.8             # actions this long after a segment's end still belong to it
VALID = 0.6              # presence needed for a step to count as evidence on the card
VALID_T = 0.5            # the T is read on any hand (the right one is often out of frame)
MIN_N = 8                # fewer frames than this: the threshold keeps its previous value

# Segment name -> calibration role. Calibration names first, then the names of the older
# test-bench recordings (2026-12-12 lettura, 2026-12-13 gesti, pollice), so fit_profile also
# works on them. Unknown names are ignored.
ROLES = {
    # calibration (recorder.STEPS_CALIBRAZIONE)
    "lettura": "neg", "lettura_libera": "neg",
    "pugno_1": "fist", "pugno_2": "fist",
    "due_dita_fronte": "two_up", "due_dita_inclinate": "two_up",
    "richiamo": "beckon",
    "pollice_su_fronte": "thumb_up", "pollice_su_profilo": "thumb_up",
    "pollice_giu_fronte": "thumb_down", "pollice_giu_profilo": "thumb_down",
    "colpo_destra": "swipe_right", "colpo_sinistra": "swipe_left",
    "mani_T": "timeout", "pizzico": "zoom",
    # older recordings
    "riposo": "neg", "gesti_liberi": "neg", "lettura_naturale": "neg", "abbassa_mano": "neg",
    "mani_vicino_viso": "neg",
    "richiamo_calmo": "beckon", "richiamo_veloce": "beckon",
    "dita_su_ferme": "two_up", "dita_su_tenute": "two_up",
    "pugno": "fist", "pugno_tenuto": "fist",
    "pollice_su": "thumb_up", "pollice_giu": "thumb_down",
    "due_mani_T": "timeout", "zoom_allarga": "zoom", "zoom_stringi": "zoom",
}
ROLE_NAMES = {
    "neg": "normal movements", "fist": "fist", "two_up": "two fingers up", "beckon": "beckon",
    "thumb_up": "thumb up", "thumb_down": "thumb down", "swipe_right": "swipe right",
    "swipe_left": "swipe left", "timeout": "T", "zoom": "pinch",
}
# Segment name -> what the window calls the step
STEP_TITLES = {
    "lettura": "Reading", "pugno_1": "Fist", "pugno_2": "Fist, again", "due_dita_fronte": "Two fingers",
    "due_dita_inclinate": "Two fingers, tilted", "richiamo": "Beckon", "pollice_su_fronte": "Thumb up",
    "pollice_su_profilo": "Thumb up, sideways", "pollice_giu_fronte": "Thumb down",
    "pollice_giu_profilo": "Thumb down, sideways", "colpo_destra": "Swipe right",
    "colpo_sinistra": "Swipe left", "mani_T": "T with both hands", "pizzico": "Pinch",
    "lettura_libera": "Free reading",
}


def step_title(name):
    return tr(STEP_TITLES[name]) if name in STEP_TITLES else name.replace("_", " ")


# Pose thresholds fitted from the distributions, with their safe bounds (inside
# profile.POSE_RANGES) and the margin used when there are no negatives to split from.
FIT_BOUNDS = {
    "fist_min_deg": (175.0, 215.0),
    "ext_deg": (45.0, 62.0),       # the user's fast beckons pass through index/middle ~65-70 deg
    "two_up_rp_deg": (100.0, 150.0),
    "thumb_down_dy": (0.1, 0.45),
    "thumb_up_dy": (-0.8, -0.25),
    "timeout_p": (0.85, 0.95),
}
MARGIN = {"fist_min_deg": 10.0, "ext_deg": 5.0, "two_up_rp_deg": 10.0, "thumb_down_dy": 0.05,
          "thumb_up_dy": 0.05, "timeout_p": 0.03}
DIGITS = {"fist_min_deg": 1, "ext_deg": 1, "two_up_rp_deg": 1, "thumb_down_dy": 2, "thumb_up_dy": 2,
          "timeout_p": 3}

# Gesture settings chosen by replaying the recording: (gesture, key) -> candidates.
SEARCH = {
    ("beckon", "beckon_rel_deg"): (15.0, 20.0, 25.0, 30.0, 35.0),
    ("swipe_right", "travel"): (1.8, 2.0, 2.3, 2.6, 3.0),
    ("swipe_left", "travel"): (1.8, 2.0, 2.3, 2.6, 3.0),
}
SEARCH_ROLE = {"beckon": ("beckon", ("glide_down",)), "swipe_right": ("swipe_right", ("app_next",)),
               "swipe_left": ("swipe_left", ("app_prev",))}

RESULT_OK, RESULT_FAIL, RESULT_UNTESTED = "ok", "da rifare", "non provato"
FOUR = ("index", "middle", "ring", "pinky")


# --- data ------------------------------------------------------------------------------------

@dataclass
class Prepared:
    """A recording with every hand's features computed once (the expensive part)."""
    name: str
    hand: str
    segments: list
    frames: list                      # [(t, [HandFeatures])]
    primary: list = field(default_factory=list)   # [HandFeatures | None], primary per frame


def _load(recording):
    if isinstance(recording, dict):
        return recording, str(recording.get("name") or recording.get("created") or "registrazione")
    path = Path(recording)
    return json.loads(path.read_text(encoding="utf-8")), path.name


def prepare(recording, hand=None, model=True, default_hand="right") -> Prepared:
    """recording: a parsed JSON recording (dict) or a path. hand: the primary hand (default:
    the recording's own, else default_hand)."""
    from . import features
    from .tracker import HandIdentity
    from .types import RawHand

    data, name = _load(recording)
    hand = (hand or data.get("hand") or default_hand or "right").lower()
    raw_frames = []
    for t, hands in data["frames"]:
        raw_frames.append((float(t), [RawHand(label=h["label"], score=float(h.get("score", 0.0)),
                                              lm=[tuple(p) for p in h["lm"]],
                                              world=[tuple(p) for p in h["world"]] if h.get("world") else None,
                                              track_id=int(h.get("track_id", 0)))
                                      for h in hands]))
    # recordings made before the tracker's identity layer have no track ids: apply it as live
    identity = HandIdentity() if not any(h.track_id for _, hs in raw_frames[:200] for h in hs) else None
    frames, primary, prev = [], [], 0
    for t, raw in raw_frames:
        if identity is not None:
            raw = identity.update(raw, t)
        hs = features.compute_all(raw, model=model)
        p = features.select_primary(hs, hand, prev)
        if p is not None:
            prev = p.raw.track_id
        frames.append((t, hs))
        primary.append(p)
    return Prepared(name, hand, list(data.get("segments", [])), frames, primary)


def _pct(values, q):
    v = sorted(values)
    if not v:
        return None
    k = (len(v) - 1) * q / 100.0
    lo, hi = math.floor(k), math.ceil(k)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def _role(seg):
    return ROLES.get(seg["name"])


def _windows(seg, role):
    """Where in a positive segment the pose is actually held."""
    cues = seg.get("cues") or []
    if role == "timeout":
        return [(c, c + 2.0) for c in cues] or [(seg["start"], seg["end"])]
    if len(cues) == 1:
        return [(cues[0] + 0.7, seg["end"])]
    if cues:
        return [(c + 0.3, c + 1.3) for c in cues]
    return [(seg["start"] + 1.0, seg["end"])]


def _frames_of(prep, roles, positive=True):
    """[(t, primary, hands)] of the segments with one of `roles` (inside the hold windows when
    positive, else the whole segment)."""
    out = []
    spans = []
    for s in prep.segments:
        r = _role(s)
        if r in roles:
            spans.extend(_windows(s, r) if positive else [(s["start"], s["end"])])
    if not spans:
        return out
    for (t, hs), p in zip(prep.frames, prep.primary):
        if any(a <= t < b for a, b in spans):
            out.append((t, p, hs))
    return out


def _least(f):
    return min(f.flex[k] for k in FOUR)


def _im(f):
    return max(f.flex["index"], f.flex["middle"])


def _rp(f):
    return min(f.flex["ring"], f.flex["pinky"])


def _t_any(hs):
    return max((h.probs.get("timeout", 0.0) + h.probs.get("xsign", 0.0) for h in hs), default=0.0)


def _samples(prep, poses):
    """Positive and negative samples for every fitted threshold. poses: the current pose
    thresholds (the "other conditions" of each rule)."""
    g = poses.get
    fist = [p for _, p, _ in _frames_of(prep, {"fist"}) if p is not None and _least(p) >= 150]
    fist_neg = [p for _, p, _ in _frames_of(prep, {"neg", "two_up", "beckon"}, positive=False)
                if p is not None and p.facing >= g("fist_facing_min") and p.thumb_out < g("fist_thumb_out_max")]
    two = [p for _, p, _ in _frames_of(prep, {"two_up"}) if p is not None and _rp(p) >= 100 and _im(p) <= 100]
    reading = [p for _, p, _ in _frames_of(prep, {"neg", "beckon"}, positive=False)
               if p is not None and _rp(p) >= g("two_up_rp_deg")]
    flat = [p for _, p, _ in _frames_of(prep, {"neg", "swipe_right", "swipe_left"}, positive=False)
            if p is not None and _im(p) <= g("ext_deg")]
    up = [p for _, p, _ in _frames_of(prep, {"thumb_up"}) if p is not None and _least(p) >= 120]
    down = [p for _, p, _ in _frames_of(prep, {"thumb_down"}) if p is not None and _least(p) >= 120]
    t_pos = [_t_any(hs) for _, _, hs in _frames_of(prep, {"timeout"})]
    t_pos = [v for v in t_pos if v >= 0.5]
    others = set(ROLE_NAMES) - {"timeout"}
    t_neg = [_t_any(hs) for _, _, hs in _frames_of(prep, others, positive=False)]
    return {
        # key: (ge, positives, negatives, positive quantile, negative quantile)
        "fist_min_deg": (True, [_least(p) for p in fist], [_least(p) for p in fist_neg], 10, 90),
        "ext_deg": (False, [_im(p) for p in two], [_im(p) for p in reading], 90, 10),
        "two_up_rp_deg": (True, [_rp(p) for p in two], [_rp(p) for p in flat], 10, 90),
        "thumb_down_dy": (True, [p.thumb_dir[1] for p in down], [p.thumb_dir[1] for p in up], 10, 90),
        "thumb_up_dy": (False, [p.thumb_dir[1] for p in up], [p.thumb_dir[1] for p in down], 90, 10),
        "timeout_p": (True, t_pos, t_neg, 10, 99),
    }


def fit_threshold(key, ge, pos, neg, qpos, qneg, base):
    """(new value, note, pos quantile, neg quantile). ge: the pose holds when value >= threshold."""
    lo, hi = FIT_BOUNDS[key]
    if len(pos) < MIN_N:
        return base, "pochi dati del gesto: tengo il valore di prima", None, None
    p = _pct(pos, qpos)
    n = _pct(neg, qneg) if len(neg) >= MIN_N else None
    if n is None:
        # nothing to exclude: only loosen, so that the gesture's frames pass; never tighten
        new = min(base, p - MARGIN[key]) if ge else max(base, p + MARGIN[key])
        note = "nessun movimento da escludere" if new != base else "nessun movimento da escludere: va già bene"
    elif (ge and p <= n) or (not ge and p >= n):
        return base, "gesto e movimenti normali si sovrappongono: tengo il valore di prima", p, n
    else:
        new, note = (p + n) / 2.0, "a metà tra il gesto e i movimenti normali"
    if new < lo or new > hi:
        new = min(max(new, lo), hi)
        note += " (limitato all'intervallo sicuro)"
    return round(new, DIGITS[key]), note, p, n


# --- replay through the v2 pipeline ----------------------------------------------------------

def _profile_copy(profile):
    from .profile import from_dict
    return from_dict(profile.to_dict())


def simulate(prep, pose_profile, profiles):
    """Runs the prepared recording through poses -> temporal -> gestures -> arbiter once per
    profile in `profiles` (they share the pose layer of `pose_profile`). The arbiter is resumed
    at every segment start (a missed T must not leave later steps paused).
    Returns, per profile, {segment name: {"presence", "actions": {a: n}, "hold_s": {a: s}}}."""
    from . import poses
    from .arbiter import Arbiter
    from .gestures import build
    from .temporal import PoseTracker
    from .types import FrameContext

    stacks = [(p, build(p), Arbiter(p, dry_run=False)) for p in profiles]
    tracker = PoseTracker(pose_profile)
    starts = sorted(s["start"] for s in prep.segments)
    rows = [[] for _ in stacks]                 # per stack: (t, dt, present, [actions])
    prev_t = None
    for (t, hs), primary in zip(prep.frames, prep.primary):
        while starts and t >= starts[0]:
            starts.pop(0)
            for _, _, arb in stacks:
                if arb.paused:
                    arb.resume()
        dt = 0.0 if prev_t is None else min(t - prev_t, 0.2)
        prev_t = t
        pf = poses.classify(primary, pose_profile) if primary is not None else None
        stable = tracker.update(t, pf)
        for k, (prof, gestures, arb) in enumerate(stacks):
            ctx = FrameContext(t=t, hands=hs, primary=primary, pose=stable, poseframe=pf, profile=prof)
            intents = []
            for gst in gestures:
                intents.extend(gst.update(ctx) or [])
            acts, _ = arb.decide(intents, ctx, t)
            rows[k].append((t, dt, primary is not None, [a if isinstance(a, str) else getattr(a, "action", str(a))
                                                        for a in acts]))
    return [_per_segment(prep, r) for r in rows]


def _per_segment(prep, rows):
    out = {}
    for s in prep.segments:
        inside = [r for r in rows if s["start"] <= r[0] < s["end"]]
        tail = [r for r in rows if s["start"] <= r[0] < s["end"] + TAIL_S]
        actions, holds = {}, {}
        for _, dt, _, acts in tail:
            for a in acts:
                actions[a] = actions.get(a, 0) + 1
                if a.startswith("hold_"):
                    holds[a] = holds.get(a, 0.0) + dt
        presence = sum(r[2] for r in inside) / len(inside) if inside else 0.0
        out[s["name"]] = {"presence": round(presence, 3), "actions": actions,
                          "hold_s": {k: round(v, 2) for k, v in holds.items()}}
    return out


# --- the report card -------------------------------------------------------------------------

def _valid(seg, per):
    need = VALID_T if _role(seg) == "timeout" else VALID
    return per[seg["name"]]["presence"] >= need


def _expected_hold(seg):
    cues = seg.get("cues") or []
    if len(cues) == 1:
        return max(0.5, seg["end"] - cues[0] - 1.0)
    if cues:
        return 0.4 * len(cues)
    return max(0.5, seg["end"] - seg["start"] - 1.0)


def _count(per, names, actions):
    return sum(per[n]["actions"].get(a, 0) for n in names for a in actions)


def _verdict(problems, missing, ok_text):
    """A failure seen on valid steps -> da rifare; otherwise a part never seen well enough ->
    non provato (the gesture keeps its previous state); otherwise OK."""
    if problems:
        return RESULT_FAIL, "; ".join(problems + missing)
    if missing:
        return RESULT_UNTESTED, "; ".join(missing)
    return RESULT_OK, ok_text


def judge(prep, per):
    """{gesture key: (result, detail)} for the gestures the recording can test."""
    segs = prep.segments
    by_role = {}
    for s in segs:
        if _role(s):
            by_role.setdefault(_role(s), []).append(s)

    def valid(role):
        return [s for s in by_role.get(role, []) if _valid(s, per)]

    def outside(role):
        """Valid segments of every other role (where this gesture must stay quiet)."""
        return [s["name"] for s in segs if _role(s) and _role(s) != role and _valid(s, per)]

    def unseen(role):
        return tr("{gesture}: hand hardly seen, not checked", gesture=tr(ROLE_NAMES[role]))

    out = {}
    negs = [s["name"] for s in valid("neg")]

    # scroll: fist = hold_up, two fingers = hold_down
    fists, twos = valid("fist"), valid("two_up")
    if not fists and not twos:
        out["scroll"] = (RESULT_UNTESTED, unseen("fist"))
    else:
        problems = []
        for s, want, wrong in [(s, "hold_up", "hold_down") for s in fists] + \
                              [(s, "hold_down", "hold_up") for s in twos]:
            h = per[s["name"]]["hold_s"]
            if h.get(want, 0.0) < 0.5 * _expected_hold(s):
                problems.append(tr("{step}: scrolls for only {seconds:.1f} s", step=step_title(s["name"]),
                                   seconds=h.get(want, 0.0)))
            if h.get(wrong, 0.0) > 0.3:
                problems.append(tr("{step}: scrolls the wrong way", step=step_title(s["name"])))
        for n in negs:
            tot = sum(per[n]["hold_s"].values())
            if tot > 1.0:
                problems.append(tr("{step}: scrolls by itself for {seconds:.1f} s", step=step_title(n), seconds=tot))
        for s in valid("beckon"):
            tot = per[s["name"]]["hold_s"].get("hold_down", 0.0)
            if tot > 0.3:
                problems.append(tr("{step}: read as two fingers up ({seconds:.1f} s)", step=step_title(s["name"]), seconds=tot))
        missing = ([unseen("fist")] if not fists else []) + ([unseen("two_up")] if not twos else [])
        out["scroll"] = _verdict(problems, missing, tr("fist and two fingers scroll the right way"))

    # discrete gestures: hits in their own steps, nothing anywhere else
    def discrete(key, role, actions, need_share, forbidden=None):
        mine = valid(role)
        if not mine:
            out[key] = (RESULT_UNTESTED, unseen(role) if by_role.get(role) else tr("{gesture}: step not recorded", gesture=tr(ROLE_NAMES[role])))
            return
        cues = sum(max(1, len(s.get("cues") or [])) for s in mine)
        need = max(1, math.ceil(need_share * cues))
        hits = _count(per, [s["name"] for s in mine], actions)
        false = _count(per, outside(role), forbidden or actions)
        problems = []
        if hits < need:
            problems.append(tr("recognised {hits} of {cues} times ({need} needed)", hits=hits, cues=cues, need=need))
        if false:
            problems.append(tr("false starts in other steps: {n}", n=false))
        out[key] = (RESULT_FAIL, "; ".join(problems)) if problems else \
            (RESULT_OK, tr("recognised {hits} of {cues} times, never by itself", hits=hits, cues=cues))

    discrete("beckon", "beckon", ("glide_down",), 0.6)
    discrete("swipe_right", "swipe_right", ("app_next",), 0.6)
    discrete("swipe_left", "swipe_left", ("app_prev",), 0.6)
    discrete("zoom", "zoom", ("zoom_in", "zoom_out"), 0.6)

    # pause: T x n -> at least n-1 toggles (pause, then resume), none elsewhere
    ts = valid("timeout")
    if not ts:
        out["pause"] = (RESULT_UNTESTED, unseen("timeout") if by_role.get("timeout") else tr("{gesture}: step not recorded", gesture="T"))
    else:
        cues = sum(max(1, len(s.get("cues") or [])) for s in ts)
        hits = _count(per, [s["name"] for s in ts], ("pause_toggle",))
        false = _count(per, outside("timeout"), ("pause_toggle",))
        problems = []
        if hits < max(1, cues - 1):
            problems.append(tr("the T paused {hits} of {cues} times", hits=hits, cues=cues))
        if false:
            problems.append(tr("false pauses: {n}", n=false))
        out["pause"] = (RESULT_FAIL, "; ".join(problems)) if problems else (RESULT_OK, tr("T recognised {hits} of {cues} times", hits=hits, cues=cues))

    # volume: each thumb step gives the right direction and never the opposite
    ups, downs = valid("thumb_up"), valid("thumb_down")
    if not ups and not downs:
        out["volume"] = (RESULT_UNTESTED, unseen("thumb_up"))
    else:
        problems = []
        for s, want, wrong in [(s, "volume_up", "volume_down") for s in ups] + \
                              [(s, "volume_down", "volume_up") for s in downs]:
            a = per[s["name"]]["actions"]
            if not a.get(want):
                problems.append(tr("{step}: the volume did not move", step=step_title(s["name"])))
            if a.get(wrong):
                problems.append(tr("{step}: the volume went the wrong way", step=step_title(s["name"])))
        false = _count(per, [n for n in outside("thumb_up") if _role({"name": n}) != "thumb_down"],
                       ("volume_up", "volume_down"))
        if false:
            problems.append(tr("false volume changes: {n}", n=false))
        missing = ([unseen("thumb_up")] if not ups else []) + ([unseen("thumb_down")] if not downs else [])
        out["volume"] = _verdict(problems, missing, tr("thumb up and down go the right way"))
    return out


# --- the whole fit ---------------------------------------------------------------------------

def _evaluation_profile(profile, tested):
    p = _profile_copy(profile)
    p.dry_run = False
    for key in tested:
        p.enable(key)
    return p


def fit_profile(recording_json, base_profile=None, model=True, prepared=None):
    """Fits a profile to a calibration recording.

    recording_json: the parsed recording (dict) or its path. base_profile: the current Profile
    (default: built-in defaults); it is not modified. Returns (profile, report):
    - profile: a new Profile with the fitted pose thresholds and gesture settings, source
      "calibration:<file>", and each tested gesture switched on only if it passed (untested
      gestures keep base_profile's state);
    - report: {"recording", "created", "hand", "steps": [...], "thresholds": [...],
      "params": [...], "gestures": {key: {"label", "result", "detail", "enabled"}}}."""
    from .gestures import GESTURE_NAMES
    from .profile import Profile

    base = _profile_copy(base_profile or Profile())
    prep = prepared or prepare(recording_json, model=model, default_hand=base.hand)
    new = _profile_copy(base)
    new.hand = prep.hand if prep.hand in ("right", "left", "any") else base.hand
    new.source = f"calibration:{prep.name}"
    new.created = datetime.now().isoformat(timespec="seconds")

    # 1. pose thresholds from the distributions (each rule's other conditions at their old values)
    thresholds = []
    samples = _samples(prep, base.poses)
    for key, (ge, pos, neg, qp, qn) in samples.items():
        old = base.pose(key)
        value, note, pq, nq = fit_threshold(key, ge, pos, neg, qp, qn, old)
        new.poses[key] = float(value)
        thresholds.append({"key": key, "old": old, "new": float(value), "n_pos": len(pos), "n_neg": len(neg),
                           "pos": None if pq is None else round(pq, 3),
                           "neg": None if nq is None else round(nq, 3), "note": note})

    # 2. gesture settings by replay: one pass, one gesture stack per candidate
    roles_present = {_role(s) for s in prep.segments if _role(s)}
    tested = [k for k, r in (("scroll", "fist"), ("scroll", "two_up"), ("beckon", "beckon"),
                              ("swipe_right", "swipe_right"), ("swipe_left", "swipe_left"),
                              ("volume", "thumb_up"), ("volume", "thumb_down"), ("pause", "timeout"),
                              ("zoom", "zoom")) if r in roles_present]
    evalp = _evaluation_profile(new, tested)
    variants, labels = [evalp], [None]
    for (gname, key), values in SEARCH.items():
        if SEARCH_ROLE[gname][0] not in roles_present:
            continue
        for v in values:
            if math.isclose(v, float(evalp.param(gname, key))):
                continue
            p = _profile_copy(evalp)
            p.gestures[gname][key] = v
            variants.append(p)
            labels.append((gname, key, v))
    results = simulate(prep, new, variants)
    params = []
    for (gname, key), values in SEARCH.items():
        role, actions = SEARCH_ROLE[gname]
        if role not in roles_present:
            continue
        mine = [s for s in prep.segments if _role(s) == role and _valid(s, results[0])]
        if not mine:
            params.append({"gesture": gname, "key": key, "old": evalp.param(gname, key),
                           "new": evalp.param(gname, key), "note": "passo non valido: tengo il valore di prima"})
            continue
        cues = sum(max(1, len(s.get("cues") or [])) for s in mine)
        names = [s["name"] for s in mine]
        others = [s["name"] for s in prep.segments if s["name"] not in names]

        def score(per):
            return min(_count(per, names, actions), cues) - 2 * _count(per, others, actions)

        old = float(evalp.param(gname, key))
        best_v, best = old, score(results[0])
        base_score = best
        for lab, per in zip(labels[1:], results[1:]):
            if lab[0] != gname or lab[1] != key:
                continue
            sc = score(per)
            if sc > best or (sc == best and abs(lab[2] - old) < abs(best_v - old)):
                best_v, best = lab[2], sc
        if best <= base_score:
            best_v = old
        new.gestures[gname][key] = best_v
        params.append({"gesture": gname, "key": key, "old": old, "new": best_v,
                       "note": "scelto rigiocando la registrazione" if best_v != old else "il valore di prima va già bene"})

    # 3. the card: replay with the final settings, every tested gesture switched on
    final_eval = _evaluation_profile(new, tested)
    per = simulate(prep, new, [final_eval])[0]
    verdicts = judge(prep, per)
    gestures = {}
    for key, label in GESTURE_NAMES.items():
        result, detail = verdicts.get(key, (RESULT_UNTESTED, tr("there is no step for this gesture")))
        on = (result == RESULT_OK) if result != RESULT_UNTESTED else base.enabled(key)
        new.set_enabled(key, on)
        gestures[key] = {"label": label, "result": result, "detail": detail, "enabled": on}

    steps = [{"name": s["name"], "role": _role(s) or "", "presence": per[s["name"]]["presence"],
              "valid": _valid(s, per)} for s in prep.segments]
    report = {"recording": prep.name, "created": new.created, "hand": new.hand, "steps": steps,
              "thresholds": thresholds, "params": params, "gestures": gestures}
    return new, report


def format_report(report) -> str:
    """The card as plain text (window, log and command line)."""
    mark = {RESULT_OK: "OK", RESULT_FAIL: "REDO", RESULT_UNTESTED: "not tested"}
    lines = []
    for key, g in report["gestures"].items():
        state = "on" if g["enabled"] else "off"
        lines.append(f"{mark[g['result']]:12} {tr(g['label'])}: {g['detail']} ({state})")
    changed = [t for t in report["thresholds"] if t["new"] != t["old"]]
    changed += [{"key": f"{p['gesture']}.{p['key']}", "old": p["old"], "new": p["new"]}
                for p in report["params"] if p["new"] != p["old"]]
    if changed:
        lines.append("Thresholds changed: " + ", ".join(f"{t['key']} {t['old']:g} -> {t['new']:g}" for t in changed))
    else:
        lines.append("Thresholds: no change.")
    return "\n".join(lines)


# --- the guided session (pure state machine, driven by the window) ----------------------------

@dataclass
class View:
    title: str = ""
    text: str = ""
    cue: str = ""
    cue_color: str = "#2ecc71"
    status: str = ""
    buttons: tuple = ()      # ((choice key, label), ...)


def schedule_seconds(steps=STEPS, pause_s=PAUSE_S) -> float:
    """Planned length of the steps with their pauses (the framing check comes on top)."""
    return sum(pause_s + dur for _, _, dur, _, _ in steps)


class Session:
    """framing -> (pause -> step [-> check: redo?]) x steps -> done.

    frames: the recorder's live list of [t, [hand dict]] (shared, appended by the camera
    thread); every time is time.monotonic(), the same clock as the frames' capture time."""

    def __init__(self, frames, hand="right", steps=STEPS, pause_s=PAUSE_S, redo_below=REDO_BELOW):
        self.frames, self.hand = frames, hand
        self.steps, self.pause_s, self.redo_below = list(steps), pause_s, redo_below
        self.phase, self.i = "framing", 0
        self.t0 = None               # start of the current phase
        self.ok_since = None         # framing: wrist above the line since
        self.segments = []
        self.presence = {}           # step name -> last measured presence
        self.redone = {}             # step name -> times redone
        self.check_msg = ""

    # --- helpers -----------------------------------------------------------------------------
    def _wrist(self, now):
        """Wrist y of the wanted hand in the latest frame (None = not seen now)."""
        if not self.frames:
            return None
        t, hands = self.frames[-1]
        if now - t > LIVE_S:
            return None
        ys = [h["lm"][0][1] for h in hands if self.hand == "any" or h["label"].lower() == self.hand.lower()]
        return min(ys) if ys else None

    def _go(self, phase, now):
        self.phase, self.t0 = phase, now

    def remaining(self, now) -> float:
        left = sum(self.pause_s + d for _, _, d, _, _ in self.steps[self.i + 1:])
        if self.phase == "pause":
            left += self.pause_s - (now - self.t0) + self.steps[self.i][2]
        elif self.phase == "step":
            left += self.steps[self.i][2] - (now - self.t0)
        elif self.phase in ("framing", "check"):
            left += self.pause_s + self.steps[self.i][2]
        return max(0.0, left)

    @property
    def done(self) -> bool:
        return self.phase == "done"

    # --- driving -----------------------------------------------------------------------------
    def choose(self, choice, now):
        if self.phase == "framing" and choice == "continua":
            self._go("pause", now)
        elif self.phase == "check" and choice == "rifai":
            name = self.steps[self.i][0]
            self.segments = [s for s in self.segments if s["name"] != name]
            self.redone[name] = self.redone.get(name, 0) + 1
            self._go("pause", now)
        elif self.phase == "check" and choice == "avanti":
            self._next(now)

    def _next(self, now):
        self.i += 1
        self._go("done" if self.i >= len(self.steps) else "pause", now)

    def tick(self, now) -> View:
        if self.t0 is None:
            self.t0 = now
        seen = self._wrist(now)
        hand_text = tr("hand seen") if seen is not None else tr("hand not seen")

        if self.phase == "framing":
            if seen is not None and seen < FRAMING_Y:
                self.ok_since = now if self.ok_since is None else self.ok_since
            else:
                self.ok_since = None
            if self.ok_since is not None and now - self.ok_since >= FRAMING_S:
                self._go("pause", now)
                return self.tick(now)
            if seen is None:
                msg = tr("I cannot see your hand. Hold it in front of the webcam, as when you read.")
            elif seen >= FRAMING_Y:
                msg = tr("Raise your hand a little: the wrist must stay just above the bottom edge of the picture.")
            else:
                msg = tr("Good, keep it there.")
            progress = 0.0 if self.ok_since is None else min(1.0, (now - self.ok_since) / FRAMING_S)
            buttons = (("continua", tr("Continue anyway")),) if now - self.t0 >= FRAMING_HELP_S else ()
            return View(tr("Framing"), msg, f"{int(progress * 100)}%" if progress else "", "#888",
                        hand_text + "  |  " + tr("about {n} min in all", n=int(self.remaining(now) // 60) + 1), buttons)

        if self.phase == "pause":
            name, instr, dur, every, n = self.steps[self.i]
            if now - self.t0 >= self.pause_s:
                self._go("step", now)
                cues = [now + 1.0 + every * k for k in range(n)] if every else []
                self.segments.append({"name": name, "start": round(now, 4), "end": round(now + dur, 4),
                                      "cues": [round(c, 4) for c in cues]})
                return self.tick(now)
            head = tr("Again: {step}", step=step_title(name)) if self.redone.get(name) else \
                tr("Next: {step}", step=step_title(name))
            return View(f"{head}  ({self.i + 1}/{len(self.steps)})", tr(instr),
                        f"{int(self.pause_s - (now - self.t0)) + 1}", "#888",
                        f"{hand_text}  |  {tr('rest your hand')}  |  " + tr("{n} s left", n=int(self.remaining(now))))

        if self.phase == "step":
            name, instr, dur, every, n = self.steps[self.i]
            seg = self.segments[-1]
            if now >= seg["end"]:
                pres = segment_presence(self.frames, seg, self.hand)
                seg["presence"] = pres
                self.presence[name] = pres
                if pres < self.redo_below:
                    self.check_msg = tr("Your hand was seen only {n}% of the time. Do you want to redo this step?",
                                        n=int(round(pres * 100)))
                    self._go("check", now)
                else:
                    self._next(now)
                return self.tick(now)
            showing = any(c <= now < c + CUE_SHOW_S for c in seg["cues"])
            return View(step_title(name), tr(instr), tr("NOW!") if showing else "", "#2ecc71",
                        hand_text + "  |  " + tr("{n} s left", n=int(self.remaining(now))))

        if self.phase == "check":
            name = self.steps[self.i][0]
            return View(tr("{step}: hand hardly seen", step=step_title(name)), self.check_msg, "", "#888", hand_text,
                        (("rifai", tr("Redo this step")), ("avanti", tr("Go on"))))

        return View(tr("Done"), "", "", "#888", "")


# --- one run -----------------------------------------------------------------------------------

class CalibrationRun:
    """Camera thread + Session + analysis, without any window: window.py polls it.

    stage: "camera" (opening) -> "session" -> "analysis" -> "result", or "error" (see .error).
    Nothing is written to the profile until save()."""

    def __init__(self, recorder=None, base_profile=None, steps=STEPS, profile_path=None):
        from .recorder import Recorder, wanted_hand
        if recorder is None:
            recorder = Recorder("calibrazione")
            recorder.hand = wanted_hand(recorder.cfg.hand)
        self.rec = recorder
        self.base_profile, self.profile_path = base_profile, profile_path
        self.session = Session(self.rec.frames, self.rec.hand, steps=steps)
        self.stage, self.error = "camera", ""
        self.profile = self.report = None
        self._camera = threading.Thread(target=self.rec.capture, name="calibrazione", daemon=True)

    def start(self):
        self._camera.start()

    def tick(self, now) -> View | None:
        """Advances the run; returns the Session's View while the steps are running."""
        if self.stage in ("camera", "session") and self.rec.error:
            self.stage, self.error = "error", self.rec.error
        if self.stage == "camera" and self.rec.ready.is_set():
            self.stage = "session"
        if self.stage != "session":
            return None
        view = self.session.tick(now)
        if self.session.done:
            self.stage = "analysis"
            self.rec.stop.set()
            threading.Thread(target=self._analyse, name="analisi", daemon=True).start()
            return None
        return view

    def _analyse(self):
        from .profile import load_profile
        try:
            self.rec.segments = list(self.session.segments)
            path = self.rec.save(suffix="_calib")
            log.info("calibrazione: registrazione salvata in %s", path)
            self.profile, self.report = fit_profile(path, self.base_profile or load_profile())
            log.info("calibrazione: risultato\n%s", format_report(self.report))
            self.stage = "result"
        except Exception as e:  # shown in the window, never a crash
            log.exception("calibrazione: analisi non riuscita")
            self.error = tr("Analysis failed: {error}", error=e)
            self.stage = "error"

    def save(self):
        """"Usa questo profilo": writes the profile, keeping the old one as profile.prev.json."""
        from .profile import PROFILE_PATH
        path = self.profile.save(self.profile_path or PROFILE_PATH, keep_previous=True)
        log.info("calibrazione: profilo salvato in %s", path)
        return path

    def close(self, timeout=5.0):
        """Stops the camera and waits until it is free again for the gestures."""
        self.rec.stop.set()
        if self._camera.is_alive():
            self._camera.join(timeout)


def main(argv=None):
    """--fit <recording> [--save] refits a saved recording without any window."""
    import sys
    from . import offline

    argv = list(sys.argv[1:] if argv is None else argv)
    offline.install()
    if "--fit" in argv:
        from .profile import PROFILE_PATH, load_profile
        logging.basicConfig(level=logging.WARNING)
        path = Path(argv[argv.index("--fit") + 1])
        profile, report = fit_profile(path, load_profile())
        print(format_report(report))
        if "--save" in argv:
            print("Saved:", profile.save(PROFILE_PATH, keep_previous=True))
        return
    print("The guided calibration is in GestureScroll, page Calibrate.")


if __name__ == "__main__":
    main()
