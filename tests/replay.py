"""Replays the user's recorded movements (data/recordings) through the pipeline.

v2 bench: load_recording() reads JSON v2 and v3; resample() changes the frame rate (linear
interpolation of the landmarks); rotate_frames() turns every hand by +-deg in the
aspect-corrected image plane around its own centre; run_pipeline() runs
features -> poses -> temporal and, when the gesture layer exists
(gesturescroll.gestures.build + gesturescroll.arbiter.Arbiter), gestures -> arbiter.
pose_shares() reports per labelled segment the share of frames per stable pose;
PipelineResult.per_segment() the executed actions and hold seconds; check_expectations()
compares them with tests/expectations/<recording>.json.

    .venv/Scripts/python.exe -m tests.replay [recording.json] [--fps 26] [--rotate 30] [--frame]
    .venv/Scripts/python.exe -m tests.replay --gestures [--fps 26] [--rotate 30]
    .venv/Scripts/python.exe -m tests.replay --expect        (every recording x condition)

load() and load_all() still read a recording as plain (label, score, lm) tuples.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_ALL = sorted((ROOT / "data" / "recordings").glob("*.json"))
# reading/scrolling sessions: plain <date>_<time>.json (not _v1, _gesti, _pollice or a _calib calibration)
RECORDINGS = [p for p in _ALL if re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{4}\.json", p.name)]
GESTI_RECORDINGS = [p for p in _ALL if "_gesti" in p.name]                          # touchpad-style gestures
ASPECT = 640 / 360
SEGMENT_TAIL_S = 0.8     # actions this long after a segment's end still belong to it
MIN_PRESENCE = 0.6       # below this a segment is not evidence (INVALID)
STABLE_LABELS = ("fist", "two_up", "open", "thumb_up", "thumb_down", "pinch", "timeout", "none")
FRAME_LABELS = ("fist", "two_up", "open", "thumb_up", "thumb_down", "pinch", "timeout", "other")
EXPECTATIONS_DIR = ROOT / "tests" / "expectations"
CONDITIONS = ((None, 0), (26, 0), (None, 30), (None, -30), (26, 30), (26, -30))   # (fps, rotate)
ACTION_GROUPS = {
    "@system": ("app_next", "app_prev", "task_view", "show_desktop", "volume_up", "volume_down",
                "zoom_in", "zoom_out"),
    "@control": ("pause_toggle",),
    "@zoom": ("zoom_in", "zoom_out"),
    "@swipe": ("app_next", "app_prev", "task_view", "show_desktop"),
    "@volume": ("volume_up", "volume_down"),
}


# --- plain readers ---------------------------------------------------------------------------

def load(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    frames = []
    for t, hands in d["frames"]:
        right = [h for h in hands if h["label"] == "Right"]
        frames.append((t, max(right, key=lambda h: h["score"])["lm"] if right else None))
    return frames, d["segments"]


def load_all(path):
    """Every hand per frame, as the v1 tracker gave them: [(t, [(label, score, lm)])]."""
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return [(t, [(h["label"], h["score"], h["lm"]) for h in hands]) for t, hands in d["frames"]], d["segments"]


# --- v2: loading and transforming ---------------------------------------------------------

@dataclass
class Recording:
    frames: list          # [(t, [RawHand])]
    segments: list        # [{"name", "start", "end", "cues", ...}]
    version: int = 2
    fps: float = 0.0      # native frame rate (measured from the timestamps if not stored)
    meta: dict = field(default_factory=dict)
    name: str = ""


def _median_fps(frames):
    ts = [t for t, _ in frames]
    steps = sorted(b - a for a, b in zip(ts, ts[1:]) if b > a)
    return 1.0 / steps[len(steps) // 2] if steps else 0.0


def load_recording(path) -> Recording:
    """A v2 or v3 recording, every hand as a RawHand (world None in v2)."""
    from gesturescroll.types import RawHand

    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    frames = []
    for t, hands in d["frames"]:
        frames.append((float(t), [RawHand(label=h["label"], score=float(h.get("score", 0.0)),
                                          lm=[tuple(p) for p in h["lm"]],
                                          world=[tuple(p) for p in h["world"]] if h.get("world") else None,
                                          track_id=int(h.get("track_id", 0)))
                                  for h in hands]))
    version = int(d.get("version", 2))
    fps = float(d.get("fps") or 0.0) or _median_fps(frames)
    meta = {k: v for k, v in d.items() if k not in ("frames", "segments")}
    return Recording(frames, d["segments"], version, fps, meta, path.name)


def _center(lm):
    xs = [lm[i][0] * ASPECT for i in (5, 9, 13, 17)]
    ys = [lm[i][1] for i in (5, 9, 13, 17)]
    return sum(xs) / 4.0, sum(ys) / 4.0


def _lerp_pts(a, b, w):
    return [tuple(pa[k] + (pb[k] - pa[k]) * w for k in range(len(pa))) for pa, pb in zip(a, b)]


def _match(h, others):
    """The hand in `others` with the same label and the nearest centre (or None)."""
    same = [o for o in others if o.label == h.label]
    if not same:
        return None
    c = _center(h.lm)
    return min(same, key=lambda o: math.dist(c, _center(o.lm)))


def resample(frames, fps, max_gap=0.25):
    """Frames at a constant `fps`, landmarks linearly interpolated between the two nearest
    source frames. A hand seen in only one of them is kept when that frame is the nearer one.
    Source gaps longer than `max_gap` are not interpolated across (nearest frame only)."""
    from gesturescroll.types import RawHand

    if not frames or not fps or fps <= 0:
        return list(frames)
    out, j = [], 0
    t0_all, t_end, step = frames[0][0], frames[-1][0], 1.0 / fps
    k = 0
    while True:
        t = t0_all + k * step
        if t > t_end + 1e-9:
            break
        k += 1
        while j + 1 < len(frames) and frames[j + 1][0] <= t:
            j += 1
        t0, h0 = frames[j]
        if j + 1 >= len(frames):
            out.append((t, list(h0)))
            continue
        t1, h1 = frames[j + 1]
        w = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
        if t1 - t0 > max_gap:
            out.append((t, list(h0 if w < 0.5 else h1)))
            continue
        hands, used = [], set()
        for h in h0:
            o = _match(h, [x for x in h1 if id(x) not in used])
            if o is not None:
                used.add(id(o))
                world = _lerp_pts(h.world, o.world, w) if h.world and o.world else (h.world if w < 0.5 else o.world)
                hands.append(RawHand(h.label, h.score + (o.score - h.score) * w, _lerp_pts(h.lm, o.lm, w),
                                     world, h.track_id))
            elif w < 0.5:
                hands.append(h)
        if w >= 0.5:
            hands.extend(o for o in h1 if id(o) not in used)
        out.append((t, hands))
    return out


def rotate_hand(h, deg):
    """The hand turned by `deg` (positive = clockwise on screen, y grows downwards) in the
    aspect-corrected image plane around its knuckle centre; z and world z are unchanged."""
    from gesturescroll.types import RawHand

    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    cx, cy = _center(h.lm)
    lm = []
    for p in h.lm:
        x, y = p[0] * ASPECT - cx, p[1] - cy
        lm.append(((cx + c * x - s * y) / ASPECT, cy + s * x + c * y) + tuple(p[2:]))
    world = None
    if h.world:
        world = [(c * p[0] - s * p[1], s * p[0] + c * p[1]) + tuple(p[2:]) for p in h.world]
    return RawHand(h.label, h.score, lm, world, h.track_id)


def rotate_frames(frames, deg):
    if not deg:
        return list(frames)
    return [(t, [rotate_hand(h, deg) for h in hands]) for t, hands in frames]


# --- v2: running the pipeline -------------------------------------------------------------

@dataclass
class FrameRec:
    t: float
    dt: float
    present: bool          # primary hand seen
    pose: str              # per-frame pose of the primary hand ("" if not seen)
    stable: str            # StablePose.label
    actions: list
    suppressed: list
    n_hands: int = 0
    paused: bool = False   # the arbiter was paused after this frame


@dataclass
class PipelineResult:
    recording: Recording
    frames: list           # [FrameRec]
    gestures_ran: bool
    fps: float
    rotate: float
    resampled: float | None = None   # the fps asked for (None = native)

    def in_segment(self, seg, tail=0.0):
        return [f for f in self.frames if seg["start"] <= f.t < seg["end"] + tail]

    def per_segment(self):
        """Per segment: presence, executed action counts (frames carrying each action; for
        discrete actions = how many fired), seconds of continuous holds (hold_s, in total;
        hold_max_s, the longest unbroken run)."""
        out = {}
        for s in self.recording.segments:
            fr = self.in_segment(s)
            tail = self.in_segment(s, SEGMENT_TAIL_S)
            counts = Counter(a for f in tail for a in f.actions)
            holds, run, longest = Counter(), Counter(), Counter()
            for f in tail:
                now = {a for a in f.actions if a.startswith("hold_")}
                for a in now:
                    holds[a] += f.dt
                    run[a] += f.dt
                    longest[a] = max(longest[a], run[a])
                for a in list(run):
                    if a not in now:
                        del run[a]
            presence = sum(f.present for f in fr) / len(fr) if fr else 0.0
            out[s["name"]] = {"presence": round(presence, 3), "valid": presence >= MIN_PRESENCE,
                              "actions": dict(counts), "hold_s": {k: round(v, 2) for k, v in holds.items()},
                              "hold_max_s": {k: round(v, 2) for k, v in longest.items()},
                              "secs": round(s["end"] - s["start"], 1), "cues": len(s.get("cues", []))}
        return out


def _action_name(a):
    if isinstance(a, str):
        return a
    if isinstance(a, tuple) and a and isinstance(a[0], str):
        return a[0]
    return getattr(a, "action", str(a))


def _default_gestures_factory():
    try:
        from gesturescroll.gestures import build
    except ImportError:
        return None
    return build


def _default_arbiter():
    try:
        from gesturescroll.arbiter import Arbiter
    except ImportError:
        return None
    return Arbiter


def run_pipeline(path, profile=None, fps=None, rotate=0, gestures_factory=None, model=True,
                 unpause_segments=False):
    """Runs a recording through features -> poses -> temporal (and gestures -> arbiter when
    available).

    path: a recording path or a loaded Recording. fps: resample to this rate (None = native).
    rotate: degrees in the image plane. gestures_factory: callable profile -> [gesture];
    None = gesturescroll.gestures.build if it exists; False = pose level only. Without
    gesturescroll.arbiter.Arbiter the intents' actions are taken as executed. Each gesture
    gets a FrameContext with an extra attribute `tracker` (the PoseTracker, for recent()).
    unpause_segments: resume a paused arbiter at the start of every segment (as if the user pressed
    Ctrl+Alt+P), so one missed T cannot leave the following segments untested."""
    from gesturescroll import features, poses
    from gesturescroll.profile import Profile
    from gesturescroll.temporal import PoseTracker
    from gesturescroll.tracker import HandIdentity
    from gesturescroll.types import FrameContext

    profile = profile or Profile()
    rec = path if isinstance(path, Recording) else load_recording(path)
    frames = rec.frames
    if fps:
        frames = resample(frames, fps)
    if rotate:
        frames = rotate_frames(frames, rotate)

    factory = _default_gestures_factory() if gestures_factory is None else (gestures_factory or None)
    gestures = factory(profile) if factory else None
    arbiter_cls = _default_arbiter() if gestures is not None else None
    arbiter = arbiter_cls(profile) if arbiter_cls else None

    tracker = PoseTracker(profile)
    # v2 recordings predate the tracker's identity layer: apply it here as live
    identity = HandIdentity() if not any(h.track_id for _, hs in rec.frames[:200] for h in hs) else None
    out, prev_t, prev_track = [], None, 0
    starts = sorted(s["start"] for s in rec.segments) if unpause_segments else []
    for t, raw in frames:
        while starts and t >= starts[0]:
            starts.pop(0)
            if arbiter is not None and getattr(arbiter, "paused", False):
                arbiter.resume()
        if identity is not None:
            raw = identity.update(raw, t)
        dt = 0.0 if prev_t is None else min(t - prev_t, 0.2)
        prev_t = t
        hands = features.compute_all(raw, model=model)
        primary = features.select_primary(hands, profile.hand, prev_track)
        pf = poses.classify(primary, profile) if primary is not None else None
        if primary is not None:
            prev_track = primary.raw.track_id
        stable = tracker.update(t, pf)
        actions, suppressed = [], []
        if gestures is not None:
            ctx = FrameContext(t=t, hands=hands, primary=primary, pose=stable, poseframe=pf, profile=profile)
            ctx.tracker = tracker
            intents = []
            for g in gestures:
                intents.extend(g.update(ctx) or [])
            if arbiter is not None:
                acts, suppressed = arbiter.decide(intents, ctx, t)
            else:
                acts = [i.action for i in intents]
            actions = [_action_name(a) for a in acts]
        out.append(FrameRec(t, dt, primary is not None, pf.label if pf else "", stable.label,
                            actions, list(suppressed), len(raw), bool(getattr(arbiter, "paused", False))))
    return PipelineResult(rec, out, gestures is not None, fps or rec.fps, rotate, fps or None)


# --- v2: expectations ------------------------------------------------------------------------

def condition_name(fps, rotate):
    return f"{'fps' + str(int(fps)) if fps else 'native'}_rot{int(rotate):+d}"


def _tags(fps, rotate):
    return {"fps" + str(int(fps)) if fps else "native", f"rot{int(rotate):+d}" if rotate else "rot0"}


def load_expectations(recording):
    """tests/expectations/<recording stem>.json, or None. Format:
    {"recording": "<file>.json", "min_presence": 0.6,
     "segments": {"<name>": {"expect": {"<action>": [min, max], "<hold_x>_s": [min, max],
                                        "<hold_x>_max_s": [min, max]},
                             "forbid": ["<action>" | "@system" | "@control" | "@zoom" | ...],
                             "min_presence": 0.6, "why": "..."}},
     "variants": {"rot+30": {"<name>": {...same keys, replacing the segment's...,
                                         "known_failure": "why"}}}}
    A count is the number of frames carrying the action (for a discrete action: how many fired);
    "<hold>_s" is the hold's total seconds and "<hold>_max_s" its longest unbroken run; null as a
    bound means no bound. A variant key is one or more tags joined by "_" (native, fps26, rot0,
    rot+30, rot-30) and applies when every tag matches the condition. A variant with
    "known_failure" relaxes a requirement the pipeline does not meet yet: its own bounds are
    still checked, and known_failures() reports where the segment's real rules are missed."""
    name = Path(recording).stem if not isinstance(recording, Recording) else Path(recording.name).stem
    path = EXPECTATIONS_DIR / f"{name}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _segment_rules(exp, name, fps, rotate):
    rules = dict(exp.get("segments", {}).get(name, {}))
    tags = _tags(fps, rotate)
    for key, segs in exp.get("variants", {}).items():
        if name in segs and set(key.split("_")) <= tags:
            rules.update(segs[name])
    return rules


def _violations(seg, rules, cond, name):
    out = []
    for key, (lo, hi) in rules.get("expect", {}).items():
        v = _value(seg, key)
        if (lo is not None and v < lo - 1e-9) or (hi is not None and v > hi + 1e-9):
            out.append(f"{cond} {name}: {key}={v} fuori da [{lo}, {hi}]")
    for item in rules.get("forbid", []):
        for action in ACTION_GROUPS.get(item, (item,)):
            v = _value(seg, action)
            if v:
                out.append(f"{cond} {name}: {action}={v} vietato")
    return out


def _value(seg, key):
    if key.endswith("_max_s"):
        return seg["hold_max_s"].get(key[:-6], 0.0)
    if key.endswith("_s"):
        return seg["hold_s"].get(key[:-2], 0.0)
    return seg["actions"].get(key, 0)


def check_expectations(result: PipelineResult, exp: dict):
    """(failures, invalid): failures are readable strings; invalid lists the segments skipped
    because the primary hand was seen in less than their min_presence."""
    fps, rotate = result.resampled, result.rotate
    per = result.per_segment()
    failures, invalid = [], []
    cond = condition_name(fps, rotate)
    for name, seg in per.items():
        rules = _segment_rules(exp, name, fps, rotate)
        if not rules:
            continue
        need = rules.get("min_presence", exp.get("min_presence", MIN_PRESENCE))
        if seg["presence"] < need:
            invalid.append(f"{cond} {name}: presenza {seg['presence']:.2f} < {need}")
            continue
        failures += _violations(seg, rules, cond, name)
    return failures, invalid


def known_failures(result: PipelineResult, exp: dict):
    """Where a variant marked "known_failure" applies: the segment's real rules (without the
    variant) that are missed, each with the variant's reason. These do not fail the bench, but
    they are not passes either: the scoreboard prints them as NOTI."""
    fps, rotate = result.resampled, result.rotate
    cond = condition_name(fps, rotate)
    out = []
    for name, seg in result.per_segment().items():
        rules = _segment_rules(exp, name, fps, rotate)
        why = rules.get("known_failure")
        if not why:
            continue
        base = exp.get("segments", {}).get(name, {})
        need = rules.get("min_presence", exp.get("min_presence", MIN_PRESENCE))
        if seg["presence"] < need:
            continue
        out += [f"{line} (noto: {why})" for line in _violations(seg, base, cond, name)]
    return out


def pose_shares(result: PipelineResult, frame_level=False, from_cue=None):
    """Per segment: presence, valid (presence >= MIN_PRESENCE), n (hand-present frames) and the
    share of the hand-present frames per stable pose (per-frame pose with frame_level=True).
    from_cue: if set, a segment with cues is counted only from its first cue + from_cue seconds
    (the time the user needs to form the pose); presence is measured on the same frames."""
    out = {}
    labels = FRAME_LABELS if frame_level else STABLE_LABELS
    for s in result.recording.segments:
        fr = result.in_segment(s)
        if from_cue is not None and s.get("cues"):
            fr = [f for f in fr if f.t >= s["cues"][0] + from_cue]
        seen = [f for f in fr if f.present]
        c = Counter(f.pose if frame_level else f.stable for f in seen)
        presence = len(seen) / len(fr) if fr else 0.0
        out[s["name"]] = {"presence": round(presence, 3), "valid": presence >= MIN_PRESENCE,
                          "n": len(seen),
                          "shares": {k: round(c[k] / len(seen), 3) if seen else 0.0 for k in labels}}
    return out


def format_shares(shares, title=""):
    cols = list(next(iter(shares.values()))["shares"]) if shares else []
    lines = [title] if title else []
    lines.append(f"{'segment':20}{'pres':>6}" + "".join(f"{c[:8]:>9}" for c in cols))
    for name, r in shares.items():
        tag = "" if r["valid"] else "  INVALID"
        lines.append(f"{name:20}{r['presence']:6.2f}" + "".join(f"{r['shares'][c]:9.2f}" for c in cols) + tag)
    return "\n".join(lines)


def format_actions(per):
    lines = []
    for name, r in per.items():
        acts = {k: v for k, v in r["actions"].items() if not k.startswith("hold_")}
        tag = "" if r["valid"] else "  INVALID"
        lines.append(f"{name:20}{r['presence']:6.2f}  {acts}  hold {r['hold_s']}  max {r['hold_max_s']}{tag}")
    return "\n".join(lines)


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(description="Replay of GestureScroll recordings")
    ap.add_argument("recordings", nargs="*")
    ap.add_argument("--fps", type=float, default=None)
    ap.add_argument("--rotate", type=float, default=0.0)
    ap.add_argument("--frame", action="store_true", help="per-frame poses instead of stable poses")
    ap.add_argument("--from-cue", type=float, default=None,
                    help="count segments with cues only from the first cue + this many seconds")
    ap.add_argument("--gestures", action="store_true", help="gestures + arbiter: actions per segment")
    ap.add_argument("--expect", action="store_true",
                    help="check tests/expectations at every condition (native/26 fps x 0/+-30 deg)")
    args = ap.parse_args(argv)
    paths = args.recordings or [str(p) for p in RECORDINGS[-1:] + GESTI_RECORDINGS[:1]]
    if args.expect:
        bad = 0
        for p in paths:
            exp = load_expectations(p)
            if exp is None:
                print(f"{Path(p).name}: nessuna aspettativa")
                continue
            for fps, rot in CONDITIONS:
                res = run_pipeline(p, fps=fps, rotate=rot, unpause_segments=True)
                failures, invalid = check_expectations(res, exp)
                known = known_failures(res, exp)
                bad += len(failures)
                print(f"{Path(p).name} {condition_name(fps, rot)}: {len(failures)} errori, "
                      f"{len(known)} NOTI, {len(invalid)} segmenti INVALID")
                for line in failures + [f"  NOTO {x}" for x in known] + [f"  INVALID {x}" for x in invalid]:
                    print("  " + line)
        raise SystemExit(1 if bad else 0)
    if args.gestures:
        for p in paths:
            res = run_pipeline(p, fps=args.fps, rotate=args.rotate)
            print(f"\n{Path(p).name}  fps={res.fps:.1f}  rotate={args.rotate:+.0f}")
            print(format_actions(res.per_segment()))
        return
    for p in paths:
        res = run_pipeline(p, fps=args.fps, rotate=args.rotate, gestures_factory=False)
        print(format_shares(pose_shares(res, args.frame, args.from_cue),
                            f"\n{Path(p).name}  fps={res.fps:.1f}  rotate={args.rotate:+.0f}"))


if __name__ == "__main__":
    main()
