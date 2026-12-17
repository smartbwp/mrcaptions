"""Small notification cards in the bottom-right corner of the window (stacked, newest at the bottom).

notify(win, title, text, kind)        a plain notice: done / failed / info; also a Windows notification when
                                       MrCaptions is not the window in front.
missing(win, title, text, start, ...)  something the feature needs is not on this PC (a model, a voice pack...):
                                       a Download button; the card then shows the download's progress and runs
                                       the feature when it is done.
"""
from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QProgressBar,
                               QPushButton, QSizePolicy, QSystemTrayIcon, QVBoxLayout)

COLORS = {"info": "#4F8CC9", "ok": "#3EA76A", "warn": "#D4A33B", "error": "#D25C5C", "missing": "#D4A33B"}
ICONS = {"info": "ℹ", "ok": "✔", "warn": "⚠", "error": "✖", "missing": "⬇"}
CSS = """
QFrame#ntoast { background: #141821; border: 1px solid #263244; border-radius: 10px; }
QLabel#ntitle { color: #F8FAFC; font-weight: 700; font-size: 13px; background: transparent; }
QLabel#ntext { color: #A7B3C4; font-size: 11.5px; background: transparent; }
QLabel#nicon { font-size: 16px; font-weight: 700; background: transparent; }
QPushButton#nx { background: transparent; border: none; color: #64748B; font-size: 13px; padding: 0 4px; }
QPushButton#nx:hover { color: #F8FAFC; }
QProgressBar { background: #0E1218; border: 1px solid #263244; border-radius: 4px; height: 8px; text-align: center;
               font-size: 9px; color: transparent; }
QProgressBar::chunk { background: #3EA76A; border-radius: 3px; }
"""


def _toasts(win):
    lst = getattr(win, "_ntoasts", None)
    if lst is None:
        lst = win._ntoasts = []
    return lst


def _restack(win):
    y = win.height() - 42
    for t in reversed([t for t in _toasts(win) if t.isVisible()]):
        y -= t.height()
        spot = QPoint(max(12, win.width() - t.width() - 18), max(12, y))
        an = getattr(t, "anim", None)
        if an is not None and an.state() == QPropertyAnimation.Running:
            an.setEndValue(spot)  # still sliding in: slide to its new place
        else:
            t.move(spot)
        t.raise_()
        y -= 10


class Toast(QFrame):
    def __init__(self, win, title, text="", kind="info", actions=(), timeout=7000, key=None):
        super().__init__(win)
        self.win, self.key, self.kind = win, key, kind
        self.setObjectName("ntoast")
        self.setStyleSheet(CSS + "QFrame#ntoast { border-left: 3px solid %s; }" % COLORS.get(kind, "#4F8CC9"))
        sh = QGraphicsDropShadowEffect(self)
        sh.setBlurRadius(26)
        sh.setOffset(0, 6)
        sh.setColor(Qt.black)
        self.setGraphicsEffect(sh)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 8, 10)
        lay.setSpacing(10)
        self.icon = QLabel(ICONS.get(kind, "ℹ"))
        self.icon.setObjectName("nicon")
        self.icon.setStyleSheet("color:%s" % COLORS.get(kind, "#4F8CC9"))
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        tv = QVBoxLayout()
        tv.setSpacing(4)
        self.title = QLabel(title)
        self.title.setObjectName("ntitle")
        self.title.setWordWrap(True)
        tv.addWidget(self.title)
        self.text = QLabel(text)
        self.text.setObjectName("ntext")
        self.text.setWordWrap(True)
        self.text.setVisible(bool(text))
        tv.addWidget(self.text)
        for lb in (self.title, self.text):  # take the card's whole width (wrapped labels shrink otherwise)
            lb.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFixedHeight(8)
        self.bar.hide()
        tv.addWidget(self.bar)
        self.btns = QHBoxLayout()
        self.btns.setSpacing(8)
        tv.addLayout(self.btns)
        lay.addLayout(tv, 1)
        x = QPushButton("✕")
        x.setObjectName("nx")
        x.setToolTip("Close")
        x.clicked.connect(self.close_toast)
        lay.addWidget(x, 0, Qt.AlignTop)
        self.set_actions(actions)
        self.setFixedWidth(min(400, max(330, win.width() // 3)))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.close_toast)
        self.set_timeout(timeout)
        self.anim = None
        _toasts(win).append(self)
        self._fit()
        self.show()
        _restack(win)
        end = self.pos()
        self.move(end.x(), end.y() + 24)
        self.anim = QPropertyAnimation(self, b"pos", self)
        self.anim.setDuration(300)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.setStartValue(self.pos())
        self.anim.setEndValue(QPoint(end))
        self.anim.start()

    def _fit(self):
        """Height for the wrapped text at this width (adjustSize alone cuts wrapped lines off)."""
        lay = self.layout()
        lay.activate()
        self.setFixedHeight(max(lay.totalHeightForWidth(self.width()), lay.totalMinimumSize().height()))

    def set_timeout(self, ms):
        self._timer.stop()
        if ms:
            self._timer.start(int(ms))

    def set_actions(self, actions):
        while self.btns.count():
            it = self.btns.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for i, a in enumerate(actions or ()):
            label, fn = a[0], a[1]
            b = QPushButton(label)
            b.setMinimumHeight(28)
            if i == 0:
                b.setObjectName("accent")
            b.clicked.connect(lambda _=False, f=fn: f(self))
            self.btns.addWidget(b)
        if actions:
            self.btns.addStretch(1)

    def update_toast(self, title=None, text=None, kind=None, progress=None, actions=None, timeout=None):
        if title is not None:
            self.title.setText(title)
        if text is not None:
            self.text.setText(text)
            self.text.setVisible(bool(text))
        if kind is not None:
            self.kind = kind
            c = COLORS.get(kind, "#4F8CC9")
            self.setStyleSheet(CSS + "QFrame#ntoast { border-left: 3px solid %s; }" % c)
            self.icon.setText(ICONS.get(kind, "ℹ"))
            self.icon.setStyleSheet("color:%s" % c)
        if progress is not None:
            self.bar.setVisible(progress >= 0)
            if progress > 1:  # busy: no percent known
                self.bar.setRange(0, 0)
            elif progress >= 0:
                self.bar.setRange(0, 1000)
                self.bar.setValue(int(progress * 1000))
        if actions is not None:
            self.set_actions(actions)
        if timeout is not None:
            self.set_timeout(timeout)
        self._fit()
        _restack(self.win)

    def close_toast(self, *_a):
        lst = _toasts(self.win)
        if self in lst:
            lst.remove(self)
        self.hide()
        self.deleteLater()
        _restack(self.win)


def _tray(win, title, text, kind):
    """A Windows notification too, when the user is in another window (a long export or download finished)."""
    try:
        if win.isActiveWindow() or not QSystemTrayIcon.isSystemTrayAvailable() or kind not in ("ok", "error"):
            return
        tray = getattr(win, "_ntray", None)
        if tray is None:
            tray = win._ntray = QSystemTrayIcon(win.windowIcon(), win)
            tray.activated.connect(lambda _r: (win.showNormal(), win.activateWindow()))
            tray.messageClicked.connect(lambda: (win.showNormal(), win.activateWindow()))
        tray.show()
        icon = QSystemTrayIcon.Information if kind == "ok" else QSystemTrayIcon.Critical
        tray.showMessage(title, text[:200], icon, 6000)
    except Exception:
        pass


def notify(win, title, text="", kind="info", actions=(), timeout=None, key=None, tray=True):
    """Show a card; a card with the same key is replaced (no pile of the same message)."""
    win = win.window() if win is not None else None
    if win is None or QApplication.instance() is None:
        return None
    if key:
        for t in list(_toasts(win)):
            if t.key == key:
                t.close_toast()
    if timeout is None:
        timeout = 0 if actions or kind == "error" else (5000 if kind == "ok" else 7000)
    t = Toast(win, title, text, kind, actions, timeout, key)
    if tray:
        _tray(win, title, text, kind)
    return t


def missing(win, title, text, start, size_text="", then=None, key=None):
    """Something the feature needs is missing. start(toast, done, failed) begins the download and reports with
    toast.update_toast(progress=..., text=...); done() / failed(msg) end it. then() runs the feature afterwards."""
    def go(t):
        t.update_toast(title=title.replace("missing", "downloading").replace("not installed", "downloading"),
                       text="Starting download...", kind="info", progress=0.0, actions=[], timeout=0)

        def done(*_a):
            t.update_toast(title="Download complete",
                           text="Installed and ready." + (" Starting now..." if then is not None else ""),
                           kind="ok", progress=-1, actions=[], timeout=5000)
            _tray(win.window(), "Download complete", title, "ok")
            if then is not None:
                QTimer.singleShot(200, then)

        def failed(msg):
            t.update_toast(title="Download failed", text=(str(msg) or "Check your internet connection.")[:240],
                           kind="error", progress=-1, actions=[("Try again", go), ("Close", lambda tt: tt.close_toast())],
                           timeout=0)
        try:
            start(t, done, failed)
        except Exception as e:
            failed(str(e))
    btn = "Download" + (" %s" % size_text if size_text else "")
    return notify(win, title, text, "missing", [(btn, go), ("Not now", lambda t: t.close_toast())], timeout=0,
                  key=key or title)
