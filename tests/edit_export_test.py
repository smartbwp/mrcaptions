import glob, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
app = QApplication([])
from acs.paths import FONTS
for f in glob.glob(os.path.join(FONTS, "*.ttf")):
    QFontDatabase.addApplicationFont(f)
from acs import sequence as Q, media, templates, exporter, captions as C
from acs.render import resolve
if len(sys.argv) < 2:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP edit_export_test: needs 1 argument (S); see the top of this file for how to run it")
    sys.exit(0)
S = sys.argv[1]
v = S + "/vert.mp4"; a = S + "/tts_en.wav"
iv, ia = media.probe(v), media.probe(a)
clips = [Q.make_clip(v, iv), Q.make_clip(S + "/final_en.mp4", media.probe(S + "/final_en.mp4"))]
r = Q.split(clips, 2.0); clips[r]["vol"] = 0.3
aclips = [Q.make_aclip(a, ia, 1.0)]
caps = [{"s": 0.2, "e": 1.8, "words": [{"t": "Part", "s": 0.2, "e": 0.9}, {"t": "one", "s": 0.9, "e": 1.8}]},
        {"s": 8.0, "e": 9.5, "words": [{"t": "Second", "s": 8.0, "e": 8.7}, {"t": "video", "s": 8.7, "e": 9.5}]}]
st = resolve(templates.get("word_single_yellow"), {})
for res, fast in (("original", False), (2160, True)):
    W, H = Q.out_size(iv["width"], iv["height"], res)
    t = time.time()
    out = "%s/edit_%s_%s.mp4" % (S, res, fast)
    exporter.export_edit(clips, aclips, caps, st, out, W, H, 30, fast=fast)
    m = media.probe(out)
    print(res, fast, "%.1fs" % (time.time() - t), m["width"], m["height"], round(m["duration"], 2), "expected", round(Q.main_total(clips), 2))
