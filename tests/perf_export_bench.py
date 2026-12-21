"""Export benchmark: main video + N video layers (colour, one with an effect) + word captions; normal export.
usage: QT_QPA_PLATFORM=offscreen python tests/perf_export_bench.py REPO MEDIA_DIR OUT.mp4 [layers]
MEDIA_DIR holds v1.mp4 .. v4.mp4 (any 1080p clips). Env: FAST=1, MOVE=1 (a moving and a turned layer),
NOCAPS=1, TPL=<caption template>, MAIN=/file.mp4, WH=1080x1920, NCAP=<captions>, MRC_CAPTION_FILES=1 (old path)."""
import glob, os, sys, time, json
if len(sys.argv) < 4:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP perf_export_bench: needs 3 arguments (REPO, MEDIA, OUT); see the top of this file for how to run it")
    sys.exit(0)
REPO, MEDIA, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
NL = int(sys.argv[4]) if len(sys.argv) > 4 else 3
TPL = os.environ.get("TPL", "word_single_yellow")
FAST = bool(int(os.environ.get("FAST", "0")))
sys.path.insert(0, REPO)
os.environ.setdefault("MRC_NO_TELEMETRY", "1")
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
app = QApplication([])
from acs.paths import FONTS, TEMP
for f in glob.glob(os.path.join(FONTS, "*.ttf")):
    QFontDatabase.addApplicationFont(f)
from acs import sequence as Q, media, templates, exporter
from acs import adaptive_export_manager as AEM, fx as FX
from acs.render import resolve
T = {}
import subprocess as _sp
_P = _sp.Popen
CMDS = []
class _Rec(_P):
    def __init__(self, cmd, *a, **k):
        if isinstance(cmd, list) and cmd and "ffmpeg" in str(cmd[0]):
            CMDS.append(list(cmd))
            t0 = time.time()
        super().__init__(cmd, *a, **k)
_sp.Popen = _Rec
def wrap(mod, name):
    f = getattr(mod, name)
    def w(*a, **k):
        t0 = time.time()
        try:
            return f(*a, **k)
        finally:
            T[name] = T.get(name, 0) + time.time() - t0
            if name != "_run":
                d = os.path.join(TEMP, "export")
                T["temp_mb_after_" + name] = round(sum(os.path.getsize(p) for p in glob.glob(d + "/**", recursive=True) if os.path.isfile(p)) / 1e6)
    setattr(mod, name, w)
for n in ("_draw_cropped_pam_captions", "_stream_caption_frames"):
    if hasattr(AEM, n):
        wrap(AEM, n)
wrap(FX, "draw_frames")
v1 = MEDIA + os.environ.get("MAIN", "/v1.mp4")
clips = [Q.make_clip(v1, media.probe(v1))]
clips[0]["adj"] = {"look": "golden"}
aclips = []
for k in range(NL):
    p = MEDIA + "/v%d.mp4" % (2 + k % 3)
    a = Q.make_aclip(p, media.probe(p), 0.0, vt=k + 1)
    a["tf"] = {"x": -0.3 + 0.3 * (k % 3), "y": -0.25 + 0.5 * (k // 3 % 2), "s": 0.45}
    a["adj"] = {"ct": 1.15, "sat": 0.85, "temp": -0.25, "vig": 0.45}
    if k == 0:
        a["fx"] = [{"id": "e1", "fx": "glow", "amt": 0.6, "enabled": True}]
    if os.environ.get("MOVE") and k == 1:
        a["kf"] = {"x": [[0.0, -0.3], [5.0, 0.3]]}
    if os.environ.get("MOVE") and k == 2:
        a["tf"]["r"] = 15.0
        a["anim"] = {"in": "fade", "in_d": 0.5}
    aclips.append(a)
caps = [{"s": i * 1.0, "e": i * 1.0 + 0.95, "words": [{"t": "Word%d" % i, "s": i * 1.0, "e": i * 1.0 + 0.5},
         {"t": "next", "s": i * 1.0 + 0.5, "e": i * 1.0 + 0.95}]} for i in range(int(os.environ.get("NCAP", "40")))]
st = resolve(templates.get(TPL), {})
if os.environ.get("NOCAPS"): caps = []
W, H = [int(x) for x in os.environ.get("WH", "1920x1080").split("x")]
msgs = []
t0 = time.time()
exporter.export_edit(clips, aclips, caps, st, OUT, W, H, 30, fast=FAST,
                     on_progress=lambda f, m="": msgs.append((round(time.time() - t0, 1), round(f, 3), m)))
tot = time.time() - t0
m = media.probe(OUT)
plan = next((x[2] for x in msgs if "·" in x[2]), "")
open(OUT + ".cmds.txt", "w").write("\n\n".join(" ".join(map(str, c)) for c in CMDS))
print("RESULT " + json.dumps({"total_s": round(tot, 1), "stages": {k: round(v, 1) for k, v in T.items()},
                              "out": [m["width"], m["height"], round(m["duration"], 2), os.path.getsize(OUT)],
                              "plan": plan[:200]}))
