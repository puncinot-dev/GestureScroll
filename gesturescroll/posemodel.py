"""Hand-pose classifier trained offline on HaGRID v2 landmarks (see tools/train_pose.py).

Runs with numpy only: a small MLP whose weights live in models/pose_mlp.npz.
Input: the 21 MediaPipe landmarks as (x, y) in *pixel-proportional* units
(webcam x multiplied by width/height), so angles are real.
"""
from pathlib import Path

import numpy as np

WRIST, MIDDLE_MCP, INDEX_MCP, PINKY_MCP = 0, 9, 5, 17


def features(pts):
    """(21,2) -> 42 numbers: shape in a hand-aligned frame (rotation, size and mirror removed)
    plus the hand's direction (cos, sin), which tells e.g. like from dislike."""
    p = np.asarray(pts, dtype=np.float64)[:, :2]
    p = p - p[WRIST]
    axis = p[MIDDLE_MCP]
    size = np.hypot(*axis)
    if size < 1e-9:
        return None
    ang = np.arctan2(axis[0], -axis[1])         # 0 = fingers pointing up in the image
    c, s = np.cos(ang), np.sin(ang)
    rot = np.array([[c, s], [-s, c]])            # rotates the wrist->middle axis onto "up"
    q = (p @ rot.T) / size
    if q[INDEX_MCP, 0] < q[PINKY_MCP, 0]:        # same layout for left/right hands and palm/back
        q[:, 0] = -q[:, 0]
    return np.concatenate([q[1:].ravel(), [np.cos(ang), np.sin(ang)]])


class PoseModel:
    def __init__(self, path):
        d = np.load(path, allow_pickle=False)
        self.classes = [str(c) for c in d["classes"]]
        self.mean, self.std = d["mean"], d["std"]
        self.layers = [(d[f"W{i}"], d[f"b{i}"]) for i in range(int(d["n_layers"]))]

    def proba(self, pts):
        f = features(pts)
        if f is None:
            return None
        h = (f - self.mean) / self.std
        for i, (W, b) in enumerate(self.layers):
            h = h @ W + b
            if i < len(self.layers) - 1:
                h = np.maximum(h, 0.0)
        e = np.exp(h - h.max())
        return e / e.sum()

    def predict(self, pts):
        p = self.proba(pts)
        if p is None:
            return None, 0.0
        i = int(p.argmax())
        return self.classes[i], float(p[i])


def webcam_points(lm, width=640, height=360):
    """MediaPipe landmarks (normalized to the frame) -> pixel-proportional (21,2)."""
    return np.array([[q[0] * width / height, q[1]] for q in lm])


def load_default():
    path = Path(__file__).resolve().parent.parent / "models" / "pose_mlp.npz"
    return PoseModel(path) if path.exists() else None


_DEFAULT = []
# Per-frame cache: the last landmarks object and its probabilities. Features, poses and the
# old gestures all ask for the same hand in the same frame; the MLP runs once.
_LAST = [None, None]


def _model():
    if not _DEFAULT:
        _DEFAULT.append(load_default())
    return _DEFAULT[0]


def probs(lm) -> dict:
    """{class: probability} for this frame's hand ({} if the model file is missing).
    Computed once per landmarks object, however many callers ask."""
    if lm is None:
        return {}
    if _LAST[0] is lm and _LAST[1] is not None:
        return _LAST[1]
    m = _model()
    p = None if m is None else m.proba(webcam_points(lm))
    res = {} if p is None else {c: float(v) for c, v in zip(m.classes, p)}
    _LAST[0], _LAST[1] = lm, res
    return res


def top(prob: dict):
    """(class, probability) of the most likely class, (None, 0.0) if empty."""
    if not prob:
        return None, 0.0
    c = max(prob, key=prob.get)
    return c, prob[c]


def classify(lm):
    """(class, probability) for this frame's hand, computed once even if several gestures ask."""
    return top(probs(lm))
