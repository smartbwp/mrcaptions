import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
import acs.ui as U
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
if len(sys.argv) < 3:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP abouttab_shot: needs 2 arguments (out, lang); see the top of this file for how to run it")
    sys.exit(0)
out, lang = sys.argv[1], sys.argv[2]
_ls = U.load_settings
U.load_settings = lambda: dict(_ls(), ui_lang=lang)
orig = QApplication.exec
def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    def go():
        w.detail_tabs.setCurrentIndex(2)
        w.req_head.setText("Add Roman Urdu captions")
        QTimer.singleShot(300, lambda: (w.detail_tabs.grab().save(out), app.quit()))
    QTimer.singleShot(1200, go)
    return orig()
QApplication.exec = staticmethod(fake)
M.main()
