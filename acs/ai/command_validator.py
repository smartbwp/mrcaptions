"""Strict schema, permission, lock-state, and clip validation for AI editing plans."""
import json
import re

from .command_schema import DESTRUCTIVE_OPS, FORBIDDEN_KEYS, OPERATION_SPECS, EditingPlan, EditOperation


class PlanValidationError(ValueError):
    """Raised when an AI output fails schema, safety, clip-existence, or lock validation."""


def _scan_forbidden(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in FORBIDDEN_KEYS:
                raise PlanValidationError(f"Rejected forbidden key '{k}' in AI response.")
            _scan_forbidden(v)
    elif isinstance(obj, list):
        for x in obj:
            _scan_forbidden(x)


def extract_json_object(raw_text: str):
    """Extract a JSON dict cleanly from raw AI prose or ```json blocks."""
    txt = (raw_text or "").strip()
    if not txt:
        return None
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.S | re.I)
    cand = m.group(1) if m else txt
    if not cand.startswith("{"):
        i, j = cand.find("{"), cand.rfind("}")
        if i >= 0 and j > i:
            cand = cand[i: j + 1]
    try:
        parsed = json.loads(cand)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def validate_plan(raw_plan, context: dict) -> EditingPlan:
    """Validate raw AI dict against registered operations, project clip IDs, and locked tracks."""
    if not isinstance(raw_plan, dict):
        raise PlanValidationError("AI plan must be a JSON object.")
    _scan_forbidden(raw_plan)

    ops_raw = raw_plan.get("operations")
    if ops_raw is None:
        ops_raw = []
    if not isinstance(ops_raw, list):
        raise PlanValidationError("'operations' must be a list.")

    clip_map = {str(c["id"]): c for c in (context.get("clips") or []) + (context.get("aclips") or []) if c.get("id")}
    locked_tracks = set(context.get("locked_tracks") or [])
    dur_total = float(context.get("duration") or 0.0)
    caps_cnt = int(context.get("captions_count") or 0)

    validated = []
    warnings = list(raw_plan.get("warnings") or [])
    needs_confirm = False

    for i, item in enumerate(ops_raw):
        if not isinstance(item, dict):
            raise PlanValidationError(f"Operation #{i + 1} must be an object.")
        op_type = str(item.get("type") or "").strip()
        if op_type not in OPERATION_SPECS:
            raise PlanValidationError(f"Unsupported or unregistered operation '{op_type}'.")

        spec = OPERATION_SPECS[op_type]
        clip_id = str(item.get("clip_id") or "").strip()
        track_id = str(item.get("track_id") or "").strip()
        params = dict(item.get("parameters") or {})
        if not clip_id and params.get("clip_id"):
            clip_id = str(params["clip_id"]).strip()

        # Check explicit clip existence when clip_id provided
        if clip_id and clip_id not in clip_map:
            raise PlanValidationError(f"Invalid clip ID '{clip_id}' in '{op_type}' (not present on timeline).")

        # Check locked track protection
        eff_track = track_id or (clip_map[clip_id]["track"] if clip_id in clip_map else "")
        if eff_track and eff_track in locked_tracks:
            raise PlanValidationError(f"Cannot execute '{op_type}': track '{eff_track}' is locked.")
        if op_type == "remove_silence" and "main" in locked_tracks:
            raise PlanValidationError("Cannot remove silence: main video track ('main') is locked.")
        if op_type == "change_caption_timing":
            cidx = int(params.get("caption_index", -1))
            if not (0 <= cidx < caps_cnt):
                raise PlanValidationError(f"Caption index {cidx} out of range (0..{caps_cnt - 1}).")
        if op_type == "change_speed":
            sp = float(params.get("speed", 1.0))
            if not (0.25 <= sp <= 4.0):
                raise PlanValidationError(f"Speed {sp} outside valid range 0.25..4.0.")
        if op_type == "split_clip" and "time_sec" in params:
            ts = float(params["time_sec"])
            if ts <= 0.05 or (dur_total > 0 and ts >= dur_total - 0.05):
                warnings.append(f"Split time {ts:.2f}s is near timeline boundary.")

        if op_type in DESTRUCTIVE_OPS:
            needs_confirm = True

        validated.append(EditOperation(
            type=op_type,
            clip_id=clip_id,
            track_id=eff_track,
            parameters=params,
            description=str(item.get("description") or spec["desc"]),
        ))

    return EditingPlan(
        project_id=str(raw_plan.get("project_id") or context.get("project_id") or "current_project"),
        summary=str(raw_plan.get("summary") or f"{len(validated)} editing operation(s) proposed."),
        operations=validated,
        warnings=warnings,
        requires_confirmation=needs_confirm,
    )
