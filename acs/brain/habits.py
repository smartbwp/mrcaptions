"""Repeat-my-edit: notice the same change made on clip after clip and offer it for the rest.

The editor calls `observe(store, before, after)` whenever a main-track clip's settings change (speed, volume, zoom,
transition, auto zoom strength, colour/fx preset). After the same change was made HABIT_MIN times (or the user
switched on "Remember it"), `suggestions()` offers it for the clips that don't have it yet. `apply()` returns new
clips; the editor puts that through its normal undo. Nothing is changed by the brain itself.
"""
import copy

from .suggest import Suggestion

# clip field -> (plain name for the box, how to write the value)
WATCHED = {
    "speed": ("speed", lambda v: "%gx speed" % float(v)),
    "vol": ("volume", lambda v: "volume %d%%" % round(float(v) * 100)),
    "zoom": ("zoom", lambda v: "slow zoom %s" % v),
    "trans": ("transition", lambda v: "%s transition" % v),
    "punch_z": ("auto zoom", lambda v: "auto zoom %d%%" % round(float(v) * 100)),
    "fx": ("effect", lambda v: "the same effect"),
    "adj": ("colour", lambda v: "the same colour settings"),
}
DEFAULTS = {"speed": 1.0, "vol": 1.0, "zoom": None, "trans": None, "punch_z": None, "fx": None, "adj": None}


def _norm(field, v):
    if v in (None, "", [], {}):
        return None
    if isinstance(v, float):
        return round(v, 3)
    return v


def changes(before, after):
    """[(field, new_value)] of watched fields that changed to a non-default value."""
    out = []
    for f in WATCHED:
        a, b = _norm(f, (before or {}).get(f)), _norm(f, (after or {}).get(f))
        if b != a and b is not None and b != _norm(f, DEFAULTS.get(f)):
            out.append((f, b))
    return out


def observe(store, before, after):
    """Record a clip edit. Returns [(field, value, times_seen)]."""
    return [(f, v, store.note_habit(f, v)) for f, v in changes(before, after)]


def describe(fields):
    return ", ".join(WATCHED[f][1](v) for f, v in fields if f in WATCHED)


def _talking(clip, start, end, caps):
    """A clip with captions over it is a talking clip."""
    for c in caps or []:
        if c.get("e", 0) > start and c.get("s", 0) < end:
            return True
    return False


def clip_spans(clips):
    t = 0.0
    out = []
    for c in clips or []:
        sp = float(c.get("speed") or 1.0)
        d = max(0.0, (float(c.get("out", 0)) - float(c.get("in", 0))) / max(0.05, sp))
        out.append((c, t, t + d))
        t += d
    return out


def suggestions(project, ctx):
    """One Suggestion per ready habit that some clips still lack."""
    store = ctx["store"]
    clips = [c for c in (project.get("clips") or []) if not c.get("blank")]
    if not clips:
        return []
    spans = clip_spans(clips)
    ready = {}
    for h in store.data.get("habits", {}).values():
        f, v = h.get("name"), h.get("value")
        if f in WATCHED and store.habit_ready(f, v):
            ready.setdefault(f, (v, h))
    if not ready:
        return []
    fields = []
    for f, (v, h) in ready.items():
        # a habit seen HABIT_MIN times (or switched to "Remember it") is offered in this project and on new ones
        fields.append((f, v))
    if not fields:
        return []
    done_ids = {c["id"] for c in clips if all(_norm(f, c.get(f)) == v for f, v in fields)}
    todo = [c for c in clips if c["id"] not in done_ids]
    if not todo:
        return []
    talking = [c["id"] for c, s, e in spans if c["id"] not in done_ids and _talking(c, s, e, project.get("caps"))]
    words = describe(fields)
    if not done_ids:  # a new video: offer what the user usually does
        times = max(int((store.habit(f, v) or {}).get("count", 0)) for f, v in fields)
        title = "Use your usual edit on %s?" % ("all %d clips" % len(todo) if len(todo) > 1 else "this video")
        detail = "You often use %s (%d times so far)." % (words, times)
    else:
        title = ("Do the same on the other %d clips?" % len(todo)) if len(todo) > 1 else "Do the same on the last clip?"
        detail = "You set %s on %d clip%s." % (words, len(done_ids), "" if len(done_ids) == 1 else "s")
    return [Suggestion(
        "habit", title, detail,
        action=("Do it on all %d" % len(todo)) if len(todo) > 1 else "Do it", skip="No",
        data={"fields": fields, "clip_ids": [c["id"] for c in todo], "talking_ids": talking},
    )]


def apply(clips, fields, clip_ids):
    """New list of clips with `fields` set on the clips in `clip_ids` (others untouched)."""
    ids = set(clip_ids)
    out = []
    for c in clips:
        if c.get("id") in ids:
            c = copy.deepcopy(c)
            for f, v in fields:
                c[f] = copy.deepcopy(v)
        out.append(c)
    return out
