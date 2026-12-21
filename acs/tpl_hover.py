"""Plays an animated caption template in the template grid while the mouse is over it (the still card comes back
when the mouse leaves), so users see the motion before they apply it."""
from PySide6.QtCore import QObject, QEvent, QTimer, Qt
from PySide6.QtGui import QIcon

from . import templates
from .widgets import template_thumb

FPS = 30


def sample_length(tpl):
    """Length of the sample caption the thumbnail draws (words 0.5 s apart, one second at the end)."""
    n = max(1, len((tpl.get("sample") or ("Caption FX" if str(tpl.get("id", "")).startswith("fx_")
                                          else "The quick brown fox")).split()))
    return n * 0.5 + 1.0


def moves(tpl):
    return "Animated" in (tpl.get("cats") or ())


class TemplateHover(QObject):
    """grid: the template QListWidget (items carry the template id in Qt.UserRole).
    still(item) -> the item's normal icon; opts() -> the font options the grid draws with; is_fav(tid) -> star."""

    def __init__(self, grid, still, opts, is_fav=lambda tid: False):
        super().__init__(grid)
        self.grid, self.still, self.opts, self.is_fav = grid, still, opts, is_fav
        self._hot = None
        self._t = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(int(1000 / FPS))
        self._timer.timeout.connect(self._step)
        grid.setMouseTracking(True)
        grid.itemEntered.connect(self._enter)
        grid.viewport().installEventFilter(self)

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Leave, QEvent.Hide):
            self.stop()
        return False

    def _enter(self, it):
        if it is self._hot:
            return
        self.stop()
        tpl = templates.get(it.data(Qt.UserRole))
        if not moves(tpl):
            return
        self._hot, self._t = it, 0.0
        self._timer.start()

    def stop(self):
        self._timer.stop()
        it, self._hot = self._hot, None
        if it is not None:
            try:
                it.setIcon(self.still(it))
            except RuntimeError:  # the grid was refilled
                pass

    def _step(self):
        it = self._hot
        if it is None or not self.grid.isVisible():
            self.stop()
            return
        try:
            tpl = templates.get(it.data(Qt.UserRole))
        except RuntimeError:
            self._hot = None
            self._timer.stop()
            return
        ln = sample_length(tpl)
        self._t += 1.0 / FPS
        if self._t >= ln + 0.35:  # short pause on the empty card, then again
            self._t = 0.0
        sz = self.grid.iconSize()
        pm = template_thumb(tpl, self.opts(), w=sz.width(), h=sz.height(), fav=self.is_fav(tpl["id"]),
                            dpr=self.grid.devicePixelRatioF(), at=min(self._t, ln - 0.001))
        it.setIcon(QIcon(pm))
