"""Two small things people notice right away:
1. In the Export window, Enter starts the export once. A second Enter (or a held key) does not cancel it or start
   another one.
2. Auto B-Roll shows a card at once ("Started ..."), moves it along with the work, and ends it with a clear result,
   whatever tab is open.

    python tests/export_enter_broll_test.py          (QT_QPA_PLATFORM=offscreen works)
"""
import json
import os
import subprocess
import sys
import tempfile

os.environ.setdefault("MRC_NO_TELEMETRY", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import acs.main as M  # noqa: E402
from acs import auto_broll as AB  # noqa: E402
from acs.paths import tool  # noqa: E402

WORK = tempfile.mkdtemp(prefix="enter_broll_")
VID = os.path.join(WORK, "clip.mp4")
subprocess.run([tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=6:r=25",
                "-f", "lavfi", "-i", "sine=f=220:d=6", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
                "-c:a", "aac", VID], check=True)
ok = True


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + (("  " + str(info)) if info and not cond else ""), flush=True)
    ok = ok and bool(cond)


class FakeWorker(QObject):
    """Stands in for the online search: three parts, nothing found (no internet needed)."""
    progress = Signal(int, int, str)
    asset_ready = Signal(dict)
    finished_work = Signal(dict)
    error = Signal(str)

    def __init__(self, *a, **k):
        super().__init__(k.get("parent"))
        self._run = False

    def start(self):
        self._run = True
        for i, d in ((1, 300), (2, 700), (3, 1100)):
            QTimer.singleShot(d, lambda i=i: self.progress.emit(i, 3, "searching pictures for part %d" % i))
        QTimer.singleShot(1500, self._end)

    def _end(self):
        self._run = False
        self.finished_work.emit({"ok": True, "placements": [], "stats": {"segments_analyzed": 3}})

    def isRunning(self):
        return self._run

    def cancel(self):
        self._run = False


def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    st = {}

    def card():
        from acs.notify import _toasts
        ts = [t for t in _toasts(w.window()) if t.key == "auto_broll" and t.isVisible()]
        return ts[-1].text.text() if ts else ""

    def s1():
        w._show_editor()
        w.load_media(VID)
        QTimer.singleShot(2000, guarded(s2))

    def s2():
        w.caps = [{"s": 0.5, "e": 2.0, "words": [{"t": "river", "s": 0.5, "e": 1.0}, {"t": "water", "s": 1.0, "e": 2.0}]}]
        w.caps_changed()
        from acs.ui import ExportDialog
        d = ExportDialog(w)
        st["d"] = d
        d.out.setText(os.path.join(WORK, "out.mp4"))
        d.show()
        d.activateWindow()
        d.go.setFocus()
        QApplication.processEvents()
        check("export window: Enter is nobody's default button but Export's",
              not any(b.isDefault() or b.autoDefault() for b in d.findChildren(type(d.go))))
        QTest.keyClick(d, Qt.Key_Return)
        QApplication.processEvents()
        check("Enter starts the export", d.running)
        QTest.keyClick(d, Qt.Key_Return)  # a second Enter right away
        QTest.keyClick(d, Qt.Key_Return, Qt.NoModifier, 0)
        QApplication.processEvents()
        check("a second Enter does not cancel or start it again", d.running and not d.cancel.is_set())
        QTimer.singleShot(500, guarded(s3))

    def s3():
        d = st["d"]
        if d.running:
            QTimer.singleShot(500, guarded(s3))
            return
        check("the export from Enter finished", os.path.isfile(os.path.join(WORK, "out.mp4")), d.msg.text()[:120])
        d.close()
        AB.AutoBRollWorker = FakeWorker
        w._tab("ai")  # the B-roll tab is NOT open: the card must still show
        w.run_auto_broll()
        QApplication.processEvents()
        st["start"] = card()
        check("Auto B-Roll: a card shows at once", "Started" in st["start"], st["start"])
        QTimer.singleShot(1000, guarded(s4))

    def s4():
        st["mid"] = card()
        check("Auto B-Roll: the card follows the work", "part" in st["mid"], st["mid"])
        check("Auto B-Roll: the status line says it too", "Auto B-Roll" in w.status.text(), w.status.text())
        QTimer.singleShot(1500, guarded(s5))

    def s5():
        end = card()
        check("Auto B-Roll: the card ends with the result", "no matching" in end, end)
        finish()

    def finish():
        print("ALL OK" if ok else "SOME FAILED", flush=True)
        app.exit(0 if ok else 1)

    def guarded(fn):
        def run():
            global ok
            try:
                fn()
            except Exception:
                import traceback
                traceback.print_exc()
                print("FAIL step %s raised" % fn.__name__, flush=True)
                ok = False
                finish()
        return run

    def watchdog():
        m = QApplication.activeModalWidget()
        if m is not None and m is not st.get("d"):
            print("modal closed by the test: %s" % type(m).__name__, flush=True)
            m.reject() if hasattr(m, "reject") else m.close()

    wd = QTimer(app)
    wd.timeout.connect(watchdog)
    wd.start(500)
    QTimer.singleShot(120000, lambda: (print("FAIL timed out", flush=True), finish()))
    QTimer.singleShot(400, guarded(s1))
    return orig()


orig = QApplication.exec
QApplication.exec = staticmethod(fake)
M.main()
