"""Shared Library UI Design System used across Transitions, Effects, Audio, Sounds, Texts, and Tickers."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from .design_system import (
    ACCENT_GREEN,
    ACCENT_GREEN_DARK,
    BG_INPUT,
    BORDER,
    TEXT_SECONDARY,
    elide_text,
    fav_btn_css,
    icon_btn_css,
    sidebar_css,
    sort_combo_css,
)
from .usage_tracker import SORT_OPTIONS

LIB_SIZES = {
    "sm": (QSize(92, 52), QSize(106, 82)),
    "md": (QSize(116, 65), QSize(130, 96)),
    "lg": (QSize(144, 81), QSize(158, 112)),
}

SIDEBAR_SS = sidebar_css()
FAV_BTN_SS = fav_btn_css()
SIZE_BTN_SS = (
    f"QPushButton{{background:{BG_INPUT};color:{TEXT_SECONDARY};border:1px solid {BORDER};border-radius:5px;font-size:11px;font-weight:700;}}"
    f"QPushButton:checked{{background:{ACCENT_GREEN};color:{ACCENT_GREEN_DARK};border-color:{ACCENT_GREEN};}}"
)


class LibraryCardDelegate(QStyledItemDelegate):
    """Unified dark rounded card delegate with play badge, favorite star, hover glow, and green selected check."""
    def paint(self, p, opt, idx):
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        r = QRectF(opt.rect).adjusted(3, 3, -3, -3)
        sel = bool(opt.state & QStyle.State_Selected)
        hov = bool(opt.state & QStyle.State_MouseOver)
        from .design_system import paint_card_frame
        paint_card_frame(p, r, sel, hov)

        th = r.height() - 24.0
        tr_rect = QRectF(r.x() + 4, r.y() + 4, r.width() - 8, max(24.0, th))
        ic = idx.data(Qt.DecorationRole)
        if isinstance(ic, QIcon) and not ic.isNull():
            clip = QPainterPath()
            clip.addRoundedRect(tr_rect, 6.0, 6.0)
            p.save()
            p.setClipPath(clip)
            pm = ic.pixmap(tr_rect.size().toSize())
            p.drawPixmap(tr_rect.toRect(), pm)
            p.restore()

        # Optional duration badge (bottom-right of thumbnail)
        dur_txt = str(idx.data(Qt.UserRole + 3) or "")
        if dur_txt:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 165))
            bw = max(28.0, len(dur_txt) * 6.2 + 8.0)
            br = QRectF(tr_rect.right() - bw - 3, tr_rect.bottom() - 16, bw, 13)
            p.drawRoundedRect(br, 4.0, 4.0)
            f_d = QFont(opt.font)
            f_d.setPixelSize(9)
            f_d.setBold(True)
            p.setFont(f_d)
            p.setPen(QColor("#e2e8f0"))
            p.drawText(br, Qt.AlignCenter, dur_txt)

        # Small play icon overlay at bottom-center (or left if duration badge present)
        cx = (tr_rect.left() + 14.0) if dur_txt else tr_rect.center().x()
        cy = tr_rect.bottom() - 10.5
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 155))
        p.drawEllipse(QPointF(cx, cy), 8.0, 8.0)
        tri = QPainterPath(QPointF(cx - 2.2, cy - 3.4))
        tri.lineTo(cx + 3.8, cy)
        tri.lineTo(cx - 2.2, cy + 3.4)
        tri.closeSubpath()
        p.setBrush(QColor("#ffffff"))
        p.drawPath(tri)

        # Favorite star badge (top-left)
        if idx.data(Qt.UserRole + 2):
            p.setBrush(QColor(0, 0, 0, 145))
            p.drawEllipse(QPointF(tr_rect.left() + 10, tr_rect.top() + 10), 7.5, 7.5)
            p.setPen(QColor("#facc15"))
            f_st = QFont(opt.font)
            f_st.setPixelSize(10)
            p.setFont(f_st)
            p.drawText(QRectF(tr_rect.left() + 2, tr_rect.top() + 2, 16, 16), Qt.AlignCenter, "★")

        # Selected green checkmark badge (top-right)
        if sel:
            bx, by = tr_rect.right() - 10, tr_rect.top() + 10
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#3BA166"))
            p.drawEllipse(QPointF(bx, by), 8.0, 8.0)
            chk = QPainterPath(QPointF(bx - 3.5, by + 0.5))
            chk.lineTo(bx - 1.0, by + 3.0)
            chk.lineTo(bx + 3.8, by - 2.8)
            p.setPen(QPen(QColor("#052e16"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(chk)

        # Label below thumbnail
        nm = str(idx.data(Qt.DisplayRole) or "")
        f = QFont(opt.font)
        f.setPixelSize(11)
        f.setBold(sel)
        p.setFont(f)
        p.setPen(QColor("#f8fafc" if (sel or hov) else "#cbd5e1"))
        p.drawText(QRectF(r.x() + 4, tr_rect.bottom() + 2, r.width() - 8, 18), Qt.AlignCenter, elide_text(f, nm, r.width() - 10))
        p.restore()


class LibraryWorkspace(QWidget):
    """Reusable 2-column library workspace: left category sidebar + center gallery under the shared
    LibraryHeader. The sidebar is the ONLY category navigation (no duplicate chip row)."""
    category_changed = Signal(str)
    search_changed = Signal(str)
    fav_only_changed = Signal(bool)
    grid_size_changed = Signal(str)
    sort_changed = Signal(str)
    reset_usage_requested = Signal()

    def __init__(self, title: str, subtitle: str, categories: list[tuple[str, str]],
                 chip_cats: list[tuple[str, str]] | None = None,
                 search_ph: str = "Search...", grid_sz: str = "md", parent=None):
        super().__init__(parent)
        from .design_system import SIDEBAR_W, LibraryHeader
        hl = QHBoxLayout(self)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(10)

        self.sidebar = QListWidget()
        self.sidebar.setFixedWidth(SIDEBAR_W)
        self.sidebar.setStyleSheet(SIDEBAR_SS)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sidebar.setTextElideMode(Qt.ElideRight)
        self._side_keys = [k for k, _ in categories]
        for k, lbl in categories:
            it = QListWidgetItem(lbl)
            it.setData(Qt.UserRole, k)
            it.setToolTip(lbl.strip())
            self.sidebar.addItem(it)
        hl.addWidget(self.sidebar)

        center = QWidget()
        center.setMinimumWidth(0)
        self.center_layout = QVBoxLayout(center)
        self.center_layout.setContentsMargins(2, 2, 2, 2)
        self.center_layout.setSpacing(8)

        self.header = LibraryHeader(title, subtitle, search_ph=search_ph, grid_sz=grid_sz)
        self.center_layout.addWidget(self.header)
        # public handles kept for every section that already uses them
        self.title_lbl = self.header.title_lbl
        self.sub_lbl = self.header.sub_lbl
        self.search_in = self.header.search_in
        self.fav_btn = self.header.fav_btn
        self.sort_box = self.header.sort_box
        self.reset_usage_btn = self.header.reset_usage_btn
        self.size_group = self.header.size_group

        # Chips that only repeat sidebar categories are dropped (duplicate navigation). A chip that is a
        # genuinely independent filter (not a sidebar category) becomes one compact "Filter" combo.
        extra = [(cid, n) for cid, n in (chip_cats or []) if cid != "all" and cid not in self._side_keys]
        self.filter_box = None
        if extra:
            self.filter_box = QComboBox()
            self.filter_box.addItem("All", "all")
            for cid, n in extra:
                self.filter_box.addItem(n, cid)
            self.filter_box.setSizeAdjustPolicy(QComboBox.AdjustToContents)
            self.filter_box.currentIndexChanged.connect(lambda _i: self.select_category(self.filter_box.currentData() or "all"))
            self.header.add_tool(self.filter_box)

        self.hover_lbl = QLabel("")
        self.hover_lbl.setObjectName("hint")
        self.hover_lbl.setFixedHeight(18)
        self.center_layout.addWidget(self.hover_lbl)

        self.sidebar.currentRowChanged.connect(
            lambda r: self.select_category(self._side_keys[r]) if 0 <= r < len(self._side_keys) else None
        )
        self.header.search_changed.connect(self.search_changed.emit)
        self.header.fav_toggled.connect(self.fav_only_changed.emit)
        self.header.sort_changed.connect(self.sort_changed.emit)
        self.header.reset_usage_requested.connect(self.reset_usage_requested.emit)
        self.header.grid_size_changed.connect(self.grid_size_changed.emit)
        hl.addWidget(center, 1)

    def add_action(self, w: QWidget):
        return self.header.add_action(w)

    def add_tool(self, w: QWidget):
        return self.header.add_tool(w)

    def set_gallery(self, widget: QWidget):
        self.center_layout.addWidget(widget, 1)

    def add_footer(self, widget_or_layout):
        if isinstance(widget_or_layout, QWidget):
            self.center_layout.addWidget(widget_or_layout)
        else:
            self.center_layout.addLayout(widget_or_layout)

    def select_category(self, cat_id: str):
        if cat_id in self._side_keys:
            self.sidebar.blockSignals(True)
            self.sidebar.setCurrentRow(self._side_keys.index(cat_id))
            self.sidebar.blockSignals(False)
        self.category_changed.emit(cat_id)
