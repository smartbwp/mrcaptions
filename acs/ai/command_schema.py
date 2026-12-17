"""Typed editing operation schema for the MrCaptions Multi-Provider AI Auto Editor."""
from dataclasses import dataclass, field

OPERATION_SPECS = {
    "split_clip": {"desc": "Split main or overlay clip at time_sec", "destructive": False, "params": ("time_sec", "clip_id", "track_id")},
    "trim_left": {"desc": "Trim clip left side up to time_sec (or playhead)", "destructive": False, "params": ("time_sec", "clip_id")},
    "trim_right": {"desc": "Trim clip right side from time_sec (or playhead)", "destructive": False, "params": ("time_sec", "clip_id")},
    "move_clip": {"desc": "Move clip to new_start / layer", "destructive": False, "params": ("clip_id", "new_start", "target_vt")},
    "delete_clip": {"desc": "Remove timeline clip without deleting source media", "destructive": True, "params": ("clip_id",)},
    "duplicate_clip": {"desc": "Duplicate a timeline clip", "destructive": False, "params": ("clip_id", "at_time")},
    "replace_media": {"desc": "Replace timeline clip media safely", "destructive": True, "params": ("clip_id", "source_path", "broll_query")},
    "adjust_duration": {"desc": "Adjust clip timeline duration", "destructive": False, "params": ("clip_id", "duration")},
    "change_speed": {"desc": "Adjust playback speed (0.25x..4.0x)", "destructive": False, "params": ("clip_id", "speed")},
    "add_transition": {"desc": "Apply transition to main clip", "destructive": False, "params": ("clip_id", "transition_id", "duration")},
    "apply_effect": {"desc": "Add visual effect clip on timeline", "destructive": False, "params": ("effect_id", "start", "duration", "strength", "track")},
    "add_broll": {"desc": "Auto-match B-roll from library/stock to captions", "destructive": False, "params": ("source", "match_captions", "query", "start", "duration")},
    "modify_caption_style": {"desc": "Update caption template or visual style preserving timing", "destructive": False, "params": ("template_id", "font_size", "color", "outline", "uppercase")},
    "change_caption_timing": {"desc": "Adjust caption segment timestamps", "destructive": False, "params": ("caption_index", "start", "end")},
    "add_text": {"desc": "Add timed text overlay", "destructive": False, "params": ("text", "start", "duration", "x", "y", "size", "color")},
    "add_overlay": {"desc": "Add image/sticker overlay clip", "destructive": False, "params": ("path", "start", "duration", "x", "y", "scale")},
    "audio_volume": {"desc": "Set clip volume multiplier (0.0..2.0)", "destructive": False, "params": ("clip_id", "volume")},
    "audio_fade": {"desc": "Set audio fade_in and fade_out seconds", "destructive": False, "params": ("clip_id", "fade_in", "fade_out")},
    "audio_normalize": {"desc": "Normalize speech/audio loudness", "destructive": False, "params": ("clip_id", "track_id", "target_db")},
    "audio_sync": {"desc": "Offset audio clip timing cleanly", "destructive": False, "params": ("clip_id", "offset_sec")},
    "remove_silence": {"desc": "Detect and jump-cut silent pauses", "destructive": True, "params": ("threshold_db", "min_len_sec", "keep_pad_sec")},
    "set_keyframe": {"desc": "Add/update transform or volume keyframe", "destructive": False, "params": ("clip_id", "prop", "time_sec", "value")},
    "apply_documentary_template": {"desc": "Apply a 1-click Documentary Editing Template (FX, Captions, Transitions, Ken Burns, Title)", "destructive": False, "params": ("template_id",)},
    "generate_map_movie": {"desc": "Generate a 3D Map Explainer or 2D Multi-Niche animated map movie and add to timeline", "destructive": False, "params": ("script", "engine", "start", "destination", "duration")},
    "generate_2d_animation": {"desc": "Generate a full 2D animated story/explainer movie synced to your audio/script and add to timeline", "destructive": False, "params": ("script", "duration")},
    "fix_timeline_issues": {"desc": "Scan and auto-fix timeline bugs (overlapping clips/FX, bad durations, caption overlaps, template sync, broken paths)", "destructive": False, "params": ("scope",)},
    "build_custom_feature": {"desc": "Dynamically build, save, and apply a new custom editing feature/preset combining animations, backgrounds, FX, and SFX", "destructive": False, "params": ("name", "background_color", "broll_scale", "animation", "fx_list", "add_sfx", "documentary_template")},
    "clone_reference_style": {"desc": "Directly clone the attached reference video's measured color grade, aspect ratio, pacing, backdrop, B-roll animation, transitions & SFX", "destructive": False, "params": ("add_web_broll",)},
    "cinematic_direct": {"desc": "Run AI Cinematic Director or apply one of the 10 Cinematic Motion Packs (crime_investigation, historical_epic, action_war, mystery, news_politics, science_tech, cinematic_storytelling, social_fast_cuts, documentary_pro, super_slow_motion)", "destructive": False, "params": ("category", "pack_id", "intensity", "image_continuity")},
    "apply_camera_motion": {"desc": "Apply any of the 42 professional camera movement presets + 9 simulated angles + easing + 2.5D depth parallax", "destructive": False, "params": ("move_id", "angle_id", "easing", "intensity", "depth", "target")},
    "apply_speed_ramp": {"desc": "Apply slow motion (0.25x..4x) or multi-point speed ramp curve (hero_impact, fast_slow_fast, ramp_down, ramp_up, pulse_action) with optical flow", "destructive": False, "params": ("speed", "curve_id", "optical_flow", "target")},
    "build_documentary_composition": {"desc": "Build a REAL multi-layer animated documentary composition (Crime Investigation Board, Newspaper Cutouts, Suspect Reveal, Digital Evidence, Timeline, Geopolitical Map, Financial Chart, Science Blueprint) with independent editable layers", "destructive": False, "params": ("pack_id", "composition_type", "anim_style", "auto_from_script", "apply_color")},
    "apply_smooth_animation": {"desc": "Apply any of the 39 Smooth Animation Presets (Cinematic, Documentary, 3D Motion, Dynamic, Text) with 12 easing curves & staggered delays", "destructive": False, "params": ("preset_id", "target", "duration", "start_delay", "stagger_delay", "easing", "intensity", "direction")},
    "generate_captions": {"desc": "Auto-transcribe timeline audio/video and generate synced captions", "destructive": False, "params": ("language",)},
    "generate_voiceover": {"desc": "Generate AI Voiceover (TTS) from script text and add to timeline", "destructive": False, "params": ("text", "speed")},
    "set_aspect_ratio": {"desc": "Switch project canvas aspect ratio (16:9, 9:16, 1:1, 4:5, auto)", "destructive": False, "params": ("ratio",)},
    "apply_ken_burns": {"desc": "Apply smooth Ken Burns pan+zoom animation to timeline video clips", "destructive": False, "params": ("zoom_start", "zoom_end")},
    "transform_clips": {"desc": "Batch resize, position, rotate, or animate clips (e.g. set all B-roll to 50% scale with 3D camera/float animation)", "destructive": False, "params": ("target", "scale", "x", "y", "rotation", "opacity", "animation")},
    "set_background": {"desc": "Build and add a custom solid/gradient/vignette canvas background behind B-roll clips (e.g. red background)", "destructive": False, "params": ("color", "style", "duration")},
    "create_custom_effect": {"desc": "Dynamically build and apply a custom effect or 3D camera motion preset not yet in the tool", "destructive": False, "params": ("name", "target", "camera_3d", "zoom", "tilt", "shake", "vignette", "glow", "grain", "color_tint")},
    "add_sound_effects": {"desc": "Auto-match and place real sound effects (whoosh, hit, pop, click, cash, chime) synced to clips and audio/captions", "destructive": False, "params": ("mode", "query", "volume")},
    "open_export": {"desc": "Open the MrCaptions Export dialog to render the final video", "destructive": False, "params": ()},
}

DESTRUCTIVE_OPS = {k for k, v in OPERATION_SPECS.items() if v.get("destructive")}
FORBIDDEN_KEYS = {"code", "python", "shell", "cmd", "exec", "eval", "subprocess", "__import__"}


@dataclass
class EditOperation:
    type: str
    clip_id: str = ""
    track_id: str = ""
    parameters: dict = field(default_factory=dict)
    description: str = ""

    @property
    def is_destructive(self):
        return self.type in DESTRUCTIVE_OPS

    def to_dict(self):
        return {
            "type": self.type,
            "clip_id": self.clip_id,
            "track_id": self.track_id,
            "parameters": dict(self.parameters or {}),
            "description": self.description,
        }


@dataclass
class EditingPlan:
    project_id: str = "current_project"
    summary: str = ""
    operations: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    requires_confirmation: bool = False

    def to_dict(self):
        return {
            "project_id": self.project_id,
            "summary": self.summary,
            "operations": [op.to_dict() if isinstance(op, EditOperation) else op for op in self.operations],
            "warnings": list(self.warnings),
            "requires_confirmation": bool(self.requires_confirmation),
        }
