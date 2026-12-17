"""1-Click Documentary Video Editing Templates Pack for MrCaptions.
Inspired by high-retention YouTube documentary styles (Archive Desk, Teal Dossier, Red Protocol,
Paper Collage, Parallax Archive, Deep Wild, Apex Tier, Dispatch).
Applies coordinated Caption Style + Look FX + Cut Transitions + Ken Burns Motion + Opening Title Card
in one undoable step, cleanly replacing previous template FX when switching styles."""
from __future__ import annotations

import os
from .paths import ASSETS

POSTER_DIR = os.path.join(ASSETS, "doc_templates")

DOC_TEMPLATES = [
    {
        "id": "archive_desk",
        "name": "Archive Desk",
        "niche": "History · WW2 · Archival Docs",
        "desc": "Warm archival grade, subtle film grain, classic gold cinema captions, smooth cross-dissolves & Ken Burns.",
        "accent": "#EAB308",
        "caption_tpl": "cine_gold",
        "color_grade": {"br": -0.04, "ct": 1.16, "sat": 0.62, "temp": 0.36},
        "motion_style": "archival_push",
        "fx": [
            {"fx": "vintage_fade", "strength": 0.88},
            {"fx": "film_8mm", "strength": 0.65},
        ],
        "transition": {"kind": "fade", "dur": 0.45},
        "ken_burns": True,
        "title_card": {
            "text": "ARCHIVE FILE · 1945",
            "color": "#FDE68A",
            "bg": "#1C1917",
            "x": 0.5, "y": 0.16, "size": 1.05, "dur": 3.5,
        },
    },
    {
        "id": "teal_dossier",
        "name": "Teal Dossier",
        "niche": "News · AI / Tech · Geopolitics",
        "desc": "Dark investigative cinema look, crisp Vox documentary captions, dip-to-black cuts & dossier header.",
        "accent": "#14B8A6",
        "caption_tpl": "cine_vox",
        "color_grade": {"br": -0.08, "ct": 1.24, "sat": 0.78, "temp": -0.42},
        "motion_style": "handheld_dossier",
        "fx": [
            {"fx": "dark_cinema", "strength": 0.88},
            {"fx": "wobble", "strength": 0.34},
            {"fx": "grain", "strength": 0.42},
        ],
        "transition": {"kind": "fadeblack", "dur": 0.35},
        "ken_burns": True,
        "title_card": {
            "text": "CASE DOSSIER · INVESTIGATION",
            "color": "#5EEAD4",
            "bg": "#0F172A",
            "x": 0.5, "y": 0.16, "size": 1.0, "dur": 3.5,
        },
    },
    {
        "id": "red_protocol",
        "name": "Red Protocol",
        "niche": "AI Thriller · Cyber · Tech Docs",
        "desc": "Moody dark cinema grade with warm light-leak glow, bold News Red captions & dramatic black dips.",
        "accent": "#EF4444",
        "caption_tpl": "classic_news",
        "color_grade": {"br": -0.14, "ct": 1.34, "sat": 1.28, "temp": 0.44},
        "motion_style": "thriller_punch",
        "fx": [
            {"fx": "dark_cinema", "strength": 0.88},
            {"fx": "light_leak", "strength": 0.78},
            {"fx": "glitch", "strength": 0.38},
        ],
        "transition": {"kind": "fadeblack", "dur": 0.40},
        "ken_burns": True,
        "title_card": {
            "text": "RED PROTOCOL · CLASSIFIED",
            "color": "#FCA5A5",
            "bg": "#1F0909",
            "x": 0.5, "y": 0.16, "size": 1.05, "dur": 3.5,
        },
    },
    {
        "id": "collage_paper",
        "name": "Paper Collage",
        "niche": "Vox Explainer · Business · History",
        "desc": "Tactile paper texture + soft light, clean Vox explainer captions & snappy cross-dissolve cuts.",
        "accent": "#F97316",
        "caption_tpl": "cine_vox",
        "color_grade": {"br": 0.08, "ct": 1.12, "sat": 0.92, "temp": 0.12},
        "motion_style": "paper_cutout",
        "fx": [
            {"fx": "paper_texture", "strength": 0.88},
            {"fx": "soft_light", "strength": 0.62},
        ],
        "transition": {"kind": "fade", "dur": 0.30},
        "ken_burns": True,
        "title_card": {
            "text": "THE FULL STORY",
            "color": "#FEF3C7",
            "bg": "#1E293B",
            "x": 0.5, "y": 0.16, "size": 1.1, "dur": 3.2,
        },
    },
    {
        "id": "parallax_archive",
        "name": "Parallax Archive",
        "niche": "History Myths · Turning Points",
        "desc": "Classic 8mm archival texture + subtle dust scratches, Noir Film captions & slow dreamy dissolves.",
        "accent": "#94A3B8",
        "caption_tpl": "cine_noir",
        "color_grade": {"br": -0.06, "ct": 1.38, "sat": 0.12, "temp": -0.04},
        "motion_style": "noir_parallax",
        "fx": [
            {"fx": "film_8mm", "strength": 0.86},
            {"fx": "dust_scratches", "strength": 0.72},
        ],
        "transition": {"kind": "fade", "dur": 0.50},
        "ken_burns": True,
        "title_card": {
            "text": "MYTH VS REALITY",
            "color": "#F8FAFC",
            "bg": "#0F172A",
            "x": 0.5, "y": 0.16, "size": 1.05, "dur": 3.5,
        },
    },
    {
        "id": "deep_wild",
        "name": "Deep Wild",
        "niche": "Nature · Ocean · Mystery Docs",
        "desc": "Atmospheric deep-cinema contrast + subtle bloom, clean Cinema captions & gentle long dissolves.",
        "accent": "#38BDF8",
        "caption_tpl": "classic_cinema",
        "color_grade": {"br": -0.04, "ct": 1.18, "sat": 1.34, "temp": -0.28},
        "motion_style": "ocean_drift",
        "fx": [
            {"fx": "dark_cinema", "strength": 0.65},
            {"fx": "bloom", "strength": 0.72},
        ],
        "transition": {"kind": "fade", "dur": 0.55},
        "ken_burns": True,
        "title_card": {
            "text": "INTO THE UNKNOWN",
            "color": "#BAE6FD",
            "bg": "#082F49",
            "x": 0.5, "y": 0.16, "size": 1.05, "dur": 3.5,
        },
    },
    {
        "id": "apex_tier",
        "name": "Apex Tier",
        "niche": "Ranking · Finance · Versus Docs",
        "desc": "Punchy retro-color grade + subtle glow, Cinema Gold captions & sleek directional wipe transitions.",
        "accent": "#22C55E",
        "caption_tpl": "cine_gold",
        "color_grade": {"br": 0.06, "ct": 1.26, "sat": 1.42, "temp": 0.12},
        "motion_style": "viral_pop",
        "fx": [
            {"fx": "retro_color", "strength": 0.84},
            {"fx": "glow", "strength": 0.64},
        ],
        "transition": {"kind": "wipeleft", "dur": 0.30},
        "ken_burns": True,
        "title_card": {
            "text": "TOP TIER · RANKING",
            "color": "#86EFAC",
            "bg": "#052E16",
            "x": 0.5, "y": 0.16, "size": 1.1, "dur": 3.0,
        },
    },
    {
        "id": "dispatch",
        "name": "Dispatch",
        "niche": "Breaking History · Field Briefing",
        "desc": "Documentary newsroom feel: crisp vintage tone, subtle grain, News Red captions & sharp black cuts.",
        "accent": "#F43F5E",
        "caption_tpl": "classic_news",
        "color_grade": {"br": -0.05, "ct": 1.28, "sat": 0.52, "temp": -0.16},
        "motion_style": "news_snap",
        "fx": [
            {"fx": "vintage_fade", "strength": 0.60},
            {"fx": "old_tv", "strength": 0.76},
        ],
        "transition": {"kind": "fadeblack", "dur": 0.35},
        "ken_burns": True,
        "title_card": {
            "text": "FIELD DISPATCH",
            "color": "#FECDD3",
            "bg": "#18181B",
            "x": 0.5, "y": 0.16, "size": 1.05, "dur": 3.2,
        },
    },
]

BY_ID = {t["id"]: t for t in DOC_TEMPLATES}


def poster_path(tpl_id: str) -> str:
    p = os.path.join(POSTER_DIR, f"{tpl_id}.jpg")
    return p if os.path.isfile(p) else ""


def ai_plan_documentary_edit(router, tpl: dict, caps: list, total_dur: float) -> dict | None:
    """Ask the active AI chatbot (Pollinations Free / Groq / Gemini / GitHub Models / Ollama) to customize
    the documentary style specifically for this video's script so no two videos get identical cookie-cutter edits."""
    if router is None:
        return None
    import json as _json
    import re as _re
    try:
        from .ai.provider_base import AIRequest
        lines = []
        for c in (caps or [])[:35]:
            s_t = float(c.get("s") or 0.0)
            txt = str(c.get("text") or " ".join(str(w.get("t") or w.get("w") or "") for w in (c.get("words") or []))).strip()
            if txt:
                lines.append(f"[{s_t:.1f}s] {txt}")
        if not lines:
            return None
        pid = getattr(router, "default_provider_id", "") or "g4f_free"
        if hasattr(router, "is_provider_ready") and not router.is_provider_ready(pid):
            pid = "g4f_free" if "g4f_free" in router.providers else "pollinations_free"
        sys_p = (
            f"You are a senior Netflix/Vox documentary editor applying the '{tpl['name']}' style ({tpl['desc']}) "
            f"to a {total_dur:.1f}s video. Return ONLY a JSON object with: "
            "opening_title (2-5 crisp uppercase words about the script's real topic), "
            "chapters (list of 1-3 objects {t: float_sec, text: '2-4 UPPERCASE WORDS'}), "
            "transitions (list of 2-4 transition kinds from: fade, fadeblack, wipeleft, wiperight, smoothleft, dissolve), "
            "fx_scale (float 0.75 to 1.15 for look intensity), "
            "camera_intensity (float 0.8 to 1.3 for Ken Burns pan/zoom strength)."
        )
        req = AIRequest(
            system_prompt=sys_p,
            messages=[{"role": "user", "content": "\n".join(lines)[:2400]}],
            temperature=0.55,
            max_tokens=500,
        )
        resp = router.route_generate(req, provider_id=pid)
        raw = str(getattr(resp, "text", "") or "").strip()
        m = _re.search(r"\{[\s\S]*\}", raw)
        if not m:
            return None
        plan = _json.loads(m.group(0))
        return plan if isinstance(plan, dict) else None
    except Exception:
        return None


def apply_documentary_template(
    win,
    tpl_id: str,
    apply_fx: bool = True,
    apply_captions: bool = True,
    apply_transitions: bool = True,
    apply_ken_burns: bool = True,
    apply_title: bool = True,
    ai_plan: dict | None = None,
) -> dict:
    """Apply a complete documentary editing preset to `win` in a single undoable step.
    Returns a summary dict of what was applied."""
    tpl = BY_ID.get(tpl_id)
    if not tpl:
        raise ValueError(f"Unknown documentary template: {tpl_id}")

    from . import fx as FX
    from . import sequence as Q
    from . import templates as T

    win.push_undo()
    total = max(1.0, float(win.duration() or 0.0))
    summary = {"name": tpl["name"], "fx": 0, "transitions": 0, "ken_burns": 0, "caption_tpl": None, "title": False}

    # 1. Caption template
    if apply_captions and tpl.get("caption_tpl"):
        cid = tpl["caption_tpl"]
        if any(t["id"] == cid for t in T.TEMPLATES):
            win.apply_template(cid, push=False)
            summary["caption_tpl"] = cid

    # 2. Look FX (replace any previous doc_tpl FX so switching presets stays clean)
    # Place on top composite FX lane (vtrack=None, target_scope='all') so it grades Main Video + ALL B-roll tracks!
    fx_scale = max(0.65, min(1.25, float((ai_plan or {}).get("fx_scale") or 1.0)))
    fxl = list(win.ov.get("fx") or [])
    fxl = [e for e in fxl if not e.get("doc_tpl")]
    if apply_fx:
        for spec in tpl.get("fx") or []:
            item = FX.normalize_item({
                "id": Q.new_id(),
                "fx": spec["fx"],
                "start": 0.0,
                "dur": total,
                "amt": min(1.0, float(spec.get("strength", 0.7)) * fx_scale),
                "enabled": True,
                "vtrack": None,
                "target_scope": "all",
                "doc_tpl": tpl_id,
            })
            fxl.append(item)
            summary["fx"] += 1
    win.ov["fx"] = fxl
    win.ov["active_doc_tpl"] = {
        "id": tpl_id,
        "fx": bool(apply_fx),
        "captions": bool(apply_captions),
        "transitions": bool(apply_transitions),
        "ken_burns": bool(apply_ken_burns),
        "title": bool(apply_title),
    }

    # 3. Transitions on cuts (AI-varied transition palette per cut when ai_plan is provided!)
    if apply_transitions and tpl.get("transition"):
        tr_spec = tpl["transition"]
        valid_tr = {"fade", "fadeblack", "wipeleft", "wiperight", "smoothleft", "dissolve"}
        ai_trs = [str(x).lower() for x in ((ai_plan or {}).get("transitions") or []) if str(x).lower() in valid_tr]
        tr_pool = ai_trs if ai_trs else [tr_spec["kind"]]
        tdur = float(tr_spec.get("dur", 0.35))
        tr_idx = 0
        # Main track cuts (clips[1:])
        for c in (win.clips or [])[1:]:
            if not Q.is_blank(c):
                c["trans"] = tr_pool[tr_idx % len(tr_pool)]
                c["trans_d"] = round(min(tdur, max(0.15, Q.dur(c) * 0.4)), 2)
                c["doc_tr"] = tpl_id
                tr_idx += 1
                summary["transitions"] += 1
        # B-roll adjacent cuts on same video track
        by_vt = {}
        for a in win.aclips or []:
            vt = int(a.get("vt") or 0)
            if vt >= 1:
                by_vt.setdefault(vt, []).append(a)
        for vt, arr in by_vt.items():
            arr.sort(key=lambda x: float(x.get("start", 0.0)))
            for prev, cur in zip(arr, arr[1:]):
                gap = abs(float(cur.get("start", 0.0)) - (float(prev.get("start", 0.0)) + Q.dur(prev)))
                if gap <= 0.25:
                    cur["trans"] = tr_pool[tr_idx % len(tr_pool)]
                    cur["trans_d"] = round(min(tdur, max(0.15, Q.dur(cur) * 0.4)), 2)
                    cur["doc_tr"] = tpl_id
                    tr_idx += 1
                    summary["transitions"] += 1

    # 4. Distinct Per-Template Color Grade (`adj`) + Signature Camera Motion on ALL video, B-roll & image clips!
    from . import motion as M
    vis_clips = [c for c in (win.clips or []) if not Q.is_blank(c)] + [
        a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1
    ]
    cg = tpl.get("color_grade") or {}
    if apply_fx and cg:
        for c in vis_clips:
            adj = dict(M.ADJ_DEF)
            adj.update(cg)
            c["adj"] = adj

    if apply_ken_burns and tpl.get("ken_burns"):
        mstyle = tpl.get("motion_style") or "archival_push"
        cam_mult = max(0.75, min(1.35, float((ai_plan or {}).get("camera_intensity") or 1.0)))
        for ci, c in enumerate(vis_clips):
            _ken_burns(c, ci, mstyle, cam_mult, tpl_id)
            summary["ken_burns"] += 1

    # 5. Opening documentary title card + AI-generated chapter cards (replaces previous doc_tpl titles cleanly)
    layers = list(win.ov.get("layers") or [])
    layers = [l for l in layers if not l.get("doc_tpl")]
    if apply_title and tpl.get("title_card"):
        tc = tpl["title_card"]
        dur = min(float(tc.get("dur", 3.5)), total)
        open_txt = str((ai_plan or {}).get("opening_title") or tc["text"]).strip().upper()[:42]
        layers.append({
            "id": Q.new_id(),
            "kind": "text",
            "text": open_txt,
            "s": 0.0,
            "e": dur,
            "x": float(tc.get("x", 0.5)),
            "y": float(tc.get("y", 0.16)),
            "size": float(tc.get("size", 1.0)),
            "color": tc.get("color", "#FFFFFF"),
            "bg": tc.get("bg", "#111827"),
            "vtrack": None,
            "doc_tpl": tpl_id,
        })
        # Add AI chapter title cards across the documentary if AI returned chapters
        for ch in ((ai_plan or {}).get("chapters") or [])[:3]:
            try:
                ct = float(ch.get("t") or 0.0)
                ctxt = str(ch.get("text") or "").strip().upper()[:38]
                if ctxt and 4.0 <= ct < total - 2.0:
                    layers.append({
                        "id": Q.new_id(),
                        "kind": "text",
                        "text": ctxt,
                        "s": ct,
                        "e": min(total, ct + 3.0),
                        "x": float(tc.get("x", 0.5)),
                        "y": float(tc.get("y", 0.16)),
                        "size": float(tc.get("size", 0.95)),
                        "color": tc.get("color", "#FFFFFF"),
                        "bg": tc.get("bg", "#111827"),
                        "vtrack": None,
                        "doc_tpl": tpl_id,
                    })
            except Exception:
                continue
        summary["title"] = True
        summary["ai_directed"] = bool(ai_plan)
    win.ov["layers"] = layers

    # Refresh timeline, FX panel, layers, and Player preview
    win.__dict__.get("_vt_adj", {}).clear()
    win.__dict__.get("_vt_fx", {}).clear()
    win.view._clip_fx_cache = (None, None)
    win.view.fx_items = win.fx_items()
    if hasattr(win, "tl"):
        win.tl.set_items(win.view.fx_items, win.ov.get("layers"))
    if hasattr(win, "fx_refresh"):
        win.fx_refresh()
    if hasattr(win, "_layers_refresh"):
        win._layers_refresh()
    win._seq_changed(keep_player=True)
    if hasattr(win, "_vt_layers"):
        win.view.vlayers = win._vt_layers(getattr(win, "_t", 0.0))
    win.update_preview()
    win.autosave()
    return summary


def _ken_burns(c, ci, mstyle, cam_mult=1.0, tpl_id=""):
    """The template's signature camera motion on one clip (position / scale / rotation keyframes).
    The player and the export both draw these keyframes, so no extra centre zoom is added on top."""
    from . import sequence as Q
    z_in = (ci % 2 == 0)
    c.pop("zoom", None)
    cdur = max(0.5, float(Q.dur(c) or 3.0))
    kf = dict(c.get("kf") or {})
    kf.pop("r", None)
    kf.pop("y", None)
    sgn = 1.0 if z_in else -1.0
    if mstyle == "paper_cutout":
        kf["s"] = [[0.0, 0.84], [cdur, 0.91]]
        kf["r"] = [[0.0, round(-3.4 * sgn, 2)], [cdur, round(1.8 * sgn, 2)]]
        kf["x"] = [[0.0, round(-0.03 * sgn, 4)], [cdur, round(0.03 * sgn, 4)]]
    elif mstyle == "noir_parallax":
        kf["s"] = [[0.0, 1.14], [cdur, 1.14]]
        kf["x"] = [[0.0, round(-0.055 * sgn * cam_mult, 4)], [cdur, round(0.055 * sgn * cam_mult, 4)]]
    elif mstyle == "thriller_punch":
        kf["s"] = [[0.0, 1.22], [min(0.45, cdur * 0.35), 1.08], [cdur, 1.02]]
        kf["r"] = [[0.0, round(1.8 * sgn, 2)], [cdur, 0.0]]
        kf["x"] = [[0.0, 0.0], [cdur, round(0.02 * sgn, 4)]]
    elif mstyle == "viral_pop":
        kf["s"] = [[0.0, 0.94], [min(0.30, cdur * 0.25), 1.08], [cdur, 1.14]]
        kf["x"] = [[0.0, 0.0], [cdur, round(-0.018 * sgn, 4)]]
    elif mstyle == "handheld_dossier":
        kf["s"] = [[0.0, 1.06], [cdur * 0.5, 1.13], [cdur, 1.08]]
        kf["x"] = [[0.0, round(-0.025 * sgn, 4)], [cdur * 0.5, round(0.025 * sgn, 4)], [cdur, round(-0.01 * sgn, 4)]]
        kf["r"] = [[0.0, round(-1.2 * sgn, 2)], [cdur, round(1.2 * sgn, 2)]]
    elif mstyle == "ocean_drift":
        kf["s"] = [[0.0, 1.02], [cdur, round(1.12 * cam_mult, 3)]]
        kf["y"] = [[0.0, -0.02], [cdur, 0.02]]
        kf["x"] = [[0.0, round(-0.02 * sgn, 4)], [cdur, round(0.02 * sgn, 4)]]
    elif mstyle == "news_snap":
        kf["s"] = [[0.0, 1.08 if z_in else 1.02], [cdur, 1.02 if z_in else 1.10]]
        kf["x"] = [[0.0, 0.0], [cdur, 0.0]]
    else:  # archival_push
        kf["s"] = [[0.0, 1.02 if z_in else 1.16], [cdur, 1.16 if z_in else 1.02]]
        kf["x"] = [[0.0, round(-0.022 * sgn, 4)], [cdur, round(0.022 * sgn, 4)]]
    c["kf"] = kf
    c["ken_burns"] = True
    c["doc_kb"] = tpl_id or True


def sync_documentary_template_duration(win) -> bool:
    """Keep active documentary template Look FX covering 100% of the timeline when videos/B-roll are added later."""
    cfg = (getattr(win, "ov", None) or {}).get("active_doc_tpl")
    if not isinstance(cfg, dict):
        return False
    tpl = BY_ID.get(cfg.get("id"))
    if not tpl:
        return False
    total = float(win.duration() or 0.0)
    if total <= 0.05:
        return False
    changed = False
    for e in (win.ov.get("fx") or []):
        if e.get("doc_tpl") == cfg.get("id"):
            if abs(float(e.get("dur") or 0.0) - total) > 0.25 or float(e.get("start") or 0.0) > 0.01:
                e["start"] = 0.0
                e["dur"] = total
                changed = True
    if cfg.get("ken_burns") and tpl.get("ken_burns"):
        vis_clips = [c for c in (win.clips or []) if not c.get("blank")] + [
            a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1
        ]
        for ci, c in enumerate(vis_clips):
            if not c.get("ken_burns"):
                _ken_burns(c, ci, tpl.get("motion_style") or "archival_push", 1.0, cfg.get("id") or "")
                changed = True
    if changed and hasattr(win, "view"):
        win.view.fx_items = win.fx_items()
        if hasattr(win, "tl"):
            win.tl.set_items(win.view.fx_items, win.ov.get("layers"))
    return changed


def clear_documentary_template(win) -> int:
    """Remove all FX, composition layers, template SFX and title cards added by documentary templates/packs."""
    win.push_undo()
    win.ov.pop("active_doc_tpl", None)
    fxl = list(win.ov.get("fx") or [])
    layers = list(win.ov.get("layers") or [])
    ac_before = len(win.aclips or [])
    cl_before = len(win.clips or [])
    new_fx = [e for e in fxl if not e.get("doc_tpl") and not e.get("doc_comp_group")]
    new_layers = [l for l in layers if not l.get("doc_tpl") and not l.get("doc_comp_group")]
    win.aclips = [a for a in (win.aclips or []) if not a.get("doc_comp_group") and not a.get("doc_tpl")]
    win.clips = [c for c in (win.clips or []) if not c.get("doc_comp_group") and not c.get("doc_tpl")]
    removed = (
        (len(fxl) - len(new_fx))
        + (len(layers) - len(new_layers))
        + (ac_before - len(win.aclips))
        + (cl_before - len(win.clips))
    )
    win.ov["fx"] = new_fx
    win.ov["layers"] = new_layers
    for c in list(win.clips or []) + [a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1]:
        c.pop("adj", None)
        if c.pop("doc_kb", None):  # the template's camera motion goes too
            kf = {k: v for k, v in (c.get("kf") or {}).items() if k not in ("x", "y", "s", "r")}
            if kf:
                c["kf"] = kf
            else:
                c.pop("kf", None)
            c.pop("ken_burns", None)
            c.pop("zoom", None)
            removed += 1
        if c.pop("doc_tr", None):  # and its transitions
            c.pop("trans", None)
            c.pop("trans_d", None)
            removed += 1
    win.__dict__.get("_vt_adj", {}).clear()
    win.__dict__.get("_vt_fx", {}).clear()
    win.view._clip_fx_cache = (None, None)
    win.view.fx_items = win.fx_items()
    if hasattr(win, "tl"):
        win.tl.set_items(win.view.fx_items, win.ov.get("layers"))
    if hasattr(win, "fx_refresh"):
        win.fx_refresh()
    if hasattr(win, "_layers_refresh"):
        win._layers_refresh()
    if hasattr(win, "_seq_changed"):
        win._seq_changed(keep_player=False)
    else:
        win.update_preview()
    win.autosave()
    return removed
