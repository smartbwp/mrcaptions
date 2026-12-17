"""Keyframe graph editor (Alt+K): the selected clip's keyframes of one property drawn as a curve over the clip's
time. Drag a key to change its time and value, pick how it goes to the next key (linear / ease in / ease out /
ease in-out / custom cubic bezier) and drag the two bezier handles of a custom curve."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

from . import motion as M
from . import sequence as Q
from .i18n import tr

# prop: (i18n key, shown factor, suffix, default range)
PROPS = {"x": ("pos_x", 100, " %", (-1.0, 1.0)), "y": ("pos_y", 100, " %", (-1.0, 1.0)),
         "s": ("scale", 100, " %", (0.0, 2.0)), "r": ("rotation", 1, "\u00b0", (-180.0, 180.0)),
         "o": ("opacity", 100, " %", (0.0, 1.0)), "vol": ("volume", 100, " %", (0.0, 2.0))}
EASE_IDS = ["lin", "in", "out", "io", "custom"]


class GraphView(QWidget):
    """The curve: x = the clip's local time, y = the value."""
    about = Signal()     # before a drag changes anything (undo snapshot)
    changed = Signal()   # live while dragging
    picked = Signal()    # the selected key changed

    PAD = 28

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(520, 240)
        self.setMouseTracking(True)
        self.clip, self.prop, self.d, self.lt = None, "x", 1.0, 0.0
        self.sel = None      # index of the selected key (sorted order)
        self.drag = None

    # ---------------------------------------------------------------- data
    def pts(self):
        if self.clip is None:
            return []
        p = (self.clip.get("kf") or {}).get(self.prop) or []
        p.sort(key=lambda q: q[0])
        return p

    def vrange(self):
        lo, hi = PROPS[self.prop][3]
        vals = [q[1] for q in self.pts()]
        if vals:
            lo, hi = min(lo, min(vals)), max(hi, max(vals))
        if hi - lo < 1e-6:
            hi = lo + 1.0
        m = (hi - lo) * 0.08
        return lo - m, hi + m

    def plot(self):
        return QRectF(self.PAD + 22, 10, max(10, self.width() - self.PAD - 34), max(10, self.height() - self.PAD - 14))

    def to_xy(self, t, v):
        r = self.plot()
        lo, hi = self.vrange()
        return QPointF(r.left() + t / max(1e-6, self.d) * r.width(), r.bottom() - (v - lo) / (hi - lo) * r.height())

    def to_tv(self, x, y):
        r = self.plot()
        lo, hi = self.vrange()
        return (max(0.0, min(self.d, (x - r.left()) / r.width() * self.d)),
                lo + (r.bottom() - y) / r.height() * (hi - lo))

    def handles(self):
        """The custom bezier handles of the selected key's segment: [(QPointF, n)] (n = 0 first, 1 second)."""
        pts = self.pts()
        if self.sel is None or self.sel + 1 >= len(pts):
            return []
        a, b = pts[self.sel], pts[self.sel + 1]
        e = a[2] if len(a) > 2 else None
        if not isinstance(e, list):
            return []
        x1, y1, x2, y2 = e
        dt, dv = b[0] - a[0], b[1] - a[1]
        return [(self.to_xy(a[0] + x1 * dt, a[1] + y1 * dv), 0), (self.to_xy(a[0] + x2 * dt, a[1] + y2 * dv), 1)]

    # ---------------------------------------------------------------- paint
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#1b1b1b"))
        r = self.plot()
        p.setPen(QPen(QColor("#333"), 1))
        p.drawRect(r)
        if self.clip is None:
            p.setPen(QColor("#9a9a9a"))
            p.drawText(self.rect(), Qt.AlignCenter, tr("kfg_none"))
            return
        lo, hi = self.vrange()
        fac, suf = PROPS[self.prop][1], PROPS[self.prop][2]
        f = p.font()
        f.setPixelSize(10)
        p.setFont(f)
        for k in range(5):  # value grid
            v = lo + (hi - lo) * k / 4
            y = self.to_xy(0, v).y()
            p.setPen(QPen(QColor("#2a2a2a"), 1))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor("#8a8a8a"))
            txt = Q_db(v) if self.prop == "vol" else "%g%s" % (round(v * fac, 1), suf)
            p.drawText(QRectF(0, y - 7, r.left() - 4, 14), Qt.AlignRight | Qt.AlignVCenter, txt)
        for k in range(6):  # time grid
            t = self.d * k / 5
            x = self.to_xy(t, lo).x()
            p.setPen(QColor("#8a8a8a"))
            p.drawText(QRectF(x - 30, r.bottom() + 2, 60, 12), Qt.AlignCenter, "%.2fs" % t)
        pts = self.pts()
        p.setPen(QPen(QColor("#00E5FF"), 2))
        if pts:
            path = None
            n = max(2, int(r.width() / 3))
            for i in range(n + 1):
                t = self.d * i / n
                q = self.to_xy(t, M.interp(pts, t))
                if path is None:
                    path = QPainterPath(q)
                else:
                    path.lineTo(q)
            p.drawPath(path)
        else:
            v = M.base(self.clip, self.prop, 0.0)
            p.drawLine(self.to_xy(0, v), self.to_xy(self.d, v))
        for q, n in self.handles():  # custom curve handles
            a = self.to_xy(pts[self.sel][0], pts[self.sel][1]) if n == 0 else \
                self.to_xy(pts[self.sel + 1][0], pts[self.sel + 1][1])
            p.setPen(QPen(QColor("#FFD84D"), 1, Qt.DashLine))
            p.drawLine(a, q)
            p.setPen(QPen(QColor("#111"), 1))
            p.setBrush(QColor("#FFD84D"))
            p.drawEllipse(q, 5, 5)
        for i, q in enumerate(pts):
            c = self.to_xy(q[0], q[1])
            p.setPen(QPen(QColor("#ffffff") if i == self.sel else QColor("#111"), 2 if i == self.sel else 1))
            p.setBrush(QColor("#FFD84D"))
            dm = QPainterPath(QPointF(c.x(), c.y() - 6))
            dm.lineTo(c.x() + 6, c.y())
            dm.lineTo(c.x(), c.y() + 6)
            dm.lineTo(c.x() - 6, c.y())
            dm.closeSubpath()
            p.drawPath(dm)
        x = self.to_xy(max(0.0, min(self.d, self.lt)), lo).x()  # playhead
        p.setPen(QPen(QColor("#ffffff"), 1))
        p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))

    # ---------------------------------------------------------------- mouse
    def _hit(self, pos):
        for q, n in self.handles():
            if (q - pos).manhattanLength() <= 9:
                return "h", n
        for i, q in enumerate(self.pts()):
            if (self.to_xy(q[0], q[1]) - pos).manhattanLength() <= 9:
                return "k", i
        return None

    def mousePressEvent(self, e):
        if self.clip is None or e.button() != Qt.LeftButton:
            return
        h = self._hit(e.position())
        if h is None:
            return
        if h[0] == "k":
            self.sel = h[1]
            self.picked.emit()
        self.drag = dict(h=h, moved=False)
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if not self.drag:
            self.setCursor(Qt.PointingHandCursor if self._hit(pos) else Qt.ArrowCursor)
            return
        d = self.drag
        if not d["moved"]:
            d["moved"] = True
            self.about.emit()
        pts = self.pts()
        t, v = self.to_tv(pos.x(), pos.y())
        if d["h"][0] == "k":
            i = d["h"][1]
            lo = pts[i - 1][0] + 0.01 if i > 0 else 0.0
            hi = pts[i + 1][0] - 0.01 if i + 1 < len(pts) else self.d
            pts[i][0] = round(max(lo, min(hi, t)), 3)
            vlo, vhi = (0.0, 10.0) if self.prop == "vol" else ((0.0, 1.0) if self.prop == "o" else (-1e9, 1e9))
            if self.prop == "s":
                vlo = 0.02
            pts[i][1] = round(max(vlo, min(vhi, v)), 4)
        else:
            a, b = pts[self.sel], pts[self.sel + 1]
            dt, dv = b[0] - a[0], b[1] - a[1]
            fx = max(0.0, min(1.0, (t - a[0]) / max(1e-6, dt)))
            fy = (v - a[1]) / dv if abs(dv) > 1e-9 else (0.0 if d["h"][1] == 0 else 1.0)
            e2 = list(a[2])
            e2[0 if d["h"][1] == 0 else 2] = round(fx, 3)
            e2[1 if d["h"][1] == 0 else 3] = round(max(-1.0, min(2.0, fy)), 3)
            a[2] = e2
        self.changed.emit()
        self.update()

    def mouseReleaseEvent(self, e):
        self.drag = None


def Q_db(v):
    import math
    return "-\u221e dB" if v <= 0.001 else "%+.0f dB" % (20 * math.log10(v))


class KeyframeGraph(QDialog):
    """The editor window (stays open next to the main window; follows the selected clip)."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle(tr("kf_graph"))
        self.setModal(False)
        self.resize(640, 360)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        self.prop = QComboBox()
        self.prop.currentIndexChanged.connect(self._prop_changed)
        self.add = QPushButton("\u25c6 " + tr("kfg_add"))
        self.add.clicked.connect(self._add_key)
        self.rm = QPushButton("\u2715 " + tr("kfg_del"))
        self.rm.clicked.connect(self._del_key)
        self.ease = QComboBox()
        for e in EASE_IDS:
            self.ease.addItem(tr("ease_" + e), e)
        self.ease.currentIndexChanged.connect(self._ease_changed)
        top.addWidget(QLabel(tr("kfg_prop")))
        top.addWidget(self.prop, 1)
        top.addWidget(self.add)
        top.addWidget(self.rm)
        top.addWidget(QLabel(tr("kfg_ease")))
        top.addWidget(self.ease, 1)
        v.addLayout(top)
        self.view = GraphView(self)
        self.view.about.connect(win.push_undo)
        self.view.changed.connect(self._changed)
        self.view.picked.connect(self._sync_ease)
        v.addWidget(self.view, 1)
        self.hint = QLabel(tr("kfg_tip"))
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)
        self._busy = False
        self.set_clip(None)

    # ---------------------------------------------------------------- the clip
    def set_clip(self, c):
        self._busy = True
        try:
            self.view.clip = c
            self.prop.clear()
            if c is not None:
                props = ["x", "y", "s", "r", "o"] if c.get("vt") and c["info"].get("has_video") else []
                if c["info"].get("has_audio", True):
                    props.append("vol")
                for k in props:
                    has = bool((c.get("kf") or {}).get(k))
                    self.prop.addItem(("\u25c6 " if has else "") + tr(PROPS[k][0]), k)
                first = next((i for i in range(self.prop.count()) if (c.get("kf") or {}).get(self.prop.itemData(i))), 0)
                self.prop.setCurrentIndex(first)
                self.view.prop = self.prop.currentData() or "vol"
                self.view.d = max(0.05, Q.dur(c))
            self.view.sel = None
            for w in (self.prop, self.add, self.rm, self.ease):
                w.setEnabled(c is not None and self.prop.count() > 0)
        finally:
            self._busy = False
        self.follow()
        self._sync_ease()

    def follow(self):
        """The playhead line follows the main window's playhead."""
        c = self.view.clip
        if c is not None:
            self.view.lt = self.win._t - self.win.clip_start(c)
        self.view.update()

    def _prop_changed(self, _i):
        if self._busy:
            return
        self.view.prop = self.prop.currentData() or "vol"
        self.view.sel = None
        self._sync_ease()
        self.view.update()

    # ---------------------------------------------------------------- keys
    def _add_key(self):
        c = self.view.clip
        if c is None:
            return
        self.win.push_undo()
        lt = max(0.0, min(Q.dur(c), self.win._t - self.win.clip_start(c)))
        M.toggle_key(c, self.view.prop, lt)
        pts = self.view.pts()
        self.view.sel = next((i for i, q in enumerate(pts) if abs(q[0] - round(lt, 3)) < 0.02), None)
        self._changed()
        self._relabel()
        self._sync_ease()

    def _del_key(self):
        c, i = self.view.clip, self.view.sel
        pts = self.view.pts()
        if c is None or i is None or i >= len(pts):
            return
        self.win.push_undo()
        M.toggle_key(c, self.view.prop, pts[i][0])
        self.view.sel = None
        self._changed()
        self._relabel()
        self._sync_ease()

    def _relabel(self):
        c = self.view.clip
        for i in range(self.prop.count()):
            k = self.prop.itemData(i)
            self.prop.setItemText(i, ("\u25c6 " if (c.get("kf") or {}).get(k) else "") + tr(PROPS[k][0]))

    def _sync_ease(self):
        pts = self.view.pts()
        i = self.view.sel
        ok = i is not None and i + 1 < len(pts)
        self.ease.setEnabled(ok)
        self.rm.setEnabled(i is not None)
        self._busy = True
        try:
            e = (pts[i][2] if len(pts[i]) > 2 else "lin") if ok else "lin"
            self.ease.setCurrentIndex(EASE_IDS.index("custom") if isinstance(e, list) else
                                      max(0, EASE_IDS.index(e) if e in EASE_IDS else 0))
        finally:
            self._busy = False
        self.view.update()

    def _ease_changed(self, _i):
        if self._busy:
            return
        pts = self.view.pts()
        i = self.view.sel
        if i is None or i + 1 >= len(pts):
            return
        self.win.push_undo()
        e = self.ease.currentData()
        q = pts[i]
        val = [0.25, 0.1, 0.25, 1.0] if e == "custom" else e
        if len(q) > 2:
            q[2] = val
        else:
            q.append(val)
        if e == "lin":
            del q[2:]
        self._changed()

    def _changed(self):
        self.view.update()
        self.win.kf_changed()
