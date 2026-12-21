"""Turn captions + a template into an .ass subtitle file (burned in by FFmpeg/libass).
libass shapes Urdu (Nastaliq) and Hindi (Devanagari) with HarfBuzz + FriBidi."""
import re

from .captions import script_of, text_of
from .templates import DEFAULT as _TPL_DEFAULT

SCALE_ANIMS = ("pop", "bounce", "zoom")
_FSC = re.compile(r"\\fsc([xy])(\d+(?:\.\d+)?)")


def ass_color(hexc, alpha=1.0):
    hexc = (hexc or "#FFFFFF").lstrip("#")
    r, g, b = int(hexc[0:2], 16), int(hexc[2:4], 16), int(hexc[4:6], 16)
    a = int(round((1.0 - max(0.0, min(1.0, alpha))) * 255))
    return "&H%02X%02X%02X%02X" % (a, b, g, r)


def _c(hexc):  # inline colour tag value (no alpha)
    hexc = (hexc or "#FFFFFF").lstrip("#")
    return "&H%s%s%s&" % (hexc[4:6], hexc[2:4], hexc[0:2])


def _t(t):
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return "%d:%02d:%02d.%02d" % (h, m, s, cs)


def _esc(s):
    return s.replace("\\", "⧵").replace("{", "(").replace("}", ")").replace("\n", " ")


def resolve(tpl, opts):
    """Template + the user's overrides -> one effective style dict."""
    st = dict(tpl)
    for k in (
        "color", "hi", "pos", "upper", "italic", "bold", "font", "outline", "ow",
        "shadow", "sd", "sa", "glow", "gw", "box", "ba", "hi_scale", "hi_anim",
        "hi_box", "word_highlight", "cx", "cy", "halign", "word_in", "anim_out",
        "letter_spacing", "word_spacing", "line_spacing", "max_words_line", "max_lines", "cap_width",
        "emoji", "emoji_pos", "emoji_size", "emoji_rot", "emoji_opacity", "emoji_spacing",
        "emoji_anim", "emoji_exit", "emoji_loop", "emoji_anim_dur", "emoji_anim_speed",
        "emoji_anim_delay", "emoji_anim_intensity", "emoji_anim_ease", "emoji_anim_loop",
        "emoji_x", "emoji_y",
    ):
        v = opts.get(k)
        if v is None:
            continue
        # A setting saved in the wrong shape (e.g. a dict where the style expects a name) used to crash
        # export with "unhashable type"; keep the template's own value instead.
        if isinstance(v, (dict, list, set)) and not isinstance(st.get(k), (dict, list, tuple)):
            continue
        st[k] = v
    for k in ("anim", "hi_anim", "font", "pos", "halign", "emoji_anim", "emoji_exit", "emoji_loop", "emoji_pos",
              "word_in", "anim_out", "word_loop"):
        if isinstance(st.get(k), (dict, list, set)):
            d = _TPL_DEFAULT.get(k)
            st[k] = d if isinstance(d, str) else {"pos": "bottom", "halign": "center", "font": "Noto Sans"}.get(k, "none")
    st["size"] = st["size"] * float(opts.get("scale", 1.0))
    # the user's Size: the caption grows as a whole, its words keep their lines (see render.draw_caption)
    st["user_scale"] = float(st.get("user_scale", 1.0) or 1.0) * float(opts.get("scale", 1.0) or 1.0)
    # Uniform scale off: separate width / height stretch (kept when an already resolved style is resolved again)
    for k in ("scale_x", "scale_y"):
        v = opts.get(k, st.get(k))
        try:
            st[k] = max(0.3, min(3.0, float(v))) if v is not None else 1.0
        except (TypeError, ValueError):
            st[k] = 1.0
    st["y_off"] = float(opts["y_off"]) if opts.get("y_off") is not None else float(st.get("y_off", 0.0))
    st["font_ar"] = st.get("font_ar") or opts.get("font_ar") or "Jameel Noori Nastaleeq"
    st["font_hi"] = st.get("font_hi") or opts.get("font_hi") or "Baloo 2"
    st["ar_boost"] = float(opts.get("ar_boost", 1.0))
    return st


def font_for(st, script):
    return {"ar": st["font_ar"], "hi": st["font_hi"]}.get(script, st["font"])


def geometry(st, W, H):
    size = st["size"] * min(W, H)
    col = {"left": 0, "right": 2}.get(st.get("halign") or "center", 1)
    if st.get("cx") is not None and st.get("cy") is not None:
        return size, 5, st["cx"] * W, st["cy"] * H
    x = [W * 0.06, W / 2.0, W * 0.94][col]
    if st["pos"] == "top":
        return size, 7 + col, x, H * 0.08 + st["y_off"] * H
    if st["pos"] == "middle":
        return size, 4 + col, x, H * 0.5 - st["y_off"] * H
    return size, 1 + col, x, H * 0.91 - st["y_off"] * H


def _old_geometry(st, W, H):
    size = st["size"] * min(W, H)
    x = W / 2.0
    if st["pos"] == "top":
        an, y = 8, H * 0.08 + st["y_off"] * H
    elif st["pos"] == "middle":
        an, y = 5, H * 0.5 - st["y_off"] * H
    else:
        an, y = 2, H * 0.91 - st["y_off"] * H
    return size, an, x, y


def anim_in(st, x, y, H):
    a = st["anim"]
    if a == "pop":
        return r"\fscx70\fscy70\t(0,90,\fscx108\fscy108)\t(90,160,\fscx100\fscy100)"
    if a == "bounce":
        return (r"\fscx85\fscy45\t(0,90,\fscx96\fscy118)\t(90,170,\fscx103\fscy95)"
                r"\t(170,240,\fscx100\fscy100)")
    if a == "zoom":
        return r"\fscx140\fscy140\t(0,180,\fscx100\fscy100)\fad(100,0)"
    if a == "fade":
        return r"\fad(160,0)"
    if a == "slide":
        return r"\move(%d,%d,%d,%d,0,180)\fad(120,0)" % (x, y + H * 0.04, x, y)
    return ""


def _word(st, w, size):
    sc = script_of(w)
    t = w.upper() if (st["upper"] and sc == "latin") else w
    return sc, _esc(t)


def build_ass(caps, tpl, W, H, opts=None):
    opts = opts or {}
    st = resolve(tpl, opts)
    if "nastaliq" in st["font_ar"].lower() or "nastaleeq" in st["font_ar"].lower():
        # libass (FFmpeg, VLC, mpv) breaks Nastaliq into boxes: .ass files use Naskh. The burned-in video keeps
        # Nastaliq because the app draws it with Qt.
        st["font_ar"] = "Noto Naskh Arabic"
    size, an, x, y = geometry(st, W, H)
    box = bool(st.get("box"))
    ow = st["ow"] * size
    kx, ky = float(st.get("scale_x", 1.0) or 1.0), float(st.get("scale_y", 1.0) or 1.0)
    style = ("Style: Cap,{font},{fs},{pc},{sc},{oc},{bc},{b},{i},0,0,{fx},{fy},0,0,{bs},{ol},{sh},{an},"
             "{ml},{mr},{mv},1").format(
        font=st["font"], fs=int(round(size)),
        pc=ass_color(st["color"], st["fill_alpha"]), sc=ass_color(st["color"], st["fill_alpha"]),
        oc=ass_color(st["box"], st["ba"]) if box else ass_color(st["outline"]),
        bc=ass_color(st["shadow"] or "#000000", st["sa"] if st["shadow"] else 0.0),
        b=-1 if st["bold"] else 0, i=-1 if st["italic"] else 0,
        fx="%g" % round(kx * 100, 1), fy="%g" % round(ky * 100, 1),
        bs=3 if box else 1, ol="%.1f" % (size * 0.22 if box else ow),
        sh="%.1f" % (st["sd"] * size if st["shadow"] and not box else 0), an=an,
        ml=int(W * 0.06), mr=int(W * 0.06), mv=int(H * 0.09))
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: %d\nWrapStyle: 0\n"
            "ScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n%s\n\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n") % (W, H, style)
    ev = []
    glow = bool(st.get("glow")) and not box
    gtag = ""
    if glow:
        g = st["gw"] * size
        gtag = r"\bord%.1f\blur%.1f\3c%s\1c%s\1a&H50&\shad0" % (g, g * 0.9, _c(st["glow"]), _c(st["glow"]))
    hs = int(round(st["hi_scale"] * 100))
    pos = r"\an%d\pos(%d,%d)" % (an, x, y)

    def stretch(txt):
        # \fscx / \fscy in a line replace the style's ScaleX / ScaleY: keep the width / height stretch in them
        if kx == 1.0 and ky == 1.0:
            return txt
        return _FSC.sub(lambda m: "\\fsc%s%g" % (m.group(1), round(float(m.group(2)) * (kx if m.group(1) == "x" else ky), 1)),
                        txt)

    def emit(s, e, body_main, body_glow, lead):
        if e - s < 0.01:
            return
        body_main, body_glow, lead = stretch(body_main), stretch(body_glow), stretch(lead)
        if glow:
            ev.append("Dialogue: 0,%s,%s,Cap,,0,0,0,,{%s%s%s}%s" % (_t(s), _t(e), pos, lead, gtag, body_glow))
        ev.append("Dialogue: 1,%s,%s,Cap,,0,0,0,,{%s%s}%s" % (_t(s), _t(e), pos, lead, body_main))

    for c in caps:
        words = c["words"]
        if not words:
            continue
        line_script = script_of(text_of(c))
        mode = st["mode"]
        if mode == "karaoke" and line_script == "ar":
            mode = "word"  # karaoke fill sweeps left-to-right: use highlight for right-to-left Urdu
        from .render import font_boost
        fsize = size * (st["ar_boost"] * font_boost(st["font_ar"]) if line_script == "ar" else 1.0)
        fs_tag = r"\fs%d" % round(fsize) if line_script == "ar" else ""
        toks = [_word(st, w["t"], size) for w in words]
        base_font = st["font"]

        def ftag(sc):
            f = font_for(st, sc)
            return r"\fn%s" % f if f != base_font else ""

        def ftag_reset(sc):
            return r"\fn%s" % base_font if font_for(st, sc) != base_font else ""

        lead = anim_in(st, x, y, H)
        lead_scale = st["anim"] in SCALE_ANIMS

        if mode == "line":
            body = " ".join("{%s}%s{%s}" % (ftag(sc), t, ftag_reset(sc)) if ftag(sc) else t for sc, t in toks)
            emit(c["s"], c["e"], "{%s}" % fs_tag + body, "{%s}" % fs_tag + body, lead)
        elif mode == "karaoke":
            parts = []
            for (sc, t), w in zip(toks, words):
                k = max(1, int(round((w["e"] - w["s"]) * 100)))
                parts.append("{\\kf%d%s}%s{%s}" % (k, ftag(sc), t, ftag_reset(sc)))
            gap0 = max(0, int(round((words[0]["s"] - c["s"]) * 100)))
            main = "{%s\\1c%s\\2c%s\\k%d}" % (fs_tag, _c(st["hi"]), _c(st["color"]), gap0) + " ".join(parts)
            plain = "{%s}" % fs_tag + " ".join(t for _, t in toks)
            emit(c["s"], c["e"], main, plain, lead)
        elif mode == "single":
            for k, ((sc, t), w) in enumerate(zip(toks, words)):
                s = c["s"] if k == 0 else w["s"]
                e = words[k + 1]["s"] if k + 1 < len(words) else c["e"]
                b = "{%s%s}%s" % (fs_tag, ftag(sc), t)
                emit(s, e, b, b, lead)
        else:  # word highlight / reveal
            for k in range(len(words)):
                s = c["s"] if k == 0 else words[k]["s"]
                e = words[k + 1]["s"] if k + 1 < len(words) else c["e"]
                pm, pg = [], []
                for j, (sc, t) in enumerate(toks):
                    f0, f1 = ftag(sc), ftag_reset(sc)
                    if mode == "reveal":
                        hidden = j > k
                        tag = r"\alpha&HFF&" if hidden else ""
                        pm.append("{%s%s}%s{%s}" % (f0, tag, t, f1 + (r"\alpha&H00&" if hidden else "")))
                        pg.append("{%s%s}%s{%s}" % (f0, r"\alpha&HFF&" if hidden else "", t,
                                                    f1 + (r"\alpha&H50&" if hidden else "")))
                        continue
                    if j == k:
                        scl = ""
                        if hs != 100 and not (k == 0 and lead_scale):
                            if st["anim"] in SCALE_ANIMS and k > 0:
                                scl = r"\fscx%d\fscy%d\t(0,90,\fscx%d\fscy%d)" % (
                                    hs + 12, hs + 12, hs, hs)
                            else:
                                scl = r"\fscx%d\fscy%d" % (hs, hs)
                        rs = r"\fscx100\fscy100" if scl else ""
                        pm.append("{%s\\1c%s%s}%s{\\1c%s%s%s}" % (f0, _c(st["hi"]), scl, t, _c(st["color"]),
                                                                 rs, f1))
                        pg.append("{%s%s}%s{%s%s}" % (f0, scl, t, rs, f1))
                    else:
                        pm.append("{%s}%s{%s}" % (f0, t, f1) if f0 else t)
                        pg.append("{%s}%s{%s}" % (f0, t, f1) if f0 else t)
                emit(s, e, "{%s}" % fs_tag + " ".join(pm), "{%s}" % fs_tag + " ".join(pg),
                     lead if k == 0 else "")
    return head + "\n".join(ev) + "\n"
