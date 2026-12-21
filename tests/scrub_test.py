import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
if len(sys.argv) < 3:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP scrub_test: needs 2 arguments (S, out); see the top of this file for how to run it")
    sys.exit(0)
S, out = sys.argv[1], sys.argv[2]
orig = QApplication.exec
def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    def s0():
        w.grab().save(out + "_home.png")
        w.create_project(""); w.add_media([S + "/vert.mp4", S + "/jameel.mp4"], "end", None)
    def s1():
        tl = w.tl
        w.seek(1.0)
        x0 = int(tl.x_of(1.0))
        y = tl.VID_Y + 20  # press ON the playhead over a clip (used to grab the clip instead)
        QTest.mousePress(tl, Qt.LeftButton, Qt.NoModifier, QPoint(x0, y))
        for k in range(1, 41):
            QTest.mouseMove(tl, QPoint(x0 + k * 10, y)); QTest.qWait(5)
        QTest.mouseRelease(tl, Qt.LeftButton, Qt.NoModifier, QPoint(x0 + 400, y))
        print("scrub: t %.2f expected %.2f, clips order unchanged:" % (w.cur_t(), tl.t_of(x0 + 400)),
              [os.path.basename(c["src"]) for c in w.clips])
        QTest.mousePress(tl, Qt.LeftButton, Qt.NoModifier, QPoint(200, 10))  # ruler
        QTest.mouseMove(tl, QPoint(300, 10)); QTest.mouseRelease(tl, Qt.LeftButton, Qt.NoModifier, QPoint(300, 10))
        print("ruler drag: t %.2f expected %.2f" % (w.cur_t(), tl.t_of(300)))
    def s2():
        w.grab().save(out + "_ed.png"); app.quit()
    QTimer.singleShot(1200, s0); QTimer.singleShot(2500, s1); QTimer.singleShot(3800, s2)
    return orig()
QApplication.exec = staticmethod(fake)
M.main()
