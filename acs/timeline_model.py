"""Unified Timeline Object Model & Safe Project Migration for MrCaptions.
Provides a single consistent schema view across video clips, B-roll overlays,
captions, text, stickers, clip effects, adjustment layers, audio, SFX, and
audio spectrum visualizers without replacing existing native renderers."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any


VALID_FX_SCOPES = ("all", "v1_only", "overlays_only")


@dataclass
class TimelineObject:
    """Unified read/write descriptor for any timeline item."""
    obj_id: str
    media_type: str       # video | broll | image | caption | text | sticker | fx | clip_fx | spectrum | audio | sfx
    track_id: str         # V1 | V2..Vn | T | FX_TOP | FX_BELOW | A1 | SFX
    start: float
    end: float
    layer_order: int = 0
    enabled: bool = True
    target_scope: str = "all"
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def normalize_timeline_item(kind: str, obj: dict) -> dict:
    """Ensure every timeline object has stable ID, valid timing, and safe defaults."""
    if not isinstance(obj, dict):
        return obj
    if not obj.get("id"):
        obj["id"] = uuid.uuid4().hex[:8]
    if kind == "fx":
        scope = str(obj.get("target_scope") or "all")
        obj["target_scope"] = scope if scope in VALID_FX_SCOPES else "all"
        obj.setdefault("enabled", True)
        obj["start"] = round(max(0.0, float(obj.get("start", 0.0))), 4)
        obj["dur"] = round(max(0.1, float(obj.get("dur", 3.0))), 4)
    elif kind in ("layer", "cap"):
        s = round(max(0.0, float(obj.get("s", 0.0))), 4)
        e = round(max(s + 0.1, float(obj.get("e", s + 3.0))), 4)
        obj["s"], obj["e"] = s, e
    return obj


def migrate_project_timeline(state: dict) -> dict:
    """Safely migrate legacy or current MrCaptions project dicts in-place without losing data."""
    if not isinstance(state, dict):
        return state
    for c in state.get("clips") or []:
        if isinstance(c, dict):
            if not c.get("id"):
                c["id"] = uuid.uuid4().hex[:8]
            for cfx in c.get("fx") or []:
                normalize_timeline_item("fx", cfx)
    for a in state.get("aclips") or []:
        if isinstance(a, dict):
            if not a.get("id"):
                a["id"] = uuid.uuid4().hex[:8]
            for cfx in a.get("fx") or []:
                normalize_timeline_item("fx", cfx)
    for fx_e in state.get("fx") or []:
        normalize_timeline_item("fx", fx_e)
    ov = state.get("ov")
    if isinstance(ov, dict):
        for lay in ov.get("layers") or []:
            normalize_timeline_item("layer", lay)
    for cap in state.get("caps") or []:
        normalize_timeline_item("cap", cap)
    state["timeline_schema_version"] = 2
    return state


def list_timeline_objects(clips=None, aclips=None, caps=None, fx=None, layers=None) -> list[TimelineObject]:
    """Return a unified list of TimelineObject descriptors across all tracks."""
    out: list[TimelineObject] = []
    t_cur = 0.0
    for idx, c in enumerate(clips or ()):
        sp = max(0.05, float(c.get("speed") or 1.0))
        d = max(0.0, (float(c.get("out", 0.0)) - float(c.get("in", 0.0))) / sp)
        mtype = "image" if (c.get("info") or {}).get("image") else "video"
        out.append(TimelineObject(
            obj_id=str(c.get("id") or f"v1_{idx}"),
            media_type=mtype,
            track_id="V1",
            start=t_cur,
            end=t_cur + d,
            layer_order=0,
            raw=c,
        ))
        t_cur += d

    for idx, a in enumerate(aclips or ()):
        sp = max(0.05, float(a.get("speed") or 1.0))
        d = max(0.0, (float(a.get("out", 0.0)) - float(a.get("in", 0.0))) / sp)
        s = float(a.get("start", 0.0))
        vt = int(a.get("vt") or 0)
        if vt > 0:
            mtype = "image" if (a.get("info") or {}).get("image") else "broll"
            tid = f"V{vt + 1}"
            order = vt
        elif a.get("sfx"):
            mtype = "sfx"
            tid = "SFX"
            order = -2
        else:
            mtype = "audio"
            tid = "A1"
            order = -1
        out.append(TimelineObject(
            obj_id=str(a.get("id") or f"a_{idx}"),
            media_type=mtype,
            track_id=tid,
            start=s,
            end=s + d,
            layer_order=order,
            raw=a,
        ))

    for idx, e in enumerate(fx or ()):
        s = float(e.get("start", 0.0))
        d = max(0.1, float(e.get("dur", 3.0)))
        fid = str(e.get("fx") or "")
        mtype = "spectrum" if fid.startswith("spec_") else "fx"
        if e.get("vtrack") is not None:
            vtk = int(e["vtrack"])
            tid = "V1" if vtk == 0 else f"V{vtk + 1}"
            order = vtk
        else:
            tid = "FX_BELOW" if e.get("below_cap") else "FX_TOP"
            order = int(e.get("lane") or 0)
        out.append(TimelineObject(
            obj_id=str(e.get("id") or f"fx_{idx}"),
            media_type=mtype,
            track_id=tid,
            start=s,
            end=s + d,
            layer_order=order,
            enabled=bool(e.get("enabled", True)),
            target_scope=str(e.get("target_scope") or "all"),
            raw=e,
        ))

    for idx, lay in enumerate(layers or ()):
        s = float(lay.get("s", 0.0))
        e = max(s + 0.1, float(lay.get("e", s + 3.0)))
        k = str(lay.get("kind") or "text")
        mtype = "text" if k in ("text", "title") else "sticker"
        tid = "FX_BELOW" if lay.get("below_cap") else "FX_TOP"
        out.append(TimelineObject(
            obj_id=str(lay.get("id") or f"lay_{idx}"),
            media_type=mtype,
            track_id=tid,
            start=s,
            end=e,
            layer_order=int(lay.get("lane") or 0),
            raw=lay,
        ))

    for idx, cap in enumerate(caps or ()):
        s = float(cap.get("s", 0.0))
        e = max(s + 0.1, float(cap.get("e", s + 1.0)))
        out.append(TimelineObject(
            obj_id=str(cap.get("id") or f"cap_{idx}"),
            media_type="caption",
            track_id="FX_TOP" if cap.get("lane") is not None else "T",
            start=s,
            end=e,
            layer_order=int(cap["lane"]) if cap.get("lane") is not None else 0,
            raw=cap,
        ))

    return out
