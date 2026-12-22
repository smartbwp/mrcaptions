"""MrCaptions.exe --features-selftest <log>: the installed app checks its own new features, in its real window with
the user's real settings (nothing is saved): which build it is, the Animated caption templates, Uniform scale.
The Windows build runs it after a fresh install, after the patch, and after installing over an older version that
has been used (old settings in userdata), so a build that lacks a feature is caught before it reaches anyone."""
import os
import sys
import time


def build_id():
    try:
        from ._build import BUILD
        return BUILD
    except Exception:
        return "source"


def run(holder, log_path, exit_code=None):
    """Called with the app's window open. Writes one line per check; ends the app with 0 (all OK) or 1."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from . import __version__
    from . import templates
    from . import ui as U

    U.save_settings = lambda *_a, **_k: None  # look, never change what the user has
    lines, ok = [], [True]

    def check(name, cond, info=""):
        lines.append(("OK   " if cond else "FAIL ") + name + (("  " + str(info)) if info != "" else ""))
        ok[0] = ok[0] and bool(cond)

    def step():
        w = holder.get("w")
        try:
            w.autosave = lambda *_a, **_k: None  # no project is written either
            lines.append("MrCaptions %s build %s, exe %s" % (__version__, build_id(), sys.executable))
            anim = templates.in_category("Animated", [], "")
            check("Animated templates in this build", len(anim) >= 15, len(anim))
            check("Animated category on the Captions list", "Animated" in getattr(w, "side_keys", []))
            if hasattr(w, "_show_editor"):
                w._show_editor()
            w.cur_cat = "Animated"
            w.fill_grid()
            check("Animated templates shown in the grid", w.grid.count() >= 15, w.grid.count())
            check("hover preview module packed", __import__("acs.tpl_hover") is not None)
            from .fx_registry import FX_DEFS
            from . import stickers as STK
            check("Trending & Looks video effects", sum(d["category"] == "trending" for d in FX_DEFS) >= 20,
                  sum(d["category"] == "trending" for d in FX_DEFS))
            check("2026 Trends caption templates", len(templates.in_category("2026 Trends", [], "")) >= 12,
                  len(templates.in_category("2026 Trends", [], "")))
            from PySide6.QtCore import QRectF, Qt
            from PySide6.QtGui import QImage, QPainter
            im = QImage(120, 120, QImage.Format_ARGB32_Premultiplied)
            im.fill(Qt.transparent)
            qp = QPainter(im)
            STK.draw_sticker(qp, "stk_logo_youtube", QRectF(0, 0, 120, 120))
            STK.draw_sticker(qp, "stk_icon_heart", QRectF(0, 0, 60, 60))
            qp.end()
            white = sum(1 for y in range(30, 90, 3) for x in range(30, 90, 3) if im.pixelColor(x, y).lightness() > 220)
            check("social logos and icons draw (SVG support packed)", white > 5, white)
            uni = getattr(w, "uni_in", None)
            check("Uniform scale switch in the Style tab", uni is not None)
            if uni is not None:
                tabs = getattr(w, "details_tabs", None)
                old_tab = tabs.currentIndex() if tabs is not None else -1
                for i in range(tabs.count() if tabs is not None else 0):
                    if tabs.widget(i).isAncestorOf(uni):
                        tabs.setCurrentIndex(i)
                QApplication.processEvents()
                top = tabs if tabs is not None else w

                def rows_shown():
                    xs = [w._sx_lbl, w.sx_in, w._sy_lbl, w.sy_in]
                    boxes = getattr(w, "_style_value_boxes", {}) or {}
                    xs += [boxes[k] for k in ("sx_in", "sy_in") if k in boxes]
                    return [x.isVisibleTo(top) for x in xs]

                was = uni.isChecked()
                lines.append("     Uniform scale was %s in this user's settings (scale_x %s, scale_y %s)" % (
                    "on" if was else "off", w.opts.get("scale_x"), w.opts.get("scale_y")))
                uni.setChecked(False)
                w.sx_in.setValue(150)
                w.sy_in.setValue(80)
                st = w.style()
                check("Uniform off: width/height stretch reaches the caption style",
                      (round(st["scale_x"], 2), round(st["scale_y"], 2)) == (1.5, 0.8), (st["scale_x"], st["scale_y"]))
                QApplication.processEvents()
                check("Uniform off: Scale Width / Height shown with their names", all(rows_shown()), rows_shown())
                uni.setChecked(True)
                st = w.style()
                check("Uniform on: normal shape again", (st["scale_x"], st["scale_y"]) == (1.0, 1.0),
                      (st["scale_x"], st["scale_y"]))
                QApplication.processEvents()
                check("Uniform on: Scale Width / Height hidden", not any(rows_shown()), rows_shown())
                uni.setChecked(was)
                if tabs is not None and old_tab >= 0:
                    tabs.setCurrentIndex(old_tab)
        except Exception:
            import traceback
            lines.append("FAIL the check itself raised\n" + traceback.format_exc())
            ok[0] = False
        lines.append("FEATURES " + ("OK" if ok[0] else "FAILED"))
        try:
            with open(log_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except OSError:
            pass
        QApplication.instance().exit(0 if ok[0] else 1)

    QTimer.singleShot(2500, step)
    QTimer.singleShot(180000, lambda: QApplication.instance().exit(2))
