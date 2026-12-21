import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
if len(sys.argv) < 3:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP ui9_test: needs 2 arguments (S, out); see the top of this file for how to run it")
    sys.exit(0)
S, out = sys.argv[1], sys.argv[2]
orig = QApplication.exec
def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    def s0():
        w.resize(1600, 950)
        w.create_project(""); w.add_media([S + "/jameel.mp4", S + "/wide.mp4"], "end", None)
        w.caps = json.load(open(S + "/ur.json", encoding="utf-8")); w.caps_changed()
        w.ratio_in.setCurrentIndex(w.ratio_in.findData("9:16"))
    def s1():
        w.seek(1.0)
        w.add_layer("text", text="AI Tools 2026"); w.add_layer("subscribe"); w.add_layer("emoji", text="🔥")
        w.ov["chapters"].append({"t": 0.5, "title": "Intro"}); w.pb_on.setChecked(True)
        w.kw_in.setChecked(True); w.emoji_in.setChecked(True)
        w._clip_selected("v", 0); w.c_zoom.setCurrentIndex(1)
        w.apply_all("trans", "fade")
        print("layers", len(w.ov["layers"]), "kw", sum(1 for c in w.caps for x in c["words"] if x.get("kw")))
        n = len(w.undo_stack); w.undo(); w.redo(); print("undo ok", len(w.undo_stack) == n)
        w._tab("text"); w.seek(1.2)
    def s2():
        w.grab().save(out + "_text.png"); w._tab("audio")
        w.remove_silences()
    def s3():
        print("audio log:", w.audio_log.text(), "| total", round(w.duration(), 2))
        w.grab().save(out + "_audio.png"); w._tab("stickers")
    def s4():
        w.grab().save(out + "_stk.png"); w._tab("transitions"); w.flush_save()
        print("saved ov", "ov" in open(os.path.join(w.pid and __import__("acs.paths").paths.PROJECTS, w.pid, "project.json"), encoding="utf-8").read())
        w.grab().save(out + "_tr.png"); app.quit()
    for t, f in ((400, s0), (2000, s1), (3200, s2), (6000, s3), (7000, s4)):
        QTimer.singleShot(t, f)
    return orig()
QApplication.exec = staticmethod(fake)
M.main()
