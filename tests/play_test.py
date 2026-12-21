import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
if len(sys.argv) < 2:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP play_test: needs 1 argument (S); see the top of this file for how to run it")
    sys.exit(0)
S = sys.argv[1]
orig = QApplication.exec
def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    w.player.mediaStatusChanged.connect(lambda s: print("status", s, "pending", w._pending, "state", w.player.playbackState()))
    def s1():
        w.load_media(S + "/vert.mp4"); w.add_media([S + "/jameel.mp4"], "auto", None)
    def s2():
        w.seek(6.2); w.toggle_play()
    def rep():
        print("t", round(w.cur_t(), 2), "i", w.cur_i, "pos", w.player.position(), "state", w.player.playbackState(), "pend", w._pending)
    QTimer.singleShot(300, s1); QTimer.singleShot(1500, s2)
    for k in range(8):
        QTimer.singleShot(1700 + k * 400, rep)
    QTimer.singleShot(5200, app.quit)
    return orig()
QApplication.exec = staticmethod(fake)
M.main()
