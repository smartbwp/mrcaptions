"""Authoritative registry of all Video Effects, Categories, Parameter Schemas, and Defaults.

Shared identically by:
- Effects Library UI (categories, search, hover previews)
- Right Details Panel (Basic + effect-specific Advanced controls)
- Timeline serialization, Undo/Redo, and Project Save/Restore
- Real-time Player Preview and Final FFmpeg Export
"""
from __future__ import annotations

CATEGORIES = [
    ("trending", "Trending & Looks"),
    ("retro", "Retro & Vintage"),
    ("noise", "Noise & Texture"),
    ("glitch", "Glitch & Distortion"),
    ("cinematic", "Cinematic & Light"),
    ("blur", "Blur & Motion"),
    ("camera", "Film & Camera"),
    ("spectrum", "Audio Spectrum"),
    ("overlays", "Overlays & More"),
]

CAT_LABELS = dict(CATEGORIES)

ALIASES = {
    "old_film": "film_8mm",
    "blur": "gaussian_blur",
    "wobbly_back": "wobbly_black",
}


def _pct(key, label, default=0.5, mn=0, mx=100):
    return {
        "key": key,
        "label": label,
        "type": "pct",
        "min": mn,
        "max": mx,
        "default": float(default),
    }


def _int(key, label, default=40, mn=1, mx=100):
    return {
        "key": key,
        "label": label,
        "type": "int",
        "min": int(mn),
        "max": int(mx),
        "default": int(default),
    }


def _angle(key, label, default=0):
    return {
        "key": key,
        "label": label,
        "type": "angle",
        "min": 0,
        "max": 360,
        "default": int(default),
    }


def _bool(key, label, default=True):
    return {
        "key": key,
        "label": label,
        "type": "bool",
        "default": bool(default),
    }


def _choice(key, label, choices, default=None):
    return {
        "key": key,
        "label": label,
        "type": "choice",
        "choices": list(choices),
        "default": default if default is not None else choices[0],
    }


def _color(key, label, default="#FF9A3C"):
    return {
        "key": key,
        "label": label,
        "type": "color",
        "default": str(default),
    }


def _fx(fid, name, category, dur=3.0, loops=True, mode="frame", default_amt=0.8, params=(), strength_label=None):
    return {
        "id": fid,
        "name": name,
        "category": category,
        "default_dur": float(dur),
        "loops": bool(loops),
        "mode": mode,
        "default_amt": float(default_amt),
        "strength_label": strength_label,
        "preview_supported": True,
        "export_supported": True,
        "params": list(params),
    }


FX_DEFS = [
    # ------------------------------------------------------------------ A. RETRO & VINTAGE
    _fx("old_tv", "Old TV", "retro", 3.0, True, "frame", 0.8, [
        _pct("scanlines", "Scanline Intensity", 0.65),
        _pct("static", "Static Amount", 0.45),
        _pct("distortion", "Distortion", 0.45),
        _pct("flicker", "Flicker", 0.35),
        _pct("curvature", "Screen Curvature", 0.50),
        _pct("rgb_sep", "RGB Separation", 0.45),
    ]),
    _fx("vhs", "VHS", "retro", 3.0, True, "frame", 0.8, [
        _pct("noise", "Noise", 0.50),
        _pct("tracking", "Tracking", 0.55),
        _pct("color_bleed", "Color Bleed", 0.60),
        _pct("rgb_sep", "RGB Separation", 0.50),
        _pct("jitter", "Jitter", 0.40),
        _pct("tape_distortion", "Tape Distortion", 0.50),
    ]),
    _fx("film_8mm", "8mm Film", "retro", 3.0, True, "frame", 0.8, [
        _pct("grain", "Grain Amount", 0.55),
        _pct("dust", "Dust", 0.45),
        _pct("scratches", "Scratches", 0.45),
        _pct("flicker", "Flicker", 0.40),
        _pct("warmth", "Warmth", 0.60),
        _pct("frame_jitter", "Frame Jitter", 0.35),
    ]),
    _fx("vintage_fade", "Vintage Fade", "retro", 3.0, True, "frame", 0.8, [
        _pct("fade", "Fade Lift", 0.60),
        _pct("warmth", "Warmth", 0.55),
        _pct("contrast", "Contrast", 0.40),
        _pct("vignette", "Vignette", 0.45),
    ]),
    _fx("retro_camera", "Retro Camera", "retro", 3.0, True, "frame", 0.8, [
        _pct("sepia", "Retro Tone", 0.55),
        _pct("contrast", "Contrast", 0.55),
        _pct("vignette", "Vignette", 0.60),
        _pct("grain", "Grain Amount", 0.35),
        _pct("border", "Frame Border", 0.40),
    ]),
    _fx("film_burn", "Film Burn", "retro", 1.2, False, "frame", 0.85, [
        _pct("intensity", "Burn Intensity", 0.75),
        _pct("warmth", "Warmth", 0.70),
        _pct("spread", "Spread", 0.60),
        _pct("speed", "Animation Speed", 0.50),
    ]),
    _fx("retro_color", "Retro Color", "retro", 3.0, True, "frame", 0.8, [
        _pct("saturation", "Color Pop", 0.55),
        _pct("warmth", "Highlight Warmth", 0.50),
        _pct("teal_split", "Shadow Teal", 0.60),
        _pct("fade", "Fade", 0.35),
    ]),
    _fx("analog_tape", "Analog Tape", "retro", 3.0, True, "frame", 0.8, [
        _pct("wear", "Tape Wear", 0.55),
        _pct("tracking", "Tracking", 0.50),
        _pct("dropout", "Tape Dropouts", 0.45),
        _pct("color_shift", "Color Shift", 0.50),
        _pct("speed", "Speed", 0.50),
    ]),

    # ------------------------------------------------------------------ B. NOISE & TEXTURE
    _fx("tv_static", "TV Static", "noise", 3.0, True, "frame", 0.8, [
        _pct("noise_amount", "Noise Amount", 0.65),
        _pct("static_density", "Static Density", 0.60),
        _pct("flicker", "Flicker", 0.50),
        _pct("h_lines", "Horizontal Lines", 0.55),
    ]),
    _fx("grain", "Film Grain", "noise", 3.0, True, "frame", 0.8, [
        _pct("grain_amount", "Grain Amount", 0.60),
        _int("grain_size", "Grain Size", 30, 1, 100),
        _pct("grain_speed", "Grain Speed", 0.60),
        _bool("monochrome", "Monochrome Grain", True),
    ]),
    _fx("digital_noise", "Digital Noise", "noise", 3.0, True, "frame", 0.8, [
        _pct("noise_amount", "Noise Amount", 0.60),
        _int("noise_size", "Noise Size", 25, 1, 100),
        _pct("color_noise", "Color Noise", 0.75),
    ]),
    _fx("dust_scratches", "Dust & Scratches", "noise", 3.0, True, "frame", 0.8, [
        _pct("dust_amount", "Dust Amount", 0.60),
        _pct("scratches", "Scratches", 0.55),
        _pct("contrast", "Contrast", 0.45),
        _pct("speed", "Speed", 0.50),
    ]),
    _fx("random_grain", "Random Grain", "noise", 3.0, True, "frame", 0.8, [
        _pct("grain_amount", "Grain Amount", 0.65),
        _pct("roughness", "Roughness", 0.55),
        _pct("contrast", "Micro Contrast", 0.40),
    ]),
    _fx("film_dirt", "Film Dirt", "noise", 3.0, True, "frame", 0.8, [
        _pct("dirt_amount", "Dirt Amount", 0.60),
        _pct("blobs", "Spots & Blobs", 0.50),
        _pct("smudge", "Smudge", 0.45),
        _pct("tint", "Aged Tint", 0.40),
    ]),
    _fx("paper_texture", "Paper Texture", "noise", 3.0, True, "frame", 0.8, [
        _pct("roughness", "Texture Strength", 0.65),
        _int("scale", "Fiber Scale", 45, 1, 100),
        _pct("warmth", "Paper Warmth", 0.45),
        _pct("vignette", "Edge Vignette", 0.30),
    ]),
    _fx("noise_flicker", "Noise Flicker", "noise", 3.0, True, "frame", 0.8, [
        _pct("noise_amount", "Noise Amount", 0.55),
        _pct("flicker", "Flicker Amount", 0.65),
        _pct("speed", "Flicker Speed", 0.60),
    ]),

    # ------------------------------------------------------------------ C. GLITCH & DISTORTION
    _fx("rgb_split", "RGB Split", "glitch", 1.5, True, "frame", 0.8, [
        _pct("red_offset", "Red Offset", 0.55),
        _pct("blue_offset", "Blue Offset", 0.55),
        _choice("direction", "Direction", ("Horizontal", "Vertical"), "Horizontal"),
        _pct("edge_intensity", "Edge Intensity", 0.65),
    ]),
    _fx("chromatic_aberration", "Chromatic Aberration", "glitch", 3.0, True, "frame", 0.8, [
        _pct("intensity", "Intensity", 0.65),
        _pct("radial_spread", "Radial Spread", 0.70),
        _pct("tint_balance", "Fringe Balance", 0.50),
    ]),
    _fx("glitch", "Digital Glitch", "glitch", 1.0, True, "frame", 0.8, [
        _pct("distortion", "Distortion", 0.60),
        _pct("frequency", "Glitch Frequency", 0.65),
        _pct("rgb_sep", "RGB Separation", 0.55),
        _int("block_size", "Block Size", 45, 1, 100),
        _pct("h_disp", "Horizontal Displacement", 0.60),
    ]),
    _fx("pixel_sort", "Pixel Sort", "glitch", 2.0, True, "frame", 0.8, [
        _pct("threshold", "Luminance Threshold", 0.50),
        _pct("length", "Streak Length", 0.60),
        _choice("direction", "Direction", ("Vertical", "Horizontal"), "Vertical"),
        _bool("invert_sort", "Sort Dark Pixels", False),
    ]),
    _fx("wobble", "Wobble", "glitch", 3.0, True, "frame", 0.8, [
        _pct("atmosphere", "Atmosphere", 0.45),
        _pct("distortion", "Distortion", 0.55),
        _pct("speed", "Speed", 0.55),
        _pct("wave_size", "Wave Size", 0.50),
    ]),
    _fx("wave_distortion", "Wave Distortion", "glitch", 2.5, True, "frame", 0.8, [
        _pct("amplitude", "Wave Amplitude", 0.55),
        _pct("frequency", "Wave Frequency", 0.50),
        _pct("speed", "Speed", 0.55),
        _choice("direction", "Direction", ("Horizontal", "Vertical", "Both"), "Horizontal"),
    ]),
    _fx("horizontal_displacement", "Horizontal Displacement", "glitch", 2.0, True, "frame", 0.8, [
        _pct("amount", "Displacement Amount", 0.60),
        _pct("slices", "Slice Density", 0.55),
        _pct("speed", "Speed", 0.55),
        _pct("rgb_split", "Edge RGB Split", 0.35),
    ]),
    _fx("signal_interference", "Signal Interference", "glitch", 2.5, True, "frame", 0.8, [
        _pct("bars", "Interference Bars", 0.60),
        _pct("static", "Static", 0.50),
        _pct("distortion", "Sync Distortion", 0.55),
        _pct("speed", "Speed", 0.60),
    ]),

    # ------------------------------------------------------------------ D. CINEMATIC & LIGHT
    _fx("vignette", "Vignette", "cinematic", 3.0, True, "draw", 0.8, [
        _pct("amount", "Amount", 0.70),
        _pct("radius", "Radius", 0.50),
        _pct("feather", "Feather", 0.60),
        _pct("roundness", "Roundness", 0.65),
    ]),
    _fx("light_leak", "Light Leak", "cinematic", 1.2, False, "frame", 0.85, [
        _pct("brightness", "Brightness", 0.75),
        _color("color", "Color", "#FF9A3C"),
        _pct("spread", "Spread", 0.65),
        _pct("speed", "Animation Speed", 0.50),
    ]),
    _fx("lens_flare", "Lens Flare", "cinematic", 3.0, True, "frame", 0.8, [
        _pct("brightness", "Brightness", 0.75),
        _pct("position_x", "Source X", 0.25),
        _pct("position_y", "Source Y", 0.25),
        _pct("anamorphic", "Anamorphic Streak", 0.65),
        _color("color", "Flare Color", "#9AD8FF"),
    ]),
    _fx("glow", "Glow", "cinematic", 3.0, True, "frame", 0.8, [
        _pct("intensity", "Intensity", 0.65),
        _pct("radius", "Radius", 0.55),
        _pct("threshold", "Threshold", 0.55),
        _pct("softness", "Softness", 0.60),
    ]),
    _fx("bloom", "Bloom", "cinematic", 3.0, True, "frame", 0.8, [
        _pct("intensity", "Intensity", 0.70),
        _pct("radius", "Radius", 0.65),
        _pct("threshold", "Threshold", 0.45),
        _pct("softness", "Softness", 0.70),
    ]),
    _fx("soft_light", "Soft Light", "cinematic", 3.0, True, "frame", 0.8, [
        _pct("intensity", "Intensity", 0.60),
        _pct("warmth", "Warmth", 0.45),
        _pct("glow", "Diffusion Glow", 0.40),
    ]),
    _fx("flash_white", "Flash", "cinematic", 0.5, False, "draw", 0.85, [
        _pct("intensity", "Peak Brightness", 0.85),
        _pct("falloff", "Fade Smoothness", 0.55),
        _pct("warmth", "Flash Warmth", 0.15),
    ]),
    _fx("dark_cinema", "Dark Cinema", "cinematic", 3.0, True, "frame", 0.8, [
        _pct("darkness", "Shadow Depth", 0.55),
        _pct("contrast", "Contrast", 0.60),
        _pct("teal_orange", "Mood Tint", 0.50),
        _pct("vignette", "Vignette", 0.60),
    ]),

    # ------------------------------------------------------------------ E. BLUR & MOTION
    _fx("video_blur", "Video Blur", "blur", 2.0, True, "frame", 0.8, [
        _pct("blur_amount", "Blur Intensity", 0.65),
        _choice("blur_mode", "Blur Mode", ("Full Frame", "Edges Only", "Center Focus", "Top & Bottom"), "Full Frame"),
        _pct("focus_size", "Focus Area", 0.45),
        _pct("feather", "Edge Feather", 0.55),
        _pct("softness", "Smoothness", 0.70),
        _pct("dim", "Background Dim", 0.15),
    ]),
    _fx("zoom_blur", "Zoom Blur", "blur", 1.5, True, "frame", 0.8, [
        _pct("amount", "Blur Amount", 0.60),
        _pct("center_x", "Center X", 0.50),
        _pct("center_y", "Center Y", 0.50),
        _choice("quality", "Quality", ("Low", "Medium", "High"), "Medium"),
    ]),
    _fx("motion_blur", "Motion Blur", "blur", 1.5, True, "frame", 0.8, [
        _pct("amount", "Amount", 0.65),
        _choice("direction", "Direction", ("Horizontal", "Vertical", "Radial"), "Horizontal"),
        _choice("quality", "Quality", ("Low", "Medium", "High"), "Medium"),
    ]),
    _fx("gaussian_blur", "Gaussian Blur", "blur", 2.0, True, "frame", 0.8, [
        _pct("radius", "Blur Radius", 0.55),
        _pct("softness", "Softness", 0.65),
    ]),
    _fx("radial_blur", "Radial Blur", "blur", 2.0, True, "frame", 0.8, [
        _pct("amount", "Blur Amount", 0.60),
        _pct("radius", "Clear Radius", 0.35),
        _pct("center_x", "Center X", 0.50),
        _pct("center_y", "Center Y", 0.50),
    ]),
    _fx("directional_blur", "Directional Blur", "blur", 1.5, True, "frame", 0.8, [
        _pct("amount", "Blur Amount", 0.60),
        _angle("angle", "Angle", 0),
        _choice("quality", "Quality", ("Low", "Medium", "High"), "Medium"),
    ]),
    _fx("dreamy_blur", "Dreamy Blur", "blur", 3.0, True, "frame", 0.8, [
        _pct("amount", "Dream Haze", 0.60),
        _pct("glow", "Highlight Glow", 0.55),
        _pct("pastel", "Pastel Lift", 0.40),
    ]),
    _fx("tilt_shift", "Tilt Shift", "blur", 3.0, True, "frame", 0.8, [
        _pct("blur_amount", "Blur Amount", 0.70),
        _pct("focus_pos", "Focus Position", 0.50),
        _pct("focus_width", "Focus Band Width", 0.30),
        _pct("saturation", "Color Boost", 0.45),
    ]),
    _fx("spin_blur", "Spin Blur", "blur", 1.5, True, "frame", 0.8, [
        _pct("amount", "Spin Amount", 0.60),
        _pct("center_x", "Center X", 0.50),
        _pct("center_y", "Center Y", 0.50),
        _choice("quality", "Quality", ("Low", "Medium", "High"), "Medium"),
    ]),

    # ------------------------------------------------------------------ F. FILM & CAMERA
    _fx("shake", "Camera Shake", "camera", 1.0, True, "frame", 0.8, [
        _pct("intensity", "Intensity", 0.60),
        _pct("speed", "Speed", 0.60),
        _pct("frequency", "Frequency", 0.55),
        _choice("direction", "Direction", ("Horizontal", "Vertical", "Both"), "Both"),
    ]),
    _fx("handheld_camera", "Handheld Camera", "camera", 3.0, True, "frame", 0.8, [
        _pct("drift", "Camera Drift", 0.55),
        _pct("breathing", "Zoom Breathing", 0.45),
        _pct("rotation", "Micro Roll", 0.35),
        _pct("speed", "Speed", 0.45),
    ]),
    _fx("film_projector", "Film Projector", "camera", 3.0, True, "frame", 0.8, [
        _pct("flicker", "Shutter Flicker", 0.55),
        _pct("jitter", "Gate Bounce", 0.45),
        _pct("grain", "Film Grain", 0.45),
        _pct("vignette", "Vignette", 0.55),
    ]),
    _fx("film_gate_weave", "Film Gate Weave", "camera", 3.0, True, "frame", 0.8, [
        _pct("weave_x", "Horizontal Weave", 0.50),
        _pct("weave_y", "Vertical Weave", 0.50),
        _pct("speed", "Speed", 0.45),
        _pct("softness", "Frame Softness", 0.25),
    ]),
    _fx("frame_jitter", "Frame Jitter", "camera", 2.0, True, "frame", 0.8, [
        _pct("jitter_x", "Horizontal Jitter", 0.55),
        _pct("jitter_y", "Vertical Jitter", 0.55),
        _pct("speed", "Jitter Rate", 0.70),
    ]),
    _fx("film_flicker", "Film Flicker", "camera", 3.0, True, "frame", 0.8, [
        _pct("flicker", "Flicker Intensity", 0.65),
        _pct("speed", "Speed", 0.65),
        _pct("warmth", "Lamp Warmth", 0.25),
    ]),
    _fx("old_camera", "Old Camera", "camera", 3.0, True, "frame", 0.8, [
        _pct("monochrome", "Silver Monochrome", 0.65),
        _pct("vignette", "Vignette", 0.65),
        _pct("grain", "Grain", 0.50),
        _pct("fade", "Fade", 0.45),
        _pct("scratches", "Scratches", 0.35),
    ]),
    _fx("flash_black", "Black Frame Flash", "camera", 0.5, False, "draw", 0.85, [
        _pct("intensity", "Blackout Intensity", 0.85),
        _pct("frequency", "Pulse Rate", 0.40),
        _pct("falloff", "Fade Smoothness", 0.55),
    ]),

    # ------------------------------------------------------------------ EXTRAS / LEGACY COMPAT
    _fx("wobbly_black", "Wobbly Black", "overlays", 3.0, True, "draw", 0.85, [
        _pct("border_darkness", "Border Darkness", 0.90),
        _pct("border_thickness", "Border Thickness", 0.55),
        _pct("feather", "Feather", 0.55),
        _pct("wobble_speed", "Wobble Speed", 0.50),
        _pct("texture", "Texture", 0.60),
        _bool("animation", "Animation", True),
    ], strength_label="Atmosphere"),
    _fx("zoom_punch", "Zoom Punch", "overlays", 0.5, False, "frame", 0.8, [
        _pct("scale", "Zoom Scale", 0.70),
        _pct("sharpness", "Punch Snap", 0.60),
    ]),
    _fx("bw", "Black & White", "overlays", 3.0, True, "frame", 0.8, [
        _pct("contrast", "Contrast", 0.50),
        _pct("warmth", "Toning Warmth", 0.25),
    ]),
    _fx("invert", "Invert Flash", "overlays", 0.35, False, "frame", 0.8, [
        _pct("intensity", "Invert Amount", 0.90),
    ]),
    _fx("letterbox", "Cinema Bars", "overlays", 3.0, True, "draw", 0.8, [
        _pct("bar_height", "Bar Height", 0.55),
    ]),
    _fx("rec", "Camera REC", "overlays", 3.0, True, "draw", 0.8, [
        _bool("show_timecode", "Show Timecode", True),
        _pct("blink", "Dot Blink", 0.70),
    ]),
    _fx("money_rain", "Money Rain", "overlays", 2.5, True, "draw", 0.8, [
        _pct("density", "Particle Count", 0.60),
        _pct("speed", "Fall Speed", 0.50),
    ]),
    _fx("confetti", "Confetti", "overlays", 2.5, True, "draw", 0.8, [
        _pct("density", "Particle Count", 0.60),
        _pct("speed", "Fall Speed", 0.50),
    ]),
    _fx("sparkles", "Sparkles", "overlays", 2.0, True, "draw", 0.8, [
        _pct("density", "Sparkle Count", 0.60),
        _pct("speed", "Twinkle Speed", 0.50),
    ]),
    _fx("snow", "Snow", "overlays", 3.0, True, "draw", 0.8, [
        _pct("density", "Snow Density", 0.60),
        _pct("speed", "Fall Speed", 0.45),
    ]),
    _fx("rain", "Rain", "overlays", 3.0, True, "draw", 0.8, [
        _pct("density", "Rain Density", 0.60),
        _pct("speed", "Fall Speed", 0.65),
    ]),
    _fx("hearts", "Hearts", "overlays", 2.5, True, "draw", 0.8, [
        _pct("density", "Heart Count", 0.60),
        _pct("speed", "Float Speed", 0.50),
    ]),
]


# ------------------------------------------------------------------ TRENDING & LOOKS (1.4.6, acs/fx_trend.py)
FX_DEFS += [
    _fx("teal_orange", "Teal & Orange", "trending", 3.0, True, "frame", 0.8, [
        _pct("amount", "Look Strength", 0.70), _pct("contrast", "Contrast", 0.50)]),
    _fx("golden_hour", "Golden Hour", "trending", 3.0, True, "frame", 0.8, [
        _pct("warmth", "Warmth", 0.65), _pct("glow", "Highlight Glow", 0.40)]),
    _fx("cool_night", "Cool Night", "trending", 3.0, True, "frame", 0.8, [
        _pct("cool", "Blue Tint", 0.65), _pct("darken", "Darken", 0.45)]),
    _fx("vivid_pop", "Vivid Pop", "trending", 3.0, True, "frame", 0.8, [
        _pct("saturation", "Colour Boost", 0.55), _pct("contrast", "Contrast", 0.45)]),
    _fx("matte_fade", "Matte Fade", "trending", 3.0, True, "frame", 0.8, [
        _pct("fade", "Faded Blacks", 0.60), _pct("desaturate", "Desaturate", 0.40)]),
    _fx("sepia", "Sepia", "trending", 3.0, True, "frame", 0.8, [
        _pct("tone", "Sepia Tone", 0.85)]),
    _fx("noir", "Noir", "trending", 3.0, True, "frame", 0.85, [
        _pct("contrast", "Contrast", 0.60), _pct("vignette", "Vignette", 0.45)]),
    _fx("cyber_neon", "Cyber Neon", "trending", 3.0, True, "frame", 0.8, [
        _pct("amount", "Neon Strength", 0.65)]),
    _fx("pastel", "Pastel Dream", "trending", 3.0, True, "frame", 0.8, [
        _pct("soft", "Softness", 0.60), _pct("tint", "Pastel Tint", 0.50)]),
    _fx("duotone", "Duotone", "trending", 3.0, True, "frame", 0.85, [
        _color("shadow_color", "Shadow Colour", "#2B1055"), _color("highlight_color", "Highlight Colour", "#FF7EB3")]),
    _fx("moody_film", "Moody Film", "trending", 3.0, True, "frame", 0.8, [
        _pct("mood", "Mood", 0.60)]),
    _fx("bright_airy", "Bright & Airy", "trending", 3.0, True, "frame", 0.8, [
        _pct("brightness", "Brightness", 0.55), _pct("cool", "Cool Tint", 0.40)]),
    _fx("pixelate", "Pixelate", "trending", 1.5, True, "frame", 0.9, [
        _pct("block", "Block Size", 0.40)]),
    _fx("posterize", "Posterize", "trending", 3.0, True, "frame", 0.8, [
        _pct("levels", "Fewer Colours", 0.55)]),
    _fx("sharpen", "Sharpen / Clarity", "trending", 3.0, True, "frame", 0.7, [
        _pct("amount", "Sharpness", 0.55)]),
    _fx("sketch", "Pencil Sketch", "trending", 3.0, True, "frame", 0.85, [
        _pct("detail", "Line Detail", 0.50), _pct("color", "Keep Colour", 0.0)]),
    _fx("mirror", "Mirror", "trending", 3.0, True, "frame", 1.0, [
        _choice("direction", "Direction", ["Horizontal", "Vertical"])]),
    _fx("kaleidoscope", "Kaleidoscope", "trending", 3.0, True, "frame", 1.0, []),
    _fx("split_screen", "Split Screen", "trending", 3.0, True, "frame", 1.0, [
        _choice("copies", "Copies", ["3", "2"]), _choice("direction", "Direction", ["Horizontal", "Vertical"])]),
    _fx("slow_zoom_in", "Slow Zoom In", "trending", 4.0, True, "frame", 0.8, [
        _pct("zoom", "Zoom Amount", 0.45)]),
    _fx("slow_zoom_out", "Slow Zoom Out", "trending", 4.0, True, "frame", 0.8, [
        _pct("zoom", "Zoom Amount", 0.45)]),
    _fx("flash_in", "Flash In", "trending", 0.5, False, "frame", 0.95, [
        _pct("falloff", "Fade Smoothness", 0.55), _color("color", "Flash Colour", "#FFFFFF")]),
    _fx("strobe", "Strobe", "trending", 1.5, True, "frame", 0.8, [
        _pct("speed", "Speed", 0.45), _pct("brightness", "Brightness", 0.70)]),
    _fx("beat_pulse", "Beat Pulse", "trending", 4.0, True, "frame", 0.8, [
        _pct("bpm", "Tempo (60-180 BPM)", 0.50), _pct("zoom", "Zoom Kick", 0.60), _pct("flash", "Light Kick", 0.40)]),
    _fx("rgb_shake", "RGB Shake", "trending", 1.0, True, "frame", 0.8, [
        _pct("amount", "Shake Amount", 0.55), _pct("speed", "Speed", 0.50)]),
    _fx("soft_vignette", "Soft Vignette", "trending", 3.0, True, "frame", 0.8, [
        _pct("darkness", "Darkness", 0.55), _pct("size", "Size", 0.50)]),
    _fx("light_sweep", "Light Sweep", "trending", 2.0, True, "frame", 0.8, [
        _pct("speed", "Speed", 0.45), _pct("brightness", "Brightness", 0.50)]),
]


def _spec_params(family: str, c1: str = "#16D94A", c2: str = "#12DCEB",
                 bar_cnt: int = 40, pos_y: float = 0.72, mirror: bool = False, glow: float = 0.45):
    def _hide(lst):
        for p in lst:
            p["hidden"] = True
        return lst

    audio_p = _hide([
        _choice("audio_source", "Audio Source", (
            "Auto Select", "All Audio Tracks", "Individual Audio Track",
            "Music Track", "Voiceover Track", "Selected Audio Clip",
        ), "Auto Select"),
        _int("audio_track", "Audio Track #", 1, 1, 16),
        _choice("freq_mode", "Frequency Mode", ("Full Range", "Bass", "Mid", "Treble", "Custom Frequency Range"), "Full Range"),
        _int("min_freq", "Min Freq (Hz)", 20, 20, 4000),
        _int("max_freq", "Max Freq (Hz)", 16000, 250, 16000),
        _pct("beat_react", "Beat Reactivity", 0.60),
        _pct("bass_react", "Bass Reactivity", 0.60),
    ])
    if family == "circular":
        vis_p = [
            _int("bar_count", "Bars", bar_cnt, 12, 128),
            _pct("spec_height", "Height", 0.65),
            *_hide([
                _pct("bar_width", "Bar Width", 0.55),
                _pct("circle_radius", "Circle Radius", 0.55),
                _choice("direction", "Direction", ("Forward", "Reverse"), "Forward"),
            ]),
        ]
    elif family == "wave":
        vis_p = [
            _pct("wave_thick", "Thickness", 0.45),
            _pct("wave_amp", "Height", 0.65),
            *_hide([
                _bool("mirror_mode", "Mirror Mode", mirror),
                _choice("direction", "Direction", ("Forward", "Reverse"), "Forward"),
            ]),
        ]
    elif family == "particle":
        vis_p = [
            _int("bar_count", "Particles", bar_cnt, 16, 96),
            *_hide([
                _pct("bar_width", "Particle Size", 0.55),
                _pct("anim_speed", "Orbit Speed", 0.50),
            ]),
        ]
    else:  # bars
        vis_p = [
            _int("bar_count", "Bars", bar_cnt, 8, 96),
            _pct("spec_height", "Height", 0.65),
            *_hide([
                _pct("bar_width", "Bar Width", 0.55),
                _pct("bar_spacing", "Bar Spacing", 0.35),
                _choice("direction", "Direction", ("Forward", "Reverse"), "Forward"),
                _bool("mirror_mode", "Mirror Mode", mirror),
            ]),
        ]
    vis_p += _hide([
        _pct("pos_x", "Position X", 0.50),
        _pct("pos_y", "Position Y", pos_y),
        _pct("width", "Width", 0.78),
        _pct("height", "Height", 0.36 if family == "bars" else 0.50),
        _angle("rotation", "Rotation", 0),
    ])
    col_p = [
        _color("color1", "Color 1", c1),
        _color("color2", "Color 2", c2),
        _pct("glow_intensity", "Glow", glow),
        *_hide([
            _choice("color_mode", "Color Mode", ("Solid Color", "Two-Color Gradient", "Multi-Color Gradient"), "Two-Color Gradient"),
            _choice("grad_dir", "Gradient Dir", ("Vertical", "Horizontal", "Radial"), "Vertical"),
            _bool("bg_transparent", "Transparent BG", True),
            _color("bg_color", "Background Color", "#0B1017"),
            _color("glow_color", "Glow Color", c2),
        ]),
    ]
    resp_p = [
        _pct("sensitivity", "Sensitivity", 0.65),
        *_hide([
            _pct("smoothing", "Smoothing", 0.55),
            _pct("bass_boost", "Bass Boost", 0.55),
            _pct("mid_boost", "Mid Boost", 0.50),
            _pct("treble_boost", "Treble Boost", 0.50),
            _pct("beat_sens", "Beat Sensitivity", 0.55),
            _pct("threshold", "Threshold", 0.04),
        ]),
    ]
    return audio_p + vis_p + col_p + resp_p


_SPECTRUM_DEFS = [
    # Classic Visualizers
    ("spec_classic_bars", "Classic Audio Spectrum Bars", "bars", "#16D94A", "#12DCEB", 36, 0.75, False, 0.25),
    ("spec_vert_eq", "Vertical Equalizer", "bars", "#22C55E", "#FACC15", 24, 0.74, False, 0.30),
    ("spec_mirrored", "Mirrored Spectrum", "bars", "#12DCEB", "#3B82F6", 44, 0.52, True, 0.45),
    ("spec_minimal_eq", "Minimal Equalizer", "bars", "#F8FAFC", "#94A3B8", 48, 0.76, False, 0.10),
    ("spec_glow_eq", "Glowing Equalizer", "bars", "#16D94A", "#38BDF8", 32, 0.74, False, 0.85),
    ("spec_neon_bars", "Neon Spectrum Bars", "bars", "#00FFA3", "#12DCEB", 40, 0.74, False, 0.80),
    # Circular Visualizers
    ("spec_circular", "Circular Audio Spectrum", "circular", "#16D94A", "#12DCEB", 56, 0.50, False, 0.55),
    ("spec_circ_wave", "Circular Waveform", "circular", "#38BDF8", "#A855F7", 64, 0.50, False, 0.60),
    ("spec_radial", "Radial Music Visualizer", "circular", "#FACC15", "#EF4444", 48, 0.50, False, 0.50),
    ("spec_circ_eq", "Circular Equalizer", "circular", "#22C55E", "#10B981", 40, 0.50, False, 0.45),
    ("spec_double_ring", "Double Ring Spectrum", "circular", "#12DCEB", "#F43F5E", 52, 0.50, False, 0.65),
    ("spec_full_circle", "Full Circle Frequency Visualizer", "circular", "#16D94A", "#A855F7", 72, 0.50, False, 0.60),
    # Waveform Visualizers
    ("spec_waveform", "Audio Waveform", "wave", "#16D94A", "#12DCEB", 48, 0.55, False, 0.35),
    ("spec_smooth_wave", "Smooth Waveform", "wave", "#38BDF8", "#818CF8", 48, 0.55, False, 0.45),
    ("spec_mirrored_wave", "Mirrored Waveform", "wave", "#12DCEB", "#16D94A", 48, 0.50, True, 0.50),
    ("spec_freq_waves", "Frequency Waves", "wave", "#16D94A", "#EC4899", 48, 0.50, False, 0.65),
    ("spec_dyn_waves", "Dynamic Sound Waves", "wave", "#FACC15", "#12DCEB", 48, 0.52, False, 0.55),
    # Advanced Visualizers
    ("spec_particles", "Particle Audio Visualizer", "particle", "#16D94A", "#12DCEB", 48, 0.50, False, 0.70),
    ("spec_bass_reactive", "Bass Reactive Visualizer", "particle", "#EF4444", "#FACC15", 40, 0.50, False, 0.80),
    ("spec_cinematic", "Cinematic Music Visualizer", "bars", "#F8FAFC", "#12DCEB", 64, 0.78, True, 0.60),
    ("spec_retro", "Retro Music Visualizer", "bars", "#EC4899", "#FACC15", 28, 0.76, False, 0.70),
    ("spec_fullscreen", "Full Screen Music Visualizer", "bars", "#16D94A", "#12DCEB", 72, 0.50, True, 0.75),
    ("spec_neon_particles", "Neon Particle Spectrum", "particle", "#00FFA3", "#A855F7", 60, 0.50, False, 0.90),
    # Modern Creator Visualizers
    ("spec_pill_bars", "Modern Pill Bars", "bars", "#00FFA3", "#25C7E8", 32, 0.76, False, 0.45),
    ("spec_dual_mirror", "Dual Neon Mirror", "bars", "#22D3EE", "#A855F7", 40, 0.74, True, 0.55),
    ("spec_pulse_ring", "Pulse Ring Halo", "circular", "#00FFA3", "#38BDF8", 64, 0.50, False, 0.65),
    ("spec_cyber_wave", "Cyber Ribbon Wave", "wave", "#25C7E8", "#F43F5E", 64, 0.72, False, 0.50),
    ("spec_dot_matrix", "LED Dot Matrix", "bars", "#16D94A", "#FACC15", 28, 0.76, False, 0.40),
    ("spec_minimal_line", "Minimal Studio Line", "wave", "#F8FAFC", "#25C7E8", 48, 0.76, False, 0.25),
    # Pro Creator Visualizers (MIT-inspired: Trap Nation / Monstercat / NCS / Bezier)
    ("spec_trap_nation", "Trap Nation Aura", "circular", "#00FFA3", "#A855F7", 64, 0.50, False, 0.85),
    ("spec_monstercat", "Monstercat Studio Bars", "bars", "#FFFFFF", "#25C7E8", 48, 0.74, False, 0.65),
    ("spec_ncs_circle", "NCS Sunburst Ring", "circular", "#25C7E8", "#F43F5E", 72, 0.50, False, 0.80),
    ("spec_smooth_bezier", "Silk Bezier Ribbons", "wave", "#00FFA3", "#38BDF8", 48, 0.70, False, 0.75),
    ("spec_cyber_orbit", "Cyber Orbit Rings", "circular", "#FACC15", "#25C7E8", 56, 0.50, False, 0.75),
    ("spec_mirror_reflect", "Mirror Reflection EQ", "bars", "#00FFA3", "#25C7E8", 40, 0.68, False, 0.70),
]

for _sid, _snm, _sfam, _sc1, _sc2, _sbc, _spy, _smir, _sgl in _SPECTRUM_DEFS:
    FX_DEFS.append(_fx(
        _sid, _snm, "spectrum", 6.0, True, "draw", 0.95,
        _spec_params(_sfam, _sc1, _sc2, _sbc, _spy, _smir, _sgl),
    ))

FX_REGISTRY = {d["id"]: d for d in FX_DEFS}
EFFECTS = [(d["id"], d["mode"], d["default_dur"], d["loops"]) for d in FX_DEFS]
BY_ID = {e[0]: e for e in EFFECTS}
NAMES = {d["id"]: d["name"] for d in FX_DEFS}
NAMES["old_film"] = "8mm Film"
NAMES["blur"] = "Gaussian Blur"
NAMES["wobbly_back"] = "Wobbly Black"


def resolve_id(fid: str) -> str:
    fid = str(fid or "")
    return ALIASES.get(fid, fid)


def get_meta(fid: str):
    return FX_REGISTRY.get(resolve_id(fid))


def default_params(fid: str) -> dict:
    m = get_meta(fid)
    if not m:
        return {}
    return {p["key"]: p["default"] for p in m["params"]}


def _clamp_param(spec, val):
    t = spec["type"]
    if t == "pct":
        v = float(val)
        # Accept normalized 0..1 or accidental 0..100 safely? Keep strict normalized 0..1!
        return max(0.0, min(1.0, v))
    if t == "int":
        return max(int(spec["min"]), min(int(spec["max"]), int(round(float(val)))))
    if t == "angle":
        return float(val) % 360.0
    if t == "bool":
        return bool(val)
    if t == "choice":
        s = str(val)
        return s if s in spec["choices"] else spec["default"]
    if t == "color":
        s = str(val or spec["default"])
        return s if s.startswith("#") else spec["default"]
    return val


def normalize_item(e: dict) -> dict:
    """Ensure an effect dict has valid canonical keys, enabled flag, amt 0..1, and complete defaults."""
    if not isinstance(e, dict):
        return e
    raw_fid = e.get("fx", "flash_white")
    fid = resolve_id(raw_fid)
    meta = get_meta(fid) or FX_DEFS[0]
    e.setdefault("enabled", True)
    e["enabled"] = bool(e["enabled"])
    if "amt" not in e or e["amt"] is None:
        e["amt"] = meta["default_amt"]
    e["amt"] = max(0.0, min(1.0, float(e["amt"])))
    am = str(e.get("anim_mode") or "none")
    if am not in ("none", "fade_in", "fade_out", "fade_inout", "pulse", "wave", "ramp", "flicker"):
        am = "none"
    e["anim_mode"] = am
    try:
        e["anim_speed"] = max(0.2, min(5.0, float(e.get("anim_speed", 1.0))))
    except (TypeError, ValueError):
        e["anim_speed"] = 1.0
    try:
        e["anim_fade"] = max(0.05, min(1.0, float(e.get("anim_fade", 0.25))))
    except (TypeError, ValueError):
        e["anim_fade"] = 0.25
    p = dict(default_params(fid))
    saved = e.get("params")
    if isinstance(saved, dict):
        by_key = {sp["key"]: sp for sp in meta["params"]}
        for k, v in saved.items():
            if k in by_key:
                try:
                    p[k] = _clamp_param(by_key[k], v)
                except (TypeError, ValueError):
                    pass
    e["params"] = p
    return e


def resolve_params(e: dict) -> dict:
    """Return merged typed parameter dict (pct values normalized 0.0..1.0) without mutating e."""
    fid = resolve_id((e or {}).get("fx", ""))
    meta = get_meta(fid)
    if not meta:
        return {}
    out = default_params(fid)
    saved = (e or {}).get("params")
    if isinstance(saved, dict):
        by_key = {sp["key"]: sp for sp in meta["params"]}
        for k, v in saved.items():
            if k in by_key:
                try:
                    out[k] = _clamp_param(by_key[k], v)
                except (TypeError, ValueError):
                    pass
    return out


def effects_in_category(cat: str):
    if not cat or cat == "all":
        return list(FX_DEFS)
    return [d for d in FX_DEFS if d["category"] == cat]


def search_effects(query: str = "", category: str = "all"):
    q = (query or "").strip().lower()
    pool = effects_in_category(category)
    if not q:
        return pool
    out = []
    for d in pool:
        hay = (d["name"] + " " + d["id"].replace("_", " ") + " " + CAT_LABELS.get(d["category"], "")).lower()
        if q in hay:
            out.append(d)
    return out
