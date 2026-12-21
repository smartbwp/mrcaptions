"""Animated templates in the app window: the Animated category lists them, hovering a card plays it, clicking applies
it, the player draws it moving, and Word Entrance works on any template.
Run: python tests/anim_templates_ui_test.py <dir with a short video named base.mp4> (writes anim_ui*.png there)."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MRC_NO_TELEMETRY", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication

if len(sys.argv) < 2:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP anim_templates_ui_test: needs 1 argument (S); see the top of this file for how to run it")
    sys.exit(0)
S = sys.argv[1]
orig = QApplication.exec
FAIL = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        FAIL.append(msg)


def win():
    for x in QApplication.instance().topLevelWidgets():
        try:
            if x.__class__.__name__ == "MainWindow" and x.isVisible():
                return x
        except RuntimeError:
            pass


def fake(self=None):
    app = QApplication.instance()

    def s0():
        w = win()
        w.create_project("")
        w.add_media([os.path.join(S, "base.mp4")], "end", None)

    def s1():
        w = win()
        words = [{"t": x, "s": 0.5 + i * 0.6, "e": 1.1 + i * 0.6} for i, x in enumerate("Make every word move".split())]
        w.caps = [{"s": 0.5, "e": 3.4, "words": words}]
        w.caps_changed(push=False)
        w.side.setCurrentRow(w.side_keys.index("Animated"))
        app.processEvents()
        n = w.grid.count()
        ids = [w.grid.item(i).data(Qt.UserRole) for i in range(n)]
        check(n >= 8 and all(i.startswith("anim_") for i in ids), "Animated category lists %d templates" % n)
        it = w.grid.item(0)
        still = it.icon().pixmap(150, 96).toImage()
        w._tpl_hover._enter(it)
        for _ in range(12):
            w._tpl_hover._step()
        moving = it.icon().pixmap(150, 96).toImage()
        check(still != moving, "hovering a card plays the animation")
        w._tpl_hover.stop()
        check(it.icon().pixmap(150, 96).toImage() == still, "the still card comes back when the mouse leaves")
        tid = "anim_pop_words"
        w.apply_template(tid)
        check(w.tpl_id == tid, "click applies the template")
        st = w.style()
        check(st.get("word_in") == "pop", "the player uses the template's word entrance")
        imgs = []
        for t in (1.12, 1.20, 1.6):
            w.view.t = t
            w.view.st = st
            w.view.caps = w.caps
            w.view.repaint()
            imgs.append(w.view.grab().toImage())
        imgs[0].save(os.path.join(S, "anim_ui_player.png"))
        check(imgs[0] != imgs[1] and imgs[1] != imgs[2], "the player draws the words moving in")
        w.set_opt("word_in", "drop")
        check(w.style().get("word_in") == "drop", "Word Entrance in the Style panel changes it")
        w.apply_template("classic_white")
        check(not w.style().get("word_in") or w.style().get("word_in") == "none",
              "a new template drops the old Word Entrance")
        w.grab().save(os.path.join(S, "anim_ui.png"))

    def s2():
        print("ALL OK" if not FAIL else "FAILED: %s" % FAIL)
        app.exit(1 if FAIL else 0)

    for t, f in ((500, s0), (2500, s1), (4500, s2)):
        QTimer.singleShot(t, f)
    return orig()


QApplication.exec = staticmethod(fake)
M.main()
