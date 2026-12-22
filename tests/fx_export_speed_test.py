"""Video effects at export: faster, same picture (1.4.6).
1. Every effect keeps 32-bit pixels (64-bit maths made the next effects about twice as slow).
2. The faster blurs give the same pixels as sampling every tap the plain way.
3. The per-frame wrapper gives the same bytes as before; the vignette mask is worked out once.
4. Export uses every core for effects (two left for FFmpeg on a big CPU).
5. Speed: the blurs are much faster than the plain way, and a whole-video effect export is timed.
usage: QT_QPA_PLATFORM=offscreen python tests/fx_export_speed_test.py"""
import logging
import math
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np

from acs import fx as FX
from acs import fx_ops as OPS
from acs.fx_registry import normalize_item, resolve_params
from acs.paths import tool

ok = True


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + ("  " + str(info) if info else ""))
    ok = ok and bool(cond)


H, W = 480, 854
rng = np.random.default_rng(7)
yy, xx = np.mgrid[0:H, 0:W]
IMG = np.clip(np.stack([128 + 100 * np.sin(xx / 37.0), 128 + 100 * np.cos(yy / 23.0),
                        128 + 90 * np.sin((xx + yy) / 51.0)], 2) + rng.normal(0, 12, (H, W, 3)), 0, 255).astype(np.float32)


def params(fid, **kw):
    p = resolve_params(normalize_item({"fx": fid, "start": 0, "dur": 10, "amt": 1.0}))
    p.update(kw)
    return p


def u8(a):
    return np.clip(a, 0, 255).astype(np.uint8).astype(np.int16)


# 1 ---------------------------------------------------------------- 32-bit pixels
bad = []
for fid, fn in OPS.RENDERERS.items():
    for k, t in ((1.0, 0.37), (0.55, 2.13)):
        out = fn(IMG.copy(), k, params(fid), t, t, "s1")
        if out.dtype != np.float32 or out.shape != IMG.shape or not np.isfinite(out).all():
            bad.append((fid, str(out.dtype)))
check("all %d effects keep 32-bit pixels" % len(OPS.RENDERERS), not bad, bad[:5])


# 2 ---------------------------------------------------------------- same pixels as the plain way
def ref_motion(arr, k, p):
    amt = p["amount"] * k
    taps = OPS._qual_taps(p["quality"])
    span = min(W, H) * 0.08 * amt
    _, _, xs, ys, _, _, _ = OPS._grid(H, W)
    acc = np.zeros_like(arr)
    for i in range(taps):
        u = (i / max(1, taps - 1)) - 0.5
        dx = u * span if p["direction"] == "Horizontal" else 0.0
        dy = u * span if p["direction"] == "Vertical" else 0.0
        acc += OPS._sample_bilinear(arr, ys + dy, xs + dx)
    return OPS._mix(arr, acc / float(taps), k)


def ref_directional(arr, k, p):
    amt = p["amount"] * k
    ang = math.radians(float(p["angle"]))
    taps = OPS._qual_taps(p["quality"])
    span = min(W, H) * 0.09 * amt
    _, _, xs, ys, _, _, _ = OPS._grid(H, W)
    ux, uy = math.cos(ang) * span, math.sin(ang) * span
    acc = np.zeros_like(arr)
    for i in range(taps):
        u = (i / max(1, taps - 1)) - 0.5
        acc += OPS._sample_bilinear(arr, ys + u * uy, xs + u * ux)
    return OPS._mix(arr, acc / float(taps), k)


def ref_zoom(arr, k, p):
    nx, ny, _, _, _, _, _ = OPS._grid(H, W)
    max_str = 0.28 * p["amount"] * k
    cx_n, cy_n = p["center_x"] * 2.0 - 1.0, p["center_y"] * 2.0 - 1.0
    taps = OPS._qual_taps(p["quality"])
    acc = np.zeros_like(arr)
    for i in range(taps):
        s = 1.0 - max_str * (i / max(1, taps - 1))
        acc += OPS._sample_bilinear(arr, ((cy_n + (ny - cy_n) * s) * 0.5 + 0.5) * (H - 1),
                                    ((cx_n + (nx - cx_n) * s) * 0.5 + 0.5) * (W - 1))
    return OPS._mix(arr, acc / float(taps), k)


def ref_spin(arr, k, p):
    nx, ny, _, _, _, _, _ = OPS._grid(H, W)
    max_ang = 0.24 * p["amount"] * k
    cx_n, cy_n = p["center_x"] * 2.0 - 1.0, p["center_y"] * 2.0 - 1.0
    taps = OPS._qual_taps(p["quality"])
    m = float(min(W, H))
    rx, ry = (nx - cx_n) * (W / m), (ny - cy_n) * (H / m)
    acc = np.zeros_like(arr)
    for i in range(taps):
        a = ((i / max(1, taps - 1)) - 0.5) * 2.0 * max_ang
        ca, sa = math.cos(a), math.sin(a)
        px = cx_n + (rx * ca - ry * sa) * (m / W)
        py = cy_n + (rx * sa + ry * ca) * (m / H)
        acc += OPS._sample_bilinear(arr, (py * 0.5 + 0.5) * (H - 1), (px * 0.5 + 0.5) * (W - 1))
    return OPS._mix(arr, acc / float(taps), k)


cases = [
    ("motion_blur Horizontal", OPS.op_motion_blur, ref_motion, params("motion_blur", direction="Horizontal")),
    ("motion_blur Vertical", OPS.op_motion_blur, ref_motion, params("motion_blur", direction="Vertical", quality="High")),
    ("directional_blur 30", OPS.op_directional_blur, ref_directional, params("directional_blur", angle=30.0)),
    ("directional_blur 135", OPS.op_directional_blur, ref_directional, params("directional_blur", angle=135.0, quality="Low")),
    ("zoom_blur", OPS.op_zoom_blur, ref_zoom, params("zoom_blur")),
    ("zoom_blur off-centre", OPS.op_zoom_blur, ref_zoom, params("zoom_blur", center_x=0.3, center_y=0.7, quality="High")),
    ("spin_blur", OPS.op_spin_blur, ref_spin, params("spin_blur")),
]
for name, fn, ref, p in cases:
    for k in (1.0, 0.6):
        d = np.abs(u8(fn(IMG.copy(), k, p, 0.5, 0.5, "s")) - u8(ref(IMG.copy(), k, p)))
        check("%s k=%.1f same pixels as the plain way" % (name, k), d.max() <= 1 and (d > 0).mean() < 0.02,
              "max %d, %.3f%% differ by 1" % (d.max(), (d > 0).mean() * 100))

nx, ny, _, _, _, _, _ = OPS._grid(H, W)
for z, dx, dy in ((1.07, 12.3, -4.6), (1.0, -0.4, 0.0), (1.2, 900.0, 300.0)):
    mx = (nx / z * 0.5 + 0.5) * (W - 1) - dx
    my = (ny / z * 0.5 + 0.5) * (H - 1) - dy
    d = np.abs(u8(OPS._sample_separable(IMG, my[:, 0], mx[0])) - u8(OPS._sample_bilinear(IMG, my, mx)))
    check("camera move zoom %.2f same pixels as the plain way" % z, d.max() <= 1 and (d > 0).mean() < 0.02,
          "max %d" % d.max())

# 3 ---------------------------------------------------------------- wrapper and mask
raw = (rng.random((H, W, 4)) * 255).astype(np.uint8).tobytes()
items = [normalize_item({"fx": f, "start": 0, "dur": 100, "amt": 1.0, "id": f}) for f in ("vintage_fade", "film_8mm")]


def old_wrapper(bgra, its, t):
    arr = np.frombuffer(bgra, dtype=np.uint8).reshape(H, W, 4).copy()
    out_f = FX.apply_frame_ops_bgr(arr[..., :3].astype(np.float32), its, t)
    np.clip(out_f, 0.0, 255.0, out=out_f)
    arr[..., :3] = out_f.astype(np.uint8)
    arr[..., 3] = 255
    return arr.tobytes()


check("frame wrapper gives the same bytes as before", FX.render_bgra_frame(raw, items, 1.25, W, H) == old_wrapper(raw, items, 1.25))
plain = np.frombuffer(raw, np.uint8).reshape(H, W, 4).copy()
plain[..., 3] = 255
check("frame with no active effect passes through", FX.render_bgra_frame(raw, items, 500.0, W, H) == plain.tobytes())
v1 = OPS._vignette_factor(H, W, 0.42, 0.48, 0.72)
v2 = OPS._vignette_factor(H, W, 0.42, 0.48, 0.72)
check("vignette mask worked out once and kept safe", v1 is v2 and not v1.flags.writeable)
check("kept vignette mask is the same as a fresh one", np.array_equal(v1, OPS._vignette_calc(H, W, 0.42, 0.48, 0.72)))

# 4 ---------------------------------------------------------------- threads
want = {2: 2, 4: 4, 8: 8, 12: 10, 16: 14, 24: 22, 32: 28, 64: 28}
got = {n: FX.fx_worker_count(n) for n in want}
check("effect threads follow the CPU", got == want, got)
print("     this PC: %d CPU threads -> %d effect threads" % (os.cpu_count() or 0, FX.fx_worker_count()))


# progress bar: the effects pass gets the share of the time it really takes
from acs.adaptive_export_manager import fx_progress_share  # noqa: E402
whole = fx_progress_share([{"fx": "vintage_fade", "start": 0, "dur": 100}], 100.0, 0.04)
half = fx_progress_share([{"fx": "vintage_fade", "start": 0, "dur": 30}, {"fx": "grain", "start": 20, "dur": 30}], 100.0, 0.04)
none = fx_progress_share([], 100.0, 0.04)
check("progress: a whole-video effect gets most of the bar", 0.6 < whole < 0.7, round(whole, 3))
check("progress: effects on half the video get half of that", abs(half - whole * 0.5) < 0.02, round(half, 3))
check("progress: no frame effect keeps the small old share", none == 0.12, none)

# 5 ---------------------------------------------------------------- speed
def ms(fn, n=6):
    fn()
    t0 = time.perf_counter()
    for _ in range(n):
        fn()
    return (time.perf_counter() - t0) / n * 1000.0


for name, fn, ref, p in cases[::2]:
    new_ms = ms(lambda: fn(IMG.copy(), 1.0, p, 0.5, 0.5, "s"))
    old_ms = ms(lambda: ref(IMG.copy(), 1.0, p))
    need = 3.0 if "zoom" not in name and "spin" not in name else 1.25
    check("%s at least %.1fx faster" % (name, need), old_ms / new_ms >= need,
          "%.0f ms instead of %.0f ms (%.1fx)" % (new_ms, old_ms, old_ms / new_ms))

slow = []
for fid, fn in OPS.RENDERERS.items():
    p = params(fid)
    t = ms(lambda: fn(IMG.copy(), 1.0, p, 0.4, 0.4, "s"), n=3)
    slow.append((t, fid))
slow.sort(reverse=True)
print("     slowest effects per 854x480 frame, one thread: " + ", ".join("%s %.0f ms" % (f, t) for t, f in slow[:6]))

# whole-video effect export, like a documentary look: decode -> effects -> encode
work = tempfile.mkdtemp(prefix="mrc_fxspeed_")
dur = 20.0
src = os.path.join(work, "src.mp4")
flags = 0x08000000 if os.name == "nt" else 0
subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=%g" % dur,
                "-f", "lavfi", "-i", "sine=d=%g" % dur, "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", src],
               check=True, creationflags=flags)
logs = []


class Grab(logging.Handler):
    def emit(self, rec):
        logs.append(rec.getMessage())


FX.log.addHandler(Grab())
FX.log.setLevel(logging.INFO)
for look in (("vintage_fade", "film_8mm"), ("motion_blur",)):
    its = [{"fx": f, "start": 0.0, "dur": dur, "amt": 1.0, "id": "e%d" % i} for i, f in enumerate(look)]
    t0 = time.perf_counter()
    args, fc, vin, n = FX.apply_export_fx(["-i", src], "[0:v]fps=30,format=yuv420p[vseq];[0:a]anull[aseq]", "vseq", 1,
                                          its, 1280, 720, 30.0, dur, work)
    took = time.perf_counter() - t0
    fps = dur * 30.0 / took
    span = [a for a in args if str(a).endswith(".mp4") and "fx_span" in str(a)]
    frames = 0
    if span:
        pr = subprocess.run([tool("ffprobe") if os.path.isfile(tool("ffprobe")) else "ffprobe", "-v", "error",
                             "-count_packets", "-select_streams", "v:0", "-show_entries", "stream=nb_read_packets",
                             "-of", "csv=p=0", span[0]], capture_output=True, text=True, creationflags=flags)
        frames = int((pr.stdout or "0").strip() or 0)
    check("%s: every frame exported" % "+".join(look), abs(frames - int(dur * 30)) <= 1, "%d frames" % frames)
    check("%s: export speed" % "+".join(look), fps >= 12.0, "%.0f fps for a %d s 720p video" % (fps, dur))
check("export log says how fast the effects ran", any("Effects span" in m and "fps" in m for m in logs), logs[-1:] if logs else "")

print("ALL OK" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
