import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
if len(sys.argv) < 2:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP voice_test: needs 1 argument (out); see the top of this file for how to run it")
    sys.exit(0)
out = sys.argv[1]
orig = QApplication.exec
def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    t0 = time.time()
    def s1():
        w.tab_group.button(2).click()
        w.vtext.setPlainText("السلام علیکم دوستو۔ آج ہم ایک زبردست اے آئی ٹول کے بارے میں بات کریں گے۔\nیہ بالکل مفت ہے۔")
        w.vlang.setCurrentIndex(w.vlang.findData("ur"))
        w.model_in.setCurrentText("small")
        w.grab().save(out + "_voice.png")
        w.make_voice()
    def check():
        if (not w.voice_busy and not w.busy and w.caps) or time.time() - t0 > 240:
            print("voice", w.last_voice, "| log:", w.vlog.text().replace("\n", " "))
            print("caps:", [c["text"] if "text" in c else " ".join(x["t"] for x in c["words"]) for c in w.caps])
            w.grab().save(out + "_caps.png")
            app.quit()
        else:
            QTimer.singleShot(1000, check)
    QTimer.singleShot(300, s1)
    QTimer.singleShot(3000, check)
    return orig()
QApplication.exec = staticmethod(fake)
M.main()
