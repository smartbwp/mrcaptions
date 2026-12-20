"""Checks for the real-time player and faster export (no window, no sample media needed):
1. motion.adjust_image (one matrix) gives the same picture as the old step-by-step YUV maths.
2. FramePipeline: one job per key at a time, newest frame wins, results reach the UI thread.
3. CaptionStream: the frames it pipes show the caption state the old concat list showed at each output frame.
4. motion.static_place: a placed (and turned) layer lands where the perspective path puts it.
usage: QT_QPA_PLATFORM=offscreen python tests/preview_perf_test.py"""
import math
import os
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
from acs import motion as M

ok = True


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + ("  " + str(info) if info else ""))
    ok = ok and bool(cond)


# 1 ---------------------------------------------------------------- colour maths
def adjust_reference(img, c):
    """The pre-1.4.4 adjust_image maths (without LUT), kept here as the reference."""
    v = M._enh(c, M.adj(c))
    im = img.convertToFormat(QImage.Format_RGB32)
    w, h = im.width(), im.height()
    buf = np.frombuffer(im.constBits(), np.uint8, count=im.sizeInBytes()).reshape(h, im.bytesPerLine() // 4, 4)[:, :w]
    b, g, r = (buf[..., i].astype(np.float32) for i in range(3))
    y = 16 + 0.257 * r + 0.504 * g + 0.098 * b
    u = 128 - 0.148 * r - 0.291 * g + 0.439 * b
    vv = 128 + 0.439 * r - 0.368 * g - 0.071 * b
    if abs(v["br"]) > 1e-3 or abs(v["ct"] - 1) > 1e-3 or abs(v["sat"] - 1) > 1e-3:
        y = (y - 128) * v["ct"] + 128 + v["br"] * 0.3 * 255
        u = (u - 128) * v["sat"] + 128
        vv = (vv - 128) * v["sat"] + 128
    y -= 16
    r = 1.164 * y + 1.596 * (vv - 128)
    g = 1.164 * y - 0.392 * (u - 128) - 0.813 * (vv - 128)
    b = 1.164 * y + 2.017 * (u - 128)
    if abs(v["temp"]) > 1e-3:
        k = v["temp"] * 0.12
        r, g, b = r * (1 + k), g * (1 + k * 0.25), b * (1 - k)
    if v["vig"] > 1e-3:
        ang = 0.15 + 0.6 * v["vig"]
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        dist = np.hypot(xx - w / 2, yy - h / 2) / math.hypot(w / 2, h / 2)
        f = np.cos(np.clip(dist * ang, 0, math.pi / 2)) ** 4
        r, g, b = r * f, g * f, b * f
    return np.stack([np.clip(b, 0, 255), np.clip(g, 0, 255), np.clip(r, 0, 255)], -1).astype(np.uint8)


rng = np.random.default_rng(7)
arr = rng.integers(0, 256, (360, 640, 4), dtype=np.uint8)
arr[..., 3] = 255
img = QImage(arr.data, 640, 360, 640 * 4, QImage.Format_RGB32).copy()
for adj in ({"ct": 1.15, "sat": 0.85, "temp": -0.25, "vig": 0.45}, {"look": "noir"}, {"br": -0.4, "ct": 0.7},
            {"temp": 0.9, "sat": 1.6}):
    c = {"adj": adj}
    ref = adjust_reference(img, c)
    out = M.adjust_image(img, c)
    got = np.frombuffer(out.constBits(), np.uint8).reshape(360, out.bytesPerLine() // 4, 4)[:, :640, :3]
    d = np.abs(ref.astype(int) - got.astype(int))
    check("adjust_image %s" % adj, d.max() <= 1, "max diff %d" % d.max())
c = {"adj": {"look": "cinematic"}}
big = img.scaled(1920, 1080)
M.adjust_image(big, c)
t0 = time.perf_counter()
M.adjust_image(big, c)
check("adjust_image 1080p under 80 ms", time.perf_counter() - t0 < 0.08, "%.0f ms" % (1000 * (time.perf_counter() - t0)))

# 2 ---------------------------------------------------------------- frame pipeline
from acs.preview_pipeline import FramePipeline

fp = FramePipeline(workers=2)
got = []
fp.ready.connect(lambda k: got.append(k))
running = {"a": 0, "max_a": 0}
lock = threading.Lock()


def job(n, key="a"):
    def run():
        with lock:
            running[key] = running.get(key, 0) + 1
            running["max_" + key] = max(running.get("max_" + key, 0), running[key])
        time.sleep(0.03)
        with lock:
            running[key] -= 1
        return n
    return run


for n in range(20):  # 20 frames faster than they can be processed
    fp.submit("a", job(n))
    time.sleep(0.002)
fp.submit("b", job(99, "b"))
t_end = time.time() + 3
while time.time() < t_end and not (fp.idle() and fp.result("a") and fp.result("a")[1] == 19):
    QCoreApplication.processEvents()
    time.sleep(0.005)
QCoreApplication.processEvents()
check("pipeline: newest frame wins", fp.result("a") is not None and fp.result("a")[1] == 19, fp.result("a"))
check("pipeline: stale frames dropped", fp.dropped >= 10, "dropped %d" % fp.dropped)
check("pipeline: one job per layer at a time", running["max_a"] == 1, running["max_a"])
check("pipeline: other layers run alongside", fp.result("b") is not None and fp.result("b")[1] == 99)
check("pipeline: ready signals reach the UI thread", "a" in got and "b" in got, got[:6])
fp.stop()

# 3 ---------------------------------------------------------------- caption stream
from acs import adaptive_export_manager as AEM, templates
from acs.caption_stream import CaptionStream
from acs.render import resolve

st = resolve(templates.get("word_single_yellow"), {})
caps = [{"s": i * 1.0 + 0.1, "e": i * 1.0 + 0.9, "words": [{"t": "Hi%d" % i, "s": i + 0.1, "e": i + 0.5},
         {"t": "there", "s": i + 0.5, "e": i + 0.9}]} for i in range(3)]
W, H, fps, total = 320, 180, 30.0, 3.0
plan = AEM._caption_plan(caps, st, total, 20.0)
band_y, band_h = AEM._caption_band(st, W, H)


class Sink:
    def __init__(self):
        self.frames = []
        self.closed = False

    def write(self, b):
        self.frames.append(b)

    def close(self):
        self.closed = True


s = Sink()
cs = CaptionStream(plan, st, W, H, band_y, band_h, fps, total, threads=2)
cs.start(s)
cs.join(20)
check("caption stream: one frame per output frame", len(s.frames) == int(total * fps) and s.closed, len(s.frames))
bad = 0
starts = [p[0] for p in plan]
for k, fr in enumerate(s.frames):
    t = k / fps
    i = max(j for j, a in enumerate(starts) if a <= t + 1e-6)
    a, b, cap, rt = plan[i]
    im = QImage(W, H, QImage.Format_RGBA8888)
    im.fill(0)
    if cap is not None:
        from PySide6.QtGui import QPainter
        from acs.render import draw_caption
        p = QPainter(im)
        draw_caption(p, st, cap, rt, W, H)
        p.end()
    band = im.copy(0, band_y, W, band_h)
    ref = bytes(memoryview(band.constBits())[: W * band_h * 4])
    bad += ref != fr
check("caption stream: each frame is the caption state of its time", bad == 0, "%d differ" % bad)

# 4 ---------------------------------------------------------------- static layer placement
ff = "ffmpeg"
tmp = tempfile.mkdtemp()
src = os.path.join(tmp, "src.png")
subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "smptehdbars=size=640x360", "-frames:v", "1", src],
               check=True)
W, H = 640, 360
for tfv in ({"x": 0.2, "y": -0.1, "s": 0.5}, {"x": -0.25, "y": 0.2, "s": 0.4, "r": 20.0}, {"s": 0.6, "fh": True}):
    clip = {"tf": tfv}
    place = M.static_place(clip, 1.0, W, H, 30, W, H)
    slow = M.layer_filters(clip, 1.0, W, H, 30, W, H)
    outs = []
    for chain, pos in ((slow, "0:0"), (place[0], "%d:%d" % (place[1], place[2]))):
        dst = os.path.join(tmp, "o%d.png" % len(outs))
        fc = ("color=black:s=%dx%d:d=1[bg];[0:v]format=yuva420p,%s[l];[bg][l]overlay=%s:format=auto,format=rgb24"
              % (W, H, ",".join(chain), pos))
        subprocess.run([ff, "-v", "error", "-y", "-i", src, "-filter_complex", fc, "-frames:v", "1", dst], check=True)
        q = QImage(dst).convertToFormat(QImage.Format_RGB888)
        outs.append(np.frombuffer(q.constBits(), np.uint8).reshape(H, q.bytesPerLine())[:, :W * 3].astype(float))
    mse = ((outs[0] - outs[1]) ** 2).mean()
    psnr = 10 * math.log10(255 ** 2 / max(mse, 1e-9))
    check("static_place %s matches perspective" % tfv, psnr > 24, "%.1f dB" % psnr)

print("ALL OK" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
