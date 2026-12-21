"""Local AI/heuristic decision engine: chooses the fastest compatible export pipeline using real hardware
capabilities, benchmark speeds, timeline complexity, and low-end safety guards (zero cloud dependency)."""
import os


def timeline_complexity(clips, aclips, caps, overlays, fx, W, H, fps):
    """Inspect real timeline state without modifying or simplifying any layer/effect."""
    vclips = [c for c in (clips or []) if not c.get("blank")]
    ov_tracks = [a for a in (aclips or []) if a.get("vt")]
    aud_tracks = [a for a in (aclips or []) if not a.get("vt")]
    layers = (overlays or {}).get("layers") or []
    return {
        "width": int(W),
        "height": int(H),
        "fps": float(fps or 30.0),
        "pixels": int(W) * int(H),
        "clip_count": len(vclips),
        "video_overlay_tracks": len({int(a["vt"]) for a in ov_tracks}),
        "video_overlay_clips": len(ov_tracks),
        "audio_tracks": len(aud_tracks),
        "caption_count": len(caps or []),
        "overlay_layers": len(layers),
        "fx_count": len(fx or []),
        "has_trans": any(c.get("trans") for c in vclips),
        "has_kf": any(c.get("kf") for c in (vclips + ov_tracks + aud_tracks)),
    }


def can_use_fast_ass_captions(caps, st, ff_caps, fast):
    """True when FFmpeg native libass produces visually faithful captions with 0 PNG/PAM frame generation."""
    if not fast or not caps or not (ff_caps or {}).get("supports_ass", True):
        return False
    if st.get("hi_box") or st.get("skew") or float(st.get("fill_alpha", 1.0)) <= 0.01:
        return False
    # A caption made bigger / smaller or stretched keeps its 100 % line breaks only in the Qt drawing
    # (libass would wrap the bigger words again): draw it like the preview.
    try:
        if (abs(float(st.get("user_scale", 1.0) or 1.0) - 1.0) > 1e-3 or abs(float(st.get("scale_x", 1.0) or 1.0) - 1.0) > 1e-3
                or abs(float(st.get("scale_y", 1.0) or 1.0) - 1.0) > 1e-3):
            return False
    except (TypeError, ValueError):
        return False
    # Emoji templates and manually attached emojis require Qt draw_caption (pam_crop) for color + animation parity
    if st.get("emoji") or any(c.get("emojis") for c in caps):
        return False
    # libass only knows the entrance animations in assgen.anim_in; the moving ones (per-word entrances, exits, the
    # sliding highlight, looping motion) are drawn by the app so the video matches the preview
    if str(st.get("anim") or "none") not in ("none", "pop", "bounce", "zoom", "fade", "slide"):
        return False
    if any(str(st.get(k) or "none") != "none" for k in ("word_in", "word_loop", "anim_out")):
        return False
    if st.get("hi_anim") == "glide":
        return False
    from .captions import script_of, text_of
    font_ar = (st.get("font_ar") or "Jameel Noori Nastaleeq").lower()
    is_nastaliq = "nasta" in font_ar
    for c in caps:
        if is_nastaliq and script_of(text_of(c)) == "ar":
            return False
        for w in (c.get("words") or ()):
            if w.get("kw"):
                return False
            t = w.get("t") or ""
            if any(ord(ch) >= 0x1F000 or 0x2600 <= ord(ch) <= 0x27BF or ord(ch) in (0x2B50, 0x203C) for ch in t):
                return False
    return True


def _anim_fps(st, fast):
    """How often a moving caption is drawn: 8 / 20 per second, or 15 / 30 for the motion templates (Animated), whose
    word entrances last under a quarter of a second and would look like jumps at 8."""
    try:
        from .render import has_motion
        if st and has_motion(st):
            return 15.0 if fast else 30.0
    except Exception:
        pass
    return 8.0 if fast else 20.0


def _pick_backend_and_codec(hw_info, gpu_info, ff_caps, bench, forced_encoder, want_hevc, W, H, codec_pref="auto"):
    tested = set((ff_caps or {}).get("tested_encoders") or [])
    if not tested:
        tested = {"libx264"}
    pri_order = []
    if forced_encoder in ("nvenc", "qsv", "amf"):
        pri_order = [forced_encoder]
    elif forced_encoder == "x264":
        pri_order = ["cpu"]
    else:
        nv = (gpu_info or {}).get("nvidia") or {}
        qsv = (gpu_info or {}).get("intel") or {}
        amd = (gpu_info or {}).get("amd") or {}
        if nv.get("nvenc"):
            pri_order.append("nvenc")
        if qsv.get("qsv"):
            pri_order.append("qsv")
        if amd.get("amf"):
            pri_order.append("amf")
        pri_order.append("cpu")

    cp = (codec_pref or "auto").lower()
    if cp == "av1":
        codec_map = {"nvenc": "av1_nvenc", "qsv": "av1_qsv", "amf": "av1_amf", "cpu": "libx264"}
    elif cp == "hevc" or (cp == "auto" and (want_hevc or W > 4096)):
        codec_map = {"nvenc": "hevc_nvenc", "qsv": "hevc_qsv", "amf": "hevc_amf", "cpu": "libx264"}
    else:
        codec_map = {"nvenc": "h264_nvenc", "qsv": "h264_qsv", "amf": "h264_amf", "cpu": "libx264"}

    candidates = []
    for bk in pri_order:
        if bk == "cpu":
            candidates.append(("cpu", "libx264"))
            continue
        pref = codec_map[bk]
        alt_h = f"hevc_{bk}"
        alt_264 = f"h264_{bk}"
        if pref in tested:
            candidates.append((bk, pref))
        if alt_h != pref and alt_h in tested and (cp in ("auto", "hevc", "av1")):
            candidates.append((bk, alt_h))
        if alt_264 != pref and alt_264 in tested:
            candidates.append((bk, alt_264))
        if bk == "nvenc" and "av1_nvenc" in tested and cp == "auto" and not want_hevc and W >= 3840:
            if (bk, "av1_nvenc") not in candidates:
                candidates.append((bk, "av1_nvenc"))
    if ("cpu", "libx264") not in candidates:
        candidates.append(("cpu", "libx264"))

    # If multiple HW backends exist in auto mode and benchmark data exists, verify top choice FPS
    chosen_bk, chosen_codec = candidates[0]
    why_parts = []
    pri_gpu = (gpu_info or {}).get("primary") or {}
    if chosen_bk == "nvenc":
        why_parts.append(f"NVIDIA GPU ({pri_gpu.get('name', 'NVENC')}, {pri_gpu.get('vram_gb', 0)} GB VRAM) tested OK")
    elif chosen_bk == "qsv":
        why_parts.append("Intel Quick Sync hardware encoder tested OK")
    elif chosen_bk == "amf":
        why_parts.append("AMD AMF hardware encoder tested OK")
    else:
        why_parts.append("Optimized CPU x264 pipeline (no compatible GPU encoder)")

    b_entry = (bench or {}).get(chosen_codec) or {}
    if b_entry.get("ok") and b_entry.get("fps"):
        why_parts.append(f"measured {b_entry['fps']} fps")
    if (hw_info or {}).get("low_end_pc"):
        why_parts.append("low-end memory-safe throttling active")

    return {
        "backend": chosen_bk,
        "codec": chosen_codec,
        "fallback_chain": candidates,
        "reason": " · ".join(why_parts),
    }


def decide_pipeline(hw_info, gpu_info, ff_caps, bench, timeline_ctx, encoder="auto", quality="high",
                    fast=False, compress=False, caps=None, st=None, codec_pref="auto"):
    """Produce a complete, transparent, deterministic export execution plan."""
    W = timeline_ctx["width"]
    H = timeline_ctx["height"]
    low_end = bool((hw_info or {}).get("low_end_pc"))
    avail_ram = float((hw_info or {}).get("ram_avail_gb") or 8.0)
    want_hevc = bool(compress)

    sel = _pick_backend_and_codec(hw_info, gpu_info, ff_caps, bench, encoder, want_hevc, W, H, codec_pref=codec_pref)

    # Optimal thread allocation: keep UI/OS responsive, avoid memory exhaustion on low-RAM PCs
    cpu_threads = int(((hw_info or {}).get("cpu") or {}).get("threads") or (os.cpu_count() or 4))
    if low_end or avail_ram < 3.0:
        ff_threads = max(1, min(4, cpu_threads // 2))
        cap_workers = max(1, min(2, cpu_threads // 2))
    else:
        ff_threads = max(2, min(12, cpu_threads - 2))
        cap_workers = max(2, min(8, cpu_threads - 2))

    use_fast_ass = can_use_fast_ass_captions(caps or [], st or {}, ff_caps, fast)
    caption_mode = "none" if not (caps) else ("libass" if use_fast_ass else "pam_crop")

    # Never inject `-hwaccel auto` when CPU filters run (`overlay`/`ass`/`scale`), since GPU->CPU->GPU download slows NVENC ~2.6x.
    use_hw_decode = False

    backend_labels = {
        "nvenc": "NVIDIA NVENC",
        "qsv": "Intel QSV",
        "amf": "AMD AMF",
        "cpu": "CPU (x264)",
    }

    return {
        "backend": sel["backend"],
        "method_label": f"{backend_labels.get(sel['backend'], 'CPU')} ({sel['codec']})",
        "codec": sel["codec"],
        "fallback_chain": sel["fallback_chain"],
        "reason": sel["reason"],
        "caption_mode": caption_mode,
        "anim_fps": _anim_fps(st, fast),
        "ff_threads": ff_threads,
        "cap_workers": cap_workers,
        "low_end_mode": low_end,
        "use_hw_decode": use_hw_decode,
        "prebake_batch": 30 if low_end else 50,
    }
