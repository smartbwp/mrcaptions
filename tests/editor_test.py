import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
if len(sys.argv) < 3:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP editor_test: needs 2 arguments (S, out); see the top of this file for how to run it")
    sys.exit(0)
S, out = sys.argv[1], sys.argv[2]
orig = QApplication.exec
log = []
def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    steps = []
    def at(ms):
        def d(fn):
            steps.append((ms, fn)); return fn
        return d
    @at(300)
    def s1():
        w.new_project() if False else None
        w.load_media(S + "/vert.mp4")
        w.caps = json.load(open(S + "/ur.json", encoding="utf-8")); w.caps_changed()
        w.add_media([S + "/jameel.mp4"], "auto", None)
        log.append(("clips", len(w.clips), round(w.duration(), 2)))
    @at(1500)
    def s2():
        w.seek(2.0); w.csel = ("v", 0); w.split_clip()
        log.append(("after split", [(round(c["in"], 2), round(c["out"], 2)) for c in w.clips]))
        w.csel = ("v", 1); w.tl.csel = ("v", 1); w._clip_tools_state(); w.vol_sl.setValue(40)
        w.csel = ("v", 0); w.delete_clip()
        log.append(("after delete", [(round(c["in"], 2), round(c["out"], 2), c["vol"]) for c in w.clips], "caps", len(w.caps), round(w.caps[0]["s"], 2) if w.caps else None))
        w.undo(); log.append(("undo", len(w.clips))); w.redo(); log.append(("redo", len(w.clips)))
        w.seek(Q.main_total(w.clips[:1]) - 0.6); w.toggle_play()
        QTimer.singleShot(400, lambda: log.append(("t+0.4", round(w.cur_t(), 2), w.player.playbackState(), w._pending, w.player.mediaStatus())))
        QTimer.singleShot(1500, lambda: log.append(("t+1.5", round(w.cur_t(), 2), w._play_wanted, w.tick.isActive(), w.cur_i, w.player_src, w.player.source().toLocalFile(), w.player.playbackState(), w._pending, w.player.mediaStatus())))
    @at(3200)
    def s3():
        log.append(("playing across join: t", round(w.cur_t(), 2), "clip", w.cur_i, "src", os.path.basename(w.player_src or "")))
        w.toggle_play()
        w.add_media([S + "/tts_en.wav"], "auto", None)
        log.append(("aclips", [(os.path.basename(a["src"]), round(a["start"], 2)) for a in w.aclips]))
        w.tl_scroll.horizontalScrollBar().setValue(0)
        w.grab().save(out + "_ed.png")
    @at(5200)
    def s4():
        for x in log: print(*x)
        app.quit()
    for ms, fn in steps:
        QTimer.singleShot(ms, fn)
    return orig()
from acs import sequence as Q
QApplication.exec = staticmethod(fake)
M.main()
