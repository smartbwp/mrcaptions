"""Compact read-only snapshot extractor of the active MrCaptions project for AI context."""
import base64

from .. import broll_library as BL, overlays as O, sequence as Q, templates


def extract_project_context(win, max_clips=40, max_caps=60):
    """Build compact JSON-serializable state from MainWindow without transmitting raw media files."""
    if win is None:
        return {"project_id": "empty", "duration": 0.0, "clips": [], "aclips": [], "captions": []}
    w, h = win.canvas()
    fps = float((win.info or {}).get("fps") or 30.0)
    tflags = dict(getattr(win, "tflags", {}) or {})
    locked = [k for k, v in tflags.items() if isinstance(v, dict) and v.get("lock")]

    sts = Q.starts(win.clips) if win.clips else []
    main_clips = []
    for idx, c in enumerate((win.clips or [])[:max_clips]):
        cid = str(c.get("id") or f"v_{idx}")
        st_t = float(sts[idx]) if idx < len(sts) else 0.0
        main_clips.append({
            "id": cid,
            "index": idx,
            "track": "main",
            "type": "blank" if Q.is_blank(c) else ("image" if (c.get("info") or {}).get("image") else "video"),
            "start": round(st_t, 3),
            "duration": round(Q.dur(c), 3),
            "in": round(float(c.get("in", 0.0)), 3),
            "out": round(float(c.get("out", 0.0)), 3),
            "speed": round(Q.speed(c), 3),
            "trans": c.get("trans"),
            "off": bool(c.get("off")),
            "has_audio": bool((c.get("info") or {}).get("has_audio")),
        })

    overlay_clips = []
    for idx, a in enumerate((win.aclips or [])[:max_clips]):
        aid = str(a.get("id") or f"a_{idx}")
        tk = Q.track_key(a)
        overlay_clips.append({
            "id": aid,
            "index": idx,
            "track": tk,
            "vt": int(a.get("vt") or 0),
            "music": bool(a.get("music")),
            "sfx": bool(a.get("sfx")),
            "is_image": bool((a.get("info") or {}).get("image")),
            "start": round(float(a.get("start", 0.0)), 3),
            "duration": round(Q.dur(a), 3),
            "volume": round(float(a.get("vol", 1.0)), 2),
        })

    cap_samples = []
    for idx, c in enumerate((win.caps or [])[:max_caps]):
        cap_samples.append({
            "i": idx,
            "s": round(float(c.get("s", 0.0)), 2),
            "e": round(float(c.get("e", 0.0)), 2),
            "text": (c.get("text") or "").strip()[:120],
            "words": len(c.get("words") or []),
        })

    fxs = [{"id": str(f.get("fx") or f.get("id") or ""),
            "s": round(float(f.get("start", f.get("s", 0.0))), 2),
            "e": round(float(f.get("start", 0.0)) + float(f.get("dur", 0.0)) if "dur" in f else float(f.get("e", 0.0)), 2)}
           for f in (win.fx_items() if hasattr(win, "fx_items") else [])]

    ov = win.overlay_state() if hasattr(win, "overlay_state") else {}
    texts = [{"text": t.get("text", ""), "s": round(float(t.get("s", 0.0)), 2),
              "e": round(float(t.get("e", 0.0)), 2)} for t in (ov.get("texts") or [])[:20]]

    sel_k, sel_i = getattr(win, "csel", ("", -1))
    try:
        broll_cnt = BL.category_counts().get("all", 0)
    except Exception:
        broll_cnt = 0

    tpl_list = [t["id"] for t in (templates.all_templates() if hasattr(templates, "all_templates") else [])][:20]

    return {
        "project_id": getattr(win, "project_file", None) or getattr(win, "project_path", None) or "unsaved_project",
        "resolution": f"{w}x{h}",
        "orientation": "portrait" if h > w else ("landscape" if w > h else "square"),
        "fps": round(fps, 2),
        "duration": round(float(win.duration() if hasattr(win, "duration") else 0.0), 3),
        "playhead": round(float(win.cur_t() if hasattr(win, "cur_t") else 0.0), 3),
        "selected": {"kind": sel_k, "index": sel_i, "caption_index": getattr(win, "sel", -1)},
        "locked_tracks": locked,
        "caption_template": getattr(win, "tpl_id", ""),
        "available_templates": tpl_list,
        "captions_count": len(win.caps or []),
        "captions_sample": cap_samples,
        "clips": main_clips,
        "aclips": overlay_clips,
        "effects": fxs,
        "text_overlays": texts,
        "broll_library_count": broll_cnt,
        "ripple_mode": bool(getattr(getattr(win, "tl", None), "ripple", False)),
        "snap_mode": bool(getattr(getattr(win, "tl", None), "snap", True)),
    }


def sample_preview_frame_b64(win, max_width=512):
    """Capture current player frame as base64 PNG ONLY when user explicitly authorizes vision upload."""
    fr = getattr(getattr(win, "view", None), "frame", None)
    if fr is None or fr.isNull():
        return ""
    from PySide6.QtCore import QBuffer, QIODevice, Qt
    scaled = fr.scaledToWidth(min(max_width, fr.width()), Qt.SmoothTransformation) if fr.width() > max_width else fr
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    scaled.save(buf, "PNG")
    return base64.b64encode(bytes(buf.data())).decode("ascii")
