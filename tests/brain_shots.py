"""Pictures of the Brain tab for the release report (not a test): suggestions, a grouped card with its list open,
a chat answer and Brain settings. Saves PNGs in the folder given (default temp/brain_shots).

    python tests/brain_shots.py [folder]          (QT_QPA_PLATFORM=offscreen works)
"""
import json
import os
import subprocess
import sys
import tempfile

os.environ.setdefault("MRC_NO_TELEMETRY", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import acs.main as M  # noqa: E402
from acs.brain import store as BS  # noqa: E402
from acs.paths import tool  # noqa: E402

OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join("temp", "brain_shots"))
os.makedirs(OUT, exist_ok=True)
WORK = tempfile.mkdtemp(prefix="brain_shots_")
BS.STORE_FILE = os.path.join(WORK, "brain.json")
import acs.ui_brain as UB  # noqa: E402
import acs.ai.conversation_manager as CVM  # noqa: E402
CVM.ConversationManager.__init__.__defaults__ = (os.path.join(WORK, "conversations.json"),)  # not the PC's own chats
UB._STORE = BS.BrainStore(BS.STORE_FILE)

VID = os.path.join(WORK, "talk.mp4")
subprocess.run([tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=60:r=25",
                "-f", "lavfi", "-i", "sine=f=220:d=60", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
                "-c:a", "aac", VID], check=True)


def cap(text, s, step=0.45):
    ws, t = [], s
    for w in text.split():
        ws.append({"t": w, "s": round(t, 2), "e": round(t + step - 0.05, 2)})
        t += step
    return {"s": ws[0]["s"], "e": ws[-1]["e"], "words": ws}


CAPS = [cap("Assalam o alaikum dosto aaj main aapko bataunga", 0.5),
        cap("Assalam o alaikum dosto aaj main aapko bataunga ke kaise", 4.0),
        cap("Dariya ka pani bohat saaf hai aur log", 9.0),
        cap("Dariya ka pani bohat saaf hai aur log yahan aate hain", 13.0),
        cap("Is video mein hum Lahore ki purani galiyan dekhenge", 20.0),
        cap("Is video mein hum Lahore ki purani galiyan dekhenge aaj", 25.0),
        cap("koi darwaze pe hai", 33.0)]
fails = []


def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    w.resize(1500, 950)

    def shot(name, widget):
        p = os.path.join(OUT, name)
        ok = widget.grab().save(p)
        print("SHOT %s %s" % (name, "saved" if ok else "FAILED"), flush=True)
        if not ok:
            fails.append(name)

    def s1():
        w._show_editor()
        w.load_media(VID)
        QTimer.singleShot(2500, guarded(s2))

    def s2():
        w.caps = json.loads(json.dumps(CAPS))
        w.caps_changed()
        w._seq_changed()
        w._tab("ai")
        w.ai_panel.convs.clear_active()  # start the chat empty (other runs on this PC may have left messages)
        w.ai_panel._render_conversation()
        w.ai_panel.brain.refresh(deep=False)
        QTimer.singleShot(3000, guarded(s3))

    def widen():
        """Give the AI panel about 560 px, like a user who drags the panel wider."""
        from PySide6.QtWidgets import QSplitter
        p = w.ai_panel
        while p is not None:
            par = p.parentWidget()
            if isinstance(par, QSplitter):
                i = par.indexOf(p)
                sz = par.sizes()
                if i >= 0 and len(sz) > 1:
                    extra = max(0, 560 - sz[i])
                    j = max((k for k in range(len(sz)) if k != i), key=lambda k: sz[k])
                    sz[i] += extra
                    sz[j] = max(100, sz[j] - extra)
                    par.setSizes(sz)
                    return True
            p = par
        return False

    def s3():
        b = w.ai_panel.brain
        shot("0_brain_tab_narrow.png", w.ai_panel)
        print("widened:", widen(), w.ai_panel.width(), flush=True)
        QTimer.singleShot(400, guarded(s3b))

    def s3b():
        b = w.ai_panel.brain
        shot("1_brain_tab.png", w.ai_panel)
        cards = [b.cards.itemAt(i).widget() for i in range(b.cards.count())
                 if isinstance(b.cards.itemAt(i).widget(), UB.SuggestionCard)]
        print("CARDS " + " | ".join("%s: %s [%s / %s]" % (c.s.kind, c.s.title, c.s.action, c.s.skip) for c in cards),
              flush=True)
        grp = [c for c in cards if getattr(c, "list_w", None) is not None]
        if grp:
            grp[0].list_w.show()
            from PySide6.QtWidgets import QScrollArea
            sa = b.cards_w.parentWidget()
            while sa is not None and not isinstance(sa, QScrollArea):
                sa = sa.parentWidget()
            if sa is not None:
                QApplication.processEvents()
                sa.ensureWidgetVisible(grp[0], 0, 0)
            QTimer.singleShot(300, guarded(lambda: shot("2_list_open.png", w.ai_panel)))
        else:
            fails.append("no grouped card")
        QTimer.singleShot(800, guarded(s4))

    def s4():
        w.ai_panel.inp.setPlainText("darwaze ki awaz dhoondo")
        w.ai_panel._send_clicked()
        QTimer.singleShot(2500, guarded(s5))

    def s5():
        shot("3_chat.png", w.ai_panel)
        w.ai_panel.brain.show_page(1)
        QApplication.processEvents()
        shot("3b_find.png", w.ai_panel)
        w.ai_panel.brain.show_page(0)
        d = UB.BrainSettingsDialog(w, w.ai_panel.brain)
        d.show()
        QTimer.singleShot(400, guarded(lambda: (shot("4_settings.png", d), d.close(), s6())))

    def s6():
        w.ai_panel._switch_subtab(1)
        QTimer.singleShot(400, guarded(lambda: (shot("5_keys_tab.png", w.ai_panel), finish())))

    def finish():
        print("SHOTS DONE" if not fails else "SHOTS FAILED %s" % fails, flush=True)
        app.exit(0 if not fails else 1)

    def guarded(fn):
        def run():
            try:
                fn()
            except Exception:
                import traceback
                traceback.print_exc()
                fails.append(getattr(fn, "__name__", "step"))
                finish()
        return run

    def watchdog():
        m = QApplication.activeModalWidget()
        if m is not None:
            print("modal closed: %s" % type(m).__name__, flush=True)
            m.reject() if hasattr(m, "reject") else m.close()

    wd = QTimer(app)
    wd.timeout.connect(watchdog)
    wd.start(500)
    QTimer.singleShot(400, guarded(s1))
    return orig()


# live check of the online finder (the release report says what it found)
from acs.brain import finder as FD  # noqa: E402
try:
    import requests as _rq
    for url, prm in (("https://api.openverse.org/v1/audio/", {"q": "door knock", "page_size": 5,
                                                             "license_type": "commercial"}),
                     ("https://api.openverse.org/v1/audio/", {"q": "door knock", "page_size": 5}),
                     ("https://commons.wikimedia.org/w/api.php", {"action": "query", "format": "json",
                      "list": "search", "srnamespace": 6, "srsearch": "door knock filetype:audio", "srlimit": 5})):
        r = _rq.get(url, params=prm, headers=FD.UA, timeout=15)
        print("FINDER raw %s %s -> %s %s" % (url.split("/")[2], prm.get("q") or prm.get("srsearch"), r.status_code,
                                            r.text[:400].replace("\n", " ")), flush=True)
except Exception as e:
    print("FINDER raw failed: %r" % e, flush=True)
for q, kind in (("darwaze pe dastak", "sound"), ("door knock", "sound"), ("barish", "sound")):
    try:
        res, looked, errs = FD.search(q, kind, [], online=True)
        on = [r for r in res if r["source"] not in ("mine", "builtin")]
        print("FINDER %r %s: %d online results, looked in %s, errors %s; first: %s" % (
            q, kind, len(on), looked, errs, [(r["name"][:30], r["licence"]) for r in on[:3]]), flush=True)
        if on and kind == "sound" and q == "door knock":
            p = FD.download_sound(on[0], folder=os.path.join(WORK, "snd"))
            print("FINDER download ok: %s (%d bytes)" % (os.path.basename(p), os.path.getsize(p)), flush=True)
    except Exception as e:
        print("FINDER %r failed: %r" % (q, e), flush=True)

orig = QApplication.exec
QApplication.exec = staticmethod(fake)
M.main()
