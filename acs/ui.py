"""Main window - CapCut-like layout: left = Media / Captions (auto captions + template grid) / Models,
middle = player with live caption preview, right = details, bottom = timeline."""
import copy
import json
import os
import subprocess
import sys
import threading
import time
import traceback

from PySide6.QtCore import QFileSystemWatcher, QObject, QPointF, QRectF, Qt, QTimer, QUrl, Signal, QSize
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QImage, QPainter, QPen, QPixmap, QKeySequence, QShortcut, QDesktopServices
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoFrame, QVideoSink
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QColorDialog, QComboBox,
                               QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QApplication, QPlainTextEdit, QProgressBar, QProgressDialog, QPushButton,
                               QScrollArea, QSizeGrip, QSizePolicy, QSlider, QSpinBox, QSplitter, QStackedWidget, QStyle, QStyledItemDelegate,
                               QTabWidget, QToolButton, QVBoxLayout, QWidget)

from . import captions as C
from . import APP_NAME, AUTHOR, CHANNEL_URL, __version__
from . import updater
from . import tts
from . import projects
from . import overlays as O, audiotools as A, captools as CT
from .home import HomePage
from . import sequence as Q
from .ui_motion import MotionMixin
from .ui_fx import FxMixin
from .ui_workspaces import WorkspacesMixin
from .ui_voice import VoiceFxMixin
from . import engine, media, templates
from .assgen import build_ass
from .i18n import LANGS, lang, tr
from .paths import ASSETS, ROOT, SETTINGS, TEMP, MODELS, PROJECTS
from .render import resolve
from .widgets import BlueOceanFishProgress, MiniPlayer, Timeline, VideoView, fmt_time, template_thumb
from .design_system import FlowLayout, FormGrid, LibraryHeader, elide_text, flow_row, hgroup

MEDIA_FILTER = ("Media (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.flv *.wmv *.mp3 *.wav *.m4a *.aac *.flac *.ogg "
                "*.opus *.wma *.png *.jpg *.jpeg *.webp *.bmp);;All files (*.*)")
RATIOS = [("original", None), ("9:16", (1080, 1920)), ("16:9", (1920, 1080)), ("1:1", (1080, 1080)),
          ("4:5", (1080, 1350))]
UR_FONTS = ["Jameel Noori Nastaleeq", "Noto Nastaliq Urdu", "Noto Naskh Arabic", "Lalezar"]
DEFAULT_UR = "Jameel Noori Nastaleeq"
HI_FONTS = ["Baloo 2", "Noto Sans Devanagari", "Hind"]


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_settings(s):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def fade_in(w, ms=200):
    """Instant, crash-free panel transition (avoids Qt6 QGraphicsOpacityEffect use-after-free 0xc0000005)."""
    if w is None:
        return
    prev = getattr(w, "_fade_anim", None)
    if prev is not None:
        try:
            prev.stop()
        except Exception:
            pass
        w._fade_anim = None
    if w.graphicsEffect() is not None:
        try:
            w.setGraphicsEffect(None)
        except Exception:
            pass


class StockBridge(QObject):
    results = Signal(object)
    thumb = Signal(str, bytes)
    progress = Signal(str, float)
    saved = Signal(str, str)
    failed = Signal(str)
    scan_done = Signal(object)
    auto_progress = Signal(str)
    auto_item = Signal(object)
    auto_done = Signal(object)


class BrollCardDelegate(QStyledItemDelegate):
    """Dark video & image-card renderer for local MY B-ROLL, Pixabay, Pexels, and Google Images."""
    BADGE_COLS = {"user": "#374151", "pixabay": "#2563EB", "pexels": "#328755", "google_images": "#D97706"}
    BADGE_TXT = {"user": "MY B-ROLL", "pixabay": "PIXABAY", "pexels": "PEXELS", "google_images": "GOOGLE IMG"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pm_cache = {}

    def _thumb_pm(self, item):
        tp = item.get("thumb_path") or ""
        if tp and os.path.isfile(tp):
            pm = self._pm_cache.get(tp)
            if pm is None:
                pm = QPixmap(tp)
                if len(self._pm_cache) > 400:
                    self._pm_cache.clear()
                self._pm_cache[tp] = pm
            return pm
        pm = item.get("_pm")
        return pm if isinstance(pm, QPixmap) and not pm.isNull() else None

    def sizeHint(self, option, index):
        lv = self.parent()
        if lv is not None and hasattr(lv, "gridSize"):
            gs = lv.gridSize()
            if gs.width() > 60 and gs.height() > 60:
                return gs
        return QSize(188, 152)

    def paint(self, p, option, index):
        it = index.data(Qt.UserRole)
        if not isinstance(it, dict):
            return
        src = (it.get("source") or "user").lower()
        is_img = (it.get("media_type") == "image") or (src == "google_images")
        r = QRectF(option.rect).adjusted(4, 4, -4, -4)
        sel = bool(option.state & QStyle.State_Selected)
        hov = bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor("#328755") if sel else (QColor("#4B5563") if hov else QColor("#343A40")), 2 if sel else 1))
        p.setBrush(QColor("#242B33") if sel else QColor("#20252B"))
        p.drawRoundedRect(r, 7, 7)

        thumb_h = max(78, int(r.width() * 0.54))
        tr_rect = QRectF(r.left() + 4, r.top() + 4, r.width() - 8, thumb_h)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#121519"))
        p.drawRoundedRect(tr_rect, 5, 5)
        pm = self._thumb_pm(it)
        if pm is not None and not pm.isNull():
            p.save()
            p.setClipRect(tr_rect)
            portrait = (it.get("orientation") == "portrait") or ((it.get("h") or 0) > (it.get("w") or 0))
            if portrait:
                scaled = pm.scaled(int(tr_rect.width()), int(tr_rect.height()), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                px = tr_rect.left() + (tr_rect.width() - scaled.width()) / 2
                py = tr_rect.top() + (tr_rect.height() - scaled.height()) / 2
                p.drawPixmap(QRectF(px, py, scaled.width(), scaled.height()), scaled, QRectF(scaled.rect()))
            else:
                scaled = pm.scaled(int(tr_rect.width()), int(tr_rect.height()), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                sx = max(0, (scaled.width() - int(tr_rect.width())) // 2)
                sy = max(0, (scaled.height() - int(tr_rect.height())) // 2)
                p.drawPixmap(tr_rect, scaled, QRectF(sx, sy, tr_rect.width(), tr_rect.height()))
            p.restore()
        else:
            p.setPen(QColor("#71717A"))
            p.drawText(tr_rect, Qt.AlignCenter, "🖼" if is_img else "🎬")

        # Play icon overlay on hover / selection
        if (hov or sel) and not is_img:
            cx, cy = tr_rect.center().x(), tr_rect.center().y()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 155))
            p.drawEllipse(QRectF(cx - 13, cy - 13, 26, 26))
            p.setBrush(QColor("#F5F5F5"))
            from PySide6.QtGui import QPolygonF
            from PySide6.QtCore import QPointF
            p.drawPolygon(QPolygonF([QPointF(cx - 4, cy - 6), QPointF(cx - 4, cy + 6), QPointF(cx + 7, cy)]))

        # Top-left source badge
        btxt = self.BADGE_TXT.get(src, src.upper())
        bcol = QColor(self.BADGE_COLS.get(src, "#374151"))
        f = p.font()
        f.setPixelSize(9)
        f.setBold(True)
        p.setFont(f)
        bw = p.fontMetrics().horizontalAdvance(btxt) + 10
        br = QRectF(tr_rect.left() + 4, tr_rect.top() + 4, bw, 15)
        p.setPen(Qt.NoPen)
        p.setBrush(bcol)
        p.drawRoundedRect(br, 3, 3)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(br, Qt.AlignCenter, btxt)

        # Top-right resolution + aspect pill
        res_lbl = it.get("res_label") or ""
        w0, h0 = int(it.get("w") or 0), int(it.get("h") or 0)
        ar = "9:16" if h0 > w0 else ("1:1" if w0 and w0 == h0 else ("16:9" if w0 else ""))
        top_r = " · ".join(x for x in (res_lbl, ar) if x)
        if top_r:
            rw = p.fontMetrics().horizontalAdvance(top_r) + 8
            rr = QRectF(tr_rect.right() - rw - 4, tr_rect.top() + 4, rw, 15)
            p.setBrush(QColor(18, 21, 25, 195))
            p.drawRoundedRect(rr, 3, 3)
            p.setPen(QColor("#E4E4E7"))
            p.drawText(rr, Qt.AlignCenter, top_r)
        if it.get("favorite"):
            f_st = QFont(f)
            f_st.setPixelSize(13)
            p.setFont(f_st)
            p.setPen(QColor("#FACC15"))
            p.drawText(QRectF(tr_rect.left() + 4, tr_rect.bottom() - 18, 16, 16), Qt.AlignCenter, "★")
            p.setFont(f)

        # Bottom-right duration pill / IMAGE badge (or download %)
        dl_pct = it.get("_dl")
        if dl_pct is not None:
            dtxt = f"⬇ {int(dl_pct * 100)}%"
        elif is_img:
            dtxt = "IMAGE"
        else:
            d = int(round(it.get("duration") or 0))
            dtxt = f"{d // 60}:{d % 60:02d}"
        dw = p.fontMetrics().horizontalAdvance(dtxt) + 10
        dr = QRectF(tr_rect.right() - dw - 4, tr_rect.bottom() - 18, dw, 15)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#4F46E5") if is_img and dl_pct is None else QColor(18, 21, 25, 200))
        p.drawRoundedRect(dr, 3, 3)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(dr, Qt.AlignCenter, dtxt)

        # Bottom metadata: filename + tags/status
        f_nm = QFont(option.font)
        f_nm.setPixelSize(11)
        f_nm.setBold(True)
        p.setFont(f_nm)
        p.setPen(QColor("#F5F5F5"))
        name_s = it.get("filename") or it.get("title") or "Clip"
        nr = QRectF(r.left() + 6, tr_rect.bottom() + 5, r.width() - 12, 16)
        p.drawText(nr, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(name_s, Qt.ElideRight, int(nr.width())))

        f_sub = QFont(option.font)
        f_sub.setPixelSize(10)
        p.setFont(f_sub)
        sub_s = it.get("tags") or ("✔ Synced" if it.get("local_path") else "Cloud · Click to preview")
        p.setPen(QColor("#328755") if it.get("local_path") and not it.get("tags") else QColor("#A1A1AA"))
        sr = QRectF(r.left() + 6, nr.bottom() + 2, r.width() - 12, 14)
        p.drawText(sr, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(sub_s, Qt.ElideRight, int(sr.width())))
        p.restore()


class StockGrid(QListWidget):
    """Unified responsive card grid for My B-Roll + Pexels + Pixabay + Google Images; supports multi-select & drag-drop."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setViewMode(QListWidget.IconMode)
        self.setGridSize(QSize(188, 152))
        self.setSpacing(2)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setUniformItemSizes(True)
        self.setDragEnabled(True)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setItemDelegate(BrollCardDelegate(self))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(win._broll_context_menu)
        self.setStyleSheet("QListWidget{background:#171A1F;border:none;outline:none;}")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        vw = max(180, self.viewport().width() - 10)
        cols = 4 if vw >= 720 else (3 if vw >= 500 else (2 if vw >= 310 else 1))
        cw = max(144, (vw - cols * 4) // cols)
        ch = max(134, int(cw * 0.54) + 52)
        gs = QSize(cw, ch)
        if self.gridSize() != gs:
            self.setGridSize(gs)

    def mimeData(self, items):
        from PySide6.QtCore import QMimeData
        from . import stock
        md = QMimeData()
        urls = []
        for li in items:
            it = li.data(Qt.UserRole) or {}
            p = it.get("local_path") or it.get("path") or (stock.have(it) if it.get("source") in ("pexels", "pixabay", "google_images") else None)
            if p and os.path.isfile(p):
                urls.append(QUrl.fromLocalFile(p))
            elif it.get("source") in ("pexels", "pixabay"):
                self.win.status.setText("⬇ " + tr("drag_wait"))
                self.win._stock_fetch(it)
        if urls:
            md.setUrls(urls)
        return md


class TransGridDelegate(QStyledItemDelegate):
    """Draws rounded transition cards with play badge, favorite star, hover glow, and green selected check."""
    def paint(self, p, opt, idx):
        from PySide6.QtGui import QPainterPath
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        r = QRectF(opt.rect).adjusted(3, 3, -3, -3)
        sel = bool(opt.state & QStyle.State_Selected)
        hov = bool(opt.state & QStyle.State_MouseOver)
        from .design_system import paint_card_frame
        paint_card_frame(p, r, sel, hov)

        # Thumbnail box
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

        # Small play icon overlay at bottom-center of thumbnail
        cx, cy = tr_rect.center().x(), tr_rect.bottom() - 11.0
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawEllipse(QPointF(cx, cy), 8.5, 8.5)
        tri = QPainterPath(QPointF(cx - 2.5, cy - 3.8))
        tri.lineTo(cx + 4.0, cy)
        tri.lineTo(cx - 2.5, cy + 3.8)
        tri.closeSubpath()
        p.setBrush(QColor("#ffffff"))
        p.drawPath(tri)

        # Favorite star indicator
        if idx.data(Qt.UserRole + 2):
            p.setBrush(QColor(0, 0, 0, 145))
            p.drawEllipse(QPointF(tr_rect.left() + 10, tr_rect.top() + 10), 7.5, 7.5)
            p.setPen(QColor("#facc15"))
            f_st = QFont(opt.font)
            f_st.setPixelSize(10)
            p.setFont(f_st)
            p.drawText(QRectF(tr_rect.left() + 2, tr_rect.top() + 2, 16, 16), Qt.AlignCenter, "★")

        # Selected green checkmark badge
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

        # Transition name label
        nm = str(idx.data(Qt.DisplayRole) or "")
        f = QFont(opt.font)
        f.setPixelSize(11)
        f.setBold(sel)
        p.setFont(f)
        p.setPen(QColor("#f8fafc" if (sel or hov) else "#cbd5e1"))
        p.drawText(QRectF(r.x() + 4, tr_rect.bottom() + 2, r.width() - 8, 18), Qt.AlignCenter, elide_text(f, nm, r.width() - 10))
        p.restore()


class TransGrid(QListWidget):
    """Professional transition gallery with real hover animation, search, grid sizes, favorites, and recents."""
    fav_toggled = Signal(str)
    apply_requested = Signal(str)

    _SIZES = {
        "sm": (QSize(92, 52), QSize(106, 82)),
        "md": (QSize(116, 65), QSize(130, 96)),
        "lg": (QSize(144, 81), QSize(158, 112)),
    }

    def __init__(self):
        super().__init__()
        from . import transitions as TR
        self.TR = TR
        self._cat = "all"
        self._q = ""
        self._fav_only = False
        self._favs = set()
        self._recents = []
        self._grid_sz = "md"
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(self._SIZES["md"][0])
        self.setGridSize(self._SIZES["md"][1])
        self.setSpacing(4)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setUniformItemSizes(True)
        self.setWordWrap(True)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setItemDelegate(TransGridDelegate(self))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._card_menu)
        self._hot = None
        self._k = 0
        self._icons = {}
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._step)
        self.itemEntered.connect(self._enter)

    def mimeTypes(self):
        return ["application/x-mrcaptions-transition"]

    def mimeData(self, items):
        from PySide6.QtCore import QMimeData
        md = QMimeData()
        if items:
            tid = str(items[0].data(Qt.UserRole) or "")
            md.setData("application/x-mrcaptions-transition", tid.encode("utf-8"))
        return md

    def _still(self, tid):
        sz = self._SIZES.get(self._grid_sz, self._SIZES["md"])[0]
        key = (tid, sz.width(), sz.height())
        if key not in self._icons:
            pm = QPixmap.fromImage(self.TR.thumb(tid, 0.5 if tid not in ("fade", "flash") else 0.4,
                                                 sz.width() * 2, sz.height() * 2))
            pm.setDevicePixelRatio(2.0)
            self._icons[key] = QIcon(pm)
        return self._icons[key]

    def set_favs(self, favs):
        self._favs = set(favs or ())
        self.refresh()

    def set_recents(self, recents):
        self._recents = list(recents or ())
        if self._cat == "recent":
            self.refresh()

    def set_grid_size(self, sz):
        if sz not in self._SIZES:
            return
        self._grid_sz = sz
        ic, gr = self._SIZES[sz]
        self.setIconSize(ic)
        self.setGridSize(gr)
        self.refresh()

    def fill(self, cat=None, q=None, fav_only=None):
        if cat is not None:
            self._cat = cat
        if q is not None:
            self._q = q.strip().lower()
        if fav_only is not None:
            self._fav_only = bool(fav_only)
        self.refresh()

    def refresh(self):
        self._stop()
        cur_tid = self.currentItem().data(Qt.UserRole) if self.currentItem() is not None else None
        self.clear()
        if self._cat == "recent":
            ordered = [(tid, self.TR.name(tid), self.TR.BY_ID[tid][2]) for tid in self._recents if tid in self.TR.BY_ID]
        else:
            from .usage_tracker import USAGE
            ordered = USAGE.sort_items(
                "transition", self.TR.LIST, lambda x: x[0], lambda x: x[1],
                getattr(self, "_sort_mode", "most_used"), self._favs,
            )
        for tid, nm, c in ordered:
            if self._cat == "favorites" and tid not in self._favs:
                continue
            if self._cat not in ("all", "favorites", "recent") and c != self._cat:
                continue
            if self._fav_only and tid not in self._favs:
                continue
            if self._q and self._q not in nm.lower() and self._q not in tid.lower():
                continue
            it = QListWidgetItem(self._still(tid), nm)
            it.setData(Qt.UserRole, tid)
            it.setData(Qt.UserRole + 1, c)
            it.setData(Qt.UserRole + 2, tid in self._favs)
            it.setToolTip(f"{nm} ({c}) — Hover to preview, click or drag to cut")
            self.addItem(it)
            if tid == cur_tid:
                self.setCurrentItem(it)

    def _card_menu(self, pos):
        it = self.itemAt(pos)
        if it is None:
            return
        tid = it.data(Qt.UserRole)
        is_fav = tid in self._favs
        m = QMenu(self)
        a_app = m.addAction("▶  Apply Transition")
        a_fav = m.addAction("☆  Remove from Favorites" if is_fav else "★  Add to Favorites")
        act = m.exec(self.viewport().mapToGlobal(pos))
        if act == a_app:
            self.apply_requested.emit(tid)
        elif act == a_fav:
            self.fav_toggled.emit(tid)

    def _enter(self, it):
        if it is self._hot:
            return
        self._stop()
        self._hot, self._k = it, 0
        self._timer.start()

    def _stop(self):
        self._timer.stop()
        if self._hot is not None:
            try:
                self._hot.setIcon(self._still(self._hot.data(Qt.UserRole)))
            except RuntimeError:
                pass
        self._hot = None

    def _step(self):
        if self._hot is None or not self.isVisible():
            self._stop()
            return
        f = self._k % 40
        prog = 0.0 if f < 8 else (1.0 if f >= 30 else (f - 8) / 22.0)
        sz = self._SIZES.get(self._grid_sz, self._SIZES["md"])[0]
        pm = QPixmap.fromImage(self.TR.thumb(self._hot.data(Qt.UserRole), prog, sz.width() * 2, sz.height() * 2))
        pm.setDevicePixelRatio(2.0)
        self._hot.setIcon(QIcon(pm))
        self._k += 1

    def hideEvent(self, e):
        self._stop()
        super().hideEvent(e)

    def leaveEvent(self, e):
        self._stop()
        super().leaveEvent(e)

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        if self.itemAt(e.position().toPoint()) is None:
            self._stop()


class SoundList(QListWidget):
    """Sound effects: click = listen, double-click / + = add at the playhead, drag = drop on the timeline."""
    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)

    def mimeData(self, items):
        from PySide6.QtCore import QMimeData
        md = QMimeData()
        urls = []
        for li in items:
            d = li.data(Qt.UserRole) or {}
            p = d.get("path") or d.get("local")
            if p:
                urls.append(QUrl.fromLocalFile(p))
        if urls:
            md.setUrls(urls)
        return md


class MediaList(QListWidget):
    """Imported files as cards (picture, length, "Added" once on the timeline); drag one onto the timeline
    (it carries the file path like Explorer does). Files dragged in from Explorer land here; empty, it shows a
    drop zone (a click there = Import)."""
    files_in = Signal(list)
    clicked_empty = Signal()

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self._hover = False
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(QSize(150, 84))
        self.setGridSize(QSize(164, 122))
        self.setSpacing(4)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setUniformItemSizes(True)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.ElideMiddle)
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)

    def _outside_files(self, e):
        return e.source() is not self and e.mimeData().hasUrls() and \
            any(u.isLocalFile() for u in e.mimeData().urls())

    def dragEnterEvent(self, e):
        if self._outside_files(e):
            self._hover = True
            self.viewport().update()
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if self._outside_files(e):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self._hover = False
        self.viewport().update()

    def dropEvent(self, e):
        self._hover = False
        self.viewport().update()
        if self._outside_files(e):
            e.acceptProposedAction()
            self.files_in.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
        else:
            e.ignore()

    def _empty(self):
        return not any(not self.item(k).isHidden() for k in range(self.count()))

    def mousePressEvent(self, e):
        if self._empty() and e.button() == Qt.LeftButton:
            self.clicked_empty.emit()
            return
        super().mousePressEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if not (self._empty() or self._hover):
            return
        from PySide6.QtGui import QPainter, QPen
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        r = self.viewport().rect().adjusted(10, 10, -10, -10)
        if self._hover:
            p.fillRect(r, QColor(91, 255, 58, 28))
        p.setPen(QPen(QColor("#5DC387") if self._hover else QColor("#4a4a4a"), 2, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 12, 12)
        if self._empty():
            f = p.font()
            f.setPixelSize(40)
            p.setFont(f)
            p.setPen(QColor("#5DC387"))
            p.drawText(r.adjusted(0, 0, 0, -r.height() // 3), Qt.AlignHCenter | Qt.AlignBottom, "⤓")
            f.setPixelSize(15)
            p.setFont(f)
            p.setPen(QColor("#cfcfcf"))
            p.drawText(r.adjusted(20, r.height() * 2 // 3 - 4, -20, 0), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                       tr("media_drop"))
        p.end()

    def mimeData(self, items):
        from PySide6.QtCore import QMimeData
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(it.data(Qt.UserRole)) for it in items])
        return md

    def startDrag(self, actions):
        """A copy drag with the card's picture under the mouse: the file stays in Media after the drop (a Move
        drag made Qt take the card out of the list)."""
        from PySide6.QtGui import QDrag
        items = self.selectedItems()
        if not items:
            return
        drag = QDrag(self)
        drag.setMimeData(self.mimeData(items))
        pm = items[0].icon().pixmap(self.iconSize())
        if not pm.isNull():
            pm = pm.scaledToWidth(110, Qt.SmoothTransformation)
            drag.setPixmap(pm)
            drag.setHotSpot(pm.rect().center())
        drag.exec(Qt.CopyAction, Qt.CopyAction)


def make_shortcuts():
    """MrCaptions.lnk on the Desktop and in the Start menu (Windows Script Host, no extra packages)."""
    import subprocess
    import sys
    exe = sys.executable
    ps = ("$s=New-Object -ComObject WScript.Shell;"
          "foreach($d in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'))){"
          "$l=$s.CreateShortcut((Join-Path $d 'MrCaptions.lnk'));$l.TargetPath='%s';$l.WorkingDirectory='%s';"
          "$l.IconLocation='%s,0';$l.Save()}" % (exe, os.path.dirname(exe), exe))
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   creationflags=0x08000000)


def _qimg_rgb(img):
    """QImage -> H x W x 3 uint8 (a copy)."""
    import numpy as np
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    a = np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)
    return a[:, :w * 3].reshape(h, w, 3).copy()


def _qimg_gray(img):
    import numpy as np
    img = img.convertToFormat(QImage.Format_Grayscale8)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    return np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)[:, :w].copy()


def _rgba_qimg(rgb, alpha):
    import numpy as np
    h, w = alpha.shape
    a = np.empty((h, w, 4), np.uint8)
    a[..., :3] = rgb[:h, :w]
    a[..., 3] = alpha
    return QImage(a.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


def fmt_dur_words(sec):
    sec = int(round(sec))
    if sec < 60:
        return "%d s" % max(1, sec)
    m = sec // 60
    if m < 60:
        return "%d min" % m
    return "%d h %d min" % (m // 60, m % 60)


# Default editor layout (Saeed's own, Dec 2026): tools 43 %, player 27.5 %, caption panel 29.5 % of the width;
# top 56 %, timeline 44 % of the height. A user's own dragged layout is remembered and used instead.
LAYOUT_H = (0.43, 0.275, 0.295)
LAYOUT_V = (0.56, 0.44)


def layout_sizes(total, shares, minimums):
    """Split `total` px by `shares`, but give each part at least its minimum (taken from the biggest parts)."""
    sizes = [max(m, int(round(total * f))) for f, m in zip(shares, minimums)]
    over = sum(sizes) - total
    while over > 0:
        i = max(range(len(sizes)), key=lambda k: sizes[k] - minimums[k])
        room = sizes[i] - minimums[i]
        if room <= 0:
            break
        take = min(room, over)
        sizes[i] -= take
        over -= take
    return sizes


class _ResizeWidget(QWidget):
    """A plain widget that calls on_resize() after it changes size."""
    on_resize = None

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.on_resize:
            self.on_resize()


class Bridge(QObject):
    progress = Signal(float, str)
    log = Signal(str)
    done = Signal(object)
    failed = Signal(str)


from .notify import missing as notify_missing, notify  # noqa: E402


def run_bg(fn, bridge, quiet_net=False):
    """Run fn on a thread; its result goes to bridge.done, an error to bridge.failed. With quiet_net, a network
    error (no internet, timeout) is passed on without printing a traceback."""
    def wrap():
        try:
            bridge.done.emit(fn())
        except Exception as e:  # report every error to the UI
            if not (quiet_net and updater.is_network_error(e)):
                traceback.print_exc()
            bridge.exc = sys.exc_info()  # kept so a failure report can carry the real stack
            bridge.failed.emit(str(e) or type(e).__name__)
    th = threading.Thread(target=wrap, daemon=True)
    th.start()
    return th


def h(*ws, spacing=6, margins=(0, 0, 0, 0)):
    l = QHBoxLayout()
    l.setSpacing(spacing)
    l.setContentsMargins(*margins)
    for w in ws:
        if w == "stretch":
            l.addStretch(1)
        elif isinstance(w, int):
            l.addSpacing(w)
        else:
            l.addWidget(w)
    return l


def panel(title_widget=None):
    f = QFrame()
    f.setObjectName("panel")
    v = QVBoxLayout(f)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(0)
    if title_widget is not None:
        v.addWidget(title_widget)
    return f, v


def glyph_icon(ch):
    """A tab icon from a symbol: grey normally, green when the tab is on (like CapCut's top bar)."""
    from PySide6.QtGui import QPixmap, QPainter, QFont
    ic = QIcon()
    for mode, col in ((QIcon.Off, "#d6d6d6"), (QIcon.On, "#5DC387")):
        pm = QPixmap(44, 44)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        f = QFont("Segoe UI Symbol")
        f.setPixelSize(30)
        f.setBold(ch == "T")
        p.setFont(f)
        p.setPen(QColor(col))
        p.drawText(pm.rect(), Qt.AlignCenter, ch)
        p.end()
        ic.addPixmap(pm, QIcon.Normal, mode)
    return ic


class RecordBar(QWidget):
    """Small always-on-top bar while the screen is recorded."""

    def __init__(self, on_stop):
        super().__init__(None, Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool)
        self.setObjectName("recbar")
        self.t0 = time.time()
        hl = QHBoxLayout(self)
        hl.setContentsMargins(10, 6, 10, 6)
        self.dot = QLabel("●")
        self.dot.setStyleSheet("color:#ff3b3b;font-size:18px;")
        self.lbl = QLabel("00:00")
        self.lbl.setStyleSheet("color:#fff;font-size:15px;font-weight:600;")
        b = QPushButton("⏹ " + tr("stop_rec"))
        b.setObjectName("accent")
        b.clicked.connect(on_stop)
        hl.addWidget(self.dot)
        hl.addWidget(self.lbl)
        hl.addWidget(b)
        self.setStyleSheet("#recbar{background:#1b1b1b;border:1px solid #5DC387;border-radius:10px;}")
        self.tm = QTimer(self)
        self.tm.timeout.connect(self._tick)
        self.tm.start(500)
        scr = QApplication.primaryScreen().availableGeometry()
        self.adjustSize()
        self.move(scr.right() - 260, scr.top() + 20)

    def _tick(self):
        e = int(time.time() - self.t0)
        self.lbl.setText("%02d:%02d" % (e // 60, e % 60))
        self.dot.setVisible(not self.dot.isVisible())

    def mousePressEvent(self, e):
        self._d = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if getattr(self, "_d", None) is not None:
            self.move(e.globalPosition().toPoint() - self._d)



class _AutoHideLabel(QLabel):
    """A label that is hidden while it has no text (the top bar's media name showed as an empty box)."""

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))

class MainWindow(WorkspacesMixin, FxMixin, MotionMixin, VoiceFxMixin, QMainWindow):
    lang_changed = Signal(str)
    _vt_poster_ready = Signal()

    def __init__(self, settings, state=None):
        super().__init__()
        self.settings = settings
        self.setWindowTitle(tr("app"))
        # Auto-adjust initial window size to user's screen (supports small/low-end laptops + minimize/maximize)
        from PySide6.QtGui import QGuiApplication
        scr = QGuiApplication.primaryScreen()
        av = scr.availableGeometry() if scr is not None else None
        if av is not None:
            ww = min(1360, max(880, av.width() - 80))
            wh = min(840, max(580, av.height() - 96))
            self.resize(ww, wh)
            self.move(av.x() + max(0, (av.width() - ww) // 2), av.y() + max(24, (av.height() - wh) // 2))
        else:
            self.resize(1280, 760)
        # Low-end / CPU-only PC auto-optimization (only if user hasn't set custom prefs yet)
        # (gpu_encoder() runs up to 3 test encodes, so only on the first start, before these keys exist)
        if ("half" not in settings or "export_fast" not in settings) and \
                ((os.cpu_count() or 2) <= 4 or not media.gpu_encoder()):
            settings.setdefault("half", True)
            settings.setdefault("export_fast", True)
        self.media_path = None
        self.info = None
        self.caps = []
        self.tpl_id = settings.get("tpl", "word_hormozi")
        self.opts = settings.get("opts", {})
        self.ratio = "original"
        self.fit = "blur"
        self.ov = {"layers": [], "chapters": [], "progress": {"on": False, "color": "#5BFF3A"}}
        self.cur_layer = None
        self.undo_stack, self.redo_stack = [], []
        self.cancel = threading.Event()
        self.busy = False
        self.sel = -1
        self.raw_words = []
        self._thumb_cache = {}

        self.pid, self.pname = None, ""     # the open project (projects/<pid>/), saved by itself
        self._dirty = False
        self._exiting_app = False
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(700)
        self._save_timer.timeout.connect(self._save_now)
        self._vt_poster_ready.connect(self._on_vt_poster_ready)
        self.clips, self.aclips = [], []   # the edit: main track + extra audio track (acs/sequence.py)
        self._t = 0.0
        self.player_src = None
        self.cur_i = -1
        self._pending = None
        self._play_wanted = False
        self.focus_kind = "cap"
        self.csel = ("", -1)
        self.tflags = {}  # the timeline's track switches: {key: {"lock", "hide", "mute"}}
        self.aplayer = QMediaPlayer(self)
        self.aout = QAudioOutput(self)
        self.aplayer.setAudioOutput(self.aout)
        self.aplayer_src = None
        self._aplayer_pending = None
        self.aplayer.mediaStatusChanged.connect(self._on_aplayer_status)
        self.vplayer = QMediaPlayer(self)   # Voice tab preview
        self.vout = QAudioOutput(self)
        self.vplayer.setAudioOutput(self.vout)
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.sink = QVideoSink(self)
        self.player.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self._on_frame)
        self.player.mediaStatusChanged.connect(self._on_status)
        self.player.playbackStateChanged.connect(self._on_state)
        self.tick = QTimer(self)
        self.tick.setInterval(33)
        self.tick.timeout.connect(self._on_tick)

        self._build()
        self.view.half = bool(self.settings.get("half", False))
        self.view.safe_zone = bool(self.settings.get("safe_zone", False))
        self.tl.snap = bool(self.settings.get("snap", True))
        self.tl.flags = self.tflags  # one dict: the track heads, the timeline and export see the same switches
        from . import fx as FX
        FX.set_audio_context(self._fx_audio_ctx)
        self.tl.snapping = bool(self.settings.get("snapping", True))
        self.tl.preview_axis = bool(self.settings.get("preview_axis", False))
        self.linkage = bool(self.settings.get("linkage", True))
        self._shortcuts()
        self.set_mode("select")
        self.setAcceptDrops(True)
        self.apply_template(self.tpl_id, push=False)
        if state:
            self._loading = True
            try:
                self.restore_state(state)
            finally:
                self._loading = False
            self._save_timer.stop()
            self._dirty = False
            if state.get("_home", False) or not (self.clips or self.aclips or self.caps):
                self.show_home(save=False)
            else:
                self._show_editor()
        else:
            self.show_home(save=False)
        QTimer.singleShot(4000, self, lambda: self.check_updates(silent=True))
        QTimer.singleShot(1500, self, self._check_tools)
        QTimer.singleShot(1200, self, self._offer_shortcut)
        QTimer.singleShot(2500, self, self._check_drop_admin)
        from .system_guardian import GUARDIAN
        from .recovery_manager import RECOVERY
        self._guardian_dlg = None
        GUARDIAN.start(
            mode_pref=self.settings.get("perf_mode", "Auto"),
            auto_protect=self.settings.get("auto_protect", True),
        )
        from .perf_profiles import apply_user_limits
        apply_user_limits(self.settings)  # proxies on/off, export CPU and FFmpeg memory limits
        GUARDIAN.snapshot_updated.connect(self._guardian_pill_update)
        GUARDIAN.recovery_needed.connect(self._guardian_critical_checkpoint)
        self._pending_recovery = RECOVERY.detect_unclean_shutdown()
        RECOVERY.mark_session_started(self.pid or "", self.pname or "MrCaptions")
        if self._pending_recovery is not None:
            QTimer.singleShot(550, self, self._check_crash_recovery)

    def _offer_shortcut(self):
        """First run of the exe: offer a Desktop + Start menu shortcut, so nobody has to find the folder again."""
        import sys
        if not getattr(sys, "frozen", False) or self.settings.get("shortcut_asked") or \
                os.path.isfile(os.path.join(ROOT, "installed.txt")):  # the installer made them already
            return
        self.settings["shortcut_asked"] = True
        save_settings(self.settings)
        if QMessageBox.question(self, tr("app"), tr("shortcut_ask")) == QMessageBox.Yes:
            make_shortcuts()

    # ------------------------------------------------------------------ layout
    def _build(self):
        root = QWidget()
        rv = QVBoxLayout(root)
        rv.setContentsMargins(8, 6, 8, 8)
        rv.setSpacing(6)
        # top bar
        logo = QLabel()
        logo.setObjectName("logo")
        lp = os.path.join(ASSETS, "logo.png")
        if os.path.isfile(lp):
            from PySide6.QtGui import QPixmap
            pm = QPixmap(lp)
            dpr = self.devicePixelRatioF()
            pm = pm.scaledToHeight(int(34 * dpr), Qt.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            logo.setPixmap(pm)
            logo.setToolTip(tr("about"))
        else:
            logo.setText(tr("app"))
        menu_btns = self._menus()
        self.title = _AutoHideLabel("")
        self.title.setObjectName("title")
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setVisible(False)
        self.lang_combo = QComboBox()
        for code, name in LANGS:
            self.lang_combo.addItem(name, code)
        self.lang_combo.setCurrentIndex([c for c, _ in LANGS].index(lang()))
        self.lang_combo.currentIndexChanged.connect(lambda i: self.lang_changed.emit(self.lang_combo.itemData(i)))
        from .tlicons import ui_icon, ui_pixmap
        home_btn = QPushButton("")
        home_btn.setIcon(ui_icon("home", "#3EA76A", 16))
        home_btn.setIconSize(QSize(16, 16))
        home_btn.setToolTip(tr("home"))
        home_btn.setObjectName("topicon")
        home_btn.clicked.connect(lambda: self.show_home())
        self.saved_lbl = QLabel("")
        self.saved_lbl.setObjectName("status")
        exp = QPushButton(" " + tr("export"))
        exp.setIcon(ui_icon("export", "#042611", 15))
        exp.setIconSize(QSize(15, 15))
        exp.setObjectName("accent")
        exp.clicked.connect(self.export_dialog)
        self.update_btn = QPushButton("")
        self.update_btn.setObjectName("update")
        self.update_btn.hide()
        self.update_btn.clicked.connect(self.ask_update)
        self.guardian_btn = QPushButton(" Guardian")
        self.guardian_btn.setIcon(ui_icon("shield", "#3EA76A", 14))
        self.guardian_btn.setIconSize(QSize(14, 14))
        self.guardian_btn.setToolTip("Open System Guardian & Performance Dashboard")
        self.guardian_btn.setStyleSheet("QPushButton{background:#123D27;color:#3EA76A;border:1px solid #2B764A;border-radius:6px;padding:3px 10px;font-size:11px;font-weight:600;}"
                                        "QPushButton:hover{border-color:#3EA76A;background:#164A30;}")
        self.guardian_btn.clicked.connect(self.open_guardian)
        self.brain_btn = QPushButton("\u25cf Brain")
        self.brain_btn.setToolTip("AI Brain: online or on this PC. Click to open it.")
        self.brain_btn.setStyleSheet("QPushButton{background:#151F1C;color:#3EA76A;border:1px solid #2B764A;"
                                     "border-radius:6px;padding:3px 10px;font-size:11px;font-weight:600;}")
        self.brain_btn.clicked.connect(lambda: (self._tab("ai"), self.ai_panel._switch_subtab(0)))
        lang_ic = QLabel()
        lang_ic.setPixmap(ui_pixmap("globe", "#25C7E8", 15))
        lang_ic.setFixedSize(16, 16)
        lang_ic.setAlignment(Qt.AlignCenter)
        top_bar = QWidget()
        top_bar.setObjectName("topHeaderBar")
        top_lay = QHBoxLayout(top_bar)
        top_lay.setContentsMargins(10, 5, 10, 5)
        top_lay.setSpacing(6)
        for it_ in (logo, home_btn, *menu_btns):
            top_lay.addWidget(it_)
        top_lay.addStretch(1)
        top_lay.addWidget(self.title)
        top_lay.addStretch(1)
        for it_ in (self.update_btn, self.brain_btn, self.guardian_btn, lang_ic, self.lang_combo, self.saved_lbl, exp):
            top_lay.addWidget(it_)
        rv.addWidget(top_bar)

        vs = QSplitter(Qt.Vertical)
        hs = QSplitter(Qt.Horizontal)
        hs.addWidget(self._left())
        hs.addWidget(self._player())
        hs.addWidget(self._details())
        # CapCut Desktop proportions: Player is the dominant centerpiece (~43% width)
        hs.setStretchFactor(0, 3)
        hs.setStretchFactor(1, 5)
        hs.setStretchFactor(2, 3)
        hs.setSizes([380, 580, 380])
        hs.setChildrenCollapsible(False)
        vs.addWidget(hs)
        vs.addWidget(self._timeline())
        vs.setStretchFactor(0, 3)
        vs.setStretchFactor(1, 2)
        vs.setSizes([520, 320])
        vs.setChildrenCollapsible(False)
        rv.addWidget(vs, 1)
        self._hs, self._vs = hs, vs
        self._layout_ready = False
        self._layout_save_t = QTimer(self)
        self._layout_save_t.setSingleShot(True)
        self._layout_save_t.timeout.connect(self._save_layout)
        hs.splitterMoved.connect(lambda *_a: self._layout_ready and self._layout_save_t.start(800))
        vs.splitterMoved.connect(lambda *_a: self._layout_ready and self._layout_save_t.start(800))
        QTimer.singleShot(0, self._init_layout)
        self.status = QLabel("")
        self.status.setObjectName("status")
        credit = QLabel('%s v%s · %s <a href="%s" style="color:#5DC387;text-decoration:none">%s</a> · '
                        '<a href="%s" style="color:#5DC387;text-decoration:none">youtube.com/@SaeedBwp</a>'
                        % (APP_NAME, __version__, tr("built_by"), CHANNEL_URL, AUTHOR, CHANNEL_URL))
        credit.setObjectName("status")
        credit.setTextFormat(Qt.RichText)
        credit.setOpenExternalLinks(True)
        credit.setLayoutDirection(Qt.LeftToRight)
        rv.addLayout(h(self.status, "stretch", credit))
        self.pages = QStackedWidget()
        self.home = HomePage()
        self.home.is_pid_open = self._is_project_open
        self.home.create.connect(self.create_project)
        self.home.open_project.connect(self.open_project_id)
        self.home.lang_changed.connect(lambda code: self.lang_changed.emit(code))
        self.home.about.connect(self.about)
        self.home.status_note.connect(lambda m: self.status.setText(m) if hasattr(self, "status") else None)
        self.pages.addWidget(self.home)
        self.pages.addWidget(root)
        # Persistent background-export bar (visible on BOTH Home and Editor) + Windows Tray icon near clock
        self._bg_exp_bar = QFrame()
        self._bg_exp_bar.setObjectName("bgExportBar")
        self._bg_exp_bar.setStyleSheet(
            "QFrame#bgExportBar{background:#111822;border-top:1px solid #2B764A;padding:4px 12px;}"
        )
        bxl = QHBoxLayout(self._bg_exp_bar)
        bxl.setContentsMargins(8, 3, 8, 3)
        bxl.setSpacing(10)
        self._bg_exp_lbl = QLabel("⏳ Exporting in background: 0%")
        self._bg_exp_lbl.setStyleSheet("color:#F1F3F5;font-size:12px;font-weight:600;")
        self._bg_exp_prog = QProgressBar()
        self._bg_exp_prog.setRange(0, 1000)
        self._bg_exp_prog.setTextVisible(False)
        self._bg_exp_prog.setFixedHeight(8)
        self._bg_exp_prog.setFixedWidth(220)
        self._bg_exp_prog.setStyleSheet(
            "QProgressBar{background:#1D2430;border-radius:4px;border:1px solid #2C3644;}"
            "QProgressBar::chunk{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #3EA76A,stop:1 #25C7E8);border-radius:4px;}"
        )
        self._bg_exp_open = QPushButton("↗  Open Export Window")
        self._bg_exp_open.setStyleSheet(
            "QPushButton{background:#123D27;color:#5DC387;border:1px solid #2B764A;border-radius:6px;padding:4px 12px;font-weight:600;}"
            "QPushButton:hover{background:#185235;}"
        )
        self._bg_exp_open.clicked.connect(self._restore_bg_export)
        bxl.addWidget(self._bg_exp_lbl)
        bxl.addWidget(self._bg_exp_prog)
        bxl.addStretch(1)
        bxl.addWidget(self._bg_exp_open)
        self._bg_exp_bar.hide()

        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)
        wl.addWidget(self.pages, 1)
        wl.addWidget(self._bg_exp_bar)
        self.setCentralWidget(wrap)

    def _ensure_export_tray(self):
        if getattr(self, "_exp_tray", None) is None:
            from PySide6.QtWidgets import QSystemTrayIcon, QMenu
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return None
            tray = QSystemTrayIcon(self.windowIcon(), self)
            menu = QMenu()
            act = menu.addAction("↗  Restore Export Window")
            act.triggered.connect(self._restore_bg_export)
            tray.setContextMenu(menu)
            tray.activated.connect(lambda reason: self._restore_bg_export() if reason in (
                QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
            self._exp_tray = tray
        return self._exp_tray

    def _restore_bg_export(self):
        dlgs = list(getattr(self, "_bg_exports", []) or [])
        d = dlgs[-1] if dlgs else getattr(self, "_active_export_dlg", None)
        if d is not None:
            d.show()
            d.raise_()
            d.activateWindow()
            if not getattr(d, "running", False) and hasattr(self, "_bg_exp_bar"):
                self._bg_exp_bar.hide()

    def _update_bg_export_ui(self, pct: int, detail: str = "", done: bool = False, failed: bool = False):
        if hasattr(self, "_bg_exp_bar"):
            self._bg_exp_bar.show()
            if done:
                self._bg_exp_lbl.setText(f"✔ Export Completed{detail}")
                self._bg_exp_prog.setValue(1000)
                self._bg_exp_open.setText("↗  View / Open Folder")
            elif failed:
                self._bg_exp_lbl.setText(f"✖ Export Stopped{detail}")
                self._bg_exp_open.setText("↗  Open Export Window")
            else:
                self._bg_exp_lbl.setText(f"⏳ Exporting in background: {pct}%{detail}")
                self._bg_exp_prog.setValue(max(0, min(1000, int(pct * 10))))
                self._bg_exp_open.setText("↗  Restore Export Window")
        tray = self._ensure_export_tray()
        if tray is not None:
            tray.show()
            if done:
                tray.setToolTip("MrCaptions — Export Completed!")
                tray.showMessage("MrCaptions", "Video export completed!", tray.Information, 3500)
            elif failed:
                tray.setToolTip("MrCaptions — Export Stopped")
            else:
                tray.setToolTip(f"MrCaptions — Exporting: {pct}%{detail}")

    def _menus(self):
        """File / Edit / View like a desktop editor (the keys shown are the app's own shortcuts)."""
        def add(m, key, fn, sc=None, own=True, check=None):
            a = QAction(tr(key) + ("\t" + sc if sc else ""), self)
            if sc and not own:  # shortcuts not already made in _shortcuts
                a.setShortcut(QKeySequence(sc))
                a.setText(tr(key))
                self.addAction(a)
            if check is not None:
                a.setCheckable(True)
                a.setChecked(check)
                a.toggled.connect(fn)
            else:
                a.triggered.connect(lambda _=False: fn())
            m.addAction(a)
            return a
        btns = []
        fm = QMenu(self)
        add(fm, "new_project", self.new_project)
        add(fm, "open_media", lambda: self.import_media(), "Ctrl+I", own=False)
        add(fm, "open_project", self.open_project, "Ctrl+O", own=False)
        add(fm, "save_project", self.save_project, "Ctrl+S", own=False)
        self._act_close_proj = QAction("Close Project", self)
        self._act_close_proj.setShortcut(QKeySequence("Ctrl+Shift+W"))
        self._act_close_proj.triggered.connect(lambda _=False: self.close_project())
        self.addAction(self._act_close_proj)
        fm.addAction(self._act_close_proj)
        fm.addSeparator()
        add(fm, "import_srt", self.import_srt)
        add(fm, "record", self.record_screen)
        fm.addSeparator()
        add(fm, "export", self.export_dialog, "Ctrl+E", own=False)
        fm.addSeparator()
        add(fm, "clear_cache", self.clear_cache)
        add(fm, "check_updates", lambda: self.check_updates(silent=False))
        add(fm, "make_shortcut", make_shortcuts)
        add(fm, "about", self.about)
        self._act_exit_app = QAction("Exit", self)
        self._act_exit_app.setShortcut(QKeySequence("Ctrl+Q"))
        self._act_exit_app.triggered.connect(lambda _=False: self.exit_app())
        self.addAction(self._act_exit_app)
        fm.addAction(self._act_exit_app)
        em = QMenu(self)
        add(em, "undo", self.undo, "Ctrl+Z")
        add(em, "redo", self.redo, "Ctrl+Y")
        em.addSeparator()
        add(em, "split", self.split_any, "Ctrl+B")
        add(em, "delete", self.delete_any, "Del")
        add(em, "select_all", self.select_all_tl, "Ctrl+A")
        add(em, "compound_clip", self.compound_clip, "Alt+G")
        add(em, "uncompound", lambda: self.break_compound(), "Alt+Shift+G")
        add(em, "group", self.group_clips, "Ctrl+G")
        add(em, "ungroup", self.ungroup_clips, "Ctrl+Shift+G")
        add(em, "copy_attrs", lambda: self.copy_attrs(), "Ctrl+Alt+C")
        add(em, "paste_attrs", self.paste_attrs, "Ctrl+Alt+V")
        add(em, "add_marker", self.add_marker, "M")
        add(em, "match_cut", self.match_cut, "Ctrl+J")
        add(em, "multicam_make", self.create_multicam)
        add(em, "transcript", self.open_transcript)
        add(em, "duplicate", lambda: self.duplicate_clip(self.csel[1]) if self.csel[0] == "v" and self.csel[1] >= 0 else None,
            "Ctrl+D", own=False)
        em.addSeparator()
        add(em, "add_caption_here", self.add_caption)
        add(em, "find_replace", self.find_replace, "Ctrl+F", own=False)
        add(em, "shift_all", self.shift_all)
        vm = QMenu(self)
        add(vm, "zoom_in_tl", lambda: self.zoom_step(1), "Ctrl+=", own=False)
        add(vm, "zoom_out_tl", lambda: self.zoom_step(-1), "Ctrl+-", own=False)
        add(vm, "zoom_fit_tl", self.zoom_fit, "Shift+Z", own=False)
        vm.addSeparator()
        self.act_snap = add(vm, "snap", self._set_snap, "P", own=False, check=self.settings.get("snap", True))
        self.act_tog = {}
        for k, sc, dflt in (("snapping", "N", True), ("linkage", None, True), ("preview_axis", "S", False)):
            self.act_tog[k] = add(vm, k, lambda on, k=k: self._set_toggle(k, on), sc, own=False,
                                  check=self.settings.get(k, dflt))
        vm.addSeparator()
        add(vm, "set_in", self.set_in, "I")
        add(vm, "set_out", self.set_out, "O")
        add(vm, "clear_inout", self.clear_inout, "Alt+X")
        add(vm, "kf_graph", self.toggle_kf_graph, "Alt+K")
        self.act_half = add(vm, "preview_half", self._set_half, None, check=self.settings.get("half", False))
        vm.addSeparator()
        add(vm, "full_screen", lambda: self.showNormal() if self.isFullScreen() else self.showFullScreen(), "F11",
            own=False)
        hm = QMenu(self)
        hm.addAction("🔄  Check for updates", lambda: self.check_updates(silent=False))
        hm.addAction("🌐  Manual download (saeedai.com)",
                     lambda: QDesktopServices.openUrl(QUrl("https://saeedai.com/free-auto-caption-generator/")))
        hm.addAction("📦  GitHub Releases",
                     lambda: QDesktopServices.openUrl(QUrl("https://github.com/%s/releases" % __import__("acs").GITHUB_REPO)))
        hm.addSeparator()
        hm.addAction("▶  Saeed Bwp (YouTube Channel)", lambda: QDesktopServices.openUrl(QUrl(CHANNEL_URL)))
        hm.addAction("ℹ  About " + APP_NAME, self.show_about_dialog)
        for label, m in ((tr("menu_file"), fm), (tr("menu_edit"), em), (tr("menu_view"), vm), ("Help", hm)):
            b = QToolButton()
            b.setText(label)
            b.setObjectName("menubtn")
            b.setPopupMode(QToolButton.InstantPopup)
            b.setMenu(m)
            btns.append(b)
        return btns

    def zoom_fit(self):
        """The whole edit fits the timeline's width."""
        d = max(1.0, self.duration())
        w = max(200, self.tl_scroll.viewport().width() - 40)
        self.zoom.setValue(self._pps_slider(w / d))
        self.tl_scroll.horizontalScrollBar().setValue(0)

    def _slider_pps(self, v):
        lo, hi = self.tl._min_pps(), self.tl.PPS_MAX
        return lo * (hi / lo) ** (v / 1000.0)

    def _pps_slider(self, pps):
        import math
        lo, hi = self.tl._min_pps(), self.tl.PPS_MAX
        pps = max(lo, min(hi, pps))
        return int(round(1000.0 * math.log(pps / lo) / math.log(hi / lo)))

    def zoom_step(self, d):
        """Zoom in / out a smooth step, keeping the playhead where it is on screen."""
        sb = self.tl_scroll.horizontalScrollBar()
        x = self.tl.x_of(self._t)
        if not (sb.value() <= x <= sb.value() + self.tl_scroll.viewport().width()):
            x = sb.value() + self.tl_scroll.viewport().width() / 2
        self.tl.zoom_at(self.tl.pps * (1.15 if d > 0 else 1 / 1.15), x)

    def _zoom_from_slider(self, v):
        """Coalesced 60-FPS playhead-anchored timeline zoom from the zoom slider."""
        self._pending_zoom_v = int(v)
        if getattr(self, "_zoom_tmr", None) is None:
            self._zoom_tmr = QTimer(self)
            self._zoom_tmr.setSingleShot(True)
            self._zoom_tmr.setInterval(14)
            self._zoom_tmr.timeout.connect(self._apply_pending_zoom)
        if not self._zoom_tmr.isActive():
            self._zoom_tmr.start()

    def _apply_pending_zoom(self):
        v = getattr(self, "_pending_zoom_v", None)
        if v is None:
            return
        sb = self.tl_scroll.horizontalScrollBar()
        x = self.tl.x_of(self._t)
        if not (sb.value() <= x <= sb.value() + self.tl_scroll.viewport().width()):
            x = sb.value() + self.tl_scroll.viewport().width() / 2
        # Anchor zoom on playhead without fighting slider signals
        self.tl.blockSignals(True)
        self.tl.zoom_at(self._slider_pps(v), x)
        self.tl.blockSignals(False)
        if hasattr(self, "cat_ph"):
            self.cat_ph.sync_pos()

    def _zoom_sync(self, pps):
        self.zoom.blockSignals(True)
        self.zoom.setValue(self._pps_slider(pps))
        self.zoom.blockSignals(False)

    def _set_toggle(self, key, on):
        """Auto snapping (N) / linkage / preview axis (S): toolbar button and View menu stay in step."""
        on = bool(on)
        self.settings[key] = on
        save_settings(self.settings)
        for w in ((getattr(self, "tog", {}) or {}).get(key), (getattr(self, "act_tog", {}) or {}).get(key)):
            if w is not None and w.isChecked() != on:
                w.blockSignals(True)
                w.setChecked(on)
                w.blockSignals(False)
        if key == "snapping":
            self.tl.snapping = on
        elif key == "preview_axis":
            self.tl.preview_axis = on
            if not on:
                self.tl._hover_off()
        elif key == "linkage":
            self.linkage = on
        elif key == "waveform":
            self.tl.show_waveform = on
            self.tl.update()
        elif key == "cat_playhead":
            if hasattr(self, "cat_ph"):
                self.cat_ph.set_enabled(on)
        elif key == "safe_zone":
            self.view.safe_zone = on
            self.view.update()
        self.status.setText("%s: %s" % (tr(key), tr("sw_on" if on else "sw_off")))

    def set_mode(self, mode):
        """Cursor mode: select (A) / blade (B) / select leftward ([) / select rightward (])."""
        self.tl.set_mode(mode)
        for m, (a, icon) in getattr(self, "mode_acts", {}).items():
            a.setChecked(m == self.tl.mode)
        for m, b in getattr(self, "mode_btns", {}).items():
            b.blockSignals(True)
            b.setChecked(m == self.tl.mode)
            b.blockSignals(False)
        if getattr(self, "mode_btn", None) is not None and self.tl.mode in getattr(self, "mode_acts", {}):
            self.mode_btn.setToolTip(tr("mode_" + self.tl.mode))
        if self.tl.mode != "select":
            self.status.setText(tr("mode_" + self.tl.mode))

    def _track_locked(self, key):
        return bool((getattr(self, "tl", None) and (self.tl.flags.get(key) or {}).get("lock")))

    def _selected_video_track(self):
        kind, i = getattr(self, "csel", ("", -1))
        if kind == "a" and 0 <= i < len(self.aclips) and self.aclips[i].get("vt"):
            return int(self.aclips[i]["vt"])
        return 0

    def close_video_gaps(self, vt=None):
        """Close empty gaps on the selected video track (or main track) without altering audio or captions."""
        vt = self._selected_video_track() if vt is None else int(vt)
        tkey = "main" if vt == 0 else "v%d" % vt
        if self._track_locked(tkey):
            self.status.setText("🔒 Track is locked")
            return False
        if not Q.video_track_gaps(self.clips, self.aclips, vt):
            return False
        self.push_undo()
        Q.close_video_track_gaps(self.clips, self.aclips, vt)
        self._seq_changed(keep_player=True)
        self.status.setText("🧲 Closed gaps on %s" % ("V1" if vt == 0 else "V%d" % (vt + 1)))
        return True

    def _set_snap(self, on):
        on = bool(on)
        # If Ripple is ON and gaps exist on the selected video track, clicking closes gaps first
        if not on and self.tl.snap:
            vt = self._selected_video_track()
            tkey = "main" if vt == 0 else "v%d" % vt
            if not self._track_locked(tkey) and Q.video_track_gaps(self.clips, self.aclips, vt):
                if hasattr(self, "snap_btn"):
                    self.snap_btn.blockSignals(True)
                    self.snap_btn.setChecked(True)
                    self.snap_btn.blockSignals(False)
                self.close_video_gaps(vt)
                return
        self.settings["snap"] = on
        save_settings(self.settings)
        self.tl.snap = on
        if hasattr(self, "snap_btn"):
            self.snap_btn.blockSignals(True)
            self.snap_btn.setChecked(on)
            self.snap_btn.blockSignals(False)
            self._snap_look(on)
        if on:
            self.close_video_gaps(self._selected_video_track())

    def _snap_look(self, on):
        """Ripple / Close Gap button: cyan outline when On, muted when Off."""
        self.snap_btn.setToolTip(
            "Ripple / Close Gap: %s  (P)\nON: auto-close video gaps on delete (keeps audio & captions).\n"
            "Click when gaps exist to close gaps on the selected video track." % tr("sw_on" if on else "sw_off"))

    def _set_half(self, on):
        self.settings["half"] = bool(on)
        save_settings(self.settings)
        self.view.half = bool(on)
        self.view.update()

    def _left(self):
        f, v = panel()
        f.setObjectName("panelLeft")
        from .tlicons import nav_check_icon
        bar_w = QWidget()
        bar_w.setStyleSheet("background:#13161C;border-bottom:1px solid #202630;border-top-left-radius:8px;border-top-right-radius:8px;")
        tabs = QHBoxLayout(bar_w)
        tabs.setContentsMargins(4, 4, 4, 4)
        self.tab_group = QButtonGroup(self)
        self.left_stack = QStackedWidget()
        self.TABS = [("▶", "media"), ("⛶", "broll"), ("♫", "audio"), ("♪", "sfx"), ("T", "text"), ("☆", "stickers"),
                     ("⧓", "transitions"), ("✦", "effects"),
                     ("✎", "captions"), ("☊", "voice"), ("⬢", "models"), ("🤖", "ai")]
        tabs.setSpacing(1)
        for i, (_icon, key) in enumerate(self.TABS):
            if i > 0:
                sep = QFrame()
                sep.setObjectName("tabsep")
                sep.setFixedSize(1, 26)
                tabs.addWidget(sep, 0, Qt.AlignVCenter)
            b = QToolButton()
            b.setText(tr("tab_" + key))
            _short = {"Transitions": "Trans", "Stickers": "Stick", "Captions": "Capt", "Effects": "FX",
                      "Models": "Model", "Sounds": "SFX", "B-roll": "B-roll", "AI Editor": "AI"}.get(b.text())
            if _short:
                b.setProperty("shortText", _short)
            b.setIcon(nav_check_icon(key, size=19))
            b.setIconSize(QSize(19, 19))
            b.setCheckable(True)
            b.setObjectName("tabbtn")
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setMinimumHeight(50)
            self.tab_group.addButton(b, i)
            tabs.addWidget(b)
        tabs.addStretch(1)
        self.tab_group.idClicked.connect(self._left_tab)
        tab_sa = QScrollArea()
        tab_sa.setWidget(bar_w)
        tab_sa.setWidgetResizable(True)
        tab_sa.setFrameShape(QFrame.NoFrame)
        tab_sa.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        tab_sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        tab_sa.setFixedHeight(60)
        v.addWidget(tab_sa)
        from .design_system import ResponsiveToolButtons
        self._tab_compactor = ResponsiveToolButtons(tab_sa, [self.tab_group.button(i) for i in range(len(self.TABS))])
        # no hard-coded minimum: the panel's minimum is the widest page's real minimum, so the splitter
        # can never squeeze a page into clipping
        line = QFrame()
        line.setObjectName("tabline")
        line.setFixedHeight(1)
        v.addWidget(line)
        self.layer_editors = []
        pages = {"media": self._media_page, "broll": self._broll_page, "audio": self._audio_page, "sfx": self._sfx_page, "text": self._text_page,
                 "stickers": self._stickers_page, "transitions": self._transitions_page, "effects": self._fx_page,
                 "captions": self._captions_page, "voice": self._voice_page, "models": self._models_page,
                 "ai": self._ai_page}
        from .design_system import scroll_page
        for icon, key in self.TABS:
            self.left_stack.addWidget(scroll_page(pages[key]()))
        v.addWidget(self.left_stack, 1)
        self._tab("captions")
        return f

    def _tab(self, key):
        i = [k for _, k in self.TABS].index(key)
        self.tab_group.button(i).setChecked(True)
        self._left_tab(i)

    def _ai_page(self):
        from .ui_ai import AIEditorPanel
        self.ai_panel = AIEditorPanel(self)
        return self.ai_panel

    def _left_tab(self, i):
        for mp in (getattr(self, "bin_player", None), getattr(self, "st_player", None)):
            if mp is not None:
                mp.player.pause()
        if getattr(self, "sfx_prev", None) is not None:
            self.sfx_prev.stop()
        if getattr(self, "audio_prev", None) is not None:
            self.audio_prev.stop()
        self.left_stack.setCurrentIndex(i)
        fade_in(self.left_stack.currentWidget())
        key = self.TABS[i][1]
        if key == "voice":
            self.refresh_voice()
        if key == "models":
            self.refresh_models()
        if key in ("text", "stickers"):
            self._layers_refresh()

    # ------------------------------------------------------------------ section helper
    def _section(self, v, title, hint=None):
        lb = QLabel(title)
        lb.setObjectName("h3")
        v.addWidget(lb)
        if hint:
            hl = QLabel(hint)
            hl.setObjectName("hint")
            hl.setWordWrap(True)
            v.addWidget(hl)

    def _scroll_page(self):
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(8)
        sa.setWidget(w)
        return sa, v

    # Audio, Sounds, Texts, and Stickers pages are provided by WorkspacesMixin (acs/ui_workspaces.py)
    def _layer_editor(self):
        """List of the layers + the selected one's settings (same data in the Text and Stickers tabs)."""
        box = QFrame()
        box.setObjectName("card")
        v = QVBoxLayout(box)
        v.setContentsMargins(8, 8, 8, 8)
        lb = QLabel(tr("layers"))
        lb.setObjectName("h3")
        v.addWidget(lb)
        hint = QLabel(tr("layers_tip"))
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        ed = {}
        ed["list"] = QListWidget()
        ed["list"].setMaximumHeight(120)
        v.addWidget(ed["list"])
        ed["text"] = QLineEdit()
        ed["text"].setPlaceholderText(tr("text_ph"))
        ed["size"] = QSlider(Qt.Horizontal)
        ed["size"].setRange(20, 300)
        ed["color"] = QPushButton(tr("color"))
        ed["bg"] = QPushButton(tr("background"))
        ed["s"] = QPushButton("⇤ " + tr("start_here"))
        ed["e"] = QPushButton(tr("end_here") + " ⇥")
        ed["all"] = QPushButton("↔ " + tr("whole_video"))
        ed["del"] = QPushButton("🗑 " + tr("delete"))
        ed["time"] = QLabel("")
        ed["time"].setObjectName("hint")
        f = QFormLayout()
        f.addRow(tr("text"), ed["text"])
        f.addRow(tr("size"), ed["size"])
        v.addLayout(f)
        v.addLayout(h(ed["color"], ed["bg"], "stretch", ed["del"]))
        v.addWidget(ed["time"])
        v.addLayout(h(ed["s"], ed["e"], ed["all"]))
        ed["list"].currentRowChanged.connect(lambda r, ed=ed: self._layer_pick(ed, r))
        ed["text"].textEdited.connect(lambda t: self._layer_set("text", t))
        ed["size"].valueChanged.connect(lambda x: self._layer_set("size", x / 100.0))
        ed["size"].sliderPressed.connect(self.push_undo)
        ed["color"].clicked.connect(lambda: self._layer_color("color"))
        ed["bg"].clicked.connect(lambda: self._layer_color("bg"))
        ed["s"].clicked.connect(lambda: self._layer_time("s"))
        ed["e"].clicked.connect(lambda: self._layer_time("e"))
        ed["all"].clicked.connect(lambda: self._layer_time("all"))
        ed["del"].clicked.connect(self.del_layer)
        self.layer_editors.append(ed)
        return box

    # ------------------------------------------------------------------ Transitions
    def _transitions_page(self):
        from . import transitions as TR
        outer = QWidget()
        hl = QHBoxLayout(outer)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(10)

        # Left Category Sidebar (scrollable, green active highlight)
        from .design_system import SIDEBAR_W, fav_btn_css, icon_btn_css, sidebar_css, sort_combo_css
        self.tr_side = QListWidget()
        self.tr_side.setFixedWidth(SIDEBAR_W)
        self.tr_side.setStyleSheet(sidebar_css())
        side_defs = [
            ("all", "⊞  All Transitions"),
            ("Basic", "◻  Basic"),
            ("Wipe", "◫  Wipe"),
            ("Slide", "⇄  Slide"),
            ("Shape", "◇  Shape"),
            ("Motion", "◎  Motion"),
            ("favorites", "★  Favorites"),
            ("recent", "◔  Recent"),
        ]
        self._tr_side_keys = [k for k, _ in side_defs]
        for k, lbl in side_defs:
            it = QListWidgetItem(lbl)
            it.setData(Qt.UserRole, k)
            self.tr_side.addItem(it)
        hl.addWidget(self.tr_side)

        # Center Transitions Library
        center = QWidget()
        cv = QVBoxLayout(center)
        cv.setContentsMargins(2, 2, 2, 2)
        cv.setSpacing(8)

        # Shared library header (search, favorites, sort, grid size). Categories live in the sidebar only.
        from .usage_tracker import SORT_OPTIONS, USAGE
        thdr = LibraryHeader("⧓  " + tr("transitions"),
                             "Drag a transition to the cut between two clips, or click to apply to the selected cut.",
                             search_ph="Search transitions...", grid_sz=self.settings.get("trans_grid_sz", "md"),
                             reset_tip="Reset Usage History for Transitions")
        self.tr_header = thdr
        self.tr_search = thdr.search_in
        self.tr_fav_btn = thdr.fav_btn
        self.tr_sort_box = thdr.sort_box
        self._tr_grid_btns = thdr.size_group
        self.tr_cats = QButtonGroup(self)
        self._tr_cat_btns = {}  # duplicate category chips removed (the sidebar is the category navigation)
        cv.addWidget(thdr)
        self.tr_sort_box.currentIndexChanged.connect(
            lambda _i: (setattr(self.tr_grid, "_sort_mode", self.tr_sort_box.currentData() or "most_used"), self.tr_grid.refresh())
        )
        thdr.reset_usage_requested.connect(lambda: self._ws_reset_usage("transition", "Transitions", self.tr_grid.refresh))
        thdr.grid_size_changed.connect(lambda s: (
            self.settings.__setitem__("trans_grid_sz", s),
            save_settings(self.settings),
            self.tr_grid.set_grid_size(s),
        ))

        self.tr_grid = TransGrid()
        self.tr_grid.set_favs(self.settings.get("trans_favs") or [])
        self.tr_grid.set_recents(self.settings.get("trans_recent") or [])
        self.tr_grid.set_grid_size(self.settings.get("trans_grid_sz", "md"))
        self.tr_grid.itemClicked.connect(lambda it: self.add_transition(it.data(Qt.UserRole)))
        self.tr_grid.apply_requested.connect(self.add_transition)
        self.tr_grid.fav_toggled.connect(self._toggle_trans_fav)
        cv.addWidget(self.tr_grid, 1)

        def _select_cat(cat):
            if cat in self._tr_cat_btns:
                self._tr_cat_btns[cat].setChecked(True)
            else:
                for b in self._tr_cat_btns.values():
                    b.setChecked(False)
            if cat in self._tr_side_keys:
                self.tr_side.blockSignals(True)
                self.tr_side.setCurrentRow(self._tr_side_keys.index(cat))
                self.tr_side.blockSignals(False)
            self.tr_grid.fill(cat=cat)

        for cat, b in self._tr_cat_btns.items():
            b.clicked.connect(lambda _=False, c=cat: _select_cat(c))
        self.tr_side.currentRowChanged.connect(
            lambda r: _select_cat(self._tr_side_keys[r]) if 0 <= r < len(self._tr_side_keys) else None
        )
        self.tr_search.textChanged.connect(lambda txt: self.tr_grid.fill(q=txt))
        self.tr_fav_btn.toggled.connect(lambda on: self.tr_grid.fill(fav_only=on))
        self.tr_side.setCurrentRow(0)

        # Compact bottom quick-apply row (Phase 14: Transcription/Transition Zoom controls removed from UI)
        bot = QHBoxLayout()
        bot.setSpacing(6)
        dlbl = QLabel(tr("trans_len") + ":")
        dlbl.setStyleSheet("color:#94a3b8;font-size:11px;")
        self.tr_len = QComboBox()
        for d in (0.3, 0.5, 0.8, 1.0, 1.2, 1.5, 2.0, 3.0, 4.0, 5.0):
            self.tr_len.addItem("%.1f s" % d, d)
        self.tr_len.setCurrentIndex(1)
        self.tr_len.setFixedWidth(74)
        b_all = QPushButton(tr("trans_all"))
        b_all.clicked.connect(self.transition_all)
        b_rnd = QPushButton(tr("trans_random"))
        b_rnd.clicked.connect(lambda: self.transition_all(random_=True))
        b_clr = QPushButton(tr("trans_remove_all"))
        b_clr.clicked.connect(lambda: self.apply_all("trans", None))
        bot_w = flow_row(hgroup(dlbl, self.tr_len), b_all, b_rnd, b_clr)
        cv.addWidget(bot_w)

        hl.addWidget(center, 1)
        return outer

    def _toggle_trans_fav(self, tid):
        favs = list(self.settings.get("trans_favs") or [])
        if tid in favs:
            favs.remove(tid)
        else:
            favs.append(tid)
        self.settings["trans_favs"] = favs
        save_settings(self.settings)
        self.tr_grid.set_favs(favs)

    def _cut_target_ex(self):
        """Return (kind, idx) for selected V2+ overlay clip cut OR V1 main track cut."""
        kind, i = self.csel
        if kind == "a" and 0 <= i < len(self.aclips) and self.aclips[i].get("vt"):
            return "a", i
        return "v", self._cut_target()

    def _cut_target(self):
        """The clip whose start (cut) gets the transition: selected clip (or playhead cut), or clip 0 if single clip."""
        if not self.clips:
            return -1
        if len(self.clips) == 1:
            return 0
        kind, i = self.csel
        if kind != "v" or not (0 <= i < len(self.clips)):
            i, _ = Q.locate(self.clips, self._t)
            st = Q.starts(self.clips)
            if i + 1 < len(self.clips) and st[i + 1] - self._t < self._t - st[i]:
                i += 1
        return max(1, i)

    def add_transition(self, tid, clip_idx=None, clip_kind=None):
        if clip_kind is None and clip_idx is None:
            tkind, ti = self._cut_target_ex()
        else:
            tkind = clip_kind or "v"
            ti = clip_idx if clip_idx is not None else -1
        lst = self.aclips if tkind == "a" else self.clips
        if not lst or not (0 <= ti < len(lst)):
            QMessageBox.information(self, tr("app"), tr("trans_need_cut"))
            return
        self.push_undo()
        from . import transitions as TR
        meta = TR.describe(tid)
        c = lst[ti]
        c["trans"] = tid
        c["trans_d"] = float(self.tr_len.currentData())
        c["trans_dir"] = meta["default_dir"]
        c["trans_ease"] = 0.60
        c["trans_intensity"] = 1.0
        c["trans_feather"] = 0.30 if meta["has_feather"] else 0.0
        c["trans_reverse"] = False

        rec = [x for x in (self.settings.get("trans_recent") or []) if x != tid]
        rec.insert(0, tid)
        self.settings["trans_recent"] = rec[:20]
        save_settings(self.settings)
        if hasattr(self, "tr_grid"):
            self.tr_grid.set_recents(self.settings["trans_recent"])

        if tkind == "a":
            vt_k = int(c.get("vt") or 0)
            prev_a = next((b for b in self.aclips if b is not c and int(b.get("vt") or 0) == vt_k
                           and abs((float(b["start"]) + Q.dur(b)) - float(c["start"])) <= 0.15), None)
            if prev_a is not None:
                self._last_pic(prev_a, wait=False)
            self._clip_frame_at(c, c["in"], wait=False)
            t0 = float(c["start"])
        else:
            if ti > 0:
                self._last_pic(self.clips[ti - 1], wait=False)
            self._clip_frame_at(c, c["in"], wait=False)
            t0 = Q.starts(self.clips)[ti]
        self._seq_changed(keep_player=True)
        self.seek(t0 + Q.trans_len(c) * 0.5)  # shows the middle of the transition
        tip = "  (Split clip to place between scenes)" if tkind == "v" and ti == 0 and len(self.clips) == 1 else ""
        self.status.setText("✔ %s  →  %s%s" % (TR.name(tid), fmt_time(t0), tip))
        from .usage_tracker import USAGE
        USAGE.record("transition", tid)
        if hasattr(self, "tr_grid"):
            self.tr_grid.refresh()
        self.show_transition_ex(tkind, ti)
        if self.settings.get("trans_preview_apply", True) and not getattr(self, "_playing", False):
            QTimer.singleShot(50, lambda _t0=t0, _d=Q.trans_len(c): self._preview_current_transition(_t0, _d))

    def transition_all(self, random_=False):
        import random
        from . import transitions as TR
        it = self.tr_grid.currentItem()
        tid = it.data(Qt.UserRole) if it is not None else "xfade"

        # If multiple clips are marked/selected on timeline (e.g. all B-roll clips), target those;
        # otherwise target ALL cuts across V1 (clips[1:]) AND V2+ B-roll/overlay clips!
        targets = []
        msel = getattr(self, "tl", None) and getattr(self.tl, "msel", None)
        if msel:
            v_sel = [self.clips[i] for i, x in enumerate(self.clips)
                     if ("v", id(x)) in msel and not Q.is_blank(x) and (i > 0 or len(self.clips) == 1)]
            a_sel = [x for x in self.aclips if ("a", id(x)) in msel and x.get("vt")]
            targets = v_sel + a_sel
        if not targets:
            v_all = [x for x in self.clips[1:] if not Q.is_blank(x)]
            a_all = [x for x in self.aclips if x.get("vt")]
            targets = v_all + a_all
        if not targets:
            QMessageBox.information(self, tr("app"), tr("trans_need_cut"))
            return
        self.push_undo()
        pool = [t[0] for t in TR.LIST if t[2] in ("Basic", "Wipe", "Slide", "Shape", "Motion")
                and t[0] not in ("pixelize", "dissolve", "fadegrays", "hblur")]
        d = float(self.tr_len.currentData())
        last = None
        for c in targets:
            t = tid
            if random_:
                t = random.choice([x for x in pool if x != last])
                last = t
            c["trans"], c["trans_d"] = t, d
        self._seq_changed(keep_player=True)
        self.status.setText("✔ " + tr("applied"))

    def auto_zoom(self):
        if not self.clips:
            QMessageBox.information(self, tr("app"), tr("no_media"))
            return
        if not self.caps:
            QMessageBox.information(self, tr("app"), tr("autozoom_need_caps"))
            return
        self.push_undo()
        n = Q.auto_punch(self.clips, self.caps, self.az_level.currentData(), self.az_every.currentData())
        self._seq_changed(keep_player=True)
        self.status.setText("✔ " + tr("autozoom_done") % n)

    def auto_zoom_clear(self):
        if not any(c.get("punch") for c in self.clips):
            return
        self.push_undo()
        Q.clear_punch(self.clips)
        self._seq_changed(keep_player=True)
        self.status.setText("✔ " + tr("applied"))

    def apply_all(self, key, val):
        if not self.clips and not self.aclips:
            return
        self.push_undo()
        for k, c in enumerate(self.clips):
            if key == "trans" and k == 0:
                continue
            v = val
            if val == "alt":
                v = "in" if k % 2 == 0 else "out"
            if v is None:
                c.pop(key, None)
                if key == "trans":
                    for tk in ("trans_d", "trans_dir", "trans_ease", "trans_intensity", "trans_feather", "trans_reverse"):
                        c.pop(tk, None)
            else:
                c[key] = v
        if key == "trans" and val is None:
            for a in self.aclips:
                for tk in ("trans", "trans_d", "trans_dir", "trans_ease", "trans_intensity", "trans_feather", "trans_reverse"):
                    a.pop(tk, None)
        self._seq_changed(keep_player=True)
        self.status.setText("✔ " + tr("applied"))

    # ------------------------------------------------------------------ layers: data
    def _layers_all(self):
        return self.ov["layers"]

    def add_layer(self, kind, **kw):
        if not self.clips:
            QMessageBox.information(self, tr("app"), tr("no_media"))
            return
        self.push_undo()
        lay = O.new_layer(kind, self.cur_t(), self.duration(), **kw)
        t = self.cur_t()  # not right on top of one that shows at the same time
        for _ in range(8):
            if not any(abs(l["x"] - lay["x"]) < 0.05 and abs(l["y"] - lay["y"]) < 0.05 and l["s"] <= t < l["e"]
                       for l in self.ov["layers"]):
                break
            lay["y"] = min(0.92, lay["y"] + 0.1)
        self.ov["layers"].append(lay)
        self.cur_layer = lay["id"]
        self._layers_changed()
        if hasattr(self, "details_tabs") and hasattr(self, "layer_det_w"):
            self.details_tabs.setCurrentWidget(self.layer_det_w)

    def add_logo(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("logo"), self.settings.get("last_dir", ""),
                                           "Images (*.png *.jpg *.jpeg *.webp)")
        if p:
            self.add_layer("logo", img=p)

    def _cur_layer(self):
        for l in self.ov["layers"]:
            if l["id"] == getattr(self, "cur_layer", None):
                return l
        return None

    def _layer_set(self, key, val):
        if getattr(self, "_layer_sync", False):
            return
        l = self._cur_layer()
        if l is None:
            return
        if key == "text" and not getattr(self, "_typing_layer", False):
            self.push_undo()
            self._typing_layer = True
            QTimer.singleShot(1500, lambda: setattr(self, "_typing_layer", False))
        l[key] = val
        self._layers_changed(lists=key != "size" and key != "text")
        if key == "text":
            self._layers_refresh(keep_text=True)

    def _layer_color(self, key):
        l = self._cur_layer()
        if l is None:
            return
        c = QColorDialog.getColor(QColor(l.get(key) or "#FFFFFF"), self, tr("color"))
        if c.isValid():
            self.push_undo()
            l[key] = c.name()
            self._layers_changed()

    def _layer_time(self, which):
        l = self._cur_layer()
        if l is None:
            return
        self.push_undo()
        t = self.cur_t()
        if which == "s":
            l["s"] = t
            l["e"] = max(l["e"], t + 0.5)
        elif which == "e":
            l["e"] = max(l["s"] + 0.2, t)
        else:
            l["s"], l["e"] = 0.0, self.duration()
        self._layers_changed()

    def del_layer(self):
        l = self._cur_layer()
        if l is None:
            return
        self.push_undo()
        self.ov["layers"] = [x for x in self.ov["layers"] if x is not l]
        self.cur_layer = None
        self._layers_changed()

    def _layer_pick(self, ed, r):
        if getattr(self, "_layer_sync", False):
            return
        ls = self.ov["layers"]
        self.cur_layer = ls[r]["id"] if 0 <= r < len(ls) else None
        l = self._cur_layer()
        if l is not None:
            self.seek(max(l["s"], min(self.cur_t(), l["e"] - 0.05)))
        self._layers_refresh()

    def _layers_changed(self, lists=True):
        if lists:
            self._layers_refresh()
        self.view.update()
        self.autosave()

    def _items_edited(self):
        """An effect / text / sticker bar was moved or made longer on the timeline."""
        if hasattr(self, "view") and hasattr(self.view, "_fx_cache"):
            self.view._fx_cache.clear()
        self.fx_refresh()
        self._layers_refresh()
        self.view.update()
        self.autosave()

    def _item_picked(self, kind, iid):
        self.focus_kind = "item"
        if kind == "fx":
            items = self.fx_items()
            e = next((x for x in items if x["id"] == iid), None)
            if hasattr(self, "view"):
                self.view.sel_fx_id = str(iid) if e is not None else None
                self.view.sel_layer = -1
                self.view.drag_state = "EFFECT_SELECTED" if e is not None else "IDLE"
                self.view.update()
            if e is not None and hasattr(self, "tl"):
                self.tl.isel = ("fx", e)
            if hasattr(self, "fx_list") and self.fx_list.count() != len(items):
                self.fx_refresh(select=e)
            elif e is not None and hasattr(self, "fx_list"):
                self.fx_list.setCurrentRow(items.index(e))
            self._fx_det_sync(iid)
            if hasattr(self, "details_tabs") and hasattr(self, "_fx_det_w"):
                self.details_tabs.setCurrentWidget(self._fx_det_w)
                self._set_details_context("effect", str(e.get("id", "")) if e else "")
            return
        self.cur_layer = iid
        self._layers_refresh()
        if iid and hasattr(self, "details_tabs") and hasattr(self, "layer_det_w"):
            self.details_tabs.setCurrentWidget(self.layer_det_w)
            self._set_details_context("layer")

    def _layers_refresh(self, keep_text=False):
        if not hasattr(self, "ov"):
            return
        if hasattr(self, "tl"):
            self.tl.set_items(self.fx_items(), self.ov["layers"])
        self._layer_sync = True
        ls = self.ov["layers"]
        cur = self._cur_layer()
        icon = {"text": "T", "title": "▭", "ticker": "▤", "logo": "🖼", "subscribe": "🔔", "arrow": "➜", "emoji": ""}
        for ed in self.layer_editors:
            ed["list"].clear()
            for l in ls:
                name = l.get("text") or os.path.basename(l.get("img") or "") or tr(l["kind"])
                ed["list"].addItem("%s  %s   %s–%s" % (icon.get(l["kind"], ""), name.replace("\n", " ")[:28],
                                                       fmt_time(l["s"], cs=False), fmt_time(l["e"], cs=False)))
            if cur is not None:
                ed["list"].setCurrentRow(ls.index(cur))
            for k in ("text", "size", "color", "bg", "s", "e", "all", "del"):
                ed[k].setEnabled(cur is not None)
            if cur is not None:
                if not keep_text:
                    ed["text"].setText(cur.get("text", ""))
                ed["text"].setEnabled(cur["kind"] in ("text", "title", "subscribe", "emoji"))
                ed["size"].setValue(int(round(cur.get("size", 1.0) * 100)))
                ed["bg"].setEnabled(cur["kind"] in ("text", "title"))
                ed["time"].setText("%s  %s – %s" % (tr("shown"), fmt_time(cur["s"]), fmt_time(cur["e"])))
            else:
                ed["time"].setText("")
        if hasattr(self, "_sync_layer_det"):
            self._sync_layer_det()
        pb = self.ov.get("progress") or {}
        if hasattr(self, "pb_on"):
            self.pb_on.setChecked(bool(pb.get("on")))
            self.pb_top.setChecked(bool(pb.get("top")))
            self.ch_list.clear()
            for c in sorted(self.ov["chapters"], key=lambda c: c["t"]):
                self.ch_list.addItem("%s   %s" % (fmt_time(c["t"], cs=False), c["title"]))
        self._layer_sync = False

    def _pb_set(self, key, val):
        if getattr(self, "_layer_sync", False):
            return
        self.push_undo()
        self.ov.setdefault("progress", {"color": "#5BFF3A"})[key] = val
        self._layers_changed(lists=False)

    def _pb_color(self):
        pb = self.ov.setdefault("progress", {"color": "#5BFF3A"})
        c = QColorDialog.getColor(QColor(pb.get("color") or "#5DC387"), self, tr("color"))
        if c.isValid():
            self.push_undo()
            pb["color"] = c.name()
            self._layers_changed(lists=False)

    def add_chapter(self):
        if not self.clips:
            return
        t = self.cur_t()
        title, ok = QInputDialog.getText(self, tr("chapters"), tr("chapter_name") + "  (%s)" % fmt_time(t, cs=False))
        if ok and title.strip():
            self.push_undo()
            self.ov["chapters"].append({"t": round(t, 2), "title": title.strip()})
            self._layers_changed()

    def del_chapter(self):
        r = self.ch_list.currentRow()
        cs = sorted(self.ov["chapters"], key=lambda c: c["t"])
        if 0 <= r < len(cs):
            self.push_undo()
            self.ov["chapters"].remove(cs[r])
            self._layers_changed()

    def copy_chapters(self):
        if not self.ov["chapters"]:
            return
        QApplication.clipboard().setText(O.chapters_text(self.ov["chapters"]))
        self.status.setText("✔ " + tr("chapters_copied"))

    def overlay_state(self):
        return copy.deepcopy(self.ov)

    @staticmethod
    def _is_below_broll_layer(lay):
        if lay.get("below_cap"):
            return True
        vt = lay.get("vtrack")
        return vt is not None and int(vt) <= 0

    def _draw_overlays_below(self, p, t, W, H):
        O.draw_all(p, self.ov, t, W, H, self.duration(),
                   layer_filter=self._is_below_broll_layer, include_extras=False)

    def _draw_overlays(self, p, t, W, H):
        O.draw_all(p, self.ov, t, W, H, self.duration(),
                   layer_filter=lambda lay: not self._is_below_broll_layer(lay), include_extras=True)

    def _layer_at(self, vpos):
        """Top-most layer under the mouse (video coordinates), only those visible now."""
        t = self.cur_t()
        W, H = self.view.W, self.view.H
        for l in reversed(self.ov["layers"]):
            if l["s"] <= t < l["e"] and O.layer_rect(l, W, H).adjusted(-10, -10, 10, 10).contains(vpos):
                return l
        return None

    def _layer_drag(self, phase, vpos, off):
        W, H = self.view.W, self.view.H
        if phase == "press":
            l = self._layer_at(vpos)
            if l is None:
                return None
            self.push_undo()
            self.cur_layer = l["id"]
            self._layers_refresh()
            return (vpos.x() - l["x"] * W, vpos.y() - l["y"] * H)
        l = self._cur_layer()
        if l is None:
            return None
        if phase == "move":
            l["x"] = max(0.0, min(1.0, (vpos.x() - off[0]) / W))
            l["y"] = max(0.0, min(1.0, (vpos.y() - off[1]) / H))
            if abs(l["x"] - 0.5) < 0.015:
                l["x"] = 0.5
            self.view.update()
        else:
            self.autosave()
        return off

    # ------------------------------------------------------------------ audio tools
    def add_music(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("add_music"), self.settings.get("last_dir", ""), MEDIA_FILTER)
        if not p:
            return
        info = media.probe(p)
        if not info["has_audio"]:
            QMessageBox.information(self, tr("app"), tr("no_audio"))
            return
        self.push_undo()
        a = Q.make_aclip(p, info, 0.0)
        base_tot = Q.video_total(self.clips, self.aclips) if Q.real(self.clips) else Q.main_total(self.clips)
        if base_tot > 0.05:
            a["out"] = min(a["out"], base_tot)
        a["vol"] = 0.35
        a["music"] = True
        self.aclips.append(a)
        self._bin_add(p)
        self._seq_changed(keep_player=True)
        self.audio_log.setText("✔ " + tr("music_added"))

    def remove_silences(self):
        if not self.clips or self.busy:
            return
        self.settings.update(sil_len=self.sil_len.value(), sil_db=self.sil_db.value())
        save_settings(self.settings)
        clips = copy.deepcopy(self.clips)
        mn, db = self.sil_len.value(), self.sil_db.value()
        self.audio_log.setText(tr("working"))
        br = Bridge()
        br.done.connect(self._silences_found)
        br.failed.connect(lambda m: self.audio_log.setText("✖ " + m[:200]))
        self._sil_bridge = br
        run_bg(lambda: A.find_silences(clips, min_len=mn, noise_db=db), br)

    def _silences_found(self, ranges):
        self._cut(ranges, "silence_done")

    def _cut(self, ranges, msg):
        if not ranges:
            self.audio_log.setText(tr("nothing_found"))
            return
        before = Q.main_total(self.clips)
        self.push_undo()
        old = copy.deepcopy(self.clips)
        self.clips = Q.cut_ranges(self.clips, ranges)
        self.caps = Q.remap_captions(old, self.clips, self.caps)
        self.caps = A.drop_filler_words(self.caps) if msg == "fillers_done" else self.caps
        self._seq_changed()
        saved = before - Q.main_total(self.clips)
        self.audio_log.setText("✔ " + tr(msg) % (len(ranges), saved))

    def remove_fillers(self):
        if not self.caps:
            QMessageBox.information(self, tr("app"), tr("fillers_need_caps"))
            return
        self._cut(A.find_fillers(self.caps), "fillers_done")

    def clean_voice(self, all_clips=False):
        """Cleaned copies of the sound (the original files are never changed)."""
        if self.busy or not self.clips:
            return
        if all_clips:
            todo = [("v", i) for i, c in enumerate(self.clips) if c["info"].get("has_audio") and not c.get("detached")]
            todo += [("a", i) for i, a in enumerate(self.aclips) if not a.get("music") and not a.get("clean")]
        else:
            kind, i = self.csel
            if i < 0:
                QMessageBox.information(self, tr("app"), tr("pick_clip"))
                return
            todo = [(kind, i)]
        if not todo:
            return
        self.push_undo()
        # video clips: their sound becomes its own piece first (Detach audio), then that piece is cleaned
        for kind, i in sorted(todo, key=lambda x: x[0] == "a"):
            if kind == "v":
                self.detach_audio(i, undo=False)
        targets = [a for a in self.aclips if not a.get("music") and not a.get("clean")] if all_clips else \
            ([self.aclips[-1]] if todo[0][0] == "v" else [self.aclips[todo[0][1]]])
        from . import voicefx as VF
        jobs = []
        for a in targets:  # under a changed voice: clean the original sound, the voice is made again after
            src_, st_, ln_ = VF.source_of(a)
            jobs.append((a["id"], src_, st_, st_ + ln_))
        self.audio_log.setText(tr("working"))
        self.status.setText(tr("working"))
        br = Bridge()
        br.done.connect(self._cleaned)
        br.failed.connect(lambda m: self.audio_log.setText("✖ " + m[:200]))
        self._clean_bridge = br
        folder = os.path.join(PROJECTS, self.pid or "_", "audio")

        def job():
            os.makedirs(folder, exist_ok=True)
            out = []
            for aid, src, a, b in jobs:
                f = os.path.join(folder, "clean_%s.wav" % aid)
                A.clean_voice(src, f, a, b - a)
                out.append((aid, f))
            return out
        run_bg(job, br)

    def _cleaned(self, res):
        from . import voicefx as VF
        redo = []
        for aid, f in res:
            for a in self.aclips:
                if a["id"] == aid:
                    vp = a.pop("voice", None)
                    a["src"], a["out"], a["in"] = f, a["out"] - a["in"], 0.0
                    a["clean"] = True
                    a["info"] = media.probe(f)
                    if vp:
                        redo.append((aid, VF.norm(vp)))
        self._seq_changed(keep_player=True)
        if redo:
            self._vf_run(redo)
        self.audio_log.setText("✔ " + tr("cleaned") % len(res))
        self.status.setText("✔ " + tr("cleaned") % len(res))

    # ------------------------------------------------------------------ screen recorder
    def record_screen(self):
        d = QDialog(self)
        d.setWindowTitle(tr("record"))
        v = QVBoxLayout(d)
        mic = QComboBox()
        mic.addItem(tr("no_mic"), "")
        try:
            for m in A.mic_devices():
                mic.addItem("🎙 " + m, m)
        except Exception:
            pass
        if mic.count() > 1:
            mic.setCurrentIndex(1)
        last = self.settings.get("rec_mic")
        if last and mic.findData(last) >= 0:
            mic.setCurrentIndex(mic.findData(last))
        f = QFormLayout()
        f.addRow(tr("microphone"), mic)
        v.addLayout(f)
        hint = QLabel(tr("record_tip"))
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        go = QPushButton("⏺ " + tr("start_rec"))
        go.setObjectName("accent")
        go.clicked.connect(d.accept)
        v.addWidget(go)
        if d.exec() != QDialog.Accepted:
            return
        self.settings["rec_mic"] = mic.currentData()
        save_settings(self.settings)
        folder = os.path.join(os.path.expanduser("~"), "Videos", "MrCaptions")
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, "recording_%s.mp4" % time.strftime("%Y%m%d_%H%M%S"))
        try:
            self.rec = A.Recorder(out, mic=mic.currentData() or None, hw=media.gpu_encoder())
        except Exception as e:
            QMessageBox.warning(self, tr("app"), str(e))
            return
        self.rec_bar = RecordBar(self.stop_recording)
        self.rec_bar.show()
        self.showMinimized()

    def stop_recording(self):
        rec = getattr(self, "rec", None)
        if rec is None:
            return
        self.rec = None
        if getattr(self, "rec_bar", None):
            self.rec_bar.close()
            self.rec_bar = None
        self.showNormal()
        self.activateWindow()
        try:
            out = rec.stop()
        except Exception as e:
            QMessageBox.warning(self, tr("app"), tr("rec_failed") + "\n\n" + str(e)[:400])
            return
        self.add_media([out], "end", None)
        self.status.setText("✔ " + tr("rec_saved") + "  " + out)

    def _media_page(self):
        """Media like CapCut: an Import button and the imported files as a grid of cards; right click a card
        to add it to the timeline, put it on a new layer or remove it."""
        w = QWidget()
        v = QVBoxLayout(w)
        imp = QPushButton("＋ " + tr("import"))
        imp.setObjectName("accent")
        imp.setToolTip(tr("drop"))
        imp.clicked.connect(lambda: self.import_media())
        self.media_info = QLabel("")
        self.media_info.setWordWrap(True)
        self.media_info.setObjectName("hint")
        v.addLayout(h(imp, self.media_info, "stretch"))
        self.bin = MediaList()
        self.bin.setToolTip(tr("media_list"))
        self.bin.files_in.connect(self.to_bin)
        self.bin.clicked_empty.connect(lambda: self.import_media())
        self.bin.itemDoubleClicked.connect(lambda it: self.add_at_playhead([it.data(Qt.UserRole)]))
        self.bin.setContextMenuPolicy(Qt.CustomContextMenu)
        self.bin.customContextMenuRequested.connect(self._bin_menu)
        self.bin.setMinimumHeight(120)
        from .design_system import SIDEBAR_W, sidebar_css
        self.bin_filter = QListWidget()
        self.bin_filter.setObjectName("side")
        self.bin_filter.setFixedWidth(SIDEBAR_W)
        self.bin_filter.setStyleSheet(sidebar_css())
        self.bin_filter.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.bin_filter.setTextElideMode(Qt.ElideRight)
        for k in ("all", "video", "audio", "images"):
            it = QListWidgetItem(tr("bin_" + k))
            it.setData(Qt.UserRole, k)
            self.bin_filter.addItem(it)
        self.bin_filter.setCurrentRow(0)
        self.bin_filter.currentRowChanged.connect(lambda _r: self._bin_apply_filter())
        hb = QHBoxLayout()
        hb.setSpacing(6)
        hb.addWidget(self.bin_filter)
        hb.addWidget(self.bin, 1)
        v.addLayout(hb, 1)
        add = QPushButton("＋ " + tr("add_to_timeline"))
        add.setObjectName("accent")
        add.setToolTip(tr("add_tip"))
        add.clicked.connect(lambda: self.add_at_playhead(self._bin_sel()))
        lay = QPushButton("⧉ " + tr("add_layer"))
        lay.setToolTip(tr("add_layer_tip"))
        lay.clicked.connect(lambda: self.add_as_layer(self._bin_sel()))
        new = QPushButton(tr("new_project"))
        new.clicked.connect(self.new_project)
        v.addWidget(flow_row(add, lay, new))
        rec = QPushButton("⏺ " + tr("record"))
        rec.setObjectName("rec")
        rec.setToolTip(tr("record_tip"))
        rec.clicked.connect(self.record_screen)
        v.addWidget(rec)
        return w

    def _bin_kind(self, it):
        info = it.data(Qt.UserRole + 1) or {}
        return "images" if info.get("image") else ("video" if info.get("has_video") else "audio")

    def _bin_apply_filter(self):
        """Media list: only the files of the kind picked on the left; the counts next to each kind."""
        if not hasattr(self, "bin_filter"):
            return
        cur = self.bin_filter.currentItem()
        want = cur.data(Qt.UserRole) if cur is not None else "all"
        n = {"all": 0, "video": 0, "audio": 0, "images": 0}
        for k in range(self.bin.count()):
            it = self.bin.item(k)
            kind = self._bin_kind(it)
            n[kind] += 1
            n["all"] += 1
            it.setHidden(want != "all" and kind != want)
        for r in range(self.bin_filter.count()):
            it = self.bin_filter.item(r)
            key = it.data(Qt.UserRole)
            it.setText("%s   %d" % (tr("bin_" + key), n[key]) if n[key] else tr("bin_" + key))

    def _bin_sel(self):
        return [it.data(Qt.UserRole) for it in self.bin.selectedItems()]

    def _bin_menu(self, pos):
        it = self.bin.itemAt(pos)
        if it is not None and not it.isSelected():
            self.bin.clearSelection()
            it.setSelected(True)
        sel = self._bin_sel()
        m = QMenu(self)
        a_add = m.addAction("＋  " + tr("add_to_timeline"))
        a_lay = m.addAction("⧉  " + tr("add_layer"))
        vis = [p for p in sel if media.probe(p).get("has_video")]
        a_lay.setEnabled(bool(vis) and bool(self.clips or self.aclips))
        a_add.setEnabled(bool(sel))
        m.addSeparator()
        a_del = m.addAction("🗑  " + tr("bin_remove"))
        a_del.setEnabled(bool(sel))
        m.addSeparator()
        a_imp = m.addAction("📂  " + tr("import") + "...")
        a = m.exec(self.bin.viewport().mapToGlobal(pos))
        if a is a_add:
            self.add_at_playhead(sel)
        elif a is a_lay:
            self.add_as_layer(vis)
        elif a is a_del:
            self.bin_remove(sel)
        elif a is a_imp:
            self.import_media()

    def bin_remove(self, paths):
        """Takes files out of Media (the file on disk stays). A file that is on the timeline is taken off it too."""
        paths = set(paths)
        used = [c for c in self.clips + self.aclips if c["src"] in paths]
        if used:
            r = QMessageBox.question(self, tr("app"), tr("bin_remove_used") % len(used))
            if r != QMessageBox.Yes:
                return
            self.push_undo()
            old = [dict(c) for c in self.clips]
            self.clips[:] = [c for c in self.clips if c["src"] not in paths]
            self.aclips[:] = [a for a in self.aclips if a["src"] not in paths]
            if self.clips:
                self.caps = Q.remap_captions(old, self.clips, self.caps)
        for k in range(self.bin.count() - 1, -1, -1):
            if self.bin.item(k).data(Qt.UserRole) in paths:
                self.bin.takeItem(k)
        self._bin_apply_filter()
        if used:
            self.csel = self.tl.csel = ("", -1)
            self._seq_changed()
        self.status.setText("✔ " + tr("bin_removed"))

    def add_as_layer(self, paths):
        """Videos / pictures on a NEW video track above everything, at the playhead (b-roll over the main video)."""
        paths = [p for p in paths if p and os.path.isfile(p) and media.probe(p).get("has_video")]
        if not paths:
            return
        if not self.clips and not self.aclips:
            self.add_at_playhead(paths)
            return
        t = self.cur_t()
        for p in paths:
            self.add_media([p], "o%d" % (len(Q.vtracks(self.aclips)) + 1), t)
        self._show_layers()

    def _tl_dropped(self, paths, row, t):
        if row == "s" and (self.clips or self.aclips):
            for p in paths:
                self.add_sfx(p, t)
            return
        if row == "s":  # a sound dropped on the SFX row of an empty edit: it starts the edit (it was refused)
            row = "a"
        self.add_media(paths, row, t)

    def _check_drop_admin(self):
        from .dropcheck import is_elevated
        if is_elevated():
            notify(self, tr("drop_fail_title"), tr("drop_admin"), "warn", key="drop_admin", timeout=20000)

    def _drop_not_files(self, _urls):
        notify(self, tr("drop_fail_title"), tr("drop_not_file"), "warn", key="drop_fail")

    def _report_unreadable(self, bad):
        """One card for the files that could not go on the timeline: [(path, code, FFmpeg's words)]."""
        if not bad:
            return
        lines = []
        for p, code, detail in bad[:4]:
            why = tr("drop_fail_" + code) if code else tr("drop_fail_nosound")
            lines.append("%s: %s%s" % (os.path.basename(p), why, (" (%s)" % detail[:120]) if detail else ""))
        if len(bad) > 4:
            lines.append("+%d" % (len(bad) - 4))
        if any(code in ("empty", "nosound", "nolen", "locked") for _p, code, _d in bad):
            lines.append(tr("drop_fail_tip"))
        notify(self, tr("drop_fail_title"), "\n".join(lines), "error", key="drop_fail")
        self.status.setText("⚠ " + tr("drop_fail_title") + ": " + ", ".join(os.path.basename(p) for p, _c, _d in bad[:3]))

    def _show_layers(self):
        """Scrolls the timeline so the video tracks and the main track are in view."""
        sb = self.tl_scroll.verticalScrollBar()
        sb.setValue(max(0, min(self.tl.ov_y.values(), default=self.tl.VID_Y) - 40))

    def add_at_playhead(self, paths):
        """＋ Add to timeline: videos go into the main track at the playhead (CapCut-like), audio under it."""
        paths = [p for p in paths if p and os.path.isfile(p)]
        if not paths:
            return
        vids = [p for p in paths if media.probe(p)["has_video"]]
        auds = [p for p in paths if p not in vids]
        if vids:
            self.add_media(vids, "v" if (self.clips or self.aclips) else "auto", self.cur_t() if (self.clips or self.aclips) else None)
        if auds:
            self.add_media(auds, "a", self.cur_t() if (self.clips or self.aclips) else 0.0)

    def _sfx_preview(self, it):
        if it is None:
            return
        d = it.data(Qt.UserRole) or {}
        src = d.get("path") or d.get("local")
        self.sfx_prev.stop()
        self.sfx_prev.setSource(QUrl.fromLocalFile(src) if src else QUrl(d.get("preview", "")))
        self.sfx_prev.play()
        if d.get("by"):
            self.fs_info.setText("%s · %s · %.1f s · CC0" % (d.get("name", ""), d["by"], d.get("duration", 0)))

    def _sfx_add_item(self, it):
        if it is None:
            return
        d = it.data(Qt.UserRole) or {}
        if d.get("path"):
            self.add_sfx(d["path"], self.cur_t())
            return
        from . import sfx
        self.fs_info.setText(tr("downloading") + " " + d.get("name", ""))
        br = Bridge(self)
        t0 = self.cur_t()

        def done(path):
            d["local"] = path
            it.setData(Qt.UserRole, d)
            self.add_sfx(path, t0)
            self.fs_info.setText("✔ " + d.get("name", ""))
        br.done.connect(done)
        br.failed.connect(lambda m: self.fs_info.setText("⚠ " + m[:200]))
        self._fs_dl = br
        run_bg(lambda: sfx.download(d), br)

    def _sfx_info(self, path):
        # media.probe keeps its own cache per file size + time, so a re-saved sound is read again (a cache by name
        # here kept a file's first read for good: one probed while still saving never went on the SFX row)
        return media.probe(path)

    def add_sfx(self, path, t, kind="user", vol=None, push=True, refresh=True):
        if not self.clips and not self.aclips:
            QMessageBox.information(self, tr("app"), tr("no_media"))
            return
        info = self._sfx_info(path)
        if not info.get("has_audio") or (info.get("duration") or 0) <= 0:
            if kind == "user":  # a file the user dropped / picked (auto sounds are the app's own)
                code, detail = media.unreadable_reason(path, info)
                self._report_unreadable([(path, code or "nosound", detail)])
            return
        if push:
            self.push_undo()
        a = Q.make_aclip(path, info, max(0.0, t))
        a["sfx"] = kind
        a["vol"] = vol if vol is not None else 0.7
        self.aclips.append(a)
        if refresh:
            self._seq_changed(keep_player=True)
            self.status.setText("✔ " + tr("sfx_added"))

    def auto_sfx(self):
        from . import sfx
        if not self.clips:
            QMessageBox.information(self, tr("app"), tr("no_media"))
            return
        plan = sfx.auto_plan(self.clips, self.caps, self.sx_cuts.isChecked(), self.sx_zooms.isChecked(),
                             self.sx_words.isChecked())
        if not plan:
            QMessageBox.information(self, tr("app"), tr("sfx_none_found"))
            return
        self.push_undo()
        self.aclips[:] = [a for a in self.aclips if a.get("sfx") != "auto"]
        base = sfx.VOL.get(self.sx_vol.currentData(), 0.6)
        for t, path, kind in plan:
            self.add_sfx(path, t, "auto", base * (0.8 if kind == "word" else 1.0), push=False, refresh=False)
        self._seq_changed(keep_player=True)
        self.status.setText("✔ " + tr("sfx_auto_done") % len(plan))

    def clear_auto_sfx(self):
        if not any(a.get("sfx") == "auto" for a in self.aclips):
            return
        self.push_undo()
        self.aclips[:] = [a for a in self.aclips if a.get("sfx") != "auto"]
        self._seq_changed(keep_player=True)
        self.status.setText("✔ " + tr("applied"))

    def _fs_save_key(self):
        k = self.fs_key.text().strip()
        if not k:
            return
        keys = dict(self.settings.get("stock_keys") or {})
        keys["freesound"] = k
        self.settings["stock_keys"] = keys
        save_settings(self.settings)
        self.fs_keybox.hide()
        self.status.setText("✔ " + tr("key_saved"))
        if self.fs_q.text().strip():
            self.fs_search(1)

    def fs_search(self, page=1):
        from . import sfx
        q = self.fs_q.text().strip()
        key = (self.settings.get("stock_keys") or {}).get("freesound", "")
        if not q:
            return
        if not key:
            self.fs_keybox.show()
            self.fs_key.setFocus()
            return
        self._fs_page = page
        if page == 1:
            self.fs_list.clear()
        self.fs_info.setText(tr("searching"))
        br = Bridge(self)

        def done(res):
            items, more = res
            for d in items:
                it = QListWidgetItem("▶  %s  ·  %.1f s" % (d["name"][:48], d["duration"]))
                it.setData(Qt.UserRole, d)
                self.fs_list.addItem(it)
            self.fs_more.setVisible(more)
            self.fs_info.setText(tr("sfx_found") % self.fs_list.count() if self.fs_list.count() else tr("no_results"))

        def failed(m):
            if "key" in m.lower():
                keys = dict(self.settings.get("stock_keys") or {})
                keys.pop("freesound", None)
                self.settings["stock_keys"] = keys
                self.fs_keybox.show()
            self.fs_info.setText("⚠ " + m[:200])
        br.done.connect(done)
        br.failed.connect(failed)
        self._fs_br = br
        run_bg(lambda: sfx.search_freesound(key, q, page), br)

    # ------------------------------------------------------------------ B-roll Library & Auto B-Roll
    def _broll_root(self):
        from . import stock
        r = self.settings.get("broll_root") or stock.BROLL
        stock.set_broll_root(r)
        return os.path.abspath(r)

    def _broll_page(self):
        from . import broll_library as BL, stock
        from . import design_system as DS
        w = QWidget()
        w.setObjectName("brollPage")
        w.setStyleSheet(f"""
            #brollPage {{ background: transparent; color: {DS.TEXT_PRIMARY}; }}
            #brollSidebar {{ background: {DS.BG_SECONDARY}; border: 1px solid {DS.BORDER_SOFT}; border-radius: 10px; }}
            #brollNav {{ background: transparent; border: none; outline: none; font-size: 12px; }}
            #brollNav::item {{ color: #c3ccd7; padding: 7px 10px; border-radius: 7px; margin: 1px 0; border-left: 3px solid transparent; }}
            #brollNav::item:hover {{ background: {DS.BG_HOVER}; color: #ffffff; }}
            #brollNav::item:selected {{ background: {DS.ACCENT_GREEN_TINT}; color: {DS.ACCENT_GREEN}; font-weight: 700; border-left: 3px solid {DS.ACCENT_GREEN}; }}
            #brollStorageBox {{ background: {DS.BG_CARD}; border: 1px solid {DS.BORDER}; border-radius: 8px; }}
            #brollInfoBar {{ background: {DS.BG_CARD}; border: 1px solid {DS.BORDER}; border-radius: 8px; }}
            #brollBottomBar {{ background: {DS.BG_SECONDARY}; border-top: 1px solid {DS.BORDER}; border-radius: 8px; }}
            QPushButton#brollGreenBtn {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #44B975, stop:1 #3A9C63);
                color: {DS.ACCENT_GREEN_DARK}; border: 1px solid #37935D; border-radius: 6px;
                padding: 0 14px; font-weight: 700; min-height: 30px;
            }}
            QPushButton#brollGreenBtn:hover {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #5AC285, stop:1 #3DA468); }}
            QPushButton#brollGreenBtn:pressed {{ background: #37935D; }}
            QPushButton#brollGreenBtn:disabled {{ background: #163b21; color: #64748b; border-color: #163b21; }}
            QPushButton#brollNeutralBtn {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1F262E, stop:1 {DS.SURFACE_RAISED});
                color: {DS.TEXT_PRIMARY}; border: 1px solid {DS.BORDER}; border-radius: 6px;
                padding: 0 10px; min-height: 28px;
            }}
            QPushButton#brollNeutralBtn:hover {{ background: {DS.BG_HOVER}; border-color: {DS.BORDER_HOVER}; }}
            QPushButton#brollNeutralBtn:disabled {{ color: {DS.TEXT_MUTED}; border-color: {DS.BORDER_SOFT}; }}
        """)
        root_h = QHBoxLayout(w)
        root_h.setContentsMargins(0, 0, 0, 0)
        root_h.setSpacing(8)

        # ---- LEFT SIDEBAR ----
        sb = QFrame()
        sb.setObjectName("brollSidebar")
        sb.setMinimumWidth(164)
        sb.setMaximumWidth(220)
        sbl = QVBoxLayout(sb)
        sbl.setContentsMargins(10, 12, 10, 10)
        sbl.setSpacing(8)

        sb_hdr = QLabel("🎞  B-Roll Library")
        sb_hdr.setStyleSheet("font-size:13px;font-weight:700;color:#F5F5F5;padding:2px 4px;")
        sbl.addWidget(sb_hdr)

        self._broll_cats = [
            ("🎞", "All Media", "all", True),
            ("📁", "My B-Roll", "user", True),
            ("🌊", "Pixabay", "pixabay", True),
            ("🎥", "Pexels", "pexels", True),
            ("🖼", "Images", "images", True),
            ("🔎", "Google Images", "google_images", True),
            ("★", "Favorites", "favorites", True),
            ("🕒", "Recently Added", "recent", True),
            ("⬇", "Downloaded", "downloaded", True),
            ("🌐", "Online: Pexels", "online_pexels", False),
            ("🌐", "Online: Pixabay", "online_pixabay", False),
        ]
        self.st_cat = QComboBox()
        for _ic, label, key, _cnt in self._broll_cats:
            self.st_cat.addItem(label, key)
        self.st_cat.hide()

        self.st_nav = QListWidget()
        self.st_nav.setObjectName("brollNav")
        self.st_nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.st_nav.setTextElideMode(Qt.ElideRight)
        for ic, label, key, _cnt in self._broll_cats:
            it = QListWidgetItem(f"{ic}  {label}")
            it.setData(Qt.UserRole, key)
            self.st_nav.addItem(it)
        self.st_nav.setCurrentRow(0)
        self.st_nav.currentRowChanged.connect(lambda r: r >= 0 and self.st_cat.setCurrentIndex(r))
        sbl.addWidget(self.st_nav, 1)

        # Bottom storage box
        st_box = QFrame()
        st_box.setObjectName("brollStorageBox")
        st_bl = QVBoxLayout(st_box)
        st_bl.setContentsMargins(9, 8, 9, 8)
        st_bl.setSpacing(4)
        pick_sm = QPushButton("⚙")
        pick_sm.setObjectName("brollNeutralBtn")
        pick_sm.setFixedSize(28, 26)
        pick_sm.setStyleSheet("padding:0;")  # icon button: no text padding, glyph fully visible
        pick_sm.setToolTip("Change B-Roll storage folder")
        pick_sm.clicked.connect(self._broll_pick_folder)
        sb_t = QLabel("B-Roll Storage")
        sb_t.setStyleSheet("font-size:11px;font-weight:700;color:#F5F5F5;")
        st_bl.addLayout(h(sb_t, "stretch", pick_sm))
        self.st_dir_lbl = QLabel()
        self.st_dir_lbl.setStyleSheet("font-size:10px;color:#A1A1AA;")
        self.st_dir_lbl.setWordWrap(False)
        st_bl.addWidget(self.st_dir_lbl)
        self.st_sync_lbl = QLabel("● Synced")
        self.st_sync_lbl.setStyleSheet("font-size:10px;font-weight:600;color:#328755;")
        st_bl.addWidget(self.st_sync_lbl)
        sbl.addWidget(st_box)
        root_h.addWidget(sb, 0)

        # ---- RIGHT MAIN CONTENT ----
        main_w = QWidget()
        v = QVBoxLayout(main_w)
        v.setContentsMargins(14, 12, 14, 10)
        v.setSpacing(8)

        # Header + Open Folder / Scan / Settings (matches LibraryHeader: title + actions on row 1, full-width subtitle on row 2)
        ht = QLabel("🎞  B-Roll")
        ht.setStyleSheet("font-size:16px;font-weight:700;color:#F2F5F7;")
        hsub = QLabel("Search and add relevant stock videos for your project.")
        hsub.setStyleSheet("font-size:11px;color:#9BA7B6;")
        hsub.setWordWrap(True)

        open_btn = QPushButton("📁 Open Folder")
        open_btn.setObjectName("brollNeutralBtn")
        open_btn.setToolTip("Open B-Roll storage folder in File Explorer")
        open_btn.clicked.connect(self._broll_open_folder)
        scan_btn = QPushButton("↻ Scan")
        scan_btn.setObjectName("brollNeutralBtn")
        scan_btn.setToolTip("Scan B-Roll folder for new, moved, or deleted footage")
        scan_btn.clicked.connect(lambda: self._broll_scan(wait_stable=False))
        self.ab_cfg_btn = QPushButton("⚙ Settings")
        self.ab_cfg_btn.setObjectName("brollNeutralBtn")
        self.ab_cfg_btn.setCheckable(True)
        self.ab_cfg_btn.setToolTip("Configure B-Roll folder, API keys, still image fit & subtle zoom")
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(6)
        hdr_row.addWidget(ht, 1)
        hdr_row.addWidget(flow_row(open_btn, scan_btn, self.ab_cfg_btn))
        v.addLayout(hdr_row)
        v.addWidget(hsub)

        # Prominent Auto B-Roll Action Row (Simple Flat Green Button + Info Banner)
        ab_row = QHBoxLayout()
        ab_row.setSpacing(8)
        self.auto_broll_btn = QPushButton("✦  Auto B-Roll")
        self.auto_broll_btn.setObjectName("brollGreenBtn")
        self.auto_broll_btn.setFixedHeight(32)
        self.auto_broll_btn.setToolTip("Analyze transcript/captions and place synced B-roll on the timeline: stock videos, "
                                       "or pictures about each caption when Image Mode is on")
        self.auto_broll_btn.clicked.connect(self.run_auto_broll)
        ab_info_box = QFrame()
        ab_info_box.setObjectName("brollInfoBar")
        ab_il = QHBoxLayout(ab_info_box)
        ab_il.setContentsMargins(10, 6, 10, 6)
        ab_itxt = QLabel("Use transcript/captions to find, download and place B-roll on the timeline with correct timing.")
        ab_itxt.setStyleSheet("font-size:11px;color:#D4D4D8;")
        ab_itxt.setWordWrap(True)
        ab_il.addWidget(ab_itxt)
        self.ab_doc_mode = QCheckBox("🖼 Image Mode")
        self.ab_doc_mode.setToolTip("On: pictures that match what each caption says (web images, Wikipedia, Openverse, "
                                    "Wikimedia, NASA, Pexels and Pixabay photos) with auto Ken Burns zoom.\n"
                                    "Off: stock videos only (your own B-roll, then new Pexels and Pixabay videos), "
                                    "no pictures.")
        # "auto_broll_doc_mode" is the setting's name from before the rename to Image Mode: still read it
        img_on = self.settings.get("auto_broll_image_mode", self.settings.get("auto_broll_doc_mode", False))
        self.ab_doc_mode.setChecked(bool(img_on))
        self.ab_doc_mode.toggled.connect(lambda on: (self.settings.__setitem__("auto_broll_image_mode", bool(on)),
                                                     self.settings.pop("auto_broll_doc_mode", None),
                                                     save_settings(self.settings)))
        ab_row.addWidget(self.auto_broll_btn, 0)
        ab_row.addWidget(self.ab_doc_mode, 0)
        ab_row.addWidget(ab_info_box, 1)
        v.addLayout(ab_row)

        # Single Search & Filter Row
        self.st_src = QComboBox()
        self.st_src.addItem("Pexels", "pexels")
        self.st_src.addItem("Pixabay", "pixabay")
        self.st_src.setCurrentIndex(max(0, self.st_src.findData(self.settings.get("stock_src", "pexels"))))
        self.st_src.hide()

        self.st_q = QLineEdit()
        self.st_q.setPlaceholderText("Search videos (e.g. city, factory, ocean)...")
        self.st_q.setStyleSheet("background:#252A30;border:1px solid #343A40;border-radius:6px;padding:5px 9px;color:#F5F5F5;")
        self.st_q.returnPressed.connect(self._broll_search_action)
        self.st_q.textChanged.connect(lambda _t: not str(self.st_cat.currentData() or "").startswith("online_") and self._broll_refresh_local())

        self.st_orient = QComboBox()
        for lb, k in (("Any Shape", ""), ("Landscape", "landscape"), ("Portrait", "portrait")):
            self.st_orient.addItem(lb, k)
        self.st_res_flt = QComboBox()
        for lb, k in (("All Resolution", ""), ("4K", "4K"), ("1080p", "1080p"), ("720p", "720p")):
            self.st_res_flt.addItem(lb, k)
        self.st_dur_flt = QComboBox()
        for lb, k in (("Any Duration", ""), ("≤ 5s", "short"), ("5–15s", "medium"), ("> 15s", "long")):
            self.st_dur_flt.addItem(lb, k)
        for cb in (self.st_orient, self.st_res_flt, self.st_dur_flt):
            cb.setStyleSheet("background:#252A30;border:1px solid #343A40;border-radius:6px;padding:4px 8px;color:#F5F5F5;")
        flt_reset = QPushButton("Clear")
        flt_reset.setObjectName("brollNeutralBtn")
        flt_reset.setToolTip("Reset search text & filters")
        flt_reset.clicked.connect(self._broll_reset_filters)
        go = QPushButton("Go")
        go.setObjectName("brollNeutralBtn")
        go.setToolTip("Search online or refresh local filter")
        go.clicked.connect(self._broll_search_action)
        self.st_q.setFixedWidth(210)
        v.addWidget(flow_row(self.st_q, self.st_orient, self.st_res_flt, self.st_dur_flt, flt_reset, go))

        # Collapsible Settings Drawer (Folder Picker + Stock Keys + Google API Fallback + Image Display)
        self.ab_cfg_box = QFrame()
        self.ab_cfg_box.setObjectName("brollInfoBar")
        self.ab_cfg_box.hide()
        cfg_l = QVBoxLayout(self.ab_cfg_box)
        cfg_l.setContentsMargins(10, 8, 10, 8)
        cfg_l.setSpacing(6)
        pick_btn = QPushButton("📁 Change Storage Folder...")
        pick_btn.setObjectName("brollNeutralBtn")
        pick_btn.clicked.connect(self._broll_pick_folder)
        self.ab_gkey = QLineEdit(self._stock_key("google_key"))
        self.ab_gkey.setPlaceholderText("Google Custom Search API Key (for image fallback)")
        self.ab_gkey.setEchoMode(QLineEdit.Password)
        self.ab_gcx = QLineEdit(self._stock_key("google_cx"))
        self.ab_gcx.setPlaceholderText("Google Search Engine CX ID")
        ab_save = QPushButton("Save Google API")
        ab_save.setObjectName("brollNeutralBtn")
        ab_save.clicked.connect(self._ab_save_google_cfg)
        self.ab_ken = QCheckBox("Subtle zoom on fallback still images")
        self.ab_ken.setChecked(bool(self.settings.get("auto_broll_ken_burns", False)))
        self.ab_ken.toggled.connect(lambda on: (self.settings.__setitem__("auto_broll_ken_burns", bool(on)), save_settings(self.settings)))
        self.ab_img_fit = QComboBox()
        self.ab_img_fit.addItem("Fill Frame", "fill")
        self.ab_img_fit.addItem("Fit (No Crop)", "fit")
        self.ab_img_fit.setCurrentIndex(max(0, self.ab_img_fit.findData(self.settings.get("auto_broll_img_fit", "fill"))))
        self.ab_img_fit.currentIndexChanged.connect(lambda _i: (self.settings.__setitem__("auto_broll_img_fit", self.ab_img_fit.currentData() or "fill"), save_settings(self.settings)))
        self.ab_gkey.setMinimumWidth(170)
        self.ab_gcx.setMinimumWidth(150)
        cfg_l.addWidget(flow_row(self.ab_gkey, self.ab_gcx, ab_save))
        cfg_l.addWidget(flow_row(pick_btn, self.ab_ken, hgroup("Image:", self.ab_img_fit)))
        self.ab_cfg_btn.toggled.connect(self.ab_cfg_box.setVisible)
        v.addWidget(self.ab_cfg_box)

        # Online Pexels/Pixabay key box
        self.st_keybox = QFrame()
        self.st_keybox.setObjectName("brollInfoBar")
        kb = QVBoxLayout(self.st_keybox)
        kb.setContentsMargins(10, 8, 10, 8)
        self.st_key_lbl = QLabel()
        self.st_key_lbl.setWordWrap(True)
        self.st_key_lbl.setOpenExternalLinks(True)
        self.st_key = QLineEdit()
        self.st_key.setPlaceholderText(tr("api_key"))
        self.st_key.setEchoMode(QLineEdit.Password)
        sv = QPushButton(tr("save"))
        sv.setObjectName("brollNeutralBtn")
        sv.clicked.connect(self._stock_save_key)
        kb.addWidget(self.st_key_lbl)
        kb.addLayout(h(self.st_key, sv))
        v.addWidget(self.st_keybox)

        # Responsive Card Grid + Inline Player Preview
        self.st_grid = StockGrid(self)
        self.st_grid.setMinimumHeight(120)
        v.addWidget(self.st_grid, 3)
        self.st_more = QPushButton(tr("load_more"))
        self.st_more.setObjectName("brollNeutralBtn")
        self.st_more.hide()
        self.st_more.clicked.connect(lambda: self.stock_search(self._st_page + 1))
        v.addWidget(self.st_more)

        self.st_player = MiniPlayer()
        self.st_player.setMinimumHeight(140)
        self.st_player.setMaximumHeight(210)
        self.st_player.hide()
        v.addWidget(self.st_player, 1)

        # Fixed Bottom Action Bar
        bot = QFrame()
        bot.setObjectName("brollBottomBar")
        bl = QVBoxLayout(bot)
        bl.setContentsMargins(10, 7, 10, 6)
        bl.setSpacing(5)
        self.st_info = QLabel("")
        self.st_info.setStyleSheet("font-size:11px;color:#A1A1AA;")
        self.st_info.setWordWrap(True)
        self.st_info.setOpenExternalLinks(True)
        self.st_sel_lbl = QLabel("0 selected")
        self.st_sel_lbl.setStyleSheet("font-size:11px;font-weight:600;color:#D4D4D8;")

        self.st_add = QPushButton("＋  Add to Timeline")
        self.st_add.setObjectName("brollGreenBtn")
        self.st_add.setToolTip("Add selected clip(s) sequentially onto B-roll track at playhead")
        self.st_add.setEnabled(False)
        self.st_add.clicked.connect(self._stock_add)
        self.st_rep = QPushButton("⇄  Replace")
        self.st_rep.setObjectName("brollNeutralBtn")
        self.st_rep.setToolTip("Replace selected timeline clip with chosen B-roll")
        self.st_rep.setEnabled(False)
        self.st_rep.clicked.connect(self._broll_replace_selected)
        self.st_fav_btn = QPushButton("★  Add to Favorites")
        self.st_fav_btn.setObjectName("brollNeutralBtn")
        self.st_fav_btn.setToolTip("Toggle Favorite ★")
        self.st_fav_btn.setEnabled(False)
        self.st_fav_btn.clicked.connect(self._broll_toggle_fav)
        self.ab_prog = BlueOceanFishProgress(self, fish_count=5)
        self.ab_prog.setFixedHeight(32)
        self.ab_prog.hide()
        bl.addWidget(self.ab_prog)
        bl.addWidget(self.st_info)
        bl.addWidget(flow_row(self.st_sel_lbl, self.st_add, self.st_rep, self.st_fav_btn))
        v.addWidget(bot)
        root_h.addWidget(main_w, 1)

        self._st_page = 1
        self._st_items = []
        self._st_sel = None
        self._st_dl = {}
        self._st_add_after = None
        self._st_add_reqs = {}
        self._st_done_reqs = set()
        self._st_req_seq = 0
        self.st_bridge = StockBridge(self)
        self.st_bridge.results.connect(self._stock_results)
        self.st_bridge.thumb.connect(self._stock_thumb)
        self.st_bridge.progress.connect(self._stock_progress)
        self.st_bridge.saved.connect(self._stock_saved)
        self.st_bridge.failed.connect(self._stock_failed)
        self.st_bridge.scan_done.connect(self._broll_scan_done)
        self.st_bridge.auto_progress.connect(self.st_info.setText)
        self.st_bridge.auto_item.connect(self._apply_auto_item)
        self.st_bridge.auto_done.connect(self._apply_auto_broll)

        self.st_cat.currentIndexChanged.connect(self._broll_cat_changed)
        for flt in (self.st_orient, self.st_res_flt, self.st_dur_flt):
            flt.currentIndexChanged.connect(lambda _idx: self._broll_cat_changed())
        self.st_grid.currentItemChanged.connect(lambda it, _p=None: self._stock_pick(it))
        self.st_grid.itemSelectionChanged.connect(self._broll_update_selection_ui)
        self.st_grid.itemDoubleClicked.connect(lambda it: self._stock_add())

        # Filesystem watcher with debounced scan when files arrive
        self._broll_watcher = QFileSystemWatcher(self)
        self._broll_scan_timer = QTimer(self)
        self._broll_scan_timer.setSingleShot(True)
        self._broll_scan_timer.setInterval(750)
        self._broll_scan_timer.timeout.connect(lambda: self._broll_scan(wait_stable=True))
        self._broll_watcher.directoryChanged.connect(lambda _p: self._broll_scan_timer.start())

        self._broll_setup_storage(init=True)
        self._broll_update_nav_counts()
        self._broll_cat_changed()
        QTimer.singleShot(400, lambda: self._broll_scan(wait_stable=False))
        return w

    def _broll_open_folder(self):
        from PySide6.QtGui import QDesktopServices
        root = self._broll_root()
        if not os.path.isdir(root):
            self._broll_pick_folder()
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(root))

    def _broll_reset_filters(self):
        self.st_q.clear()
        self.st_orient.setCurrentIndex(0)
        self.st_res_flt.setCurrentIndex(0)
        self.st_dur_flt.setCurrentIndex(0)
        self._broll_cat_changed()

    def _broll_update_nav_counts(self):
        from . import broll_library as BL
        try:
            cnts = BL.category_counts()
        except Exception:
            cnts = {}
        for i, (ic, label, key, show_cnt) in enumerate(self._broll_cats):
            li = self.st_nav.item(i)
            if li is None:
                continue
            c = cnts.get(key, 0)
            li.setText(f"{ic}  {label} ({c})" if show_cnt else f"{ic}  {label}")

    def _broll_update_selection_ui(self):
        from . import stock
        items = self._selected_broll_items()
        n = len(items)
        if hasattr(self, "st_sel_lbl"):
            self.st_sel_lbl.setText(f"{n} selected")
        compat = [
            it for it in items
            if (it.get("local_path") or (stock.have(it) if it.get("source") in ("pexels", "pixabay", "google_images") else None))
            or it.get("source") in ("pexels", "pixabay")
        ]
        self.st_add.setEnabled(bool(compat))
        kind, tl_idx = self.csel
        tl_valid = (kind in ("v", "a") and tl_idx >= 0)
        one_local = (n == 1) and bool(items[0].get("local_path") or stock.have(items[0]))
        self.st_rep.setEnabled(one_local and tl_valid)
        has_local = any(bool(it.get("local_path")) for it in items)
        self.st_fav_btn.setEnabled(has_local)
        if items and has_local:
            self.st_fav_btn.setText("★  Unfavorite" if items[0].get("favorite") else "★  Add to Favorites")
        else:
            self.st_fav_btn.setText("★  Add to Favorites")

    def _broll_setup_storage(self, init=False):
        from . import broll_library as BL, stock
        root = self._broll_root()
        if init and not os.path.exists(root) and root == os.path.abspath(os.path.join(ROOT, "broll")):
            try:
                os.makedirs(root, exist_ok=True)
            except OSError:
                pass
        ok, reason, layout = BL.check_storage_root(root)
        if not ok:
            self.st_dir_lbl.setText(f"⚠ {os.path.basename(root) or root} ({reason})")
            self.st_dir_lbl.setToolTip(f"B-Roll storage unreachable ({reason}): {root}\nChoose a folder or reconnect drive.")
            if hasattr(self, "st_sync_lbl"):
                self.st_sync_lbl.setText(f"● Unreachable ({reason})")
                self.st_sync_lbl.setStyleSheet("font-size:10px;font-weight:600;color:#F59E0B;")
            return False
        stock.set_broll_root(root)
        self.st_dir_lbl.setText(root)
        self.st_dir_lbl.setToolTip(f"User/Pixabay/Pexels B-Roll root:\n{root}")
        if hasattr(self, "st_sync_lbl"):
            self.st_sync_lbl.setText("● Synced")
            self.st_sync_lbl.setStyleSheet("font-size:10px;font-weight:600;color:#328755;")
        watched = self._broll_watcher.directories()
        if watched:
            self._broll_watcher.removePaths(watched)
        watch_dirs = [d for d in (root, layout.get("user"), layout.get("pexels"), layout.get("pixabay"),
                                  layout.get("googleimages"), layout.get("images")) if d and os.path.isdir(d)]
        if watch_dirs:
            self._broll_watcher.addPaths(watch_dirs)
        return True

    def _broll_pick_folder(self):
        from . import broll_library as BL
        cur = self._broll_root()
        picked = QFileDialog.getExistingDirectory(self, "Select B-Roll Storage Folder", cur if os.path.isdir(cur) else ROOT)
        if not picked:
            return
        picked = os.path.abspath(picked)
        try:
            os.makedirs(picked, exist_ok=True)
        except OSError as e:
            QMessageBox.warning(self, "B-Roll Folder", f"Cannot create folder:\n{e}")
            return
        ok, reason, _ = BL.check_storage_root(picked)
        if not ok:
            QMessageBox.warning(self, "B-Roll Folder", f"Selected folder is not writable ({reason}):\n{picked}")
            return
        self.settings["broll_root"] = picked
        save_settings(self.settings)
        self._broll_setup_storage()
        self._broll_scan(wait_stable=False)

    def _broll_scan(self, wait_stable=False):
        from . import broll_library as BL
        if getattr(self, "_broll_scanning", False):
            return
        root = self._broll_root()
        ok, reason, _ = BL.check_storage_root(root)
        if not ok:
            self._broll_setup_storage()
            return
        self._broll_scanning = True
        br = self.st_bridge

        def work():
            try:
                res = BL.scan_library(root, wait_stable=wait_stable)
            except Exception as e:
                res = {"ok": False, "reason": str(e)}
            try:
                br.scan_done.emit(res)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _broll_scan_done(self, res):
        self._broll_scanning = False
        self._broll_update_nav_counts()
        if not str(self.st_cat.currentData() or "").startswith("online_"):
            self._broll_refresh_local()
        if isinstance(res, dict) and res.get("ok"):
            if hasattr(self, "st_sync_lbl"):
                self.st_sync_lbl.setText(f"● Synced ({res.get('scanned', 0)})")
                self.st_sync_lbl.setStyleSheet("font-size:10px;font-weight:600;color:#328755;")
            if res.get("scanned"):
                self.st_info.setText(f"Library synced: {res['scanned']} asset(s) ({res.get('missing', 0)} missing)")

    def _broll_cat_changed(self):
        cat = self.st_cat.currentData() or "all"
        if hasattr(self, "st_nav") and self.st_nav.currentRow() != self.st_cat.currentIndex():
            self.st_nav.blockSignals(True)
            self.st_nav.setCurrentRow(self.st_cat.currentIndex())
            self.st_nav.blockSignals(False)
        if str(cat).startswith("online_"):
            prov = cat.split("_", 1)[1]
            idx = self.st_src.findData(prov)
            if idx >= 0:
                self.st_src.setCurrentIndex(idx)
            self._stock_src_changed()
            if self.st_q.text().strip():
                self.stock_search(1)
            else:
                self.st_grid.clear()
                self.st_info.setText(f"Type keywords and click Search to browse {prov.capitalize()} B-roll.")
        else:
            self.st_keybox.hide()
            self.st_more.hide()
            self._broll_refresh_local()

    def _broll_search_action(self):
        cat = self.st_cat.currentData() or "all"
        if str(cat).startswith("online_"):
            self.stock_search(1)
            return
        self._broll_refresh_local()
        # If local library returned 0 matches and query entered, offer instant fallback to online search
        if self.st_grid.count() == 0 and self.st_q.text().strip():
            self.st_info.setText("No local match found. Switch category to Online: Pexels / Pixabay or click Auto B-Roll.")

    def _broll_refresh_local(self):
        from . import broll_library as BL
        cat = self.st_cat.currentData() or "all"
        if str(cat).startswith("online_"):
            return
        rows = BL.query_assets(
            category=cat,
            search=self.st_q.text().strip(),
            orientation=self.st_orient.currentData() or "",
            resolution=self.st_res_flt.currentData() or "",
            dur_bucket=self.st_dur_flt.currentData() or "",
        )
        self.st_grid.clear()
        self._st_items = []
        for r in rows:
            item = {
                "asset_id": r["id"],
                "source": r["source"],
                "media_type": r.get("media_type") or "video",
                "id": str(r.get("remote_id") or r["id"]),
                "local_path": r["path"],
                "path": r["path"],
                "filename": r["filename"],
                "title": r.get("title") or r["filename"],
                "tags": r.get("tags") or "",
                "by": r.get("by_author") or "",
                "page": r.get("page_url") or "",
                "duration": float(r.get("duration") or 0.0),
                "w": int(r.get("width") or 0),
                "h": int(r.get("height") or 0),
                "orientation": r.get("orientation") or "landscape",
                "res_label": r.get("res_label") or "",
                "thumb_path": r.get("thumb_path") or "",
                "favorite": bool(r.get("favorite")),
            }
            self._st_items.append(item)
            li = QListWidgetItem(item["filename"])
            li.setData(Qt.UserRole, item)
            li.setToolTip(f"{item['filename']} ({item['res_label']} · {item['orientation']})\n{item['path']}")
            self.st_grid.addItem(li)
        self._broll_update_nav_counts()
        self._broll_update_selection_ui()
        self.st_info.setText(f"{len(rows)} asset(s) shown" if rows else "No assets match filters. Add media into User/ or browse Online.")

    def _stock_key(self, src=None):
        from . import stock
        s = src or self.st_src.currentData()
        return (self.settings.get("stock_keys") or {}).get(s) or stock.default_keys().get(s, "")

    def _stock_src_changed(self, *_):
        from . import stock
        src = self.st_src.currentData()
        self.settings["stock_src"] = src
        has = bool(self._stock_key(src))
        self.st_key_lbl.setText(tr("api_key_ask") % (src.capitalize(), stock.KEY_PAGES[src], src.capitalize()))
        self.st_key.clear()
        self.st_keybox.setVisible(not has and str(self.st_cat.currentData() or "").startswith("online_"))

    def _stock_save_key(self):
        k = self.st_key.text().strip()
        if not k:
            return
        keys = dict(self.settings.get("stock_keys") or {})
        keys[self.st_src.currentData()] = k
        self.settings["stock_keys"] = keys
        save_settings(self.settings)
        self.st_keybox.hide()
        self.status.setText("✔ " + tr("key_saved"))
        if self.st_q.text().strip():
            self.stock_search(1)

    def stock_search(self, page=1):
        from . import stock
        q = self.st_q.text().strip()
        if not q:
            return
        src = self.st_src.currentData()
        key = self._stock_key(src)
        if not key:
            self.st_keybox.show()
            self.st_key.setFocus()
            return
        save_settings(self.settings)
        if page == 1:
            self.st_grid.clear()
            self._st_items = []
        self._st_page = page
        self._st_token = getattr(self, "_st_token", 0) + 1
        tok = self._st_token
        orient = self.st_orient.currentData()
        self.st_more.hide()
        self.st_info.setText(tr("searching"))
        br = self.st_bridge

        def work():
            try:
                items, more = stock.search(src, key, q, page, orient)
                br.results.emit((tok, items, more))
                import concurrent.futures as cf
                with cf.ThreadPoolExecutor(6) as ex:
                    def one(it):
                        try:
                            br.thumb.emit(it["source"] + it["id"], stock.get_bytes(it["thumb"]))
                        except Exception:
                            pass
                    list(ex.map(one, [it for it in items if it.get("thumb")]))
            except stock.KeyError_:
                br.failed.emit("key")
            except Exception as e:
                br.failed.emit(str(e) or "error")
        threading.Thread(target=work, daemon=True).start()

    def _stock_results(self, res):
        tok, items, more = res
        if tok != getattr(self, "_st_token", 0):
            return
        from . import stock
        res_flt = self.st_res_flt.currentData() or ""
        dur_flt = self.st_dur_flt.currentData() or ""
        for it in items:
            w0, h0 = int(it.get("w") or 0), int(it.get("h") or 0)
            short_s, long_s = min(w0, h0), max(w0, h0)
            rl = "4K" if (long_s >= 3800 or short_s >= 2100) else ("1080p" if (long_s >= 1900 or short_s >= 1060) else ("720p" if (long_s >= 1260 or short_s >= 700) else "SD"))
            dur = float(it.get("duration") or 0.0)
            if res_flt and rl != res_flt:
                continue
            if dur_flt == "short" and dur > 5.5:
                continue
            if dur_flt == "medium" and (dur <= 5.5 or dur > 15.5):
                continue
            if dur_flt == "long" and dur <= 15.5:
                continue
            it["res_label"] = rl
            it["orientation"] = "portrait" if h0 > w0 else ("landscape" if w0 >= h0 else "square")
            it["filename"] = it.get("title") or f"{it['source']}_{it['id']}"
            lp = stock.have(it)
            if lp:
                it["local_path"] = lp
            self._st_items.append(it)
            li = QListWidgetItem(it["filename"])
            li.setData(Qt.UserRole, it)
            li.setToolTip("%s\n%s · %s · %s" % (it["filename"], it.get("by") or "", it["source"].capitalize(), rl))
            self.st_grid.addItem(li)
        self.st_more.setVisible(more)
        self.st_info.setText(tr("broll_hint") if self._st_items else tr("no_results"))

    def _stock_item(self, key):
        for k in range(self.st_grid.count()):
            li = self.st_grid.item(k)
            it = li.data(Qt.UserRole) or {}
            if (it.get("source", "") + str(it.get("id", ""))) == key:
                return li
        return None

    def _stock_thumb(self, key, data):
        li = self._stock_item(key)
        if li is None:
            return
        img = QImage.fromData(data)
        if not img.isNull():
            it = li.data(Qt.UserRole)
            it["_pm"] = QPixmap.fromImage(img)
            li.setData(Qt.UserRole, it)
            self.st_grid.viewport().update()

    def _stock_pick(self, li):
        if li is None:
            return
        from . import stock
        it = li.data(Qt.UserRole)
        self._st_sel = it
        lp = it.get("local_path") or (stock.have(it) if it.get("source") in ("pexels", "pixabay", "google_images") else None)
        is_img = (it.get("media_type") == "image") or (it.get("source") == "google_images")
        if is_img:
            self.st_player.hide()
        elif lp or it.get("preview"):
            self.st_player.show()
            if self._playing:
                self.toggle_play()
            self.st_player.play(lp or it["preview"])
        page = it.get("page") or stock.SITES.get(it.get("source"), "")
        by = it.get("by") or it.get("source", "").capitalize()
        self.st_info.setText(f'{it.get("filename", "")} · <a style="color:#328755" href="{page}">{by}</a>' if page else (it.get("filename", "")))
        self._broll_update_selection_ui()
        if not lp and it.get("source") in ("pexels", "pixabay"):
            self._stock_fetch(it)

    def _dedicated_broll_vt(self):
        """Return the dedicated B-roll overlay track index (>=1, directly below Captions on timeline)."""
        vts = Q.vtracks(self.aclips)
        return vts[0] if vts else 1

    def _next_broll_start(self, vt, min_start=None, avoid_req_overlap=True):
        """Find next free timestamp >= min_start on track vt so sequential B-roll downloads never pile at 0.0."""
        base = float(self.cur_t() if min_start is None else min_start)
        cur = max(0.0, base)
        clips_on_vt = sorted(
            (a for a in self.aclips if int(a.get("vt") or 0) == int(vt)),
            key=lambda a: float(a.get("start", 0.0)),
        )
        for a in clips_on_vt:
            s0 = float(a.get("start", 0.0))
            e0 = s0 + Q.dur(a)
            if e0 > cur + 0.02 and s0 <= cur + 0.02:
                cur = e0
        if avoid_req_overlap:
            for rlist in getattr(self, "_st_add_reqs", {}).values():
                for r in rlist:
                    if int(r.get("vt") or vt) != int(vt):
                        continue
                    rs = float(r.get("start", 0.0))
                    re_ = rs + max(0.2, float(r.get("est_dur") or 3.0))
                    if re_ > cur + 0.02 and rs <= cur + 0.02:
                        cur = re_
        return round(cur, 4)

    def _insert_broll_file(self, path, start=None, target_dur=None, vt=None, req_id=None, meta=None, undo=True, notify=True):
        """Validate a downloaded/local B-roll video or image via FFprobe, add to Media Bin, and insert cleanly
        onto the dedicated B-roll overlay track beneath Captions. Returns (ok, error_or_count)."""
        if req_id is not None and req_id in getattr(self, "_st_done_reqs", ()):
            return True, 0
        if not path or not os.path.isfile(path) or os.path.getsize(path) <= 0:
            err = f"Downloaded B-roll file is missing or incomplete: {os.path.basename(path or '') or path}"
            if notify:
                self.st_info.setText("✖ " + err)
                self.status.setText("✖ " + err)
            return False, err
        try:
            info = media.probe(path)
        except Exception as e:
            err = f"FFprobe failed for {os.path.basename(path)}: {e}"
            if notify:
                self.st_info.setText("✖ " + err)
                self.status.setText("✖ " + err)
            return False, err
        is_img = bool(info.get("image") or ((meta or {}).get("media_type") == "image"))
        src_dur = float(info.get("duration") or 0.0)
        if not info.get("has_video") or (not is_img and src_dur <= 0.05):
            err = f"FFprobe validation failed (not a valid video): {os.path.basename(path)}"
            if notify:
                self.st_info.setText("✖ " + err)
                self.status.setText("✖ " + err)
            return False, err

        self._bin_add(path)
        use_vt = int(vt) if vt is not None else self._dedicated_broll_vt()
        if use_vt < 1:
            use_vt = 1
        place_t = self._next_broll_start(use_vt) if start is None else max(0.0, float(start))
        abs_p = os.path.abspath(path)
        # Duplicate-placement guard (e.g. duplicate download-complete event at same slot)
        for existing in self.aclips:
            if (int(existing.get("vt") or 0) == use_vt
                    and abs(float(existing.get("start", -9.0)) - place_t) < 0.05
                    and os.path.abspath(existing.get("src") or "") == abs_p):
                if req_id is not None:
                    self._st_done_reqs.add(req_id)
                return True, 0

        # Avoid accidental overlap with another clip already at place_t on use_vt
        if start is None:
            place_t = self._next_broll_start(use_vt, min_start=place_t, avoid_req_overlap=False)
        else:
            for existing in sorted((a for a in self.aclips if int(a.get("vt") or 0) == use_vt),
                                   key=lambda a: float(a.get("start", 0.0))):
                es = float(existing.get("start", 0.0))
                ee = es + Q.dur(existing)
                want_d = float(target_dur) if target_dur is not None else (Q.IMAGE_LEN if is_img else src_dur)
                if es < place_t + want_d - 0.05 and place_t < ee - 0.05:
                    place_t = round(ee, 4)

        pushed = False
        try:
            if undo:
                self.push_undo()
                pushed = True
            created = []
            if is_img:
                seg_d = max(0.4, float(target_dur if target_dur is not None else Q.IMAGE_LEN))
                ac = Q.make_aclip(path, info, start=place_t, vt=use_vt)
                ac["in"] = 0.0
                ac["out"] = seg_d
                ac["fit"] = self.settings.get("auto_broll_img_fit", "fill")
                if bool(self.settings.get("auto_broll_ken_burns", False)) or bool((meta or {}).get("ken_burns", False)):
                    ac["zoom"] = "in"
                created.append(ac)
            elif target_dur is not None:
                rem = max(0.4, float(target_dur))
                t_off = place_t
                loops = 0
                while rem > 0.02 and loops < 60:
                    take = min(src_dur, rem)
                    ac = Q.make_aclip(path, info, start=t_off, vt=use_vt)
                    ac["in"] = 0.0
                    ac["out"] = round(take, 4)
                    ac["fit"] = self.settings.get("auto_broll_img_fit", "fill")
                    created.append(ac)
                    t_off = round(t_off + take, 4)
                    rem = round(rem - take, 4)
                    loops += 1
                    if src_dur >= float(target_dur) - 0.02:
                        break
            else:
                ac = Q.make_aclip(path, info, start=place_t, vt=use_vt)
                ac["in"] = 0.0
                ac["out"] = round(src_dur, 4)
                ac["fit"] = self.settings.get("auto_broll_img_fit", "fill")
                created.append(ac)

            if isinstance(meta, dict):
                b_src = meta.get("source") or ""
                b_kw = meta.get("keyword") or ""
                for ac in created:
                    if b_src:
                        ac["broll_source"] = b_src
                    if b_kw:
                        ac["broll_keyword"] = b_kw
                    if b_src == "web_fallback":
                        ac["badge"] = "WEB"
                    elif b_src == "wikimedia":
                        ac["badge"] = "WIKI"
                    elif b_src == "internet_archive":
                        ac["badge"] = "ARCHIVE"

            self.aclips.extend(created)
            if req_id is not None:
                self._st_done_reqs.add(req_id)
            if notify:
                self._seq_changed()
                self._show_layers()
                msg = f"✔ Added {os.path.basename(path)} onto V{use_vt + 1} at {fmt_time(place_t)}"
                self.st_info.setText(msg)
                self.status.setText(msg)
            return True, len(created)
        except Exception as e:
            if pushed and self.undo_stack:
                self.undo_stack.pop()
            err = f"Timeline insertion failed for {os.path.basename(path)}: {e}"
            if notify:
                self.st_info.setText("✖ " + err)
                self.status.setText("✖ " + err)
            return False, err

    def _stock_fetch(self, it, then_add=False, placement=None):
        from . import stock
        key = (it.get("source") or "stock") + str(it.get("id") or "")
        req_info = None
        if then_add:
            reqs = self.__dict__.setdefault("_st_add_reqs", {})
            self._st_req_seq = getattr(self, "_st_req_seq", 0) + 1
            vt = int((placement or {}).get("vt") or self._dedicated_broll_vt())
            req_start = (placement or {}).get("start")
            if req_start is None:
                req_start = self._next_broll_start(vt)
            est_dur = float((placement or {}).get("dur") or it.get("duration") or 5.0)
            req_info = {
                "req_id": f"{key}#{self._st_req_seq}",
                "start": float(req_start),
                "dur": (placement or {}).get("dur"),
                "est_dur": est_dur,
                "vt": vt,
                "item": it,
            }
            reqs.setdefault(key, []).append(req_info)

        lp = it.get("local_path") or (stock.have(it) if it.get("source") in ("pexels", "pixabay", "google_images") else None)
        if lp and os.path.isfile(lp) and os.path.getsize(lp) > 0:
            if then_add and req_info is not None:
                reqs = self._st_add_reqs.get(key, [])
                if req_info in reqs:
                    reqs.remove(req_info)
                self._insert_broll_file(
                    lp, start=req_info["start"], target_dur=req_info["dur"],
                    vt=req_info["vt"], req_id=req_info["req_id"], meta=it,
                )
            return
        if key in self._st_dl:
            return
        self._st_dl[key] = 0.0
        br = self.st_bridge
        want_img = (it.get("media_type") == "image") or (it.get("source") == "google_images")

        def work():
            try:
                p = stock.download_image(it, lambda f: br.progress.emit(key, f)) if want_img else stock.download(it, "url", lambda f: br.progress.emit(key, f))
                if not p or not os.path.isfile(p) or os.path.getsize(p) <= 0:
                    raise RuntimeError("Downloaded file missing or empty")
                probe_info = media.probe(p)
                if not probe_info.get("has_video") or (not want_img and float(probe_info.get("duration") or 0.0) <= 0.05):
                    raise RuntimeError(f"FFprobe validation failed: {os.path.basename(p)}")
                from . import broll_library as BL
                BL.register_file(
                    self._broll_root(), p, source=it.get("source") or "user", remote_id=str(it.get("id") or ""),
                    title=it.get("title") or "", tags=self.st_q.text().strip() or it.get("tags") or "",
                    by_author=it.get("by") or "", page_url=it.get("page") or "",
                    media_type="image" if want_img else "video",
                )
                br.saved.emit(key, p)
            except Exception as e:
                br.failed.emit("dl:" + key + ":" + (str(e) or "download failed"))
        threading.Thread(target=work, daemon=True).start()

    def _stock_progress(self, key, f):
        self._st_dl[key] = f
        li = self._stock_item(key)
        if li is not None:
            it = li.data(Qt.UserRole)
            it["_dl"] = f
            li.setData(Qt.UserRole, it)
            self.st_grid.viewport().update()

    def _stock_saved(self, key, path):
        self._st_dl.pop(key, None)
        li = self._stock_item(key)
        if li is not None:
            it = li.data(Qt.UserRole)
            it.pop("_dl", None)
            it["local_path"] = path
            it["path"] = path
            li.setData(Qt.UserRole, it)
            self.st_grid.viewport().update()
        reqs = self.__dict__.setdefault("_st_add_reqs", {}).pop(key, [])
        if getattr(self, "_st_add_after", None) == key:
            self._st_add_after = None
            if not reqs:
                reqs = [{"req_id": f"{key}#legacy", "start": None, "dur": None, "vt": None, "item": {}}]
        for r in reqs:
            self._insert_broll_file(
                path, start=r.get("start"), target_dur=r.get("dur"),
                vt=r.get("vt"), req_id=r.get("req_id"), meta=r.get("item"),
            )
        self._broll_update_nav_counts()
        self._broll_update_selection_ui()

    def _stock_failed(self, msg):
        if msg == "key":
            self.st_keybox.show()
            self.st_info.setText("✖ " + tr("key_wrong"))
            return
        if msg.startswith("dl:"):
            _, key, err = msg.split(":", 2)
            self._st_dl.pop(key, None)
            self.__dict__.setdefault("_st_add_reqs", {}).pop(key, None)
            if getattr(self, "_st_add_after", None) == key:
                self._st_add_after = None
            self.st_info.setText("✖ " + err[-200:])
            self.status.setText("✖ " + err[-160:])
            return
        self.st_info.setText("✖ " + tr("no_internet") + "  (" + msg[-160:] + ")")

    def _selected_broll_items(self):
        sel_items = [li.data(Qt.UserRole) for li in self.st_grid.selectedItems() if isinstance(li.data(Qt.UserRole), dict)]
        if not sel_items and self._st_sel is not None:
            sel_items = [self._st_sel]
        return sel_items

    def _stock_add(self):
        from . import stock
        items = self._selected_broll_items()
        if not items:
            return
        vt = self._dedicated_broll_vt()
        t_cur = self._next_broll_start(vt)
        added = 0
        dl_queued = 0
        failed_msgs = []
        for it in items:
            lp = it.get("local_path") or (stock.have(it) if it.get("source") in ("pexels", "pixabay", "google_images") else None)
            if lp and os.path.isfile(lp) and os.path.getsize(lp) > 0:
                ok, info_res = self._insert_broll_file(lp, start=t_cur, vt=vt, meta=it, undo=(added == 0), notify=False)
                if ok and info_res > 0:
                    added += info_res
                    t_cur = self._next_broll_start(vt, min_start=t_cur)
                elif not ok:
                    failed_msgs.append(str(info_res))
            else:
                d_est = float(it.get("duration") or 5.0)
                self._stock_fetch(it, then_add=True, placement={"start": t_cur, "vt": vt, "dur": None})
                t_cur = round(t_cur + max(0.5, d_est), 4)
                dl_queued += 1
        if added:
            self._seq_changed()
            self._show_layers()
            msg = f"✔ Added {added} B-roll clip(s) on V{vt + 1}"
            if dl_queued:
                msg += f" · downloading {dl_queued} more..."
            self.st_info.setText(msg)
            self.status.setText(msg)
        elif dl_queued:
            msg = f"⬇ Downloading {dl_queued} B-roll clip(s) -> will insert automatically..."
            self.st_info.setText(msg)
            self.status.setText(msg)
        elif failed_msgs:
            msg = "✖ " + failed_msgs[0]
            self.st_info.setText(msg)
            self.status.setText(msg)

    def _broll_replace_selected(self):
        from . import stock
        items = self._selected_broll_items()
        if not items:
            return
        it = items[0]
        lp = it.get("local_path") or (stock.have(it) if it.get("source") in ("pexels", "pixabay", "google_images") else None)
        if not lp or not os.path.isfile(lp):
            self.status.setText("⬇ Wait for download to finish before replacing.")
            return
        kind, idx = self.csel
        if kind not in ("v", "a") or idx < 0:
            self.status.setText("Select a video or B-roll clip on the timeline first.")
            return
        lst = self.clips if kind == "v" else self.aclips
        if not (0 <= idx < len(lst)):
            return
        info = media.probe(lp)
        if not info.get("has_video"):
            return
        self.push_undo()
        old = lst[idx]
        old_dur = max(0.2, Q.dur(old))
        src_dur = old_dur * Q.speed(old) if info.get("image") else float(info.get("duration") or old_dur)
        old["src"] = lp
        old["info"] = info
        old["in"] = 0.0
        old["out"] = min(src_dur, old_dur * Q.speed(old))
        self._bin_add(lp)
        self._seq_changed()
        self.status.setText("⇄ Replaced timeline clip with " + os.path.basename(lp))

    def _broll_toggle_fav(self, item=None):
        from . import broll_library as BL
        targets = [item] if isinstance(item, dict) else self._selected_broll_items()
        if not targets:
            return
        for it in targets:
            lp = it.get("local_path")
            if not lp:
                continue
            nf = not bool(it.get("favorite"))
            BL.set_favorite(lp, nf)
            it["favorite"] = nf
        self._broll_update_nav_counts()
        self._broll_update_selection_ui()
        self.st_grid.viewport().update()

    def _broll_edit_tags(self, it):
        from . import broll_library as BL
        lp = it.get("local_path")
        if not lp:
            return
        txt, ok = QInputDialog.getText(self, "Edit B-Roll Tags", "Comma-separated keywords/tags:", text=it.get("tags") or "")
        if ok:
            cleaned = BL.set_tags(lp, txt)
            it["tags"] = cleaned
            self.st_grid.viewport().update()

    def _broll_context_menu(self, pos):
        li = self.st_grid.itemAt(pos)
        if li is None:
            return
        it = li.data(Qt.UserRole) or {}
        m = QMenu(self)
        m.addAction("▶ Preview", lambda: self._stock_pick(li))
        m.addAction("＋ Add Selected at Playhead", self._stock_add)
        m.addAction("⇄ Replace Selected Timeline Clip", self._broll_replace_selected)
        if it.get("local_path"):
            m.addSeparator()
            m.addAction("★ Toggle Favorite", lambda: self._broll_toggle_fav(it))
            m.addAction("🏷 Edit Tags...", lambda: self._broll_edit_tags(it))
        m.exec(self.st_grid.viewport().mapToGlobal(pos))

    def _ab_save_google_cfg(self):
        keys = dict(self.settings.get("stock_keys") or {})
        keys["google_key"] = self.ab_gkey.text().strip()
        keys["google_cx"] = self.ab_gcx.text().strip()
        self.settings["stock_keys"] = keys
        save_settings(self.settings)
        self.st_info.setText("✔ Saved Google Custom Search Image API settings.")
        self.status.setText("✔ Google Images API settings saved.")

    def _ab_notice(self, text, kind="info", progress=None, done=False, cancel=True):
        """Auto B-Roll news the user always sees, whatever tab is open: a card in the corner (with a progress bar
        while it works) and the status line. done=True ends the card (it closes by itself after a few seconds)."""
        try:
            self.status.setText(("Auto B-Roll: " + text)[:160])
        except Exception:
            pass
        t = getattr(self, "_ab_toast", None)
        try:
            if t is not None and not done and t.isVisible():
                t.update_toast(text=text, kind=kind, progress=progress)
                return
            if t is not None:
                t.close_toast()
        except Exception:
            pass
        self._ab_toast = None
        w = getattr(self, "_auto_broll_worker", None)
        acts = [("Cancel", lambda *_a: self.run_auto_broll())] if (cancel and not done and w is not None) else []
        try:
            t = notify(self, "Auto B-Roll", text, kind, actions=acts, key="auto_broll",
                       timeout=(8000 if kind != "error" else 0) if done else 0, tray=done)
            if t is not None and progress is not None and not done:
                t.update_toast(progress=progress)
            self._ab_toast = None if done else t
        except Exception:
            self._ab_toast = None

    def run_auto_broll(self):
        """Reuse existing Caption Generator data (caps or raw_words); run 5-layer B-Roll waterfall in QThread."""
        cur_w = getattr(self, "_auto_broll_worker", None)
        if cur_w is not None and cur_w.isRunning():
            cur_w.cancel()
            self.st_info.setText("⏹ Cancelling Auto B-Roll...")
            self._ab_notice("Stopping...", "info", progress=2.0)
            return
        if not self.caps and not self.raw_words:
            if not self.media_path:
                QMessageBox.information(self, "Auto B-Roll", "Load audio/video and generate or import captions first.")
                return
            self._auto_broll_after_gen = True
            self.st_info.setText("🎙 Generating transcript once for Captions + Auto B-Roll...")
            self._ab_notice("Making captions first. Auto B-Roll starts by itself when they are ready.", "info",
                            progress=2.0, cancel=False)
            self.generate()
            return
        from . import auto_broll as AB
        self.auto_broll_btn.setText("⏹  Cancel B-Roll")
        self.st_info.hide()
        if hasattr(self, "ab_prog"):
            self.ab_prog.set_state(BlueOceanFishProgress.STATE_PROCESSING, progress=0.02,
                                   status="Auto B-Roll", detail="Analyzing captions...")
            self.ab_prog.show()
        self._ab_last_note = 0.0
        root = self._broll_root()
        orient = self.st_orient.currentData() or ("portrait" if self.canvas()[1] > self.canvas()[0] else "landscape")
        px_key = self._stock_key("pexels")
        pb_key = self._stock_key("pixabay")
        gk = self._stock_key("google_key")
        gcx = self._stock_key("google_cx")
        caps_copy = copy.deepcopy(self.caps) if self.caps else []
        words_copy = copy.deepcopy(self.raw_words) if self.raw_words else []
        tl_dur = max(0.0, float(self.duration()))
        if tl_dur > 0.05:
            caps_copy = [c for c in caps_copy if float(c.get("s", 0.0)) < tl_dur + 0.25]
            words_copy = [w for w in words_copy if float(w.get("s", 0.0)) < tl_dur + 0.25]
        sel_idx = -1
        self._auto_prog_vt = None
        self._auto_prog_keys = set()
        self._auto_prog_undo_done = False
        self._auto_prog_errors = []
        self._auto_fill_gaps = True
        self._auto_target_end = tl_dur

        worker = AB.AutoBRollWorker(
            caps_copy, raw_words=words_copy, selected_idx=sel_idx, root=root, orient=orient,
            pexels_key=px_key, pixabay_key=pb_key, google_key=gk, google_cx=gcx,
            max_slots=0, timeline_end=tl_dur, fill_gaps=True,
            documentary_mode=bool(getattr(self, "ab_doc_mode", None) and self.ab_doc_mode.isChecked()),
            parent=self,
        )
        def _on_ab_prog(cur, tot, msg):
            frac = max(0.0, min(1.0, float(cur) / max(1, tot)))
            short_msg = str(msg or "")
            if len(short_msg) > 48:
                short_msg = short_msg[:47] + "…"
            if hasattr(self, "ab_prog"):
                self.ab_prog.show()
                self.st_info.hide()
                self.ab_prog.set_progress(frac, status=f"[{cur}/{tot}]", detail=f"{cur}/{tot} · {short_msg}")
            else:
                self.st_info.setText(f"[{cur}/{tot}] {msg}")
            import time as _t
            now = _t.monotonic()
            if now - getattr(self, "_ab_last_note", 0.0) > 0.4 or cur >= tot:  # the card follows, a few times a second
                self._ab_last_note = now
                self._ab_notice("Working on part %d of %d: %s" % (cur, tot, short_msg or "looking for clips"), "info",
                                progress=frac)

        def _on_ab_err(err):
            if hasattr(self, "ab_prog"):
                self.ab_prog.set_state(BlueOceanFishProgress.STATE_FAILED, detail=str(err))
                QTimer.singleShot(1400, lambda: (self.ab_prog.hide(), self.st_info.show()))
            self.st_info.setText("✖ Auto B-Roll error: " + str(err))
            self._ab_notice("Stopped with an error: %s" % str(err)[:200], "error", done=True)

        worker.progress.connect(_on_ab_prog)
        worker.asset_ready.connect(self._apply_auto_item)
        worker.error.connect(_on_ab_err)
        worker.finished_work.connect(self._apply_auto_broll)
        self._auto_broll_worker = worker
        worker.start()
        self._ab_notice("Started. Reading your captions to find what each part is about...", "info", progress=2.0)

    def _insert_auto_placement(self, pl, vt):
        ok, res = self._insert_broll_file(
            pl.get("path"), start=pl.get("start"), target_dur=pl.get("dur"),
            vt=vt, meta=pl, undo=False, notify=False,
        )
        if not ok:
            errs = self.__dict__.setdefault("_auto_prog_errors", [])
            errs.append(str(res))
            return False
        return True

    def _apply_auto_item(self, pl):
        """Progressively insert each validated Auto B-Roll clip onto the timeline as soon as it becomes ready."""
        if not isinstance(pl, dict) or not pl.get("path"):
            return
        if not (self.clips or self.aclips or self.caps):
            return
        pk = (round(float(pl.get("start", 0.0)), 3), os.path.abspath(pl["path"]))
        if pk in getattr(self, "_auto_prog_keys", ()):
            return
        if not getattr(self, "_auto_prog_undo_done", False):
            self.push_undo()
            self._auto_prog_undo_done = True
        if getattr(self, "_auto_prog_vt", None) is None:
            self._auto_prog_vt = self._dedicated_broll_vt()
        if self._insert_auto_placement(pl, self._auto_prog_vt):
            self.__dict__.setdefault("_auto_prog_keys", set()).add(pk)
            self._seq_changed()
            self._show_layers()
        elif getattr(self, "_auto_prog_errors", None):
            err = self._auto_prog_errors[-1]
            self.st_info.setText("⚠ " + err)
            self.status.setText("⚠ " + err)

    def _apply_auto_broll(self, res):
        self.auto_broll_btn.setEnabled(True)
        self.auto_broll_btn.setText("✦  Auto B-Roll")
        if hasattr(self, "ab_prog"):
            self.ab_prog.set_state(BlueOceanFishProgress.STATE_COMPLETED, progress=1.0, detail="Done")
            QTimer.singleShot(1100, lambda: (self.ab_prog.hide(), self.st_info.show()))
        else:
            self.st_info.show()
        if not isinstance(res, dict) or not res.get("ok"):
            err = str((res or {}).get("error", "") or "")
            self.st_info.setText("✖ Auto B-Roll error: " + err)
            if "cancel" in err.lower():
                self._ab_notice("Stopped. Clips added so far stay on the timeline (Undo removes them).", "info",
                                done=True)
            else:
                self._ab_notice("Could not finish: %s" % (err[:200] or "unknown error"), "error", done=True)
            return
        pls = res.get("placements") or []
        stats = res.get("stats") or {}
        if not pls:
            warns = " · ".join(stats.get("warnings") or [])
            msg = f"Analyzed {stats.get('segments_analyzed', 0)} segment(s): no matching B-roll or image found."
            if warns:
                msg += " " + warns
            self.st_info.setText(msg)
            self._ab_notice("Finished, but no matching clips or pictures were found. Check your internet, or add "
                            "a Pexels or Pixabay key in Settings.", "warn", done=True)
            return
        prog_keys = getattr(self, "_auto_prog_keys", set())
        vt = getattr(self, "_auto_prog_vt", None) or self._dedicated_broll_vt()
        remaining = [pl for pl in pls if (round(float(pl.get("start", 0.0)), 3), os.path.abspath(pl["path"])) not in prog_keys]
        if remaining and not getattr(self, "_auto_prog_undo_done", False):
            self.push_undo()
        placed_now = 0
        for pl in remaining:
            if self._insert_auto_placement(pl, vt):
                placed_now += 1
        total_placed = len(prog_keys) + placed_now
        errs = list(getattr(self, "_auto_prog_errors", []))
        fill_gaps = getattr(self, "_auto_fill_gaps", False)
        target_end = float(getattr(self, "_auto_target_end", 0.0) or 0.0)
        self._auto_prog_keys = set()
        self._auto_prog_vt = None
        self._auto_prog_undo_done = False
        self._auto_prog_errors = []
        self._auto_fill_gaps = False
        self._auto_target_end = 0.0
        if total_placed > 0:
            if fill_gaps:
                self._close_broll_gaps(vt, target_end=target_end)
            self._seq_changed()
            self._show_layers()
            self._broll_update_nav_counts()
            self._broll_refresh_local()
            summary = (
                f"✔ {stats.get('segments_analyzed', total_placed)} segments analyzed · "
                f"{stats.get('video_matches', 0)} videos ({stats.get('videos_downloaded', 0)} downloaded) · "
                f"{stats.get('image_fallbacks', 0)} images ({stats.get('images_downloaded', 0)} downloaded) · "
                f"{total_placed} inserted on V{vt + 1} · {stats.get('failed_segments', 0)} missing"
            )
            if errs:
                summary += " ⚠ Insert errors: " + "; ".join(errs[:2])
            elif stats.get("warnings"):
                summary += " ⚠ " + " | ".join(stats["warnings"][:2])
            self.st_info.setText(summary)
            self.status.setText(summary)
            self._ab_notice("Done: %d clip%s added on track V%d.%s" % (
                total_placed, "" if total_placed == 1 else "s", vt + 1,
                " Some parts had nothing that fit." if stats.get("failed_segments") else ""), "ok", done=True)
        else:
            err_msg = errs[0] if errs else "Failed to insert downloaded B-roll onto timeline (no valid video stream)."
            self.st_info.setText("✖ " + err_msg)
            self.status.setText("✖ " + err_msg)
            self._ab_notice("Could not add the clips: %s" % err_msg[:200], "error", done=True)

    def _extend_broll_gap(self, a, gap, vt):
        """Fill `gap` seconds immediately after clip `a` on track `vt` without shifting subsequent clip starts."""
        if gap <= 0.02:
            return []
        end_t = float(a.get("start", 0.0)) + Q.dur(a)
        info = a.get("info") or {}
        if info.get("image"):
            a["out"] = round(float(a.get("out", 0.0)) + gap, 4)
            return []
        sp = Q.speed(a)
        src_dur = float(info.get("duration") or 0.0)
        avail = max(0.0, (src_dur - float(a.get("out", 0.0))) / sp) if src_dur > 0.0 else 0.0
        extra = []
        if avail > 0.02:
            take = min(avail, gap)
            a["out"] = round(float(a.get("out", 0.0)) + take * sp, 4)
            end_t = round(end_t + take, 4)
            gap = round(gap - take, 4)
        rem = gap
        t_off = end_t
        loops = 0
        span = src_dur / sp if src_dur > 0.4 else max(rem, 1.0)
        while rem > 0.02 and loops < 60:
            take = min(span, rem)
            nc = Q.make_aclip(a["src"], info, start=t_off, vt=vt)
            nc["in"] = 0.0
            nc["out"] = round(take * sp, 4)
            if abs(sp - 1.0) > 1e-3:
                nc["speed"] = sp
            extra.append(nc)
            t_off = round(t_off + take, 4)
            rem = round(rem - take, 4)
            loops += 1
        return extra

    def _close_broll_gaps(self, vt, target_end=0.0):
        """Ensure Auto B-Roll clips on track `vt` have no gaps at start, between clips, or before timeline end."""
        track = sorted((a for a in self.aclips if int(a.get("vt") or 0) == vt), key=lambda x: float(x.get("start", 0.0)))
        if not track:
            return
        added = []
        first = track[0]
        if 0.02 < float(first.get("start", 0.0)) <= 5.0:
            lead = float(first["start"])
            first["start"] = 0.0
            info = first.get("info") or {}
            if info.get("image"):
                first["out"] = round(float(first.get("out", 0.0)) + lead, 4)
            else:
                added.extend(self._extend_broll_gap(first, lead, vt))
        for idx in range(len(track) - 1):
            cur = track[idx]
            nxt = track[idx + 1]
            cur_end = float(cur.get("start", 0.0)) + Q.dur(cur)
            for ex in added:
                ex_s = float(ex.get("start", 0.0))
                ex_e = ex_s + Q.dur(ex)
                if abs(ex_s - cur_end) < 0.02 and ex_e <= float(nxt.get("start", 0.0)) + 0.02:
                    cur = ex
                    cur_end = ex_e
            gap = float(nxt.get("start", 0.0)) - cur_end
            if gap > 0.02:
                added.extend(self._extend_broll_gap(cur, gap, vt))
        tail_end = max(float(target_end or 0.0), float(self.duration()))
        last = max(track + added, key=lambda x: float(x.get("start", 0.0)) + Q.dur(x))
        last_end = float(last.get("start", 0.0)) + Q.dur(last)
        # Only extend the last clip to close a short trailing gap (<=12s); never loop 1 clip across half the video
        if 0.02 < (tail_end - last_end) <= 12.0:
            added.extend(self._extend_broll_gap(last, tail_end - last_end, vt))
        if added:
            self.aclips.extend(added)

    def _bin_add(self, path, info=None, defer_ui=False):
        for k in range(self.bin.count()):
            if self.bin.item(k).data(Qt.UserRole) == path:
                return self.bin.item(k)
        if not isinstance(info, dict) or not info.get("duration"):
            info = media.probe(path)
        it = QListWidgetItem(os.path.basename(path))
        it.setData(Qt.UserRole, path)
        it.setData(Qt.UserRole + 1, info)
        it.setToolTip(path)
        self.bin.addItem(it)
        self._bin_icon(it)
        if not defer_ui:
            self._bin_apply_filter()
        if info.get("has_video") and path not in self.__dict__.setdefault("_bin_thumbs", {}):
            self._bin_thumbs[path] = None
            if info.get("image"):
                self._bin_thumbs[path] = QImage(path)
                self._bin_icon(it)
            else:
                br = Bridge(self)

                def job(src=path, t=min(1.0, info["duration"] * 0.1)):
                    from .paths import tool
                    r = media.run([tool("ffmpeg"), "-v", "error", "-ss", "%.2f" % t, "-i", src, "-frames:v", "1",
                                   "-vf", "scale=-2:180", "-f", "image2pipe", "-c:v", "png", "-"])
                    return r.stdout

                def done(data, src=path):
                    img = QImage()
                    img.loadFromData(data)
                    self._bin_thumbs[src] = img
                    self._bin_marks()
                br.done.connect(done)
                self._thumb_jobs = getattr(self, "_thumb_jobs", [])
                self._thumb_jobs.append(br)
                if defer_ui:
                    QTimer.singleShot(50, lambda j=job, b=br: run_bg(j, b))
                else:
                    run_bg(job, br)
        return it

    def _bin_icon(self, it):
        """A media card: the picture (or a note for audio), its length, and "Added" once it is on the timeline."""
        from PySide6.QtGui import QPainter, QFont
        from PySide6.QtCore import QRectF
        path, info = it.data(Qt.UserRole), it.data(Qt.UserRole + 1) or {}
        W, H = 300, 168
        pm = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        pm.fill(QColor("#2a2a2a"))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        img = self.__dict__.get("_bin_thumbs", {}).get(path)
        if img is not None and not img.isNull():
            k = min(W / img.width(), H / img.height())
            w, hh = img.width() * k, img.height() * k
            p.drawImage(QRectF((W - w) / 2, (H - hh) / 2, w, hh), img)
        else:
            f = QFont("Segoe UI Emoji")
            f.setPixelSize(54)
            p.setFont(f)
            p.setPen(QColor("#5DC387") if not info.get("has_video") else QColor("#888"))
            p.drawText(QRectF(0, 0, W, H), Qt.AlignCenter, "♪" if not info.get("has_video") else "🎞")
        f = QFont("Segoe UI")
        f.setPixelSize(24)
        f.setBold(True)
        p.setFont(f)

        def tag(text, right):
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(text) + 16
            r = QRectF(W - tw - 8 if right else 8, 8, tw, 34)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(r, 6, 6)
            p.setPen(QColor("#ffffff"))
            p.drawText(r, Qt.AlignCenter, text)
        if not info.get("image") and info.get("duration"):
            tag(fmt_time(info["duration"], cs=False), True)
        used = any(c["src"] == path for c in self.clips + self.aclips)
        if used:
            tag(tr("added"), False)
        p.end()
        it.setIcon(QIcon(QPixmap.fromImage(pm)))

    def _bin_marks(self):
        for k in range(self.bin.count()):
            self._bin_icon(self.bin.item(k))

    def _captions_page(self):
        w = QWidget()
        hl = QHBoxLayout(w)
        hl.setContentsMargins(8, 8, 8, 8)
        from .design_system import SIDEBAR_W, sidebar_css
        self.side = QListWidget()
        self.side.setObjectName("side")
        self.side.setFixedWidth(SIDEBAR_W)
        self.side.setStyleSheet(sidebar_css())
        self.side.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.side.setTextElideMode(Qt.ElideRight)
        from .tlicons import ui_icon
        self.side.setIconSize(QSize(15, 15))
        _side_ic_map = {
            "auto": ("bolt", "#3EA76A"),
            "_tpl": ("layout", "#3EA76A"),
            "Favorites": ("star", "#FACC15"),
            "All": ("grid", "#B4C0CE"),
            "Mine": ("folder", "#B4C0CE"),
            "Trending": ("flame", "#F97316"),
            "With Sound": ("speaker", "#B4C0CE"),
            "Cinematic": ("film", "#B4C0CE"),
            "Documentary": ("doc", "#B4C0CE"),
            "Gaming": ("gamepad", "#B4C0CE"),
            "Meme": ("smile", "#B4C0CE"),
            "NEW": ("sparkle", "#3EA76A"),
            "Hits": ("chart", "#B4C0CE"),
            "Viral Shorts": ("bolt", "#3EA76A"),
            "Animated": ("sparkle", "#F59E0B"),
        }
        self.tpl_open = bool(getattr(self, "settings", {}).get("captions_templates_expanded", True))
        self.side_keys = ["auto", "_tpl", "Favorites", "All"] + templates.CATEGORIES
        for k in self.side_keys:
            text = {"auto": tr("auto_captions"), "_tpl": tr("templates") + ("  ▴" if self.tpl_open else "  ▾"),
                    "Favorites": tr("favorites"), "All": tr("all")}.get(k, tr(k))
            it = QListWidgetItem(text)
            ic_n, ic_c = _side_ic_map.get(k, ("sparkle", "#B4C0CE"))
            it.setIcon(ui_icon(ic_n, ic_c, 15))
            if k == "_tpl":
                it.setFlags(Qt.ItemIsEnabled)  # clickable, not selectable: folds / unfolds the template list
                it.setForeground(QColor("#3EA76A"))
            self.side.addItem(it)
            if k not in ("auto", "_tpl"):
                it.setHidden(not self.tpl_open)
        self.side.currentRowChanged.connect(self._side_changed)
        self.side.itemClicked.connect(self._side_clicked)
        hl.addWidget(self.side)
        self.cap_stack = QStackedWidget()
        self.cap_stack.addWidget(self._auto_form())
        grid_w = QWidget()
        gv = QVBoxLayout(grid_w)
        gv.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍 " + tr("search"))
        self.search.textChanged.connect(lambda _: self.fill_grid())
        self.tpl_filter = QComboBox()
        for fk, flbl in (("all", "All Styles"), ("emoji", "Emoji"), ("word", "Word Highlight"), ("karaoke", "Karaoke"),
                         ("anim", "Animated"), ("box", "Boxed")):
            self.tpl_filter.addItem(flbl, fk)
        self.tpl_filter.currentIndexChanged.connect(lambda _=0: self.fill_grid())
        from .usage_tracker import SORT_OPTIONS, USAGE
        self.tpl_sort_box = QComboBox()
        for sk, snm in SORT_OPTIONS:
            self.tpl_sort_box.addItem(snm, sk)
        self.tpl_sort_box.currentIndexChanged.connect(lambda _i: self.fill_grid())
        self.tpl_reset_usage = QPushButton("↺")
        self.tpl_reset_usage.setFixedSize(28, 28)
        self.tpl_reset_usage.setToolTip("Reset Usage History for Caption Templates")
        self.tpl_reset_usage.clicked.connect(lambda: self._ws_reset_usage("caption", "Caption Templates", self.fill_grid))
        self.search.setFixedWidth(200)
        gv.addWidget(flow_row(self.search, self.tpl_filter, hgroup("Sort", self.tpl_sort_box, self.tpl_reset_usage)))
        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setIconSize(QSize(150, 96))
        self.grid.setGridSize(QSize(162, 128))
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setWordWrap(True)
        self.grid.setSelectionMode(QAbstractItemView.SingleSelection)
        self.grid.itemClicked.connect(lambda it: self.apply_template(it.data(Qt.UserRole)))
        self.grid.currentItemChanged.connect(
            lambda it, _p=None: self.apply_template(it.data(Qt.UserRole))
            if it is not None and not getattr(self, "_filling_grid", False) else None)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._grid_menu)
        from .tpl_hover import TemplateHover  # "Animated" templates play while the mouse is over them
        self._tpl_hover = TemplateHover(self.grid, self._tpl_still_icon, self.font_opts,
                                        lambda tid: tid in self.favorites())
        gv.addWidget(self.grid, 1)
        # Template Details & Sound Effect Sync bar
        td = QFrame()
        td.setObjectName("card_td_1")
        td.setStyleSheet("QFrame#card_td_1{background:#171a20;border:1px solid #262b34;border-radius:8px;}"
                         "QLabel{border:none;background:transparent;}")
        tdv = QVBoxLayout(td)
        tdv.setContentsMargins(8, 6, 8, 6)
        tdv.setSpacing(4)
        self.tpl_info = QLabel("Template")
        self.tpl_info.setWordWrap(True)
        self.tpl_info.setMinimumWidth(0)
        self.tpl_info.setStyleSheet("color:#3EA76A;font-size:11px;font-weight:600;")
        self.tpl_sfx_on = QCheckBox("SFX")
        self.tpl_sfx_on.setChecked(self.settings.get("tpl_sfx_on", False))
        self.tpl_sfx_pick = QComboBox()
        for sk, slbl in (("pop", "Pop (Soft)"), ("impact", "Impact Hit"), ("typing", "Keyboard Typing"),
                         ("glitch", "Digital Glitch"), ("whoosh", "Cinematic Whoosh"), ("ding", "Cartoon Boing/Ding")):
            self.tpl_sfx_pick.addItem(slbl, sk)
        self.tpl_sfx_play = QToolButton()
        self.tpl_sfx_play.setText("▶")
        self.tpl_sfx_play.setToolTip("Preview sound effect")
        self.tpl_sfx_play.setFixedSize(24, 24)
        self.tpl_sfx_play.clicked.connect(self._preview_tpl_sfx)
        self.tpl_sfx_vol = QSlider(Qt.Horizontal)
        self.tpl_sfx_vol.setRange(10, 100)
        self.tpl_sfx_vol.setValue(int(self.settings.get("tpl_sfx_vol", 70)))
        self.tpl_sfx_vol.setFixedWidth(68)
        self.tpl_sfx_vlbl = QLabel("%d%%" % self.tpl_sfx_vol.value())
        self.tpl_sfx_vlbl.setStyleSheet("color:#9aa5b4;font-size:11px;min-width:30px;")
        self.tpl_sfx_vol.valueChanged.connect(lambda v: self.tpl_sfx_vlbl.setText("%d%%" % v))
        self.tpl_apply_btn = QPushButton("✓ Apply Template")
        self.tpl_apply_btn.setObjectName("accent")
        self.tpl_apply_btn.clicked.connect(self._apply_template_with_sfx)
        tdv.addLayout(h(self.tpl_info, "stretch", self.tpl_apply_btn))
        tdv.addWidget(flow_row(self.tpl_sfx_on, self.tpl_sfx_pick, hgroup(self.tpl_sfx_play, self.tpl_sfx_vol, self.tpl_sfx_vlbl)))
        gv.addWidget(td)
        self.cap_stack.addWidget(grid_w)
        hl.addWidget(self.cap_stack, 1)
        self.side.setCurrentRow(0)
        return w

    def _auto_form(self):
        from PySide6.QtWidgets import QGridLayout, QSizePolicy

        outer = QWidget()
        ov = QVBoxLayout(outer)
        ov.setContentsMargins(8, 4, 4, 4)
        ov.setSpacing(10)

        from .tlicons import ui_icon, ui_pixmap
        # Header row: Auto Captions title + subtitle + Recommended Settings pill
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr_txt = QVBoxLayout()
        hdr_txt.setContentsMargins(0, 0, 0, 0)
        hdr_txt.setSpacing(2)
        htitle_row = QHBoxLayout()
        htitle_row.setContentsMargins(0, 0, 0, 0)
        htitle_row.setSpacing(7)
        htitle_ic = QLabel()
        htitle_ic.setPixmap(ui_pixmap("gear", "#E8EEF5", 17))
        htitle_ic.setFixedSize(18, 18)
        htitle = QLabel("Auto Captions Settings")
        htitle.setWordWrap(True)
        htitle.setStyleSheet("font-size:15px;font-weight:700;color:#f8fafc;")
        htitle_row.addWidget(htitle_ic, 0, Qt.AlignVCenter)
        htitle_row.addWidget(htitle, 1, Qt.AlignVCenter)
        hsub = QLabel("Generate word-synced captions offline or translate automatically.")
        hsub.setWordWrap(True)
        hsub.setStyleSheet("font-size:11px;color:#94a3b8;")
        hdr_txt.addLayout(htitle_row)
        hdr_txt.addWidget(hsub)
        rec_pill = QPushButton(" " + tr("tip_title"))
        rec_pill.setIcon(ui_icon("crown", "#FACC15", 14))
        rec_pill.setIconSize(QSize(14, 14))
        rec_pill.setCursor(Qt.PointingHandCursor)
        rec_pill.setStyleSheet(
            "QPushButton{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #2B2A1A,stop:1 #1C1B12);"
            "color:#FDE047;border:1px solid #854D0E;border-top:1px solid #CA8A04;border-radius:14px;"
            "padding:5px 12px;font-size:11px;font-weight:600;}"
            "QPushButton:hover{background:#35331E;border-color:#FACC15;}"
        )
        rec_pill.clicked.connect(lambda: (self._tips_toggled(True),
                                          self.tips_on.setChecked(True) if hasattr(self, "tips_on") else None,
                                          self.refresh_models()))
        hdr.addLayout(hdr_txt, 1)
        hdr.addWidget(rec_pill, 0, Qt.AlignTop)
        ov.addLayout(hdr)

        # Scrollable settings card + PC recommendation card
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sa.setMinimumHeight(90)
        w = QWidget()
        w.setMinimumWidth(0)
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 4, 0)
        v.setSpacing(8)

        settings_card = QFrame()
        settings_card.setMinimumWidth(0)
        settings_card.setStyleSheet(
            "QFrame#capCard{background:#15191c;border:1px solid #262e2a;border-radius:10px;}"
            "QFrame#capCard QLabel{background:transparent;border:none;color:#cbd5e1;font-size:12px;font-weight:500;}"
            "QFrame#capCard QComboBox, QFrame#capCard QSpinBox{"
            "background:#1d2327;color:#f1f5f9;border:1px solid #303a35;border-radius:7px;padding:4px 10px;font-size:12px;}"
            "QFrame#capCard QComboBox:hover, QFrame#capCard QSpinBox:hover{border-color:#3BA166;}"
        )
        settings_card.setObjectName("capCard")
        sc_lay = QVBoxLayout(settings_card)
        sc_lay.setContentsMargins(12, 10, 12, 10)
        sc_lay.setSpacing(8)

        self.lang_in = QComboBox()
        self.lang_in.addItem(tr("auto_detect"), "")
        for code, name in engine.LANGUAGES:
            self.lang_in.addItem(name, code)
        self.lang_in.setMaxVisibleItems(20)
        last = self.settings.get("spoken", "")
        i = self.lang_in.findData(last)
        self.lang_in.setCurrentIndex(max(0, i))
        self.model_in = QComboBox()
        self.dev_in = QComboBox()
        self.dev_in.addItem(tr("dev_auto"), "auto")
        self.dev_in.addItem("NVIDIA GPU (CUDA)", "cuda")
        self.dev_in.addItem("CPU", "cpu")
        self.dev_in.setCurrentIndex(max(0, self.dev_in.findData(self.settings.get("device", "auto"))))
        self.fast_in = QCheckBox(tr("fast"))
        self.fast_in.setChecked(self.settings.get("fast", False))
        self.fast_in.setToolTip(tr("fast_tip"))
        self.words_in = QSpinBox()
        self.words_in.setRange(1, 12)
        self.words_in.setValue(self.settings.get("words", 4))
        self.out_in = QComboBox()
        for k in ("same", "roman", "en"):
            self.out_in.addItem(tr("out_" + k), k)
        self.out_in.setCurrentIndex(max(0, self.out_in.findData(self.settings.get("cap_out", "same"))))
        self.out_in.setToolTip(tr("out_tip"))
        self.cap_style_quick = QComboBox()
        for _t in templates.TEMPLATES:
            self.cap_style_quick.addItem(_t["name"], _t["id"])
        self.cap_style_quick.setCurrentIndex(max(0, self.cap_style_quick.findData(self.tpl_id)))
        self.cap_style_quick.currentIndexChanged.connect(
            lambda _i: self.apply_template(self.cap_style_quick.currentData(), push=True) if self.cap_style_quick.currentData() else None
        )

        # Every control is Expanding inside a two-column responsive FormGrid so all 6 inputs share
        # identical left/right edges. Emoji/highlight behavior is controlled by the selected Caption Style.
        for inp in (self.lang_in, self.out_in, self.model_in, self.dev_in, self.words_in, self.cap_style_quick):
            inp.setFixedHeight(30)
            inp.setMinimumWidth(0)
            inp.setMaximumWidth(16777215)
            if isinstance(inp, QComboBox):
                inp.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                inp.setMinimumContentsLength(4)
            inp.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.cap_form = FormGrid([
            (("globe", tr("spoken_lang")), self.lang_in),
            (("cc", tr("cap_output")), self.out_in),
            (("cpu", tr("model")), self.model_in),
            (("gpu", tr("device")), self.dev_in),
            (("hash", tr("words_per")), self.words_in),
            (("layers", "Caption Style"), self.cap_style_quick),
        ])
        sc_lay.addWidget(self.cap_form)
        sc_lay.addWidget(self.fast_in)
        self.gpu_label = QLabel("")
        self.gpu_label.setWordWrap(True)
        self.gpu_label.setStyleSheet("color:#94a3b8;font-size:11px;padding-top:2px;")
        sc_lay.addWidget(self.gpu_label)
        v.addWidget(settings_card)

        # Redesigned PC recommendation card with neon green border
        self.tip_box = QFrame()
        self.tip_box.setObjectName("tipBox")
        self.tip_box.setStyleSheet(
            "QFrame#tipBox{background:#141b15;border:1px solid #3EA76A;border-radius:10px;}"
            "QLabel{border:none;background:transparent;}"
        )
        th = QHBoxLayout(self.tip_box)
        th.setContentsMargins(12, 10, 12, 10)
        th.setSpacing(10)
        self.tip_lbl = QLabel("")
        self.tip_lbl.setWordWrap(True)
        self.tip_lbl.setTextFormat(Qt.RichText)
        self.tip_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        th.addWidget(self.tip_lbl, 1)
        tbtns = QVBoxLayout()
        tbtns.setSpacing(6)
        self.tip_close = QToolButton()
        self.tip_close.setText("✕")
        self.tip_close.setToolTip(tr("close"))
        self.tip_close.setStyleSheet("QToolButton{background:transparent;border:none;color:#9a9a9a;font-size:13px;padding:2px 6px;}"
                                     "QToolButton:hover{color:#fff;}")
        self.tip_close.clicked.connect(self._tip_dismiss)
        self.tip_use = QPushButton("✔ " + tr("tip_use"))
        self.tip_use.setObjectName("accent")
        self.tip_use.setMinimumHeight(30)
        self.tip_use.clicked.connect(self._tip_apply)
        self.tip_get = QPushButton("⬇ " + tr("tip_get"))
        self.tip_get.setMinimumHeight(30)
        self.tip_get.clicked.connect(self._tip_get)
        tbtns.addWidget(self.tip_close, 0, Qt.AlignRight)
        tbtns.addWidget(self.tip_use)
        tbtns.addWidget(self.tip_get)
        tbtns.addStretch(1)
        th.addLayout(tbtns)
        self.tip_box.hide()
        v.addWidget(self.tip_box)
        v.addStretch(1)
        sa.setWidget(w)
        ov.addWidget(sa, 1)

        # Slim 36px capsule fish progress bar (fixed-height reserved container, no extra text/log below it)
        self.prog = BlueOceanFishProgress()
        _sp_prog = self.prog.sizePolicy()
        _sp_prog.setRetainSizeWhenHidden(True)
        self.prog.setSizePolicy(_sp_prog)
        self.prog.hide()
        self.log = QLabel("")
        self.log.hide()
        ov.addWidget(self.prog)

        bot = QFrame()
        bot.setObjectName("card_bot_2")
        bot.setStyleSheet("QFrame#card_bot_2{border-top:1px solid #262b34;padding-top:8px;background:transparent;}")
        bg = QVBoxLayout(bot)
        bg.setContentsMargins(0, 6, 0, 0)
        bg.setSpacing(8)
        self.del_cur = QCheckBox(tr("delete_current"))
        self.del_cur.setChecked(True)
        srt_btn = QPushButton(" " + tr("import_srt"))
        srt_btn.setIcon(ui_icon("doc", "#D0DAE6", 14))
        srt_btn.setIconSize(QSize(14, 14))
        self.rechunk_btn = QPushButton(" " + tr("rechunk"))
        self.rechunk_btn.setIcon(ui_icon("split", "#D0DAE6", 14))
        self.rechunk_btn.setIconSize(QSize(14, 14))
        self.autofix_btn = QPushButton(" " + tr("auto_fix_caps"))
        self.autofix_btn.setIcon(ui_icon("sparkle", "#FACC15", 14))
        self.autofix_btn.setIconSize(QSize(14, 14))
        self.gen_cancel_btn = QPushButton("✕ " + tr("cancel"))
        self.gen_cancel_btn.setFixedHeight(34)
        self.gen_cancel_btn.setCursor(Qt.PointingHandCursor)
        self.gen_cancel_btn.hide()
        self.gen_cancel_btn.clicked.connect(lambda: self.cancel.set())
        self.gen_btn = QPushButton(" " + tr("generate"))
        self.gen_btn.setIcon(ui_icon("play_solid", "#042611", 13))
        self.gen_btn.setIconSize(QSize(13, 13))
        self.gen_btn.setObjectName("accent")
        for btn in (srt_btn, self.rechunk_btn, self.autofix_btn, self.gen_btn):
            btn.setFixedHeight(34)
            btn.setCursor(Qt.PointingHandCursor)
        srt_btn.clicked.connect(self.import_srt)
        self.rechunk_btn.clicked.connect(self.rechunk)
        self.autofix_btn.clicked.connect(self.auto_fix_captions)
        self.gen_btn.clicked.connect(self.generate)
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(self.autofix_btn)
        row2.addStretch(1)
        row2.addWidget(self.gen_cancel_btn)
        row2.addWidget(self.gen_btn)
        bg.addWidget(flow_row(self.del_cur, srt_btn, self.rechunk_btn, spacing=8))
        bg.addLayout(row2)
        ov.addWidget(bot)
        self._sync_gen_btn()
        QTimer.singleShot(0, self.refresh_models)
        return outer

    def _voice_page(self):
        """Text to speech (Fish Audio Cloud AI + Voice Clone, or Offline Libra-TTS)."""
        from . import fish_audio
        w = QWidget()
        v = QVBoxLayout(w)
        hint = QLabel("Generate natural AI voice-overs & real voice clones with Fish Audio, or use offline Libra-TTS.")
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        v.addWidget(hint)
        self.vdl_btn = QPushButton(tr("voice_dl"))
        self.vdl_btn.setObjectName("accent")
        self.vdl_btn.clicked.connect(self.download_voice)
        v.addLayout(h(self.vdl_btn, "stretch"))
        self.vtext = QPlainTextEdit()
        self.vtext.setPlaceholderText(tr("voice_text"))
        self.vtext.setPlainText(self.settings.get("voice_text", ""))
        v.addWidget(self.vtext, 1)
        form = QFormLayout()
        self.vengine = QComboBox()
        self.vengine.addItem("🐟 Fish Audio AI (Cloud · Voice Clone)", "fish")
        self.vengine.addItem("💻 Libra-TTS (Offline · Local CPU)", "libra")
        eng_saved = self.settings.get("voice_engine", "fish")
        ei = self.vengine.findData(eng_saved)
        if ei >= 0:
            self.vengine.setCurrentIndex(ei)

        self.vlang = QComboBox()
        for code, name in tts.LANGS:
            self.vlang.addItem(tr("auto_detect") if code == "auto" else name, code)
        from PySide6.QtWidgets import QSizePolicy
        self.vname = QComboBox()
        self.vname.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._fish_popular = []
        vclone_btn = self.vclone_btn = QToolButton()
        vclone_btn.setText("🎙 Clone...")
        vclone_btn.setToolTip("Clone any voice from a 5-25s audio/video sample")
        vclone_btn.clicked.connect(self._clone_voice_dlg)
        self._vfish_load_btn = QToolButton()
        self._vfish_load_btn.setText("🔄")
        self._vfish_load_btn.setToolTip("Load popular Fish Audio community voices")
        self._vfish_load_btn.clicked.connect(self._load_fish_voices)
        vclone_del = QToolButton()
        vclone_del.setText("🗑")
        vclone_del.setToolTip("Delete selected cloned voice")
        vclone_del.clicked.connect(self._delete_cloned_voice)

        self.vfish_ref = QLineEdit()
        self.vfish_ref.setPlaceholderText("Optional: paste Fish Audio voice/model ID")
        self.vfish_ref.setText(self.settings.get("fish_ref_id", ""))

        self.vfish_style = QComboBox()
        for tag, lbl in fish_audio.STYLES:
            self.vfish_style.addItem(lbl, tag)
        fs_i = self.vfish_style.findData(self.settings.get("fish_style", ""))
        if fs_i >= 0:
            self.vfish_style.setCurrentIndex(fs_i)

        self.vpitch = QDoubleSpinBox()
        self.vpitch.setRange(-6.0, 6.0)
        self.vpitch.setSingleStep(0.5)
        self.vpitch.setDecimals(1)
        self.vpitch.setSuffix(" st")
        self.vpitch.setToolTip("Pitch shift in semitones (-6 deeper to +6 higher)")
        self.vpitch.setValue(float(self.settings.get("fish_pitch", 0.0)))

        self.vfish_temp = QDoubleSpinBox()
        self.vfish_temp.setRange(0.2, 1.0)
        self.vfish_temp.setSingleStep(0.05)
        self.vfish_temp.setDecimals(2)
        self.vfish_temp.setPrefix("Expr ")
        self.vfish_temp.setToolTip("Voice expressiveness / temperature (0.2 steady - 1.0 expressive)")
        self.vfish_temp.setValue(float(self.settings.get("fish_temp", 0.75)))

        self.vfish_vol = QDoubleSpinBox()
        self.vfish_vol.setRange(-10.0, 10.0)
        self.vfish_vol.setSingleStep(1.0)
        self.vfish_vol.setDecimals(0)
        self.vfish_vol.setSuffix(" dB")
        self.vfish_vol.setToolTip("Voice volume boost/cut in dB")
        self.vfish_vol.setValue(float(self.settings.get("fish_vol", 0.0)))

        self._vfish_tune_w = QWidget()
        _ft_l = QHBoxLayout(self._vfish_tune_w)
        _ft_l.setContentsMargins(0, 0, 0, 0)
        _ft_l.setSpacing(6)
        _ft_l.addWidget(self.vpitch, 1)
        _ft_l.addWidget(self.vfish_temp, 1)
        _ft_l.addWidget(self.vfish_vol, 1)

        self.vstyle = QComboBox()
        self.vstyle.addItem(tr("voice_nostyle"), "")
        for n in tts.STYLES:
            self.vstyle.addItem(n.capitalize(), n)
        self.vpace = QComboBox()
        for k in ("normal", "slow", "fast"):
            self.vpace.addItem(tr("pace_" + k), k)
        self.vspeed = QDoubleSpinBox()
        self.vspeed.setRange(0.7, 1.5)
        self.vspeed.setSingleStep(0.05)
        self.vspeed.setSuffix(" x")
        for cb, key in ((self.vlang, "voice_lang"), (self.vstyle, "voice_style"), (self.vpace, "voice_pace")):
            i = cb.findData(self.settings.get(key))
            if i >= 0:
                cb.setCurrentIndex(i)
        self.vspeed.setValue(float(self.settings.get("voice_speed", 1.0)))

        self._vform = form
        form.addRow("Engine", self.vengine)
        form.addRow(tr("language"), self.vlang)
        form.addRow(tr("voice_name"), h(self.vname, vclone_btn, self._vfish_load_btn, vclone_del))
        form.addRow("Voice ID", self.vfish_ref)
        form.addRow("Style", self.vfish_style)
        form.addRow("Pitch / Tone", self._vfish_tune_w)
        form.addRow(tr("voice_style"), self.vstyle)
        form.addRow(tr("voice_pace"), self.vpace)
        form.addRow(tr("voice_speed"), self.vspeed)
        v.addLayout(form)
        self.vgen = QPushButton(tr("voice_make"))
        self.vgen.setObjectName("accent")
        self.vgen.setMinimumHeight(36)
        self.vgen.clicked.connect(self.make_voice)
        v.addWidget(self.vgen)
        self.vprog = QProgressBar()
        self.vprog.setRange(0, 1000)
        self.vprog.setFixedHeight(6)
        self.vprog.setTextVisible(False)
        self.vprog.hide()
        v.addWidget(self.vprog)
        self.vlog = QLabel("")
        self.vlog.setWordWrap(True)
        self.vlog.setObjectName("hint")
        v.addWidget(self.vlog)
        self.vplay = QPushButton("▶ " + tr("voice_play"))
        self.vplay.clicked.connect(self.play_voice)
        self.vadd = QPushButton("＋ " + tr("add_to_timeline"))
        self.vadd.clicked.connect(self.voice_to_timeline)
        self.vsave = QPushButton("💾 " + tr("voice_save"))
        self.vsave.clicked.connect(self.save_voice)
        for b in (self.vplay, self.vadd, self.vsave):
            b.setEnabled(False)
        vo = QPushButton("📂")
        vo.setToolTip(tr("open_folder"))
        vo.clicked.connect(lambda: (os.makedirs(tts.OUT, exist_ok=True),
                                    QDesktopServices.openUrl(QUrl.fromLocalFile(tts.OUT))))
        v.addWidget(flow_row(self.vplay, self.vadd, self.vsave, vo))
        self.vplayer.playbackStateChanged.connect(
            lambda s: self.vplay.setText(("❚❚ " if s == QMediaPlayer.PlayingState else "▶ ") + tr("voice_play")))
        self.voice_busy = False
        self.voice_cancel = threading.Event()
        self.last_voice = None
        self.vengine.currentIndexChanged.connect(self._on_voice_engine_changed)
        self._vname_fill()
        self._on_voice_engine_changed()
        return w

    def _on_voice_engine_changed(self):
        is_fish = (self.vengine.currentData() == "fish")
        for wdg, vis in (
            (self.vfish_ref, is_fish),
            (self.vfish_style, is_fish),
            (self._vfish_tune_w, is_fish),
            (self.vlang, not is_fish),
            (self.vstyle, not is_fish),
            (self.vpace, not is_fish),
        ):
            self._vform.setRowVisible(wdg, vis)
        self._vfish_load_btn.setVisible(is_fish)
        self._vname_fill()
        self.refresh_voice()

    def _load_fish_voices(self):
        from . import fish_audio
        key = fish_audio.DEFAULT_API_KEY
        self.vlog.setText("Loading popular Fish Audio voices...")
        br = Bridge(self)

        def done(items):
            self._fish_popular = items or []
            self._vname_fill()
            self.vlog.setText(f"✔ Loaded {len(self._fish_popular)} Fish Audio voices")

        br.done.connect(done)
        br.failed.connect(lambda m: self.vlog.setText("✖ " + m[:180]))
        self._vpop_br = br
        run_bg(lambda: fish_audio.list_popular_voices(key, limit=25, force=True), br)

    def refresh_voice(self):
        is_fish = hasattr(self, "vengine") and self.vengine.currentData() == "fish"
        if is_fish:
            self.vdl_btn.setVisible(False)
            self.vgen.setEnabled(True)
            if self.vlog.text() == tr("voice_need"):
                self.vlog.setText("")
            return
        ok = tts.installed()
        self.vdl_btn.setVisible(not ok and not self.voice_busy)
        self.vgen.setEnabled(ok or self.voice_busy)
        if not ok and not self.voice_busy:
            self.vlog.setText(tr("voice_need"))
        elif ok and self.vlog.text() == tr("voice_need"):
            self.vlog.setText("")

    def download_voice(self):
        if self.voice_busy:
            return
        self.voice_busy = True
        self.vdl_btn.hide()
        self.vprog.show()
        timer = QTimer(self)

        def poll():
            got = engine.folder_size(tts.DIR)
            self.vprog.setValue(int(min(0.99, got / tts.BYTES) * 1000))
            self.vlog.setText("%s: %d%%  (%.0f / %.0f MB)" % (tr("download"), min(99, got * 100 / tts.BYTES),
                                                               got / 1e6, tts.BYTES / 1e6))
        timer.timeout.connect(poll)
        timer.start(800)
        br = Bridge(self)

        def end(msg):
            timer.stop()
            self.voice_busy = False
            self.vprog.hide()
            self.vlog.setText(msg)
            self.refresh_voice()
        br.done.connect(lambda _: end("✔ " + tr("installed")))
        br.failed.connect(lambda m: end("✖ " + m[:200]))
        self._vbr = br
        run_bg(tts.download, br)

    def _vname_fill(self):
        is_fish = hasattr(self, "vengine") and self.vengine.currentData() == "fish"
        cur = self.vname.currentData() if self.vname.count() else self.settings.get("fish_voice" if is_fish else "voice_name")
        self.vname.clear()
        if is_fish:
            from . import fish_audio
            self.vname.addItem("🐟 Fish Default Voice", "fish:default")
            for cl in fish_audio.list_clones():
                self.vname.addItem("🎙 Fish Clone: " + cl["name"], "fishclone:" + cl["name"])
            for mid, title in getattr(self, "_fish_popular", []):
                self.vname.addItem("🌐 " + title[:42], "fishid:" + mid)
        else:
            for n in tts.VOICES:
                self.vname.addItem(n.capitalize(), n)
            from . import voiceclone
            for cl in voiceclone.list_clones():
                self.vname.addItem("🎙 Clone: " + cl["name"], "clone:" + cl["name"])
        if cur:
            i = self.vname.findData(cur)
            if i >= 0:
                self.vname.setCurrentIndex(i)

    def _clone_voice_dlg(self):
        is_fish = hasattr(self, "vengine") and self.vengine.currentData() == "fish"
        p, _ = QFileDialog.getOpenFileName(
            self, "Select 5-25s Voice Sample", "",
            "Audio / Video (*.wav *.mp3 *.m4a *.ogg *.flac *.mp4 *.mkv);;All (*.*)")
        if not p:
            return
        name, ok = QInputDialog.getText(self, "Clone Voice", "Name for this cloned voice:", text="My Voice")
        if not ok or not name.strip():
            return
        ref_txt = ""
        if is_fish:
            ref_txt, ok2 = QInputDialog.getText(
                self, "Clone Voice (Fish Audio)",
                "Optional: Transcript of what is spoken in the sample (improves accuracy, or leave blank):",
                text="")
            if not ok2:
                return
        if self.voice_busy:
            return
        # the sample is cut and analysed off the UI thread, with a busy bar, so the app never freezes here
        self.voice_busy = True
        self.vclone_btn.setEnabled(False)
        self.vgen.setEnabled(False)
        self.vprog.setRange(0, 0)
        self.vprog.show()
        self.vlog.setText("🎙 Cloning voice from %s ..." % os.path.basename(p))
        br = Bridge(self)

        def job():
            if is_fish:
                from . import fish_audio
                return "fishclone:", fish_audio.create_clone(name.strip(), p, ref_txt.strip())
            from . import voiceclone
            return "clone:", voiceclone.create_clone(name.strip(), p)

        def end():
            self.voice_busy = False
            self.vclone_btn.setEnabled(True)
            self.vgen.setEnabled(True)
            self.vprog.setRange(0, 1000)
            self.vprog.hide()

        def done(res):
            end()
            kind, prof = res
            self._vname_fill()
            idx = self.vname.findData(kind + prof["name"])
            if idx >= 0:
                self.vname.setCurrentIndex(idx)
            if kind == "fishclone:":
                msg = f"Fish Audio voice cloned: {prof['name']} (ready to generate speech!)"
            else:
                msg = "Voice cloned: %s (base: %s, pitch: %g Hz)" % (prof["name"], prof["base"], prof["f0"])
            self.vlog.setText("✔ " + msg)
            if kind == "clone:" and not tts.installed():
                msg += "\n\nNote: Download the Libra-TTS voice model in the Voice tab (or Models) to generate speech with it."
            notify(self, "Voice cloned", msg, "ok")

        def failed(m):
            end()
            self.vlog.setText("✖ " + m[:300])
            QMessageBox.warning(self, "Clone Voice", m[:600])
        br.done.connect(done)
        br.failed.connect(failed)
        self._vcbr = br
        run_bg(job, br)

    def _delete_cloned_voice(self):
        data = self.vname.currentData() or ""
        if isinstance(data, str) and data.startswith("fishclone:"):
            from . import fish_audio
            if fish_audio.delete_clone(data[10:]):
                self._vname_fill()
                self.vlog.setText("Deleted Fish Audio cloned voice: " + data[10:])
            return
        if not isinstance(data, str) or not data.startswith("clone:"):
            return
        from . import voiceclone
        if voiceclone.delete_clone(data[6:]):
            self._vname_fill()
            self.vlog.setText("Deleted cloned voice: " + data[6:])

    def make_voice(self):
        if self.voice_busy:
            self.voice_cancel.set()
            return
        text = self.vtext.toPlainText().strip()
        if not text:
            QMessageBox.information(self, tr("app"), tr("voice_text"))
            return
        is_fish = hasattr(self, "vengine") and self.vengine.currentData() == "fish"
        if not is_fish and not tts.installed():
            self.refresh_voice()
            self._need_voice_model(then=self.make_voice)
            return
        self.settings.update(
            voice_engine="fish" if is_fish else "libra",
            voice_text=text[:20000],
            voice_lang=self.vlang.currentData(),
            voice_style=self.vstyle.currentData(),
            voice_pace=self.vpace.currentData(),
            voice_speed=self.vspeed.value(),
            fish_ref_id=self.vfish_ref.text().strip(),
            fish_style=self.vfish_style.currentData() or "",
            fish_pitch=self.vpitch.value(),
            fish_temp=self.vfish_temp.value(),
            fish_vol=self.vfish_vol.value(),
        )
        self.settings.pop("fish_api_key", None)
        self.settings.pop("fish_model", None)
        if is_fish:
            self.settings["fish_voice"] = self.vname.currentData()
        else:
            self.settings["voice_name"] = self.vname.currentData()
        save_settings(self.settings)
        self.voice_busy = True
        self.voice_cancel.clear()
        self.vgen.setText(tr("cancel"))
        self.vprog.show()
        self.vprog.setValue(0)
        self.vlog.setText("Generating with Fish Audio..." if is_fish else tr("voice_loading"))
        lang, voice = self.vlang.currentData(), self.vname.currentData()
        style = self.vstyle.currentData() or None
        pace = self.vpace.currentData()
        pace = None if pace == "normal" else pace
        speed = self.vspeed.value()
        fish_ref_custom = self.vfish_ref.text().strip()
        fish_style = self.vfish_style.currentData() or ""
        fish_pitch = float(self.vpitch.value())
        fish_temp = float(self.vfish_temp.value())
        fish_vol = float(self.vfish_vol.value())
        import time
        ext = ".mp3" if is_fish else ".wav"
        path = os.path.join(tts.OUT, "voice_%s%s" % (time.strftime("%Y%m%d_%H%M%S"), ext))
        br = Bridge(self)
        br.progress.connect(lambda f, s: (self.vprog.setValue(int(f * 1000)),
                                          self.vlog.setText("%d%%  %s" % (f * 100, s[:90]))))

        def job():
            # a full drive gets a clear message (which drive, how much space) instead of "[Errno 28] ..."
            import tempfile
            from . import diskspace as DS
            need = DS.voice_bytes(text, mp3=is_fish)
            return DS.run_guarded(_make_voice, [(path, need), (tempfile.gettempdir(), need)],
                                  partials=(path, path + ".clone.wav"), job="voice")

        def _make_voice():
            if is_fish:
                from . import fish_audio
                cprof = None
                ref_id = fish_ref_custom or None
                if isinstance(voice, str) and voice.startswith("fishclone:"):
                    cprof = fish_audio.get_clone(voice[10:])
                    ref_id = None
                elif not ref_id and isinstance(voice, str) and voice.startswith("fishid:"):
                    ref_id = voice[7:]
                return fish_audio.synthesize_to_file(
                    text, path, api_key=fish_audio.DEFAULT_API_KEY,
                    model=fish_audio.DEFAULT_MODEL, reference_id=ref_id, clone_profile=cprof,
                    speed=speed, style=fish_style, pitch=fish_pitch,
                    temperature=fish_temp, volume_db=fish_vol,
                    on_progress=br.progress.emit, cancel=self.voice_cancel,
                )
            from . import voiceclone
            cprof = voiceclone.get_clone(voice[6:]) if isinstance(voice, str) and voice.startswith("clone:") else None
            base_v = cprof["base"] if cprof else voice
            a, sr = tts.synthesize(text, lang, base_v, style, pace, on_progress=br.progress.emit,
                                   cancel=self.voice_cancel)
            br.progress.emit(0.97, "Saving the voice-over...")
            tts.save(a, sr, path, speed)
            if cprof:
                br.progress.emit(0.98, "Applying the cloned voice...")
                voiceclone.apply_clone(path, cprof, sr)
            br.progress.emit(1.0, "Done")
            return path, len(a) / sr / speed
        br.done.connect(self._voice_done)
        br.failed.connect(self._voice_failed)
        self._vbr = br
        run_bg(job, br)

    def _voice_end(self):
        self.voice_busy = False
        self.vgen.setText(tr("voice_make"))
        self.vprog.hide()

    def _voice_failed(self, msg):
        self._voice_end()
        from . import diskspace as DS
        exc = getattr(getattr(self, "_vbr", None), "exc", None)
        if exc and isinstance(exc[1], DS.DiskFullError):
            QMessageBox.warning(self, "Not enough disk space", str(exc[1]))
        self.vlog.setText("✖ " + (tr("cancelled") if "cancelled" in msg else msg[:300]))
        try:
            from . import telemetry as _tel
            err = exc[1] if exc else None
            extra = None
            if getattr(err, "kind", None) and hasattr(err, "attempts"):  # a Fish Audio failure: say how it failed
                extra = {"fish_kind": err.kind, "fish_status": err.status, "fish_attempts": err.attempts}
            _tel.capture_error("voice", msg, extra=extra, exc=exc)
        except Exception:
            pass

    def _voice_done(self, res):
        self._voice_end()
        path, secs = res
        self.last_voice = path
        for b in (self.vplay, self.vadd, self.vsave):
            b.setEnabled(True)
        self.vlog.setText("✔ %s  (%.1f s)  ·  %s" % (tr("voice_done"), secs, os.path.basename(path)))
        self.vplayer.setSource(QUrl.fromLocalFile(path))
        self.play_voice()
        try:
            from . import telemetry as _tel
            eng = self.vengine.currentData() if hasattr(self, "vengine") else "libra"
            vn = str(self.vname.currentData() or "")
            _tel.capture("voice_generated", {"engine": eng, "is_clone": vn.startswith(("fishclone:", "clone:")), "duration_s": round(float(secs or 0), 1)})
        except Exception:
            pass

    def play_voice(self):
        if not self.last_voice:
            return
        if self.vplayer.playbackState() == QMediaPlayer.PlayingState:
            self.vplayer.pause()
        else:
            if self._playing:
                self.toggle_play()
            self.vplayer.play()

    def voice_to_timeline(self):
        """The voice goes onto an audio track at the playhead (or timeline start when empty)."""
        if not self.last_voice:
            return
        self.vplayer.stop()
        self.add_media([self.last_voice], "a", self.cur_t() if (self.clips or self.aclips) else 0.0)

    def save_voice(self):
        if not self.last_voice:
            return
        base = os.path.splitext(os.path.basename(self.last_voice))[0]
        out, _ = QFileDialog.getSaveFileName(self, tr("voice_save"),
                                             os.path.join(self.settings.get("last_dir", ""), base + ".mp3"),
                                             "MP3 (*.mp3);;WAV (*.wav)")
        if not out:
            return
        import shutil
        if out.lower().endswith(".wav"):
            shutil.copyfile(self.last_voice, out)
        else:
            from .paths import tool
            from .media import NOWIN
            import subprocess
            subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-i", self.last_voice, "-c:a", "libmp3lame",
                            "-b:a", "192k", out], creationflags=NOWIN)
        self.vlog.setText("✔ " + out)

    def _models_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        hint = QLabel(tr("models_help"))
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        v.addWidget(hint)
        self.tips_on = QCheckBox("💡 " + tr("tips_on"))
        self.tips_on.setChecked(self.settings.get("pc_tips", True))
        self.tips_on.toggled.connect(self._tips_toggled)
        v.addWidget(self.tips_on)
        self.models_tip = QLabel("")
        self.models_tip.setWordWrap(True)
        self.models_tip.setTextFormat(Qt.RichText)
        v.addWidget(self.models_tip)
        self.models_box = QGridLayout()
        v.addLayout(self.models_box)
        self.models_status = QLabel("")
        self.models_status.setWordWrap(True)
        v.addWidget(self.models_status)
        ob = QPushButton(tr("open_folder"))
        ob.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(MODELS)))
        v.addLayout(h(ob, "stretch"))
        self.gpu_btn = QPushButton(tr("gpu_pack"))
        self.gpu_btn.clicked.connect(self.download_gpu)
        self.gpu_prog = QProgressBar()
        self.gpu_prog.setRange(0, 1000)
        self.gpu_prog.setFixedHeight(6)
        self.gpu_prog.setTextVisible(False)
        self.gpu_prog.hide()
        v.addSpacing(12)
        v.addLayout(h(self.gpu_btn, "stretch"))
        v.addWidget(self.gpu_prog)
        v.addStretch(1)
        return w

    def _player(self):
        self.ratio_in = QComboBox()
        self.ratio_in.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.ratio_in.setFixedHeight(26)
        for k, _ in RATIOS:
            self.ratio_in.addItem(tr("original") if k == "original" else k, k)
        self.ratio_in.currentIndexChanged.connect(self._ratio_changed)
        self.fit_in = QComboBox()
        self.fit_in.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.fit_in.setFixedHeight(26)
        for k in ("blur", "fit", "fill"):
            self.fit_in.addItem(tr("fit_" + k), k)
        self.fit_in.setToolTip(tr("fit_tip"))
        self.fit_in.currentIndexChanged.connect(self._ratio_changed)

        self.view_zoom_in = QComboBox()
        self.view_zoom_in.setFixedHeight(26)
        self.view_zoom_in.setToolTip("Viewer Zoom (Ctrl+Wheel; does not change export resolution)")
        for zlbl, zval in (("Fit", "fit"), ("25%", 0.25), ("50%", 0.5), ("75%", 0.75), ("100%", 1.0), ("150%", 1.5), ("200%", 2.0)):
            self.view_zoom_in.addItem(zlbl, zval)
        self.view_zoom_in.currentIndexChanged.connect(lambda _i: self.view.set_view_zoom(self.view_zoom_in.currentData()))

        self.view_qual_in = QComboBox()
        self.view_qual_in.setFixedHeight(25)
        self.view_qual_in.setToolTip("Preview Resolution (use 480p/720p on low-end PCs for 60 FPS scrubbing; export is always full quality)")
        for qlbl, qval in (("Auto", "auto"), ("Full", "full"), ("720p", "half"), ("480p", "quarter")):
            self.view_qual_in.addItem(qlbl, qval)
        self.view_qual_in.currentIndexChanged.connect(lambda _i: self.set_preview_quality(self.view_qual_in.currentData()))

        self.view_snap_btn = QToolButton()
        self.view_snap_btn.setText("📷")
        self.view_snap_btn.setFixedSize(25, 25)
        self.view_snap_btn.setStyleSheet("QToolButton{padding:0;font-size:12px;}")
        self.view_snap_btn.setToolTip("Export Still Frame (PNG Snapshot)")
        self.view_snap_btn.clicked.connect(self.save_current_frame_png)

        from .tlicons import ui_icon
        self.view_opts_btn = QToolButton()
        self.view_opts_btn.setIcon(ui_icon("sliders", "#C4CFD9", 14))
        self.view_opts_btn.setIconSize(QSize(14, 14))
        self.view_opts_btn.setFixedSize(25, 25)
        self.view_opts_btn.setStyleSheet("QToolButton::menu-indicator{image:none;width:0;}QToolButton{padding:0;}")
        self.view_opts_btn.setToolTip("Preview Quality, Guides, Snapshot & Viewer Options")
        self.view_opts_btn.setPopupMode(QToolButton.InstantPopup)

        self.player_fs_btn = QToolButton()
        self.player_fs_btn.setText("⛶")
        self.player_fs_btn.setFixedSize(26, 26)
        self.player_fs_btn.setStyleSheet("QToolButton{padding:0;font-size:13px;}")
        self.player_fs_btn.setToolTip("Fullscreen Preview (F11 / Esc)")
        self.player_fs_btn.clicked.connect(self.toggle_player_fullscreen)

        phdr = QWidget()
        phdr.setObjectName("playerHdr")
        phdr.setStyleSheet("QWidget#playerHdr{background:#13161C;border-bottom:1px solid #202630;border-top-left-radius:8px;border-top-right-radius:8px;}")
        phl = QHBoxLayout(phdr)
        phl.setContentsMargins(10, 5, 10, 5)
        phl.setSpacing(5)
        plbl = QLabel(tr("player"))
        plbl.setStyleSheet("font-size:12px;font-weight:700;color:#E6EDF3;letter-spacing:0.4px;background:transparent;border:none;")
        phl.addWidget(plbl)
        # Preview quality lives in Project Details (and the viewer menu); showing it here as well
        # repeated the same choice twice on screen.
        self.view_qual_in.setParent(phdr)
        self.view_qual_in.hide()
        phl.addStretch(1)
        phl.addWidget(self.ratio_in)
        phl.addWidget(self.fit_in)
        phl.addWidget(self.view_zoom_in)
        phl.addWidget(self.view_snap_btn)
        phl.addWidget(self.view_opts_btn)
        f, v = panel(phdr)
        f.setObjectName("panelPlayer")
        self.view = VideoView()
        self.view.overlay_below_fn = self._draw_overlays_below
        self.view.overlay_fn = self._draw_overlays
        self.view.layer_drag = self._layer_drag
        self.view.layer_edit.connect(self._layer_handle)
        self.view.layer_pick.connect(self._vlayer_pick)
        self.view.empty_clicked.connect(self.import_media)
        self.view.context_requested.connect(self._player_context_menu)
        self.view.zoom_changed.connect(self._sync_view_zoom_combo)
        self.view.placeholder = tr("drop")
        self.view.moved.connect(self._caption_moved)
        self.view.scaled.connect(self._caption_scaled)
        self.view.stretched.connect(self._caption_stretched)
        self.view.spec_selected.connect(self._on_spec_selected)
        self.view.spec_edited.connect(self._on_spec_edited)
        self.view.move_done.connect(self._caption_move_done)
        self._build_viewer_menu()
        v.addWidget(self.view, 1)
        self._loop_playback = False
        self._preview_speed = 1.0
        self.play_btn = QPushButton("▶")
        self.play_btn.setFixedSize(32, 32)
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.clicked.connect(self.toggle_play)
        self.time_lbl = QLabel("00:00.00 / 00:00.00")
        self.time_lbl.setObjectName("time")
        self.time_lbl.setStyleSheet(
            "font-family:'Cascadia Mono','Consolas',monospace;font-size:13px;font-weight:700;"
            "color:#4FC07F;background:transparent;border:none;padding:0 2px;"
        )
        # room for the longest time ("120:00.00 / 120:00.00"), so the time is never cut short
        self.time_lbl.setMinimumWidth(self.time_lbl.fontMetrics().horizontalAdvance("000:00.00 / 000:00.00") + 8)
        self.time_lbl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self.pos_slider = QSlider(Qt.Horizontal)
        self.pos_slider.setRange(0, 1000)
        self.pos_slider.setFixedHeight(14)
        self.pos_slider.sliderMoved.connect(lambda x: self.seek(x / 1000.0 * self.duration()))
        def tb(icon, key, fn, repeat=False, checkable=False, tip=None):
            b = QToolButton()
            b.setText(icon)
            b.setToolTip(tip if tip else tr(key))
            b.setObjectName("tool")
            b.setFixedSize(28, 26)
            b.setStyleSheet("QToolButton{padding:0;font-size:12px;}")
            if repeat:
                b.setAutoRepeat(True)
                b.setAutoRepeatDelay(280)
                b.setAutoRepeatInterval(60)
            if checkable:
                b.setCheckable(True)
                b.toggled.connect(lambda on, cb=fn: cb(on))
            else:
                b.clicked.connect(lambda _=False, cb=fn: cb())
            return b
        step = lambda d: self.seek(max(0.0, min(self.duration(), self.cur_t() + d / self._frame_rate())))
        self.stop_btn = tb("■", "stop", self.stop_playback_to_start, tip="Stop (pause & return to start)")
        self.loop_btn = tb("↻", "loop", self.set_loop_playback, checkable=True, tip="Loop Playback")
        self.play_speed_btn = QToolButton()
        self.play_speed_btn.setText("1x")
        self.play_speed_btn.setObjectName("tool")
        self.play_speed_btn.setFixedHeight(26)
        self.play_speed_btn.setStyleSheet("QToolButton::menu-indicator{image:none;width:0;}QToolButton{padding:2px 6px;font-size:11px;font-weight:700;}")
        self.play_speed_btn.setToolTip("Preview Playback Speed (does not alter clip speed)")
        self.play_speed_btn.setPopupMode(QToolButton.InstantPopup)
        self._sp_menu = QMenu(self.play_speed_btn)
        self._sp_actions = {}
        for spd in (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            sp_lbl = f"{spd:g}x"
            act = self._sp_menu.addAction(sp_lbl)
            act.setCheckable(True)
            act.setChecked(abs(spd - 1.0) < 1e-3)
            act.triggered.connect(lambda _=False, s=spd: self.set_preview_speed(s))
            self._sp_actions[spd] = act
        self.play_speed_btn.setMenu(self._sp_menu)
        self.play_btn.setObjectName("playbig")
        self.play_btn.setStyleSheet(
            "QPushButton#playbig{background:#3EA76A;color:#042611;border:none;border-radius:16px;font-size:13px;font-weight:800;padding:0;}"
            "QPushButton#playbig:hover{background:#54C081;}"
        )
        v.addLayout(h(self.pos_slider, margins=(10, 2, 10, 0)))
        # when the player is narrow, the time gets its own line above the buttons (never cut, never squeezed)
        self._time_row = QWidget()
        trl = QHBoxLayout(self._time_row)
        trl.setContentsMargins(10, 2, 10, 0)
        trl.addStretch(1)
        trl.addStretch(1)
        self._time_row.hide()
        v.addWidget(self._time_row)
        # CapCut-exact single-row transport bar (Timecode | Transport | Loop + Speed + Fullscreen)
        tbar = _ResizeWidget()
        tbar.on_resize = self._fit_transport
        self._tbar = tbar
        tbar.setObjectName("playerTransport")
        tbar.setStyleSheet("QWidget#playerTransport{background:#13161C;border-top:1px solid #1E242E;border-bottom-left-radius:8px;border-bottom-right-radius:8px;}")
        tbl = QHBoxLayout(tbar)
        tbl.setContentsMargins(10, 4, 10, 5)
        tbl.setSpacing(4)
        tbl.addWidget(self.time_lbl)
        tbl.addStretch(1)
        for bw in (
            tb("|◁", "prev_cut", self.prev_cut, tip="Previous Cut / Start"),
            tb("◁", "frame_back", lambda: step(-1), repeat=True),
            self.play_btn,
            self.stop_btn,
            tb("▷", "frame_next", lambda: step(1), repeat=True),
            tb("▷|", "next_cut", self.next_cut, tip="Next Cut / End"),
        ):
            tbl.addWidget(bw)
        tbl.addStretch(1)
        tbl.addWidget(self.loop_btn)
        tbl.addWidget(self.play_speed_btn)
        tbl.addWidget(self.player_fs_btn)
        self.ratio_in.setToolTip(tr("ratio"))
        self.fit_in.setToolTip(tr("fit_tip"))
        v.addWidget(tbar)
        f.setMinimumWidth(340)
        return f

    def _init_layout(self):
        """First show: the user's own remembered layout, or the default (scaled to this screen)."""
        hs, vs = getattr(self, "_hs", None), getattr(self, "_vs", None)
        if hs is None or hs.width() < 200:
            QTimer.singleShot(200, self._init_layout)
            return
        saved = (self.settings or {}).get("layout_v1") or {}
        hsh, vsh = saved.get("h"), saved.get("v")
        ok = (isinstance(hsh, list) and len(hsh) == 3 and isinstance(vsh, list) and len(vsh) == 2
              and all(isinstance(x, (int, float)) and 0.05 < x < 0.9 for x in hsh + vsh))
        hs_sh, vs_sh = (hsh, vsh) if ok else (LAYOUT_H, LAYOUT_V)
        mins = [max(150, hs.widget(i).minimumSizeHint().width(), hs.widget(i).minimumWidth()) for i in range(3)]
        hs.setSizes(layout_sizes(hs.width(), hs_sh, mins))
        # on a short screen the player keeps at least ~400 px (the timeline keeps at least 220 px)
        top_min = min(400, max(160, vs.height() - 220))
        vmins = [max(top_min, vs.widget(0).minimumSizeHint().height()), 140]
        vs.setSizes(layout_sizes(vs.height(), vs_sh, vmins))
        self._layout_ready = True
        self._fit_transport()

    def _save_layout(self):
        """Remember the panel sizes the user dragged to, as shares of the window (so another screen size works)."""
        hs, vs = getattr(self, "_hs", None), getattr(self, "_vs", None)
        if hs is None or not self._layout_ready:
            return
        a, b = hs.sizes(), vs.sizes()
        if sum(a) <= 0 or sum(b) <= 0:
            return
        self.settings["layout_v1"] = {"h": [round(x / float(sum(a)), 4) for x in a],
                                      "v": [round(x / float(sum(b)), 4) for x in b]}
        try:
            save_settings(self.settings)
        except Exception:
            pass

    def _fit_transport(self):
        """Time on the button row when it fits, else on its own line just above (whole and easy to read)."""
        tbar, lbl = getattr(self, "_tbar", None), getattr(self, "time_lbl", None)
        if tbar is None or lbl is None:
            return
        lay = tbar.layout()
        others = [lay.itemAt(i).widget() for i in range(lay.count())
                  if lay.itemAt(i).widget() is not None and lay.itemAt(i).widget() is not lbl]
        need = (lbl.minimumWidth() + sum(w_.sizeHint().width() for w_ in others)
                + lay.spacing() * (len(others) + 2) + 20 + 24)
        on_row = lay.indexOf(lbl) >= 0
        if tbar.width() < need and on_row:
            lay.removeWidget(lbl)
            self._time_row.layout().insertWidget(1, lbl)
            self._time_row.show()
        elif tbar.width() >= need + 12 and not on_row:  # a little slack, so it doesn't flip back and forth
            self._time_row.layout().removeWidget(lbl)
            lay.insertWidget(0, lbl)
            self._time_row.hide()

    def _sync_view_zoom_combo(self, val):
        cb = getattr(self, "view_zoom_in", None)
        if cb is None:
            return
        cb.blockSignals(True)
        for idx in range(cb.count()):
            d = cb.itemData(idx)
            if d == val or (isinstance(d, float) and isinstance(val, float) and abs(d - val) < 0.02):
                cb.setCurrentIndex(idx)
                break
        cb.blockSignals(False)

    def _build_viewer_menu(self):
        m = QMenu(self.view_opts_btn)
        m.aboutToShow.connect(lambda: self._populate_viewer_menu(m))
        self.view_opts_btn.setMenu(m)

    def _populate_viewer_menu(self, m):
        m.clear()
        m.addAction("📷  Save Current Frame as PNG...", self.save_current_frame_png)
        m.addAction("📋  Copy Current Frame", self.copy_current_frame)
        m.addSeparator()
        zm = m.addMenu("Viewer Zoom")
        for zlbl, zval in (("Fit to Viewer", "fit"), ("25%", 0.25), ("50%", 0.5), ("75%", 0.75), ("100% (Original)", 1.0), ("150%", 1.5), ("200%", 2.0)):
            a = zm.addAction(zlbl, lambda _=False, zv=zval: self.view.set_view_zoom(zv))
            a.setCheckable(True)
            cur = self.view.view_zoom
            a.setChecked(cur == zval or (isinstance(cur, float) and isinstance(zval, float) and abs(cur - zval) < 0.02))
        zm.addSeparator()
        zm.addAction("Zoom In (Ctrl+Wheel Up)", lambda: self.view.step_view_zoom(1))
        zm.addAction("Zoom Out (Ctrl+Wheel Down)", lambda: self.view.step_view_zoom(-1))

        qm = m.addMenu("Preview Quality")
        for qlbl, qval in (("Auto Performance", "auto"), ("Full Quality", "full"), ("Half Quality (1/2)", "half"), ("Quarter Quality (1/4)", "quarter")):
            a = qm.addAction(qlbl, lambda _=False, q=qval: self.set_preview_quality(q))
            a.setCheckable(True)
            a.setChecked(getattr(self.view, "preview_quality", "auto") == qval)

        gm = m.addMenu("Guides & Overlays")
        for glbl, attr in (
            ("Safe-Area Guides", "safe_zone"),
            ("Grid Guides (3×3)", "grid_guides"),
            ("Center Crosshair Guides", "center_guides"),
            ("Transparency Checkerboard", "checkerboard"),
            ("Clean Playback (Hide Handles)", "clean_playback"),
            ("Show Editing Overlays", "show_overlays"),
        ):
            a = gm.addAction(glbl)
            a.setCheckable(True)
            a.setChecked(bool(getattr(self.view, attr, False)))
            a.toggled.connect(lambda on, k=attr: self._set_viewer_flag(k, on))
        m.addSeparator()
        m.addAction("⛶  Fullscreen Preview (F11)", self.toggle_player_fullscreen)

    def _player_context_menu(self, gpos):
        m = QMenu(self)
        self._populate_viewer_menu(m)
        m.exec(gpos)

    def _set_viewer_flag(self, attr, on):
        setattr(self.view, attr, bool(on))
        if attr == "safe_zone":
            self.settings["safe_zone"] = bool(on)
            save_settings(self.settings)
        self.view.update()

    def set_preview_quality(self, q):
        self.view.set_preview_quality(q)
        self.settings["preview_quality"] = q
        self.settings["half"] = (q == "half")
        if hasattr(self, "act_half"):
            self.act_half.setChecked(q == "half")
        save_settings(self.settings)
        self.status.setText(f"Preview quality: {q.title()} (export unaffected)")

    def save_current_frame_png(self):
        if not self.view.has_media:
            self.status.setText("No media loaded to snapshot.")
            return None
        img = self.view.grab_composite_frame()
        if img.isNull():
            return None
        default_dir = self.settings.get("last_dir", "")
        out, _ = QFileDialog.getSaveFileName(self, "Save Current Frame as PNG",
                                             os.path.join(default_dir, f"frame_{self._t:.2f}s.png"),
                                             "PNG Image (*.png)")
        if out:
            if not out.lower().endswith(".png"):
                out += ".png"
            if img.save(out, "PNG"):
                self.status.setText(f"✔ Frame saved: {os.path.basename(out)}")
                return out
        return None

    def copy_current_frame(self):
        if not self.view.has_media:
            return False
        img = self.view.grab_composite_frame()
        if img.isNull():
            return False
        QApplication.clipboard().setImage(img)
        self.status.setText("✔ Current frame copied to clipboard")
        return True

    def toggle_player_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def stop_playback_to_start(self):
        self._stop_playback()
        r = self.inout()
        tgt = r[0] if r is not None else 0.0
        self.seek(tgt)

    def set_loop_playback(self, on):
        self._loop_playback = bool(on)
        if hasattr(self, "loop_btn") and self.loop_btn.isChecked() != self._loop_playback:
            self.loop_btn.blockSignals(True)
            self.loop_btn.setChecked(self._loop_playback)
            self.loop_btn.blockSignals(False)

    def set_preview_speed(self, spd):
        import time as _tm
        self._preview_speed = max(0.25, min(2.0, float(spd)))
        if hasattr(self, "play_speed_btn"):
            self.play_speed_btn.setText(f"{self._preview_speed:g}x")
        for s_val, act in getattr(self, "_sp_actions", {}).items():
            act.setChecked(abs(s_val - self._preview_speed) < 1e-3)
        # Apply playback rate immediately to main player, external audio player, and all video-track players
        main_clip_sp = Q.speed(self.clips[self.cur_i]) if 0 <= getattr(self, "cur_i", -1) < len(self.clips) else 1.0
        self.player.setPlaybackRate(main_clip_sp * self._preview_speed)
        if hasattr(self, "aplayer"):
            self._ext_set_rate(lambda a: (Q.speed(a) if a is not None else 1.0) * self._preview_speed)
        for pl in getattr(self, "_vt_players", {}).values():
            try:
                mp = pl.get("player")
                if mp is not None:
                    mp.setPlaybackRate(self._preview_speed)
            except Exception:
                pass
        if getattr(self, "_gap", None) is not None:
            self._gap = (_tm.monotonic(), self._t)
        self._apply_volume()
        if hasattr(self, "status"):
            self.status.setText(f"Playback speed: {self._preview_speed:g}x")

    def _cut_points(self):
        pts = {0.0, round(self.duration(), 3)}
        if self.clips:
            sts = Q.starts(self.clips)
            for s, c in zip(sts, self.clips):
                pts.add(round(s, 3))
                pts.add(round(s + Q.dur(c), 3))
        for a in self.aclips:
            s = float(a.get("start", 0.0))
            pts.add(round(s, 3))
            pts.add(round(s + Q.dur(a), 3))
        return sorted(p for p in pts if 0.0 <= p <= self.duration() + 0.01)

    def prev_cut(self):
        pts = self._cut_points()
        cur = self.cur_t()
        prev = [p for p in pts if p < cur - 0.03]
        self.seek(prev[-1] if prev else 0.0)

    def next_cut(self):
        pts = self._cut_points()
        cur = self.cur_t()
        nxt = [p for p in pts if p > cur + 0.03]
        if nxt:
            self.seek(nxt[0])

    def delete_gap(self):
        """Delete an empty gap at the playhead on audio/overlay tracks by rippling subsequent clips left."""
        t = self.cur_t()
        # Find gap on audio clips (aclips) if playhead is inside an empty region before a later clip
        covered = any(float(a.get("start", 0.0)) <= t < float(a.get("start", 0.0)) + Q.dur(a) for a in self.aclips)
        later = [a for a in self.aclips if float(a.get("start", 0.0)) > t + 0.01]
        if covered or not later:
            self.status.setText("No gap found at playhead.")
            return False
        earlier_ends = [float(a.get("start", 0.0)) + Q.dur(a) for a in self.aclips if float(a.get("start", 0.0)) + Q.dur(a) <= t + 0.01]
        gap_start = max(earlier_ends) if earlier_ends else 0.0
        gap_end = min(float(a.get("start", 0.0)) for a in later)
        delta = round(gap_end - gap_start, 3)
        if delta <= 0.01:
            return False
        self.push_undo()
        for a in later:
            a["start"] = max(0.0, round(float(a.get("start", 0.0)) - delta, 3))
        self._seq_changed(keep_player=True)
        self.status.setText(f"✔ Gap removed ({delta:.2f}s)")
        return True

    # ------------------------------------------------------------------ track switches (lock / hide / mute)
    def _tflag(self, key, what):
        return bool((self.tflags.get(key) or {}).get(what))

    def _tvol(self, key):
        has_solo = any((v or {}).get("solo") for v in self.tflags.values())
        if self._tflag(key, "mute") or (has_solo and not self._tflag(key, "solo")):
            return 0.0
        return 1.0

    def _track_toggle(self, key, what):
        d = self.tflags.setdefault(key, {})
        d[what] = not d.get(what)
        self._tracks_changed()
        self.status.setText(tr("track_" + what + ("_on" if d[what] else "_off")) if tr("track_" + what + "_on") != "track_" + what + "_on" else "%s %s" % (what.capitalize(), "ON" if d[what] else "OFF"))

    def _tracks_changed(self, save=True):
        if not hasattr(self, "tl"):
            return
        self.tl.flags = self.tflags
        self.tl.relayout()
        self.tl.update()
        if hasattr(self, "heads"):
            self.heads.update()
        self.view.no_caps = self._tflag("cap", "hide")
        self._apply_volume()
        if self.clips or self.aclips:
            self.view.vlayers = self._vt_layers(self._t)
        self.view.update()
        if save:
            self.autosave()

    def _frame_rate(self):
        c = self.clips[0] if self.clips else None
        return float((c["info"].get("fps") if c else 0) or 30)

    def _details(self):
        # CapCut-style Obsidian Context Header (shows active object type + Project Details toggle)
        dhdr = QWidget()
        dhdr.setObjectName("detHdr")
        dhdr.setStyleSheet("QWidget#detHdr{background:#13161C;border-bottom:1px solid #202630;border-top-left-radius:8px;border-top-right-radius:8px;}")
        dhl = QHBoxLayout(dhdr)
        dhl.setContentsMargins(10, 5, 10, 5)
        dhl.setSpacing(6)
        self.det_ctx_lbl = QLabel("📁  Project Details")
        self.det_ctx_lbl.setStyleSheet("font-size:12px;font-weight:700;color:#E6EDF3;letter-spacing:0.3px;background:transparent;border:none;")
        self.det_proj_btn = QToolButton()
        self.det_proj_btn.setText("Project")
        self.det_proj_btn.setCheckable(True)
        self.det_proj_btn.setChecked(True)
        self.det_proj_btn.setFixedHeight(23)
        self.det_proj_btn.setToolTip("Switch between Project Details and Clip/Object Inspector")
        self.det_proj_btn.setStyleSheet(
            "QToolButton{background:#181D25;color:#98A6B8;border:1px solid #252D38;border-radius:5px;padding:1px 8px;font-size:11px;font-weight:600;}"
            "QToolButton:hover{color:#F1F3F5;border-color:#3EA76A;}"
            "QToolButton:checked{background:#102B1B;color:#3EA76A;border-color:#3EA76A;}"
        )
        self.det_proj_btn.toggled.connect(self._toggle_project_details)
        dhl.addWidget(self.det_ctx_lbl, 1)
        dhl.addWidget(self.det_proj_btn)
        f, v = panel(dhdr)
        f.setObjectName("panelDetails")
        tabs = QTabWidget()
        tabs.setUsesScrollButtons(True)
        tabs.tabBar().setDrawBase(False)
        tabs.currentChanged.connect(self._on_details_tab_changed)
        # caption tab
        cw = QWidget()
        cv = QVBoxLayout(cw)
        self.cap_lbl = QLabel("—")
        self.cap_text = QPlainTextEdit()
        self.cap_text.setFixedHeight(70)
        self.s_in = QDoubleSpinBox()
        self.e_in = QDoubleSpinBox()
        for sp in (self.s_in, self.e_in):
            sp.setRange(0, 100000)
            sp.setDecimals(2)
            sp.setSingleStep(0.05)
            sp.setSuffix(" s")
        from .tlicons import ui_icon
        ap = QPushButton(" " + tr("apply"))
        ap.setIcon(ui_icon("check", "#042611", 14))
        ap.setIconSize(QSize(14, 14))
        ap.setObjectName("accent")
        ap.clicked.connect(self.apply_caption_edit)
        cv.addWidget(self.cap_lbl)
        cv.addWidget(self.cap_text)
        # Word-level selection, deletion & replacement with Image / Text at deleted word timestamp
        self._sel_word_idx = -1
        self._deleted_word_span = None
        self.cap_words_scroll = QScrollArea()
        self.cap_words_scroll.setWidgetResizable(True)
        self.cap_words_scroll.setFixedHeight(36)
        self.cap_words_scroll.setFrameShape(QFrame.NoFrame)
        self.cap_words_box = QWidget()
        self.cap_words_lay = QHBoxLayout(self.cap_words_box)
        self.cap_words_lay.setContentsMargins(0, 2, 0, 2)
        self.cap_words_lay.setSpacing(4)
        self.cap_words_lay.addStretch(1)
        self.cap_words_scroll.setWidget(self.cap_words_box)
        cv.addWidget(self.cap_words_scroll)
        self.b_del_word = QPushButton("Del Word")
        self.b_del_word.setToolTip("Delete only the selected word, keeping remaining words & timings")
        self.b_del_word.clicked.connect(self._delete_selected_word)
        self.b_rep_img = QPushButton("+ Image")
        self.b_rep_img.setToolTip("Insert an image at the selected/deleted word timestamp")
        self.b_rep_img.clicked.connect(self._insert_image_at_word)
        self.b_rep_txt = QPushButton("+ Text")
        self.b_rep_txt.setToolTip("Insert a text overlay at the selected/deleted word timestamp")
        self.b_rep_txt.clicked.connect(self._insert_text_at_word)
        cv.addWidget(flow_row(self.b_del_word, self.b_rep_img, self.b_rep_txt))
        cv.addWidget(flow_row(hgroup(tr("start"), self.s_in), hgroup(tr("end"), self.e_in)))
        b_split = QPushButton(" " + tr("split"))
        b_split.setIcon(ui_icon("split", "#D0DAE6", 13))
        b_split.setIconSize(QSize(13, 13))
        b_split.clicked.connect(self.split_caption)
        b_merge = QPushButton(" " + tr("merge"))
        b_merge.setIcon(ui_icon("merge", "#D0DAE6", 13))
        b_merge.setIconSize(QSize(13, 13))
        b_merge.clicked.connect(self.merge_caption)
        b_del = QPushButton(" " + tr("delete"))
        b_del.setIcon(ui_icon("trash", "#F87171", 13))
        b_del.setIconSize(QSize(13, 13))
        b_del.clicked.connect(self.delete_caption)
        cv.addWidget(flow_row(b_split, b_merge, b_del, ap))
        cv.addWidget(QLabel(tr("all_captions")))
        self.cap_list = QListWidget()
        self.cap_list.setUniformItemSizes(True)
        self.cap_list.currentRowChanged.connect(self._list_pick)
        cv.addWidget(self.cap_list, 1)
        fr = QPushButton(" " + tr("find_replace"))
        fr.setIcon(ui_icon("search", "#D0DAE6", 13))
        fr.setIconSize(QSize(13, 13))
        fr.clicked.connect(self.find_replace)
        sh = QPushButton(" " + tr("shift_all"))
        sh.setIcon(ui_icon("clock", "#D0DAE6", 13))
        sh.setIconSize(QSize(13, 13))
        sh.clicked.connect(self.shift_all)
        cv.addWidget(flow_row(fr, sh))
        cw_sa = QScrollArea()
        cw_sa.setWidgetResizable(True)
        cw_sa.setFrameShape(QFrame.NoFrame)
        cw_sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        cw_sa.setWidget(cw)
        from .design_system import scroll_tab as _st
        tabs.addTab(_st(cw_sa), tr("caption"))
        # style tab
        sw = QWidget()
        sv = QFormLayout(sw)
        self.tpl_lbl = QLabel("")
        self.tpl_lbl.setObjectName("tplname")
        self.fav_btn = QPushButton("")
        self.fav_btn.clicked.connect(self.toggle_fav)
        sv.addRow(self.tpl_lbl, self.fav_btn)
        self.size_in = QSlider(Qt.Horizontal)
        self.size_in.setRange(40, 250)
        self.size_in.valueChanged.connect(lambda x: self.set_opt("scale", x / 100.0))
        sv.addRow(tr("size"), self.size_in)
        # Uniform scale (like CapCut): on = Size grows the caption evenly; off = Scale Width / Height stretch it apart
        self.uni_in = QCheckBox("Uniform scale")
        self.uni_in.setChecked(True)
        self.uni_in.setToolTip("On: width and height scale together.\n"
                               "Off: set width and height on their own (or drag a corner on the video).\n"
                               "Turning it back on returns the text to its normal shape.")
        self.uni_in.toggled.connect(self._uniform_toggled)
        sv.addRow("", self.uni_in)
        self.sx_in = QSlider(Qt.Horizontal)
        self.sy_in = QSlider(Qt.Horizontal)
        for sl_, k_ in ((self.sx_in, "scale_x"), (self.sy_in, "scale_y")):
            sl_.setRange(30, 300)
            sl_.setValue(100)
            sl_.valueChanged.connect(lambda x, k_=k_: self.set_opt(k_, x / 100.0))
            sl_.valueChanged.connect(lambda x, sl_=sl_: sl_.setToolTip("%d%%" % x))
        self._sx_lbl = QLabel("Scale Width")
        self._sy_lbl = QLabel("Scale Height")
        sv.addRow(self._sx_lbl, self.sx_in)
        sv.addRow(self._sy_lbl, self.sy_in)
        self._style_form = sv
        self._show_stretch_rows(False)
        self.pos_in = QComboBox()
        self.pos_in.addItem("—", None)
        for k in ("bottom", "middle", "top", "custom"):
            self.pos_in.addItem(tr(k), k)
        self.pos_in.currentIndexChanged.connect(self._pos_changed)
        sv.addRow(tr("position"), self.pos_in)
        self.align_in = QComboBox()
        for k in ("center", "left", "right"):
            self.align_in.addItem(tr("al_" + k), k)
        self.align_in.currentIndexChanged.connect(
            lambda i: self.set_opt("halign", None if i == 0 else self.align_in.itemData(i)))
        sv.addRow(tr("align"), self.align_in)
        drag_hint = QLabel(tr("drag_hint"))
        drag_hint.setWordWrap(True)
        drag_hint.setObjectName("hint")
        sv.addRow("", drag_hint)
        self.off_in = QSlider(Qt.Horizontal)
        self.off_in.setRange(-40, 40)
        self.off_in.valueChanged.connect(lambda x: self.set_opt("y_off", x / 100.0))
        sv.addRow(tr("offset"), self.off_in)
        self.upper_in = QCheckBox(tr("uppercase"))
        self.upper_in.setTristate(True)
        self.upper_in.stateChanged.connect(self._upper_changed)
        sv.addRow("", self.upper_in)
        self.col_btn = QPushButton("")
        self.col_btn.clicked.connect(lambda: self.pick_color("color"))
        self.hi_btn = QPushButton("")
        self.hi_btn.clicked.connect(lambda: self.pick_color("hi"))
        sv.addRow(tr("text_color"), self.col_btn)
        sv.addRow(tr("hi_color"), self.hi_btn)
        self.urfont_in = QComboBox()
        self.urfont_in.addItems(UR_FONTS)
        self.urfont_in.currentTextChanged.connect(lambda x: self.set_opt("font_ar", x))
        sv.addRow(tr("urdu_font"), self.urfont_in)
        self.urboost_in = QSlider(Qt.Horizontal)
        self.urboost_in.setRange(60, 200)
        self.urboost_in.valueChanged.connect(lambda x: self.set_opt("ar_boost", x / 100.0))
        sv.addRow(tr("urdu_size"), self.urboost_in)
        self.hifont_in = QComboBox()
        self.hifont_in.addItems(HI_FONTS)
        self.hifont_in.currentTextChanged.connect(lambda x: self.set_opt("font_hi", x))
        sv.addRow(tr("hindi_font"), self.hifont_in)

        # Typography & Highlight & Layout & Kinetic Emoji Controls
        self.cap_font_in = QComboBox()
        for fn in ("Montserrat", "Noto Sans", "Poppins", "Anton", "Oswald", "Arial", "Impact", "Roboto Mono"):
            self.cap_font_in.addItem(fn, fn)
        self.cap_font_in.currentIndexChanged.connect(lambda _i: self.set_opt("font", self.cap_font_in.currentData()))
        sv.addRow("Font Family", self.cap_font_in)

        self.italic_in = QCheckBox("Italic")
        self.italic_in.toggled.connect(lambda on: self.set_opt("italic", bool(on)))
        self.bold_in = QCheckBox("Bold")
        self.bold_in.setChecked(True)
        self.bold_in.toggled.connect(lambda on: self.set_opt("bold", bool(on)))
        sv.addRow("Font Style", h(self.bold_in, self.italic_in))

        self.hi_anim_in = QComboBox()
        for hk, hnm in (
            ("smooth", "Smooth Color Transition"),
            ("instant", "Instant"),
            ("pop", "Pop Highlight"),
            ("scale", "Word Scale"),
            ("underline", "Underline Highlight"),
            ("box", "Background Highlight"),
            ("glide", "Sliding Highlight"),
        ):
            self.hi_anim_in.addItem(hnm, hk)
        self.hi_anim_in.currentIndexChanged.connect(lambda _i: self.set_opt("hi_anim", self.hi_anim_in.currentData()))
        sv.addRow("Highlight Anim", self.hi_anim_in)

        self.word_in_in = QComboBox()  # each word comes in with this motion when it is spoken
        for wk, wnm in (("none", "None"), ("pop", "Pop"), ("rise", "Rise"), ("drop", "Drop"), ("fade", "Fade"),
                        ("spin", "Spin"), ("stretch", "Stretch"), ("slam", "Slam"), ("slide", "Slide"),
                        ("flip", "Flip"), ("glitch", "Glitch")):
            self.word_in_in.addItem(wnm, wk)
        self.word_in_in.currentIndexChanged.connect(lambda _i: self.set_opt("word_in", self.word_in_in.currentData()))
        sv.addRow("Word Entrance", self.word_in_in)

        self.hi_scale_in = QSlider(Qt.Horizontal)
        self.hi_scale_in.setRange(100, 160)
        self.hi_scale_in.valueChanged.connect(lambda x: self.set_opt("hi_scale", x / 100.0))
        sv.addRow("Word Scale", self.hi_scale_in)

        self.ls_in = QSlider(Qt.Horizontal)
        self.ls_in.setRange(-10, 30)
        self.ls_in.valueChanged.connect(lambda x: self.set_opt("letter_spacing", x / 10.0))
        sv.addRow("Letter Spacing", self.ls_in)

        self.ws_in = QSlider(Qt.Horizontal)
        self.ws_in.setRange(50, 200)
        self.ws_in.setValue(100)
        self.ws_in.valueChanged.connect(lambda x: self.set_opt("word_spacing", x / 100.0))
        sv.addRow("Word Spacing", self.ws_in)

        self.lns_in = QSlider(Qt.Horizontal)
        self.lns_in.setRange(0, 40)
        self.lns_in.setValue(8)
        self.lns_in.valueChanged.connect(lambda x: self.set_opt("line_spacing", x / 100.0))
        sv.addRow("Line Spacing", self.lns_in)

        self.max_wpl_in = QSpinBox()
        self.max_wpl_in.setRange(0, 12)
        self.max_wpl_in.setSpecialValueText("Auto")
        self.max_wpl_in.valueChanged.connect(lambda x: self.set_opt("max_words_line", int(x)))
        self.max_lines_in = QSpinBox()
        self.max_lines_in.setRange(0, 6)
        self.max_lines_in.setSpecialValueText("Auto")
        self.max_lines_in.valueChanged.connect(lambda x: self.set_opt("max_lines", int(x)))
        sv.addRow("Max Words/Lines", h(self.max_wpl_in, self.max_lines_in))

        self.cap_w_in = QSlider(Qt.Horizontal)
        self.cap_w_in.setRange(40, 95)
        self.cap_w_in.setValue(88)
        self.cap_w_in.valueChanged.connect(lambda x: self.set_opt("cap_width", x / 100.0))
        sv.addRow("Caption Width", self.cap_w_in)

        self.em_pos_in = QComboBox()
        for epk, epnm in (("after", "After Caption"), ("before", "Before Caption"), ("active_word", "Next to Active Word"),
                          ("above", "Above Caption"), ("below", "Below Caption"), ("custom", "Custom Position")):
            self.em_pos_in.addItem(epnm, epk)
        self.em_pos_in.currentIndexChanged.connect(lambda _i: self.set_opt("emoji_pos", self.em_pos_in.currentData()))
        sv.addRow("Emoji Position", self.em_pos_in)

        self.em_size_in = QSlider(Qt.Horizontal)
        self.em_size_in.setRange(40, 250)
        self.em_size_in.setValue(100)
        self.em_size_in.valueChanged.connect(lambda x: self.set_opt("emoji_size", x / 100.0))
        sv.addRow("Emoji Size", self.em_size_in)

        self.em_ent_in = QComboBox()
        for eak in ("pop", "none", "bounce", "zoom", "fade", "slide", "rotate", "elastic"):
            self.em_ent_in.addItem(eak.capitalize(), eak)
        self.em_ent_in.currentIndexChanged.connect(lambda _i: self.set_opt("emoji_anim", self.em_ent_in.currentData()))
        self.em_ext_in = QComboBox()
        for exk in ("fade", "none", "zoom", "shrink", "slide", "rotate"):
            self.em_ext_in.addItem(exk.capitalize(), exk)
        self.em_ext_in.currentIndexChanged.connect(lambda _i: self.set_opt("emoji_exit", self.em_ext_in.currentData()))
        sv.addRow("Emoji In / Out", h(self.em_ent_in, self.em_ext_in))

        self.em_loop_in = QComboBox()
        for elk in ("none", "pulse", "bounce", "shake", "swing", "wobble", "spin", "float", "heartbeat"):
            self.em_loop_in.addItem(elk.capitalize(), elk)
        self.em_loop_in.currentIndexChanged.connect(lambda _i: self.set_opt("emoji_loop", self.em_loop_in.currentData()))
        sv.addRow("Emoji Loop", self.em_loop_in)

        # Manual Emoji Editor row (Add / Replace / Remove / Duplicate / Copy / Paste)
        em_add = QPushButton("＋ Emoji")
        em_add.clicked.connect(lambda: self._cap_emoji_pick(replace=False))
        em_rep = QPushButton("↻ Replace")
        em_rep.clicked.connect(lambda: self._cap_emoji_pick(replace=True))
        em_del = QPushButton("✕ Remove")
        em_del.clicked.connect(self._cap_emoji_remove)
        em_dup = QPushButton("⧉ Dup")
        em_dup.clicked.connect(self._cap_emoji_dup)
        em_cpy = QPushButton("Copy")
        em_cpy.clicked.connect(self._cap_emoji_copy)
        em_pst = QPushButton("Paste")
        em_pst.clicked.connect(self._cap_emoji_paste)
        sv.addRow("Manual Emoji", h(em_add, em_rep, em_del))
        sv.addRow("", h(em_dup, em_cpy, em_pst))

        rs = QPushButton(tr("reset"))
        rs.clicked.connect(self.reset_style)
        sv.addRow("", rs)
        sw_sa = QScrollArea()
        sw_sa.setWidgetResizable(True)
        sw_sa.setFrameShape(QFrame.NoFrame)
        sw_sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sw_sa.setWidget(sw)
        from .tlicons import ui_icon
        tabs.setIconSize(QSize(14, 14))
        tabs.setTabIcon(0, ui_icon("cc", "#B8C4D0", 14))
        tabs.addTab(_st(sw_sa), ui_icon("type_aa", "#B8C4D0", 14), tr("style"))
        from .design_system import scroll_tab
        tabs.addTab(scroll_tab(self._clip_tab()), ui_icon("film", "#B8C4D0", 14), tr("clip"))
        self.trans_w = scroll_tab(self._trans_tab())
        tabs.addTab(self.trans_w, ui_icon("transition", "#B8C4D0", 14), tr("transition"))
        self._fx_det_w = scroll_tab(self._fx_det_tab())
        tabs.addTab(self._fx_det_w, ui_icon("sparkle", "#B8C4D0", 14), tr("tab_effects"))
        self.layer_det_w = scroll_tab(self._build_layer_det_tab())
        tabs.addTab(self.layer_det_w, ui_icon("layers", "#B8C4D0", 14), "Layer")
        self.details_tabs = tabs
        self.detail_tabs = tabs
        self._det_stack = QStackedWidget()
        self._proj_det_w = self._build_project_details_page()
        self._det_stack.addWidget(self._proj_det_w)
        self._det_stack.addWidget(tabs)
        self._det_stack.setCurrentIndex(0)
        v.addWidget(self._det_stack, 1)
        # one Details-panel form standard: long rows put the label above the field instead of forcing the
        # panel wider (clipped values), fields fill the width, spin boxes may shrink to a sane minimum
        from PySide6.QtWidgets import QAbstractSpinBox
        for fl_ in tabs.findChildren(QFormLayout):
            fl_.setRowWrapPolicy(QFormLayout.WrapLongRows)
            fl_.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            fl_.setVerticalSpacing(10)
            fl_.setHorizontalSpacing(12)
        for sp_ in tabs.findChildren(QAbstractSpinBox):
            if sp_.minimumWidth() == 0:
                sp_.setMinimumWidth(72)
                sp_.setSizePolicy(QSizePolicy.Expanding, sp_.sizePolicy().verticalPolicy())
        # no hard-coded minimum: the panel's minimum is its widest tab's real minimum (no clipped values)
        return f

    def _build_project_details_page(self):
        """CapCut-style Project Details inspector shown when nothing is selected."""
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(12, 12, 12, 12)
        vl.setSpacing(10)

        sec1 = QLabel("PROJECT SETTINGS")
        sec1.setStyleSheet("font-size:10px;font-weight:700;color:#7C8898;letter-spacing:0.8px;")
        vl.addWidget(sec1)

        form = QFormLayout()
        form.setVerticalSpacing(8)
        form.setHorizontalSpacing(10)
        self._pd_name = QLineEdit()
        self._pd_name.setPlaceholderText("Project name")
        self._pd_name.editingFinished.connect(self._pd_apply_name)
        form.addRow("Name", self._pd_name)

        # Quick CapCut Aspect Ratio pills
        rw = QWidget()
        rl = QHBoxLayout(rw)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(4)
        self._pd_ratio_btns = {}
        for rk, rlbl in (("original", "Auto"), ("16:9", "16:9"), ("9:16", "9:16"), ("1:1", "1:1")):
            rb = QPushButton(rlbl)
            rb.setCheckable(True)
            rb.setFixedHeight(26)
            rb.setCursor(Qt.PointingHandCursor)
            rb.setStyleSheet(
                "QPushButton{background:#161B23;color:#B8C4D0;border:1px solid #262E3A;border-radius:6px;padding:2px 6px;font-size:11px;font-weight:600;}"
                "QPushButton:hover{border-color:#3EA76A;color:#FFFFFF;}"
                "QPushButton:checked{background:#102B1B;color:#3EA76A;border-color:#3EA76A;}"
            )
            rb.clicked.connect(lambda _=False, k=rk: self._pd_set_ratio(k))
            rl.addWidget(rb)
            self._pd_ratio_btns[rk] = rb
        form.addRow("Ratio", rw)
        self._pd_ratio_row = rw

        self._pd_fit = QComboBox()
        for fk in ("blur", "fit", "fill"):
            self._pd_fit.addItem(tr("fit_" + fk), fk)
        self._pd_fit.currentIndexChanged.connect(lambda i: self.fit_in.setCurrentIndex(i) if hasattr(self, "fit_in") else None)
        form.addRow("Canvas Fit", self._pd_fit)
        # Ratio and canvas fit already sit in the player header, right above the video; one place is enough.
        for _w in (rw, self._pd_fit):
            try:
                form.setRowVisible(_w, False)
            except Exception:
                pass

        self._pd_qual = QComboBox()
        for qlbl, qval in (("Auto (Smart)", "auto"), ("Full (1080p+)", "full"), ("Balanced (720p)", "half"), ("Low-End PC (480p)", "quarter")):
            self._pd_qual.addItem(qlbl, qval)
        self._pd_qual.currentIndexChanged.connect(lambda i: self.view_qual_in.setCurrentIndex(i) if hasattr(self, "view_qual_in") else None)
        form.addRow("Preview", self._pd_qual)
        vl.addLayout(form)

        # Live Stats / Hardware Acceleration card
        card = QFrame()
        card.setStyleSheet("QFrame{background:#13171E;border:1px solid #202733;border-radius:9px;}")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 10, 10, 10)
        cl.setSpacing(6)
        ct = QLabel("TIMELINE & ENGINE")
        ct.setStyleSheet("font-size:10px;font-weight:700;color:#3EA76A;letter-spacing:0.8px;border:none;")
        cl.addWidget(ct)
        self._pd_stats = QLabel("Duration: 00:00  ·  Clips: 0  ·  Captions: 0\nGPU Engine: OpenGL GLSL Shaders (36 FX Ready)")
        self._pd_stats.setWordWrap(True)
        self._pd_stats.setStyleSheet("font-size:11.5px;color:#B8C4D0;line-height:1.45;border:none;")
        cl.addWidget(self._pd_stats)
        vl.addWidget(card)

        # Quick action buttons
        btn_insp = QPushButton("⚙  Open Clip / Caption Inspector")
        btn_insp.setCursor(Qt.PointingHandCursor)
        btn_insp.clicked.connect(lambda: self._toggle_project_details(False))
        btn_guard = QPushButton("⚡  System Guardian && GPU Performance")
        btn_guard.setCursor(Qt.PointingHandCursor)
        btn_guard.clicked.connect(self.open_guardian)
        vl.addWidget(btn_insp)
        vl.addWidget(btn_guard)
        vl.addStretch(1)

        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sa.setWidget(w)
        return sa

    def _pd_apply_name(self):
        nm = self._pd_name.text().strip()
        if nm and nm != getattr(self, "pname", ""):
            self.pname = nm
            if hasattr(self, "title"):
                self.title.setText(nm)
            self.setWindowTitle("%s - %s" % (tr("app"), nm))
            self.autosave()

    def _pd_set_ratio(self, rk):
        if hasattr(self, "ratio_in"):
            idx = self.ratio_in.findData(rk)
            if idx >= 0:
                self.ratio_in.setCurrentIndex(idx)
        self._refresh_project_details()

    def _refresh_project_details(self):
        if not hasattr(self, "_pd_name"):
            return
        self._pd_name.blockSignals(True)
        self._pd_name.setText(getattr(self, "pname", "") or tr("new_project"))
        self._pd_name.blockSignals(False)
        cur_r = self.ratio_in.currentData() if hasattr(self, "ratio_in") else "original"
        for k, b in self._pd_ratio_btns.items():
            b.blockSignals(True)
            b.setChecked(k == cur_r)
            b.blockSignals(False)
        if hasattr(self, "fit_in"):
            self._pd_fit.blockSignals(True)
            self._pd_fit.setCurrentIndex(self.fit_in.currentIndex())
            self._pd_fit.blockSignals(False)
        if hasattr(self, "view_qual_in"):
            self._pd_qual.blockSignals(True)
            self._pd_qual.setCurrentIndex(self.view_qual_in.currentIndex())
            self._pd_qual.blockSignals(False)
        dur = self.duration() if hasattr(self, "clips") else 0.0
        n_clips = len(getattr(self, "clips", [])) + len(getattr(self, "aclips", []))
        n_caps = len(getattr(self, "caps", []))
        self._pd_stats.setText(
            f"Duration: {fmt_time(dur)}  ·  Clips: {n_clips}  ·  Captions: {n_caps}\n"
            f"GPU Engine: OpenGL GLSL Shaders (36 FX · Real-Time)"
        )

    def _toggle_project_details(self, show_proj: bool):
        if not hasattr(self, "_det_stack"):
            return
        self.det_proj_btn.blockSignals(True)
        self.det_proj_btn.setChecked(bool(show_proj))
        self.det_proj_btn.blockSignals(False)
        if show_proj:
            self._refresh_project_details()
            self._det_stack.setCurrentIndex(0)
            self.det_ctx_lbl.setText("📁  Project Details")
        else:
            self._det_stack.setCurrentIndex(1)
            self._on_details_tab_changed(self.details_tabs.currentIndex(), animate=False)

    def _on_details_tab_changed(self, i, animate=True):
        if animate and hasattr(self, "details_tabs") and self.details_tabs.widget(i) is not None:
            fade_in(self.details_tabs.widget(i))
        if hasattr(self, "_det_stack") and self._det_stack.currentIndex() == 1:
            names = ("💬  Caption", "Aa  Caption Style", "🎬  Clip Inspector", "⋈  Transition", "✨  Effect Inspector", "🖼  Layer Inspector")
            if 0 <= i < len(names):
                self.det_ctx_lbl.setText(names[i])

    def _set_details_context(self, kind: str, title: str = ""):
        """CapCut-style context switcher: auto-shows Inspector for selected object or Project Details when idle."""
        if not hasattr(self, "_det_stack"):
            return
        if kind == "project":
            self._toggle_project_details(True)
            return
        self.det_proj_btn.blockSignals(True)
        self.det_proj_btn.setChecked(False)
        self.det_proj_btn.blockSignals(False)
        self._det_stack.setCurrentIndex(1)
        icons = {
            "video": "🎬  Video Clip",
            "audio": "🎵  Audio Clip",
            "caption": "💬  Caption",
            "effect": "✨  Effect",
            "layer": "🖼  Layer",
            "transition": "⋈  Transition",
        }
        base = icons.get(kind, "⚙  Inspector")
        if title:
            short = title if len(title) <= 22 else title[:20] + "…"
            self.det_ctx_lbl.setText(f"{base} · {short}")
        else:
            self.det_ctx_lbl.setText(base)

    def _fx_det_tab(self):
        """Details -> Effects: edit the selected timeline effect directly from Details."""
        return self._build_fx_det_tab()

    def _fx_det_sync(self, iid=None):
        return self._sync_fx_det(iid)

    def _fx_audio_ctx(self):
        sel_id = ""
        k, idx = getattr(self, "csel", (None, -1))
        if k == "a" and 0 <= idx < len(self.aclips):
            sel_id = str(self.aclips[idx].get("id") or "")
        elif k == "v" and 0 <= idx < len(self.clips):
            sel_id = str(self.clips[idx].get("id") or "")
        return {
            "clips": self.clips,
            "aclips": self.aclips,
            "flags": getattr(getattr(self, "tl", None), "flags", self.tflags),
            "sel_clip_id": sel_id,
        }

    def _trans_tab(self):
        """Details → Transition (CapCut-like): thumbnail, description, duration, direction, ease, intensity, feather, reverse."""
        from . import transitions as TR
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)

        # Selected transition header card: thumbnail + name + description
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.td_pic = QLabel()
        self.td_pic.setFixedSize(104, 58)
        self.td_pic.setStyleSheet("background:#14171a;border:1px solid #2b3136;border-radius:6px;")
        hdr.addWidget(self.td_pic)
        htxt = QVBoxLayout()
        htxt.setSpacing(2)
        self.td_lbl = QLabel(tr("trans_none_sel"))
        self.td_lbl.setStyleSheet("font-size:13px;font-weight:700;color:#f8fafc;")
        self.td_lbl.setWordWrap(True)
        self.td_desc = QLabel("")
        self.td_desc.setObjectName("hint")
        self.td_desc.setWordWrap(True)
        htxt.addWidget(self.td_lbl)
        htxt.addWidget(self.td_desc)
        htxt.addStretch(1)
        hdr.addLayout(htxt, 1)
        v.addLayout(hdr)

        f = FormGrid(stack_w=220)  # shared Details form: aligned labels, controls fill the column
        self.td_type = QComboBox()
        for k, nm, _c in TR.LIST:
            self.td_type.addItem(nm, k)
        f.add_row(tr("trans_type"), self.td_type)

        # Duration (- [1.20 s] +) + slider
        self.td_sl = QSlider(Qt.Horizontal)
        self.td_sl.setRange(1, int(Q.TRANS_MAX * 10))
        self.td_d = QDoubleSpinBox()
        self.td_d.setRange(0.1, Q.TRANS_MAX)
        self.td_d.setDecimals(2)
        self.td_d.setSingleStep(0.1)
        self.td_d.setSuffix(" s")
        self.td_minus = QPushButton("−")
        self.td_minus.setFixedSize(26, 26)
        self.td_plus = QPushButton("+")
        self.td_plus.setFixedSize(26, 26)
        self.td_minus.clicked.connect(lambda: self.td_d.setValue(max(0.1, round(self.td_d.value() - 0.1, 2))))
        self.td_plus.clicked.connect(lambda: self.td_d.setValue(min(Q.TRANS_MAX, round(self.td_d.value() + 0.1, 2))))
        dur_w = QWidget()
        dur_w.setLayout(h(self.td_minus, self.td_d, self.td_plus, self.td_sl))
        self.td_d.setMinimumWidth(64)
        f.add_row(tr("trans_dur"), dur_w)

        # Direction buttons (dynamically shown when supported)
        self.td_dir_row = QWidget()
        dr_l = QHBoxLayout(self.td_dir_row)
        dr_l.setContentsMargins(0, 0, 0, 0)
        dr_l.setSpacing(6)
        self.td_dir_a = QPushButton("←")
        self.td_dir_b = QPushButton("→")
        for db in (self.td_dir_a, self.td_dir_b):
            db.setCheckable(True)
            db.setFixedHeight(28)
            db.setCursor(Qt.PointingHandCursor)
            db.setStyleSheet(
                "QPushButton{background:#1c2125;color:#cbd5e1;border:1px solid #30373d;border-radius:6px;padding:0 12px;font-weight:700;}"
                "QPushButton:checked{background:#3BA166;color:#052e16;border-color:#3BA166;}"
            )
        dr_l.addWidget(self.td_dir_a)
        dr_l.addWidget(self.td_dir_b)
        dr_l.addStretch(1)
        self.td_dir_lbl = QLabel("Direction")
        f.add_row(self.td_dir_lbl, self.td_dir_row)

        # Ease (Smoothness)
        self.td_ease_sl = QSlider(Qt.Horizontal)
        self.td_ease_sl.setRange(0, 100)
        self.td_ease_val = QLabel("0.60")
        self.td_ease_val.setFixedWidth(36)
        ease_w = QWidget()
        ease_w.setLayout(h(self.td_ease_sl, self.td_ease_val))
        f.add_row("Ease (Smooth)", ease_w)

        # Intensity
        self.td_int_lbl = QLabel("Intensity")
        self.td_int_row = QWidget()
        ir_l = QHBoxLayout(self.td_int_row)
        ir_l.setContentsMargins(0, 0, 0, 0)
        self.td_int_sl = QSlider(Qt.Horizontal)
        self.td_int_sl.setRange(0, 100)
        self.td_int_val = QLabel("100%")
        self.td_int_val.setFixedWidth(38)
        ir_l.addWidget(self.td_int_sl)
        ir_l.addWidget(self.td_int_val)
        f.add_row(self.td_int_lbl, self.td_int_row)

        # Feather (Edge Softness)
        self.td_fea_lbl = QLabel("Feather (Edge)")
        self.td_fea_row = QWidget()
        fr_l = QHBoxLayout(self.td_fea_row)
        fr_l.setContentsMargins(0, 0, 0, 0)
        self.td_fea_sl = QSlider(Qt.Horizontal)
        self.td_fea_sl.setRange(0, 100)
        self.td_fea_val = QLabel("30%")
        self.td_fea_val.setFixedWidth(38)
        fr_l.addWidget(self.td_fea_sl)
        fr_l.addWidget(self.td_fea_val)
        f.add_row(self.td_fea_lbl, self.td_fea_row)

        # Reverse + Preview on Apply toggles
        self.td_rev = QCheckBox("Reverse")
        self.td_prev_apply = QCheckBox("Preview on Apply")
        self.td_prev_apply.setChecked(self.settings.get("trans_preview_apply", True))
        self.td_prev_apply.toggled.connect(lambda on: (
            self.settings.__setitem__("trans_preview_apply", bool(on)),
            save_settings(self.settings),
        ))
        f.add_row("", self.td_rev)
        f.add_row("", self.td_prev_apply)
        v.addWidget(f)

        self.td_warn = QLabel("")
        self.td_warn.setObjectName("hint")
        self.td_warn.setWordWrap(True)
        v.addWidget(self.td_warn)

        self.td_prev_btn = QPushButton("▶  Preview")
        self.td_prev_btn.setObjectName("accent")
        self.td_prev_btn.clicked.connect(lambda: self._preview_current_transition())
        al = QPushButton(tr("trans_apply_all"))
        al.clicked.connect(self._td_all)
        rm = QPushButton("🗑  " + tr("trans_remove"))
        rm.clicked.connect(self._td_remove)
        v.addWidget(flow_row(self.td_prev_btn, rm, al))
        v.addStretch(1)

        self.td_i = -1
        self._td_sync_on = False
        self.td_type.currentIndexChanged.connect(lambda _i: self._td_set(tid=self.td_type.currentData()))
        self.td_sl.valueChanged.connect(lambda x: self.td_d.setValue(x / 10.0))
        self.td_d.valueChanged.connect(lambda x: (self.td_sl.blockSignals(True), self.td_sl.setValue(int(round(x * 10))),
                                                  self.td_sl.blockSignals(False), self._td_set(d=x)))
        self.td_dir_a.clicked.connect(lambda: self._td_set(direction=self.td_dir_a.property("dir_val")))
        self.td_dir_b.clicked.connect(lambda: self._td_set(direction=self.td_dir_b.property("dir_val")))
        self.td_ease_sl.valueChanged.connect(lambda x: (self.td_ease_val.setText("%.2f" % (x / 100.0)), self._td_set(ease=x / 100.0)))
        self.td_int_sl.valueChanged.connect(lambda x: (self.td_int_val.setText("%d%%" % x), self._td_set(intensity=x / 100.0)))
        self.td_fea_sl.valueChanged.connect(lambda x: (self.td_fea_val.setText("%d%%" % x), self._td_set(feather=x / 100.0)))
        self.td_rev.toggled.connect(lambda on: self._td_set(reverse=bool(on)))

        self._td_widgets = (
            self.td_type, self.td_sl, self.td_d, self.td_minus, self.td_plus,
            self.td_dir_a, self.td_dir_b, self.td_ease_sl, self.td_int_sl,
            self.td_fea_sl, self.td_rev, self.td_prev_btn, al, rm,
        )
        for wdg in self._td_widgets:
            wdg.setEnabled(False)
        return w

    def _preview_current_transition(self, t0=None, d=None):
        if t0 is None or d is None:
            tk, ti, c = self._td_cur()
            if c is None:
                return
            t0 = float(c["start"]) if tk == "a" else Q.starts(self.clips)[ti]
            d = Q.trans_len(c)
        self.seek(max(0.0, t0 - 0.15))
        if hasattr(self, "toggle_play") and not getattr(self, "_playing", False):
            self.toggle_play()
            QTimer.singleShot(int((d + 0.45) * 1000), lambda: self.toggle_play() if getattr(self, "_playing", False) else None)

    def show_transition(self, i, open_tab=True):
        return self.show_transition_ex("v", i, open_tab=open_tab)

    def show_transition_ex(self, kind, i, open_tab=True):
        """Fills Details → Transition with V1 ('v') or V2+ ('a') clip i transition."""
        from . import transitions as TR
        lst = self.aclips if kind == "a" else self.clips
        ok = 0 <= i < len(lst) and bool(lst[i].get("trans"))
        self._td_target = (kind, i) if ok else (None, -1)
        self.td_i = i if (ok and kind == "v") else -1
        self.tl.tsel = (i if kind == "v" else ("a", i)) if ok else -1
        self.tl.update()
        for wdg in self._td_widgets:
            wdg.setEnabled(ok)
        self._td_sync_on = True
        if ok:
            c = lst[i]
            tid = c["trans"]
            meta = TR.describe(tid)
            t0 = float(c["start"]) if kind == "a" else Q.starts(self.clips)[i]
            tr_tag = f" (V{int(c.get('vt') or 1) + 1})" if kind == "a" else ""
            self.td_lbl.setText("%s%s  ·  %s" % (meta["name"], tr_tag, fmt_time(t0)))
            self.td_desc.setText(meta["desc"])
            self.td_type.setCurrentIndex(max(0, self.td_type.findData(tid)))
            d = float(c.get("trans_d") or Q.trans_len(c))
            self.td_d.setValue(d)
            self.td_sl.setValue(int(round(d * 10)))

            # Dynamic Direction buttons
            dirs = meta["dirs"]
            has_dir = bool(dirs)
            self.td_dir_lbl.setVisible(has_dir)
            self.td_dir_row.setVisible(has_dir)
            if has_dir:
                d_cur = c.get("trans_dir") or meta["default_dir"]
                lbls = ("← Left", "→ Right") if dirs[0] == "left" else ("↑ Up", "↓ Down")
                self.td_dir_a.setText(lbls[0])
                self.td_dir_b.setText(lbls[1])
                self.td_dir_a.setProperty("dir_val", dirs[0])
                self.td_dir_b.setProperty("dir_val", dirs[1])
                self.td_dir_a.setChecked(d_cur == dirs[0])
                self.td_dir_b.setChecked(d_cur == dirs[1])

            ease = float(c.get("trans_ease", 0.60))
            self.td_ease_sl.setValue(int(round(ease * 100)))
            self.td_ease_val.setText("%.2f" % ease)

            self.td_int_lbl.setVisible(meta["has_intensity"])
            self.td_int_row.setVisible(meta["has_intensity"])
            inten = float(c.get("trans_intensity", 1.0))
            self.td_int_sl.setValue(int(round(inten * 100)))
            self.td_int_val.setText("%d%%" % int(round(inten * 100)))

            self.td_fea_lbl.setVisible(meta["has_feather"])
            self.td_fea_row.setVisible(meta["has_feather"])
            fea = float(c.get("trans_feather", 0.30 if meta["has_feather"] else 0.0))
            self.td_fea_sl.setValue(int(round(fea * 100)))
            self.td_fea_val.setText("%d%%" % int(round(fea * 100)))

            self.td_rev.setVisible(meta["has_reverse"])
            self.td_rev.setChecked(bool(c.get("trans_reverse", False)))

            real = Q.trans_len(c)
            self.td_warn.setText(tr("trans_short") % real if real + 0.05 < d else "")
            try:
                self.td_pic.setPixmap(QPixmap.fromImage(TR.thumb(tid, 0.5, 208, 116, cfg=c)))
            except Exception:
                self.td_pic.clear()
        else:
            self.td_lbl.setText(tr("trans_none_sel"))
            self.td_desc.setText("")
            self.td_warn.setText("")
            self.td_pic.clear()
            self.td_dir_lbl.hide()
            self.td_dir_row.hide()
            self.td_fea_lbl.hide()
            self.td_fea_row.hide()
        self._td_sync_on = False
        if ok and open_tab:
            self.detail_tabs.setCurrentWidget(self.trans_w)
            self._set_details_context("transition", meta["name"])

    def _td_cur(self):
        tk, ti = getattr(self, "_td_target", ("v", self.td_i))
        lst = self.aclips if tk == "a" else self.clips
        if tk and 0 <= ti < len(lst):
            return tk, ti, lst[ti]
        return None, -1, None

    def _td_set(self, tid=None, d=None, direction=None, ease=None, intensity=None, feather=None, reverse=None):
        if self._td_sync_on:
            return
        tk, ti, c = self._td_cur()
        if c is None:
            return
        prop = (
            "t" if tid is not None else
            ("d" if d is not None else
             ("dir" if direction is not None else
              ("ease" if ease is not None else
               ("int" if intensity is not None else
                ("fea" if feather is not None else "rev")))))
        )
        if getattr(self, "_td_last", None) != (tk, ti, prop):
            self.push_undo()
        self._td_last = (tk, ti, prop)
        if tid is not None:
            c["trans"] = tid
        if d is not None:
            c["trans_d"] = round(float(d), 2)
        if direction is not None:
            c["trans_dir"] = str(direction)
        if ease is not None:
            c["trans_ease"] = round(float(ease), 2)
        if intensity is not None:
            c["trans_intensity"] = round(float(intensity), 2)
        if feather is not None:
            c["trans_feather"] = round(float(feather), 2)
        if reverse is not None:
            c["trans_reverse"] = bool(reverse)
        self._dirty = True
        self._seq_changed(keep_player=True)
        self.show_transition_ex(tk, ti, open_tab=False)
        t0 = float(c["start"]) if tk == "a" else Q.starts(self.clips)[ti]
        self.seek(t0 + Q.trans_len(c) * 0.5)

    def _td_all(self):
        tk, ti, c = self._td_cur()
        if c is None:
            return
        self.push_undo()
        if tk == "a":
            vt_k = int(c.get("vt") or 0)
            targets = [x for x in self.aclips if int(x.get("vt") or 0) == vt_k]
        else:
            targets = self.clips[1:] if len(self.clips) > 1 else self.clips
        for x in targets:
            for k in ("trans", "trans_d", "trans_dir", "trans_ease", "trans_intensity", "trans_feather", "trans_reverse"):
                if k in c:
                    x[k] = c[k]
        self._dirty = True
        self._seq_changed(keep_player=True)
        self.show_transition_ex(tk, ti, open_tab=False)
        self.status.setText("✔ " + tr("applied"))

    def _td_remove(self):
        tk, ti, c = self._td_cur()
        if c is None:
            return
        self.push_undo()
        for k in ("trans", "trans_d", "trans_dir", "trans_ease", "trans_intensity", "trans_feather", "trans_reverse"):
            c.pop(k, None)
        self._dirty = True
        self._seq_changed(keep_player=True)
        self.show_transition_ex(tk, -1, open_tab=False)

    def _clip_tab(self):
        """The selected clip: speed, zoom, transition, volume, clean voice."""
        w = QWidget()
        v = QVBoxLayout(w)
        self.clip_lbl = QLabel(tr("clip_none"))
        self.clip_lbl.setObjectName("hint")
        self.clip_lbl.setWordWrap(True)
        v.addWidget(self.clip_lbl)
        f = QFormLayout()
        self.c_speed = QComboBox()
        for sp in (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0):
            self.c_speed.addItem("%gx" % sp, sp)
        self.c_ramp = QComboBox()
        for rk, rlbl in (("none", "Normal (Constant)"), ("montage", "Montage (Fast-Slow-Fast)"),
                         ("hero", "Hero (Slow-Fast)"), ("bullet", "Bullet (Fast-Slow)"), ("jump", "Jump Cut")):
            self.c_ramp.addItem(rlbl, rk)
        self.c_mask = QComboBox()
        for mk, mlbl in (("none", "None"), ("circle", "Circle"), ("rounded", "Rounded"),
                         ("split_l", "Split Left"), ("split_r", "Split Right")):
            self.c_mask.addItem(mlbl, mk)
        self.c_zoom = QComboBox()
        for k in ("none", "in", "out"):
            self.c_zoom.addItem(tr("zoom_" + k), k)
        self.c_trans = QComboBox()
        from . import transitions as TR
        self.c_trans.addItem(tr("trans_none"), "none")
        for k, nm, _c in TR.LIST:
            self.c_trans.addItem(nm, k)
        f.addRow(tr("speed"), self.c_speed)
        f.addRow("Speed Ramp", self.c_ramp)
        f.addRow("Mask", self.c_mask)
        f.addRow(tr("zoom"), self.c_zoom)
        f.addRow(tr("transition"), self.c_trans)
        # Audio controls (Volume, Mute, Fade In/Out) shown for both Video & Audio clips
        self.cd_vol = QSlider(Qt.Horizontal)
        self.cd_vol.setRange(0, 200)
        self.cd_vol.setValue(100)
        self.cd_vol_lbl = QLabel("0.0 dB")
        self.cd_vol_lbl.setStyleSheet("color:#9aa5b4;font-size:11px;min-width:46px;")
        self.cd_mute = QToolButton()
        self.cd_mute.setText("🔇")
        self.cd_mute.setCheckable(True)
        self.cd_mute.setToolTip(tr("mute"))
        self.cd_mute.clicked.connect(self.toggle_mute)
        self.cd_vol.sliderPressed.connect(self.push_undo)
        self.cd_vol.valueChanged.connect(self._cd_vol_changed)
        self.cd_vol.sliderReleased.connect(lambda: self._seq_changed(keep_player=True))
        self.cd_fi = QDoubleSpinBox()
        self.cd_fo = QDoubleSpinBox()
        for sp in (self.cd_fi, self.cd_fo):
            sp.setRange(0.0, 10.0)
            sp.setDecimals(2)
            sp.setSingleStep(0.1)
            sp.setSuffix(" s")
        self.cd_fi.valueChanged.connect(lambda val: self._clip_audio_prop("fi", val))
        self.cd_fo.valueChanged.connect(lambda val: self._clip_audio_prop("fo", val))
        f.addRow("Volume", h(self.cd_mute, self.cd_vol, self.cd_vol_lbl))
        f.addRow("Fade In / Out", h(self.cd_fi, self.cd_fo))
        v.addLayout(f)
        self.c_speed.currentIndexChanged.connect(lambda i: self._clip_prop("speed", self.c_speed.itemData(i)))
        self.c_ramp.currentIndexChanged.connect(lambda i: self._clip_ramp(self.c_ramp.itemData(i)))
        self.c_mask.currentIndexChanged.connect(lambda i: self._clip_prop("mask", self.c_mask.itemData(i)))
        self.c_zoom.currentIndexChanged.connect(lambda i: self._clip_prop("zoom", self.c_zoom.itemData(i)))
        self.c_trans.currentIndexChanged.connect(lambda i: self._clip_prop("trans", self.c_trans.itemData(i)))
        self.c_clean = QPushButton("✨ " + tr("clean_voice"))
        self.c_clean.setToolTip(tr("clean_voice_tip"))
        self.c_clean.clicked.connect(self.clean_voice)
        self.c_music = QPushButton("🎵 " + tr("as_music"))
        self.c_music.setToolTip(tr("as_music_tip"))
        self.c_music.setCheckable(True)
        self.c_music.clicked.connect(self.toggle_music)
        for b in self._motion_boxes():
            v.addWidget(b)
        v.addWidget(self.c_clean)
        v.addWidget(self._voice_box())
        v.addWidget(self.c_music)
        v.addWidget(self._bgrm_box())
        v.addStretch(1)
        self._clip_tab_sync()
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        from PySide6.QtWidgets import QLayout
        v.setSizeConstraint(QLayout.SetMinimumSize)  # the page grows with its boxes and scrolls
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sa.setWidget(w)
        self._clip_tab_w = sa
        return sa

    # ------------------------------------------------------------------ remove background
    def _bgrm_box(self):
        """Remove background of the selected clip: AI (a person) or green screen, and what goes behind."""
        from . import bgremove as BR
        box = QFrame()
        box.setObjectName("panel")
        v = QVBoxLayout(box)
        v.setContentsMargins(10, 8, 10, 10)
        t = QLabel("✂  " + tr("bgrm"))
        t.setStyleSheet("font-weight: 600;")
        v.addWidget(t)
        f = QFormLayout()
        self.b_mode = QComboBox()
        self.b_mode.addItem(tr("bgrm_off"), "off")
        if BR.available():
            self.b_mode.addItem(tr("bgrm_ai"), "ai")
        else:  # the AI cut-out file is missing: show it greyed out with the reason, not hidden
            self.b_mode.addItem(tr("bgrm_ai") + "  (file missing: reinstall MrCaptions)", "ai_missing")
            it = self.b_mode.model().item(self.b_mode.count() - 1)
            if it is not None:
                it.setEnabled(False)
        self.b_mode.addItem(tr("bgrm_key"), "key")
        f.addRow(tr("bgrm_mode"), self.b_mode)
        self.b_key = QPushButton("#00FF00")
        self.b_key.clicked.connect(lambda: self._bgrm_color("key_color"))
        self.b_key_row = QLabel(tr("key_color"))
        f.addRow(self.b_key_row, self.b_key)
        self.b_sim = QSlider(Qt.Horizontal)
        self.b_sim.setRange(2, 40)
        self.b_sim.setValue(15)
        self.b_sim_row = QLabel(tr("key_strength"))
        f.addRow(self.b_sim_row, self.b_sim)
        self.b_fill = QComboBox()
        for k in BR.FILLS:
            self.b_fill.addItem(tr("fill_" + k), k)
        f.addRow(tr("bg_fill"), self.b_fill)
        self.b_color = QPushButton("#1E1E1E")
        self.b_color.clicked.connect(lambda: self._bgrm_color("color"))
        self.b_file = QPushButton(tr("choose_file"))
        self.b_file.clicked.connect(self._bgrm_file)
        self.b_fill_val = QWidget()
        hv = QHBoxLayout(self.b_fill_val)
        hv.setContentsMargins(0, 0, 0, 0)
        hv.addWidget(self.b_color)
        hv.addWidget(self.b_file)
        f.addRow("", self.b_fill_val)
        v.addLayout(f)
        self.b_info = QLabel("")
        self.b_info.setObjectName("hint")
        self.b_info.setWordWrap(True)
        v.addWidget(self.b_info)
        self.b_mode.currentIndexChanged.connect(lambda _: self._bgrm_set("mode", self.b_mode.currentData()))
        self.b_fill.currentIndexChanged.connect(lambda _: self._bgrm_set("fill", self.b_fill.currentData()))
        self.b_sim.sliderReleased.connect(lambda: self._bgrm_set("sim", self.b_sim.value() / 100.0))
        self.b_sim.valueChanged.connect(lambda _: None if self.b_sim.isSliderDown() else
                                        self._bgrm_set("sim", self.b_sim.value() / 100.0))
        return box

    def _bgrm_sync(self, c, main):
        if not hasattr(self, "b_mode"):
            return
        b = (c or {}).get("bgrm") or {}
        ok = main and bool(c and c["info"].get("has_video"))
        self._syncing_clip = True
        self.b_mode.setEnabled(ok)
        mode = b.get("mode") or "off"
        self.b_mode.setCurrentIndex(max(0, self.b_mode.findData(mode)))
        on = ok and mode != "off"
        key = on and mode == "key"
        for x in (self.b_key, self.b_key_row, self.b_sim, self.b_sim_row):
            x.setVisible(key)
        self.b_key.setText((b.get("key_color") or "#00FF00").upper())
        self.b_key.setStyleSheet("background: %s; color: #000;" % (b.get("key_color") or "#00FF00"))
        self.b_sim.setValue(int(round(float(b.get("sim") or 0.15) * 100)))
        fill = b.get("fill") or "color"
        self.b_fill.setEnabled(on)
        self.b_fill.setCurrentIndex(max(0, self.b_fill.findData(fill)))
        self.b_fill_val.setVisible(on)
        self.b_color.setVisible(fill == "color")
        col = b.get("color") or "#1E1E1E"
        self.b_color.setText(col.upper())
        self.b_color.setStyleSheet("background: %s;" % col)
        self.b_file.setVisible(fill in ("image", "video"))
        fp = b.get("file") or ""
        self.b_file.setText(os.path.basename(fp) if fp else tr("choose_file"))
        self._syncing_clip = False
        self._bgrm_info(c if on else None)

    def _bgrm_info(self, c):
        from . import bgremove as BR
        if not c or (c.get("bgrm") or {}).get("mode") != "ai":
            self.b_info.setText(tr("bgrm_key_tip") if c else (tr("bgrm_tip") if hasattr(self, "b_info") else ""))
            return
        n = BR.frames_to_make([c])
        if not n:
            self.b_info.setText("✔ " + tr("bgrm_ready"))
            return
        self.b_info.setText(tr("bgrm_wait") % "...")

        def work():
            return n * BR.seconds_per_frame()
        br = Bridge(self)
        br.done.connect(lambda sec: self.b_info.setText(tr("bgrm_wait") % fmt_dur_words(sec)))
        self._bgrm_br = br
        run_bg(work, br)

    def _bgrm_set(self, key, val):
        if getattr(self, "_syncing_clip", False):
            return
        kind, i = self.csel
        c = self._sel_clip()
        if kind != "v" or c is None or not c["info"].get("has_video"):
            return
        b = dict(c.get("bgrm") or {})
        if key == "mode" and val == "off":
            if not c.get("bgrm"):
                return
            self.push_undo()
            c.pop("bgrm", None)
        else:
            if b.get(key) == val:
                return
            self.push_undo()
            b[key] = val
            b.setdefault("fill", "color")
            b.setdefault("color", "#1E1E1E")
            if b.get("mode") in (None, "off"):
                b["mode"] = "ai" if self.b_mode.findData("ai") >= 0 else "key"
            c["bgrm"] = b
        self._bgrm_changed(c)

    def _bgrm_changed(self, c):
        self._seq_changed(keep_player=True)
        self._clip_tab_sync()
        self._bgrm_preview_reset()
        if self.view.frame is not None:
            self._bgrm_frame(self.view.frame)

    def _bgrm_color(self, key):
        c = self._sel_clip()
        if c is None:
            return
        cur = (c.get("bgrm") or {}).get(key) or ("#00FF00" if key == "key_color" else "#1E1E1E")
        q = QColorDialog.getColor(QColor(cur), self, tr("color"))
        if q.isValid():
            self._bgrm_set(key, q.name())

    def _bgrm_file(self):
        c = self._sel_clip()
        if c is None:
            return
        fill = (c.get("bgrm") or {}).get("fill")
        flt = "Images (*.png *.jpg *.jpeg *.webp *.bmp)" if fill == "image" else \
            "Videos (*.mp4 *.mov *.mkv *.webm *.avi)"
        p, _ = QFileDialog.getOpenFileName(self, tr("choose_file"), "", flt)
        if p:
            self._bgrm_set("file", p)

    def remove_background(self, i):
        """Timeline right click: turn on AI background removal for clip i and show its settings."""
        if not (0 <= i < len(self.clips)):
            return
        c = self.clips[i]
        self.csel = ("v", i)
        self.push_undo()
        b = dict(c.get("bgrm") or {})
        b["mode"] = "ai" if self.b_mode.findData("ai") >= 0 else "key"
        b.setdefault("fill", "color")
        b.setdefault("color", "#1E1E1E")
        c["bgrm"] = b
        self._bgrm_changed(c)
        if hasattr(self, "details_tabs") and hasattr(self, "_clip_tab_w"):
            self.details_tabs.setCurrentWidget(self._clip_tab_w)

    # preview: the frame with its background removed (AI masks are made in a thread, the newest frame wins)
    def _bgrm_preview_reset(self):
        self.view.bgrm = None
        self.view.fg = None
        self.view.update()

    def _bgrm_frame(self, img):
        from . import bgremove as BR
        c = self.clips[self.cur_i] if 0 <= getattr(self, "cur_i", -1) < len(self.clips) else None
        b = BR.active(c) if c else None
        if not b or img is None or img.isNull():
            if self.view.bgrm is not None:
                self._bgrm_preview_reset()
            return
        self.view.bgrm = b
        self.view.set_bg_file(b.get("file") if b.get("fill") in ("image", "video") else None)
        small = img.scaled(min(960, img.width()), min(960, img.height()), Qt.KeepAspectRatio,
                           Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB888)
        if b["mode"] == "key":
            rgb = _qimg_rgb(small)
            self.view.fg = _rgba_qimg(rgb, BR.key_alpha(rgb, b))
            self.view.update()
            return
        self._bgrm_next = small
        if getattr(self, "_bgrm_busy", False):
            return
        self._bgrm_busy = True
        if not hasattr(self, "_bgrm_bridge"):
            self._bgrm_bridge = Bridge(self)
            self._bgrm_bridge.done.connect(self._bgrm_done)
            self._bgrm_bridge.failed.connect(lambda m: setattr(self, "_bgrm_busy", False))

        def work(fr=small):
            rgb = _qimg_rgb(fr)
            mw, mh = BR.model_size(fr.width(), fr.height())
            m = BR.matte(_qimg_rgb(fr.scaled(mw, mh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)))
            mq = QImage(m.data, mw, mh, mw, QImage.Format_Grayscale8).scaled(
                fr.width(), fr.height(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            return _rgba_qimg(rgb, _qimg_gray(mq))
        self._bgrm_next = None
        run_bg(work, self._bgrm_bridge)

    def _bgrm_done(self, fg):
        self._bgrm_busy = False
        if self.view.bgrm is not None:
            self.view.fg = fg
            self.view.update()
        nxt = getattr(self, "_bgrm_next", None)
        if nxt is not None:
            self._bgrm_frame(nxt)

    def _clip_tab_sync(self):
        if not hasattr(self, "c_speed"):
            return
        kind, i = self.csel
        c = self._sel_clip()
        main = kind == "v" and c is not None
        for wdg in (self.c_speed, self.c_ramp, self.c_zoom, self.c_trans):
            wdg.setEnabled(main)
        if c is not None and kind == "a":
            self.c_speed.setEnabled(True)
        has_aud = c is not None and (kind == "a" or bool(c["info"].get("has_audio")))
        for wdg in (self.cd_vol, self.cd_mute, self.cd_fi, self.cd_fo):
            wdg.setEnabled(has_aud)
        self.c_mask.setEnabled(kind == "a" and c is not None and bool(c.get("vt")))
        self.c_clean.setEnabled(c is not None and bool(c["info"].get("has_audio")))
        self.c_music.setEnabled(kind == "a" and c is not None)
        self.c_music.setChecked(bool(c and c.get("music")))
        self._mo_sync()
        self._vf_sync()
        if c is None:
            self.clip_lbl.setText(tr("clip_none"))
            self._bgrm_sync(None, False)
            return
        self.clip_lbl.setText("%s\n%s  ·  %s" % (os.path.basename(c["src"]), fmt_time(Q.dur(c)),
                                                  tr("main_track") if main else ((tr("layer_n") % int(c["vt"])) if c.get("vt") else tr("audio_track"))))
        self._syncing_clip = True
        try:
            idx_r = self.c_ramp.findData(c.get("ramp") or "none")
            self.c_ramp.setCurrentIndex(max(0, idx_r))
            idx_m = self.c_mask.findData(c.get("mask") or "none")
            self.c_mask.setCurrentIndex(max(0, idx_m))
            vv = int(round(float(c.get("vol", 1.0)) * 100))
            self.cd_vol.setValue(max(0, min(200, vv)))
            self.cd_vol_lbl.setText(self._fmt_db(vv))
            self.cd_mute.setChecked(vv == 0)
            self.cd_fi.setValue(float(c.get("fi") or 0.0))
            self.cd_fo.setValue(float(c.get("fo") or 0.0))
        finally:
            self._syncing_clip = False
        self._syncing_clip = True
        self.c_speed.setCurrentIndex(max(0, self.c_speed.findData(Q.speed(c))))
        self.c_zoom.setCurrentIndex(max(0, self.c_zoom.findData(c.get("zoom") or "none")))
        self.c_trans.setCurrentIndex(max(0, self.c_trans.findData(c.get("trans") or "none")))
        self._syncing_clip = False
        self._bgrm_sync(c, main)
        if hasattr(self, "td_i") and self.td_i != (i if main and c.get("trans") else -1):
            self.show_transition(i if main and c.get("trans") else -1, open_tab=False)

    def toggle_music(self):
        kind, i = self.csel
        if kind != "a" or i < 0:
            return
        self.push_undo()
        a = self.aclips[i]
        if a.get("music"):
            a.pop("music")
        else:
            a["music"] = True
        self._seq_changed(keep_player=True)

    def _clip_ramp(self, rk):
        c = self._sel_clip()
        if c is None or getattr(self, "_syncing_clip", False):
            return
        self.push_undo()
        c["ramp"] = rk
        sp_map = {"none": 1.0, "montage": 1.25, "hero": 0.75, "bullet": 1.5, "jump": 2.0}
        if rk in sp_map:
            c["speed"] = sp_map[rk]
        self._seq_changed(keep_player=True)
        self._clip_tab_sync()

    def _cd_vol_changed(self, v):
        if getattr(self, "_syncing_clip", False):
            return
        self._vol_changed(v)
        self.cd_vol_lbl.setText(self._fmt_db(v))
        self.cd_mute.setChecked(v == 0)

    def _clip_audio_prop(self, key, val):
        if getattr(self, "_syncing_clip", False):
            return
        c = self._sel_clip()
        if c is None:
            return
        self.push_undo()
        if val <= 0.001:
            c.pop(key, None)
        else:
            c[key] = round(float(val), 2)
        self.tl.update()
        self._apply_volume()
        self.autosave()

    def _clip_prop(self, key, val):
        if getattr(self, "_syncing_clip", False):
            return
        kind, i = self.csel
        c = self._sel_clip()
        if c is None or (key not in ("mask", "speed") and kind != "v"):
            return
        cur = Q.speed(c) if key == "speed" else (c.get(key) or "none")
        if cur == val:
            return
        self.push_undo()
        old = [dict(x) for x in self.clips]
        if val in ("none", 1.0):
            c.pop(key, None)
        else:
            c[key] = val
        if key == "speed":
            self.caps = Q.remap_captions(old, self.clips, self.caps)
        self._seq_changed(keep_player=key != "speed")

    def show_about_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(f"{tr('about')} — {APP_NAME}")
        dlg.setMinimumSize(430, 560)
        dlg.resize(460, 620)
        dlg.setStyleSheet("QDialog{background:#182028;}")
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)
        lay.addWidget(self._about_tab(), 1)
        close_btn = QPushButton(tr("close") if tr("close") != "close" else "Close")
        close_btn.setFixedHeight(32)
        close_btn.clicked.connect(dlg.accept)
        lay.addLayout(h("stretch", close_btn))
        self._about_dlg = dlg
        dlg.exec()

    def _about_tab(self):
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        lp = os.path.join(ASSETS, "logo.png")
        if os.path.isfile(lp):
            from PySide6.QtGui import QPixmap
            img = QLabel()
            dpr = self.devicePixelRatioF()
            pm = QPixmap(lp).scaledToWidth(int(230 * dpr), Qt.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            img.setPixmap(pm)
            img.setAlignment(Qt.AlignCenter)
            img.setStyleSheet("background:#000; border-radius:8px; padding:6px")
            v.addWidget(img)
        about = QLabel('<b>%s</b> v%s<br>%s<br><br><b>%s</b><br>%s <b>%s</b> - '
                       '<a href="%s" style="color:#5DC387">youtube.com/@SaeedBwp</a>'
                       % (APP_NAME, __version__, tr("about_text"), tr("about_us"), tr("about_us_text"), AUTHOR,
                          CHANNEL_URL))
        if lang() in ("ur", "ar", "fa"):
            about.setText('<div dir="rtl" align="right">%s</div>' % about.text())
        about.setTextFormat(Qt.RichText)
        about.setOpenExternalLinks(True)
        about.setWordWrap(True)
        v.addWidget(about)
        upd = QPushButton("↻  " + tr("check_updates"))
        upd.clicked.connect(lambda: self.check_updates(silent=False))
        v.addLayout(h(upd, "stretch"))
        self.upd_notify = QCheckBox(tr("upd_notify"))
        self.upd_notify.setChecked(self.settings.get("update_notify", True))
        self.upd_notify.toggled.connect(lambda on: (self.settings.__setitem__("update_notify", bool(on)),
                                                    save_settings(self.settings)))
        v.addWidget(self.upd_notify)
        self.usage_stats = QCheckBox(tr("usage_stats"))
        self.usage_stats.setChecked(self.settings.get("usage_stats", True))
        self.usage_stats.toggled.connect(lambda on: (self.settings.__setitem__("usage_stats", bool(on)),
                                                     save_settings(self.settings)))
        v.addWidget(self.usage_stats)
        us_hint = QLabel(tr("usage_stats_hint"))
        us_hint.setWordWrap(True)
        us_hint.setObjectName("hint")
        v.addWidget(us_hint)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color:#333")
        v.addWidget(line)
        head = QLabel("<b>%s</b>" % tr("req_title"))
        v.addWidget(head)
        hint = QLabel(tr("req_hint"))
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        v.addWidget(hint)
        self.req_type = QComboBox()
        for k in ("req_feature", "req_template", "req_language", "req_bug"):
            self.req_type.addItem(tr(k), k)
        self.req_head = QLineEdit()
        self.req_head.setPlaceholderText(tr("req_short"))
        self.req_body = QPlainTextEdit()
        self.req_body.setPlaceholderText(tr("req_details"))
        self.req_body.setMinimumHeight(90)
        v.addWidget(self.req_type)
        v.addWidget(self.req_head)
        v.addWidget(self.req_body)
        send = QPushButton(tr("req_send"))
        send.setObjectName("accent")
        send.clicked.connect(self.send_request)
        cp = QPushButton(tr("req_copy"))
        cp.clicked.connect(self.copy_request)
        v.addLayout(h(cp, "stretch", send))
        alt = QLabel('<a href="%s" style="color:#5DC387">%s</a>' % (CHANNEL_URL, tr("req_youtube")))
        alt.setOpenExternalLinks(True)
        alt.setWordWrap(True)
        alt.setObjectName("hint")
        v.addWidget(alt)
        v.addStretch(1)
        sa.setWidget(w)
        return sa

    def _request_text(self):
        kind = self.req_type.currentText()
        head = self.req_head.text().strip()
        body = self.req_body.toPlainText().strip()
        import platform
        info = "MrCaptions v%s | Windows %s | UI %s | GPU %s" % (__version__, platform.release(), lang(),
                                                                engine.gpu_status())
        return "[%s] %s" % (kind, head), (chr(10) * 2).join((body, "---", info))

    def send_request(self):
        if not self.req_head.text().strip() and not self.req_body.toPlainText().strip():
            self.req_head.setFocus()
            return
        from urllib.parse import urlencode
        from . import GITHUB_REPO
        title, body = self._request_text()
        url = "https://github.com/%s/issues/new?%s" % (GITHUB_REPO, urlencode({"title": title[:200],
                                                                               "body": body[:4000]}))
        QDesktopServices.openUrl(QUrl(url))
        self.status.setText(tr("req_opened"))

    def copy_request(self):
        title, body = self._request_text()
        QApplication.clipboard().setText(title + chr(10) * 2 + body)
        self.status.setText(tr("req_copied"))

    # ------------------------------------------------------------------ several timelines in one project (tabs)
    def _tl_tabs_row(self):
        from PySide6.QtWidgets import QTabBar
        from .tlicons import tl_icon
        row = QWidget()
        row.setStyleSheet(
            "background:#20262E;border-bottom:1px solid #303943;border-top-left-radius:8px;border-top-right-radius:8px;"
        )
        hb = QHBoxLayout(row)
        hb.setContentsMargins(10, 4, 10, 4)
        hb.setSpacing(6)
        self.tl_tabs = QTabBar()
        self.tl_tabs.setExpanding(False)
        self.tl_tabs.setDocumentMode(True)
        self.tl_tabs.setMovable(False)
        self.tl_tabs.hide()  # kept in sync for multi-timeline state/tests; UI uses clean dropdown + '+'
        self.tl_tabs.currentChanged.connect(self._tl_tab_clicked)
        self.tl_drop_btn = QToolButton()
        self.tl_drop_btn.setIcon(tl_icon("view", active=True, size=15))
        self.tl_drop_btn.setIconSize(QSize(15, 15))
        self.tl_drop_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.tl_drop_btn.setToolTip(tr("timelines"))
        self.tl_drop_btn.setStyleSheet(
            "QToolButton{background:#123D27;color:#F1F3F5;border:1px solid #2B764A;border-radius:6px;"
            "padding:3px 10px;font-size:11.5px;font-weight:600;}"
            "QToolButton:hover{background:#174B30;border-color:#3EA76A;}"
        )
        self.tl_drop_btn.clicked.connect(
            lambda: self._tl_tab_menu(self.tl_cur, self.tl_drop_btn.mapToGlobal(self.tl_drop_btn.rect().bottomLeft()), True))
        add = QToolButton()
        add.setIcon(tl_icon("plus", size=14))
        add.setIconSize(QSize(14, 14))
        add.setToolTip(tr("new_timeline"))
        add.setFixedSize(26, 26)
        add.setStyleSheet(
            "QToolButton{background:#252C34;border:1px solid #343D47;border-radius:6px;padding:0;}"
            "QToolButton:hover{background:#2C353F;border-color:#2B764A;}"
        )
        add.clicked.connect(self.new_timeline)
        hb.addWidget(self.tl_drop_btn)
        hb.addWidget(add)
        self._tl_hdr_hb = hb
        self.timelines = [self._tl_new_entry(tr("timeline_n") % 1)]
        self.tl_cur = 0
        self._tl_tabs_refresh()
        return row

    def _tl_new_entry(self, name, data=None):
        return {"id": Q.new_id(), "name": name, "pinned": False, "data": data}

    @staticmethod
    def _tl_empty():
        return {"clips": [], "aclips": [], "caps": [], "tflags": {}, "undo": [], "redo": [], "inout": [None, None],
                "t": 0.0, "ov": {"layers": [], "chapters": [], "progress": {"on": False, "color": "#5BFF3A"}}}

    def _tl_pack(self):
        """The open timeline's own things (the lists themselves: switching back gives the same objects)."""
        return {"clips": self.clips, "aclips": self.aclips, "caps": self.caps, "ov": self.ov, "tflags": self.tflags,
                "undo": self.undo_stack, "redo": self.redo_stack, "inout": [self.tl.in_t, self.tl.out_t],
                "t": self._t}

    def _tl_unpack(self, d):
        e = self._tl_empty()
        e.update(d or {})
        self._no_link = True
        try:
            self._play_wanted = False
            self.player.pause()
            self._ext_pause_all()
            self.tl.clear_marks()
            self.clips, self.aclips, self.caps = e["clips"], e["aclips"], e["caps"]
            self.ov = e["ov"]
            self.ov.setdefault("layers", [])
            self.ov.setdefault("chapters", [])
            self.tflags = e["tflags"]
            self.undo_stack, self.redo_stack = e["undo"], e["redo"]
            self.tl.in_t, self.tl.out_t = (list(e["inout"]) + [None, None])[:2]
            self.csel = self.tl.csel = ("", -1)
            self.sel = -1
            self._tracks_changed(save=False)
            self.tl.relayout()
            self._layers_refresh()
            self._link_prev = None
            self._t = float(e.get("t") or 0.0)
            if not self.clips:
                self.player.stop()
                self.player_src = None
                self.view.frame = None
            if not self.clips and not self.aclips:
                self.view.has_media = False
            self._seq_changed()
        finally:
            self._no_link = False

    def _tl_tabs_refresh(self):
        tb = self.tl_tabs
        tb.blockSignals(True)
        while tb.count():
            tb.removeTab(0)
        for t in self.timelines:
            tb.addTab(("\U0001F4CC " if t.get("pinned") else "") + t["name"])
        tb.setCurrentIndex(self.tl_cur)
        tb.blockSignals(False)
        if getattr(self, "tl_drop_btn", None) is not None and 0 <= self.tl_cur < len(self.timelines):
            cur = self.timelines[self.tl_cur]
            self.tl_drop_btn.setText(("📌 " if cur.get("pinned") else "") + cur["name"] + "  ▾")

    def _tl_tab_clicked(self, i):
        self.switch_timeline(i)

    def switch_timeline(self, i):
        if not (0 <= i < len(self.timelines)) or i == self.tl_cur:
            return
        self._nest_leaving(self.timelines[self.tl_cur])  # a compound clip's tab: make the compound again if changed
        self.timelines[self.tl_cur]["data"] = self._tl_pack()
        self.tl_cur = i
        d, self.timelines[i]["data"] = self.timelines[i]["data"], None  # the open one lives in the window
        self._tl_unpack(d)
        self._tl_tabs_refresh()
        self.status.setText(self.timelines[i]["name"])
        self.autosave()

    def new_timeline(self, data=None, name=None):
        n = len(self.timelines) + 1
        names = {t["name"] for t in self.timelines}
        while (tr("timeline_n") % n) in names:
            n += 1
        self.timelines.append(self._tl_new_entry(name or tr("timeline_n") % n, data or self._tl_empty()))
        self.switch_timeline(len(self.timelines) - 1)

    def rename_timeline(self, i):
        if not (0 <= i < len(self.timelines)):
            return
        name, ok = QInputDialog.getText(self, tr("rename"), tr("rename"), text=self.timelines[i]["name"])
        if ok and name.strip():
            self.timelines[i]["name"] = name.strip()[:60]
            self._tl_tabs_refresh()
            self.autosave()

    def pin_timeline(self, i):
        """Pinned timelines stay first in the tab bar."""
        if not (0 <= i < len(self.timelines)):
            return
        cur = self.timelines[self.tl_cur]
        self.timelines[i]["pinned"] = not self.timelines[i].get("pinned")
        self.timelines.sort(key=lambda t: not t.get("pinned"))  # stable: the order is kept inside each group
        self.tl_cur = self.timelines.index(cur)
        self._tl_tabs_refresh()
        self.autosave()

    def duplicate_timeline(self, i):
        if not (0 <= i < len(self.timelines)):
            return
        src = self._tl_pack() if i == self.tl_cur else self.timelines[i]["data"]
        d = json.loads(json.dumps({k: v for k, v in src.items() if k not in ("undo", "redo")}))
        self.new_timeline(d, "%s (2)" % self.timelines[i]["name"])

    def delete_timeline(self, i):
        if not (0 <= i < len(self.timelines)) or len(self.timelines) < 2:
            return
        if QMessageBox.question(self, tr("delete_timeline"), tr("delete_timeline_q") % self.timelines[i]["name"]) \
                != QMessageBox.Yes:
            return
        if i == self.tl_cur:
            self.switch_timeline(i - 1 if i > 0 else 1)
        cur = self.timelines[self.tl_cur]
        del self.timelines[i]
        self.tl_cur = self.timelines.index(cur)
        self._tl_tabs_refresh()
        self.autosave()

    def _tl_tab_menu(self, i, gpos, listing=False):
        """Right click on a tab (or the \u25be button): switch, new, rename, pin, duplicate, delete."""
        m = QMenu(self)
        acts = []

        def add(text, fn, enabled=True, checked=None):
            a = m.addAction(text)
            a.setEnabled(enabled)
            if checked is not None:
                a.setCheckable(True)
                a.setChecked(checked)
            acts.append((a, fn))
        if listing:
            for n, t in enumerate(self.timelines):
                add(("\U0001F4CC " if t.get("pinned") else "") + t["name"], lambda n=n: self.switch_timeline(n),
                    checked=n == self.tl_cur)
            m.addSeparator()
        add("\uff0b  " + tr("new_timeline"), self.new_timeline)
        if 0 <= i < len(self.timelines):
            m.addSeparator()
            add("\u270e  " + tr("rename"), lambda: self.rename_timeline(i))
            add("\U0001F4CC  " + tr("unpin" if self.timelines[i].get("pinned") else "pin"), lambda: self.pin_timeline(i))
            add("\u29c9  " + tr("duplicate_timeline"), lambda: self.duplicate_timeline(i))
            add("\U0001F5D1  " + tr("delete_timeline"), lambda: self.delete_timeline(i), len(self.timelines) > 1)
        a = m.exec(gpos)
        for act, fn in acts:
            if a is act:
                fn()

    def _quick_row(self):
        """Quick actions for the selected clip (or the one under the playhead)."""
        row = QWidget()
        hb = QHBoxLayout(row)
        hb.setContentsMargins(8, 2, 8, 0)
        hb.setSpacing(2)
        self.quick_btns = {}
        for key, icon, fn in self.QUICK:
            b = QToolButton()
            b.setText(icon + " " + tr(key))
            b.setObjectName("tool")
            b.setToolTip(tr(key + "_tip"))
            b.setStyleSheet("QToolButton#tool{font-size:11px;padding:1px 6px}")
            b.clicked.connect(lambda _=False, fn=fn: getattr(self, fn)())
            hb.addWidget(b)
            self.quick_btns[key] = b
        hb.addStretch(1)
        return row

    QUICK = [("split_scene", "⧈", "split_scene"), ("freeze", "❄", "freeze_frame"), ("reverse", "⇄", "reverse_clip"),
             ("mirror", "⇋", "mirror_clip"), ("rotate", "⟳", "rotate_clip"), ("crop", "⛶", "crop_clip"),
             ("auto_reframe", "⬚", "auto_reframe"), ("filler_tool", "🗣", "filler_tool"),
             ("transcript", "📝", "open_transcript"), ("remove_bg", "✂", "remove_bg_quick"),
             ("auto_adjust", "☀", "auto_adjust"), ("enhance_visual", "✨", "enhance_visual"),
             ("extract_audio", "♪", "extract_audio"), ("enhance_audio", "🎧", "enhance_audio"),
             ("multicam", "🎥", "multicam_quick"), ("match_cut", "↔", "match_cut")]

    def multicam_quick(self):
        """Multi-camera button: make one from the marked clips, else open the angle panel."""
        if len([k for k, o in self.tl.selection() if k in ("v", "a")]) >= 2:
            self.create_multicam()
        else:
            self.multicam_panel()

    def duplicate_selected(self):
        """Duplicate whichever clip is currently selected on main or overlay/audio track."""
        k, i = self.csel
        if k == "v" and 0 <= i < len(self.clips) and not self.clips[i].get("blank"):
            self.duplicate_clip(i)
        elif k == "a" and 0 <= i < len(self.aclips):
            import copy as _cp
            self.push_undo()
            a = _cp.deepcopy(self.aclips[i])
            a["id"] = Q.new_id()
            a["start"] = round(a["start"] + Q.dur(a), 3)
            self.aclips.append(a)
            self._seq_changed(keep_player=True)

    def next_marker(self):
        """Jump playhead to the next timeline marker (or prompt to add one if none exist)."""
        mks = sorted(self._markers(), key=lambda m: float(m.get("t", 0.0)))
        if not mks:
            self.add_marker()
            return
        nxt = next((m for m in mks if float(m.get("t", 0.0)) > self._t + 0.05), mks[0])
        self.seek(float(nxt["t"]))

    @staticmethod
    def _fmt_db(v):
        import math
        if v <= 1:
            return "-inf dB"
        return "%+.1f dB" % (20.0 * math.log10(v / 100.0))

    def _timeline(self):
        from .tlicons import tl_icon, tl_check_icon
        f, v = panel()
        f.setObjectName("panelTimeline")
        v.addWidget(self._tl_tabs_row())
        self.quick_btns = {}
        bar_w = QWidget()
        bar_w.setStyleSheet("background:#20262E;border-bottom:1px solid #303943;")
        bar_v = QVBoxLayout(bar_w)
        bar_v.setContentsMargins(0, 0, 0, 0)
        bar_v.setSpacing(0)

        class _TlBarRow(QWidget):
            def __init__(self, on_resize):
                super().__init__()
                self._on_resize = on_resize

            def resizeEvent(self, e):
                super().resizeEvent(e)
                self._on_resize()

        row1 = _TlBarRow(lambda: self._relayout_tl_toolbar())
        row1.setMinimumWidth(240)
        row1.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        bar = QHBoxLayout(row1)
        bar.setContentsMargins(6, 4, 6, 4)
        bar.setSpacing(2)
        btn_css = (
            "QToolButton{background:#252C34;color:#A0A9B4;"
            "border:1px solid #343D47;border-radius:6px;padding:2px 3px;font-size:10px;font-weight:600;}"
            "QToolButton:hover{background:#2C353F;color:#F1F3F5;border-color:#44505E;}"
            "QToolButton:pressed{background:#123D27;border-color:#2B764A;}"
            "QToolButton:checked{background:#123D27;color:#3EA76A;border:1px solid #2B764A;}"
            "QToolButton:disabled{color:#5A6470;border-color:#2A313A;background:#1D2229;}"
            "QToolButton::menu-indicator{image:none;width:0;}"
        )
        pill_css = "QFrame#tlpill{background:#252B33;border:1px solid #343D47;border-radius:6px;}"
        qtoggle_css = (
            "QToolButton{background:#252C34;color:#A0A9B4;border:1px solid #343D47;border-radius:6px;"
            "padding:0 8px;font-size:10.5px;font-weight:600;}"
            "QToolButton:hover{border-color:#44505E;color:#F1F3F5;}"
            "QToolButton:checked{background:#123D27;color:#3EA76A;border:1px solid #2B764A;}"
        )
        slider_css = (
            "QSlider::groove:horizontal{height:4px;background:#343D47;border-radius:2px;}"
            "QSlider::sub-page:horizontal{background:#3EA76A;border-radius:2px;}"
            "QSlider::handle:horizontal{background:#F1F3F5;width:11px;height:11px;margin:-4px 0;border-radius:5px;border:1px solid #3EA76A;}"
        )

        # Centralized No-Duplicate Tool Registry (unique id; bar=True -> main toolbar, bar=False -> More menu ONLY)
        self.mode_btn = None
        self.mode_acts = {}
        self.mode_btns = {}
        self.tog = {}
        self._tl_registry = {}

        main_tools = [
            ("select", "cursor", "Select", "A", lambda: self.set_mode("select"), True),
            ("split", "split", "Split", "Ctrl+B", self.split_clip, False),
            ("trim_left", "trim_left", "Trim L", "Q", self.trim_left, False),
            ("trim_right", "trim_right", "Trim R", "W", self.trim_right, False),
            ("trim", "trim", "Blade", "B", lambda: self.set_mode("blade"), True),
            ("delete", "trash", "Delete", "Del", self.delete_any, False),
            ("undo", "undo", "Undo", "Ctrl+Z", self.undo, False),
            ("redo", "redo", "Redo", "Ctrl+Y", self.redo, False),
            ("copy", "copy", "Copy", "Ctrl+C", self.copy_clip, False),
            ("paste", "paste", "Paste", "Ctrl+V", self.paste_clip, False),
            ("crop", "crop", "Crop", "", self.crop_clip, False),
            ("rotate", "rotate", "Rotate", "", self.rotate_clip, False),
            ("flip", "flip", "Flip", "", self.mirror_clip, False),
            ("transform", "transform", "Transform", "", lambda: self._focus_clip_prop("transform"), False),
            ("keyframe", "keyframe", "Keyframe", "Alt+K", self.toggle_kf_graph, False),
            ("speed", "speed", "Speed", "", lambda: self._focus_clip_prop("speed"), False),
            ("freeze", "freeze", "Freeze", "", self.freeze_frame, False),
            ("reverse", "reverse", "Reverse", "", self.reverse_clip, False),
            ("captions", "captions", "Captions", "", lambda: self._tab("captions"), False),
        ]
        self._tl_bar_items = []
        for tid, ic, lbl, sc, fn, chk in main_tools:
            assert tid not in self._tl_registry, "Duplicate tool id: " + tid
            b = QToolButton()
            bf = b.font()
            bf.setPixelSize(10)
            b.setFont(bf)
            b.setIcon(tl_check_icon(ic, size=15) if chk else tl_icon(ic, size=15))
            b.setIconSize(QSize(15, 15))
            b.setText(lbl)
            b.setAccessibleName(lbl)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            bw = max(46, b.fontMetrics().horizontalAdvance(lbl) + 10)
            b.setFixedSize(bw, 40)
            b.setCheckable(chk)
            b.setToolTip("%s%s" % (lbl, ("  (%s)" % sc) if sc else ""))
            b.setStyleSheet(btn_css)
            b.clicked.connect(lambda _=False, cb=fn: cb())
            bar.addWidget(b)
            self._tl_registry[tid] = b
            self._tl_bar_items.append((tid, ic, lbl, sc, fn, b, bw))
            if tid in ("crop", "rotate", "freeze", "reverse"):
                self.quick_btns[tid if tid != "flip" else "mirror"] = b
            elif tid == "flip":
                self.quick_btns["mirror"] = b
            if tid == "select":
                self.mode_btns["select"] = b
                a = QAction(tr("mode_select"), self)
                a.setCheckable(True)
                self.mode_acts["select"] = (a, "cursor")
            elif tid == "trim":
                self.mode_btns["blade"] = b
                a = QAction(tr("mode_blade"), self)
                a.setCheckable(True)
                self.mode_acts["blade"] = (a, "trim")

        for mode, ic in (("left", "prev"), ("right", "next")):
            a = QAction(tr("mode_" + mode), self)
            a.setCheckable(True)
            self.mode_acts[mode] = (a, ic)

        # Overflow "More" menu: ONLY tools NOT in main_tools (zero duplicates)
        more_tools = [
            ("select_left", tr("mode_left") + "\t[", lambda: self.set_mode("left")),
            ("select_right", tr("mode_right") + "\t]", lambda: self.set_mode("right")),
            ("duplicate", tr("duplicate") + "\tCtrl+D", self.duplicate_selected),
            ("split_all", tr("split_all") + "\tCtrl+Shift+B", self.split_all_tracks),
            ("split_scene", tr("split_scene"), self.split_scene),
            ("auto_reframe", tr("auto_reframe"), self.auto_reframe),
            ("match_cut", tr("match_cut") + "\tCtrl+J", self.match_cut),
            ("compound", tr("compound_clip") + "\tAlt+G", self.compound_clip),
            ("uncompound", tr("uncompound") + "\tAlt+Shift+G", lambda: self.break_compound()),
            ("open_compound", tr("open_compound"), lambda: self.open_compound(*self.csel)),
            ("sync_ripple", "Synchronized Ripple Delete", self.synchronized_ripple_delete),
            ("delete_gap", "Delete Gap at Playhead", self.delete_gap),
            ("group", tr("group_clips") + "\tCtrl+G", self.group_clips),
            ("ungroup", tr("ungroup_clips") + "\tCtrl+Shift+G", self.ungroup_clips),
            ("multicam", tr("multicam"), self.multicam_quick),
            ("auto_fix_caps", tr("auto_fix_caps"), self.auto_fix_captions),
            ("remove_silence", tr("remove_silence"), self.remove_silence),
            ("detect_beats", tr("detect_beats"), self.detect_beat_markers),
            ("transcript", tr("transcript"), self.open_transcript),
            ("filler_tool", tr("filler_tool"), self.filler_tool),
            ("remove_bg", tr("remove_bg"), self.remove_bg_quick),
            ("auto_adjust", tr("auto_adjust"), self.auto_adjust),
            ("enhance_visual", tr("enhance_visual"), self.enhance_visual),
            ("extract_audio", tr("extract_audio"), self.extract_audio),
            ("enhance_audio", tr("enhance_audio"), self.enhance_audio),
            ("add_marker", tr("add_marker") + "\tM", self.add_marker),
            ("next_marker", "Next marker", self.next_marker),
            ("record_voiceover", tr("rec_voice"), self.record_voiceover),
        ]
        more_btn = QToolButton()
        mf = more_btn.font()
        mf.setPixelSize(10)
        more_btn.setFont(mf)
        more_btn.setIcon(tl_icon("more", size=15))
        more_btn.setIconSize(QSize(15, 15))
        more_btn.setText("More")
        more_btn.setAccessibleName("More")
        more_btn.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        more_bw = max(46, more_btn.fontMetrics().horizontalAdvance("More") + 10)
        more_btn.setFixedSize(more_bw, 40)
        more_btn.setToolTip("More Timeline & AI Tools")
        more_btn.setStyleSheet(btn_css)
        more_menu = QMenu(more_btn)
        self._tl_overflow_acts = []
        for tid, ic, lbl, sc, fn, b, _bw in self._tl_bar_items:
            o_lbl = f"{lbl}\t{sc}" if sc else lbl
            o_act = more_menu.addAction(tl_icon(ic, size=14), o_lbl)
            o_act.triggered.connect(lambda _=False, cb=fn: cb())
            o_act.setVisible(False)
            self._tl_overflow_acts.append((b, o_act))
        self._tl_overflow_sep = more_menu.addSeparator()
        self._tl_overflow_sep.setVisible(False)
        self._tl_more_btn = more_btn
        self._tl_more_bw = more_bw
        for tid, mlbl, mfn in more_tools:
            assert tid not in self._tl_registry, "Duplicate tool id in More: " + tid
            act = more_menu.addAction(mlbl)
            act.triggered.connect(lambda _=False, cb=mfn: cb())
            self._tl_registry[tid] = act
            if tid in ("split_scene", "auto_reframe", "match_cut", "multicam", "transcript",
                       "filler_tool", "remove_bg", "auto_adjust", "enhance_visual", "extract_audio", "enhance_audio"):
                self.quick_btns[tid] = act
        more_menu.addSeparator()
        for key, sc, default in (("preview_axis", "S", False), ("safe_zone", "", False), ("cat_playhead", "", False)):
            lbl_txt = "Cat Playhead" if key == "cat_playhead" else ("%s%s" % (tr(key), ("  (%s)" % sc) if sc else ""))
            act = more_menu.addAction(lbl_txt)
            act.setCheckable(True)
            act.setChecked(bool(self.settings.get(key, default)))
            act.toggled.connect(lambda on, k=key: self._set_toggle(k, on))
            self.tog[key] = act
        self._comp_menu_acts = [
            self._tl_registry["compound"],
            self._tl_registry["uncompound"],
            self._tl_registry["open_compound"],
        ]

        def _sync_comp_menu():
            c_sel = self._sel_clip()
            sel = self.tl.selection()
            has_comp = (c_sel is not None and bool(c_sel.get("compound"))) or any(
                o.get("compound") for k_, o in sel if k_ in ("v", "a"))
            nclips = sum(1 for k_, _ in sel if k_ in ("v", "a"))
            self._comp_menu_acts[0].setEnabled(nclips >= 2)
            self._comp_menu_acts[1].setVisible(has_comp)
            self._comp_menu_acts[2].setVisible(c_sel is not None and bool(c_sel.get("compound")))
            for b, o_act in getattr(self, "_tl_overflow_acts", []):
                o_act.setEnabled(b.isEnabled())
                if b.isCheckable():
                    o_act.setCheckable(True)
                    o_act.setChecked(b.isChecked())

        more_menu.aboutToShow.connect(_sync_comp_menu)
        more_btn.setMenu(more_menu)
        more_btn.setPopupMode(QToolButton.InstantPopup)
        bar.addWidget(more_btn)

        bar.addStretch(1)

        # Quick Controls (Magnetic Snapping, Ripple Magnet, Linked Selection, Waveform)
        self.tog["snapping"] = QToolButton()
        self.tog["snapping"].setIcon(tl_icon("magnet", size=14))
        self.tog["snapping"].setText(" Snap")
        self.tog["snapping"].setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.tog["snapping"].setCheckable(True)
        self.tog["snapping"].setChecked(bool(self.settings.get("snapping", True)))
        self.tog["snapping"].setFixedHeight(28)
        self.tog["snapping"].setToolTip(tr("snapping") + "  (N)")
        self.tog["snapping"].setStyleSheet(qtoggle_css)
        self.tog["snapping"].toggled.connect(lambda on: self._set_toggle("snapping", on))
        bar.addWidget(self.tog["snapping"])

        self.snap_btn = QToolButton()
        self.snap_btn.setIcon(tl_icon("fit", size=14))
        self.snap_btn.setText(" Ripple")
        self.snap_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.snap_btn.setCheckable(True)
        self.snap_btn.setChecked(self.settings.get("snap", True))
        self.snap_btn.setFixedHeight(28)
        self.snap_btn.setToolTip(tr("snap") + "  (P)")
        self.snap_btn.setStyleSheet(qtoggle_css)
        self._snap_look(self.snap_btn.isChecked())
        self.snap_btn.toggled.connect(self._snap_look)
        self.snap_btn.toggled.connect(lambda on: self.act_snap.setChecked(on) if hasattr(self, "act_snap") else self._set_snap(on))
        bar.addWidget(self.snap_btn)

        self.tog["linkage"] = QToolButton()
        self.tog["linkage"].setIcon(tl_icon("link", size=14))
        self.tog["linkage"].setText(" Link")
        self.tog["linkage"].setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.tog["linkage"].setCheckable(True)
        self.tog["linkage"].setChecked(bool(self.settings.get("linkage", True)))
        self.tog["linkage"].setFixedHeight(28)
        self.tog["linkage"].setToolTip(tr("linkage"))
        self.tog["linkage"].setStyleSheet(qtoggle_css)
        self.tog["linkage"].toggled.connect(lambda on: self._set_toggle("linkage", on))
        bar.addWidget(self.tog["linkage"])

        self.tog["waveform"] = QToolButton()
        self.tog["waveform"].setIcon(tl_icon("wave", size=14))
        self.tog["waveform"].setText(" Waveform")
        self.tog["waveform"].setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.tog["waveform"].setCheckable(True)
        self.tog["waveform"].setChecked(bool(self.settings.get("waveform", True)))
        self.tog["waveform"].setFixedHeight(28)
        self.tog["waveform"].setToolTip("Show / Hide Audio Waveforms")
        self.tog["waveform"].setStyleSheet(qtoggle_css)
        self.tog["waveform"].toggled.connect(lambda on: self._set_toggle("waveform", on))
        bar.addWidget(self.tog["waveform"])
        self._tl_row1 = row1
        self._tl_quick_toggles = [
            (self.tog["snapping"], " Snap"),
            (self.snap_btn, " Ripple"),
            (self.tog["linkage"], " Link"),
            (self.tog["waveform"], " Waveform"),
        ]
        bar_v.addWidget(row1)

        # Merge Add Track + Zoom / Fit / Clip Volume right onto the unified top Timeline header bar
        r2 = self._tl_hdr_hb
        add_trk_btn = QToolButton()
        add_trk_btn.setText("＋  Add Track  ▾")
        add_trk_btn.setFixedHeight(26)
        add_trk_btn.setStyleSheet(qtoggle_css + " QToolButton::menu-indicator{image:none;width:0px;}")
        add_trk_menu = QMenu(add_trk_btn)
        for tk_key, tk_lbl in (("video", "🎬  Video Track"), ("audio", "🎵  Audio Track"),
                               ("text", "T  Text Track"), ("caption", "💬  Subtitle / Caption Track"),
                               ("overlay", "🖼  Overlay Track")):
            add_trk_menu.addAction(tk_lbl, lambda _=False, k=tk_key: self._add_track_kind(k))
        add_trk_btn.setMenu(add_trk_menu)
        add_trk_btn.setPopupMode(QToolButton.InstantPopup)
        r2.addWidget(add_trk_btn)

        r2.addStretch(1)

        zpill = QFrame()
        zpill.setObjectName("tlpill")
        zpill.setStyleSheet(pill_css)
        zpill.setFixedHeight(26)
        zl = QHBoxLayout(zpill)
        zl.setContentsMargins(6, 0, 6, 0)
        zl.setSpacing(4)
        zo = QToolButton()
        zo.setIcon(tl_icon("zoom_out", size=14))
        zo.setIconSize(QSize(14, 14))
        zo.setAutoRepeat(True)
        zo.setAutoRepeatDelay(180)
        zo.setAutoRepeatInterval(45)
        zo.setCursor(Qt.PointingHandCursor)
        zo.setToolTip(tr("zoom_out_tl") + "  (Ctrl+-)")
        zo.setStyleSheet("QToolButton{background:transparent;border:none;padding:2px;}")
        zo.clicked.connect(lambda: self.zoom_step(-1))

        class _SmoothZoomSlider(QSlider):
            def mousePressEvent(self, ev):
                if ev.button() == Qt.LeftButton and self.width() > 4:
                    frac = max(0.0, min(1.0, ev.position().x() / float(self.width())))
                    self.setValue(int(round(self.minimum() + frac * (self.maximum() - self.minimum()))))
                    ev.accept()
                super().mousePressEvent(ev)

            def wheelEvent(self, ev):
                dy = ev.angleDelta().y()
                if dy:
                    self.setValue(max(self.minimum(), min(self.maximum(), self.value() + (35 if dy > 0 else -35))))
                    ev.accept()

        self.zoom = _SmoothZoomSlider(Qt.Horizontal)
        self.zoom.setRange(0, 1000)
        self.zoom.setFixedWidth(118)
        self.zoom.setCursor(Qt.PointingHandCursor)
        self.zoom.setStyleSheet(slider_css)
        self.zoom.setToolTip(tr("zoom_tl") + " (Click, Drag or Scroll)")
        self.zoom.valueChanged.connect(self._zoom_from_slider)
        zi = QToolButton()
        zi.setIcon(tl_icon("zoom_in", size=14))
        zi.setIconSize(QSize(14, 14))
        zi.setAutoRepeat(True)
        zi.setAutoRepeatDelay(180)
        zi.setAutoRepeatInterval(45)
        zi.setCursor(Qt.PointingHandCursor)
        zi.setToolTip(tr("zoom_in_tl") + "  (Ctrl+=)")
        zi.setStyleSheet("QToolButton{background:transparent;border:none;padding:2px;}")
        zi.clicked.connect(lambda: self.zoom_step(1))
        zl.addWidget(zo)
        zl.addWidget(self.zoom)
        zl.addWidget(zi)
        r2.addWidget(zpill)

        fit_b = QToolButton()
        fit_b.setIcon(tl_icon("fit", size=14))
        fit_b.setFixedSize(26, 26)
        fit_b.setToolTip(tr("zoom_fit_tl") + "  (Shift+Z)")
        fit_b.setStyleSheet(qtoggle_css)
        fit_b.clicked.connect(self.zoom_fit)
        r2.addWidget(fit_b)

        apill = QFrame()
        apill.setObjectName("tlpill")
        apill.setStyleSheet(pill_css)
        apill.setFixedHeight(26)
        al = QHBoxLayout(apill)
        al.setContentsMargins(8, 0, 8, 0)
        al.setSpacing(5)
        self.mute_btn = QToolButton()
        self.mute_btn.setIcon(tl_icon("speaker", size=14))
        self.mute_btn.setIconSize(QSize(14, 14))
        self.mute_btn.setToolTip(tr("mute"))
        self.mute_btn.setStyleSheet("QToolButton{background:transparent;border:none;padding:2px;}")
        self.mute_btn.clicked.connect(self.toggle_mute)
        self.vol_sl = QSlider(Qt.Horizontal)
        self.vol_sl.setRange(0, 200)
        self.vol_sl.setValue(100)
        self.vol_sl.setFixedWidth(74)
        self.vol_sl.setStyleSheet(slider_css)
        self.vol_sl.setToolTip(tr("volume"))
        self.vol_sl.sliderPressed.connect(self.push_undo)
        self.vol_sl.valueChanged.connect(self._vol_changed)
        self.vol_sl.sliderReleased.connect(lambda: self._seq_changed(keep_player=True))
        self.vol_lbl = QLabel("0.0 dB")
        self.vol_lbl.setStyleSheet("color:#b8c2cc;font-size:10px;min-width:44px;border:none;background:transparent;")
        al.addWidget(self.mute_btn)
        al.addWidget(self.vol_sl)
        al.addWidget(self.vol_lbl)
        r2.addWidget(apill)

        tab_sa = QScrollArea()
        tab_sa.setWidget(bar_w)
        tab_sa.setWidgetResizable(True)
        tab_sa.setFrameShape(QFrame.NoFrame)
        tab_sa.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        tab_sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        tab_sa.setFixedHeight(49)
        self._tl_tab_sa = tab_sa
        v.addWidget(tab_sa)
        QTimer.singleShot(0, self._relayout_tl_toolbar)
        f.setMinimumWidth(320)
        self.tl = Timeline()
        self.tl.want_strip = self._want_strip
        from .resource_budget import BUDGET as _BUDGET
        _BUDGET.add_trim_hook(self._trim_view_caches)
        self.tl.show_waveform = bool(self.settings.get("waveform", True))
        self.zoom.setValue(self._pps_slider(80.0))
        self.tl.placeholder = tr("drag_material")
        self.tl.new_track_text = tr("new_track")
        self.tl.seek.connect(self.seek)
        self.tl.selected.connect(self.select_caption)
        self.tl.about_to_edit.connect(self.push_undo)
        self.tl.edited.connect(self.caps_changed)
        self.tl.edit_text.connect(self.edit_text_dialog)
        self.tl.clip_selected.connect(self._clip_selected)
        self.tl.context.connect(self._tl_menu)
        self.tl.trans_clicked.connect(self.show_transition)
        self.tl.trans_obj_clicked.connect(lambda tk, ti: self.show_transition_ex(tk, ti))
        self.tl.trans_obj_dropped.connect(lambda tk, ci, tid: self.add_transition(tid, clip_idx=ci, clip_kind=tk))
        self.tl.fx_dropped.connect(self.fx_add)
        self.tl.fx_clip_dropped.connect(self.fx_add_to_clip)
        def _apply_drop_track_meta():
            layers = self.ov.get("layers") or []
            vt_d = getattr(self.tl, "_last_drop_vtrack", None)
            bc_d = getattr(self.tl, "_last_drop_below_cap", False)
            if layers:
                if vt_d is not None:
                    layers[-1]["vtrack"] = int(vt_d)
                    layers[-1].pop("below_cap", None)
                elif bc_d:
                    layers[-1]["below_cap"] = True
                self.tl.set_items(self.fx_items(), self.ov["layers"])
            self.tl._last_drop_vtrack = None
            self.tl._last_drop_below_cap = False

        def _on_drop_text(pid, t_d):
            self.seek(t_d)
            self._apply_text_preset(pid)
            _apply_drop_track_meta()

        def _on_drop_sticker(sid, t_d):
            self.seek(t_d)
            self._apply_sticker(sid)
            _apply_drop_track_meta()

        self.tl.text_dropped.connect(_on_drop_text)
        self.tl.sticker_dropped.connect(_on_drop_sticker)
        self.tl.clips_about.connect(self._clips_about)
        self.tl.items_about.connect(self.push_undo)
        self.tl.items_edited.connect(self._items_edited)
        self.tl.item_picked.connect(self._item_picked)
        self.tl.clips_edited.connect(self._clips_edited)
        self.tl.files_dropped.connect(self._tl_dropped)
        self.tl.drop_refused.connect(self._drop_not_files)
        self.tl.blade.connect(self._blade_split)
        self.tl.markers_about.connect(self.push_undo)
        self.tl.markers_changed.connect(lambda: (self._markers().sort(key=lambda m: m["t"]), self.autosave()))
        self.tl.marker_edit.connect(self.edit_marker)
        self.tl.open_compound.connect(self.open_compound)
        self.tl.word_extracted.connect(self._on_word_extracted)
        self.tl.hover_preview.connect(self._hover_preview)
        self.tl.zoomed.connect(self._zoom_sync)
        self.tl.range_changed.connect(self.autosave)
        self.tl.multi_selected.connect(self._marks_changed)
        self.tl_scroll = QScrollArea()
        self.tl_scroll.setWidget(self.tl)
        self.tl_scroll.setWidgetResizable(False)
        self.tl_scroll.setLayoutDirection(Qt.LeftToRight)
        self.tl_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        # tracks scroll vertically (heads follow the scrollbar), so the timeline no longer forces
        # every track to be visible and the editor fits 1366x768 / 1280x720 screens
        self.tl_scroll.setMinimumHeight(150)
        from .widgets import ResizeRelay
        self._tl_vp_relay = ResizeRelay(self.tl_scroll.viewport(), self.tl._resize)
        from .widgets import TrackHeads
        self.heads = TrackHeads(self.tl, self.tl_scroll)
        self.heads.toggled.connect(self._track_toggle)
        self.heads.resized.connect(self.autosave)
        row = QWidget()
        row.setLayoutDirection(Qt.LeftToRight)  # the timeline reads left to right in every language
        hb = QHBoxLayout(row)
        hb.setSpacing(0)
        hb.setContentsMargins(0, 0, 0, 0)
        hb.addWidget(self.heads)
        hb.addWidget(self.tl_scroll, 1)
        v.addWidget(row, 1)
        from .widgets import CatPlayheadOverlay
        self.cat_ph = CatPlayheadOverlay(f, self.tl, self.tl_scroll, self.heads, row)
        self.cat_ph.set_enabled(bool(self.settings.get("cat_playhead", False)))
        self.tl_scroll.horizontalScrollBar().valueChanged.connect(lambda _v: self.cat_ph.sync_pos())
        self.tl.zoomed.connect(lambda _p: self.cat_ph.sync_pos())
        self.tl_info_lbl = QLabel("Duration: 0m 00s  |  Selected: --  |  Clips: 0")
        self.tl_info_lbl.setStyleSheet(
            "background:#0a0f16;color:#7e8fa3;font-size:10px;padding:3px 10px;border-top:1px solid #17202b;")
        v.addWidget(self.tl_info_lbl)
        return f

    def _relayout_tl_toolbar(self):
        if not hasattr(self, "_tl_bar_items") or not hasattr(self, "_tl_tab_sa"):
            return
        avail = self._tl_tab_sa.viewport().width()
        if avail <= 0:
            return
        items = self._tl_bar_items
        acts = getattr(self, "_tl_overflow_acts", [])
        toggles = getattr(self, "_tl_quick_toggles", [])
        more_w = getattr(self, "_tl_more_bw", 48) + 2

        # Measure full-text vs icon-only toggle widths
        for tg, _lbl in toggles:
            tg.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        full_tog_w = sum(max(tg.sizeHint().width(), tg.minimumSizeHint().width()) + 2 for tg, _ in toggles)
        prio_w = sum(it[6] + 2 for it in items[:8])
        compact_toggles = (avail - 16 - full_tog_w - more_w) < prio_w
        if compact_toggles:
            for tg, _lbl in toggles:
                tg.setToolButtonStyle(Qt.ToolButtonIconOnly)
            tog_w = sum(max(tg.sizeHint().width(), 30) + 2 for tg, _ in toggles)
        else:
            tog_w = full_tog_w

        budget = max(0, avail - 16 - tog_w - more_w)
        used = 0
        any_overflow = False
        for idx, (_tid, _ic, _lbl, _sc, _fn, btn, bw) in enumerate(items):
            need = bw + 2
            fits = (idx == 0) or (used + need <= budget and not any_overflow)
            if fits:
                used += need
            else:
                any_overflow = True
            btn.setVisible(fits)
            if idx < len(acts):
                acts[idx][1].setVisible(not fits)
        if hasattr(self, "_tl_overflow_sep"):
            self._tl_overflow_sep.setVisible(any_overflow)

    def _add_track_kind(self, kind):
        if kind in ("text", "caption"):
            self._tab("text" if kind == "text" else "captions")
            return
        if kind in ("video", "overlay"):
            if not self.clips:
                self._tab("media")
                return
            self.tl.OV_ROWS = max(self.tl.OV_ROWS, self.tl.ntracks + 2)
            self.tl.relayout()
            self.heads.update()
            self.status.setText("＋ Drop a video or image onto the new top track")
            return
        if kind == "audio":
            self.record_voiceover() if not self.aclips else self._tab("audio")

    def _focus_clip_prop(self, prop=None):
        if self._sel_clip() is None and self.clips:
            ci, _ = Q.locate(self.clips, self._t)
            if ci >= 0 and not Q.is_blank(self.clips[ci]):
                self.tl.csel = ("v", ci)
                self._clip_selected("v", ci)
                self.tl.update()
        if hasattr(self, "details_tabs"):
            self.details_tabs.setCurrentIndex(2)
        if prop == "speed":
            self.status.setText("⚡ Speed control is in Details → Clip")
        elif prop == "transform":
            self.status.setText("⤢ Transform / Scale / Position is in Details → Clip")

    def _update_tl_status(self):
        if not hasattr(self, "tl_info_lbl"):
            return
        dur = self.duration() if hasattr(self, "tl") else 0.0
        dm, ds = divmod(int(round(dur)), 60)
        nclips = sum(1 for c in self.clips if not Q.is_blank(c)) + len(self.aclips)
        c = self._sel_clip()
        if c is not None:
            cd = Q.dur(c)
            cm, cs = divmod(cd, 60.0)
            sel_txt = "%02d:%05.2f" % (int(cm), cs)
        elif hasattr(self, "tl") and len(self.tl.selection()) > 1:
            sel_txt = "%d items" % len(self.tl.selection())
        else:
            sel_txt = "--"
        self.tl_info_lbl.setText("Duration: %dm %02ds  |  Selected: %s  |  Clips: %d" % (dm, ds, sel_txt, nclips))

    def _shortcuts(self):
        self._nav_shortcuts = []
        for key, fn in (("Space", self.toggle_play), ("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo),
                        ("Ctrl+Shift+Z", self.redo), ("Delete", self.delete_any), ("Ctrl+B", self.split_any),
                        ("Ctrl+C", self.copy_clip), ("Ctrl+X", self.cut_clip), ("Ctrl+V", self.paste_clip),
                        ("V", self.toggle_clip_off), ("Q", lambda: self.delete_side("left")),
                        ("W", lambda: self.delete_side("right")),
                        ("Ctrl+A", self.select_all_tl), ("Alt+G", self.compound_clip),
                        ("Alt+Shift+G", lambda: self.break_compound()), ("Escape", lambda: (self.tl.clear_marks(), self.set_mode("select"))),
                        ("Backspace", self.delete_any), ("Ctrl+Shift+B", self.split_all_tracks),
                        ("A", lambda: self.set_mode("select")), ("B", lambda: self.set_mode("blade")),
                        ("[", lambda: self.set_mode("left")), ("]", lambda: self.set_mode("right")),
                        ("I", self.set_in), ("O", self.set_out), ("Alt+X", self.clear_inout),
                        ("M", self.add_marker), ("Ctrl+G", self.group_clips), ("Ctrl+Shift+G", self.ungroup_clips),
                        ("Ctrl+Alt+C", lambda: self.copy_attrs()), ("Ctrl+Alt+V", self.paste_attrs),
                        ("Alt+K", self.toggle_kf_graph), ("Ctrl+J", self.match_cut),
                        ("Left", lambda: self.step_frames(-1)), ("Right", lambda: self.step_frames(1)),
                        ("Shift+Left", lambda: self.seek(max(0.0, self.cur_t() - 1))),
                        ("Shift+Right", lambda: self.seek(min(self.duration(), self.cur_t() + 1))),
                        ("Up", lambda: self.jump_edit(-1)), ("Down", lambda: self.jump_edit(1)),
                        ("Home", lambda: self.seek(0.0)), ("End", lambda: self.seek(self.duration()))):
            s = QShortcut(QKeySequence(key), self)
            s.setContext(Qt.WindowShortcut)
            s.activated.connect(lambda fn=fn: None if self._typing() else fn())
            if key in self._NAV_KEYS:
                self._nav_shortcuts.append(s)
        QApplication.instance().focusChanged.connect(self._nav_keys_focus)

    # keys that lists, sliders, combo boxes and text boxes use themselves: while one of them has the focus these
    # shortcuts stand aside (they used to swallow the arrow / Delete keys there)
    _NAV_KEYS = ("Left", "Right", "Shift+Left", "Shift+Right", "Up", "Down", "Home", "End", "Delete", "Backspace")

    def _nav_keys_focus(self, _old, new):
        from PySide6.QtWidgets import QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QComboBox, QTextEdit
        busy = isinstance(new, (QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QComboBox, QTextEdit,
                                QLineEdit, QPlainTextEdit))
        for s in getattr(self, "_nav_shortcuts", []):
            s.setEnabled(not busy)

    def step_frames(self, n):
        """Left / Right: one frame back / forward (Shift: one second), like other editors."""
        fps = max(1.0, float(getattr(self.tl, "fps", 30.0) or 30.0))
        f = round(self.cur_t() * fps) + n
        self.seek(max(0.0, min(self.duration(), f / fps)))

    def jump_edit(self, d):
        """Up / Down: the playhead jumps to the previous / next cut on the timeline (clip and caption edges)."""
        t = self.cur_t()
        pts = sorted({round(p, 3) for p in self.tl._snap_points()[1:] if 0.0 <= p <= self.duration()} | {0.0, round(self.duration(), 3)})
        if d < 0:
            cand = [p for p in pts if p < t - 1e-3]
            self.seek(cand[-1] if cand else 0.0)
        else:
            cand = [p for p in pts if p > t + 1e-3]
            self.seek(cand[0] if cand else self.duration())

    def _typing(self):
        w = self.focusWidget()
        return isinstance(w, (QLineEdit, QPlainTextEdit, QDoubleSpinBox, QSpinBox))

    # ------------------------------------------------------------------ templates
    def _side_changed(self, row):
        if row < 0:
            return
        k = self.side_keys[row]
        if k == "auto":
            if self.cap_stack.currentIndex() != 0:
                self.cap_stack.setCurrentIndex(0)
                fade_in(self.cap_stack.currentWidget())
        elif k != "_tpl":
            self.cap_stack.setCurrentIndex(1)
            self.cur_cat = k
            self.fill_grid()
            fade_in(self.cap_stack.currentWidget(), 160)

    def _side_clicked(self, it):
        if self.side.row(it) != 1:
            return
        self.tpl_open = not self.tpl_open
        if hasattr(self, "settings") and isinstance(self.settings, dict):
            self.settings["captions_templates_expanded"] = self.tpl_open
            self.save_settings_now()
        it.setText(tr("templates") + ("  ▴" if self.tpl_open else "  ▾"))
        for r in range(2, self.side.count()):
            self.side.item(r).setHidden(not self.tpl_open)
        if not self.tpl_open:
            self.side.setCurrentRow(0)  # back to Auto captions

    def favorites(self):
        return self.settings.setdefault("favorites", [])

    def fill_grid(self):
        self._filling_grid = True
        try:
            self._fill_grid_inner()
        finally:
            self._filling_grid = False

    def _fill_grid_inner(self):
        cat = getattr(self, "cur_cat", "Trending")
        sf = self.tpl_filter.currentData() if hasattr(self, "tpl_filter") else "all"
        rec = self.settings.get("recent_tpls", [])
        items = templates.in_category(cat, self.favorites(), self.search.text(), recent=rec, style_filter=sf)
        if cat != "Recently Used":
            from .usage_tracker import USAGE
            sm = self.tpl_sort_box.currentData() if hasattr(self, "tpl_sort_box") else "most_used"
            items = USAGE.sort_items("caption", items, lambda t: t["id"], lambda t: t["name"], sm, self.favorites())
        if hasattr(self, "_tpl_hover"):
            self._tpl_hover.stop()
        self.grid.clear()
        dpr = self.devicePixelRatioF()
        for t in items:
            fav = t["id"] in self.favorites()
            key = (t["id"], fav, json.dumps(self.font_opts()))
            pm = self._thumb_cache.get(key)
            if pm is None:
                pm = template_thumb(t, self.font_opts(), fav=fav, dpr=dpr)
                self._thumb_cache[key] = pm
            it = QListWidgetItem(QIcon(pm), t["name"])
            it.setData(Qt.UserRole, t["id"])
            it.setSizeHint(QSize(158, 124))
            it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.grid.addItem(it)
            if t["id"] == self.tpl_id:
                it.setSelected(True)

    def font_opts(self):
        return {k: self.opts[k] for k in ("font_ar", "font_hi") if k in self.opts}

    def _tpl_still_icon(self, it):
        tid = it.data(Qt.UserRole)
        fav = tid in self.favorites()
        key = (tid, fav, json.dumps(self.font_opts()))
        pm = self._thumb_cache.get(key)
        if pm is None:
            pm = template_thumb(templates.get(tid), self.font_opts(), fav=fav, dpr=self.devicePixelRatioF())
            self._thumb_cache[key] = pm
        return QIcon(pm)

    def _grid_menu(self, pos):
        it = self.grid.itemAt(pos)
        if not it:
            return
        tid = it.data(Qt.UserRole)
        m = QMenu(self)
        fav = tid in self.favorites()
        a = m.addAction(tr("fav_remove") if fav else tr("fav_add"))
        if m.exec(self.grid.mapToGlobal(pos)) == a:
            self._set_fav(tid, not fav)

    def _set_fav(self, tid, on):
        favs = self.favorites()
        if on and tid not in favs:
            favs.append(tid)
        if not on and tid in favs:
            favs.remove(tid)
        save_settings(self.settings)
        self.fill_grid()
        self._sync_style_panel()

    def toggle_fav(self):
        self._set_fav(self.tpl_id, self.tpl_id not in self.favorites())

    def apply_template(self, tid, push=True):
        """The template goes on ALL captions, exactly as its picture shows: the look changes made for the old
        template (colour, font, size, upper case ...) are dropped; where the captions sit and the Urdu / Hindi
        font choices stay."""
        if push:
            keep = {k: v for k, v in self.opts.items()
                    if k in ("pos", "cx", "cy", "y_off", "halign", "font_ar", "font_hi", "ar_boost")}
            if keep != self.opts:
                self.opts.clear()
                self.opts.update(keep)
                self.settings["opts"] = self.opts
            self.status.setText("✔ " + tr("tpl_replaced"))
        if self.caps:
            # Snapshot before applying template extras (ED.apply_ai_emojis mutates caption dicts in-place)
            before_snap = [(list(c.get("emojis") or []), [w.get("kw") for w in (c.get("words") or [])]) for c in self.caps]
            new = self._tpl_extras(copy.deepcopy(self.caps), tid)
            after_snap = [(list(c.get("emojis") or []), [w.get("kw") for w in (c.get("words") or [])]) for c in new]
            if after_snap != before_snap:
                if push:
                    self.push_undo()
                self.caps = new
                self.caps_changed(push=False)
        self.tpl_id = tid
        self.settings["tpl"] = tid
        if hasattr(self, "cap_style_quick"):
            idx_q = self.cap_style_quick.findData(tid)
            if idx_q >= 0 and idx_q != self.cap_style_quick.currentIndex():
                self.cap_style_quick.blockSignals(True)
                self.cap_style_quick.setCurrentIndex(idx_q)
                self.cap_style_quick.blockSignals(False)
        if push:
            from .usage_tracker import USAGE
            USAGE.record("caption", tid)
            self.fill_grid()
        rec = [x for x in self.settings.get("recent_tpls", []) if x != tid]
        self.settings["recent_tpls"] = ([tid] + rec)[:12]
        save_settings(self.settings)
        self.autosave()
        self._sync_style_panel()
        self._sync_tpl_details(tid, sync_sfx=push)
        self.update_preview()

    def _sync_tpl_details(self, tid, sync_sfx=False):
        if not hasattr(self, "tpl_info"):
            return
        t = templates.get(tid)
        feats = list(templates.template_badges(t))
        if not feats:
            feats = [t["mode"].capitalize()]
        if t.get("anim") and t["anim"] != "none":
            feats.append(t["anim"].capitalize())
        if t.get("sfx"):
            feats.append("SFX: " + t["sfx"].capitalize())
        self.tpl_info.setText("%s  ·  %s" % (t["name"], " · ".join(feats)))
        if sync_sfx and t.get("sfx"):
            idx = self.tpl_sfx_pick.findData(t["sfx"])
            if idx >= 0:
                self.tpl_sfx_pick.setCurrentIndex(idx)

    def _tpl_sfx_file(self, cat):
        from . import sfx
        for item in sfx.builtin():
            if item.get("cat") == cat and os.path.isfile(item.get("path", "")):
                return item["path"]
        return None

    def _preview_tpl_sfx(self):
        p = self._tpl_sfx_file(self.tpl_sfx_pick.currentData())
        if not p:
            return
        if not hasattr(self, "_tpl_sfx_player"):
            self._tpl_sfx_out = QAudioOutput(self)
            self._tpl_sfx_player = QMediaPlayer(self)
            self._tpl_sfx_player.setAudioOutput(self._tpl_sfx_out)
        self._tpl_sfx_out.setVolume(self.tpl_sfx_vol.value() / 100.0)
        self._tpl_sfx_player.setSource(QUrl.fromLocalFile(p))
        self._tpl_sfx_player.play()

    def _apply_template_with_sfx(self):
        self.apply_template(self.tpl_id, push=True)
        self.settings["tpl_sfx_on"] = self.tpl_sfx_on.isChecked()
        self.settings["tpl_sfx_vol"] = self.tpl_sfx_vol.value()
        save_settings(self.settings)
        if not self.tpl_sfx_on.isChecked() or not self.caps:
            return
        p = self._tpl_sfx_file(self.tpl_sfx_pick.currentData())
        if not p:
            return
        info = media.probe(p)
        vol = self.tpl_sfx_vol.value() / 100.0
        self.push_undo()
        self.aclips = [a for a in self.aclips if not a.get("tpl_sfx")]
        last_t = -1.0
        added = 0
        for c in self.caps:
            t = float(c["s"])
            if t - last_t < 0.8:
                continue
            a = Q.make_aclip(p, info, start=t)
            a["sfx"] = True
            a["vol"] = vol
            a["tpl_sfx"] = True
            self.aclips.append(a)
            last_t = t
            added += 1
        self._seq_changed(keep_player=True)
        self.status.setText("✔ Applied template + %d synced SFX." % added)

    def style(self):
        o = dict(self.opts)
        return resolve(templates.get(self.tpl_id), o)

    def set_opt(self, k, v):
        if getattr(self, "_syncing", False):
            return
        if v is None:
            self.opts.pop(k, None)
        else:
            self.opts[k] = v
        if k == "scale" and hasattr(self, "view"):
            self.view.cap_scale = float(self.opts.get("scale", 1.0) or 1.0)
        if k in ("scale_x", "scale_y") and hasattr(self, "view"):
            self.view.cap_stretch = self._cap_stretch()
        self.settings["opts"] = self.opts
        save_settings(self.settings)
        self.autosave()
        if k in ("font_ar", "font_hi"):
            self._thumb_cache.clear()
            if self.cap_stack.currentIndex() == 1:
                self.fill_grid()
        self.update_preview()

    def _pos_changed(self, i):
        if getattr(self, "_syncing", False):
            return
        k = self.pos_in.itemData(i)
        if k == "custom":
            if "cx" not in self.opts:  # start from the middle; then drag it on the video
                self.opts.update(cx=0.5, cy=0.5)
                self.set_opt("pos", None)
            return
        self.opts.pop("cx", None)
        self.opts.pop("cy", None)
        self.set_opt("pos", k)

    def _caption_moved(self, fx, fy):
        self.opts["cx"], self.opts["cy"] = round(fx, 4), round(fy, 4)
        self.view.st = self.style()
        self.view.update()
        if self.pos_in.currentData() != "custom":
            self._syncing = True
            self.pos_in.setCurrentIndex(self.pos_in.findData("custom"))
            self._syncing = False

    def _caption_scaled(self, sc):
        sc = max(0.35, min(3.0, round(float(sc), 3)))
        self.opts["scale"] = sc
        self.view.cap_scale = sc
        self.view.st = self.style()
        self.view.update()
        if hasattr(self, "size_in"):
            self._syncing = True
            self.size_in.setValue(int(round(sc * 100)))
            self._syncing = False

    def _cap_stretch(self):
        """(width, height) stretch of the captions: (1, 1) while Uniform scale is on."""
        if self.opts.get("uniform", True) is not False:
            return 1.0, 1.0
        return (float(self.opts.get("scale_x", 1.0) or 1.0), float(self.opts.get("scale_y", 1.0) or 1.0))

    def _show_stretch_rows(self, on):
        """Show / hide Scale Width and Scale Height. The Standard layout (ui_simple) moves them out of the form
        into a section, each slider inside a row with its number box: hide that whole row and its label then."""
        form = getattr(self, "_style_form", None)
        for lbl_, sl_ in ((self._sx_lbl, self.sx_in), (self._sy_lbl, self.sy_in)):
            box = sl_.parentWidget()
            if box is not None and box.objectName() == "sliderRow":
                sl_.setVisible(True)
                box.setVisible(on)
                lbl_.setVisible(on)
                continue
            try:
                if form is not None and form.indexOf(sl_) >= 0:
                    form.setRowVisible(sl_, on)
                    continue
            except Exception:  # Qt < 6.4, or the form is gone
                pass
            sl_.setVisible(on)
            lbl_.setVisible(on)

    def _uniform_toggled(self, on):
        if getattr(self, "_syncing", False):
            return
        if on:  # back to one Size: the text gets its normal shape again
            for k_ in ("uniform", "scale_x", "scale_y"):
                self.opts.pop(k_, None)
        else:
            self.opts["uniform"] = False
            self.opts.setdefault("scale_x", 1.0)
            self.opts.setdefault("scale_y", 1.0)
        self._syncing = True
        self.sx_in.setValue(int(round(float(self.opts.get("scale_x", 1.0)) * 100)))
        self.sy_in.setValue(int(round(float(self.opts.get("scale_y", 1.0)) * 100)))
        self._syncing = False
        self._show_stretch_rows(not on)
        if hasattr(self, "view"):
            self.view.cap_uniform = bool(on)
            self.view.cap_stretch = self._cap_stretch()
        self.settings["opts"] = self.opts
        save_settings(self.settings)
        self.autosave()
        self.update_preview()

    def _caption_stretched(self, kx, ky):
        """A caption corner dragged on the video with Uniform scale off: width and height apart."""
        kx = max(0.3, min(3.0, round(float(kx), 3)))
        ky = max(0.3, min(3.0, round(float(ky), 3)))
        self.opts["uniform"] = False
        self.opts["scale_x"], self.opts["scale_y"] = kx, ky
        self.view.cap_stretch = (kx, ky)
        self.view.st = self.style()
        self.view.update()
        if hasattr(self, "sx_in"):
            self._syncing = True
            self.sx_in.setValue(int(round(kx * 100)))
            self.sy_in.setValue(int(round(ky * 100)))
            self._syncing = False

    def _caption_move_done(self):
        self.settings["opts"] = self.opts
        save_settings(self.settings)
        self.autosave()

    def _on_spec_selected(self, fx_id):
        """Select a spatial effect clicked in the Player without moving or selecting underlying clips."""
        items = self.fx_items() if hasattr(self, "fx_items") else []
        target = next((e for e in items if str(e.get("id") or "") == str(fx_id)), None)
        if target is None:
            return
        self.view.sel_fx_id = str(fx_id)
        self.view.sel_layer = -1
        self.csel = ("", -1)
        if hasattr(self, "tl"):
            self.tl.isel = ("fx", target)
            self.tl.csel = ("", -1)
            self.tl.update()
        if hasattr(self, "_fx_det_sync"):
            self._fx_det_sync(fx_id)
        self.view.update()

    def _on_spec_edited(self, fx_id, params_dict, finished):
        """Apply live mouse move/resize changes for an Audio Spectrum effect with undo & autosave."""
        items = self.fx_items() if hasattr(self, "fx_items") else []
        target = next((e for e in items if str(e.get("id") or "") == str(fx_id)), None)
        if target is None:
            return
        if not finished and not getattr(self, "_spec_undo_pushed", False):
            self.push_undo()
            self._spec_undo_pushed = True
        par = target.setdefault("params", {})
        for k in ("pos_x", "pos_y", "width", "height"):
            if k in params_dict:
                par[k] = float(params_dict[k])
        self.view.fx_items = items
        self.view.update()
        if finished:
            self._spec_undo_pushed = False
            if hasattr(self, "_fx_det_sync"):
                self._fx_det_sync(fx_id)
            if hasattr(self, "autosave_soon"):
                self.autosave_soon()
            elif hasattr(self, "autosave"):
                self.autosave()

    def fx_add_to_clip(self, fid: str, clip_kind: str, clip_idx: int):
        """Attach a clip-level effect directly to a specific V1 or V2/V3/V4 clip (moves/trims with clip)."""
        import uuid
        from . import fx as FX
        lst = self.clips if clip_kind == "v" else self.aclips
        if not (0 <= clip_idx < len(lst)):
            return
        clip = lst[clip_idx]
        if fid == "__none__":  # the "None" card dropped on a clip: that clip has no effects any more
            if not clip.get("fx"):
                return
            self.push_undo()
            clip["fx"] = []
            self.__dict__.get("_vt_fx", {}).pop(id(clip), None)
            self.view._clip_fx_cache = (None, None)
            self.view.vlayers = self._vt_layers(self._t)
            self.view.update()
            self.tl.update()
            if hasattr(self, "autosave_soon"):
                self.autosave_soon()
            self.status.setText("✔ No effect on this clip")
            return
        cfid = FX.resolve_id(fid)
        if cfid not in FX.OPS.RENDERERS and FX.has_draw({"fx": cfid}):
            return self.fx_add(fid)
        meta = FX.get_meta(cfid) or FX.FX_DEFS[0]
        self.push_undo()
        entry = FX.normalize_item({
            "id": uuid.uuid4().hex[:8],
            "fx": cfid,
            "start": 0.0,
            "dur": 1e9,
            "amt": meta["default_amt"],
            "enabled": True,
            "params": FX.default_params(cfid),
            "scope": "clip",
        })
        clip.setdefault("fx", []).append(entry)
        self.__dict__.get("_vt_fx", {}).pop(id(clip), None)
        self.view._clip_fx_cache = (None, None)
        self.view.vlayers = self._vt_layers(self._t)
        self.view.update()
        self.tl.update()
        if hasattr(self, "autosave_soon"):
            self.autosave_soon()
        if hasattr(self, "status"):
            self.status.setText(f"✔ Clip Effect added: {FX.NAMES.get(cfid, cfid)}")

    def _upper_changed(self, state):
        state = Qt.CheckState(state)
        self.set_opt("upper", None if state == Qt.PartiallyChecked else state == Qt.Checked)

    def _sync_style_panel(self):
        self._syncing = True
        t = templates.get(self.tpl_id)
        self.tpl_lbl.setText(t["name"])
        self.fav_btn.setText("★" if self.tpl_id in self.favorites() else "☆")
        self.size_in.setValue(int(self.opts.get("scale", 1.0) * 100))
        if hasattr(self, "view"):
            self.view.cap_scale = float(self.opts.get("scale", 1.0) or 1.0)
        if hasattr(self, "uni_in"):
            uni = self.opts.get("uniform", True) is not False
            self.uni_in.setChecked(uni)
            self.sx_in.setValue(int(round(float(self.opts.get("scale_x", 1.0) or 1.0) * 100)))
            self.sy_in.setValue(int(round(float(self.opts.get("scale_y", 1.0) or 1.0) * 100)))
            self._show_stretch_rows(not uni)
            if hasattr(self, "view"):
                self.view.cap_uniform = uni
                self.view.cap_stretch = self._cap_stretch()
        self.pos_in.setCurrentIndex(max(0, self.pos_in.findData(
            "custom" if "cx" in self.opts else self.opts.get("pos"))))
        self.align_in.setCurrentIndex(max(0, self.align_in.findData(self.opts.get("halign", "center"))))
        self.off_in.setValue(int(self.opts.get("y_off", 0) * 100))
        up = self.opts.get("upper")
        self.upper_in.setCheckState(Qt.PartiallyChecked if up is None else (Qt.Checked if up else Qt.Unchecked))
        st = self.style()
        for b, k in ((self.col_btn, "color"), (self.hi_btn, "hi")):
            b.setText(st[k])
            b.setStyleSheet("background:%s; color:%s;" % (st[k], "#000" if QColor(st[k]).lightness() > 128
                                                          else "#fff"))
        self.urfont_in.setCurrentText(self.opts.get("font_ar", DEFAULT_UR))
        self.hifont_in.setCurrentText(self.opts.get("font_hi", "Baloo 2"))
        self.urboost_in.setValue(int(self.opts.get("ar_boost", 1.0) * 100))
        if hasattr(self, "cap_style_quick"):
            self.cap_style_quick.blockSignals(True)
            self.cap_style_quick.setCurrentIndex(max(0, self.cap_style_quick.findData(self.tpl_id)))
            self.cap_style_quick.blockSignals(False)
        if hasattr(self, "cap_font_in"):
            self.cap_font_in.setCurrentIndex(max(0, self.cap_font_in.findData(st.get("font"))))
            self.bold_in.setChecked(bool(st.get("bold", True)))
            self.italic_in.setChecked(bool(st.get("italic", False)))
            self.hi_anim_in.setCurrentIndex(max(0, self.hi_anim_in.findData(st.get("hi_anim", "instant"))))
            self.word_in_in.blockSignals(True)
            self.word_in_in.setCurrentIndex(max(0, self.word_in_in.findData(st.get("word_in") or "none")))
            self.word_in_in.blockSignals(False)
            self.hi_scale_in.setValue(int(round(float(st.get("hi_scale", 1.0)) * 100)))
            self.ls_in.setValue(int(round(float(st.get("letter_spacing", 0.0)) * 10)))
            self.ws_in.setValue(int(round(float(st.get("word_spacing", 1.0)) * 100)))
            self.lns_in.setValue(int(round(float(st.get("line_spacing", 0.08)) * 100)))
            self.max_wpl_in.setValue(int(st.get("max_words_line", 0) or 0))
            self.max_lines_in.setValue(int(st.get("max_lines", 0) or 0))
            self.cap_w_in.setValue(int(round(float(st.get("cap_width", 0.88)) * 100)))
            self.em_pos_in.setCurrentIndex(max(0, self.em_pos_in.findData(st.get("emoji_pos", "after"))))
            self.em_size_in.setValue(int(round(float(st.get("emoji_size", 1.0)) * 100)))
            self.em_ent_in.setCurrentIndex(max(0, self.em_ent_in.findData(st.get("emoji_anim", "pop"))))
            self.em_ext_in.setCurrentIndex(max(0, self.em_ext_in.findData(st.get("emoji_exit", "fade"))))
            self.em_loop_in.setCurrentIndex(max(0, self.em_loop_in.findData(st.get("emoji_loop", "none"))))
        self._syncing = False

    def pick_color(self, k):
        c = QColorDialog.getColor(QColor(self.style()[k]), self)
        if c.isValid():
            self.set_opt(k, c.name().upper())
            self._sync_style_panel()

    def reset_style(self):
        for k in (
            "scale", "uniform", "scale_x", "scale_y", "pos", "y_off", "upper", "color", "hi", "ar_boost", "cx", "cy",
            "halign", "font", "bold", "italic", "hi_anim", "hi_scale", "word_highlight",
            "letter_spacing", "word_spacing", "line_spacing", "max_words_line", "max_lines", "cap_width",
            "emoji_pos", "emoji_size", "emoji_anim", "emoji_exit", "emoji_loop",
        ):
            self.opts.pop(k, None)
        self.opts.pop("word_in", None)  # Word Entrance (Style panel)
        self.settings["opts"] = self.opts
        save_settings(self.settings)
        self._sync_style_panel()
        self.update_preview()

    # ------------------------------------------------------------------ media
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if urls:
            p = urls[0]
            if p.lower().endswith(".srt"):
                self._load_srt(p)
            elif p.lower().endswith(".acsproj"):
                self._load_project(p)
            else:
                self.to_bin(urls)

    def import_media(self, to_edit=False):
        """Import: the files go into Media first (CapCut-like), from there onto the timeline.
        to_edit: straight onto the edit (the home page's "Auto captions")."""
        ps, _ = QFileDialog.getOpenFileNames(self, tr("import"), self.settings.get("last_dir", ""), MEDIA_FILTER)
        if not ps:
            return
        if to_edit:
            self.add_media(ps, "auto", None)
        else:
            self.to_bin(ps)

    def to_bin(self, paths):
        bad = [(p, "gone", "") for p in paths if p and not os.path.isfile(p)]
        paths = [p for p in paths if p and os.path.isfile(p)]
        if paths:
            media.probe_many(paths)
        for p in list(paths):
            if os.path.splitext(p)[1].lower() in (".srt", ".acsproj"):
                continue
            code, detail = media.unreadable_reason(p)
            if code:  # a damaged / empty / unreadable file: say so, and keep it out of Media
                bad.append((p, code, detail))
                paths.remove(p)
        self._report_unreadable(bad)
        if not paths:
            return
        self.settings["last_dir"] = os.path.dirname(paths[0])
        save_settings(self.settings)
        self._tab("media")
        it = None
        for p in paths:
            it = self._bin_add(p) or it
        if it is not None:
            self.bin.setCurrentItem(it)
        self.status.setText("✔ " + tr("in_media"))

    def load_media(self, path, keep_caps=False):
        """A new edit made of this one file."""
        info = media.probe(path)
        if info["duration"] <= 0 and not info["has_audio"]:
            code, detail = media.unreadable_reason(path, info)
            self._report_unreadable([(path, code or "nosound", detail)])
            return
        self.settings["last_dir"] = os.path.dirname(path)
        save_settings(self.settings)
        self._bin_add(path)
        if not keep_caps:
            self.caps, self.raw_words = [], []
            self.undo_stack.clear()
        if info.get("has_video"):
            self.clips = [Q.make_clip(path, info)]
            self.aclips = []
        else:
            self.clips = []
            self.aclips = [Q.make_aclip(path, info, 0.0)]
        self.csel = ("", -1)
        self.tl.csel = ("", -1)
        self._t = 0.0
        self._seq_changed()
        # the whole video in view, like other editors (a 3-hour file opened at 80 px/s showed only 12 seconds)
        QTimer.singleShot(0, self.zoom_fit)
        self._tab("captions")
        self.side.setCurrentRow(0)

    def new_project(self):
        self.flush_save()
        self.create_project("")

    def add_media(self, paths, row="auto", t=None):
        """Files onto the edit. row "v" = main track at the clip boundary nearest t, "end" = end of the main track,
        "a" = extra audio track at t, "auto" = video files to the end of the main track, audio files under the
        video at the playhead (or a new edit when nothing is open yet)."""
        bad = [(p, "gone", "") for p in paths if p and not os.path.isfile(p)]
        paths = [p for p in paths if p and os.path.isfile(p)]
        if not paths:
            self._report_unreadable(bad)
            return
        media.probe_many(paths)  # fills the probe cache in parallel; the loop below then reads it instantly
        if not self.clips and not self.aclips and row in ("auto", "v", "end"):
            first_v = next((p for p in paths if not Q.is_image(p) and media.probe(p).get("has_video")), None)
            if first_v is not None:
                self.load_media(first_v)
                paths = [p for p in paths if p != first_v]
                if not paths:
                    return
        self.push_undo()
        if isinstance(row, str) and row.startswith("n") and row[1:].isdigit():
            ins_k = int(row[1:])
            if hasattr(self, "tl"):
                self.tl._new_track_at(ins_k)
            row = "o%d" % ins_k
        old = [dict(c) for c in self.clips]
        added = 0
        has_v1_video = any(c["info"].get("has_video") for c in self.clips)
        ext_end = max((a["start"] + Q.dur(a) for a in self.aclips if not a.get("vt") and not a.get("sfx")), default=0.0)
        sfx_end = max((a["start"] + Q.dur(a) for a in self.aclips if a.get("sfx")), default=0.0)
        cur_a = ext_end if (t is None and row == "auto" and not has_v1_video) else (
            0.0 if (not self.clips and not self.aclips and t is None) else (self.cur_t() if t is None else t)
        )
        cur_s = sfx_end if (t is None and not has_v1_video) else (
            0.0 if (not self.clips and not self.aclips and t is None) else (self.cur_t() if t is None else t)
        )
        cur_o = 0.0 if (not self.clips and not self.aclips and t is None) else (self.cur_t() if t is None else t)
        for p in paths:
            info = media.probe(p)
            if info["duration"] <= 0 or not (info.get("has_audio") or info.get("has_video")):
                bad.append((p,) + (media.unreadable_reason(p, info) if p else ("nosound", "")))
                continue
            self._bin_add(p)
            if info.get("has_video") and not info.get("image") and (info.get("height") or 0) > 720:
                try:
                    from .media_proxy import PROXY_ENGINE
                    PROXY_ENGINE.request_proxy(p)
                except Exception:
                    pass
            kind = row
            if info.get("image") and kind not in ("v", "end", "a", "s") and not kind.startswith("o"):
                kind = "o%d" % (len(Q.vtracks(self.aclips)) + 1)  # a picture goes on a video track unless dropped on V1/A1/SFX
            elif not info.get("has_video") and kind in ("auto", "c", "i", ""):
                kind = "a"  # default audio-only drop when no explicit track was targeted
            elif kind == "auto":
                kind = "end"
            if kind.startswith("o"):
                ac = Q.make_aclip(p, info, cur_o, vt=int(kind[1:]))
                self.aclips.append(ac)
                cur_o += Q.dur(ac)
            elif kind == "s":
                a = Q.make_aclip(p, info, cur_s)
                a["sfx"] = True
                self.aclips.append(a)
                cur_s += Q.dur(a)
            elif kind == "a":
                ac = Q.make_aclip(p, info, cur_a)
                self.aclips.append(ac)
                cur_a += Q.dur(ac)
            else:
                k = len(self.clips)
                if kind == "v" and t is not None:
                    sts = Q.starts(self.clips)
                    for n, c in enumerate(self.clips):
                        if t < sts[n] + Q.dur(c) / 2:
                            k = n
                            break
                self.clips.insert(k, Q.make_clip(p, info))
            added += 1
        self._report_unreadable([b if b[1] else (b[0], "nolen", "") for b in bad])
        if not added:
            self.undo_stack.pop()
            return
        self.caps = Q.remap_captions(old, self.clips, self.caps)
        self._seq_changed()
        self.status.setText("✔ " + tr("added_to_timeline"))

    # ------------------------------------------------------------------ the edit
    def _seq_changed(self, keep_player=False, skip_caps=False, defer_media=False):
        """After any change of the clips: program info, timeline, preview, waveforms, thumbnails."""
        Q.tidy(self.clips, self.aclips, False)  # gaps merged, none at the end (they never move a clip here)
        bp = self._brain_panel() if hasattr(self, "_brain_panel") else None
        if bp is not None:
            bp.clips_changed()  # notices the same edit made clip after clip
        if getattr(self, "ov", None) and self.ov.get("active_doc_tpl"):
            try:
                from .documentary_templates import sync_documentary_template_duration
                sync_documentary_template_duration(self)
            except Exception:
                pass
        if hasattr(self, "_refresh_project_details"):
            self._refresh_project_details()
        self._apply_linkage()
        if hasattr(self, "tl"):
            self.view.fx_items = self.fx_items()
            self.tl.set_items(self.view.fx_items, self.ov.get("layers"))
            if hasattr(self, "fx_list") and self.fx_list.count() != len(self.tl.fx):
                self.fx_refresh()
        if not self.clips and not self.aclips:
            self.media_path, self.info = None, None
            self._t = 0.0
            self.view.has_media = False
            self.view.frame = None
            self.view.vlayers = []
            self.caps_changed()
            self._clip_tools_state()
            self._update_tl_status()
            self._sync_gen_btn()
            return
        base = next((c for c in self.clips if c["info"].get("has_video")), None)
        if base is None:
            base = next((a for a in self.aclips if a.get("vt") and a["info"].get("has_video")), None)
        tot = self.duration()
        reals = Q.real(self.clips + [a for a in self.aclips if a.get("vt")]) or self.clips or self.aclips
        self.media_path = reals[0]["src"] or None
        self._sync_gen_btn()
        bw, bh = Q.tf_size(base, base["info"]["width"], base["info"]["height"]) if base else (0, 0)
        self.info = {"duration": tot, "has_video": base is not None, "has_audio": True,
                     "width": bw, "height": bh,
                     "fps": (base["info"].get("fps") or 30) if base else 30}
        self.tl.fps = float(self.info["fps"] or 30)
        self.view.has_media = True
        names = [os.path.basename(c["src"]) for c in reals if c["src"]] or [tr("app")]
        more = len(set(names)) - 1
        self.title.setText(names[0] + ("  +%d" % more if more else ""))
        self._ratio_changed()
        n_clips = len(Q.real(self.clips)) + len(self.aclips)
        self.media_info.setText("%d %s · %s%s" % (n_clips, tr("clips"), fmt_time(tot),
                                                  ("  ·  %dx%d" % (self.info["width"], self.info["height"]))
                                                  if base else ""))
        Q.compact_tracks(self.aclips)

        def _schedule_media_previews():
            for c in self.clips + self.aclips:
                if not c["info"].get("image") and c["src"]:
                    self._load_wave(c["src"])
            for c in self.clips + [a for a in self.aclips if a.get("vt")]:
                self._load_thumb(c)
                if not c["info"].get("image") and c["src"]:
                    from .media_proxy import PROXY_ENGINE
                    PROXY_ENGINE.request_proxy(c["src"], c.get("info"))
            self._bin_marks()

        if defer_media:
            QTimer.singleShot(50, _schedule_media_previews)
        else:
            _schedule_media_previews()
        self._t = min(self._t, max(0.0, tot - 0.01))
        if not skip_caps:
            self.caps_changed()
        if not keep_player:
            if defer_media:
                QTimer.singleShot(0, lambda t=self._t: self.seek(t))
            else:
                self.seek(self._t)
        else:
            self._apply_volume()
        self._clip_tools_state()
        self._update_tl_status()
        self._kf_graph_follow(reset=True)
        if hasattr(self, "zoom"):
            self._zoom_sync(self.tl.pps)

    def _apply_linkage(self):
        """Linkage: layers, texts and stickers sitting on a main-track clip move / ripple with that clip after any
        change of the main track (found by the picture they started on, like the captions)."""
        prev, ids = getattr(self, "_link_prev", None), getattr(self, "_link_ids", set())
        cur = Q.main_shape(self.clips)
        self._link_prev = cur
        self._link_ids = {a.get("id") for a in self.aclips if a.get("vt")}
        if getattr(self, "_no_link", False) or not getattr(self, "linkage", True) or prev is None or prev == cur:
            return
        for a in self.aclips:
            if not a.get("vt") or a.get("id") not in ids:  # only layers that were already there
                continue
            nt = Q.remap_time(prev, self.clips, a["start"])
            if nt is not None and abs(nt - a["start"]) > 1e-4:
                a["start"] = round(max(0.0, nt), 4)
        for l in (self.ov or {}).get("layers", []):
            nt = Q.remap_time(prev, self.clips, l["s"])
            if nt is not None and abs(nt - l["s"]) > 1e-4:
                d = nt - l["s"]
                l["s"], l["e"] = round(max(0.0, l["s"] + d), 3), round(max(0.1, l["e"] + d), 3)

    def _load_wave(self, src):
        self._wave_jobs = getattr(self, "_wave_jobs", {})
        if src in self.tl.waves or src in self._wave_jobs:
            return
        from .playback_optimizer import PLAYBACK_OPT
        from .task_scheduler import P_AUDIO, SCHEDULER
        cached = PLAYBACK_OPT.waveform_cache.get(src)
        if cached is not None:
            self.tl.waves[src] = (cached, 50)
            self.tl.update()
            return
        br = Bridge(self)

        def done(w, src=src):
            PLAYBACK_OPT.waveform_cache.put(src, w)
            self.tl.waves[src] = (w, 50)
            self.tl.update()
        br.done.connect(done)
        self._wave_jobs[src] = br
        SCHEDULER.submit(
            f"Wave: {os.path.basename(src)}",
            lambda cancel, s=src: None if cancel.is_set() else media.waveform(s),
            priority=P_AUDIO, subsystem="audio", dedupe_key=f"wave:{src}", est_mb=24.0,
            on_done=lambda res, b=br: res is not None and b.done.emit(res),
        )

    def _load_thumb(self, c):
        key = (c["src"], round(c["in"], 1))
        if key in self.tl.thumbs or not c["info"].get("has_video"):
            return
        from .effects_cache import FX_CACHE
        from .task_scheduler import P_THUMBNAIL, SCHEDULER
        cached_im = FX_CACHE.thumb_cache.get(key)
        if cached_im is not None:
            self.tl.thumbs[key] = cached_im
            self.tl.update()
            return
        self.tl.thumbs[key] = None
        br = Bridge(self)

        def job(cancel, src=c["src"], t=c["in"], still=bool(c["info"].get("image"))):
            if cancel.is_set():
                return b""
            from .paths import tool
            r = media.run([tool("ffmpeg"), "-v", "error"] + ([] if still else ["-ss", "%.2f" % (t + 0.05)]) +
                          ["-i", src, "-frames:v", "1",
                           "-vf", "scale=-2:96", "-f", "image2pipe", "-c:v", "png", "-"])
            return r.stdout

        def done(data, key=key):
            if not data:
                return
            img = QImage()
            img.loadFromData(data)
            if not img.isNull():
                FX_CACHE.thumb_cache.put(key, img)
                self.tl.thumbs[key] = img
                self.tl.update()
        br.done.connect(done)
        self._thumb_jobs = getattr(self, "_thumb_jobs", [])
        self._thumb_jobs.append(br)
        SCHEDULER.submit(
            f"Thumb: {os.path.basename(c['src'])}",
            job, priority=P_THUMBNAIL, subsystem="thumbs", dedupe_key=f"thumb:{key}", est_mb=12.0,
            on_done=lambda res, b=br: res and b.done.emit(res),
        )

    def _trim_view_caches(self, keep=0.3):
        """Memory guardian: shrink the timeline filmstrip/thumbnail/waveform caches and preview caches."""
        tl = getattr(self, "tl", None)
        if tl is not None:
            for od in (getattr(tl, "strip", None),):
                if od is not None:
                    n = int(len(od) * keep)
                    while len(od) > n:
                        od.popitem(last=False)
            for d in (getattr(tl, "thumbs", None), getattr(tl, "_wave_cache", None)):
                if isinstance(d, dict) and d:
                    n = int(len(d) * keep)
                    for k in list(d.keys())[:len(d) - n]:
                        d.pop(k, None)
            tl.update()
        v = getattr(self, "view", None)
        if v is not None and isinstance(getattr(v, "_fx_cache", None), dict):
            n = int(len(v._fx_cache) * keep)
            for k in list(v._fx_cache.keys())[:len(v._fx_cache) - n]:
                v._fx_cache.pop(k, None)
        if keep <= 0.2 and isinstance(getattr(self, "_thumb_cache", None), dict):
            self._thumb_cache.clear()

    def _want_strip(self, src, t, key):
        """A filmstrip frame the timeline wants: loaded in the background, a few at a time, skipped if it has
        scrolled off screen before its turn (a 3-hour clip never makes thousands of frames)."""
        pend = self.__dict__.setdefault("_strip_pending", set())
        if key in pend or len(pend) >= 12:
            return
        from .task_scheduler import P_THUMBNAIL, SCHEDULER
        pend.add(key)
        br = Bridge(self)
        self.__dict__.setdefault("_strip_bridges", {})[key] = br

        def job(cancel, src=src, t=t, key=key):
            if cancel.is_set() or key not in self.tl._strip_seen:
                return "stale"
            from .paths import tool
            r = media.run([tool("ffmpeg"), "-v", "error", "-ss", "%.2f" % (t + 0.05), "-i", src, "-frames:v", "1",
                           "-vf", "scale=-2:72", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "6", "-"])
            return r.stdout or None

        def done(data, key=key):
            pend.discard(key)
            self._strip_bridges.pop(key, None)
            if data == "stale":  # scrolled away before its turn: asked again when it is back on screen
                return
            if not data:  # this frame cannot be read: keep the first frame there, never ask again
                self.tl.strip_fail.add(key)
            else:
                img = QImage()
                img.loadFromData(data)
                if not img.isNull():
                    self.tl.strip[key] = img
                    from .resource_budget import BUDGET as _B
                    while len(self.tl.strip) > max(120, min(600, _B.thumb_items * 2)):
                        self.tl.strip.popitem(last=False)
            self.tl.update()  # the next paint asks again for what is still missing on screen
        br.done.connect(done)
        if self.tl.want_strip is None:
            return
        tid = SCHEDULER.submit("Filmstrip", job, priority=P_THUMBNAIL, subsystem="thumbs",
                               dedupe_key="strip:%s:%.2f" % key, est_mb=4.0,
                               on_done=lambda res, b=br: b.done.emit(res),
                               on_error=lambda *_a, b=br: b.done.emit(None))
        if not tid:
            pend.discard(key)
            self._strip_bridges.pop(key, None)

    def _clip_selected(self, kind, i):
        self.csel = (kind, i)
        if i >= 0 and hasattr(self, "view"):
            self.view.sel_fx_id = None
            self.view.drag_state = "CLIP_SELECTED"
        if i >= 0 and hasattr(self, "tl"):
            self.tl.isel = None
        self._kf_graph_follow()
        self.focus_kind = "clip" if i >= 0 else "cap"
        self._clip_tools_state()
        self._update_tl_status()
        if self.clips or self.aclips:  # the handles follow the selection
            self.view.vlayers = self._vt_layers(self._t)
            self.view.update()
        if hasattr(self, "_broll_update_selection_ui"):
            self._broll_update_selection_ui()
        if i >= 0 and hasattr(self, "details_tabs"):
            self._clip_tab_sync()
            self.details_tabs.setCurrentIndex(2)
            c_sel = self._sel_clip()
            nm = os.path.basename(c_sel["src"]) if c_sel and c_sel.get("src") else ""
            ctx_k = "audio" if (kind == "a" and c_sel and not c_sel.get("vt")) else "video"
            self._set_details_context(ctx_k, nm)
        elif i < 0:
            self.sel = -1
            self.cur_layer = None
            self._clip_tab_sync()
            self._set_details_context("project")

    def _sel_clip(self):
        kind, i = self.csel
        if kind == "v" and 0 <= i < len(self.clips):
            return self.clips[i]
        if kind == "a" and 0 <= i < len(self.aclips):
            return self.aclips[i]
        return None

    def _clip_tools_state(self):
        self._clip_tab_sync()
        self._sync_playhead_trim_btns()
        if not hasattr(self, "vol_sl"):
            return
        c = self._sel_clip()
        self.vol_sl.blockSignals(True)
        self.vol_sl.setEnabled(c is not None)
        self.mute_btn.setEnabled(c is not None)
        v = int(round((c["vol"] if c else 1.0) * 100))
        self.vol_sl.setValue(v)
        self.vol_lbl.setText(self._fmt_db(v))
        self.mute_btn.setText("🔈" if c and c["vol"] == 0 else "🔇")
        self.vol_sl.blockSignals(False)

    def _vol_changed(self, v):
        c = self._sel_clip()
        if c is None:
            return
        c["vol"] = v / 100.0
        self.vol_lbl.setText(self._fmt_db(v))
        self.tl.update()
        self._apply_volume()

    def toggle_mute(self):
        c = self._sel_clip()
        if c is None:
            return
        self.push_undo()
        if c["vol"] == 0:
            c["vol"] = c.pop("vol_before", 1.0)
        else:
            c["vol_before"] = c["vol"]
            c["vol"] = 0.0
        self._clip_tools_state()
        self._seq_changed(keep_player=True)

    def _clips_about(self):
        self.push_undo()
        self._old_clips = [dict(c) for c in self.clips]
        self._old_aclips = [dict(a) for a in self.aclips]

    def _clips_edited(self):
        Q.tidy(self.clips, self.aclips, self.tl.snap)
        old = getattr(self, "_old_clips", None)
        old_a = getattr(self, "_old_aclips", None)
        mv = getattr(self.tl, "last_move", None)
        if old is not None:
            kept = []
            if mv:  # a part went up onto a video track: its captions go with it (same words, new time)
                f0, f1, sh = mv["from"], mv["from"] + mv["dur"], mv["to"] - mv["from"]
                kept = [copy.deepcopy(c) for c in self.caps if f0 <= (c["s"] + c["e"]) / 2 < f1]
                for c in kept:
                    C.retime(c, c["s"] + sh, c["e"] + sh)
            self.caps = Q.remap_captions(old, self.clips, self.caps)
            if kept:  # the main track's own captions stay; the moved part's fill the gaps (never two at once)
                kept = [k for k in kept if not any(k["s"] < c["e"] - 0.05 and c["s"] < k["e"] - 0.05 for c in self.caps)]
                self.caps = sorted(self.caps + kept, key=lambda c: c["s"])
            self.tl.last_move = None
        if old_a is not None and (self.caps or self.raw_words):
            old_map = {
                a.get("id"): a for a in old_a
                if a.get("id") and not a.get("vt") and not a.get("sfx") and (a.get("info") or {}).get("has_audio")
            }
            removed = []
            for na in self.aclips:
                oa = old_map.get(na.get("id"))
                if oa is None or Q.dur(na) >= Q.dur(oa) - 0.05:
                    continue
                if abs(float(na.get("in", 0.0)) - float(oa.get("in", 0.0))) <= 0.02 and abs(float(na.get("out", 0.0)) - float(oa.get("out", 0.0))) <= 0.02:
                    continue
                os_, oe_ = float(oa.get("start", 0.0)), float(oa.get("start", 0.0)) + Q.dur(oa)
                ns_, ne_ = float(na.get("start", 0.0)), float(na.get("start", 0.0)) + Q.dur(na)
                if ns_ > os_ + 0.02:
                    removed.append((os_, min(oe_, ns_)))
                if ne_ < oe_ - 0.02:
                    removed.append((max(os_, ne_), oe_))
            if removed:
                self._prune_uncovered_caps(removed)
        self._old_clips = None
        self._old_aclips = None
        self.csel = self.tl.csel
        self._seq_changed()

    def split_clip(self):
        sel = [(k, o) for k, o in self.tl.selection() if k in ("v", "a")]
        if sel:  # several marked: each one that the playhead crosses is cut there
            self._split_objs(sel, self.cur_t())
            return
        t = self.cur_t()
        kind, sel_i = self.csel
        self.push_undo()
        if kind == "a":
            if 0 <= sel_i < len(self.aclips):
                k = Q.split_audio_at(self.aclips, sel_i, t)
            else:
                k = Q.split_audio(self.aclips, t)
            if k < 0 and self.clips:  # the picked clip is not under the playhead: cut the main track there
                k = Q.split(self.clips, t)
                kind = "v"
        elif not self.clips and self.aclips:
            k = Q.split_audio(self.aclips, t)
            kind = "a"
        else:
            k = Q.split(self.clips, t)
            kind = "v"
        if k < 0:
            self.undo_stack.pop()
            return
        self.csel = self.tl.csel = (kind, k)
        self.focus_kind = "clip"
        self._seq_changed(keep_player=True)

    def _split_objs(self, objs, t):
        """Cut the given clips ("v" / "a" / "c", obj) at t; False when none of them is under t."""
        self.push_undo()
        done = 0
        ids = {id(o) for _, o in objs}
        i, _ = Q.locate(self.clips, t)
        if 0 <= i < len(self.clips) and id(self.clips[i]) in ids and Q.split(self.clips, t) >= 0:
            done += 1
        for j in range(len(self.aclips) - 1, -1, -1):
            if id(self.aclips[j]) in ids and Q.split_audio_at(self.aclips, j, t) >= 0:
                done += 1
        for j in range(len(self.caps) - 1, -1, -1):
            if id(self.caps[j]) in ids and self.caps[j]["s"] + 0.05 < t < self.caps[j]["e"] - 0.05:
                done += bool(C.split_at(self.caps, j, t))
        if not done:
            self.undo_stack.pop()
            return False
        self.tl.msel = set()
        self._seq_changed(keep_player=True)
        return True

    def split_all_tracks(self):
        """Ctrl+Shift+B: every clip on an unlocked track that the playhead crosses is cut there."""
        t = self.cur_t()
        objs = []
        if not self._tflag("main", "lock"):
            objs += [("v", c) for c in self.clips if not Q.is_blank(c)]
        objs += [("a", a) for a in self.aclips if not self._tflag(Q.track_key(a), "lock")]
        if not self._tflag("cap", "lock"):
            objs += [("c", c) for c in self.caps]
        if self._split_objs(objs, t):
            self.status.setText("✔ " + tr("split_all"))

    def _blade_split(self, kind, i, t):
        """Blade mode: the clicked clip is cut at the clicked frame (the playhead stays)."""
        lst = {"v": self.clips, "a": self.aclips, "c": self.caps}.get(kind) or []
        if 0 <= i < len(lst):
            self._split_objs([(kind, lst[i])], t)

    # ------------------------------------------------------------------ In / Out points
    def set_in(self):
        t = self.tl.frame_t(self.cur_t())
        self.tl.in_t = t
        if self.tl.out_t is not None and self.tl.out_t <= t + 0.04:
            self.tl.out_t = None
        self._inout_changed()

    def set_out(self):
        t = self.tl.frame_t(self.cur_t())
        if t <= 0.04:
            return
        self.tl.out_t = t
        if self.tl.in_t is not None and self.tl.in_t >= t - 0.04:
            self.tl.in_t = None
        self._inout_changed()

    def clear_inout(self):
        self.tl.in_t = self.tl.out_t = None
        self._inout_changed()

    def inout(self):
        """(a, b) of the In / Out range, or None."""
        a, b = self.tl.in_t, self.tl.out_t
        if a is None and b is None:
            return None
        a = a or 0.0
        b = b if b is not None else self.duration()
        return (a, b) if b - a > 0.04 else None

    def _inout_changed(self):
        self.tl.update()
        r = self.inout()
        self.status.setText(tr("inout_set") % (self.tl.tc(r[0]), self.tl.tc(r[1])) if r else tr("clear_inout"))
        self.autosave()

    # ------------------------------------------------------------------ preview axis
    def _hover_preview(self, t):
        """The player shows the frame under the mouse (t < 0: back to the playhead) - never while playing."""
        if self._playing or (not self.clips and not self.aclips):
            return
        self._hover_want = t
        if not hasattr(self, "_hover_timer"):
            self._hover_timer = QTimer(self)
            self._hover_timer.setSingleShot(True)
            self._hover_timer.setInterval(30)
            self._hover_timer.timeout.connect(self._hover_apply)
        if not self._hover_timer.isActive():
            self._hover_timer.start()

    def _hover_apply(self):
        t = getattr(self, "_hover_want", -1.0)
        if self._playing or (not self.clips and not self.aclips):
            return
        if t is None or t < 0:
            self._on_tick(self._t)
            self._seek_apply()
            return
        self.view.t = t
        if self._past_main(t):
            self._gap_enter(t)
        else:
            i, st = Q.locate(self.clips, t)
            if 0 <= i < len(self.clips) and Q.is_dark(self.clips[i]):
                self._gap_enter(t)
            elif 0 <= i < len(self.clips):
                self.view.adj_clip = self.clips[i]
                self.view.adj_src_t = st
                self._go(i, st, False)
        self._sync_vtracks(t)
        self.view.update()

    @staticmethod
    def _drop_caps_in_ranges(ranges, caps):
        if not ranges:
            return list(caps)
        return [c for c in caps if not any(min(c["e"], re) - max(c["s"], rs) > 0.05 for rs, re in ranges)]

    def _active_speech_spans(self):
        spans = []
        acc = 0.0
        main_ok = self._tvol("main") > 0.0
        for c in self.clips:
            d = Q.dur(c)
            if main_ok and not Q.is_blank(c) and not c.get("off") and (c.get("info") or {}).get("has_audio"):
                spans.append((acc, acc + d))
            acc += d
        for a in self.aclips:
            if a.get("sfx") or a.get("off") or not (a.get("info") or {}).get("has_audio"):
                continue
            if self._tvol(Q.track_key(a)) > 0.0:
                s = float(a.get("start", 0.0))
                spans.append((s, s + Q.dur(a)))
        return spans

    def _prune_uncovered_caps(self, removed):
        if not removed:
            return
        covered = self._active_speech_spans()
        def _keep(item):
            s, e = float(item.get("s", 0.0)), float(item.get("e", 0.0))
            if not any(min(e, re) - max(s, rs) > 0.05 for rs, re in removed):
                return True
            mid = 0.5 * (s + e)
            return any(cs - 0.05 <= mid <= ce + 0.05 for cs, ce in covered)
        if self.caps:
            self.caps = [c for c in self.caps if _keep(c)]
        if self.raw_words:
            self.raw_words = [w for w in self.raw_words if _keep(w)]

    def delete_clip(self):
        kind, i = self.csel
        if self._sel_clip() is None:
            return
        if kind == "a":
            a = self.aclips[i]
            tkey = ("v%d" % int(a["vt"])) if a.get("vt") else ("sfx" if a.get("sfx") else "ext")
            if self._track_locked(tkey):
                self.status.setText("🔒 Track is locked")
                return
            self.push_undo()
            del self.aclips[i]
            if a.get("vt"):
                if self.tl.snap:
                    Q.ripple_close_after(self.aclips, int(a["vt"]), a["start"], Q.dur(a))
            elif a["info"].get("has_audio"):
                self.caps = self._drop_caps_in_ranges([(a["start"], a["start"] + Q.dur(a))], self.caps)
        else:
            if self._track_locked("main"):
                self.status.setText("🔒 Track is locked")
                return
            self.push_undo()
            old = [dict(x) for x in self.clips]
            c = old[i]
            sts = Q.starts(old)
            if self.tl.snap:
                del self.clips[i]
            else:  # magnet off: a gap stays where it was (CapCut)
                self.clips[i] = Q.make_blank(Q.dur(self.clips[i]))
            Q.tidy(self.clips, self.aclips, self.tl.snap)
            if not c["info"].get("has_video") and c["info"].get("has_audio"):
                self.caps = self._drop_caps_in_ranges([(sts[i], sts[i] + Q.dur(c))], self.caps)
        self.csel = self.tl.csel = ("", -1)
        self.focus_kind = "cap"
        if not self.clips:
            self.cur_i = -1
            self.player.stop()
            self.player_src = None
            self.view.frame = None
        if not self.clips and not self.aclips:
            self._play_wanted = False
            self.view.has_media = False
        self._seq_changed()

    def synchronized_ripple_delete(self, shift_captions=False):
        """Explicit synchronized ripple delete: shifts linked video & audio tracks together (respecting track locks)."""
        kind, i = self.csel
        c = self._sel_clip()
        if c is None:
            return
        if kind == "a":
            tkey = ("v%d" % int(c["vt"])) if c.get("vt") else ("sfx" if c.get("sfx") else "ext")
            if self._track_locked(tkey):
                self.status.setText("🔒 Track is locked")
                return
            cut_s, cut_d = float(c["start"]), Q.dur(c)
            self.push_undo()
            del self.aclips[i]
            if c.get("vt"):
                Q.ripple_close_after(self.aclips, int(c["vt"]), cut_s, cut_d)
        else:
            if self._track_locked("main"):
                self.status.setText("🔒 Track is locked")
                return
            sts = Q.starts(self.clips)
            cut_s, cut_d = sts[i], Q.dur(c)
            self.push_undo()
            del self.clips[i]
            Q.tidy(self.clips, self.aclips, True)
        # Shift unlocked audio clips starting at/after cut_s
        for a in self.aclips:
            ak = ("v%d" % int(a["vt"])) if a.get("vt") else ("sfx" if a.get("sfx") else "ext")
            if not self._track_locked(ak) and not a.get("vt") and a["start"] >= cut_s - 0.01:
                a["start"] = max(0.0, round(a["start"] - cut_d, 4))
        if shift_captions and not self._track_locked("cap"):
            for cap in self.caps:
                if cap["s"] >= cut_s - 0.01:
                    cap["s"] = max(0.0, round(cap["s"] - cut_d, 4))
                    cap["e"] = max(cap["s"] + 0.05, round(cap["e"] - cut_d, 4))
                    for w_ in cap.get("words", []):
                        w_["s"] = max(0.0, round(w_["s"] - cut_d, 4))
                        w_["e"] = max(w_["s"] + 0.01, round(w_["e"] - cut_d, 4))
        self.csel = self.tl.csel = ("", -1)
        self._seq_changed()
        self.status.setText("⇄ Synchronized Ripple Delete")

    def _tl_menu(self, kind, i, t, gpos):
        """Right click on the timeline."""
        m = QMenu(self)
        acts = []

        def add(text, fn, enabled=True):
            a = m.addAction(text)
            a.setEnabled(enabled)
            acts.append((a, fn))

        def at_t(fn):
            def run():
                self.seek(t)
                fn()
            return run

        def clip_common(k, j):
            add("⎘  " + tr("copy") + "\tCtrl+C", lambda: self.copy_clip(k, j))
            add("✂  " + tr("cut_clip") + "\tCtrl+X", lambda: self.cut_clip(k, j))
            add("⧉  " + tr("duplicate") + "\tCtrl+D", self.duplicate_selected)
            add("📋  " + tr("paste") + "\tCtrl+V", at_t(self.paste_clip), self._clipboard is not None)
            m.addSeparator()
            x = self.clips[j] if k == "v" else self.aclips[j]
            add("⚡  Speed / Properties...", lambda: self._focus_clip_prop("speed"))
            if k == "v" and x["info"].get("has_video"):
                add("❄  " + tr("freeze"), at_t(self.freeze_frame))
                add("⟲  " + tr("reverse"), self.reverse_clip)
                add("⛶  Crop...\tCtrl+Shift+C", self.crop_clip)
                add("⇋  Mirror\tCtrl+Shift+F", self.mirror_clip)
                add("↻  Rotate 90°", self.rotate_clip)
            add(("👁  " + tr("activate_clip")) if x.get("off") else ("🚫  " + tr("deactivate_clip")) + "\tV",
                lambda: self.toggle_clip_off(k, j))
            add("⇄  " + tr("replace_clip") + "...", lambda: self.replace_clip(k, j))
            add("📂  " + tr("open_location"), lambda: self.open_location(x["src"]))
            add("⤴  " + tr("export_clip") + "...", lambda: self.export_clip(k, j))
            if x.get("compound"):
                add("⧉  " + tr("open_compound"), lambda: self.open_compound(k, j))
                add("⧉  " + tr("uncompound") + "\tAlt+Shift+G", lambda: self.break_compound(k, j))
            m.addSeparator()
            add("⎘  " + tr("copy_attrs") + "\tCtrl+Alt+C", lambda: self.copy_attrs(k, j))
            add("📋  " + tr("paste_attrs") + "...\tCtrl+Alt+V", self.paste_attrs,
                getattr(self, "_attr_clip", None) is not None)
            add("⚑  " + tr("add_marker") + "\tM", at_t(lambda: self.add_marker(on_clip=True)))
            if x.get("mk"):
                add("✕  " + tr("clear_clip_markers"), lambda: self.clear_clip_markers(k, j))
            if x.get("grp"):
                add("⛓  " + tr("ungroup") + "\tCtrl+Shift+G", self.ungroup_clips)
            add("◇  " + tr("kf_graph") + "\tAlt+K", self.toggle_kf_graph)
            sm = m.addMenu("⚡  " + tr("quick_actions"))
            for key, icon, fn in self.QUICK:
                acts.append((sm.addAction(icon + "  " + tr(key)), getattr(self, fn)))
            if x.get("mcam"):
                am = m.addMenu("🎥  " + tr("switch_angle"))
                for n_, ang in enumerate(x["mcam"]["angles"]):
                    a_ = am.addAction("%d  %s" % (n_ + 1, ang["name"]))
                    a_.setCheckable(True)
                    a_.setChecked(n_ == int(x.get("angle") or 0))
                    acts.append((a_, at_t(lambda n_=n_: self.switch_angle(n_))))
            m.addSeparator()
        if kind == "m":  # several items marked
            sel = self.tl.selection()
            nclips = sum(1 for k_, _ in sel if k_ in ("v", "a"))
            head = m.addAction(tr("n_selected") % len(sel))
            head.setEnabled(False)
            m.addSeparator()
            add("⧉  " + tr("compound_clip") + "\tAlt+G", self.compound_clip, nclips >= 2)
            if any(o.get("compound") for k_, o in sel if k_ in ("v", "a")):
                add("⧉  " + tr("uncompound") + "\tAlt+Shift+G", lambda: self.break_compound())
            add("⛓  " + tr("group") + "\tCtrl+G", self.group_clips, len(sel) >= 2)
            add("⛓  " + tr("ungroup") + "\tCtrl+Shift+G", self.ungroup_clips, any(o.get("grp") for _k, o in sel))
            add("📋  " + tr("paste_attrs") + "...\tCtrl+Alt+V", self.paste_attrs,
                getattr(self, "_attr_clip", None) is not None)
            add("⤴  Export selected...", self.export_selected, nclips >= 1)
            add("⎘  " + tr("copy") + "\tCtrl+C", self.copy_clip)
            add("⬚  " + tr("select_all") + "\tCtrl+A", self.select_all_tl)
            add("✕  " + tr("deselect") + "\tEsc", self.tl.clear_marks)
            m.addSeparator()
            add("🗑  " + tr("delete_selected") + "\tDel", self.delete_marked)
        elif kind in ("item_fx", "item_ov", "item_layer"):
            ik = kind[5:]
            it = self.tl.isel[1] if (self.tl.isel and (self.tl.isel[0] == ik or (ik in ("ov", "layer") and self.tl.isel[0] in ("ov", "layer")))) else None
            if ik == "fx":
                add("✦  Effect Settings...", lambda: it and self._item_picked("fx", it.get("id")))
                m.addSeparator()
                add("🗑  " + tr("delete") + "\tDel", lambda: it is not None and self._delete_timeline_item("fx", it))
            else:
                add("✎  Layer Properties...", lambda: it and self._item_picked("layer", it.get("id")))
                add("⧉  " + tr("duplicate"), lambda: it is not None and (setattr(self, "cur_layer", it.get("id")), self._dly_duplicate() if hasattr(self, "_dly_duplicate") else None))
                m.addSeparator()
                add("🗑  " + tr("delete") + "\tDel", lambda: it is not None and self._delete_timeline_item("layer", it))
        elif kind == "k":  # a timeline marker
            add("✎  " + tr("edit_marker") + "...", lambda: self.edit_marker(i))
            add("🗑  " + tr("delete") + "\tDel", lambda: self.delete_marker(i))
        elif kind == "c":
            add("✎  " + tr("edit_text"), lambda: self.edit_text_dialog(i))
            add("⟊  " + tr("split"), at_t(self.split_caption))
            add("✂  Extract Word to Layer...", lambda: self.extract_caption_word(i))
            add("⧉  " + tr("merge"), self.merge_caption, i < len(self.caps) - 1)
            m.addSeparator()
            add("🗑  " + tr("delete"), self.delete_caption)
        elif kind == "v" and 0 <= i < len(self.clips) and Q.is_blank(self.clips[i]):
            pass
        elif kind == "v":
            c = self.clips[i]
            clip_common("v", i)
            add("✂  " + tr("split_here"), at_t(self.split_clip))
            add("🔊  " + tr("detach_audio") + "\tCtrl+Shift+S", lambda: self.detach_audio(i),
                c["info"].get("has_audio") and c["info"].get("has_video") and not c.get("detached"))
            if c.get("detached"):
                from . import ui_easy as _E
                add("🔊  Put the audio back\tCtrl+Shift+S", lambda: _E._extract_restore(self))
            add(("🔈  " + tr("unmute")) if c["vol"] == 0 else ("🔇  " + tr("mute_clip")), self.toggle_mute,
                not c.get("detached"))
            add("🎚  " + tr("volume") + "...", lambda: self.volume_dialog(), not c.get("detached"))
            add("⧉  " + tr("duplicate"), lambda: self.duplicate_clip(i))
            add("✂  " + tr("bgrm"), lambda: self.remove_background(i), bool(c["info"].get("has_video")))
            add("⬆  " + tr("to_layer"), lambda: self.clip_to_layer(i), bool(c["info"].get("has_video")))
            m.addSeparator()
            add("⌫  " + tr("delete_clip"), self.delete_clip)
        elif kind == "a":
            clip_common("a", i)
            vt = int(self.aclips[i].get("vt") or 0)
            if vt:
                n = len(Q.vtracks(self.aclips))
                add("⬆  " + tr("layer_up"), lambda: self.clip_layer_move(i, 1), True)
                add("⬇  " + tr("layer_down"), lambda: self.clip_layer_move(i, -1), vt > 1)
                add("⤓  " + tr("to_main"), lambda: self.layer_to_main(i, t), not self.aclips[i]["info"].get("image"))
                m.addSeparator()
            add("✂  " + tr("split_here"), at_t(self.split_clip))
            add(("🔈  " + tr("unmute")) if self.aclips[i]["vol"] == 0 else ("🔇  " + tr("mute_clip")),
                self.toggle_mute)
            add("🎚  " + tr("volume") + "...", lambda: self.volume_dialog())
            m.addSeparator()
            add("⌫  " + tr("delete_clip"), self.delete_clip)
        else:
            add("📋  " + tr("paste") + "\tCtrl+V", at_t(self.paste_clip), self._clipboard is not None)
            add("＋  " + tr("add_media_here"), self.import_media)
            add("✂  " + tr("split_here"), at_t(lambda: (self._clip_selected("v", Q.locate(self.clips, t)[0]),
                                                       self.split_clip())), bool(self.clips))
            add("＋  " + tr("add_caption_here"), at_t(self.add_caption), bool(self.clips))
            add("⚑  " + tr("add_marker") + "\tM", at_t(lambda: self.add_marker(on_clip=False)), bool(self.clips))
            m.addSeparator()
            add("⬚  " + tr("select_all") + "\tCtrl+A", self.select_all_tl, bool(self.clips or self.caps))
            if self.tl.selection():
                add("⧉  " + tr("compound_clip") + "\tAlt+G", self.compound_clip,
                    sum(1 for k_, _ in self.tl.selection() if k_ in ("v", "a")) >= 2)
                add("🗑  " + tr("delete_selected") + "\tDel", self.delete_marked)
        a = m.exec(gpos)
        for act, fn in acts:
            if a is act:
                fn()

    _clipboard = None

    def _pick(self, kind=None, i=None):
        if kind is None:
            kind, i = self.csel
        if kind == "v" and 0 <= i < len(self.clips) and not Q.is_blank(self.clips[i]):
            return kind, i, self.clips[i]
        if kind == "a" and 0 <= i < len(self.aclips):
            return kind, i, self.aclips[i]
        return None, -1, None

    def copy_clip(self, kind=None, i=None):
        if kind is None and self.tl.selection():  # several marked: all of them, keeping their spacing
            self._clipboard = ("multi", self._marked_copy())
            self.status.setText("✔ " + tr("copied") + " (%d)" % len(self._clipboard[1]))
            return
        kind, i, c = self._pick(kind, i)
        if c is not None:
            self._clipboard = (kind, copy.deepcopy(c))
            self.status.setText("✔ " + tr("copied"))

    def _marked_copy(self):
        sts = Q.starts(self.clips)
        ix = {id(c): n for n, c in enumerate(self.clips)}
        items = []
        for k, o in self.tl.selection():
            s = sts[ix[id(o)]] if k == "v" else (o["start"] if k == "a" else o["s"])
            items.append([k, copy.deepcopy(o), s])
        t0 = min(x[2] for x in items)
        for x in items:
            x[2] -= t0
        return items

    def cut_clip(self, kind=None, i=None):
        if kind is None and self.tl.selection():
            self.copy_clip()
            self.delete_marked()
            return
        kind, i, c = self._pick(kind, i)
        if c is None:
            return
        self.copy_clip(kind, i)
        self.csel = self.tl.csel = (kind, i)
        self.delete_clip()

    def paste_clip(self):
        """CapCut-like: the copied clip at the playhead - on the main track when there is room (magnet on: at the
        nearest cut), else on a video track / its own track."""
        if not self._clipboard:
            return
        if self._clipboard[0] == "multi":
            self._paste_multi(self._clipboard[1])
            return
        kind, src = self._clipboard
        t = self.cur_t()
        c = copy.deepcopy(src)
        c["id"] = Q.new_id()
        c.pop("grp", None)  # a copy is not in the original's group
        self.push_undo()
        old = [dict(x) for x in self.clips]
        if kind == "v":
            for k in ("start", "vt"):
                c.pop(k, None)
            if not self.tl.snap and Q.place(self.clips, c, t):
                pass
            elif self.tl.snap:
                sts = Q.starts(self.clips)
                k = len(self.clips)
                for n, x in enumerate(self.clips):
                    if t < sts[n] + Q.dur(x) / 2:
                        k = n
                        break
                self.clips.insert(k, c)
            else:  # no room on the main track: on a video track at the playhead
                c.update(start=t, vt=1)
                kind = "a"
            if kind == "v":
                Q.tidy(self.clips, self.aclips, self.tl.snap)
                self.caps = Q.remap_captions(old, self.clips, self.caps)
                k = self.clips.index(c)
                self.csel = self.tl.csel = ("v", k)
                self._seq_changed(keep_player=True)
                return
        c["start"] = t
        if c.get("vt"):
            k = int(c["vt"])
            while any(b.get("vt") == k and b["start"] < t + Q.dur(c) - 0.02 and t < b["start"] + Q.dur(b) - 0.02
                      for b in self.aclips):
                k += 1
            c["vt"] = k
        self.aclips.append(c)
        self.csel = self.tl.csel = ("a", len(self.aclips) - 1)
        self._seq_changed(keep_player=True)

    def _paste_multi(self, items):
        """Paste several items at the playhead with their spacing: main-track clips at the nearest cut (magnet off:
        at their time when there is room), layers / sounds on free tracks, captions at their time."""
        t = self.cur_t()
        self.push_undo()
        items = copy.deepcopy(items)
        gmap = {}
        for _k, o, _r in items:  # pasted groups become new groups (not joined with the originals)
            if o.get("grp"):
                o["grp"] = gmap.setdefault(o["grp"], Q.new_id())
        old = [dict(x) for x in self.clips]
        mains = [copy.deepcopy(o) for k, o, r in items if k == "v"]
        for c in mains:
            c["id"] = Q.new_id()
        placed = False
        if mains and not self.tl.snap:
            r0 = next(r for k, o, r in items if k == "v")
            tt = t + r0
            placed = True
            for c in mains:
                if not Q.place(self.clips, c, tt):
                    placed = False
                    self.clips[:] = [x for x in self.clips if x is not c]
                tt += Q.dur(c)
            if not placed:
                ids = {id(c) for c in mains}
                self.clips[:] = [x for x in self.clips if id(x) not in ids]
        if mains and not placed:
            sts = Q.starts(self.clips)
            k = len(self.clips)
            for n, x in enumerate(self.clips):
                if t < sts[n] + Q.dur(x) / 2:
                    k = n
                    break
            self.clips[k:k] = mains
        Q.tidy(self.clips, self.aclips, self.tl.snap)
        caps = Q.remap_captions(old, self.clips, self.caps) if mains else list(self.caps)
        marks = set()
        for k, o, r in items:
            if k == "a":
                a = copy.deepcopy(o)
                a["id"] = Q.new_id()
                a["start"] = round(t + r, 4)
                if a.get("vt"):
                    vt = int(a["vt"])
                    while any(b.get("vt") == vt and b["start"] < a["start"] + Q.dur(a) - 0.02 and
                              a["start"] < b["start"] + Q.dur(b) - 0.02 for b in self.aclips):
                        vt += 1
                    a["vt"] = vt
                self.aclips.append(a)
                marks.add(("a", id(a)))
            elif k == "c":
                c = copy.deepcopy(o)
                C.retime(c, t + r, t + r + (c["e"] - c["s"]))
                caps.append(c)
                marks.add(("c", id(c)))
        self.caps = sorted(caps, key=lambda c: c["s"])
        self._seq_changed(keep_player=True)
        self.tl.msel = marks | {("v", id(c)) for c in mains}  # the pasted items stay marked
        self.tl.update()

    def toggle_clip_off(self, kind=None, i=None):
        """Deactivate clip (V): it stays on the timeline but is not seen / heard (CapCut)."""
        kind, i, c = self._pick(kind, i)
        if c is None:
            return
        self.push_undo()
        if c.get("off"):
            c.pop("off")
        else:
            c["off"] = True
        self._seq_changed(keep_player=True)

    def trim_left(self):
        return self.delete_side("left")

    def trim_right(self):
        return self.delete_side("right")

    def _can_playhead_trim(self):
        """Validate selected clip + playhead strictly inside (csel must exist & playhead within clip)."""
        kind, i = getattr(self, "csel", ("", -1))
        c = self._sel_clip()
        if c is None or Q.is_blank(c):
            return False, "Select a timeline clip first.", "", -1, None
        tkey = "main" if kind == "v" else Q.track_key(c)
        if self._tflag(tkey, "lock"):
            return False, "Selected track is locked.", "", -1, None
        if kind == "v":
            sts = Q.starts(self.clips)
            cs = sts[i]
        else:
            cs = float(c.get("start", 0.0))
        ce = cs + Q.dur(c)
        t = float(self.cur_t())
        if not (cs + 0.04 < t < ce - 0.04):
            return False, "Move playhead inside the selected clip.", kind, i, (cs, ce)
        return True, "", kind, i, (cs, ce)

    def _sync_playhead_trim_btns(self):
        reg = getattr(self, "_tl_registry", None)
        if not reg:
            return
        bl, br = reg.get("trim_left"), reg.get("trim_right")
        if bl is None or br is None:
            return
        ok, reason, _k, _i, _sp = self._can_playhead_trim()
        state = (ok, reason)
        if getattr(self, "_last_trim_btn_state", None) == state:
            return
        self._last_trim_btn_state = state
        bl.setEnabled(ok)
        br.setEnabled(ok)
        if ok:
            bl.setToolTip("Trim Left — Remove clip content before playhead.  (Q)")
            br.setToolTip("Trim Right — Remove clip content after playhead.  (W)")
        else:
            bl.setToolTip(f"Trim Left — {reason}  (Q)")
            br.setToolTip(f"Trim Right — {reason}  (W)")

    def delete_side(self, side):
        """Q / W: non-destructive playhead trim (remove portion before/after playhead of selected clip)."""
        ok, reason, kind, i, span = self._can_playhead_trim()
        if not ok:
            self.status.setText("⚠ " + reason)
            self._sync_playhead_trim_btns()
            return False
        t = self.tl.frame_t(self.cur_t()) if hasattr(self, "tl") else self.cur_t()
        cs, ce = span
        t = max(cs + 0.04, min(ce - 0.04, t))
        c = self.clips[i] if kind == "v" else self.aclips[i]
        sp = Q.speed(c)
        prev_dur = Q.dur(c)
        self.push_undo()

        if kind == "a":
            if side == "left":
                cut_tl = t - cs
                c["in"] = round(c["in"] + cut_tl * sp, 4)
                c["start"] = round(t, 4)
                if c.get("kf"):
                    from . import motion as _M
                    _M.clip_keys(c, cut_tl, prev_dur)
                if not c.get("vt") and not c.get("sfx") and (c.get("info") or {}).get("has_audio"):
                    self._prune_uncovered_caps([(cs, t)])
            else:
                cut_tl = t - cs
                c["out"] = round(max(c["in"] + 0.04 * sp, c["in"] + cut_tl * sp), 4)
                if not c.get("vt") and not c.get("sfx") and (c.get("info") or {}).get("has_audio"):
                    self._prune_uncovered_caps([(cs + cut_tl, ce)])
            self._seq_changed(keep_player=True)
            self.status.setText("✔ Trim %s" % ("Left" if side == "left" else "Right"))
            return True

        old = [dict(x) for x in self.clips]
        cut_tl = (t - cs) if side == "left" else (ce - t)
        if side == "left":
            c["in"] = round(c["in"] + cut_tl * sp, 4)
            if c.get("kf"):
                from . import motion as _M
                _M.clip_keys(c, cut_tl, prev_dur)
            if not self.tl.snap:
                self.clips.insert(i, Q.make_blank(cut_tl))
        else:
            c["out"] = round(max(c["in"] + 0.04 * sp, c["in"] + (t - cs) * sp), 4)
            if not self.tl.snap:
                self.clips.insert(i + 1, Q.make_blank(cut_tl))

        if self.tl.snap:
            Q.tidy(self.clips, self.aclips, True)
            self.caps = Q.remap_captions(old, self.clips, self.caps)
            idx_c = self.clips.index(c) if c in self.clips else 0
            self.csel = self.tl.csel = ("v", idx_c)
            if side == "left":
                self.seek(Q.starts(self.clips)[idx_c])
        else:
            Q.tidy(self.clips, self.aclips, False)
            idx_c = self.clips.index(c) if c in self.clips else 0
            self.csel = self.tl.csel = ("v", idx_c)
            self.seek(t)
        self._no_link = True
        try:
            self._seq_changed(keep_player=True)
        finally:
            self._no_link = False
        self.status.setText("✔ Trim %s" % ("Left" if side == "left" else "Right"))
        return True

    def replace_clip(self, kind=None, i=None):
        """Replace clip: another file in its place, same length (shorter when the new file is shorter)."""
        kind, i, c = self._pick(kind, i)
        if c is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("replace_clip"), os.path.dirname(c["src"]), MEDIA_FILTER)
        if not path:
            return
        try:
            info = media.probe(path)
        except Exception as e:
            QMessageBox.warning(self, tr("app"), str(e))
            return
        if kind == "v" and not info.get("has_video"):
            QMessageBox.information(self, tr("app"), tr("no_video") if tr("no_video") != "no_video" else "Main track clip must be replaced with a video file.")
            return
        self.push_undo()
        old = [dict(x) for x in self.clips]
        n = (c["out"] - c["in"])
        full = float(info.get("duration") or n) if not info.get("image") else n
        c.update(src=path, info=info, root=Q.new_id())
        c["in"], c["out"] = 0.0, min(n, full)
        for k in ("bgrm", "detached"):
            c.pop(k, None)
        if kind == "v":
            self.caps = Q.remap_captions(old, self.clips, self.caps) if abs(c["out"] - n) > 0.01 else self.caps
        self._bin_add(path)
        self._seq_changed()

    def open_location(self, path):
        if path and os.path.exists(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])

    def export_clip(self, kind=None, i=None):
        """Export only this clip: a sound as MP3 / WAV, a picture as a picture file, a video as MP4, each with its
        own trim, speed, volume and look (nothing else from the timeline)."""
        kind, i, c = self._pick(kind, i)
        if c is None:
            return
        self.export_items([(kind, c)])

    def export_selected(self):
        """Export only the marked clips, at their own times, as one file (sounds only: an audio file)."""
        self.export_items([(k, o) for k, o in self.tl.selection() if k in ("v", "a")])

    def _item_export_target(self, picked, what):
        """Ask where to save; returns the path with the right extension, or None."""
        from . import item_export as IE
        first = picked[0][1]
        base = os.path.splitext(os.path.basename(first.get("src") or "MrCaptions"))[0] or "MrCaptions"
        folder = self.settings.get("export_folder", "")
        if not folder or not os.path.isdir(folder):
            folder = os.path.dirname(first.get("src") or "") or os.path.join(os.path.expanduser("~"), "Desktop")
        tag = "" if len(picked) == 1 else "_selected"
        if what == "audio":
            fmt = self.settings.get("export_audio_fmt", "mp3")
            filters = {"mp3": "MP3 audio (*.mp3)", "wav": "WAV audio (*.wav)", "m4a": "M4A audio (*.m4a)"}
            order = [fmt] + [f for f in ("mp3", "wav", "m4a") if f != fmt]
            start = os.path.join(folder, "%s%s_%ds.%s" % (base, tag, int(first.get("in", 0)), fmt))
            out, flt = QFileDialog.getSaveFileName(self, "Export audio", start, ";;".join(filters[f] for f in order))
            if not out:
                return None
            pick = next((f for f in order if filters[f] == flt), fmt)
            ext = os.path.splitext(out)[1].lower()
            return out if ext in IE.AUDIO_EXTS else IE.with_audio_ext(out, pick)
        if what == "image":
            se = os.path.splitext(first["src"])[1].lower() or ".png"
            start = os.path.join(folder, base + "_copy" + se)
            out, _f = QFileDialog.getSaveFileName(self, "Export picture", start,
                                                  "Same type (*%s);;PNG (*.png);;JPG (*.jpg)" % se)
            if not out:
                return None
            return out if os.path.splitext(out)[1].lower() in IE.IMAGE_EXTS else out + se
        start = os.path.join(folder, "%s%s_%ds.mp4" % (base, tag, int(first.get("in", 0))))
        out, _f = QFileDialog.getSaveFileName(self, tr("export_clip"), start, "MP4 (*.mp4)")
        if not out:
            return None
        return out if out.lower().endswith(".mp4") else out + ".mp4"

    def export_items(self, picked):
        """Export the picked timeline items only (one clip, or the marked ones), in the background with a progress card."""
        from . import item_export as IE
        from .paths import tool
        picked = [(k, o) for k, o in picked if k in ("v", "a") and not Q.is_blank(o)]
        what = IE.plan_item_export(picked)
        if not what:
            self.status.setText("Pick a video, sound or picture clip to export.")
            return
        if getattr(self, "_item_export_cancel", None) is not None:
            notify(self, "Export clip", "Another clip export is still running.", "info", key="item_export")
            return
        out = self._item_export_target(picked, what)
        if not out:
            return
        if what == "audio":
            self.settings["export_audio_fmt"] = os.path.splitext(out)[1].lower().lstrip(".")
            save_settings(self.settings)
        name = os.path.basename(out)
        cancel = threading.Event()
        self._item_export_cancel = cancel
        b = Bridge(self)
        self._bridges = getattr(self, "_bridges", []) + [b]
        toast = notify(self, "Exporting " + name, "Starting...", "info",
                       actions=[("Cancel", lambda *_a: cancel.set())], key="item_export", tray=False)
        if toast is not None:
            toast.update_toast(progress=0.0)

        def on_prog(f, m=""):
            pct = int(round(max(0.0, min(1.0, float(f or 0))) * 100))
            self.status.setText("Exporting %s: %d%%" % (name, pct))
            t = toast
            try:
                if t is not None and t.isVisible():
                    t.update_toast(text="%d%%" % pct, progress=max(0.0, min(1.0, float(f or 0))))
            except RuntimeError:
                pass

        def finished(ok, msg):
            self._item_export_cancel = None
            self.status.setText(("✔ " + tr("saved_to") + "  " + out) if ok else ("Export stopped: " + msg)[:160])
            kind = "ok" if ok else ("info" if msg == "Cancelled" else "error")
            acts = [("Show", lambda t: (t.close_toast(), self.open_location(out)))] if ok else []
            notify(self, ("Exported " + name) if ok else ("Export of %s stopped" % name),
                   "" if ok else msg[-300:], kind, actions=acts, key="item_export", timeout=9000 if ok else 0, tray=ok)

        b.progress.connect(on_prog)
        b.done.connect(lambda _r: finished(True, ""))
        b.failed.connect(lambda m: finished(False, "Cancelled" if "Cancel" in str(m) else str(m)))
        if what == "image":
            obj = picked[0][1]
            run_bg(lambda: IE.export_image(obj, out, tool("ffmpeg"), media.NOWIN), b)
            return
        clips, aclips, _a, _b = IE.selection_timeline(self.clips, self.aclips, picked)
        if what == "audio":
            run_bg(lambda: IE.audio_only(clips, aclips, out, tool("ffmpeg"), on_progress=lambda f, m="": b.progress.emit(f, m),
                                         cancel=cancel, nowin=media.NOWIN), b)
            return
        from .exporter import export_edit
        fps = (self.info or {}).get("fps") or 30
        if len(picked) == 1:
            k, o = picked[0]
            if k == "a":  # a video-track clip on its own: as a main clip, full frame
                clips, aclips = [IE.as_main_clip(c) for c in aclips if c.get("vt")], []
            W, H = IE.item_size(k, o, self.canvas())
            fps = (o.get("info") or {}).get("fps") or fps
            fit = "fit"
        else:
            W, H = self.canvas()
            fit = self.fit if ((self.info or {}).get("has_video") and self.ratio != "original") else "fit"
        st = copy.deepcopy(self.style())
        enc = self.settings.get("export_encoder", "auto")
        run_bg(lambda: export_edit(clips, aclips, [], st, out, W, H, fps, bg=self.settings.get("export_bg", "#000000"),
                                   encoder=enc, quality="high", fast=False,
                                   on_progress=lambda f, m="": b.progress.emit(f, m), cancel=cancel, fit=fit,
                                   overlays=None, compress=False, fx=None), b)

    def clip_to_layer(self, i):
        """A main-track clip goes onto a new video track above, at the same time (the main track closes up)."""
        c = self.clips[i]
        if Q.is_blank(c) or not c["info"].get("has_video"):
            return
        self.push_undo()
        start = Q.starts(self.clips)[i]
        old = [dict(x) for x in self.clips]
        a = Q.make_aclip(c["src"], c["info"], start, vt=len(Q.vtracks(self.aclips)) + 1)
        a["in"], a["out"], a["vol"] = c["in"], c["out"], c["vol"]
        for k in ("speed", "bgrm", "trans", "trans_d"):
            c.pop(k, None)
        if self.tl.snap:
            del self.clips[i]
        else:
            self.clips[i] = Q.make_blank(Q.dur(c))
        self.aclips.append(a)
        Q.tidy(self.clips, self.aclips, self.tl.snap)
        self.caps = Q.remap_captions(old, self.clips, self.caps)
        self.csel = self.tl.csel = ("a", len(self.aclips) - 1)
        self.focus_kind = "clip"
        self._seq_changed(keep_player=True)
        self._show_layers()

    def clip_layer_move(self, i, d):
        """Layer up / down: the clip goes one track higher / lower; where that track has a clip at the same
        time, the two tracks change places (the clip still ends up above / below it)."""
        a = self.aclips[i]
        vt = int(a.get("vt") or 0)
        nv = vt + d
        if nv < 1:
            return
        self.push_undo()
        e0, e1 = a["start"], a["start"] + a["out"] - a["in"]
        others = [x for x in self.aclips if x is not a and int(x.get("vt") or 0) == nv]
        if any(x["start"] < e1 and x["start"] + x["out"] - x["in"] > e0 for x in others):
            for x in self.aclips:
                if x.get("vt") and int(x["vt"]) == nv:
                    x["vt"] = vt
                elif x.get("vt") and int(x["vt"]) == vt:
                    x["vt"] = nv
        else:
            a["vt"] = nv
        self._seq_changed(keep_player=True)

    def layer_to_main(self, i, t):
        """A video-track clip goes into the main track at the cut nearest its start."""
        a = self.aclips[i]
        self.push_undo()
        old = [dict(x) for x in self.clips]
        c = Q.make_clip(a["src"], a["info"])
        c["in"], c["out"], c["vol"] = a["in"], a["out"], a.get("vol", 1.0)
        if not self.tl.snap and Q.place(self.clips, c, a["start"]):
            k = self.clips.index(c)
        else:
            sts = Q.starts(self.clips)
            k = len(self.clips)
            for n, x in enumerate(self.clips):
                if a["start"] < sts[n] + Q.dur(x) / 2:
                    k = n
                    break
            self.clips.insert(k, c)
        del self.aclips[i]
        Q.tidy(self.clips, self.aclips, self.tl.snap)
        k = self.clips.index(c)
        self.caps = Q.remap_captions(old, self.clips, self.caps)
        self.csel = self.tl.csel = ("v", k)
        self._seq_changed(keep_player=True)

    def detach_audio(self, i, undo=True):
        """The clip's sound becomes its own piece on the audio track (same place), the video goes silent:
        now the sound can be cut, moved or deleted on its own."""
        c = self.clips[i]
        if c.get("detached"):
            return
        if undo:
            self.push_undo()
        start = Q.starts(self.clips)[i]
        a = Q.make_aclip(c["src"], c["info"], start)
        a["in"], a["out"], a["vol"] = c["in"], c["out"], c["vol"]
        c["vol"] = 0.0
        c["detached"] = True
        self.aclips.append(a)
        self.csel = self.tl.csel = ("a", len(self.aclips) - 1)
        self.focus_kind = "clip"
        self._seq_changed(keep_player=True)
        self.status.setText("✔ " + tr("audio_detached"))

    def duplicate_clip(self, i):
        self.push_undo()
        c = dict(self.clips[i], id=Q.new_id())
        self.clips.insert(i + 1, c)
        self._seq_changed()

    def volume_dialog(self):
        c = self._sel_clip()
        if c is None:
            return
        v, ok = QInputDialog.getInt(self, tr("volume"), tr("volume") + " (%)", int(round(c["vol"] * 100)), 0, 200, 5)
        if ok:
            self.push_undo()
            c["vol"] = v / 100.0
            self._clip_tools_state()
            self._seq_changed(keep_player=True)

    def split_any(self):
        (self.split_clip if self.focus_kind == "clip" else self.split_caption)()

    def _delete_timeline_item(self, kind, iid):
        if iid is None:
            return
        tid = iid.get("id") if isinstance(iid, dict) else iid
        self.push_undo()
        if kind == "fx":
            items = self.fx_items()
            items[:] = [e for e in items if e is not iid and e.get("id") != tid]
            self.tl.isel = None
            if hasattr(self, "fx_refresh"):
                self.fx_refresh()
            self.view.fx_items = items
            self.tl.set_items(items, self.ov.get("layers") if hasattr(self, "ov") else None)
            self._seq_changed(keep_player=True)
            self.status.setText("🗑 Effect removed")
            return
        if kind in ("ov", "layer") and hasattr(self, "ov"):
            ls = self.ov.get("layers", [])
            ls[:] = [x for x in ls if x is not iid and x.get("id") != tid]
            self.tl.isel = None
            self._layers_refresh()
            self._seq_changed(keep_player=True)
            self.status.setText("🗑 Layer removed")

    def delete_any(self):
        if self.tl.mk_sel is not None:  # a timeline marker is picked: it goes
            self.delete_marker(self.tl.mk_sel)
            return
        if self.tl.selection():  # several items marked (box / Ctrl+A / Ctrl+click): all of them go
            self.delete_marked()
            return
        isel = getattr(self.tl, "isel", None)
        if isel and isel[0] in ("fx", "ov", "layer"):
            self._delete_timeline_item(isel[0], isel[1])
            return
        (self.delete_clip if self.focus_kind == "clip" else self.delete_caption)()

    # ------------------------------------------------------------------ several items at once, compound clips
    def select_all_tl(self):
        if self.clips or self.caps:
            self.tl.select_all()

    def _marks_changed(self, n):
        if n > 0:
            self.focus_kind = "clip"
            self.status.setText(tr("n_selected") % n)

    # ------------------------------------------------------------------ quick actions: picture tools
    def _quick_target(self, need_video=True):
        """The selected clip, else the main-track clip under the playhead: (kind, index, clip) or (None, -1, None)."""
        kind, i, c = self._pick()
        if c is None:
            j, _st = Q.locate(self.clips, self.cur_t())
            if 0 <= j < len(self.clips) and not Q.is_blank(self.clips[j]):
                kind, i, c = "v", j, self.clips[j]
        if c is not None and need_video and not c["info"].get("has_video"):
            self.status.setText(tr("need_video_clip"))
            return None, -1, None
        if c is None:
            self.status.setText(tr("pick_clip_first"))
        return kind, i, c

    def _proj_dir(self, sub):
        if self.pid is None:
            self.pid = projects.new_id()
            if not self.pname:
                self.pname = os.path.splitext(os.path.basename(self.media_path or "Project"))[0]
        d = os.path.join(PROJECTS, self.pid, sub)
        os.makedirs(d, exist_ok=True)
        return d

    def _new_file(self, sub, stem, ext):
        d = self._proj_dir(sub)
        n = 1
        while os.path.exists(os.path.join(d, "%s %d%s" % (stem, n, ext))):
            n += 1
        return os.path.join(d, "%s %d%s" % (stem, n, ext))

    def _pic_changed(self):
        self.view._adj_cache = (None, None)
        self.view.__dict__.pop("_tf_cache", None)
        self.__dict__.get("_vt_tf", {}).clear()
        self._seq_changed(keep_player=True)

    def mirror_clip(self):
        """Mirror: flip the clip left-right (layers use their transform flip)."""
        kind, i, c = self._quick_target()
        if c is None:
            return
        self.push_undo()
        if c.get("vt"):
            t = c.setdefault("tf", {})
            if t.get("fh"):
                t.pop("fh")
            else:
                t["fh"] = True
        elif c.get("fh"):
            c.pop("fh")
        else:
            c["fh"] = True
        self._pic_changed()
        self.status.setText("\u21cb " + tr("mirror"))

    def rotate_clip(self):
        """Rotate 90\u00b0 clockwise (four presses = back to normal)."""
        kind, i, c = self._quick_target()
        if c is None:
            return
        self.push_undo()
        if c.get("vt"):
            from . import motion as M
            lt = max(0.0, min(Q.dur(c), self._t - c["start"]))
            r = (M.base(c, "r", lt) + 90 + 180) % 360 - 180
            M.set_value(c, "r", lt, round(r, 2))
        else:
            r = (Q.rot_of(c) + 90) % 360
            if r:
                c["rot"] = r
            else:
                c.pop("rot", None)
        self._pic_changed()
        self.status.setText("\u27f3 %s %d\u00b0" % (tr("rotate"), Q.rot_of(c) if not c.get("vt") else 90))

    def _grab_frame(self, c, src_t, width=960):
        from .paths import tool
        if c["info"].get("image"):
            img = QImage(c["src"])
            return img.scaledToWidth(min(width, img.width()), Qt.SmoothTransformation) if not img.isNull() else img
        r = media.run([tool("ffmpeg"), "-v", "error", "-ss", "%.3f" % max(0.0, src_t), "-i", c["src"], "-frames:v", "1",
                       "-vf", "scale=%d:-2" % width, "-f", "image2pipe", "-vcodec", "png", "-"])
        img = QImage()
        img.loadFromData(r.stdout)
        return img

    def crop_clip(self):
        """Crop / resize: an interactive box on the clip's picture with aspect presets."""
        from .cropdlg import CropDialog
        kind, i, c = self._quick_target()
        if c is None:
            return
        lt = max(0.0, min(Q.dur(c) - 0.01, self._t - self.clip_start(c)))
        img = self._grab_frame(c, Q.to_src(c, lt))
        if img.isNull():
            QMessageBox.warning(self, tr("crop"), tr("frame_failed"))
            return
        dlg = CropDialog(self, img, Q.crop_of(c), c["info"].get("width") or img.width(),
                         c["info"].get("height") or img.height(), rotated=Q.rot_of(c) in (90, 270))
        if dlg.exec() != QDialog.Accepted:
            return
        self.push_undo()
        if dlg.result:
            c["crop"] = [round(v, 5) for v in dlg.result]
        else:
            c.pop("crop", None)
        self._pic_changed()
        self.status.setText("\u2714 " + tr("crop"))

    def freeze_frame(self, length=3.0):
        """Freeze frame: a 3-second still of the picture under the playhead goes into the main track there."""
        if getattr(self, "_freezing", False):
            return
        t = self.cur_t()
        i, st = Q.locate(self.clips, t)
        if not (0 <= i < len(self.clips)) or Q.is_blank(self.clips[i]) or not self.clips[i]["info"].get("has_video"):
            self.status.setText(tr("need_video_clip"))
            return
        c = dict(self.clips[i])
        from .paths import tool
        out = self._new_file("media", "Freeze", ".mp4")
        fps = float(c["info"].get("fps") or 30)
        png = out[:-4] + ".png"
        self._freezing = True
        self.status.setText("❄ " + tr("freeze") + "...")

        def job():
            flags = media.NOWIN | (0x00004000 if os.name == "nt" else 0)
            r1 = subprocess.run([tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-ss", "%.3f" % max(0.0, st),
                                 "-i", c["src"], "-frames:v", "1", png], capture_output=True, creationflags=flags)
            if r1.returncode != 0 or not os.path.isfile(png):
                raise RuntimeError(r1.stderr.decode("utf-8", "replace")[-400:] or "Frame extract failed")
            r2 = subprocess.run([tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-loop", "1",
                                 "-framerate", "%.3f" % fps, "-t", "%.3f" % length, "-i", png,
                                 "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
                                 "-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-r", "%.3f" % fps, out],
                                capture_output=True, creationflags=flags)
            if r2.returncode != 0 or not os.path.isfile(out):
                raise RuntimeError(r2.stderr.decode("utf-8", "replace")[-400:] or "Freeze encode failed")
            return media.probe(out)

        def done(info):
            self._freezing = False
            fz = Q.make_clip(out, info)
            fz["out"] = min(fz["out"], length)
            for k in ("crop", "rot", "fh", "adj"):  # the still looks like the clip it was taken from
                if c.get(k):
                    fz[k] = copy.deepcopy(c[k])
            fz["freeze"] = True
            self.push_undo()
            old = [dict(x) for x in self.clips]
            k = Q.split(self.clips, t)
            if k < 0:  # on a cut already: before the clip that starts here (or at the end)
                sts = Q.starts(self.clips)
                k = next((n for n, x in enumerate(self.clips) if sts[n] >= t - 0.06), len(self.clips))
            self.clips.insert(k, fz)
            Q.tidy(self.clips, self.aclips, self.tl.snap)
            self.caps = Q.remap_captions(old, self.clips, self.caps)
            self.csel = self.tl.csel = ("v", self.clips.index(fz))
            self._seq_changed(keep_player=True)
            self.status.setText("\u2744 " + tr("freeze_done") % length)

        def failed(msg):
            self._freezing = False
            self.status.setText("")
            QMessageBox.warning(self, tr("freeze"), msg)

        br = Bridge(self)
        br.done.connect(done)
        br.failed.connect(failed)
        self._fz_br = br
        run_bg(job, br)

    def reverse_clip(self):
        """Reverse: the clip plays backwards (its part of the file made into a reversed copy); again = forwards."""
        kind, i, c = self._quick_target(need_video=False)
        if c is None:
            return
        if c.get("rev"):  # back to the original
            self.push_undo()
            old = [dict(x) for x in self.clips]
            r = c.pop("rev")
            c.update(src=r["src"], info=r["info"], root=r.get("root") or Q.new_id())
            c["in"], c["out"] = r["in"], r["out"]
            if kind == "v":
                self.caps = Q.remap_captions(old, self.clips, self.caps)
            self._seq_changed(keep_player=True)
            self.status.setText("\u21c4 " + tr("reverse_off"))
            return
        if c["info"].get("image"):
            return
        from .paths import tool
        out = self._new_file("media", "Reverse", ".mp4" if c["info"].get("has_video") else ".m4a")
        d = c["out"] - c["in"]
        cmd = [tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-ss", "%.3f" % c["in"], "-t", "%.3f" % d, "-i", c["src"]]
        if c["info"].get("has_video"):
            cmd += ["-vf", "reverse,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16"]
        else:
            cmd += ["-vn"]
        cmd += (["-af", "areverse", "-c:a", "aac", "-b:a", "192k"] if c["info"].get("has_audio") else ["-an"]) + [out]
        target = (kind, c)

        def job():
            r = media.run(cmd)
            if r.returncode or not os.path.isfile(out):
                raise RuntimeError(r.stderr.decode("utf-8", "replace")[-400:])
            return media.probe(out)

        def done(info):
            QApplication.restoreOverrideCursor()
            k, cc = target
            if not any(cc is x for x in self.clips + self.aclips):
                return
            self.push_undo()
            old = [dict(x) for x in self.clips]
            cc["rev"] = {"src": cc["src"], "info": cc["info"], "in": cc["in"], "out": cc["out"], "root": cc.get("root")}
            cc.update(src=out, info=info, root=Q.new_id())
            cc["in"], cc["out"] = 0.0, min(float(info.get("duration") or d), d)
            if k == "v":
                self.caps = Q.remap_captions(old, self.clips, self.caps)
            self._seq_changed(keep_player=True)
            self.status.setText("\u21c4 " + tr("reverse_done"))

        self._bg(job, done, tr("reverse_making"))

    def _bg(self, job, done, msg):
        """Run job in the background with a busy cursor; done(result) on the window's thread."""
        QApplication.setOverrideCursor(Qt.BusyCursor)
        self.status.setText(msg)
        b = Bridge(self)
        b.done.connect(done)
        b.failed.connect(lambda m: (QApplication.restoreOverrideCursor(), QMessageBox.warning(self, tr("app"), m)))
        self._bridges = getattr(self, "_bridges", []) + [b]
        run_bg(job, b)

    def split_scene(self, threshold=0.35):
        """Split scene: finds the cuts inside the clip (picture changes) and splits it there."""
        kind, i, c = self._quick_target()
        if c is None or kind != "v" or c["info"].get("image"):
            if c is not None:
                self.status.setText(tr("scene_main_only"))
            return
        from .paths import tool
        cin, d = c["in"], c["out"] - c["in"]
        cmd = [tool("ffmpeg"), "-nostdin", "-v", "info", "-ss", "%.3f" % cin, "-t", "%.3f" % d, "-i", c["src"], "-an",
               "-vf", "scale=320:-2,format=rgb24,select='gt(scene,%.2f)',showinfo" % threshold, "-f", "null", "-"]
        target = c

        def job():
            import re as _re
            r = media.run(cmd)
            ts = [float(m) for m in _re.findall(rb"pts_time:([0-9.]+)", r.stderr)]
            return sorted({round(t, 3) for t in ts if 0.3 < t < d - 0.3})

        def done(ts):
            QApplication.restoreOverrideCursor()
            if not any(target is x for x in self.clips):
                return
            if not ts:
                self.status.setText(tr("scene_none"))
                return
            self.push_undo()
            n = 0
            for lt in reversed(ts):  # from the end: the earlier times stay valid
                k = next(j for j, x in enumerate(self.clips) if x is target)
                start = Q.starts(self.clips)[k]
                if Q.split(self.clips, start + (lt) / Q.speed(target)) >= 0:
                    n += 1
            self._seq_changed(keep_player=True)
            self.status.setText("\u2702 " + tr("scene_done") % n)

        self._bg(job, done, tr("scene_finding"))

    def extract_audio(self):
        """Extract audio: the main clip's sound becomes its own clip on the audio track (the picture goes silent)."""
        kind, i, c = self._quick_target(need_video=True)
        if c is None:
            return
        if kind != "v" or not c["info"].get("has_audio") or c.get("detached"):
            self.status.setText(tr("extract_none"))
            return
        self.detach_audio(i)

    # ------------------------------------------------------------------ quick actions: smart tools
    def cut_ranges_words(self, ranges, msg="transcript_done"):
        """Cut timeline ranges (transcript edits, fillers, pauses): the words in them go from the captions too."""
        from .transcript import drop_words
        rs = sorted((max(0.0, a), b) for a, b in ranges if b - a > 0.02)
        if not rs:
            self.status.setText(tr("nothing_found"))
            return
        before = Q.main_total(self.clips)
        self.push_undo()
        old = copy.deepcopy(self.clips)
        caps = drop_words(self.caps, rs)
        self.clips = Q.cut_ranges(self.clips, rs)
        Q.tidy(self.clips, self.aclips, True)
        self.caps = Q.remap_captions(old, self.clips, caps)
        self._seq_changed()
        txt = tr(msg)
        try:
            txt = txt % (len(rs), before - Q.main_total(self.clips))
        except (TypeError, ValueError):
            pass
        self.status.setText("\u2714 " + txt)

    def open_transcript(self):
        """Transcript panel: delete words / pauses in the text to cut them from the video."""
        from .transcript import TranscriptPanel
        p = getattr(self, "transcript", None)
        if p is None:
            p = self.transcript = TranscriptPanel(self)
        p.refresh()
        p.show()
        p.raise_()

    def filler_tool(self):
        """Remove filler words (um, uh ... from the transcript) and pauses (from the sound)."""
        from .transcript import FillerDialog
        if not self.clips:
            return
        dlg = FillerDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        rs = A.find_fillers(self.caps) if dlg.cb_f.isChecked() else []
        if not dlg.cb_p.isChecked():
            self.cut_ranges_words(rs, "fillers_done")
            return
        self.settings.update(sil_len=dlg.min_p.value(), sil_db=dlg.db.value())
        save_settings(self.settings)
        clips, mn, db = copy.deepcopy(self.clips), dlg.min_p.value(), dlg.db.value()

        def done(sil):
            QApplication.restoreOverrideCursor()
            self.cut_ranges_words(list(rs) + list(sil), "filler_done")

        self._bg(lambda: A.find_silences(clips, min_len=mn, noise_db=int(db)), done, tr("working"))

    def enhance_audio(self):
        """Enhance audio: noise, hiss and rumble out, voice level evened (a cleaned copy; the file is not changed)."""
        kind, i, c = self._quick_target(need_video=False)
        if c is None:
            return
        if not c["info"].get("has_audio"):
            self.status.setText(tr("extract_none"))
            return
        self.csel = self.tl.csel = (kind, i)
        self.clean_voice()

    def remove_bg_quick(self):
        kind, i, c = self._quick_target()
        if c is None:
            return
        if kind != "v":
            self.status.setText(tr("bg_main_only"))
            return
        self.remove_background(i)

    def auto_adjust(self):
        """Auto adjust: brightness, contrast and colour set from the clip's own picture."""
        from . import smart
        import numpy as np
        kind, i, c = self._quick_target()
        if c is None:
            return
        lt = max(0.0, min(Q.dur(c) - 0.01, self._t - self.clip_start(c)))
        rgbs = [smart.frame_rgb(c["src"], Q.to_src(c, x)) for x in (lt, Q.dur(c) * 0.25, Q.dur(c) * 0.75)]
        rgbs = [x for x in rgbs if x is not None]
        if not rgbs:
            QMessageBox.warning(self, tr("auto_adjust"), tr("frame_failed"))
            return
        vals = smart.auto_adjust_values(np.concatenate(rgbs, axis=0))
        self.push_undo()
        a = dict(c.get("adj") or {})
        a.update(vals)
        c["adj"] = a
        self._pic_changed()
        if hasattr(self, "_mo_sync"):
            self._mo_sync()
        self.status.setText("\u2714 %s  (%+d / %d%% / %d%%)" % (tr("auto_adjust"), vals["br"] * 100, vals["ct"] * 100,
                                                            vals["sat"] * 100))

    def enhance_visual(self):
        """Enhance visual: cleaner and crisper picture, a little more contrast and colour (press again = off)."""
        kind, i, c = self._quick_target()
        if c is None:
            return
        self.push_undo()
        if c.get("enh"):
            c.pop("enh")
        else:
            c["enh"] = True
        self._pic_changed()
        self.status.setText(tr("enhance_on" if c.get("enh") else "enhance_off"))

    # ------------------------------------------------------------------ auto reframe
    def auto_reframe(self):
        """Auto reframe: a crop box of the new shape (e.g. 16:9 -> 9:16) that follows the subject (the AI person
        model the app has; else the centre)."""
        from . import bgremove as BR
        kind, i, c = self._quick_target()
        if c is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("\u2b1a  " + tr("auto_reframe"))
        lay = QVBoxLayout(dlg)
        ratio = QComboBox()
        for name, r in (("9:16", 9 / 16), ("1:1", 1.0), ("4:5", 4 / 5), ("16:9", 16 / 9), ("4:3", 4 / 3)):
            ratio.addItem(name, (name, r))
        lay.addLayout(h(QLabel(tr("crop_ratio")), ratio))
        follow = QCheckBox(tr("reframe_follow"))
        follow.setChecked(BR.available())
        follow.setEnabled(BR.available())
        if not BR.available():
            follow.setToolTip(tr("reframe_no_ai"))
        lay.addWidget(follow)
        allc = QCheckBox(tr("reframe_all"))
        lay.addWidget(allc)
        shape = QCheckBox(tr("reframe_project"))
        shape.setChecked(True)
        lay.addWidget(shape)
        off = QPushButton(tr("reframe_off"))
        off.setVisible(bool(c.get("reframe")))
        res = {"off": False}
        off.clicked.connect(lambda: (res.update(off=True), dlg.accept()))
        ok = QPushButton(tr("ok"))
        ok.setObjectName("accent")
        ok.clicked.connect(dlg.accept)
        lay.addLayout(h(off, "stretch", ok))
        if dlg.exec() != QDialog.Accepted:
            return
        targets = [x for x in self.clips if not Q.is_blank(x) and x["info"].get("has_video")] if allc.isChecked() else [c]
        if res["off"]:
            self.push_undo()
            for x in targets:
                x.pop("reframe", None)
            self._pic_changed()
            return
        name, r = ratio.currentData()
        jobs = [(x, x["src"], x["in"], x["out"], x["info"].get("width") or 16, x["info"].get("height") or 9,
                 Q.rot_of(x) in (90, 270)) for x in targets]
        use_ai = follow.isChecked()

        def job():
            from . import smart
            out = []
            for x, src, a, b, iw, ih, rotated in jobs:
                rr = 1.0 / r if rotated else r
                wf, hf = smart.reframe_size(iw, ih, rr)
                if use_ai:
                    pts, _ai = smart.track_subject(src, a, b, every=0.5)
                    pts = smart.smooth_track(pts, 2)
                else:
                    pts = [[round(a, 3), 0.5, 0.5]]
                out.append((x, {"w": wf, "h": hf, "ratio": name, "pts": smart.reframe_boxes(pts, wf, hf)}))
            return out

        def done(out):
            QApplication.restoreOverrideCursor()
            self.push_undo()
            for x, rf in out:
                if any(x is y for y in self.clips + self.aclips):
                    x["reframe"] = rf
                    x.pop("crop", None)
            if shape.isChecked():
                k = self.ratio_in.findData(name)
                if k >= 0:
                    self.ratio_in.setCurrentIndex(k)
            self._pic_changed()
            self.status.setText("\u2714 " + tr("reframe_done") % (len(out), name))

        self._bg(job, done, tr("reframe_working"))

    # ------------------------------------------------------------------ multi-camera
    def create_multicam(self):
        """Multi-camera clip: the marked video clips are synced by their sound and become camera angles of one clip;
        switch angles at the playhead with the Multi-camera panel (keys 1-9)."""
        sel = [(k, o) for k, o in self.tl.selection() if k in ("v", "a") and o["info"].get("has_video")
               and not o["info"].get("image")]
        if len(sel) < 2:
            QMessageBox.information(self, tr("multicam"), tr("multicam_need2"))
            return
        ref_k, ref = next(((k, o) for k, o in sel if k == "v"), sel[0])
        others = [o for k, o in sel if o is not ref]
        jobs = [(o["src"], o["in"]) for o in others]
        rsrc, rin = ref["src"], ref["in"]

        def job():
            from . import smart
            return [smart.audio_offset(rsrc, rin, s, t0) for s, t0 in jobs]

        def done(offs):
            QApplication.restoreOverrideCursor()
            live = {id(x) for x in self.clips + self.aclips}
            if id(ref) not in live:
                return
            self.push_undo()
            old = [dict(x) for x in self.clips]
            angles = [{"src": ref["src"], "info": ref["info"], "d": 0.0, "name": tr("camera_n") % 1}]
            synced = 0
            for n, (o, off) in enumerate(zip(others, offs)):
                synced += off is not None
                angles.append({"src": o["src"], "info": o["info"], "d": round(o["in"] + (off or 0.0) - ref["in"], 3),
                               "name": tr("camera_n") % (n + 2)})
            ref["mcam"] = {"id": Q.new_id(), "angles": angles}
            ref["angle"] = 0
            gone = {id(o) for o in others}
            if self.tl.snap:
                self.clips[:] = [x for x in self.clips if id(x) not in gone]
            else:
                self.clips[:] = [Q.make_blank(Q.dur(x)) if id(x) in gone else x for x in self.clips]
            self.aclips[:] = [a for a in self.aclips if id(a) not in gone]
            Q.tidy(self.clips, self.aclips, self.tl.snap)
            self.caps = Q.remap_captions(old, self.clips, self.caps)
            self.tl.msel = set()
            self._seq_changed(keep_player=True)
            self.status.setText("\u2714 " + tr("multicam_done") % (len(angles), synced))
            self.multicam_panel()

        self._bg(job, done, tr("multicam_syncing"))

    def switch_angle(self, k):
        """Cut at the playhead and show camera k from there (the multi-camera clip under the playhead)."""
        t = self.cur_t()
        i, st = Q.locate(self.clips, t)
        if not (0 <= i < len(self.clips)) or not self.clips[i].get("mcam"):
            self.status.setText(tr("multicam_none"))
            return
        c = self.clips[i]
        angles = c["mcam"]["angles"]
        if not (0 <= k < len(angles)) or k == int(c.get("angle") or 0):
            return
        cur = angles[int(c.get("angle") or 0)]
        self.push_undo()
        j = Q.split(self.clips, t)
        piece = self.clips[j] if j >= 0 else c
        a = angles[k]
        ref_in, ref_out = piece["in"] - cur["d"], piece["out"] - cur["d"]
        nin, nout = ref_in + a["d"], ref_out + a["d"]
        full = float(a["info"].get("duration") or 0)
        if nin < -0.05 or nout > full + 0.05:  # that camera did not film this moment
            self._unsnap(self.undo_stack.pop())  # the split goes back too
            self.status.setText(tr("multicam_outside") % a["name"])
            return
        piece.update(src=a["src"], info=a["info"], angle=k)
        piece["in"], piece["out"] = max(0.0, nin), min(full, nout) if full else nout
        self._seq_changed(keep_player=True)  # the timeline did not move: captions stay where they are
        self.status.setText("\U0001F3A5 " + a["name"])

    def multicam_panel(self):
        """Buttons for the camera angles (also keys 1-9 while the panel is active)."""
        i, _st = Q.locate(self.clips, self.cur_t())
        c = self.clips[i] if 0 <= i < len(self.clips) else None
        c = c if c is not None and c.get("mcam") else next((x for x in self.clips if x.get("mcam")), None)
        if c is None:
            QMessageBox.information(self, tr("multicam"), tr("multicam_need2"))
            return
        old = getattr(self, "mcam_dlg", None)
        if old is not None:
            old.close()
        d = self.mcam_dlg = QDialog(self)
        d.setWindowTitle("\U0001F3A5  " + tr("multicam"))
        d.setModal(False)
        lay = QVBoxLayout(d)
        hint = QLabel(tr("multicam_tip"))
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        row = QHBoxLayout()
        for k, a in enumerate(c["mcam"]["angles"]):
            b = QPushButton("%d  %s" % (k + 1, a["name"]))
            b.setMinimumHeight(44)
            b.clicked.connect(lambda _=False, k=k: self.switch_angle(k))
            row.addWidget(b)
            if k < 9:
                sc = QShortcut(QKeySequence(str(k + 1)), d)
                sc.activated.connect(lambda k=k: self.switch_angle(k))
        lay.addLayout(row)
        d.show()

    # ------------------------------------------------------------------ match cut (Ctrl+J)
    def match_cut(self):
        """Match cut: hides jump cuts - the clip after each cut gets a gentle punch-in (every other one), so the
        picture seems to change angle instead of jumping. Works on the cut at the playhead, or all cuts between the
        marked clips. Again on the same cut = off."""
        sel = {id(o) for k, o in self.tl.selection() if k == "v"}
        sts = Q.starts(self.clips)
        if sel:
            cuts = [n for n in range(1, len(self.clips)) if id(self.clips[n]) in sel and id(self.clips[n - 1]) in sel]
        else:
            t = self.cur_t()
            cands = [n for n in range(1, len(self.clips)) if not Q.is_blank(self.clips[n]) and not Q.is_blank(self.clips[n - 1])]
            cuts = [min(cands, key=lambda n: abs(sts[n] - t))] if cands else []
        cuts = [n for n in cuts if self.clips[n]["info"].get("has_video")]
        if not cuts:
            self.status.setText(tr("matchcut_none"))
            return
        self.push_undo()
        on = 0
        for n in cuts:
            c, p = self.clips[n], self.clips[n - 1]
            if c.get("mcut"):  # off again
                c.pop("mcut")
                c.pop("crop", None)
                continue
            if p.get("mcut") and Q.crop_of(p):  # the one before is punched in: this one goes back out
                c["mcut"] = "out"
                c.pop("crop", None)
            else:
                c["mcut"] = "in"
                c["crop"] = [0.06, 0.06, 0.88, 0.88]
            on += 1
        self._pic_changed()
        self.status.setText("\u2714 " + tr("matchcut_done") % on)

    # ------------------------------------------------------------------ record voiceover
    def record_voiceover(self):
        from .recorder import VoiceRecorder
        r = getattr(self, "recorder", None)
        if r is not None and r.isVisible():
            r.raise_()
            return
        r = self.recorder = VoiceRecorder(self, self._proj_dir("audio"))
        r.recorded.connect(self._voice_recorded)
        r.started.connect(self._rec_started)
        r.stopped.connect(self._rec_stopped)
        r.show()

    def _rec_started(self):
        """While recording the timeline plays (silent, so the speakers do not get into the microphone)."""
        self._rec_mute = True
        self.audio.setVolume(0.0)
        for s_ in self._ext_slots():
            s_["out"].setVolume(0.0)
        if self.clips and not self._playing:
            self.toggle_play()

    def _rec_stopped(self):
        self._rec_mute = False
        if self._playing:
            self.toggle_play()
        self._apply_volume()

    def _voice_recorded(self, path, t0):
        """The take goes on the audio track at the playhead where recording started."""
        info = media.probe(path)
        if info["duration"] <= 0.05:
            return
        self.push_undo()
        a = Q.make_aclip(path, info, t0)
        a["voice"] = True
        self.aclips.append(a)
        self._bin_add(path)
        self.csel = self.tl.csel = ("a", len(self.aclips) - 1)
        self._seq_changed(keep_player=True)
        self.status.setText("\u2714 " + tr("rec_added"))

    # ------------------------------------------------------------------ groups (Ctrl+G / Ctrl+Shift+G)
    def group_clips(self):
        """Group: the marked clips are picked and moved together (no nesting)."""
        sel = self.tl.selection()
        if len(sel) < 2:
            self.status.setText(tr("group_need2"))
            return
        self.push_undo()
        g = Q.new_id()
        for _k, o in sel:
            o["grp"] = g
        self.tl.update()
        self.autosave()
        self.status.setText("\u2714 " + tr("grouped") % len(sel))

    def ungroup_clips(self):
        sel = self.tl.selection()
        if not sel and self._sel_clip() is not None:
            sel = [("x", self._sel_clip())]
        gids = {o.get("grp") for _k, o in sel if o.get("grp")}
        if not gids:
            return
        self.push_undo()
        for _k, o in self.tl._pool():
            if o.get("grp") in gids:
                o.pop("grp", None)
        self.tl.update()
        self.autosave()
        self.status.setText("\u2714 " + tr("ungrouped"))

    # ------------------------------------------------------------------ copy / paste attributes
    ATTR_KEYS = {"transform": ("tf", "anim"), "color": ("adj",), "speed": ("speed",), "audio": ("vol", "fi", "fo", "afx")}
    ATTR_KF = {"transform": ("x", "y", "s", "r", "o"), "audio": ("vol",)}

    def copy_attrs(self, kind=None, i=None):
        kind, i, c = self._pick(kind, i)
        if c is None:
            return
        self._attr_clip = copy.deepcopy({k: c.get(k) for k in ("tf", "anim", "adj", "speed", "vol", "fi", "fo", "afx", "kf")})
        self._attr_clip["_d"] = Q.dur(c)
        self.status.setText("\u2714 " + tr("attrs_copied"))

    def paste_attrs(self):
        """Paste attributes (Ctrl+Alt+V): transform, colour, speed and / or audio of the copied clip onto the marked
        clips (or the selected one)."""
        src = getattr(self, "_attr_clip", None)
        if not src:
            self.status.setText(tr("attrs_none"))
            return
        targets = [o for k, o in self.tl.selection() if k in ("v", "a")]
        if not targets and self._sel_clip() is not None:
            targets = [self._sel_clip()]
        if not targets:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("paste_attrs"))
        lay = QVBoxLayout(dlg)
        boxes = {}
        for g in ("transform", "color", "speed", "audio"):
            cb = QCheckBox(tr("attr_" + g))
            cb.setChecked(True)
            lay.addWidget(cb)
            boxes[g] = cb
        ok = QPushButton(tr("paste"))
        ok.setObjectName("accent")
        ok.clicked.connect(dlg.accept)
        lay.addWidget(ok)
        if dlg.exec() != QDialog.Accepted:
            return
        self._paste_attrs_to(targets, [g for g, cb in boxes.items() if cb.isChecked()])

    def _paste_attrs_to(self, targets, groups):
        src = self._attr_clip
        self.push_undo()
        old = [dict(x) for x in self.clips]
        main_ids = {id(c) for c in self.clips}
        for o in targets:
            is_main = id(o) in main_ids
            for g in groups:
                if g == "transform" and not (o.get("vt") and o["info"].get("has_video")):
                    continue  # position / scale / rotation only for layers
                if g == "color" and not o["info"].get("has_video"):
                    continue
                if g == "speed" and not is_main:
                    continue  # speed changes work on the main track
                for k in self.ATTR_KEYS[g]:
                    if src.get(k) is None:
                        o.pop(k, None) if k != "vol" else None
                    else:
                        o[k] = copy.deepcopy(src[k])
                d = Q.dur(o)
                for k in self.ATTR_KF.get(g, ()):
                    pts = (src.get("kf") or {}).get(k)
                    kf = o.setdefault("kf", {})
                    if pts:
                        kf[k] = [list(p) for p in copy.deepcopy(pts) if p[0] <= d + 1e-3] or [list(pts[0])]
                    else:
                        kf.pop(k, None)
                    if not kf:
                        o.pop("kf", None)
                for k in ("fi", "fo"):
                    if o.get(k):
                        o[k] = min(o[k], d / 2)
        if "speed" in groups:
            Q.tidy(self.clips, self.aclips, self.tl.snap)
            self.caps = Q.remap_captions(old, self.clips, self.caps)
        self.view._adj_cache = (None, None)
        self.__dict__.get("_vt_adj", {}).clear()
        self._seq_changed(keep_player=True)
        self.status.setText("\u2714 " + tr("attrs_pasted") % len(targets))

    # ------------------------------------------------------------------ markers (M)
    MK_COLORS = ["#00E5FF", "#FF5252", "#FFD600", "#5BFF3A", "#B388FF", "#FF9100"]

    def _markers(self):
        return self.ov.setdefault("markers", [])

    def clip_start(self, c):
        for n, x in enumerate(self.clips):
            if x is c:
                return Q.starts(self.clips)[n]
        return float(c.get("start", 0.0))

    def add_marker(self, on_clip=None):
        """M: a marker at the playhead - on the selected clip when the playhead is on it (it moves with the clip),
        else on the timeline ruler."""
        t = self.cur_t()
        c = self._sel_clip() if (on_clip is None and self.focus_kind == "clip") or on_clip else None
        if c is not None:
            s0 = self.clip_start(c)
            if s0 - 1e-3 <= t <= s0 + Q.dur(c) + 1e-3:
                self.push_undo()
                c.setdefault("mk", []).append({"st": round(Q.to_src(c, t - s0), 3), "color": self.MK_COLORS[0]})
                self.tl.update()
                self.autosave()
                self.status.setText("\u2714 " + tr("marker_added"))
                return
        self.push_undo()
        mks = self._markers()
        mks.append({"t": round(self.tl.frame_t(t), 3), "d": 0.0, "name": "",
                    "color": self.MK_COLORS[len(mks) % len(self.MK_COLORS)]})
        mks.sort(key=lambda m: m["t"])
        self.tl.markers = mks
        self.tl.update()
        self.autosave()
        self.status.setText("\u2714 " + tr("marker_added"))

    def edit_marker(self, n):
        mks = self._markers()
        if not (0 <= n < len(mks)):
            return
        m = mks[n]
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("marker"))
        g = QGridLayout(dlg)
        name = QLineEdit(m.get("name", ""))
        col = QComboBox()
        for cc in self.MK_COLORS:
            pm = QPixmap(14, 14)
            pm.fill(QColor(cc))
            col.addItem(QIcon(pm), cc, cc)
        col.setCurrentIndex(max(0, col.findData(m.get("color"))))
        ln = QDoubleSpinBox()
        ln.setRange(0.0, 36000.0)
        ln.setDecimals(2)
        ln.setSuffix(" s")
        ln.setValue(float(m.get("d") or 0.0))
        ln.setToolTip(tr("marker_len_tip"))
        for r_, (lab, w2) in enumerate(((tr("name"), name), (tr("color"), col), (tr("marker_len"), ln))):
            g.addWidget(QLabel(lab), r_, 0)
            g.addWidget(w2, r_, 1)
        rm = QPushButton("\U0001F5D1 " + tr("delete"))
        ok = QPushButton(tr("ok"))
        ok.setObjectName("accent")
        res = {"del": False}
        rm.clicked.connect(lambda: (res.update(rm=True), dlg.accept()))
        ok.clicked.connect(dlg.accept)
        g.addWidget(rm, 3, 0)
        g.addWidget(ok, 3, 1)
        if dlg.exec() != QDialog.Accepted:
            return
        self.push_undo()
        if res.get("rm"):
            del mks[n]
            self.tl.mk_sel = None
        else:
            m.update(name=name.text().strip()[:60], color=col.currentData(), d=round(ln.value(), 3))
        self.tl.update()
        self.autosave()

    def delete_marker(self, n):
        mks = self._markers()
        if 0 <= n < len(mks):
            self.push_undo()
            del mks[n]
            self.tl.mk_sel = None
            self.tl.update()
            self.autosave()

    def clear_clip_markers(self, kind, i):
        kind, i, c = self._pick(kind, i)
        if c is not None and c.get("mk"):
            self.push_undo()
            c.pop("mk")
            self.tl.update()
            self.autosave()

    # ------------------------------------------------------------------ keyframes: graph editor (Alt+K)
    def toggle_kf_graph(self):
        from .kfgraph import KeyframeGraph
        g = getattr(self, "kf_graph", None)
        if g is None:
            g = self.kf_graph = KeyframeGraph(self)
        if g.isVisible():
            g.hide()
        else:
            g.set_clip(self._sel_clip())
            g.show()
            g.raise_()

    def _kf_graph_follow(self, reset=False):
        g = getattr(self, "kf_graph", None)
        if g is not None and g.isVisible():
            if reset or g.view.clip is not self._sel_clip():
                g.set_clip(self._sel_clip())
            else:
                g.follow()

    def kf_changed(self):
        """A keyframe changed in the graph editor: player, timeline and Details follow."""
        if self.clips or self.aclips:
            self.view.vlayers = self._vt_layers(self._t)
        self._apply_volume()
        self.view.update()
        self.tl.update()
        if hasattr(self, "_mo_sync"):
            self._mo_sync()
        self.autosave()

    def toggle_vol_key(self):
        """\u25c6 next to the volume: a volume keyframe at the playhead on the selected clip (or remove it)."""
        from . import motion as M
        c = self._sel_clip()
        if c is None:
            return
        lt = self._t - self.clip_start(c)
        if not (-1e-3 <= lt <= Q.dur(c) + 1e-3):
            self.status.setText(tr("kf_outside"))
            return
        self.push_undo()
        added = M.toggle_key(c, "vol", max(0.0, min(Q.dur(c), lt)))
        self.kf_changed()
        self._kf_graph_follow(reset=True)
        if hasattr(self, "zoom"):
            self._zoom_sync(self.tl.pps)
        self.status.setText(tr("kf_added" if added else "kf_removed"))

    # ------------------------------------------------------------------ compound clip opened in its own tab
    def open_compound(self, kind, i):
        """Double click on a compound clip: its inside opens in a new timeline tab; going back renders it again."""
        lst = self.clips if kind == "v" else self.aclips
        if not (0 <= i < len(lst)) or not lst[i].get("compound"):
            return
        c = lst[i]
        parent = self.timelines[self.tl_cur]
        for n, t in enumerate(self.timelines):
            ns = t.get("nest") or {}
            if ns.get("cid") == c["id"] and ns.get("parent") == parent["id"]:
                self.switch_timeline(n)
                return
        kp = c["compound"]
        lead = float(kp.get("main_at") or 0.0)
        clips = ([Q.make_blank(lead)] if lead > 0.02 else []) + copy.deepcopy(kp.get("main") or [])
        if not any(not Q.is_blank(x) for x in clips):
            clips = [Q.make_blank(float(kp.get("len") or 1.0))]
        data = self._tl_empty()
        data.update(clips=clips, aclips=copy.deepcopy(kp.get("aclips") or []))
        name = "\u29c9 " + os.path.splitext(os.path.basename(c["src"]))[0]
        entry = self._tl_new_entry(name, data)
        entry["nest"] = {"parent": parent["id"], "cid": c["id"], "sig": json.dumps([data["clips"], data["aclips"]])}
        self.timelines.append(entry)
        self.switch_timeline(len(self.timelines) - 1)
        self.status.setText(tr("compound_opened"))

    def _nest_leaving(self, entry):
        """Leaving a compound clip's tab: when its inside changed, the compound clip is made again."""
        ns = entry.get("nest")
        if not ns:
            return
        sig = json.dumps([self.clips, self.aclips])
        if sig == ns.get("sig"):
            return
        ns["sig"] = sig
        clips, aclips = copy.deepcopy(self.clips), copy.deepcopy(self.aclips)
        lead = Q.dur(clips[0]) if clips and Q.is_blank(clips[0]) else 0.0
        main = [x for x in (clips[1:] if lead else clips)]
        while main and Q.is_blank(main[-1]):
            main.pop()
        T = max(0.1, Q.total(clips, aclips))
        sub = copy.deepcopy(clips) or [Q.make_blank(T)]
        rest = T - Q.main_total(sub)
        if rest > 0.02:
            sub.append(Q.make_blank(rest))
        has_video = any(not Q.is_blank(x) and x["info"].get("has_video") for x in clips) or \
            any(a.get("vt") and a["info"].get("has_video") for a in aclips)
        keep = {"main": main, "main_at": round(lead, 4), "aclips": copy.deepcopy(aclips), "len": round(T, 4)}
        folder, name = self._compound_dir()
        out = os.path.join(folder, name + (".mp4" if has_video or main else ".m4a"))
        job = self._render_job(sub, aclips, T, out, has_video or bool(main))
        b = Bridge(self)
        self.status.setText("\u29c9 " + tr("compound_making"))

        def done(info):
            self._nest_apply(ns, keep, out, info, T)

        b.done.connect(done)
        b.failed.connect(lambda m: QMessageBox.warning(self, tr("compound_clip"), m))
        self._bridges = getattr(self, "_bridges", []) + [b]
        run_bg(job, b)

    def _nest_apply(self, ns, keep, out, info, T):
        """The new compound file is ready: the compound clip in its timeline shows it (same place, new length)."""
        pe = next((t for t in self.timelines if t["id"] == ns["parent"]), None)
        if pe is None:
            return
        cur = pe is self.timelines[self.tl_cur]
        d = self._tl_pack() if cur else pe["data"]
        if d is None:
            return
        target = next((x for x in d["clips"] + d["aclips"] if x.get("id") == ns["cid"]), None)
        if target is None:
            self.status.setText("\u26a0 " + tr("compound_changed"))
            return
        if cur:
            self.push_undo()
        old = [dict(x) for x in d["clips"]]
        target.update(src=out, info=info, root=Q.new_id(), compound=keep)
        target["in"], target["out"] = 0.0, min(float(info.get("duration") or T), T)
        d["caps"][:] = Q.remap_captions(old, d["clips"], d["caps"])
        if cur:
            self._seq_changed(keep_player=True)
        self.autosave()
        self.status.setText("\u2714 " + tr("compound_updated"))

    def delete_marked(self):
        """Delete every marked clip, layer, sound and caption (magnet off: the main track keeps the gaps)."""
        sel = self.tl.selection()
        if not sel:
            return
        self.push_undo()
        gone = {id(o) for _, o in sel
                if not ((o in self.clips and self._track_locked("main")) or
                        (o in self.aclips and self._track_locked(("v%d" % int(o["vt"])) if o.get("vt") else ("sfx" if o.get("sfx") else "ext"))))}
        if not gone:
            self.status.setText("🔒 Track is locked")
            return
        sts = Q.starts(self.clips)
        audio_ranges = []
        ov_vts = set()
        for idx, c in enumerate(self.clips):
            if id(c) in gone and not c["info"].get("has_video") and c["info"].get("has_audio"):
                audio_ranges.append((sts[idx], sts[idx] + Q.dur(c)))
        for a in self.aclips:
            if id(a) in gone:
                if a.get("vt"):
                    ov_vts.add(int(a["vt"]))
                elif a["info"].get("has_audio"):
                    audio_ranges.append((a["start"], a["start"] + Q.dur(a)))
        if self.tl.snap:
            self.clips[:] = [c for c in self.clips if id(c) not in gone]
        else:
            self.clips[:] = [Q.make_blank(Q.dur(c)) if id(c) in gone else c for c in self.clips]
        self.aclips[:] = [a for a in self.aclips if id(a) not in gone]
        # Also delete every marked Effect ('fx') and Text/Sticker Layer ('layer')!
        fx_changed = False
        lay_changed = False
        if self.ov.get("fx"):
            before_fx = len(self.ov["fx"])
            self.ov["fx"] = [e for e in self.ov["fx"] if id(e) not in gone]
            fx_changed = len(self.ov["fx"]) != before_fx
        if self.ov.get("layers"):
            before_l = len(self.ov["layers"])
            self.ov["layers"] = [l for l in self.ov["layers"] if id(l) not in gone]
            lay_changed = len(self.ov["layers"]) != before_l
        if self.tl.snap:
            for vt in ov_vts:
                if not self._track_locked("v%d" % vt):
                    Q.close_video_track_gaps(self.clips, self.aclips, vt)
        caps = [c for c in self.caps if id(c) not in gone]
        Q.tidy(self.clips, self.aclips, self.tl.snap and not self._track_locked("main"))
        self.caps = self._drop_caps_in_ranges(audio_ranges, caps)
        self.tl.msel = set()
        self.tl.isel = None
        self.csel = self.tl.csel = ("", -1)
        self.sel = -1
        self.cur_layer = None
        self.focus_kind = "cap"
        if fx_changed and hasattr(self, "fx_refresh"):
            self.fx_refresh()
        if lay_changed and hasattr(self, "_layers_refresh"):
            self._layers_refresh()
        if not self.clips:
            self.cur_i = -1
            self.player.stop()
            self.player_src = None
            self.view.frame = None
        if not self.clips and not self.aclips:
            self._play_wanted = False
            self.view.has_media = False
        self.status.setText("✔ " + tr("deleted_n") % len(sel))
        self._seq_changed()

    def compound_toggle(self):
        """The toolbar button: a compound clip picked = break it apart, else make one of the marked clips."""
        c = self._sel_clip()
        if not self.tl.selection() and c is not None and c.get("compound"):
            self.break_compound()
        else:
            self.compound_clip()

    def _compound_dir(self):
        if self.pid is None:
            self.pid = projects.new_id()
            if not self.pname:
                self.pname = os.path.splitext(os.path.basename(self.media_path or "Project"))[0]
        d = os.path.join(PROJECTS, self.pid, "compound")
        os.makedirs(d, exist_ok=True)
        n = 1
        while os.path.exists(os.path.join(d, "Compound clip %d.mp4" % n)) or \
                os.path.exists(os.path.join(d, "Compound clip %d.m4a" % n)):
            n += 1
        return d, "Compound clip %d" % n

    def compound_clip(self):
        """Compound clip (CapCut, Alt+G): the marked clips (main track, layers, sounds) become ONE clip - made into a
        video file of exactly what they show and play together, so it moves, cuts, speeds up and exports like any clip.
        The pieces are kept inside it: Break compound clip (Alt+Shift+G) puts them back."""
        if getattr(self, "_compounding", False):
            return
        sel = [(k, o) for k, o in self.tl.selection() if k in ("v", "a")]
        if len(sel) < 2:
            QMessageBox.information(self, tr("compound_clip"), tr("compound_need2"))
            return
        marked = {id(o) for _, o in sel}
        ix = {id(c): n for n, c in enumerate(self.clips)}
        sts = Q.starts(self.clips)
        mi = sorted(ix[id(o)] for k, o in sel if k == "v")
        if mi and any(not Q.is_blank(self.clips[n]) and id(self.clips[n]) not in marked for n in range(mi[0], mi[-1] + 1)):
            QMessageBox.information(self, tr("compound_clip"), tr("compound_gap"))
            return
        ac = [o for k, o in sel if k == "a"]
        spans = [(sts[n], sts[n] + Q.dur(self.clips[n])) for n in mi] + [(a["start"], a["start"] + Q.dur(a)) for a in ac]
        T0, T1 = min(s for s, _ in spans), max(e for _, e in spans)
        T = T1 - T0
        main = copy.deepcopy(self.clips[mi[0]:mi[-1] + 1]) if mi else []
        main_at = (sts[mi[0]] - T0) if mi else 0.0
        sub = ([Q.make_blank(main_at)] if main_at > 0.02 else []) + copy.deepcopy(main)
        rest = T - Q.main_total(sub)
        if rest > 0.02 or not sub:
            sub.append(Q.make_blank(max(0.1, rest)))
        sub_a = copy.deepcopy(ac)
        for a in sub_a:
            a["start"] = round(a["start"] - T0, 4)
        has_video = bool(mi) or any(a.get("vt") and a["info"].get("has_video") for a in ac)
        folder, name = self._compound_dir()
        out = os.path.join(folder, name + (".mp4" if has_video else ".m4a"))
        keep = {"main": main, "main_at": round(main_at, 4), "aclips": sub_a, "len": round(T, 4)}
        job_info = dict(sel=sel, mi=mi, T0=T0, T=T, keep=keep, out=out, has_video=has_video)
        job = self._render_job(sub, sub_a, T, out, has_video)
        self._compounding = True
        self.status.setText("⧉ " + tr("compound_making"))
        b = Bridge(self)

        def done(info):
            self._compounding = False
            self._compound_apply(job_info, info)

        def failed(msg):
            self._compounding = False
            self.status.setText("")
            QMessageBox.warning(self, tr("compound_clip"), msg)
        b.done.connect(done)
        b.failed.connect(failed)
        self._bridges = getattr(self, "_bridges", []) + [b]
        run_bg(job, b)

    def _render_job(self, sub, sub_a, T, out, has_video):
        """A background job that renders a small edit (main track sub + layers / sounds sub_a, length T) into the
        file out, at the project's frame size and rate - what a compound clip is made of. Returns the job."""
        W, H = self.canvas()
        W, H = Q._even(W), Q._even(H)
        fps = float((self.info or {}).get("fps") or 30)
        fit = self.fit if ((self.info or {}).get("has_video") and self.ratio != "original") else "fit"

        def job():
            from .paths import tool
            from . import bgremove as BR
            if BR.missing(sub):
                BR.ensure(sub, lambda f, m="": None, None)
            args, fc, _ = Q.build_graph(sub, sub_a, W, H, fps, bg="#000000", fast=True, fit=fit)
            if not has_video:
                fc = fc.replace("[vseq]", "[vnull]") + ";[vnull]nullsink"
            half_cores = str(max(1, (os.cpu_count() or 4) // 2))
            hw = media.gpu_encoder() if has_video else None
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | (0x00004000 if os.name == "nt" else 0)

            def _run_enc(use_hw):
                cmd = [tool("ffmpeg"), "-nostdin", "-y", "-v", "error",
                       "-threads", half_cores, "-filter_complex_threads", half_cores] + args + ["-filter_complex", fc]
                if has_video:
                    venc = media.hw_venc(use_hw, fast=True, quality="high") if use_hw else [
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "17", "-pix_fmt", "yuv420p"]
                    cmd += ["-map", "[vseq]", "-map", "[aseq]"] + venc + ["-r", "%.3f" % fps, "-movflags", "+faststart"]
                else:
                    cmd += ["-map", "[aseq]"]
                cmd += ["-c:a", "aac", "-b:a", "192k", "-t", "%.3f" % T, out]
                cmd = media.safe_ffmpeg_cmd(cmd, TEMP, "compound_graph.txt")
                return subprocess.run(cmd, capture_output=True, creationflags=flags)

            r = _run_enc(hw)
            if r.returncode != 0 and hw:
                r = _run_enc(None)
            if r.returncode != 0:
                raise RuntimeError(r.stderr.decode("utf-8", "replace")[-600:])
            return media.probe(out)
        return job

    def _compound_apply(self, j, info):
        """The compound file is ready: the marked clips go, the compound clip takes their place."""
        sel, T0, T = j["sel"], j["T0"], j["T"]
        live = {id(c) for c in self.clips} | {id(a) for a in self.aclips}
        if any(id(o) not in live for _, o in sel):  # the edit changed meanwhile (undo, delete...): nothing is lost
            self.status.setText("⚠ " + tr("compound_changed"))
            return
        self.push_undo()
        marked = {id(o) for _, o in sel}
        old = [dict(x) for x in self.clips]
        sts = Q.starts(self.clips)
        ix = {id(c): n for n, c in enumerate(self.clips)}
        mi = sorted(ix[id(o)] for k, o in sel if k == "v")
        comp = Q.make_clip(j["out"], info)
        comp["out"] = min(comp["out"], T) if comp["out"] > 0.1 else T
        comp["compound"] = j["keep"]
        inside, outside = [], self.caps
        if mi:  # captions on the main-track pieces go into the compound with their picture
            M0, M1 = sts[mi[0]], sts[mi[-1]] + Q.dur(self.clips[mi[-1]])
            inside = [c for c in self.caps if M0 <= (c["s"] + c["e"]) / 2 < M1]
            outside = [c for c in self.caps if not (M0 <= (c["s"] + c["e"]) / 2 < M1)]
        self.aclips[:] = [a for a in self.aclips if id(a) not in marked]
        new_start, kind = None, "v"
        if mi:
            span = sts[mi[-1]] + Q.dur(self.clips[mi[-1]]) - sts[mi[0]]
            if self.tl.snap:
                self.clips[mi[0]:mi[-1] + 1] = [comp]
                new_start = sts[mi[0]]
            else:
                self.clips[mi[0]:mi[-1] + 1] = [Q.make_blank(span)]
                Q.tidy(self.clips, self.aclips, False)
                for t0 in (T0, sts[mi[0]]):
                    if Q.place(self.clips, comp, t0):
                        new_start = t0
                        break
        if new_start is None:  # only layers / sounds marked (or no room): on a video track (a sound: the audio track)
            a = Q.make_aclip(comp["src"], info, T0)
            a["out"] = comp["out"]
            a["compound"] = comp["compound"]
            if j["has_video"]:
                vts = [int(o["vt"]) for k, o in sel if k == "a" and o.get("vt")]
                k = min(vts) if vts else 1
                while any(b.get("vt") == k and b["start"] < T0 + T - 0.02 and T0 < b["start"] + Q.dur(b) - 0.02
                          for b in self.aclips):
                    k += 1
                a["vt"] = k
            self.aclips.append(a)
            comp, kind, new_start = a, "a", T0
        Q.tidy(self.clips, self.aclips, self.tl.snap)
        caps = Q.remap_captions(old, self.clips, outside) if mi else list(self.caps)
        sh = new_start - T0
        for c in inside:  # same moment of the compound's picture
            c = copy.deepcopy(c)
            C.retime(c, c["s"] + sh, c["e"] + sh)
            caps.append(c)
        self.caps = sorted(caps, key=lambda c: c["s"])
        self.tl.msel = set()
        k = (self.clips if kind == "v" else self.aclips).index(comp)
        self.csel = self.tl.csel = (kind, k)
        self.focus_kind = "clip"
        self.status.setText("✔ " + tr("compound_done"))
        self._seq_changed(keep_player=True)

    def break_compound(self, kind=None, i=None):
        """Break compound clip (Alt+Shift+G): the pieces inside come back where the compound clip is now."""
        kind, i, c = self._pick(kind, i)
        if c is None or not c.get("compound"):
            return
        kp = c["compound"]
        self.push_undo()
        old = [dict(x) for x in self.clips]
        sts = Q.starts(self.clips)
        here = sts[i] if kind == "v" else c["start"]
        base = here - c["in"]  # where the compound's own time 0 is on the timeline
        main = copy.deepcopy(kp.get("main") or [])
        for m in main:
            m["id"] = Q.new_id()
        inside, outside = [], self.caps
        if kind == "v":
            e0, e1 = here, here + Q.dur(c)
            inside = [x for x in self.caps if e0 <= (x["s"] + x["e"]) / 2 < e1]
            outside = [x for x in self.caps if not (e0 <= (x["s"] + x["e"]) / 2 < e1)]
        if kind == "v":
            if self.tl.snap or not main:
                self.clips[i:i + 1] = main if main else ([] if self.tl.snap else [Q.make_blank(Q.dur(c))])
                base = here - kp.get("main_at", 0.0) if main else base
            else:
                self.clips[i] = Q.make_blank(Q.dur(c))
                Q.tidy(self.clips, self.aclips, False)
                t, ok = base + kp.get("main_at", 0.0), True
                for m in main:
                    if not m.get("blank") and not Q.place(self.clips, m, max(0.0, t)):
                        ok = False
                    t += Q.dur(m)
                if not ok:  # no room at the old times: back to back where the compound was
                    mine = {id(m) for m in main}
                    self.clips[:] = [x for x in self.clips if id(x) not in mine]
                    k = next((n for n, x in enumerate(Q.starts(self.clips)) if x >= here - 1e-3), len(self.clips))
                    self.clips[k:k] = main
                    base = Q.starts(self.clips)[k] - kp.get("main_at", 0.0)
        else:
            del self.aclips[i]
            t = base + kp.get("main_at", 0.0)
            for m in main:  # the main-track pieces of a compound on a video track come back as layers
                if not m.get("blank"):
                    a = dict(m, start=round(max(0.0, t), 4), vt=int(c.get("vt") or 1))
                    for x in ("trans", "trans_d"):
                        a.pop(x, None)
                    self.aclips.append(a)
                t += Q.dur(m)
        for a in copy.deepcopy(kp.get("aclips") or []):
            a["id"] = Q.new_id()
            a["start"] = round(max(0.0, base + a["start"]), 4)
            if a.get("vt"):
                k = int(a["vt"])
                while any(b.get("vt") == k and b["start"] < a["start"] + Q.dur(a) - 0.02 and
                          a["start"] < b["start"] + Q.dur(b) - 0.02 for b in self.aclips):
                    k += 1
                a["vt"] = k
            self.aclips.append(a)
        Q.tidy(self.clips, self.aclips, self.tl.snap)
        if kind == "v":
            caps = Q.remap_captions(old, self.clips, outside)
            for x in inside:  # each caption stays on the same picture
                x = copy.deepcopy(x)
                u = Q.to_src(c, x["s"] - here)
                v = Q.to_src(c, x["e"] - here)
                C.retime(x, base + u, base + v)
                caps.append(x)
            self.caps = sorted(caps, key=lambda x: x["s"])
        self.tl.msel = set()
        self.csel = self.tl.csel = ("", -1)
        self.focus_kind = "cap"
        self.status.setText("✔ " + tr("uncompound_done"))
        self._seq_changed(keep_player=True)

    def _ratio_changed(self, *_):
        k = self.ratio_in.currentData()
        self.ratio = k
        self.fit = self.fit_in.currentData() or "blur"
        has_video = bool(self.info and self.info["has_video"])
        self.fit_in.setVisible(has_video and k != "original")
        self.view.fit = self.fit if (has_video and k != "original") else "fit"
        self.view.set_canvas(*self.canvas())
        self.update_preview()
        if not getattr(self, "_loading", False) and (self.clips or self.aclips):
            self.autosave()

    def canvas(self):
        """Output frame size: the first video's size, or the picked ratio (Shorts: 9:16, 1:1, 4:5...)."""
        r = dict(RATIOS).get(getattr(self, "ratio", "original"))
        if self.info and self.info["has_video"]:
            if not r:
                return self.info["width"], self.info["height"]
            short = min(self.info["width"], self.info["height"]) or 1080
            k = short / min(r)  # keep the video's sharpness: same short side
            return Q._even(r[0] * k), Q._even(r[1] * k)
        return r or (1920, 1080)

    def duration(self):
        return Q.video_total(self.clips, self.aclips) if (self.clips or self.aclips) else 0.0

    def _past_main(self, t):
        return bool(self.clips or self.aclips) and (not self.clips or t >= Q.main_total(self.clips) - 1e-3)

    def _gap_enter(self, t):
        """Past the end of the main track (or audio/overlay timeline): black under upper layers, clock runs."""
        import time as _tm
        self.player.pause()
        self._gap = (_tm.monotonic(), t) if self._playing else None
        W, H = self.canvas()
        blk = getattr(self, "_black_img", None)
        if blk is None or blk.size() != QSize(W // 4, H // 4):
            blk = self._black_img = QImage(max(2, W // 4), max(2, H // 4), QImage.Format_RGB32)
            blk.fill(QColor(0, 0, 0))
        self.view.set_frame(blk)
        self._sync_vtracks(t)
        self._mo_tick()
        self.view.update()

    # ------------------------------------------------------------------ playback
    def _on_frame(self, frame):
        from .playback_optimizer import PLAYBACK_OPT
        import time as _tm
        target_fps = float((self.info or {}).get("fps") or 30.0)
        if frame.isValid():
            # Late-frame drop guard during playback: avoid redundant QVideoFrame->QImage
            # conversions faster than display/FX budget so audio stays locked in sync.
            if self._playing:
                now = _tm.monotonic()
                has_fx = bool(getattr(self.view, "fx_items", None))
                min_dt = 0.028 if has_fx else 0.015
                last_t = getattr(self, "_last_frame_mono", 0.0)
                if (now - last_t) < min_dt:
                    PLAYBACK_OPT.record_frame(target_fps=target_fps, dropped=True)
                    return
                self._last_frame_mono = now
            PLAYBACK_OPT.record_frame(target_fps=target_fps, dropped=False)
            bgrm = self.view.bgrm is not None or (0 <= getattr(self, "cur_i", -1) < len(self.clips) and
                                                  self.clips[self.cur_i].get("bgrm"))
            fp = self._fp()
            if fp.enabled and not bgrm:
                # convert, shrink and colour on a worker thread: the UI thread only hands the frame over
                fp.submit("main", self._main_job(QVideoFrame(frame)))
                return
            img = frame.toImage()
            self.view.set_frame(img)
            if bgrm:
                self._bgrm_frame(img)
        else:
            PLAYBACK_OPT.record_frame(target_fps=target_fps, dropped=True)

    def _on_state(self, s):
        playing = (s == QMediaPlayer.PlayingState) or (self._playing and self._gap is not None)
        self.view.playing = self._playing
        self.play_btn.setText("❚❚" if playing else "▶")
        if playing:
            if not self.tick.isActive():
                self.tick.start()
        else:
            self.tick.stop()
            self._on_tick()

    def _player_is_current(self):
        src = self.player.source().toLocalFile()
        return bool(src) and self.player_src is not None and             os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(self.player_src))

    def _on_status(self, st):
        if not self._player_is_current():
            return  # a late signal of the file shown before
        if st in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia) and self._pending is not None:
            pos, play = self._pending
            self._pending = None
            if self.player.playbackState() == QMediaPlayer.StoppedState:
                self.player.pause()
            self.player.setPosition(int(pos * 1000))
            if play:
                self._apply_volume()
                self.player.play()
        elif st == QMediaPlayer.LoadedMedia and self.player.playbackState() == QMediaPlayer.StoppedState:
            self.player.pause()  # paused (not stopped) = Qt shows the frame and later seeks
        elif st == QMediaPlayer.EndOfMedia and self._playing and self._pending is None:
            self._next_clip()

    @property
    def _playing(self):
        return self._play_wanted

    def _go(self, i, src_t, play):
        """Show clip i at src_t (seconds in its file)."""
        if not (0 <= i < len(self.clips)):
            return
        c = self.clips[i]
        self.cur_i = i
        if Q.is_dark(c):  # a gap in the main track (or a clip switched off): black, the clock runs
            self._gap_enter(Q.starts(self.clips)[i] + (src_t - c["in"]) if play else self._t)
            return
        if (c.get("info") or {}).get("image"):
            # Still image on V1 (e.g. PNG/JPG photo or AI Red/Evidence-Board background):
            # display image directly and drive playback via monotonic wall clock (QMediaPlayer cannot play PNGs!)
            import time as _tm
            self.player.pause()
            self._pending = None
            t_now = Q.starts(self.clips)[i] + (src_t - c["in"]) / Q.speed(c) if play else self._t
            self._gap = (_tm.monotonic(), t_now) if self._playing else None
            cache = self.__dict__.setdefault("_v1_img_cache", {})
            img = cache.get(c["src"])
            if img is None:
                img = QImage(c["src"])
                if not img.isNull():
                    if len(cache) > 16:
                        cache.clear()
                    cache[c["src"]] = img
            if not img.isNull():
                self.view.set_frame(img)
            self._sync_vtracks(t_now)
            self._mo_tick()
            self.view.update()
            return
        self._apply_volume()
        from .media_proxy import PROXY_ENGINE
        play_src = PROXY_ENGINE.proxy_for(c["src"])
        if play_src != self.player_src:
            self.player_src = play_src
            self.view.frame = None
            self._pending = (src_t, play)
            self.player.setSource(QUrl.fromLocalFile(play_src))
        else:
            if self._pending is not None:
                self._pending = (src_t, play)
                return
            if self.player.playbackState() == QMediaPlayer.StoppedState:
                self.player.pause()
            self.player.setPosition(int(src_t * 1000))
            if play and self.player.playbackState() != QMediaPlayer.PlayingState:
                self.player.play()
            elif not play and self.player.playbackState() == QMediaPlayer.PlayingState:
                self.player.pause()

    def _main_proxy_check(self):
        """While a long main-track clip plays: once its light edit copy is ready, the player moves to it (checked
        about once a second), so it stops decoding the full-size file. Before, that happened only at the next
        clip or seek."""
        import time as _tm
        now = _tm.monotonic()
        if now - getattr(self, "_px_check_at", 0.0) < 1.0:
            return
        self._px_check_at = now
        c = self.clips[self.cur_i]
        if (c.get("info") or {}).get("image") or not c.get("src"):
            return
        from .media_proxy import PROXY_ENGINE
        px = PROXY_ENGINE.proxy_for(c["src"])
        if px != self.player_src:
            pos = self.player.position() / 1000.0
            if c["in"] - 0.05 <= pos <= c["out"]:
                self.player_src = px  # the last picture stays on screen until the edit copy's first frame
                self._pending = (pos, True)
                self.player.setSource(QUrl.fromLocalFile(px))

    def _apply_volume(self):
        if 0 <= self.cur_i < len(self.clips):
            c = self.clips[self.cur_i]
            g = c["vol"]
            if c.get("kf") or c.get("fi") or c.get("fo"):  # volume keyframes / fades follow the playhead
                from . import motion as M
                lt = self._t - Q.starts(self.clips)[self.cur_i]
                g = M.gain_at(c, max(0.0, lt), Q.dur(c))
            if getattr(self, "_rec_mute", False):
                g = 0.0
            self.audio.setVolume(min(1.0, g) * self._tvol("main"))
            sp = Q.speed(c) * getattr(self, "_preview_speed", 1.0)
            if abs(self.player.playbackRate() - sp) > 1e-3:
                self.player.setPlaybackRate(sp)

    def _sync_vtracks(self, t):
        """The video tracks in the player: one hidden player per track follows the timeline (its sound too),
        pictures come from a cache + instant poster fallback so track switches never flash black."""
        import time as _tm
        pool = self.__dict__.setdefault("_vt_players", {})
        stills = self.__dict__.setdefault("_vt_stills", {})
        used = set()
        playing = self._playing

        def _same_url(pl_obj):
            cur = pl_obj["player"].source().toLocalFile()
            tgt = pl_obj.get("play") or pl_obj.get("src") or ""
            return bool(cur and tgt and os.path.normcase(os.path.abspath(cur)) == os.path.normcase(os.path.abspath(tgt)))

        def _finish_pending(pl_obj):
            pos, pl_obj["pending"] = pl_obj["pending"], None
            mp_obj = pl_obj["player"]
            if pos > 0.04:
                if mp_obj.playbackState() == QMediaPlayer.StoppedState:
                    mp_obj.pause()
                mp_obj.setPosition(int(pos * 1000))
            if self._playing:
                mp_obj.play()
            elif mp_obj.playbackState() == QMediaPlayer.PlayingState:
                mp_obj.pause()

        for a in Q.vt_at(self.aclips, t):
            if a["info"].get("image"):
                if a["src"] not in stills:
                    stills[a["src"]] = QImage(a["src"])
                continue
            k = int(a["vt"])
            used.add(k)
            pl = pool.get(k)
            if pl is None:
                pl = {"player": QMediaPlayer(self), "audio": QAudioOutput(self), "sink": QVideoSink(self),
                      "src": None, "play": None, "clip_id": None, "img": None, "live_img": False,
                      "pending": None, "pending_at": 0.0, "proc": None, "clip": None, "want_h": 720}
                pl["player"].setAudioOutput(pl["audio"])
                pl["player"].setVideoSink(pl["sink"])

                def frame(fr, pl=pl, k=k):
                    if fr.isValid():
                        if not _same_url(pl):
                            return
                        fp = self._fp()
                        if fp.enabled and pl.get("clip") is not None:
                            fp.submit(("vt", k), self._vt_job(QVideoFrame(fr), pl))
                            return
                        first = (pl["img"] is None) or (not pl.get("live_img"))
                        pl["img"] = fr.toImage()
                        pl["live_img"] = True
                        if first or not self._playing:
                            self.view.vlayers = self._vt_layers(self._t)
                        self.view.update()

                def status(st, pl=pl):
                    if not _same_url(pl):
                        return
                    if st in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia) and pl["pending"] is not None:
                        _finish_pending(pl)
                pl["sink"].videoFrameChanged.connect(frame)
                pl["player"].mediaStatusChanged.connect(status)
                pool[k] = pl
            mp = pl["player"]
            pl["clip"] = a
            pl["want_h"] = self._layer_px(a, t)
            sp = Q.speed(a) * getattr(self, "_preview_speed", 1.0)
            want = a["in"] + max(0.0, (t - a["start"])) * Q.speed(a)
            pl["audio"].setVolume(min(1.0, a["vol"]) * self._tvol(Q.track_key(a)))
            if abs(mp.playbackRate() - sp) > 1e-3:
                mp.setPlaybackRate(sp)
            from .media_proxy import PROXY_ENGINE
            px_now = PROXY_ENGINE.proxy_for(a["src"]) if pl["src"] == a["src"] and pl["pending"] is None else None
            if px_now is not None and px_now != pl["play"]:
                # its light edit copy became ready while the clip was already loaded: switch to it once (same
                # timing), so the player stops decoding the full-size file; the last picture stays on screen
                pl["play"] = px_now
                pl["pending"] = want
                pl["pending_at"] = _tm.monotonic()
                pl["proc"] = None
                mp.setSource(QUrl.fromLocalFile(px_now))
            elif pl["src"] != a["src"]:
                poster = self._first_pic(a, want, wait=False)
                pl["src"] = a["src"]
                pl["play"] = PROXY_ENGINE.proxy_for(a["src"])  # the light edit copy when it is ready (same timing)
                pl["clip_id"] = id(a)
                pl["img"] = poster if (poster is not None and not poster.isNull()) else None
                pl["proc"] = None
                pl["live_img"] = False
                pl["pending"] = want
                pl["pending_at"] = _tm.monotonic()
                mp.setSource(QUrl.fromLocalFile(pl["play"]))
            elif pl["pending"] is not None:
                pl["pending"] = want
                if not pl.get("live_img") and (pl["img"] is None or pl["img"].isNull()):
                    poster = self._first_pic(a, want, wait=False)
                    if poster is not None and not poster.isNull():
                        pl["img"] = poster
                if (_tm.monotonic() - pl.get("pending_at", 0.0) > 0.25
                        and _same_url(pl)
                        and mp.mediaStatus() in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia)):
                    _finish_pending(pl)
            else:
                clip_changed = (pl.get("clip_id") != id(a))
                if clip_changed:
                    pl["clip_id"] = id(a)
                if not pl.get("live_img") and (pl["img"] is None or pl["img"].isNull()):
                    poster = self._first_pic(a, want, wait=False)
                    if poster is not None and not poster.isNull():
                        pl["img"] = poster
                drift = abs(mp.position() / 1000.0 - want)
                if clip_changed or drift > (0.35 if playing else 0.04) or mp.mediaStatus() == QMediaPlayer.EndOfMedia:
                    if mp.playbackState() == QMediaPlayer.StoppedState:
                        mp.pause()
                    mp.setPosition(int(want * 1000))
                if playing and mp.playbackState() != QMediaPlayer.PlayingState:
                    mp.play()
                elif not playing and mp.playbackState() == QMediaPlayer.PlayingState:
                    mp.pause()
            # Pre-warm the next clip's opening frame on this track just before the cut
            if playing and (a["start"] + Q.dur(a) - t) < 1.2:
                cut_t = a["start"] + Q.dur(a)
                nxt = next((b for b in self.aclips
                            if int(b.get("vt") or 0) == k and b is not a
                            and abs(float(b.get("start", -99.0)) - cut_t) < 0.25
                            and (b.get("info") or {}).get("has_video")
                            and not (b.get("info") or {}).get("image")), None)
                if nxt is not None:
                    self._first_pic(nxt, nxt.get("in", 0.0), wait=False)
                    if nxt.get("trans"):  # its transition starts from this clip's last picture: grab it now
                        self._last_pic(a, wait=False)
                        self._clip_frame_at(nxt, nxt.get("in", 0.0), wait=False)
        for k, pl in pool.items():
            if k not in used and pl["player"].playbackState() == QMediaPlayer.PlayingState:
                pl["player"].pause()
        self.view.vlayers = self._vt_layers(t)

    def _vt_layers(self, t):
        """The pictures the video tracks show at t (from what their players and the still cache hold now)."""
        pool = self.__dict__.get("_vt_players", {})
        stills = self.__dict__.get("_vt_stills", {})
        from . import motion as M
        out = []
        cache = self.__dict__.setdefault("_vt_adj", {})
        kind, si = self.csel
        sel = self.aclips[si] if kind == "a" and 0 <= si < len(self.aclips) else None
        self.view.sel_layer = -1
        self._vt_ids = []
        for a in Q.vt_at(self.aclips, t):
            if self._tflag(Q.track_key(a), "hide"):
                continue
            pl_a = (pool.get(int(a["vt"])) or {}) if not a["info"].get("image") else {}
            if a["info"].get("image"):
                im = stills.get(a["src"])
            else:
                im = pl_a.get("img")
                if im is None or im.isNull():
                    im = self._first_pic(a, a["in"] + max(0.0, t - a["start"]) * Q.speed(a), wait=False)
            tr_id = a.get("trans")
            tr_d = Q.trans_len(a) if tr_id else 0.0
            tr_loc = max(0.0, t - float(a["start"]))
            pre = pl_a.get("proc")
            done = False
            if pre is not None and pre[1] is not None and not pre[1].isNull() and not (tr_id and tr_loc < tr_d) \
                    and pre[0] == self._layer_sig(a):
                im, done = pre[1], True  # crop, colour and effects already done on a worker thread
            elif im is not None and not im.isNull():
                from .preview_pipeline import scaled_for_view
                sm = self.__dict__.setdefault("_vt_small", {})
                wh = self._layer_px(a, t)
                if sm.get(id(a), (None,))[0] != (im.cacheKey(), wh):
                    sm[id(a)] = ((im.cacheKey(), wh), scaled_for_view(im, wh, smooth=not self._playing))
                im = sm[id(a)][1]
            if (im is None or im.isNull()) and tr_id and tr_loc < tr_d:
                im = self._clip_frame_at(a, a["in"] + tr_loc * Q.speed(a), wait=True)
            if im is not None and not im.isNull():
                if tr_id and tr_d > 0.0 and tr_loc < tr_d:
                    from . import transitions as TR
                    prog = max(0.0, min(1.0, tr_loc / tr_d))
                    vt_k = int(a.get("vt") or 0)
                    prev_a = next((b for b in self.aclips if b is not a and int(b.get("vt") or 0) == vt_k
                                   and abs((float(b["start"]) + Q.dur(b)) - float(a["start"])) <= 0.15), None)
                    out_im = QImage(im.size(), QImage.Format_ARGB32_Premultiplied)
                    out_im.fill(Qt.transparent)
                    if TR.is_xfade(tr_id):
                        pv_im = self._last_pic(prev_a, wait=True) if prev_a is not None else None
                        if pv_im is None or pv_im.isNull():
                            pv_im = QImage(im.size(), QImage.Format_ARGB32_Premultiplied)
                            pv_im.fill(Qt.transparent)
                        qp = QPainter(out_im)
                        TR.paint(qp, QRectF(0, 0, im.width(), im.height()), pv_im, im, tr_id, prog, cfg=a)
                        qp.end()
                    else:
                        qp = QPainter(out_im)
                        TR.paint(qp, QRectF(0, 0, im.width(), im.height()), None, im, tr_id, prog, cfg=a)
                        qp.end()
                    im = out_im
                if not done and (Q.crop_of(a) or Q.reframe_of(a)):  # the layer's own crop box / reframe
                    from .widgets import tf_image
                    im = tf_image(im, a, self.__dict__.setdefault("_vt_tf", {}).setdefault(id(a), {}),
                                  a["in"] + (t - a["start"]))
                if not done and M.adj_active(a):
                    key = (im.cacheKey(), repr(sorted((a.get("adj") or {}).items())))
                    if cache.get(id(a), (None,))[0] != key:
                        cache[id(a)] = (key, M.adjust_image(im, a))
                    im = cache[id(a)][1]
                if not done and a.get("fx"):
                    from . import fx as FX
                    fxc = self.__dict__.setdefault("_vt_fx", {})
                    fxsig = (im.cacheKey(), repr([(e.get("id"), e.get("fx"), e.get("amt"), e.get("enabled")) for e in a["fx"]]))
                    if fxc.get(id(a), (None,))[0] != fxsig:
                        _mh = 360 if getattr(self, "_playing", False) else 540
                        fxc[id(a)] = (fxsig, FX.clip_frame_image(im, a["fx"], t - a["start"], max_h=_mh))
                    im = fxc[id(a)][1]
                if a is sel and not getattr(self.view, "sel_fx_id", None):
                    self.view.sel_layer = len(out)
                self._vt_ids.append(id(a))
                st_d = M.state(a, t - a["start"], Q.dur(a))
                if a.get("fit"):
                    st_d["fit"] = a.get("fit")
                if a.get("zoom"):
                    st_d["s"] = float(st_d.get("s", 1.0)) * Q.zoom_at(a, t - a["start"])
                if a.get("mask") and a.get("mask") != "none":
                    st_d["mask"] = a.get("mask")
                out.append((im, st_d))
        return out

    # ------------------------------------------------------------------ off-UI-thread frames (preview_pipeline)
    def _fp(self):
        fp = self.__dict__.get("_fpipe")
        if fp is None:
            from .preview_pipeline import FramePipeline
            fp = self._fpipe = FramePipeline(self)
            fp.ready.connect(self._on_fp_ready)
        return fp

    @staticmethod
    def _layer_sig(a):
        """What a video-track clip's picture depends on besides the frame: crop / reframe, colour, effects."""
        return (id(a), repr(sorted((a.get("adj") or {}).items())), bool(a.get("enh")),
                repr([(e.get("id"), e.get("fx"), e.get("amt"), e.get("enabled")) for e in (a.get("fx") or [])]),
                repr(Q.crop_of(a)), bool(Q.reframe_of(a)))

    def _layer_px(self, a, t):
        """How many rows of the clip's picture the player really shows (its size on screen): frames are shrunk
        to that before colour / effects, so a small picture-in-picture costs a fraction of a full frame."""
        from . import motion as M
        info = a.get("info") or {}
        iw, ih = float(info.get("width") or 1920), float(info.get("height") or 1080)
        if Q.rot_of(a) in (90, 270, -90):
            iw, ih = ih, iw
        cr = Q.crop_of(a)
        if Q.reframe_of(a):
            cr = cr or (0.0, 0.0, 0.5, 1.0)
        if cr:
            iw, ih = iw * max(0.05, cr[2]), ih * max(0.05, cr[3])
        tr = self.view.target_rect()
        try:
            st = M.state(a, max(0.0, t - a["start"]), Q.dur(a))
            s = abs(float(st.get("s", 1.0)))
            if a.get("zoom"):
                s *= Q.zoom_at(a, t - a["start"])
        except Exception:
            s = 1.0
        fill = (a.get("fit") or self.view.fit) == "fill"
        kk = (max if fill else min)(tr.width() / max(1.0, iw), tr.height() / max(1.0, ih))
        dpr = 1.0 if self._playing else self.view.devicePixelRatioF()
        rows = ih * kk * max(0.05, s) * dpr * 1.1
        if cr:
            rows /= max(0.05, cr[3])  # the crop is cut from the full picture
        top = 720 if self._playing else 2160
        return int(max(144, min(top, (int(rows) + 15) // 16 * 16)))

    def _vt_job(self, fr, pl):
        """Worker job for one frame of a video track: convert, shrink to its size on screen, then crop / colour /
        effects (a snapshot of the clip's settings, so later edits on the UI thread can't race with it)."""
        a = pl["clip"]
        snap = dict(a)
        snap["adj"] = dict(a.get("adj") or {})
        snap["fx"] = [dict(e) for e in (a.get("fx") or []) if isinstance(e, dict)]
        sig = self._layer_sig(a)
        want_h, playing, play = pl.get("want_h") or 720, self._playing, pl.get("play")
        a_in, sp = float(a.get("in", 0.0)), max(1e-3, Q.speed(a))
        tr_d = Q.trans_len(a) if a.get("trans") else 0.0

        box = [fr]  # the decoder frame is let go right after the conversion

        def job():
            from .preview_pipeline import scaled_for_view
            from . import motion as M
            f = box.pop() if box else None
            if f is None:
                return None
            img = f.toImage()
            st_us = f.startTime()
            del f
            if img.isNull():
                return None
            img = scaled_for_view(img, want_h, smooth=not playing)
            src_t = st_us / 1e6 if st_us >= 0 else a_in
            loc = max(0.0, (src_t - a_in) / sp)
            proc = None
            if loc >= tr_d:  # during its transition the UI thread mixes it with the clip before
                proc = img
                if Q.crop_of(snap) or Q.reframe_of(snap):
                    from .widgets import tf_image
                    proc = tf_image(proc, snap, None, src_t)
                if M.adj_active(snap):
                    proc = M.adjust_image(proc, snap)
                if snap.get("fx"):
                    from . import fx as FX
                    proc = FX.clip_frame_image(proc, snap["fx"], loc, max_h=360 if playing else 540)
            return {"raw": img, "proc": proc, "sig": sig, "play": play}
        return job

    def _main_job(self, fr):
        """Worker job for one frame of the main track: convert, shrink like the player does, then the clip's crop /
        effects / colour (VideoView._adjusted then uses it as it is)."""
        from .widgets import base_scale, main_process, main_sig
        c = self.clips[self.cur_i] if 0 <= self.cur_i < len(self.clips) else None
        snap = None
        if c is not None:
            snap = dict(c)
            snap["adj"] = dict(c.get("adj") or {})
            snap["fx"] = [dict(e) for e in (c.get("fx") or []) if isinstance(e, dict)]
        from . import fx as FX
        fxs = getattr(self.view, "fx_items", None) or []
        has_fx = bool([e for e in FX.active(fxs, self._t) if FX.resolve_id(e.get("fx", "")) in FX.OPS.RENDERERS
                       and FX.affects_v1(e)]) if fxs else False  # as the player asks for it (VideoView.paintEvent)
        params = self.view.base_params(has_fx)
        playing, src = self._playing, self.player_src
        sig = main_sig(c, playing)
        # the clip's own crop / effects / colour are done here too when timeline effects are on: they used to
        # run on the UI thread then, and a heavy clip effect froze the player (timeline effects run after this,
        # on the picture made here; transitions still use the UI-thread path, which checks the frame first)
        do_proc = c is not None

        box = [fr]  # the decoder frame is let go right after the conversion

        def job():
            f = box.pop() if box else None
            if f is None:
                return None
            img = f.toImage()
            st_us = f.startTime()
            del f
            if img.isNull():
                return None
            img = base_scale(img, params)
            pre = None
            if do_proc:
                src_t = st_us / 1e6 if st_us >= 0 else float(snap.get("in", 0.0))
                pre = (img.cacheKey(), sig, main_process(img, snap, src_t, playing))
            return {"raw": img, "pre": pre, "src": src}
        return job

    def _on_fp_ready(self, key):
        fp = self.__dict__.get("_fpipe")
        r = fp.result(key) if fp is not None else None
        if r is None:
            return
        res = r[1]
        if key == "main":
            if res.get("src") != self.player_src or res.get("done"):
                return
            res["done"] = True
            self.view._pre_adj = res.get("pre")
            self.view.set_frame(res["raw"])
            return
        pl = self.__dict__.get("_vt_players", {}).get(key[1])
        if pl is None or res.get("play") != pl.get("play") or res.get("done"):
            return
        res["done"] = True
        pl["img"] = res["raw"]
        pl["proc"] = (res["sig"], res["proc"]) if res.get("proc") is not None else None
        pl["live_img"] = True
        if not self.__dict__.get("_fp_flush_due"):
            self._fp_flush_due = True
            QTimer.singleShot(0, self._fp_flush)

    def _fp_flush(self):
        """New layer pictures from the workers: one refresh of the player for all of them."""
        self._fp_flush_due = False
        if hasattr(self, "view"):
            self.view.vlayers = self._vt_layers(self._t)
            self.view.update()

    def _vlayer_pick(self, n):
        """A click on a layer in the player selects it (its handles and its Details)."""
        ids = getattr(self, "_vt_ids", [])
        if not (0 <= n < len(ids)):
            return
        for k, a in enumerate(self.aclips):
            if id(a) == ids[n]:
                self.tl.csel = ("a", k)
                self.tl.update()
                self._clip_selected("a", k)
                return

    def _layer_handle(self, phase, d):
        """The handles on the player: move / size / turn the selected layer (a keyframe when it has keyframes)."""
        from . import motion as M
        a = self._mo_clip() if hasattr(self, "_mo_clip") else None
        if a is None:
            return
        lt = max(0.0, min(Q.dur(a), self._t - a["start"]))
        if phase == "start":
            self.push_undo()
            self._lh0 = {k: M.base(a, k, lt) for k in ("x", "y", "s", "r")}
            return
        b = getattr(self, "_lh0", None)
        if b is None:
            return
        if phase == "move":
            if "dx" in d:
                x, y = b["x"] + d["dx"], b["y"] + d["dy"]
                M.set_value(a, "x", lt, 0.0 if abs(x) < 0.012 else round(x, 4))  # snaps to the middle
                M.set_value(a, "y", lt, 0.0 if abs(y) < 0.012 else round(y, 4))
            if "ks" in d:
                sc = max(0.05, min(4.0, b["s"] * d["ks"]))
                M.set_value(a, "s", lt, 1.0 if abs(sc - 1.0) < 0.02 else round(sc, 4))
            if "dr" in d:
                r = (b["r"] + d["dr"] + 180) % 360 - 180
                for sn in (-180, -90, 0, 90, 180):
                    if abs(r - sn) < 3:
                        r = sn
                M.set_value(a, "r", lt, round(r, 2))
            self.view.vlayers = self._vt_layers(self._t)
            self.view.update()
            self._mo_sync()
        else:
            self._lh0 = None
            self.tl.update()
            self.autosave()

    def _first_pic(self, a, want=0.0, wait=False):
        """Instant cached poster frame for video overlay `a` at `want` seconds so clip switches never flash black."""
        src = a.get("src") or ""
        t_pos = max(0.0, round(float(want or 0.0), 1))
        in_pos = max(0.0, round(float(a.get("in") or 0.0), 1))
        key = (src, t_pos)
        cache = self.__dict__.setdefault("_firstpics", {})
        if key in cache and cache[key] is not None and not cache[key].isNull():
            return cache[key]
        # Reuse pre-warmed opening frame during the first ~1s after a cut so transitions never flash black
        if abs(t_pos - in_pos) <= 1.0:
            im0 = cache.get((src, in_pos))
            if im0 is not None and not im0.isNull():
                return im0
        if key in cache:
            return cache[key]
        if not src or not (a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"):
            cache[key] = None
            return None
        busy = self.__dict__.setdefault("_firstpics_busy", set())
        if key in busy:
            return None

        def grab():
            try:
                from .paths import tool
                r = subprocess.run(
                    [tool("ffmpeg"), "-v", "error", "-ss", "%.3f" % t_pos, "-i", src,
                     "-frames:v", "1", "-vf", "scale=960:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                    capture_output=True, creationflags=0x08000000 if os.name == "nt" else 0,
                )
                img = QImage.fromData(r.stdout, "PNG") if r.stdout else None
                if len(cache) > 200:
                    cache.clear()
                cache[key] = img
                if img is not None and not img.isNull() and not wait:
                    try:
                        self._vt_poster_ready.emit()
                    except RuntimeError:
                        pass
                return img
            finally:
                busy.discard(key)

        busy.add(key)
        if wait:
            return grab()
        threading.Thread(target=grab, daemon=True).start()
        return None

    def _on_vt_poster_ready(self):
        if hasattr(self, "view"):
            self.view.vlayers = self._vt_layers(self._t)
            self.view.update()

    def _clip_frame_at(self, c, src_t, wait=True):
        """Cached frame grab of clip c at source timestamp `src_t` (for seamless transition preview & still images)."""
        if not c or not (c.get("info") or {}).get("has_video"):
            return None
        if (c.get("info") or {}).get("image"):
            cache = self.__dict__.setdefault("_imgpics", {})
            im = cache.get(c["src"])
            if im is None and os.path.isfile(c["src"]):
                im = QImage(c["src"])
                cache[c["src"]] = im
            return im
        t_pos = max(0.0, round(float(src_t or 0.0), 2))
        key = (c["src"], t_pos)
        cache = self.__dict__.setdefault("_lastpics", {})
        if key in cache:
            return cache[key]
        busy = self.__dict__.setdefault("_lastpics_busy", set())
        if key in busy:
            return None

        def grab():
            from .paths import tool
            r = subprocess.run([tool("ffmpeg"), "-v", "error", "-ss", "%.3f" % t_pos, "-i", c["src"],
                                "-frames:v", "1", "-vf", "scale=960:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                               capture_output=True, creationflags=0x08000000 if os.name == "nt" else 0)
            img = QImage.fromData(r.stdout, "PNG") if r.stdout else None
            if len(cache) > 200:
                cache.clear()
            cache[key] = img
            busy.discard(key)
            return img

        busy.add(key)
        if wait:
            return grab()
        threading.Thread(target=grab, daemon=True).start()
        return None

    def _last_pic(self, c, wait=True):
        """The last picture of clip c (what a transition starts from): handles still images cleanly too."""
        return self._clip_frame_at(c, max(0.0, float(c.get("out", 0.0)) - 0.05), wait=wait)

    def _next_clip(self):
        if 0 <= self.cur_i < len(self.clips) and self.view.frame is not None and self.view.xf is None:
            c = self.clips[self.cur_i]
            self.__dict__.setdefault("_lastpics", {})[(c["src"], round(c["out"], 2))] = self.view.frame
        i = self.cur_i + 1
        if i < len(self.clips) and Q.is_dark(self.clips[i]):
            self.cur_i = i
            self._t = Q.starts(self.clips)[i]
            self._gap_enter(self._t)
        elif i < len(self.clips):
            self._t = Q.starts(self.clips)[i]
            c0, c1 = self.clips[self.cur_i], self.clips[i]
            if c0["src"] == c1["src"] and abs(c1["in"] - c0["out"]) < 0.06 and Q.speed(c0) == Q.speed(c1) \
                    and not c1.get("trans") and self._pending is None:
                self.cur_i = i  # a split: the same file just carries on (no seek, no hiccup)
                self._apply_volume()
                return
            self._go(i, self.clips[i]["in"], True)
        elif self._t < self.duration() - 0.05:
            self._t = Q.main_total(self.clips)
            self._gap_enter(self._t)
        else:
            self._stop_at_end()

    def _stop_at_end(self):
        if getattr(self, "_loop_playback", False) and (self.clips or self.aclips):
            r = self.inout()
            self._t = r[0] if r is not None else 0.0
            if self._past_main(self._t):
                self._gap_enter(self._t)
            else:
                i, st = Q.locate(self.clips, self._t)
                self._go(i, st, True)
            self._sync_audio_track(force=True)
            self._on_tick(self._t)
            return
        self._gap = None
        self._play_wanted = False
        self.view.playing = False
        self.player.pause()
        self._ext_pause_all()
        self._set_play_icon(False)
        self.tick.stop()
        self._t = self.duration()
        self._on_tick(self._t)

    def _set_play_icon(self, playing):
        self.play_btn.setText("❚❚" if playing else "▶")

    def _on_state(self, s):
        pass

    def _stop_playback(self):
        """Stop all active preview playback (main timeline, media bin, SFX) before generating or exporting."""
        if self._playing and (self.clips or self.aclips):
            self.toggle_play()
        self._play_wanted = False
        self.view.playing = False
        for mp in (getattr(self, "bin_player", None), getattr(self, "st_player", None)):
            if mp is not None:
                mp.player.pause()
        if getattr(self, "vplayer", None) is not None and self.vplayer.playbackState() == QMediaPlayer.PlayingState:
            self.vplayer.pause()
        for pl, _o in getattr(self, "_sfx_players", {}).values():
            pl.stop()

    def toggle_play(self):
        if not self.clips and not self.aclips:
            return
        for mp in (getattr(self, "bin_player", None), getattr(self, "st_player", None)):
            if mp is not None:
                mp.player.pause()
        if self._playing:
            self._play_wanted = False
            self.view.playing = False
            self._gap = None
            self.player.pause()
            self._ext_pause_all()
            self.tick.stop()
            self._set_play_icon(False)
            self._on_tick(self._t)
            try:
                from .task_scheduler import SCHEDULER
                SCHEDULER.resume_all()
            except Exception:
                pass
        else:
            try:
                from .task_scheduler import P_PROXY, SCHEDULER
                SCHEDULER.pause_low_priority(P_PROXY)
            except Exception:
                pass
            if self.vplayer.playbackState() == QMediaPlayer.PlayingState:
                self.vplayer.pause()
            if self._t >= self.duration() - 0.05:
                self._t = 0.0
            r = self.inout()
            if r is not None and not (r[0] - 0.02 <= self._t < r[1] - 0.05):
                self._t = r[0]  # play starts at the In point when the playhead is outside the range
            self._play_wanted = True
            self.view.playing = True
            self._set_play_icon(True)
            if self._past_main(self._t):
                self._gap_enter(self._t)
            else:
                i, st = Q.locate(self.clips, self._t)
                self._go(i, st, True)
            self._sync_audio_track(force=True)
            self.tick.start()

    def cur_t(self):
        return self._t

    def seek(self, t):
        """The playhead moves at once; the video follows within 30 ms (mouse drags stay smooth)."""
        if not self.clips and not self.aclips:
            return
        t = max(0.0, min(self.duration(), t))
        self._t = t
        self._on_tick(t)
        if not hasattr(self, "_seek_timer"):
            self._seek_timer = QTimer(self)
            self._seek_timer.setSingleShot(True)
            self._seek_timer.setInterval(30)
            self._seek_timer.timeout.connect(self._seek_apply)
        if self.tl.scrub:
            if not self._seek_timer.isActive():
                self._seek_timer.start()
        else:
            self._seek_timer.stop()
            self._seek_apply()

    def _seek_apply(self):
        if not self.clips and not self.aclips:
            return
        if self._past_main(self._t):
            self._gap_enter(self._t)
            return
        self._gap = None
        i, st = Q.locate(self.clips, self._t)
        self._go(i, st, self._playing)
        self._sync_audio_track(force=True)

    def _sync_sfx(self, t):
        """Sound effects in the preview: each one fires when the playhead passes its start (own players, so they
        play over the voice-over and the music)."""
        last = getattr(self, "_sfx_t", None)
        self._sfx_t = t
        pool = self.__dict__.setdefault("_sfx_players", {})
        if not self._playing or last is None or t < last or t - last > 0.6:
            if not self._playing:
                for pl, _o in pool.values():
                    pl.stop()
            return
        for a in self.aclips:
            if not a.get("sfx") or not (last < a["start"] + 0.02 <= t + 0.04):
                continue
            pl = pool.get(a["src"])
            if pl is None:
                if len(pool) > 24:
                    for k, (x, _o) in list(pool.items())[:8]:
                        x.stop()
                        pool.pop(k)
                o = QAudioOutput(self)
                x = QMediaPlayer(self)
                x.setAudioOutput(o)
                x.setSource(QUrl.fromLocalFile(a["src"]))
                pl = pool[a["src"]] = (x, o)
            x, o = pl
            o.setVolume(min(1.0, a["vol"]) * self._tvol(Q.track_key(a)))
            x.setPosition(int(a["in"] * 1000))
            x.play()

    def _active_ext_audio(self, t):
        a = None
        for x in self._ext_audio_at(t):
            a = x
        return a

    def _ext_audio_at(self, t):
        """Every clip of the audio track that sounds at time t (voice-over, music, detached sound ...): they all
        play together, as in the export."""
        return [x for x in self.aclips if not (x.get("sfx") or x.get("vt") or x.get("off"))
                and x["start"] <= t < x["start"] + Q.dur(x)]

    # ---- audio-track players: one per clip that sounds at the same time (slot 0 is self.aplayer)
    def _ext_slots(self):
        sl = self.__dict__.get("_ext_slot_list")
        if sl is None:
            sl = self._ext_slot_list = [{"player": self.aplayer, "out": self.aout, "src": None, "pending": None,
                                         "last_seek": 0.0, "clip": None}]
        return sl

    def _ext_new_slot(self):
        mp, out = QMediaPlayer(self), QAudioOutput(self)
        mp.setAudioOutput(out)
        s = {"player": mp, "out": out, "src": None, "pending": None, "last_seek": 0.0, "clip": None}
        mp.mediaStatusChanged.connect(lambda st, s=s: self._ext_status(s, st))
        self._ext_slots().append(s)
        return s

    def _ext_pause_all(self, stop=False, unload=False):
        for s in self._ext_slots():
            if stop:
                s["player"].stop()
            elif s["player"].playbackState() == QMediaPlayer.PlayingState:
                s["player"].pause()
            if unload:
                s["player"].setSource(QUrl())
                s["src"], s["pending"], s["clip"] = None, None, None
        if unload or stop:
            self.aplayer_src = None
            self._aplayer_pending = None

    def _ext_set_rate(self, sp_of):
        for s in self._ext_slots():
            a = next((x for x in self.aclips if id(x) == s["clip"]), None)
            sp = sp_of(a)
            if abs(s["player"].playbackRate() - sp) > 1e-3:
                s["player"].setPlaybackRate(sp)

    def _ext_play_src(self, a, local):
        """(file, position in it) that clip a plays at `local` seconds of its source part. While a new voice is
        being made, the part around the playhead that is ready first plays from its preview file, so the change is
        heard at once; a voice file that went missing plays the original sound and is made again."""
        aid = a.get("id")
        pv = (getattr(self, "_vf_prev", None) or {}).get(aid)
        if pv is not None and pv["at"] <= local < pv["at"] + pv["len"] - 0.03:
            from . import voicefx as _VF
            s2, st2, _ln = _VF.source_of(a)
            if s2 == pv["base_src"] and abs(st2 - pv["base"]) < 1e-3:
                return pv["src"], local - pv["at"]
        v = a.get("voice")
        if v and v.get("src") and not os.path.exists(a["src"]) and os.path.exists(v["src"]):
            heal = self.__dict__.setdefault("_vf_heal", set())
            if aid not in heal and hasattr(self, "_vf_run"):
                heal.add(aid)
                from . import voicefx as _VF
                QTimer.singleShot(0, lambda aid=aid, p=_VF.norm(v): self._vf_run([(aid, p)]))
            return v["src"], float(v.get("base", 0.0)) + float(a["in"]) + local
        return a["src"], float(a["in"]) + local

    def _ext_status(self, s, st):
        if st in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia) and s.get("pending") is not None:
            import time as _tm
            mp = s["player"]
            pos, s["pending"] = s["pending"], None
            if s is self._ext_slots()[0]:
                self._aplayer_pending = None
            if mp.playbackState() == QMediaPlayer.StoppedState:
                mp.pause()
            if abs(mp.position() / 1000.0 - pos) > 0.03:
                mp.setPosition(int(pos * 1000))
            s["last_seek"] = _tm.monotonic()
            if self._playing and s.get("clip") is not None:
                if getattr(self, "_gap", None) is not None and s is self._ext_slots()[0]:
                    self._gap = (_tm.monotonic(), self._t)
                mp.play()

    def _on_aplayer_status(self, st):
        self._ext_status(self._ext_slots()[0], st)

    def _sync_audio_track(self, force=False):
        """The audio track follows the timeline time without causing seek-buffer stutters: every clip that sounds
        now has its own player (a voice-over and the music are heard together)."""
        import time as _tm
        t = self._t
        self._sync_sfx(t)
        slots = self._ext_slots()
        act = self._ext_audio_at(t)
        # keep each clip on the player it already has; new clips take a free player (one with the same file first)
        by_clip = {s["clip"]: s for s in slots if s["clip"] is not None}
        want_ids = {id(a) for a in act}
        free = [s for s in slots if s["clip"] not in want_ids]
        plan = []
        for a in act:
            s = by_clip.get(id(a))
            if s is None:
                s = next((x for x in free if x["src"] == a["src"]), None) or (free[0] if free else None)
                if s is None:
                    s = self._ext_new_slot()
                else:
                    free.remove(s)
            plan.append((a, s))
        used = {id(s) for _a, s in plan}
        for s in slots:
            if id(s) not in used:
                s["clip"] = None
                if s["player"].playbackState() == QMediaPlayer.PlayingState:
                    s["player"].pause()
        from . import motion as M
        now = _tm.monotonic()
        for a, s in plan:
            mp = s["player"]
            if not self._playing and mp.playbackState() == QMediaPlayer.PlayingState:
                mp.pause()
            local = max(0.0, (t - a["start"]) * Q.speed(a))
            src, want = self._ext_play_src(a, local)
            vol = 0.0 if getattr(self, "_rec_mute", False) else \
                min(1.0, M.gain_at(a, t - a["start"], Q.dur(a))) * self._tvol(Q.track_key(a))
            if abs(vol - s["out"].volume()) > 0.005:
                s["out"].setVolume(vol)
            sp = Q.speed(a) * getattr(self, "_preview_speed", 1.0)
            if abs(mp.playbackRate() - sp) > 1e-3:
                mp.setPlaybackRate(sp)
            clip_changed = s["clip"] != id(a)
            s["clip"] = id(a)
            if src != s["src"]:
                s["src"] = src
                s["pending"] = want
                s["last_seek"] = now
                mp.setSource(QUrl.fromLocalFile(src))
                if s is slots[0]:
                    self.aplayer_src, self._aplayer_pending = src, want
                continue
            if s["pending"] is not None:
                if force:
                    s["pending"] = want
                continue
            drift = abs(mp.position() / 1000.0 - want)
            if (force and (drift > 0.04 or now - s["last_seek"] > 0.25)) or (clip_changed and drift > 0.12) \
                    or (drift > 0.85 and now - s["last_seek"] > 0.6):
                if mp.playbackState() == QMediaPlayer.StoppedState:
                    mp.pause()
                mp.setPosition(int(want * 1000))
                s["last_seek"] = now
                if getattr(self, "_gap", None) is not None and s is plan[-1][1]:
                    self._gap = (now, t)
            if self._playing and mp.playbackState() != QMediaPlayer.PlayingState:
                if mp.mediaStatus() != QMediaPlayer.EndOfMedia:
                    mp.play()
        s0 = slots[0]
        self.aplayer_src, self._aplayer_pending = s0["src"], s0["pending"]
        self._aplayer_last_seek = s0["last_seek"]

    def _ext_clock(self):
        """(clip, its player slot) that can drive the clock in a gap of the main track: the last audio-track clip
        that sounds now, when its player runs steadily."""
        import time as _tm
        ea = self._active_ext_audio(self._t)
        if ea is None:
            return None
        s = next((x for x in self._ext_slots() if x["clip"] == id(ea)), None)
        if s is None or s["pending"] is not None or s["player"].playbackState() != QMediaPlayer.PlayingState \
                or _tm.monotonic() - s["last_seek"] <= 0.25:
            return None
        local = max(0.0, (self._t - ea["start"]) * Q.speed(ea))
        src, want = self._ext_play_src(ea, local)
        if src != s["src"]:
            return None
        return ea, s, want - local  # the file position of local 0

    def _on_tick(self, t=None):
        r = self.inout() if (t is None and self._playing and getattr(self, "_loop_range", True)) else None
        if r is not None and self._t >= r[1] - 0.02:  # In / Out set: playback loops inside that range
            self.seek(r[0])
            return
        gap = getattr(self, "_gap", None)
        if t is None and gap is not None and self._playing:
            import time as _tm
            now = _tm.monotonic()
            ck = self._ext_clock()
            used_audio_clock = False
            if ck is not None:
                ea, s_ck, base_ck = ck
                apos = s_ck["player"].position() / 1000.0 - base_ck  # seconds into the clip's source part
                if -0.1 <= apos <= ea["out"] - ea["in"] + 0.05 and apos > 0.02:
                    ap_t = ea["start"] + min(Q.dur(ea), max(0.0, apos / max(1e-3, Q.speed(ea))))
                    if ap_t >= self._t - 0.05:
                        self._t = max(self._t, ap_t)
                        self._gap = (now, self._t)
                        used_audio_clock = True
            if not used_audio_clock:
                self._t = gap[1] + (now - gap[0]) * getattr(self, "_preview_speed", 1.0)
            if self._t >= self.duration() - 0.01:
                self._gap = None
                self._stop_at_end()
                return
            t = self._t
            self._sync_audio_track()
            if not self._past_main(t):  # out of a gap of the main track: the next clip plays
                gi, gst = Q.locate(self.clips, t)
                if gi >= 0 and not Q.is_dark(self.clips[gi]):
                    self._gap = None
                    self._go(gi, gst, True)
        if t is None:
            if self._playing and 0 <= self.cur_i < len(self.clips) and self._pending is None and not self.tl.scrub:
                self._main_proxy_check()
            if self._playing and 0 <= self.cur_i < len(self.clips) and self._pending is None and not self.tl.scrub \
                    and not Q.is_dark(self.clips[self.cur_i]):
                if self.player.playbackState() != QMediaPlayer.PlayingState and                         self.player.mediaStatus() in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia):
                    self.player.play()  # a pause that slipped in between two edits: keep playing
                c = self.clips[self.cur_i]
                pos = self.player.position() / 1000.0
                if pos >= c["out"] - 0.03:
                    self._next_clip()
                    return
                if pos >= c["in"] - 0.5:
                    self._t = Q.starts(self.clips)[self.cur_i] + max(0.0, Q.to_local(c, pos))
            t = self._t
            if self._playing:
                self._sync_audio_track()
        self.view.t = t
        self.tl.t = t
        self._sync_playhead_trim_btns()
        if self.clips or self.aclips:
            if self.clips:
                ci, _ = Q.locate(self.clips, t)
                c = self.clips[ci]
                local = t - Q.starts(self.clips)[ci]
                self.view.zoom = Q.zoom_at(c, local)
                from . import motion as _Mm
                self.view.mtf = _Mm.main_state(c, local)
                self.view.adj_clip = c
                self.view.adj_src_t = Q.to_src(c, local)
                self.view.flash = Q.trans_at(c, local)
                xf = Q.xfade_at(self.clips, ci, local)
                if xf is not None:
                    if ci > 0:
                        pc = self.clips[ci - 1]
                        pv_pic = self._last_pic(pc)
                        pzoom = Q.zoom_at(pc, Q.dur(pc))
                    else:
                        pv_pic = None
                        pzoom = 1.0
                    cur_ok = (self.cur_i == ci and self._pending is None and self.view.frame is not None
                              and not self.view.frame.isNull())
                    cur_ov = None if cur_ok else self._clip_frame_at(c, Q.to_src(c, local), wait=True)
                    self.view.xf = (xf[0], xf[1], pv_pic, pzoom, cur_ov, c)
                else:
                    self.view.xf = None
                if self._playing and (c.get("kf") or c.get("fi") or c.get("fo")):
                    self._apply_volume()
                if self._playing and ci + 1 < len(self.clips) and Q.xfade_at(self.clips, ci + 1, 0.0):
                    self._last_pic(c, wait=False)  # ready before the cut
                    self._clip_frame_at(self.clips[ci + 1], self.clips[ci + 1]["in"], wait=False)
            else:
                self.view.zoom = 1.0
                self.view.mtf = None
                self.view.adj_clip = None
                self.view.adj_src_t = 0.0
                self.view.flash = None
                self.view.xf = None
            self._sync_vtracks(t)
            self._mo_tick()
            if getattr(self, "kf_graph", None) is not None and self.kf_graph.isVisible():
                self.kf_graph.follow()
            tp = getattr(self, "transcript", None)
            if tp is not None and tp.isVisible():
                tp.follow(t)
        d = self.duration()
        if hasattr(self, "cat_ph"):
            self.cat_ph.sync_pos()
        self.time_lbl.setText("%s / %s" % (fmt_time(t), fmt_time(d)))
        if not self.pos_slider.isSliderDown() and d > 0:
            self.pos_slider.setValue(int(t / d * 1000))
        if self._playing:
            x = self.tl.x_of(t)
            sb = self.tl_scroll.horizontalScrollBar()
            vw = self.tl_scroll.viewport().width()
            if x > sb.value() + vw - 60 or x < sb.value():
                sb.setValue(int(x - 80))
            i = C.at_time(self.caps, t)
            if i >= 0 and i != self.sel:
                self.select_caption(i, from_play=True)
        self.view.update()
        self.tl.update()

    def update_preview(self):
        self.view.st = self.style()
        self.view.caps = self.caps
        self.view.update()

    # ------------------------------------------------------------------ captions editing
    def _snap(self):
        return json.dumps({"caps": self.caps, "clips": self.clips, "aclips": self.aclips, "ov": self.ov})

    def _unsnap(self, s):
        d = json.loads(s)
        if isinstance(d, list):  # old projects: captions only
            self.caps = d
            self.caps_changed(push=False)
            return
        self.caps = d["caps"]
        if "ov" in d:
            cur_fx = self._fx_cur() if hasattr(self, "_fx_cur") else None
            cur_fx_id = cur_fx.get("id") if isinstance(cur_fx, dict) else None
            self.ov = d["ov"]
            self._layers_refresh()
            items = self.fx_items()
            sel_e = next((x for x in items if x.get("id") == cur_fx_id), None) if cur_fx_id else None
            if sel_e is not None and hasattr(self, "tl"):
                self.tl.isel = ("fx", sel_e)
            elif hasattr(self, "tl") and getattr(self.tl, "isel", None) and self.tl.isel[0] == "fx":
                self.tl.isel = None
            self.fx_refresh(select=sel_e, seek_to=False)
            self._fx_det_sync(cur_fx_id)
            self.view.update()
        same = json.dumps([d["clips"], d["aclips"]]) == json.dumps([self.clips, self.aclips])
        self.clips, self.aclips = d["clips"], d["aclips"]
        self._no_link = True  # undo / redo: everything goes back exactly, linkage does not move anything
        try:
            if same:
                self.caps_changed(push=False)
            else:
                self._seq_changed()
        finally:
            self._no_link = False

    def push_undo(self):
        self.undo_stack.append(self._snap())
        self.undo_stack = self.undo_stack[-100:]
        self.redo_stack.clear()
        from .recovery_manager import RECOVERY
        RECOVERY.append_journal(self.pid or "", "edit", f"clips={len(self.clips)}, caps={len(self.caps)}")

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self._snap())
            self._unsnap(self.undo_stack.pop())
            bp = self._brain_panel()
            if bp is not None:
                bp.on_undo()  # undoing the brain's change teaches it

    def _brain_panel(self):
        ap = getattr(self, "ai_panel", None)
        return getattr(ap, "brain", None) if ap is not None else None

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self._snap())
            self._unsnap(self.redo_stack.pop())

    def caps_changed(self, push=False):
        self.tl.markers = self._markers()
        tp = getattr(self, "transcript", None)
        if tp is not None and tp.isVisible():
            QTimer.singleShot(0, tp.refresh)
        self.caps.sort(key=lambda c: c["s"])
        self.tl.set_data(self.caps, Q.total(self.clips, self.aclips) if (self.clips or self.aclips) else 0.0,
                         self.clips, self.aclips)
        self.view.caps = self.caps
        self.cap_list.blockSignals(True)
        self.cap_list.setUpdatesEnabled(False)
        try:
            self.cap_list.clear()
            for c in self.caps:
                txt = C.text_of(c)
                it = QListWidgetItem("%s  %s" % (fmt_time(c["s"]), txt))
                if C.is_rtl(txt):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.cap_list.addItem(it)
        finally:
            self.cap_list.setUpdatesEnabled(True)
            self.cap_list.blockSignals(False)
        if self.sel >= len(self.caps):
            self.sel = len(self.caps) - 1
        self.select_caption(self.sel, quiet=True)
        self.update_preview()
        self.autosave()
        bp = self._brain_panel()
        if bp is not None:
            bp.schedule()

    def select_caption(self, i, quiet=False, from_play=False):
        if not quiet and not from_play:
            self.focus_kind = "cap"
            if 0 <= i < len(self.caps) and hasattr(self, "details_tabs"):
                self.details_tabs.setCurrentIndex(0)
                self._set_details_context("caption", f"#{i + 1}")
        self.sel = i
        self.tl.sel = i
        self.tl.update()
        ok = 0 <= i < len(self.caps)
        if ok:
            c = self.caps[i]
            self.cap_lbl.setText("%s %d / %d" % (tr("caption"), i + 1, len(self.caps)))
            if not self.cap_text.hasFocus():
                txt = C.text_of(c)
                self.cap_text.setPlainText(txt)
                self.cap_text.setLayoutDirection(Qt.RightToLeft if C.is_rtl(txt) else Qt.LeftToRight)
                doc = self.cap_text.document()
                o = doc.defaultTextOption()
                o.setTextDirection(Qt.RightToLeft if C.is_rtl(txt) else Qt.LeftToRight)
                doc.setDefaultTextOption(o)
            self.s_in.setValue(c["s"])
            self.e_in.setValue(c["e"])
            self.cap_list.blockSignals(True)
            self.cap_list.setCurrentRow(i)
            self.cap_list.blockSignals(False)
            self._sync_cap_words(c)
        else:
            self.cap_lbl.setText("—")
            self.cap_text.setPlainText("")
            self._sync_cap_words(None)

    def _sync_cap_words(self, c):
        if not hasattr(self, "cap_words_lay"):
            return
        while self.cap_words_lay.count():
            it = self.cap_words_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._sel_word_idx = -1
        ws = (c or {}).get("words") or []
        for idx, w in enumerate(ws):
            wt = (w.get("t") or "").strip()
            if not wt:
                continue
            btn = QPushButton(wt)
            btn.setCheckable(True)
            btn.setStyleSheet(
                "QPushButton{padding:2px 7px;border-radius:6px;background:#1e293b;color:#e2e8f0;font-size:11px;border:1px solid #334155;}"
                "QPushButton:checked{background:#3BA166;color:#042611;font-weight:700;border-color:#3BA166;}"
            )
            btn.clicked.connect(lambda _chk=False, wi=idx, _b=btn: self._pick_cap_word(wi, _b))
            self.cap_words_lay.addWidget(btn)
        self.cap_words_lay.addStretch(1)

    def _pick_cap_word(self, word_idx, btn=None):
        self._sel_word_idx = word_idx
        for k in range(self.cap_words_lay.count()):
            w = self.cap_words_lay.itemAt(k).widget()
            if isinstance(w, QPushButton) and w is not btn:
                w.setChecked(False)
        if btn is not None:
            btn.setChecked(True)
        if 0 <= self.sel < len(self.caps):
            ws = self.caps[self.sel].get("words") or []
            if 0 <= word_idx < len(ws):
                self.seek(float(ws[word_idx]["s"]) + 0.01)

    def _word_target_span(self):
        if 0 <= self.sel < len(self.caps):
            ws = self.caps[self.sel].get("words") or []
            if 0 <= self._sel_word_idx < len(ws):
                w = ws[self._sel_word_idx]
                return (float(w["s"]), float(w["e"]), str(w.get("t") or "").strip())
        if self._deleted_word_span is not None:
            return self._deleted_word_span
        t = self.cur_t()
        return (t, t + 1.5, "")

    def _delete_selected_word(self):
        i = self.sel
        if not (0 <= i < len(self.caps)):
            return
        ws = self.caps[i].get("words") or []
        if not (0 <= self._sel_word_idx < len(ws)):
            return
        self.push_undo()
        if len(ws) <= 1:
            w0 = ws[0]
            self._deleted_word_span = (float(w0["s"]), float(w0["e"]), str(w0.get("t") or "").strip())
            self.caps.pop(i)
            self._sync_after_edit()
            self.select_caption(min(i, len(self.caps) - 1))
        else:
            span = C.delete_word(self.caps[i], self._sel_word_idx)
            if span:
                self._deleted_word_span = span
            self._sync_after_edit()
            self.select_caption(i)
        if self._deleted_word_span:
            ws_t, we_t, wt = self._deleted_word_span
            self.seek(ws_t + 0.01)
            self.status.setText(f"✔ Deleted '{wt}' ({ws_t:.2f}s–{we_t:.2f}s) — click + Image or + Text to insert there")

    def _insert_image_at_word(self, path=None):
        ws_t, we_t, _wt = self._word_target_span()
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, "Insert Image at Word Timestamp", "",
                "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif);;All Files (*)",
            )
        if not path or not os.path.isfile(path):
            return
        self.push_undo()
        dur = max(0.35, we_t - ws_t)
        lay = O.new_layer("logo", ws_t, self.duration(), e=ws_t + dur, img=path, s=0.35)
        self.ov["layers"].append(lay)
        self.cur_layer = lay["id"]
        self._layers_refresh()
        self.seek(ws_t + 0.01)
        self.status.setText(f"✔ Image inserted at {ws_t:.2f}s–{ws_t + dur:.2f}s")

    def _insert_text_at_word(self):
        ws_t, we_t, wt = self._word_target_span()
        self.push_undo()
        dur = max(0.35, we_t - ws_t)
        lay = O.new_layer("text", ws_t, self.duration(), e=ws_t + dur, text=(wt or "NEW TEXT"))
        self.ov["layers"].append(lay)
        self.cur_layer = lay["id"]
        self._layers_refresh()
        self.seek(ws_t + 0.01)
        self.status.setText(f"✔ Text inserted at {ws_t:.2f}s–{ws_t + dur:.2f}s")

    def _list_pick(self, row):
        if 0 <= row < len(self.caps):
            self.select_caption(row)
            self.seek(self.caps[row]["s"] + 0.01)

    def apply_caption_edit(self):
        i = self.sel
        if not (0 <= i < len(self.caps)):
            return
        self.push_undo()
        c = self.caps[i]
        s, e = self.s_in.value(), self.e_in.value()
        if (abs(s - c["s"]) > 1e-3 or abs(e - c["e"]) > 1e-3) and e > s:
            C.retime(c, s, e)
        old_txt = C.text_of(c)
        C.set_text(c, self.cap_text.toPlainText().replace("\n", " "))
        bp = self._brain_panel()
        if bp is not None:
            bp.caption_edited(old_txt, C.text_of(c))  # corrected names / spellings are learned
        self.cap_text.clearFocus()
        self.caps_changed()

    def edit_text_dialog(self, i):
        c = self.caps[i]
        txt, ok = QInputDialog.getText(self, tr("text"), tr("text"), text=C.text_of(c))
        if ok and txt.strip():
            self.push_undo()
            C.set_text(c, txt)
            self.caps_changed()

    def split_caption(self):
        i = C.at_time(self.caps, self.cur_t())
        if i < 0:
            i = self.sel
        if 0 <= i < len(self.caps):
            self.push_undo()
            if C.split_at(self.caps, i, self.cur_t()):
                self.caps_changed()
            else:
                self.undo_stack.pop()

    def _on_word_extracted(self, cap_i, word_i, target_lane):
        self.extract_caption_word(cap_i, word_i, target_lane)

    def extract_caption_word(self, cap_i, word_i=None, target_lane=0):
        """Extract one caption word onto its own independent timeline layer while keeping remaining words."""
        if not (0 <= cap_i < len(self.caps)):
            return False
        c = self.caps[cap_i]
        ws = c.get("words") or [{"t": w, "s": c["s"], "e": c["e"]} for w in (c.get("text") or "").split() if w]
        if len(ws) < 2 and word_i is None:
            return False
        if word_i is None:
            choices = ["%d: %s" % (idx + 1, (w.get("t") or "").strip()) for idx, w in enumerate(ws)]
            pick, ok = QInputDialog.getItem(self, "Extract Word", "Choose word to move to independent layer:", choices, 0, False)
            if not ok or not pick:
                return False
            word_i = choices.index(pick)
        self.push_undo()
        w, _rem = Q.extract_caption_word(self.caps, cap_i, word_i)
        if w is None:
            self.undo_stack.pop()
            return False
        s0 = float(w.get("s", c["s"]))
        e0 = max(s0 + 0.15, float(w.get("e", s0 + 0.5)))
        lay = O.new_layer("text", s0, max(self.duration(), e0), e=e0, text=(w.get("t") or "").strip(), lane=int(target_lane))
        lay["word_item"] = True
        self.ov.setdefault("layers", []).append(lay)
        self.cur_layer = lay["id"]
        self.caps_changed()
        self._layers_refresh()
        if hasattr(self, "tl"):
            self.tl.isel = ("layer", lay)
            self.tl.update()
        return True

    def merge_caption(self):
        if 0 <= self.sel < len(self.caps) - 1:
            self.push_undo()
            C.merge_next(self.caps, self.sel)
            self.caps_changed()

    def delete_caption(self):
        if 0 <= self.sel < len(self.caps):
            self.push_undo()
            del self.caps[self.sel]
            self.caps_changed()

    def add_caption(self):
        if not self.media_path:
            return
        t = self.cur_t()
        if C.at_time(self.caps, t) >= 0:
            t = self.caps[C.at_time(self.caps, t)]["e"]
        nxt = min([c["s"] for c in self.caps if c["s"] > t] + [self.duration(), t + 2.0])
        if nxt - t < 0.2:
            return
        self.push_undo()
        c = {"s": t, "e": nxt, "words": []}
        C.set_text(c, tr("text"))
        self.caps.append(c)
        self.caps_changed()
        self.select_caption(self.caps.index(c))
        self.edit_text_dialog(self.sel)

    def find_replace(self):
        a, ok = QInputDialog.getText(self, tr("find_replace"), "Find:")
        if not ok or not a:
            return
        b, ok = QInputDialog.getText(self, tr("find_replace"), "Replace with:")
        if not ok:
            return
        self.push_undo()
        for c in self.caps:
            t = C.text_of(c)
            if a in t:
                C.set_text(c, t.replace(a, b))
        self.caps_changed()

    def shift_all(self):
        d, ok = QInputDialog.getDouble(self, tr("shift_all"), tr("shift_all"), 0.0, -60, 60, 2)
        if ok and d:
            self.push_undo()
            for c in self.caps:
                C.retime(c, max(0, c["s"] + d), max(0.1, c["e"] + d))
            self.caps_changed()

    def rechunk(self):
        if not self.caps:
            return
        self.push_undo()
        words = [w for c in self.caps for w in c["words"]]
        self.caps = C.build_chunks(words, max_words=self.words_in.value())
        self.caps_changed()

    # ------------------------------------------------------------------ transcription
    def refresh_models(self):
        inst = engine.installed_models()
        cur = self.model_in.currentText() or self.settings.get("model", "")
        self.model_in.clear()
        for m in inst:
            self.model_in.addItem(m)
        if cur in inst:
            self.model_in.setCurrentText(cur)
        elif inst:
            pref = [m for m in ("small", "base", "large-v3-turbo", "medium", "tiny") if m in inst]
            self.model_in.setCurrentText(pref[0] if pref else inst[0])
        gst = engine.gpu_status()
        gmsg = {"ready": tr("gpu_yes"), "no_pack": tr("gpu_need_pack"), "none": tr("gpu_no")}[gst]
        self.gpu_label.setText(gmsg)
        self.gpu_label.setVisible(self.settings.get("pc_tips", True) and bool(gmsg))
        self._pc_advice(inst, gst)
        if not inst:
            self.log.setText(tr("no_model"))
        # models page
        while self.models_box.count():
            it = self.models_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for r, (name, size, _, note) in enumerate(engine.MODELS_INFO):
            self.models_box.addWidget(QLabel("<b>%s</b>" % name), r, 0)
            self.models_box.addWidget(QLabel(size), r, 1)
            nl = QLabel(note)
            nl.setObjectName("hint")
            nl.setWordWrap(True)
            adv = getattr(self, "_advice", None)
            if adv and adv["model"] == name and self.settings.get("pc_tips", True):
                nl.setText(note + "   ⭐ " + tr("tip_best"))
                nl.setStyleSheet("color:#5DC387")
            self.models_box.addWidget(nl, r, 2)
            if name in inst:
                ok = QLabel("✔ " + tr("installed"))
                ok.setStyleSheet("color:#4BBC7A")
                self.models_box.addWidget(ok, r, 3)
                d = QPushButton(tr("delete"))
                d.clicked.connect(lambda _=False, n=name: self._delete_model(n))
                self.models_box.addWidget(d, r, 4)
            else:
                b = QPushButton(tr("download"))
                b.setObjectName("accent")
                b.setEnabled(not self.busy)
                b.clicked.connect(lambda _=False, n=name: self.download_model(n))
                self.models_box.addWidget(b, r, 3)
        self.models_status.setText(gmsg)
        self.models_box.setColumnStretch(2, 1)
        self.gpu_btn.setVisible(gst == "no_pack")
        self.gpu_btn.setEnabled(not self.busy)

    # ------------------------------------------------------------------ advice for this PC
    def _pc_advice(self, inst, gst):
        """Read the PC once (in the background), then show what fits it and what is missing."""
        from . import pcadvice
        if pcadvice._INFO is None:
            if not getattr(self, "_pc_reading", False):
                self._pc_reading = True
                br = Bridge(self)
                br.done.connect(lambda _r: self.refresh_models())
                self._pc_bridge = br
                run_bg(pcadvice.pc_info, br)
            return
        info = pcadvice.pc_info()
        adv = self._advice = pcadvice.advise(info, inst, gst)
        on = self.settings.get("pc_tips", True)
        pc = info["gpu"] or "CPU"
        if info.get("vram"):
            pc += " (%d GB)" % info["vram"]
        pc += " · %d GB RAM · %d %s" % (info["ram"], info["cores"], tr("tip_cores"))
        cur_ok = (self.model_in.currentText() == adv["model"] and self.dev_in.currentData() in (adv["device"], "cuda"
                  if adv["device"] == "auto" else adv["device"]) and self.fast_in.isChecked() == adv["fast"])
        lines = ["<b>💡 %s</b>" % tr("tip_title"), "<span style='color:#9a9a9a'>%s</span>" % pc,
                 tr("tip_" + adv["why"]).format(model="<b>%s</b>" % adv["model"])]
        for kind, name in adv["missing"]:
            lines.append("<span style='color:#ffb347'>⚠ %s</span>" % (tr("tip_need_model").format(model=name)
                                                                      if kind == "model" else tr("tip_need_gpu")))
        if cur_ok and not adv["missing"]:
            lines.append("<span style='color:#5DC387'>✔ %s</span>" % tr("tip_ok"))
        html = "<br>".join(lines)
        self.tip_lbl.setText(html)
        self.tip_box.setVisible(on and not (cur_ok and not adv["missing"]))
        self.tip_get.setVisible(bool(adv["missing"]))
        self.tip_use.setVisible(not cur_ok)
        if hasattr(self, "models_tip"):
            self.models_tip.setText(html if on else "")

    def _tip_dismiss(self):
        """Hide the Best settings advice card and remember the user closed it."""
        if hasattr(self, "tips_on"):
            self.tips_on.setChecked(False)
        else:
            self._tips_toggled(False)
        self.tip_box.hide()
        self.gpu_label.hide()

    def _tips_toggled(self, on):
        self.settings["pc_tips"] = on
        save_settings(self.settings)
        self.gpu_label.setVisible(bool(on) and bool(self.gpu_label.text()))
        self.refresh_models()

    def _tip_apply(self):
        adv = getattr(self, "_advice", None)
        if not adv:
            return
        if self.model_in.findText(adv["model"]) >= 0:
            self.model_in.setCurrentText(adv["model"])
        self.dev_in.setCurrentIndex(max(0, self.dev_in.findData(adv["device"])))
        self.fast_in.setChecked(adv["fast"])
        self.settings.update(model=self.model_in.currentText(), device=self.dev_in.currentData(), fast=adv["fast"])
        save_settings(self.settings)
        self.status.setText("✔ " + tr("tip_done"))
        self.refresh_models()

    def _tip_get(self):
        adv = getattr(self, "_advice", None) or {}
        self._tab("models")
        for kind, name in adv.get("missing", []):
            if kind == "model":
                self.download_model(name)
                return
            if kind == "gpu_pack":
                self.download_gpu()
                return

    def _delete_model(self, name):
        if QMessageBox.question(self, tr("models"), "%s: %s?" % (tr("delete"), name)) == QMessageBox.Yes:
            engine.delete_model(name)
            self.refresh_models()

    def download_model(self, name):
        if self.busy:
            return
        self.busy = True
        self.refresh_models()
        total = engine.MODEL_BYTES.get(name, 1e9)
        timer = QTimer(self)

        def poll():
            got = engine.folder_size(engine.model_dir(name))
            self.models_status.setText("%s %s: %d%%  (%.0f MB)" % (tr("download"), name,
                                                                  min(99, got * 100 / total), got / 1e6))
        timer.timeout.connect(poll)
        timer.start(700)
        br = Bridge(self)

        def fin(_):
            timer.stop()
            self.busy = False
            self.refresh_models()
            self.models_status.setText("✔ %s %s" % (name, tr("installed")))

        def fail(msg):
            timer.stop()
            self.busy = False
            engine.delete_model(name)
            self.refresh_models()
            QMessageBox.warning(self, tr("models"), msg)
        br.done.connect(fin)
        br.failed.connect(fail)
        self._dl_bridge = br
        run_bg(lambda: engine.download_model(name), br)

    def _download_into_toast(self, t, done, failed, fn, folder, total, label):
        """Run a model download in the background and show its progress on the notification card."""
        if self.busy or self.voice_busy:
            failed("Another task is running. Try again when it ends.")
            return
        timer = QTimer(self)

        def poll():
            got = engine.folder_size(folder)
            t.update_toast(progress=min(0.99, got / max(1.0, total)),
                           text="%s: %.0f / %.0f MB" % (label, got / 1e6, total / 1e6))
        timer.timeout.connect(poll)
        timer.start(700)
        br = Bridge(self)

        def fin(_):
            timer.stop()
            self.busy = False
            done()

        def fail(m):
            timer.stop()
            self.busy = False
            failed(m)
        br.done.connect(fin)
        br.failed.connect(fail)
        self.__dict__.setdefault("_toast_bridges", []).append(br)
        self.busy = True
        run_bg(fn, br)

    def _need_speech_model(self, name="", then=None):
        """Captions need a speech model and none is on this PC (or the chosen one was deleted): a card that says
        so, with a Download button for the size that fits this PC; captions start when it is done."""
        if not name:
            name = "small" if (os.cpu_count() or 2) >= 4 else "base"
        size = dict((m[0], m[1]) for m in engine.MODELS_INFO).get(name, "")

        def start(t, done, failed):
            def ok():
                self.refresh_models()
                self.model_in.setCurrentText(name)
                done()

            def bad(m):
                engine.delete_model(name)
                self.refresh_models()
                failed(m)
            self._download_into_toast(t, ok, bad, lambda: engine.download_model(name), engine.model_dir(name),
                                      engine.MODEL_BYTES.get(name, 5e8), "Speech model " + name)
        notify_missing(self, "Speech model missing",
                       "Captions need a speech model. \"%s\" downloads once (%s), then captions work offline. "
                       "Other sizes are in Models." % (name, size), start, size, then=then, key="need_speech")

    def _need_voice_model(self, then=None):
        def start(t, done, failed):
            def ok():
                self.refresh_voice()
                done()

            def bad(m):
                self.refresh_voice()
                failed(m)
            self._download_into_toast(t, ok, bad, tts.download, tts.DIR, tts.BYTES, "Voice model")
        notify_missing(self, "Voice model not installed",
                       "Text to speech needs the Libra-TTS voice model (%.0f MB). It downloads once, then works "
                       "offline." % (tts.BYTES / 1e6), start, "%.0f MB" % (tts.BYTES / 1e6), then=then,
                       key="need_voice")

    def _check_tools(self):
        """FFmpeg does every import, preview and export: if antivirus or a cleanup removed it, say so at once."""
        from .paths import tool
        import shutil as _sh
        miss = [n for n in ("ffmpeg", "ffprobe") if not (os.path.isfile(tool(n)) or _sh.which(tool(n)))]
        if miss:
            from PySide6.QtGui import QDesktopServices
            notify(self, "FFmpeg is missing",
                   "%s was not found, so videos cannot be opened or exported. An antivirus may have removed it. "
                   "Reinstall MrCaptions to get it back (your projects stay)." % " and ".join(m + ".exe" for m in miss),
                   "error", [("Get MrCaptions", lambda t: QDesktopServices.openUrl(
                       QUrl("https://github.com/smartbwp/mrcaptions/releases/latest"))),
                             ("Close", lambda t: t.close_toast())], key="need_ffmpeg")

    def download_gpu(self):
        if self.busy:
            return
        if QMessageBox.question(self, tr("models"), tr("gpu_pack_ask")) != QMessageBox.Yes:
            return
        self.busy = True
        self.gpu_btn.setEnabled(False)
        self.gpu_prog.show()
        br = Bridge(self)
        br.progress.connect(lambda f, m: (self.gpu_prog.setValue(int(f * 1000)),
                                          self.models_status.setText("GPU pack: %d%%" % (f * 100))))

        def fin(_):
            self.busy = False
            self.gpu_prog.hide()
            from .paths import setup_dll_dirs
            setup_dll_dirs()
            self.refresh_models()

        def fail(m):
            self.busy = False
            self.gpu_prog.hide()
            self.refresh_models()
            QMessageBox.warning(self, tr("models"), m)
        br.done.connect(fin)
        br.failed.connect(fail)
        self._gpu_bridge = br
        run_bg(lambda: engine.download_gpu_pack(lambda f: br.progress.emit(f, "")), br)

    def _speech_timeline_inputs(self):
        """Return (clips, aclips) containing active speech-eligible clips on the timeline."""
        aclips = copy.deepcopy([
            a for a in self.aclips
            if not a.get("sfx") and not a.get("off") and self._tvol(Q.track_key(a)) > 0.0
        ])
        clips = copy.deepcopy(self.clips)
        if self._tvol("main") <= 0.0:
            for c in clips:
                c["off"] = True
        return clips, aclips

    @staticmethod
    def _is_untouched_audio_only(clips, aclips, path):
        """True only when the timeline is a single unmodified full-length audio clip matching path."""
        if clips or len(aclips) != 1:
            return False
        a0 = aclips[0]
        dur0 = float((a0.get("info") or {}).get("duration") or 0.0)
        return (
            a0.get("src") == path
            and not a0.get("off")
            and float(a0.get("in", 0.0)) <= 1e-3
            and float(a0.get("start", 0.0)) <= 1e-3
            and dur0 > 0.0
            and abs(float(a0.get("out", dur0)) - dur0) <= 1e-2
            and abs(float(a0.get("vol", 1.0)) - 1.0) < 1e-3
            and abs(Q.speed(a0) - 1.0) < 1e-3
        )

    def _cap_src_key(self, path=None):
        p = path if path is not None else self.media_path
        if not p:
            return ""
        try:
            return os.path.normcase(os.path.abspath(str(p)))
        except Exception:
            return str(p)

    def _has_gen_history(self, path=None):
        k = self._cap_src_key(path)
        return bool(k) and k in getattr(self, "_cap_gen_sources", set())

    def _mark_gen_done(self, path):
        k = self._cap_src_key(path)
        if not k:
            return
        if not hasattr(self, "_cap_gen_sources") or self._cap_gen_sources is None:
            self._cap_gen_sources = set()
        self._cap_gen_sources.add(k)

    def _sync_gen_btn(self):
        btn = getattr(self, "gen_btn", None)
        if btn is None:
            return
        cbtn = getattr(self, "gen_cancel_btn", None)
        from .tlicons import ui_icon
        if getattr(self, "busy", False):
            btn.setIcon(ui_icon("clock", "#042611", 13))
            btn.setText(" Generating...")
            btn.setEnabled(False)
            if cbtn is not None:
                cbtn.setVisible(True)
        else:
            btn.setEnabled(True)
            btn.setIcon(ui_icon("play_solid", "#042611", 13))
            btn.setText(" Regenerate Captions" if self._has_gen_history() else " Generate Captions")
            if cbtn is not None:
                cbtn.setVisible(False)

    def generate(self):
        self._stop_playback()
        if self.busy:
            return
        if not self.media_path:
            QMessageBox.information(self, tr("app"), tr("no_media"))
            return
        model = self.model_in.currentText()
        if not model or model not in engine.installed_models():  # none yet, or its folder was deleted
            self.refresh_models()
            self._need_speech_model(model if model in engine.MODEL_BYTES else "", then=self.generate)
            return
        self.settings["cap_out"] = self.out_in.currentData()
        self.settings.update(spoken=self.lang_in.currentData(), model=model, device=self.dev_in.currentData(),
                             fast=self.fast_in.isChecked(), words=self.words_in.value(),
                             prompt="")
        save_settings(self.settings)
        self.busy = True
        self.cancel.clear()
        self._gen_ctx = (self.media_path, self._has_gen_history(self.media_path))
        self._gen_counts = [0, 0]
        self._sync_gen_btn()
        self.prog.show()
        self.prog.set_state(BlueOceanFishProgress.STATE_PROCESSING, 0.0, "Preparing audio...", "")
        br = Bridge(self)

        def _on_gen_prog(f, txt):
            w_cnt, s_cnt = self._gen_counts
            max_w = max(1, self.words_in.value())
            est_caps = max(s_cnt, w_cnt // max_w) if w_cnt else 0
            detail = f"{est_caps} captions | {w_cnt} words generated" if w_cnt else (txt[:80] if txt else "Initializing...")
            status_lbl = txt[:50] if (f <= 0.0 and txt) else "Generating captions..."
            self.prog.set_progress(f, status=status_lbl, detail=detail)

        def _on_gen_log(m):
            self.log.setText(m)
            if self.busy and self._gen_counts[0] == 0:
                self.prog.set_state(BlueOceanFishProgress.STATE_PROCESSING, None, m[:60], "")

        br.progress.connect(_on_gen_prog)
        br.log.connect(_on_gen_log)
        br.done.connect(self._gen_done)
        br.failed.connect(self._gen_failed)
        self._gen_bridge = br
        path, lang_code, dev, fast, prompt = (self.media_path, self.lang_in.currentData(),
                                              self.dev_in.currentData(), self.fast_in.isChecked(), "")

        task = "translate" if self.out_in.currentData() == "en" else "transcribe"
        clips_all, aclips = self._speech_timeline_inputs()
        need_mix = (not Q.is_simple(clips_all, aclips)) and (not self._is_untouched_audio_only(clips_all, aclips, path))
        clips = clips_all if need_mix else None

        def job():
            src = path
            if need_mix:
                from .paths import tool
                br.progress.emit(0.0, tr("mixing"))
                src = Q.render_audio(clips or [], aclips, os.path.join(TEMP, "edit_audio.wav"), tool("ffmpeg"), media.NOWIN)
            return engine.transcribe(src, model, language=lang_code or None, device=dev, fast=fast,
                                     prompt=prompt, on_progress=lambda f, t: br.progress.emit(f, t),
                                     on_log=lambda m: br.log.emit(m), cancel=self.cancel, task=task,
                                     on_stats=lambda wc, sc: self._gen_counts.__setitem__(0, wc) or self._gen_counts.__setitem__(1, sc))
        run_bg(job, br)

    def _tpl_extras(self, caps, tid=None):
        """Template-driven caption extras: keyword coloring and contextual emojis controlled by the template."""
        from . import emoji_data as ED
        t = templates.get(tid or self.tpl_id) or {}
        caps = CT.mark_keywords(caps, bool(t.get("kw_color")))
        use_ai = bool(t.get("emoji", False))
        freq = self.settings.get("emoji_freq", "Balanced") if hasattr(self, "settings") else "Balanced"
        mx = int(self.settings.get("emoji_max", 1)) if hasattr(self, "settings") else 1
        return ED.apply_ai_emojis(caps, enabled=use_ai, frequency=freq, max_emojis=mx, respect_manual=True)

    def _on_auto_emoji_toggle(self, on: bool):
        self.settings["auto_emoji"] = bool(on)
        if hasattr(self, "emoji_freq_in"):
            self.settings["emoji_freq"] = self.emoji_freq_in.currentData() or "Balanced"
        if hasattr(self, "emoji_max_in"):
            self.settings["emoji_max"] = int(self.emoji_max_in.value())
        if self.caps:
            from . import emoji_data as ED
            self.push_undo()
            ED.apply_ai_emojis(
                self.caps, enabled=bool(on),
                frequency=self.settings.get("emoji_freq", "Balanced"),
                max_emojis=int(self.settings.get("emoji_max", 1)),
                respect_manual=True,
            )
            self.caps_changed()

    def _on_emoji_anim_toggle(self, on: bool):
        self.settings["emoji_anim_on"] = bool(on)
        self.set_opt("emoji_anim", "pop" if on else "none")
        self.set_opt("emoji_exit", "fade" if on else "none")

    def _cur_cap_for_emoji(self):
        if 0 <= getattr(self, "sel", -1) < len(self.caps):
            return self.caps[self.sel]
        return self.caps[0] if self.caps else None

    def _cap_emoji_pick(self, replace: bool = False):
        c = self._cur_cap_for_emoji()
        if c is None:
            return
        from .emoji_picker import EmojiPickerDialog
        dlg = EmojiPickerDialog(self, settings=self.settings, on_save=lambda: self._save_settings() if hasattr(self, "_save_settings") else None)
        if dlg.exec() == QDialog.Accepted and dlg.selected_emoji:
            self.push_undo()
            ems = list(c.get("emojis") or [])
            item = {"char": dlg.selected_emoji, "size": 1.0, "rot": 0.0, "opacity": 1.0}
            if replace and ems:
                ems[-1] = item
            else:
                ems.append(item)
            c["emojis"] = ems
            c["manual_emojis"] = True
            self.caps_changed()

    def _cap_emoji_remove(self):
        c = self._cur_cap_for_emoji()
        if c is None or not c.get("emojis"):
            return
        self.push_undo()
        ems = list(c.get("emojis") or [])
        ems.pop()
        c["emojis"] = ems
        c["manual_emojis"] = True
        self.caps_changed()

    def _cap_emoji_dup(self):
        c = self._cur_cap_for_emoji()
        if c is None or not c.get("emojis"):
            return
        self.push_undo()
        ems = list(c.get("emojis") or [])
        ems.append(dict(ems[-1]))
        c["emojis"] = ems
        c["manual_emojis"] = True
        self.caps_changed()

    def _cap_emoji_copy(self):
        c = self._cur_cap_for_emoji()
        if c and c.get("emojis"):
            self._copied_emojis = [dict(x) for x in c["emojis"]]

    def _cap_emoji_paste(self):
        c = self._cur_cap_for_emoji()
        copied = getattr(self, "_copied_emojis", None)
        if c is None or not copied:
            return
        self.push_undo()
        c["emojis"] = [dict(x) for x in copied]
        c["manual_emojis"] = True
        self.caps_changed()

    def to_roman(self):
        if not self.caps:
            return
        self.push_undo()
        self.caps = CT.romanize_caps(self.caps)
        self.caps_changed()
        self.log.setText("✔ " + tr("roman_done"))

    def save_my_template(self):
        name, ok = QInputDialog.getText(self, tr("save_my_tpl"), tr("tpl_name"))
        if not ok or not name.strip():
            return
        st = self.style()
        d = {k: st[k] for k in templates.DEFAULT if k in st and k != "sample"}
        d["halign"] = st.get("halign")
        tid = templates.save_user(name.strip(), d)
        self._thumb_cache.clear()
        self.tpl_id = tid
        if "Mine" in self.side_keys:
            self.side.setCurrentRow(self.side_keys.index("Mine"))
        self.fill_grid()
        self.log.setText("✔ " + tr("tpl_saved"))

    def _gen_end(self):
        self.busy = False
        self._sync_gen_btn()

    def _gen_done(self, res):
        gen_src, is_regen = getattr(self, "_gen_ctx", (self.media_path, False))
        self._gen_end()
        words, info = res
        self.push_undo()
        if self.out_in.currentData() == "roman":
            words = [dict(w, t=CT.roman(w["t"])) for w in words]
            words = [w for w in words if w["t"].strip()]
        new = C.build_chunks(words, max_words=self.words_in.value())
        new = self._tpl_extras(new)
        notify(self, "Captions ready", "%d captions made. Check them in the Captions list." % len(new), "ok",
               key="gen")
        if is_regen or self.del_cur.isChecked() or not self.caps:
            self.caps = new
        else:
            # keep the old captions; new ones only where there is none yet (never two captions at once)
            old_caps = self.caps
            new = [n for n in new if not any(o["s"] < n["e"] - 0.05 and n["s"] < o["e"] - 0.05 for o in old_caps)]
            self.caps = sorted(old_caps + new, key=lambda c: c["s"])
        self.raw_words = words
        self._mark_gen_done(gen_src)
        self._sync_gen_btn()
        self.prog.show()
        self.prog.set_state(BlueOceanFishProgress.STATE_COMPLETED, 1.0, "Completed", f"{len(new)} captions generated")
        QTimer.singleShot(2500, lambda: (self.prog.hide() if (not self.busy and self.prog.state() == BlueOceanFishProgress.STATE_COMPLETED) else None))
        self.log.setText("✔ %d captions · %s (%s %.0f%%)" % (len(new), tr("done"), info.language,
                                                            info.language_probability * 100))
        if info.language in ("ur", "hi") and not self.lang_in.currentData():
            self.log.setText(self.log.text() + "  ·  Tip: pick Urdu or Hindi in 'Spoken language' to force the script.")
        self.sel = 0 if self.caps else -1
        self.caps_changed()
        self.seek(0)
        if getattr(self, "_auto_broll_after_gen", False):
            self._auto_broll_after_gen = False
            QTimer.singleShot(150, self.run_auto_broll)

    def _gen_failed(self, msg):
        self._auto_broll_after_gen = False
        self._gen_end()
        if "Cancelled" in msg or not msg:
            self.prog.set_state(BlueOceanFishProgress.STATE_CANCELLED, None, "Cancelled", "Caption generation cancelled")
            self.log.setText(tr("cancel"))
        else:
            self.prog.set_state(BlueOceanFishProgress.STATE_FAILED, None, "Failed", msg[:100])
            self.log.setText("✖ " + msg[:300])
            notify(self, "Captions failed", msg[:240], "error",
                   [("Try again", lambda t: (t.close_toast(), self.generate())), ("Close", lambda t: t.close_toast())],
                   key="gen")

    # ------------------------------------------------------------------ files
    def import_srt(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("import_srt"), self.settings.get("last_dir", ""),
                                           "SRT (*.srt);;All (*.*)")
        if p:
            self._load_srt(p)

    def _load_srt(self, p):
        caps = C.from_srt(open(p, encoding="utf-8-sig", errors="replace").read())
        if caps:
            self.push_undo()
            self.caps = caps
            self.caps_changed()

    def project_state(self):
        tls = []
        for n, t in enumerate(getattr(self, "timelines", None) or []):
            e = {"id": t["id"], "name": t["name"], "pinned": bool(t.get("pinned"))}
            if n != self.tl_cur and t.get("data") is not None:
                e["data"] = dict(t["data"], undo=list(t["data"].get("undo") or [])[-30:], redo=[])
            tls.append(e)
        return {"media": self.media_path, "clips": self.clips, "aclips": self.aclips, "caps": self.caps,
                "cap_gen_sources": sorted(getattr(self, "_cap_gen_sources", set())),
                "tpl": self.tpl_id, "opts": self.opts, "ratio": self.ratio, "fit": self.fit, "ov": self.ov, "tflags": self.tflags, "undo": self.undo_stack[-30:],
                "inout": [self.tl.in_t, self.tl.out_t], "timelines": tls, "tl_cur": getattr(self, "tl_cur", 0),
                "_pid": self.pid, "_name": self.pname, "_home": self.pages.currentIndex() == 0}

    def restore_state(self, st):
        Q.fix_trans_fields(st)
        self._link_prev = None
        self._cap_gen_sources = set(st.get("cap_gen_sources") or [])
        tls = st.get("timelines") or []
        if tls:  # several timelines: the open one is in the main fields, the others keep their own data
            self.timelines = [{"id": t.get("id") or Q.new_id(), "name": t.get("name") or tr("timeline_n") % (n + 1),
                               "pinned": bool(t.get("pinned")), "data": t.get("data")} for n, t in enumerate(tls)]
            self.tl_cur = max(0, min(len(self.timelines) - 1, int(st.get("tl_cur") or 0)))
            self.timelines[self.tl_cur]["data"] = None
            for n, t in enumerate(self.timelines):
                if n != self.tl_cur and t["data"] is None:
                    t["data"] = self._tl_empty()
        else:
            self.timelines = [self._tl_new_entry(tr("timeline_n") % 1)]
            self.tl_cur = 0
        self._tl_tabs_refresh()
        io = (list(st.get("inout") or []) + [None, None])[:2]
        self.tl.in_t, self.tl.out_t = io
        self.tflags = st.get("tflags") or {}
        self._tracks_changed(save=False)
        clips = [c for c in st.get("clips") or [] if Q.is_blank(c) or os.path.isfile(c["src"])]
        aclips = [a for a in st.get("aclips") or [] if os.path.isfile(a["src"])]
        if clips or aclips:
            self.clips = clips
            self.aclips = aclips
            seen_bin = set()
            for c in self.clips + self.aclips:
                src = c.get("src")
                if src and src not in seen_bin:
                    seen_bin.add(src)
                    self._bin_add(src, info=c.get("info"), defer_ui=True)
            self._bin_apply_filter()
            self._seq_changed(skip_caps=True, defer_media=True)
        elif st.get("media") and os.path.isfile(st["media"]):
            self.load_media(st["media"])
        self.caps = st.get("caps", [])
        self.ov = st.get("ov") or {"layers": [], "chapters": [], "progress": {"on": False, "color": "#5BFF3A"}}
        self.ov.setdefault("layers", [])
        self.ov.setdefault("chapters", [])
        self._layers_refresh()
        if hasattr(self, "fx_items"):
            self.view.fx_items = self.fx_items()
            self.fx_refresh()
        self.undo_stack = st.get("undo", [])
        if st.get("_pid"):
            self.pid, self.pname = st["_pid"], st.get("_name", "")
        self.opts = st.get("opts", self.opts)
        self.fit_in.setCurrentIndex(max(0, self.fit_in.findData(st.get("fit", "blur"))))
        i = self.ratio_in.findData(st.get("ratio", "original"))
        self.ratio_in.setCurrentIndex(max(0, i))
        self.apply_template(st.get("tpl", self.tpl_id), push=False)
        self.caps_changed()

    def autosave(self):
        """Called after every change: the project is written ~0.7 s later (one write for a burst of edits)."""
        if getattr(self, "_loading", False):
            return
        if self.clips or self.aclips or self.caps:
            self._dirty = True
            self._save_timer.start()

    def _save_now(self, thumb=False):
        if not (self.clips or self.aclips or self.caps):
            return
        if self.pid is None:
            self.pid = projects.new_id()
            if not self.pname:
                self.pname = os.path.splitext(os.path.basename(self.media_path or "Project"))[0]
        projects.mark_open(self.pid)
        st = self.project_state()
        st["_name"] = self.pname
        try:
            projects.save(self.pid, st)
            self._dirty = False
            from .recovery_manager import RECOVERY
            RECOVERY.save_checkpoint(self.pid, st, tag="auto")
        except OSError as e:
            self.saved_lbl.setText("⚠ " + str(e)[:60])
            return
        if thumb or not os.path.isfile(projects.thumb_path(self.pid)):
            self._save_thumb()
        self.saved_lbl.setText("✔ " + tr("saved") + " " + __import__("time").strftime("%H:%M"))

    def _save_thumb(self):
        img = self.view.frame
        try:
            if img is not None and not img.isNull():
                img.scaled(480, 270, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation).save(
                    projects.thumb_path(self.pid), "JPG", 85)
                return
        except Exception:
            pass
        try:
            projects.ensure_thumb(self.pid, self.project_state())
        except Exception:
            pass

    def flush_save(self, thumb=True):
        self._save_timer.stop()
        self._save_now(thumb=thumb)

    def _is_project_open(self, pid):
        if not pid:
            return False
        if pid == self.pid and getattr(self, "pages", None) is not None and self.pages.currentIndex() != 0:
            return True
        return projects.is_open(pid)

    def _has_unsaved_changes(self):
        if getattr(self, "pages", None) is None or self.pages.currentIndex() == 0:
            return False
        return bool(
            getattr(self, "_dirty", False)
            or self._save_timer.isActive()
            or (self.pid is None and (self.clips or self.aclips or self.caps))
        )

    def _confirm_save_before_close(self):
        if not self._has_unsaved_changes():
            return True
        mb = QMessageBox(self)
        mb.setIcon(QMessageBox.Question)
        mb.setWindowTitle("Unsaved Changes")
        mb.setText(f"Save changes to '{self.pname or 'Untitled Project'}' before closing?")
        btn_save = mb.addButton("Save", QMessageBox.AcceptRole)
        btn_nosave = mb.addButton("Don't Save", QMessageBox.DestructiveRole)
        btn_cancel = mb.addButton("Cancel", QMessageBox.RejectRole)
        mb.setDefaultButton(btn_save)
        mb.exec()
        clicked = mb.clickedButton()
        if clicked is btn_save:
            self.flush_save()
            return True
        if clicked is btn_nosave:
            self._save_timer.stop()
            self._dirty = False
            return True
        return False

    def _release_media_handles(self):
        """Safely stop and release all QMediaPlayer handles and preview resources for project teardown/exit."""
        self.player.stop()
        self.player.setSource(QUrl())
        self.player_src = None
        self._ext_pause_all(stop=True, unload=True)
        if getattr(self, "vplayer", None) is not None:
            self.vplayer.stop()
            self.vplayer.setSource(QUrl())
        for pl in getattr(self, "_vt_players", {}).values():
            pl["player"].stop()
            pl["player"].setSource(QUrl())
            pl["src"] = None
            pl["play"] = None
            pl["img"] = None
            pl["proc"] = None
            pl["pending"] = None
        if self.__dict__.get("_fpipe") is not None:
            self._fpipe.forget()
        self.view._pre_adj = None
        for pl, _o in getattr(self, "_sfx_players", {}).values():
            pl.stop()
            pl.setSource(QUrl())
        for mp in (getattr(self, "bin_player", None), getattr(self, "st_player", None)):
            if mp is not None:
                mp.player.stop()
                mp.player.setSource(QUrl())
        self._thumb_cache.clear()
        self.view.vlayers = []
        self.view.frame = None

    def close_project(self):
        """Close active project, prompt to save if dirty, release project resources, and navigate to Home Page."""
        if getattr(self, "pages", None) is not None and self.pages.currentIndex() == 0:
            return True
        if not self._confirm_save_before_close():
            return False
        self._save_timer.stop()
        self.cancel.set()
        _abw = getattr(self, "_auto_broll_worker", None)
        if _abw is not None and _abw.isRunning():
            _abw.cancel()
            _abw.wait(1500)
        self._stop_playback()
        old_pid = self.pid
        self._release_media_handles()
        if old_pid:
            projects.mark_closed(old_pid)
        self._reset_edit()
        self._dirty = False
        self.cancel.clear()
        self.show_home(save=False)
        return True

    def exit_app(self):
        """File -> Exit: close active project cleanly (with save prompt if dirty) and terminate application."""
        self._exiting_app = True
        try:
            self.close()
        finally:
            if self.isVisible():
                self._exiting_app = False

    # ------------------------------------------------------------------ home / projects
    def show_home(self, save=True):
        if save:
            self.flush_save()
        if self.pid:
            projects.mark_closed(self.pid)
        self._play_wanted = False
        self.player.pause()
        self._ext_pause_all()
        self.vplayer.pause()
        self.tick.stop()
        self._set_play_icon(False)
        self.home.refresh()
        self.pages.setCurrentIndex(0)
        if getattr(self, "_act_close_proj", None) is not None:
            self._act_close_proj.setEnabled(False)
        fade_in(self.home)
        self.setWindowTitle(tr("app"))

    def _show_editor(self):
        if self.pid:
            projects.mark_open(self.pid)
        self.pages.setCurrentIndex(1)
        if getattr(self, "_act_close_proj", None) is not None:
            self._act_close_proj.setEnabled(True)
        fade_in(self.pages.currentWidget(), 220)
        self.setWindowTitle("%s - %s" % (tr("app"), self.pname or tr("new_project")))
        if hasattr(self, "_refresh_project_details"):
            self._refresh_project_details()
        if hasattr(self, "_relayout_tl_toolbar"):
            QTimer.singleShot(0, self._relayout_tl_toolbar)

    def _reset_edit(self):
        self._loading = True
        self._play_wanted = False
        self.player.stop()
        self._ext_pause_all(stop=True, unload=True)
        self.player_src = None
        self.pid, self.pname = None, ""
        self._dirty = False
        self.clips, self.aclips, self.caps = [], [], []
        self.ov = {"layers": [], "chapters": [], "progress": {"on": False, "color": "#5BFF3A"}}
        self.cur_layer = None
        self._layers_refresh()
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.bin.clear()
        self._bin_apply_filter()
        self.tflags = {}
        self._tracks_changed(save=False)
        self._link_prev = None
        self.timelines = [self._tl_new_entry(tr("timeline_n") % 1)]
        self.tl_cur = 0
        self._tl_tabs_refresh()
        self.tl.in_t = self.tl.out_t = None
        self.tl.set_mode("select")
        self._t = 0.0
        self.sel = -1
        self.csel = self.tl.csel = ("", -1)
        self.media_path, self.info = None, None
        self._cap_gen_sources = set()
        self._sync_gen_btn()
        self.view.has_media = False
        self.view.frame = None
        self.title.setText("")
        self.media_info.setText("")
        self.saved_lbl.setText("")
        self.caps_changed()
        self._loading = False

    def create_project(self, action=""):
        self._reset_edit()
        self._show_editor()
        if action == "media":
            self._tab("media")
            self.import_media(to_edit=True)
        elif action == "join":
            self._tab("media")
            ps, _ = QFileDialog.getOpenFileNames(self, tr("tile_join"), self.settings.get("last_dir", ""),
                                                 MEDIA_FILTER)
            if ps:
                self.add_media(ps, "end", None)
        elif action == "voice":
            self._tab("voice")
        elif action == "doc":
            self._tab("ai")
            if hasattr(self, "ai_panel"):
                self.ai_panel._switch_subtab(2)
        elif action == "maps":
            self._tab("ai")
            if hasattr(self, "ai_panel"):
                self.ai_panel._switch_subtab(3)
        elif action == "file":
            self.open_project()
        else:
            self._tab("media")

    def open_project_id(self, pid):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            try:
                st = projects.load(pid)
            except Exception as e:
                QMessageBox.warning(self, tr("app"), str(e))
                return
            self._reset_edit()
            missing = self._missing_srcs(st)
            if missing:
                QApplication.restoreOverrideCursor()
                missing = self._relink_missing(pid, st, missing)
                QApplication.setOverrideCursor(Qt.WaitCursor)
            self._loading = True
            try:
                self.restore_state(st)
            finally:
                self._loading = False
            self._save_timer.stop()
            self._dirty = False
            self.pid, self.pname = pid, st.get("_name") or pid
            projects.mark_open(self.pid)
            self._show_editor()
            self._tab("captions")
            QApplication.processEvents()
        finally:
            QApplication.restoreOverrideCursor()
        if missing:
            notify(self, "%d file(s) not found" % len(missing),
                   "Left out of the timeline: %s. The full project was kept as a copy in the project folder, "
                   "so nothing is lost." % ", ".join(os.path.basename(m) for m in missing[:4]), "warn", timeout=12000)

    @staticmethod
    def _missing_srcs(st):
        seen, out = set(), []
        for c in (st.get("clips") or []) + (st.get("aclips") or []):
            src = c.get("src")
            if src and src not in seen and not Q.is_blank(c) and not os.path.isfile(src):
                seen.add(src)
                out.append(src)
        return out

    def _relink_missing(self, pid, st, missing):
        """Files of the project were moved, renamed or are on a drive that is not plugged in: keep a copy of the
        whole project first (the editor leaves missing clips out and the next autosave would drop them), then let
        the user point to the folder where they are now. Returns what is still missing."""
        try:
            d = os.path.dirname(projects.thumb_path(pid))
            keep = os.path.join(d, "project.before-missing-files.json")
            if not os.path.isfile(keep):
                with open(keep, "w", encoding="utf-8") as fh:
                    json.dump(st, fh, ensure_ascii=False)
        except Exception:
            pass
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(tr("app"))
        box.setText(tr("missing_files"))
        box.setInformativeText("\n".join(os.path.basename(m) for m in missing[:8]) +
                               ("\n..." if len(missing) > 8 else "") +
                               "\n\nFind the folder where they are now (for example a USB drive)?")
        find = box.addButton("Find folder...", QMessageBox.AcceptRole)
        box.addButton("Open without them", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not find:
            return missing
        folder = QFileDialog.getExistingDirectory(self, "Folder with the missing files",
                                                  self.settings.get("last_dir", ""))
        if not folder:
            return missing
        want = {os.path.basename(m).lower(): m for m in missing}
        found, n = {}, 0
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for root, dirs, files in os.walk(folder):
                dirs[:] = [x for x in dirs if not x.startswith((".", "$"))]
                for f in files:
                    n += 1
                    k = f.lower()
                    if k in want and want[k] not in found:
                        found[want[k]] = os.path.join(root, f)
                if len(found) == len(want) or n > 200000:
                    break
        finally:
            QApplication.restoreOverrideCursor()
        for c in (st.get("clips") or []) + (st.get("aclips") or []):
            if c.get("src") in found:
                c["src"] = found[c["src"]]
        if st.get("media") in found:
            st["media"] = found[st["media"]]
        if found:
            notify(self, "Found %d of %d file(s)" % (len(found), len(missing)), folder, "ok")
        return [m for m in missing if m not in found]

    def save_project(self):
        if not self.media_path:
            return
        base = os.path.splitext(self.media_path)[0] + ".acsproj"
        p, _ = QFileDialog.getSaveFileName(self, tr("save_project"), base, "Caption project (*.acsproj)")
        if p:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(self.project_state(), f, ensure_ascii=False, indent=1)
            self.status.setText("%s %s" % (tr("saved_to"), p))

    def open_project(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("open_project"), self.settings.get("last_dir", ""),
                                           "Caption project (*.acsproj)")
        if p:
            self._load_project(p)

    def _load_project(self, p):
        try:
            self.restore_state(json.load(open(p, encoding="utf-8")))
        except Exception as e:
            QMessageBox.warning(self, tr("app"), str(e))

    # ------------------------------------------------------------------ about + updates
    def about(self):
        return self.show_about_dialog()

    def save_settings_now(self):
        save_settings(self.settings)

    def check_updates(self, silent=True):
        """silent = the check at start and every 6 hours: a new version shows the Update button and, when
        notifications are on (and the version was not skipped), a card in the corner + a Windows notification.
        From the menu (not silent): the update window, or "You have the latest version"."""
        from . import ui_update as UU
        br = Bridge(self)

        def done(info):
            self._update_info = info
            if not info:
                self.update_btn.hide()
                if not silent:
                    QMessageBox.information(self, APP_NAME, "✔ " + tr("up_to_date") + "  (v%s)" % __version__)
                return
            skipped = self.settings.get("update_skip") == info["version"]
            self.update_btn.setText("⬆  %s  v%s" % (tr("update_avail"), info["version"]))
            self.update_btn.setToolTip(tr("upd_toast"))
            self.update_btn.setVisible(not skipped or not silent)
            if not silent:
                self.ask_update()
                return
            if skipped or not UU.notify_on(self.settings) or getattr(self, "_told_this_run", None) == info["version"]:
                return
            self._told_this_run = info["version"]  # the card once per start; the Windows notice once per version
            if getattr(self, "_upd_toast", None) is None:
                self._upd_toast = UU.UpdateToast(self, info)
            if not self.isActiveWindow() and self.settings.get("update_told") != info["version"]:
                self.settings["update_told"] = info["version"]
                save_settings(self.settings)
                UU.windows_notice(self, info)

        def failed(msg):
            if not silent:
                import html
                mb = QMessageBox(self)
                mb.setWindowTitle(APP_NAME)
                mb.setIcon(QMessageBox.Information)
                mb.setTextFormat(Qt.RichText)
                mb.setTextInteractionFlags(Qt.TextBrowserInteraction)
                mb.setText(
                    "%s<br><br>Manual download:<br>"
                    '<a style="color:#3EA76A;" href="https://saeedai.com/free-auto-caption-generator/">'
                    "https://saeedai.com/free-auto-caption-generator/</a><br><br>"
                    'YouTube: <a style="color:#3EA76A;" href="https://www.youtube.com/@SaeedBwp">'
                    "youtube.com/@SaeedBwp</a><br><br>"
                    "<span style='color:#9a9a9a;font-size:11px;'>%s</span>"
                    % (html.escape(tr("upd_offline")), html.escape(msg[:200]))
                )
                mb.exec()
        br.done.connect(done)
        br.failed.connect(failed)
        self._upd_bridge = br
        run_bg(updater.check, br, quiet_net=True)
        if silent and not getattr(self, "_upd_timer", None):  # check again every 6 hours while the app is open
            self._upd_timer = QTimer(self)
            self._upd_timer.timeout.connect(lambda: self.check_updates(silent=True))
            self._upd_timer.start(6 * 3600 * 1000)

    def ask_update(self):
        from . import ui_update as UU
        info = getattr(self, "_update_info", None)
        if not info:
            self.check_updates(silent=False)
            return
        t = getattr(self, "_upd_toast", None)
        if t is not None:
            t.close_toast()
        UU.UpdateDialog(self, info).exec()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if getattr(self, "_ntoasts", None):
            from .notify import _restack
            _restack(self)
        t = getattr(self, "_upd_toast", None)
        if t is not None and t.isVisible():
            t._place()
        if hasattr(self, "cat_ph"):
            QTimer.singleShot(0, self.cat_ph.sync_pos)
        if hasattr(self, "_relayout_tl_toolbar"):
            QTimer.singleShot(0, self._relayout_tl_toolbar)

    # ------------------------------------------------------------------ export
    def export_dialog(self):
        self._stop_playback()
        if not self.media_path and not self.clips and not self.aclips:
            QMessageBox.information(self, tr("export"), tr("no_media"))
            return
        d = ExportDialog(self)
        d.setModal(False)
        d.setAttribute(Qt.WA_DeleteOnClose, False)
        self._active_export_dlg = d
        d.show()
        d.raise_()
        d.activateWindow()

    def clear_cache(self, silent=False):
        """Clear temporary cache files in TEMP and in-memory preview caches without touching projects or models."""
        def _dir_bytes(path):
            total = 0
            for root_d, _dirs, files in os.walk(path):
                for fn in files:
                    try:
                        total += os.path.getsize(os.path.join(root_d, fn))
                    except OSError:
                        pass
            return total

        size_mb = _dir_bytes(TEMP) / (1024 * 1024)
        if not silent:
            ans = QMessageBox.question(
                self, tr("clear_cache").rstrip("."), tr("clear_cache_ask") % size_mb,
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if ans != QMessageBox.Yes:
                return 0.0
        import shutil
        for name in os.listdir(TEMP):
            p = os.path.join(TEMP, name)
            try:
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.remove(p)
            except OSError:
                pass
        from PySide6.QtGui import QPixmapCache
        QPixmapCache.clear()
        for attr in ("_tf_cache",):
            d = getattr(self.view, attr, None)
            if isinstance(d, dict):
                d.clear()
        self.view._half_cache = (None, None)
        self.view._fit_cache = (None, None)
        freed = max(0.0, size_mb - _dir_bytes(TEMP) / (1024 * 1024))
        msg = tr("clear_cache_done") % freed
        self.status.setText("✔ " + msg)
        if not silent:
            QMessageBox.information(self, tr("clear_cache").rstrip("."), msg)
        return freed

    def auto_fix_captions(self):
        """AI Auto Fix for any language: Groq, Gemini, or instant offline cleanup."""
        if not self.caps:
            QMessageBox.information(self, tr("auto_fix_caps"), tr("generate"))
            return
        d = QDialog(self)
        d.setWindowTitle("🪄 " + tr("auto_fix_caps"))
        d.setMinimumWidth(480)
        lay = QVBoxLayout(d)
        f = QFormLayout()
        prov = QComboBox()
        prov.addItem("Groq API (Free tier — console.groq.com)", "groq")
        prov.addItem("Google Gemini API (Free tier — aistudio.google.com)", "gemini")
        prov.addItem("Offline Cleanup (Free, instant)", "offline")
        idx = prov.findData(self.settings.get("capfix_provider", "groq"))
        if idx >= 0:
            prov.setCurrentIndex(idx)
        key_in = QLineEdit(self.settings.get("capfix_key", ""))
        key_in.setEchoMode(QLineEdit.Password)
        key_in.setPlaceholderText("Paste your Groq or Gemini API key (works for any language)")

        key_row = QHBoxLayout()
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.setSpacing(6)
        key_row.addWidget(key_in, 1)
        eye_btn = QPushButton("👁")
        eye_btn.setCheckable(True)
        eye_btn.setFixedWidth(34)
        eye_btn.setToolTip("Show / Hide API key")
        eye_btn.toggled.connect(lambda on: key_in.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        key_row.addWidget(eye_btn)

        save_key_btn = QPushButton("💾 Save Key")
        save_key_btn.setToolTip("Save API key for future sessions")
        reset_key_btn = QPushButton("↺ Reset")
        reset_key_btn.setToolTip("Clear saved API key and reset provider")
        key_row.addWidget(save_key_btn)
        key_row.addWidget(reset_key_btn)

        key_status = QLabel("✔ Saved API key loaded." if self.settings.get("capfix_key") else "No saved API key.")
        key_status.setObjectName("hint")

        def _sync_key_enabled(_=0):
            is_off = prov.currentData() == "offline"
            key_in.setEnabled(not is_off)
            eye_btn.setEnabled(not is_off)
            save_key_btn.setEnabled(not is_off)

        def _save_key():
            self.settings["capfix_provider"] = prov.currentData()
            self.settings["capfix_key"] = key_in.text().strip()
            save_settings(self.settings)
            key_status.setText("✔ API key saved." if self.settings["capfix_key"] else "⚠ API key is empty (saved).")

        def _reset_key():
            key_in.clear()
            self.settings["capfix_key"] = ""
            self.settings["capfix_provider"] = "groq"
            gi = prov.findData("groq")
            if gi >= 0:
                prov.setCurrentIndex(gi)
            save_settings(self.settings)
            key_status.setText("↺ API key cleared and reset.")

        _sync_key_enabled()
        prov.currentIndexChanged.connect(_sync_key_enabled)
        save_key_btn.clicked.connect(_save_key)
        reset_key_btn.clicked.connect(_reset_key)

        f.addRow("AI Provider", prov)
        f.addRow("API Key", key_row)
        f.addRow("", key_status)
        lay.addLayout(f)
        ok = QPushButton("🪄 Run AI Auto Fix")
        ok.setObjectName("accent")
        can = QPushButton(tr("cancel"))
        ok.clicked.connect(d.accept)
        can.clicked.connect(d.reject)
        lay.addLayout(h("stretch", ok, can))
        if d.exec() != QDialog.Accepted:
            return
        pv, ak = prov.currentData(), key_in.text().strip()
        self.settings["capfix_provider"] = pv
        self.settings["capfix_key"] = ak
        save_settings(self.settings)
        from . import capfix
        lang = self.lang_in.currentData() if hasattr(self, "lang_in") else "auto"
        total_lines = len(self.caps)
        cf_cancel = threading.Event()

        prog = QProgressDialog("🪄 Fixing captions... (0 / %d)" % total_lines, tr("cancel"), 0, max(1, total_lines), self)
        prog.setWindowTitle("🪄 " + tr("auto_fix_caps"))
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        prog.setAutoClose(False)
        prog.setAutoReset(False)
        prog.setValue(0)
        prog.canceled.connect(lambda: (cf_cancel.set(), prog.setLabelText("Cancelling..."), self.status.setText("Cancelling Auto-fix...")))
        prog.show()

        if getattr(self, "autofix_btn", None) is not None:
            self.autofix_btn.setEnabled(False)
            self.autofix_btn.setText("⏳ Fixing captions...")

        def _restore_ui():
            try:
                prog.blockSignals(True)
                prog.close()
                prog.deleteLater()
            except Exception:
                pass
            if getattr(self, "autofix_btn", None) is not None:
                self.autofix_btn.setEnabled(True)
                self.autofix_btn.setText("🪄 " + tr("auto_fix_caps"))

        br = Bridge(self)
        br.progress.connect(lambda frac, txt: (
            prog.setMaximum(max(1, total_lines)),
            prog.setValue(min(total_lines, int(round(frac * total_lines)))),
            prog.setLabelText("🪄 Fixing captions... (%s lines)" % txt),
            self.status.setText("🪄 Fixing captions... %s" % txt),
        ))

        def _on_done(res):
            _restore_ui()
            if cf_cancel.is_set():
                self.status.setText("Auto-fix cancelled.")
                return
            self.push_undo()
            self.caps = res[0]
            self.caps_changed(push=False)
            n_fixed = int(res[1])
            msg = (
                "✔ Fixed %d caption line(s) out of %d." % (n_fixed, len(self.caps))
                if n_fixed > 0
                else "✔ Checked %d caption line(s) — no mistakes found." % len(self.caps)
            )
            self.status.setText(msg)
            QMessageBox.information(self, tr("auto_fix_caps"), msg)

        def _on_fail(m):
            _restore_ui()
            if cf_cancel.is_set() or "Cancelled" in str(m):
                self.status.setText("Auto-fix cancelled.")
                return
            self.status.setText("✖ Auto-fix failed")
            QMessageBox.warning(self, tr("auto_fix_caps"), m)

        br.done.connect(_on_done)
        br.failed.connect(_on_fail)
        self._capfix_br = br
        self.status.setText("🪄 Fixing captions...")
        run_bg(lambda: capfix.ai_fix(
            self.caps, lang, pv, ak,
            progress_cb=lambda d_n, t_n: br.progress.emit(float(d_n) / max(1, t_n), "%d / %d" % (d_n, t_n)),
            cancel=cf_cancel,
        ), br)

    def remove_silence(self):
        """Detect silent pauses (>0.45s below -35dB) in main video clips and ripple-remove them."""
        if not self.clips:
            return
        from . import smart
        br = Bridge(self)

        def job():
            spans = []
            sts = Q.starts(self.clips)
            for idx, c in enumerate(self.clips):
                if c.get("blank") or c.get("off"):
                    continue
                s0 = sts[idx]
                for a, b in smart.detect_silences(c["src"], c["in"], c["out"]):
                    sp = max(1e-3, Q.speed(c))
                    spans.append((s0 + a / sp, s0 + b / sp))
            return spans

        def apply(spans):
            if not spans:
                self.status.setText("No long silent pauses found.")
                return
            self.push_undo()
            old = [dict(c) for c in self.clips]
            removed = 0.0
            for a, b in reversed(spans):
                if b - a < 0.25:
                    continue
                for idx in reversed(range(len(self.clips))):
                    cs = Q.starts(self.clips)[idx]
                    ce = cs + Q.dur(self.clips[idx])
                    if cs < b - 0.05 and a < ce - 0.05 and not self.clips[idx].get("blank"):
                        pass
                # split at b then a and drop the middle piece
                Q.split_at(self.clips, b)
                Q.split_at(self.clips, a)
                sts = Q.starts(self.clips)
                for idx in reversed(range(len(self.clips))):
                    cs = sts[idx]
                    ce = cs + Q.dur(self.clips[idx])
                    if cs >= a - 0.02 and ce <= b + 0.02 and not self.clips[idx].get("blank"):
                        removed += Q.dur(self.clips[idx])
                        self.clips.pop(idx)
            Q.tidy(self.clips, self.aclips, True)
            self.caps = Q.remap_captions(old, self.clips, self.caps)
            self._seq_changed(keep_player=True)
            self.status.setText("✔ Removed %d pauses (%.1fs cut)." % (len(spans), removed))

        br.done.connect(apply)
        br.failed.connect(lambda m: QMessageBox.warning(self, tr("remove_silence"), m))
        self._sil_br = br
        self.status.setText("🔇 Scanning for silent pauses...")
        run_bg(job, br)

    def detect_beat_markers(self):
        """Analyze audio/video for beats and add gold beat markers onto the timeline."""
        target = None
        for a in self.aclips:
            if not a.get("vt") and not a.get("off"):
                target = (a["src"], a["in"], a["out"], a["start"], Q.speed(a))
                break
        if target is None and self.clips:
            c = self._sel_clip() or next((x for x in self.clips if not x.get("blank")), None)
            if c is not None:
                sts = Q.starts(self.clips)
                idx = self.clips.index(c)
                target = (c["src"], c["in"], c["out"], sts[idx], Q.speed(c))
        if target is None:
            return
        from . import smart
        src, inp, outp, t0, sp = target
        br = Bridge(self)

        def done(beats):
            if not beats:
                self.status.setText("No clear beats detected.")
                return
            self.push_undo()
            mks = self.markers()
            for bt in beats[:200]:
                mks.append({"t": round(t0 + bt / max(1e-3, sp), 3), "name": "Beat", "color": "#FFD600"})
            self._sync_markers()
            self.status.setText("✔ Added %d beat markers." % min(len(beats), 200))

        br.done.connect(done)
        br.failed.connect(lambda m: QMessageBox.warning(self, tr("detect_beats"), m))
        self._beat_br = br
        self.status.setText("🥁 Detecting beats...")
        run_bg(lambda: smart.detect_beats(src, inp, outp), br)

    def open_guardian(self):
        from .ui_guardian import SystemGuardianDialog
        if getattr(self, "_guardian_dlg", None) is None:
            self._guardian_dlg = SystemGuardianDialog(self)
        self._guardian_dlg.show()
        self._guardian_dlg.raise_()
        self._guardian_dlg.activateWindow()

    def _guardian_pill_update(self, s):
        if not hasattr(self, "guardian_btn") or not isinstance(s, dict):
            return
        lvl = s.get("protection_level", "NORMAL")
        avail = s.get("ram_avail_gb", 0.0)
        fg = {"NORMAL": "#3BA166", "RECOVERY": "#22D3EE", "WARNING": "#FBBF24",
              "HIGH_PRESSURE": "#FB923C", "CRITICAL": "#F87171"}.get(lvl, "#3BA166")
        self.guardian_btn.setText(f"🛡 {lvl[:4]} · {avail:.1f}GB")
        self.guardian_btn.setStyleSheet(
            f"QPushButton{{background:#151F1C;color:{fg};border:1px solid {fg};border-radius:5px;padding:3px 9px;font-size:11px;font-weight:600;}}"
            "QPushButton:hover{background:#1A2B25;}"
        )

    def _guardian_critical_checkpoint(self, tag):
        if self.clips or self.caps:
            from .recovery_manager import RECOVERY
            st = self.project_state()
            st["_name"] = self.pname or "RecoveryCheckpoint"
            RECOVERY.save_checkpoint(self.pid or "active", st, tag=tag or "critical")
            if hasattr(self, "status"):
                self.status.setText("🛡 Critical memory pressure: recovery checkpoint saved & caches trimmed.")

    def _check_crash_recovery(self):
        cand = getattr(self, "_pending_recovery", None)
        self._pending_recovery = None
        if not cand or not cand.get("state"):
            return
        if self.clips or self.caps:
            return
        saved_s = __import__("time").strftime("%Y-%m-%d %H:%M:%S", __import__("time").localtime(cand["saved_at"]))
        ans = QMessageBox.question(
            self,
            "Crash Recovery Available",
            f"MrCaptions detected an unexpected shutdown.\n\n"
            f"Project: {cand['project_name']}\n"
            f"Checkpoint: {saved_s} ({cand['tag']})\n"
            f"Content: {cand['clips_count']} clip(s), {cand['caps_count']} caption(s)\n\n"
            f"Restore recovered session safely?",
        )
        if ans == QMessageBox.Yes:
            self.pid = cand.get("project_id") or projects.new_id()
            self.pname = cand.get("project_name") or "Recovered"
            self.restore_state(cand["state"])
            self._show_editor()

    def closeEvent(self, e):
        # The updater is taking over: the project is already saved, so close right away (no Home Page, no question)
        updating = getattr(self, "_updating", False)
        # Window X on an open project: close project cleanly and return to Home Page without terminating app
        if not updating and not getattr(self, "_exiting_app", False) and getattr(self, "pages", None) is not None and self.pages.currentIndex() != 0:
            self.close_project()
            e.ignore()
            return
        # File -> Exit while project is open: confirm save / discard first
        if not updating and getattr(self, "_exiting_app", False) and getattr(self, "pages", None) is not None and self.pages.currentIndex() != 0:
            if not self.close_project():
                self._exiting_app = False
                e.ignore()
                return
        self._save_timer.stop()
        self.tick.stop()
        self._play_wanted = False
        self.cancel.set()
        _abw = getattr(self, "_auto_broll_worker", None)
        if _abw is not None and _abw.isRunning():
            _abw.cancel()
            _abw.wait(1500)
        self._release_media_handles()
        projects.mark_closed()
        from .system_guardian import GUARDIAN
        from .recovery_manager import RECOVERY
        from .task_scheduler import SCHEDULER
        self.settings["perf_mode"] = GUARDIAN.mode_pref
        self.settings["auto_protect"] = GUARDIAN.auto_protect
        save_settings(self.settings)
        RECOVERY.mark_session_clean()
        SCHEDULER.shutdown()
        try:
            if getattr(GUARDIAN, "_timer", None) is not None:
                GUARDIAN._timer.stop()
        except Exception:
            pass
        try:
            from . import ui_fx as _fx
            _fx.shutdown_hover_pool()
        except Exception:
            pass
        if getattr(self, "_tray", None) is not None:
            try:
                self._tray.hide()
                self._tray.deleteLater()
            except Exception:
                pass
            self._tray = None
        if getattr(self, "_guardian_dlg", None) is not None:
            self._guardian_dlg.hide()
            self._guardian_dlg.deleteLater()
            self._guardian_dlg = None
        e.accept()
        super().closeEvent(e)
        QApplication.closeAllWindows()
        QApplication.quit()


class _OutPath:
    """The export file = folder + name (what start() / _browse read as self.out)."""

    def __init__(self, dlg):
        self.d = dlg

    def text(self):
        n = self.d.name.text().strip() or "MrCaptions"
        ext = self.d.out_ext() if hasattr(self.d, "out_ext") else ".mp4"
        stem, cur = os.path.splitext(n)
        if cur.lower() in (".mp4", ".mp3", ".wav", ".m4a"):
            n = stem
        n += ext
        return os.path.normpath(os.path.join(self.d.folder.text().strip(), n))

    def setText(self, path):
        self.d.folder.setText(os.path.dirname(path))
        self.d.folder.setCursorPosition(0)
        self.d.folder.setToolTip(path)
        self.d.name.setText(os.path.splitext(os.path.basename(path))[0])


class GreenExportBar(QWidget):
    """Sleek dark + bright green export progress bar with centered percentage text."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._min = 0
        self._max = 1000
        self._val = 0
        self.setFixedHeight(26)

    def setRange(self, mn, mx):
        self._min = int(mn)
        self._max = max(int(mx), self._min + 1)
        self.update()

    def value(self):
        return self._val

    def setValue(self, v):
        nv = max(self._min, min(self._max, int(v)))
        if nv != self._val:
            self._val = nv
            self.update()

    def paintEvent(self, _e):
        from PySide6.QtGui import QPainter, QColor, QPen, QFont
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        rad = r.height() / 2.0
        p.setPen(QPen(QColor("#285D49"), 1.2))
        p.setBrush(QColor("#101416"))
        p.drawRoundedRect(r, rad, rad)
        frac = max(0.0, min(1.0, (self._val - self._min) / float(self._max - self._min)))
        if frac > 0.0:
            fw = max(r.height() * 0.7, r.width() * frac)
            fr = QRectF(r.left() + 1, r.top() + 1, min(r.width() - 2, fw), r.height() - 2)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#3BA166"))
            p.drawRoundedRect(fr, rad - 1, rad - 1)
        pct = int(round(frac * 100))
        f = QFont(self.font())
        f.setPixelSize(12)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#F5F7F6"))
        p.drawText(r, Qt.AlignCenter, f"{pct}%")


class _ExportHeader(QFrame):
    """Draggable dark top title bar for ExportDialog with Minimize, Maximize/Restore, and Close."""

    def __init__(self, dlg):
        super().__init__(dlg)
        self.dlg = dlg
        self._drag_pos = None
        self.setObjectName("expHeader")
        self.setFixedHeight(42)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and not self.dlg.isMaximized():
            self._drag_pos = e.globalPosition().toPoint() - self.dlg.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag_pos is not None and (e.buttons() & Qt.LeftButton):
            self.dlg.move(e.globalPosition().toPoint() - self._drag_pos)
            e.accept()

    def mouseReleaseEvent(self, _e):
        self._drag_pos = None

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.dlg._toggle_max()


class ExportDialog(QDialog):
    """Dark + green no-scroll Export Video window with preview, real hardware stats, presets, and live progress."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle(tr("export_title"))
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setMinimumSize(940, 590)
        try:
            avail = win.screen().availableGeometry()
            dw = min(1220, max(980, int(avail.width() * 0.78)))
            dh = min(730, max(610, int(avail.height() * 0.80)))
            self.resize(dw, dh)
        except Exception:
            self.resize(1120, 680)

        self.setStyleSheet("""
            ExportDialog {
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #11161D,stop:1 #0C1016);
                color: #F1F3F5; border: 1px solid #2D3847;
            }
            #expHeader {
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #1D2530,stop:1 #12171E);
                border-bottom: 1px solid #2A3544;
            }
            #expCard {
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #202834,stop:0.18 #181E27,stop:1 #131820);
                border: 1px solid #2C3746; border-top: 1px solid #3D4C60; border-radius: 9px;
            }
            #expAiCard {
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #192B25,stop:0.35 #15211E,stop:1 #121A18);
                border: 1px solid #2B764A; border-top: 1px solid #3CA166; border-radius: 9px;
            }
            #expBottom {
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #1A212B,stop:1 #11161D);
                border-top: 1px solid #2C3746;
            }
            QLabel#expCardTitle { font-size: 13px; font-weight: 700; color: #F1F3F5; }
            QLabel#k { color: #A0A9B4; font-size: 11.5px; }
            QLabel#val { color: #F1F3F5; font-size: 11.5px; font-weight: 600; }
            QLabel#foot { color: #A0A9B4; font-size: 11px; }
            QLabel#cover { background: #0B0E13; border: 1px solid #25303F; border-radius: 7px; }
            ExportDialog QComboBox, ExportDialog QLineEdit {
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #0E1319,stop:0.25 #141A23,stop:1 #18202B);
                border: 1px solid #2A3544; border-top: 1px solid #0A0E14; border-bottom: 1px solid #39475A;
                border-radius: 7px; color: #F1F3F5; padding: 3px 9px; min-height: 28px; font-size: 11.5px;
                combobox-popup: 0;
            }
            ExportDialog QComboBox QAbstractItemView {
                background: #1B232E; color: #F1F3F5; border: 1px solid #344152;
                border-radius: 7px; padding: 4px; outline: 0;
                selection-background-color: #123D27; selection-color: #3EA76A;
            }
            ExportDialog QComboBox QAbstractItemView::item {
                min-height: 26px; padding: 3px 10px;
            }
            ExportDialog QComboBox:focus, ExportDialog QLineEdit:focus { border-color: #3EA76A; }
            ExportDialog QComboBox:disabled { color: #687788; background: #131820; }
            QPushButton#expGreenBtn {
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #4DBD7C,stop:0.55 #3BA166,stop:1 #338B58);
                color: #042611; border: 1px solid #2F7F50; border-top: 1px solid #83D1A4; border-bottom: 1px solid #0C6B2A;
                border-radius: 7px; font-weight: 700; font-size: 12px; padding: 0 16px; min-height: 32px;
            }
            QPushButton#expGreenBtn:hover {
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #62C58B,stop:0.55 #41B170,stop:1 #3A9B62);
                border-top: 1px solid #BAE5CC;
            }
            QPushButton#expGreenBtn:disabled { background: #1B2C22; color: #6B7C73; border-color: #253A2E; }
            QPushButton#expDarkBtn {
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #2D3847,stop:0.55 #222B36,stop:1 #1A212B);
                color: #F1F3F5; border: 1px solid #2D3847; border-top: 1px solid #45556B; border-bottom: 1px solid #10151C;
                border-radius: 7px; font-weight: 600; font-size: 11.5px; padding: 0 12px; min-height: 30px;
            }
            QPushButton#expDarkBtn:hover {
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #384658,stop:0.55 #293442,stop:1 #1F2834);
                border-color: #46576D; border-top: 1px solid #5B6F8A;
            }
            QPushButton#expIconBtn {
                background: transparent; color: #A0A9B4; border: none; border-radius: 5px;
                font-size: 13px; min-width: 30px; min-height: 26px;
            }
            QPushButton#expIconBtn:hover { background: #263140; color: #F1F3F5; }
            QCheckBox#expCheck { spacing: 6px; color: #F1F3F5; font-size: 11.5px; }
            QCheckBox#expCheck::indicator {
                width: 14px; height: 14px; border-radius: 4px;
                border: 1.5px solid #3C4B5E; background: #0E1319;
            }
            QCheckBox#expCheck::indicator:checked {
                background: #3EA76A; border-color: #3EA76A;
            }
            QCheckBox#expCheck:disabled { color: #687788; }
        """)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- A. COMPACT TOP HEADER ----
        hdr = _ExportHeader(self)
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(14, 0, 10, 0)
        hl.setSpacing(8)
        logo_lbl = QLabel()
        ic_p = os.path.join(ASSETS, "icon.png")
        if os.path.isfile(ic_p):
            logo_lbl.setPixmap(QPixmap(ic_p).scaled(22, 22, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            logo_lbl.setText("🎬")
        t_lbl = QLabel("Export Video")
        t_lbl.setStyleSheet("font-size:14px;font-weight:700;color:#F5F7F6;")
        min_b = QPushButton("—")
        min_b.setObjectName("expIconBtn")
        min_b.setToolTip("Minimize")
        min_b.clicked.connect(self.showMinimized)
        self._max_b = QPushButton("▢")
        self._max_b.setObjectName("expIconBtn")
        self._max_b.setToolTip("Maximize / Restore")
        self._max_b.clicked.connect(self._toggle_max)
        cls_b = QPushButton("✕")
        cls_b.setObjectName("expIconBtn")
        cls_b.setToolTip("Close")
        cls_b.clicked.connect(self.reject)
        hl.addWidget(logo_lbl)
        hl.addWidget(t_lbl)
        hl.addStretch(1)
        hl.addWidget(min_b)
        hl.addWidget(self._max_b)
        hl.addWidget(cls_b)
        outer.addWidget(hdr)

        # ---- B. TWO-COLUMN MAIN CONTENT (31% Left | 69% Right) ----
        content = QWidget()
        body = QHBoxLayout(content)
        body.setContentsMargins(12, 10, 12, 10)
        body.setSpacing(10)

        # LEFT COLUMN: Video Preview Card
        prev_card = QFrame()
        prev_card.setObjectName("expCard")
        pl = QVBoxLayout(prev_card)
        pl.setContentsMargins(8, 8, 8, 6)
        pl.setSpacing(6)

        # Top badge bar inside preview card
        p_top = QHBoxLayout()
        p_badge = QLabel("Preview")
        p_badge.setStyleSheet("background:#3BA166;color:#06130A;font-size:10px;font-weight:700;border-radius:4px;padding:2px 8px;")
        self.prev_dim_badge = QLabel("")
        self.prev_dim_badge.setStyleSheet("background:#101416;color:#F5F7F6;border:1px solid #285D49;font-size:10px;font-weight:600;border-radius:4px;padding:2px 8px;")
        p_top.addWidget(p_badge)
        p_top.addStretch(1)
        p_top.addWidget(self.prev_dim_badge)
        pl.addLayout(p_top)

        self.prev_stack = QStackedWidget()
        self.prev_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.cover = QLabel()
        self.cover.setObjectName("cover")
        self.cover.setAlignment(Qt.AlignCenter)
        self.cover.setMinimumSize(220, 220)
        self.cover.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._raw_cover_img = getattr(win.view, "frame", None)
        self.prev_stack.addWidget(self.cover)

        from PySide6.QtMultimediaWidgets import QVideoWidget
        self.exp_video = QVideoWidget()
        self.exp_video.setStyleSheet("background:#0B0E10;border-radius:6px;")
        self._exp_ao = QAudioOutput(self)
        self._exp_ao.setVolume(0.95)
        self._exp_mp = QMediaPlayer(self)
        self._exp_mp.setAudioOutput(self._exp_ao)
        self._exp_mp.setVideoOutput(self.exp_video)
        self.prev_stack.addWidget(self.exp_video)
        pl.addWidget(self.prev_stack, 1)

        # Preview controls bar (Play/Pause, Timecode, Volume, Fullscreen)
        ctrl_bar = QHBoxLayout()
        ctrl_bar.setContentsMargins(2, 0, 2, 0)
        ctrl_bar.setSpacing(6)
        self.exp_play_btn = QPushButton("▶")
        self.exp_play_btn.setObjectName("expIconBtn")
        self.exp_play_btn.setFixedWidth(28)
        self.exp_play_btn.setToolTip("Play / Pause preview")
        self.exp_play_btn.clicked.connect(self._toggle_exp_preview)
        self._exp_mp.playbackStateChanged.connect(self._sync_play_icon)
        self._exp_mp.positionChanged.connect(lambda _pos: self._update_prev_tc())
        self.exp_tc_lbl = QLabel("00:00:00 / 00:00:00")
        self.exp_tc_lbl.setStyleSheet("font-size:10px;color:#D4DCD8;font-family:Consolas,monospace;")
        from .tlicons import ui_icon, ui_pixmap
        vol_ic = QLabel()
        vol_ic.setPixmap(ui_pixmap("speaker", "#A0A9B4", 14))
        vol_ic.setFixedSize(16, 16)
        self.exp_vol = QSlider(Qt.Horizontal)
        self.exp_vol.setRange(0, 100)
        self.exp_vol.setValue(95)
        self.exp_vol.setFixedWidth(64)
        self.exp_vol.setToolTip("Preview volume")
        self.exp_vol.valueChanged.connect(lambda v: (self._exp_ao.setVolume(v / 100.0), getattr(win, "ao", None) and win.ao.setVolume(v / 100.0)))
        fs_btn = QPushButton("⛶")
        fs_btn.setObjectName("expIconBtn")
        fs_btn.setFixedWidth(26)
        fs_btn.setToolTip("Expand / restore export window")
        fs_btn.clicked.connect(self._toggle_max)
        ctrl_bar.addWidget(self.exp_play_btn)
        ctrl_bar.addWidget(self.exp_tc_lbl)
        ctrl_bar.addStretch(1)
        ctrl_bar.addWidget(vol_ic)
        ctrl_bar.addWidget(self.exp_vol)
        ctrl_bar.addWidget(fs_btn)
        pl.addLayout(ctrl_bar)
        body.addWidget(prev_card, 31)

        # Keep live preview cover synced if playing timeline before export
        self._prev_timer = QTimer(self)
        self._prev_timer.setInterval(120)
        self._prev_timer.timeout.connect(self._sync_live_cover)
        self._prev_timer.start()

        # RIGHT COLUMN: Grouped Cards (No-Scroll Layout)
        right_w = QWidget()
        rl = QVBoxLayout(right_w)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)

        def _card(title_txt, obj_name="expCard", right_widget=None, icon_name=None, icon_col="#3EA76A"):
            c = QFrame()
            c.setObjectName(obj_name)
            cl = QVBoxLayout(c)
            cl.setContentsMargins(12, 9, 12, 9)
            cl.setSpacing(6)
            if title_txt is not None or right_widget is not None:
                top_r = QHBoxLayout()
                top_r.setSpacing(6)
                if icon_name:
                    icl = QLabel()
                    icl.setPixmap(ui_pixmap(icon_name, icon_col, 15))
                    icl.setFixedSize(16, 16)
                    top_r.addWidget(icl, 0, Qt.AlignVCenter)
                if title_txt:
                    tl = QLabel(title_txt)
                    tl.setObjectName("expCardTitle")
                    top_r.addWidget(tl)
                top_r.addStretch(1)
                if right_widget is not None:
                    top_r.addWidget(right_widget)
                cl.addLayout(top_r)
            return c, cl

        # ---- Card 1: File & Destination ----
        c_file, c_file_l = _card("File & Destination", icon_name="folder")
        fg = QGridLayout()
        fg.setHorizontalSpacing(10)
        fg.setVerticalSpacing(5)
        fg.setColumnMinimumWidth(0, 74)
        fg.setColumnStretch(1, 1)

        src_ref = win.media_path or (win.clips[0]["src"] if win.clips and not Q.is_blank(win.clips[0]) else "") or (
            win.aclips[0]["src"] if win.aclips else os.path.join(os.path.expanduser("~"), "Desktop", "MrCaptions_export.mp4"))
        base = os.path.splitext(src_ref)[0] + "_captions"
        self.name = QLineEdit(os.path.basename(base))
        saved_dir = win.settings.get("export_folder", "")
        init_dir = saved_dir if saved_dir and os.path.isdir(saved_dir) else os.path.dirname(base)
        self.folder = QLineEdit(init_dir)
        self.folder.setReadOnly(True)
        self.folder.setCursorPosition(0)
        self.folder.setToolTip(self.folder.text())
        self.out = _OutPath(self)
        br = QPushButton("")
        br.setIcon(ui_icon("folder", "#042611", 15))
        br.setIconSize(QSize(15, 15))
        br.setObjectName("expGreenBtn")
        br.setFixedSize(38, 28)
        br.setToolTip(tr("save_as"))
        br.clicked.connect(self._browse)
        self.name.textChanged.connect(lambda _t: self._validate_dest())

        k_nm = QLabel("Name:"); k_nm.setObjectName("k")
        k_to = QLabel("Export to:"); k_to.setObjectName("k")
        fg.addWidget(k_nm, 0, 0)
        fg.addWidget(self.name, 0, 1, 1, 2)
        fg.addWidget(k_to, 1, 0)
        fg.addWidget(self.folder, 1, 1)
        fg.addWidget(br, 1, 2)
        c_file_l.addLayout(fg)
        rl.addWidget(c_file)

        # ---- Card 2: AI Engine / Hardware ----
        c_ai, c_ai_l = _card(None, obj_name="expAiCard")
        ai_row = QHBoxLayout()
        ai_row.setSpacing(10)
        ai_ic = QLabel()
        ai_ic.setPixmap(ui_pixmap("gpu", "#3EA76A", 18))
        ai_ic.setFixedSize(20, 20)
        ai_row.addWidget(ai_ic, 0, Qt.AlignVCenter)
        ai_title = QLabel("AI Engine /\nHardware")
        ai_title.setStyleSheet("font-size:11.5px;font-weight:700;color:#3EA76A;")
        ai_row.addWidget(ai_title)

        def _metric_col(hdr_txt):
            w2 = QWidget()
            vl = QVBoxLayout(w2)
            vl.setContentsMargins(0, 0, 0, 0)
            vl.setSpacing(1)
            lb1 = QLabel(hdr_txt); lb1.setObjectName("k")
            lb2 = QLabel("Detecting..."); lb2.setObjectName("val")
            vl.addWidget(lb1)
            vl.addWidget(lb2)
            ai_row.addWidget(w2, 1)
            return lb2

        self._hw_gpu_lbl = _metric_col("GPU / VRAM")
        self._hw_ram_lbl = _metric_col("RAM")
        self._hw_sto_lbl = _metric_col("Storage")
        self._hw_pipe_lbl = _metric_col("Pipeline")
        self.bench_btn = QPushButton(" Benchmark")
        self.bench_btn.setIcon(ui_icon("bolt", "#FACC15", 14))
        self.bench_btn.setIconSize(QSize(14, 14))
        self.bench_btn.setObjectName("expDarkBtn")
        self.bench_btn.setToolTip("Test supported GPU & CPU encoders and save speed profile")
        self.bench_btn.clicked.connect(self._run_hw_benchmark)
        ai_row.addWidget(self.bench_btn)
        c_ai_l.addLayout(ai_row)
        self.ai_lbl = QLabel("")  # hidden mirror for compatibility / tooltip
        self.ai_lbl.hide()
        rl.addWidget(c_ai)

        # ---- Card 3: Video Settings ----
        self.c_video = QCheckBox("Enable Video")
        self.c_video.setChecked(win.settings.get("export_video_on", True))
        c_vid, c_vid_l = _card("Video Settings", right_widget=self.c_video, icon_name="film")
        vg = QGridLayout()
        vg.setHorizontalSpacing(12)
        vg.setVerticalSpacing(5)
        vg.setColumnMinimumWidth(0, 72)
        vg.setColumnMinimumWidth(2, 72)
        vg.setColumnStretch(1, 1)
        vg.setColumnStretch(3, 1)

        from . import export_profiles as EP
        self.preset = QComboBox()
        for pn in EP.PRESET_NAMES:
            self.preset.addItem(pn, pn)
        pi = self.preset.findData(win.settings.get("export_preset", "Custom"))
        self.preset.setCurrentIndex(pi if pi >= 0 else 4)

        self.res = QComboBox()
        bw, bh = win.canvas()
        for key, val in (("original", "original"), ("720p", 720), ("1080p", 1080), ("2K", 1440), ("4K", 2160)):
            ow, oh = Q.out_size(bw, bh, val)
            self.res.addItem("%s  (%dx%d)" % (tr("original") if key == "original" else key, ow, oh), val)
        self.res.setCurrentIndex(max(0, self.res.findData(win.settings.get("export_res", "original"))))

        self.enc = QComboBox()
        self.enc.addItem("Auto", "auto")
        for k in media.gpu_encoders():
            self.enc.addItem(media.GPU_NAMES[k], k)
        self.enc.addItem("CPU (x264)", "x264")
        gk = media.gpu_encoder()
        self.enc.setItemText(0, "Auto - " + (media.GPU_NAMES[gk] if gk else "CPU (x264)"))
        ei = self.enc.findData(win.settings.get("export_encoder", "auto"))
        if ei >= 0:
            self.enc.setCurrentIndex(ei)

        self.q = QComboBox()
        self.q.addItem(tr("q_high"), "high")
        self.q.addItem(tr("q_fast"), "fast")
        qi = self.q.findData(win.settings.get("export_quality", "high"))
        if qi >= 0:
            self.q.setCurrentIndex(qi)

        self.fmt = QLabel("MP4  ·  H.264")
        self.fmt.hide()
        self.codec = QComboBox()
        self.codec.addItem("MP4 · Auto (AI)", "auto")
        self.codec.addItem("MP4 (H.264)", "h264")
        self.codec.addItem("MP4 · H.265 (HEVC)", "hevc")
        from . import adaptive_export_manager as _AEM
        _tested = set((_AEM.get_system_profile(run_benchmark=False).get("ffmpeg") or {}).get("tested_encoders") or [])
        if any(c.startswith("av1_") for c in _tested):
            self.codec.addItem("MP4 · AV1 (Fast GPU)", "av1")
        ci = self.codec.findData(win.settings.get("export_codec", "auto"))
        self.codec.setCurrentIndex(ci if ci >= 0 else 0)

        self.fps = QComboBox()
        src_fps = (win.info or {}).get("fps") or 30
        self.fps.addItem("%s (%gfps)" % (tr("original"), round(src_fps, 2)), 0)
        for f in (24, 25, 30, 50, 60):
            self.fps.addItem("%d fps" % f, f)
        fi = self.fps.findData(win.settings.get("export_fps", 0))
        if fi >= 0:
            self.fps.setCurrentIndex(fi)

        def _lbl(t):
            lb = QLabel(t); lb.setObjectName("k"); return lb

        vg.addWidget(_lbl("Preset:"), 0, 0); vg.addWidget(self.preset, 0, 1)
        vg.addWidget(_lbl("Resolution:"), 1, 0); vg.addWidget(self.res, 1, 1)
        vg.addWidget(_lbl("Encoder:"), 2, 0); vg.addWidget(self.enc, 2, 1)
        vg.addWidget(_lbl("Quality:"), 0, 2); vg.addWidget(self.q, 0, 3)
        vg.addWidget(_lbl("Format:"), 1, 2); vg.addWidget(self.codec, 1, 3)
        vg.addWidget(_lbl("Frame rate:"), 2, 2); vg.addWidget(self.fps, 2, 3)

        self.bg = QPushButton(win.settings.get("export_bg", "#000000"))
        self.bg.setObjectName("expDarkBtn")
        self.bg.clicked.connect(self._bg)
        if not (win.info or {}).get("has_video"):
            vg.addWidget(_lbl(tr("bg") + ":"), 3, 0)
            vg.addWidget(self.bg, 3, 1)
        else:
            self.bg.hide()
        c_vid_l.addLayout(vg)
        rl.addWidget(c_vid)

        # ---- Card Row 4: Performance (left) + Caption Files (right) ----
        row4 = QHBoxLayout()
        row4.setSpacing(10)

        c_perf, c_perf_l = _card("Performance", icon_name="clock")
        gpu_tag = " (GPU accelerated)" if gk else ""
        self.fast = QCheckBox(f"Fast export{gpu_tag}")
        self.fast.setToolTip(tr("fast_export_tip"))
        self.fast.setChecked(win.settings.get("export_fast", False))
        self.small = QCheckBox("Compress (smaller file)")
        self.small.setToolTip(tr("compress_tip"))
        self.small.setChecked(win.settings.get("export_small", False))
        self.compress_lvl = QComboBox()
        self.compress_lvl.setMaxVisibleItems(10)
        self.compress_lvl.addItem(tr("compress_extreme"), "extreme")
        self.compress_lvl.addItem(tr("compress_normal"), "normal")
        self.compress_lvl.addItem(tr("compress_low"), "low")
        lvl_saved = win.settings.get("export_compress_level", "normal")
        idx = self.compress_lvl.findData(lvl_saved)
        self.compress_lvl.setCurrentIndex(idx if idx >= 0 else 1)
        self.compress_lvl.setMinimumWidth(195)
        self.compress_lvl.view().setMinimumWidth(235)
        self.compress_lvl.setEnabled(self.small.isChecked())
        c_perf_l.addWidget(self.fast)
        c_perf_l.addLayout(h(self.small, self.compress_lvl))
        self.c_range = QCheckBox(tr("export_range"))
        rng = win.inout()
        if rng:
            self.c_range.setText("%s (%s - %s)" % (tr("export_range"), win.tl.tc(rng[0]), win.tl.tc(rng[1])))
            self.c_range.setChecked(True)
            self.c_range.toggled.connect(self._estimate)
            c_perf_l.addWidget(self.c_range)
        else:
            self.c_range.hide()
        c_perf_l.addStretch(1)
        self.small.toggled.connect(self.compress_lvl.setEnabled)
        self.small.toggled.connect(self._estimate)
        self.compress_lvl.currentIndexChanged.connect(self._estimate)

        self.c_files = QCheckBox("")
        self.c_files.setChecked(win.settings.get("export_files_on", False))
        c_cap, c_cap_l = _card("Caption Files", icon_name="cc")
        cf_top = QHBoxLayout()
        cf_top.addWidget(self.c_files)
        cf_lbl = QLabel("Export caption files")
        cf_lbl.setStyleSheet("font-size:12px;font-weight:600;color:#F5F7F6;")
        cf_top.addWidget(cf_lbl)
        cf_top.addStretch(1)
        c_cap_l.addLayout(cf_top)

        self.c_srt = QCheckBox("SRT"); self.c_srt.setObjectName("expCheck")
        self.c_ass = QCheckBox("ASS"); self.c_ass.setObjectName("expCheck")
        self.c_vtt = QCheckBox("VTT"); self.c_vtt.setObjectName("expCheck")
        self.c_txt = QCheckBox("TXT"); self.c_txt.setObjectName("expCheck")
        for cb, sk in ((self.c_srt, "export_srt"), (self.c_ass, "export_ass"),
                       (self.c_vtt, "export_vtt"), (self.c_txt, "export_txt")):
            cb.setChecked(win.settings.get(sk, False))
        fw = QWidget()
        fl = QHBoxLayout(fw)
        fl.setContentsMargins(0, 4, 0, 0)
        fl.setSpacing(12)
        for c in (self.c_srt, self.c_ass, self.c_vtt, self.c_txt):
            fl.addWidget(c)
        fl.addStretch(1)
        c_cap_l.addWidget(fw)
        c_cap_l.addStretch(1)
        fw.setEnabled(self.c_files.isChecked())
        self.c_files.toggled.connect(fw.setEnabled)
        self.c_files.toggled.connect(lambda on: on and not any(
            c.isChecked() for c in (self.c_srt, self.c_ass, self.c_vtt, self.c_txt)) and self.c_srt.setChecked(True))

        # Audio only: the edit's sound as one file (all clips, sounds, voice-over and voice effects mixed)
        c_aud, c_aud_l = _card("Audio Only", icon_name="audio")
        self.c_audio = QCheckBox("Export audio only")
        self.c_audio.setToolTip("Save only the sound of the edit (every clip, sound effect and voice-over, "
                                "with their volumes and voice effects) as one audio file. No video is made.")
        self.c_audio.setChecked(bool(win.settings.get("export_audio_only", False)))
        self.a_fmt = QComboBox()
        self.a_fmt.addItem("MP3 (192 kbps)", "mp3")
        self.a_fmt.addItem("WAV (lossless)", "wav")
        self.a_fmt.addItem("M4A (AAC)", "m4a")
        ai_ = self.a_fmt.findData(win.settings.get("export_audio_fmt", "mp3"))
        self.a_fmt.setCurrentIndex(ai_ if ai_ >= 0 else 0)
        self.a_fmt.setEnabled(self.c_audio.isChecked())
        c_aud_l.addWidget(self.c_audio)
        c_aud_l.addWidget(self.a_fmt)
        c_aud_l.addStretch(1)

        row4.addWidget(c_perf, 44)
        row4.addWidget(c_aud, 24)
        row4.addWidget(c_cap, 32)
        rl.addLayout(row4)
        rl.addStretch(1)

        body.addWidget(right_w, 69)
        outer.addWidget(content, 1)

        # ---- C. FIXED BOTTOM EXPORT PROGRESS & FOOTER AREA ----
        bot = QFrame()
        bot.setObjectName("expBottom")
        bl = QVBoxLayout(bot)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.setSpacing(6)

        from .widgets import LiquidFishBar
        self.prog = LiquidFishBar(self)
        self.prog.setRange(0, 1000)
        self.prog.setValue(0)
        self.prog.hide()
        bl.addWidget(self.prog)

        stage_row = QHBoxLayout()
        self.msg = QLabel("Ready to export")
        self.msg.setStyleSheet("font-size:11px;color:#D4DCD8;")
        self.eta_lbl = QLabel("")
        self.eta_lbl.setStyleSheet("font-size:11px;color:#A7B2AD;")
        stage_row.addWidget(self.msg, 1)
        stage_row.addWidget(self.eta_lbl)
        bl.addLayout(stage_row)

        foot_sep = QFrame()
        foot_sep.setFixedHeight(1)
        foot_sep.setStyleSheet("background:#1E3D31;")
        bl.addWidget(foot_sep)

        foot_row = QHBoxLayout()
        foot_row.setSpacing(10)
        self.info = QLabel()
        self.info.setObjectName("foot")
        self.voice_done = QCheckBox()
        self.voice_done.setChecked(win.settings.get("export_voice", True))
        self.voice_done.setToolTip("Play Libra-TTS voice notification when export completes")
        vd_lbl = QLabel("🎙 Completion Voice")
        vd_lbl.setObjectName("foot")
        self.save_cfg_btn = QPushButton("💾  Save Settings")
        self.save_cfg_btn.setObjectName("expDarkBtn")
        self.save_cfg_btn.setToolTip("Save current export settings as default")
        self.save_cfg_btn.clicked.connect(lambda: self._save_export_settings(notify=True))
        self.open_btn = QPushButton("📂  " + tr("open_folder"))
        self.open_btn.setObjectName("expDarkBtn")
        self.open_btn.hide()
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(os.path.dirname(self.out.text()))))
        self.close_btn = QPushButton("Close")
        self.close_btn.setObjectName("expDarkBtn")
        self.close_btn.clicked.connect(self.reject)
        self.go = QPushButton("▶  " + tr("export"))
        self.go.setObjectName("expGreenBtn")
        self.go.setMinimumWidth(116)
        self.go.clicked.connect(self.start)
        # Enter starts the export (handled in keyPressEvent); no other button may take Enter as its default
        for _b in self.findChildren(QPushButton) + [self.go, self.close_btn, self.open_btn, self.save_cfg_btn]:
            _b.setAutoDefault(False)
            _b.setDefault(False)
        self._enter_t = 0.0
        grip = QSizeGrip(self)
        grip.setFixedSize(12, 12)

        foot_row.addWidget(self.info)
        foot_row.addStretch(1)
        foot_row.addWidget(vd_lbl)
        foot_row.addWidget(self.voice_done)
        foot_row.addWidget(self.save_cfg_btn)
        foot_row.addWidget(self.open_btn)
        foot_row.addWidget(self.close_btn)
        foot_row.addWidget(self.go)
        foot_row.addWidget(grip, 0, Qt.AlignBottom)
        bl.addLayout(foot_row)
        outer.addWidget(bot)

        # Connect signals
        self.c_video.toggled.connect(lambda on: (
            [x.setEnabled(on) for x in (self.preset, self.bench_btn, self.res, self.q, self.enc, self.codec, self.fps, self.bg, self.fast, self.small)],
            self.compress_lvl.setEnabled(on and self.small.isChecked()),
            self._estimate(),
        ))
        self.c_audio.toggled.connect(self._on_audio_only)
        self.a_fmt.currentIndexChanged.connect(self._estimate)
        if self.c_audio.isChecked():
            self._on_audio_only(True)
        self._preset_syncing = False
        self.preset.currentIndexChanged.connect(self._on_preset_changed)
        for ctrl in (self.q, self.codec, self.fast, self.small, self.compress_lvl):
            sig = ctrl.toggled if hasattr(ctrl, "toggled") else ctrl.currentIndexChanged
            sig.connect(self._mark_custom_preset)
        for c in (self.res, self.q, self.fps, self.codec):
            c.currentIndexChanged.connect(self._estimate)
        self.cancel = threading.Event()
        self.running = False
        self._export_t0 = 0.0
        self._voice_played = False
        self._estimate()
        self._update_preview_cover()
        self._update_prev_tc()
        self._validate_dest()
        QTimer.singleShot(40, self._refresh_ai_summary)

    def audio_only(self):
        return bool(getattr(self, "c_audio", None) is not None and self.c_audio.isChecked())

    def out_ext(self):
        return ("." + (self.a_fmt.currentData() or "mp3")) if self.audio_only() else ".mp4"

    def _on_audio_only(self, on):
        """Audio only turns the video off (and back on when unticked); the format list follows the tick."""
        self.a_fmt.setEnabled(on)
        if on:
            self._video_was_on = self.c_video.isChecked()
            self.c_video.setChecked(False)
        elif getattr(self, "_video_was_on", True):
            self.c_video.setChecked(True)
        self.c_video.setEnabled(not on)
        self._estimate()

    def _toggle_max(self):
        if self.isMaximized():
            self.showNormal()
            self._max_b.setText("▢")
        else:
            self.showMaximized()
            self._max_b.setText("❐")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update_preview_cover()

    def _update_preview_cover(self):
        img = getattr(self, "_raw_cover_img", None) or getattr(self.win.view, "frame", None)
        if img is not None and not img.isNull() and self.cover.width() > 20 and self.cover.height() > 20:
            self.cover.setPixmap(QPixmap.fromImage(img).scaled(
                self.cover.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        elif img is None or img.isNull():
            self.cover.setText("🎬")
        W, H = Q.out_size(*self.win.canvas(), self.res.currentData())
        ar = "9:16" if H > W else ("1:1" if W == H else "16:9")
        self.prev_dim_badge.setText(f"{W} × {H}  |  {ar}")

    def _fmt_tc(self, sec):
        s = max(0, int(round(sec or 0)))
        h0, rem = divmod(s, 3600)
        m0, s0 = divmod(rem, 60)
        return f"{h0:02d}:{m0:02d}:{s0:02d}"

    def _update_prev_tc(self):
        if self.prev_stack.currentIndex() == 1 and self._exp_mp.duration() > 0:
            cur = self._exp_mp.position() / 1000.0
            tot = self._exp_mp.duration() / 1000.0
        else:
            cur = self.win.cur_t() if hasattr(self.win, "cur_t") else 0.0
            tot = self.win.duration()
        self.exp_tc_lbl.setText(f"{self._fmt_tc(cur)} / {self._fmt_tc(tot)}")

    def _sync_live_cover(self):
        if not self.running and self.prev_stack.currentIndex() == 0:
            fr = getattr(self.win.view, "frame", None)
            if fr is not None and not fr.isNull() and fr is not getattr(self, "_last_cov_fr", None):
                self._last_cov_fr = fr
                self._raw_cover_img = fr
                self._update_preview_cover()
            self._update_prev_tc()

    def _sync_play_icon(self, state):
        self.exp_play_btn.setText("⏸" if state == QMediaPlayer.PlayingState else "▶")

    def _validate_dest(self):
        d = self.folder.text().strip()
        n = self.name.text().strip()
        if not d or not os.path.isdir(d):
            self.msg.setText("⚠ Export destination folder does not exist.")
            return False
        if not n:
            self.msg.setText("⚠ Enter an export file name.")
            return False
        if not self.running:
            self.msg.setText("Ready to export")
        return True

    def _estimate(self, *_):
        d = self.win.duration()
        rng = self.win.inout() if getattr(self, "c_range", None) is not None and self.c_range.isChecked() else None
        if rng:
            d = rng[1] - rng[0]
        m, sec = divmod(int(round(d)), 60)
        txt = "🎞  Duration: %dm %02ds" % (m, sec)
        if self.audio_only():
            kbps = {"wav": 1536.0, "m4a": 192.0}.get(self.a_fmt.currentData(), 192.0)
            mb = d * kbps / 8.0 / 1024.0
            txt += "   |   Audio file: ~ %s MB" % (max(1, round(mb)))
        elif self.c_video.isChecked():
            W, H = Q.out_size(*self.win.canvas(), self.res.currentData())
            fps = self.fps.currentData() or (self.win.info or {}).get("fps") or 30
            mbps = 8.0 * ((W * H * fps) / (1920 * 1080 * 30.0)) ** 0.75
            mbps *= 1.0 if self.q.currentData() == "high" else 0.55
            if self.small.isChecked():
                lvl = self.compress_lvl.currentData() or "normal"
                mbps *= {"extreme": 0.22, "normal": 0.33, "low": 0.52}.get(lvl, 0.33)
                ab_mbps = {"extreme": 0.10, "normal": 0.13, "low": 0.16}.get(lvl, 0.13)
            else:
                ab_mbps = 0.19
            mb = d * (mbps + ab_mbps) / 8
            sz_s = f"~ {mb / 1024:.2f} GB" if mb >= 1024 else f"~ {max(1, round(mb))} MB"
            txt += f"   |   Estimated Size: {sz_s}"
        self.info.setText(txt)
        if hasattr(self, "prev_dim_badge"):
            self._update_preview_cover()

    def _bg(self):
        c = QColorDialog.getColor(QColor(self.bg.text()), self)
        if c.isValid():
            self.bg.setText(c.name())

    def _browse(self):
        ext = self.out_ext()
        flt = {".mp3": "MP3 (*.mp3)", ".wav": "WAV (*.wav)", ".m4a": "M4A (*.m4a)"}.get(ext, "MP4 (*.mp4)")
        p, _ = QFileDialog.getSaveFileName(self, tr("save_as"), self.out.text(), flt)
        if p:
            self.out.setText(p if p.lower().endswith(ext) else p + ext)
            self._validate_dest()

    def _save_export_settings(self, notify=False):
        w = self.win
        w.settings.update(
            export_folder=self.folder.text().strip(),
            export_video_on=self.c_video.isChecked() if not self.audio_only() else getattr(self, "_video_was_on", True),
            export_audio_only=self.audio_only(),
            export_audio_fmt=self.a_fmt.currentData() or "mp3",
            export_preset=self.preset.currentData() or "Custom",
            export_res=self.res.currentData(),
            export_quality=self.q.currentData(),
            export_encoder=self.enc.currentData(),
            export_codec=self.codec.currentData() or "auto",
            export_fps=self.fps.currentData() or 0,
            export_bg=self.bg.text(),
            export_fast=self.fast.isChecked(),
            export_small=self.small.isChecked(),
            export_compress_level=self.compress_lvl.currentData() or "normal",
            export_voice=self.voice_done.isChecked(),
            export_files_on=self.c_files.isChecked(),
            export_srt=self.c_srt.isChecked(),
            export_ass=self.c_ass.isChecked(),
            export_vtt=self.c_vtt.isChecked(),
            export_txt=self.c_txt.isChecked(),
        )
        save_settings(w.settings)
        if notify:
            self.msg.setText("✔ Export settings saved!")

    def keyPressEvent(self, e):
        """Enter / Return starts the export, like pressing Export. It never cancels a running export, never starts
        a second one from a held or double-pressed key, and leaves Enter alone in a box where it means a new line
        or picks an item from an open list."""
        from PySide6.QtWidgets import QTextEdit
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not (e.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            if self.enter_starts_export(e.isAutoRepeat()):
                e.accept()
                return
            fw = QApplication.focusWidget()
            if isinstance(fw, (QPlainTextEdit, QTextEdit)):
                return super().keyPressEvent(e)
            e.accept()  # don't let QDialog press some other button (Close) on Enter
            return
        super().keyPressEvent(e)

    def enter_starts_export(self, auto_repeat=False):
        """What Enter does in this window. Returns True when it started the export."""
        import time as _t
        from PySide6.QtWidgets import QTextEdit
        fw = QApplication.focusWidget()
        if isinstance(fw, (QPlainTextEdit, QTextEdit)):
            return False  # Enter is a new line there
        if isinstance(fw, QComboBox) and fw.view().isVisible():
            return False  # Enter picks the item in the open list
        if auto_repeat or self.running or not self.go.isEnabled() or not self.go.isVisible():
            return False
        now = _t.monotonic()
        if now - self._enter_t < 1.5:  # a second Enter right away: one export only
            return False
        self._enter_t = now
        self.go.click()
        return self.running

    def start(self):
        self.win._stop_playback()
        if self.running:
            self.cancel.set()
            self.prog.stop_anim("cancelled")
            self.msg.setText("Cancelling export...")
            self.go.setEnabled(False)
            return
        if not self._validate_dest():
            QMessageBox.warning(self, "Export Video", "Please select a valid writable folder and filename.")
            return
        w = self.win
        out = self.out.text().strip()
        base = os.path.splitext(out)[0]
        caps = copy.deepcopy(w.caps)
        rng0 = w.inout() if self.c_range.isChecked() else None
        if rng0:
            caps = Q.slice_edit([], [], caps, rng0[0], rng0[1])[2]
        st = w.style()
        W, H = Q.out_size(*w.canvas(), self.res.currentData())
        written = []
        upper = st["upper"]
        files = self.c_files.isChecked()
        if files and self.c_srt.isChecked():
            open(base + ".srt", "w", encoding="utf-8-sig").write(C.to_srt(caps, upper))
            written.append(base + ".srt")
        if files and self.c_vtt.isChecked():
            open(base + ".vtt", "w", encoding="utf-8").write(C.to_vtt(caps))
            written.append(base + ".vtt")
        if files and self.c_txt.isChecked():
            open(base + ".txt", "w", encoding="utf-8-sig").write("\n".join(C.text_of(c) for c in caps))
            written.append(base + ".txt")
        if files and self.c_ass.isChecked():
            open(base + ".ass", "w", encoding="utf-8-sig").write(
                build_ass(caps, templates.get(w.tpl_id), W, H, w.opts))
            written.append(base + ".ass")
        if self.audio_only():
            self._start_audio(out, written)
            return
        if not self.c_video.isChecked():
            if not written:
                self.msg.setText("⚠ Nothing to export: turn on Enable Video, Export audio only or caption files.")
                return
            self._voice_played = False
            self._finish(written)
            return
        from .exporter import export_edit
        self.running = True
        self._voice_played = False
        self._export_t0 = time.monotonic()
        self.cancel.clear()
        self._exp_mp.stop()
        self.prev_stack.setCurrentIndex(0)
        self.go.setEnabled(True)
        self.go.setText("✕  " + tr("cancel"))
        self.close_btn.hide()
        self.open_btn.hide()
        self.prog.reset()
        self.prog.setRange(0, 1000)
        self.prog.setValue(0)
        self.prog.show()
        self.prog.start_anim()
        self.msg.setText("Exporting... 0%")
        self.eta_lbl.setText("⏱ Elapsed: 0m 00s  |  🕒 Remaining: calculating...")

        br = Bridge(self)
        br.progress.connect(self._on_export_progress)
        br.done.connect(lambda p: self._finish(written + [p]))
        br.failed.connect(self._failed)
        self._br = br
        import copy as _cp
        clips, aclips, caps = Q.apply_tracks(w.clips, w.aclips, caps, w.tflags)
        overlays, fxl = _cp.deepcopy(w.overlay_state()), _cp.deepcopy(list(w.fx_items()))
        clips, aclips, caps, st = _cp.deepcopy(clips), _cp.deepcopy(aclips), _cp.deepcopy(caps), _cp.deepcopy(st)
        rng = w.inout() if self.c_range.isChecked() else None
        if rng:
            ov2 = dict(overlays, fx=fxl)
            clips, aclips, _nc, ov2 = Q.slice_edit(clips, aclips, [], rng[0], rng[1], ov2)
            fxl = ov2.pop("fx", [])
            overlays = ov2
        fps, fast = self.fps.currentData() or (w.info or {}).get("fps") or 30, self.fast.isChecked()
        small_lvl = self.compress_lvl.currentData() if self.small.isChecked() else False
        w.settings["export_voice"] = self.voice_done.isChecked()
        save_settings(w.settings)
        bg, enc, q = self.bg.text(), self.enc.currentData(), self.q.currentData()
        pname = self.preset.currentData() or "Custom"
        c_pref = self.codec.currentData() or "auto"
        fit = w.fit if ((w.info or {}).get("has_video") and w.ratio != "original") else "fit"
        check_sp = not getattr(self, "_skip_space_check", False)  # "Export anyway" skips the free-space check once
        self._skip_space_check = False
        run_bg(lambda: export_edit(clips, aclips, caps, st, out, W, H, fps, bg=bg, encoder=enc, quality=q, fast=fast,
                                   on_progress=lambda f, m="": br.progress.emit(f, m), cancel=self.cancel,
                                   fit=fit, overlays=overlays, compress=small_lvl, fx=fxl, preset_name=pname, codec=c_pref,
                                   check_space=check_sp), br)
        try:
            from . import telemetry as _tel
            _tel.capture("export_started", {"width": W, "height": H, "fps": float(fps or 30), "encoder": str(enc), "clips": len(clips), "aclips": len(aclips), "caps": len(caps)})
        except Exception:
            pass

    def _start_audio(self, out, written):
        """Export only the sound: the same mix the video would get (track mutes, In / Out range included)."""
        from . import item_export as IE
        from .paths import tool
        w = self.win
        self.win.settings["export_audio_fmt"] = self.a_fmt.currentData() or "mp3"
        clips, aclips, caps = Q.apply_tracks(w.clips, w.aclips, copy.deepcopy(w.caps), w.tflags)
        clips, aclips = copy.deepcopy(clips), copy.deepcopy(aclips)
        rng = w.inout() if self.c_range.isChecked() else None
        if rng:
            clips, aclips = Q.slice_edit(clips, aclips, [], rng[0], rng[1])[:2]
        if not IE.has_sound(clips, aclips):
            self.msg.setText("⚠ This edit has no sound to export.")
            return
        length = (rng[1] - rng[0]) if rng else w.duration()
        self.running = True
        self._voice_played = False
        self._export_t0 = time.monotonic()
        self.cancel.clear()
        self._exp_mp.stop()
        self.go.setText("✕  " + tr("cancel"))
        self.close_btn.hide()
        self.open_btn.hide()
        self.prog.reset()
        self.prog.setRange(0, 1000)
        self.prog.setValue(0)
        self.prog.show()
        self.prog.start_anim()
        self.msg.setText("Exporting audio... 0%")
        br = Bridge(self)
        br.progress.connect(self._on_export_progress)
        br.done.connect(lambda p: self._finish(written + [p]))
        br.failed.connect(self._failed)
        self._br = br
        cancel = self.cancel
        run_bg(lambda: IE.audio_only(clips, aclips, out, tool("ffmpeg"), on_progress=lambda f, m="": br.progress.emit(f, m),
                                     cancel=cancel, nowin=media.NOWIN, length=length), br)

    def _on_export_progress(self, f, m=""):
        if not self.running or self.cancel.is_set():
            return
        frac = max(0.0, min(1.0, float(f or 0.0)))
        self.prog.setValue(int(frac * 1000))
        pct = int(round(frac * 100))
        detail = f"  |  {m}" if m else ""
        self.msg.setText(f"Exporting... {pct}%{detail}")
        if self._export_t0 > 0:
            elapsed = max(0.1, time.monotonic() - self._export_t0)
            el_s = int(round(elapsed))
            el_txt = f"⏱ Elapsed: {el_s // 60}m {el_s % 60:02d}s"
            if frac >= 0.02:
                rem = int(round(elapsed * (1.0 - frac) / frac))
                self.eta_lbl.setText(f"{el_txt}  |  🕒 Remaining: ~ {rem // 60}m {rem % 60:02d}s")
            else:
                self.eta_lbl.setText(f"{el_txt}  |  🕒 Remaining: calculating...")
        if hasattr(self.win, "_bg_exports") and self in self.win._bg_exports and not self.isVisible():
            if hasattr(self.win, "status"):
                self.win.status.setText(f"⏳ Background export: {pct}%{detail}")
            if hasattr(self.win, "_update_bg_export_ui"):
                self.win._update_bg_export_ui(pct, detail)

    def _go_home_background(self):
        """Hide ExportDialog without cancelling export, keep it alive in background, and go Home."""
        if not hasattr(self.win, "_bg_exports"):
            self.win._bg_exports = []
        if self not in self.win._bg_exports:
            self.win._bg_exports.append(self)
        self.hide()
        if hasattr(self.win, "status"):
            self.win.status.setText("⏳ Exporting in background — you can open or create another project")
        if hasattr(self.win, "_update_bg_export_ui"):
            pct = int(round(self.prog.value() / 10.0)) if hasattr(self, "prog") else 0
            self.win._update_bg_export_ui(pct)
        if hasattr(self.win, "show_home"):
            self.win.show_home()

    def _play_done_voice(self):
        if self._voice_played or self.cancel.is_set():
            return
        wav = os.path.join(ASSETS, "export_done.wav")
        if not os.path.isfile(wav):
            return
        self._voice_played = True
        try:
            self._done_ao = QAudioOutput(self)
            self._done_ao.setVolume(0.95)
            self._done_mp = QMediaPlayer(self)
            self._done_mp.setAudioOutput(self._done_ao)
            self._done_mp.setSource(QUrl.fromLocalFile(wav))
            self._done_mp.play()
        except Exception:
            pass

    def _toggle_exp_preview(self):
        if self.prev_stack.currentIndex() == 1:
            if self._exp_mp.playbackState() == QMediaPlayer.PlayingState:
                self._exp_mp.pause()
            else:
                self._exp_mp.play()
        elif hasattr(self.win, "toggle_play"):
            self.win.toggle_play()
            self.exp_play_btn.setText("⏸" if getattr(self.win, "_playing", False) else "▶")

    def _finish(self, files):
        if self.cancel.is_set():
            self._failed("Cancelled")
            return
        self.running = False
        self.go.setEnabled(True)
        self.go.setText("▶  " + tr("export"))
        self.prog.show()
        self.prog.setValue(1000)
        self.prog.stop_anim("completed")
        if self._export_t0 > 0:
            el_s = int(round(max(0.0, time.monotonic() - self._export_t0)))
            self.eta_lbl.setText(f"⏱ Elapsed: {el_s // 60}m {el_s % 60:02d}s  |  ✔ Completed")
            try:
                from . import telemetry as _tel
                _tel.capture("export_completed", {"elapsed_s": el_s})
            except Exception:
                pass
        else:
            self.eta_lbl.setText("✔ Completed")
        self.msg.setText("✔ %s: %s" % (tr("done"), os.path.basename(files[-1]) if files else ""))
        self.open_btn.show()
        self.close_btn.setText(tr("close"))
        self.close_btn.show()
        if hasattr(self.win, "_bg_exports") and self in self.win._bg_exports:
            self.win._bg_exports.remove(self)
            fn = os.path.basename(files[-1]) if files else ""
            if not self.isVisible():
                if hasattr(self.win, "status"):
                    self.win.status.setText("✔ Background export done: %s" % fn)
                if hasattr(self.win, "_update_bg_export_ui"):
                    self.win._update_bg_export_ui(100, f" ({fn})" if fn else "", done=True)
                    self.win._active_export_dlg = self
                notify(self.win, "Export finished", fn, "ok",
                       [("Show", lambda t: (t.close_toast(), self.win._restore_bg_export()))], timeout=12000,
                       key="export", tray=False)
        mp4 = next((p for p in reversed(files) if isinstance(p, str) and p.lower().endswith(".mp4") and os.path.isfile(p)), None)
        if mp4:
            self._exp_mp.setSource(QUrl.fromLocalFile(mp4))
            self.prev_stack.setCurrentIndex(1)
            if self.voice_done.isChecked():
                self._play_done_voice()
                QTimer.singleShot(2500, lambda: self.isVisible() and self._exp_mp.play())
            else:
                self._exp_mp.play()
        elif self.voice_done.isChecked():
            self._play_done_voice()

    def _failed(self, m):
        self.running = False
        self.go.setEnabled(True)
        self.go.setText("▶  " + tr("export"))
        self.close_btn.setText("Close")
        self.close_btn.show()
        if hasattr(self.win, "_bg_exports") and self in self.win._bg_exports:
            self.win._bg_exports.remove(self)
            if not self.isVisible() and hasattr(self.win, "_update_bg_export_ui"):
                self.win._update_bg_export_ui(0, f" ({m[:60]})" if m else "", failed=True)
                if "Cancel" not in (m or ""):
                    notify(self.win, "Export failed", (m or "")[-240:], "error",
                           [("Show", lambda t: (t.close_toast(), self.win._restore_bg_export()))], key="export")
        self.eta_lbl.setText("")
        if "Cancel" in (m or ""):
            self.prog.stop_anim("cancelled")
            self.msg.setText("✖ Export cancelled")
        else:
            self.prog.stop_anim("error")
            self.msg.setText("✖ " + (m or "Export failed")[-400:])
            exc = getattr(getattr(self, "_br", None), "exc", None)
            try:
                from . import telemetry as _tel
                _tel.capture_error("export", m, exc=exc)
            except Exception:
                pass
            from . import diskspace as DS
            if exc and isinstance(exc[1], DS.DiskFullError) and exc[1].precheck and self.isVisible():
                self._disk_full_box(exc[1])
            elif self.isVisible():
                try:  # the brain says why in plain words, frees its own old temp files, offers to try again
                    from .ui_brain import export_failed
                    export_failed(self, m, exc)
                except Exception:
                    traceback.print_exc()
                    if exc and isinstance(exc[1], DS.DiskFullError):
                        self._disk_full_box(exc[1])

    def _disk_full_box(self, err):
        """Not enough space: say which drive and how much. Before the export starts the size is only an
        estimate, so the user may still try ("Export anyway")."""
        box = QMessageBox(QMessageBox.Warning, "Not enough disk space", str(err), QMessageBox.NoButton, self)
        again = box.addButton("Export anyway", QMessageBox.AcceptRole) if err.precheck else None
        box.addButton("OK" if again is None else "Cancel", QMessageBox.RejectRole)
        box.exec()
        if again is not None and box.clickedButton() is again:
            self._skip_space_check = True
            self.start()

    def _on_preset_changed(self, *_):
        from . import export_profiles as EP
        pname = self.preset.currentData()
        if not pname or pname == "Custom":
            return
        cfg = EP.preset_config(pname)
        self._preset_syncing = True
        try:
            qi = self.q.findData(cfg.get("quality", "high"))
            if qi >= 0:
                self.q.setCurrentIndex(qi)
            self.fast.setChecked(bool(cfg.get("fast", False)))
            comp = cfg.get("compress")
            self.small.setChecked(bool(comp))
            if comp:
                ci = self.compress_lvl.findData(comp)
                if ci >= 0:
                    self.compress_lvl.setCurrentIndex(ci)
        finally:
            self._preset_syncing = False
        self._estimate()
        self._refresh_ai_summary()

    def _mark_custom_preset(self, *_):
        if getattr(self, "_preset_syncing", False):
            return
        idx = self.preset.findData("Custom")
        if idx >= 0 and self.preset.currentIndex() != idx:
            self.preset.blockSignals(True)
            self.preset.setCurrentIndex(idx)
            self.preset.blockSignals(False)
        self._refresh_ai_summary()

    def _refresh_ai_summary(self):
        from . import adaptive_export_manager as AEM, ai_decision_engine as AI
        try:
            prof = AEM.get_system_profile(output_path=self.folder.text().strip(), run_benchmark=False)
            hw, gpu, ff = prof["hardware"], prof["gpu"], prof["ffmpeg"]
            W, H = Q.out_size(*self.win.canvas(), self.res.currentData())
            fps = self.fps.currentData() or (self.win.info or {}).get("fps") or 30
            tl_ctx = AI.timeline_complexity(self.win.clips, self.win.aclips, self.win.caps, self.win.overlay_state(), self.win.fx_items(), W, H, fps)
            plan = AI.decide_pipeline(hw, gpu, ff, prof.get("benchmarks"), tl_ctx,
                                      encoder=self.enc.currentData(), quality=self.q.currentData(),
                                      fast=self.fast.isChecked(), compress=self.small.isChecked(),
                                      caps=self.win.caps, st=self.win.style(),
                                      codec_pref=self.codec.currentData() or "auto")
            pri = gpu.get("primary") or {}
            bmarks = prof.get("benchmarks") or {}
            best_b = bmarks.get(plan["codec"])
            gname = pri.get("name") or "CPU Only"
            vram = pri.get("vram_gb")
            self._hw_gpu_lbl.setText(f"{gname} ({vram:.2f} GB)" if vram else gname)
            self._hw_ram_lbl.setText(f"{hw['ram_avail_gb']:.1f} / {hw['ram_total_gb']:.0f} GB")
            self._hw_sto_lbl.setText(str((hw.get("storage") or {}).get("type") or "Unavailable"))
            self._hw_pipe_lbl.setText(plan.get("method_label") or "CPU")
            if best_b and best_b.get("ok"):
                self.bench_btn.setText(f"⚡ Benchmark\n{best_b['fps']} fps")
            else:
                self.bench_btn.setText("⚡ Benchmark")
            fps_s = f" · Bench: {best_b['fps']} fps" if best_b and best_b.get("ok") else ""
            self.ai_lbl.setText(f"{gname} · Pipeline: {plan['method_label']}{fps_s}")
        except Exception as e:
            self._hw_gpu_lbl.setText("Unavailable")
            self._hw_ram_lbl.setText("Unavailable")
            self._hw_sto_lbl.setText("Unavailable")
            self._hw_pipe_lbl.setText("CPU fallback")
            self.ai_lbl.setText(str(e)[:120])

    def _run_hw_benchmark(self):
        self.bench_btn.setEnabled(False)
        self.bench_btn.setText("Testing...")
        br = Bridge(self)
        from . import adaptive_export_manager as AEM
        br.done.connect(lambda _p: (self.bench_btn.setEnabled(True), self._refresh_ai_summary()))
        br.failed.connect(lambda e: (self.bench_btn.setEnabled(True), self.bench_btn.setText("⚡ Benchmark"), self.msg.setText(str(e))))
        self._bench_br = br
        run_bg(lambda: AEM.get_system_profile(output_path=self.folder.text().strip(), run_benchmark=True, force_rescan=True), br)

    def reject(self):
        self.cancel.set()
        _abw = getattr(self, "_auto_broll_worker", None)
        if _abw is not None and _abw.isRunning():
            _abw.cancel()
            _abw.wait(1500)
        if hasattr(self, "_prev_timer"):
            self._prev_timer.stop()
        if hasattr(self, "_exp_mp"):
            self._exp_mp.stop()
            self._exp_mp.setSource(QUrl())
        if hasattr(self, "_done_mp"):
            self._done_mp.stop()
            self._done_mp.setSource(QUrl())
        if hasattr(self, "prog") and hasattr(self.prog, "stop_anim"):
            self.prog.stop_anim()
        super().reject()
