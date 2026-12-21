import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from acs import projects
if len(sys.argv) < 3:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP home_test: needs 2 arguments (S, out); see the top of this file for how to run it")
    sys.exit(0)
S, out = sys.argv[1], sys.argv[2]
orig = QApplication.exec
def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    st = {}
    def s0():
        print("start page:", "home" if w.pages.currentIndex() == 0 else "editor", "| projects:", len(projects.listing()))
        w.grab().save(out + "_home0.png")
        w.create_project("")
        w.add_media([S + "/vert.mp4", S + "/jameel.mp4"], "end", None)
        w.caps = json.load(open(S + "/ur.json", encoding="utf-8")); w.caps_changed()
    def s1():
        print("autosaved:", w.pid, os.path.isfile(os.path.join(projects.PROJECTS, w.pid, "project.json")), w.saved_lbl.text())
        st["pid"] = w.pid
        w.detach_audio(0)
        print("detached: clip0 vol", w.clips[0]["vol"], "aclips", [(round(a["in"], 2), round(a["out"], 2), round(a["start"], 2)) for a in w.aclips])
        w.undo(); print("undo -> aclips", len(w.aclips)); w.redo(); print("redo -> aclips", len(w.aclips))
        w.seek(3.0)
    def s2():
        w.show_home()
        print("home cards:", [w.home.grid.item(i).text().replace("\n", " | ") for i in range(w.home.grid.count())])
        w.grab().save(out + "_home1.png")
        w.open_project_id(st["pid"])
        print("reopened:", len(w.clips), "clips", len(w.aclips), "aclips", len(w.caps), "caps", "page", w.pages.currentIndex())
        app.quit()
    QTimer.singleShot(300, s0); QTimer.singleShot(2200, s1); QTimer.singleShot(4200, s2)
    return orig()
QApplication.exec = staticmethod(fake)
M.main()
