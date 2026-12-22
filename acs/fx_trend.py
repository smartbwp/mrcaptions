"""Trending looks & effects (1.4.6): the colour grades, flashes, zooms and stylised looks people reach for first in
short-video editors. Our own maths (NumPy, float32 BGR 0..255), same contract as fx_ops: fn(arr, k, p, t, lt, sid).
All are cheap per frame (a few ms at 480p), so they play live and don't slow export. p["_dur"] is the effect's length."""
from __future__ import annotations

import math

import numpy as np

from .fx_ops import (_blur_fast, _grid, _hex_bgr, _luma, _mix, _overscan_translate, _rng, _shift_clamp_x,
                     _vignette_factor)

F = np.float32


def _curve(x, lift=0.0, gamma=1.0, gain=1.0):
    """Lift / gamma / gain on 0..255 (lift raises blacks, gain scales whites)."""
    y = np.clip(x * F(1.0 / 255.0), 0.0, 1.0)
    if abs(gamma - 1.0) > 1e-3:
        y = np.power(y, F(1.0 / max(0.2, gamma)))
    y = y * F(gain - lift) + F(lift)
    return y * F(255.0)


def _sat(arr, s):
    lum = _luma(arr)[..., None]
    out = arr - lum
    out *= F(s)
    out += lum
    return out


def _contrast(arr, c, pivot=128.0):
    out = arr - F(pivot)
    out *= F(c)
    out += F(pivot)
    return out


def _split_tone(arr, shadow_bgr, high_bgr, amount):
    """Tint shadows and highlights with two colours (by brightness)."""
    lum = (_luma(arr) * F(1.0 / 255.0))[..., None]
    sh = np.asarray(shadow_bgr, dtype=F) - F(128.0)
    hi = np.asarray(high_bgr, dtype=F) - F(128.0)
    tint = (F(1.0) - lum) * sh + lum * hi
    return arr + tint * F(amount)


# ----------------------------------------------------------------------------------- colour grades

def op_teal_orange(arr, k, p, t, lt, sid):
    a = p["amount"]
    out = _split_tone(arr, (150, 120, 60), (70, 150, 230), 0.55 * a)
    out = _sat(out, 1.0 + 0.25 * a)
    out = _contrast(out, 1.0 + 0.18 * p["contrast"])
    return _mix(arr, out, k)


def op_golden_hour(arr, k, p, t, lt, sid):
    w = p["warmth"]
    out = arr * np.array([1.0 - 0.18 * w, 1.0 + 0.02 * w, 1.0 + 0.16 * w], dtype=F)
    out += np.array([0.0, 10.0, 22.0], dtype=F) * F(w)
    if p["glow"] > 0.01:
        b = _blur_fast(np.maximum(out - F(150.0), F(0.0)), 9.0, 9.0, passes=2)
        out += b * F(0.6 * p["glow"])
    return _mix(arr, out, k)


def op_cool_night(arr, k, p, t, lt, sid):
    c = p["cool"]
    out = arr * np.array([1.0 + 0.18 * c, 1.0 + 0.02 * c, 1.0 - 0.16 * c], dtype=F)
    out = _curve(out, lift=0.03 * c, gamma=1.0 - 0.12 * p["darken"], gain=1.0 - 0.08 * p["darken"])
    return _mix(arr, _sat(out, 0.85), k)


def op_vivid_pop(arr, k, p, t, lt, sid):
    out = _sat(arr, 1.0 + 0.9 * p["saturation"])
    out = _contrast(out, 1.0 + 0.35 * p["contrast"])
    return _mix(arr, out, k)


def op_matte_fade(arr, k, p, t, lt, sid):
    f = p["fade"]
    out = _curve(arr, lift=0.12 * f, gamma=1.0, gain=1.0 - 0.06 * f)
    out = _sat(out, 1.0 - 0.35 * p["desaturate"])
    return _mix(arr, out, k)


def op_sepia(arr, k, p, t, lt, sid):
    lum = _luma(arr)[..., None]
    tone = np.concatenate([lum * F(0.78), lum * F(0.95), np.minimum(F(255.0), lum * F(1.12) + F(8.0))], axis=2)
    out = _mix(arr, tone, p["tone"])
    return _mix(arr, out, k)


def op_noir(arr, k, p, t, lt, sid):
    lum = _luma(arr)
    g = _contrast(lum, 1.0 + 0.9 * p["contrast"])
    g = np.clip(g, 0, 255)
    out = np.repeat(g[..., None], 3, axis=2)
    if p["vignette"] > 0.01:
        out = out * (F(1.0) - _vignette_factor(arr.shape[0], arr.shape[1], 0.45, 0.55, 0.7) * F(0.7 * p["vignette"]))
    return _mix(arr, out, k)


def op_cyber_neon(arr, k, p, t, lt, sid):
    out = _split_tone(arr, (255, 40, 200), (230, 255, 40), 0.42 * p["amount"])  # magenta shadows, cyan highs (BGR)
    out = _sat(out, 1.0 + 0.5 * p["amount"])
    out = _contrast(out, 1.15)
    return _mix(arr, out, k)


def op_pastel(arr, k, p, t, lt, sid):
    out = _curve(arr, lift=0.10 * p["soft"], gamma=1.12, gain=1.0)
    out = _sat(out, 0.75)
    out = out * F(0.92) + np.array([250.0, 236.0, 244.0], dtype=F) * F(0.08 * p["tint"] + 0.0)
    return _mix(arr, out, k)


def op_duotone(arr, k, p, t, lt, sid):
    lum = (_luma(arr) * F(1.0 / 255.0))[..., None]
    c1, c2 = _hex_bgr(p["shadow_color"]), _hex_bgr(p["highlight_color"])
    out = c1[None, None, :] + (c2 - c1)[None, None, :] * lum
    return _mix(arr, out, k)


def op_moody_film(arr, k, p, t, lt, sid):
    out = _split_tone(arr, (110, 140, 95), (95, 150, 190), 0.35 * p["mood"])
    out = _curve(out, lift=0.06, gamma=0.95, gain=0.96)
    out = _sat(out, 0.82)
    return _mix(arr, out, k)


def op_bright_airy(arr, k, p, t, lt, sid):
    out = _curve(arr, lift=0.05, gamma=1.0 + 0.35 * p["brightness"], gain=1.0)
    out = _sat(out, 0.9)
    out = out + np.array([6.0, 3.0, 0.0], dtype=F) * F(p["cool"])
    return _mix(arr, out, k)


# ----------------------------------------------------------------------------------- stylised looks

def op_pixelate(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    n = max(2, int(round(2 + 28 * p["block"] * k)))
    hs, ws = max(1, H // n), max(1, W // n)
    small = arr[: hs * n, : ws * n].reshape(hs, n, ws, n, 3).mean(axis=(1, 3))
    big = np.repeat(np.repeat(small, n, axis=0), n, axis=1)
    out = arr.copy()
    out[: hs * n, : ws * n] = big
    return out if k >= 0.999 else _mix(arr, out, max(0.6, k))


def op_posterize(arr, k, p, t, lt, sid):
    levels = max(2, int(round(10 - 8 * p["levels"])))
    step = F(255.0 / (levels - 1))
    out = np.round(arr / step) * step
    return _mix(arr, out, k)


def op_sharpen(arr, k, p, t, lt, sid):
    b = _blur_fast(arr, 1.6, 1.6, passes=1)
    out = arr - b
    out *= F(1.6 * p["amount"])
    out += arr
    return _mix(arr, out, k)


def op_sketch(arr, k, p, t, lt, sid):
    g = _luma(arr)
    gx = np.abs(np.diff(g, axis=1, append=g[:, -1:]))
    gy = np.abs(np.diff(g, axis=0, append=g[-1:, :]))
    e = np.clip((gx + gy) * F(2.2 + 3.0 * p["detail"]), 0, 255)
    paper = F(250.0) - e
    out = np.repeat(paper[..., None], 3, axis=2)
    if p["color"] > 0.01:
        out = _mix(out, out * (arr / F(255.0)) * F(1.15), p["color"])
    return _mix(arr, out, k)


def op_mirror(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    out = arr.copy()
    if p["direction"] == "Vertical":
        h2 = H // 2
        out[H - h2:] = arr[:h2][::-1]
    else:
        w2 = W // 2
        out[:, W - w2:] = arr[:, :w2][:, ::-1]
    return out if k > 0.5 else arr


def op_kaleidoscope(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    h2, w2 = H // 2, W // 2
    q = arr[:h2, :w2]
    out = arr.copy()
    out[:h2, W - w2:] = q[:, ::-1]
    out[H - h2:, :w2] = q[::-1]
    out[H - h2:, W - w2:] = q[::-1, ::-1]
    return out if k > 0.5 else arr


def op_split_screen(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    n = 3 if p["copies"] == "3" else 2
    if p["direction"] == "Vertical":
        idx = (np.arange(H) * n) % H
        out = arr[idx]
    else:
        idx = (np.arange(W) * n) % W
        out = arr[:, idx]
    return out if k > 0.5 else arr


# ----------------------------------------------------------------------------------- light & motion

def _zoom_u(p, lt):
    d = max(0.2, float(p.get("_dur") or 3.0))
    u = min(1.0, max(0.0, lt / d))
    return u * u * (3.0 - 2.0 * u)


def op_slow_zoom_in(arr, k, p, t, lt, sid):
    # the zoom follows the clip's time only (not the fade at the effect's edges), so it never jumps back at the end
    if k <= 0.001:
        return arr
    return _overscan_translate(arr, 0.0, 0.0, zoom=1.0 + 0.30 * p["zoom"] * _zoom_u(p, lt))


def op_slow_zoom_out(arr, k, p, t, lt, sid):
    if k <= 0.001:
        return arr
    return _overscan_translate(arr, 0.0, 0.0, zoom=1.0 + 0.30 * p["zoom"] * (1.0 - _zoom_u(p, lt)))


def op_flash_in(arr, k, p, t, lt, sid):
    """A flash of light that comes up fast and fades (its shape is the effect's one-shot strength curve:
    the length of the effect on the timeline is the length of the flash)."""
    col = _hex_bgr(p["color"])
    return _mix(arr, np.broadcast_to(col[None, None, :], arr.shape).astype(F), k)


def op_strobe(arr, k, p, t, lt, sid):
    hz = 1.0 + 11.0 * p["speed"]
    phase = (lt * hz) % 1.0
    if phase > 0.35:
        return arr
    a = (1.0 - phase / 0.35) * k * p["brightness"]
    return _mix(arr, np.full_like(arr, 255.0), a)


def op_beat_pulse(arr, k, p, t, lt, sid):
    """Brightness and a small zoom that kick on every beat (BPM)."""
    bpm = 60.0 + 120.0 * p["bpm"]
    ph = (lt * bpm / 60.0) % 1.0
    kick = math.exp(-ph * 7.0) * k
    out = _overscan_translate(arr, 0.0, 0.0, zoom=1.0 + 0.06 * p["zoom"] * kick)
    if p["flash"] > 0.01:
        out = out * F(1.0 + 0.35 * p["flash"] * kick)
    return out


def op_rgb_shake(arr, k, p, t, lt, sid):
    """Shaky colour channels, like a hit or a bass drop."""
    H, W = arr.shape[:2]
    rng = _rng(sid, "rgbshake", int(lt * (8 + 20 * p["speed"])))
    amt = W * 0.02 * p["amount"] * k
    out = _overscan_translate(arr, rng.uniform(-1, 1) * amt * 0.5, rng.uniform(-1, 1) * amt * 0.3, zoom=1.04)
    out[..., 2] = _shift_clamp_x(out[..., 2], rng.uniform(0.3, 1.0) * amt)
    out[..., 0] = _shift_clamp_x(out[..., 0], -rng.uniform(0.3, 1.0) * amt)
    return out


def op_vignette_soft(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    v = _vignette_factor(H, W, 0.30 + 0.4 * (1.0 - p["size"]), 0.6, 0.75)
    return arr * (F(1.0) - v * F(0.85 * p["darkness"] * k))


def op_light_sweep(arr, k, p, t, lt, sid):
    """A soft band of light that sweeps across the picture."""
    H, W = arr.shape[:2]
    nx, ny, _, _, _, _, _ = _grid(H, W)
    spd = 0.3 + 1.2 * p["speed"]
    pos = ((lt * spd) % 1.6) * 2.0 - 1.6
    band = np.exp(-np.square((nx + ny * 0.35 - pos) * F(3.2))).astype(F)
    return arr + band[..., None] * F(110.0 * p["brightness"] * k)


RENDERERS = {
    "teal_orange": op_teal_orange,
    "golden_hour": op_golden_hour,
    "cool_night": op_cool_night,
    "vivid_pop": op_vivid_pop,
    "matte_fade": op_matte_fade,
    "sepia": op_sepia,
    "noir": op_noir,
    "cyber_neon": op_cyber_neon,
    "pastel": op_pastel,
    "duotone": op_duotone,
    "moody_film": op_moody_film,
    "bright_airy": op_bright_airy,
    "pixelate": op_pixelate,
    "posterize": op_posterize,
    "sharpen": op_sharpen,
    "sketch": op_sketch,
    "mirror": op_mirror,
    "kaleidoscope": op_kaleidoscope,
    "split_screen": op_split_screen,
    "slow_zoom_in": op_slow_zoom_in,
    "slow_zoom_out": op_slow_zoom_out,
    "flash_in": op_flash_in,
    "strobe": op_strobe,
    "beat_pulse": op_beat_pulse,
    "rgb_shake": op_rgb_shake,
    "soft_vignette": op_vignette_soft,
    "light_sweep": op_light_sweep,
}
