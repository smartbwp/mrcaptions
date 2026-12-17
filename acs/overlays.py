"""Layers on top of the video: text, logo / watermark, Subscribe button, arrow, chapter titles and a progress bar.
Same drawing for the preview and the export (each layer is one transparent picture shown from s to e)."""
import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPolygonF

from . import sequence as Q

KINDS = ("text", "title", "sticker", "ticker", "logo", "subscribe", "arrow", "emoji")


def new_layer(kind, t, total, **kw):
    lay = {"id": Q.new_id(), "kind": kind, "s": float(t), "e": float(min(total, t + 4.0)) if total else t + 4.0,
           "x": 0.5, "y": 0.2, "size": 1.0, "color": "#FFFFFF", "bg": "", "text": "", "img": "", "rot": 0,
           "flip_h": False, "flip_v": False, "font": "Montserrat", "weight": "bold", "align": "center",
           "outline": True, "shadow": False, "opacity": 1.0, "anim": "none", "exit_anim": "none",
           "loop_anim": "none", "anim_in_dur": 0.35, "anim_out_dur": 0.35, "anim_speed": 1.0,
           "anim_delay": 0.0, "anim_loop": True, "anim_loop_count": 0, "anim_dir": "auto",
           "anim_intensity": 1.0, "anim_ease": "ease_out", "anim_preset": "custom"}
    if kind == "logo":
        lay.update(x=0.9, y=0.08, size=0.6, s=0.0, e=float(total or 9999), opacity=0.9)
    if kind == "sticker":
        lay.update(x=0.5, y=0.5, size=1.0, sticker_id="stk_sub")
    if kind == "subscribe":
        lay.update(x=0.5, y=0.82, color="#FF0000", text="SUBSCRIBE")
    if kind == "arrow":
        lay.update(x=0.5, y=0.5, color="#FFD400")
    if kind == "emoji":
        lay.update(x=0.78, y=0.35)
    if kind == "title":
        lay.update(x=0.5, y=0.12, color="#FFFFFF", bg="#5BFF3A")
    if kind == "ticker":
        lay.update(x=0.5, y=0.92, size=1.0, height=0.08, color="#FFFFFF", bg="#B91C1C",
                   text="BREAKING NEWS  •  Latest Updates  •  Stay Tuned",
                   scroll_dir="left", scroll_speed=1.0, anim="scroll", opacity=0.95)
    lay.update(kw)
    return lay


_img_cache = {}


def _img(path):
    if path not in _img_cache:
        _img_cache[path] = QImage(path) if path and os.path.isfile(path) else QImage()
    return _img_cache[path]


def _font(px, bold=True, family="Montserrat"):
    f = QFont(family or "Montserrat")
    f.setPixelSize(max(4, int(px)))
    f.setBold(bool(bold))
    f.setStyleStrategy(QFont.PreferAntialias)
    return f


def layer_rect(lay, W, H):
    """Where a layer sits (video coordinates): centre (x, y) and its size."""
    u = min(W, H) * lay.get("size", 1.0)
    k = lay["kind"]
    if k in ("text", "title"):
        f = _font(u * (0.075 if k == "text" else 0.06), lay.get("weight", "bold") == "bold", lay.get("font", "Montserrat"))
        fm = QFontMetricsF(f)
        lines = (lay.get("text") or " ").split("\n")
        w = max(fm.horizontalAdvance(x) for x in lines) + u * (0.08 if lay.get("bg") else 0.02)
        h = fm.height() * len(lines) + u * (0.04 if lay.get("bg") else 0.0)
    elif k == "ticker":
        w = float(W)
        h = max(18.0, H * float(lay.get("height", 0.08)))
        return QRectF(0.0, max(0.0, min(H - h, lay.get("y", 0.92) * H - h / 2.0)), w, h)
    elif k == "sticker":
        w, h = u * 0.44, u * 0.25
    elif k == "logo":
        im = _img(lay.get("img"))
        w = u * 0.35
        h = w * (im.height() / im.width()) if not im.isNull() and im.width() else w
    elif k == "subscribe":
        w, h = u * 0.46, u * 0.11
    elif k == "arrow":
        w, h = u * 0.22, u * 0.12
    else:  # emoji
        w = h = u * 0.16
    return QRectF(lay["x"] * W - w / 2, lay["y"] * H - h / 2, w, h)


def _ease_val(u: float, mode: str) -> float:
    u = max(0.0, min(1.0, float(u)))
    if mode == "linear":
        return u
    if mode == "ease_in":
        return u * u * u
    if mode == "ease_in_out":
        return 4 * u * u * u if u < 0.5 else 1.0 - pow(-2 * u + 2, 3) / 2.0
    # ease_out (default)
    return 1.0 - pow(1.0 - u, 3)


def _anim_transform(lay, r, u, t):
    """Compute (dx, dy, sx, sy, rot_deg, op_mul, reveal_u, glow_amt) for entrance, exit & continuous animations."""
    import math as _m
    dx = dy = rot_d = glow_amt = 0.0
    sx = sy = op_mul = reveal_u = 1.0
    if t is None:
        return dx, dy, sx, sy, rot_d, op_mul, reveal_u, glow_amt

    s_t = float(lay.get("s", 0.0))
    e_t = float(lay.get("e", s_t + 4.0))
    delay = max(0.0, float(lay.get("anim_delay", 0.0)))
    local_t = float(t) - s_t - delay
    if local_t < 0.0:
        return 0.0, 0.0, 0.01, 0.01, 0.0, 0.0, 0.0, 0.0
    rem_t = max(0.0, e_t - float(t))

    in_dur = max(0.05, float(lay.get("anim_in_dur", 0.35)))
    out_dur = max(0.05, float(lay.get("anim_out_dur", 0.35)))
    spd = max(0.2, min(4.0, float(lay.get("anim_speed", 1.0))))
    inten = max(0.1, min(2.0, float(lay.get("anim_intensity", 1.0))))
    ease_m = str(lay.get("anim_ease") or "ease_out")
    dir_m = str(lay.get("anim_dir") or "auto")

    anim = str(lay.get("anim") or "none")
    exit_anim = str(lay.get("exit_anim") or "none")
    loop_anim = str(lay.get("loop_anim") or "none")
    # Legacy compatibility: anim=="pulse" or anim=="spin" maps to loop if loop_anim=="none"
    if loop_anim == "none" and anim in ("pulse", "spin"):
        loop_anim = anim
        anim = "none"

    dist = max(r.width(), r.height(), u * 0.25) * 0.65 * inten

    # A. Entrance Animation
    if anim != "none" and local_t < in_dur:
        p = _ease_val(local_t / in_dur, ease_m)
        inv = 1.0 - p
        if anim == "fade":
            op_mul *= p
        elif anim == "zoom_in":
            sc = max(0.05, 0.2 + 0.8 * p)
            sx *= sc; sy *= sc; op_mul *= min(1.0, p * 1.4)
        elif anim == "pop":
            raw = local_t / in_dur
            sc = (1.0 + 0.18 * inten * _m.sin(raw * _m.pi)) * (0.55 + 0.45 * p)
            sx *= sc; sy *= sc; op_mul *= min(1.0, p * 1.6)
        elif anim in ("slide_left", "slide_right", "slide_top", "slide_bottom", "slide"):
            d = dir_m if dir_m != "auto" else (anim.split("_")[1] if "_" in anim else "bottom")
            if d in ("left",):
                dx -= inv * dist
            elif d in ("right",):
                dx += inv * dist
            elif d in ("top", "up"):
                dy -= inv * dist
            else:
                dy += inv * dist
            op_mul *= min(1.0, p * 1.5)
        elif anim == "bounce_in":
            raw = local_t / in_dur
            sc = max(0.05, 1.0 - abs(_m.cos(raw * _m.pi * 2.5)) * (1.0 - raw) * 0.7 * inten)
            sx *= sc; sy *= sc; op_mul *= min(1.0, raw * 2.0)
        elif anim == "rotate_in":
            rot_d -= inv * 180.0 * inten
            sc = max(0.05, 0.35 + 0.65 * p)
            sx *= sc; sy *= sc; op_mul *= p
        elif anim == "flip_in":
            sx *= max(0.05, abs(_m.cos(inv * _m.pi * 0.5)))
            op_mul *= min(1.0, p * 1.5)
        elif anim == "elastic_in":
            raw = local_t / in_dur
            sc = max(0.05, 1.0 - pow(2.0, -7.0 * raw) * _m.cos(raw * _m.pi * 4.0) * inten * 0.8)
            sx *= sc; sy *= sc; op_mul *= min(1.0, raw * 2.5)
        elif anim == "reveal":
            reveal_u = p

    # B. Exit Animation
    if exit_anim != "none" and rem_t < out_dur:
        p = _ease_val(1.0 - rem_t / out_dur, ease_m)
        if exit_anim == "fade":
            op_mul *= max(0.0, 1.0 - p)
        elif exit_anim in ("zoom_out", "shrink_out"):
            sc = max(0.02, 1.0 - (0.95 if exit_anim == "shrink_out" else 0.75) * p)
            sx *= sc; sy *= sc; op_mul *= max(0.0, 1.0 - p)
        elif exit_anim == "pop":
            sc = max(0.05, 1.0 - 0.85 * p)
            sx *= sc; sy *= sc; op_mul *= max(0.0, 1.0 - p * 0.9)
        elif exit_anim in ("slide_left", "slide_right", "slide_top", "slide_bottom"):
            d = dir_m if dir_m != "auto" else exit_anim.split("_")[1]
            if d == "left":
                dx -= p * dist
            elif d == "right":
                dx += p * dist
            elif d in ("top", "up"):
                dy -= p * dist
            else:
                dy += p * dist
            op_mul *= max(0.0, 1.0 - p)
        elif exit_anim == "bounce_out":
            sc = max(0.05, (1.0 - p) * (1.0 + 0.25 * inten * _m.sin(p * _m.pi * 3.0)))
            sx *= sc; sy *= sc; op_mul *= max(0.0, 1.0 - p)
        elif exit_anim == "rotate_out":
            rot_d += p * 180.0 * inten
            sc = max(0.05, 1.0 - 0.7 * p)
            sx *= sc; sy *= sc; op_mul *= max(0.0, 1.0 - p)
        elif exit_anim == "flip_out":
            sx *= max(0.05, abs(_m.cos(p * _m.pi * 0.5)))
            op_mul *= max(0.0, 1.0 - p)

    # C. Continuous / Loop Animation
    loop_on = bool(lay.get("anim_loop", True))
    loop_cnt = int(lay.get("anim_loop_count", 0) or 0)
    cycle = local_t * spd
    if loop_on and loop_anim != "none" and (loop_cnt <= 0 or cycle < loop_cnt):
        ang = cycle * 2.0 * _m.pi
        if loop_anim == "pulse":
            sc = 1.0 + 0.08 * inten * _m.sin(ang)
            sx *= sc; sy *= sc
        elif loop_anim == "bounce":
            dy -= abs(_m.sin(ang)) * u * 0.05 * inten
        elif loop_anim == "shake":
            dx += _m.sin(ang * 3.0) * u * 0.025 * inten
            rot_d += _m.cos(ang * 3.0) * 3.0 * inten
        elif loop_anim == "swing":
            rot_d += _m.sin(ang) * 12.0 * inten
        elif loop_anim == "wobble":
            dx += _m.sin(ang) * u * 0.03 * inten
            rot_d += _m.sin(ang * 2.0) * 7.0 * inten
        elif loop_anim == "spin":
            rot_d += (cycle * 360.0) % 360.0
        elif loop_anim == "float":
            dy += _m.sin(ang * 0.7) * u * 0.035 * inten
        elif loop_anim == "blink":
            op_mul *= 0.35 + 0.65 * (0.5 + 0.5 * _m.sin(ang * 1.5))
        elif loop_anim == "heartbeat":
            ph = cycle % 1.0
            beat = _m.sin(ph * 4.0 * _m.pi) * (1.0 if ph < 0.5 else 0.25)
            sc = 1.0 + 0.12 * inten * max(0.0, beat)
            sx *= sc; sy *= sc
        elif loop_anim == "glow":
            glow_amt = 0.5 + 0.5 * _m.sin(ang)
        elif loop_anim == "rubber_band":
            stretch = 0.14 * inten * _m.sin(ang * 1.5)
            sx *= max(0.5, 1.0 + stretch)
            sy *= max(0.5, 1.0 - stretch * 0.85)

    return dx, dy, sx, sy, rot_d, op_mul, reveal_u, glow_amt


def draw_layer(p, lay, W, H, t=None):
    r = layer_rect(lay, W, H)
    u = min(W, H) * lay.get("size", 1.0)
    k = lay["kind"]
    col = QColor(lay.get("color") or "#FFFFFF")
    op = max(0.0, min(1.0, float(lay.get("opacity", 1.0))))
    local_t = max(0.0, (float(t) - float(lay.get("s", 0.0)))) if t is not None else 0.5

    dx, dy, sx, sy, rot_d, op_mul, reveal_u, glow_amt = _anim_transform(lay, r, u, t)
    op *= op_mul
    if op <= 0.002:
        return

    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.setOpacity(op)
    if dx or dy:
        p.translate(dx, dy)
    if lay.get("rot") or rot_d or lay.get("flip_h") or lay.get("flip_v") or sx != 1.0 or sy != 1.0:
        p.translate(r.center())
        if lay.get("rot") or rot_d:
            p.rotate(float(lay.get("rot", 0.0)) + rot_d)
        fh = -1.0 if lay.get("flip_h") else 1.0
        fv = -1.0 if lay.get("flip_v") else 1.0
        p.scale(fh * sx, fv * sy)
        p.translate(-r.center())
    if reveal_u < 0.999:
        p.setClipRect(QRectF(r.left(), r.top(), r.width() * max(0.01, reveal_u), r.height()))
    if k == "sticker":
        from . import stickers as STK
        if glow_amt > 0.05:
            p.save()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(22, 217, 74, int(55 * glow_amt)))
            p.drawEllipse(r.adjusted(-6, -6, 6, 6))
            p.restore()
        STK.draw_sticker(p, lay.get("sticker_id") or "", r, t=local_t, custom_path=lay.get("img") or "")
    elif k in ("text", "title"):
        f = _font(u * (0.075 if k == "text" else 0.06), lay.get("weight", "bold") == "bold", lay.get("font", "Montserrat"))
        fm = QFontMetricsF(f)
        if lay.get("bg"):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(lay["bg"]))
            p.drawRoundedRect(r, u * 0.02, u * 0.02)
        y = r.top() + (u * 0.02 if lay.get("bg") else 0) + fm.ascent()
        align = lay.get("align", "center")
        for line in (lay.get("text") or "").split("\n"):
            path = QPainterPath()
            path.addText(QPointF(0, 0), f, line)
            lw = fm.horizontalAdvance(line)
            if align == "left":
                x = r.left() + u * 0.02
            elif align == "right":
                x = r.right() - lw - u * 0.02
            else:
                x = r.center().x() - lw / 2
            path.translate(x, y)
            if lay.get("shadow"):
                sp = QPainterPath(path)
                sp.translate(u * 0.008, u * 0.008)
                p.fillPath(sp, QColor(0, 0, 0, 175))
            if lay.get("outline", not lay.get("bg")):
                p.strokePath(path, QPen(QColor(0, 0, 0, 230), u * 0.012, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.fillPath(path, QColor("#000000") if (lay.get("bg") and col.name().lower() == lay["bg"].lower()) else col)
            y += fm.height()
    elif k == "ticker":
        bg_c = QColor(lay.get("bg") or "#B91C1C")
        p.setPen(Qt.NoPen)
        p.setBrush(bg_c)
        p.drawRect(r)
        p.setBrush(QColor("#16D94A" if bg_c.name().lower() == "#16191c" else "#ffffff"))
        p.setOpacity(op * 0.25)
        p.drawRect(QRectF(r.left(), r.top(), r.width(), max(1.5, r.height() * 0.06)))
        p.setOpacity(op)
        f = _font(r.height() * 0.54, lay.get("weight", "bold") == "bold", lay.get("font", "Montserrat"))
        fm = QFontMetricsF(f)
        txt = (lay.get("text") or "BREAKING NEWS") + "   •   "
        tw = max(40.0, fm.horizontalAdvance(txt))
        spd = max(0.2, float(lay.get("scroll_speed", 1.0))) * max(60.0, W * 0.14)
        shift = (local_t * spd) % tw
        x = -shift if lay.get("scroll_dir", "left") == "left" else (shift - tw)
        p.save()
        p.setClipRect(r)
        p.setFont(f)
        p.setPen(col)
        while x < r.right() + tw:
            p.drawText(QRectF(x, r.top(), tw + 12, r.height()), Qt.AlignLeft | Qt.AlignVCenter, txt)
            x += tw
        p.restore()
    elif k == "sticker":
        w, h = u * 0.44, u * 0.25
    elif k == "logo":
        im = _img(lay.get("img"))
        if not im.isNull():
            p.setOpacity(lay.get("opacity", 0.9))
            p.drawImage(r, im)
    elif k == "subscribe":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(r, r.height() * 0.22, r.height() * 0.22)
        f = _font(r.height() * 0.45)
        p.setFont(f)
        p.setPen(QColor("#FFFFFF"))
        bell = QRectF(r.left() + r.height() * 0.2, r.top(), r.height() * 0.8, r.height())
        p.drawText(QRectF(r.left() + r.height() * 0.6, r.top(), r.width() - r.height() * 0.6, r.height()),
                   Qt.AlignCenter, lay.get("text") or "SUBSCRIBE")
        p.setFont(_font(r.height() * 0.5, False))
        p.drawText(bell, Qt.AlignCenter, "🔔")
    elif k == "arrow":
        w, h = r.width(), r.height()
        x0, y0 = r.left(), r.top()
        poly = QPolygonF([QPointF(x0, y0 + h * 0.32), QPointF(x0 + w * 0.6, y0 + h * 0.32), QPointF(x0 + w * 0.6, y0),
                          QPointF(x0 + w, y0 + h * 0.5), QPointF(x0 + w * 0.6, y0 + h),
                          QPointF(x0 + w * 0.6, y0 + h * 0.68), QPointF(x0, y0 + h * 0.68)])
        p.setPen(QPen(QColor(0, 0, 0, 220), u * 0.01, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(col)
        p.drawPolygon(poly)
    else:
        f = QFont("Segoe UI Emoji")
        f.setPixelSize(max(4, int(r.height() * 0.8)))
        p.setFont(f)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(r, Qt.AlignCenter, lay.get("text") or "🔥")
    p.restore()


def chapter_layers(chapters, total):
    """Each chapter shows its title for 3 s at its start."""
    out = []
    for c in sorted(chapters, key=lambda c: c["t"]):
        if c.get("title"):
            out.append(new_layer("title", c["t"], total, text=c["title"], e=min(total, c["t"] + 3.0), id="ch"))
    return out


def all_layers(ov, total):
    return list(ov.get("layers", [])) + chapter_layers(ov.get("chapters", []), total)


def draw_all(p, ov, t, W, H, total, layer_filter=None, include_extras=True):
    """Preview: everything visible at time t (optionally filtered for below/above B-roll compositing)."""
    for lay in all_layers(ov, total):
        if layer_filter is not None and not layer_filter(lay):
            continue
        if lay["s"] <= t < lay["e"]:
            draw_layer(p, lay, W, H, t=t)
    if not include_extras:
        return
    pb = ov.get("progress") or {}
    if pb.get("on") and total > 0:
        hh = max(4.0, H * pb.get("h", 0.008))
        y = 0 if pb.get("top") else H - hh
        p.fillRect(QRectF(0, y, W, hh), QColor(0, 0, 0, 90))
        p.fillRect(QRectF(0, y, W * min(1.0, t / total), hh), QColor(pb.get("color") or "#5BFF3A"))


def export_inputs(ov, W, H, total, work, first_input, fps,
                  layer_filter=None, in_label="vin", out_label="vout", include_extras=True, tag=""):
    """FFmpeg inputs + filter steps that put the layers and the progress bar on [in_label] -> [out_label]."""
    args, steps = [], []
    n = first_input
    cur = in_label
    for i, lay in enumerate(all_layers(ov, total)):
        if layer_filter is not None and not layer_filter(lay):
            continue
        s, e = max(0.0, lay["s"]), min(total, lay["e"])
        if e <= s:
            continue
        if lay.get("kind") == "ticker" and (lay.get("anim") or "scroll") == "scroll":
            # Render static ticker bar background + scrolling text strip for smooth FFmpeg export
            r = layer_rect(lay, W, H)
            bh = max(18, int(round(r.height())))
            bg_im = QImage(W, bh, QImage.Format_ARGB32_Premultiplied)
            bg_im.fill(Qt.transparent)
            bp = QPainter(bg_im)
            bp.setOpacity(max(0.0, min(1.0, float(lay.get("opacity", 0.95)))))
            bp.fillRect(0, 0, W, bh, QColor(lay.get("bg") or "#B91C1C"))
            bp.end()
            f_bg = os.path.join(work, "%sticker_bg%03d.png" % (tag, i))
            bg_im.save(f_bg, "PNG")
            fnt = _font(bh * 0.54, lay.get("weight", "bold") == "bold", lay.get("font", "Montserrat"))
            fm = QFontMetricsF(fnt)
            txt = (lay.get("text") or "BREAKING NEWS") + "   •   "
            tw = max(40, int(round(fm.horizontalAdvance(txt))))
            strip_w = max(W + tw, tw * 3)
            st_im = QImage(strip_w, bh, QImage.Format_ARGB32_Premultiplied)
            st_im.fill(Qt.transparent)
            sp = QPainter(st_im)
            sp.setRenderHint(QPainter.TextAntialiasing, True)
            sp.setFont(fnt)
            sp.setPen(QColor(lay.get("color") or "#FFFFFF"))
            x0 = 0
            while x0 < strip_w:
                sp.drawText(QRectF(x0, 0, tw + 8, bh), Qt.AlignLeft | Qt.AlignVCenter, txt)
                x0 += tw
            sp.end()
            f_st = os.path.join(work, "%sticker_st%03d.png" % (tag, i))
            st_im.save(f_st, "PNG")
            spd = max(0.2, float(lay.get("scroll_speed", 1.0))) * max(60.0, W * 0.14)
            y_pos = int(round(r.top()))
            x_expr = f"-mod((t-{s:.3f})*{spd:.1f}\\,{tw})" if lay.get("scroll_dir", "left") == "left" else f"mod((t-{s:.3f})*{spd:.1f}\\,{tw})-{tw}"
            args += ["-loop", "1", "-framerate", "%.3f" % fps, "-t", "%.3f" % total, "-i", f_bg]
            args += ["-loop", "1", "-framerate", "%.3f" % fps, "-t", "%.3f" % total, "-i", f_st]
            steps.append("[%d:v]format=rgba[%stb%d];[%d:v]format=rgba[%sts%d];[%s][%stb%d]overlay=0:%d:enable='between(t,%.3f,%.3f)'[%sob%d];[%sob%d][%sts%d]overlay=x='%s':y=%d:enable='between(t,%.3f,%.3f)'[%so%d]"
                         % (n, tag, i, n + 1, tag, i, cur, tag, i, y_pos, s, e - 0.001, tag, i, tag, i, tag, i, x_expr, y_pos, s, e - 0.001, tag, i))
            cur = "%so%d" % (tag, i)
            n += 2
            continue
        has_ent_exit = (lay.get("anim") not in (None, "", "none")) or (lay.get("exit_anim") not in (None, "", "none"))
        has_loop = bool(lay.get("anim_loop", True)) and (lay.get("loop_anim") not in (None, "", "none"))
        is_stk_anim = False
        if lay.get("kind") == "sticker":
            from . import stickers as STK
            sm = STK.get_meta(lay.get("sticker_id") or "")
            is_stk_anim = bool((sm and sm[3]) or STK.is_animated_file(lay.get("img") or ""))
        if is_stk_anim or has_ent_exit or has_loop:
            span_dur = max(0.2, e - s)
            exp_fps = 15
            if has_ent_exit or (has_loop and int(lay.get("anim_loop_count", 0) or 0) > 0) or lay.get("kind") != "sticker":
                # Exact span render so animated text, titles, logos, & stickers match preview 1:1
                n_frames = max(2, min(450, int(round(span_dur * exp_fps))))
                pat = os.path.join(work, "%sstk_%03d_%%04d.png" % (tag, i))
                for fk in range(n_frames):
                    im = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
                    im.fill(Qt.transparent)
                    p = QPainter(im)
                    draw_layer(p, lay, W, H, t=s + (fk / float(exp_fps)))
                    p.end()
                    im.save(pat % fk, "PNG")
                args += ["-framerate", str(exp_fps), "-i", pat]
                steps.append("[%d:v]format=rgba,setpts=PTS-STARTPTS+%.3f/TB[%sly%d];[%s][%sly%d]overlay=0:0:enable='between(t,%.3f,%.3f)':eof_action=pass[%so%d]"
                             % (n, s, tag, i, cur, tag, i, s, e - 0.001, tag, i))
            else:
                pat = os.path.join(work, "%sstk_%03d_%%02d.png" % (tag, i))
                for fk in range(12):
                    im = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
                    im.fill(Qt.transparent)
                    p = QPainter(im)
                    draw_layer(p, lay, W, H, t=s + fk / 12.0)
                    p.end()
                    im.save(pat % fk, "PNG")
                args += ["-framerate", "12", "-stream_loop", "-1", "-t", "%.3f" % total, "-i", pat]
                steps.append("[%d:v]format=rgba[%sly%d];[%s][%sly%d]overlay=0:0:enable='between(t,%.3f,%.3f)'[%so%d]"
                             % (n, tag, i, cur, tag, i, s, e - 0.001, tag, i))
            cur = "%so%d" % (tag, i)
            n += 1
            continue
        im = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        im.fill(Qt.transparent)
        p = QPainter(im)
        draw_layer(p, lay, W, H, t=(s + e) * 0.5)
        p.end()
        f = os.path.join(work, "%slayer%03d.png" % (tag, i))
        im.save(f, "PNG")
        args += ["-loop", "1", "-framerate", "%.3f" % fps, "-t", "%.3f" % total, "-i", f]
        steps.append("[%d:v]format=rgba[%sly%d];[%s][%sly%d]overlay=0:0:enable='between(t,%.3f,%.3f)'[%so%d]"
                     % (n, tag, i, cur, tag, i, s, e - 0.001, tag, i))
        cur = "%so%d" % (tag, i)
        n += 1
    pb = (ov.get("progress") or {}) if include_extras else {}
    if pb.get("on") and total > 0:
        hh = Q._even(max(4, int(H * pb.get("h", 0.008))))
        y = 0 if pb.get("top") else H - hh
        col = (pb.get("color") or "#5BFF3A").replace("#", "0x")
        steps.append("color=c=black@0.35:s=%dx%d:r=%.3f:d=%.3f,format=rgba[pbb];[%s][pbb]overlay=0:%d[pq]"
                     % (W, hh, fps, total, cur, y))
        steps.append("color=c=%s:s=%dx%d:r=%.3f:d=%.3f[pbf];[pq][pbf]overlay=x='-w+w*t/%.3f':y=%d[pb]"
                     % (col, W, hh, fps, total, total, y))
        cur = "pb"
    steps.append("[%s]null[%s]" % (cur, out_label))
    return args, ";".join(steps), n


def chapters_text(chapters):
    def fmt(t):
        t = int(t)
        return "%d:%02d:%02d" % (t // 3600, t // 60 % 60, t % 60) if t >= 3600 else "%d:%02d" % (t // 60, t % 60)
    cs = sorted(chapters, key=lambda c: c["t"])
    if cs and cs[0]["t"] > 0.5:
        cs = [{"t": 0, "title": "Intro"}] + cs
    return "\n".join("%s %s" % (fmt(c["t"]), c.get("title", "")) for c in cs)
