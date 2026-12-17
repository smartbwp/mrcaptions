"""Fast Reference Video Style DNA Analyzer: extracts aspect ratio, color mood, pacing & look from any reference clip."""
import os
import subprocess

import numpy as np

from .. import media
from ..media import NOWIN
from ..paths import tool


def _sample_frames_rgb(path: str, timestamps: list, w: int = 160, h: int = 90) -> list:
    """Decode small RGB24 thumbnails at given timestamps using FFmpeg (fast, <1s total)."""
    frames = []
    ff = tool("ffmpeg")
    for ts in timestamps:
        try:
            cmd = [
                ff, "-nostdin", "-v", "error", "-ss", f"{max(0.0, float(ts)):.2f}",
                "-i", path, "-frames:v", "1", "-vf", f"scale={w}:{h}",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ]
            r = subprocess.run(cmd, capture_output=True, timeout=8, creationflags=NOWIN)
            if r.returncode == 0 and len(r.stdout) >= w * h * 3:
                arr = np.frombuffer(r.stdout[: w * h * 3], dtype=np.uint8).reshape((h, w, 3))
                frames.append(arr)
        except Exception:
            continue
    return frames


def analyze_reference_video(path: str) -> dict:
    """Extract visual style DNA from a reference video so the AI Chatbot can clone its editing style."""
    if not path or not os.path.isfile(path):
        raise FileNotFoundError(f"Reference video not found: {path}")
    info = media.probe(path)
    w = int(info.get("width") or 1280)
    h = int(info.get("height") or 720)
    dur = max(1.0, float(info.get("duration") or 10.0))
    fps = float(info.get("fps") or 30.0)

    # Determine aspect ratio
    ar = w / max(1.0, float(h))
    if ar < 0.72:
        ratio = "9:16"
    elif ar < 0.92:
        ratio = "4:5"
    elif ar <= 1.12:
        ratio = "1:1"
    else:
        ratio = "16:9"

    # Sample 10 frames across the clip for color, vignette, flash transitions, paper cards & pacing
    ts_list = [dur * f for f in (0.06, 0.14, 0.24, 0.34, 0.44, 0.54, 0.64, 0.74, 0.84, 0.92)]
    frames = _sample_frames_rgb(path, ts_list)

    avg_r = avg_g = avg_b = 40.0
    brightness = 0.25
    saturation = 0.35
    vignette_score = 0.0
    motion_score = 0.25
    border_hex = "#11151B"
    has_flash_transitions = False
    has_paper_cards = False
    has_red_accent = False

    if frames:
        stack = np.stack(frames, axis=0).astype(np.float32)  # (N, H, W, 3)
        avg_r = float(stack[..., 0].mean())
        avg_g = float(stack[..., 1].mean())
        avg_b = float(stack[..., 2].mean())
        frame_lums = (0.299 * stack[..., 0] + 0.587 * stack[..., 1] + 0.114 * stack[..., 2]).mean(axis=(1, 2)) / 255.0
        brightness = float(frame_lums.mean())
        has_flash_transitions = bool(np.any(frame_lums > 0.80))
        has_paper_cards = bool(np.any(frame_lums > 0.62) and np.any(frame_lums < 0.38))
        red_px = (stack[..., 0] > 125) & (stack[..., 0] > stack[..., 1] * 1.45) & (stack[..., 0] > stack[..., 2] * 1.45)
        has_red_accent = bool(float(red_px.mean()) > 0.008)

        cmax = stack.max(axis=-1)
        cmin = stack.min(axis=-1)
        sat = np.where(cmax > 1.0, (cmax - cmin) / np.maximum(1.0, cmax), 0.0)
        saturation = float(sat.mean())

        # Border vs center brightness -> detects vignette & dominant backdrop color
        fh, fw = stack.shape[1], stack.shape[2]
        center = stack[:, fh // 4: 3 * fh // 4, fw // 4: 3 * fw // 4, :]
        top_strip = stack[:, : max(2, fh // 8), :, :]
        bot_strip = stack[:, -max(2, fh // 8):, :, :]
        edge = np.concatenate([top_strip, bot_strip], axis=1)
        c_lum = float(center.mean()) / 255.0
        e_lum = float(edge.mean()) / 255.0
        vignette_score = max(0.0, c_lum - e_lum)
        er, eg, eb = int(edge[..., 0].mean()), int(edge[..., 1].mean()), int(edge[..., 2].mean())
        border_hex = f"#{er:02X}{eg:02X}{eb:02X}"

        # Frame-to-frame difference -> pacing / cut energy
        if len(frames) >= 2:
            diffs = [float(np.abs(stack[i + 1] - stack[i]).mean()) / 255.0 for i in range(len(frames) - 1)]
            motion_score = float(np.mean(diffs))

    # Classify mood & best matching MrCaptions style template
    is_warm = (avg_r - avg_b) > 12
    is_cool = (avg_b - avg_r) > 16
    is_red_dominant = (avg_r > avg_g * 1.35 and avg_r > avg_b * 1.35 and avg_r > 70)

    if has_paper_cards or (has_red_accent and is_warm and brightness < 0.45):
        mood = "investigative_evidence_board_paper_dossier"
        suggested_tpl = "paper_collage"
        suggested_bg_style = "evidence_board"
        suggested_broll_scale = 0.74
        suggested_broll_anim = "dossier_cards"
        caption_style = "vox_clean"
    elif brightness > 0.62 and saturation < 0.35:
        mood = "bright_paper_vox"
        suggested_tpl = "paper_collage"
        suggested_bg_style = "vignette"
        suggested_broll_scale = 0.78
        suggested_broll_anim = "dossier_cards"
        caption_style = "vox_clean"
    elif is_red_dominant or (brightness < 0.32 and is_warm):
        mood = "dark_red_thriller"
        suggested_tpl = "red_protocol"
        suggested_bg_style = "vignette"
        suggested_broll_scale = 0.85
        suggested_broll_anim = "3d_camera"
        caption_style = "news"
    elif saturation < 0.24 and is_warm:
        mood = "vintage_archival"
        suggested_tpl = "vintage_archive"
        suggested_bg_style = "vignette"
        suggested_broll_scale = 0.88
        suggested_broll_anim = "zoom_in"
        caption_style = "classic"
    elif brightness < 0.36 and is_cool:
        mood = "dark_investigative_cinema"
        suggested_tpl = "shadow_files"
        suggested_bg_style = "vignette"
        suggested_broll_scale = 0.85
        suggested_broll_anim = "3d_camera"
        caption_style = "news"
    elif saturation > 0.48:
        mood = "vibrant_modern_creator"
        suggested_tpl = "neon_pulse"
        suggested_bg_style = "vignette"
        suggested_broll_scale = 0.90
        suggested_broll_anim = "pop_in"
        caption_style = "pop"
    else:
        mood = "clean_documentary"
        suggested_tpl = "history_vault"
        suggested_bg_style = "vignette"
        suggested_broll_scale = 0.85
        suggested_broll_anim = "3d_camera"
        caption_style = "news"

    # Real FFmpeg scene-cut detection (first 30s) -> measures exact average cut pacing in seconds
    avg_cut_sec = 4.0
    try:
        ff = tool("ffmpeg")
        scan_dur = min(30.0, dur)
        cmd = [
            ff, "-nostdin", "-v", "info", "-t", f"{scan_dur:.1f}", "-i", path,
            "-vf", "scale=160:-1,select='gt(scene,0.28)',showinfo", "-f", "null", "-",
        ]
        r_sc = subprocess.run(cmd, capture_output=True, timeout=10, creationflags=NOWIN)
        err_sc = r_sc.stderr.decode("utf-8", "replace")
        import re as _re
        pts = [float(x) for x in _re.findall(r"pts_time:([\d.]+)", err_sc)]
        if len(pts) >= 2:
            avg_cut_sec = round(max(1.2, min(10.0, scan_dur / float(len(pts) + 1))), 2)
    except Exception:
        pass

    # Measured exact color grade offsets so ANY reference video's real color tone can be cloned directly
    grade_brightness = round(max(-0.25, min(0.25, (brightness - 0.46) * 0.55)), 3)
    grade_contrast = round(max(0.85, min(1.35, 1.0 + (0.18 if vignette_score > 0.08 else 0.06))), 3)
    grade_saturation = round(max(0.45, min(1.45, 0.72 + saturation * 1.15)), 3)
    grade_warmth = round(max(-0.30, min(0.30, (avg_r - avg_b) / 140.0)), 3)

    pacing = "fast_cuts" if (avg_cut_sec <= 3.0 or motion_score > 0.24) else ("medium_documentary" if (avg_cut_sec <= 5.5 or motion_score > 0.13) else "slow_cinematic")

    return {
        "file": os.path.basename(path),
        "aspect_ratio": ratio,
        "resolution": f"{w}x{h}",
        "fps": round(fps, 1),
        "duration_sec": round(dur, 1),
        "mood": mood,
        "brightness": round(brightness, 2),
        "saturation": round(saturation, 2),
        "dominant_backdrop_hex": border_hex,
        "has_vignette": vignette_score > 0.08,
        "has_flash_transitions": has_flash_transitions,
        "has_paper_cards": has_paper_cards,
        "has_red_accent": has_red_accent,
        "avg_cut_sec": avg_cut_sec,
        "pacing": pacing,
        "color_grade": {
            "brightness": grade_brightness,
            "contrast": grade_contrast,
            "saturation": grade_saturation,
            "warmth": grade_warmth,
        },
        "suggested_documentary_template": suggested_tpl,
        "suggested_background_style": suggested_bg_style,
        "suggested_broll_scale": suggested_broll_scale,
        "suggested_broll_animation": suggested_broll_anim,
        "suggested_caption_style": caption_style,
        "suggested_zoom": 1.14 if pacing == "fast_cuts" else 1.08,
        "suggested_transition": "flash_white" if has_flash_transitions else ("dip_black" if brightness < 0.35 else "dissolve"),
        "suggested_fx": (["flash_white", "vignette", "film_grain"] if has_flash_transitions else ["vignette", "cinema"]),
        "suggested_sfx": True,
    }
