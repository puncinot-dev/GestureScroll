"""Data types shared by every v2 module.

The flow is one direction: tracker -> RawHand/FrameObs -> features (HandFeatures) -> poses
(PoseFrame) -> temporal (StablePose) -> gestures (Intent, GestureStatus) -> arbiter -> actions,
and the engine publishes a FrameReport per frame to the overlay, preview, diag and recorder.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RawHand:            # from the tracker
    label: str            # "Right"/"Left" (real hand, after the mirror inversion)
    score: float          # handedness confidence
    lm: list              # 21 x (x, y, z) normalised image landmarks
    world: list | None = None  # 21 x (x, y, z) metric world landmarks (None in old recordings)
    track_id: int = 0     # position-continuity id (0 if unknown)


@dataclass
class FrameObs:
    t: float              # capture time, time.monotonic()
    frame: object | None  # BGR ndarray (None in replay)
    hands: list           # [RawHand]
    fps: float = 0.0


@dataclass
class HandFeatures:
    raw: RawHand
    flex: dict            # {"index","middle","ring","pinky"} -> total flexion in degrees
    flex_parts: dict      # finger -> (mcp_deg, pip_deg, dip_deg)
    thumb_ext: float      # thumb straightness 0..1 (chord/bone length, points 1-2-3-4, aspect-corrected 3D)
    thumb_out: float      # distance thumb tip(4) to middle PIP(10) / knuckle width
    thumb_dir: tuple      # unit (dx, dy) in aspect-corrected image space, thumb MCP(2)->tip(4); dy<0 = up
    width: float          # knuckle-row width |5-17| (aspect-corrected 3D); the unit for every distance
    center: tuple         # mean of points 5, 9, 13, 17 in aspect-corrected image units (x*A, y)
    pinch: float          # |4-8| / width
    wrist_y: float        # raw lm[0].y (>= ~0.97 = at or below the bottom edge)
    facing: float         # palm normal z (from 5, 17 and 0/9), >0 = palm towards the camera
    probs: dict = field(default_factory=dict)  # HaGRID probabilities {label: p} (empty if the model is unavailable)


@dataclass
class PoseFrame:
    label: str            # "fist"|"two_up"|"open"|"thumb_up"|"thumb_down"|"pinch"|"timeout"|"other"
    evidence: dict = field(default_factory=dict)  # e.g. {"fist_geo": True, "fist_model": 0.8, ...}


@dataclass
class StablePose:
    label: str            # debounced label ("none" = no stable pose)
    since: float          # when it became stable
    candidate: str        # what is building up ("" = nothing)
    progress: float       # 0..1 progress of the candidate towards becoming stable
    hand_present: bool
    lost_for: float       # seconds since the primary hand was last seen (0 while seen)


@dataclass
class FrameContext:
    t: float
    hands: list           # [HandFeatures], every hand
    primary: object       # HandFeatures | None, the selected hand (profile.hand)
    pose: StablePose      # of the primary hand
    poseframe: object     # PoseFrame | None, raw per-frame pose of the primary hand
    profile: object       # Profile


@dataclass
class Intent:
    gesture: str          # name of the producing gesture
    action: str           # see the action table in the design
    continuous: bool      # True for holds (re-sent each frame while active)
    group: str            # "scroll" | "system" | "control"


@dataclass
class GestureStatus:
    name: str
    phase: str            # "off"|"idle"|"candidate"|"active"|"cooldown"
    progress: float       # 0..1
    detail: str = ""      # short Italian text for the overlay/preview, e.g. "pugno 60%"


@dataclass
class FrameReport:
    obs: FrameObs
    ctx: FrameContext
    statuses: list        # [GestureStatus]
    actions: list         # actions actually executed this frame
    suppressed: list      # [(action, reason)]
    app_state: str        # "on"|"paused"|"lost"|"retrying"


POSE_LABELS = ("fist", "two_up", "open", "thumb_up", "thumb_down", "pinch", "timeout", "other")
