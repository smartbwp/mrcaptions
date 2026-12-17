"""Opens the window, loads a media file + captions json, takes screenshots. Usage: ui_shot.py media caps.json out_prefix [lang]"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import acs.main as M
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

media, capsf, out = sys.argv[1:4]
lang = sys.argv[4] if len(sys.argv) > 4 else "en"
orig_exec = QApplication.exec

def fake_exec(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    w.settings["ui_lang"] = lang
    def step1():
        w.load_media(media)
        w.caps = json.load(open(capsf, encoding="utf-8"))
        w.caps_changed()
        w.side.setCurrentRow(4)  # All templates
    def step2():
        c = w.caps[1]; t = (c["words"][1]["s"] + c["words"][1]["e"]) / 2
        w.seek(t)
        w.select_caption(1)
    def shot(name):
        w.grab().save(out + name + ".png")
    def step3():
        shot("_grid")
        w.side.setCurrentRow(0)
        w.tab_group.button(1).click()
    def step4():
        shot("_auto")
        w.tab_group.button(2).click()
    def step5():
        shot("_models")
        app.quit()
    for ms, fn in ((200, step1), (1500, step2), (3000, step3), (3500, step4), (4200, step5)):
        QTimer.singleShot(ms, fn)
    return orig_exec()
QApplication.exec = staticmethod(fake_exec)
# set ui language before build
s = M.__dict__
import acs.ui as U
_ls = U.load_settings
U.load_settings = lambda: dict(_ls(), ui_lang=lang)
M.main()
