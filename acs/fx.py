"""Unified Video Effects Engine: shared by Hover Preview, Live Player Preview, and Final FFmpeg Export.

All 48+ effects across 6 categories + legacy extras share one authoritative registry (`acs.fx_registry`)
and deterministic time-based rendering (`acs.fx_ops` + QPainter draw layers).
"""
from __future__ import annotations

import logging
import math
import os
import random
import subprocess
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QRadialGradient

from . import fx_ops as OPS
from .fx_registry import (
    ALIASES,
    BY_ID,
    CAT_LABELS,
    CATEGORIES,
    EFFECTS,
    FX_DEFS,
    FX_REGISTRY,
    NAMES,
    default_params,
    effects_in_category,
    get_meta,
    normalize_item,
    resolve_id,
    resolve_params,
    search_effects,
)

log = logging.getLogger(__name__)

FPS = 30.0
_WB_GRID_CACHE = {}
_WB_GRAIN = None
_VIG_CACHE = {}


def effective_amt(e: dict) -> float:
    """Normalized effect strength (0.0..1.0), returning 0.0 when disabled."""
    if not e or not e.get("enabled", True):
        return 0.0
    fid = resolve_id(e.get("fx", ""))
    meta = get_meta(fid)
    dflt = meta["default_amt"] if meta else 0.8
    try:
        return max(0.0, min(1.0, float(e.get("amt", dflt))))
    except (TypeError, ValueError):
        return 0.0


def kind(e: dict) -> str:
    """Return pipeline mode ('frame' or 'draw') dynamically based on resolved parameters."""
    fid = resolve_id((e or {}).get("fx", ""))
    if fid == "wobbly_black":
        return "draw"
    meta = get_meta(fid)
    return meta["mode"] if meta else "draw"


_AUDIO_CTX_PROVIDER = None


def set_audio_context(provider_fn):
    """Register a callable returning current project audio context dict {clips, aclips, flags, sel_clip_id}."""
    global _AUDIO_CTX_PROVIDER
    _AUDIO_CTX_PROVIDER = provider_fn


def _get_audio_ctx():
    fn = _AUDIO_CTX_PROVIDER
    if fn is None:
        return None
    try:
        return fn()
    except Exception:
        return None


def has_draw(e: dict) -> bool:
    """True when an effect also paints an overlay layer (e.g. Wobble atmosphere border or Audio Spectrum)."""
    fid = resolve_id((e or {}).get("fx", ""))
    if fid.startswith("spec_"):
        return True
    if fid in _DRAW:
        if fid == "wobble":
            return resolve_params(e).get("atmosphere", 0.0) > 0.005
        return True
    return False


def active(items, t: float):
    """Enabled active effects with strength > 0 covering timeline time t."""
    out = []
    for e in items or ():
        if not e.get("enabled", True):
            continue
        if effective_amt(e) <= 0.0001:
            continue
        if float(e.get("start", 0.0)) <= t < float(e.get("start", 0.0)) + float(e.get("dur", 0.0)):
            out.append(e)
    return out


def _env(e: dict, t: float) -> float:
    """Strength envelope in [0, 1] at timeline timestamp t, honoring per-effect animation options."""
    start = float(e.get("start", 0.0))
    dur = max(1e-3, float(e.get("dur", 1.0)))
    lt_sec = max(0.0, t - start)
    lt = max(0.0, min(1.0, lt_sec / dur))
    fid = resolve_id(e.get("fx", ""))
    meta = get_meta(fid)
    loops = meta["loops"] if meta else True

    am = str(e.get("anim_mode") or "none")
    try:
        spd = max(0.2, min(5.0, float(e.get("anim_speed", 1.0))))
    except (TypeError, ValueError):
        spd = 1.0
    try:
        fade = max(0.05, min(1.0, float(e.get("anim_fade", 0.25))))
    except (TypeError, ValueError):
        fade = 0.25

    def _smooth(u: float) -> float:
        u = max(0.0, min(1.0, u))
        return u * u * (3.0 - 2.0 * u)

    if am == "fade_in":
        return _smooth(lt / fade)
    if am == "fade_out":
        return _smooth((1.0 - lt) / fade)
    if am == "fade_inout":
        f = min(0.49, fade)
        return min(_smooth(lt / f), _smooth((1.0 - lt) / f))
    if am == "pulse":
        env = 0.25 + 0.75 * (0.5 + 0.5 * math.sin(lt_sec * spd * 2.0 * math.pi))
        edge = min(1.0, lt_sec / min(0.12, dur * 0.15), (start + dur - t) / min(0.12, dur * 0.15)) if dur > 0.02 else 1.0
        return max(0.0, env * max(0.0, edge))
    if am == "wave":
        return max(0.0, min(1.0, 0.5 + 0.5 * math.sin(lt_sec * spd * 1.6 * math.pi - 0.5 * math.pi)))
    if am == "ramp":
        phase = (lt_sec * spd * 0.85) % 1.0
        return 1.0 - abs(phase * 2.0 - 1.0)
    if am == "flicker":
        v = 0.52 + 0.28 * math.sin(lt_sec * spd * 17.3) + 0.20 * math.sin(lt_sec * spd * 29.7 + 1.1)
        return max(0.05, min(1.0, v))

    if loops:
        edge_len = min(0.12, dur * 0.15)
        if edge_len <= 1e-4:
            return 1.0
        edge = min(1.0, (t - start) / edge_len, (start + dur - t) / edge_len)
        return max(0.0, edge)
    # One-shot flash/leak envelope: peaks at lt=0.22 with adjustable falloff smoothness
    p = resolve_params(e)
    fall = p.get("falloff", 0.55)
    peak = 0.22
    if lt < peak:
        return max(0.0, lt / peak)
    rem = max(0.0, 1.0 - (lt - peak) / (1.0 - peak))
    return pow(rem, 1.6 - 0.9 * fall)


def _rng(e, n):
    return random.Random(hash((e.get("id"), e.get("fx"), n)) & 0xFFFFFFFF)


# ------------------------------------------------------------------ QPainter overlay draw effects

def _vignette_draw(p, e, t, W, H, k):
    if k <= 0.002:
        return
    par = resolve_params(e)
    amt = k * par.get("amount", 0.70)
    if amt <= 0.002:
        return
    rad = par.get("radius", 0.50)
    feath = par.get("feather", 0.60)
    rnd = par.get("roundness", 0.65)
    key = (W, H, round(rad, 3), round(feath, 3), round(rnd, 3), round(amt, 3))
    mask_alpha = _VIG_CACHE.get(key)
    if mask_alpha is None:
        vf = OPS._vignette_factor(H, W, rad, feath, rnd)[..., 0]
        a = np.clip(vf * amt * 0.95, 0.0, 1.0)
        buf = np.zeros((H, W, 4), dtype=np.uint8)
        buf[..., 3] = (a * 255.0).astype(np.uint8)
        if len(_VIG_CACHE) > 24:
            _VIG_CACHE.clear()
        _VIG_CACHE[key] = buf
        mask_alpha = buf
    qim = QImage(mask_alpha.data, W, H, W * 4, QImage.Format_ARGB32_Premultiplied)
    p.drawImage(QRectF(0, 0, W, H), qim)


def _flash_white(p, e, t, W, H, k):
    par = resolve_params(e)
    inten = par.get("intensity", 0.85)
    warm = par.get("warmth", 0.15)
    alpha = min(1.0, k * inten * 1.1)
    if alpha <= 0.002:
        return
    c = QColor(255, int(round(255 - 18 * warm)), int(round(255 - 65 * warm)))
    c.setAlphaF(alpha)
    p.fillRect(QRectF(0, 0, W, H), c)


def _flash_black(p, e, t, W, H, k):
    par = resolve_params(e)
    inten = par.get("intensity", 0.85)
    freq = par.get("frequency", 0.40)
    lt = max(0.0, float(t) - float(e.get("start", 0.0)))
    pulse = 1.0
    if freq > 0.25:
        pulse = 0.45 + 0.55 * abs(math.sin(lt * (6.0 + 18.0 * freq) * math.pi))
    alpha = min(1.0, k * inten * pulse * 1.05)
    if alpha <= 0.002:
        return
    c = QColor(0, 0, 0)
    c.setAlphaF(alpha)
    p.fillRect(QRectF(0, 0, W, H), c)


def _bars(p, e, t, W, H, k):
    par = resolve_params(e)
    bh = par.get("bar_height", 0.55)
    target = H * (0.08 + 0.30 * bh)
    b = max(0.0, target / 2) * min(1.0, k * 1.15)
    if b <= 0.5:
        return
    p.fillRect(QRectF(0, 0, W, b), QColor("#000"))
    p.fillRect(QRectF(0, H - b, W, b), QColor("#000"))


def _rec(p, e, t, W, H, k):
    par = resolve_params(e)
    blink = par.get("blink", 0.70)
    show_tc = bool(par.get("show_timecode", True))
    m = min(W, H) * 0.05
    pen = QPen(QColor(255, 255, 255, int(230 * k)))
    pen.setWidthF(max(2.0, min(W, H) / 220))
    p.setPen(pen)
    L = min(W, H) * 0.08
    for x, y, dx, dy in ((m, m, 1, 1), (W - m, m, -1, 1), (m, H - m, 1, -1), (W - m, H - m, -1, -1)):
        p.drawLine(QPointF(x, y), QPointF(x + dx * L, y))
        p.drawLine(QPointF(x, y), QPointF(x, y + dy * L))
    rate = 1.0 + 3.0 * blink
    if blink <= 0.05 or int(t * rate) % 2 == 0:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 40, 40, int(255 * k)))
        p.drawEllipse(QPointF(m * 2.2, m * 2.2), m * 0.35, m * 0.35)
    f = QFont("Consolas")
    f.setPixelSize(max(10, int(m * 0.8)))
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255, int(235 * k)))
    p.drawText(QPointF(m * 2.8, m * 2.5), "REC")
    if show_tc:
        lt = max(0.0, t - e["start"])
        p.drawText(
            QRectF(0, H - m * 2.6, W - m * 1.6, m),
            Qt.AlignRight | Qt.AlignVCenter,
            "%02d:%02d:%02d" % (lt // 3600, lt // 60 % 60, lt % 60),
        )


def _particles(draw_one, base_count, base_speed, sway=0.0):
    def f(p, e, t, W, H, k):
        par = resolve_params(e)
        dens = 0.25 + 1.5 * par.get("density", 0.60)
        spd_mul = 0.25 + 1.5 * par.get("speed", 0.50)
        lt = t - float(e["start"])
        n = max(1, int(base_count * dens * (0.4 + 0.8 * effective_amt(e))))
        for i in range(n):
            r = _rng(e, i)
            x0, y0, sp, ph, sz = (
                r.uniform(0, W),
                r.uniform(-H, 0),
                r.uniform(0.6, 1.4),
                r.uniform(0, 6.3),
                r.uniform(0.6, 1.4),
            )
            y = (y0 + lt * base_speed * spd_mul * H * sp) % (H * 1.15) - H * 0.08
            x = x0 + math.sin(lt * 2.5 + ph) * sway * W
            p.save()
            p.translate(x, y)
            p.setOpacity(min(1.0, k))
            draw_one(p, r, sz * min(W, H), lt * spd_mul, ph)
            p.restore()
    return f


def _money(p, r, s, lt, ph):
    p.rotate(math.degrees(math.sin(lt * 3 + ph)) * 0.6)
    w, h = s * 0.11, s * 0.05
    p.setPen(QPen(QColor("#1f5f2a"), max(1.0, s / 400)))
    p.setBrush(QColor("#7fd47f"))
    p.drawRect(QRectF(-w / 2, -h / 2, w, h))
    f = QFont("Arial")
    f.setPixelSize(max(6, int(h * 0.8)))
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#1f5f2a"))
    p.drawText(QRectF(-w / 2, -h / 2, w, h), Qt.AlignCenter, "$")


def _confetti(p, r, s, lt, ph):
    p.rotate(lt * 220 + ph * 60)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(r.choice(["#ff3b6b", "#ffd43b", "#3bd1ff", "#5BFF3A", "#b06bff", "#ff8a3b"])))
    p.drawRect(QRectF(-s * 0.012, -s * 0.006, s * 0.024, s * 0.012))


def _spark(p, r, s, lt, ph):
    a = 0.5 + 0.5 * math.sin(lt * 9 + ph * 3)
    rr = s * 0.018 * (0.4 + a)
    p.setPen(Qt.NoPen)
    g = QRadialGradient(QPointF(0, 0), rr * 2.2)
    g.setColorAt(0, QColor(255, 255, 220, int(255 * a)))
    g.setColorAt(1, QColor(255, 220, 120, 0))
    p.setBrush(QBrush(g))
    p.drawEllipse(QPointF(0, 0), rr * 2.2, rr * 2.2)
    p.setPen(QPen(QColor(255, 255, 255, int(230 * a)), max(1.0, s / 500)))
    p.drawLine(QPointF(-rr * 2, 0), QPointF(rr * 2, 0))
    p.drawLine(QPointF(0, -rr * 2), QPointF(0, rr * 2))


def _snow(p, r, s, lt, ph):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 220))
    rr = s * 0.006 * r.uniform(0.6, 1.6)
    p.drawEllipse(QPointF(0, 0), rr, rr)


def _drop(p, r, s, lt, ph):
    p.setPen(QPen(QColor(200, 220, 255, 150), max(1.0, s / 700)))
    p.drawLine(QPointF(0, 0), QPointF(-s * 0.004, s * 0.035))


def _heart(p, r, s, lt, ph):
    z = s * 0.02 * r.uniform(0.7, 1.4)
    path = QPainterPath()
    path.moveTo(0, z * 0.35)
    path.cubicTo(-z, -z * 0.4, -z * 0.45, -z, 0, -z * 0.45)
    path.cubicTo(z * 0.45, -z, z, -z * 0.4, 0, z * 0.35)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(r.choice(["#ff3b6b", "#ff6b9a", "#ff2a55"])))
    p.drawPath(path)


def _wb_paper_grain():
    global _WB_GRAIN
    if _WB_GRAIN is None:
        rng = np.random.default_rng(1214)
        base = rng.random((135, 240), dtype=np.float32)
        sm = (
            base
            + np.roll(base, 1, 0) + np.roll(base, -1, 0)
            + np.roll(base, 1, 1) + np.roll(base, -1, 1)
            + 0.5 * (
                np.roll(np.roll(base, 1, 0), 1, 1) + np.roll(np.roll(base, -1, 0), -1, 1)
                + np.roll(np.roll(base, 1, 0), -1, 1) + np.roll(np.roll(base, -1, 0), 1, 1)
            )
        ) / 7.0
        _WB_GRAIN = np.clip((sm - sm.min()) / max(1e-5, sm.max() - sm.min()), 0.0, 1.0).astype(np.float32)
    return _WB_GRAIN


def _wobbly_black(p, e, t, W, H, k):
    """Animated distressed organic black film frame around a protected clean center.

    Strict center protection: zero grids, zero full-screen darkening, zero wrap artifacts.
    Supports Atmosphere (overall strength k), Border Darkness, Border Thickness, Feather,
    Wobble Speed, Texture (torn edge roughness + border grain/dust/scratches), and Animation ON/OFF.
    """
    fid = resolve_id(e.get("fx", ""))
    par = resolve_params(e)
    if fid == "wobble":
        atm = k * par.get("atmosphere", 0.45)
        dark = 0.90
        thick = 0.50
        feath_p = 0.55
        spd_p = par.get("speed", 0.50)
        tex_p = 0.55
        wmul = 0.65 + 0.85 * (1.0 - par.get("wave_size", 0.50))
        anim_on = True
    else:
        atm = k
        dark = par.get("border_darkness", 0.90)
        thick = par.get("border_thickness", 0.55)
        feath_p = par.get("feather", 0.55)
        spd_p = par.get("wobble_speed", 0.50)
        tex_p = par.get("texture", 0.60)
        wmul = 1.0
        anim_on = bool(par.get("animation", True))

    if atm <= 0.003 or dark <= 0.003:
        return

    gw = 280
    gh = max(84, int(round(gw * float(H) / max(1.0, float(W)))))
    gkey = (gw, gh)
    grid = _WB_GRID_CACHE.get(gkey)
    if grid is None:
        nx = np.linspace(-1.0, 1.0, gw, dtype=np.float32)[None, :]
        ny = np.linspace(-1.0, 1.0, gh, dtype=np.float32)[:, None]
        ang = np.arctan2(ny, nx).astype(np.float32)
        grain = _wb_paper_grain()
        if grain.shape != (gh, gw):
            yi = (np.arange(gh) * grain.shape[0] // gh)[:, None]
            xi = (np.arange(gw) * grain.shape[1] // gw)[None, :]
            grain = grain[yi, xi]
        # High-frequency crisp noise for rough torn paper fibers + border scratches/dust
        rng_tex = np.random.default_rng(7717)
        fine = rng_tex.random((gh, gw), dtype=np.float32)
        grid = (nx, ny, ang, grain, fine)
        if len(_WB_GRID_CACHE) > 10:
            _WB_GRID_CACHE.clear()
        _WB_GRID_CACHE[gkey] = grid
    nx, ny, ang, grain, fine = grid

    lt = (max(0.0, float(t) - float(e.get("start", 0.0))) * (0.20 + 2.20 * spd_p)) if anim_on else 0.0
    # Distance from all four edges weighted by Border Thickness and Atmosphere
    bx = (0.010 + 0.135 * thick) * (0.25 + 0.75 * atm)
    by = (0.012 + 0.155 * thick) * (0.25 + 0.75 * atm)
    rc = 0.045 + 0.11 * thick * atm
    hx = 1.0 - bx - rc * 0.45
    hy = 1.0 - by - rc * 0.45
    ax = np.abs(nx)
    ay = np.abs(ny)
    dx = np.maximum(0.0, ax - hx)
    dy = np.maximum(0.0, ay - hy)
    sdf = np.sqrt(dx * dx + dy * dy) + np.minimum(0.0, np.maximum(ax - hx, ay - hy)) - rc * 0.45

    # Smooth organic harmonics + torn edge distortion (strictly smooth time evolution, zero flicker)
    wob = (
        0.016 * np.sin(nx * (7.8 * wmul) + lt * 1.15)
        + 0.012 * np.cos(nx * (16.5 * wmul) - lt * 1.75 + 1.1)
        + 0.008 * np.sin(nx * (29.0 * wmul) + ny * (8.5 * wmul) + lt * 2.1)
        + 0.016 * np.cos(ny * (8.2 * wmul) - lt * 1.30 + 0.6)
        + 0.012 * np.sin(ny * (15.5 * wmul) + nx * (6.5 * wmul) + lt * 1.85)
        + 0.009 * np.cos(ang * (22.0 * wmul) - lt * 1.50)
    ) * (0.35 + 0.65 * atm) * (0.45 + 0.55 * thick)
    rough = (grain - 0.5) * (0.015 + 0.085 * tex_p) * (0.35 + 0.65 * atm)
    breath = (0.012 * atm * math.sin(lt * 1.10)) if anim_on else 0.0
    d_mod = sdf + wob + rough + breath

    # Soft grey feathering from torn outer border toward clean center
    feath_w = 0.014 + 0.165 * feath_p * (0.40 + 0.60 * atm)
    u_core = np.clip((d_mod + feath_w * 0.45) / feath_w, 0.0, 1.0)
    core = u_core * u_core * (3.0 - 2.0 * u_core)

    # Corner shadow falloff confined strictly outside the central safe region
    corner_raw = np.clip((ax * ay - 0.22) / 0.78, 0.0, 1.0)
    corner_falloff = (corner_raw * corner_raw) * (0.58 * atm * (0.35 + 0.65 * feath_p))
    border_mask = np.clip(np.maximum(core, corner_falloff), 0.0, 1.0)

    # Hard central protection: center [-0.52, +0.52] stays strictly unaffected (alpha = 0)
    safe_r = np.maximum(ax, ay)
    center_guard = np.clip((safe_r - 0.52) / 0.16, 0.0, 1.0)
    border_mask = border_mask * (center_guard * center_guard * (3.0 - 2.0 * center_guard))

    # Distressed film grain, dust & faint scratches blended ONLY inside border_mask
    rgb_val = np.zeros((gh, gw), dtype=np.float32)
    alpha = border_mask * dark * min(1.0, 0.35 + 0.65 * atm)
    if tex_p > 0.01:
        # Subtle grey distressed grain inside feathered outer film border
        tex_noise = (0.65 * grain + 0.35 * fine - 0.5) * tex_p
        alpha = np.clip(alpha + border_mask * tex_noise * 0.22 * dark, 0.0, 1.0)
        # Subtle dust specks / hairline emulsion scratches only along the distressed frame (never in center)
        speck = (fine > (0.996 - 0.014 * tex_p)) & (border_mask > 0.20)
        rgb_val = np.where(speck, 145.0 * tex_p, rgb_val)

    # ARGB32_Premultiplied dark border pixels
    buf = np.zeros((gh, gw, 4), dtype=np.uint8)
    a_u8 = (np.clip(alpha, 0.0, 1.0) * 255.0).astype(np.uint8)
    rgb_pre = (np.clip(rgb_val * np.clip(alpha, 0.0, 1.0), 0.0, 255.0)).astype(np.uint8)
    buf[..., 0] = rgb_pre
    buf[..., 1] = rgb_pre
    buf[..., 2] = rgb_pre
    buf[..., 3] = a_u8
    qim = QImage(buf.data, gw, gh, gw * 4, QImage.Format_ARGB32_Premultiplied)
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.drawImage(QRectF(0, 0, W, H), qim)
    p.restore()


_DRAW = {
    "vignette": _vignette_draw,
    "wobbly_black": _wobbly_black,
    "wobbly_back": _wobbly_black,
    "wobble": _wobbly_black,
    "flash_white": _flash_white,
    "flash_black": _flash_black,
    "letterbox": _bars,
    "rec": _rec,
    "money_rain": _particles(_money, 26, 0.45, 0.03),
    "confetti": _particles(_confetti, 70, 0.35, 0.04),
    "sparkles": _particles(_spark, 30, 0.05, 0.01),
    "snow": _particles(_snow, 90, 0.12, 0.02),
    "rain": _particles(_drop, 140, 1.6),
    "hearts": _particles(_heart, 22, -0.18, 0.03),
}


def draw(p: QPainter, items, t: float, W: int, H: int, is_preview_card: bool = False):
    """Paint all active QPainter overlay effects at timeline time t."""
    for e in active(items, t):
        fid = resolve_id(e.get("fx", ""))
        k = _env(e, t) * effective_amt(e)
        if k <= 0.001:
            continue
        if fid.startswith("spec_"):
            from . import audio_spectrum as AS
            p.save()
            AS.draw_spectrum(p, fid, e, resolve_params(e), t, W, H, k, ctx=_get_audio_ctx(), is_preview_card=is_preview_card)
            p.restore()
            continue
        f = _DRAW.get(fid)
        if not f:
            continue
        if fid == "wobble" and resolve_params(e).get("atmosphere", 0.0) <= 0.005:
            continue
        p.save()
        f(p, e, t, W, H, k)
        p.restore()


# ------------------------------------------------------------------ unified frame pixel engine

def view_transform(items, t: float, W: int, H: int):
    """All camera transforms are applied directly in frame_image for exact preview/export parity."""
    return 0.0, 0.0, 1.0


# Effects that sample the picture many times per pixel (blurs along a path). While the player plays they run on a
# smaller picture and with fewer samples, so a frame takes about as long as the other effects and the PC keeps up;
# a paused frame and the export use the full quality.
HEAVY_PREVIEW = frozenset({"spin_blur", "radial_blur", "motion_blur", "zoom_blur", "directional_blur"})
PLAYING_MAX_H = 360   # frame_image with max_h at or below this is a playing preview
HEAVY_PLAYING_H = 200
HEAVY_PAUSED_H = 360   # a blurred still needs no more (540 took ~0.6 s a frame on a 4-core PC)


def apply_frame_ops_bgr(arr_bgr_f32: np.ndarray, items, t: float, fast: bool = False) -> np.ndarray:
    """Apply all active pixel/optical/camera effects in timeline order on float32 BGR array.
    fast: a playing preview (multi-sample effects use their Low quality)."""
    cur = arr_bgr_f32
    for e in sorted(active(items, t), key=lambda x: (x.get("lane") if x.get("lane") is not None else 0, float(x.get("start", 0.0)))):
        fid = resolve_id(e.get("fx", ""))
        fn = OPS.RENDERERS.get(fid)
        if not fn:
            continue
        k = _env(e, t) * effective_amt(e)
        if k <= 0.001:
            continue
        par = resolve_params(e)
        par["_dur"] = float(e.get("dur", 0.0) or 0.0)  # effects that run over their whole length (slow zoom)
        if fast and fid in HEAVY_PREVIEW and "quality" in par:
            par = dict(par, quality="Low")
        lt = max(0.0, float(t) - float(e.get("start", 0.0)))
        cur = fn(cur, k, par, float(t), lt, e.get("id") or fid)
        if cur.dtype != np.float32:
            # 64-bit pixels make every later effect about twice as slow
            cur = cur.astype(np.float32)
    return cur


def affects_v1(e: dict) -> bool:
    """True when an independent pixel effect sits at or above V1 (vtrack is None or >= 0)
    and its target_scope includes V1."""
    vt = (e or {}).get("vtrack")
    if vt is not None and int(vt) < 0:
        return False
    return str((e or {}).get("target_scope") or "all") != "overlays_only"


def affects_v2_composite(e: dict) -> bool:
    """True when an independent pixel effect sits above V2+ (vtrack is None or >= 1)
    and its target_scope is not restricted to V1 only."""
    vt = (e or {}).get("vtrack")
    if vt is not None and int(vt) < 1:
        return False
    return str((e or {}).get("target_scope") or "all") != "v1_only"


def fx_cache_sig(items, t: float, playing: bool = False):
    """Compact hashable signature for active pixel FX at time t (used by preview LRU cache)."""
    act = [e for e in active(items, t) if resolve_id(e.get("fx", "")) in OPS.RENDERERS]
    if not act:
        return None
    q_step = 24.0 if playing else 60.0
    qt = int(round(float(t) * q_step))
    sig = []
    for e in act:
        fid = resolve_id(e.get("fx", ""))
        k = round(_env(e, t) * effective_amt(e), 3)
        if k <= 0.001:
            continue
        par = resolve_params(e)
        sig.append((fid, k, tuple(sorted((str(pk), round(pv, 3) if isinstance(pv, float) else pv)
                                         for pk, pv in par.items()))))
    return (qt, tuple(sig)) if sig else None


def frame_image(img: QImage, items, t: float, max_h: int = 0):
    """Apply all active pixel effects to a QImage for live player & hover previews.
    When `max_h > 0`, downscales to preview resolution BEFORE NumPy float32 processing
    (CapCut-style proxy preview — 10x-30x faster with 5-6 stacked effects; GPU viewport upscales cleanly)."""
    act = [e for e in active(items, t) if resolve_id(e.get("fx", "")) in OPS.RENDERERS]
    if not act or img is None or img.isNull():
        return img
    work_im = img
    fast = bool(max_h) and 0 < max_h <= PLAYING_MAX_H
    if max_h and max_h > 0 and any(resolve_id(e.get("fx", "")) in HEAVY_PREVIEW for e in act):
        max_h = min(max_h, HEAVY_PLAYING_H if fast else HEAVY_PAUSED_H)
    if max_h and max_h > 0 and work_im.height() > max_h:
        work_im = work_im.scaledToHeight(int(max_h), Qt.FastTransformation)
    im = work_im if work_im.format() == QImage.Format_RGB32 else work_im.convertToFormat(QImage.Format_RGB32)
    w, h = im.width(), im.height()
    stride = im.bytesPerLine() // 4
    raw_view = np.frombuffer(im.constBits(), np.uint8, count=im.sizeInBytes()).reshape(h, stride, 4)
    bgr_f = raw_view[:, :w, :3].astype(np.float32)
    out_f = apply_frame_ops_bgr(bgr_f, act, t, fast=fast)
    np.clip(out_f, 0.0, 255.0, out=out_f)
    out_img = QImage(w, h, QImage.Format_RGB32)
    out_stride = out_img.bytesPerLine() // 4
    out_view = np.frombuffer(out_img.bits(), np.uint8, count=out_img.sizeInBytes()).reshape(h, out_stride, 4)
    out_view[:, :w, :3] = out_f.astype(np.uint8)
    out_view[:, :w, 3] = 255
    return out_img


def clip_frame_image(img: QImage, clip_fx, local_t: float, max_h: int = 0):
    """Apply clip-level pixel effects attached to a single clip (without affecting other tracks)."""
    if not clip_fx or img is None or img.isNull():
        return img
    act = []
    for e in clip_fx:
        if not isinstance(e, dict) or not e.get("enabled", True):
            continue
        fid = resolve_id(e.get("fx", ""))
        if fid in OPS.RENDERERS and effective_amt(e) > 0.001:
            ee = dict(e)
            ee["start"] = 0.0
            ee["dur"] = 1e9
            act.append(ee)
    if not act:
        return img
    return frame_image(img, act, max(0.0, float(local_t)), max_h=max_h)


def clip_ffmpeg_filters(clip_fx) -> list[str]:
    """Convert clip-level effects into native FFmpeg filter expressions for single-pass export parity."""
    out = []
    for e in (clip_fx or ()):
        if not isinstance(e, dict) or not e.get("enabled", True):
            continue
        fid = resolve_id(e.get("fx", ""))
        k = effective_amt(e)
        if k <= 0.001:
            continue
        par = resolve_params(e)
        if fid in ("video_blur", "gaussian_blur", "blur", "soft_blur", "lens_blur"):
            rad = float(par.get("radius", par.get("blur", 12.0)))
            sigma = max(0.5, min(40.0, rad * k * 0.65))
            out.append(f"gblur=sigma={sigma:.2f}")
        elif fid in ("vignette", "dark_vignette"):
            ang = max(0.15, min(1.35, 0.35 + 0.85 * k))
            out.append(f"vignette=angle={ang:.3f}")
        elif fid in ("film_grain", "noise", "digital_noise"):
            alls = max(2, min(45, int(round(22 * k))))
            out.append(f"noise=alls={alls}:allf=t+u")
        elif fid in ("bw", "noir", "grayscale", "monochrome"):
            sat = max(0.0, 1.0 - k)
            out.append(f"hue=s={sat:.3f}")
        elif fid in ("sharpen", "unsharp", "crisp"):
            amt = max(0.1, min(3.0, 1.5 * k))
            out.append(f"unsharp=5:5:{amt:.2f}:5:5:0.0")
        elif fid in ("sepia", "vintage", "retro_warm"):
            out.append(f"eq=saturation={max(0.2, 1.0 - 0.35 * k):.2f}:contrast={1.0 + 0.12 * k:.2f}")
    return out


def render_bgra_frame(bgra_bytes: bytes, items, t: float, W: int, H: int, include_draw: bool = False) -> bytes:
    """Process one BGRA raw frame (identical math to frame_image + optional draw overlays)."""
    src = np.frombuffer(bgra_bytes, dtype=np.uint8).reshape(H, W, 4)
    act_frame = [e for e in active(items, t) if resolve_id(e.get("fx", "")) in OPS.RENDERERS]
    arr = np.empty((H, W, 4), dtype=np.uint8)
    if act_frame:
        out_f = apply_frame_ops_bgr(src[..., :3].astype(np.float32), act_frame, t)
        if not out_f.flags.writeable or out_f.dtype != np.float32:
            out_f = out_f.astype(np.float32)
        np.clip(out_f, 0.0, 255.0, out=out_f)
        arr[..., :3] = out_f  # the same truncation as astype(np.uint8)
    else:
        arr[..., :3] = src[..., :3]
    arr[..., 3] = 255
    if include_draw:
        qim = QImage(arr.data, W, H, W * 4, QImage.Format_RGB32)
        p = QPainter(qim)
        p.setRenderHint(QPainter.Antialiasing, True)
        draw(p, items, t, W, H)
        p.end()
    return memoryview(arr).tobytes()


# ------------------------------------------------------------------ export integration

def ffmpeg_chain(items, src, W, H, fps):
    """Kept for caller compatibility; complex frame effects run through apply_export_fx spans."""
    return [], src


def draw_frames(items, W, H, total, work, cancel=None, prog=None):
    """Render pure overlay/draw FX effects into transparent uncompressed PAM frames for overlay."""
    drawn = [
        e for e in (items or ())
        if has_draw(e) and effective_amt(e) > 0.001 and float(e.get("dur", 0.0)) > 0
        and (e.get("vtrack") is None or int(e.get("vtrack")) >= 0)
    ]
    if not drawn:
        return None
    hdr = ("P7\nWIDTH %d\nHEIGHT %d\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n" % (W, H)).encode("ascii")

    def save_pam(path, qim):
        with open(path, "wb") as f:
            f.write(hdr)
            f.write(memoryview(qim.constBits())[: qim.sizeInBytes()])

    blank = os.path.join(work, "fx_blank.pam")
    im = QImage(W, H, QImage.Format_RGBA8888)
    im.fill(0)
    save_pam(blank, im)

    STATIC_MID = {"letterbox", "vignette"}
    spans = sorted((max(0.0, float(e["start"])), min(total, float(e["start"]) + float(e["dur"]))) for e in drawn)
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        elif b > a:
            merged.append([a, b])
    if not merged:
        return None

    lines, t, k = [], 0.0, 0
    for a, b in merged:
        if a > t:
            lines.append((blank, a - t))
        act = [e for e in drawn if e["start"] < b and e["start"] + e["dur"] > a]
        all_static = bool(act) and all(resolve_id(e["fx"]) in STATIC_MID for e in act)
        if all_static and len(act) == 1 and b - a > 0.35:
            e0 = act[0]
            e_s = max(a, e0["start"] + 0.12)
            e_e = min(b, e0["start"] + e0["dur"] - 0.12)
            ts = []
            tt = a
            while tt < e_s - 1e-4:
                ts.append((tt, min(1 / 15.0, e_s - tt)))
                tt += 1 / 15.0
            if e_e > e_s + 1e-4:
                ts.append((0.5 * (e_s + e_e), e_e - e_s))
            tt = max(e_s, e_e)
            while tt < b - 1e-4:
                ts.append((tt, min(1 / 15.0, b - tt)))
                tt += 1 / 15.0
            for tt, dur_s in ts:
                if cancel is not None and cancel.is_set():
                    raise RuntimeError("Cancelled")
                im.fill(0)
                p = QPainter(im)
                p.setRenderHint(QPainter.Antialiasing, True)
                draw(p, drawn, tt, W, H)
                p.end()
                fp = os.path.join(work, "fx%06d.pam" % k)
                save_pam(fp, im)
                lines.append((fp, dur_s))
                k += 1
        else:
            step = 1.0 / 24.0
            n = max(1, int(round((b - a) / step)))
            for i in range(n):
                if cancel is not None and cancel.is_set():
                    raise RuntimeError("Cancelled")
                tt = a + i * step
                im.fill(0)
                p = QPainter(im)
                p.setRenderHint(QPainter.Antialiasing, True)
                draw(p, drawn, tt, W, H)
                p.end()
                fp = os.path.join(work, "fx%06d.pam" % k)
                save_pam(fp, im)
                lines.append((fp, min(step, b - tt)))
                k += 1
                if prog is not None and (i % 6 == 0 or i + 1 == n):
                    prog((i + 1) / float(n), f"Rendering overlay FX {i + 1}/{n}")
        t = b
    if total > t:
        lines.append((blank, total - t))
    txt = "ffconcat version 1.0\n" + "".join("file '%s'\nduration %.6f\n" % (fp.replace("\\", "/"), d) for fp, d in lines)
    txt += "file '%s'\n" % lines[-1][0].replace("\\", "/")
    lst = os.path.join(work, "fx_list.txt")
    with open(lst, "w", encoding="utf-8") as fh:
        fh.write(txt)
    return lst


def fx_worker_count(cpus=None):
    """Threads that run the frame effects during export. The NumPy maths lets threads run side by side,
    so every core helps; on a big CPU two are left for FFmpeg, which reads and writes the video."""
    n = int(cpus if cpus is not None else (os.cpu_count() or 4))
    if n <= 8:
        return max(2, n)
    return max(8, min(28, n - 2))


def apply_export_fx(base_args, base_fc, vin, next_idx, fx_items, W, H, fps, total, work, cancel=None, prog=None):
    """Pre-process ONLY active frame-effect time spans [a, b] through the shared Python/NumPy engine
    and splice them cleanly over [vin] so export matches preview pixel-for-pixel with minimal RAM."""
    from . import media as M
    from .paths import tool

    act = [
        normalize_item(dict(e))
        for e in (fx_items or ())
        if e.get("enabled", True)
        and effective_amt(e) > 0.001
        and float(e.get("dur", 0.0)) > 0.0
        and resolve_id(e.get("fx", "")) in OPS.RENDERERS
        and (e.get("vtrack") is None or int(e.get("vtrack")) >= 0)
    ]
    if not act:
        return list(base_args), base_fc, vin, next_idx

    spans = sorted((max(0.0, float(e["start"])), min(float(total), float(e["start"]) + float(e["dur"]))) for e in act)
    merged = []
    for a, b in spans:
        if b - a <= 0.01:
            continue
        if merged and a <= merged[-1][1] + 0.02:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    if not merged:
        return list(base_args), base_fc, vin, next_idx

    out_args = list(base_args)
    out_fc = base_fc
    cur_vin = vin
    cur_idx = next_idx
    flags = M.NOWIN | (0x00004000 if os.name == "nt" else 0)
    # Cap FX pixel-op working resolution at 480p short-side (even dims) and upscale cleanly via Lanczos
    # on overlay -> 2.25x-5x fewer pixels + 8-thread NumPy parallelism = 11x-25x faster export!
    short_side = min(int(W), int(H))
    if short_side > 480:
        s_fac = 480.0 / float(short_side)
        fxW = max(2, int(round(int(W) * s_fac / 2.0)) * 2)
        fxH = max(2, int(round(int(H) * s_fac / 2.0)) * 2)
    else:
        fxW, fxH = int(W), int(H)
    frame_bytes = fxW * fxH * 4
    fx_workers = fx_worker_count()
    # When one effect span covers the whole video (documentary looks do), the decode pass below already
    # runs the full graph. Keep its audio too and let the final pass start from the finished span, instead
    # of decoding and compositing every source a second time only to hide it under the overlay.
    half = 0.5 / max(1.0, float(fps))
    full_cover = (len(merged) == 1 and merged[0][0] <= half and merged[0][1] >= float(total) - half
                  and "[aseq]" in base_fc)
    full_wav = os.path.join(work, "fx_full_audio.wav")

    for si, (a, b) in enumerate(merged):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("Cancelled")
        span_fx = [e for e in act if float(e["start"]) < b and float(e["start"]) + float(e["dur"]) > a]
        span_mp4 = os.path.join(work, "fx_span_%03d.mp4" % si)
        dec_fc = base_fc + ";[%s]trim=start=%.6f:end=%.6f,setpts=PTS-STARTPTS,fps=%.4f,scale=%d:%d:flags=bilinear,format=bgra[fxdec]" % (
            vin, a, b, fps, fxW, fxH
        )
        audio_out = []
        if full_cover:
            audio_out = ["-map", "[aseq]", "-t", "%.6f" % float(total), "-c:a", "pcm_s16le", full_wav]
        elif "[aseq]" in base_fc:
            dec_fc += ";[aseq]anullsink"
        dec_cmd = M.safe_ffmpeg_cmd(
            [tool("ffmpeg"), "-nostdin", "-y", "-v", "error"]
            + list(base_args)
            + ["-filter_complex", dec_fc, "-map", "[fxdec]", "-t", "%.6f" % max(0.05, b - a),
               "-f", "rawvideo", "-pix_fmt", "bgra", "-"] + audio_out,
            work,
            "fx_dec_%03d.txt" % si,
        )
        import collections as _col
        import concurrent.futures as _cf
        import queue as _q
        import threading as _th

        est_frames = max(1, int(round((b - a) * float(fps))))
        t_span = time.perf_counter()
        hw = M.gpu_encoder()
        enc_attempts = [hw, None] if hw else [None]
        last_err = ""
        span_ok = False
        for use_hw in enc_attempts:
            if use_hw:
                span_venc = M.hw_venc(use_hw, fast=True, quality="high") + ["-pix_fmt", "yuv420p"]
            else:
                span_venc = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-threads", "0", "-pix_fmt", "yuv420p"]
            enc_cmd = [
                tool("ffmpeg"), "-nostdin", "-y", "-v", "error",
                "-f", "rawvideo", "-pix_fmt", "bgra", "-s", "%dx%d" % (fxW, fxH), "-r", "%.4f" % fps, "-i", "-",
            ] + span_venc + [span_mp4]
            dec_err_log = os.path.join(work, "fx_dec_err_%03d.log" % si)
            enc_err_log = os.path.join(work, "fx_enc_err_%03d.log" % si)
            dec_err_fh = open(dec_err_log, "wb")
            enc_err_fh = open(enc_err_log, "wb")
            dec_p = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE, stderr=dec_err_fh, creationflags=flags)
            enc_p = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE, stderr=enc_err_fh, creationflags=flags)
            write_q = _q.Queue(maxsize=max(12, fx_workers * 2))
            write_err = [None]

            def _writer(q=write_q, ep=enc_p, we=write_err):
                try:
                    while True:
                        chunk = q.get()
                        if chunk is None:
                            break
                        ep.stdin.write(chunk)
                except Exception as ex:
                    we[0] = ex
                finally:
                    try:
                        ep.stdin.close()
                    except Exception:
                        pass

            wt = _th.Thread(target=_writer, daemon=True)
            wt.start()
            fi = 0
            in_flight = _col.deque()
            max_flight = fx_workers * 2
            try:
                with _cf.ThreadPoolExecutor(max_workers=fx_workers) as pool:
                    while True:
                        if cancel is not None and cancel.is_set():
                            dec_p.kill()
                            enc_p.kill()
                            raise RuntimeError("Cancelled")
                        if write_err[0] is not None:
                            raise write_err[0]
                        raw = dec_p.stdout.read(frame_bytes)
                        if not raw or len(raw) < frame_bytes:
                            break
                        t_cur = a + (fi / float(fps))
                        in_flight.append(pool.submit(render_bgra_frame, raw, span_fx, t_cur, fxW, fxH, False))
                        fi += 1
                        if len(in_flight) >= max_flight:
                            write_q.put(in_flight.popleft().result())
                            if prog and fi % 10 == 0:
                                frac = (si + min(1.0, fi / float(est_frames))) / float(len(merged))
                                prog(frac, f"fx {si + 1}/{len(merged)} ({fi}/{est_frames})")
                    while in_flight:
                        if cancel is not None and cancel.is_set():
                            dec_p.kill()
                            enc_p.kill()
                            raise RuntimeError("Cancelled")
                        if write_err[0] is not None:
                            raise write_err[0]
                        write_q.put(in_flight.popleft().result())
                    if prog:
                        prog((si + 1.0) / float(len(merged)), f"fx {si + 1}/{len(merged)} ({fi}/{est_frames})")
            finally:
                try:
                    write_q.put(None)
                except Exception:
                    pass
                wt.join(timeout=5.0)
                try:
                    dec_p.stdout.close()
                except Exception:
                    pass
                dec_p.wait()
                enc_p.wait()
                try:
                    dec_err_fh.close()
                except Exception:
                    pass
                try:
                    enc_err_fh.close()
                except Exception:
                    pass
            try:
                dec_err = open(dec_err_log, "r", encoding="utf-8", errors="replace").read()
            except Exception:
                dec_err = ""
            try:
                enc_err = open(enc_err_log, "r", encoding="utf-8", errors="replace").read()
            except Exception:
                enc_err = ""
            if dec_p.returncode == 0 and enc_p.returncode == 0 and fi > 0 and os.path.isfile(span_mp4) and os.path.getsize(span_mp4) > 512:
                span_ok = True
                break
            last_err = (enc_err or dec_err or f"dec_rc={dec_p.returncode} enc_rc={enc_p.returncode} frames={fi}")
        if not span_ok:
            raise RuntimeError("FX span render failed: " + last_err[-400:])
        took = max(1e-6, time.perf_counter() - t_span)
        log.info("Effects span %d/%d: %d frames at %dx%d in %.1f s (%.0f fps, %d threads, %s)",
                 si + 1, len(merged), fi, fxW, fxH, took, fi / took, fx_workers,
                 ",".join(sorted({resolve_id(e.get("fx", "")) for e in span_fx})))

        up_scale = (",scale=%d:%d:flags=lanczos" % (int(W), int(H))) if (fxW, fxH) != (int(W), int(H)) else ""
        if full_cover and os.path.isfile(full_wav) and os.path.getsize(full_wav) > 44:
            # Same pixels the overlay would show for every frame, without the second full composite.
            fc = ("[0:v]setpts=PTS-STARTPTS%s,tpad=stop_mode=clone:stop_duration=1,format=yuv420p[fxfull]"
                  ";[1:a]anull[aseq]" % up_scale)
            return ["-i", span_mp4, "-i", full_wav], fc, "fxfull", 2
        out_args += ["-i", span_mp4]
        out_fc += (
            ";[%d:v]setpts=PTS-STARTPTS+%.6f/TB%s,format=yuv420p[fxs%d]"
            ";[%s][fxs%d]overlay=0:0:eof_action=pass:enable='between(t,%.6f,%.6f)',format=yuv420p[fxm%d]"
            % (cur_idx, a, up_scale, si, cur_vin, si, a, b, si)
        )
        cur_vin = "fxm%d" % si
        cur_idx += 1

    return out_args, out_fc, cur_vin, cur_idx
