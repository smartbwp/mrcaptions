import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
if len(sys.argv) < 2:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP lang_test: needs 1 argument (S); see the top of this file for how to run it")
    sys.exit(0)
S = sys.argv[1]
orig = QApplication.exec
def win():
    out = []
    for x in QApplication.instance().topLevelWidgets():
        try:
            if x.__class__.__name__ == "MainWindow" and x.isVisible():
                out.append(x)
        except RuntimeError:
            pass
    return out[-1]
def fake(self=None):
    app = QApplication.instance()
    def s0():
        w = win(); w.create_project(""); w.add_media([S + "/jameel.mp4"], "end", None); print("s0", id(w), len(w.clips), w.media_path)
    def s1():
        w = win(); print(id(w)); print("before:", w.media_path, len(w.clips), w.tl.clips and len(w.tl.clips), w.view.has_media)
        w.lang_changed.emit("en")
    def s2():
        w = win(); print("after:", len(w.clips), len(w.tl.clips or []), w.view.has_media, w.title.text(), "page", w.pages.currentIndex(), "dur", w.duration())
        w._tab("models")
    def s3():
        w = win(); print("models tab:", len(w.tl.clips or []), w.view.has_media); w.grab().save(S + "/lang.png"); app.quit()
    for t, f in ((400, s0), (1800, s1), (3500, s2), (4500, s3)): QTimer.singleShot(t, f)
    return orig()
QApplication.exec = staticmethod(fake)
M.main()
