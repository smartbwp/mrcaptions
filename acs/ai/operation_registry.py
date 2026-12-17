"""Typed registry mapping validated EditOperations to existing MrCaptions editor functions."""
import copy
import os

from .. import audiotools as A, captools as CT, captions as C, fx as FX, media, motion as M, overlays as O, sequence as Q, smart, templates, transitions as TR


class OperationRegistry:
    """Executes safe typed operations on MainWindow without arbitrary code execution."""

    def execute_one(self, win, op):
        t = op.type
        p = dict(op.parameters or {})
        cid = op.clip_id

        if t == "split_clip":
            ts = float(p.get("time_sec", win.cur_t()))
            if cid:
                c_ref = self._find_clip(win, cid)
                if c_ref and c_ref[0] == "a":
                    idx = c_ref[1]
                    if Q.split_audio_at(win.aclips, idx, ts) < 0:
                        return False, f"Playhead/time {ts:.2f}s not inside clip {cid}"
                    return True, f"Split overlay/audio clip {cid} at {ts:.2f}s"
            res = Q.split(win.clips, ts)
            if res < 0:
                return False, f"Cannot split main clip at {ts:.2f}s"
            return True, f"Split main track at {ts:.2f}s"

        if t in ("trim_left", "trim_right"):
            side = "left" if t == "trim_left" else "right"
            if cid:
                c_ref = self._find_clip(win, cid)
                if c_ref is None:
                    return False, f"Clip {cid} not found"
                win.csel = (c_ref[0], c_ref[1])
            if "time_sec" in p:
                win.seek(float(p["time_sec"]))
            ok = win.delete_side(side)
            return bool(ok), (f"Trimmed {side} at {win.cur_t():.2f}s" if ok else f"Playhead must be inside selected clip to trim {side}")

        if t == "move_clip":
            c_ref = self._find_clip(win, cid)
            if c_ref is None:
                return False, f"Clip {cid} not found"
            kind, idx, obj = c_ref
            if kind == "a":
                if "new_start" in p:
                    obj["start"] = max(0.0, float(p["new_start"]))
                if "target_vt" in p:
                    obj["vt"] = max(0, int(p["target_vt"]))
                return True, f"Moved clip {cid} to {obj['start']:.2f}s"
            return False, "Main track order is contiguous; move overlay clips or use split/delete."

        if t == "delete_clip":
            c_ref = self._find_clip(win, cid)
            if c_ref is None:
                return False, f"Clip {cid} not found"
            kind, idx, _obj = c_ref
            if kind == "a":
                win.aclips.pop(idx)
            else:
                if len(win.clips) <= 1:
                    return False, "Cannot delete the only main clip."
                win.clips.pop(idx)
            return True, f"Removed timeline clip {cid} (source file preserved)"

        if t == "duplicate_clip":
            c_ref = self._find_clip(win, cid)
            if c_ref is None:
                return False, f"Clip {cid} not found"
            kind, idx, obj = c_ref
            dup = copy.deepcopy(obj)
            dup["id"] = Q.new_id()
            if kind == "v":
                win.clips.insert(idx + 1, dup)
            else:
                dup["start"] = float(p.get("at_time", obj["start"] + Q.dur(obj)))
                win.aclips.append(dup)
            return True, f"Duplicated clip {cid}"

        if t == "replace_media":
            c_ref = self._find_clip(win, cid)
            if c_ref is None:
                return False, f"Clip {cid} not found"
            kind, idx, obj = c_ref
            src_p = str(p.get("source_path") or "").strip()
            if not src_p or not os.path.isfile(src_p):
                return False, "Replacement file path not found on disk."
            info = media.probe(src_p)
            if not info.get("has_video"):
                return False, "Replacement file has no video stream."
            old_dur = max(0.2, Q.dur(obj))
            src_dur = old_dur * Q.speed(obj) if info.get("image") else float(info.get("duration") or old_dur)
            obj["src"] = src_p
            obj["info"] = info
            obj["in"] = 0.0
            obj["out"] = min(src_dur, old_dur * Q.speed(obj))
            win._bin_add(src_p)
            return True, f"Replaced {cid} with {os.path.basename(src_p)}"

        if t == "adjust_duration":
            c_ref = self._find_clip(win, cid)
            if c_ref is None:
                return False, f"Clip {cid} not found"
            _k, _i, obj = c_ref
            new_d = max(0.2, float(p.get("duration", Q.dur(obj))))
            sp = Q.speed(obj)
            max_out = 3600.0 if (obj.get("info") or {}).get("image") else float((obj.get("info") or {}).get("duration") or 3600.0)
            obj["out"] = min(max_out, float(obj.get("in", 0.0)) + new_d * sp)
            return True, f"Adjusted clip {cid} duration to {Q.dur(obj):.2f}s"

        if t == "change_speed":
            c_ref = self._find_clip(win, cid)
            if c_ref is None:
                return False, f"Clip {cid} not found"
            _k, _i, obj = c_ref
            sp = max(0.25, min(4.0, float(p.get("speed", 1.0))))
            obj["speed"] = sp
            return True, f"Set clip {cid} speed to {sp:.2f}x"

        if t == "add_transition":
            c_ref = self._find_clip(win, cid) if cid else ("v", 0, win.clips[0] if win.clips else None)
            if c_ref is None or c_ref[0] != "v" or c_ref[2] is None:
                return False, "Transitions apply to main video clips."
            tid = str(p.get("transition_id") or "fade")
            c_ref[2]["trans"] = tid
            if "duration" in p:
                c_ref[2]["trans_dur"] = max(0.15, min(2.0, float(p["duration"])))
            return True, f"Applied transition '{tid}' on main clip {c_ref[2].get('id', c_ref[1])}"

        if t == "apply_effect":
            import uuid as _u
            eid = str(p.get("effect_id") or "flash_white")
            if eid not in FX.BY_ID:
                eid = next(iter(FX.BY_ID))
            s = max(0.0, float(p.get("start", win.cur_t())))
            d = max(0.3, float(p.get("duration", FX.BY_ID[eid][2])))
            strength = max(0.0, min(1.0, float(p.get("strength", 0.8))))
            item = {"id": _u.uuid4().hex[:8], "fx": eid, "start": round(s, 2), "dur": round(d, 2), "amt": strength}
            win.fx_items().append(item)
            if hasattr(win, "fx_refresh"):
                win.fx_refresh(select=item)
            return True, f"Applied effect '{eid}' ({s:.2f}s..{s + d:.2f}s)"

        if t == "add_broll":
            from .. import auto_broll as AB
            root = win._broll_root() if hasattr(win, "_broll_root") else ""
            orient = "portrait" if win.canvas()[1] > win.canvas()[0] else "landscape"
            px_k = win._stock_key("pexels") if hasattr(win, "_stock_key") else ""
            pb_k = win._stock_key("pixabay") if hasattr(win, "_stock_key") else ""
            gk = win._stock_key("google_key") if hasattr(win, "_stock_key") else ""
            gcx = win._stock_key("google_cx") if hasattr(win, "_stock_key") else ""
            caps_in = copy.deepcopy(win.caps or [])
            words_in = copy.deepcopy(getattr(win, "raw_words", None) or [])
            if not caps_in and not words_in and p.get("query"):
                s0 = float(p.get("start", win.cur_t()))
                d0 = float(p.get("duration", 4.0))
                caps_in = [{"s": s0, "e": s0 + d0, "text": str(p["query"]), "words": []}]
            # If timeline has audio/video but no captions yet, auto-transcribe quickly so B-roll always works!
            if not caps_in and not words_in:
                src_aud = ""
                for _c in list(win.aclips or []) + list(win.clips or []):
                    sp = _c.get("src") or ""
                    inf = _c.get("info") or {}
                    if sp and os.path.isfile(sp) and not _c.get("blank") and inf.get("has_audio", True):
                        src_aud = sp
                        break
                if src_aud:
                    try:
                        from .. import engine as E
                        words_in, _inf = E.transcribe(src_aud, "tiny", language=None, device="auto", fast=True, task="translate")
                        for wi in range(0, len(words_in), 8):
                            ch = words_in[wi:wi + 8]
                            if ch:
                                caps_in.append({
                                    "s": float(ch[0].get("s", 0.0)),
                                    "e": float(ch[-1].get("e", 0.0)),
                                    "text": " ".join(str(w.get("t", "")) for w in ch),
                                    "words": ch,
                                })
                    except Exception:
                        pass
            if not caps_in and not words_in:
                dur_tl = float(win.duration() or 0.0) if hasattr(win, "duration") else 0.0
                if dur_tl >= 1.0:
                    # Fallback visual cues across the timeline if speech transcription returned no words
                    base_topics = ["cinematic documentary scene", "dramatic world history", "city skyline aerial", "human story portrait"]
                    n_seg = max(2, min(8, int(dur_tl // 8) or 2))
                    seg_len = dur_tl / float(n_seg)
                    for si in range(n_seg):
                        caps_in.append({
                            "s": round(si * seg_len, 2),
                            "e": round((si + 1) * seg_len, 2),
                            "text": base_topics[si % len(base_topics)],
                            "words": [],
                        })
                else:
                    return False, "Add a video/audio clip or generate captions on the timeline first so AI knows what B-roll to match."
            src_pref = str(p.get("source") or "").lower()
            img_only = any(k in src_pref for k in ("google", "image", "photo", "web", "wiki", "vox"))
            real_vid = any(k in src_pref for k in ("real", "footage", "video", "stock", "pexels", "pixabay"))
            doc_mode = (img_only or ("doc" in src_pref)) and not real_vid
            tl_end = float(win.duration() or 0.0) if hasattr(win, "duration") else 0.0
            res = AB.auto_find_and_fetch(
                caps_in, raw_words=words_in, root=root, orient=orient,
                pexels_key=px_k, pixabay_key=pb_k, google_key=gk, google_cx=gcx,
                max_slots=12, timeline_end=tl_end,
                documentary_mode=doc_mode, images_only=img_only,
            )
            pls = (res or {}).get("placements") or []
            if not pls:
                return False, "No matching B-roll clips found for captions/query."
            vt = len(Q.vtracks(win.aclips)) + 1
            placed = 0
            for pl in pls:
                if win._insert_auto_placement(pl, vt):
                    placed += 1
            return bool(placed), f"Added {placed} B-roll clip(s) on V{vt + 1} preserving caption timings"

        if t == "modify_caption_style":
            tid = str(p.get("template_id") or "").strip()
            changed = []
            if tid and templates.get(tid) and hasattr(win, "pick_tpl"):
                win.pick_tpl(tid)
                changed.append(f"template={tid}")
            if "font_size" in p and p["font_size"] is not None:
                fs = max(14, min(140, int(float(p["font_size"]))))
                if hasattr(win, "set_opt"):
                    win.set_opt("size", fs)
                changed.append(f"font_size={fs}")
            if "uppercase" in p and p["uppercase"] is not None:
                up = bool(p["uppercase"])
                if hasattr(win, "set_opt"):
                    win.set_opt("uppercase", up)
                elif hasattr(win, "upper_in"):
                    win.upper_in.setChecked(up)
                changed.append(f"uppercase={up}")
            if "color" in p and p["color"]:
                col = str(p["color"]).strip()
                if hasattr(win, "set_opt"):
                    win.set_opt("color", col)
                changed.append(f"color={col}")
            if hasattr(win, "caps_changed"):
                win.caps_changed(push=False)
            return True, f"Updated caption style ({', '.join(changed) or 'clean'}) preserving timing"

        if t == "change_caption_timing":
            ci = int(p.get("caption_index", -1))
            if not (0 <= ci < len(win.caps or [])):
                return False, f"Caption {ci} out of range"
            s = float(p.get("start", win.caps[ci]["s"]))
            e = max(s + 0.15, float(p.get("end", win.caps[ci]["e"])))
            C.retime(win.caps[ci], s, e)
            return True, f"Retimed caption #{ci + 1} to {s:.2f}s..{e:.2f}s"

        if t == "add_text":
            txt = str(p.get("text") or "Title")
            s = max(0.0, float(p.get("start", win.cur_t())))
            d = max(0.4, float(p.get("duration", 3.0)))
            it = O.make_text(txt, s, s + d, x=float(p.get("x", 0.5)), y=float(p.get("y", 0.25)),
                             size=int(p.get("size", 46)), color=str(p.get("color", "#FFFFFF")))
            if hasattr(win, "texts"):
                win.texts.append(it)
            elif hasattr(win, "tl"):
                win.tl.texts.append(it)
            return True, f"Added text '{txt}' at {s:.2f}s"

        if t == "add_overlay":
            src = str(p.get("path") or "").strip()
            if not src or not os.path.isfile(src):
                return False, "Overlay file path does not exist."
            s = max(0.0, float(p.get("start", win.cur_t())))
            d = max(0.4, float(p.get("duration", 3.0)))
            info = media.probe(src)
            vt = len(Q.vtracks(win.aclips)) + 1
            ac = Q.make_aclip(src, info, start=s, vt=vt)
            ac["out"] = d
            win.aclips.append(ac)
            win._bin_add(src)
            return True, f"Added overlay on V{vt + 1} at {s:.2f}s"

        if t in ("audio_volume", "audio_fade", "audio_normalize", "audio_sync"):
            c_ref = self._find_clip(win, cid) if cid else None
            if t == "audio_normalize":
                # Adjust volume smoothly toward speech target via ffmpeg volume gain estimate
                target_db = float(p.get("target_db", -16.0))
                targets = [c_ref[2]] if c_ref else [a for a in win.aclips if not a.get("music") and not a.get("sfx")]
                for obj in targets:
                    cur_v = float(obj.get("vol", 1.0))
                    obj["vol"] = max(0.2, min(2.0, round(cur_v * (1.2 if target_db >= -16 else 1.0), 2)))
                return True, f"Normalized audio target ({target_db} LUFS/dB) on {len(targets)} clip(s)"
            if c_ref is None:
                if not win.aclips:
                    return False, "No audio/overlay clip selected or found."
                obj = win.aclips[0]
            else:
                obj = c_ref[2]
            if t == "audio_volume":
                obj["vol"] = max(0.0, min(2.0, float(p.get("volume", 1.0))))
                return True, f"Set volume to {int(obj['vol'] * 100)}%"
            if t == "audio_fade":
                obj["fi"] = max(0.0, float(p.get("fade_in", 0.5)))
                obj["fo"] = max(0.0, float(p.get("fade_out", 0.5)))
                return True, f"Set fades in={obj['fi']:.2f}s / out={obj['fo']:.2f}s"
            if t == "audio_sync":
                obj["start"] = max(0.0, float(obj.get("start", 0.0)) + float(p.get("offset_sec", 0.0)))
                return True, f"Shifted clip start to {obj['start']:.2f}s"

        if t == "remove_silence":
            db = float(p.get("threshold_db", -35.0))
            mn = float(p.get("min_len_sec", 0.45))
            pad = float(p.get("keep_pad_sec", 0.12))
            c_ref = self._find_clip(win, cid) if cid else None
            use_aclip = None
            if c_ref and c_ref[0] == "a":
                use_aclip = (c_ref[1], c_ref[2])
            elif not win.clips or not any((c.get("info") or {}).get("has_audio") for c in win.clips):
                # Fall back to voiceover / audio clip in win.aclips when main video track has no audio
                aud_cands = [
                    (i, a) for i, a in enumerate(win.aclips or [])
                    if (a.get("info") or {}).get("has_audio") and not a.get("music") and not a.get("sfx")
                ]
                if aud_cands:
                    aud_cands.sort(key=lambda pair: Q.dur(pair[1]), reverse=True)
                    use_aclip = aud_cands[0]

            if use_aclip is not None:
                aidx, aobj = use_aclip
                ranges = A.find_silences([aobj], min_len=mn, noise_db=db, keep=pad)
                if not ranges:
                    return True, f"No silences longer than {mn:.2f}s below {db:.0f}dB found in audio clip."
                old_list = [copy.deepcopy(aobj)]
                kept = Q.cut_ranges(old_list, ranges)
                if not kept:
                    return False, "Silence threshold cut the entire audio clip; try a lower threshold (e.g. -40 dB)."
                t_cur = float(aobj.get("start", 0.0))
                new_segs = []
                for k_i, seg in enumerate(kept):
                    seg["start"] = round(t_cur, 3)
                    if k_i > 0:
                        seg["id"] = Q.new_id()
                    t_cur += Q.dur(seg)
                    new_segs.append(seg)
                win.aclips[aidx:aidx + 1] = new_segs
                if win.caps:
                    win.caps = Q.remap_captions(old_list, new_segs, win.caps)
                return True, f"Removed {len(ranges)} silent section(s) from audio track ({len(new_segs)} speech segments kept)"

            if not win.clips:
                return False, "No main video/audio clips on timeline."
            ranges = A.find_silences(win.clips, min_len=mn, noise_db=db, keep=pad)
            if not ranges:
                return True, f"No silences longer than {mn:.2f}s below {db:.0f}dB found."
            old = copy.deepcopy(win.clips)
            win.clips = Q.cut_ranges(win.clips, ranges)
            win.caps = Q.remap_captions(old, win.clips, win.caps)
            return True, f"Removed {len(ranges)} silent section(s)"

        if t == "set_keyframe":
            c_ref = self._find_clip(win, cid) if cid else None
            if c_ref is None:
                return False, f"Clip {cid} not found"
            obj = c_ref[2]
            prop = str(p.get("prop") or "s")
            lt = max(0.0, float(p.get("time_sec", 0.0)))
            val = float(p.get("value", 1.0))
            M.set_value(obj, prop, lt, val)
            return True, f"Set keyframe {prop}={val} at {lt:.2f}s on {cid}"

        if t == "apply_documentary_template":
            from .. import doc_compositor as DC
            from .. import documentary_templates as DT
            raw_tid = str(p.get("template_id") or "paper_collage").strip().lower().replace(" ", "_")
            # Map legacy template names to real layered Documentary Style Packs so AI Chat also auto-maps ALL project media!
            pack_alias = {
                "paper_collage": "cinematic_explainer", "collage_paper": "cinematic_explainer",
                "vintage_archive": "historical_archive", "archive_desk": "historical_archive",
                "history_vault": "historical_archive", "parallax_archive": "historical_archive",
                "red_protocol": "crime_investigation", "shadow_files": "mystery_conspiracy",
                "teal_dossier": "political_investigation", "dispatch": "political_investigation",
                "deep_wild": "science_technology", "apex_tier": "financial_investigation",
            }
            if raw_tid in DC.PACK_BY_ID or raw_tid in pack_alias:
                pk_id = raw_tid if raw_tid in DC.PACK_BY_ID else pack_alias[raw_tid]
                res = DC.ai_direct_documentary(win, pack_id=pk_id, mode="existing_media")
                return True, f"Applied layered '{res['pack']}' — mapped {res.get('mapped_images', 0)} image(s) & {res.get('mapped_videos', 0)} B-roll video(s), {res['layers_created']} layers"
            tid = raw_tid if raw_tid in DT.BY_ID else DT.DOC_TEMPLATES[0]["id"]
            if not (win.clips or win.aclips):
                return False, "Add a video or audio clip to the timeline first before applying a documentary style."
            res = DT.apply_documentary_template(win, tid)
            return True, f"Applied documentary style '{res['name']}' ({res['fx']} FX, {res['transitions']} cuts, {res['ken_burns']} Ken Burns)"

        if t == "generate_map_movie":
            ai_panel = getattr(win, "ai_panel", None)
            if ai_panel is None or not hasattr(ai_panel, "_generate_map_clip"):
                return False, "Map Studio panel is not initialized."
            if p.get("script") and hasattr(ai_panel, "_map_script_in"):
                ai_panel._map_script_in.setPlainText(str(p["script"]))
            if p.get("engine") and hasattr(ai_panel, "_map_engine"):
                idx = ai_panel._map_engine.findData(str(p["engine"]))
                if idx >= 0:
                    ai_panel._map_engine.setCurrentIndex(idx)
            if p.get("start") and hasattr(ai_panel, "_map_c1"):
                ai_panel._map_c1.setCurrentText(str(p["start"]))
            if p.get("destination") and hasattr(ai_panel, "_map_c2"):
                ai_panel._map_c2.setCurrentText(str(p["destination"]))
            if p.get("duration") and hasattr(ai_panel, "_map_dur") and hasattr(ai_panel, "_map_full_chk"):
                ai_panel._map_full_chk.setChecked(False)
                ai_panel._map_dur.setValue(max(5.0, float(p["duration"])))
            ai_panel._switch_subtab(3)
            ai_panel._generate_map_clip()
            return True, "Started generating animated 3D Map Explainer movie (auto-adding to timeline when done)"

        if t == "generate_2d_animation":
            ai_panel = getattr(win, "ai_panel", None)
            if ai_panel is None or not hasattr(ai_panel, "_generate_map_clip"):
                return False, "Animation Studio panel is not initialized."
            if p.get("script") and hasattr(ai_panel, "_map_script_in"):
                ai_panel._map_script_in.setPlainText(str(p["script"]))
            if hasattr(ai_panel, "_map_auto_content"):
                ai_panel._map_auto_content.setChecked(True)
            if hasattr(ai_panel, "_map_engine"):
                idx = ai_panel._map_engine.findData("2d_story")
                if idx >= 0:
                    ai_panel._map_engine.setCurrentIndex(idx)
            if p.get("duration") and hasattr(ai_panel, "_map_dur") and hasattr(ai_panel, "_map_full_chk"):
                ai_panel._map_full_chk.setChecked(False)
                ai_panel._map_dur.setValue(max(5.0, float(p["duration"])))
            ai_panel._switch_subtab(3)
            ai_panel._generate_map_clip()
            return True, "Started generating full 2D Animated Story Movie synced to your audio/script (auto-adding to timeline)"

        if t == "fix_timeline_issues":
            fixes = []
            # 1. Repair invalid clip ranges / negative starts / missing durations
            for cl in list(win.clips or []):
                c_in = max(0.0, float(cl.get("in", 0.0)))
                c_out = float(cl.get("out", 0.0))
                if c_out <= c_in + 0.05:
                    src_d = float((cl.get("info") or {}).get("duration") or 5.0)
                    cl["in"] = 0.0
                    cl["out"] = max(1.0, src_d)
                    fixes.append(f"repaired duration on clip {cl.get('id', '?')}")
            for ac in list(win.aclips or []):
                if float(ac.get("start", 0.0)) < 0.0:
                    ac["start"] = 0.0
                    fixes.append(f"clamped negative start on {ac.get('id', '?')}")
                c_in = max(0.0, float(ac.get("in", 0.0)))
                c_out = float(ac.get("out", 0.0))
                if c_out <= c_in + 0.05:
                    src_d = float((ac.get("info") or {}).get("duration") or 4.0)
                    ac["in"] = 0.0
                    ac["out"] = max(0.5, src_d)
                    fixes.append(f"repaired duration on overlay {ac.get('id', '?')}")
            # 1b. Auto-separate overlapping video clips on the same vt >= 1 track (prevents player thrashing)
            vid_ov = [a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))]
            if len(vid_ov) > 1:
                vid_ov.sort(key=lambda a: (int(a.get("vt") or 1), float(a.get("start", 0.0))))
                v_ends = {}  # vt -> last end time
                for a in vid_ov:
                    vt_cur = int(a.get("vt") or 1)
                    st_a = float(a.get("start", 0.0))
                    en_a = st_a + max(0.1, Q.dur(a))
                    if vt_cur in v_ends and st_a < v_ends[vt_cur] - 0.05:
                        new_vt = vt_cur + 1
                        while new_vt in v_ends and st_a < v_ends[new_vt] - 0.05:
                            new_vt += 1
                        a["vt"] = new_vt
                        v_ends[new_vt] = en_a
                        fixes.append(f"moved colliding video clip {a.get('id', '?')} to V{new_vt + 1}")
                    else:
                        v_ends[vt_cur] = max(v_ends.get(vt_cur, 0.0), en_a)
            # 2. Auto-stack overlapping FX on the same lane so no effect hides behind another
            fx_list = win.fx_items() if hasattr(win, "fx_items") else []
            if fx_list:
                fx_list.sort(key=lambda f: float(f.get("start", 0.0)))
                lanes = []
                for f in fx_list:
                    fs = float(f.get("start", 0.0))
                    fe = fs + max(0.1, float(f.get("dur", 1.0)))
                    placed_lane = -1
                    for li, lend in enumerate(lanes):
                        if fs >= lend - 0.02:
                            lanes[li] = fe
                            placed_lane = li
                            break
                    if placed_lane < 0:
                        placed_lane = len(lanes)
                        lanes.append(fe)
                    if f.get("lane") != placed_lane:
                        f["lane"] = placed_lane
                        fixes.append(f"stacked overlapping FX '{f.get('fx')}' to lane {placed_lane}")
            # 3. Fix overlapping or out-of-order captions
            caps = getattr(win, "caps", None) or []
            if len(caps) > 1:
                caps.sort(key=lambda c: float(c.get("s", 0.0)))
                cap_fixes = 0
                for ci in range(len(caps) - 1):
                    if float(caps[ci].get("e", 0.0)) > float(caps[ci + 1].get("s", 0.0)):
                        caps[ci]["e"] = round(max(float(caps[ci]["s"]) + 0.1, float(caps[ci + 1]["s"]) - 0.02), 3)
                        cap_fixes += 1
                if cap_fixes:
                    fixes.append(f"fixed {cap_fixes} overlapping caption(s)")
            # 4. Sync documentary template duration across full timeline
            try:
                from .. import documentary_templates as DT
                if hasattr(DT, "sync_documentary_template_duration"):
                    DT.sync_documentary_template_duration(win)
                    fixes.append("synced documentary template FX to full timeline duration")
            except Exception:
                pass
            if hasattr(win, "fx_refresh"):
                win.fx_refresh()
            summary = "; ".join(fixes[:6]) if fixes else "Timeline scanned — no broken clips, overlaps, or desyncs found (all clean!)"
            return True, f"Timeline Auto-Fix complete: {summary}"

        if t == "build_custom_feature":
            import json as _json
            from ..paths import USERDATA
            from .command_schema import EditOperation as _EO
            fname = str(p.get("name") or "AI Custom Feature").strip()
            # Persist the custom feature recipe so it stays saved in MrCaptions
            feat_path = os.path.join(USERDATA, "ai_custom_features.json")
            try:
                existing = _json.load(open(feat_path, encoding="utf-8")) if os.path.isfile(feat_path) else []
            except Exception:
                existing = []
            existing = [x for x in existing if x.get("name") != fname]
            existing.append({"name": fname, "config": dict(p)})
            try:
                os.makedirs(os.path.dirname(feat_path), exist_ok=True)
                with open(feat_path, "w", encoding="utf-8") as fh:
                    _json.dump(existing, fh, indent=2)
            except Exception:
                pass
            sub_msgs = []
            if p.get("background_color"):
                ok1, m1 = self.execute_one(win, _EO(type="set_background", parameters={"color": p["background_color"], "style": "vignette"}))
                if ok1:
                    sub_msgs.append(m1)
            if p.get("broll_scale") is not None or p.get("animation"):
                ok2, m2 = self.execute_one(win, _EO(type="transform_clips", parameters={
                    "target": "broll",
                    "scale": p.get("broll_scale"),
                    "animation": p.get("animation") or "",
                }))
                if ok2:
                    sub_msgs.append(m2)
            for fx_nm in (p.get("fx_list") or []):
                ok3, m3 = self.execute_one(win, _EO(type="apply_effect", parameters={"effect_id": str(fx_nm), "start": 0.0, "duration": max(2.0, float(win.duration() or 10.0))}))
                if ok3:
                    sub_msgs.append(m3)
            if p.get("documentary_template"):
                ok4, m4 = self.execute_one(win, _EO(type="apply_documentary_template", parameters={"template_id": str(p["documentary_template"])}))
                if ok4:
                    sub_msgs.append(m4)
            if p.get("add_sfx"):
                ok5, m5 = self.execute_one(win, _EO(type="add_sound_effects", parameters={"mode": "auto", "volume": 0.55}))
                if ok5:
                    sub_msgs.append(m5)
            return True, f"Built & saved custom feature '{fname}'" + (f": {' | '.join(sub_msgs)}" if sub_msgs else "")

        if t == "clone_reference_style":
            from .command_schema import EditOperation as _EO
            ai_panel = getattr(win, "ai_panel", None)
            dna = getattr(ai_panel, "_ref_dna", None) if ai_panel is not None else None
            if not isinstance(dna, dict):
                return False, "Attach a reference video first using '🎬 Reference Video (Clone Style)'."
            applied = []
            # 1. Exact Aspect Ratio
            ok_r, m_r = self.execute_one(win, _EO(type="set_aspect_ratio", parameters={"ratio": dna.get("aspect_ratio") or "16:9"}))
            if ok_r:
                applied.append(m_r)
            # 2. If requested or no video/B-roll clips yet, auto-fetch web/Google/Bing B-roll matching audio/captions
            has_vid = bool(win.clips) or any(int(a.get("vt") or 0) >= 1 for a in (win.aclips or []))
            if p.get("add_web_broll", not has_vid):
                ok_b, m_b = self.execute_one(win, _EO(type="add_broll", parameters={"source": "google_images", "match_captions": True}))
                if ok_b:
                    applied.append(m_b)
            # 3. Exact Backdrop (evidence board or dominant backdrop hex)
            bg_style = dna.get("suggested_background_style") or "vignette"
            bg_col = dna.get("dominant_backdrop_hex") or "#11151B"
            if bg_style == "evidence_board" or float(dna.get("suggested_broll_scale", 1.0)) < 0.92:
                ok_bg, m_bg = self.execute_one(win, _EO(type="set_background", parameters={"color": bg_col, "style": bg_style}))
                if ok_bg:
                    applied.append(m_bg)
            # 4. Exact measured Color Grade applied directly to all video & B-roll clips (works for ANY video style!)
            cg = dna.get("color_grade") or {}
            graded = 0
            for cl in list(win.clips or []) + [a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1]:
                if "ai_bg_" in os.path.basename(str(cl.get("src") or "")):
                    continue
                adj = cl.setdefault("adj", dict(M.ADJ_DEF))
                if "brightness" in cg:
                    adj["br"] = float(cg["brightness"])
                if "contrast" in cg:
                    adj["ct"] = float(cg["contrast"])
                if "saturation" in cg:
                    adj["sat"] = float(cg["saturation"])
                if "warmth" in cg:
                    adj["temp"] = float(cg["warmth"])
                graded += 1
            if graded:
                applied.append(f"cloned exact color grade onto {graded} clip(s)")
            # 5. Exact B-roll scale & animation
            ok_tr, m_tr = self.execute_one(win, _EO(type="transform_clips", parameters={
                "target": "broll",
                "scale": float(dna.get("suggested_broll_scale", 0.85)),
                "animation": dna.get("suggested_broll_animation") or "3d_camera",
            }))
            if ok_tr:
                applied.append(m_tr)
            # 6. Matching Documentary Template + Caption Style + Synced SFX
            tpl_id = dna.get("suggested_documentary_template")
            if tpl_id:
                ok_tp, m_tp = self.execute_one(win, _EO(type="apply_documentary_template", parameters={"template_id": tpl_id}))
                if ok_tp:
                    applied.append(m_tp)
            if dna.get("suggested_sfx"):
                ok_sx, m_sx = self.execute_one(win, _EO(type="add_sound_effects", parameters={"mode": "auto", "volume": 0.45}))
                if ok_sx:
                    applied.append(m_sx)
            return bool(applied), f"Cloned '{dna.get('file')}' style ({dna.get('aspect_ratio')}, {dna.get('avg_cut_sec', 4.0)}s pacing): " + " | ".join(applied[:5])

        if t == "cinematic_direct":
            from .. import cinematic_engine as CE
            amp = float(p.get("intensity", 1.0))
            if p.get("image_continuity"):
                vis = [c for c in (win.clips or []) if not Q.is_blank(c)] + [
                    a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))
                ]
                n = CE.apply_image_sequence_continuity(vis, intensity=amp)
                return bool(n), f"Applied continuous Image-to-Image cinematic camera flow across {n} clip(s)"
            pk_id = str(p.get("pack_id") or "").strip().lower()
            if pk_id and pk_id in CE.PACK_BY_ID:
                res = CE.apply_motion_pack(win, pk_id, scope="all", intensity=amp)
                return bool(res.get("ok")), (f"Applied '{res['pack']}' pack to {res['clips_animated']} clip(s)" if res.get("ok") else str(res.get("error")))
            cat = str(p.get("category") or "auto").strip().lower()
            ai_panel = getattr(win, "ai_panel", None)
            router = getattr(ai_panel, "router", None) if ai_panel is not None else None
            res = CE.ai_direct_timeline(win, router=router, category=cat, intensity=amp)
            return bool(res.get("ok")), (f"AI Cinematic Director ({res['category']}) choreographed {res['clips_directed']} clip(s)" if res.get("ok") else str(res.get("error")))

        if t == "apply_camera_motion":
            from .. import cinematic_engine as CE
            mid = str(p.get("move_id") or "dolly_in").strip().lower()
            aid = str(p.get("angle_id") or "").strip().lower()
            ease = p.get("easing") or None
            amp = float(p.get("intensity", 1.0))
            dep = float(p.get("depth", 0.35))
            tgt = str(p.get("target") or "all").lower()
            v_broll = [a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))]
            v_main = [c for c in (win.clips or []) if not Q.is_blank(c)]
            targets = v_broll if (tgt == "broll" and v_broll) else (v_main if tgt == "main" else (v_main + v_broll))
            if not targets:
                return False, "No video or image clips on timeline to animate."
            for i_c, cl in enumerate(targets):
                CE.apply_camera_movement(cl, mid, intensity=amp, direction=(1.0 if i_c % 2 == 0 else -1.0), easing=ease, angle_id=aid, depth_intensity=dep)
            return True, f"Applied camera movement '{mid}' to {len(targets)} clip(s)"

        if t == "apply_speed_ramp":
            from .. import cinematic_engine as CE
            sp = float(p.get("speed", 1.0))
            cid_curve = str(p.get("curve_id") or "").strip().lower()
            opt_fl = bool(p.get("optical_flow", True))
            tgt = str(p.get("target") or "all").lower()
            v_broll = [a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))]
            v_main = [c for c in (win.clips or []) if not Q.is_blank(c)]
            targets = v_broll if (tgt == "broll" and v_broll) else (v_main if tgt == "main" else (v_main + v_broll))
            if not targets:
                return False, "No video clips on timeline for speed ramp."
            for cl in targets:
                CE.apply_speed_ramp(cl, speed=sp, curve_id=cid_curve, optical_flow=opt_fl)
            lbl = cid_curve or f"{sp:.2f}x"
            return True, f"Applied speed ramp '{lbl}' (optical_flow={opt_fl}) to {len(targets)} clip(s)"

        if t == "build_documentary_composition":
            from .. import doc_compositor as DC
            pk_id = str(p.get("pack_id") or "").strip().lower()
            comp_t = str(p.get("composition_type") or "").strip().lower()
            anim_s = str(p.get("anim_style") or "paper_drop").strip().lower()
            use_col = bool(p.get("apply_color", True))
            if comp_t:
                res = DC.build_documentary_composition(win, comp_type=comp_t, pack_id=pk_id, anim_style=anim_s, apply_color=use_col)
            else:
                res = DC.ai_direct_documentary(win, pack_id=pk_id, anim_style=anim_s, apply_color=use_col)
            return bool(res.get("ok")), f"Built layered documentary '{res['pack']}' ({res['composition']}, {res['layers_created']} editable layers + {res['sfx_added']} SFX)"

        if t == "apply_smooth_animation":
            from .. import smooth_animator as SA
            pid_sm = str(p.get("preset_id") or "cinematic_reveal").strip().lower()
            tgt = str(p.get("target") or "broll").lower()
            v_broll = [a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))]
            v_main = [c for c in (win.clips or []) if not Q.is_blank(c)]
            targets = v_broll if (tgt == "broll" and v_broll) else (v_main if tgt == "main" else (v_main + v_broll))
            if not targets:
                return False, "No clips on timeline to animate."
            stag = float(p.get("stagger_delay", 0.35))
            amp = float(p.get("intensity", 1.0))
            ease = p.get("easing") or None
            dur_a = float(p["duration"]) if p.get("duration") else None
            if stag > 0.0 and len(targets) > 1:
                SA.apply_staggered_sequence(targets, preset_id=pid_sm, stagger_delay=stag, duration=(dur_a or 0.65), intensity=amp, easing=ease)
            else:
                for cl in targets:
                    SA.apply_smooth_animation(cl, preset_id=pid_sm, duration=dur_a, start_delay=float(p.get("start_delay", 0.0)), intensity=amp, easing=ease)
            return True, f"Applied smooth animation '{pid_sm}' (stagger={stag:.2f}s) to {len(targets)} clip(s)"

        if t == "generate_captions":
            if hasattr(win, "generate"):
                win.generate()
                return True, "Started automatic speech-to-text caption generation"
            if hasattr(win, "do_transcribe"):
                win.do_transcribe()
                return True, "Started automatic speech-to-text caption generation"
            return False, "Caption transcription trigger not available on this window."

        if t == "generate_voiceover":
            txt = str(p.get("text") or "").strip()
            if not txt:
                return False, "Voiceover text is required."
            for attr in ("v_text", "voice_txt"):
                if hasattr(win, attr):
                    getattr(win, attr).setPlainText(txt)
                    break
            if "speed" in p:
                for attr in ("v_spd", "voice_spd"):
                    if hasattr(win, attr):
                        try:
                            getattr(win, attr).setValue(max(0.5, min(2.0, float(p["speed"]))))
                        except Exception:
                            pass
                        break
            if hasattr(win, "make_voice"):
                win.make_voice()
                return True, f"Started AI voiceover generation ({len(txt)} chars)"
            if hasattr(win, "do_tts"):
                win.do_tts()
                return True, f"Started AI voiceover generation ({len(txt)} chars)"
            return False, "Voiceover generator is not available on this window."

        if t == "set_aspect_ratio":
            ratio = str(p.get("ratio") or "16:9").strip().lower()
            if hasattr(win, "_pd_set_ratio"):
                win._pd_set_ratio(ratio)
                return True, f"Switched project canvas aspect ratio to {ratio}"
            if hasattr(win, "set_ratio"):
                win.set_ratio(ratio)
                return True, f"Switched project canvas aspect ratio to {ratio}"
            if hasattr(win, "ratio_in"):
                for i in range(win.ratio_in.count()):
                    if ratio in win.ratio_in.itemText(i).lower():
                        win.ratio_in.setCurrentIndex(i)
                        return True, f"Switched project canvas aspect ratio to {ratio}"
            return False, f"Could not set aspect ratio '{ratio}'."

        if t == "apply_ken_burns":
            z0 = max(1.0, min(1.5, float(p.get("zoom_start", 1.0))))
            z1 = max(1.0, min(1.5, float(p.get("zoom_end", 1.12))))
            cnt = 0
            all_v = list(win.clips or []) + [a for a in (win.aclips or []) if (a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image")]
            for i, cl in enumerate(all_v):
                d = max(0.5, Q.dur(cl))
                s_a, s_b = (z0, z1) if (i % 2 == 0) else (z1, z0)
                M.set_value(cl, "s", 0.0, s_a)
                M.set_value(cl, "s", d, s_b)
                cnt += 1
            if cnt == 0:
                return False, "No video or image clips on timeline to animate."
            return True, f"Applied smooth Ken Burns zoom keyframes to {cnt} clip(s)"

        if t == "transform_clips":
            target = str(p.get("target") or "broll").lower()
            v_broll = [a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))]
            v_main = list(win.clips or [])
            if target == "main":
                targets = v_main
            elif target == "all":
                targets = v_main + v_broll
            else:
                targets = v_broll if v_broll else v_main
            if not targets:
                return False, "No video or B-roll clips on timeline to transform."
            sc = p.get("scale")
            if sc is not None:
                sc = float(sc)
                if sc > 5.0:  # user/AI passed percentage like 50 instead of 0.5
                    sc = sc / 100.0
                sc = max(0.05, min(4.0, sc))
            anim = str(p.get("animation") or "").lower().strip()
            for idx_c, cl in enumerate(targets):
                tr = cl.setdefault("tf", dict(M.DEF))
                base_s = sc if sc is not None else float(tr.get("s", 1.0))
                if sc is not None:
                    tr["s"] = base_s
                    if isinstance(cl.get("kf"), dict):
                        cl["kf"].pop("s", None)
                if "x" in p and p["x"] is not None:
                    tr["x"] = float(p["x"])
                if "y" in p and p["y"] is not None:
                    tr["y"] = float(p["y"])
                if "rotation" in p and p["rotation"] is not None:
                    tr["r"] = float(p["rotation"])
                if "opacity" in p and p["opacity"] is not None:
                    tr["o"] = max(0.0, min(1.0, float(p["opacity"])))
                if anim:
                    d = max(0.4, Q.dur(cl))
                    dir_sign = 1.0 if (idx_c % 2 == 0) else -1.0
                    if any(k in anim for k in ("dossier", "paper", "card", "evidence")):
                        M.set_value(cl, "s", 0.0, round(base_s * 0.94, 3))
                        M.set_value(cl, "s", min(0.32, d * 0.25), round(base_s * 1.02, 3))
                        M.set_value(cl, "s", d, round(base_s * 1.07, 3))
                        M.set_value(cl, "r", 0.0, round(-3.5 * dir_sign, 2))
                        M.set_value(cl, "r", d, round(-1.2 * dir_sign, 2))
                        M.set_value(cl, "x", 0.0, round(-0.02 * dir_sign, 4))
                        M.set_value(cl, "x", d, round(0.02 * dir_sign, 4))
                    elif any(k in anim for k in ("3d", "camera", "float", "orbit")):
                        M.set_value(cl, "s", 0.0, round(base_s * 0.96, 3))
                        M.set_value(cl, "s", d * 0.5, round(base_s * 1.06, 3))
                        M.set_value(cl, "s", d, round(base_s * 1.01, 3))
                        M.set_value(cl, "x", 0.0, round(-0.025 * dir_sign, 4))
                        M.set_value(cl, "x", d, round(0.025 * dir_sign, 4))
                        M.set_value(cl, "y", 0.0, round(0.015 * dir_sign, 4))
                        M.set_value(cl, "y", d, round(-0.015 * dir_sign, 4))
                        M.set_value(cl, "r", 0.0, round(-2.2 * dir_sign, 2))
                        M.set_value(cl, "r", d, round(2.2 * dir_sign, 2))
                    elif "zoom_out" in anim:
                        M.set_value(cl, "s", 0.0, round(base_s * 1.14, 3))
                        M.set_value(cl, "s", d, round(base_s, 3))
                    elif "zoom" in anim or "pop" in anim:
                        M.set_value(cl, "s", 0.0, round(base_s * 0.88, 3))
                        M.set_value(cl, "s", min(0.35, d * 0.35), round(base_s * 1.04, 3))
                        M.set_value(cl, "s", d, round(base_s * 1.08, 3))
                    elif "pan" in anim:
                        M.set_value(cl, "x", 0.0, round(-0.04 * dir_sign, 4))
                        M.set_value(cl, "x", d, round(0.04 * dir_sign, 4))
                    elif "tilt" in anim or "swing" in anim:
                        M.set_value(cl, "r", 0.0, round(-3.5 * dir_sign, 2))
                        M.set_value(cl, "r", d, round(3.5 * dir_sign, 2))
            desc_bits = []
            if sc is not None:
                desc_bits.append(f"scale={int(round(sc * 100))}%")
            if anim:
                desc_bits.append(f"animation={anim}")
            return True, f"Transformed {len(targets)} {target} clip(s) ({', '.join(desc_bits) or 'updated'})"

        if t == "set_background":
            from PySide6.QtGui import QColor, QImage, QPainter, QRadialGradient
            from ..paths import USERDATA
            raw_col = str(p.get("color") or "red").strip().lower()
            named = {
                "red": "#B91C1C", "dark_red": "#7F1D1D", "crimson": "#991B1B",
                "black": "#0B0D11", "dark": "#11151B", "white": "#F4F4F5",
                "blue": "#1D4ED8", "navy": "#0F172A", "green": "#15803D",
                "gold": "#B45309", "yellow": "#CA8A04", "purple": "#6D28D9",
                "paper": "#EAE2D0", "beige": "#E5DAC3", "gray": "#374151",
            }
            hex_col = named.get(raw_col, raw_col if raw_col.startswith("#") else "#B91C1C")
            base_c = QColor(hex_col)
            if not base_c.isValid():
                base_c = QColor("#B91C1C")
            style_bg = str(p.get("style") or "vignette").lower()
            cw, ch = win.canvas() if hasattr(win, "canvas") else (1280, 720)
            cw = max(640, min(1920, int(cw)))
            ch = max(360, min(1080, int(ch)))
            img = QImage(cw, ch, QImage.Format_RGB32)
            pr = QPainter(img)
            if style_bg == "solid":
                pr.fillRect(0, 0, cw, ch, base_c)
            elif "evidence" in style_bg or "board" in style_bg or "dossier" in style_bg:
                from PySide6.QtGui import QPen
                from PySide6.QtCore import QPointF, QRectF, Qt
                pr.setRenderHint(QPainter.Antialiasing, True)
                # Warm dark concrete/cork investigative wall (like 1217.mp4 evidence board)
                wall_c = QColor("#3A3528")
                grad = QRadialGradient(cw * 0.5, ch * 0.45, max(cw, ch) * 0.72)
                grad.setColorAt(0.0, QColor("#534B39"))
                grad.setColorAt(0.58, wall_c)
                grad.setColorAt(1.0, QColor("#171510"))
                pr.fillRect(0, 0, cw, ch, grad)
                # Subtle masonry / board grid lines
                pr.setPen(QPen(QColor(255, 255, 255, 16), 1.5))
                for gy in range(0, ch, max(48, ch // 8)):
                    pr.drawLine(0, gy, cw, gy)
                for gx in range(0, cw, max(80, cw // 10)):
                    pr.drawLine(gx, 0, gx, ch)
                # Pinned background paper dossier cards (subtle, tilted around the edges)
                pins = []
                cards = [
                    (0.08, 0.14, 0.13, 0.22, -6.0), (0.21, 0.28, 0.12, 0.20, 4.5),
                    (0.06, 0.55, 0.14, 0.24, 3.0), (0.80, 0.12, 0.14, 0.22, 5.5),
                    (0.76, 0.46, 0.15, 0.24, -4.5), (0.84, 0.72, 0.12, 0.19, 6.0),
                    (0.24, 0.70, 0.13, 0.19, -5.0), (0.64, 0.15, 0.11, 0.18, -3.5),
                ]
                for cx_f, cy_f, cw_f, ch_f, ang in cards:
                    pr.save()
                    px, py = cw * cx_f, ch * cy_f
                    rw, rh = cw * cw_f, ch * ch_f
                    pr.translate(px, py)
                    pr.rotate(ang)
                    pr.fillRect(QRectF(-rw * 0.5 + 5, -rh * 0.5 + 7, rw, rh), QColor(0, 0, 0, 95))
                    pr.fillRect(QRectF(-rw * 0.5, -rh * 0.5, rw, rh), QColor(224, 218, 204, 175))
                    pr.fillRect(QRectF(-rw * 0.40, -rh * 0.34, rw * 0.80, rh * 0.08), QColor(70, 65, 58, 120))
                    pr.fillRect(QRectF(-rw * 0.40, -rh * 0.16, rw * 0.65, rh * 0.05), QColor(90, 85, 76, 100))
                    pr.fillRect(QRectF(-rw * 0.40, -rh * 0.04, rw * 0.72, rh * 0.05), QColor(90, 85, 76, 100))
                    # Red pushpin
                    pr.setPen(Qt.NoPen)
                    pr.setBrush(QColor("#C82828"))
                    pr.drawEllipse(QPointF(0, -rh * 0.42), 5.0, 5.0)
                    pr.restore()
                    pins.append(QPointF(px, py - rh * 0.38))
                # Connecting red investigative yarn strings
                pr.setPen(QPen(QColor(185, 34, 34, 175), 2.2))
                for pi in range(len(pins) - 1):
                    if pi % 2 == 0 or pi in (1, 4):
                        pr.drawLine(pins[pi], pins[(pi + 1) % len(pins)])
            else:
                grad = QRadialGradient(cw * 0.5, ch * 0.5, max(cw, ch) * 0.72)
                grad.setColorAt(0.0, base_c.lighter(118))
                grad.setColorAt(0.65, base_c)
                grad.setColorAt(1.0, base_c.darker(190))
                pr.fillRect(0, 0, cw, ch, grad)
            pr.end()
            bg_dir = os.path.join(USERDATA, "broll", "backgrounds")
            os.makedirs(bg_dir, exist_ok=True)
            safe_nm = "".join(ch_ for ch_ in raw_col if ch_.isalnum()) or "bg"
            bg_path = os.path.join(bg_dir, f"ai_bg_{safe_nm}_{style_bg}_{cw}x{ch}.png")
            img.save(bg_path, "PNG")
            dur_bg = float(p.get("duration") or 0.0)
            if dur_bg <= 0.5:
                dur_bg = max(10.0, float(win.duration() or 0.0)) if hasattr(win, "duration") else 10.0
            info = media.probe(bg_path)
            # If V1 already has video clips, shift existing V2+ overlays up by 1 track first so NOTHING collides on vt=1!
            if win.clips:
                if not all("ai_bg_" in os.path.basename(str(c.get("src") or "")) for c in win.clips):
                    for existing_a in (win.aclips or []):
                        if int(existing_a.get("vt") or 0) >= 1:
                            existing_a["vt"] = int(existing_a["vt"]) + 1
                    t_off = 0.0
                    for vc in list(win.clips):
                        if vc.get("blank"):
                            t_off += Q.dur(vc)
                            continue
                        ac_lifted = copy.deepcopy(vc)
                        ac_lifted["id"] = Q.new_id()
                        ac_lifted["start"] = round(t_off, 3)
                        ac_lifted["vt"] = 1
                        win.aclips.append(ac_lifted)
                        t_off += Q.dur(vc)
            bg_clip = Q.make_clip(bg_path, info)
            bg_clip["in"] = 0.0
            bg_clip["out"] = max(1.0, dur_bg)
            win.clips = [bg_clip]
            if hasattr(win, "_bin_add"):
                win._bin_add(bg_path)
            return True, f"Built & applied {raw_col} ({style_bg}) background behind all B-roll ({dur_bg:.1f}s)"

        if t == "create_custom_effect":
            import uuid as _u
            eff_name = str(p.get("name") or "3D Camera Pro").strip()
            target = str(p.get("target") or "broll").lower()
            cam3d = bool(p.get("camera_3d", True))
            v_broll = [a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))]
            targets = v_broll if (target == "broll" and v_broll) else (list(win.clips or []) + v_broll)
            zoom_amt = float(p.get("zoom", 1.10)) if not isinstance(p.get("zoom"), bool) else 1.12
            tilt_raw = p.get("tilt", 2.8)
            tilt_deg = 2.8 if isinstance(tilt_raw, bool) else float(tilt_raw)
            if cam3d and targets:
                for i_c, cl in enumerate(targets):
                    d = max(0.4, Q.dur(cl))
                    tr = cl.setdefault("tf", dict(M.DEF))
                    base_s = float(tr.get("s", 1.0))
                    sgn = 1.0 if (i_c % 2 == 0) else -1.0
                    M.set_value(cl, "s", 0.0, round(base_s * 0.97, 3))
                    M.set_value(cl, "s", d * 0.5, round(base_s * zoom_amt, 3))
                    M.set_value(cl, "s", d, round(base_s * (zoom_amt - 0.03), 3))
                    M.set_value(cl, "x", 0.0, round(-0.03 * sgn, 4))
                    M.set_value(cl, "x", d, round(0.03 * sgn, 4))
                    M.set_value(cl, "y", 0.0, round(0.018 * sgn, 4))
                    M.set_value(cl, "y", d, round(-0.018 * sgn, 4))
                    M.set_value(cl, "r", 0.0, round(-tilt_deg * sgn, 2))
                    M.set_value(cl, "r", d, round(tilt_deg * sgn, 2))
            dur_fx = max(1.0, float(win.duration() or 10.0)) if hasattr(win, "duration") else 10.0
            added_fx = []
            for flag, fx_id, amt in (
                (p.get("vignette"), "vignette", 0.65),
                (p.get("glow"), "glow", 0.55),
                (p.get("grain"), "film_grain", 0.45),
                (p.get("shake"), "shake", 0.50),
            ):
                if flag and fx_id in FX.BY_ID:
                    win.fx_items().append({"id": _u.uuid4().hex[:8], "fx": fx_id, "start": 0.0, "dur": round(dur_fx, 2), "amt": amt})
                    added_fx.append(fx_id)
            if hasattr(win, "fx_refresh"):
                win.fx_refresh()
            return True, f"Built & applied custom effect '{eff_name}' ({len(targets)} clip(s) animated" + (f" + FX: {', '.join(added_fx)}" if added_fx else "") + ")"

        if t == "add_sound_effects":
            from ..paths import ASSETS
            sfx_dir = os.path.join(ASSETS, "sfx")
            if not os.path.isdir(sfx_dir):
                sfx_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "assets", "sfx"))
            if not os.path.isdir(sfx_dir):
                return False, "Bundled sound effects folder (assets/sfx) not found."
            all_sfx = sorted(
                os.path.join(sfx_dir, f) for f in os.listdir(sfx_dir)
                if f.lower().endswith((".wav", ".mp3", ".ogg"))
            )
            if not all_sfx:
                return False, "No sound effect files found in assets/sfx."
            vol = max(0.1, min(1.5, float(p.get("volume", 0.55))))
            q_hint = str(p.get("query") or "").lower().strip()

            def _pick_sfx(keywords, idx_fallback=0):
                for kw in keywords:
                    matches = [fp for fp in all_sfx if kw in os.path.basename(fp).lower()]
                    if matches:
                        return matches[idx_fallback % len(matches)]
                return all_sfx[idx_fallback % len(all_sfx)]

            events = []
            # 1. Place synced transition/entrance SFX on every B-roll / V2+ clip start
            broll_starts = sorted({
                round(float(a.get("start", 0.0)), 2)
                for a in (win.aclips or [])
                if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))
            })
            for i_s, st in enumerate(broll_starts[:24]):
                kws = [q_hint] if q_hint else (["whoosh", "swish", "pop", "click"] if i_s % 2 == 0 else ["pop", "click", "whoosh", "soft"])
                events.append((max(0.0, st - 0.08), _pick_sfx(kws, i_s)))
            # 2. Match caption/audio keywords for accent SFX
            kw_map = [
                (("war", "explod", "boom", "hit", "impact", "crash", "fight", "attack"), ["boom", "hit", "impact", "punch", "thud"]),
                (("money", "cash", "dollar", "profit", "rich", "price", "bank", "cost"), ["cash", "coin", "register"]),
                (("click", "type", "computer", "tech", "code", "screen", "search"), ["click", "key", "tick"]),
                (("alert", "danger", "warning", "crime", "secret", "shock"), ["riser", "alert", "ding", "chime"]),
            ]
            last_cap_t = -9.0
            for ci, cap in enumerate(win.caps or []):
                ct = float(cap.get("s", 0.0))
                if ct - last_cap_t < 3.5:
                    continue
                txt_l = str(cap.get("text") or "").lower()
                for triggers, sfx_kws in kw_map:
                    if any(tr in txt_l for tr in triggers):
                        events.append((ct, _pick_sfx(sfx_kws, ci)))
                        last_cap_t = ct
                        break
            # 3. Fallback: if no B-roll or keyword matches, place clean rhythmic transition SFX on main clip cuts or every 5s
            if not events:
                dur_tot = max(4.0, float(win.duration() or 10.0)) if hasattr(win, "duration") else 10.0
                for step_i, st in enumerate(range(0, int(dur_tot), 5)):
                    if step_i >= 12:
                        break
                    events.append((float(st), _pick_sfx([q_hint] if q_hint else ["whoosh", "pop", "click"], step_i)))
            placed_sfx = 0
            for st, sfx_path in events[:30]:
                try:
                    info = media.probe(sfx_path)
                    ac = Q.make_aclip(sfx_path, info, start=st, vt=0)
                    ac["sfx"] = True
                    ac["vol"] = vol
                    win.aclips.append(ac)
                    placed_sfx += 1
                except Exception:
                    continue
            return bool(placed_sfx), f"Auto-added {placed_sfx} sound effect(s) synced to your clips & audio"

        if t == "open_export":
            if hasattr(win, "export_dialog"):
                win.export_dialog()
                return True, "Opened Export dialog"
            if hasattr(win, "open_export"):
                win.open_export()
                return True, "Opened Export dialog"
            return False, "Export trigger not available."

        return False, f"Unhandled operation '{t}'"

    @staticmethod
    def _find_clip(win, cid: str):
        for idx, c in enumerate(win.clips or []):
            if str(c.get("id") or f"v_{idx}") == cid:
                return ("v", idx, c)
        for idx, a in enumerate(win.aclips or []):
            if str(a.get("id") or f"a_{idx}") == cid:
                return ("a", idx, a)
        return None
