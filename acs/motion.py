"""Motion for video-track (layer) clips and colour for every clip - one model, drawn the same in the player
(QPainter / numpy) and in the export (ffmpeg perspective / eq / fade).

A clip may carry:
  tf    {"x", "y", "s", "r", "o", "fh", "fv"}  position (fraction of the frame from its centre), scale (1 = fit),
        rotation (degrees), opacity 0..1, flip horizontal / vertical
  kf    {"x"|"y"|"s"|"r"|"o"|"vol": [[t, value, ease?], ...]}  keyframes, t in seconds from the clip's start;
        ease (how it goes to the next key): "lin" (default) / "in" / "out" / "io" / [x1, y1, x2, y2] cubic bezier
  fi/fo audio fade in / out (seconds)
  anim  {"in": id, "in_d": s, "out": id, "out_d": s, "loop": id, "loop_p": period s}
  adj   {"br", "ct", "sat", "temp", "vig"}      brightness -1..1, contrast 0.5..1.5, saturation 0..2,
        temperature -1..1 (cool .. warm), vignette 0..1; "look" = a preset of these
"""
import math
import os

DEF = {"x": 0.0, "y": 0.0, "s": 1.0, "r": 0.0, "o": 1.0}
KF_PROPS = ("x", "y", "s", "r")
KF_ALL = ("x", "y", "s", "sx", "sy", "r", "o", "ax", "ay", "persp", "cz", "spd", "vol")
EASES = {
    "lin": None,
    "in": (0.42, 0.0, 1.0, 1.0),
    "out": (0.0, 0.0, 0.58, 1.0),
    "io": (0.42, 0.0, 0.58, 1.0),
    "cinematic": (0.22, 1.0, 0.36, 1.0),
    "snap": (0.16, 1.0, 0.30, 1.0),
    "dramatic": (0.76, 0.0, 0.24, 1.0),
    "smooth_step": "smooth_step",
    "smoother_step": "smoother_step",
    "spring": "spring",
    "back": "back",
    "elastic": "elastic",
    "bounce": "bounce",
    "spline": "spline",
    "hold": "hold",
}


def _bez(x1, y1, x2, y2, p):
    """CSS-style cubic-bezier(x1, y1, x2, y2): progress p (time) -> eased progress."""
    def bx(s):
        return 3 * x1 * s * (1 - s) ** 2 + 3 * x2 * s * s * (1 - s) + s ** 3

    def by(s):
        return 3 * y1 * s * (1 - s) ** 2 + 3 * y2 * s * s * (1 - s) + s ** 3
    lo, hi = 0.0, 1.0
    for _ in range(30):  # bisection: bx is increasing for 0 <= x1, x2 <= 1
        mid = (lo + hi) / 2
        if bx(mid) < p:
            lo = mid
        else:
            hi = mid
    return by((lo + hi) / 2)


def _ease_bounce_out(p):
    if p < 1.0 / 2.75:
        return 7.5625 * p * p
    if p < 2.0 / 2.75:
        p -= 1.5 / 2.75
        return 7.5625 * p * p + 0.75
    if p < 2.5 / 2.75:
        p -= 2.25 / 2.75
        return 7.5625 * p * p + 0.9375
    p -= 2.625 / 2.75
    return 7.5625 * p * p + 0.984375


def ease_p(e, p):
    """Eased progress for all 12 professional interpolation modes + custom [x1,y1,x2,y2] Cubic Bezier."""
    p = max(0.0, min(1.0, p))
    if not e or e == "lin":
        return p
    mode = EASES.get(e, e) if isinstance(e, str) else e
    if mode == "hold":
        return 0.0 if p < 1.0 else 1.0
    if mode == "smooth_step":
        return p * p * (3.0 - 2.0 * p)
    if mode in ("smoother_step", "spline"):
        return p * p * p * (p * (p * 6.0 - 15.0) + 10.0)
    if mode == "spring":
        # Natural damped spring with smooth zero-jump settle
        if p <= 0.0:
            return 0.0
        if p >= 1.0:
            return 1.0
        return 1.0 - math.exp(-6.5 * p) * math.cos(10.5 * p)
    if mode == "back":
        # Controlled gentle overshoot settle (c1 = 1.35 — refined, never cartoonish)
        c1 = 1.35
        c3 = c1 + 1.0
        t = p - 1.0
        return 1.0 + c3 * t * t * t + c1 * t * t
    if mode == "elastic":
        if p <= 0.0:
            return 0.0
        if p >= 1.0:
            return 1.0
        return math.pow(2.0, -10.0 * p) * math.sin((p * 10.0 - 0.75) * (2.0 * math.pi / 3.0)) + 1.0
    if mode == "bounce":
        return _ease_bounce_out(p)
    if not mode or not isinstance(mode, (list, tuple)) or len(mode) != 4:
        return p
    x1, y1, x2, y2 = (float(v) for v in mode)
    return _bez(max(0.0, min(1.0, x1)), y1, max(0.0, min(1.0, x2)), y2, p)


def _catmull_rom(v0, v1, v2, v3, t):
    """Smooth Catmull-Rom spline interpolation through 4 control values."""
    t2 = t * t
    t3 = t2 * t
    return 0.5 * (
        (2.0 * v1)
        + (-v0 + v2) * t
        + (2.0 * v0 - 5.0 * v1 + 4.0 * v2 - v3) * t2
        + (-v0 + 3.0 * v1 - 3.0 * v2 + v3) * t3
    )


def interp(pts, lt):
    """Value at lt from keyframes [[t, v, ease?], ...] (sorted or not)."""
    pts = sorted(pts, key=lambda p: p[0])
    if lt <= pts[0][0]:
        return pts[0][1]
    n = len(pts)
    for idx in range(n - 1):
        a, b = pts[idx], pts[idx + 1]
        if lt <= b[0]:
            p = (lt - a[0]) / max(1e-6, b[0] - a[0])
            ease_mode = a[2] if len(a) > 2 else None
            if ease_mode == "hold":
                return a[1]
            if ease_mode == "spline" and n >= 3:
                v0 = pts[max(0, idx - 1)][1]
                v3 = pts[min(n - 1, idx + 2)][1]
                return _catmull_rom(v0, a[1], b[1], v3, p)
            return a[1] + (b[1] - a[1]) * ease_p(ease_mode, p)
    return pts[-1][1]


def copy_keyframes(c) -> dict:
    """Deep-copy all keyframes from a clip for clipboard copy/paste."""
    import copy as _cp
    return _cp.deepcopy(c.get("kf") or {})


def paste_keyframes(c, kf_data: dict, target_dur: float = None):
    """Paste keyframes onto a clip, optionally rescaling timing proportionally to target_dur."""
    import copy as _cp
    if not isinstance(kf_data, dict):
        return
    pasted = _cp.deepcopy(kf_data)
    if target_dur is not None and target_dur > 0.1:
        max_t = 0.0
        for pts in pasted.values():
            for pt in pts:
                if pt and float(pt[0]) > max_t:
                    max_t = float(pt[0])
        if max_t > 0.05 and abs(max_t - target_dur) > 0.05:
            ratio = float(target_dur) / max_t
            for pts in pasted.values():
                for pt in pts:
                    pt[0] = round(float(pt[0]) * ratio, 3)
    c["kf"] = pasted


def vol_at(c, lt):
    """Clip volume (linear, 1 = as recorded) at local time lt: keyframes or the clip's volume."""
    pts = (c.get("kf") or {}).get("vol")
    return interp(pts, lt) if pts else float(c.get("vol", 1.0))


def fade_k(c, lt, d):
    """Audio fade in / out factor 0..1 at local time lt (d = clip length)."""
    k = 1.0
    fi, fo = float(c.get("fi") or 0.0), float(c.get("fo") or 0.0)
    if fi > 0.01 and lt < fi:
        k *= max(0.0, lt / fi)
    if fo > 0.01 and lt > d - fo:
        k *= max(0.0, (d - lt) / fo)
    return k


def gain_at(c, lt, d):
    return vol_at(c, lt) * fade_k(c, lt, d)


def move_keys(c, t_old, t_new, d):
    """Slide every keyframe at t_old (all properties) to t_new (kept inside 0..d). Returns the time used."""
    t_new = round(max(0.0, min(d, t_new)), 3)
    for pts in (c.get("kf") or {}).values():
        for p in pts:
            if abs(p[0] - t_old) < 0.002:
                p[0] = t_new
        pts.sort(key=lambda p: p[0])
    return t_new


def seg_samples(pts, step):
    """Extra sample times inside eased segments (the export draws them as many short straight pieces)."""
    out = []
    pts = sorted(pts, key=lambda p: p[0])
    for a, b in zip(pts, pts[1:]):
        if len(a) > 2 and a[2] not in (None, "lin") and b[0] - a[0] > step:
            n = max(2, int((b[0] - a[0]) / step))
            out += [a[0] + (b[0] - a[0]) * i / n for i in range(1, n)]
    return out


def vol_expr(c, d, var="t"):
    """ffmpeg volume expression over the clip's local time when it has volume keyframes or fades, else None."""
    pts = (c.get("kf") or {}).get("vol")
    fi, fo = float(c.get("fi") or 0.0), float(c.get("fo") or 0.0)
    if not pts and fi <= 0.01 and fo <= 0.01:
        return None
    ts = {0.0, d}
    if pts:
        ts.update(p[0] for p in pts if 0 <= p[0] <= d)
        ts.update(t for t in seg_samples(pts, 1 / 15.0) if 0 <= t <= d)
    if fi > 0.01:
        ts.update(fi * i / 8 for i in range(9) if fi * i / 8 <= d)
    if fo > 0.01:
        ts.update(d - fo * i / 8 for i in range(9) if d - fo * i / 8 >= 0)
    return _pw([(t, gain_at(c, t, d)) for t in sorted(ts)], var)

# (id, English name) - names go through i18n keys "an_<id>"
ANIM_IN = ["none", "fade", "zoom_in", "zoom_out", "slide_left", "slide_right", "slide_up", "slide_down", "pop",
           "spin", "drop"]
ANIM_OUT = ["none", "fade", "zoom_in", "zoom_out", "slide_left", "slide_right", "slide_up", "slide_down", "pop",
            "spin", "drop"]
ANIM_LOOP = ["none", "pulse", "float", "sway", "shake", "spin", "breathe"]

ADJ_DEF = {"br": 0.0, "ct": 1.0, "sat": 1.0, "temp": 0.0, "vig": 0.0}
LOOKS = [
    ("none", {}),
    ("vivid", {"ct": 1.12, "sat": 1.35}),
    ("cinematic", {"ct": 1.15, "sat": 0.85, "temp": -0.25, "vig": 0.45}),
    ("warm", {"temp": 0.55, "sat": 1.1}),
    ("cool", {"temp": -0.55}),
    ("golden", {"temp": 0.8, "br": 0.04, "sat": 1.15, "vig": 0.25}),
    ("teal", {"temp": -0.4, "ct": 1.1, "sat": 1.2}),
    ("bw", {"sat": 0.0, "ct": 1.15}),
    ("noir", {"sat": 0.0, "ct": 1.35, "br": -0.05, "vig": 0.7}),
    ("vintage", {"sat": 0.7, "temp": 0.45, "ct": 0.9, "br": 0.04, "vig": 0.5}),
    ("faded", {"ct": 0.8, "br": 0.06, "sat": 0.75}),
    ("moody", {"br": -0.08, "ct": 1.2, "sat": 0.8, "vig": 0.6}),
    ("bright", {"br": 0.1, "ct": 1.05, "sat": 1.1}),
    ("dramatic", {"ct": 1.4, "sat": 1.1, "vig": 0.55}),
]
LOOK_BY_ID = dict(LOOKS)


def is_layer(c):
    return bool(c.get("vt"))


def _ease(p):
    p = max(0.0, min(1.0, p))
    return p * p * (3 - 2 * p)


def _back(p):
    """Overshoot ease (pop): 0 -> 1 with a small bounce past 1."""
    p = max(0.0, min(1.0, p))
    k = 1.70158
    q = p - 1
    return 1 + (k + 1) * q * q * q + k * q * q


def tf(c):
    return dict(DEF, **(c.get("tf") or {}))


def base(c, prop, lt):
    """The property at local time lt from the keyframes (eased between them) or the static value."""
    pts = (c.get("kf") or {}).get(prop)
    if pts:
        return interp(pts, lt)
    if prop == "vol":
        return float(c.get("vol", 1.0))
    return tf(c)[prop]


def _apply(kind, p, st, out):
    """One in / out animation at progress p (0 = hidden end, 1 = in place) onto state st."""
    e = _ease(p)
    if kind == "fade":
        st["o"] *= e
    elif kind == "zoom_in":       # grows from small
        st["s"] *= 0.3 + 0.7 * e
        st["o"] *= min(1.0, p * 3)
    elif kind == "zoom_out":      # comes from big
        st["s"] *= 1.8 - 0.8 * e
        st["o"] *= min(1.0, p * 3)
    elif kind == "slide_left":    # comes in from the right, goes out to the left
        st["x"] += (1 - e) * (-1.0 if out else 1.0)
    elif kind == "slide_right":
        st["x"] += (1 - e) * (1.0 if out else -1.0)
    elif kind == "slide_up":      # comes up from below, goes out at the top
        st["y"] += (1 - e) * (-1.0 if out else 1.0)
    elif kind == "slide_down":
        st["y"] += (1 - e) * (1.0 if out else -1.0)
    elif kind == "pop":
        st["s"] *= max(0.0, _back(p))
    elif kind == "spin":
        st["r"] += (1 - e) * (180.0 if out else -180.0)
        st["s"] *= e
    elif kind == "drop":          # falls in from above with a bounce
        st["y"] += (1 - _back(p)) * -0.6
        st["o"] *= min(1.0, p * 4)


def loop_mod(kind, lt, period):
    """Loop animation: (dx, dy, scale factor, extra rotation)."""
    w = 2 * math.pi * lt / max(0.2, period)
    if kind == "pulse":
        return 0.0, 0.0, 1 + 0.06 * math.sin(w), 0.0
    if kind == "breathe":
        return 0.0, 0.0, 1 + 0.03 * math.sin(w), 0.0
    if kind == "float":
        return 0.0, 0.025 * math.sin(w), 1.0, 0.0
    if kind == "sway":
        return 0.0, 0.0, 1.0, 4.0 * math.sin(w)
    if kind == "shake":
        return 0.008 * math.sin(w * 7.3), 0.008 * math.sin(w * 5.1 + 1), 1.0, 0.0
    if kind == "spin":
        return 0.0, 0.0, 1.0, 360.0 * lt / max(0.2, period)
    return 0.0, 0.0, 1.0, 0.0


def inout(c, lt, d, st):
    a = c.get("anim") or {}
    if a.get("in", "none") != "none":
        din = max(0.05, min(float(a.get("in_d", 0.5)), d))
        if lt < din:
            _apply(a["in"], lt / din, st, False)
    if a.get("out", "none") != "none":
        dout = max(0.05, min(float(a.get("out_d", 0.5)), d))
        if lt > d - dout:
            _apply(a["out"], (d - lt) / dout, st, True)
    return st


def state(c, lt, d):
    """Everything the player needs to draw the clip at local time lt (seconds from its start; d = its length)."""
    t = tf(c)
    st = {p: base(c, p, lt) for p in KF_PROPS}
    st["o"] = base(c, "o", lt)
    inout(c, lt, d, st)
    a = c.get("anim") or {}
    if a.get("loop", "none") != "none":
        dx, dy, sk, dr = loop_mod(a["loop"], lt, float(a.get("loop_p", 1.0)))
        st["x"] += dx
        st["y"] += dy
        st["s"] *= sk
        st["r"] += dr
    st["fh"], st["fv"] = bool(t.get("fh")), bool(t.get("fv"))
    return st


def is_moving(c):
    a = c.get("anim") or {}
    t = tf(c)
    return bool(any((c.get("kf") or {}).get(p) for p in KF_PROPS) or
                any(a.get(k, "none") != "none" for k in ("in", "out", "loop"))
                or any(abs(t[p] - DEF[p]) > 1e-4 for p in KF_PROPS) or t.get("fh") or t.get("fv"))


def main_moving(c):
    """A main-track (V1) clip with its own position / scale / rotation (camera moves, angles, Ken Burns)."""
    if any((c.get("kf") or {}).get(p) for p in KF_PROPS):
        return True
    t = c.get("tf") or {}
    return any(abs(float(t.get(p, DEF[p])) - DEF[p]) > 1e-4 for p in KF_PROPS)


def main_state(c, lt):
    """{"x", "y", "s", "r"} of a main-track clip at local time lt, or None when it doesn't move."""
    if not main_moving(c):
        return None
    return {p: float(base(c, p, lt)) for p in KF_PROPS}


def main_filters(c, d, W, H, fps):
    """ffmpeg filters that move / scale / turn a main-track clip's W x H picture the way the player draws it."""
    kf = {k: v for k, v in (c.get("kf") or {}).items() if k in KF_PROPS}
    t = {k: v for k, v in (c.get("tf") or {}).items() if k in KF_PROPS}
    m = dict(c, kf=kf, tf=t, anim={})
    return [f for f in layer_filters(m, d, W, H, fps, W, H) if f.startswith(("pad=", "perspective=", "crop="))]


# ------------------------------------------------------------------ keyframe editing
def set_value(c, prop, lt, v):
    """Changing a property: a keyframe at lt when the property already has keyframes, else the static value."""
    kf = c.setdefault("kf", {})
    if prop in kf and kf[prop]:
        for p in kf[prop]:
            if abs(p[0] - lt) < 0.02:
                p[1] = v
                return
        kf[prop].append([round(lt, 3), v])
        kf[prop].sort()
    else:
        if prop == "vol":
            c["vol"] = v
        else:
            c.setdefault("tf", {})[prop] = v
        if not kf:
            c.pop("kf", None)


def has_key(c, prop, lt):
    return any(abs(p[0] - lt) < 0.02 for p in (c.get("kf") or {}).get(prop, []))


def toggle_key(c, prop, lt):
    """The ◆ button: adds a keyframe with the value shown now, or removes the one at lt."""
    kf = c.setdefault("kf", {})
    pts = kf.setdefault(prop, [])
    for p in pts:
        if abs(p[0] - lt) < 0.02:
            v = base(c, prop, lt)
            pts.remove(p)
            if not pts:
                kf.pop(prop)
                if prop == "vol":
                    c["vol"] = v
                else:
                    c.setdefault("tf", {})[prop] = v
            if not kf:
                c.pop("kf", None)
            return False
    pts.append([round(lt, 3), base(c, prop, lt)])
    pts.sort()
    return True


def key_times(c):
    return sorted({p[0] for pts in (c.get("kf") or {}).values() for p in pts})


def clip_keys(c, a, b):
    """After a trim / split: keyframes shifted so they stay on the same picture (a = new in offset)."""
    kf = c.get("kf")
    if not kf:
        return
    for k in list(kf):
        pts = sorted(kf[k], key=lambda p: p[0])
        new = [[round(p[0] - a, 3)] + list(p[1:]) for p in pts if -0.001 <= p[0] - a <= b - a + 0.001]
        if new:  # keys cut off: one at the new edge keeps the curve's value there
            if any(p[0] < a - 0.001 for p in pts) and new[0][0] > 0.001:
                new.insert(0, [0.0, round(interp(pts, a), 4)])
            if any(p[0] > b + 0.001 for p in pts) and new[-1][0] < b - a - 0.001:
                new.append([round(b - a, 3), round(interp(pts, b), 4)])
        kf[k] = new or [[0.0, base(dict(c, kf={k: kf[k]}), k, a)]]


# ------------------------------------------------------------------ ffmpeg
def _num(v):
    return ("%.5f" % v).rstrip("0").rstrip(".") if abs(v) > 1e-9 else "0"


def _pw(pts, var="T"):
    """Piecewise-linear ffmpeg expression of var through points [(t, v)]."""
    pts = sorted(pts)
    # drop points that lie on the line between their neighbours (shorter expressions)
    keep = [pts[0]]
    for i in range(1, len(pts) - 1):
        (t0, v0), (t1, v1), (t2, v2) = keep[-1], pts[i], pts[i + 1]
        if t2 - t0 > 1e-6 and abs(v0 + (v2 - v0) * (t1 - t0) / (t2 - t0) - v1) < 1e-4:
            continue
        keep.append(pts[i])
    if len(pts) > 1:
        keep.append(pts[-1])
    if all(abs(v - keep[0][1]) < 1e-6 for _, v in keep):
        return _num(keep[0][1])
    expr = _num(keep[-1][1])
    for (t0, v0), (t1, v1) in reversed(list(zip(keep, keep[1:]))):
        seg = "%s+%s*(%s-%s)" % (_num(v0), _num((v1 - v0) / max(1e-6, t1 - t0)), var, _num(t0))
        expr = "if(lt(%s,%s),%s,%s)" % (var, _num(t1), seg, expr)
    return "if(lt(%s,%s),%s,%s)" % (var, _num(keep[0][0]), _num(keep[0][1]), expr)


def _sample_times(c, d, fps):
    ts = {0.0, d}
    ts.update(t for t in key_times(c) if 0 <= t <= d)
    for pts in (c.get("kf") or {}).values():  # eased segments: 8..12 control points keeps curves smooth & FFmpeg fast
        pts_s = sorted(pts, key=lambda p: p[0])
        for a_, b_ in zip(pts_s, pts_s[1:]):
            if len(a_) > 2 and a_[2] not in (None, "lin") and b_[0] - a_[0] > 0.15:
                n = min(10, max(3, int((b_[0] - a_[0]) * 3)))
                ts.update(a_[0] + (b_[0] - a_[0]) * i / n for i in range(1, n))
    a = c.get("anim") or {}
    for k, dk, at_end in (("in", "in_d", False), ("out", "out_d", True)):
        if a.get(k, "none") not in ("none", "fade"):
            dd = max(0.05, min(float(a.get(dk, 0.5)), d))
            t0 = d - dd if at_end else 0.0
            n = min(10, max(3, int(dd * 8)))
            ts.update(t0 + dd * i / n for i in range(n + 1))
    return sorted(ts)


def _loop_expr(kind, period, var="T"):
    w = "2*PI*%s/%s" % (var, _num(max(0.2, period)))
    return {
        "pulse": ("0", "0", "(1+0.06*sin(%s))" % w, "0"),
        "breathe": ("0", "0", "(1+0.03*sin(%s))" % w, "0"),
        "float": ("0", "0.025*sin(%s)" % w, "1", "0"),
        "sway": ("0", "0", "1", "4*sin(%s)" % w),
        "shake": ("0.008*sin(%s*7.3)" % w, "0.008*sin(%s*5.1+1)" % w, "1", "0"),
        "spin": ("0", "0", "1", "360*%s/%s" % (var, _num(max(0.2, period)))),
    }.get(kind, ("0", "0", "1", "0"))


def static_place(c, d, W, H, fps, w0, h0):
    """Fast export path for a video-track clip that is placed but doesn't move (no keyframes, no loop, no slide /
    zoom in-out; turned by a fixed angle is fine): instead of warping a full W x H transparent canvas with `perspective` and overlaying
    the whole canvas (the slowest part of a picture-in-picture export), scale the clip to its final size and overlay
    it at its spot. Same picture (to the half pixel), a fraction of the work.
    Returns (filters after the clip is w0 x h0 and yuva, x, y, final w, final h), or None when it moves."""
    a = c.get("anim") or {}
    if (any((c.get("kf") or {}).get(p) for p in KF_PROPS) or a.get("loop", "none") != "none"
            or any(a.get(k, "none") not in ("none", "fade") for k in ("in", "out"))):
        return None
    t = tf(c)
    s = float(t["s"])
    r = float(t["r"])
    if s <= 1e-3:
        return None
    ws, hs = max(2, int(round(w0 * s / 2)) * 2), max(2, int(round(h0 * s / 2)) * 2)
    out = ["scale=%d:%d:flags=bicubic" % (ws, hs)] if (ws, hs) != (w0, h0) else []
    if t.get("fh"):
        out.append("hflip")
    if t.get("fv"):
        out.append("vflip")
    lf = layer_filters(c, d, W, H, fps, w0, h0)
    k = next((i for i, f in enumerate(lf) if f.startswith("crop=")), None)
    if k is None:
        return None
    out += lf[k + 1:]
    cx, cy = W / 2.0 + float(t["x"]) * W, H / 2.0 + float(t["y"]) * H
    if abs(r) > 1e-3:
        # turned: rotate the small picture (clockwise for a positive angle, as the player and perspective do)
        a = r * math.pi / 180.0
        ow = abs(ws * math.cos(a)) + abs(hs * math.sin(a))
        oh = abs(ws * math.sin(a)) + abs(hs * math.cos(a))
        ow, oh = int(math.ceil(ow / 2)) * 2, int(math.ceil(oh / 2)) * 2
        out.append("rotate=a=%s:ow=%d:oh=%d:c=none" % (_num(a), ow, oh))
        return out, int(round(cx - ow / 2.0)), int(round(cy - oh / 2.0)), ws, hs
    return out, int(round(cx - ws / 2.0)), int(round(cy - hs / 2.0)), ws, hs


def layer_filters(c, d, W, H, fps, w0, h0):
    """ffmpeg filters (after the clip is scaled to w0 x h0 and is yuva) that place it on a W x H transparent
    canvas with its position, scale, rotation and flips over time, then its opacity and fades.
    Returns a list of filter strings; the result overlays at 0:0."""
    a = c.get("anim") or {}
    t = tf(c)
    ts = _sample_times(c, d, fps)
    sts = [(x, state(dict(c, anim=dict(a, loop="none")), x, d)) for x in ts]
    ex = {p: _pw([(x, st[p]) for x, st in sts]) for p in ("x", "y", "s", "r")}
    if a.get("loop", "none") != "none":
        lx, ly, ls, lr = _loop_expr(a["loop"], float(a.get("loop_p", 1.0)))
        ex["x"] = "(%s)+%s" % (ex["x"], lx)
        ex["y"] = "(%s)+%s" % (ex["y"], ly)
        ex["s"] = "(%s)*%s" % (ex["s"], ls)
        ex["r"] = "(%s)+%s" % (ex["r"], lr)
    m = 2
    Wp, Hp = W + 2 * m, H + 2 * m
    cx, cy = Wp / 2.0, Hp / 2.0
    fx = -1 if t.get("fh") else 1
    fy = -1 if t.get("fv") else 1
    tv = "(on/%s)" % _num(fps)
    pre_x = "st(0,%s);st(1,(%s)*PI/180);st(2,%s);" % (ex["s"], ex["r"], ex["x"])
    pre_y = "st(0,%s);st(1,(%s)*PI/180);st(2,%s);" % (ex["s"], ex["r"], ex["y"])
    pre_x, pre_y = pre_x.replace("T", tv), pre_y.replace("T", tv)
    corners = [(0, 0), (Wp, 0), (0, Hp), (Wp, Hp)]
    opts = []
    for k, (px, py) in enumerate(corners):
        dx, dy = (px - cx) * fx, (py - cy) * fy
        xe = "%s%s+ld(2)*%d+ld(0)*(%s*cos(ld(1))-(%s)*sin(ld(1)))" % (pre_x, _num(cx), W, _num(dx), _num(dy))
        ye = "%s%s+ld(2)*%d+ld(0)*(%s*sin(ld(1))+(%s)*cos(ld(1)))" % (pre_y, _num(cy), H, _num(dx), _num(dy))
        opts.append("x%d='%s':y%d='%s'" % (k, xe, k, ye))
    out = ["pad=%d:%d:%d:%d:color=black@0" % (Wp, Hp, (Wp - w0) // 2, (Hp - h0) // 2)]
    still = not (any((c.get("kf") or {}).get(p) for p in KF_PROPS) or a.get("loop", "none") != "none" or
                 any(a.get(k, "none") not in ("none", "fade") for k in ("in", "out")))
    out.append("perspective=%s:sense=destination:interpolation=linear:eval=%s" % (":".join(opts), "init" if still else "frame"))
    out.append("crop=%d:%d:%d:%d" % (W, H, m, m))
    okf = (c.get("kf") or {}).get("o")
    o = float(t["o"])
    if okf:
        # Fast SIMD path: replace ultra-slow per-pixel `geq` with native `fade=alpha=1` whenever opacity is a fade-in/out!
        op_pts = sorted(okf, key=lambda p: p[0])
        is_simple_fade_in = (
            len(op_pts) >= 2
            and float(op_pts[0][1]) <= 0.05
            and float(op_pts[1][1]) >= 0.95
            and all(float(p[1]) >= 0.95 for p in op_pts[1:])
        )
        is_simple_fade_out = (
            len(op_pts) >= 2
            and float(op_pts[-1][1]) <= 0.05
            and float(op_pts[-2][1]) >= 0.95
            and all(float(p[1]) >= 0.95 for p in op_pts[:-1])
        )
        if is_simple_fade_in:
            st0 = max(0.0, float(op_pts[0][0]))
            fd = max(0.05, float(op_pts[1][0]) - st0)
            out.append("fade=t=in:st=%s:d=%s:alpha=1" % (_num(st0), _num(fd)))
        elif is_simple_fade_out:
            st0 = max(0.0, float(op_pts[-2][0]))
            fd = max(0.05, float(op_pts[-1][0]) - st0)
            out.append("fade=t=out:st=%s:d=%s:alpha=1" % (_num(st0), _num(fd)))
        else:
            avg_o = sum(float(p[1]) for p in op_pts) / float(len(op_pts))
            if avg_o < 0.999:
                out.append("colorchannelmixer=aa=%s" % _num(max(0.0, min(1.0, avg_o))))
    elif o < 0.999:
        out.append("colorchannelmixer=aa=%s" % _num(max(0.0, o)))
    if a.get("in") == "fade":
        out.append("fade=t=in:st=0:d=%s:alpha=1" % _num(max(0.05, min(float(a.get("in_d", 0.5)), d))))
    if a.get("out") == "fade":
        dd = max(0.05, min(float(a.get("out_d", 0.5)), d))
        out.append("fade=t=out:st=%s:d=%s:alpha=1" % (_num(d - dd), _num(dd)))
    return out


# ------------------------------------------------------------------ colour (adjust + looks)
def adj(c):
    """The clip's colour settings: its look's values, then its own sliders on top."""
    a = c.get("adj") or {}
    out = dict(ADJ_DEF)
    lk = a.get("look") or "none"
    out.update(LOOK_BY_ID.get(lk if isinstance(lk, str) else "none", {}))
    for k in ADJ_DEF:
        if k in a:
            out[k] = a[k]
    return out


def adj_active(c):
    v = adj(c)
    return bool(c.get("enh")) or bool((c.get("adj") or {}).get("lut")) or any(
        abs(v[k] - ADJ_DEF[k]) > 1e-3 for k in ADJ_DEF)


ENHANCE = "hqdn3d=1.5:1.5:4:4,unsharp=5:5:0.7:5:5:0.0"  # Enhance visual: clean the noise, then crisper detail


def _enh(c, v):
    """Enhance visual also lifts contrast and colour a little."""
    if c.get("enh"):
        v = dict(v, ct=v["ct"] * 1.04, sat=v["sat"] * 1.08)
    return v


def adj_filter(c):
    """ffmpeg filters for the clip's colour (empty when nothing is changed)."""
    if not adj_active(c):
        return ""
    v = _enh(c, adj(c))
    f = [ENHANCE] if c.get("enh") else []
    lut_p = (c.get("adj") or {}).get("lut")
    if lut_p and os.path.isfile(lut_p):
        f.append("lut3d='%s'" % lut_p.replace("\\", "/").replace(":", "\\:"))
    if abs(v["br"]) > 1e-3 or abs(v["ct"] - 1) > 1e-3 or abs(v["sat"] - 1) > 1e-3:
        f.append("eq=brightness=%s:contrast=%s:saturation=%s" % (_num(v["br"] * 0.3), _num(v["ct"]), _num(v["sat"])))
    if abs(v["temp"]) > 1e-3:
        k = v["temp"] * 0.12
        f.append("colorchannelmixer=rr=%s:gg=%s:bb=%s" % (_num(1 + k), _num(1 + k * 0.25), _num(1 - k)))
    if v["vig"] > 1e-3:
        f.append("vignette=angle=%s" % _num(0.15 + 0.6 * v["vig"]))
    return ",".join(f)


_VIG_MASKS = {}


def _adj_matrix(v):
    """adjust_image's colour maths folded into one 3x3 matrix + offset (B, G, R in -> B, G, R out): BT.601
    limited-range RGB->YUV (as ffmpeg's yuv420p), eq (contrast / brightness on Y, saturation on U/V), back to RGB,
    then the temperature channel gains. Same result as the step-by-step version, in 3 passes instead of ~30."""
    import numpy as np
    A = np.array([[0.257, 0.504, 0.098], [-0.148, -0.291, 0.439], [0.439, -0.368, -0.071]])
    c = np.array([16.0, 128.0, 128.0])
    if abs(v["br"]) > 1e-3 or abs(v["ct"] - 1) > 1e-3 or abs(v["sat"] - 1) > 1e-3:
        S = np.diag([v["ct"], v["sat"], v["sat"]])
        A = S @ A
        c = S @ (c - 128.0) + 128.0
        c[0] += v["br"] * 0.3 * 255
    c = c - np.array([16.0, 128.0, 128.0])
    B = np.array([[1.164, 0.0, 1.596], [1.164, -0.392, -0.813], [1.164, 2.017, 0.0]])
    A, c = B @ A, B @ c
    if abs(v["temp"]) > 1e-3:
        k = v["temp"] * 0.12
        D = np.diag([1 + k, 1 + k * 0.25, 1 - k])
        A, c = D @ A, D @ c
    return A[::-1, ::-1].astype(np.float32), c[::-1].astype(np.float32)


def _vig_mask(w, h, ang):
    """ffmpeg vignette: cos(angle * distance)^4, cached per size (it was rebuilt for every frame)."""
    import numpy as np
    key = (w, h, round(ang, 4))
    m = _VIG_MASKS.get(key)
    if m is None:
        yy = (np.arange(h, dtype=np.float32) - h / 2)[:, None]
        xx = (np.arange(w, dtype=np.float32) - w / 2)[None, :]
        dist = np.sqrt(xx * xx + yy * yy) / math.hypot(w / 2, h / 2)
        m = (np.cos(np.clip(dist * ang, 0, math.pi / 2)) ** 4).astype(np.float32)
        if len(_VIG_MASKS) > 12:
            _VIG_MASKS.clear()
        _VIG_MASKS[key] = m
    return m


def adjust_image(img, c):
    """The player's copy of adj_filter on a QImage (numpy; same maths as ffmpeg's eq / colorchannelmixer /
    vignette, close enough to judge the look). Thread-safe: the player runs it on its worker threads."""
    if not adj_active(c) or img is None or img.isNull():
        return img
    import numpy as np
    from PySide6.QtGui import QImage
    v = _enh(c, adj(c))
    im = img.convertToFormat(QImage.Format_RGB32)
    w, h = im.width(), im.height()
    buf = np.frombuffer(im.constBits(), np.uint8, count=im.sizeInBytes()).reshape(h, im.bytesPerLine() // 4, 4)[:, :w]
    A, off = _adj_matrix(v)
    ch = [buf[..., i].astype(np.float32) for i in range(3)]
    vig = _vig_mask(w, h, 0.15 + 0.6 * v["vig"]) if v["vig"] > 1e-3 else None
    out = np.empty((h, w, 4), np.uint8)
    tmp = np.empty((h, w), np.float32)
    for i in range(3):
        o = ch[0] * A[i, 0]
        np.multiply(ch[1], A[i, 1], out=tmp)
        o += tmp
        np.multiply(ch[2], A[i, 2], out=tmp)
        o += tmp
        o += off[i]
        if vig is not None:
            o *= vig
        np.clip(o, 0, 255, out=o)
        out[..., i] = o
    out[..., 3] = 255
    lut_p = (c.get("adj") or {}).get("lut")
    if lut_p and os.path.isfile(lut_p):
        lut_data = _load_cube(lut_p)
        if lut_data is not None:
            n_sz, tbl = lut_data
            idx_r = np.clip((out[..., 2] / 255.0 * (n_sz - 1)).round().astype(np.int32), 0, n_sz - 1)
            idx_g = np.clip((out[..., 1] / 255.0 * (n_sz - 1)).round().astype(np.int32), 0, n_sz - 1)
            idx_b = np.clip((out[..., 0] / 255.0 * (n_sz - 1)).round().astype(np.int32), 0, n_sz - 1)
            rgb = tbl[idx_b * n_sz * n_sz + idx_g * n_sz + idx_r]
            out[..., 2] = np.clip(rgb[..., 0] * 255.0, 0, 255).astype(np.uint8)
            out[..., 1] = np.clip(rgb[..., 1] * 255.0, 0, 255).astype(np.uint8)
            out[..., 0] = np.clip(rgb[..., 2] * 255.0, 0, 255).astype(np.uint8)
    res = QImage(out.data, w, h, w * 4, QImage.Format_RGB32).copy()
    return res


_CUBE_CACHE = {}


def _load_cube(path):
    """Parse a standard .cube 3D LUT file (cached)."""
    if path in _CUBE_CACHE:
        return _CUBE_CACHE[path]
    import numpy as np
    size = 0
    rows = []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                s = line.strip()
                if not s or s.startswith("#") or s.startswith("TITLE") or s.startswith("DOMAIN"):
                    continue
                if s.startswith("LUT_3D_SIZE"):
                    size = int(s.split()[1])
                    continue
                parts = s.split()
                if len(parts) == 3:
                    rows.append((float(parts[0]), float(parts[1]), float(parts[2])))
        if size >= 2 and len(rows) == size ** 3:
            res = (size, np.array(rows, dtype=np.float32))
            _CUBE_CACHE[path] = res
            return res
    except Exception:
        pass
    _CUBE_CACHE[path] = None
    return None
