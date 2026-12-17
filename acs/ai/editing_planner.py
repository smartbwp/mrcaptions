"""Natural-language EditingPlanner: builds prompt, queries AIProviderRouter, parses & validates EditingPlan."""
import json
import re

from .command_validator import extract_json_object, validate_plan
from .provider_base import AIRequest, AIResponse, CancelledError


def _build_local_fallback_plan(user_text: str, project_context: dict):
    """Smart instant local planner when all free cloud AI providers are temporarily rate-limited/offline."""
    low = (user_text or "").lower()
    dur = float((project_context or {}).get("duration") or 10.0)
    ops = []
    notes = []

    if any(k in low for k in ("b-roll", "broll", "b roll", "stock", "footage", "visuals", "clips matching")):
        ops.append({
            "type": "add_broll",
            "parameters": {"match_captions": True, "source": "auto"},
            "description": "Auto-insert B-roll matching your captions while preserving caption timings",
        })
        notes.append("insert matching B-roll across your timeline without changing caption timings")

    if any(k in low for k in ("silence", "pause", "dead air", "quiet", "cut pauses")):
        ops.append({
            "type": "remove_silence",
            "parameters": {"threshold_db": -36.0, "min_len_sec": 0.5, "keep_pad_sec": 0.12},
            "description": "Remove silent pauses from the main video track",
        })
        notes.append("remove silent pauses from your main track")

    if any(k in low for k in ("caption style", "pro caption", "polish caption", "subtitle style", "captions cleaner", "font size", "cleaner", "style")):
        tpl = "news" if any(k in low for k in ("news", "documentary", "vox", "clean", "pro")) else "pop"
        ops.append({
            "type": "modify_caption_style",
            "parameters": {"template_id": tpl, "font_size": 52, "uppercase": False},
            "description": "Apply clean, professional caption styling while preserving exact timings",
        })
        notes.append("polish your caption style while preserving exact timings")

    if any(k in low for k in ("effect", "cinematic", "cinema", "vintage", "film", "paper", "documentary", "look", "color", "grade")):
        fx_id = "cinema"
        if "vintage" in low or "retro" in low or "old" in low:
            fx_id = "vintage"
        elif "paper" in low or "collage" in low:
            fx_id = "paper_collage"
        elif "bw" in low or "black and white" in low or "noir" in low:
            fx_id = "noir"
        elif "glow" in low or "bloom" in low:
            fx_id = "glow"
        ops.append({
            "type": "apply_effect",
            "parameters": {"effect_id": fx_id, "start": 0.0, "duration": max(1.0, dur), "strength": 0.85},
            "description": f"Apply '{fx_id}' documentary look effect across the timeline",
        })
        notes.append(f"apply the '{fx_id}' visual look effect")

    if any(k in low for k in ("transition", "dissolve", "fade between", "crossfade", "smooth cut")):
        tr_id = "dip_black" if "black" in low else "dissolve"
        ops.append({
            "type": "add_transition",
            "parameters": {"transition_id": tr_id, "duration": 0.45},
            "description": f"Add smooth '{tr_id}' transitions between clips",
        })
        notes.append(f"add '{tr_id}' transitions between clips")

    if any(k in low for k in ("normalize", "louder", "audio level", "fix audio", "boost audio")):
        ops.append({
            "type": "audio_normalize",
            "parameters": {"target_db": -14.0},
            "description": "Normalize audio loudness to broadcast -14 dB",
        })
        notes.append("normalize audio loudness to -14 dB")
    elif any(k in low for k in ("fade in", "fade out", "audio fade")):
        ops.append({
            "type": "audio_fade",
            "parameters": {"fade_in": 0.6, "fade_out": 0.8},
            "description": "Add smooth audio fade-in and fade-out",
        })
        notes.append("add smooth audio fades")

    m_sp = re.search(r"(\d+(?:\.\d+)?)\s*x\b", low)
    if any(k in low for k in ("speed", "faster", "slower", "slow motion")) and m_sp:
        sp = max(0.25, min(4.0, float(m_sp.group(1))))
        ops.append({
            "type": "change_speed",
            "parameters": {"speed": sp},
            "description": f"Adjust playback speed to {sp:.2f}x",
        })
        notes.append(f"set playback speed to {sp:.2f}x")

    if any(k in low for k in ("documentary", "template", "paper collage", "vintage archive", "red protocol", "shadow files", "history vault", "vox style")):
        tid = "paper_collage" if "paper" in low or "collage" in low or "vox" in low else (
            "red_protocol" if "red" in low or "thriller" in low or "cyber" in low else (
                "vintage_archive" if "vintage" in low or "archive" in low or "history" in low else "shadow_files"
            )
        )
        ops.append({
            "type": "apply_documentary_template",
            "parameters": {"template_id": tid},
            "description": f"Apply the '{tid}' Documentary Editing Template (FX, Captions, Transitions, Ken Burns & Title)",
        })
        notes.append(f"apply the '{tid}' documentary style template")

    if any(k in low for k in ("3d map", "map animation", "map movie", "create map", "add map", "generate map")):
        ops.append({
            "type": "generate_map_movie",
            "parameters": {"engine": "3d_explainer"},
            "description": "Generate an animated 3D Map Explainer movie from your timeline audio/script",
        })
        notes.append("generate a 3D animated map movie for your timeline")

    if any(k in low for k in ("generate caption", "auto caption", "transcribe", "add subtitle", "add caption")):
        ops.append({
            "type": "generate_captions",
            "parameters": {},
            "description": "Auto-transcribe timeline audio and generate synced captions",
        })
        notes.append("auto-generate synced captions from your audio")

    if any(k in low for k in ("ken burns", "zoom animation", "pan and zoom", "slow zoom")):
        ops.append({
            "type": "apply_ken_burns",
            "parameters": {"zoom_start": 1.0, "zoom_end": 1.12},
            "description": "Apply smooth Ken Burns pan+zoom keyframes across video clips",
        })
        notes.append("apply smooth Ken Burns zoom keyframes")

    if any(k in low for k in ("9:16", "vertical", "shorts", "reels", "tiktok")):
        ops.append({
            "type": "set_aspect_ratio",
            "parameters": {"ratio": "9:16"},
            "description": "Switch project aspect ratio to 9:16 vertical",
        })
        notes.append("switch canvas to 9:16 vertical")
    elif any(k in low for k in ("16:9", "landscape", "youtube widescreen")):
        ops.append({
            "type": "set_aspect_ratio",
            "parameters": {"ratio": "16:9"},
            "description": "Switch project aspect ratio to 16:9 widescreen",
        })
        notes.append("switch canvas to 16:9 widescreen")

    if any(k in low for k in ("export video", "render video", "open export", "export now")):
        ops.append({
            "type": "open_export",
            "parameters": {},
            "description": "Open MrCaptions Export dialog",
        })
        notes.append("open the Export window")

    if any(k in low for k in ("red background", "background color", "background behind", "backdrop", "bg color")):
        col = "red" if "red" in low else ("black" if "black" in low else ("white" if "white" in low else ("blue" if "blue" in low else "dark")))
        ops.append({
            "type": "set_background",
            "parameters": {"color": col, "style": "vignette"},
            "description": f"Build and place a {col} vignette background behind B-roll clips",
        })
        notes.append(f"add a {col} background behind B-roll")

    m_pct = re.search(r"(\d{2,3})\s*%", low)
    if m_pct or any(k in low for k in ("screen size", "resize b-roll", "resize broll", "half size", "scale")):
        sc_val = (float(m_pct.group(1)) / 100.0) if m_pct else 0.5
        anim_nm = "3d_camera" if ("3d" in low or "camera" in low or "animat" in low) else ""
        ops.append({
            "type": "transform_clips",
            "parameters": {"target": "broll", "scale": sc_val, "animation": anim_nm},
            "description": f"Resize all B-roll clips to {int(sc_val * 100)}%" + (f" with {anim_nm} animation" if anim_nm else ""),
        })
        notes.append(f"set B-roll size to {int(sc_val * 100)}%")

    if any(k in low for k in ("3d camera", "custom effect", "camera effect", "build effect", "camera animation")):
        ops.append({
            "type": "create_custom_effect",
            "parameters": {"name": "3D Camera Pro", "target": "broll", "camera_3d": True, "zoom": 1.12, "tilt": 3.0, "vignette": True},
            "description": "Dynamically build & apply a 3D Camera motion + vignette effect across clips",
        })
        notes.append("build & apply a custom 3D Camera effect")

    if any(k in low for k in ("sound effect", "sounds effect", "sfx", "whoosh", "add sound")):
        ops.append({
            "type": "add_sound_effects",
            "parameters": {"mode": "auto", "volume": 0.55},
            "description": "Auto-add real sound effects synced to clip cuts and audio/captions",
        })
        notes.append("add synced sound effects matching your clips and audio")

    if any(k in low for k in ("2d animation", "2d movie", "2d story", "animated movie", "cartoon movie")):
        ops.append({
            "type": "generate_2d_animation",
            "parameters": {},
            "description": "Generate a full 2D animated story movie synced to your audio/script",
        })
        notes.append("generate a 2D animated movie matching your audio script")

    if any(k in low for k in ("fix bug", "timeline bug", "fix timeline", "bug hai", "repair timeline", "overlap")):
        ops.append({
            "type": "fix_timeline_issues",
            "parameters": {"scope": "all"},
            "description": "Scan and auto-fix timeline overlaps, bad clip durations, caption sync, and FX lanes",
        })
        notes.append("scan and auto-fix timeline bugs")

    if not ops:
        return None

    plan_obj = {
        "project_id": (project_context or {}).get("project_id") or "current_project",
        "summary": "Smart Auto-Editor: " + ", ".join(notes),
        "operations": ops,
        "warnings": [],
    }
    reply_txt = (
        f"I prepared an editing plan to {', '.join(notes)}.\n"
        f"(Free cloud AI was momentarily cooling down, so MrCaptions Smart Auto-Editor built this plan instantly — click **✔ Apply Edits** below!)\n\n"
        f"```json\n{json.dumps(plan_obj, indent=2)}\n```"
    )
    return reply_txt, plan_obj

SYSTEM_PROMPT = """You are MrCaptions AI Auto Editor, an expert video editing assistant.
You help users edit timelines safely via structured operations.

ALWAYS reply using this format:
1. A brief helpful natural-language response to the user.
2. When an edit action is requested or confirmed, include ONE ```json ... ``` block with this exact schema:
{
  "project_id": "current_project",
  "summary": "Short description of changes",
  "operations": [
    {
      "type": "<registered_operation>",
      "clip_id": "<optional clip id from context>",
      "track_id": "<optional track id>",
      "parameters": {},
      "description": "What this step does"
    }
  ],
  "warnings": []
}

Registered operations ONLY:
- split_clip(time_sec, clip_id?, track_id?)
- trim_left(time_sec?, clip_id?)
- trim_right(time_sec?, clip_id?)
- move_clip(clip_id, new_start, target_vt?)
- delete_clip(clip_id) [DESTRUCTIVE]
- duplicate_clip(clip_id, at_time?)
- replace_media(clip_id, source_path?, broll_query?) [DESTRUCTIVE]
- adjust_duration(clip_id, duration)
- change_speed(clip_id, speed)
- add_transition(clip_id?, transition_id, duration?)
- apply_effect(effect_id, start?, duration?, strength?)
- add_broll(source?, match_captions?, query?, start?, duration?)  # source: "auto", "real_footage" (real HD video footage from Pexels/Pixabay/Archive), or "google_images" (web/Google/Wikipedia/Openverse images only)
- modify_caption_style(template_id?, font_size?, color?, uppercase?)
- change_caption_timing(caption_index, start, end)
- add_text(text, start?, duration?, x?, y?, size?, color?)
- add_overlay(path, start?, duration?)
- audio_volume(clip_id?, volume)
- audio_fade(clip_id?, fade_in, fade_out)
- audio_normalize(clip_id?, track_id?, target_db?)
- audio_sync(clip_id?, offset_sec)
- remove_silence(threshold_db?, min_len_sec?, keep_pad_sec?) [DESTRUCTIVE]
- set_keyframe(clip_id, prop, time_sec, value)
- apply_documentary_template(template_id)  # IDs: vintage_archive, shadow_files, red_protocol, paper_collage, history_vault, neon_pulse
- generate_map_movie(script?, engine?, start?, destination?, duration?)  # engine: "3d_explainer" or "2d_story"
- generate_2d_animation(script?, duration?)  # generate a FULL 2D animated story/explainer movie synced to the timeline's audio/script!
- fix_timeline_issues(scope?)  # scan & auto-fix timeline bugs (overlapping clips/FX, bad durations, caption overlaps, template sync)
- build_custom_feature(name, background_color?, broll_scale?, animation?, fx_list?, add_sfx?, documentary_template?)  # dynamically BUILD, SAVE & APPLY any new custom feature/preset the user asks for that isn't built-in yet!
- clone_reference_style(add_web_broll?)  # ALWAYS use this when reference_video_style is attached in project context — directly clones the reference video's exact measured color grade, aspect ratio, pacing, backdrop, B-roll scale/animation, transitions & SFX!
- cinematic_direct(category?, pack_id?, intensity?, image_continuity?)  # AI Cinematic Director or 10 Motion Packs (crime_investigation, historical_epic, action_war, mystery, news_politics, science_tech, cinematic_storytelling, social_fast_cuts, documentary_pro, super_slow_motion) or image_continuity=true
- apply_camera_motion(move_id, angle_id?, easing?, intensity?, depth?, target?)  # 42 camera presets (dolly_in, orbit_camera, crash_zoom, whip_pan, parallax_camera, slow_suspense_zoom, aerial_reveal, handheld_shake, etc.) + 9 simulated angles + spline/cinematic/snap/hold easing
- apply_speed_ramp(speed?, curve_id?, optical_flow?, target?)  # 0.25x..4x slow/fast motion or curves (hero_impact, fast_slow_fast, ramp_down, ramp_up, pulse_action) with optical flow
- build_documentary_composition(pack_id?, composition_type?, anim_style?, auto_from_script?, apply_color?)  # Build REAL multi-layer documentary compositions (packs: crime_investigation, historical_archive, geopolitical, mystery_conspiracy, financial_investigation, science_technology, war_military, biographical_doc, political_investigation, cinematic_explainer; compositions: investigation_board, newspaper_investigation, suspect_reveal, digital_evidence, timeline_investigation, geopolitical_map, financial_investigation, science_tech)
- apply_smooth_animation(preset_id, target?, duration?, start_delay?, stagger_delay?, easing?, intensity?, direction?)  # 39 Smooth Animation Presets (slow_fade, smooth_zoom, gentle_float, photo_reveal, newspaper_unfold, evidence_card_fly_in, pin_drop, string_draw, 3d_flip, depth_parallax, whip_slide, snap_zoom, typewriter, kinetic_typography, etc.) with 12 easing curves & staggered multi-layer choreography
- generate_captions(language?)  # auto-transcribe audio/video into synced captions
- generate_voiceover(text, speed?)  # generate AI voiceover TTS and add to timeline
- set_aspect_ratio(ratio)  # "16:9", "9:16", "1:1", "4:5", "auto"
- apply_ken_burns(zoom_start?, zoom_end?)  # smooth documentary pan+zoom keyframes
- transform_clips(target?, scale?, x?, y?, rotation?, opacity?, animation?)  # target: "broll"|"main"|"all"; scale: 0.5 for 50% or 0.74 for evidence cards; animation: "dossier_cards"|"3d_camera"|"zoom_in"|"zoom_out"|"float"|"pan"|"tilt"|"pop_in"
- set_background(color?, style?, duration?)  # dynamically build & place a background behind B-roll; style: "vignette", "solid", or "evidence_board" (warm investigative cork/concrete wall with pinned papers & red yarn!)
- create_custom_effect(name, target?, camera_3d?, zoom?, tilt?, shake?, vignette?, glow?, grain?)  # dynamically BUILD any custom effect or 3D camera animation that isn't a built-in preset!
- add_sound_effects(mode?, query?, volume?)  # auto-match & place real WAV sound effects (whoosh, hit, pop, click, cash, chime) synced to clips and audio/captions
- open_export()  # open Export window to render final video

You have FULL permission to combine, dynamically build, and auto-add ANY of these features whenever the user asks (including building custom 3D camera effects, backgrounds, batch B-roll sizing/animation, and synced SFX)!
NEVER invent Python code, shell commands, or operations outside this list.
NEVER output operations if the user is only asking a question unless they asked to prepare an edit plan.
Preserve caption timings when changing caption styles or adding B-roll unless asked to change timing.
Never target locked tracks."""


class EditingPlanner:
    """Coordinates AIProviderRouter + ProjectContext + PlanValidation."""

    def __init__(self, router):
        self.router = router

    def ask_and_plan(self, user_text: str, project_context: dict, history_messages: list,
                     provider_id: str = "", model_override: str = "", attach_context: bool = True,
                     images: list = None, images_authorized: bool = False,
                     on_chunk=None, cancel=None, on_fallback_confirm=None):
        import json as _j
        msgs = list(history_messages or [])
        prompt_content = user_text.strip()
        if attach_context and project_context:
            ctx_str = _j.dumps(project_context, ensure_ascii=False)
            prompt_content = f"[PROJECT CONTEXT]\n{ctx_str}\n\n[USER REQUEST]\n{prompt_content}"
        u_msg = {"role": "user", "content": prompt_content}
        if images and images_authorized:
            u_msg["images"] = list(images)
        msgs.append(u_msg)

        req = AIRequest(
            messages=msgs,
            system_prompt=SYSTEM_PROMPT,
            stream=True,
            images_authorized=bool(images and images_authorized),
        )
        try:
            resp = self.router.route_generate(
                req,
                provider_id=provider_id,
                task="editing_plan",
                model_override=model_override,
                on_chunk=on_chunk,
                cancel=cancel,
                on_fallback_confirm=on_fallback_confirm,
            )
        except CancelledError:
            raise
        except Exception as cloud_err:
            local_fb = _build_local_fallback_plan(user_text, project_context or {})
            if local_fb is None:
                raise
            reply_txt, _raw_obj = local_fb
            if on_chunk is not None:
                on_chunk(reply_txt)
            resp = AIResponse(
                text=reply_txt,
                provider_id="smart_local_fallback",
                provider_type="local",
                model="mr-captions-auto",
                raw_finish_reason="local_fallback",
                estimated_cost_usd=0.0,
            )
        plan = None
        validation_error = ""
        raw_obj = extract_json_object(resp.text)
        if raw_obj is not None and isinstance(raw_obj.get("operations"), list):
            try:
                plan = validate_plan(raw_obj, project_context or {})
            except Exception as e:
                validation_error = str(e)
        return {
            "response": resp,
            "plan": plan,
            "validation_error": validation_error,
        }
