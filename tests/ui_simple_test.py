"""Standard layout (acs/ui_simple.py + acs/themes.py) keeps every tool and setting working.
Opens the real window (no sample media needed), then checks:
1. timeline toolbar: every tool is still there once, icon-only, tooltips keep name + shortcut, buttons still act,
   narrow windows move tools to More (same menu entries as before), quick toggles still switch settings
2. caption Style tab: every old row is in a section, sliders and their number boxes stay in step both ways and
   still change the caption options; sections open and close
3. Caption tab: text, list, buttons all still in the tab
4. themes: default theme on, a caption colour (not a UI colour) is never changed, View > Theme lists every theme
usage: QT_QPA_PLATFORM=offscreen python tests/ui_simple_test.py"""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MRC_NO_TELEMETRY", "1")
import acs.main as M  # noqa: E402
import acs.ui as U  # noqa: E402
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QFormLayout, QPushButton, QSlider, QSpinBox, QToolButton  # noqa: E402

U.load_settings = lambda: {"ui_lang": "en"}
U.save_settings = lambda s: None
ok = True
tmp = tempfile.mkdtemp()
media = os.path.join(tmp, "clip.mp4")
from acs.paths import tool  # noqa: E402
subprocess.run([tool("ffmpeg"), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=4",
                "-f", "lavfi", "-i", "sine=frequency=300:duration=4", "-shortest", "-pix_fmt", "yuv420p", media], check=True)


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + ("  " + str(info) if info else ""))
    ok = ok and bool(cond)


orig = QApplication.exec


def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]

    def s0():
        w.showNormal()
        w.resize(1600, 900)
        w.create_project("")
        w.add_media([media], "end", None)
        w.caps = [{"s": 0.2, "e": 1.5, "words": [{"t": "hello", "s": 0.2, "e": 0.8}, {"t": "world", "s": 0.8, "e": 1.5}]},
                  {"s": 1.6, "e": 3.0, "words": [{"t": "second", "s": 1.6, "e": 3.0}]}]
        w.caps_changed()

    def s1():
        from acs import ui_simple as S, themes, design_system as DS
        w.grab()  # lays the window out like a real screen does
        w._relayout_tl_toolbar()
        # 1 toolbar
        ids = [it[0] for it in w._tl_bar_items]
        # 1.4.6 easy editing: Select + Blade became one cursor-mode button with a list, Marker and Voice-over joined
        check("toolbar keeps all tools once (19 - Select - Blade + cursor + Marker + Voice-over)",
              len(ids) == 20 and len(set(ids)) == 20, ids)
        check("toolbar order starts cursor mode, undo, redo", ids[:3] == ["mode", "undo", "redo"], ids[:3])
        btns = [it[5] for it in w._tl_bar_items]
        check("tool buttons icon-only, 32 px (cursor button 42 px with its list arrow)",
              all(b.toolButtonStyle() == Qt.ToolButtonIconOnly and b.width() == (42 if it[0] == "mode" else 32)
                  for b, it in zip(btns, w._tl_bar_items)))
        split_b = w._tl_registry["split"]
        check("tooltip keeps name and shortcut", "Split" in split_b.toolTip() and "Ctrl+B" in split_b.toolTip(), split_b.toolTip())
        check("all tools shown at 1600 px", not any(b.isHidden() for b in btns), [it[0] for it in w._tl_bar_items if it[5].isHidden()])
        check("overflow actions still match buttons", len(w._tl_overflow_acts) == 20 and
              all(b is it[5] and (it[0] in ("mode", "marker", "voiceover") or a.text().split("\t")[0] == it[2])
                  for (b, a), it in zip(w._tl_overflow_acts, w._tl_bar_items)))
        n0 = len(w.clips)
        w.seek(2.0)
        w.csel = ("v", 0)
        w.tl.csel = ("v", 0)
        split_b.click()
        check("Split button still splits", len(w.clips) == n0 + 1, (n0, len(w.clips)))
        w._tl_registry["undo"].click()
        check("Undo button still undoes", len(w.clips) == n0, len(w.clips))
        snap = w.tog["snapping"]
        was = bool(w.settings.get("snapping", True))
        snap.click()
        check("Snap toggle icon-only and still switches", snap.toolButtonStyle() == Qt.ToolButtonIconOnly and bool(w.settings.get("snapping")) != was)
        snap.click()
        sa = w._tl_tab_sa
        sa.setFixedWidth(560)  # a narrow toolbar, as on a small screen
        sa.parentWidget().layout().activate()
        w.grab()
        w._relayout_tl_toolbar()
        hidden = [it for it in w._tl_bar_items if it[5].isHidden()]
        shown_acts = [a for _b, a in w._tl_overflow_acts if a.isVisible()]
        check("narrow toolbar moves tools to More", len(hidden) > 0 and len(shown_acts) == len(hidden),
              (sa.viewport().width(), len(hidden), len(shown_acts)))
        seps = getattr(w, "_tl_group_seps", [])
        check("group separators follow their tool", seps and all(sp.isHidden() == b.isHidden() for sp, b in seps))
        sa.setMinimumWidth(0)
        sa.setMaximumWidth(16777215)
        sa.parentWidget().layout().activate()
        w.grab()
        w._relayout_tl_toolbar()
        check("wide toolbar shows every tool again", not any(it[5].isHidden() for it in w._tl_bar_items),
              sa.viewport().width())
        # 2 style tab
        sw = w._style_tab_widget
        check("style tab is no longer one long form", not isinstance(sw.layout(), QFormLayout))
        cards = [c for c in sw.findChildren(S._Section)]
        check("style tab has its 6 sections", [c.title for c in cards] == [n for n, _o, _a in S._STYLE_SECTIONS],
              [c.title for c in cards])
        for a in ("size_in", "pos_in", "align_in", "off_in", "upper_in", "col_btn", "hi_btn", "urfont_in", "urboost_in",
                  "hifont_in", "cap_font_in", "italic_in", "bold_in", "hi_anim_in", "hi_scale_in", "ls_in", "ws_in",
                  "lns_in", "max_wpl_in", "max_lines_in", "cap_w_in", "em_pos_in", "em_size_in", "em_ent_in",
                  "em_ext_in", "em_loop_in", "tpl_lbl", "fav_btn"):
            wid = getattr(w, a)
            check("style control still on the tab: " + a, sw.isAncestorOf(wid))
        resets = [b for b in sw.findChildren(QPushButton) if b.text() == U.tr("reset")]
        check("reset button still on the tab", len(resets) == 1)
        boxes = w._style_value_boxes
        check("every slider has a number box", set(boxes) >= {"size_in", "off_in", "urboost_in", "hi_scale_in", "ls_in",
                                                               "ws_in", "lns_in", "cap_w_in", "em_size_in"}, sorted(boxes))
        box = boxes["size_in"]
        w.size_in.setValue(150)
        check("slider -> number box", box.value() == 150 and box.suffix() == "%")
        box.setValue(80)
        check("number box -> slider -> caption option", w.size_in.value() == 80 and abs(float(w.opts.get("scale", 0)) - 0.8) < 1e-6,
              w.opts.get("scale"))
        emoji = [c for c in cards if c.title == "Emoji"][0]
        emoji.head.setChecked(False)
        check("section closes", not emoji.body.isVisibleTo(emoji))
        emoji.head.setChecked(True)
        check("section opens", emoji.body.isVisibleTo(emoji))
        check("section state remembered", w.settings.get("style_sections", {}).get("Emoji") is True)
        # 3 caption tab
        cw = w.cap_text.parentWidget()
        for a in ("cap_text", "cap_list", "s_in", "e_in", "b_del_word", "b_rep_img", "b_rep_txt", "cap_words_scroll", "cap_lbl"):
            check("caption tab still has " + a, cw.isAncestorOf(getattr(w, a)))
        check("caption list filled", w.cap_list.count() == 2, w.cap_list.count())
        check("editor page shown", w.pages.currentIndex() == 1)
        # 4 themes
        check("default theme on", themes.active_id() == themes.DEFAULT, themes.active_id())
        check("caption colour not changed by theme", themes.remap("background:#4CFF4C;") == "background:#4CFF4C;")
        check("UI colour changed by theme", themes.remap("background:#20262E;") != "background:#20262E;")
        check("design tokens follow the theme", DS.TL_BG == themes.THEMES[themes.DEFAULT]["sec"]["tl"])
        menu = getattr(w, "_theme_menu", None)
        check("View > Theme lists every theme", menu is not None and len(menu.actions()) == len(themes.THEMES))
        check("value boxes are spin boxes", all(isinstance(b, QSpinBox) for b in boxes.values()))
        check("toolbar has no text-under-icon buttons", not [b for b in w._tl_row1.findChildren(QToolButton)
                                                             if b.toolButtonStyle() == Qt.ToolButtonTextUnderIcon])
        check("sliders keep their old range", w.size_in.minimum() == 40 and w.size_in.maximum() == 250 and isinstance(w.size_in, QSlider))
        w.lang_changed.emit("en")  # the window is rebuilt (as after a language change)

    def s2():
        nws = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow" and x.isVisible()]
        nw = next((x for x in nws if x is not w), None)
        check("rebuilt window gets the Standard layout too", nw is not None and nw is not w and
              all(it[5].toolButtonStyle() == Qt.ToolButtonIconOnly for it in nw._tl_bar_items) and
              getattr(nw, "_theme_menu", None) is not None and hasattr(nw, "_style_tab_widget"))
        print("ALL OK" if ok else "SOME FAILED")
        app.exit(0 if ok else 1)

    QTimer.singleShot(400, s0)
    QTimer.singleShot(2500, s1)
    QTimer.singleShot(7000, s2)
    return orig()


QApplication.exec = staticmethod(fake)
try:
    M.main()
except SystemExit as e:
    os._exit(int(e.code or 0) if ok else 1)
os._exit(0 if ok else 1)
