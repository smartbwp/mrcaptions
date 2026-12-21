"""Editor layout: the default panel sizes (Saeed's layout: tools 43 %, player 27.5 %, caption panel 29.5 %;
top 56 %, timeline 44 %), a dragged layout is remembered, and the player's time is always whole on a big screen
and on 1366x768. Optional: python tests/layout_test.py OUT_DIR  saves window pictures (before / after).

    python tests/layout_test.py [OUT_DIR]          (QT_QPA_PLATFORM=offscreen works)
"""
import os
import sys
import tempfile

os.environ.setdefault("MRC_NO_TELEMETRY", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtCore import QPoint, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import acs.main as M  # noqa: E402
import acs.ui as U  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else None
if OUT:
    os.makedirs(OUT, exist_ok=True)
WORK = tempfile.mkdtemp(prefix="layout_test_")
SAVED = []
U.save_settings = lambda s: SAVED.append(dict(s))  # never touch this PC's own settings
ok = True


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + (("  " + str(info)) if info and not cond else ""), flush=True)
    ok = ok and bool(cond)


def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    w.settings.pop("layout_v1", None)

    def shot(name):
        if OUT:
            w.grab().save(os.path.join(OUT, name))
            print("SHOT %s saved" % name, flush=True)

    def time_whole():
        lbl = w.time_lbl
        p = lbl.parentWidget()
        tl = lbl.mapTo(w, QPoint(0, 0))
        inside = tl.x() >= 0 and tl.x() + lbl.width() <= w.width() and lbl.isVisibleTo(w)
        par = p.mapTo(w, QPoint(0, 0))
        in_parent = tl.x() >= par.x() and tl.x() + lbl.width() <= par.x() + p.width()
        return inside and in_parent and lbl.width() >= lbl.fontMetrics().horizontalAdvance(lbl.text())

    def buttons_whole():
        bar = w._tbar
        return all(b.geometry().right() <= bar.width() and b.geometry().left() >= 0 and b.width() >= 20
                   for b in bar.findChildren(type(w.play_btn)) + bar.findChildren(type(w.loop_btn))
                   if b.isVisibleTo(bar))

    sizes = {"big": (2559, 1539), "small": (1366, 768)}
    st = {}

    def s1():
        w._show_editor()
        w.time_lbl.setText("02:23.71 / 02:23.71")
        go("big")

    def go(name):
        st["name"] = name
        w.showNormal()
        w.resize(*sizes[name])
        QTimer.singleShot(700, guarded(before))

    def before():
        name = st["name"]
        hs = w._hs
        old = U.layout_sizes(hs.width(), (380 / 1340.0, 580 / 1340.0, 380 / 1340.0), [150, 150, 150])
        hs.setSizes(old)
        w._vs.setSizes(U.layout_sizes(w._vs.height(), (520 / 840.0, 320 / 840.0), [160, 140]))
        QTimer.singleShot(400, guarded(lambda: (shot("before_%s.png" % name), after())))

    def after():
        w._layout_ready = False
        w._init_layout()
        QTimer.singleShot(600, guarded(check_it))

    def check_it():
        name = st["name"]
        hs, vs = w._hs, w._vs
        a = hs.sizes()
        sh = [x / float(sum(a)) for x in a]
        mins = [max(150, hs.widget(i).minimumSizeHint().width(), hs.widget(i).minimumWidth()) for i in range(3)]
        free = sum(a) - mins[0] - mins[2]  # what the player can get once the side panels have their minimum
        want_p = min(U.LAYOUT_H[1] * sum(a), free)
        check("%s: panels in the default shares (or as big as the side panels allow)" % name,
              a[1] >= 0.92 * want_p and (abs(sh[0] - U.LAYOUT_H[0]) < 0.03 or a[0] <= mins[0] + 8),
              (a, mins, [round(x, 3) for x in sh]))
        b = vs.sizes()
        check("%s: top / timeline split like the default (player keeps ~400 px on a short screen)" % name,
              abs(b[0] / float(sum(b)) - U.LAYOUT_V[0]) < 0.06 or b[0] >= min(400, sum(b) - 220) - 4, b)
        check("%s: the player's time shows whole" % name, time_whole(),
              (w.time_lbl.width(), w.time_lbl.text(), w._time_row.isVisible()))
        check("%s: the player buttons show whole" % name, buttons_whole())
        shot("after_%s.png" % name)
        if name == "big":
            go("small")
        else:
            s_remember()

    def s_remember():
        hs = w._hs
        a = hs.sizes()
        t = sum(a)
        hs.setSizes([int(t * 0.35), int(t * 0.35), t - 2 * int(t * 0.35)])
        w._save_layout()
        lay = w.settings.get("layout_v1") or {}
        check("a dragged layout is remembered (as shares of the window)",
              lay.get("h") and abs(lay["h"][1] - hs.sizes()[1] / float(sum(hs.sizes()))) < 0.01 and SAVED, lay)
        w._layout_ready = False
        w._init_layout()
        QTimer.singleShot(400, guarded(lambda: (check(
            "the remembered layout comes back", abs(w._hs.sizes()[1] / float(sum(w._hs.sizes())) - lay["h"][1]) < 0.02,
            w._hs.sizes()), finish())))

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
                print("FAIL step %s raised" % getattr(fn, "__name__", "step"), flush=True)
                ok = False
                finish()
        return run

    def watchdog():
        m = QApplication.activeModalWidget()
        if m is not None:
            print("modal closed by the test: %s" % type(m).__name__, flush=True)
            m.reject() if hasattr(m, "reject") else m.close()

    wd = QTimer(app)
    wd.timeout.connect(watchdog)
    wd.start(500)
    QTimer.singleShot(120000, lambda: (print("FAIL timed out", flush=True), finish()))
    QTimer.singleShot(800, guarded(s1))
    return orig()


orig = QApplication.exec
QApplication.exec = staticmethod(fake)
M.main()
