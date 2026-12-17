"""MrCaptions – AI Cinematic Director & Professional Camera Motion Engine.

Integrates directly into MrCaptions' existing clip model (`acs/motion.py`, `acs/transitions.py`,
`acs/sequence.py`) so every movement previews smoothly in real time and exports via FFmpeg.
"""
from __future__ import annotations

import json
import math
import os
import re
from typing import Any

import numpy as np

from . import motion as M
from . import sequence as Q
from . import transitions as TR

# ============================================================================
# 1. PROFESSIONAL CAMERA MOVEMENT LIBRARY (42 Presets · 4 Categories)
# ============================================================================
CAMERA_MOVEMENTS = [
    # --- BASIC CAMERA (10) ---
    ("zoom_in",            "Zoom In",               "Basic",     "io"),
    ("zoom_out",           "Zoom Out",              "Basic",     "io"),
    ("pan_left",           "Pan Left",              "Basic",     "io"),
    ("pan_right",          "Pan Right",             "Basic",     "io"),
    ("tilt_up",            "Tilt Up",               "Basic",     "io"),
    ("tilt_down",          "Tilt Down",             "Basic",     "io"),
    ("push_in",            "Push In",               "Basic",     "cinematic"),
    ("pull_out",           "Pull Out",              "Basic",     "cinematic"),
    ("diagonal_pan",       "Diagonal Pan",          "Basic",     "io"),
    ("static",             "Static Camera",         "Basic",     "lin"),
    # --- CINEMATIC CAMERA (13) ---
    ("dolly_in",           "Dolly In",              "Cinematic", "cinematic"),
    ("dolly_out",          "Dolly Out",             "Cinematic", "cinematic"),
    ("truck_left",         "Truck Left",            "Cinematic", "io"),
    ("truck_right",        "Truck Right",           "Cinematic", "io"),
    ("pedestal_up",        "Pedestal Up",           "Cinematic", "io"),
    ("pedestal_down",      "Pedestal Down",         "Cinematic", "io"),
    ("arc_left",           "Arc Left",              "Cinematic", "spline"),
    ("arc_right",          "Arc Right",             "Cinematic", "spline"),
    ("orbit_camera",       "Orbit Camera",          "Cinematic", "spline"),
    ("crane_up",           "Crane Up",              "Cinematic", "cinematic"),
    ("crane_down",         "Crane Down",            "Cinematic", "cinematic"),
    ("aerial_reveal",      "Aerial Reveal",         "Cinematic", "cinematic"),
    ("parallax_camera",    "Parallax Camera (2.5D)","Cinematic", "spline"),
    # --- DRAMATIC CAMERA (10) ---
    ("slow_suspense_zoom", "Slow Suspense Zoom",    "Dramatic",  "in"),
    ("dramatic_push_in",   "Dramatic Push In",      "Dramatic",  "dramatic"),
    ("crash_zoom",         "Crash Zoom",            "Dramatic",  "snap"),
    ("snap_zoom",          "Snap Zoom",             "Dramatic",  "snap"),
    ("reveal_shot",        "Reveal Shot",           "Dramatic",  "out"),
    ("focus_reveal",       "Focus Reveal",          "Dramatic",  "cinematic"),
    ("slow_pull_back",     "Slow Pull Back",        "Dramatic",  "out"),
    ("dutch_angle",        "Dutch Angle",           "Dramatic",  "io"),
    ("handheld_shake",     "Handheld Shake",        "Dramatic",  "lin"),
    ("subtle_drift",       "Subtle Camera Drift",   "Dramatic",  "spline"),
    # --- ACTION CAMERA (9) ---
    ("fast_tracking",      "Fast Tracking Shot",    "Action",    "out"),
    ("whip_pan",           "Whip Pan",              "Action",    "snap"),
    ("whip_tilt",          "Whip Tilt",             "Action",    "snap"),
    ("rapid_push_in",      "Rapid Push In",         "Action",    "snap"),
    ("rapid_pull_out",     "Rapid Pull Out",        "Action",    "snap"),
    ("dynamic_shake",      "Dynamic Shake",         "Action",    "lin"),
    ("impact_zoom",        "Impact Zoom",           "Action",    "snap"),
    ("speed_ramp_cam",     "Speed Ramp Camera",     "Action",    "dramatic"),
    ("motion_blur_trans",  "Motion Blur Transition","Action",    "snap"),
]
CAMERA_BY_ID = {m[0]: {"id": m[0], "name": m[1], "cat": m[2], "ease": m[3]} for m in CAMERA_MOVEMENTS}

# ============================================================================
# 2. SIMULATED CAMERA ANGLES & 2.5D PARALLAX (9 Presets)
# ============================================================================
CAMERA_ANGLES = [
    ("wide_shot",         "Wide Shot (Full Frame)",                 1.00,  0.00,  0.00,  0.0, 0.0),
    ("medium_shot",       "Medium Shot (1.18x)",                    1.18,  0.00, -0.02,  0.0, 0.0),
    ("close_up",          "Close-Up (1.38x · Subject)",             1.38,  0.00, -0.05,  0.0, 0.0),
    ("extreme_close_up",  "Extreme Close-Up (1.62x · Detail)",      1.62,  0.00, -0.07,  0.0, 0.0),
    ("low_angle_sim",     "Low Angle (Simulated Perspective)",      1.16,  0.00,  0.06, -1.2, 0.35),
    ("high_angle_sim",    "High Angle (Simulated Perspective)",     1.16,  0.00, -0.06,  1.2, -0.35),
    ("birds_eye_sim",     "Bird's Eye (Simulated Overhead)",        1.24,  0.00, -0.04,  0.0, -0.50),
    ("dutch_angle",       "Dutch Angle (Tilted Horizon)",           1.16,  0.00,  0.00, -6.5, 0.15),
    ("over_shoulder_sim", "Over-the-Shoulder (Simulated Framing)",  1.26,  0.07, -0.03,  1.5, 0.20),
]
ANGLE_BY_ID = {
    a[0]: {"id": a[0], "name": a[1], "scale": a[2], "x": a[3], "y": a[4], "rot": a[5], "persp": a[6]}
    for a in CAMERA_ANGLES
}

# ============================================================================
# 3. PROFESSIONAL SPEED PRESETS & SPEED RAMP CURVES
# ============================================================================
SPEED_PRESETS = [
    ("0.25x", "0.25x Super Slow Motion (Optical Flow)", 0.25),
    ("0.5x",  "0.5x Slow Motion",                       0.50),
    ("0.75x", "0.75x Smooth Slow",                      0.75),
    ("1x",    "1x Normal Speed",                        1.00),
    ("1.25x", "1.25x Crisp Pace",                       1.25),
    ("1.5x",  "1.5x Fast Pace",                         1.50),
    ("2x",    "2x Fast Motion",                         2.00),
    ("3x",    "3x High Speed",                          3.00),
    ("4x",    "4x Hyperlapse",                          4.00),
]

SPEED_CURVES = {
    "hero_impact": {
        "name": "Hero Impact (1x → 0.25x → 0.5x → 1.5x)",
        "points": [(0.0, 1.0), (0.28, 0.25), (0.65, 0.50), (1.0, 1.50)],
    },
    "fast_slow_fast": {
        "name": "Fast–Slow–Fast (2x → 0.4x → 2x)",
        "points": [(0.0, 2.0), (0.30, 0.40), (0.72, 0.40), (1.0, 2.0)],
    },
    "ramp_down": {
        "name": "Dramatic Slowdown (1.5x → 0.35x)",
        "points": [(0.0, 1.5), (0.45, 0.65), (1.0, 0.35)],
    },
    "ramp_up": {
        "name": "Build-Up Acceleration (0.5x → 2.2x)",
        "points": [(0.0, 0.5), (0.55, 1.15), (1.0, 2.2)],
    },
    "pulse_action": {
        "name": "Action Beat Pulse (1.8x → 0.5x → 1.6x → 0.6x)",
        "points": [(0.0, 1.8), (0.33, 0.50), (0.66, 1.60), (1.0, 0.60)],
    },
}

# ============================================================================
# 4. 10 READY-MADE CINEMATIC MOTION PACKS
# ============================================================================
MOTION_PACKS = [
    {
        "id": "crime_investigation",
        "name": "Crime Investigation",
        "desc": "Slow suspense zoom, evidence focus, dark reveal, subtle handheld movement.",
        "accent": "#EF4444",
        "moves": ["slow_suspense_zoom", "dramatic_push_in", "focus_reveal", "handheld_shake", "dutch_angle"],
        "transitions": ["match_cut", "blur_reveal", "cross_dissolve"],
        "intensity": 0.95,
        "depth": 0.35,
        "grade": {"br": -0.08, "ct": 1.24, "sat": 0.72, "temp": -0.22, "vig": 0.55},
    },
    {
        "id": "historical_epic",
        "name": "Historical Epic",
        "desc": "Slow dolly, panoramic movement, aerial reveal, 2.5D parallax.",
        "accent": "#EAB308",
        "moves": ["dolly_in", "aerial_reveal", "parallax_camera", "crane_up", "slow_pull_back"],
        "transitions": ["film_dissolve", "cross_dissolve", "smooth_camera_match"],
        "intensity": 0.90,
        "depth": 0.45,
        "grade": {"br": -0.03, "ct": 1.15, "sat": 0.74, "temp": 0.28, "vig": 0.40},
    },
    {
        "id": "action_war",
        "name": "Action & War",
        "desc": "Fast tracking, whip pan, impact shake, crash zoom & speed ramps.",
        "accent": "#F97316",
        "moves": ["fast_tracking", "whip_pan", "impact_zoom", "dynamic_shake", "crash_zoom"],
        "transitions": ["whip_pan", "motion_blur", "light_flash", "glitch"],
        "intensity": 1.25,
        "depth": 0.40,
        "speed_curve": "hero_impact",
        "grade": {"br": -0.06, "ct": 1.32, "sat": 0.88, "temp": 0.14, "vig": 0.50},
    },
    {
        "id": "mystery",
        "name": "Mystery",
        "desc": "Slow push-in, focus reveal, dark camera drift & subtle suspense.",
        "accent": "#8B5CF6",
        "moves": ["slow_suspense_zoom", "subtle_drift", "focus_reveal", "arc_left", "slow_pull_back"],
        "transitions": ["blur_reveal", "match_cut", "film_dissolve"],
        "intensity": 0.85,
        "depth": 0.40,
        "grade": {"br": -0.10, "ct": 1.22, "sat": 0.68, "temp": -0.32, "vig": 0.62},
    },
    {
        "id": "news_politics",
        "name": "News & Politics",
        "desc": "Newspaper zoom, portrait push-in, controlled pan & clean cuts.",
        "accent": "#38BDF8",
        "moves": ["push_in", "pan_right", "truck_left", "dramatic_push_in", "reveal_shot"],
        "transitions": ["cross_dissolve", "directional_wipe", "match_cut"],
        "intensity": 0.85,
        "depth": 0.25,
        "grade": {"br": 0.00, "ct": 1.16, "sat": 0.86, "temp": -0.10, "vig": 0.25},
    },
    {
        "id": "science_tech",
        "name": "Science & Technology",
        "desc": "Smooth orbit, object reveal, diagram zoom & clean parallax.",
        "accent": "#06B6D4",
        "moves": ["orbit_camera", "parallax_camera", "dolly_in", "arc_right", "pedestal_up"],
        "transitions": ["smooth_zoom", "smooth_camera_match", "cross_dissolve"],
        "intensity": 0.90,
        "depth": 0.50,
        "grade": {"br": 0.02, "ct": 1.18, "sat": 1.12, "temp": -0.20, "vig": 0.20},
    },
    {
        "id": "cinematic_storytelling",
        "name": "Cinematic Storytelling",
        "desc": "Wide-to-close continuity, slow pullback, emotional push-in.",
        "accent": "#F59E0B",
        "moves": ["dolly_in", "push_in", "slow_pull_back", "subtle_drift", "crane_down"],
        "transitions": ["film_dissolve", "cross_dissolve", "smooth_camera_match"],
        "intensity": 0.85,
        "depth": 0.35,
        "grade": {"br": -0.02, "ct": 1.14, "sat": 0.95, "temp": 0.16, "vig": 0.35},
    },
    {
        "id": "social_fast_cuts",
        "name": "Social Media Fast Cuts",
        "desc": "Snap zoom, quick pan, punch-in, rapid transitions for Reels & Shorts.",
        "accent": "#EC4899",
        "moves": ["snap_zoom", "rapid_push_in", "whip_pan", "impact_zoom", "rapid_pull_out"],
        "transitions": ["whip_zoom", "whip_pan", "light_flash", "push_left"],
        "intensity": 1.30,
        "depth": 0.30,
        "grade": {"br": 0.05, "ct": 1.24, "sat": 1.32, "temp": 0.08, "vig": 0.15},
    },
    {
        "id": "documentary_pro",
        "name": "Documentary Pro",
        "desc": "Subtle professional movement, smooth transitions, clean Netflix/Vox pacing.",
        "accent": "#22C55E",
        "moves": ["dolly_in", "subtle_drift", "pan_right", "slow_pull_back", "parallax_camera"],
        "transitions": ["cross_dissolve", "film_dissolve", "smooth_camera_match"],
        "intensity": 0.78,
        "depth": 0.30,
        "grade": {"br": 0.00, "ct": 1.12, "sat": 0.94, "temp": 0.06, "vig": 0.25},
    },
    {
        "id": "super_slow_motion",
        "name": "Super Slow Motion",
        "desc": "Slow-motion optical-flow footage, dramatic speed ramps & silky camera glide.",
        "accent": "#6366F1",
        "moves": ["speed_ramp_cam", "dolly_in", "orbit_camera", "slow_pull_back"],
        "transitions": ["film_dissolve", "blur_reveal", "smooth_zoom"],
        "intensity": 1.00,
        "depth": 0.45,
        "speed_curve": "hero_impact",
        "grade": {"br": -0.02, "ct": 1.18, "sat": 1.08, "temp": -0.08, "vig": 0.35},
    },
]
PACK_BY_ID = {p["id"]: p for p in MOTION_PACKS}


# ============================================================================
# 5. SUBJECT FOCAL-POINT ESTIMATION (NEVER CROP FACES/SUBJECTS)
# ============================================================================
def detect_focal_point(media_path: str) -> tuple[float, float]:
    """Fast saliency-based focal point estimation (returns normalized offset dx, dy in -0.18..+0.18
    from frame center so zoom/pan tracks the main subject/face instead of cropping it)."""
    if not media_path or not os.path.isfile(media_path):
        return (0.0, -0.03)
    low = media_path.lower()
    if not low.endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp")):
        return (0.0, -0.02)
    try:
        from PySide6.QtGui import QImage
        img = QImage(media_path)
        if img.isNull():
            return (0.0, -0.03)
        img = img.scaled(96, 54).convertToFormat(QImage.Format_RGB888)
        w, h = img.width(), img.height()
        ptr = img.bits()
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape((h, img.bytesPerLine()))[:, : w * 3].reshape((h, w, 3)).astype(np.float32)
        gray = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
        gx = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
        gy = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
        sal = gx + gy
        # Slight rule-of-thirds / upper-center face bias
        yy, xx = np.mgrid[0:h, 0:w]
        cx_b = np.exp(-((xx / max(1, w) - 0.5) ** 2) / 0.18)
        cy_b = np.exp(-((yy / max(1, h) - 0.38) ** 2) / 0.20)
        w_sal = sal * cx_b * cy_b
        tot = float(w_sal.sum())
        if tot < 1e-3:
            return (0.0, -0.03)
        fx = float((w_sal * (xx / max(1, w))).sum() / tot)
        fy = float((w_sal * (yy / max(1, h))).sum() / tot)
        # Convert subject position to pan offset needed to keep subject centered when zoomed
        dx = max(-0.14, min(0.14, (0.5 - fx) * 0.45))
        dy = max(-0.14, min(0.14, (0.5 - fy) * 0.45))
        return (round(dx, 4), round(dy, 4))
    except Exception:
        return (0.0, -0.03)


# ============================================================================
# 6. APPLY CAMERA MOVEMENT PRESET TO A CLIP (WITH KEYFRAMES & EASING)
# ============================================================================
def apply_camera_movement(
    clip: dict,
    move_id: str,
    intensity: float = 1.0,
    duration: float | None = None,
    direction: float = 1.0,
    easing: str | None = None,
    focal_point: tuple[float, float] | None = None,
    angle_id: str = "",
    depth_intensity: float = 0.0,
    preserve_base_scale: bool = False,
) -> dict:
    """Generate smooth, professional keyframes on `clip` for any of the 42 camera presets."""
    spec = CAMERA_BY_ID.get(move_id) or CAMERA_BY_ID["dolly_in"]
    mid = spec["id"]
    ease = easing or spec["ease"] or "io"
    amp = max(0.15, min(2.2, float(intensity)))
    sgn = 1.0 if float(direction) >= 0 else -1.0
    d = max(0.35, float(duration if duration is not None else Q.dur(clip) or 3.0))

    tr = clip.setdefault("tf", dict(M.DEF))
    base_s = float(tr.get("s", 1.0)) if preserve_base_scale else 1.0
    ang = ANGLE_BY_ID.get(angle_id) if angle_id else None
    if ang:
        base_s = base_s * float(ang["scale"])
    fx, fy = focal_point if focal_point is not None else detect_focal_point(clip.get("src") or "")
    if ang:
        fx = round(fx + float(ang["x"]), 4)
        fy = round(fy + float(ang["y"]), 4)
    base_r = float(ang["rot"]) if ang else 0.0
    ax = float(ang["x"]) if ang else 0.0  # the angle's own framing: moves start / end on it, not on the centre
    ay = float(ang["y"]) if ang else 0.0

    # Helper to build [t, val, ease] keyframe list
    def _k(pairs, e=ease):
        return [[round(t, 3), round(v, 4), e] for t, v in pairs]

    kf = dict(clip.get("kf") or {})
    for prop in ("x", "y", "s", "r"):
        kf.pop(prop, None)

    z_sm = 0.10 * amp
    z_md = 0.18 * amp
    z_lg = 0.30 * amp
    pan_sm = 0.035 * amp
    pan_md = 0.065 * amp

    if mid == "static":
        kf["s"] = _k([(0.0, base_s), (d, base_s)], "lin")
        kf["x"] = _k([(0.0, fx), (d, fx)], "lin")
        kf["y"] = _k([(0.0, fy), (d, fy)], "lin")
    elif mid in ("zoom_in", "push_in", "dolly_in"):
        z = z_sm if mid == "zoom_in" else z_md
        kf["s"] = _k([(0.0, base_s), (d, base_s * (1.0 + z))])
        kf["x"] = _k([(0.0, ax), (d, fx)])
        kf["y"] = _k([(0.0, ay), (d, fy)])
    elif mid in ("zoom_out", "pull_out", "dolly_out", "slow_pull_back"):
        z = z_sm if mid == "zoom_out" else z_md
        kf["s"] = _k([(0.0, base_s * (1.0 + z)), (d, base_s)])
        kf["x"] = _k([(0.0, fx), (d, ax)])
        kf["y"] = _k([(0.0, fy), (d, ay)])
    elif mid in ("pan_left", "truck_left"):
        s0 = max(base_s, 1.0 + pan_md * 2.2)
        kf["s"] = _k([(0.0, s0), (d, s0)])
        kf["x"] = _k([(0.0, ax + pan_md * sgn), (d, ax - pan_md * sgn)])
        kf["y"] = _k([(0.0, fy), (d, fy)])
    elif mid in ("pan_right", "truck_right"):
        s0 = max(base_s, 1.0 + pan_md * 2.2)
        kf["s"] = _k([(0.0, s0), (d, s0)])
        kf["x"] = _k([(0.0, ax - pan_md * sgn), (d, ax + pan_md * sgn)])
        kf["y"] = _k([(0.0, fy), (d, fy)])
    elif mid in ("tilt_up", "pedestal_up", "crane_up"):
        s0 = max(base_s, 1.0 + pan_md * 2.3)
        kf["s"] = _k([(0.0, s0), (d, s0 * (1.0 + (0.06 * amp if mid == "crane_up" else 0.0)))])
        kf["y"] = _k([(0.0, ay + pan_md * sgn), (d, ay - pan_md * sgn)])
        kf["x"] = _k([(0.0, fx), (d, fx)])
    elif mid in ("tilt_down", "pedestal_down", "crane_down"):
        s0 = max(base_s, 1.0 + pan_md * 2.3)
        kf["s"] = _k([(0.0, s0 * (1.0 + (0.06 * amp if mid == "crane_down" else 0.0))), (d, s0)])
        kf["y"] = _k([(0.0, ay - pan_md * sgn), (d, ay + pan_md * sgn)])
        kf["x"] = _k([(0.0, fx), (d, fx)])
    elif mid == "diagonal_pan":
        s0 = max(base_s, 1.0 + pan_md * 2.5)
        kf["s"] = _k([(0.0, s0), (d, s0 * (1.0 + 0.05 * amp))])
        kf["x"] = _k([(0.0, -pan_sm * sgn), (d, pan_sm * sgn)])
        kf["y"] = _k([(0.0, pan_sm * sgn), (d, -pan_sm * sgn)])
    elif mid in ("arc_left", "arc_right", "orbit_camera", "parallax_camera"):
        dir_m = -1.0 if mid == "arc_left" else 1.0
        dir_m *= sgn
        dep = max(0.25, float(depth_intensity or 0.45)) * amp
        s0 = max(base_s, 1.0 + 0.14 * amp)
        kf["s"] = _k([(0.0, s0 * 0.97), (d * 0.5, s0 * (1.0 + 0.08 * dep)), (d, s0 * 1.02)], "spline")
        kf["x"] = _k([(0.0, -pan_sm * dir_m), (d * 0.5, fx), (d, pan_sm * dir_m)], "spline")
        kf["y"] = _k([(0.0, fy + 0.018 * dep), (d * 0.5, fy - 0.014 * dep), (d, fy + 0.010 * dep)], "spline")
        kf["r"] = _k([(0.0, base_r - 2.2 * dep * dir_m), (d * 0.5, base_r), (d, base_r + 2.2 * dep * dir_m)], "spline")
    elif mid == "aerial_reveal":
        kf["s"] = _k([(0.0, base_s * (1.0 + z_lg)), (d, base_s * 1.02)], "cinematic")
        kf["y"] = _k([(0.0, 0.05 * amp), (d, -0.02 * amp)], "cinematic")
        kf["r"] = _k([(0.0, base_r - 1.5 * amp), (d, base_r)], "cinematic")
    elif mid in ("slow_suspense_zoom", "dramatic_push_in"):
        z = z_md if mid == "slow_suspense_zoom" else z_lg
        kf["s"] = _k([(0.0, base_s), (d * 0.7, base_s * (1.0 + z * 0.55)), (d, base_s * (1.0 + z))], ease)
        kf["x"] = _k([(0.0, ax), (d, fx)], ease)
        kf["y"] = _k([(0.0, ay), (d, fy)], ease)
    elif mid in ("crash_zoom", "snap_zoom", "rapid_push_in", "impact_zoom"):
        hit_t = min(0.28, d * 0.22)
        z = z_lg if mid in ("crash_zoom", "impact_zoom") else z_md
        kf["s"] = _k([(0.0, base_s), (hit_t, base_s * (1.0 + z)), (d, base_s * (1.0 + z * 1.12))], "snap")
        kf["x"] = _k([(0.0, ax), (hit_t, fx), (d, fx)], "snap")
        kf["y"] = _k([(0.0, ay), (hit_t, fy), (d, fy)], "snap")
        if mid == "impact_zoom":
            kf["r"] = _k([(0.0, base_r), (hit_t * 0.6, base_r + 2.8 * sgn), (hit_t * 1.4, base_r - 1.2 * sgn), (d, base_r)], "snap")
    elif mid in ("rapid_pull_out", "reveal_shot", "focus_reveal"):
        hit_t = min(0.35, d * 0.28) if mid == "rapid_pull_out" else d
        z = z_lg if mid == "rapid_pull_out" else z_md
        kf["s"] = _k([(0.0, base_s * (1.0 + z)), (hit_t, base_s * 1.02), (d, base_s)], ease)
        kf["x"] = _k([(0.0, fx), (d, ax)], ease)
        kf["y"] = _k([(0.0, fy), (d, ay)], ease)
    elif mid == "dutch_angle":
        kf["s"] = _k([(0.0, max(base_s, 1.14)), (d, max(base_s * 1.05, 1.22))], "io")
        kf["r"] = _k([(0.0, base_r - 5.5 * amp * sgn), (d, base_r - 8.0 * amp * sgn)], "io")
        kf["x"] = _k([(0.0, fx), (d, fx)], "io")
        kf["y"] = _k([(0.0, fy), (d, fy)], "io")
    elif mid in ("handheld_shake", "dynamic_shake"):
        steps = 8 if mid == "handheld_shake" else 14
        sh = 0.012 * amp if mid == "handheld_shake" else 0.028 * amp
        ra = 0.8 * amp if mid == "handheld_shake" else 2.2 * amp
        s0 = max(base_s, 1.08 + sh * 2.5)
        xs, ys, rs = [], [], []
        for k_i in range(steps + 1):
            t_k = d * k_i / float(steps)
            ph = k_i * 2.35
            xs.append((t_k, fx + math.sin(ph) * sh))
            ys.append((t_k, fy + math.cos(ph * 1.37) * sh * 0.8))
            rs.append((t_k, base_r + math.sin(ph * 0.9) * ra))
        kf["s"] = _k([(0.0, s0), (d, s0 * 1.04)], "lin")
        kf["x"] = _k(xs, "lin")
        kf["y"] = _k(ys, "lin")
        kf["r"] = _k(rs, "lin")
    elif mid == "subtle_drift":
        s0 = max(base_s, 1.08)
        kf["s"] = _k([(0.0, s0), (d * 0.5, s0 * (1.0 + 0.04 * amp)), (d, s0 * (1.0 + 0.07 * amp))], "spline")
        kf["x"] = _k([(0.0, fx - 0.018 * amp * sgn), (d * 0.5, fx + 0.010 * amp * sgn), (d, fx + 0.022 * amp * sgn)], "spline")
        kf["y"] = _k([(0.0, fy + 0.010 * amp), (d, fy - 0.012 * amp)], "spline")
    elif mid == "fast_tracking":
        s0 = max(base_s, 1.18)
        kf["s"] = _k([(0.0, s0), (d, s0 * 1.08)], "out")
        kf["x"] = _k([(0.0, -0.09 * amp * sgn), (d * 0.35, 0.02 * amp * sgn), (d, 0.08 * amp * sgn)], "out")
    elif mid in ("whip_pan", "motion_blur_trans"):
        s0 = max(base_s, 1.22)
        wt = min(0.24, d * 0.25)
        kf["s"] = _k([(0.0, s0), (wt, s0 * 1.04), (d, s0)], "snap")
        kf["x"] = _k([(0.0, -0.14 * amp * sgn), (wt, fx), (d, fx + 0.02 * amp * sgn)], "snap")
    elif mid == "whip_tilt":
        s0 = max(base_s, 1.22)
        wt = min(0.24, d * 0.25)
        kf["s"] = _k([(0.0, s0), (d, s0)], "snap")
        kf["y"] = _k([(0.0, 0.14 * amp * sgn), (wt, fy), (d, fy - 0.02 * amp * sgn)], "snap")
    elif mid == "speed_ramp_cam":
        kf["s"] = _k([(0.0, base_s), (d * 0.28, base_s * (1.0 + z_md)), (d * 0.70, base_s * (1.0 + z_md * 1.15)), (d, base_s * 1.04)], "dramatic")
        kf["x"] = _k([(0.0, ax), (d * 0.5, fx), (d, ax)], "dramatic")

    if base_r and "r" not in kf:
        kf["r"] = _k([(0.0, base_r), (d, base_r)], "lin")
    if ang:  # a move that leaves x or y alone still keeps the angle's framing
        if "x" not in kf and abs(ax) > 1e-6:
            kf["x"] = _k([(0.0, ax), (d, ax)], "lin")
        if "y" not in kf and abs(ay) > 1e-6:
            kf["y"] = _k([(0.0, ay), (d, ay)], "lin")

    clip["kf"] = kf
    clip["ken_burns"] = True
    clip["cinema_meta"] = {
        "move": mid,
        "angle": angle_id or "wide_shot",
        "intensity": round(amp, 2),
        "easing": ease,
        "focal": [fx, fy],
        "depth": round(float(depth_intensity), 2),
    }
    return clip["cinema_meta"]


# ============================================================================
# 7. IMAGE-TO-IMAGE CINEMATIC CONTINUITY ENGINE
# ============================================================================
def apply_image_sequence_continuity(
    clips: list[dict],
    intensity: float = 0.95,
    transition_pool: list[str] | None = None,
    depth_intensity: float = 0.35,
) -> int:
    """Apply continuous directional camera choreography across sequential images/B-roll clips:
    Wide Push -> Continuous Close-Up Push -> Slow Pull-Back Reveal -> Smooth Pan -> Parallax Orbit.
    Matches outgoing and incoming motion direction so there are NO abrupt zoom resets!"""
    if not clips:
        return 0
    choreography = [
        ("dolly_in",        1.0,  "cross_dissolve"),
        ("dramatic_push_in",1.0,  "smooth_camera_match"),
        ("slow_pull_back", -1.0,  "film_dissolve"),
        ("pan_right",       1.0,  "smooth_camera_match"),
        ("parallax_camera", 1.0,  "cross_dissolve"),
        ("dolly_out",      -1.0,  "film_dissolve"),
    ]
    trs = transition_pool or ["cross_dissolve", "film_dissolve", "smooth_camera_match"]
    for idx, cl in enumerate(clips):
        mv, dr, tr_def = choreography[idx % len(choreography)]
        apply_camera_movement(
            cl, mv, intensity=intensity, direction=dr,
            depth_intensity=depth_intensity,
        )
        if idx > 0:
            tr_choice = trs[(idx - 1) % len(trs)]
            cl["trans"] = TR.resolve_cinematic(tr_choice)
            cl["trans_d"] = round(min(0.55, max(0.20, Q.dur(cl) * 0.25)), 2)
    return len(clips)


# ============================================================================
# 8. PROFESSIONAL SPEED RAMP & OPTICAL-FLOW SLOW MOTION
# ============================================================================
def apply_speed_ramp(
    clip: dict,
    speed: float = 1.0,
    curve_id: str = "",
    optical_flow: bool = True,
    preserve_pitch: bool = True,
) -> dict:
    """Apply constant speed preset or multi-point speed ramp curve to a clip.
    On still images, applies animated slow camera glide instead of faking slow-motion frames."""
    is_img = bool((clip.get("info") or {}).get("image"))
    if is_img:
        apply_camera_movement(clip, "subtle_drift", intensity=0.85, easing="spline")
        clip["speed_meta"] = {"mode": "image_camera_glide", "note": "Still image animated with silky camera glide"}
        return clip["speed_meta"]

    if curve_id and curve_id in SPEED_CURVES:
        pts = SPEED_CURVES[curve_id]["points"]
        avg_sp = sum(v for _, v in pts) / max(1, len(pts))
        eff_sp = max(0.25, min(4.0, round(avg_sp, 3)))
        clip["speed"] = eff_sp
        d = max(0.3, Q.dur(clip))
        kf = dict(clip.get("kf") or {})
        kf["spd"] = [[round(frac * d, 3), round(val, 3), "io"] for frac, val in pts]
        clip["kf"] = kf
        clip["speed_meta"] = {
            "mode": "ramp",
            "curve_id": curve_id,
            "avg_speed": eff_sp,
            "optical_flow": bool(optical_flow and min(v for _, v in pts) < 0.9),
            "preserve_pitch": bool(preserve_pitch),
        }
        return clip["speed_meta"]

    sp = max(0.25, min(4.0, float(speed)))
    clip["speed"] = round(sp, 3)
    clip["speed_meta"] = {
        "mode": "constant",
        "speed": round(sp, 3),
        "optical_flow": bool(optical_flow and sp < 0.9),
        "preserve_pitch": bool(preserve_pitch),
    }
    return clip["speed_meta"]


def ffmpeg_speed_filter(clip: dict, target_fps: float = 30.0) -> tuple[str, str]:
    """Return (video_filter, audio_filter) strings for FFmpeg export honoring optical-flow slow motion."""
    sp = max(0.25, min(4.0, float(clip.get("speed") or 1.0)))
    meta = clip.get("speed_meta") or {}
    if abs(sp - 1.0) < 1e-3:
        return ("", "")
    vf = f"setpts={1.0 / sp:.4f}*PTS"
    if sp < 0.9 and meta.get("optical_flow", True):
        # Motion-compensated optical-flow interpolation for genuine smooth slow motion
        vf += f",minterpolate=fps={int(round(target_fps))}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"
    elif sp < 0.9:
        vf += f",tblend=all_mode=average,fps={int(round(target_fps))}"
    # Pitch-preserving atempo chain (FFmpeg atempo supports 0.5..2.0 per stage)
    af_stages = []
    rem = sp
    while rem < 0.5:
        af_stages.append("atempo=0.5")
        rem /= 0.5
    while rem > 2.0:
        af_stages.append("atempo=2.0")
        rem /= 2.0
    if abs(rem - 1.0) > 1e-3:
        af_stages.append(f"atempo={rem:.4f}")
    return (vf, ",".join(af_stages))


# ============================================================================
# 9. APPLY READY-MADE CINEMATIC MOTION PACK
# ============================================================================
def apply_motion_pack(
    win,
    pack_id: str,
    scope: str = "all",
    intensity: float | None = None,
    selected_clip: dict | None = None,
) -> dict:
    """Apply one of the 10 Cinematic Motion Packs cleanly to selected clip(s) or the whole timeline."""
    pack = PACK_BY_ID.get(pack_id)
    if not pack:
        raise ValueError(f"Unknown cinematic motion pack: {pack_id}")

    all_v = [c for c in (win.clips or []) if not Q.is_blank(c)] + [
        a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))
    ]
    if scope == "selected" and selected_clip is not None:
        targets = [selected_clip]
    else:
        targets = all_v
    if not targets:
        return {"ok": False, "error": "No video or image clips on timeline to animate."}

    amp = float(intensity) if intensity is not None else float(pack.get("intensity", 1.0))
    moves = pack["moves"]
    trs = pack["transitions"]
    grade = pack.get("grade") or {}
    dep = float(pack.get("depth", 0.35))
    scurve = pack.get("speed_curve") or ""

    for idx, cl in enumerate(targets):
        mv = moves[idx % len(moves)]
        dr = 1.0 if (idx % 2 == 0) else -1.0
        apply_camera_movement(cl, mv, intensity=amp, direction=dr, depth_intensity=dep)
        if grade:
            adj = dict(M.ADJ_DEF)
            adj.update(grade)
            cl["adj"] = adj
        if idx > 0 and trs:
            tr_id = trs[(idx - 1) % len(trs)]
            cl["trans"] = TR.resolve_cinematic(tr_id)
            cl["trans_d"] = round(min(0.55, max(0.18, Q.dur(cl) * 0.25)), 2)
        if scurve and not (cl.get("info") or {}).get("image"):
            apply_speed_ramp(cl, curve_id=scurve, optical_flow=True)

    return {
        "ok": True,
        "pack": pack["name"],
        "clips_animated": len(targets),
        "intensity": round(amp, 2),
    }


# ============================================================================
# 10. AI CINEMATIC DIRECTOR (CONTEXT-AWARE SCENE ANALYSIS & AUTO-DIRECTION)
# ============================================================================
_CATEGORY_KEYWORDS = {
    "crime_investigation": ("crime", "murder", "police", "killer", "fbi", "detective", "evidence", "suspect", "prison", "scam", "fraud", "cartel"),
    "historical_epic":     ("history", "empire", "ancient", "century", "king", "roman", "dynasty", "1939", "1945", "world war", "monument", "civilization"),
    "action_war":          ("war", "battle", "tank", "missile", "attack", "explosion", "army", "soldier", "combat", "fight", "invasion", "weapon"),
    "mystery":             ("mystery", "secret", "unsolved", "disappear", "hidden", "conspiracy", "shadow", "unknown", "strange", "ghost"),
    "news_politics":       ("president", "government", "election", "economy", "politics", "news", "youtube", "demonetis", "policy", "senate", "law"),
    "science_tech":        ("ai", "space", "nasa", "spacex", "quantum", "science", "brain", "dna", "physics", "robot", "algorithm", "planet", "universe"),
    "social_fast_cuts":    ("viral", "shorts", "tiktok", "hack", "top 10", "crazy", "challenge", "insane", "money", "rich"),
}


def detect_documentary_category(script_text: str) -> str:
    low = (script_text or "").lower()
    best_cat, best_hits = "documentary_pro", 0
    for cat, kws in _CATEGORY_KEYWORDS.items():
        hits = sum(1 for k in kws if k in low)
        if hits > best_hits:
            best_cat, best_hits = cat, hits
    return best_cat


def ai_direct_timeline(win, router=None, category: str = "auto", intensity: float = 1.0) -> dict:
    """AI Cinematic Director: analyzes narration/captions + clips + duration + emotional tone
    and applies context-matched camera movements, focal-point tracking, transitions & continuity."""
    all_v = [c for c in (win.clips or []) if not Q.is_blank(c)] + [
        a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))
    ]
    if not all_v:
        return {"ok": False, "error": "Add video or image clips to the timeline first."}

    caps = list(getattr(win, "caps", None) or [])
    full_script = " ".join(str(c.get("text") or "") for c in caps).strip()
    cat = detect_documentary_category(full_script) if (not category or category == "auto") else category
    if cat not in PACK_BY_ID:
        cat = "documentary_pro"
    pack = PACK_BY_ID[cat]

    # Try live AI Director (g4f / router) to pick per-scene movements & transitions when narration exists
    ai_scenes = None
    if router is not None and full_script:
        try:
            from .ai.provider_base import AIRequest
            valid_moves = [m[0] for m in CAMERA_MOVEMENTS]
            valid_trs = list(TR.CINEMATIC_TRANSITIONS.keys())
            prompt = (
                f"Direct a {cat} documentary with {len(all_v)} visual clips. "
                f"Narration: {full_script[:1400]}\n"
                f"Return ONLY JSON: {{\"scenes\": [{{\"move\": \"<one of {valid_moves[:20]}>\", "
                f"\"transition\": \"<one of {valid_trs[:10]}>\", \"intensity\": 0.7..1.3}}]}} "
                f"with up to {min(len(all_v), 12)} entries matching the emotional tone & pacing. "
                "Prefer subtle cinematic movements; never random flashy transitions."
            )
            req = AIRequest(messages=[{"role": "user", "content": prompt}], max_tokens=500, stream=False)
            resp = router.route_generate(req)
            m = re.search(r"\{[\s\S]*\}", str(resp.text or ""))
            if m:
                parsed = json.loads(m.group(0))
                if isinstance(parsed.get("scenes"), list) and parsed["scenes"]:
                    ai_scenes = parsed["scenes"]
        except Exception:
            ai_scenes = None

    # Apply directed camera choreography + image-to-image continuity
    moves_pool = pack["moves"]
    trs_pool = pack["transitions"]
    grade = pack.get("grade") or {}
    dep = float(pack.get("depth", 0.35))

    for idx, cl in enumerate(all_v):
        if ai_scenes:
            sc = ai_scenes[idx % len(ai_scenes)]
            mv = str(sc.get("move") or moves_pool[idx % len(moves_pool)])
            if mv not in CAMERA_BY_ID:
                mv = moves_pool[idx % len(moves_pool)]
            tr_id = str(sc.get("transition") or trs_pool[idx % len(trs_pool)])
            sc_amp = max(0.5, min(1.6, float(sc.get("intensity", 1.0)))) * float(intensity)
        else:
            mv = moves_pool[idx % len(moves_pool)]
            tr_id = trs_pool[idx % len(trs_pool)]
            sc_amp = float(pack.get("intensity", 0.9)) * float(intensity)

        dr = 1.0 if (idx % 2 == 0) else -1.0
        apply_camera_movement(cl, mv, intensity=sc_amp, direction=dr, depth_intensity=dep)
        if grade:
            adj = dict(M.ADJ_DEF)
            adj.update(grade)
            cl["adj"] = adj
        if idx > 0:
            cl["trans"] = TR.resolve_cinematic(tr_id)
            cl["trans_d"] = round(min(0.50, max(0.20, Q.dur(cl) * 0.25)), 2)

    return {
        "ok": True,
        "category": pack["name"],
        "ai_directed": bool(ai_scenes),
        "clips_directed": len(all_v),
    }
