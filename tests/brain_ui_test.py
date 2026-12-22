"""AI Brain in the editor: the Brain tab replaces the AI chat, suggestions apply through undo, repeated clip edits
and caption corrections are learned, an undo after a brain change counts as a "no", simple chat asks are handled on
the PC, the sound finder finds the user's own files, and the export doctor explains a failure.

    python tests/brain_ui_test.py          (QT_QPA_PLATFORM=offscreen works)
"""
import json
import os
import subprocess
import sys
import tempfile

os.environ.setdefault("MRC_NO_TELEMETRY", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import acs.main as M  # noqa: E402
from acs import sequence as Q, sfx  # noqa: E402
from acs.brain import store as BS  # noqa: E402
from acs.paths import tool  # noqa: E402

WORK = tempfile.mkdtemp(prefix="brain_ui_test_")
BS.STORE_FILE = os.path.join(WORK, "brain.json")  # never touch the real learning file
import acs.ui_brain as UB  # noqa: E402
import acs.ai.conversation_manager as CVM  # noqa: E402
CVM.ConversationManager.__init__.__defaults__ = (os.path.join(WORK, "conversations.json"),)  # not the PC's own chats
UB._STORE = BS.BrainStore(BS.STORE_FILE)
VID = os.path.join(WORK, "talk.mp4")
subprocess.run([tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=40:r=25",
                "-f", "lavfi", "-i", "sine=f=220:d=40", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
                "-c:a", "aac", VID], check=True)
sfx.SOUNDS = os.path.join(WORK, "sounds")
os.makedirs(sfx.SOUNDS)
subprocess.run([tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=500:d=1",
                os.path.join(sfx.SOUNDS, "Door Knock wooden.wav")], check=True)


def cap(text, s, step=0.45):
    ws, t = [], s
    for w in text.split():
        ws.append({"t": w, "s": round(t, 2), "e": round(t + step - 0.05, 2)})
        t += step
    return {"s": ws[0]["s"], "e": ws[-1]["e"], "words": ws}


CAPS = [cap("Assalam o alaikum dosto aaj main aapko bataunga", 0.5),
        cap("Assalam o alaikum dosto aaj main aapko bataunga ke kaise", 4.0),
        cap("Dariya ka pani bohat saaf hai", 9.0), cap("koi darwaze pe hai", 14.0),
        cap("mrcaption se captions banao", 23.0)]
ok = True
FAILS = []
orig = QApplication.exec


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + (("  " + str(info)) if info and not cond else ""), flush=True)
    ok = ok and bool(cond)
    if not cond:
        FAILS.append("%s  %s" % (name, str(info)[:200]))


def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    st = UB.store()

    def brain():
        return w.ai_panel.brain

    def cards():
        b = brain()
        return [b.cards.itemAt(i).widget() for i in range(b.cards.count())
                if isinstance(b.cards.itemAt(i).widget(), UB.SuggestionCard)]

    def s1():
        w._show_editor()
        w.load_media(VID)
        QTimer.singleShot(2000, guarded(s2))

    def s2():
        w.caps = json.loads(json.dumps(CAPS))
        w.caps_changed()
        for t in (10, 20, 30):
            Q.split(w.clips, t)
        w._seq_changed()
        w._tab("ai")
        check("Brain tab replaces the AI chat", w.ai_panel.chat_tab_btn.text().endswith("Brain") and
              w.ai_panel.stack.currentIndex() == 0 and brain().isVisibleTo(w))
        check("top bar shows the brain", hasattr(w, "brain_btn") and "Brain" in w.brain_btn.text())
        ap = w.ai_panel
        check("old AI chat controls are not on the Brain tab",
              not any(x.isVisibleTo(w) for x in (ap.ref_btn, ap.chat_prov, ap.chat_model, ap.retry_btn, ap.meta_lbl,
                                                 ap.attach_ctx_cb, ap.vision_cb, ap.stop_btn)),
              [n for n in ("ref_btn", "chat_prov", "chat_model", "retry_btn", "meta_lbl", "attach_ctx_cb", "vision_cb",
                           "stop_btn") if getattr(ap, n).isVisibleTo(w)])
        check("Brain opens on Suggestions; Find and Chat are one press away",
              brain().pages.currentIndex() == 0 and [x.text().split(" (")[0] for x in brain().seg_btns]
              == ["Suggestions", "Find", "Chat"])
        brain().show_page(2)
        check("Chat page: chat box and Send are there", ap.inp.isVisibleTo(w) and ap.send_btn.isVisibleTo(w)
              and ap.chat_box.isVisibleTo(w))
        brain().show_page(0)
        import contextlib
        import io
        import urllib.error
        from acs import ui as UI

        class _E:
            def __init__(self):
                self.got = []

            def emit(self, *a):
                self.got.append(a)

        class _Br:
            done, failed = _E(), _E()

        def _slow_net():
            raise urllib.error.URLError("_ssl.c:993: The handshake operation timed out")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            UI.run_bg(_slow_net, _Br, quiet_net=True).join(5)
        check("update check on a slow internet: no traceback", "Traceback" not in err.getvalue() and _Br.failed.got,
              err.getvalue()[-300:])
        for i in range(3):
            w.push_undo()
            w.clips[i]["speed"] = 1.2
            w._seq_changed()
        check("three speed edits learned as a habit", st.habit_ready("speed", 1.2))
        brain().refresh(deep=False)
        QTimer.singleShot(2500, guarded(s3))

    def s3():
        kinds = [c.s.kind for c in cards()]
        check("habit and retake suggested", "habit" in kinds and "retake" in kinds, kinds)
        # coloured marks on the timeline
        tl = w.tl
        rmk = [m for m in tl.brain_marks if m["kind"] == "retake"]
        check("timeline: the line said twice has an amber mark that can be cut", rmk and rmk[0]["color"] == "#F0B43C"
              and rmk[0]["cut"], tl.brain_marks)
        check("timeline: a card with no place gets no mark", not [m for m in tl.brain_marks if m["kind"] == "habit"])
        tl.grab()   # paint, so the tags are placed
        hits = [h for h in tl._bm_hits if rmk and h[1] == rmk[0]["id"]]
        check("timeline: the mark has a tag and a Cut part", sorted(h[3] for h in hits) == ["cut", "go"],
              [h[1:] for h in tl._bm_hits])
        from PySide6.QtCore import Qt as _Qt
        from PySide6.QtTest import QTest
        if hits:
            w.seek(30.0)
            go = [h for h in hits if h[3] == "go"][0]
            QTest.mouseClick(tl, _Qt.LeftButton, pos=go[0].center().toPoint())
            QApplication.processEvents()
            check("timeline: clicking the tag goes there", abs(w._t - rmk[0]["s"]) < 0.2, (w._t, rmk[0]["s"]))
        w.settings["brain_marks"] = False
        brain().sync_marks()
        check("timeline: marks can be turned off", tl.brain_marks == [])
        w.settings["brain_marks"] = True
        brain().sync_marks()
        check("timeline: and on again", bool(tl.brain_marks))
        hc = [c for c in cards() if c.s.kind == "habit"][0]
        brain()._go(hc.s)
        check("apply to the rest through undo", [c.get("speed") for c in w.clips] == [1.2] * 4)
        w.undo()
        check("undo puts it back", w.clips[3].get("speed") is None)
        check("undo after a brain change counts as a no", st.data["choices"]["habit"]["undone"] == 1,
              st.data["choices"].get("habit"))
        rc = [c for c in cards() if c.s.kind == "retake"]
        n_caps, dur0 = len(w.caps), Q.main_total(w.clips)
        if rc:
            brain()._go(rc[0].s)
            check("retake removed", len(w.caps) == n_caps - 1 and Q.main_total(w.clips) < dur0 - 2,
                  (len(w.caps), Q.main_total(w.clips), dur0))
            check("kept choice recorded", st.data["choices"]["retake"]["kept"] == 1)
            check("timeline: the mark goes away with its card", not [m for m in w.tl.brain_marks
                                                                     if m["id"] == rc[0].s.id])
        # caption correction is learned
        i = next(k for k, c in enumerate(w.caps) if "mrcaption" in " ".join(x["t"] for x in c["words"]))
        w.select_caption(i)
        w.cap_text.setPlainText("MrCaptions se captions banao")
        w.apply_caption_edit()
        check("corrected word learned", st.word_fix("mrcaption") == "MrCaptions", st.data["words"])
        # chat: simple ask handled on the PC
        w.ai_panel.inp.setPlainText("darwaze ki awaz dhoondo")
        w.ai_panel._send_clicked()
        check("chat ask answered by the brain, no AI call", not w.ai_panel._busy and
              "door knock" in w.ai_panel.convs.active()["messages"][-1]["content"],
              w.ai_panel.convs.active()["messages"][-1])
        check("after a chat ask the Chat page shows the answer in full", w.ai_panel.chat_box.isVisibleTo(w) and
              "door knock" in w.ai_panel.chat_box.toPlainText())
        QTimer.singleShot(2500, guarded(s4))

    def s4():
        b = brain()
        texts = [b.f_list.item(i).text() or "" for i in range(b.f_list.count())]
        widgets = [b.f_list.itemWidget(b.f_list.item(i)) for i in range(b.f_list.count())]
        names = [" ".join(lb.text() for lb in wd.findChildren(type(b.status))) for wd in widgets if wd]
        check("own sound found from the Urdu ask", any("Door Knock wooden" in n for n in names), (texts, names))
        b.skip_all()
        check("Skip all hides every suggestion", not b._card_list())
        from PySide6.QtWidgets import QCheckBox, QRadioButton
        d = UB.BrainSettingsDialog(w, b)
        d.show()
        QApplication.processEvents()
        opts = d.findChildren(QCheckBox) + d.findChildren(QRadioButton)
        cut = [o.text() for o in opts if o.geometry().right() > d.width() - 4 or o.sizeHint().width() > o.width() + 2]
        check("Brain settings: no option cut off at the right", not cut, cut)
        px = d.grab().toImage().pixelColor(6, d.height() - 6)
        check("Brain settings: dark like the app", px.lightness() < 90, px.name())
        labels = [o.text() for o in d.findChildren(QCheckBox)]
        check("Brain settings: marks and continue-after-power-cut switches",
              any("coloured marks" in t for t in labels) and any("power cut" in t for t in labels), labels)
        check("Brain settings: no YouTube sign-in without a Google client (switch off, Coming later)",
              not d.c_yt.isEnabled() and not d.yt_btn.isVisibleTo(d))
        d.c_resume.setChecked(False)
        import acs.ui as _UI
        _real_save = _UI.save_settings
        _UI.save_settings = lambda *_a, **_k: None   # never write the PC's own settings file
        try:
            d._save()
        finally:
            _UI.save_settings = _real_save
        from acs import export_resume as ER
        check("Brain settings: turning resume off reaches the export", ER.ENABLED is False
              and w.settings.get("brain_resume_export") is False)
        w.settings["brain_resume_export"] = True
        ER.ENABLED = True
        d.close()
        # export doctor
        box_txt = []

        class D:
            pass
        dlg = D()
        dlg.win = w

        class Go:
            clicked = []

            def click(self):
                Go.clicked.append(1)
        dlg.go = Go()

        def fake_exec(box):
            box_txt.append(box.text())
            return 0
        old = QMessageBox.exec
        QMessageBox.exec = fake_exec
        try:
            UB.export_failed(dlg, "C:\\out\\v.mp4: Permission denied", None)
        finally:
            QMessageBox.exec = old
        check("export failure explained in plain words", box_txt and "open in another app" in box_txt[0], box_txt)
        finish()

    def finish():
        print("ALL OK" if ok else "SOME FAILED:\n  " + "\n  ".join(FAILS), flush=True)
        app.exit(0 if ok else 1)

    def watchdog():
        m = QApplication.activeModalWidget()
        if m is not None:
            print("modal closed by the test: %s" % type(m).__name__, flush=True)
            m.reject() if hasattr(m, "reject") else m.close()

    def guarded(fn):
        def run():
            global ok
            try:
                fn()
            except Exception:
                import traceback
                traceback.print_exc()
                print("FAIL step %s raised" % fn.__name__, flush=True)
                FAILS.append("step %s raised: %s" % (fn.__name__, traceback.format_exc().strip().splitlines()[-1]))
                ok = False
                finish()
        return run

    wd = QTimer(app)
    wd.timeout.connect(watchdog)
    wd.start(500)
    QTimer.singleShot(400, guarded(s1))
    return orig()


QApplication.exec = staticmethod(fake)
M.main()
