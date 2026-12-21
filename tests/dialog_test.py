import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
if len(sys.argv) < 2:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP dialog_test: needs 1 argument (S); see the top of this file for how to run it")
    sys.exit(0)
S = sys.argv[1]
orig = QApplication.exec
def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    st = {}
    def s1():
        w.load_media(S + "/vert.mp4")
        w.caps = json.load(open(S + "/ur.json", encoding="utf-8")); w.caps_changed()
        w.add_media([S + "/jameel.mp4"], "auto", None)
        from acs.ui import ExportDialog
        d = ExportDialog(w); st["d"] = d
        d.res.setCurrentIndex(d.res.findData(2160)); d.fast.setChecked(True)
        for c in (d.c_srt, d.c_ass, d.c_vtt, d.c_txt): c.setChecked(False)
        d.out.setText(S + "/dlg_4k.mp4")
        print("res items:", [d.res.itemText(i) for i in range(d.res.count())])
        d.show(); d.start(); st["t"] = time.time()
        # voice tab: make a voice, it must NOT go to the timeline or make captions by itself
        w.tab_group.button(2).click()
        w.vtext.setPlainText("Hello friends, this is a quick test.")
        w.vlang.setCurrentIndex(w.vlang.findData("en"))
        st["caps_before"] = len(w.caps); st["clips_before"] = (len(w.clips), len(w.aclips))
        w.make_voice()
    def check():
        d = st["d"]
        if (d.running or w.voice_busy) and time.time() - st["t"] < 200:
            QTimer.singleShot(500, check); return
        print("export:", d.msg.text().replace("\n", " ")[:160], "%.1fs" % (time.time() - st["t"]))
        print("voice:", w.vlog.text()[:80], "| buttons", w.vplay.isEnabled(), w.vadd.isEnabled(), w.vsave.isEnabled())
        print("no auto: caps", st["caps_before"], "->", len(w.caps), " clips", st["clips_before"], "->", (len(w.clips), len(w.aclips)))
        w.seek(1.0); w.voice_to_timeline()
        print("after Add to timeline:", [(os.path.basename(a["src"]), round(a["start"], 2)) for a in w.aclips])
        app.quit()
    QTimer.singleShot(300, s1); QTimer.singleShot(2000, check)
    return orig()
QApplication.exec = staticmethod(fake)
M.main()
