"""1.4.6 new content: Trending & Looks video effects, 2026 Trends caption templates, text styles, social logo and
creator icon stickers. Each one draws, the effects run in the player preview and in export, stay quick, and the
icon sources and licences are recorded.
usage: QT_QPA_PLATFORM=offscreen python tests/new_content_test.py"""
import os
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MRC_NO_TELEMETRY", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
import numpy as np  # noqa: E402
from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFontDatabase, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
from acs import fx as FX  # noqa: E402
from acs import fx_ops as OPS  # noqa: E402
from acs import overlays as O  # noqa: E402
from acs import stickers as STK  # noqa: E402
from acs import templates  # noqa: E402
from acs.fx_registry import FX_DEFS, normalize_item, resolve_params  # noqa: E402
from acs.paths import ROOT, tool  # noqa: E402
from acs.render import draw_caption, resolve  # noqa: E402

for fn in os.listdir(os.path.join(ROOT, "fonts")):
    if fn.lower().endswith((".ttf", ".otf")):
        QFontDatabase.addApplicationFont(os.path.join(ROOT, "fonts", fn))

ok = True


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + (("  " + str(info)) if info != "" else ""), flush=True)
    ok = ok and bool(cond)


def ink(im, bg=None):
    """Share of pixels that differ from bg (transparent when bg is None), on a coarse grid."""
    a = np.frombuffer(im.constBits(), np.uint8, count=im.sizeInBytes()).reshape(im.height(), im.bytesPerLine() // 4, 4)
    a = a[::2, : im.width():2]
    if bg is None:
        return float((a[..., 3] > 0).mean())
    return float((np.abs(a[..., :3].astype(int) - np.array(bg)).sum(axis=2) > 24).mean())


# ---------------------------------------------------------------- video effects
new = [d for d in FX_DEFS if d["category"] == "trending"]
check("20+ new Trending & Looks effects", len(new) >= 20, len(new))
check("every new effect has a renderer", all(d["id"] in OPS.RENDERERS for d in new),
      [d["id"] for d in new if d["id"] not in OPS.RENDERERS])
H, W = 480, 854
yy, xx = np.mgrid[0:H, 0:W]
IMG = np.clip(np.stack([128 + 100 * np.sin(xx / 37.0), 128 + 100 * np.cos(yy / 23.0),
                        128 + 90 * np.sin((xx + yy) / 51.0)], 2)
              + np.random.default_rng(3).normal(0, 14, (H, W, 3)), 0, 255).astype(np.float32)
slow, changed, bad = [], [], []
for d in new:
    e = normalize_item({"fx": d["id"], "start": 0.0, "dur": 3.0, "amt": 1.0, "id": "t_" + d["id"]})
    outs = []
    for t in (0.05, 1.2, 2.6):
        o = FX.apply_frame_ops_bgr(IMG.copy(), [e], t)
        if o.dtype != np.float32 or o.shape != IMG.shape or not np.isfinite(o).all():
            bad.append(d["id"])
        outs.append(o)
    if any(np.abs(o - IMG).mean() > 1.0 for o in outs):
        changed.append(d["id"])
    t0 = time.perf_counter()
    for i in range(4):
        FX.apply_frame_ops_bgr(IMG.copy(), [e], 0.3 + i * 0.2)
    ms = (time.perf_counter() - t0) / 4 * 1000
    if ms > 80:
        slow.append((d["id"], round(ms)))
check("new effects keep 32-bit pixels", not bad, bad)
check("every new effect changes the picture", len(changed) == len(new), sorted({d["id"] for d in new} - set(changed)))
check("every new effect is quick (under 80 ms a 480p frame, one thread)", not slow, slow)
z_a = FX.apply_frame_ops_bgr(IMG.copy(), [normalize_item({"fx": "slow_zoom_in", "start": 0, "dur": 4, "amt": 1})], 0.1)
z_b = FX.apply_frame_ops_bgr(IMG.copy(), [normalize_item({"fx": "slow_zoom_in", "start": 0, "dur": 4, "amt": 1})], 3.9)
check("Slow Zoom In zooms more over the clip", np.abs(z_b - IMG).mean() > np.abs(z_a - IMG).mean() * 3)
fl = normalize_item({"fx": "flash_in", "start": 0, "dur": 0.5, "amt": 1})
f0 = FX.apply_frame_ops_bgr(IMG.copy(), [fl], 0.11)
f1 = FX.apply_frame_ops_bgr(IMG.copy(), [fl], 0.49)
check("Flash In: white at its peak, gone by its end", f0.mean() > 235 and abs(float(f1.mean()) - float(IMG.mean())) < 25,
      (round(float(f0.mean()), 1), round(float(f1.mean()), 1)))
z_end = FX.apply_frame_ops_bgr(IMG.copy(), [normalize_item({"fx": "slow_zoom_in", "start": 0, "dur": 4, "amt": 1})], 3.99)
check("Slow Zoom In does not jump back at its end", np.abs(z_end - z_b).mean() < 2.0, round(float(np.abs(z_end - z_b).mean()), 2))

# player preview (frame_image) and the Effects library card
base = QImage(320, 180, QImage.Format_RGB32)
base.fill(QColor("#3a6ea5"))
pv = []
for d in new:
    im = FX.frame_image(base, [normalize_item({"fx": d["id"], "start": 0, "dur": 3, "amt": 1})], 0.05)
    if im is None or im.isNull():
        pv.append(d["id"])
check("player preview draws every new effect", not pv, pv)
from acs import ui_fx  # noqa: E402
th = [d["id"] for d in new if ui_fx.thumb(d["id"]).isNull()]
check("Effects library card for every new effect", not th, th)

# export: a clip with three new effects on it (per clip: V1 only)
work = tempfile.mkdtemp(prefix="mrc_newfx_")
src = os.path.join(work, "src.mp4")
NOWIN = 0x08000000 if os.name == "nt" else 0
subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=6", "-f", "lavfi",
                "-i", "sine=d=6", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", src], check=True,
               creationflags=NOWIN)
its = [{"fx": "teal_orange", "start": 0.0, "dur": 6.0, "amt": 1.0, "id": "a", "vtrack": 0},
       {"fx": "beat_pulse", "start": 1.0, "dur": 3.0, "amt": 1.0, "id": "b", "vtrack": 0},
       {"fx": "flash_in", "start": 0.0, "dur": 0.6, "amt": 1.0, "id": "c", "vtrack": 0}]
t0 = time.perf_counter()
args, fc, vin, n = FX.apply_export_fx(["-i", src], "[0:v]fps=30,format=yuv420p[vseq];[0:a]anull[aseq]", "vseq", 1,
                                      its, 1280, 720, 30.0, 6.0, work)
took = time.perf_counter() - t0
span = [a for a in args if "fx_span" in str(a)]
check("export renders the new effects", bool(span) and os.path.getsize(span[0]) > 2000, args[:4])
check("export of 6 s with 3 new effects is quick", took < 30, "%.1f s (%.0f fps)" % (took, 180 / took))

# ---------------------------------------------------------------- caption templates
tr = [t for t in templates.TEMPLATES if "2026 Trends" in t["cats"]]
check("2026 Trends caption templates", len(tr) >= 12, len(tr))
check("2026 Trends is a caption category", "2026 Trends" in templates.CATEGORIES)
fams = set(QFontDatabase.families())
missing = sorted({t["font"] for t in tr if t["font"] not in fams})
check("their fonts ship with the app", not missing, missing)
cap = {"s": 0.0, "e": 2.4, "words": [{"t": w, "s": 0.1 + i * 0.4, "e": 0.5 + i * 0.4}
                                     for i, w in enumerate("this is the key moment".split())]}
empty = []
for t in tr:
    im = QImage(540, 960, QImage.Format_ARGB32_Premultiplied)
    im.fill(Qt.transparent)
    p = QPainter(im)
    draw_caption(p, resolve(t, {}), cap, 1.3, 540, 960)
    p.end()
    if ink(im) < 0.003:
        empty.append(t["id"])
check("every 2026 Trends template draws its caption", not empty, empty)

# ---------------------------------------------------------------- text styles
from acs.ui_workspaces import TEXT_PRESETS  # noqa: E402
check("text styles: 25+ presets", len(TEXT_PRESETS) >= 25, len(TEXT_PRESETS))
empty = []
for pid, nm, pcat, kw in TEXT_PRESETS:
    kw2 = dict(kw)
    lay = O.new_layer(kw2.pop("kind", "text"), 0.0, 4.0, **kw2)
    lay.update(x=0.5, y=0.5)
    im = QImage(640, 360, QImage.Format_ARGB32_Premultiplied)
    im.fill(Qt.transparent)
    p = QPainter(im)
    O.draw_layer(p, lay, 640, 360, t=1.5)
    p.end()
    if ink(im) < 0.002:
        empty.append(pid)
check("every text style draws", not empty, empty)

# ---------------------------------------------------------------- stickers: social logos and creator icons
logos = [s for s in STK.CATALOG if s[2] == "logos"]
icons = [s for s in STK.CATALOG if s[2] == "icons"]
check("social logo stickers", len(logos) >= 30, len(logos))
check("creator icon stickers", len(icons) >= 20, len(icons))
empty = []
for s in logos + icons:
    im = QImage(200, 120, QImage.Format_ARGB32_Premultiplied)
    im.fill(Qt.transparent)
    p = QPainter(im)
    STK.draw_sticker(p, s[0], QRectF(0, 0, 200, 120), t=0.5)
    p.end()
    # the logo itself must be there, not only its badge: count pixels in the ink colour inside the badge
    a = np.frombuffer(im.constBits(), np.uint8, count=im.sizeInBytes()).reshape(120, im.bytesPerLine() // 4, 4)[:, :200]
    bgc = QColor(s[5])
    near_bg = (np.abs(a[..., 2].astype(int) - bgc.red()) + np.abs(a[..., 1].astype(int) - bgc.green())
               + np.abs(a[..., 0].astype(int) - bgc.blue())) < 30
    logo_px = ((a[..., 3] > 200) & ~near_bg).mean()
    if ink(im) < 0.05 or logo_px < 0.01:
        empty.append(s[0])
check("every logo and icon sticker draws its badge and its shape", not empty, empty)
lic = os.path.join(ROOT, "licenses")
check("Simple Icons licence recorded (CC0)", os.path.isfile(os.path.join(lic, "LICENSE-simple-icons.txt"))
      and "CC0" in open(os.path.join(lic, "LICENSE-simple-icons.txt"), encoding="utf-8").read())
check("Lucide licence recorded (ISC)", os.path.isfile(os.path.join(lic, "LICENSE-lucide.txt"))
      and "ISC" in open(os.path.join(lic, "LICENSE-lucide.txt"), encoding="utf-8").read())

print("ALL OK" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
