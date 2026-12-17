"""MrCaptions – Professional Smooth Animation Engine (39 Presets, 12 Easings, Natural Settle & Staggered Choreography).

Integrates directly into `acs/motion.py` keyframes so every animation previews at 60 FPS
and exports identically through FFmpeg.
"""
from __future__ import annotations

import math

from . import motion as M
from . import sequence as Q

# ============================================================================
# 1. ALL 39 SMOOTH ANIMATION PRESETS (5 CATEGORIES)
# ============================================================================
SMOOTH_PRESETS = [
    # --- CINEMATIC (8) ---
    ("slow_fade",           "Slow Fade",             "Cinematic",   "smoother_step"),
    ("smooth_zoom",         "Smooth Zoom",           "Cinematic",   "cinematic"),
    ("gentle_float",        "Gentle Float",          "Cinematic",   "spline"),
    ("soft_slide",          "Soft Slide",            "Cinematic",   "cinematic"),
    ("slow_drift",          "Slow Drift",            "Cinematic",   "smoother_step"),
    ("cinematic_reveal",    "Cinematic Reveal",      "Cinematic",   "cinematic"),
    ("smooth_push",         "Smooth Push",           "Cinematic",   "io"),
    ("elegant_pullback",    "Elegant Pullback",      "Cinematic",   "out"),
    # --- DOCUMENTARY (10) ---
    ("photo_reveal",        "Photo Reveal",          "Documentary", "cinematic"),
    ("newspaper_unfold",    "Newspaper Unfold",      "Documentary", "cinematic"),
    ("evidence_card_fly_in","Evidence Card Fly-In",  "Documentary", "back"),
    ("photo_stack_reveal",  "Photo Stack Reveal",    "Documentary", "cinematic"),
    ("string_draw",         "String Draw",           "Documentary", "smoother_step"),
    ("pin_drop",            "Pin Drop",              "Documentary", "spring"),
    ("headline_reveal",     "Headline Reveal",       "Documentary", "cinematic"),
    ("classified_file_open","Classified File Open",  "Documentary", "dramatic"),
    ("timeline_draw",       "Timeline Draw",         "Documentary", "smoother_step"),
    ("map_route_reveal",    "Map Route Reveal",      "Documentary", "cinematic"),
    # --- 3D MOTION (7) ---
    ("3d_flip",             "3D Flip",               "3D Motion",   "cinematic"),
    ("perspective_slide",   "Perspective Slide",     "3D Motion",   "cinematic"),
    ("3d_card_reveal",      "3D Card Reveal",        "3D Motion",   "back"),
    ("depth_parallax",      "Depth Parallax",        "3D Motion",   "spline"),
    ("floating_layers",     "Floating Layers",       "3D Motion",   "spline"),
    ("smooth_orbit",        "Smooth Orbit",          "3D Motion",   "spline"),
    ("perspective_push",    "Perspective Push",      "3D Motion",   "dramatic"),
    # --- DYNAMIC (7) ---
    ("whip_slide",          "Whip Slide",            "Dynamic",     "snap"),
    ("snap_zoom",           "Snap Zoom",             "Dynamic",     "snap"),
    ("fast_push",           "Fast Push",             "Dynamic",     "snap"),
    ("impact_reveal",       "Impact Reveal",         "Dynamic",     "spring"),
    ("speed_ramp",          "Speed Ramp",            "Dynamic",     "dramatic"),
    ("motion_blur_entrance","Motion Blur Entrance",  "Dynamic",     "snap"),
    ("dynamic_shake",       "Dynamic Shake",         "Dynamic",     "lin"),
    # --- TEXT (7) ---
    ("typewriter",          "Typewriter",            "Text",        "lin"),
    ("word_reveal",         "Word Reveal",           "Text",        "cinematic"),
    ("character_stagger",   "Character Stagger",     "Text",        "out"),
    ("line_by_line_reveal", "Line-by-Line Reveal",   "Text",        "cinematic"),
    ("smooth_tracking",     "Smooth Tracking",       "Text",        "smoother_step"),
    ("mask_reveal",         "Mask Reveal",           "Text",        "cinematic"),
    ("kinetic_typography",  "Kinetic Typography",    "Text",        "back"),
]
PRESET_BY_ID = {p[0]: {"id": p[0], "name": p[1], "cat": p[2], "ease": p[3]} for p in SMOOTH_PRESETS}

EASING_CHOICES = [
    ("cinematic",     "Cinematic Bezier (Natural Decel)"),
    ("smoother_step", "Smoother Step (Ultra-Fluid)"),
    ("smooth_step",   "Smooth Step"),
    ("io",            "Ease In-Out"),
    ("in",            "Ease In"),
    ("out",           "Ease Out"),
    ("spline",        "Smooth Spline (Catmull-Rom)"),
    ("spring",        "Spring (Natural Settle)"),
    ("back",          "Back (Controlled Overshoot)"),
    ("snap",          "Snap (Fast Dynamic)"),
    ("dramatic",      "Dramatic Curve"),
    ("elastic",       "Elastic"),
    ("bounce",        "Bounce"),
    ("lin",           "Linear"),
    ("hold",          "Hold (Stepped)"),
]


# ============================================================================
# 2. APPLY ANY OF THE 39 SMOOTH ANIMATION PRESETS WITH NATURAL SETTLE
# ============================================================================
def apply_smooth_animation(
    clip: dict,
    preset_id: str,
    duration: float | None = None,
    start_delay: float = 0.0,
    end_delay: float = 0.0,
    direction: float = 1.0,
    intensity: float = 1.0,
    easing: str | list | None = None,
    motion_blur: bool = False,
    anchor: tuple[float, float] = (0.5, 0.5),
) -> dict:
    """Apply a smooth, natural, keyframe-based animation preset to `clip` (or text layer dict)."""
    spec = PRESET_BY_ID.get(preset_id) or PRESET_BY_ID["cinematic_reveal"]
    pid = spec["id"]
    ease = easing if easing else spec["ease"]
    amp = max(0.15, min(2.2, float(intensity)))
    sgn = 1.0 if float(direction) >= 0 else -1.0

    # Support both video/overlay clips (`in`/`out`) and text overlay layers (`s`/`e`)
    is_text_layer = ("kind" in clip and clip.get("kind") == "text")
    clip_dur = max(0.4, float(clip.get("e", 3.0) - clip.get("s", 0.0)) if is_text_layer else float(Q.dur(clip) or 3.0))
    t0 = max(0.0, min(clip_dur * 0.45, float(start_delay)))
    t_end = max(t0 + 0.35, clip_dur - max(0.0, float(end_delay)))
    anim_d = float(duration) if (duration is not None and duration > 0.1) else min(0.85, (t_end - t0) * 0.38)
    t_in = min(t_end, t0 + anim_d)

    tr = clip.setdefault("tf", dict(M.DEF))
    bx = float(tr.get("x", 0.0))
    by = float(tr.get("y", 0.0))
    bs = float(tr.get("s", 1.0))
    br = float(tr.get("r", 0.0))

    def _k(pairs, e=ease):
        return [[round(t, 3), round(v, 4), e] for t, v in pairs]

    kf = dict(clip.get("kf") or {})
    for prop in ("x", "y", "s", "r", "o"):
        kf.pop(prop, None)

    # Always provide gentle continuous living settle after entrance (avoids dead-stop mechanical look)
    settle_s = bs * (1.0 + 0.035 * amp)

    if pid == "slow_fade":
        kf["o"] = _k([(t0, 0.0), (t_in, 1.0), (t_end, 1.0)], ease)
        kf["s"] = _k([(t0, bs), (t_end, settle_s)], "smoother_step")
    elif pid in ("smooth_zoom", "smooth_push", "cinematic_reveal", "photo_reveal", "headline_reveal"):
        z0 = bs * (0.90 if pid != "smooth_zoom" else 1.0)
        kf["s"] = _k([(t0, z0), (t_in, bs * (1.0 + 0.05 * amp)), (t_end, bs * (1.0 + 0.12 * amp))], ease)
        kf["o"] = _k([(t0, 0.0), (min(t_in, t0 + 0.35), 1.0), (t_end, 1.0)], "out")
        kf["x"] = _k([(t0, bx), (t_end, bx)], "lin")
        kf["y"] = _k([(t0, by), (t_end, by)], "lin")
    elif pid == "elegant_pullback":
        kf["s"] = _k([(t0, bs * (1.0 + 0.18 * amp)), (t_end, bs)], ease)
        kf["o"] = _k([(t0, 0.0), (min(t_in, t0 + 0.35), 1.0), (t_end, 1.0)], "out")
    elif pid in ("gentle_float", "slow_drift", "floating_layers", "depth_parallax"):
        dx = 0.024 * amp * sgn
        dy = 0.018 * amp
        kf["x"] = _k([(t0, bx - dx), ((t0 + t_end) * 0.5, bx + dx * 0.5), (t_end, bx + dx)], "spline")
        kf["y"] = _k([(t0, by + dy), ((t0 + t_end) * 0.5, by - dy * 0.6), (t_end, by + dy * 0.4)], "spline")
        kf["s"] = _k([(t0, bs * 1.04), ((t0 + t_end) * 0.5, bs * (1.0 + 0.07 * amp)), (t_end, bs * 1.05)], "spline")
        kf["r"] = _k([(t0, br - 1.2 * amp * sgn), (t_end, br + 1.2 * amp * sgn)], "spline")
    elif pid in ("soft_slide", "perspective_slide", "map_route_reveal", "timeline_draw"):
        dx = 0.24 * amp * sgn
        kf["x"] = _k([(t0, bx - dx), (t_in, bx), (t_end, bx + 0.015 * amp * sgn)], ease)
        kf["y"] = _k([(t0, by), (t_end, by)], "lin")
        kf["s"] = _k([(t0, bs * (0.94 if pid == "perspective_slide" else 1.0)), (t_in, bs), (t_end, settle_s)], ease)
        kf["o"] = _k([(t0, 0.0), (min(t_in, t0 + 0.28), 1.0), (t_end, 1.0)], "out")
    elif pid in ("newspaper_unfold", "classified_file_open", "3d_flip", "3d_card_reveal"):
        ang = 12.0 * amp * sgn
        kf["r"] = _k([(t0, br - ang), (t_in, br), (t_end, br + 1.4 * sgn)], ease)
        kf["s"] = _k([(t0, bs * 0.72), (t_in, bs), (t_end, settle_s)], ease)
        kf["y"] = _k([(t0, by + 0.08 * amp), (t_in, by), (t_end, by)], ease)
        kf["o"] = _k([(t0, 0.0), (min(t_in, t0 + 0.25), 1.0), (t_end, 1.0)], "out")
    elif pid in ("evidence_card_fly_in", "photo_stack_reveal", "pin_drop", "impact_reveal"):
        kf["s"] = _k([(t0, bs * (1.28 if pid == "pin_drop" else 0.78)), (t_in, bs), (t_end, settle_s)], ease)
        kf["y"] = _k([(t0, by - 0.16 * amp), (t_in, by), (t_end, by)], ease)
        kf["r"] = _k([(t0, br - 5.0 * sgn), (t_in, br), (t_end, br + 1.0 * sgn)], ease)
        kf["o"] = _k([(t0, 0.0), (min(t_in, t0 + 0.20), 1.0), (t_end, 1.0)], "out")
    elif pid in ("string_draw", "mask_reveal"):
        kf["s"] = _k([(t0, bs * 0.86), (t_in, bs), (t_end, bs * 1.02)], ease)
        kf["o"] = _k([(t0, 0.0), (t_in, 1.0), (t_end, 1.0)], ease)
    elif pid in ("smooth_orbit", "perspective_push"):
        kf["s"] = _k([(t0, bs * 1.02), ((t0 + t_end) * 0.5, bs * (1.0 + 0.12 * amp)), (t_end, bs * 1.06)], "spline")
        kf["x"] = _k([(t0, bx - 0.04 * amp * sgn), (t_end, bx + 0.04 * amp * sgn)], "spline")
        kf["r"] = _k([(t0, br - 2.6 * amp * sgn), (t_end, br + 2.6 * amp * sgn)], "spline")
    elif pid in ("whip_slide", "motion_blur_entrance"):
        wt = min(t_in, t0 + 0.26)
        kf["x"] = _k([(t0, bx - 0.42 * amp * sgn), (wt, bx), (t_end, bx + 0.02 * amp * sgn)], "snap")
        kf["s"] = _k([(t0, bs * 1.08), (wt, bs), (t_end, settle_s)], "snap")
        kf["o"] = _k([(t0, 0.0), (min(wt, t0 + 0.12), 1.0), (t_end, 1.0)], "out")
    elif pid in ("snap_zoom", "fast_push", "speed_ramp"):
        wt = min(t_in, t0 + 0.28)
        kf["s"] = _k([(t0, bs * 0.82), (wt, bs * (1.0 + 0.14 * amp)), (t_end, bs * (1.0 + 0.18 * amp))], ease)
        kf["o"] = _k([(t0, 0.0), (min(wt, t0 + 0.14), 1.0), (t_end, 1.0)], "out")
    elif pid == "dynamic_shake":
        steps = 10
        sh = 0.024 * amp
        xs, ys, rs = [], [], []
        for k_i in range(steps + 1):
            tk = t0 + (t_end - t0) * k_i / float(steps)
            decay = max(0.25, 1.0 - k_i / float(steps))
            xs.append((tk, bx + math.sin(k_i * 2.4) * sh * decay))
            ys.append((tk, by + math.cos(k_i * 1.9) * sh * 0.8 * decay))
            rs.append((tk, br + math.sin(k_i * 1.5) * 2.0 * amp * decay))
        kf["s"] = _k([(t0, bs * 1.08), (t_end, bs * 1.05)], "lin")
        kf["x"] = _k(xs, "lin")
        kf["y"] = _k(ys, "lin")
        kf["r"] = _k(rs, "lin")
    else:  # Text presets (typewriter, word_reveal, character_stagger, line_by_line_reveal, smooth_tracking, kinetic_typography)
        kf["s"] = _k([(t0, bs * (0.86 if pid == "kinetic_typography" else 0.96)), (t_in, bs), (t_end, bs * 1.03)], ease)
        kf["y"] = _k([(t0, by + 0.04 * amp), (t_in, by), (t_end, by)], ease)
        kf["o"] = _k([(t0, 0.0), (min(t_in, t0 + 0.30), 1.0), (t_end, 1.0)], ease)
        clip["text_anim"] = pid

    clip["kf"] = kf
    clip["smooth_anim_meta"] = {
        "preset": pid,
        "category": spec["cat"],
        "easing": ease,
        "duration": round(anim_d, 3),
        "start_delay": round(t0, 3),
        "end_delay": round(float(end_delay), 3),
        "intensity": round(amp, 2),
        "motion_blur": bool(motion_blur),
        "anchor": [float(anchor[0]), float(anchor[1])],
    }
    return clip["smooth_anim_meta"]


# ============================================================================
# 3. STAGGERED SEQUENTIAL CHOREOGRAPHY ACROSS MULTIPLE LAYERS
# ============================================================================
def apply_staggered_sequence(
    clips: list[dict],
    preset_id: str = "evidence_card_fly_in",
    stagger_delay: float = 0.40,
    duration: float = 0.65,
    intensity: float = 1.0,
    easing: str | None = None,
) -> int:
    """Apply staggered sequential entrance animations across a list of layers (e.g. 0.0s, 0.4s, 0.8s, 1.2s...)."""
    if not clips:
        return 0
    for idx, cl in enumerate(clips):
        apply_smooth_animation(
            cl,
            preset_id=preset_id,
            duration=duration,
            start_delay=round(idx * max(0.0, float(stagger_delay)), 3),
            direction=(1.0 if idx % 2 == 0 else -1.0),
            intensity=intensity,
            easing=easing,
        )
    return len(clips)
