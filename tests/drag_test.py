import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
if len(sys.argv) < 4:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP drag_test: needs 3 arguments (media, captions file, output folder); see the top of this file")
    sys.exit(0)
media, capsf, out = sys.argv[1:4]
orig = QApplication.exec
def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    w.opts.clear()
    def s1():
        w.load_media(media); w.caps = json.load(open(capsf, encoding="utf-8")); w.caps_changed()
        w.apply_template("word_single_yellow")
    def s2():
        c = w.caps[1]; w.seek((c["words"][1]["s"] + c["words"][1]["e"]) / 2)
    def s3():
        v = w.view; v.repaint()
        r = v.cap_rect; tr = v.target_rect(); k = tr.width() / v.W
        start = QPoint(int(tr.x() + r.center().x() * k), int(tr.y() + r.center().y() * k))
        end = QPoint(int(tr.x() + tr.width() * 0.25), int(tr.y() + tr.height() * 0.85))
        print("before", r, "opts", {k: w.opts.get(k) for k in ("cx", "cy")})
        QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, start)
        for i in range(1, 11):
            QTest.mouseMove(v, start + (end - start) * i / 10)
        QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, end)
        v.repaint()
        print("after", v.cap_rect, "opts", {k: w.opts.get(k) for k in ("cx", "cy")}, "pos combo", w.pos_in.currentData())
        w.grab().save(out + "_drag.png")
        # templates fold
        w.side.itemClicked.emit(w.side.item(1))
        print("folded hidden rows:", sum(w.side.item(r).isHidden() for r in range(w.side.count())))
        w.grab().save(out + "_fold.png")
        w.side.itemClicked.emit(w.side.item(1))
        print("unfolded hidden rows:", sum(w.side.item(r).isHidden() for r in range(w.side.count())))
        w.opts.clear(); w.settings["opts"] = {}
        from acs.ui import save_settings; save_settings(w.settings)
        app.quit()
    for ms, fn in ((200, s1), (1500, s2), (2500, s3)):
        QTimer.singleShot(ms, fn)
    return orig()
QApplication.exec = staticmethod(fake)
M.main()
