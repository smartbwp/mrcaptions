"""Generates clear Before/After Preview Summaries for validated AI EditingPlans."""
from .command_schema import DESTRUCTIVE_OPS, EditingPlan


def build_preview(plan: EditingPlan, context: dict) -> dict:
    """Inspect validated EditingPlan against project context without modifying timeline state."""
    clips_by_id = {str(c["id"]): c for c in (context.get("clips") or []) + (context.get("aclips") or [])}
    affected_clips = []
    affected_tracks = []
    rows = []
    warnings = list(plan.warnings or [])
    destructive = False
    est_sec = 0.0

    for idx, op in enumerate(plan.operations, start=1):
        cid = op.clip_id
        cinfo = clips_by_id.get(cid)
        track = op.track_id or (cinfo.get("track") if cinfo else "") or ("main" if op.type == "remove_silence" else "timeline")
        if cid and cid not in affected_clips:
            affected_clips.append(cid)
        if track and track not in affected_tracks:
            affected_tracks.append(track)

        before = ""
        after = ""
        p = op.parameters or {}
        if cinfo:
            before = f"{cinfo.get('start', 0)}s, dur={cinfo.get('duration', 0)}s, speed={cinfo.get('speed', 1)}x"
        elif op.type == "modify_caption_style":
            before = f"Template={context.get('caption_template')}, captions={context.get('captions_count', 0)}"
            after = f"Template/Style={p.get('template_id') or p}"
        elif op.type == "add_broll":
            before = f"B-roll library={context.get('broll_library_count', 0)}, captions={context.get('captions_count', 0)}"
            after = f"Add synced B-roll ({'caption-matched' if p.get('match_captions', True) else p.get('query', '')})"
            est_sec += 4.0
        elif op.type == "remove_silence":
            before = f"Total={context.get('duration', 0):.1f}s ({len(context.get('clips') or [])} clips)"
            after = f"Cut pauses < {p.get('threshold_db', -35)}dB, min {p.get('min_len_sec', 0.45)}s"
            est_sec += 1.5
        else:
            before = f"Playhead={context.get('playhead', 0)}s"

        if not after:
            after = f"{op.type}({', '.join(f'{k}={v}' for k, v in p.items())})" if p else op.type
        if op.type in DESTRUCTIVE_OPS:
            destructive = True
        est_sec += 0.25

        rows.append({
            "step": idx,
            "type": op.type,
            "target": cid or track,
            "track": track,
            "before": before,
            "after": after,
            "destructive": op.type in DESTRUCTIVE_OPS,
            "description": op.description,
        })

    return {
        "summary": plan.summary,
        "operation_count": len(rows),
        "affected_clips": affected_clips,
        "affected_tracks": affected_tracks,
        "destructive": destructive or bool(plan.requires_confirmation),
        "estimated_sec": round(est_sec, 1),
        "warnings": warnings,
        "rows": rows,
    }
