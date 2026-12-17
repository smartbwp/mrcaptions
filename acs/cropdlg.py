"""Crop / resize: an interactive crop box on a frame of the clip, with aspect presets (free, 16:9, 9:16, 1:1 ...).
The box is kept as fractions of the source picture [x, y, w, h] in the clip's "crop" (sequence.src_tf / tf_image)."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .i18n import tr

PRESETS = [("free", None), ("16:9", 16 / 9), ("9:16", 9 / 16), ("1:1", 1.0), ("4:5", 4 / 5), ("4:3", 4 / 3),
           ("3:4", 3 / 4), ("21:9", 21 / 9)]


def fit_ratio(box, ratio, iw, ih):
    """The largest box of that picture ratio (w/h in pixels) inside / around the given box's centre."""
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    k = ratio * ih / iw  # w_frac / h_frac for that pixel ratio
    nw, nh = w, w / k
    if nh > h:
        nh, nw = h, h * k
    if nw > 1.0:
        nw, nh = 1.0, 1.0 / k
    if nh > 1.0:
        nh, nw = 1.0, k
    nx = min(max(0.0, cx - nw / 2), 1.0 - nw)
    ny = min(max(0.0, cy - nh / 2), 1.0 - nh)
    return [round(nx, 5), round(ny, 5), round(nw, 5), round(nh, 5)]


class CropView(QWidget):
    changed = Signal()
    H = 9  # handle size

    def __init__(self, img, box, parent=None):
        super().__init__(parent)
        self.img = img
        self.box = list(box)
        self.ratio = None
        self.sw, self.sh = img.width(), img.height()
        self.drag = None
        self.setMinimumSize(560, 340)
        self.setMouseTracking(True)

    def pic_rect(self):
        r = self.rect().adjusted(10, 10, -10, -10)
        iw, ih = max(1, self.img.width()), max(1, self.img.height())
        k = min(r.width() / iw, r.height() / ih)
        return QRectF(r.x() + (r.width() - iw * k) / 2, r.y() + (r.height() - ih * k) / 2, iw * k, ih * k)

    def box_rect(self):
        pr = self.pic_rect()
        x, y, w, h = self.box
        return QRectF(pr.left() + x * pr.width(), pr.top() + y * pr.height(), w * pr.width(), h * pr.height())

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#141414"))
        pr = self.pic_rect()
        p.drawImage(pr, self.img)
        br = self.box_rect()
        dark = QColor(0, 0, 0, 150)
        p.fillRect(QRectF(pr.left(), pr.top(), pr.width(), br.top() - pr.top()), dark)
        p.fillRect(QRectF(pr.left(), br.bottom(), pr.width(), pr.bottom() - br.bottom()), dark)
        p.fillRect(QRectF(pr.left(), br.top(), br.left() - pr.left(), br.height()), dark)
        p.fillRect(QRectF(br.right(), br.top(), pr.right() - br.right(), br.height()), dark)
        p.setPen(QPen(QColor(255, 255, 255, 70), 1))
        for k in (1, 2):  # rule of thirds
            p.drawLine(QPointF(br.left() + br.width() * k / 3, br.top()), QPointF(br.left() + br.width() * k / 3, br.bottom()))
            p.drawLine(QPointF(br.left(), br.top() + br.height() * k / 3), QPointF(br.right(), br.top() + br.height() * k / 3))
        p.setPen(QPen(QColor("#00E5FF"), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(br)
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(QColor("#111"), 1))
        for _n, c in self._handles():
            p.drawRect(QRectF(c.x() - self.H / 2, c.y() - self.H / 2, self.H, self.H))
        pw = int(round(self.box[2] * self.sw))
        if pw:
            ph = int(round(self.box[3] * self.sh))
            p.setPen(QColor("#ffffff"))
            p.drawText(QRectF(br.left() + 6, br.top() + 4, 200, 16), Qt.AlignLeft, "%d \u00d7 %d" % (pw, ph))

    def _handles(self):
        br = self.box_rect()
        return [("tl", br.topLeft()), ("tr", br.topRight()), ("bl", br.bottomLeft()), ("br", br.bottomRight()),
                ("t", QPointF(br.center().x(), br.top())), ("b", QPointF(br.center().x(), br.bottom())),
                ("l", QPointF(br.left(), br.center().y())), ("r", QPointF(br.right(), br.center().y()))]

    def _hit(self, pos):
        for n, c in self._handles():
            if abs(pos.x() - c.x()) <= self.H and abs(pos.y() - c.y()) <= self.H:
                return n
        return "m" if self.box_rect().contains(pos) else None

    def mousePressEvent(self, e):
        h = self._hit(e.position())
        if h and e.button() == Qt.LeftButton:
            self.drag = (h, e.position(), list(self.box))

    def mouseMoveEvent(self, e):
        pos = e.position()
        if not self.drag:
            h = self._hit(pos)
            self.setCursor({"tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor, "tr": Qt.SizeBDiagCursor,
                            "bl": Qt.SizeBDiagCursor, "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor,
                            "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor, "m": Qt.SizeAllCursor}.get(h, Qt.ArrowCursor))
            return
        h, p0, b0 = self.drag
        pr = self.pic_rect()
        dx, dy = (pos.x() - p0.x()) / pr.width(), (pos.y() - p0.y()) / pr.height()
        x, y, w, hh = b0
        if h == "m":
            x = min(max(0.0, x + dx), 1.0 - w)
            y = min(max(0.0, y + dy), 1.0 - hh)
        else:
            x0, y0, x1, y1 = x, y, x + w, y + hh
            if "l" in h:
                x0 = min(max(0.0, x0 + dx), x1 - 0.05)
            if "r" in h:
                x1 = max(min(1.0, x1 + dx), x0 + 0.05)
            if "t" in h:
                y0 = min(max(0.0, y0 + dy), y1 - 0.05)
            if "b" in h:
                y1 = max(min(1.0, y1 + dy), y0 + 0.05)
            x, y, w, hh = x0, y0, x1 - x0, y1 - y0
            if self.ratio:  # keep the picked shape
                b = fit_ratio([x, y, w, hh], self.ratio, self.sw,
                              self.sh)
                x, y, w, hh = b
        self.box = [round(x, 5), round(y, 5), round(w, 5), round(hh, 5)]
        self.changed.emit()
        self.update()

    def mouseReleaseEvent(self, e):
        self.drag = None


class CropDialog(QDialog):
    """Crop / resize the selected clip. self.result = [x, y, w, h] (None = no crop) after Accept."""

    def __init__(self, parent, img, box=None, src_w=0, src_h=0, rotated=False):
        super().__init__(parent)
        self.setWindowTitle(tr("crop"))
        self.rotated = rotated
        self.view = CropView(img, box or [0.0, 0.0, 1.0, 1.0], self)
        self.view.sw, self.view.sh = src_w or img.width(), src_h or img.height()
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("crop_ratio")))
        self.btns = {}
        for name, ratio in PRESETS:
            b = QPushButton(tr("crop_free") if name == "free" else name)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, n=name, r=ratio: self.set_ratio(n, r))
            row.addWidget(b)
            self.btns[name] = b
        row.addStretch(1)
        v.addLayout(row)
        v.addWidget(self.view, 1)
        hint = QLabel(tr("crop_tip"))
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        foot = QHBoxLayout()
        rs = QPushButton(tr("reset_short"))
        rs.clicked.connect(self.reset)
        ok = QPushButton(tr("ok"))
        ok.setObjectName("accent")
        ok.clicked.connect(self.accept)
        cancel = QPushButton(tr("cancel"))
        cancel.clicked.connect(self.reject)
        foot.addWidget(rs)
        foot.addStretch(1)
        foot.addWidget(cancel)
        foot.addWidget(ok)
        v.addLayout(foot)
        self.btns["free"].setChecked(True)
        self.resize(820, 560)

    def set_ratio(self, name, ratio):
        for n, b in self.btns.items():
            b.setChecked(n == name)
        if ratio and self.rotated:  # the picture is turned 90\u00b0 after the crop: the box is the other way round
            ratio = 1.0 / ratio
        self.view.ratio = ratio
        if ratio:
            img = self.view.img
            self.view.box = fit_ratio([0.0, 0.0, 1.0, 1.0], ratio, self.view.sw, self.view.sh)
        self.view.update()

    def reset(self):
        self.set_ratio("free", None)
        self.view.box = [0.0, 0.0, 1.0, 1.0]
        self.view.update()

    @property
    def result(self):
        b = self.view.box
        return None if b[2] >= 0.999 and b[3] >= 0.999 else b
