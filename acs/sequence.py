"""The edit: a main track of clips played one after another (video + its own audio, linked, like CapCut's main
track) and an extra audio track (voice-over / music) placed at any time.

clip  = {"id", "src", "in", "out", "vol", "info"}            main track, back to back
aclip = {"id", "src", "in", "out", "start", "vol", "info"}   audio track, free position
vol: 0..2 (1 = as recorded). Times in seconds; "in"/"out" are times in the source file.
Main-track clips may also have: speed (0.25..4), zoom ("in" / "out" slow push), trans ("fade" from black /
"flash" from white at the clip's start), bgrm (background removal: see bgremove.py),
punch [[src_s, src_e], ...] + punch_z (auto zoom: a quick punch-in on key words, kept in SOURCE time so cuts,
trims and speed changes keep each punch on its word)."""
import copy
import itertools
import os
import subprocess

_ids = itertools.count(1)


def new_id():
    return "c%d_%d" % (os.getpid() % 1000, next(_ids))


def make_clip(src, info):
    i = new_id()
    return {"id": i, "root": i, "src": src, "in": 0.0, "out": float(info["duration"]), "vol": 1.0, "info": info}


def make_blank(d):
    """An empty stretch of the main track (magnet off: a gap between clips, CapCut-like) - black and silent."""
    i = new_id()
    d = max(0.02, float(d))
    return {"id": i, "root": i, "blank": True, "src": "", "in": 0.0, "out": d, "vol": 1.0,
            "info": {"duration": d, "has_video": False, "has_audio": False, "blank": True}}


def is_blank(c):
    return bool(c.get("blank"))


def is_dark(c):
    """Nothing shows / plays there: a gap, or a clip switched off (Deactivate clip)."""
    return bool(c.get("blank") or c.get("off"))


def real(clips):
    return [c for c in clips if not c.get("blank")]


def tidy(clips, aclips=(), magnet=True):
    """The main track after an edit, in place: gaps merged, none at the end, none at all with the magnet on;
    only a short empty stretch is left when every clip went up onto the video tracks (the main track can be empty)."""
    out = []
    for c in clips:
        if c.get("blank"):
            if magnet or c["out"] - c["in"] < 0.02:
                continue
            if out and out[-1].get("blank"):
                out[-1]["out"] += c["out"] - c["in"]
                out[-1]["info"]["duration"] = out[-1]["out"]
                continue
        out.append(c)
    while out and out[-1].get("blank"):
        out.pop()
    clips[:] = out
    return clips


def video_track_gaps(clips, aclips, vt=0):
    """Return list of (gap_start, gap_dur) on main track (vt=0) or overlay video track (vt>=1)."""
    gaps = []
    if vt == 0:
        t = 0.0
        for c in clips:
            d = dur(c)
            if c.get("blank") and d > 0.02:
                gaps.append((t, d))
            t += d
        return gaps
    items = sorted((a for a in aclips if int(a.get("vt") or 0) == vt), key=lambda x: x["start"])
    cur = 0.0
    for a in items:
        if a["start"] - cur > 0.02:
            gaps.append((cur, a["start"] - cur))
        cur = max(cur, a["start"] + dur(a))
    return gaps


def close_video_track_gaps(clips, aclips, vt=0):
    """Close all empty gaps on main track (vt=0) or overlay video track (vt>=1) without touching audio/captions."""
    if vt == 0:
        had = any(c.get("blank") and dur(c) > 0.02 for c in clips)
        tidy(clips, aclips, True)
        return had
    items = sorted((a for a in aclips if int(a.get("vt") or 0) == vt), key=lambda x: x["start"])
    if not items:
        return False
    changed = False
    cur = 0.0
    for a in items:
        if a["start"] - cur > 0.02:
            a["start"] = round(cur, 4)
            changed = True
        cur = a["start"] + dur(a)
    return changed


def ripple_close_after(aclips, vt, cut_start, cut_dur):
    """Shift clips on overlay video track vt after cut_start left by cut_dur without overlapping earlier clips."""
    items = sorted((a for a in aclips if int(a.get("vt") or 0) == vt), key=lambda x: x["start"])
    prev_end = 0.0
    moved = False
    for a in items:
        if a["start"] >= cut_start - 0.01:
            ns = max(prev_end, round(a["start"] - cut_dur, 4))
            if abs(ns - a["start"]) > 1e-4:
                a["start"] = ns
                moved = True
        prev_end = max(prev_end, a["start"] + dur(a))
    return moved


def place(clips, c, t0):
    """Magnet off: put clip c on the main track starting at t0 (a gap before it when needed). False when it would
    cover another clip there."""
    d = dur(c)
    t, spans = 0.0, []
    for x in clips:
        if x is not c and not x.get("blank"):
            spans.append((t, t + dur(x), x))
        t += dur(x)
    if any(a < t0 + d - 0.02 and t0 < b - 0.02 for a, b, _ in spans):
        return False
    spans.append((t0, t0 + d, c))
    spans.sort(key=lambda s: s[0])
    out, t = [], 0.0
    for a, b, x in spans:
        if a - t > 0.02:
            out.append(make_blank(a - t))
        out.append(x)
        t = max(t, b)
    clips[:] = out
    return True


IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
IMAGE_LEN = 5.0


def is_image(path):
    return os.path.splitext(path)[1].lower() in IMAGE_EXT


def make_aclip(src, info, start=0.0, vt=0):
    """An audio-track clip, or with vt >= 1 a clip on video track vt (above the main track, drawn over it)."""
    out = IMAGE_LEN if info.get("image") else float(info["duration"])
    a = {"id": new_id(), "src": src, "in": 0.0, "out": out, "start": float(start), "vol": 1.0, "info": info}
    if vt:
        a["vt"] = int(vt)
    return a


def vtracks(aclips):
    """The video tracks in use, bottom to top (1 = right above the main track)."""
    return sorted({int(a["vt"]) for a in aclips if a.get("vt")})


def compact_tracks(aclips):
    """Track numbers 1, 2, 3 ... without gaps (a track left empty after a drag goes away)."""
    m = {t: k + 1 for k, t in enumerate(vtracks(aclips))}
    for a in aclips:
        if a.get("vt"):
            a["vt"] = m[int(a["vt"])]


def vt_at(aclips, t):
    """Video-track clips shown at time t, bottom track first."""
    return sorted((a for a in aclips if a.get("vt") and not a.get("off") and a["start"] <= t < a["start"] + dur(a)),
                  key=lambda a: a["vt"])


def speed(c):
    return float(c.get("speed") or 1.0)


# --------------------------------------------------------------------------- picture transform (crop / rotate / mirror)
def crop_of(c):
    """The clip's crop box [x, y, w, h] as fractions of the source picture, or None."""
    cr = c.get("crop")
    if not cr or len(cr) != 4:
        return None
    x, y, w, h = (float(v) for v in cr)
    if w >= 0.999 and h >= 0.999:
        return None
    return [max(0.0, x), max(0.0, y), max(0.02, min(1.0, w)), max(0.02, min(1.0, h))]


def rot_of(c):
    return int(c.get("rot") or 0) % 360


def src_tf(c):
    """ffmpeg filters (ending in a comma, or "") for the clip's own crop (or auto reframe: a crop box that follows
    the subject over time), then rotation (90° steps), then mirror - applied first, on the source picture."""
    out = []
    rf = reframe_of(c)
    cr = crop_of(c)
    if rf:
        from . import motion as M
        var = "(t+%.4f)" % float(c.get("in", 0.0))  # the input starts at the clip's in point
        xs = M._pw([(p[0], p[1]) for p in rf["pts"]], var)
        ys = M._pw([(p[0], p[2]) for p in rf["pts"]], var)
        out.append("crop=w=trunc(iw*%.5f/2)*2:h=trunc(ih*%.5f/2)*2:x='iw*(%s)':y='ih*(%s)'"
                   % (rf["w"], rf["h"], xs, ys))
    elif cr:
        x, y, w, h = cr
        out.append("crop=trunc(iw*%.5f/2)*2:trunc(ih*%.5f/2)*2:iw*%.5f:ih*%.5f" % (w, h, x, y))
    r = rot_of(c)
    if r == 90:
        out.append("transpose=1")
    elif r == 180:
        out.append("hflip,vflip")
    elif r == 270:
        out.append("transpose=2")
    if c.get("fh"):
        out.append("hflip")
    return ",".join(out) + "," if out else ""


def reframe_of(c):
    """Auto reframe: {"w", "h" (box size, fractions), "pts": [[src_t, x, y], ...]} or None."""
    rf = c.get("reframe")
    return rf if rf and rf.get("pts") and rf.get("w") and rf.get("h") else None


def reframe_at(c, src_t):
    """The reframe box [x, y, w, h] at a source time (straight lines between the tracked points)."""
    rf = reframe_of(c)
    if not rf:
        return None
    from . import motion as M
    pts = rf["pts"]
    return [M.interp([[p[0], p[1]] for p in pts], src_t), M.interp([[p[0], p[2]] for p in pts], src_t), rf["w"], rf["h"]]


def tf_size(c, w, h):
    """The picture size after the clip's crop (or reframe) and rotation."""
    rf = reframe_of(c)
    cr = [0, 0, rf["w"], rf["h"]] if rf else crop_of(c)
    if cr:
        w, h = w * cr[2], h * cr[3]
    if rot_of(c) in (90, 270):
        w, h = h, w
    return max(2, int(round(w))), max(2, int(round(h)))


def dur(c):
    """Time the clip takes on the timeline (source length / speed)."""
    return max(0.0, (c["out"] - c["in"]) / speed(c))


def to_src(c, local):
    return c["in"] + local * speed(c)


def to_local(c, src_t):
    return (src_t - c["in"]) / speed(c)


def starts(clips):
    out, t = [], 0.0
    for c in clips:
        out.append(t)
        t += dur(c)
    return out


def total(clips, aclips=()):
    t = sum(dur(c) for c in clips)
    for a in aclips:
        t = max(t, a["start"] + dur(a))
    return t


def main_total(clips):
    return sum(dur(c) for c in clips)


def video_total(clips, aclips=()):
    """How long the video is: the main track, or longer when a video-track clip goes past its end (black under it
    there). Sound clips never make the video longer when real main clips exist; for audio-only / overlay-only
    timelines with no real main clips, return the full timeline extent."""
    if not real(clips) and aclips:
        return total(clips, aclips)
    t = main_total(clips)
    for a in aclips:
        if a.get("vt"):
            t = max(t, a["start"] + dur(a))
    return t


def locate(clips, t):
    """Timeline time -> (clip index, time in that clip's source). Past the end: the last clip's out point."""
    if not clips:
        return -1, 0.0
    acc = 0.0
    for i, c in enumerate(clips):
        d = dur(c)
        if t < acc + d - 1e-6:
            return i, to_src(c, max(0.0, t - acc))
        acc += d
    return len(clips) - 1, clips[-1]["out"]


def is_simple(clips, aclips):
    """One untouched clip and no extra audio: the edit is just the file (old behaviour, fastest paths)."""
    if len(clips) != 1 or aclips:
        return False
    c = clips[0]
    return (
        not c.get("off")
        and c["in"] <= 1e-3
        and abs(c["out"] - c["info"]["duration"]) <= 1e-2
        and abs(c["vol"] - 1.0) < 1e-3
        and abs(speed(c) - 1.0) < 1e-3
    )


def split(clips, t, min_len=0.05):
    """Cut the clip under t in two. Returns the index of the right piece or -1."""
    i, st = locate(clips, t)
    if i < 0:
        return -1
    c = clips[i]
    if st - c["in"] < min_len * speed(c) or c["out"] - st < min_len * speed(c):
        return -1
    right = dict(c, id=new_id(), **{"in": st})
    right.pop("trans", None)  # the cut itself has no transition
    right.pop("trans_d", None)
    cut, d0 = (st - c["in"]) / speed(c), dur(c)
    if c.get("kf"):  # keyframes stay on their pictures
        import copy as _cp
        from . import motion as M
        right["kf"] = _cp.deepcopy(c["kf"])
        M.clip_keys(right, cut, d0)
        M.clip_keys(c, 0.0, cut)
    if c.get("fo"):  # the fade out goes with the right piece, the fade in stays left
        c.pop("fo")
    right.pop("fi", None)
    c["out"] = st
    clips.insert(i + 1, right)
    return i + 1


def split_audio(aclips, t, min_len=0.05):
    for i, a in enumerate(aclips):
        if a["start"] + min_len < t < a["start"] + dur(a) - min_len:
            return split_audio_at(aclips, i, t, min_len)
    return -1


def split_audio_at(aclips, i, t, min_len=0.05):
    """Cut layer / sound clip i at timeline time t. Returns the index of the right piece or -1."""
    a = aclips[i]
    if not (a["start"] + min_len < t < a["start"] + dur(a) - min_len):
        return -1
    import copy
    from . import motion as M
    st = a["in"] + (t - a["start"]) * speed(a)
    cut, d0 = t - a["start"], dur(a)
    right = copy.deepcopy(dict(a, id=new_id(), start=t, **{"in": st}))
    right.pop("trans", None)
    right.pop("trans_d", None)
    a["out"] = st
    a.pop("fo", None)
    right.pop("fi", None)
    if a.get("kf"):  # keyframes stay on their pictures
        M.clip_keys(right, cut, d0)
        M.clip_keys(a, 0.0, cut)
    if a.get("anim"):  # the in-animation stays on the left part, the out-animation goes right
        a["anim"] = dict(a["anim"], out="none")
        right["anim"] = dict(right["anim"], **{"in": "none"})
    aclips.insert(i + 1, right)
    return i + 1


# --------------------------------------------------------------------------- captions follow the edit
def remap_captions(old, new, caps):
    """After any change of the main track, every caption moves with the picture it was on: found by its source file
    + source time in the new edit. Captions whose picture was cut out are dropped."""
    if not caps:
        return caps
    o_st = starts(old)
    n_st = starts(new)
    out = []
    for cap in caps:
        mid = (cap["s"] + cap["e"]) / 2
        i, src_t = locate(old, mid)
        if i < 0 or mid > main_total(old) + 0.5:
            out.append(cap)
            continue
        oc = old[i]
        target = None
        for j, nc in enumerate(new):  # same piece first, then any piece of the same file showing that moment
            if nc["id"] == oc["id"] and nc["in"] - 1e-6 <= src_t <= nc["out"] + 1e-6:
                target = j
                break
        if target is None:
            for j, nc in enumerate(new):
                if nc.get("root", nc["id"]) == oc.get("root", oc["id"]) and nc["in"] - 1e-6 <= src_t <= nc["out"] + 1e-6:
                    target = j
                    break
        if target is None:
            continue
        nc = new[target]
        # timeline -> source (old clip, its speed) -> timeline (new clip, its speed)
        ost = o_st[i]

        def mp(x):
            sx = to_src(oc, x - ost)
            return n_st[target] + to_local(nc, sx)
        lo, hi = n_st[target], n_st[target] + dur(nc)
        c = copy.deepcopy(cap)
        c["s"], c["e"] = max(lo, mp(c["s"])), min(hi, mp(c["e"]))
        for w in c.get("words", []):
            w["s"] = min(max(lo, mp(w["s"])), c["e"])
            w["e"] = min(max(w["s"], mp(w["e"])), c["e"])
        if c["e"] - c["s"] > 0.05:
            out.append(c)
    out.sort(key=lambda c: c["s"])
    return out


# --------------------------------------------------------------------------- ffmpeg
def _even(n):
    n = int(round(n))
    return max(2, n - (n % 2))


def out_size(base_w, base_h, res):
    """res: "original" or the short side (720, 1080, 1440, 2160 = 4K)."""
    if res in (None, "original", 0):
        return _even(base_w), _even(base_h)
    s = float(res)
    k = s / min(base_w, base_h)
    return _even(base_w * k), _even(base_h * k)


def _atempo(sp):
    """atempo takes 0.5..2 per stage: chain stages for any speed."""
    out = []
    while sp > 2.0:
        out.append("atempo=2.0")
        sp /= 2.0
    while sp < 0.5:
        out.append("atempo=0.5")
        sp /= 0.5
    if abs(sp - 1.0) > 1e-3:
        out.append("atempo=%.4f" % sp)
    return ",".join(out)


def speed_audio(c, sp=None):
    """The sound of a sped-up / slowed clip: by default the voice keeps its pitch (atempo); with the clip's
    "Change pitch" switch on it goes higher / lower with the speed, like a tape (input is 48 kHz here)."""
    sp = speed(c) if sp is None else sp
    if c.get("pitch") and abs(sp - 1.0) > 1e-3:
        return "asetrate=%d,aresample=48000" % int(round(48000 * sp))
    return _atempo(sp)


ZOOM = 0.12  # slow push: 12 % over the clip


PUNCH_IN, PUNCH_OUT = 0.10, 0.16   # seconds: a snappy punch-in, a slightly softer way back


def punches_local(c):
    """The clip's auto-zoom punches as (start, end) in timeline seconds into the clip (only the visible ones)."""
    d = dur(c)
    out = []
    for s_, e_ in c.get("punch") or ():
        a, b = max(0.0, to_local(c, s_)), min(d, to_local(c, e_))
        if b - a > 0.15:
            out.append((a, b))
    return out


def punch_at(c, local):
    pz = float(c.get("punch_z") or 0.0)
    if not pz:
        return 1.0
    for a, b in punches_local(c):
        if a <= local <= b:
            return 1.0 + pz * min(1.0, (local - a) / PUNCH_IN, (b - local) / PUNCH_OUT)
    return 1.0


def zoom_at(c, local):
    """Picture scale of a clip at `local` seconds into it (1.0 = none) - same for preview and export."""
    z = c.get("zoom")
    base = 1.0
    if z in ("in", "out"):
        f = min(1.0, max(0.0, local / max(0.01, dur(c))))
        base = 1.0 + ZOOM * (f if z == "in" else 1.0 - f)
    return base * punch_at(c, local)


def _sum_tree(terms):
    """a+b+c+... as a balanced tree: ffmpeg's expression parser gives up on long flat chains (deep recursion)."""
    while len(terms) > 1:
        terms = ["(%s+%s)" % tuple(terms[i:i + 2]) if i + 1 < len(terms) else terms[i] for i in range(0, len(terms), 2)]
    return "(%s)" % terms[0]


def zoom_expr(c, fps):
    """The same scale as zoom_at, as an ffmpeg zoompan expression (`on` = output frame), or None."""
    parts = []
    nf = max(1, int(round(dur(c) * fps)))
    if c.get("zoom") == "in":
        parts.append("(1+%.4f*on/%d)" % (ZOOM, nf))
    elif c.get("zoom") == "out":
        parts.append("(1+%.4f*(1-on/%d))" % (ZOOM, nf))
    pz = float(c.get("punch_z") or 0.0)
    ps = punches_local(c) if pz else []
    if ps:
        T = "(on/%.3f)" % fps
        terms = ["max(0,min(1,min((%s-%.3f)/%.3f,(%.3f-%s)/%.3f)))" % (T, a, PUNCH_IN, b, T, PUNCH_OUT)
                 for a, b in ps]
        parts.append("(1+%.4f*%s)" % (pz, _sum_tree(terms)))
    return "*".join(parts) or None


# ------------------------------------------------------------------ auto zoom on key words
PUNCH_LEVELS = {"subtle": 0.08, "normal": 0.14, "strong": 0.22}
PUNCH_GAPS = {"few": 6.0, "normal": 3.5, "lots": 2.0}


def _word_score(w):
    from . import captools as CT
    t = w["t"].strip()
    k = CT._key(t)
    if not k or CT.is_emoji(t):
        return 0
    sc = 0
    if w.get("kw") or CT.is_keyword(t):
        sc += 3
    if t.endswith(("!", "?", "؟")):
        sc += 2
    if len(k) >= 7:
        sc += 1
    if any(ch.isdigit() for ch in k):
        sc += 1  # numbers punch hardest
    return sc


def auto_punch(clips, caps, level="normal", every="normal"):
    """Put a punch-in on the key words: numbers, marked key words, '!' / '?' lines, long words; one at least every
    `every` seconds apart. Replaces the old punches. Returns how many were placed."""
    pz = PUNCH_LEVELS.get(level, 0.14)
    gap = PUNCH_GAPS.get(every, 3.5)
    for c in clips:
        c.pop("punch", None)
        c.pop("punch_z", None)
    cands = []
    for cap in caps or ():
        ws = cap.get("words") or []
        if not ws:
            continue
        for j, w in enumerate(ws):
            sc = _word_score(w)
            if sc == 0 and j > 0:
                continue  # plain words: only a caption's first word, to keep the rhythm
            start = w["s"]
            end = min(cap["e"], start + 2.2)
            if end - start < 0.6:
                end = min(start + 0.6, cap["e"] + 0.3)
            cands.append((start, end, sc))
    cands.sort()
    placed, last = 0, -1e9
    for k, (s_, e_, sc) in enumerate(cands):
        if s_ - last < gap:
            continue
        nxt = [x for x in cands[k + 1:] if x[0] - s_ < gap * 0.6]
        if any(x[2] > sc for x in nxt):
            continue  # a stronger word comes in a moment
        if sc == 0 and any(x[2] > 0 for x in cands[k + 1:] if x[0] - s_ < gap * 1.2):
            continue  # a key word is close: wait for it
        if sc == 0 and s_ - last < gap * 1.6:
            continue  # plain words only to keep the rhythm going
        i, src = locate(clips, s_)
        if i < 0 or not clips[i]["info"].get("has_video"):
            continue
        c = clips[i]
        st = starts(clips)[i]
        local_e = min(dur(c), e_ - st)
        if local_e - (s_ - st) < 0.3:
            continue
        c.setdefault("punch", []).append([round(src, 3), round(to_src(c, local_e), 3)])
        c["punch_z"] = pz
        placed += 1
        last = e_
    return placed


def clear_punch(clips):
    n = 0
    for c in clips:
        n += len(c.pop("punch", None) or ())
        c.pop("punch_z", None)
    return n


TRANS_LEN = 0.35


TRANS_MAX = 5.0


def effective_xfade(c):
    """Resolve effective FFmpeg xfade transition name honoring direction, reverse, and feather."""
    from . import transitions as TR
    tid = c.get("trans") or ""
    if isinstance(tid, dict):
        tid = tid.get("kind") or ""
    if c.get("trans_dir"):
        tid = TR.resolve_dir(tid, c.get("trans_dir"))
    if c.get("trans_reverse"):
        tid = TR.reverse_id(tid)
    if tid in ("wipeleft", "wiperight", "wipeup", "wipedown") and float(c.get("trans_feather") or 0.0) >= 0.25:
        tid = tid.replace("wipe", "smooth")
    return TR.xfade_name(tid)


def fix_trans_fields(st):
    """Older projects and some documentary templates saved a clip's transition as a dict ({"kind": ..., "dur": ...}).
    Turn every such value into the plain id plus trans_d, in the main fields and in every saved timeline."""
    from . import transitions as TR
    if not isinstance(st, dict):
        return st
    groups = [st.get("clips"), st.get("aclips")]
    for t in st.get("timelines") or []:
        data = t.get("data") if isinstance(t, dict) else None
        if isinstance(data, dict):
            groups += [data.get("clips"), data.get("aclips")]
    for g in groups:
        for c in g or []:
            if isinstance(c, dict) and isinstance(c.get("trans"), dict):
                d = TR.norm_dur(c["trans"])
                c["trans"] = TR.norm(c["trans"]) or None
                if d and not c.get("trans_d"):
                    try:
                        c["trans_d"] = float(d)
                    except (TypeError, ValueError):
                        pass
    return st


def trans_len(c, prev=None):
    """Seconds of clip c's start transition (clip["trans_d"], else 0.35 s for the dips / 0.5 s for the others),
    never longer than 90 % of the clip (and at most TRANS_MAX seconds)."""
    from . import transitions as TR
    tid = c.get("trans")
    d_fallback = None
    if isinstance(tid, dict):
        d_fallback = tid.get("dur")
        tid = tid.get("kind")
    if not tid or not isinstance(tid, str) or tid not in TR.BY_ID:
        return 0.0
    d = float(c.get("trans_d") or d_fallback or (TRANS_LEN if tid in TR.DIP else TR.DEFAULT_D))
    return max(0.05, min(d, dur(c) * 0.9, TRANS_MAX))


def trans_at(c, local):
    """(colour, opacity) of a clip's start transition at `local` seconds (the dips: fade / flash)."""
    tr_ = c.get("trans")
    if isinstance(tr_, dict):
        tr_ = tr_.get("kind")
    if tr_ not in ("fade", "flash"):
        return None, 0.0
    d = trans_len(c)
    if local >= d:
        return None, 0.0
    return ("#000000" if tr_ == "fade" else "#ffffff"), 1.0 - local / d


def xfade_at(clips, i, local):
    """(transition id, progress 0..1) when clip i (including clip 0 intro or cut i>0) is inside its xfade transition."""
    from . import transitions as TR
    if i < 0 or i >= len(clips):
        return None
    tid = clips[i].get("trans")
    if not TR.is_xfade(tid):
        return None
    d = trans_len(clips[i])
    if local >= d:
        return None
    return tid, max(0.0, local) / d


def _bgrm_graph(fc, args, c, i, k, n, b, W, H, fps, sp, d, col, fit, flags):
    """Filters for a clip whose background is removed -> [p<i>] (W x H). Returns the next input index."""
    from . import bgremove as BR
    pre = "[%d:v]setpts=(PTS-STARTPTS)/%.5f,fps=%.3f" % (k, sp, fps)
    fill = b.get("fill") or "color"
    split = fill == "blur"
    if b.get("mode") == "ai":
        args += BR.mask_input(c)
        m = n
        n += 1
        fc.append("%s,format=rgba%s" % (pre, ",split[sb%d][sa%d]" % (i, i) if split else "[sa%d]" % i))
        fc.append("[%d:v]setpts=(PTS-STARTPTS)/%.5f,framerate=fps=%.3f,format=gray[mk%d]" % (m, sp, fps, i))
        fc.append("[mk%d][sa%d]scale2ref=flags=bilinear[mks%d][sr%d]" % (i, i, i, i))
        fc.append("[sr%d][mks%d]alphamerge[al%d]" % (i, i, i))
    else:
        fc.append("%s%s" % (pre, ",split[sb%d][sk%d]" % (i, i) if split else "[sk%d]" % i))
        fc.append("[sk%d]%s[al%d]" % (i, BR.key_filter(b), i))
    if fit == "fill":
        fc.append("[al%d]scale=%d:%d:force_original_aspect_ratio=increase%s,crop=%d:%d,setsar=1[fg%d]"
                  % (i, W, H, flags, W, H, i))
    else:
        fc.append("[al%d]scale=%d:%d:force_original_aspect_ratio=decrease%s,setsar=1[fg%d]" % (i, W, H, flags, i))
    cover = "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,setsar=1" % (W, H, W, H)
    if fill == "blur":
        small = max(2, W // 8 // 2 * 2), max(2, H // 8 // 2 * 2)
        fc.append("[sb%d]scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,boxblur=6:2,scale=%d:%d,"
                  "eq=brightness=-0.08,setsar=1,format=yuv420p[bk%d]" % (i, small[0], small[1], small[0], small[1],
                                                                         W, H, i))
    elif fill == "image":
        args += ["-loop", "1", "-t", "%.3f" % d, "-i", b["file"]]
        fc.append("[%d:v]%s,fps=%.3f,format=yuv420p[bk%d]" % (n, cover, fps, i))
        n += 1
    elif fill == "video":
        args += ["-stream_loop", "-1", "-t", "%.3f" % d, "-i", b["file"]]
        fc.append("[%d:v]setpts=PTS-STARTPTS,%s,fps=%.3f,format=yuv420p[bk%d]" % (n, cover, fps, i))
        n += 1
    else:
        bc = (b.get("color") or col or "#000000").replace("#", "0x")
        fc.append("color=c=%s:s=%dx%d:r=%.3f:d=%.3f,format=yuv420p[bk%d]" % (bc, W, H, fps, d, i))
    fc.append("[bk%d][fg%d]overlay=(W-w)/2:(H-h)/2:format=auto:shortest=1,setsar=1[p%d]" % (i, i, i))
    return n


def _video_chain(fc, clips, W=1920, H=1080, fps=30.0, bg="#000000"):
    """[v0][v1]... -> [vseq]: concat, with ffmpeg's xfade on the cuts (and optional clip 0 intro from bg)."""
    from . import transitions as TR
    pend, acc_t, k = [], 0.0, 0
    col = (bg or "#000000").replace("#", "0x")
    for i, c in enumerate(clips):
        tid = c.get("trans")
        if TR.is_xfade(tid) and i == 0:
            d = trans_len(c)
            fc.append("color=c=%s:s=%dx%d:r=%.3f:d=%.3f,format=yuv420p,settb=AVTB[xp%d]" % (col, W, H, fps, d + 0.05, k))
            fc.append("[xp%d][v0]xfade=transition=%s:duration=%.3f:offset=0.000,settb=AVTB[xo%d]"
                      % (k, effective_xfade(c), d, k))
            pend = ["[xo%d]" % k]
            k += 1
        elif TR.is_xfade(tid) and pend:
            if len(pend) > 1:
                fc.append("%sconcat=n=%d:v=1:a=0,settb=AVTB[xc%d]" % ("".join(pend), len(pend), k))
                src = "[xc%d]" % k
            else:
                src = pend[0]
            d = trans_len(c)
            fc.append("%stpad=stop_mode=clone:stop_duration=%.3f,settb=AVTB[xp%d]" % (src, d + 0.05, k))
            fc.append("[xp%d][v%d]xfade=transition=%s:duration=%.3f:offset=%.3f,settb=AVTB[xo%d]"
                      % (k, i, effective_xfade(c), d, acc_t, k))
            pend = ["[xo%d]" % k]
            k += 1
        else:
            pend.append("[v%d]" % i)
        acc_t += dur(c)
    if len(pend) > 1:
        fc.append("%sconcat=n=%d:v=1:a=0[vseq]" % ("".join(pend), len(pend)))
    else:
        fc.append("%snull[vseq]" % pend[0])


def track_key(a):
    """The track an audio-track clip sits on: "v<N>" video track N, "sfx" sound effects, "ext" the audio track."""
    if a.get("vt"):
        return "v%d" % int(a["vt"])
    return "sfx" if a.get("sfx") else "ext"


def apply_tracks(clips, aclips, caps, flags):
    """Copies of the edit with the timeline's track switches applied: hidden video tracks / captions left out,
    muted tracks silent. flags: {key: {"hide": bool, "mute": bool, "lock": bool}}, keys main / ext / sfx / cap / vN."""
    import copy
    flags = flags or {}
    f = lambda k, w: bool((flags.get(k) or {}).get(w))
    has_solo = any((v or {}).get("solo") for v in flags.values())
    clips = copy.deepcopy(clips)
    if f("main", "mute") or (has_solo and not f("main", "solo")):
        for c in clips:
            c["vol"] = 0.0
    out = []
    for a in copy.deepcopy(aclips):
        k = track_key(a)
        if f(k, "hide") and a.get("vt"):
            continue
        if f(k, "mute") or (has_solo and not f(k, "solo")):
            a["vol"] = 0.0
        out.append(a)
    return clips, out, ([] if f("cap", "hide") else caps)


def build_graph(clips, aclips, W, H, fps, bg="#000000", first_input=0, fast=False, fit="fit",
                below_overlays=None, work=None, hw_decode: str = ""):
    """Inputs (ffmpeg args) and a filter graph ending in [vseq] (W x H, fps) and [aseq] (48 kHz stereo).
    Each clip is its own input with -ss/-t, so only the used part is decoded.
    fit: "fit" (whole picture, bars in bg colour), "blur" (whole picture on a blurred copy - Shorts look),
    "fill" (cropped to fill the frame)."""
    args, fc, n = [], [], first_input
    if not clips:
        clips = [make_blank(max(0.1, video_total(clips, aclips)))]
    vlabels = []
    flags = ":flags=fast_bilinear" if fast else ":flags=bicubic"
    for i, c in enumerate(clips):
        d = dur(c)
        sp = speed(c)
        info = c["info"]
        if c.get("off"):  # switched off: black and silent, it keeps its place
            info = {"has_video": False, "has_audio": False}
        k = n
        if not is_dark(c):  # a gap of the main track: black + silence, no file
            if info.get("image"):
                args += ["-loop", "1", "-t", "%.3f" % d, "-i", c["src"]]
            else:
                if hw_decode and info.get("has_video"):
                    args += ["-hwaccel", hw_decode]
                args += ["-ss", "%.3f" % c["in"], "-t", "%.3f" % (c["out"] - c["in"]), "-i", c["src"]]
            n += 1
        col = bg.replace("#", "0x")
        brm = None
        if info.get("has_video"):
            from . import bgremove as BR
            brm = BR.active(c)
        if brm:
            # background removed: the person (with alpha) over a colour / blur / picture / video
            n = _bgrm_graph(fc, args, c, i, k, n, brm, W, H, fps, sp, d, col, fit, flags)
        if info.get("has_video"):
            pre = "[%d:v]%ssetpts=(PTS-STARTPTS)/%.5f,fps=%.3f" % (k, src_tf(c), sp, fps)
            if brm:
                pass
            elif fit == "fill":
                body = "scale=%d:%d:force_original_aspect_ratio=increase%s,crop=%d:%d,setsar=1" % (W, H, flags, W, H)
                fc.append("%s,%s[p%d]" % (pre, body, i))
            elif fit == "blur":
                small = max(2, W // 8 // 2 * 2), max(2, H // 8 // 2 * 2)
                fc.append("%s,split[s%da][s%db]" % (pre, i, i))
                fc.append("[s%da]scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,boxblur=6:2,"
                          "scale=%d:%d,eq=brightness=-0.08,setsar=1[bg%d]" % (i, small[0], small[1], small[0], small[1],
                                                                           W, H, i))
                fc.append("[s%db]scale=%d:%d:force_original_aspect_ratio=decrease%s,setsar=1[fg%d]" % (i, W, H, flags, i))
                fc.append("[bg%d][fg%d]overlay=(W-w)/2:(H-h)/2[p%d]" % (i, i, i))
            else:
                same_sz = (info.get("width") == W and info.get("height") == H
                           and rot_of(c) in (0, 180) and not crop_of(c) and not reframe_of(c))
                if same_sz:
                    fc.append("%s,setsar=1[p%d]" % (pre, i))
                else:
                    fc.append("%s,scale=%d:%d:force_original_aspect_ratio=decrease%s,pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=%s,"
                              "setsar=1[p%d]" % (pre, W, H, flags, W, H, col, i))
            post = []
            z = zoom_expr(c, fps)
            if z:
                post.append("zoompan=z='%s':d=1:s=%dx%d:fps=%.3f:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                            % (z, W, H, fps))
            from . import motion as M, fx as FX
            if M.main_moving(c):  # camera moves / angles / Ken Burns keyframes on the main track
                post.extend(M.main_filters(c, d, W, H, fps))
            af = M.adj_filter(c)
            if af:
                post.append(af)
            if c.get("fx"):
                post.extend(FX.clip_ffmpeg_filters(c.get("fx")))
            t_ = c.get("trans")
            if t_ in ("fade", "flash"):
                post.append("fade=t=in:st=0:d=%.2f:color=%s" % (trans_len(c), "black" if t_ == "fade" else "white"))
            post.append("format=yuv420p,trim=duration=%.3f,setpts=PTS-STARTPTS,settb=AVTB" % d)
            fc.append("[p%d]%s[v%d]" % (i, ",".join(post), i))
        else:
            fc.append("color=c=%s:s=%dx%d:r=%.3f:d=%.3f,format=yuv420p,settb=AVTB[v%d]" % (col, W, H, fps, d, i))
        if info.get("has_audio"):
            at = speed_audio(c, sp)
            from . import motion as _M
            ve = _M.vol_expr(c, d)  # volume keyframes / fades: a volume curve over the clip's time
            vol = ("volume='%s':eval=frame" % ve) if ve else ("volume=%.3f" % c["vol"])
            fc.append("[%d:a]aformat=sample_rates=48000:channel_layouts=stereo,%s%s%s,"
                      "apad,atrim=duration=%.3f,asetpts=PTS-STARTPTS[a%d]"
                      % (k, (at + ",") if at else "", vol, c.get("afx", ""), d, i))
        else:
            fc.append("anullsrc=r=48000:cl=stereo,atrim=duration=%.3f[a%d]" % (d, i))
    _video_chain(fc, clips, W, H, fps, bg)
    pad = video_total(clips, aclips) - main_total(clips)
    if pad > 0.01:  # video tracks go past the main track: it goes on in black (and silence) under them
        fc[-1] = fc[-1][:fc[-1].rindex("[vseq]")] + "[vpre]"
        fc.append("[vpre]tpad=stop_mode=add:stop_duration=%.3f:color=%s[vseq]" % (pad, bg.replace("#", "0x")))
    aclips = [a for a in aclips if not a.get("off")]
    vts = sorted((a for a in aclips if a.get("vt") and a["info"].get("has_video")), key=lambda a: a["vt"])
    has_below_ov = bool(below_overlays and (below_overlays.get("layers") or []) and work)
    if has_below_ov:
        from .overlays import export_inputs as _ov_exp
        fc[-1] = fc[-1][:fc[-1].rindex("[vseq]")] + "[vb_pre]"
        tot_s = max(0.1, video_total(clips, aclips))
        bo_args, bo_fc, n = _ov_exp(
            below_overlays, W, H, tot_s, work, n, fps,
            in_label="vb_pre", out_label=("vb0" if vts else "vseq"), include_extras=False, tag="b_",
        )
        args += bo_args
        fc.append(bo_fc)
    elif vts:
        fc[-1] = fc[-1][:fc[-1].rindex("[vseq]")] + "[vb0]"
    fc.append("%sconcat=n=%d:v=0:a=1%s" % ("".join("[a%d]" % i for i in range(len(clips))), len(clips),
                                         "[amain0];[amain0]apad=pad_dur=%.3f[amain]" % pad if pad > 0.01 else "[amain]"))
    voice, music = ["[amain]"], []
    vin = {}
    for j, a in enumerate(aclips):
        vfx = ""
        if a.get("vt") and a["info"].get("image"):
            args += ["-loop", "1", "-framerate", "%.3f" % fps, "-t", "%.3f" % dur(a), "-i", a["src"]]
        else:
            src_d = max(0.01, float(a["out"]) - float(a["in"]))
            if hw_decode and a.get("vt") and a["info"].get("has_video"):
                args += ["-hwaccel", hw_decode]
            a_src, a_in = a["src"], float(a["in"])
            if a.get("voice") and not a.get("vt"):  # voice changer: rendered file, or the filters inline if it is gone
                from . import voicefx as _VF
                a_src, a_in, vfx = _VF.export_source(a)
            args += ["-ss", "%.3f" % a_in, "-t", "%.3f" % src_d, "-i", a_src]
        if a.get("vt") and a["info"].get("has_video"):
            vin[id(a)] = n
        if a["info"].get("has_audio"):
            ms = int(round(a["start"] * 1000))
            from . import motion as _M
            ve = _M.vol_expr(a, dur(a))
            vol = ("volume='%s':eval=frame" % ve) if ve else ("volume=%.3f" % a["vol"])
            at = speed_audio(a)
            vfx_a = vfx
            fc.append("[%d:a]aformat=sample_rates=48000:channel_layouts=stereo,%s%s%s,"
                      "atrim=duration=%.3f,asetpts=PTS-STARTPTS,adelay=%d:all=1[x%d]"
                      % (n, (vfx_a + ",") if vfx_a else "", (at + ",") if at else "", vol, dur(a), ms, j))
            (music if a.get("music") else voice).append("[x%d]" % j)
        n += 1
    # video tracks: group by track `vt` and support transitions (xfade + dip) across touching/standalone V2+ clips
    from . import motion as M, transitions as TR
    by_vt = {}
    for a in vts:
        by_vt.setdefault(int(a["vt"]), []).append(a)
    ov_groups = []
    ov_idx = 0
    for vt_num in sorted(by_vt):
        t_clips = sorted(by_vt[vt_num], key=lambda x: float(x["start"]))
        gi = 0
        while gi < len(t_clips):
            grp = [t_clips[gi]]
            ge = float(t_clips[gi]["start"]) + dur(t_clips[gi])
            gj = gi + 1
            while gj < len(t_clips):
                nxt = t_clips[gj]
                if TR.is_xfade(nxt.get("trans")) and abs(float(nxt["start"]) - ge) <= 0.15:
                    grp.append(nxt)
                    ge = float(nxt["start"]) + dur(nxt)
                    gj += 1
                else:
                    break
            ov_groups.append((vt_num, grp))
            gi = gj

    total_ov = len(ov_groups)
    for k, (_vt_num, grp) in enumerate(ov_groups):
        multi = len(grp) > 1 or TR.is_xfade(grp[0].get("trans"))
        grp_labels = []
        grp_durs = []
        for a in grp:
            iw, ih = tf_size(a, a["info"].get("width") or W, a["info"].get("height") or H)
            fit_mode = a.get("fit") or fit
            if fit_mode == "fill":
                sc = "scale=%d:%d:force_original_aspect_ratio=increase%s,crop=%d:%d" % (W, H, flags, W, H)
                w0, h0 = W, H
            else:
                kk = min(W / float(iw), H / float(ih))
                w0, h0 = max(2, int(round(iw * kk / 2)) * 2), max(2, int(round(ih * kk / 2)) * 2)
                sc = "scale=%d:%d%s" % (w0, h0, flags)
            af = M.adj_filter(a)
            z = zoom_expr(a, fps)
            d_a = dur(a)
            place = None
            if not multi and (M.is_moving(a) or (a.get("tf") or {}).get("o", 1.0) < 0.999 or (a.get("anim") or {})):
                place = M.static_place(a, d_a, W, H, fps, w0, h0)
                if place is not None and fit_mode != "fill" and not z and not a.get("fx"):
                    # scale once, straight to the size it is shown at (colour then runs on the small picture;
                    # its maths is per pixel / relative to the frame, so the look is the same)
                    sc = "scale=%d:%d%s" % (place[3], place[4], flags)
                    place = ([f for f in place[0] if not f.startswith("scale=")],) + place[1:]
            chain = [src_tf(a).rstrip(",")] if src_tf(a) else []
            chain += ["fps=%.3f" % fps, sc, "setsar=1"]
            if z:
                chain.append("zoompan=z='%s':d=1:s=%dx%d:fps=%.3f:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                             % (z, w0, h0, fps))
            if af:
                chain.append(af)
            if a.get("fx"):
                from . import fx as FX
                chain.extend(FX.clip_ffmpeg_filters(a.get("fx")))
            chain.append("format=yuva420p")
            if place is not None:
                chain += place[0]
                pos = "%d:%d" % (place[1], place[2])
            elif M.is_moving(a) or (a.get("tf") or {}).get("o", 1.0) < 0.999 or (a.get("anim") or {}):
                chain += M.layer_filters(a, d_a, W, H, fps, w0, h0)
                pos = "0:0"
                w_cur, h_cur = W, H
            elif multi and (w0 != W or h0 != H):
                # Normalize overlay frame onto full WxH transparent canvas so xfade inputs match in size
                tf_c = a.get("tf") or {}
                cx = int(round((W - w0) / 2.0 + float(tf_c.get("x", 0.0)) * W))
                cy = int(round((H - h0) / 2.0 + float(tf_c.get("y", 0.0)) * H))
                pad_lbl = "ovp%d" % ov_idx
                fc.append("[%d:v]%s[%s_f]" % (vin[id(a)], ",".join(chain), pad_lbl))
                fc.append("color=c=black@0.0:s=%dx%d:r=%.3f:d=%.3f,format=yuva420p[%s_b]" % (W, H, fps, d_a, pad_lbl))
                fc.append("[%s_b][%s_f]overlay=%d:%d:shortest=1,format=yuva420p,trim=duration=%.3f,setpts=PTS-STARTPTS,settb=AVTB[%s]"
                          % (pad_lbl, pad_lbl, cx, cy, d_a, pad_lbl))
                if a.get("trans") in ("fade", "flash"):
                    fc[-1] = fc[-1].replace("[%s]" % pad_lbl, "[%s_pre]" % pad_lbl)
                    fc.append("[%s_pre]fade=t=in:st=0:d=%.2f:color=%s,format=yuva420p[%s]" % (
                        pad_lbl, trans_len(a), "black" if a.get("trans") == "fade" else "white", pad_lbl
                    ))
                grp_labels.append("[%s]" % pad_lbl)
                grp_durs.append(d_a)
                ov_idx += 1
                continue
            else:
                pos = "0:0" if (w0 == W and h0 == H) else "(W-w)/2:(H-h)/2"
            if a.get("trans") in ("fade", "flash"):
                chain.append("fade=t=in:st=0:d=%.2f:color=%s" % (trans_len(a), "black" if a.get("trans") == "fade" else "white"))
            if multi:
                chain += ["trim=duration=%.3f" % d_a, "setpts=PTS-STARTPTS", "settb=AVTB"]
                lbl = "[ovc%d]" % ov_idx
                fc.append("[%d:v]%s%s" % (vin[id(a)], ",".join(chain), lbl))
                grp_labels.append(lbl)
                grp_durs.append(d_a)
                ov_idx += 1
            else:
                st, en = a["start"], a["start"] + d_a
                chain.append("setpts=PTS-STARTPTS+%.3f/TB" % st)
                fc.append("[%d:v]%s[ov%d]" % (vin[id(a)], ",".join(chain), k))
                fc.append("[vb%d][ov%d]overlay=%s:enable='between(t,%.3f,%.3f)':eof_action=pass,"
                          "format=yuv420p%s" % (k, k, pos, st, en, "[vseq]" if k == total_ov - 1 else "[vb%d]" % (k + 1)))

        if multi:
            st0 = float(grp[0]["start"])
            en0 = float(grp[-1]["start"]) + dur(grp[-1])
            cur_lbl = grp_labels[0]
            acc_d = grp_durs[0]
            if TR.is_xfade(grp[0].get("trans")):
                d_tr = trans_len(grp[0])
                bg_lbl = "ovbg%d" % ov_idx
                xo_lbl = "ovxo%d" % ov_idx
                fc.append("color=c=black@0.0:s=%dx%d:r=%.3f:d=%.3f,format=yuva420p,settb=AVTB[%s]"
                          % (W, H, fps, d_tr + 0.05, bg_lbl))
                fc.append("[%s]%sxfade=transition=%s:duration=%.3f:offset=0.000,settb=AVTB[%s]"
                          % (bg_lbl, cur_lbl, effective_xfade(grp[0]), d_tr, xo_lbl))
                cur_lbl = "[%s]" % xo_lbl
                ov_idx += 1
            for m_i in range(1, len(grp)):
                nxt_a = grp[m_i]
                d_tr = trans_len(nxt_a)
                tp_lbl = "ovtp%d" % ov_idx
                xo_lbl = "ovxo%d" % ov_idx
                fc.append("%stpad=stop_mode=clone:stop_duration=%.3f,settb=AVTB[%s]" % (cur_lbl, d_tr + 0.05, tp_lbl))
                fc.append("[%s]%sxfade=transition=%s:duration=%.3f:offset=%.3f,settb=AVTB[%s]"
                          % (tp_lbl, grp_labels[m_i], effective_xfade(nxt_a), d_tr, acc_d, xo_lbl))
                cur_lbl = "[%s]" % xo_lbl
                acc_d = float(nxt_a["start"]) - st0 + grp_durs[m_i]
                ov_idx += 1
            fc.append("%ssetpts=PTS-STARTPTS+%.3f/TB[ov%d]" % (cur_lbl, st0, k))
            fc.append("[vb%d][ov%d]overlay=0:0:enable='between(t,%.3f,%.3f)':eof_action=pass,"
                      "format=yuv420p%s" % (k, k, st0, en0, "[vseq]" if k == total_ov - 1 else "[vb%d]" % (k + 1)))
    if len(voice) > 1:
        fc.append("%samix=inputs=%d:duration=first:normalize=0[vmix]" % ("".join(voice), len(voice)))
    else:
        fc.append("[amain]anull[vmix]")
    if music:
        # background music ducks by itself under the voice (sidechain)
        if len(music) > 1:
            fc.append("%samix=inputs=%d:duration=longest:normalize=0[mus]" % ("".join(music), len(music)))
        else:
            fc.append("%sanull[mus]" % music[0])
        fc.append("[vmix]asplit[vk][vs]")
        fc.append("[mus][vs]sidechaincompress=threshold=0.02:ratio=12:attack=30:release=600:makeup=1[duck]")
        fc.append("[vk][duck]amix=inputs=2:duration=first:normalize=0[aseq]")
    else:
        fc.append("[vmix]anull[aseq]")
    return args, ";".join(fc), n


# --------------------------------------------------------------------------- linkage / ranges
def remap_time(old, new, t):
    """Linkage: a moment of the old main track -> the same picture in the new one (None when that picture is gone
    or t is past the main track)."""
    if not old or t >= main_total(old) - 1e-6:
        return None
    i, src_t = locate(old, t)
    oc = old[i]
    n_st = starts(new)
    for j, nc in enumerate(new):
        if nc.get("id") == oc.get("id"):
            if nc["in"] - 1e-6 <= src_t <= nc["out"] + 1e-6:
                return n_st[j] + to_local(nc, src_t)
            # its piece was trimmed off: it stays on the clip's nearest edge
            return n_st[j] + (0.0 if src_t < nc["in"] else dur(nc))
    return None


def main_shape(clips):
    """What linkage needs to remember of the main track."""
    return [{"id": c.get("id"), "in": c["in"], "out": c["out"], "speed": c.get("speed"),
             "blank": bool(c.get("blank"))} for c in clips]


def slice_edit(clips, aclips, caps, a, b, ov=None):
    """Only the timeline range a..b (In / Out points): new main track, layers / sounds, captions and overlay
    items, all moved so a is 0."""
    import copy as _c
    from . import motion as M
    end = total(clips, aclips) + 1.0
    new_clips = cut_ranges(clips, [(0.0, a), (b, end)]) if (a > 0 or b < end) else _c.deepcopy(clips)
    out_a = []
    for x in aclips:
        s, e = x["start"], x["start"] + dur(x)
        if e <= a + 1e-3 or s >= b - 1e-3:
            continue
        y = _c.deepcopy(x)
        cut0, d0 = max(0.0, a - s), dur(x)
        cut1 = max(0.0, e - b)
        y["in"] = x["in"] + cut0 * speed(x)
        y["out"] = x["out"] - cut1 * speed(x)
        y["start"] = max(0.0, s - a)
        if y.get("kf") and (cut0 or cut1):
            M.clip_keys(y, cut0, d0 - cut1)
        out_a.append(y)
    out_c = []
    for c in caps:
        if c["e"] <= a or c["s"] >= b:
            continue
        y = _c.deepcopy(c)
        s0, e0 = max(a, c["s"]) - a, min(b, c["e"]) - a
        for w in y.get("words", []):
            w["s"] = min(max(s0, w["s"] - a), e0)
            w["e"] = min(max(w["s"], w["e"] - a), e0)
        y["s"], y["e"] = s0, e0
        if e0 - s0 > 0.05:
            out_c.append(y)
    new_ov = None
    if ov is not None:
        new_ov = _c.deepcopy(ov)
        new_ov["layers"] = [dict(l, s=max(0.0, l["s"] - a), e=min(b, l["e"]) - a) for l in new_ov.get("layers", [])
                            if l["e"] > a and l["s"] < b]
        new_ov["fx"] = [dict(f, start=max(0.0, f["start"] - a),
                             dur=min(b, f["start"] + f["dur"]) - max(a, f["start"]))
                        for f in new_ov.get("fx", []) if f["start"] + f["dur"] > a and f["start"] < b]
    return new_clips, out_a, out_c, new_ov


def cut_ranges(clips, ranges):
    """Remove timeline ranges [(a, b)] from the main track (silences, filler words). Returns a new clip list."""
    rs = sorted((a, b) for a, b in ranges if b > a)
    out = []
    t0 = 0.0
    for c in clips:
        d = dur(c)
        keep = [(0.0, d)]
        for a, b in rs:
            la, lb = a - t0, b - t0
            if lb <= 0 or la >= d:
                continue
            nk = []
            for x, y in keep:
                if lb <= x or la >= y:
                    nk.append((x, y))
                    continue
                if la > x:
                    nk.append((x, la))
                if lb < y:
                    nk.append((lb, y))
            keep = nk
        first = True
        for x, y in keep:
            if y - x < 0.04:
                continue
            nc = dict(c, id=c["id"] if first else new_id())
            nc["in"], nc["out"] = to_src(c, x), to_src(c, y)
            if not first:
                nc.pop("trans", None)
            first = False
            out.append(nc)
        t0 += d
    return out


def render_audio(clips, aclips, out_wav, ffmpeg, nowin=0):
    """The edit's sound as a 16 kHz mono wav (what Whisper reads), same timing as the timeline."""
    base = clips or [make_blank(max(0.1, total(clips, aclips)))]
    clips_a = [dict(c, info=dict(c["info"], has_video=False), trans=None) for c in base]
    aclips = [dict(a, info=dict(a["info"], has_video=False)) for a in aclips if a["info"].get("has_audio")]
    args, fc, _ = build_graph(clips_a, aclips, 16, 16, 1)
    fc = fc.replace("[vseq]", "[vnull]") + ";[vnull]nullsink"
    from .media import safe_ffmpeg_cmd
    cmd = [ffmpeg, "-nostdin", "-y", "-v", "error"] + args + ["-filter_complex", fc, "-map", "[aseq]", "-ac", "1",
                                                              "-ar", "16000", out_wav]
    cmd = safe_ffmpeg_cmd(cmd, os.path.dirname(out_wav) or ".", "audio_graph.txt")
    r = subprocess.run(cmd, capture_output=True, creationflags=nowin)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[-600:])
    return out_wav


def universal_object_view(kind, obj, locked=False, visible=True, layer=None, start_override=None):
    """Unified metadata view of any timeline item while preserving its native type and rendering behaviour."""
    if obj is None:
        return None
    if kind == "v":
        s = float(start_override if start_override is not None else 0.0)
        d = dur(obj)
        lid = layer if layer is not None else "V1"
        otype = "image" if obj.get("info", {}).get("image") else ("blank" if obj.get("blank") else "video")
    elif kind == "a":
        s = float(obj.get("start", 0.0))
        d = dur(obj)
        vt = int(obj.get("vt") or 0)
        if layer is not None:
            lid = layer
        elif vt >= 1:
            lid = f"V{vt + 1}"
        else:
            lid = "A2" if obj.get("sfx") else "A1"
        if obj.get("info", {}).get("image"):
            otype = "image"
        elif vt >= 1:
            otype = "video_overlay"
        else:
            otype = "sfx" if obj.get("sfx") else "audio"
    elif kind == "c":
        s = float(obj.get("s", 0.0))
        d = max(0.0, float(obj.get("e", s)) - s)
        lid = layer if layer is not None else (f"L{int(obj['lane'])}" if obj.get("lane") is not None else "C1")
        otype = "caption_word" if obj.get("word_item") else "caption"
    elif kind == "fx":
        s = float(obj.get("start", 0.0))
        d = float(obj.get("dur", 0.0))
        lid = layer if layer is not None else (f"L{int(obj['lane'])}" if obj.get("lane") is not None else "FX")
        otype = f"fx:{obj.get('kind', 'effect')}"
    elif kind == "ov":
        s = float(obj.get("s", 0.0))
        d = max(0.0, float(obj.get("e", s)) - s)
        lid = layer if layer is not None else (f"L{int(obj['lane'])}" if obj.get("lane") is not None else "OV")
        otype = f"overlay:{obj.get('kind', 'text')}"
    else:
        return None
    oid = obj.get("id") or f"{kind}_{id(obj)}"
    return {
        "id": oid,
        "native_kind": kind,
        "type": otype,
        "layer": lid,
        "start": round(s, 4),
        "duration": round(d, 4),
        "src": obj.get("src") or obj.get("img") or "",
        "transform": {
            "crop": obj.get("crop"),
            "rot": obj.get("rot", 0),
            "flip": obj.get("flip", False),
            "box": obj.get("box"),
            "x": obj.get("x"),
            "y": obj.get("y"),
            "size": obj.get("size"),
        },
        "effects": {
            "fx": obj.get("kind") if kind == "fx" else None,
            "amt": obj.get("amt"),
            "zoom": obj.get("zoom"),
            "grade": obj.get("grade"),
            "trans": obj.get("trans"),
            "bgrm": obj.get("bgrm"),
        },
        "keyframes": obj.get("kf") or [],
        "visible": bool(visible and not obj.get("off")),
        "locked": bool(locked),
        "audio": {
            "vol": obj.get("vol", 1.0),
            "fade": obj.get("fade"),
            "mute": bool(obj.get("mute")),
            "speed": obj.get("speed", 1.0),
        } if kind in ("v", "a") else None,
    }


def extract_caption_word(caps, cap_idx, word_idx):
    """Extract word ``word_idx`` from ``caps[cap_idx]`` while keeping all remaining words intact.

    Returns ``(word_dict, remaining_text)`` or ``(None, None)`` if out of range.
    Does not leave behind empty words; rebuilds remaining caption text cleanly.
    """
    if not (0 <= cap_idx < len(caps)):
        return None, None
    c = caps[cap_idx]
    words = c.get("words") or []
    if not words:
        parts = [w for w in (c.get("text") or "").split() if w]
        if not parts:
            return None, None
        n = len(parts)
        s0, e0 = float(c.get("s", 0.0)), float(c.get("e", 0.0))
        step = max(0.05, (e0 - s0) / max(1, n))
        words = [{"t": w, "s": s0 + k * step, "e": min(e0, s0 + (k + 1) * step)} for k, w in enumerate(parts)]
        c["words"] = words
    if not (0 <= word_idx < len(words)):
        return None, None
    w = dict(words.pop(word_idx))
    rem = " ".join((x.get("t") or "").strip() for x in words if (x.get("t") or "").strip())
    c["text"] = rem
    if words:
        c["s"] = float(words[0].get("s", c["s"]))
        c["e"] = float(words[-1].get("e", c["e"]))
    else:
        caps.pop(cap_idx)
    return w, rem
