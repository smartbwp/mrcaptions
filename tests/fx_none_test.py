"""The "None" choices: the first card of the Effects library takes effects away (selected one, or the ones at the
playhead, or a clip's own when dropped on it; one undo brings them back), and the voice changer's off choices
read "None". usage: QT_QPA_PLATFORM=offscreen python tests/fx_none_test.py MEDIA_DIR (needs MEDIA_DIR/main.mp4,
made by tests/audio_preview_test.py)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MRC_NO_TELEMETRY", "1")
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

import acs.main as M

S = sys.argv[1] if len(sys.argv) > 1 else "/tmp/mrc_audio_media"
ok = True


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + ("  " + str(info) if info else ""), flush=True)
    ok = ok and bool(cond)


orig = QApplication.exec


def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]

    def s1():
        w.load_media(os.path.join(S, "main.mp4"))
        w._fx_populate_grid()
        first = w.fx_grid.item(0)
        check("None is the first effect card", first is not None and first.data(Qt.UserRole) == "__none__",
              first.text() if first else None)
        w.fx_add("glow", start=0.0, dur=4.0)
        w.fx_add("vhs", start=2.0, dur=4.0)
        check("two effects added", len(w.fx_items()) == 2)
        w.fx_add("__none__")  # vhs was added last and is selected: only it goes
        check("None takes away the selected effect", [e["fx"] for e in w.fx_items()] == ["glow"],
              [e["fx"] for e in w.fx_items()])
        w.undo()
        check("undo brings it back", len(w.fx_items()) == 2)
        w.tl.isel = None
        w.seek(3.0)
        w.fx_add("__none__")  # nothing selected: both effects at 3.0 s go
        check("None takes away the effects at the playhead", w.fx_items() == [], [e["fx"] for e in w.fx_items()])
        w.fx_add_to_clip("glow", "v", 0)
        check("clip effect added", len(w.clips[0].get("fx") or []) == 1)
        w.fx_add_to_clip("__none__", "v", 0)
        check("None dropped on a clip clears its effects", not w.clips[0].get("fx"))
        check("voice changer: Voice off reads None", w.vf_mode.itemText(0).startswith("None"), w.vf_mode.itemText(0))
        check("voice changer: Feeling off reads None", w.vf_emotion.itemText(0).startswith("None"),
              w.vf_emotion.itemText(0))
        check("voice changer: Effect off reads None", w.vf_effect.itemText(0) == "None", w.vf_effect.itemText(0))
        check("voice changer: Auto-tune off reads None", w.vf_tune.itemText(0) == "None", w.vf_tune.itemText(0))
        print("ALL OK" if ok else "SOME FAILED", flush=True)
        app.exit(0 if ok else 1)

    QTimer.singleShot(400, s1)
    QTimer.singleShot(60000, lambda: (print("TIMEOUT"), app.exit(2)))
    return orig()


QApplication.exec = staticmethod(fake)
M.main()
