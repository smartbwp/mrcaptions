"""Vectorized NumPy pixel, optical, blur, glitch, texture, retro, and camera renderers.

Every renderer accepts:
    arr: float32 BGR (or BGRA[:, :, :3]) view of shape (H, W, 3) in range 0..255
    k:   float 0.0..1.0 effective strength (amt * envelope)
    p:   dict of resolved parameters from fx_registry.resolve_params()
    t:   float current timeline time (seconds)
    lt:  float local clip time (t - start)
    seed_id: hashable effect instance id for deterministic pseudo-random animation
Returns modified float32 (H, W, 3) array in 0..255.
"""
from __future__ import annotations

import math
import random
import numpy as np

# Bounded geometry / LUT caches to keep real-time preview lightweight
_COORD_CACHE = {}
_NOISE_TILE_CACHE = {}


def _grid(H: int, W: int):
    key = (H, W)
    g = _COORD_CACHE.get(key)
    if g is None:
        nx = np.linspace(-1.0, 1.0, W, dtype=np.float32)[None, :]
        ny = np.linspace(-1.0, 1.0, H, dtype=np.float32)[:, None]
        xs = np.arange(W, dtype=np.float32)[None, :]
        ys = np.arange(H, dtype=np.float32)[:, None]
        r2 = nx * nx + ny * ny
        r = np.sqrt(r2).astype(np.float32)
        ang = np.arctan2(ny, nx).astype(np.float32)
        g = (nx, ny, xs, ys, r, r2, ang)
        if len(_COORD_CACHE) > 12:
            _COORD_CACHE.clear()
        _COORD_CACHE[key] = g
    return g


def _noise_tile(seed_idx: int, sz: int = 192, mono: bool = True):
    key = (seed_idx % 24, sz, bool(mono))
    arr = _NOISE_TILE_CACHE.get(key)
    if arr is None:
        rng = np.random.default_rng(1009 + key[0] * 7919 + (1 if mono else 37))
        if mono:
            v = rng.normal(0.0, 1.0, (sz, sz, 1)).astype(np.float32)
            arr = np.repeat(v, 3, axis=2)
        else:
            arr = rng.normal(0.0, 1.0, (sz, sz, 3)).astype(np.float32)
        if len(_NOISE_TILE_CACHE) > 96:
            _NOISE_TILE_CACHE.clear()
        _NOISE_TILE_CACHE[key] = arr
    return arr


def _sample_noise(H: int, W: int, seed_idx: int, block_px: float = 1.0, mono: bool = True):
    """Fast deterministic tiled/scaled normal noise (-3..+3 std) covering (H, W, 3)."""
    block = max(1.0, float(block_px))
    th = max(8, int(round(H / block)))
    tw = max(8, int(round(W / block)))
    # Use a repeating 192px tile for speed when grid >= tile, or exact slice
    tile = _noise_tile(seed_idx, 192, mono=mono)
    ys = (np.arange(th, dtype=np.int32) * 192 // max(1, th) if th < 48 else np.arange(th, dtype=np.int32)) % 192
    xs = (np.arange(tw, dtype=np.int32) * 192 // max(1, tw) if tw < 48 else np.arange(tw, dtype=np.int32)) % 192
    sub = tile[ys[:, None], xs[None, :]]
    if th == H and tw == W:
        return sub
    fy = np.clip((np.arange(H, dtype=np.float32) * th / max(1, H)).astype(np.int32), 0, th - 1)
    fx = np.clip((np.arange(W, dtype=np.float32) * tw / max(1, W)).astype(np.int32), 0, tw - 1)
    return sub[fy[:, None], fx[None, :]]


def _box_blur_1d(arr: np.ndarray, rad: int, axis: int) -> np.ndarray:
    if rad <= 0:
        return arr
    pad_w = ((rad, rad + 1), (0, 0), (0, 0)) if axis == 0 else ((0, 0), (rad, rad + 1), (0, 0))
    # Edge pad + cumsum box average (zero dark boundary artifacts)
    p = np.pad(arr, pad_w, mode="edge")
    # Shift by +1 slice for exclusive prefix sum
    z = np.zeros((1, p.shape[1], p.shape[2]) if axis == 0 else (p.shape[0], 1, p.shape[2]), dtype=np.float32)
    cs = np.cumsum(np.concatenate([z, p], axis=axis), axis=axis, dtype=np.float32)
    win = 2 * rad + 1
    if axis == 0:
        return (cs[win:win + arr.shape[0], :, :] - cs[:arr.shape[0], :, :]) / float(win)
    return (cs[:, win:win + arr.shape[1], :] - cs[:, :arr.shape[1], :]) / float(win)


def _blur_fast(arr: np.ndarray, rad_x: float, rad_y: float = None, passes: int = 2) -> np.ndarray:
    """Fast Gaussian-like multi-pass separable box blur with smart downsampling for large radii."""
    if rad_y is None:
        rad_y = rad_x
    rx = float(max(0.0, rad_x))
    ry = float(max(0.0, rad_y))
    if rx < 0.7 and ry < 0.7:
        return arr
    H, W = arr.shape[:2]
    max_r = max(rx, ry)
    scale = 1
    if max_r >= 10 and H > 140 and W > 140:
        scale = 4
    elif max_r >= 3 and H > 96 and W > 96:
        scale = 2
    work = arr[::scale, ::scale] if scale > 1 else arr
    irx = max(0, int(round(rx / scale)))
    iry = max(0, int(round(ry / scale)))
    out = work.astype(np.float32, copy=True)
    for _ in range(max(1, int(passes))):
        if irx > 0:
            out = _box_blur_1d(out, irx, axis=1)
        if iry > 0:
            out = _box_blur_1d(out, iry, axis=0)
    if scale == 1:
        return out
    return _upsample(out, H, W)


_UP_CACHE = {}


def _up_axis(n_src: int, n_dst: int):
    key = (n_src, n_dst)
    v = _UP_CACHE.get(key)
    if v is None:
        g = np.linspace(0.0, n_src - 1.0, n_dst, dtype=np.float32)
        i0 = np.minimum(np.floor(g).astype(np.intp), n_src - 1)
        i1 = np.minimum(i0 + 1, n_src - 1)
        w = (g - i0).astype(np.float32)
        v = _UP_CACHE[key] = (i0, i1, w)
        if len(_UP_CACHE) > 64:
            _UP_CACHE.clear()
    return v


def _upsample(arr: np.ndarray, H: int, W: int) -> np.ndarray:
    """Bilinear resize of a (small, blurred) H' x W' x C array to H x W, one axis at a time
    (the same result as a 2D bilinear sample, ~8x faster: two cheap gathers instead of four big ones)."""
    sh, sw = arr.shape[:2]
    x0, x1, wx = _up_axis(sw, W)
    y0, y1, wy = _up_axis(sh, H)
    wx = wx[None, :, None] if arr.ndim == 3 else wx[None, :]
    a0 = arr[:, x0]
    tmp = a0 + (arr[:, x1] - a0) * wx
    wy = wy[:, None, None] if arr.ndim == 3 else wy[:, None]
    b0 = tmp[y0]
    return b0 + (tmp[y1] - b0) * wy


def _sample_bilinear(arr: np.ndarray, my: np.ndarray, mx: np.ndarray) -> np.ndarray:
    """Bilinear remap. Gathers through flat indices (np.take), which is ~1.7x faster than
    2D fancy indexing on full frames; same result."""
    H, W = arr.shape[:2]
    mx = np.clip(mx, 0.0, W - 1.001)
    my = np.clip(my, 0.0, H - 1.001)
    mx, my = np.broadcast_arrays(np.asarray(mx, dtype=np.float32), np.asarray(my, dtype=np.float32))
    x0 = mx.astype(np.int32)
    y0 = my.astype(np.int32)
    # float32 weights: float32 - int32 would turn the whole frame into slower float64 math
    wx = (mx - x0.astype(np.float32))[..., None]
    wy = (my - y0.astype(np.float32))[..., None]
    idx = y0 * W + x0
    if arr.ndim == 2:
        f = arr.reshape(-1)
        wx, wy = wx[..., 0], wy[..., 0]
    else:
        f = arr.reshape(H * W, arr.shape[2])
    a = f.take(idx, axis=0)
    b = f.take(idx + 1, axis=0)
    top = a + (b - a) * wx
    c = f.take(idx + W, axis=0)
    d = f.take(idx + W + 1, axis=0)
    bot = c + (d - c) * wx
    return top + (bot - top) * wy


_PLAN_CACHE = {}


def _bilinear_plan(H: int, W: int, my: np.ndarray, mx: np.ndarray):
    """Flat index and weights for _sample_bilinear, kept so a map that is the same every frame
    is worked out once."""
    mx = np.clip(np.asarray(mx, dtype=np.float32), 0.0, W - 1.001)
    my = np.clip(np.asarray(my, dtype=np.float32), 0.0, H - 1.001)
    mx, my = np.broadcast_arrays(mx, my)
    x0 = mx.astype(np.int32)
    y0 = my.astype(np.int32)
    wx = (mx - x0.astype(np.float32))[..., None]
    wy = (my - y0.astype(np.float32))[..., None]
    idx = y0 * W + x0
    return idx, wx, wy


def _quad(arr: np.ndarray) -> np.ndarray:
    """Each pixel with its right, lower and lower-right neighbours side by side, so one gather per
    sample fetches all four (about 2.5x faster than four separate gathers when many samples share a frame)."""
    H, W, C = arr.shape
    p = np.pad(arr, ((0, 1), (0, 1), (0, 0)), mode="edge")
    q = np.empty((H, W, 4, C), dtype=np.float32)
    q[:, :, 0] = p[:H, :W]
    q[:, :, 1] = p[:H, 1:W + 1]
    q[:, :, 2] = p[1:H + 1, :W]
    q[:, :, 3] = p[1:H + 1, 1:W + 1]
    return q.reshape(H * W, 4 * C)


def _quad_plan(H: int, W: int, my: np.ndarray, mx: np.ndarray):
    """A bilinear sample as one flat index and four corner weights per pixel."""
    idx, wx, wy = _bilinear_plan(H, W, my, mx)
    wx = wx[..., 0].reshape(-1)
    wy = wy[..., 0].reshape(-1)
    w4 = np.empty((wx.size, 4), dtype=np.float32)
    w4[:, 0] = (1.0 - wx) * (1.0 - wy)
    w4[:, 1] = wx * (1.0 - wy)
    w4[:, 2] = (1.0 - wx) * wy
    w4[:, 3] = wx * wy
    return idx.reshape(-1), w4


def _add_quad(acc: np.ndarray, q: np.ndarray, plan) -> None:
    """acc += the bilinear sample of the frame q was made from."""
    idx, w4 = plan
    C = acc.shape[-1]
    g = q.take(idx, axis=0).reshape(idx.size, 4, C)
    a2 = acc.reshape(-1, C)
    a2 += np.einsum("nkc,nk->nc", g, w4)


def _cached_plans(key, build):
    """Maps for one effect setting; only the newest few settings are kept (they cost RAM)."""
    v = _PLAN_CACHE.get(key)
    if v is None:
        v = build()
        if len(_PLAN_CACHE) >= 3:
            _PLAN_CACHE.pop(next(iter(_PLAN_CACHE)))
        _PLAN_CACHE[key] = v
    return v


def _take_shift(arr: np.ndarray, n: int, axis: int) -> np.ndarray:
    """result[j] = arr[clip(j + n)] along axis, built from slices (no index gather)."""
    L = arr.shape[axis]
    n = int(max(-(L - 1), min(L - 1, n)))
    if n == 0:
        return arr
    sl = [slice(None)] * arr.ndim
    if n > 0:
        sl[axis] = slice(n, None)
        body = arr[tuple(sl)]
        sl[axis] = slice(L - 1, L)
        edge = arr[tuple(sl)]
        return np.concatenate([body, np.repeat(edge, n, axis=axis)], axis=axis)
    sl[axis] = slice(0, L + n)
    body = arr[tuple(sl)]
    sl[axis] = slice(0, 1)
    edge = arr[tuple(sl)]
    return np.concatenate([np.repeat(edge, -n, axis=axis), body], axis=axis)


def _shift_bilinear(arr: np.ndarray, dy: float, dx: float) -> np.ndarray:
    """Same as _sample_bilinear(arr, ys + dy, xs + dx) for a whole-frame shift (edges clamped),
    done with slices one axis at a time: a few ms instead of ~100 ms per 720p frame."""
    out = arr
    for axis, d in ((1, dx), (0, dy)):
        if abs(d) <= 1e-4:
            continue
        n = int(math.floor(d))
        w = float(d - n)
        a = _take_shift(out, n, axis)
        out = a if w < 1e-4 else a + (_take_shift(out, n + 1, axis) - a) * w
    return out if out is not arr else arr.copy()


def _sample_nearest(arr: np.ndarray, my: np.ndarray, mx: np.ndarray) -> np.ndarray:
    H, W = arr.shape[:2]
    ix = np.clip(np.rint(mx).astype(np.int32), 0, W - 1)
    iy = np.clip(np.rint(my).astype(np.int32), 0, H - 1)
    return arr[iy, ix]


def _shift_clamp_x(ch: np.ndarray, dx: float) -> np.ndarray:
    H, W = ch.shape[:2]
    idx = np.clip(np.arange(W, dtype=np.int32) - int(round(dx)), 0, W - 1)
    return ch[:, idx]


def _shift_clamp_y(ch: np.ndarray, dy: float) -> np.ndarray:
    H, W = ch.shape[:2]
    idx = np.clip(np.arange(H, dtype=np.int32) - int(round(dy)), 0, H - 1)
    return ch[idx, :]


_LUMA_W = np.array([0.114, 0.587, 0.299], dtype=np.float32)


def _luma(arr: np.ndarray) -> np.ndarray:
    # BGR -> Rec.601 luma
    if arr.dtype == np.float32 and arr.ndim == 3 and arr.shape[2] == 3:
        out = arr[..., 2] * np.float32(0.299)
        out += arr[..., 1] * np.float32(0.587)
        out += arr[..., 0] * np.float32(0.114)
        return out
    return arr[..., 2] * 0.299 + arr[..., 1] * 0.587 + arr[..., 0] * 0.114


def _hex_bgr(hexc: str):
    s = (hexc or "#FF9A3C").lstrip("#")
    if len(s) != 6:
        return np.array([60.0, 154.0, 255.0], dtype=np.float32)
    try:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
        return np.array([float(b), float(g), float(r)], dtype=np.float32)
    except ValueError:
        return np.array([60.0, 154.0, 255.0], dtype=np.float32)


def _rng(seed_id, fid, step):
    return random.Random(hash((seed_id, fid, int(step))) & 0xFFFFFFFF)


def _mix(orig: np.ndarray, mod: np.ndarray, k: float) -> np.ndarray:
    k = max(0.0, min(1.0, float(k)))
    if k <= 0.0001:
        return orig
    if k >= 0.9999:
        return mod
    # orig + (mod - orig) * k: one new array instead of three
    out = np.subtract(mod, orig, dtype=np.float32)
    out *= np.float32(k)
    out += orig
    return out


_VIG_CACHE = {}


def _vignette_factor(H: int, W: int, radius: float = 0.5, feather: float = 0.6, roundness: float = 0.65) -> np.ndarray:
    """The same mask every frame for the same size and settings, so it is worked out once."""
    key = (H, W, float(radius), float(feather), float(roundness))
    v = _VIG_CACHE.get(key)
    if v is None:
        v = _vignette_calc(H, W, radius, feather, roundness)
        v.flags.writeable = False
        if len(_VIG_CACHE) > 48:
            _VIG_CACHE.clear()
        _VIG_CACHE[key] = v
    return v


def _vignette_calc(H: int, W: int, radius: float, feather: float, roundness: float) -> np.ndarray:
    nx, ny, _, _, _, _, _ = _grid(H, W)
    # Roundness 0 = rectangular, 1 = circular/elliptical
    p_exp = 2.0 + (1.0 - max(0.0, min(1.0, roundness))) * 4.0
    d = np.power(np.power(np.abs(nx), p_exp) + np.power(np.abs(ny), p_exp), 1.0 / p_exp)
    r0 = 0.28 + 0.68 * max(0.0, min(1.0, radius))
    fw = 0.12 + 0.72 * max(0.0, min(1.0, feather))
    u = np.clip((d - r0) / fw, 0.0, 1.0)
    return (u * u * (3.0 - 2.0 * u))[..., None]


def _radial_gradient_overlay(H: int, W: int, cx_n: float, cy_n: float, rad_n: float, col_bgr: np.ndarray, alpha: float) -> np.ndarray:
    nx, ny, _, _, _, _, _ = _grid(H, W)
    dx = (nx - (cx_n * 2.0 - 1.0)) * (W / max(1.0, float(min(W, H))))
    dy = (ny - (cy_n * 2.0 - 1.0)) * (H / max(1.0, float(min(W, H))))
    dist = np.sqrt(dx * dx + dy * dy) / max(0.15, float(rad_n) * 2.0)
    w = np.power(np.clip(1.0 - dist, 0.0, 1.0), 1.8) * float(alpha)
    return w[..., None] * col_bgr[None, None, :]


# ===================================================================== A. RETRO & VINTAGE

def op_old_tv(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    nx, ny, xs, ys, _, r2, _ = _grid(H, W)
    curv = p["curvature"] * k
    dist = p["distortion"] * k
    rgb_s = p["rgb_sep"] * k
    scan = p["scanlines"] * k
    stat = p["static"] * k
    flick = p["flicker"] * k

    # Barrel screen curvature + animated horizontal sync wave
    scale_r = 1.0 + curv * 0.32 * r2
    mx = (nx * scale_r * 0.5 + 0.5) * (W - 1)
    my = (ny * scale_r * 0.5 + 0.5) * (H - 1)
    if dist > 0.005:
        wave = np.sin(ny * 26.0 + lt * 13.0) * (W * 0.018 * dist)
        band = np.exp(-np.square(((ny + 1.0) * 0.5 - ((lt * 0.55) % 1.0)) * 9.0)) * (W * 0.045 * dist)
        mx = mx + wave + band
    out = _sample_bilinear(arr, my, mx)

    # Mask corners outside curved CRT bezel
    if curv > 0.01:
        oob = (np.abs(nx * scale_r) > 1.0) | (np.abs(ny * scale_r) > 1.0)
        if np.any(oob):
            out = np.where(oob[..., None], out * (1.0 - min(0.95, curv * 1.4)), out)

    # RGB phosphor separation
    sh = max(0, int(round(W * 0.016 * rgb_s)))
    if sh > 0:
        out[..., 2] = _shift_clamp_x(out[..., 2], sh)
        out[..., 0] = _shift_clamp_x(out[..., 0], -sh)

    # Scanlines
    if scan > 0.01:
        period = max(2.0, H / 140.0)
        sl = 0.5 + 0.5 * np.sin((ys / period) * math.pi * 2.0)
        out *= (1.0 - scan * 0.42 * (1.0 - sl[..., None]))

    # Static snow + flicker
    if stat > 0.01:
        nz = _sample_noise(H, W, int(t * 24) + 3, block_px=max(1.0, min(W, H) / 280.0), mono=True)
        out = out + nz * (48.0 * stat)
    if flick > 0.01:
        fl = 1.0 + flick * 0.18 * math.sin(lt * 47.0 + math.sin(lt * 19.0))
        out = out * fl
    # CRT edge shadow
    vig = _vignette_factor(H, W, 0.42, 0.55, 0.45)
    out = out * (1.0 - vig * (0.45 * k))
    return _mix(arr, np.clip(out, 0, 255), min(1.0, k * 1.15))


def op_vhs(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    _, ny, xs, ys, _, _, _ = _grid(H, W)
    noise_p = p["noise"] * k
    track = p["tracking"] * k
    bleed = p["color_bleed"] * k
    rgb_s = p["rgb_sep"] * k
    jit = p["jitter"] * k
    tape = p["tape_distortion"] * k

    # Head-switch vertical jitter + horizontal slice warble
    step = int(lt * 18)
    rng = _rng(sid, "vhs", step)
    dy = rng.uniform(-0.018, 0.018) * H * jit if jit > 0.01 else 0.0
    dx_base = rng.uniform(-0.008, 0.008) * W * jit if jit > 0.01 else 0.0

    # Tracking bar moving vertically + tape horizontal warp
    track_y = ((lt * 0.38) % 1.2) - 0.1
    band_dist = np.abs((ny + 1.0) * 0.5 - track_y)
    track_mask = np.clip(1.0 - band_dist / (0.04 + 0.08 * max(0.1, track)), 0.0, 1.0)
    dx_rows = dx_base + track_mask * np.sin(ny * 75.0 + lt * 35.0) * (W * 0.045 * tape)
    if tape > 0.01:
        dx_rows = dx_rows + np.sin(ny * 14.0 + lt * 8.0) * (W * 0.012 * tape)
    # Bottom tape crease noise
    bot_mask = np.clip(((ny + 1.0) * 0.5 - 0.88) / 0.12, 0.0, 1.0)
    dx_rows = dx_rows + bot_mask * np.sin(ny * 95.0 + lt * 50.0) * (W * 0.03 * tape)

    mx = xs + dx_rows
    my = ys + dy
    out = _sample_nearest(arr, my, mx) if (jit > 0.01 or tape > 0.01 or track > 0.01) else arr.copy()

    # Horizontal chroma bleed & RGB offset
    sh = max(1, int(round(W * 0.016 * rgb_s))) if rgb_s > 0.02 else 0
    if bleed > 0.02 or sh > 0:
        blurred = _blur_fast(out, max(2.0, W * 0.025 * bleed), 0.5, passes=1)
        # Keep sharp luma + smeared warm/magenta chroma
        lum = _luma(out)[..., None]
        blum = _luma(blurred)[..., None]
        out = np.where(True, out * (1.0 - 0.55 * bleed) + (blurred - blum + lum) * (0.55 * bleed), out)
        if sh > 0:
            out[..., 2] = _shift_clamp_x(out[..., 2], sh)
            out[..., 0] = _shift_clamp_x(out[..., 0], -sh)

    # Analog tape black lift & warm magenta cast
    out = out * (1.0 - 0.08 * k) + np.array([12.0, 6.0, 16.0], dtype=np.float32) * k

    # Tracking white static streaks + analog noise
    if track > 0.01:
        tr_nz = _sample_noise(H, W, step + 5, block_px=max(1.0, min(W, H) / 180.0), mono=False)
        out = out + np.abs(tr_nz) * track_mask[..., None] * (110.0 * track)
    if noise_p > 0.01:
        nz = _sample_noise(H, W, step + 9, block_px=max(1.0, min(W, H) / 260.0), mono=False)
        out = out + nz * (36.0 * noise_p)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_film_8mm(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    _, _, xs, ys, _, _, _ = _grid(H, W)
    grain_p = p["grain"] * k
    dust_p = p["dust"] * k
    scratches_p = p["scratches"] * k
    flick = p["flicker"] * k
    warm = p["warmth"] * k
    jit = p["frame_jitter"] * k

    step = int(lt * 15)
    rng = _rng(sid, "8mm", step)
    if jit > 0.01:
        dx = rng.uniform(-0.014, 0.014) * W * jit
        dy = rng.uniform(-0.014, 0.014) * H * jit
        out = _shift_bilinear(arr, dy, dx)
    else:
        out = arr.copy()

    # Warm vintage sepia/amber grade
    lum = _luma(out)[..., None]
    sepia = np.concatenate([lum * 0.72, lum * 0.94, np.minimum(255.0, lum * 1.16)], axis=2)
    out = _mix(out, sepia, 0.65 * warm)
    if flick > 0.01:
        out = out * (1.0 + rng.uniform(-0.16, 0.16) * flick)
    if grain_p > 0.01:
        nz = _sample_noise(H, W, step + 2, block_px=max(1.2, min(W, H) / 220.0), mono=True)
        out = out + nz * (34.0 * grain_p)

    # Vertical hairline scratches + dust specks
    if scratches_p > 0.01:
        n_sc = max(1, int(round(1 + 5 * scratches_p)))
        wline = max(1, int(round(W / 450.0)))
        for _ in range(n_sc):
            sx = int(rng.uniform(0.05, 0.95) * W)
            dark = rng.random() > 0.35
            val = np.array([15.0, 12.0, 10.0], dtype=np.float32) if dark else np.array([220.0, 230.0, 240.0], dtype=np.float32)
            a_sc = 0.55 * scratches_p
            x0, x1 = max(0, sx), min(W, sx + wline)
            out[:, x0:x1] = out[:, x0:x1] * (1.0 - a_sc) + val * a_sc
    if dust_p > 0.01:
        n_d = max(1, int(round(3 + 12 * dust_p)))
        for _ in range(n_d):
            dx0 = int(rng.uniform(0.02, 0.98) * W)
            dy0 = int(rng.uniform(0.02, 0.98) * H)
            sz = max(1, int(round(rng.uniform(1.0, max(2.0, min(W, H) / 110.0)))))
            y0, y1 = max(0, dy0 - sz), min(H, dy0 + sz + 1)
            x0, x1 = max(0, dx0 - sz), min(W, dx0 + sz + 1)
            out[y0:y1, x0:x1] *= (1.0 - 0.65 * dust_p)

    vig = _vignette_factor(H, W, 0.42, 0.48, 0.72)
    out = out * (1.0 - vig * (0.65 * k))
    return _mix(arr, np.clip(out, 0, 255), k)


def op_vintage_fade(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    fade = p["fade"] * k
    warm = p["warmth"] * k
    cont = p["contrast"] * k
    vig_p = p["vignette"] * k

    # Desaturate gently + contrast curve + milky shadow lift + warm highlights
    lum = _luma(arr)[..., None]
    out = arr * (1.0 - 0.32 * k) + lum * (0.32 * k)
    cf = 1.0 + (cont - 0.4) * 0.75
    out = (out - 128.0) * cf + 128.0
    # Lifted milky shadow/toe fade across full tonal range + warm highlights
    out = out * (1.0 - 0.26 * fade) + np.array([46.0, 40.0, 36.0], dtype=np.float32) * fade + np.array([-8.0, 4.0, 14.0], dtype=np.float32) * warm
    if vig_p > 0.01:
        out = out * (1.0 - _vignette_factor(H, W, 0.48, 0.60, 0.68) * (0.62 * vig_p))
    return _mix(arr, np.clip(out, 0, 255), k)


def op_retro_camera(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    sep = p["sepia"] * k
    cont = p["contrast"] * k
    vig_p = p["vignette"] * k
    grn = p["grain"] * k
    brd = p["border"] * k

    lum = _luma(arr)[..., None]
    retro_tint = np.concatenate([
        np.clip(arr[..., 0:1] * 0.82 + lum * 0.14 + 12.0, 0, 255),
        np.clip(arr[..., 1:2] * 0.95 + lum * 0.08 + 6.0, 0, 255),
        np.clip(arr[..., 2:3] * 1.05 + lum * 0.12 + 10.0, 0, 255),
    ], axis=2)
    out = _mix(arr, retro_tint, min(1.0, 0.85 * sep + 0.15 * k))
    out = (out - 128.0) * (1.0 + 0.55 * cont) + 128.0
    if grn > 0.01:
        out = out + _sample_noise(H, W, int(lt * 18), block_px=1.5, mono=True) * (24.0 * grn)
    if vig_p > 0.01:
        out = out * (1.0 - _vignette_factor(H, W, 0.45, 0.55, 0.7) * (0.7 * vig_p))
    if brd > 0.05:
        nx, ny, _, _, _, _, _ = _grid(H, W)
        thx = 1.0 - 0.05 * brd
        thy = 1.0 - 0.06 * brd
        frame_mask = (np.abs(nx) > thx) | (np.abs(ny) > thy)
        out = np.where(frame_mask[..., None], np.array([12.0, 14.0, 16.0], dtype=np.float32), out)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_film_burn(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    inten = p["intensity"] * k
    warm = p["warmth"]
    spread = 0.28 + 0.55 * p["spread"]
    spd = 0.3 + 1.4 * p["speed"]
    phase = lt * spd
    cols = (
        np.array([0.0, 105.0, 255.0], dtype=np.float32),
        np.array([10.0, 185.0 + 50.0 * warm, 255.0], dtype=np.float32),
        np.array([15.0, 40.0, 255.0], dtype=np.float32),
    )
    burn = np.zeros_like(arr)
    for i, col in enumerate(cols):
        r = _rng(sid, "burn", i)
        cx = (r.uniform(0.05, 0.95) + math.sin(phase * (1.6 + 0.4 * i) + i) * 0.25) % 1.0
        cy = (r.uniform(0.05, 0.95) + math.cos(phase * (1.2 + 0.3 * i) + i * 2) * 0.2) % 1.0
        burn += _radial_gradient_overlay(H, W, cx, cy, spread * (0.7 + 0.3 * i), col, min(1.0, 0.85 * inten))
    # Screen blend: 255 - (255-a)*(255-b)/255
    burn = np.clip(burn + 80.0 * inten * inten, 0, 255)
    out = 255.0 - ((255.0 - arr) * (255.0 - burn) / 255.0)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_retro_color(arr, k, p, t, lt, sid):
    sat = p["saturation"] * k
    warm = p["warmth"] * k
    teal = p["teal_split"] * k
    fade = p["fade"] * k

    lum = _luma(arr)[..., None]
    out = lum + (arr - lum) * (1.0 + 0.75 * sat)
    # Split toning: shadows -> cool teal, highlights -> warm golden
    sh_w = np.clip(1.0 - lum / 145.0, 0.0, 1.0)
    hi_w = np.clip((lum - 110.0) / 145.0, 0.0, 1.0)
    out = out + sh_w * np.array([38.0, 24.0, -28.0], dtype=np.float32) * teal
    out = out + hi_w * np.array([-22.0, 14.0, 38.0], dtype=np.float32) * warm
    if fade > 0.01:
        out = out * (1.0 - 0.16 * fade) + 28.0 * fade
    return _mix(arr, np.clip(out, 0, 255), k)


def op_analog_tape(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    _, ny, xs, ys, _, _, _ = _grid(H, W)
    wear = p["wear"] * k
    track = p["tracking"] * k
    drop = p["dropout"] * k
    cshift = p["color_shift"] * k
    spd = 0.4 + 1.8 * p["speed"]

    step = int(lt * 16 * spd)
    rng = _rng(sid, "tape", step)
    # Vertical roll wobble + horizontal analog wave
    dx = np.sin(ny * 22.0 + lt * 10.0 * spd) * (W * 0.015 * wear)
    if track > 0.01:
        ty = ((lt * 0.42 * spd) % 1.0)
        tm = np.exp(-np.square(((ny + 1.0) * 0.5 - ty) * 14.0))
        dx = dx + tm * np.sin(ny * 120.0) * (W * 0.05 * track)
    out = _sample_nearest(arr, ys, xs + dx)
    # Color shift
    if cshift > 0.01:
        sh = max(1, int(round(W * 0.018 * cshift)))
        out[..., 2] = _shift_clamp_x(out[..., 2], sh)
        out[..., 0] = _shift_clamp_x(out[..., 0], -sh)
        # Subtle hue rotation between R/B
        out[..., 1] = np.clip(out[..., 1] * (1.0 - 0.1 * cshift) + out[..., 2] * (0.1 * cshift), 0, 255)
    # Tape dropout bright horizontal streaks
    if drop > 0.01:
        n_d = max(1, int(round(2 + 8 * drop)))
        for _ in range(n_d):
            ry = int(rng.uniform(0.0, 0.98) * H)
            x0 = int(rng.uniform(0.0, 0.75) * W)
            ln = int(rng.uniform(0.05, 0.30) * W)
            out[ry:min(H, ry + max(1, H // 240)), x0:min(W, x0 + ln)] = np.array([235.0, 235.0, 240.0], dtype=np.float32)
    out = out + _sample_noise(H, W, step, block_px=1.5, mono=False) * (24.0 * wear)
    return _mix(arr, np.clip(out, 0, 255), k)


# ===================================================================== B. NOISE & TEXTURE

def op_tv_static(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    _, _, _, ys, _, _, _ = _grid(H, W)
    na = p["noise_amount"] * k
    dens = p["static_density"]
    flick = p["flicker"] * k
    hl = p["h_lines"] * k

    step = int(t * 24)
    blk = max(1.0, (1.4 - 0.9 * dens) * max(1.0, min(W, H) / 220.0))
    nz = _sample_noise(H, W, step, block_px=blk, mono=True)
    snow = np.clip(128.0 + nz * (75.0 + 45.0 * dens), 0, 255)
    # Blend desaturated video with heavy salt-and-pepper snow + rolling bars
    lum = _luma(arr)[..., None]
    base = _mix(arr, lum, 0.55 * k)
    out = _mix(base, snow, min(0.92, 0.15 + 0.78 * na))
    if hl > 0.01:
        rng = _rng(sid, "tvs", step)
        for _ in range(max(1, int(round(2 + 8 * hl)))):
            y0 = rng.randint(0, max(0, H - 3))
            h_bar = max(1, int(round(H * rng.uniform(0.004, 0.025))))
            out[y0:min(H, y0 + h_bar)] = np.clip(out[y0:min(H, y0 + h_bar)] + rng.uniform(-90, 120) * hl, 0, 255)
    if flick > 0.01:
        out = out * (1.0 + 0.25 * flick * math.sin(t * 53.0))
    return _mix(arr, np.clip(out, 0, 255), k)


def op_grain(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    ga = p["grain_amount"] * k
    gsz = max(1.0, float(p["grain_size"]))
    spd = max(0.05, float(p["grain_speed"]))
    mono = bool(p["monochrome"])

    step = int(lt * (4.0 + 32.0 * spd))
    blk = max(1.0, (gsz / 22.0) * max(1.0, min(W, H) / 360.0))
    nz = _sample_noise(H, W, step, block_px=blk, mono=mono)
    # Luminance-weighted film grain (stronger in midtones, gentle in pure highlights/blacks)
    lum = _luma(arr)[..., None] / 255.0
    mid_w = 0.45 + 0.55 * (4.0 * lum * (1.0 - lum))
    out = arr + nz * (48.0 * ga * mid_w)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_digital_noise(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    na = p["noise_amount"] * k
    nsz = max(1.0, float(p["noise_size"]))
    cnoise = p["color_noise"]

    step = int(t * 24)
    blk = max(1.0, (nsz / 18.0) * max(1.0, min(W, H) / 360.0))
    mono_nz = _sample_noise(H, W, step, block_px=blk, mono=True)
    col_nz = _sample_noise(H, W, step + 3, block_px=blk, mono=False)
    nz = _mix(mono_nz, col_nz, cnoise)
    out = arr + nz * (58.0 * na)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_dust_scratches(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    dust = p["dust_amount"] * k
    scr = p["scratches"] * k
    cont = p["contrast"] * k
    spd = 0.25 + 1.5 * p["speed"]

    step = int(lt * 14 * spd)
    rng = _rng(sid, "dust", step)
    out = (arr - 128.0) * (1.0 + 0.35 * cont) + 128.0
    if dust > 0.01:
        n_d = max(2, int(round(5 + 24 * dust)))
        for _ in range(n_d):
            x = int(rng.uniform(0, W))
            y = int(rng.uniform(0, H))
            sz = max(1, int(round(rng.uniform(1, max(2, min(W, H) / 95.0)))))
            bright = rng.random() > 0.45
            col = np.array([235.0, 235.0, 240.0] if bright else [18.0, 18.0, 18.0], dtype=np.float32)
            a = 0.72 * dust
            out[max(0, y - sz):min(H, y + sz), max(0, x - sz):min(W, x + sz)] = (
                out[max(0, y - sz):min(H, y + sz), max(0, x - sz):min(W, x + sz)] * (1.0 - a) + col * a
            )
    if scr > 0.01:
        n_s = max(1, int(round(1 + 7 * scr)))
        lw = max(1, int(round(W / 420.0)))
        for _ in range(n_s):
            sx = int(rng.uniform(0.02, 0.98) * W)
            col = np.array([235.0, 240.0, 240.0] if rng.random() > 0.5 else [15.0, 15.0, 15.0], dtype=np.float32)
            a = 0.65 * scr
            out[:, max(0, sx):min(W, sx + lw)] = out[:, max(0, sx):min(W, sx + lw)] * (1.0 - a) + col * a
    return _mix(arr, np.clip(out, 0, 255), k)


def op_random_grain(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    ga = p["grain_amount"] * k
    rough = p["roughness"]
    cont = p["contrast"] * k
    step = int(t * 24)
    nz = _sample_noise(H, W, step + 13, block_px=1.0 + rough * 2.5, mono=(rough < 0.7))
    out = (arr - 128.0) * (1.0 + 0.35 * cont) + 128.0 + nz * ((32.0 + 40.0 * rough) * ga)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_film_dirt(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    da = p["dirt_amount"] * k
    blobs = p["blobs"] * k
    smudge = p["smudge"] * k
    tint = p["tint"] * k
    step = int(lt * 10)
    rng = _rng(sid, "dirt", step)

    out = arr.copy()
    if tint > 0.01:
        out = out * (1.0 - 0.18 * tint) + np.array([15.0, 28.0, 42.0], dtype=np.float32) * tint
    if smudge > 0.01:
        nx, ny, _, _, _, _, _ = _grid(H, W)
        mottle = np.sin(nx * 5.2 + step * 0.7) * np.cos(ny * 4.8 - step * 0.5)
        out = out * (1.0 - np.clip(0.32 * smudge * (0.5 + 0.5 * mottle[..., None]), 0.0, 0.5))
    if blobs > 0.01 or da > 0.01:
        n_b = max(2, int(round(4 + 14 * max(blobs, da))))
        for _ in range(n_b):
            bx = int(rng.uniform(0, W))
            by = int(rng.uniform(0, H))
            rx = max(2, int(round(rng.uniform(2, max(4, W * (0.01 + 0.025 * blobs))))))
            ry = max(2, int(round(rng.uniform(1, max(3, H * (0.01 + 0.025 * blobs))))))
            dark = 1.0 - min(0.8, 0.3 + 0.5 * da)
            out[max(0, by - ry):min(H, by + ry), max(0, bx - rx):min(W, bx + rx)] *= dark
    return _mix(arr, np.clip(out, 0, 255), k)


def op_paper_texture(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    rough = p["roughness"] * k
    sc = max(1.0, float(p["scale"]))
    warm = p["warmth"] * k
    vig_p = p["vignette"] * k

    blk = max(1.5, (sc / 16.0) * max(1.0, min(W, H) / 360.0))
    tex_hi = _sample_noise(H, W, 17, block_px=blk, mono=True)
    tex_lo = _sample_noise(H, W, 23, block_px=blk * 3.0, mono=True)
    paper = np.clip(0.92 + 0.14 * rough * (tex_hi * 0.65 + tex_lo * 0.35), 0.55, 1.15)
    out = arr * paper
    if warm > 0.01:
        out = _mix(out, out * np.array([0.88, 0.96, 1.04], dtype=np.float32) + np.array([8.0, 14.0, 20.0], dtype=np.float32), warm * 0.7)
    if vig_p > 0.01:
        out = out * (1.0 - _vignette_factor(H, W, 0.45, 0.58, 0.55) * (0.55 * vig_p))
    return _mix(arr, np.clip(out, 0, 255), k)


def op_noise_flicker(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    na = p["noise_amount"] * k
    flick = p["flicker"] * k
    spd = 0.4 + 2.0 * p["speed"]
    pulse = 0.5 + 0.5 * math.sin(lt * 22.0 * spd + math.cos(lt * 13.0 * spd))
    step = int(lt * 24 * spd)
    nz = _sample_noise(H, W, step, block_px=1.6, mono=True)
    out = arr * (1.0 + (pulse - 0.5) * 0.55 * flick) + nz * ((16.0 + 48.0 * pulse) * na)
    return _mix(arr, np.clip(out, 0, 255), k)


# ===================================================================== C. GLITCH & DISTORTION

def op_rgb_split(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    ro = p["red_offset"] * k
    bo = p["blue_offset"] * k
    vert = (p["direction"] == "Vertical")
    edge_int = p["edge_intensity"]

    dim = H if vert else W
    sh_r = max(1, int(round(dim * 0.055 * ro))) if ro > 0.005 else 0
    sh_b = max(1, int(round(dim * 0.055 * bo))) if bo > 0.005 else 0
    out = arr.copy()
    if vert:
        if sh_r:
            out[..., 2] = _shift_clamp_y(arr[..., 2], -sh_r)
        if sh_b:
            out[..., 0] = _shift_clamp_y(arr[..., 0], sh_b)
    else:
        if sh_r:
            out[..., 2] = _shift_clamp_x(arr[..., 2], -sh_r)
        if sh_b:
            out[..., 0] = _shift_clamp_x(arr[..., 0], sh_b)

    if edge_int < 0.99:
        _, _, _, _, r, _, _ = _grid(H, W)
        wmask = np.clip((1.0 - edge_int) + edge_int * (r * 0.85), 0.0, 1.0)[..., None]
        out = arr * (1.0 - wmask) + out * wmask
    return _mix(arr, np.clip(out, 0, 255), k)


def op_chromatic_aberration(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    nx, ny, _, _, _, _, _ = _grid(H, W)
    inten = p["intensity"] * k
    spread = 0.01 + 0.065 * p["radial_spread"]
    bal = p["tint_balance"]

    s_r = 1.0 - spread * inten * (0.6 + 0.8 * bal)
    s_b = 1.0 + spread * inten * (0.6 + 0.8 * (1.0 - bal))
    mx_r = (nx * s_r * 0.5 + 0.5) * (W - 1)
    my_r = (ny * s_r * 0.5 + 0.5) * (H - 1)
    mx_b = (nx * s_b * 0.5 + 0.5) * (W - 1)
    my_b = (ny * s_b * 0.5 + 0.5) * (H - 1)
    out = arr.copy()
    out[..., 2] = _sample_bilinear(arr[..., 2:3], my_r, mx_r)[..., 0]
    out[..., 0] = _sample_bilinear(arr[..., 0:1], my_b, mx_b)[..., 0]
    return _mix(arr, np.clip(out, 0, 255), k)


def op_glitch(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    dist = p["distortion"] * k
    freq = p["frequency"]
    rgb_s = p["rgb_sep"] * k
    bsz = max(1.0, float(p["block_size"]))
    hdisp = p["h_disp"] * k

    step = int(lt * (6.0 + 22.0 * freq))
    rng = _rng(sid, "glitch", step)
    out = arr.copy()
    sh = max(1, int(round(W * 0.032 * max(rgb_s, 0.25 * k)))) if (rgb_s > 0.01 or dist > 0.01) else 0
    if sh:
        out[..., 2] = np.roll(out[..., 2], -sh, axis=1)
        out[..., 0] = np.roll(out[..., 0], sh, axis=1)

    # Horizontal slice displacement tears
    n_slices = max(2, int(round(3 + 12 * max(hdisp, dist))))
    max_dx = max(2, int(round(W * 0.14 * max(hdisp, dist))))
    slice_h_max = max(3, int(round(H * (0.02 + 0.12 * (bsz / 100.0)))))
    for _ in range(n_slices):
        y0 = rng.randint(0, max(0, H - 2))
        y1 = min(H, y0 + rng.randint(2, max(3, slice_h_max)))
        dx = rng.randint(-max_dx, max_dx)
        out[y0:y1] = np.roll(out[y0:y1], dx, axis=1)

    # Digital block corruptions
    if dist > 0.02:
        n_blk = max(1, int(round(2 + 8 * dist)))
        bh = max(4, int(round(H * (0.02 + 0.10 * (bsz / 100.0)))))
        bw = max(6, int(round(W * (0.03 + 0.14 * (bsz / 100.0)))))
        for _ in range(n_blk):
            y0 = rng.randint(0, max(0, H - 2))
            x0 = rng.randint(0, max(0, W - 2))
            y1, x1 = min(H, y0 + rng.randint(4, bh)), min(W, x0 + rng.randint(6, bw))
            mode = rng.randint(0, 2)
            if mode == 0:
                # Channel swap inside corrupted block
                out[y0:y1, x0:x1] = out[y0:y1, x0:x1, ::-1]
            elif mode == 1:
                out[y0:y1, x0:x1, rng.randint(0, 2)] = 255.0
            else:
                out[y0:y1, x0:x1] = np.clip(out[y0:y1, x0:x1] * 0.5 + 128.0, 0, 255)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_pixel_sort(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    thresh = 25.0 + 205.0 * p["threshold"]
    # Animated subtle threshold drift so streaks breathe slightly over time
    thresh_t = np.clip(thresh + math.sin(lt * 4.5) * 14.0 * k, 15.0, 240.0)
    steps = max(2, int(round((6 + 38 * p["length"]) * k)))
    vert = (p["direction"] != "Horizontal")
    inv = bool(p["invert_sort"])

    lum = _luma(arr)
    mask = (lum < thresh_t) if inv else (lum > thresh_t)
    work = arr.copy()
    axis = 0 if vert else 1
    # Fast vectorized directional streak cascade (no Python per-pixel loops!)
    # Double stride doubling gives exponential smear distance in O(log(steps)) iterations!
    cur = work
    m3 = mask[..., None]
    stride = 1
    rem = steps
    while rem > 0:
        sh = min(stride, rem)
        shifted = np.roll(cur, sh, axis=axis)
        sh_mask = np.roll(m3, sh, axis=axis)
        cond = m3 & sh_mask
        cur = np.where(cond, (np.minimum(cur, shifted) if inv else np.maximum(cur, shifted)) * 0.72 + shifted * 0.28, cur)
        rem -= sh
        stride = min(12, stride * 2)
    return _mix(arr, cur, k)


def op_wobble(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    nx, ny, xs, ys, _, _, _ = _grid(H, W)
    dist = p["distortion"] * k
    spd = 0.4 + 2.6 * p["speed"]
    wfreq = 2.5 + 16.0 * (1.0 - 0.65 * p["wave_size"])
    if dist <= 0.002:
        return arr
    phase = lt * spd * 3.0
    amp_x = W * 0.038 * dist
    amp_y = H * 0.038 * dist
    dx = amp_x * np.sin(ny * wfreq + phase) + (amp_x * 0.45) * np.cos(nx * wfreq * 0.7 - phase * 1.3)
    dy = amp_y * np.cos(nx * wfreq + phase * 0.9) + (amp_y * 0.45) * np.sin(ny * wfreq * 0.7 + phase * 1.1)
    out = _sample_bilinear(arr, ys + dy, xs + dx)
    return _mix(arr, out, k)


def op_wave_distortion(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    nx, ny, xs, ys, _, _, _ = _grid(H, W)
    amp = p["amplitude"] * k
    freq = 3.0 + 24.0 * p["frequency"]
    spd = 0.3 + 3.0 * p["speed"]
    dmode = p["direction"]

    phase = lt * spd * 4.0
    dx = np.sin(ny * freq + phase) * (W * 0.045 * amp) if dmode in ("Horizontal", "Both") else 0.0
    dy = np.cos(nx * freq + phase * 0.85) * (H * 0.045 * amp) if dmode in ("Vertical", "Both") else 0.0
    out = _sample_bilinear(arr, ys + dy, xs + dx)
    return _mix(arr, out, k)


def op_horizontal_displacement(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    amt = p["amount"] * k
    slices = max(4, int(round(6 + 26 * p["slices"])))
    spd = 0.3 + 2.5 * p["speed"]
    rgb = p["rgb_split"] * k

    _, ny, xs, ys, _, _, _ = _grid(H, W)
    step = int(lt * 12 * spd)
    rng = _rng(sid, "hdisp", step)
    band_idx = np.clip(((ny + 1.0) * 0.5 * slices).astype(np.int32), 0, slices - 1)
    offsets = np.array([rng.uniform(-1.0, 1.0) if rng.random() < 0.75 else 0.0 for _ in range(slices)], dtype=np.float32)
    dx_rows = offsets[band_idx] * (W * 0.10 * amt)
    out = _sample_nearest(arr, ys, xs + dx_rows)
    if rgb > 0.01:
        sh = max(1, int(round(W * 0.02 * rgb)))
        out[..., 2] = _shift_clamp_x(out[..., 2], sh)
        out[..., 0] = _shift_clamp_x(out[..., 0], -sh)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_signal_interference(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    _, ny, xs, ys, _, _, _ = _grid(H, W)
    bars = p["bars"] * k
    stat = p["static"] * k
    dist = p["distortion"] * k
    spd = 0.4 + 2.4 * p["speed"]

    phase = lt * 6.0 * spd
    bar_wave = np.sin(ny * 18.0 - phase) * 0.5 + 0.5
    thick_bar = np.exp(-np.square(((ny + 1.0) * 0.5 - ((lt * 0.65 * spd) % 1.0)) * 7.0))
    dx = thick_bar * np.sin(ny * 85.0 + phase * 3.0) * (W * 0.06 * dist)
    out = _sample_nearest(arr, ys, xs + dx)
    # RF bright/dark horizontal interference bars
    out = out * (1.0 - 0.35 * bars * bar_wave[..., None]) + thick_bar[..., None] * np.array([65.0, 75.0, 60.0], dtype=np.float32) * bars
    if stat > 0.01:
        out = out + _sample_noise(H, W, int(lt * 20 * spd), block_px=max(1.2, min(W, H) / 220.0), mono=False) * (46.0 * stat)
    return _mix(arr, np.clip(out, 0, 255), k)


# ===================================================================== D. CINEMATIC & LIGHT

def op_light_leak(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    bright = p["brightness"] * k
    col_bgr = _hex_bgr(p["color"])
    col_comp = np.clip(np.array([col_bgr[2] * 0.7, col_bgr[0] * 0.9, col_bgr[1] * 0.8 + 40.0], dtype=np.float32), 0, 255)
    spread = 0.35 + 0.55 * p["spread"]
    spd = 0.3 + 1.5 * p["speed"]

    leak = np.zeros_like(arr)
    for i, c in enumerate((col_bgr, col_comp, np.clip(col_bgr * 1.15 + 30.0, 0, 255))):
        r = _rng(sid, "leak", i)
        cx = (r.uniform(-0.05, 0.35) + lt * spd * r.uniform(0.25, 0.65)) % 1.15
        cy = r.uniform(0.05, 0.95)
        leak += _radial_gradient_overlay(H, W, cx, cy, spread * (0.8 + 0.25 * i), c, min(1.0, 0.9 * bright))
    leak = np.clip(leak, 0, 255)
    out = 255.0 - ((255.0 - arr) * (255.0 - leak) / 255.0)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_lens_flare(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    nx, ny, _, _, _, _, _ = _grid(H, W)
    bright = p["brightness"] * k
    sx_n = p["position_x"]
    sy_n = p["position_y"]
    anam = p["anamorphic"] * k
    col_bgr = _hex_bgr(p["color"])

    flare = _radial_gradient_overlay(H, W, sx_n, sy_n, 0.38, col_bgr, 0.95 * bright)
    # Bright white core
    flare += _radial_gradient_overlay(H, W, sx_n, sy_n, 0.14, np.array([255.0, 255.0, 255.0], dtype=np.float32), 0.90 * bright)
    # Opposite axis ghost rings
    flare += _radial_gradient_overlay(H, W, 1.0 - sx_n, 1.0 - sy_n, 0.20, np.clip(col_bgr * 0.8 + 40, 0, 255), 0.45 * bright)
    flare += _radial_gradient_overlay(H, W, 0.5 + (0.5 - sx_n) * 0.4, 0.5 + (0.5 - sy_n) * 0.4, 0.13, np.array([180.0, 255.0, 210.0], dtype=np.float32), 0.38 * bright)

    # Anamorphic horizontal streak
    if anam > 0.01:
        sy_coord = sy_n * 2.0 - 1.0
        sx_coord = sx_n * 2.0 - 1.0
        v_env = np.exp(-np.square((ny - sy_coord) * (22.0 - 8.0 * anam)))
        h_env = np.exp(-np.square((nx - sx_coord) * 1.4))
        flare += (v_env * h_env)[..., None] * col_bgr[None, None, :] * (0.9 * anam)

    flare = np.clip(flare, 0, 255)
    out = 255.0 - ((255.0 - arr) * (255.0 - flare) / 255.0)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_glow(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    inten = p["intensity"] * k
    rad = max(2.0, min(W, H) * (0.015 + 0.075 * p["radius"]))
    thresh = 255.0 * (0.25 + 0.65 * p["threshold"])
    soft = 0.4 + 0.6 * p["softness"]

    lum = _luma(arr)[..., None]
    mask = np.clip((lum - thresh) / max(15.0, 120.0 * soft), 0.0, 1.0)
    hi = arr * mask
    halo = _blur_fast(hi, rad, rad, passes=2) * (1.1 + 1.8 * inten)
    halo = np.clip(halo, 0, 255)
    out = 255.0 - ((255.0 - arr) * (255.0 - halo) / 255.0)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_bloom(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    inten = p["intensity"] * k
    rad = max(4.0, min(W, H) * (0.025 + 0.11 * p["radius"]))
    thresh = 255.0 * (0.15 + 0.65 * p["threshold"])
    soft = 0.5 + 0.8 * p["softness"]

    lum = _luma(arr)[..., None]
    mask = np.clip((lum - thresh) / max(20.0, 130.0 * soft), 0.0, 1.0)
    hi = arr * mask
    b1 = _blur_fast(hi, rad * 0.5, rad * 0.5, passes=2)
    b2 = _blur_fast(hi, rad * 1.4, rad * 1.4, passes=2)
    halo = np.clip((b1 * 0.55 + b2 * 0.65) * (1.2 + 2.0 * inten), 0, 255)
    out = 255.0 - ((255.0 - arr) * (255.0 - halo) / 255.0)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_soft_light(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    inten = p["intensity"] * k
    warm = p["warmth"] * k
    gl = p["glow"] * k
    rad = max(3.0, min(W, H) * 0.04)
    blur = _blur_fast(arr, rad, rad, passes=2)
    # Soft-light diffusion curve blended with Orton mist
    a01 = arr / 255.0
    b01 = blur / 255.0
    sl = (1.0 - 2.0 * b01) * (a01 * a01) + 2.0 * b01 * a01
    out = np.clip(sl * 255.0, 0, 255)
    if gl > 0.01:
        out = _mix(out, 255.0 - ((255.0 - out) * (255.0 - blur * 0.65) / 255.0), gl)
    if warm > 0.01:
        out = out + np.array([-8.0, 6.0, 16.0], dtype=np.float32) * warm
    return _mix(arr, np.clip(out, 0, 255), min(1.0, inten + 0.25 * k))


def op_dark_cinema(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    dark = p["darkness"] * k
    cont = p["contrast"] * k
    mood = p["teal_orange"] * k
    vig_p = p["vignette"] * k

    lum = _luma(arr)[..., None]
    out = arr * (1.0 - 0.35 * dark)
    out = (out - 128.0) * (1.0 + 0.65 * cont) + 128.0 - 18.0 * dark
    # Rich teal shadow bias
    sh = np.clip(1.0 - lum / 150.0, 0.0, 1.0)
    out = out + sh * np.array([28.0, 14.0, -20.0], dtype=np.float32) * mood
    if vig_p > 0.01:
        out = out * (1.0 - _vignette_factor(H, W, 0.42, 0.55, 0.72) * (0.78 * vig_p))
    return _mix(arr, np.clip(out, 0, 255), k)


# ===================================================================== E. BLUR & MOTION

def _qual_taps(q_str: str) -> int:
    return {"Low": 5, "Medium": 9, "High": 15}.get(q_str, 9)


def op_zoom_blur(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    nx, ny, _, _, _, _, _ = _grid(H, W)
    amt = p["amount"] * k
    cx_n = p["center_x"] * 2.0 - 1.0
    cy_n = p["center_y"] * 2.0 - 1.0
    taps = _qual_taps(p["quality"])

    max_str = 0.28 * amt
    if max_str <= 0.002:
        return arr

    def build():
        plans = []
        for i in range(taps):
            frac = i / max(1, taps - 1)
            s = 1.0 - max_str * frac
            mx = ((cx_n + (nx - cx_n) * s) * 0.5 + 0.5) * (W - 1)
            my = ((cy_n + (ny - cy_n) * s) * 0.5 + 0.5) * (H - 1)
            plans.append(_quad_plan(H, W, my, mx))
        return plans

    plans = _cached_plans(("zoom", H, W, round(max_str, 5), round(cx_n, 5), round(cy_n, 5), taps), build)
    q = _quad(arr)
    acc = np.zeros_like(arr)
    for pl in plans:
        _add_quad(acc, q, pl)
    acc *= np.float32(1.0 / taps)
    return _mix(arr, acc, k)


def op_motion_blur(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    amt = p["amount"] * k
    dmode = p["direction"]
    taps = _qual_taps(p["quality"])
    if dmode == "Radial":
        return op_zoom_blur(arr, k, {"amount": p["amount"], "center_x": 0.5, "center_y": 0.5, "quality": p["quality"]}, t, lt, sid)
    span = min(W, H) * 0.08 * amt
    if span < 0.7:
        return arr
    acc = np.zeros_like(arr)
    for i in range(taps):
        u = (i / max(1, taps - 1)) - 0.5
        dx = u * span if dmode == "Horizontal" else 0.0
        dy = u * span if dmode == "Vertical" else 0.0
        # a whole-frame shift: slices, the same pixels as a full bilinear sample
        acc += _shift_bilinear(arr, dy, dx)
    acc *= np.float32(1.0 / taps)
    return _mix(arr, acc, k)


def op_video_blur(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    rad = max(0.0, min(W, H) * 0.08 * p["blur_amount"] * k)
    passes = 3 if p["softness"] > 0.45 else 2
    blurred = _blur_fast(arr, rad, rad, passes=passes)
    dim = max(0.0, min(0.65, p.get("dim", 0.0) * 0.65 * k))
    if dim > 0.002:
        blurred = blurred * (1.0 - dim)
    mode = p.get("blur_mode", "Full Frame")
    if mode == "Full Frame":
        return _mix(arr, blurred, k)
    nx, ny, _, _, r, _, _ = _grid(H, W)
    focus = max(0.05, min(0.95, p["focus_size"]))
    feather = max(0.04, p["feather"] * 0.65)
    if mode == "Edges Only":
        d = np.maximum(np.abs(nx), np.abs(ny))
        mask = np.clip((d - focus) / feather, 0.0, 1.0)
    elif mode == "Center Focus":
        mask = np.clip((r - focus) / feather, 0.0, 1.0)
    else:  # Top & Bottom
        mask = np.clip((np.abs(ny) - focus) / feather, 0.0, 1.0)
    mask = (mask * mask * (3.0 - 2.0 * mask))[..., None] * k
    return arr * (1.0 - mask) + blurred * mask


def op_gaussian_blur(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    rad = max(0.0, min(W, H) * 0.075 * p["radius"] * k)
    passes = 3 if p["softness"] > 0.5 else 2
    out = _blur_fast(arr, rad, rad, passes=passes)
    return _mix(arr, out, k)


def op_radial_blur(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    nx, ny, _, _, _, _, _ = _grid(H, W)
    amt = p["amount"] * k
    clear_r = p["radius"]
    cx_n = p["center_x"] * 2.0 - 1.0
    cy_n = p["center_y"] * 2.0 - 1.0
    zoomed = op_zoom_blur(arr, k, {"amount": p["amount"], "center_x": p["center_x"], "center_y": p["center_y"], "quality": "Medium"}, t, lt, sid)
    key = ("radial_mask", H, W, round(cx_n, 5), round(cy_n, 5), round(float(clear_r), 5))
    w = _VIG_CACHE.get(key)
    if w is None:
        dist = np.sqrt(np.square(nx - cx_n) + np.square(ny - cy_n))
        w = np.clip((dist - clear_r * 0.7) / 0.55, 0.0, 1.0)[..., None].astype(np.float32)
        if len(_VIG_CACHE) > 48:
            _VIG_CACHE.clear()
        _VIG_CACHE[key] = w
    # arr * (1 - w) + zoomed * w, with one new array
    out = zoomed - arr
    out *= w
    out += arr
    return out


def op_directional_blur(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    amt = p["amount"] * k
    ang = math.radians(float(p["angle"]))
    taps = _qual_taps(p["quality"])
    span = min(W, H) * 0.09 * amt
    if span < 0.7:
        return arr
    ux, uy = math.cos(ang) * span, math.sin(ang) * span
    acc = np.zeros_like(arr)
    for i in range(taps):
        u = (i / max(1, taps - 1)) - 0.5
        acc += _shift_bilinear(arr, u * uy, u * ux)
    acc *= np.float32(1.0 / taps)
    return _mix(arr, acc, k)


def op_dreamy_blur(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    amt = p["amount"] * k
    gl = p["glow"] * k
    pastel = p["pastel"] * k
    rad = max(3.0, min(W, H) * 0.055 * (0.3 + 0.7 * p["amount"]))
    blur = _blur_fast(arr, rad, rad, passes=3)
    dream = _mix(arr, blur, 0.72 * amt)
    if gl > 0.01:
        dream = 255.0 - ((255.0 - dream) * (255.0 - blur * (0.55 * gl)) / 255.0)
    if pastel > 0.01:
        dream = dream * (1.0 - 0.22 * pastel) + np.array([250.0, 240.0, 252.0], dtype=np.float32) * (0.22 * pastel)
    return _mix(arr, np.clip(dream, 0, 255), k)


def op_tilt_shift(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    _, ny, _, _, _, _, _ = _grid(H, W)
    ba = p["blur_amount"] * k
    fpos = p["focus_pos"] * 2.0 - 1.0
    fwid = 0.08 + 0.65 * p["focus_width"]
    sat = p["saturation"] * k

    rad = max(2.0, min(W, H) * 0.055 * ba)
    blurred = _blur_fast(arr, rad, rad, passes=3)
    dist = np.abs(ny - fpos)
    mask = np.clip((dist - fwid * 0.5) / max(0.12, fwid * 0.65), 0.0, 1.0)
    mask = (mask * mask * (3.0 - 2.0 * mask))[..., None]
    out = arr * (1.0 - mask) + blurred * mask
    if sat > 0.01:
        lum = _luma(out)[..., None]
        out = lum + (out - lum) * (1.0 + 0.65 * sat)
    return _mix(arr, np.clip(out, 0, 255), k)


def op_spin_blur(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    nx, ny, _, _, _, _, _ = _grid(H, W)
    amt = p["amount"] * k
    cx_n = p["center_x"] * 2.0 - 1.0
    cy_n = p["center_y"] * 2.0 - 1.0
    taps = _qual_taps(p["quality"])
    max_ang = 0.24 * amt
    if max_ang < 0.004:
        return arr
    rx = (nx - cx_n) * (W / float(max(1, min(W, H))))
    ry = (ny - cy_n) * (H / float(max(1, min(W, H))))

    def build():
        plans = []
        for i in range(taps):
            a = ((i / max(1, taps - 1)) - 0.5) * 2.0 * max_ang
            ca, sa = math.cos(a), math.sin(a)
            px = cx_n + (rx * ca - ry * sa) * (min(W, H) / float(max(1, W)))
            py = cy_n + (rx * sa + ry * ca) * (min(W, H) / float(max(1, H)))
            mx = (px * 0.5 + 0.5) * (W - 1)
            my = (py * 0.5 + 0.5) * (H - 1)
            plans.append(_quad_plan(H, W, my, mx))
        return plans

    plans = _cached_plans(("spin", H, W, round(max_ang, 5), round(cx_n, 5), round(cy_n, 5), taps), build)
    q = _quad(arr)
    acc = np.zeros_like(arr)
    for pl in plans:
        _add_quad(acc, q, pl)
    acc *= np.float32(1.0 / taps)
    return _mix(arr, acc, k)


# ===================================================================== F. FILM & CAMERA

def _overscan_translate(arr, dx: float, dy: float, zoom: float = 1.0, angle_rad: float = 0.0):
    H, W = arr.shape[:2]
    nx, ny, _, _, _, _, _ = _grid(H, W)
    inv_z = 1.0 / max(1.0, float(zoom))
    rx = nx * inv_z
    ry = ny * inv_z
    if abs(angle_rad) > 1e-4:
        ca, sa = math.cos(-angle_rad), math.sin(-angle_rad)
        rx, ry = rx * ca - ry * sa, rx * sa + ry * ca
    mx = (rx * 0.5 + 0.5) * (W - 1) - dx
    my = (ry * 0.5 + 0.5) * (H - 1) - dy
    if mx.shape == (1, W) and my.shape == (H, 1):
        # no turn: x depends on the column only and y on the row only
        return _sample_separable(arr, my[:, 0], mx[0])
    return _sample_bilinear(arr, my, mx)


def _sample_separable(arr: np.ndarray, my: np.ndarray, mx: np.ndarray) -> np.ndarray:
    """_sample_bilinear for a map whose x depends only on the column and y only on the row:
    the same lerps, one axis at a time, with two cheap gathers instead of four big ones."""
    H, W = arr.shape[:2]
    mx = np.clip(np.asarray(mx, dtype=np.float32), 0.0, W - 1.001)
    my = np.clip(np.asarray(my, dtype=np.float32), 0.0, H - 1.001)
    x0 = mx.astype(np.intp)
    y0 = my.astype(np.intp)
    wx = (mx - x0.astype(np.float32))[None, :, None]
    wy = (my - y0.astype(np.float32))[:, None, None]
    a = arr.take(y0, axis=0)
    c = arr.take(y0 + 1, axis=0)
    top = a.take(x0 + 1, axis=1)
    a = a.take(x0, axis=1)
    top -= a
    top *= wx
    top += a
    bot = c.take(x0 + 1, axis=1)
    c = c.take(x0, axis=1)
    bot -= c
    bot *= wx
    bot += c
    bot -= top
    bot *= wy
    bot += top
    return bot


def op_shake(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    inten = p["intensity"] * k
    spd = 0.4 + 2.2 * p["speed"]
    freq = 0.4 + 1.8 * p["frequency"]
    dmode = p["direction"]

    amp = min(W, H) * 0.055 * inten
    ph = t * 42.0 * spd
    dx = amp * (0.65 * math.sin(ph * freq) + 0.35 * math.cos(ph * 1.73 * freq)) if dmode in ("Horizontal", "Both") else 0.0
    dy = amp * (0.65 * math.cos(ph * 0.87 * freq) + 0.35 * math.sin(ph * 1.41 * freq)) if dmode in ("Vertical", "Both") else 0.0
    zoom = 1.0 + 0.12 * inten
    return _overscan_translate(arr, dx, dy, zoom=zoom)


def op_handheld_camera(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    drift = p["drift"] * k
    breath = p["breathing"] * k
    rot = p["rotation"] * k
    spd = 0.4 + 1.6 * p["speed"]

    ph = lt * 2.2 * spd
    dx = (W * 0.032 * drift) * (0.6 * math.sin(ph) + 0.4 * math.sin(ph * 2.3 + 0.7))
    dy = (H * 0.032 * drift) * (0.6 * math.cos(ph * 0.8) + 0.4 * math.cos(ph * 1.9 + 1.2))
    ang = 0.045 * rot * math.sin(ph * 1.3)
    zoom = 1.0 + 0.08 * max(drift, rot) + 0.04 * breath * (0.5 + 0.5 * math.sin(ph * 0.6))
    return _overscan_translate(arr, dx, dy, zoom=zoom, angle_rad=ang)


def op_film_projector(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    flick = p["flicker"] * k
    jit = p["jitter"] * k
    grn = p["grain"] * k
    vig_p = p["vignette"] * k

    step = int(lt * 18)
    rng = _rng(sid, "proj", step)
    dy = rng.uniform(-0.015, 0.015) * H * jit if jit > 0.01 else 0.0
    out = _overscan_translate(arr, 0.0, dy, zoom=1.0 + 0.04 * jit)
    if flick > 0.01:
        pulse = 1.0 + (rng.uniform(-0.22, 0.14)) * flick
        out = out * pulse
    if grn > 0.01:
        out = out + _sample_noise(H, W, step, block_px=1.6, mono=True) * (28.0 * grn)
    if vig_p > 0.01:
        out = out * (1.0 - _vignette_factor(H, W, 0.42, 0.48, 0.72) * (0.72 * vig_p))
    return _mix(arr, np.clip(out, 0, 255), k)


def op_film_gate_weave(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    wx = p["weave_x"] * k
    wy = p["weave_y"] * k
    spd = 0.3 + 1.8 * p["speed"]
    soft = p["softness"] * k

    ph = lt * 4.5 * spd
    dx = W * 0.028 * wx * (0.65 * math.sin(ph) + 0.35 * math.sin(ph * 2.13 + 0.5))
    dy = H * 0.028 * wy * (0.65 * math.cos(ph * 0.91) + 0.35 * math.cos(ph * 1.77 + 1.1))
    out = _overscan_translate(arr, dx, dy, zoom=1.0 + 0.07 * max(wx, wy))
    if soft > 0.05:
        out = _mix(out, _blur_fast(out, 1.5, 1.5, passes=1), 0.45 * soft)
    return _mix(arr, out, k)


def op_frame_jitter(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    jx = p["jitter_x"] * k
    jy = p["jitter_y"] * k
    spd = 0.3 + 2.0 * p["speed"]
    step = int(lt * 20 * spd)
    rng = _rng(sid, "fjit", step)
    dx = rng.uniform(-0.025, 0.025) * W * jx
    dy = rng.uniform(-0.025, 0.025) * H * jy
    return _overscan_translate(arr, dx, dy, zoom=1.0 + 0.06 * max(jx, jy))


def op_film_flicker(arr, k, p, t, lt, sid):
    flick = p["flicker"] * k
    spd = 0.4 + 2.4 * p["speed"]
    warm = p["warmth"] * k
    step = int(lt * 24 * spd)
    rng = _rng(sid, "fflick", step)
    dip = 1.0 - abs(math.sin(lt * 34.0 * spd)) * 0.38 * flick - rng.uniform(0.0, 0.25) * flick
    out = arr * dip
    if warm > 0.01:
        out = out + np.array([-8.0, 6.0, 18.0], dtype=np.float32) * warm
    return _mix(arr, np.clip(out, 0, 255), k)


def op_old_camera(arr, k, p, t, lt, sid):
    H, W = arr.shape[:2]
    mono = p["monochrome"] * k
    vig_p = p["vignette"] * k
    grn = p["grain"] * k
    fade = p["fade"] * k
    scr = p["scratches"] * k

    lum = _luma(arr)[..., None]
    silver = np.concatenate([lum * 0.85, lum * 0.96, np.minimum(255.0, lum * 1.06)], axis=2)
    out = _mix(arr, silver, min(1.0, 0.3 + 0.7 * mono))
    if fade > 0.01:
        out = out * (1.0 - 0.18 * fade) + 30.0 * fade
    if grn > 0.01:
        out = out + _sample_noise(H, W, int(lt * 16), block_px=1.6, mono=True) * (30.0 * grn)
    if scr > 0.01:
        rng = _rng(sid, "oldc", int(lt * 12))
        lw = max(1, W // 480)
        for _ in range(max(1, int(round(1 + 4 * scr)))):
            sx = int(rng.uniform(0.04, 0.96) * W)
            out[:, max(0, sx):min(W, sx + lw)] *= (1.0 - 0.65 * scr)
    if vig_p > 0.01:
        out = out * (1.0 - _vignette_factor(H, W, 0.38, 0.52, 0.75) * (0.78 * vig_p))
    return _mix(arr, np.clip(out, 0, 255), k)


# ===================================================================== EXTRAS / LEGACY FRAME OPS

def op_zoom_punch(arr, k, p, t, lt, sid):
    sc = 1.0 + (0.08 + 0.32 * p["scale"]) * k
    out = _overscan_translate(arr, 0.0, 0.0, zoom=sc)
    sharp = p["sharpness"] * k
    if sharp > 0.1:
        blur = _blur_fast(out, 1.5, 1.5, passes=1)
        out = np.clip(out + (out - blur) * (0.5 * sharp), 0, 255)
    return out


def op_bw(arr, k, p, t, lt, sid):
    lum = _luma(arr)[..., None]
    cont = 1.0 + (p["contrast"] - 0.5) * 0.85 * k
    warm = p["warmth"] * k
    g = np.clip((lum - 128.0) * cont + 128.0, 0, 255)
    bw3 = np.concatenate([g * (1.0 - 0.18 * warm), g, np.minimum(255.0, g * (1.0 + 0.14 * warm))], axis=2)
    return _mix(arr, bw3, k)


def op_invert(arr, k, p, t, lt, sid):
    inten = p["intensity"] * k
    return _mix(arr, 255.0 - arr, inten)


RENDERERS = {
    # A. Retro & Vintage
    "old_tv": op_old_tv,
    "vhs": op_vhs,
    "film_8mm": op_film_8mm,
    "vintage_fade": op_vintage_fade,
    "retro_camera": op_retro_camera,
    "film_burn": op_film_burn,
    "retro_color": op_retro_color,
    "analog_tape": op_analog_tape,
    # B. Noise & Texture
    "tv_static": op_tv_static,
    "grain": op_grain,
    "digital_noise": op_digital_noise,
    "dust_scratches": op_dust_scratches,
    "random_grain": op_random_grain,
    "film_dirt": op_film_dirt,
    "paper_texture": op_paper_texture,
    "noise_flicker": op_noise_flicker,
    # C. Glitch & Distortion
    "rgb_split": op_rgb_split,
    "chromatic_aberration": op_chromatic_aberration,
    "glitch": op_glitch,
    "pixel_sort": op_pixel_sort,
    "wobble": op_wobble,
    "wave_distortion": op_wave_distortion,
    "horizontal_displacement": op_horizontal_displacement,
    "signal_interference": op_signal_interference,
    # D. Cinematic & Light
    "light_leak": op_light_leak,
    "lens_flare": op_lens_flare,
    "glow": op_glow,
    "bloom": op_bloom,
    "soft_light": op_soft_light,
    "dark_cinema": op_dark_cinema,
    # E. Blur & Motion
    "video_blur": op_video_blur,
    "zoom_blur": op_zoom_blur,
    "motion_blur": op_motion_blur,
    "gaussian_blur": op_gaussian_blur,
    "radial_blur": op_radial_blur,
    "directional_blur": op_directional_blur,
    "dreamy_blur": op_dreamy_blur,
    "tilt_shift": op_tilt_shift,
    "spin_blur": op_spin_blur,
    # F. Film & Camera
    "shake": op_shake,
    "handheld_camera": op_handheld_camera,
    "film_projector": op_film_projector,
    "film_gate_weave": op_film_gate_weave,
    "frame_jitter": op_frame_jitter,
    "film_flicker": op_film_flicker,
    "old_camera": op_old_camera,
    # Extras / Legacy
    "zoom_punch": op_zoom_punch,
    "bw": op_bw,
    "invert": op_invert,
}


# Trending & Looks (1.4.6): our own colour grades, flashes, zooms and stylised looks
from .fx_trend import RENDERERS as _TREND  # noqa: E402

RENDERERS.update(_TREND)
