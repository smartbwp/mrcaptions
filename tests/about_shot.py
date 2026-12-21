import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog
if len(sys.argv) < 2:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP about_shot: needs 1 argument (out); see the top of this file for how to run it")
    sys.exit(0)
out = sys.argv[1]
orig = QApplication.exec
def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    def shot_about():
        d = [x for x in app.topLevelWidgets() if isinstance(x, QDialog) and x.isVisible()][0]
        d.grab().save(out + "_about.png"); d.accept()
    def go():
        w.grab().save(out + "_main.png")
        QTimer.singleShot(400, shot_about)
        w.about()
        app.quit()
    QTimer.singleShot(1500, go)
    return orig()
QApplication.exec = staticmethod(fake)
M.main()
