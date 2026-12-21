import glob, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
app = QApplication([])
from acs.paths import FONTS
for f in glob.glob(os.path.join(FONTS, "*.ttf")): QFontDatabase.addApplicationFont(f)
from acs import sequence as Q, media, templates, exporter, audiotools as A, captools as C, overlays as O
from acs.render import resolve
if len(sys.argv) < 2:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP tools_test: needs 1 argument (S); see the top of this file for how to run it")
    sys.exit(0)
S = sys.argv[1]
src = S + "/jameel.mp4"; i = media.probe(src)
clips = [Q.make_clip(src, i)]
sil = A.find_silences(clips); print("silences", [(round(a, 2), round(b, 2)) for a, b in sil][:6], "total", round(Q.main_total(clips), 2))
cut = Q.cut_ranges(clips, sil); print("after cut", len(cut), "clips", round(Q.main_total(cut), 2))
caps = json.load(open(S + "/ur.json", encoding="utf-8"))
print("roman:", " | ".join(" ".join(w["t"] for w in c["words"]) for c in C.romanize_caps(caps)[:3]))
caps2 = C.add_emoji(C.mark_keywords(caps)); print("kw", sum(1 for c in caps2 for w in c["words"] if w.get("kw")))
caps2[0]["words"][0]["kw"] = True; caps2[0]["words"].insert(1, {"t": "🔥", "s": caps2[0]["words"][0]["s"], "e": caps2[0]["words"][0]["e"], "emoji_auto": True})
A.clean_voice(src, S + "/clean.wav"); print("clean", os.path.getsize(S + "/clean.wav") > 1000)
mus = Q.make_aclip(S + "/wide.mp4", media.probe(S + "/wide.mp4"), 0.0); mus["music"] = True; mus["vol"] = 0.8
ov = {"layers": [O.new_layer("text", 0.2, 9, text="Hello دوستو"), O.new_layer("subscribe", 1, 9), O.new_layer("arrow", 0, 9, x=0.3),
                 O.new_layer("emoji", 0, 9, text="🔥", x=0.8, y=0.4)],
      "chapters": [{"t": 2.0, "title": "Part 2"}], "progress": {"on": True, "color": "#5BFF3A"}}
st = resolve(templates.get("word_single_yellow"), {})
out = S + "/tools.mp4"; t = time.time()
exporter.export_edit(cut, [mus], caps2, st, out, 1080, 1920, 30, fast=True, fit="blur", overlays=ov)
m = media.probe(out); print("export", m["width"], m["height"], round(m["duration"], 2), "%.1fs" % (time.time() - t))
print(O.chapters_text(ov["chapters"]))
