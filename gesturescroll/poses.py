"""Per-frame pose of one hand (PoseFrame) from its HandFeatures.

Rules are checked in order and the first match wins:
thumb -> fist -> two_up -> timeout -> open -> pinch -> other.
Geometry decides; the HaGRID model only adds votes where the audit found it reliable (two_up,
like/dislike presence, the timeout T), and never decides a thumb's direction or a fist alone.
Every threshold comes from Profile.poses (see profile.DEFAULT_POSES).
"""
from __future__ import annotations

from .types import HandFeatures, PoseFrame

FOUR = ("index", "middle", "ring", "pinky")


def _p(probs, *names):
    return sum(probs.get(n, 0.0) for n in names)


def _get(cfg, key):
    """cfg: a Profile, or a plain dict of pose thresholds (tests, calibration)."""
    if hasattr(cfg, "pose"):
        return cfg.pose(key)
    from .profile import DEFAULT_POSES
    return cfg.get(key, DEFAULT_POSES[key]) if cfg is not None else DEFAULT_POSES[key]


def classify(f: HandFeatures, cfg=None) -> PoseFrame:
    g = lambda k: _get(cfg, k)  # noqa: E731
    flex, probs = f.flex, f.probs or {}
    fl = [flex[k] for k in FOUR]
    least = min(fl)
    ev = {"flex": tuple(round(x) for x in fl)}

    # --- thumb up / down: shape (or the model's like/dislike presence), direction from geometry
    dy = f.thumb_dir[1]
    thumb_geo = (least >= g("thumb_fold_deg") and f.thumb_ext >= g("thumb_ext_min")
                 and f.thumb_out >= g("thumb_out_min") and f.facing >= g("thumb_facing_min"))
    p_thumb = _p(probs, "like", "dislike")
    thumb_model = p_thumb >= g("thumb_model_p") and least >= g("thumb_model_fold_deg")
    ev.update(thumb_geo=thumb_geo, thumb_model=round(p_thumb, 2), thumb_dy=round(dy, 2))
    if thumb_geo or thumb_model:
        if dy <= g("thumb_up_dy"):
            return PoseFrame("thumb_up", ev)
        if dy >= g("thumb_down_dy"):
            return PoseFrame("thumb_down", ev)
    # a thumb sticking out (sideways, or not far enough to be a thumb pose) is still not a fist
    is_thumb = (least >= g("thumb_fold_deg") and f.thumb_ext >= g("thumb_ext_min")
                and f.thumb_out >= min(g("thumb_out_min"), g("fist_thumb_out_max"))
                and f.facing >= g("thumb_facing_min"))

    # --- fist
    fold = g("fold_deg")
    fist_geo = (all(x >= fold for x in fl) and least >= g("fist_min_deg")
                and f.thumb_out < g("fist_thumb_out_max") and f.facing >= g("fist_facing_min"))
    p_fist = probs.get("fist", 0.0)
    fist_model = p_fist >= g("fist_model_p") and least >= g("fist_model_deg")
    ev.update(fist_geo=fist_geo, fist_model=round(p_fist, 2))
    if (fist_geo or fist_model) and not is_thumb:
        return PoseFrame("fist", ev)

    # --- two fingers up (index + middle extended, ring + pinky folded)
    ext = g("ext_deg")
    rp = min(flex["ring"], flex["pinky"])
    im = max(flex["index"], flex["middle"])
    two_geo = im <= ext and rp >= g("two_up_rp_deg")
    p_two = _p(probs, "two_up", "peace", "two_up_inverted")
    two_model = (p_two >= g("two_up_model_p") and rp >= g("two_up_model_rp_deg")
                 and im <= g("two_up_model_im_deg"))
    ev.update(two_geo=two_geo, two_model=round(p_two, 2))
    if two_geo or two_model:
        return PoseFrame("two_up", ev)

    # --- the T (time-out): the model is reliable here, and the flat T hand is also "open"
    p_t = _p(probs, "timeout", "xsign")
    ev["timeout"] = round(p_t, 2)
    if p_t >= g("timeout_p"):
        return PoseFrame("timeout", ev)

    # --- open palm
    if max(fl) <= g("open_deg"):
        return PoseFrame("open", ev)

    # --- pinch (thumb tip on index tip, not a fist)
    ev["pinch"] = round(f.pinch, 2)
    if f.pinch <= g("pinch_max") and flex["middle"] + flex["ring"] + flex["pinky"] < g("pinch_fold_sum_deg"):
        return PoseFrame("pinch", ev)

    return PoseFrame("other", ev)
