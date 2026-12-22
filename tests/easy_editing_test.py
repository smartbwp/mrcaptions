"""Easy editing (acs/ui_easy.py): the cursor-mode button, the switches and zoom on the toolbar, the new keys
(J/K/L, markers, keyframes, nudge, layer up/down, extract/restore audio, volume, speed), the drop area of an
empty timeline, the Details > Clip sub-pages with the free speed slider, and the Settings window.

    QT_QPA_PLATFORM=offscreen python tests/easy_editing_test.py MEDIA_DIR   (needs MEDIA_DIR/main.mp4)
"""
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MRC_NO_TELEMETRY", "1")
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QKeySequence, QShortcut  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import acs.main as M  # noqa: E402
import acs.ui as U  # noqa: E402
from acs import motion as MO  # noqa: E402
from acs import sequence as Q  # noqa: E402

S = sys.argv[1] if len(sys.argv) > 1 else "/tmp/mrc_audio_media"
MAIN = os.path.join(S, "main.mp4")
WORK = tempfile.mkdtemp(prefix="easy_test_")
U.save_settings = lambda s: None  # never touch this PC's own settings
U.MainWindow._check_crash_recovery = lambda self: None  # a test that ended before it would ask "Recover?" (a modal box)
ok = True


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + (("  " + str(info)) if info and not cond else ""), flush=True)
    ok = ok and bool(cond)


def ffmpeg():
    return shutil.which("ffmpeg") or "ffmpeg"


import faulthandler  # noqa: E402
faulthandler.dump_traceback_later(170, exit=False)  # where it hangs, if it ever does
SOUND = os.path.join(WORK, "tone.wav")
subprocess.run([ffmpeg(), "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=300:d=6", SOUND], check=False,
               timeout=60)
print("media ready", os.path.isfile(SOUND), flush=True)

orig = QApplication.exec


def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    from acs import ui_easy as E

    def pump(n=3):
        for _ in range(n):
            app.processEvents()

    def key(k):
        from PySide6.QtGui import QAction
        for s in w.findChildren(QShortcut):
            if s.key() == QKeySequence(k) and s.isEnabled():
                s.activated.emit()
                pump()
                return True
        for a in w.findChildren(QAction):
            if QKeySequence(k) in a.shortcuts() and a.isEnabled():
                a.trigger()
                pump()
                return True
        return False

    def s0():
        print("step s0", flush=True)
        w._show_editor()
        w.showNormal()
        w.resize(1600, 900)
        pump(5)
        hint = getattr(w, "_easy_drop_hint", None)
        hint.place()
        check("empty timeline: the drop area with Import shows", hint is not None and hint.isVisible())
        w.load_media(MAIN)
        QTimer.singleShot(1500, guarded(s1))

    def s1():
        print("step s1", flush=True)
        w._easy_drop_hint.place()
        check("the drop area goes once a clip is in", not w._easy_drop_hint.isVisible())
        # ---------------------------------------------------------------- toolbar
        mb = getattr(w, "_easy_mode_btn", None)
        check("one cursor-mode button with 4 modes", mb is not None and len(mb.menu().actions()) == 4)
        w._easy_mode_acts["blade"].trigger()
        pump()
        check("picking Split in the list sets split mode", w.tl.mode == "blade", w.tl.mode)
        key("A")
        check("A goes back to Select and the button follows", w.tl.mode == "select" and w._easy_mode_acts["select"].isChecked())
        ids = [it[0] for it in w._tl_bar_items]
        check("old Select / Blade buttons are gone from the bar", "select" not in ids and "trim" not in ids, ids)
        check("Marker and Voice-over are on the bar", "marker" in ids and "voiceover" in ids, ids)
        check("the bar list and the More-menu list stay the same length", len(w._tl_bar_items) == len(w._tl_overflow_acts))
        row = w._tl_row1.layout()
        order = [row.itemAt(k).widget() for k in range(row.count()) if row.itemAt(k).widget() is not None]
        want = [w.snap_btn, w.tog["snapping"], w.tog["linkage"], w._easy_axis_btn, w.tog["waveform"]]
        pos = [order.index(b) if b in order else -1 for b in want]
        check("switches in order: magnet, snapping, linkage, preview axis, waveforms", pos == sorted(pos) and -1 not in pos, pos)
        check("zoom slider sits on the toolbar row", w.zoom.parentWidget() in order)
        w._easy_axis_btn.click()
        pump()
        check("preview axis button turns preview axis on", w.tl.preview_axis and w.settings.get("preview_axis"))
        key("S")
        check("S turns it off and the button follows", not w.tl.preview_axis and not w._easy_axis_btn.isChecked())
        w._relayout_tl_toolbar()
        check("cursor button always visible", mb.isVisible())
        # ---------------------------------------------------------------- keys
        taken = {}
        dup = []
        for s in w.findChildren(QShortcut):
            k = s.key().toString()
            if k and s.parent() is w:
                if k in taken:
                    dup.append(k)
                taken[k] = s
        check("no key is made twice (a clash would switch both off)", not dup, dup)
        live = {k for k, _s in w._easy_keys}
        check("all new keys are live", len(live) == len(E.NEW_KEYS), sorted(set(k for k, _a, _b in E.NEW_KEYS) - live))
        # L / K / J
        w.seek(1.0)
        key("L")
        pump(5)
        check("L plays", w._playing)
        key("L")
        check("L again plays faster (2x)", abs(w._preview_speed - 2.0) < 1e-3, w._preview_speed)
        key("K")
        check("K stops and puts the speed back to 1x", not w._playing and abs(w._preview_speed - 1.0) < 1e-3)
        w.seek(4.0)
        key("J")
        QTimer.singleShot(400, guarded(s2))

    def s2():
        print("step s2", flush=True)
        check("J plays backward", w.cur_t() < 3.9 and w._easy_shuttle.timer.isActive(), w.cur_t())
        key("K")
        check("K stops backward play", not w._easy_shuttle.timer.isActive())
        # markers
        w.seek(1.0)
        key("M")
        w.seek(3.0)
        key("Alt+M")
        mks = sorted(w._markers(), key=lambda m: m["t"])
        check("M and Alt+M add markers; Alt+M picks a new colour", len(mks) == 2 and mks[0]["color"] != mks[1]["color"],
              mks)
        w.seek(0.0)
        key("Shift+M")
        check("Shift+M goes to the next marker", abs(w.cur_t() - 1.0) < 0.05, w.cur_t())
        w.seek(5.0)
        key("Alt+Shift+M")
        check("Alt+Shift+M goes to the previous marker", abs(w.cur_t() - 3.0) < 0.05, w.cur_t())
        # sound clip: nudge, volume
        w.add_media([SOUND], row="a", t=0.5)
        pump(5)
        ai = next((n for n, a in enumerate(w.aclips) if a["src"] == SOUND), -1)
        w.csel = w.tl.csel = ("a", ai)
        w._clip_selected("a", ai)
        st0 = w.aclips[ai]["start"]
        key("Alt+Right")
        fps = float(getattr(w.tl, "fps", 30.0) or 30.0)
        check("Alt+Right nudges the audio clip one frame later", abs(w.aclips[ai]["start"] - st0 - 1.0 / fps) < 0.002,
              (st0, w.aclips[ai]["start"]))
        key("Alt+Left")
        check("Alt+Left nudges it back", abs(w.aclips[ai]["start"] - st0) < 0.002)
        v0 = float(w.aclips[ai].get("vol", 1.0))
        key("Ctrl+.")
        check("Ctrl+. makes it louder", float(w.aclips[ai]["vol"]) > v0, w.aclips[ai].get("vol"))
        key("Ctrl+,")
        key("Ctrl+,")
        check("Ctrl+, makes it quieter", float(w.aclips[ai]["vol"]) < v0)
        w._clip_tab_sync()
        vis = {k: b.isVisibleTo(w._easy_clip_btns[k].parentWidget()) for k, b in w._easy_clip_btns.items()}
        check("a sound clip shows Audio and Speed, not Video", vis["audio"] and vis["speed"] and not vis["video"], vis)
        # main clip: extract / restore audio, speed page
        w.csel = w.tl.csel = ("v", 0)
        w._clip_selected("v", 0)
        n_a = len(w.aclips)
        key("Ctrl+Shift+S")
        check("Ctrl+Shift+S takes the sound to its own clip", len(w.aclips) == n_a + 1 and w.clips[0].get("detached"))
        w.csel = w.tl.csel = ("v", 0)
        w._clip_selected("v", 0)
        key("Ctrl+Shift+S")
        check("Ctrl+Shift+S again brings it back", len(w.aclips) == n_a and not w.clips[0].get("detached"))
        key("Ctrl+R")
        keys = [k for k, _ in E._PAGES]
        check("Ctrl+R opens Details > Clip > Speed", keys[w._easy_clip_stack.currentIndex()] == "speed"
              and w.details_tabs.currentWidget() is w._clip_tab_w)
        d0 = Q.dur(w.clips[0])
        w._easy_speed.set_speed(0.3)
        check("free speed 0.3x (not in the old list) lengthens the clip",
              abs(Q.speed(w.clips[0]) - 0.3) < 1e-3 and Q.dur(w.clips[0]) > d0 * 3.0, (Q.speed(w.clips[0]), Q.dur(w.clips[0])))
        w._easy_speed.pitch.setChecked(True)
        _a, g2, _n = Q.build_graph(w.clips, [], 640, 360, 30.0)
        check("Change pitch: the export uses asetrate instead of atempo", "asetrate=14400" in g2 and "atempo" not in g2,
              g2[:200])
        w._easy_speed.pitch.setChecked(False)
        _a, g3, _n = Q.build_graph(w.clips, [], 640, 360, 30.0)
        check("Pitch kept by default (atempo)", "atempo" in g3 and "asetrate" not in g3)
        w._easy_speed.set_speed(7.5)
        check("free speed 7.5x", abs(Q.speed(w.clips[0]) - 7.5) < 1e-3)
        w._easy_speed.sync()
        check("the slider and number show the clip's speed", abs(w._easy_speed.sp.value() - 7.5) < 0.01)
        for _ in range(4):  # 7.5x, pitch off, pitch on, 0.3x
            w.undo()
        check("undo brings the speed back", abs(Q.speed(w.clips[0]) - 1.0) < 1e-3, Q.speed(w.clips[0]))
        key("Shift+B")
        check("Shift+B opens the curve presets", w._easy_speed.stack.currentIndex() == 1)
        # main-track clip: position / scale / rotation in Details > Video
        w.csel = w.tl.csel = ("v", 0)
        w._clip_selected("v", 0)
        w.seek(1.0)
        pump()
        check("Transform shows for a main-track clip (opacity row hidden)", w.mo_box.isVisibleTo(w.mo_box.parentWidget())
              and not w.mo["o"][0].isVisibleTo(w.mo_box), (w._mo_clip() is w.clips[0]))
        w._mo_set("s", 1.5)
        w._mo_set("x", 0.2)
        c0 = w.clips[0]
        check("main clip scale and position are kept", abs(MO.tf(c0)["s"] - 1.5) < 1e-6 and abs(MO.tf(c0)["x"] - 0.2) < 1e-6,
              c0.get("tf"))
        check("the player shows it", w.view.mtf is not None and abs(w.view.mtf["s"] - 1.5) < 1e-6, w.view.mtf)
        _args, graph, _n = Q.build_graph(w.clips, [], 1280, 720, 30.0)
        check("the export moves it too", "perspective=" in str(graph) or "pad=" in str(graph), str(graph)[:300])
        key("Shift+=")
        check("Shift+= on a main clip adds position / scale / rotation keyframes",
              all(MO.has_key(c0, k, 1.0) for k in ("x", "y", "s", "r")), c0.get("kf"))
        w._mo_reset()
        check("Reset clears the main clip's transform", not (c0.get("tf") or {}).get("s") and not c0.get("kf"), c0)
        # a layer clip: keyframes and up / down
        w.add_media([MAIN], row="o1", t=0.0)
        pump(5)
        li = next((n for n, a in enumerate(w.aclips) if a.get("vt")), -1)
        check("a layer clip was added", li >= 0)
        w.csel = w.tl.csel = ("a", li)
        w._clip_selected("a", li)
        w.seek(w.aclips[li]["start"] + 1.0)
        key("Shift+=")
        a = w.aclips[li]
        check("Shift+= adds keyframes for position, scale, rotation, opacity",
              all(MO.has_key(a, k, 1.0) for k in ("x", "y", "s", "r", "o")), a.get("kf"))
        w.seek(a["start"] + 3.0)
        key("Shift+=")
        w.seek(a["start"] + 2.0)
        key("Alt+L")
        check("Alt+L goes to the next keyframe", abs(w.cur_t() - (a["start"] + 3.0)) < 0.05, w.cur_t())
        key("Alt+J")
        check("Alt+J goes to the previous keyframe", abs(w.cur_t() - (a["start"] + 1.0)) < 0.05, w.cur_t())
        key("Ctrl+Shift+K")
        check("Ctrl+Shift+K deletes the keyframes at the playhead", not MO.has_key(a, "x", 1.0) and MO.has_key(a, "x", 3.0))
        w.add_media([MAIN], row="o2", t=0.0)  # a second layer above, at the same time
        pump(5)
        li = next((n for n, x in enumerate(w.aclips) if x is a), -1)
        w.csel = w.tl.csel = ("a", li)
        w._clip_selected("a", li)
        vt0 = int(a["vt"])
        key("Ctrl+Up")
        li2 = next((n for n, x in enumerate(w.aclips) if x is a), -1)
        check("Ctrl+Up moves the layer clip one track up", int(w.aclips[li2]["vt"]) == vt0 + 1, w.aclips[li2].get("vt"))
        w.csel = w.tl.csel = ("a", li2)
        key("Ctrl+Down")
        check("Ctrl+Down moves it back down", int(a["vt"]) == vt0, a.get("vt"))
        # text, select at playhead, fit
        n_l = len(w.ov["layers"])
        key("Ctrl+T")
        check("Ctrl+T adds a text", len(w.ov["layers"]) == n_l + 1 and w.ov["layers"][-1]["kind"] == "text")
        pump()
        lb = getattr(w, "_easy_layer_btns", {})
        check("Details > Layer has Text / Animation / Position sub-tabs, text fields on Text",
              set(lb) == {"text", "animation", "basic"} and lb["text"].isVisibleTo(lb["text"].parentWidget())
              and w._easy_layer_stack.widget(0).isAncestorOf(w.dly_text)
              and w._easy_layer_stack.widget(1).isAncestorOf(w.dly_anim)
              and w._easy_layer_stack.widget(2).isAncestorOf(w.dly_x))
        w.seek(0.5)
        w.csel = w.tl.csel = ("", -1)
        key("Shift+X")
        check("Shift+X selects the main clip under the playhead", w.csel == ("v", 0), w.csel)
        # ---------------------------------------------------------------- cover
        w._det_stack.setCurrentIndex(0)
        E.cover_from_frame(w)
        cp = E.cover_path(w)
        check("Cover: the frame at the playhead is saved as the cover", cp is not None and os.path.getsize(cp) > 1000, cp)
        out = os.path.join(WORK, "export.mp4")
        shutil.copyfile(MAIN, out)
        put = E.embed_cover(out, cp, ffmpeg())
        pr = subprocess.run([ffmpeg(), "-nostdin", "-hide_banner", "-i", out], capture_output=True, text=True)
        check("Cover goes into the exported MP4 as its thumbnail, and a JPG next to it",
              put and "attached pic" in pr.stderr and os.path.isfile(os.path.join(WORK, "export_cover.jpg")),
              pr.stderr[-400:])
        E.cover_clear(w)
        check("Cover can be removed", E.cover_path(w) is None)
        # ---------------------------------------------------------------- settings window
        dlg = E.SettingsDialog(w)
        names = [dlg.nav.item(k).text() for k in range(dlg.nav.count())]
        check("Settings has General, Editing, Playback, Export, Shortcuts", names == ["General", "Editing", "Playback",
                                                                                       "Export", "Shortcuts"], names)
        check("Shortcuts lists the old and the new keys", dlg.keys_table.rowCount() >= len(E.OLD_KEYS) + len(E.NEW_KEYS) - 1,
              dlg.keys_table.rowCount())
        from PySide6.QtWidgets import QCheckBox
        cbs = {c.text().split(" (")[0]: c for c in dlg.findChildren(QCheckBox)}
        sn = cbs.get("Auto snapping")
        before = bool(w.settings.get("snapping", True))
        sn.setChecked(not before)
        check("a switch in Settings changes the timeline at once", w.tl.snapping == (not before)
              and w.tog["snapping"].isChecked() == (not before))
        sn.setChecked(before)
        dlg.close()
        check("gear button and File > Settings... are there", getattr(w, "_easy_settings_btn", None) is not None
              and w._easy_settings_btn.parentWidget() is not None)
        finish()

    def finish():
        print("ALL OK" if ok else "SOME FAILED", flush=True)
        os._exit(0 if ok else 1)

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

    QTimer.singleShot(300, guarded(s0))
    print("window up", flush=True)
    QTimer.singleShot(180000, lambda: (print("FAIL timeout", flush=True), os._exit(1)))
    return orig()


QApplication.exec = staticmethod(fake)
M.main()
