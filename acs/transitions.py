"""Transitions between two clips (CapCut-like). Export: ffmpeg's xfade (the outgoing clip's last frame is held for the
transition's length, so nothing moves in time: the incoming clip starts exactly at the cut, captions stay in sync).
Preview + thumbnails: the same picture drawn with QPainter (paint()), checked against xfade frame by frame.

A clip's transition sits on its start (the cut before it): clip["trans"] = id, clip["trans_d"] = seconds.
"fade" / "flash" are the old ones (the incoming clip fades in from black / white, the cut itself stays hard)."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QRadialGradient, QBrush

DEFAULT_D = 0.5
CATS = ["Basic", "Wipe", "Slide", "Shape", "Motion"]

# id, name, category  (id = ffmpeg xfade transition, except the two old "dip" ones)
LIST = [
    ("fade", "From black", "Basic"), ("flash", "White flash", "Basic"),
    ("xfade", "Mix", "Basic"), ("fadeblack", "Black fade", "Basic"), ("fadewhite", "White fade", "Basic"),
    ("fadegrays", "Gray fade", "Basic"), ("dissolve", "Dissolve", "Basic"), ("pixelize", "Pixelate", "Basic"),
    ("hblur", "Blur", "Basic"),
    ("wipeleft", "Wipe left", "Wipe"), ("wiperight", "Wipe right", "Wipe"), ("wipeup", "Wipe up", "Wipe"),
    ("wipedown", "Wipe down", "Wipe"), ("smoothleft", "Soft left", "Wipe"), ("smoothright", "Soft right", "Wipe"),
    ("smoothup", "Soft up", "Wipe"), ("smoothdown", "Soft down", "Wipe"), ("wipetl", "Corner top-left", "Wipe"),
    ("wipetr", "Corner top-right", "Wipe"), ("wipebl", "Corner bottom-left", "Wipe"),
    ("wipebr", "Corner bottom-right", "Wipe"), ("radial", "Clock", "Wipe"),
    ("slideleft", "Slide left", "Slide"), ("slideright", "Slide right", "Slide"), ("slideup", "Slide up", "Slide"),
    ("slidedown", "Slide down", "Slide"), ("coverleft", "Cover left", "Slide"), ("coverright", "Cover right", "Slide"),
    ("coverup", "Cover up", "Slide"), ("coverdown", "Cover down", "Slide"), ("revealleft", "Reveal left", "Slide"),
    ("revealright", "Reveal right", "Slide"), ("revealup", "Reveal up", "Slide"), ("revealdown", "Reveal down", "Slide"),
    ("circleopen", "Circle open", "Shape"), ("circleclose", "Circle close", "Shape"),
    ("circlecrop", "Iris", "Shape"), ("rectcrop", "Box", "Shape"), ("horzopen", "Open horizontal", "Shape"),
    ("horzclose", "Close horizontal", "Shape"), ("vertopen", "Open vertical", "Shape"),
    ("vertclose", "Close vertical", "Shape"),
    ("zoomin", "Zoom in", "Motion"), ("squeezeh", "Squeeze", "Motion"), ("hlslice", "Slices left", "Motion"),
    ("hrslice", "Slices right", "Motion"), ("vuslice", "Slices up", "Motion"), ("vdslice", "Slices down", "Motion"),
]
BY_ID = {t[0]: t for t in LIST}
DIP = ("fade", "flash")

# Professional Cinematic Transition aliases mapped cleanly to native QPainter + FFmpeg xfade IDs
CINEMATIC_TRANSITIONS = {
    "cross_dissolve":   {"xfade": "xfade",       "name": "Cross Dissolve",     "dur": 0.45, "cat": "Documentary"},
    "film_dissolve":    {"xfade": "dissolve",    "name": "Film Dissolve",      "dur": 0.55, "cat": "Documentary"},
    "smooth_zoom":      {"xfade": "zoomin",      "name": "Smooth Zoom",        "dur": 0.40, "cat": "Cinematic"},
    "zoom_through":     {"xfade": "circleopen",  "name": "Zoom Through",       "dur": 0.35, "cat": "Cinematic"},
    "whip_pan":         {"xfade": "slideleft",   "name": "Whip Pan",           "dur": 0.25, "cat": "Action"},
    "whip_zoom":        {"xfade": "zoomin",      "name": "Whip Zoom",          "dur": 0.22, "cat": "Action"},
    "motion_blur":      {"xfade": "hblur",       "name": "Motion Blur",        "dur": 0.32, "cat": "Action"},
    "push_left":        {"xfade": "smoothleft",  "name": "Push Left",          "dur": 0.38, "cat": "Cinematic"},
    "push_right":       {"xfade": "smoothright", "name": "Push Right",         "dur": 0.38, "cat": "Cinematic"},
    "pull_back":        {"xfade": "circleclose", "name": "Pull Back",          "dur": 0.42, "cat": "Cinematic"},
    "light_flash":      {"xfade": "fadewhite",   "name": "Light Flash",        "dur": 0.28, "cat": "Dramatic"},
    "glitch":           {"xfade": "hlslice",     "name": "Glitch Cut",         "dur": 0.24, "cat": "Action"},
    "camera_shake":     {"xfade": "pixelize",    "name": "Camera Shake Cut",   "dur": 0.26, "cat": "Action"},
    "blur_reveal":      {"xfade": "hblur",       "name": "Blur Reveal",        "dur": 0.45, "cat": "Documentary"},
    "directional_wipe": {"xfade": "wipeleft",    "name": "Directional Wipe",   "dur": 0.38, "cat": "Wipe"},
    "match_cut":        {"xfade": "fadeblack",   "name": "Match Cut / Dip",    "dur": 0.30, "cat": "Documentary"},
    "smooth_camera_match": {"xfade": "xfade",    "name": "Smooth Camera Match", "dur": 0.42, "cat": "Documentary"},
}


def norm(tid):
    """A transition id as a plain string. Some templates and older project files stored the transition as a dict
    ({"kind": "dissolve", "dur": 0.4} or a cinematic entry with "xfade"); using that dict as a lookup key raised
    "unhashable type: 'dict'" on every player tick."""
    for _ in range(3):
        if isinstance(tid, dict):
            tid = tid.get("kind") or tid.get("xfade") or tid.get("id") or ""
        else:
            break
    return tid if isinstance(tid, str) else ""


def norm_dur(tid):
    """The length a dict-shaped transition carried with it ("dur"), else None."""
    return tid.get("dur") if isinstance(tid, dict) else None


def resolve_cinematic(tid: str, direction: str = "") -> str:
    """Resolve any cinematic transition alias or native xfade ID into a valid native transition ID."""
    tid = norm(tid)
    key = str(tid or "xfade").strip().lower().replace(" ", "_").replace("-", "_")
    if key in CINEMATIC_TRANSITIONS:
        base = CINEMATIC_TRANSITIONS[key]["xfade"]
        return resolve_dir(base, direction) if direction else base
    if key in BY_ID:
        return resolve_dir(key, direction) if direction else key
    return "xfade"


def is_xfade(tid):
    tid = norm(tid)
    return tid in BY_ID and tid not in DIP


def xfade_name(tid):
    tid = norm(tid)
    return "fade" if tid == "xfade" else tid


def name(tid):
    tid = norm(tid)
    return BY_ID[tid][1] if tid in BY_ID else tid


_DIR_PAIRS = {
    "wipeleft": ("left", "right", "wipeleft", "wiperight"),
    "wiperight": ("right", "left", "wipeleft", "wiperight"),
    "wipeup": ("up", "down", "wipeup", "wipedown"),
    "wipedown": ("down", "up", "wipeup", "wipedown"),
    "smoothleft": ("left", "right", "smoothleft", "smoothright"),
    "smoothright": ("right", "left", "smoothleft", "smoothright"),
    "smoothup": ("up", "down", "smoothup", "smoothdown"),
    "smoothdown": ("down", "up", "smoothup", "smoothdown"),
    "slideleft": ("left", "right", "slideleft", "slideright"),
    "slideright": ("right", "left", "slideleft", "slideright"),
    "slideup": ("up", "down", "slideup", "slidedown"),
    "slidedown": ("down", "up", "slideup", "slidedown"),
    "coverleft": ("left", "right", "coverleft", "coverright"),
    "coverright": ("right", "left", "coverleft", "coverright"),
    "coverup": ("up", "down", "coverup", "coverdown"),
    "coverdown": ("down", "up", "coverup", "coverdown"),
    "revealleft": ("left", "right", "revealleft", "revealright"),
    "revealright": ("right", "left", "revealleft", "revealright"),
    "revealup": ("up", "down", "revealup", "revealdown"),
    "revealdown": ("down", "up", "revealup", "revealdown"),
    "hlslice": ("left", "right", "hlslice", "hrslice"),
    "hrslice": ("right", "left", "hlslice", "hrslice"),
    "vuslice": ("up", "down", "vuslice", "vdslice"),
    "vdslice": ("down", "up", "vuslice", "vdslice"),
}

_REV_PAIRS = {
    "circleopen": "circleclose", "circleclose": "circleopen",
    "horzopen": "horzclose", "horzclose": "horzopen",
    "vertopen": "vertclose", "vertclose": "vertopen",
    "wipetl": "wipebr", "wipebr": "wipetl",
    "wipetr": "wipebl", "wipebl": "wipetr",
}


def resolve_dir(tid, direction=""):
    """Map tid to user-chosen direction ('left'/'right' or 'up'/'down') when supported."""
    tid = norm(tid)
    if not direction or tid not in _DIR_PAIRS:
        return tid
    _cur, _opp, first_id, second_id = _DIR_PAIRS[tid]
    if direction in ("left", "up"):
        return first_id
    if direction in ("right", "down"):
        return second_id
    return tid


def reverse_id(tid):
    """Return paired opposite transition id for FFmpeg xfade export when reversed."""
    tid = norm(tid)
    if tid in _DIR_PAIRS:
        _cur, _opp, first_id, second_id = _DIR_PAIRS[tid]
        return second_id if tid == first_id else first_id
    return _REV_PAIRS.get(tid, tid)


def describe(tid):
    """Return UI capabilities and short description for a transition id."""
    tid = norm(tid)
    nm = name(tid)
    cat = BY_ID[tid][2] if tid in BY_ID else "Basic"
    dirs = ()
    default_dir = ""
    if tid in _DIR_PAIRS:
        cur, _opp, first_id, _second_id = _DIR_PAIRS[tid]
        dirs = ("left", "right") if first_id.endswith("left") or first_id in ("hlslice",) else ("up", "down")
        default_dir = cur

    desc_map = {
        "fade": "Fade smoothly from black into the incoming clip.",
        "flash": "Bright white flash into the incoming clip.",
        "xfade": "Smooth crossfade blend between both clips.",
        "fadeblack": "Dip through black between outgoing and incoming clips.",
        "fadewhite": "Dip through white between outgoing and incoming clips.",
        "fadegrays": "Desaturate through grayscale between clips.",
        "dissolve": "Organic pixel dissolve between clips.",
        "pixelize": "Pixelate outgoing clip into incoming clip.",
        "hblur": "Horizontal motion blur transition between clips.",
        "radial": "Clock-hand radial sweep reveal.",
        "circleopen": "Circular iris reveal from center outward.",
        "circleclose": "Circular iris close into center.",
        "circlecrop": "Circular crop dip between clips.",
        "rectcrop": "Rectangular crop dip between clips.",
        "zoomin": "Dynamic zoom push into the next clip.",
        "squeezeh": "Vertical squeeze reveal into the next clip.",
    }
    if tid in desc_map:
        desc = desc_map[tid]
    elif cat == "Wipe":
        desc = f"Reveal the next clip with a {nm.lower()} edge."
    elif cat == "Slide":
        desc = f"Slide and push transition ({nm.lower()})."
    elif cat == "Shape":
        desc = f"Geometric shape mask ({nm.lower()})."
    else:
        desc = f"Dynamic motion transition ({nm.lower()})."

    has_feather = cat in ("Wipe", "Shape") or tid in ("hlslice", "hrslice", "vuslice", "vdslice")
    has_intensity = True
    has_reverse = True
    return {
        "id": tid,
        "name": nm,
        "cat": cat,
        "desc": desc,
        "dirs": dirs,
        "default_dir": default_dir,
        "has_intensity": has_intensity,
        "has_feather": has_feather,
        "has_reverse": has_reverse,
    }


# ------------------------------------------------------------------ painting (preview + thumbnails)
def _smooth(e0, e1, x):
    t = max(0.0, min(1.0, (x - e0) / (e1 - e0))) if e1 != e0 else float(x >= e1)
    return t * t * (3 - 2 * t)


def _mix(p, r, a, b, k):
    p.drawImage(r, a)
    if k > 0:
        p.setOpacity(p.opacity() * min(1.0, k)) if k < 1 else None
        p.drawImage(r, b)
        p.setOpacity(1.0)


def _clip_draw(p, r, img, path, dx=0.0, dy=0.0):
    p.save()
    p.setClipPath(path)
    p.drawImage(r.translated(dx, dy), img)
    p.restore()


def _soft(p, r, a, b, x0, y0, x1, y1):
    """b over a through a soft mask (smoothstep): transparent at (x0, y0), opaque at (x1, y1) - fractions of the frame."""
    t = QImage(b.size(), QImage.Format_ARGB32_Premultiplied)
    t.fill(Qt.transparent)
    q = QPainter(t)
    q.drawImage(0, 0, b)
    q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    bw, bh = b.width(), b.height()
    g = QLinearGradient(QPointF(x0 * bw, y0 * bh), QPointF(x1 * bw, y1 * bh))
    for i in range(9):
        k = i / 8.0
        g.setColorAt(k, QColor(0, 0, 0, int(round(255 * k * k * (3 - 2 * k)))))
    q.fillRect(t.rect(), QBrush(g))
    q.end()
    p.drawImage(r, a)
    p.drawImage(r, t)


_NOISE = {}


def _noise(w, h):
    k = (w, h)
    if k not in _NOISE:
        import numpy as np
        _NOISE.clear()
        _NOISE[k] = np.random.RandomState(7).randint(0, 256, (h, w)).astype(np.uint8)
    return _NOISE[k]


def paint(p, r, a, b, tid, prog, cfg=None):
    """Draw the transition `tid` at progress 0..1 (0 = only outgoing a, 1 = only incoming b) into rect r."""
    tid = norm(tid)
    x0, y0, w, h = r.x(), r.y(), r.width(), r.height()
    t = max(0.0, min(1.0, prog))
    cfg = cfg or {}
    if cfg.get("trans_dir"):
        tid = resolve_dir(tid, cfg.get("trans_dir"))
    ease = max(0.0, min(1.0, float(cfg.get("trans_ease", 0.6))))
    intensity = max(0.0, min(1.0, float(cfg.get("trans_intensity", 1.0))))
    feather = max(0.0, min(1.0, float(cfg.get("trans_feather", 0.0))))
    if ease > 0.0:
        s1 = t * t * (3.0 - 2.0 * t)
        t = t * (1.0 - ease) + s1 * ease
    if cfg.get("trans_reverse"):
        t = 1.0 - t
        a, b = b, a
    if a is None or a.isNull():
        a = QImage(b.size(), QImage.Format_RGB32)
        a.fill(QColor("#000000"))
    p.save()
    p.setClipRect(r)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    if tid == "fade" or tid == "flash":
        p.drawImage(r, b)
        c = QColor("#000000" if tid == "fade" else "#ffffff")
        c.setAlphaF((1.0 - t) * intensity)
        p.fillRect(r, c)
    elif tid == "xfade":
        p.drawImage(r, a)
        p.setOpacity(max(0.0, min(1.0, t * (0.35 + 0.65 * intensity))))
        p.drawImage(r, b)
    elif tid in ("fadeblack", "fadewhite", "fadegrays"):
        c = QColor("#000000" if tid == "fadeblack" else "#ffffff")
        if tid == "fadegrays":
            ga = a.convertToFormat(QImage.Format_Grayscale8)
            gb = b.convertToFormat(QImage.Format_Grayscale8)
            if t < 0.5:
                p.drawImage(r, a)
                p.setOpacity(_smooth(0, 0.5, t) * intensity)
                p.drawImage(r, ga)
            else:
                p.drawImage(r, gb)
                p.setOpacity(_smooth(0.5, 1, t) * intensity)
                p.drawImage(r, b)
        else:
            p.drawImage(r, a if t < 0.5 else b)
            k = (1 - _smooth(0, 0.2, t)) if t < 0.5 else _smooth(0.2, 1.0, t)
            c.setAlphaF((1.0 - k) * intensity)
            p.fillRect(r, c)
    elif tid == "dissolve":
        import numpy as np
        mw, mh = max(2, int(w) // 2), max(2, int(h) // 2)
        n = _noise(mw, mh)
        bb = b.scaled(mw, mh).convertToFormat(QImage.Format_ARGB32)
        arr = np.frombuffer(bb.bits(), np.uint8).reshape(mh, bb.bytesPerLine())[:, :mw * 4].reshape(mh, mw, 4).copy()
        arr[:, :, 3] = np.where(n < int(t * 255), 255, 0)
        mk = QImage(arr.data, mw, mh, mw * 4, QImage.Format_ARGB32).copy()
        p.drawImage(r, a)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.drawImage(r, mk)
    elif tid == "pixelize":
        d = min(t, 1 - t) * 2 * intensity  # 0 -> 1 -> 0
        n = max(1, int(d * 50))
        img = a if t < 0.5 else b
        if n > 1:
            sw, sh = max(1, int(w / (n * 1.0))), max(1, int(h / (n * 1.0)))
            img = img.scaled(sw, sh, Qt.IgnoreAspectRatio, Qt.FastTransformation)
            p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.drawImage(r, img)
    elif tid == "hblur":
        d = min(t, 1 - t) * 2 * intensity
        img = a if t < 0.5 else b
        if d > 0.02:
            sw = max(2, int(w / (1 + d * 40)))
            img = img.scaled(sw, max(2, int(h)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        p.drawImage(r, img)
    elif tid in ("wipeleft", "wiperight", "wipeup", "wipedown"):
        if feather > 0.02:
            fw = max(0.03, feather * 0.45)
            if tid == "wipeleft":
                edge = 1.0 - t * (1.0 + fw)
                _soft(p, r, a, b, edge, 0, edge + fw, 0)
            elif tid == "wiperight":
                edge = t * (1.0 + fw)
                _soft(p, r, a, b, edge, 0, edge - fw, 0)
            elif tid == "wipeup":
                edge = 1.0 - t * (1.0 + fw)
                _soft(p, r, a, b, 0, edge, 0, edge + fw)
            else:
                edge = t * (1.0 + fw)
                _soft(p, r, a, b, 0, edge, 0, edge - fw)
        else:
            p.drawImage(r, a)
            rr = {"wipeleft": QRectF(x0 + w * (1 - t), y0, w * t, h), "wiperight": QRectF(x0, y0, w * t, h),
                  "wipeup": QRectF(x0, y0 + h * (1 - t), w, h * t), "wipedown": QRectF(x0, y0, w, h * t)}[tid]
            path = QPainterPath()
            path.addRect(rr)
            _clip_draw(p, r, b, path)
    elif tid in ("smoothleft", "smoothright", "smoothup", "smoothdown"):
        # ffmpeg: b's weight = smoothstep(x/w + 2t - 1): a soft edge one frame wide crossing the picture
        if tid == "smoothleft":
            _soft(p, r, a, b, 1 - 2 * t, 0, 2 - 2 * t, 0)
        elif tid == "smoothright":
            _soft(p, r, a, b, 2 * t, 0, 2 * t - 1, 0)
        elif tid == "smoothup":
            _soft(p, r, a, b, 0, 1 - 2 * t, 0, 2 - 2 * t)
        else:
            _soft(p, r, a, b, 0, 2 * t, 0, 2 * t - 1)
    elif tid in ("wipetl", "wipetr", "wipebl", "wipebr"):
        p.drawImage(r, b)
        aw, ah = w * (1 - t), h * (1 - t)
        rr = {"wipetl": QRectF(x0, y0, aw, ah), "wipetr": QRectF(x0 + w - aw, y0, aw, ah),
              "wipebl": QRectF(x0, y0 + h - ah, aw, ah), "wipebr": QRectF(x0 + w - aw, y0 + h - ah, aw, ah)}[tid]
        path = QPainterPath()
        path.addRect(rr)
        _clip_draw(p, r, a, path)
    elif tid == "radial":
        p.drawImage(r, a)
        c = r.center()
        rad = math.hypot(w, h)
        path = QPainterPath(c)
        path.arcTo(QRectF(c.x() - rad, c.y() - rad, 2 * rad, 2 * rad), 90, -360 * t)
        path.closeSubpath()
        _clip_draw(p, r, b, path)
    elif tid in ("slideleft", "slideright", "slideup", "slidedown"):
        dx = {"slideleft": -w, "slideright": w}.get(tid, 0) * t
        dy = {"slideup": -h, "slidedown": h}.get(tid, 0) * t
        p.drawImage(r.translated(dx, dy), a)
        ox = {"slideleft": w, "slideright": -w}.get(tid, 0)
        oy = {"slideup": h, "slidedown": -h}.get(tid, 0)
        p.drawImage(r.translated(dx + ox, dy + oy), b)
    elif tid.startswith("cover"):
        p.drawImage(r, a)
        d = 1 - t
        p.drawImage(r.translated({"coverleft": w * d, "coverright": -w * d}.get(tid, 0),
                                 {"coverup": h * d, "coverdown": -h * d}.get(tid, 0)), b)
    elif tid.startswith("reveal"):
        p.drawImage(r, b)
        p.drawImage(r.translated({"revealleft": -w * t, "revealright": w * t}.get(tid, 0),
                                 {"revealup": -h * t, "revealdown": h * t}.get(tid, 0)), a)
    elif tid in ("circleopen", "circleclose"):
        hyp = math.hypot(w / 2, h / 2)
        k = t if tid == "circleopen" else 1 - t
        rad = hyp * k * 1.05
        inner, outer = (b, a) if tid == "circleopen" else (a, b)
        p.drawImage(r, outer)
        t2 = QImage(inner.size(), QImage.Format_ARGB32_Premultiplied)
        t2.fill(Qt.transparent)
        q = QPainter(t2)
        q.drawImage(0, 0, inner)
        q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        sx, sy = inner.width() / w, inner.height() / h
        g = QRadialGradient(QPointF(inner.width() / 2, inner.height() / 2), max(1.0, (rad + hyp * 0.15) * sx))
        edge = rad / max(1.0, rad + hyp * 0.15)
        g.setColorAt(0, QColor(0, 0, 0, 255))
        g.setColorAt(max(0.0, min(1.0, edge)), QColor(0, 0, 0, 255))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        q.scale(1.0, sy / sx)
        q.fillRect(QRectF(0, 0, t2.width(), t2.height() * sx / sy), QBrush(g))
        q.end()
        p.drawImage(r, t2)
    elif tid in ("circlecrop", "rectcrop"):
        p.fillRect(r, QColor("#000000"))
        img = a if t < 0.5 else b
        path = QPainterPath()
        c = r.center()
        if tid == "circlecrop":
            rad = (abs(2 * t - 1) ** 3) * math.hypot(w / 2, h / 2)
            path.addEllipse(c, rad, rad)
        else:
            k = abs(t - 0.5)
            path.addRect(QRectF(c.x() - w * k, c.y() - h * k, 2 * w * k, 2 * h * k))
        _clip_draw(p, r, img, path)
    elif tid in ("horzopen", "horzclose", "vertopen", "vertclose"):
        k = t if tid.endswith("open") else 1 - t
        inner, outer = (b, a) if tid.endswith("open") else (a, b)
        p.drawImage(r, outer)
        if tid.startswith("horz"):
            hh = h * k * 1.2
            band = QRectF(x0, r.center().y() - hh / 2, w, hh)
        else:
            ww = w * k * 1.2
            band = QRectF(r.center().x() - ww / 2, y0, ww, h)
        path = QPainterPath()
        path.addRect(band)
        _clip_draw(p, r, inner, path)
    elif tid == "zoomin":
        z = 1 + 3 * _smooth(0, 1, t)
        p.drawImage(QRectF(r.center().x() - w * z / 2, r.center().y() - h * z / 2, w * z, h * z), a)
        p.setOpacity(_smooth(0.5, 1, t))
        p.drawImage(r, b)
    elif tid == "squeezeh":
        p.drawImage(r, b)
        k = max(0.0, 1 - t)
        p.drawImage(QRectF(x0, r.center().y() - h * k / 2, w, h * k), a)
    elif tid in ("hlslice", "hrslice", "vuslice", "vdslice"):
        p.drawImage(r, a)
        n = 10
        path = QPainterPath()
        horiz = tid[0] == "h"
        size = w if horiz else h
        for i in range(n):
            # each stripe opens a little later than the one before it
            f = max(0.0, min(1.0, t * 2 - i / (n * 1.0)))
            sw_ = size / n
            if horiz:
                xx = x0 + (n - 1 - i) * sw_ if tid == "hlslice" else x0 + i * sw_
                path.addRect(QRectF(xx + (sw_ * (1 - f) if tid == "hlslice" else 0), y0, sw_ * f, h))
            else:
                yy = y0 + (n - 1 - i) * sw_ if tid == "vuslice" else y0 + i * sw_
                path.addRect(QRectF(x0, yy + (sw_ * (1 - f) if tid == "vuslice" else 0), w, sw_ * f))
        _clip_draw(p, r, b, path)
    else:
        p.drawImage(r, b if t >= 0.5 else a)
    p.restore()


# ------------------------------------------------------------------ thumbnails (using local female portrait)
_RAW_SAMPLE = None


def _load_sample():
    global _RAW_SAMPLE
    if _RAW_SAMPLE is None:
        import os
        from .paths import ASSETS
        sp = os.path.join(ASSETS, "fx_sample.jpg")
        if os.path.isfile(sp):
            im = QImage(sp)
            if not im.isNull():
                _RAW_SAMPLE = im.convertToFormat(QImage.Format_RGB32)
    return _RAW_SAMPLE


def _scene(w, h, warm):
    raw = _load_sample()
    if raw is not None and not raw.isNull():
        import numpy as np
        scaled = raw.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        sx = max(0, (scaled.width() - w) // 2)
        sy = max(0, int((scaled.height() - h) * 0.42))
        crop = scaled.copy(sx, sy, w, h).convertToFormat(QImage.Format_RGB32)
        if warm:
            return crop
        # Second clip B: mirrored + cool twilight cinema grade so transitions show unmistakable A -> B motion
        mir = crop.mirrored(True, False).convertToFormat(QImage.Format_RGB32)
        arr = np.frombuffer(mir.constBits(), np.uint8, count=mir.sizeInBytes()).reshape(h, mir.bytesPerLine() // 4, 4)[:, :w].copy()
        bgr = arr[..., :3].astype(np.float32)
        bgr[..., 0] = np.clip(bgr[..., 0] * 1.24 + 18.0, 0, 255)
        bgr[..., 1] = np.clip(bgr[..., 1] * 0.96 + 6.0, 0, 255)
        bgr[..., 2] = np.clip(bgr[..., 2] * 0.72, 0, 255)
        arr[..., :3] = bgr.astype(np.uint8)
        arr[..., 3] = 255
        return QImage(arr.data, w, h, w * 4, QImage.Format_RGB32).copy()
    img = QImage(w, h, QImage.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0, QColor("#ff9a3c" if warm else "#5fd0ff"))
    g.setColorAt(1, QColor("#b3125a" if warm else "#1d4fd8"))
    p.fillRect(0, 0, w, h, QBrush(g))
    p.end()
    return img


_SC = {}


def thumb(tid, prog, w=96, h=54, cfg=None):
    key = (w, h)
    if key not in _SC:
        _SC[key] = (_scene(w, h, True), _scene(w, h, False))
    a, b = _SC[key]
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor("#000000"))
    p = QPainter(img)
    paint(p, QRectF(0, 0, w, h), a, b, tid, prog, cfg=cfg)
    p.end()
    return img
