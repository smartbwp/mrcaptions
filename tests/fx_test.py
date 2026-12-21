import glob, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
app = QApplication([])
from acs.paths import FONTS
for f in glob.glob(os.path.join(FONTS, "*.ttf")): QFontDatabase.addApplicationFont(f)
from acs import sequence as Q, media, templates, exporter
from acs.render import resolve
if len(sys.argv) < 2:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP fx_test: needs 1 argument (S); see the top of this file for how to run it")
    sys.exit(0)
S = sys.argv[1]
src = S + "/final_en.mp4"   # 16:9 video with sound
i = media.probe(src); print("src", i["width"], i["height"], round(i["duration"], 2), i["has_audio"])
a = Q.make_clip(src, i); a["speed"] = 2.0; a["zoom"] = "in"
b = Q.make_clip(S + "/vert.mp4", media.probe(S + "/vert.mp4")); b["trans"] = "flash"; b["speed"] = 0.5; b["out"] = 2.0
clips = [a, b]
caps = [{"s": 0.5, "e": 1.5, "words": [{"t": "fast", "s": 0.5, "e": 1.5}]}]
print("timeline", round(Q.main_total(clips), 2), "expected", round(i["duration"] / 2 + 4.0, 2))
old = [dict(c) for c in clips]
print("remap same", Q.remap_captions(old, clips, caps)[0]["s"])
st = resolve(templates.get("word_single_yellow"), {})
for fit in ("blur", "fill"):
    out = S + "/fx_%s.mp4" % fit
    t = time.time()
    exporter.export_edit(clips, [], caps, st, out, 1080, 1920, 30, fast=True, fit=fit)
    m = media.probe(out); print(fit, m["width"], m["height"], round(m["duration"], 2), "%.1fs" % (time.time() - t))
