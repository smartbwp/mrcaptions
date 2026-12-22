"""Coloured marks on the timeline for what the Brain noticed (no Qt here; the timeline draws them).

Each mark is a dict:
    {"id": suggestion id, "item": index in the card's list or None, "s": start, "e": end (timeline seconds),
     "color": "#RRGGBB", "label": short words, "kind": suggestion kind, "cut": True when the mark can be cut out}

Colours say what kind of thing it is, the same in every video:
    amber  something to cut (a quiet part, a line said twice)
    red    viewers may stop watching here (long start, long shot, where viewers left last time)
    green  the best part for a Short
    blue   pictures would fit here
    purple captions to look at
"""
AMBER, RED, GREEN, BLUE, PURPLE = "#F0B43C", "#E65550", "#3EA76A", "#4C9AFF", "#A77BF3"

_STYLE = {
    "silence": (AMBER, "Quiet"),
    "retake": (AMBER, "Said twice"),
    "hook": (GREEN, "Best for a Short"),
    "broll": (BLUE, "Pictures fit here"),
    "caption_fix": (PURPLE, "Caption"),
    "caption_split": (PURPLE, "Caption"),
    "roman_urdu": (PURPLE, "Caption"),
    "copyright": (RED, "Music may be blocked"),
}
_RETENTION = {"intro_max": "Viewers may leave", "long_still": "Long shot", "drop_at": "Viewers left here"}
POINT = 1.5        # a mark for one moment (no span) is drawn this long
MAX_MARKS = 80


def _fmt_len(d):
    return ("%.1f s" % d) if d < 10 else ("%d s" % round(d))


def style(kind, rule=None):
    """(colour, label) of a suggestion kind."""
    if kind == "retention":
        return RED, _RETENTION.get(rule or "", "Viewers may leave")
    return _STYLE.get(kind, (PURPLE, kind.replace("_", " ").capitalize() if kind else "Brain"))


def marks_for(suggestions, duration=None, limit=MAX_MARKS):
    """Marks for the suggestions the panel shows, in timeline order. A card with a list (lines said twice, long
    shots) or with many ranges (quiet parts) gets one mark per place, so each can be seen and cut on its own."""
    out = []
    for s in suggestions or []:
        data = getattr(s, "data", None) or {}
        col, label = style(getattr(s, "kind", ""), data.get("rule"))
        cuttable = getattr(s, "kind", "") in ("silence", "retake")
        places = []
        items = data.get("items") or []
        if items:
            for i, it in enumerate(items):
                try:
                    places.append((float(it["s"]), float(it["e"]), i, bool(it.get("cut", cuttable))))
                except (KeyError, TypeError, ValueError):
                    continue
        elif cuttable and len(data.get("ranges") or []) > 1:
            for i, r in enumerate(data["ranges"]):
                try:
                    places.append((float(r[0]), float(r[1]), i, True))
                except (TypeError, ValueError, IndexError):
                    continue
        elif getattr(s, "span", None):
            a, b = s.span
            places.append((float(a), float(b), None, cuttable))
        elif getattr(s, "at", None) is not None:
            places.append((float(s.at), float(s.at) + POINT, None, False))
        for a, b, i, cut in places:
            if b < a:
                a, b = b, a
            if duration:
                a, b = max(0.0, min(a, duration)), max(0.0, min(b, duration))
            if b - a < 0.05:
                continue
            lab = label
            if s.kind == "silence":
                lab = "%s %s" % (label, _fmt_len(b - a))
            out.append({"id": s.id, "item": i, "s": round(a, 3), "e": round(b, 3), "color": col, "label": lab,
                        "kind": s.kind, "cut": cut})
    out.sort(key=lambda m: (m["s"], m["e"]))
    return out[:limit]


def without(marks, sid, item=None):
    """The marks left after a card (or one place of its list) was used or skipped."""
    return [m for m in marks or [] if not (m["id"] == sid and (item is None or m["item"] == item))]
