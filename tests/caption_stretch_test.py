"""Caption "Uniform scale" (Details > Style): on = one Size, off = Scale Width / Scale Height apart.
Checks that the stretch reaches every place a caption is drawn:
1. libass export (.ass): style ScaleX / ScaleY and every \\fscx / \\fscy tag carry the stretch; all templates build.
2. Qt drawing (preview + normal export): the caption really gets wider / flatter, the box used for mouse dragging
   matches, left-aligned captions keep their left edge, and a bigger Size keeps the same line breaks (no column
   of single words). Changed Size / stretch is drawn this way in Fast export too. (Needs PySide6.)
3. Player: with Uniform scale off a corner drag stretches width and height apart. (Needs PySide6.)
4. Details panel, classic and Standard layout: the checkbox shows / hides the two rows (name, slider, number box)
   and saves the options. (Needs PySide6.)

usage: QT_QPA_PLATFORM=offscreen python tests/caption_stretch_test.py
Without PySide6 only part 1 runs (Qt is stubbed)."""
import os
import sys
import types
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MRC_NO_TELEMETRY", "1")

try:
    import PySide6  # noqa: F401
    HAVE_QT = True
except ImportError:  # stub Qt so assgen (which imports render) loads without PySide6
    HAVE_QT = False

    class _Stub(types.ModuleType):
        def __getattr__(self, n):
            if n.startswith("__"):
                raise AttributeError(n)
            v = mock.MagicMock(name=n)
            setattr(self, n, v)
            return v
    _root = _Stub("PySide6")
    _root.__path__ = []
    sys.modules["PySide6"] = _root
    for _sub in ("QtCore", "QtGui", "QtWidgets", "QtMultimedia", "QtMultimediaWidgets", "QtSvg", "QtNetwork"):
        sys.modules["PySide6." + _sub] = _Stub("PySide6." + _sub)

import re  # noqa: E402

from acs import assgen as AG  # noqa: E402
from acs import templates  # noqa: E402

ok = True


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + ("  " + str(info) if info else ""))
    ok = ok and bool(cond)


CAPS = [{"s": 0.0, "e": 2.0, "words": [{"t": "hello", "s": 0.0, "e": 0.7}, {"t": "big", "s": 0.7, "e": 1.3},
                                       {"t": "world", "s": 1.3, "e": 2.0}]}]
WIDE = {"uniform": False, "scale_x": 1.5, "scale_y": 0.8}


def _style_scale(ass):
    line = next(l for l in ass.splitlines() if l.startswith("Style: Cap,"))
    f = line.split(",")
    return float(f[11]), float(f[12])


# 1 ---------------------------------------------------------------- libass export
def test_ass():
    tid = "word_single_yellow"
    tpl = templates.get(tid)
    plain = AG.build_ass(CAPS, tpl, 1080, 1920, {})
    check("uniform: style keeps ScaleX/ScaleY 100", _style_scale(plain) == (100.0, 100.0), _style_scale(plain))
    wide = AG.build_ass(CAPS, tpl, 1080, 1920, WIDE)
    check("stretched: style ScaleX 150 / ScaleY 80", _style_scale(wide) == (150.0, 80.0), _style_scale(wide))
    again = AG.build_ass(CAPS, AG.resolve(tpl, WIDE), 1080, 1920, {})
    check("export path (style resolved twice) keeps the stretch", again == wide)
    # every inline \fscx / \fscy (pop-in, word highlight, reset to 100) carries the stretch
    bad = []
    n_tags = 0
    for t in templates.TEMPLATES:
        tp = templates.get(t["id"])
        a = AG.build_ass(CAPS, tp, 1080, 1920, {})
        b = AG.build_ass(CAPS, tp, 1080, 1920, WIDE)
        ta = re.findall(r"\\fsc([xy])(\d+(?:\.\d+)?)", a)
        tb = re.findall(r"\\fsc([xy])(\d+(?:\.\d+)?)", b)
        n_tags += len(ta)
        want = [(ax, round(float(av) * (1.5 if ax == "x" else 0.8), 1)) for ax, av in ta]
        got = [(bx, round(float(bv), 1)) for bx, bv in tb]
        if want != got:
            bad.append(t["id"])
    check("all %d templates: every \\fscx/\\fscy tag stretched (%d tags)" % (len(templates.TEMPLATES), n_tags),
          not bad, bad[:5])
    st = AG.resolve(tpl, {"uniform": False, "scale_x": "junk", "scale_y": 99})
    check("bad / huge values are made safe", (st["scale_x"], st["scale_y"]) == (1.0, 3.0), (st["scale_x"], st["scale_y"]))


# 2 ---------------------------------------------------------------- Qt drawing
def _ink(img):
    """Bounding box (x0, y0, x1, y1) of the drawn pixels."""
    import numpy as np
    from PySide6.QtGui import QImage
    im = img.convertToFormat(QImage.Format_RGBA8888)
    a = np.frombuffer(im.constBits(), np.uint8, count=im.sizeInBytes()).reshape(im.height(), im.bytesPerLine() // 4, 4)
    a = a[:, :im.width(), 3]
    ys, xs = np.nonzero(a > 40)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _draw(st, W=1080, H=1920, t=1.0):
    from PySide6.QtGui import QImage, QPainter
    from acs.render import draw_caption
    img = QImage(W, H, QImage.Format_RGBA8888)
    img.fill(0)
    p = QPainter(img)
    r = draw_caption(p, st, CAPS[0], t, W, H)
    p.end()
    return img, r


def test_draw():
    tpl = dict(templates.get("word_single_yellow"), anim="none")  # no pop-in: compare the resting caption
    for name, base in (("bottom centre", {"pos": "bottom"}), ("middle", {"pos": "middle"}), ("custom spot", {"cx": 0.5, "cy": 0.5}), ("left", {"halign": "left"})):
        img0, r0 = _draw(AG.resolve(tpl, base))
        img1, r1 = _draw(AG.resolve(tpl, dict(base, **WIDE)))
        x0, y0, x1, y1 = _ink(img0)
        u0, v0, u1, v1 = _ink(img1)
        kx, ky = (u1 - u0) / max(1, x1 - x0), (v1 - v0) / max(1, y1 - y0)
        check(name + ": drawn 1.5x wider", abs(kx - 1.5) < 0.06, round(kx, 3))
        check(name + ": drawn 0.8x as tall", abs(ky - 0.8) < 0.06, round(ky, 3))
        check(name + ": drag box follows the stretch",
              abs(r1.width() / r0.width() - 1.5) < 0.01 and abs(r1.height() / r0.height() - 0.8) < 0.01,
              (round(r1.width() / r0.width(), 3), round(r1.height() / r0.height(), 3)))
        if name == "left":
            ax = 1080 * 0.06  # the left margin is the pivot: it stays, the text grows to the right
            check("left: grows from the left margin", abs(u0 - (ax + (x0 - ax) * 1.5)) <= 2 and u1 > x1, (x0, u0))
        if name == "bottom centre":
            check("bottom: stays centred", abs((u0 + u1) / 2 - (x0 + x1) / 2) <= 2, ((x0 + x1) / 2, (u0 + u1) / 2))
            check("bottom: stays on the bottom line", abs(v1 - y1) <= 6 and v0 > y0, (y0, y1, v0, v1))
        if name in ("middle", "custom spot"):
            check(name + ": stays centred up/down", abs((v0 + v1) / 2 - (y0 + y1) / 2) <= 3, ((y0 + y1) / 2, (v0 + v1) / 2))
    img_a, _ = _draw(AG.resolve(tpl, {}))
    img_b, _ = _draw(AG.resolve(tpl, {"uniform": False, "scale_x": 1.0, "scale_y": 1.0}))
    check("100% / 100% draws exactly like Uniform scale", img_a == img_b)


LONG = [{"s": 0.0, "e": 3.0, "words": [{"t": w, "s": i * 0.4, "e": i * 0.4 + 0.4} for i, w in enumerate(
    "today we will talk about the best free caption tool".split())]}]


def test_size_keeps_lines():
    """A bigger Size used to make the words wrap again: two words a line became one, a tall column."""
    from PySide6.QtGui import QImage, QPainter
    from acs.render import draw_caption
    tid = next(t["id"] for t in templates.TEMPLATES if templates.get(t["id"]).get("mode") in ("word", "line"))
    tpl = dict(templates.get(tid), anim="none")

    def box(opts):
        img = QImage(1080, 1920, QImage.Format_RGBA8888)
        img.fill(0)
        p = QPainter(img)
        r = draw_caption(p, AG.resolve(tpl, opts), LONG[0], 2.9, 1080, 1920)
        p.end()
        return r
    r1 = box({})
    for sc in (0.6, 1.6, 2.4):
        r2 = box({"scale": sc})
        check("Size %d%%: same lines, caption %.1fx as wide and tall (%s)" % (sc * 100, sc, tid),
              abs(r2.width() / r1.width() - sc) < 0.03 and abs(r2.height() / r1.height() - sc) < 0.03,
              (round(r2.width() / r1.width(), 3), round(r2.height() / r1.height(), 3)))
    r3 = box({"uniform": False, "scale_x": 1.8, "scale_y": 1.0})
    check("Scale Width 180%: same lines, only wider", abs(r3.width() / r1.width() - 1.8) < 0.03
          and abs(r3.height() / r1.height() - 1.0) < 0.03, (round(r3.width() / r1.width(), 3), round(r3.height() / r1.height(), 3)))


def test_fast_export_choice():
    from acs import ai_decision_engine as AI
    tpl = templates.get("word_single_yellow")
    plain = AI.can_use_fast_ass_captions(CAPS, AG.resolve(tpl, {}), {}, True)
    sized = AI.can_use_fast_ass_captions(CAPS, AG.resolve(tpl, {"scale": 1.4}), {}, True)
    wide = AI.can_use_fast_ass_captions(CAPS, AG.resolve(tpl, WIDE), {}, True)
    check("fast export: changed Size / stretch drawn like the preview (not libass)", plain and not sized and not wide,
          (plain, sized, wide))


# 3 ---------------------------------------------------------------- player corner drag
def _mouse(kind, pos):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    btn = Qt.NoButton if kind == "move" else Qt.LeftButton
    held = Qt.NoButton if kind == "release" else Qt.LeftButton
    return QMouseEvent(t, QPointF(pos), QPointF(pos), btn, held, Qt.NoModifier)


def test_corner_drag():
    from PySide6.QtCore import QPointF
    from acs.widgets import VideoView
    v = VideoView()
    v.resize(540, 960)
    v.W, v.H = 1080, 1920
    v.has_media = True
    v.caps = CAPS
    v.t = 1.0
    v.st = AG.resolve(templates.get("word_single_yellow"), {})
    v.show()
    v.grab()  # paints once: sets cap_rect
    got = {"scaled": [], "stretched": []}
    v.scaled.connect(lambda s: got["scaled"].append(s))
    v.stretched.connect(lambda a, b: got["stretched"].append((a, b)))
    box = v._cap_screen_box()
    check("caption box is drawn in the player", box is not None)
    if box is None:
        return
    c = box.center()
    br = box.bottomRight()

    # Uniform scale on: a corner drag changes Size only
    v.mousePressEvent(_mouse("press", br))
    v.mouseMoveEvent(_mouse("move", QPointF(c.x() + (br.x() - c.x()) * 1.5, c.y() + (br.y() - c.y()) * 1.5)))
    v.mouseReleaseEvent(_mouse("release", br))
    check("uniform on: corner drag scales evenly", got["scaled"] and not got["stretched"]
          and abs(got["scaled"][-1] - 1.5) < 0.05, got)

    # Uniform scale off: width and height follow the mouse apart
    got["scaled"].clear()
    v.cap_uniform = False
    v.cap_stretch = (1.0, 1.0)
    v.grab()
    v.mousePressEvent(_mouse("press", br))
    v.mouseMoveEvent(_mouse("move", QPointF(c.x() + (br.x() - c.x()) * 2.0, br.y())))
    v.mouseReleaseEvent(_mouse("release", br))
    last = got["stretched"][-1] if got["stretched"] else None
    check("uniform off: dragging sideways stretches width only",
          last is not None and abs(last[0] - 2.0) < 0.08 and abs(last[1] - 1.0) < 0.03 and not got["scaled"], last)
    v.close()


# 4 ---------------------------------------------------------------- Details panel
def test_panel():
    # both layouts: the Standard layout (acs/ui_simple.py, what the app opens with) moves the Style tab's rows
    # into sections, and Uniform scale must still show / hide Scale Width and Height there
    for standard in (False, True):
        _panel(standard)


def _panel(standard):
    from PySide6.QtWidgets import QApplication
    import acs.ui as U
    tag = "standard layout: " if standard else "classic layout: "
    saved = []
    with mock.patch.object(U, "save_settings", lambda s: saved.append(dict(s.get("opts") or {}))), \
            mock.patch.object(U.MainWindow, "autosave", lambda *a, **k: None):
        try:
            w = U.MainWindow({})  # fresh settings; nothing is saved to the real ones
            if standard:
                from acs import ui_simple
                ui_simple.apply(w)
        except Exception as e:  # the window needs more than this machine has: report, don't hide it
            check(tag + "main window opens", False, repr(e))
            return
        w.show()
        tabs = w.details_tabs
        for i in range(tabs.count()):
            if tabs.widget(i).isAncestorOf(w.uni_in):
                tabs.setCurrentIndex(i)
        QApplication.processEvents()

        def seen(x):
            return x.isVisibleTo(tabs)

        def rows_shown():
            out = [seen(w._sx_lbl), seen(w.sx_in), seen(w._sy_lbl), seen(w.sy_in)]
            if standard:  # the number boxes beside the sliders
                out += [seen(w._style_value_boxes["sx_in"]), seen(w._style_value_boxes["sy_in"])]
            return out
        w.reset_style()
        QApplication.processEvents()
        check(tag + "starts with Uniform scale on, width/height rows hidden",
              w.uni_in.isChecked() and seen(w.uni_in) and not any(rows_shown()), rows_shown())
        w.uni_in.setChecked(False)
        check(tag + "off: Scale Width / Scale Height shown with their names", all(rows_shown()), rows_shown())
        w.sx_in.setValue(150)
        w.sy_in.setValue(80)
        st = w.style()
        check(tag + "off: style gets the stretch", (st["scale_x"], st["scale_y"]) == (1.5, 0.8),
              (st["scale_x"], st["scale_y"]))
        check(tag + "off: saved in the options", saved and saved[-1].get("uniform") is False
              and saved[-1].get("scale_x") == 1.5 and saved[-1].get("scale_y") == 0.8, saved[-1:])
        check(tag + "player knows: corners stretch", w.view.cap_uniform is False and w.view.cap_stretch == (1.5, 0.8),
              (w.view.cap_uniform, w.view.cap_stretch))
        if standard:
            w._style_value_boxes["sx_in"].setValue(175)
            check(tag + "typing in the number box sets the width", w.style()["scale_x"] == 1.75, w.style()["scale_x"])
        w._caption_stretched(1.2, 1.4)
        check(tag + "corner drag moves the sliders", (w.sx_in.value(), w.sy_in.value()) == (120, 140),
              (w.sx_in.value(), w.sy_in.value()))
        w._sync_style_panel()  # e.g. project reopened
        check(tag + "reopen keeps it off with its values", not w.uni_in.isChecked() and w.sx_in.value() == 120
              and all(rows_shown()))
        w.uni_in.setChecked(True)
        st = w.style()
        check(tag + "on again: normal shape, rows hidden", (st["scale_x"], st["scale_y"]) == (1.0, 1.0)
              and not any(rows_shown()) and "uniform" not in w.opts, (st["scale_x"], st["scale_y"], rows_shown()))
        w.uni_in.setChecked(False)
        w.sx_in.setValue(200)
        w.reset_style()
        check(tag + "Reset turns Uniform scale back on", w.uni_in.isChecked() and "scale_x" not in w.opts
              and not any(rows_shown()))
        w._exiting_app = True
        w.close()


def _guard(limit=240):
    """Never hang: a box that waits for a click (e.g. something in this PC's own MrCaptions settings) is closed
    and named, and after `limit` seconds the test stops with the step it was on."""
    import threading
    state = {"step": "start"}

    def give_up():
        print("FAIL timed out after %d s in step: %s" % (limit, state["step"]), flush=True)
        os._exit(1)
    t = threading.Timer(limit, give_up)
    t.daemon = True
    t.start()
    if HAVE_QT:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        def close_modal():
            m = QApplication.activeModalWidget()
            if m is not None:
                print("note: closed a box that waited for a click: %s %r" % (
                    type(m).__name__, (m.windowTitle() or "")[:60]), flush=True)
                m.reject() if hasattr(m, "reject") else m.close()
        wd = QTimer()
        wd.timeout.connect(close_modal)
        wd.start(500)
        state["wd"] = wd
    return state


if __name__ == "__main__":
    test_ass()
    test_fast_export_choice()
    if HAVE_QT:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        g = _guard()
        for fn in (test_draw, test_size_keeps_lines, test_corner_drag) + (
                (test_panel,) if "--no-window" not in sys.argv else ()):
            g["step"] = fn.__name__
            print("... %s" % fn.__name__, flush=True)
            fn()
    else:
        print("SKIP Qt drawing, player and panel checks (no PySide6)")
    print("ALL OK" if ok else "SOME FAILED")
    sys.stdout.flush()
    os._exit(0 if ok else 1)
