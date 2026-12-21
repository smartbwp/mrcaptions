"""Draws a caption with a template using Qt (HarfBuzz shaping: Urdu Nastaliq right-to-left, Hindi Devanagari).
The same code draws the live preview, the template thumbnails and the burned-in export, so what you see is
what you get."""
import math
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen

from . import emoji_data as ED
from .assgen import resolve
from .captions import script_of, text_of

SCALE_ANIMS = ("pop", "bounce", "zoom", "slam")
ANIM_LEN = {"pop": 0.16, "bounce": 0.24, "zoom": 0.18, "fade": 0.16, "slide": 0.18, "none": 0.0,
            "reveal_up": 0.16, "slam": 0.26, "flicker": 0.34}
# animations that never settle: the whole caption moves while it is on screen (export draws every frame)
LOOP_ANIMS = ("jitter", "wave")
WORD_POP = 0.09

# Per-word entrance ("word_in"): each word comes in, with its own motion, at the moment it is spoken. Words not
# spoken yet are hidden but keep their place, so the line never jumps.
WORD_IN_LEN = {"pop": 0.18, "rise": 0.20, "drop": 0.26, "fade": 0.16, "spin": 0.22, "stretch": 0.22,
               "slam": 0.22, "slide": 0.20, "flip": 0.20, "glitch": 0.18, "none": 0.0}
WORD_INS = tuple(k for k in WORD_IN_LEN if k != "none")
# Caption exit ("anim_out"): the last moment of the caption, when there is a gap before the next one.
OUT_LEN = {"fade": 0.14, "drop": 0.16, "rise": 0.16, "shrink": 0.14, "none": 0.0}
GLIDE_LEN = 0.14  # hi_anim "glide": the highlight pill slides from the last word to the spoken one
WORD_LOOPS = ("wave", "float")  # word_loop: words keep moving gently while the caption is on screen


def _interp(keys, t):
    if t <= keys[0][0]:
        return keys[0][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t <= t1:
            k = (t - t0) / max(1e-6, t1 - t0)
            return v0 + (v1 - v0) * k
    return keys[-1][1]


def anim_state(anim, a, H):
    """(scale_x, scale_y, alpha, dy) a seconds after the caption appears."""
    sx = sy = al = 1.0
    dy = 0.0
    if a < 0:
        a = 0
    if anim == "pop":
        sx = sy = _interp([(0, .70), (.09, 1.08), (.16, 1.0)], a)
    elif anim == "bounce":
        sx = _interp([(0, .85), (.09, .96), (.17, 1.03), (.24, 1.0)], a)
        sy = _interp([(0, .45), (.09, 1.18), (.17, .95), (.24, 1.0)], a)
    elif anim == "zoom":
        sx = sy = _interp([(0, 1.4), (.18, 1.0)], a)
        al = _interp([(0, 0), (.10, 1)], a)
    elif anim == "fade":
        al = _interp([(0, 0), (.16, 1)], a)
    elif anim == "slide":
        dy = _interp([(0, H * 0.04), (.18, 0)], a)
        al = _interp([(0, 0), (.12, 1)], a)
    elif anim == "reveal_up":
        dy = _interp([(0, H * 0.055), (.16, 0)], a)
        al = _interp([(0, 0), (.14, 1)], a)
        sx = sy = _interp([(0, .94), (.16, 1.0)], a)
    elif anim == "jitter":
        sx = sy = _interp([(0, .82), (.07, 1.06), (.14, 1.0)], a)
        dy = math.sin(a * 38.0) * (H * 0.0045)
    elif anim == "wave":
        sx = 1.0 + 0.03 * math.sin(a * 6.5)
        sy = 1.0 - 0.025 * math.sin(a * 6.5)
        dy = math.sin(a * 5.2) * (H * 0.008)
    elif anim == "slam":  # comes down hard from big, a little shake when it lands
        sx = sy = _interp([(0, 2.1), (.10, .92), (.17, 1.03), (.26, 1.0)], a)
        al = _interp([(0, 0), (.06, 1)], a)
        if a < .26:
            dy = math.sin(a * 70.0) * (H * 0.006) * (1.0 - a / .26)
    elif anim == "flicker":  # a sign switching on
        al = _interp([(0, 0), (.04, 1), (.08, .15), (.13, 1), (.18, .35), (.23, 1), (.28, .7), (.34, 1)], a)
    return sx, sy, al, dy


def word_in_state(kind, a, size):
    """(dx, dy, sx, sy, rot, alpha, rgb_split) of a word `a` seconds after it is spoken (word_in)."""
    dx = dy = rot = split = 0.0
    sx = sy = al = 1.0
    ln = WORD_IN_LEN.get(kind, 0.0)
    if kind in (None, "none") or a >= ln:
        return dx, dy, sx, sy, rot, al, split
    if a < 0:
        return dx, dy, 0.0, 0.0, rot, 0.0, split
    u = a / ln
    ease = 1.0 - (1.0 - u) ** 3
    if kind == "pop":
        sx = sy = _interp([(0, .35), (.11, 1.16), (.18, 1.0)], a)
        al = _interp([(0, 0), (.07, 1)], a)
    elif kind == "rise":
        dy = (1.0 - ease) * size * 0.45
        al = min(1.0, u * 1.8)
    elif kind == "drop":
        dy = _interp([(0, -size * 0.75), (.14, size * 0.08), (.20, -size * 0.03), (.26, 0)], a)
        al = _interp([(0, 0), (.08, 1)], a)
    elif kind == "fade":
        al = ease
        sx = sy = 0.96 + 0.04 * ease
    elif kind == "spin":
        rot = -38.0 * (1.0 - ease)
        sx = sy = 0.55 + 0.45 * ease
        al = min(1.0, u * 2.0)
    elif kind == "stretch":  # squash and stretch: wide and flat, then tall, then settles
        sx = _interp([(0, 1.7), (.09, .86), (.16, 1.05), (.22, 1.0)], a)
        sy = _interp([(0, .45), (.09, 1.20), (.16, .96), (.22, 1.0)], a)
        al = _interp([(0, 0), (.05, 1)], a)
    elif kind == "slam":
        sx = sy = _interp([(0, 2.3), (.09, .90), (.15, 1.04), (.22, 1.0)], a)
        al = _interp([(0, 0), (.05, 1)], a)
    elif kind == "slide":  # from the right, where the line is still empty
        dx = (1.0 - ease) * size * 0.9
        al = min(1.0, u * 1.6)
    elif kind == "flip":  # turns over from flat, like a card
        sy = max(0.0, math.sin(min(1.0, u * 1.15) * math.pi * 0.5)) * (1.0 + 0.10 * math.sin(u * math.pi))
        al = min(1.0, u * 2.5)
    elif kind == "glitch":  # coloured copies split apart and snap back, the word shakes sideways
        k = 1.0 - u
        split = size * 0.16 * k
        dx = math.sin(a * 95.0) * size * 0.06 * k
        al = _interp([(0, 0), (.03, 1), (.06, .4), (.09, 1)], a)
    return dx, dy, sx, sy, rot, al, split


def word_loop_offset(kind, t, j, size):
    """dy (and a small turn) of word j at time t for the gentle looping word motions (word_loop)."""
    if kind == "wave":
        return math.sin(t * 7.0 - j * 0.9) * size * 0.09, 0.0
    if kind == "float":
        return math.sin(t * 3.2 + j * 1.7) * size * 0.05, math.sin(t * 2.6 + j * 2.3) * 3.0
    return 0.0, 0.0


def out_state(kind, left):
    """(scale, alpha, dy factor of size) `left` seconds before the caption ends (anim_out)."""
    ln = OUT_LEN.get(kind, 0.0)
    if kind in (None, "none") or left >= ln or ln <= 0:
        return 1.0, 1.0, 0.0
    u = 1.0 - max(0.0, left) / ln  # 0 -> 1 as the caption ends
    e = u * u
    if kind == "fade":
        return 1.0, 1.0 - u, 0.0
    if kind == "drop":
        return 1.0, 1.0 - u, 0.35 * e
    if kind == "rise":
        return 1.0, 1.0 - u, -0.35 * e
    if kind == "shrink":
        return 1.0 - 0.6 * e, 1.0 - u, 0.0
    return 1.0, 1.0, 0.0


def font_boost(family):
    """Nastaliq fonts have very tall line metrics: give them more size so they read like the others."""
    f = (family or "").lower()
    if "jameel" in f:
        return 1.7
    if "nastaliq" in f or "nastaleeq" in f:
        return 1.75
    if "naskh" in f:
        return 1.15
    return 1.05


def qcolor(hexc, alpha=1.0):
    c = QColor(hexc or "#FFFFFF")
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


_ratio_cache = {}


def make_font(family, size_px, bold, italic):
    """Size like libass: the font's ascent+descent equals size_px."""
    key = (family, bold, italic)
    r = _ratio_cache.get(key)
    if r is None:
        f = QFont(family)
        f.setPixelSize(100)
        f.setBold(bold)
        f.setItalic(italic)
        fm = QFontMetricsF(f)
        r = 100.0 / max(1.0, fm.ascent() + fm.descent())
        _ratio_cache[key] = r
    f = QFont(family)
    f.setPixelSize(max(1, int(round(size_px * r))))
    f.setBold(bold)
    f.setItalic(italic)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def sub_times(st, cap):
    """Times at which the picture changes state (used by the exporter)."""
    mode = st["mode"]
    ts = [cap["s"]]
    if mode in ("word", "single", "reveal", "karaoke"):
        ts += [w["s"] for w in cap["words"][1:] if cap["s"] < w["s"] < cap["e"]]
    return ts


def _is_emoji(t):
    return ED.is_emoji_grapheme(t)


def _lerp_color(c0: QColor, c1: QColor, u: float) -> QColor:
    u = max(0.0, min(1.0, float(u)))
    return QColor(
        int(round(c0.red() + (c1.red() - c0.red()) * u)),
        int(round(c0.green() + (c1.green() - c0.green()) * u)),
        int(round(c0.blue() + (c1.blue() - c0.blue()) * u)),
        int(round(c0.alpha() + (c1.alpha() - c0.alpha()) * u)),
    )


def _emoji_anim_state(em_cfg: dict, st: dict, cap: dict, t: float, size: float):
    """Return (dx, dy, sx, sy, rot, alpha) for an emoji at timestamp t."""
    s_t = float(cap.get("s", 0.0))
    e_t = float(cap.get("e", s_t + 2.0))
    delay = max(0.0, float(em_cfg.get("anim_delay", st.get("emoji_anim_delay", 0.0))))
    lt = float(t) - s_t - delay
    if lt < 0.0:
        return 0.0, 0.0, 0.05, 0.05, 0.0, 0.0
    rem = max(0.0, e_t - float(t))
    dur = max(0.05, float(em_cfg.get("anim_dur", st.get("emoji_anim_dur", 0.28))))
    spd = max(0.2, min(4.0, float(em_cfg.get("anim_speed", st.get("emoji_anim_speed", 1.0)))))
    inten = max(0.1, min(2.0, float(em_cfg.get("anim_intensity", st.get("emoji_anim_intensity", 1.0)))))
    ease = str(em_cfg.get("anim_ease", st.get("emoji_anim_ease", "ease_out")))
    ent = str(em_cfg.get("anim", st.get("emoji_anim", "pop")))
    ext = str(em_cfg.get("exit_anim", st.get("emoji_exit", "fade")))
    lp = str(em_cfg.get("loop_anim", st.get("emoji_loop", "none")))
    lp_on = bool(em_cfg.get("anim_loop", st.get("emoji_anim_loop", True)))

    def _ease(u):
        u = max(0.0, min(1.0, u))
        if ease == "linear":
            return u
        if ease == "ease_in":
            return u * u * u
        if ease == "ease_in_out":
            return 4 * u * u * u if u < 0.5 else 1.0 - pow(-2 * u + 2, 3) / 2.0
        return 1.0 - pow(1.0 - u, 3)

    dx = dy = rot = 0.0
    sx = sy = al = 1.0

    if ent != "none" and lt < dur:
        p = _ease(lt / dur)
        inv = 1.0 - p
        if ent == "fade":
            al *= p
        elif ent == "zoom":
            sc = max(0.05, 0.2 + 0.8 * p)
            sx *= sc; sy *= sc; al *= p
        elif ent == "pop":
            raw = lt / dur
            sc = (1.0 + 0.22 * inten * math.sin(raw * math.pi)) * (0.80 + 0.20 * p)
            sx *= sc; sy *= sc; al *= min(1.0, 0.80 + p * 0.35)
        elif ent == "bounce":
            raw = lt / dur
            sc = max(0.25, 1.0 - abs(math.cos(raw * math.pi * 2.5)) * (1.0 - raw) * 0.65 * inten)
            sx *= sc; sy *= sc; al *= min(1.0, 0.30 + raw * 1.5)
        elif ent == "slide":
            dy += inv * size * 0.65 * inten
            al *= min(1.0, 0.25 + p * 1.1)
        elif ent == "rotate":
            rot -= inv * 180.0 * inten
            sc = max(0.25, 0.4 + 0.6 * p)
            sx *= sc; sy *= sc; al *= min(1.0, 0.25 + p * 0.9)
        elif ent == "elastic":
            raw = lt / dur
            sc = max(0.25, 1.0 - pow(2.0, -7.0 * raw) * math.cos(raw * math.pi * 4.0) * 0.7 * inten)
            sx *= sc; sy *= sc; al *= min(1.0, 0.30 + raw * 1.8)

    if ext != "none" and rem < dur:
        p = _ease(1.0 - rem / dur)
        if ext == "fade":
            al *= max(0.0, 1.0 - p)
        elif ext in ("zoom", "shrink"):
            sc = max(0.02, 1.0 - (0.95 if ext == "shrink" else 0.75) * p)
            sx *= sc; sy *= sc; al *= max(0.0, 1.0 - p)
        elif ext == "slide":
            dy += p * size * 0.65 * inten
            al *= max(0.0, 1.0 - p)
        elif ext == "rotate":
            rot += p * 180.0 * inten
            sc = max(0.05, 1.0 - 0.7 * p)
            sx *= sc; sy *= sc; al *= max(0.0, 1.0 - p)

    if lp_on and lp != "none":
        ang = lt * spd * 2.0 * math.pi
        if lp == "pulse":
            sc = 1.0 + 0.10 * inten * math.sin(ang)
            sx *= sc; sy *= sc
        elif lp == "bounce":
            dy -= abs(math.sin(ang)) * size * 0.25 * inten
        elif lp == "shake":
            dx += math.sin(ang * 3.0) * size * 0.12 * inten
            rot += math.cos(ang * 3.0) * 6.0 * inten
        elif lp == "swing":
            rot += math.sin(ang) * 14.0 * inten
        elif lp == "wobble":
            dx += math.sin(ang) * size * 0.14 * inten
            rot += math.sin(ang * 2.0) * 8.0 * inten
        elif lp == "spin":
            rot += (lt * spd * 360.0) % 360.0
        elif lp == "float":
            dy += math.sin(ang * 0.7) * size * 0.18 * inten
        elif lp == "heartbeat":
            ph = (lt * spd) % 1.0
            sc = 1.0 + 0.16 * inten * max(0.0, math.sin(ph * 4.0 * math.pi) * (1.0 if ph < 0.5 else 0.2))
            sx *= sc; sy *= sc

    return dx, dy, sx, sy, rot, al


STRETCH_MIN, STRETCH_MAX = 0.3, 3.0


def stretch_of(st):
    """(width, height) stretch of the caption: (1, 1) while Uniform scale is on."""
    def one(k):
        try:
            v = float(st.get(k, 1.0) or 1.0)
        except (TypeError, ValueError):
            return 1.0
        return max(STRETCH_MIN, min(STRETCH_MAX, v)) if math.isfinite(v) else 1.0
    return one("scale_x"), one("scale_y")


def draw_caption(p, st, cap, t, W, H):
    """Draw caption `cap` at time t on painter p, in a W x H video coordinate system.
    st = resolve(template, options)."""
    words = cap["words"]
    if not words or not (cap["s"] <= t < cap["e"]):
        return
    line_script = script_of(text_of(cap))
    rtl = line_script == "ar"
    mode = st["mode"]
    karaoke_rtl = False
    if mode == "karaoke" and rtl:
        karaoke_rtl = True
    size = st["size"] * min(W, H) * (st.get("ar_boost", 1.0) * font_boost(st["font_ar"]) if rtl else 1.0)
    if H > W:
        size *= 1.2  # vertical shorts: a bit bigger, like CapCut

    # which word is being spoken
    k = 0
    for j, w in enumerate(words):
        if w["s"] <= t:
            k = j
    if mode == "single":
        show = [k]
        a = t - (cap["s"] if k == 0 else words[k]["s"])
    else:
        show = list(range(len(words)))
        a = t - cap["s"]
    sx, sy, alpha, dy = anim_state(st["anim"], a, H)
    o_sc, o_al, o_dy = out_state(str(st.get("anim_out") or "none"), cap["e"] - t)
    if o_al < 1.0 or o_sc != 1.0 or o_dy:
        sx *= o_sc
        sy *= o_sc
        alpha *= max(0.0, o_al)
        dy += o_dy * size
    word_in = str(st.get("word_in") or "none")
    if word_in not in WORD_INS or mode in ("single", "karaoke"):
        word_in = "none"
    word_loop = str(st.get("word_loop") or "none")
    if word_loop not in WORD_LOOPS:
        word_loop = "none"

    hs = float(st.get("hi_scale", 1.0))
    hi_anim = str(st.get("hi_anim") or "instant")
    glide = hi_anim == "glide" and mode == "word" and bool(st.get("word_highlight", True))
    word_hi_on = bool(st.get("word_highlight", True))
    ls_px = float(st.get("letter_spacing", 0.0)) * size * 0.05
    ws_mul = max(0.4, min(2.5, float(st.get("word_spacing", 1.0))))
    toks = []
    for j in show:
        w = words[j]
        sc = script_of(w["t"])
        txt = w["t"].upper() if (st["upper"] and sc == "latin") else w["t"]
        fam = {"ar": st["font_ar"], "hi": st["font_hi"]}.get(sc, st["font"])
        bold = st["bold"] and sc != "ar"  # Nastaliq has no real bold, fake bold looks bad
        font = make_font(fam, size, bold, st["italic"] and sc == "latin")
        if ls_px:
            font.setLetterSpacing(QFont.AbsoluteSpacing, ls_px)
        scale = 1.0
        if word_hi_on and mode == "word" and j == k:
            if hi_anim == "scale" or (hs != 1.0 and hi_anim != "underline"):
                scale = max(hs, 1.12 if hi_anim == "scale" else hs)
            if hi_anim == "pop" or (st["anim"] in SCALE_ANIMS and k > 0 and hi_anim not in ("instant", "smooth", "underline")):
                aw = t - words[k]["s"]
                if aw < WORD_POP:
                    scale = max(scale, hs) + 0.12 * (1 - aw / WORD_POP)
        emo = _is_emoji(txt)
        if emo:
            font = make_font("Segoe UI Emoji", size * 0.9, False, False)
        fm = QFontMetricsF(font)
        tok_w = (size * 0.95 if emo else fm.horizontalAdvance(txt)) * scale
        toks.append(dict(j=j, txt=txt, font=font, fm=fm, scale=scale, emoji=emo,
                         w=tok_w, asc=fm.ascent() * scale,
                         desc=fm.descent() * scale))
    if not toks:
        return
    space = QFontMetricsF(make_font(st["font"], size, st["bold"], False)).horizontalAdvance(" ") * 0.9 * ws_mul

    # Uniform scale off: the caption is stretched on its own in width / height (CapCut "Scale Width / Height").
    kx, ky = stretch_of(st)

    # wrap into lines (logical order), honoring max_words_line, max_lines & cap_width.
    # The user's Size and the width / height stretch scale the caption as a whole: the lines break where they
    # break at 100 %, so a bigger caption never turns into a column of one word per line.
    try:
        user_k = max(0.1, float(st.get("user_scale", 1.0) or 1.0))
    except (TypeError, ValueError):
        user_k = 1.0
    maxw = W * max(0.35, min(0.96, float(st.get("cap_width", 0.88)))) * user_k
    max_wpl = int(st.get("max_words_line", 0) or 0)
    max_lns = int(st.get("max_lines", 0) or 0)
    lines, cur, cw = [], [], 0.0
    for tk in toks:
        add = tk["w"] + (space if cur else 0)
        hit_words = (max_wpl > 0 and len(cur) >= max_wpl)
        if cur and (cw + add > maxw or hit_words):
            if max_lns > 0 and len(lines) >= max_lns - 1:
                cur.append(tk)
                cw += add
                continue
            lines.append(cur)
            cur, cw = [], 0.0
            add = tk["w"]
        cur.append(tk)
        cw += add
    if cur:
        lines.append(cur)

    pad = size * 0.22 if st.get("box") else 0.0
    line_info = []
    for ln in lines:
        lw = sum(x["w"] for x in ln) + space * (len(ln) - 1)
        asc = max(x["asc"] for x in ln)
        desc = max(x["desc"] for x in ln)
        line_info.append((ln, lw, asc, desc))
    gap = size * max(0.0, float(st.get("line_spacing", 0.08)))
    block_h = sum(a_ + d_ for _, _, a_, d_ in line_info) + gap * (len(lines) - 1) + 2 * pad

    block_w = max(lw for _, lw, _, _ in line_info) + (pad * 2.8 if pad else 0)
    halign = st.get("halign") or "center"
    y_off = st.get("y_off", 0.0) * H
    if st.get("cx") is not None and st.get("cy") is not None:
        # moved by the user with the mouse: (cx, cy) = centre of the caption block, 0..1 of the video
        top = st["cy"] * H - block_h / 2
        anchor_y = st["cy"] * H
        left = st["cx"] * W - block_w / 2
    else:
        if st["pos"] == "top":
            top = H * 0.08 + y_off
            anchor_y = top
        elif st["pos"] == "middle":
            top = H * 0.5 - block_h / 2 - y_off
            anchor_y = H * 0.5 - y_off
        else:
            top = H * 0.91 - block_h - y_off
            anchor_y = H * 0.91 - y_off
        margin = W * 0.06
        left = margin if halign == "left" else (W - margin - block_w if halign == "right" else (W - block_w) / 2)
    cx = left + block_w / 2
    # stretch pivot: the side the caption is aligned to (so it grows away from the margin), else its centre
    if st.get("cx") is not None and st.get("cy") is not None:
        ax = cx
    else:
        ax = left if halign == "left" else (left + block_w if halign == "right" else cx)
    inner = left + (pad * 1.4 if pad else 0)
    inner_w = block_w - (pad * 2.8 if pad else 0)

    def line_x(lw):
        if halign == "left":
            return inner
        if halign == "right":
            return inner + inner_w - lw
        return inner + (inner_w - lw) / 2

    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    p.setOpacity(p.opacity() * alpha)
    if kx != 1.0 or ky != 1.0:
        p.translate(ax, anchor_y)
        p.scale(kx, ky)
        p.translate(-ax, -anchor_y)
    p.translate(cx, anchor_y + dy)
    p.scale(sx, sy)
    p.translate(-cx, -anchor_y)

    ow = st["ow"] * size
    out_pen = QPen(qcolor(st["outline"]), max(0.0, ow * 2), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    glow = st.get("glow") and not st.get("box")
    pill = _glide_pill(st, line_info, line_x, top + pad, space, rtl, k, words, t, size, gap) if glide else None
    y = top + pad
    active_word_rect = None
    for li, (ln, lw, asc, desc) in enumerate(line_info):
        base = y + asc
        if st.get("box"):
            r = QRectF(line_x(lw) - pad * 1.4, y - pad, lw + pad * 2.8, asc + desc + pad * 2)
            p.setPen(Qt.NoPen)
            p.setBrush(qcolor(st["box"], st["ba"]))
            p.drawRoundedRect(r, size * 0.18, size * 0.18)
        if pill is not None and pill[0] == li:
            p.setPen(Qt.NoPen)
            p.setBrush(qcolor(st.get("hi_box") or st["hi"], 1.0))
            p.drawRoundedRect(pill[1], size * 0.16, size * 0.16)
        order = list(reversed(ln)) if rtl else ln
        x = line_x(lw)
        for tk in order:
            path = QPainterPath()
            path.addText(QPointF(0, 0), tk["font"], tk["txt"])
            sc = tk["scale"]
            # word scaled around its own baseline centre (like libass \fscx)
            ox = x
            if tk["j"] == k:
                active_word_rect = QRectF(ox, y, tk["w"], asc + desc)
            p.save()
            p.translate(ox, base)
            hidden = (mode == "reveal" or word_in != "none") and tk["j"] > k
            split = 0.0
            if not hidden and (word_in != "none" or word_loop != "none"):
                j0 = tk["j"]
                ws = cap["s"] if j0 == 0 else words[j0]["s"]
                wdx, wdy, wsx, wsy, wrot, wal, split = word_in_state(word_in, t - ws, size)
                ldy, lrot = word_loop_offset(word_loop, t, j0, size)
                cxw, cyw = tk["w"] / 2.0, -tk["asc"] * 0.35
                p.translate(wdx + cxw, wdy + ldy + cyw)
                if wrot + lrot:
                    p.rotate(wrot + lrot)
                p.scale(max(0.001, wsx), max(0.001, wsy))
                p.translate(-cxw, -cyw)
                if wal < 1.0:
                    p.setOpacity(p.opacity() * max(0.0, wal))
            p.scale(sc, sc)
            if st.get("skew"):
                p.shear(float(st["skew"]), 0.0)  # leaning "italic" for fonts without one (Anton, Bebas)
            use_box_hi = (st.get("hi_box") or hi_anim == "box") and word_hi_on and mode == "word" and tk["j"] == k \
                and not glide
            if use_box_hi and not hidden and not tk.get("emoji"):
                fm = tk["fm"]
                bp = size * 0.13
                p.setPen(Qt.NoPen)
                p.setBrush(qcolor(st.get("hi_box") or st["hi"], 0.85 if hi_anim == "box" and not st.get("hi_box") else 1.0))
                p.drawRoundedRect(QRectF(-bp, -fm.ascent() * 0.9 - bp * 0.35, fm.horizontalAdvance(tk["txt"]) + 2 * bp,
                                         fm.ascent() * 0.9 + fm.descent() * 0.8 + bp * 0.7), size * 0.16, size * 0.16)
            if tk.get("emoji"):
                if not hidden:
                    em_px = max(14, int(round(size * 0.95)))
                    em_im = ED.render_emoji_image(tk["txt"], em_px)
                    p.drawImage(QRectF(0, -size * 0.82, size * 0.95, size * 0.95), em_im)
            elif not hidden:
                _paint_word(p, st, path, tk, k, size, ow, out_pen, glow, mode, t, words, karaoke_rtl, glide, split)
                if word_hi_on and hi_anim == "underline" and mode == "word" and tk["j"] == k:
                    p.setPen(Qt.NoPen)
                    p.setBrush(qcolor(st["hi"], 1.0))
                    p.drawRoundedRect(QRectF(0, size * 0.10, tk["fm"].horizontalAdvance(tk["txt"]), max(2.0, size * 0.08)), 2.0, 2.0)
            p.restore()
            x += tk["w"] + space
        y += asc + desc + gap
    p.restore()

    if kx != 1.0 or ky != 1.0:  # from here on: where the stretched caption really sits
        def _sx(x_):
            return ax + (x_ - ax) * kx

        def _sy(y_):
            return anchor_y + (y_ - anchor_y) * ky
        if active_word_rect is not None:
            active_word_rect = QRectF(_sx(active_word_rect.left()), _sy(active_word_rect.top()),
                                      active_word_rect.width() * kx, active_word_rect.height() * ky)
        left, top = _sx(left), _sy(top)
        block_w, block_h = block_w * kx, block_h * ky
        cx = left + block_w / 2

    # Render separate animated emojis attached to caption (template-driven or manually added)
    cap_emojis = cap.get("emojis") or []
    if cap_emojis and (bool(st.get("emoji", False)) or bool(cap.get("manual_emojis"))):
        epos = str(st.get("emoji_pos") or "after")
        esize_mul = max(0.3, min(3.0, float(st.get("emoji_size", 1.0))))
        egap = size * float(st.get("emoji_spacing", 0.25))
        e_dim = size * 1.28 * esize_mul
        count = len(cap_emojis)
        total_ew = count * e_dim + max(0, count - 1) * egap * 0.6
        for ei, em_cfg in enumerate(cap_emojis):
            ech = em_cfg.get("char") or ""
            if not ech:
                continue
            em_s = e_dim * float(em_cfg.get("size", 1.0))
            if epos == "before":
                ex = left - egap - total_ew + ei * (e_dim + egap * 0.6) + em_s * 0.5
                ey = top + block_h * 0.5
            elif epos == "above":
                ex = left + block_w * 0.5 - total_ew * 0.5 + ei * (e_dim + egap * 0.6) + em_s * 0.5
                ey = max(em_s * 0.55, top - egap - em_s * 0.5)
            elif epos == "below":
                ex = left + block_w * 0.5 - total_ew * 0.5 + ei * (e_dim + egap * 0.6) + em_s * 0.5
                ey = min(H - em_s * 0.55, top + block_h + egap + em_s * 0.5)
            elif epos == "active_word" and active_word_rect is not None:
                ex = min(W - em_s * 0.55, active_word_rect.center().x() + (ei - (count - 1) * 0.5) * (e_dim * 0.85))
                ey = max(em_s * 0.55, active_word_rect.top() - egap * 0.6 - em_s * 0.45)
            elif epos == "custom":
                ex = float(em_cfg.get("x", st.get("emoji_x", 0.5))) * W + ei * (e_dim + egap * 0.5)
                ey = float(em_cfg.get("y", st.get("emoji_y", 0.5))) * H
            else:  # after (default) — keep tightly beside the scaled caption block
                vis_right = cx + (block_w * 0.5) * sx
                ex = min(W - em_s * 0.55, vis_right + egap + ei * (e_dim + egap * 0.6) + em_s * 0.5)
                ey = top + block_h * 0.5

            dx, dy, esx, esy, erot, eal = _emoji_anim_state(em_cfg, st, cap, t, em_s)
            op = max(0.0, min(1.0, float(em_cfg.get("opacity", st.get("emoji_opacity", 1.0))) * eal))
            if op <= 0.01:
                continue
            em_im = ED.render_emoji_image(ech, int(round(em_s)))
            p.save()
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.setOpacity(p.opacity() * op)
            p.translate(ex + dx, ey + dy)
            total_rot = float(em_cfg.get("rot", st.get("emoji_rot", 0.0))) + erot
            if abs(total_rot) > 0.1:
                p.rotate(total_rot)
            p.scale(esx, esy)
            p.drawImage(QRectF(-em_s * 0.5, -em_s * 0.5, em_s, em_s), em_im)
            p.restore()

    return QRectF(left, top, block_w, block_h)  # where the caption sits (video coordinates), for mouse dragging


def _glide_pill(st, line_info, line_x, y0, space, rtl, k, words, t, size, gap):
    """(line index, rect) of the highlight pill for hi_anim "glide": it slides from the word spoken before to the
    word being spoken. Same shape as the hi_box pill."""
    rects = {}
    y = y0
    for li, (ln, lw, asc, desc) in enumerate(line_info):
        base = y + asc
        x = line_x(lw)
        for tk in (list(reversed(ln)) if rtl else ln):
            if tk["j"] in (k, k - 1) and not tk.get("emoji"):
                fm, sc = tk["fm"], tk["scale"]
                bp = size * 0.13
                a0 = fm.ascent() * 0.9
                rects[tk["j"]] = (li, QRectF(x - bp * sc, base - (a0 + bp * 0.35) * sc,
                                             (fm.horizontalAdvance(tk["txt"]) + 2 * bp) * sc,
                                             (a0 + fm.descent() * 0.8 + bp * 0.7) * sc))
            x += tk["w"] + space
        y += asc + desc + gap
    if k not in rects:
        return None
    li, cur = rects[k]
    aw = t - words[k]["s"]
    if k > 0 and (k - 1) in rects and rects[k - 1][0] == li and 0 <= aw < GLIDE_LEN:
        u = aw / GLIDE_LEN
        u = 1.0 - (1.0 - u) ** 3
        pr = rects[k - 1][1]
        cur = QRectF(pr.left() + (cur.left() - pr.left()) * u, pr.top() + (cur.top() - pr.top()) * u,
                     pr.width() + (cur.width() - pr.width()) * u, pr.height() + (cur.height() - pr.height()) * u)
    return li, cur


def _on_pill_color(st):
    """Text colour on the highlight pill: the template's hi when it has its own pill colour, otherwise black or white,
    whichever reads better on the hi-coloured pill."""
    if st.get("hi_box"):
        return st["hi"]
    c = QColor(st["hi"])
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return "#000000" if lum > 150 else "#FFFFFF"


def _paint_word(p, st, path, tk, k, size, ow, out_pen, glow, mode, t, words, karaoke_rtl, glide=False, split=0.0):
    j = tk["j"]
    on_pill = (bool(st.get("hi_box")) or glide) and mode == "word" and j == k
    if glide and on_pill:
        p.fillPath(path, qcolor(_on_pill_color(st), 1.0))
        return
    if glow and not on_pill:
        g = st["gw"] * size
        for wdt, al in ((2.2, 0.10), (1.5, 0.16), (0.9, 0.25)):
            p.strokePath(path, QPen(qcolor(st["glow"], al), g * wdt, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    if st.get("shadow") and not st.get("box") and not on_pill:
        d = st["sd"] * size
        sp = path.translated(d, d)
        if ow > 0:
            p.strokePath(sp, QPen(qcolor(st["shadow"], st["sa"]), ow * 2, Qt.SolidLine, Qt.RoundCap,
                                  Qt.RoundJoin))
        p.fillPath(sp, qcolor(st["shadow"], st["sa"]))
    if ow > 0 and not st.get("box") and not on_pill:
        p.strokePath(path, out_pen)
    if split > 0.05:  # word_in "glitch": cyan and red copies pulled apart, over the outline, under the letters
        p.fillPath(path.translated(-split, -split * 0.25), qcolor("#00E5FF", 0.85))
        p.fillPath(path.translated(split, split * 0.25), qcolor("#FF2D55", 0.85))
    fa = st["fill_alpha"]
    col = st["color"]
    word_hi_on = bool(st.get("word_highlight", True))
    hi_anim = str(st.get("hi_anim") or "instant")
    if words[j].get("kw") and mode != "karaoke" and not on_pill:  # keyword: its own colour
        col = st.get("kw_color") or (st["hi"] if st["hi"].lower() != st["color"].lower() else "#FFD400")
        fa = max(fa, 1.0)
    if word_hi_on and mode == "word" and j == k:
        if hi_anim == "smooth":
            aw = max(0.0, t - words[k]["s"])
            u = min(1.0, aw / 0.09)
            c_out = _lerp_color(qcolor(col, max(fa, 0.01)), qcolor(st["hi"], 1.0), u)
            p.fillPath(path, c_out)
            return
        col = st["hi"]
        fa = max(fa, 1.0) if st["fill_alpha"] == 0 else fa
    if mode == "karaoke" and not karaoke_rtl:
        w = words[j]
        frac = 1.0 if t >= w["e"] else (0.0 if t < w["s"] else (t - w["s"]) / max(0.01, w["e"] - w["s"]))
        p.fillPath(path, qcolor(col, fa))
        if frac > 0:
            br = path.boundingRect()
            p.save()
            p.setClipRect(QRectF(br.left() - 2, br.top() - size, (br.width() + 4) * frac, br.height() + size * 2))
            p.fillPath(path, qcolor(st["hi"], 1.0))
            p.restore()
        return
    if mode == "karaoke" and karaoke_rtl and t >= words[j]["s"]:
        col = st["hi"]
    if fa > 0:
        p.fillPath(path, qcolor(col, fa))
    elif mode == "word" and j == k:
        p.fillPath(path, qcolor(st["hi"], 1.0))


def has_motion(st):
    """True for the templates whose look is their motion (per-word entrances, exits, the sliding highlight, looping
    words): the exporter draws their moving moments at the video's own frame rate, not the coarse caption rate."""
    return (str(st.get("word_in") or "none") in WORD_INS or str(st.get("word_loop") or "none") in WORD_LOOPS
            or OUT_LEN.get(str(st.get("anim_out") or "none"), 0) > 0 or st.get("hi_anim") == "glide"
            or st.get("anim") in ("slam", "flicker"))


def anim_windows(st, cap):
    """[(start, end)] periods inside a caption where the picture moves (needs frame-by-frame export)."""
    out = []
    al = ANIM_LEN.get(st["anim"], 0)
    mode = st["mode"]
    if st["anim"] in LOOP_ANIMS or str(st.get("word_loop") or "none") in WORD_LOOPS:
        return [(cap["s"], cap["e"])]  # moves the whole time it is on screen
    win = str(st.get("word_in") or "none")
    if win in WORD_INS and mode not in ("single", "karaoke"):
        wl = WORD_IN_LEN[win]
        for j, w in enumerate(cap["words"]):
            s = cap["s"] if j == 0 else w["s"]
            out.append((s, s + wl))
    ol = OUT_LEN.get(str(st.get("anim_out") or "none"), 0.0)
    if ol > 0:
        out.append((cap["e"] - ol, cap["e"]))
    if mode == "word" and st.get("hi_anim") == "glide" and st.get("word_highlight", True):
        for w in cap["words"][1:]:
            out.append((w["s"], w["s"] + GLIDE_LEN))
    if mode == "single":
        for j, w in enumerate(cap["words"]):
            s = cap["s"] if j == 0 else w["s"]
            out.append((s, s + al))
    else:
        out.append((cap["s"], cap["s"] + al))
    if mode == "word" and st["anim"] in SCALE_ANIMS and st["hi_scale"] != 1.0:
        for w in cap["words"][1:]:
            out.append((w["s"], w["s"] + WORD_POP))
    if mode == "word" and st.get("hi_anim") == "smooth":
        for w in cap["words"]:
            out.append((w["s"], w["s"] + 0.10))
    if cap.get("emojis"):
        edur = float(st.get("emoji_anim_dur", 0.28))
        if (st.get("emoji_loop") or "none") != "none" and st.get("emoji_anim_loop", True):
            out.append((cap["s"], cap["e"]))
        else:
            if (st.get("emoji_anim") or "none") != "none":
                out.append((cap["s"], cap["s"] + edur))
            if (st.get("emoji_exit") or "none") != "none":
                out.append((cap["e"] - edur, cap["e"]))
    if mode == "karaoke":
        out.append((cap["s"], cap["e"]))  # continuous fill
    return [(max(a, cap["s"]), min(b, cap["e"])) for a, b in out if min(b, cap["e"]) > max(a, cap["s"])]


__all__ = ["draw_caption", "stretch_of", "resolve", "anim_windows", "sub_times", "make_font", "qcolor"]
