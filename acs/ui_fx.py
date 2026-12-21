"""Video Effects Library UI (Phase 1) + shared Preview & Timeline FX Management.

Supports:
- Searchable 6-category Video Effects Library (Retro & Vintage, Noise & Texture, Glitch & Distortion,
  Cinematic & Light, Blur & Motion, Film & Camera + Overlays & More)
- Compact HiDPI 82x46 animated effect cards using local fx_sample.jpg OR live Selected Video frame
- Bounded LRU preview cache + generation-token cancellation when moving rapidly across thumbnails
- Timeline FX add, move, resize, selection sync, undo/redo, and save/restore
"""
from __future__ import annotations

import math
import os
import uuid
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal, QObject
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from . import fx as FX
from .design_system import SIDEBAR_W, card_css, elide_text, fav_btn_css, icon_btn_css, section_heading_css, sidebar_css, sort_combo_css
from .effects_cache import FX_CACHE
from .i18n import tr
from .usage_tracker import SORT_OPTIONS, USAGE
from .paths import ASSETS


NONE_ID = "__none__"  # the "None" card: no effect (takes effects away)


def fx_name(fid: str) -> str:
    if fid == NONE_ID:
        t = tr("fx_none_card")
        return t if t != "fx_none_card" else "None (no effect)"
    cfid = FX.resolve_id(fid)
    t = tr("fx_" + cfid)
    if t != "fx_" + cfid:
        return t
    return FX.NAMES.get(cfid, FX.NAMES.get(fid, fid))


_FX_RAW_SAMPLE = None
_FX_SAMPLE = {}
_HOVER_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fx_hover")


def shutdown_hover_pool():
    try:
        _HOVER_POOL.shutdown(wait=False, cancel_futures=True)
    except Exception:
        pass


def _raw_sample():
    """Load the local watermelon portrait asset once without modifying the original source."""
    global _FX_RAW_SAMPLE
    if _FX_RAW_SAMPLE is None:
        p = os.path.join(ASSETS, "fx_sample.jpg")
        if os.path.isfile(p):
            im = QImage(p)
            if not im.isNull():
                _FX_RAW_SAMPLE = im.convertToFormat(QImage.Format_RGB32)
    return _FX_RAW_SAMPLE


def _fit_proxy(src_im: QImage, w: int, h: int) -> QImage:
    """Cover-crop a QImage cleanly into a (w, h) RGB32 proxy without mutating src_im."""
    key = (int(src_im.cacheKey()), w, h)
    cached = _FX_SAMPLE.get(key)
    if cached is not None:
        return cached
    scaled = src_im.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    sx = max(0, (scaled.width() - w) // 2)
    sy = max(0, int((scaled.height() - h) * 0.45))
    crop = scaled.copy(sx, sy, w, h).convertToFormat(QImage.Format_RGB32)
    if len(_FX_SAMPLE) > 64:
        _FX_SAMPLE.clear()
    _FX_SAMPLE[key] = crop
    return crop


def _sample(w: int, h: int) -> QImage:
    """Default local watermelon preview proxy; falls back to painted scene only if asset missing."""
    key = ("default", w, h)
    if key in _FX_SAMPLE:
        return _FX_SAMPLE[key]
    raw = _raw_sample()
    if raw is not None:
        im = _fit_proxy(raw, w, h)
        _FX_SAMPLE[key] = im
        return im
    im = QImage(w, h, QImage.Format_RGB32)
    p = QPainter(im)
    p.setRenderHint(QPainter.Antialiasing, True)
    g = QLinearGradient(0, 0, 0, h * 0.7)
    g.setColorAt(0, QColor("#1e3c72"))
    g.setColorAt(0.55, QColor("#d96b43"))
    g.setColorAt(1, QColor("#f7b267"))
    p.fillRect(0, 0, w, h, QBrush(g))
    p.end()
    _FX_SAMPLE[key] = im
    return im


def render_preview_image(fid: str, base_im: QImage, w: int, h: int, t: float = None, amt: float = None,
                         params: dict = None, before_after: bool = False) -> QImage:
    """Render an actual effect preview QImage (thread-safe! usable off main thread)."""
    out = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, w, h), 8, 8)
    p.setClipPath(clip)
    cfid = FX.resolve_id(fid)
    meta = FX.get_meta(cfid)
    if not cfid or not meta:
        p.drawImage(0, 0, base_im)
        p.end()
        return out

    eff_amt = meta["default_amt"] if amt is None else max(0.0, min(1.0, float(amt)))
    e = FX.normalize_item({
        "id": "thumb",
        "fx": cfid,
        "start": 0.0,
        "dur": meta["default_dur"],
        "amt": eff_amt,
        "enabled": True,
        "params": dict(params) if params else FX.default_params(cfid),
    })
    if t is None:
        t = e["dur"] * (0.5 if meta["loops"] else 0.22)
    im = FX.frame_image(base_im.copy(), [e], t)
    p.drawImage(0, 0, im)
    p.setClipPath(clip)
    FX.draw(p, [e], t, w, h, is_preview_card=True)
    if before_after:
        split_x = w // 2
        p.save()
        p.setClipRect(QRectF(0, 0, split_x, h))
        p.drawImage(0, 0, base_im)
        p.restore()
        p.setPen(QPen(QColor("#12DCEB"), 2))
        p.drawLine(split_x, 0, split_x, h)
    p.end()
    return out


def render_preview(fid, base_im, w, h, t=None, amt=None, before_after=False):
    im = render_preview_image(fid, base_im, w, h, t=t, amt=amt, before_after=before_after)
    return QPixmap.fromImage(im)


def thumb(fid, w=82, h=46, t=None, src_im=None):
    base = _fit_proxy(src_im, w * 2, h * 2) if (src_im is not None and not src_im.isNull()) else _sample(w * 2, h * 2)
    pm = QPixmap.fromImage(render_preview_image(fid, base, w * 2, h * 2, t=t))
    pm.setDevicePixelRatio(2.0)
    return pm


class _HoverSignals(QObject):
    ready = Signal(int, str, int, QImage)


class FxGridDelegate(QStyledItemDelegate):
    """Draws rounded effect cards matching TransGridDelegate (play badge, favorite star, hover glow, green selected check)."""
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

        if idx.data(Qt.UserRole + 2):
            p.setBrush(QColor(0, 0, 0, 145))
            p.drawEllipse(QPointF(tr_rect.left() + 10, tr_rect.top() + 10), 7.5, 7.5)
            p.setPen(QColor("#facc15"))
            f_st = QFont(opt.font)
            f_st.setPixelSize(10)
            p.setFont(f_st)
            p.drawText(QRectF(tr_rect.left() + 2, tr_rect.top() + 2, 16, 16), Qt.AlignCenter, "★")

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

        nm = str(idx.data(Qt.DisplayRole) or "")
        f = QFont(opt.font)
        f.setPixelSize(11)
        f.setBold(sel)
        p.setFont(f)
        p.setPen(QColor("#f8fafc" if (sel or hov) else "#cbd5e1"))
        p.drawText(QRectF(r.x() + 4, tr_rect.bottom() + 2, r.width() - 8, 18), Qt.AlignCenter, elide_text(f, nm, r.width() - 10))
        p.restore()


class FxGrid(QListWidget):
    """Effects gallery matching TransGrid: grid sizes, favorites, recents, and real hover previews."""
    hover_changed = Signal(str, bool)  # (effect_name_or_id, is_loading)
    fav_toggled = Signal(str)
    apply_requested = Signal(str)

    _SIZES = {
        "sm": (QSize(92, 52), QSize(106, 82)),
        "md": (QSize(116, 65), QSize(130, 96)),
        "lg": (QSize(144, 81), QSize(158, 112)),
    }

    def __init__(self):
        super().__init__()
        self._grid_sz = "md"
        self._favs = set()
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(self._SIZES["md"][0])
        self.setGridSize(self._SIZES["md"][1])
        self.setSpacing(4)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setUniformItemSizes(True)
        self.setWordWrap(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setMouseTracking(True)
        self.setItemDelegate(FxGridDelegate(self))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._card_menu)
        self._hot = None
        self._k = 0
        self._gen = 0
        self._src_getter = None
        self._stills = {}
        self._sigs = _HoverSignals(self)
        self._sigs.ready.connect(self._on_async_frame)
        self._timer = QTimer(self)
        self._timer.setInterval(55)
        self._timer.timeout.connect(self._step)
        self.itemEntered.connect(self._enter)

    def mimeTypes(self):
        return ["application/x-mrcaptions-effect"]

    def mimeData(self, items):
        from PySide6.QtCore import QMimeData
        md = QMimeData()
        if items:
            fid = str(items[0].data(Qt.UserRole) or "")
            md.setData("application/x-mrcaptions-effect", fid.encode("utf-8"))
        return md

    def set_source_getter(self, fn):
        self._src_getter = fn
        self.invalidate_stills()

    def invalidate_stills(self):
        self._stills.clear()

    def _source_image(self):
        if callable(self._src_getter):
            im = self._src_getter()
            if im is not None and not im.isNull():
                return im
        return None

    def _src_sig(self, src_im):
        return int(src_im.cacheKey()) if (src_im is not None and not src_im.isNull()) else 0

    def set_favs(self, favs):
        self._favs = set(favs or ())

    def set_grid_size(self, sz):
        if sz not in self._SIZES:
            return
        self._grid_sz = sz
        ic, gr = self._SIZES[sz]
        self.setIconSize(ic)
        self.setGridSize(gr)
        self.invalidate_stills()

    def _card_menu(self, pos):
        it = self.itemAt(pos)
        if it is None:
            return
        fid = it.data(Qt.UserRole)
        is_fav = fid in self._favs
        m = QMenu(self)
        a_app = m.addAction("▶  Apply Effect")
        a_fav = m.addAction("☆  Remove from Favorites" if is_fav else "★  Add to Favorites")
        act = m.exec(self.viewport().mapToGlobal(pos))
        if act == a_app:
            self.apply_requested.emit(fid)
        elif act == a_fav:
            self.fav_toggled.emit(fid)

    def _still(self, fid):
        src_im = self._source_image()
        sz = self._SIZES.get(self._grid_sz, self._SIZES["md"])[0]
        key = (fid, self._src_sig(src_im), sz.width(), sz.height())
        if key not in self._stills:
            self._stills[key] = QIcon(thumb(fid, w=sz.width(), h=sz.height(), src_im=src_im))
        return self._stills[key]

    def _enter(self, it):
        if it is self._hot:
            return
        self._stop(emit_clear=False)
        self._gen += 1
        self._hot, self._k = it, 0
        fid = it.data(Qt.UserRole) or ""
        self.hover_changed.emit(fid, True)
        self._step()
        self._timer.start()

    def _stop(self, emit_clear=True):
        self._timer.stop()
        self._gen += 1
        if self._hot is not None:
            try:
                fid = self._hot.data(Qt.UserRole)
                self._hot.setIcon(self._still(fid))
            except RuntimeError:
                pass
            self._hot = None
            if emit_clear:
                self.hover_changed.emit("", False)

    def _on_async_frame(self, gen: int, fid: str, step_k: int, qim: QImage):
        if gen != self._gen or self._hot is None:
            return
        try:
            if self._hot.data(Qt.UserRole) != fid:
                return
            pm = QPixmap.fromImage(qim)
            pm.setDevicePixelRatio(2.0)
            self._hot.setIcon(QIcon(pm))
            self.hover_changed.emit(fid, False)
        except RuntimeError:
            pass

    def _step(self):
        if self._hot is None or not self.isVisible():
            self._timer.stop()
            return
        fid = self._hot.data(Qt.UserRole)
        meta = FX.get_meta(fid)
        if not meta:
            return
        src_im = self._source_image()
        sig = self._src_sig(src_im)
        sz = self._SIZES.get(self._grid_sz, self._SIZES["md"])[0]
        tw, th = sz.width() * 2, sz.height() * 2
        dur = max(0.4, meta["default_dur"])
        self._k = (self._k + 1) % 18
        t = dur * (self._k / 18.0)
        cache_sig = f"v{sig}_{tw}x{th}_k{self._k}"
        cached = FX_CACHE.get_effect_frame(fid, self._k, cache_sig)
        if cached is not None:
            pm = QPixmap.fromImage(cached)
            pm.setDevicePixelRatio(2.0)
            try:
                self._hot.setIcon(QIcon(pm))
                self.hover_changed.emit(fid, False)
            except RuntimeError:
                self._stop()
            return

        base = _fit_proxy(src_im, tw, th) if src_im is not None else _sample(tw, th)
        gen = self._gen
        step_k = self._k
        qim = render_preview_image(fid, base, tw, th, t=t)
        FX_CACHE.put_effect_frame(fid, step_k, cache_sig, qim)
        self._on_async_frame(gen, fid, step_k, qim)

    def hideEvent(self, e):
        self._stop(emit_clear=True)
        super().hideEvent(e)

    def mouseMoveEvent(self, e):
        if self.itemAt(e.pos()) is None and self._hot is not None:
            self._stop(emit_clear=True)
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._stop(emit_clear=True)
        super().leaveEvent(e)


class FxMixin:
    def fx_items(self):
        items = self.ov.setdefault("fx", [])
        for e in items:
            if "params" not in e or "enabled" not in e:
                FX.normalize_item(e)
        return items

    def _fx_page(self):
        outer = QWidget()
        hl = QHBoxLayout(outer)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(10)

        # Left Category Sidebar (matches Transitions sidebar width & green active highlight)
        self.fx_side = QListWidget()
        self.fx_side.setFixedWidth(SIDEBAR_W)
        self.fx_side.setStyleSheet(sidebar_css())
        self.fx_side.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.fx_side.setTextElideMode(Qt.ElideRight)
        side_defs = [("all", "⊞  All Effects")] + [(cid, f"✦  {cname}") for cid, cname in FX.CATEGORIES] + [
            ("favorites", "★  Favorites"),
            ("recent", "◔  Recent"),
        ]
        self._fx_side_keys = [k for k, _ in side_defs]
        for k, lbl in side_defs:
            it = QListWidgetItem(lbl)
            it.setData(Qt.UserRole, k)
            self.fx_side.addItem(it)
        hl.addWidget(self.fx_side)

        # Center Effects Library
        center = QWidget()
        cv = QVBoxLayout(center)
        cv.setContentsMargins(2, 2, 2, 2)
        cv.setSpacing(8)

        # Shared library header (search, favorites, preview source, sort, grid size).
        # Categories live in the sidebar only, so the old duplicate chip row is gone.
        from .design_system import LibraryHeader
        cur_gsz = self.settings.get("fx_grid_sz", "md")
        fhdr = LibraryHeader("✦  " + tr("tab_effects"),
                             "Drag an effect to the timeline, or click to apply to the selected clip.",
                             search_ph="Search effects...", grid_sz=cur_gsz,
                             reset_tip="Reset Usage History for Effects")
        self.fx_header = fhdr
        self.fx_search = fhdr.search_in
        self.fx_search.textChanged.connect(self._fx_populate_grid)
        self.fx_fav_btn = fhdr.fav_btn
        self.fx_fav_btn.toggled.connect(self._fx_populate_grid)

        self._fx_preview_video = False
        self.fx_src_btn = QPushButton("Sample")
        self.fx_src_btn.setCheckable(True)
        self.fx_src_btn.setToolTip("Toggle Hover Preview between Sample Image and Selected Video frame")
        self.fx_src_btn.setFixedHeight(30)
        self.fx_src_btn.setCursor(Qt.PointingHandCursor)
        self.fx_src_btn.toggled.connect(self._fx_toggle_preview_src)
        fhdr.add_tool(self.fx_src_btn)
        cv.addWidget(fhdr)

        self._fx_cat = "all"
        self._fx_cat_btns = {}
        self.fx_sort_box = fhdr.sort_box
        self.fx_sort_box.currentIndexChanged.connect(lambda _i: self._fx_populate_grid())
        fhdr.reset_usage_requested.connect(
            lambda: self._ws_reset_usage("effect", "Effects", self._fx_populate_grid) if hasattr(self, "_ws_reset_usage")
            else (USAGE.reset_usage("effect"), self._fx_populate_grid()))
        self._fx_grid_btns = fhdr.size_group
        fhdr.grid_size_changed.connect(self._fx_set_grid_size)

        self.fx_hover_lbl = QLabel("Hover any effect to preview live")
        self.fx_hover_lbl.setObjectName("hint")
        self.fx_hover_lbl.setFixedHeight(18)
        cv.addWidget(self.fx_hover_lbl)

        self.fx_grid = FxGrid()
        self.fx_grid.set_favs(self.settings.get("fx_favs") or [])
        self.fx_grid.set_grid_size(cur_gsz)
        self.fx_grid.set_source_getter(self._fx_preview_frame)
        self.fx_grid.hover_changed.connect(self._fx_on_hover)
        self.fx_grid.itemClicked.connect(lambda it: self.fx_add(it.data(Qt.UserRole)))
        self.fx_grid.apply_requested.connect(self.fx_add)
        self.fx_grid.fav_toggled.connect(self._toggle_fx_fav)
        cv.addWidget(self.fx_grid, 1)

        self.fx_side.currentRowChanged.connect(
            lambda r: self._fx_set_category(self._fx_side_keys[r]) if 0 <= r < len(self._fx_side_keys) else None
        )
        self.fx_side.setCurrentRow(0)
        hl.addWidget(center, 1)
        return outer

    def _fx_save_settings(self):
        try:
            from . import ui as _UI
            _UI.save_settings(self.settings)
        except Exception:
            pass

    def _fx_set_grid_size(self, sz: str):
        self.settings["fx_grid_sz"] = sz
        self._fx_save_settings()
        if hasattr(self, "fx_grid"):
            self.fx_grid.set_grid_size(sz)
            self._fx_populate_grid()

    def _toggle_fx_fav(self, fid: str):
        favs = list(self.settings.get("fx_favs") or [])
        if fid in favs:
            favs.remove(fid)
        else:
            favs.append(fid)
        self.settings["fx_favs"] = favs
        self._fx_save_settings()
        if hasattr(self, "fx_grid"):
            self.fx_grid.set_favs(favs)
            self._fx_populate_grid()

    def _fx_preview_frame(self):
        if getattr(self, "_fx_preview_video", False):
            fr = getattr(getattr(self, "view", None), "frame", None)
            if fr is not None and not fr.isNull():
                return fr
        return None

    def _fx_toggle_preview_src(self, checked: bool):
        self._fx_preview_video = bool(checked)
        if hasattr(self, "fx_src_btn"):
            self.fx_src_btn.setText("Video" if checked else "Sample")
        if hasattr(self, "fx_grid"):
            self.fx_grid.invalidate_stills()
            self._fx_populate_grid()

    def _fx_set_category(self, cat_id: str):
        self._fx_cat = cat_id or "all"
        for cid, b in getattr(self, "_fx_cat_btns", {}).items():
            b.blockSignals(True)
            b.setChecked(cid == self._fx_cat)
            b.blockSignals(False)
        if hasattr(self, "fx_side") and self._fx_cat in getattr(self, "_fx_side_keys", []):
            self.fx_side.blockSignals(True)
            self.fx_side.setCurrentRow(self._fx_side_keys.index(self._fx_cat))
            self.fx_side.blockSignals(False)
        self._fx_populate_grid()

    def _fx_populate_grid(self):
        if not hasattr(self, "fx_grid"):
            return
        q = self.fx_search.text() if hasattr(self, "fx_search") else ""
        cat = getattr(self, "_fx_cat", "all")
        favs = set(self.settings.get("fx_favs") or [])
        fav_only = bool(getattr(self, "fx_fav_btn", None) and self.fx_fav_btn.isChecked())
        if cat == "recent":
            rec = list(self.settings.get("fx_recent") or [])
            defs = [m for fid in rec for m in (FX.get_meta(fid),) if m is not None]
            if q.strip():
                ql = q.strip().lower()
                defs = [d for d in defs if ql in fx_name(d["id"]).lower() or ql in d["id"].lower()]
        else:
            defs = FX.search_effects(q, "all" if cat == "favorites" else cat)
        if cat == "favorites" or fav_only:
            defs = [d for d in defs if d["id"] in favs]
        if cat != "recent":
            sm = self.fx_sort_box.currentData() if hasattr(self, "fx_sort_box") else "most_used"
            defs = USAGE.sort_items("effect", defs, lambda d: d["id"], lambda d: fx_name(d["id"]), sm, favs)
        self.fx_grid._stop(emit_clear=True)
        cur_fid = self.fx_grid.currentItem().data(Qt.UserRole) if self.fx_grid.currentItem() is not None else None
        self.fx_grid.clear()
        ql_ = q.strip().lower()
        if cat not in ("favorites", "recent") and not fav_only and (not ql_ or ql_ in "none no effect"):
            it = QListWidgetItem(self.fx_grid._still(NONE_ID), fx_name(NONE_ID))
            it.setData(Qt.UserRole, NONE_ID)
            it.setData(Qt.UserRole + 2, False)
            it.setToolTip("No effect: click to take away the selected effect, or the effects at the playhead "
                          "(drop it on a clip to clear that clip's effects)")
            self.fx_grid.addItem(it)
        for d in defs:
            fid = d["id"]
            it = QListWidgetItem(self.fx_grid._still(fid), fx_name(fid))
            it.setData(Qt.UserRole, fid)
            it.setData(Qt.UserRole + 2, fid in favs)
            it.setToolTip(f"{fx_name(fid)} ({FX.CAT_LABELS.get(d['category'], '')}) — Click or drag to apply")
            self.fx_grid.addItem(it)
            if fid == cur_fid:
                self.fx_grid.setCurrentItem(it)

    def _fx_on_hover(self, fid: str, loading: bool):
        if not hasattr(self, "fx_hover_lbl"):
            return
        if not fid:
            self.fx_hover_lbl.setText("Hover any effect to preview live")
            return
        nm = fx_name(fid)
        src = "Video" if getattr(self, "_fx_preview_video", False) and self._fx_preview_frame() is not None else "Sample"
        self.fx_hover_lbl.setText(f"✦ {nm} · {src}" + (" (rendering...)" if loading else ""))

    def fx_add(self, fid: str, start: float = None, dur: float = None):
        if not self.clips and not self.aclips:
            return
        if fid == NONE_ID:
            return self.fx_none()
        cfid = FX.resolve_id(fid)
        meta = FX.get_meta(cfid) or FX.FX_DEFS[0]
        self.push_undo()
        s_t = round(self.cur_t(), 2) if start is None else round(max(0.0, float(start)), 2)
        d_t = meta["default_dur"] if dur is None else round(max(0.1, float(dur)), 2)
        e = FX.normalize_item({
            "id": uuid.uuid4().hex[:8],
            "fx": cfid,
            "start": s_t,
            "dur": d_t,
            "amt": meta["default_amt"],
            "enabled": True,
            "params": FX.default_params(cfid),
        })
        if hasattr(self, "tl") and getattr(self.tl, "_last_fx_drop_vtrack", None) is not None:
            e["vtrack"] = int(self.tl._last_fx_drop_vtrack)
            self.tl._last_fx_drop_vtrack = None
        if cfid.startswith("spec_"):
            from . import audio_spectrum as AS
            AS.prewarm_sources([c.get("src") for c in self.clips] + [a.get("src") for a in self.aclips])
        self.fx_items().append(e)
        rec = [x for x in (self.settings.get("fx_recent") or []) if x != cfid]
        rec.insert(0, cfid)
        self.settings["fx_recent"] = rec[:20]
        self._fx_save_settings()
        if getattr(self, "_fx_cat", "all") == "recent":
            self._fx_populate_grid()
        if hasattr(self, "tl"):
            self.tl.isel = ("fx", e)
        self.fx_refresh(select=e)
        if hasattr(self, "_fx_det_sync"):
            self._fx_det_sync(e["id"])
        dt = getattr(self, "detail_tabs", None) or getattr(self, "details_tabs", None)
        fw = getattr(self, "fx_det_w", None) or getattr(self, "_fx_det_w", None)
        if dt is not None and fw is not None:
            dt.setCurrentWidget(fw)
        self.status.setText("✔ %s: %s" % (tr("fx_added"), fx_name(cfid)))
        USAGE.record("effect", cfid)
        self._fx_populate_grid()

    def fx_none(self):
        """The "None" card: no effect. Takes away the selected effect, or else every effect at the playhead and the
        selected clip's own effects (one undo step)."""
        items = self.fx_items()
        e = self._fx_cur()
        gone = [e] if e is not None else list(FX.active(items, self.cur_t()))
        c = self._sel_clip() if hasattr(self, "_sel_clip") else None
        clip_fx = len(c.get("fx") or []) if (e is None and c is not None) else 0
        if not gone and not clip_fx:
            self.status.setText("No effect here to take away")
            return
        self.push_undo()
        for x in gone:
            if x in items:
                items.remove(x)
        if clip_fx:
            c["fx"] = []
            self.__dict__.get("_vt_fx", {}).pop(id(c), None)
            self.view._clip_fx_cache = (None, None)
            self.view.vlayers = self._vt_layers(self._t)
        if hasattr(self, "tl") and getattr(self.tl, "isel", None) and self.tl.isel[1] in gone:
            self.tl.isel = None
        if not any(FX.resolve_id(x.get("fx", "")).startswith("spec_") for x in items):
            from . import audio_spectrum as AS
            AS.clear_cache()
        self.fx_refresh(seek_to=False)
        n = len(gone) + clip_fx
        self.status.setText("✔ No effect (%d taken away)" % n)

    def fx_refresh(self, select=None, seek_to=True):
        items = self.fx_items()
        items.sort(key=lambda e: float(e.get("start", 0.0)))
        self.view.fx_items = items
        if hasattr(self, "tl"):
            self.tl.set_items(items, self.ov.get("layers"))
        self.view.update()
        if select is not None and select in items:
            if hasattr(self, "tl"):
                self.tl.isel = ("fx", select)
            if seek_to:
                self.seek(float(select["start"]) + min(0.2, float(select["dur"]) / 3))
        if hasattr(self, "_fx_det_sync"):
            self._fx_det_sync(select["id"] if (select and isinstance(select, dict)) else None)
        if hasattr(self, "autosave_soon"):
            self.autosave_soon()

    def _fx_cur(self):
        items = self.fx_items()
        isel = getattr(getattr(self, "tl", None), "isel", None)
        if isel and isel[0] == "fx" and isinstance(isel[1], dict) and isel[1] in items:
            return isel[1]
        i = self.fx_list.currentRow() if hasattr(self, "fx_list") else -1
        if 0 <= i < len(items):
            return items[i]
        return None

    def _fx_pick(self, i, seek_to: bool = True):
        items = self.fx_items()
        if 0 <= i < len(items) and hasattr(self, "tl"):
            self.tl.isel = ("fx", items[i])
            self.tl.update()
        e = self._fx_cur()
        if e is None:
            if hasattr(self, "_sync_fx_det"):
                self._sync_fx_det(None)
            return
        FX.normalize_item(e)
        if seek_to:
            self.seek(float(e["start"]) + min(0.2, float(e["dur"]) / 3))
        if hasattr(self, "_sync_fx_det"):
            self._sync_fx_det(e["id"])

    def _fx_set(self, key, val):
        e = self._fx_cur()
        if e is None:
            return
        if key not in ("amt", "enabled", "anim_mode", "anim_speed", "anim_fade", "target_scope"):
            self.push_undo()
        if key == "enabled":
            e["enabled"] = bool(val)
        elif key == "anim_mode":
            e["anim_mode"] = str(val or "none")
        elif key == "target_scope":
            e["target_scope"] = str(val or "all")
        else:
            e[key] = float(val)
        if key in ("amt", "enabled", "anim_mode", "anim_speed", "anim_fade", "target_scope"):
            self.view.fx_items = self.fx_items()
            self.view.update()
            if hasattr(self, "tl"):
                self.tl.update()
            if hasattr(self, "_fx_det_sync"):
                self._fx_det_sync(e["id"])
            if hasattr(self, "autosave_soon"):
                self.autosave_soon()
        else:
            if key in ("start", "dur") and hasattr(self, "tl"):
                cur_lane = self.tl.lanes.get(id(e), e.get("lane"))
                if cur_lane is not None:
                    e["lane"] = int(cur_lane)
                    self.tl._pin_item_id = id(e)
            try:
                self.fx_refresh(select=e)
            finally:
                if hasattr(self, "tl"):
                    self.tl._pin_item_id = None

    # ------------------------------------------------------------------ Phase 2: Details Panel (BASIC + ADVANCED)

    def _build_fx_det_tab(self):
        """Details -> Effects: CapCut-style BASIC + per-effect ADVANCED controls."""
        outer = QWidget()
        ov = QVBoxLayout(outer)
        ov.setContentsMargins(0, 0, 0, 0)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(6, 6, 6, 8)
        v.setSpacing(8)
        sa.setWidget(w)
        ov.addWidget(sa)

        hdr_top = QHBoxLayout()
        hdr_top.setSpacing(10)
        self.dfx_pic = QLabel()
        self.dfx_pic.setFixedSize(104, 58)
        self.dfx_pic.setStyleSheet("background:#14171a;border:1px solid #2b3136;border-radius:6px;")
        hdr_top.addWidget(self.dfx_pic)
        htxt_dfx = QVBoxLayout()
        htxt_dfx.setSpacing(2)
        self.dfx_lbl = QLabel("Select an effect on the timeline.")
        self.dfx_lbl.setStyleSheet("font-weight:bold;font-size:13px;color:#f8fafc;")
        self.dfx_lbl.setWordWrap(True)
        self.dfx_desc = QLabel("")
        self.dfx_desc.setObjectName("hint")
        self.dfx_desc.setWordWrap(True)
        htxt_dfx.addWidget(self.dfx_lbl)
        htxt_dfx.addWidget(self.dfx_desc)
        htxt_dfx.addStretch(1)
        hdr_top.addLayout(htxt_dfx, 1)
        v.addLayout(hdr_top)

        card_ss = card_css("fxCard")
        bh_ss = section_heading_css()

        # ---- BASIC CARD
        self.dfx_basic_card = QFrame()
        self.dfx_basic_card.setObjectName("fxCard")
        self.dfx_basic_card.setStyleSheet(card_ss)
        bv = QVBoxLayout(self.dfx_basic_card)
        bv.setContentsMargins(10, 8, 10, 10)
        bv.setSpacing(7)

        hdr = QHBoxLayout()
        bh = QLabel("BASIC")
        bh.setStyleSheet("color:#3BA166;font-weight:bold;font-size:11px;letter-spacing:0.8px;")
        hdr.addWidget(bh)
        hdr.addStretch(1)
        self.dfx_enabled = QCheckBox("Enabled")
        self.dfx_enabled.setChecked(True)
        hdr.addWidget(self.dfx_enabled)
        self.dfx_reset_all = QPushButton("↺ Reset")
        self.dfx_reset_all.setFixedHeight(24)
        self.dfx_reset_all.setStyleSheet("padding:0 8px;font-size:11px;")
        self.dfx_reset_all.setToolTip("Reset effect strength, toggle, and all advanced parameters to defaults")
        hdr.addWidget(self.dfx_reset_all)
        bv.addLayout(hdr)

        # Effect Strength row (Slider + Numeric SpinBox + Reset)
        srow = QHBoxLayout()
        self.dfx_amt_lbl = QLabel(tr("fx_strength"))
        self.dfx_amt_lbl.setMinimumWidth(72)
        self.dfx_amt = QSlider(Qt.Horizontal)
        self.dfx_amt.setRange(0, 100)
        self.dfx_amt_spin = QSpinBox()
        self.dfx_amt_spin.setRange(0, 100)
        self.dfx_amt_spin.setSuffix("%")
        self.dfx_amt_spin.setButtonSymbols(QSpinBox.NoButtons)
        self.dfx_amt_spin.setAlignment(Qt.AlignCenter)
        self.dfx_amt_spin.setFixedWidth(54)
        self.dfx_amt_rst = QPushButton("↺")
        self.dfx_amt_rst.setFixedSize(24, 24)
        self.dfx_amt_rst.setStyleSheet(icon_btn_css(24))
        self.dfx_amt_rst.setToolTip("Reset strength to default")
        srow.addWidget(self.dfx_amt_lbl)
        srow.addWidget(self.dfx_amt, 1)
        srow.addWidget(self.dfx_amt_spin)
        srow.addWidget(self.dfx_amt_rst)
        bv.addLayout(srow)

        # Start + Duration: shared FormGrid (aligned labels, fields fill the width, stacks when narrow)
        from .design_system import FormGrid, flow_row
        self.dfx_start = QDoubleSpinBox()
        self.dfx_start.setRange(0, 36000)
        self.dfx_start.setDecimals(2)
        self.dfx_start.setSuffix(" s")
        self.dfx_dur = QDoubleSpinBox()
        self.dfx_dur.setRange(0.1, 3600)
        self.dfx_dur.setDecimals(2)
        self.dfx_dur.setSuffix(" s")
        bv.addWidget(FormGrid([(tr("start"), self.dfx_start), (tr("fx_len"), self.dfx_dur)], stack_w=200))

        # Quick actions row (wraps instead of clipping)
        here = QPushButton("⇥ " + tr("fx_here"))
        here.clicked.connect(self._fx_to_playhead)
        dl = QPushButton("🗑 " + tr("delete"))
        dl.clicked.connect(self._fx_delete)
        bv.addWidget(flow_row(here, dl))
        sc_row = QHBoxLayout()
        sc_lbl = QLabel("Target Scope")
        sc_lbl.setMinimumWidth(86)
        self.dfx_scope = QComboBox()
        for sk, slbl in (("all", "All Video Layers"), ("v1_only", "Main Video (V1) Only"), ("overlays_only", "B-Roll Overlays Only")):
            self.dfx_scope.addItem(slbl, sk)
        self.dfx_scope.currentIndexChanged.connect(
            lambda _i: (not getattr(self, "_fx_syncing", False)) and self._fx_set("target_scope", self.dfx_scope.currentData() or "all")
        )
        sc_row.addWidget(sc_lbl)
        sc_row.addWidget(self.dfx_scope, 1)
        bv.addLayout(sc_row)
        v.addWidget(self.dfx_basic_card)

        # ---- ANIMATION CARD (available for Video Blur and ALL other effects)
        self.dfx_anim_card = QFrame()
        self.dfx_anim_card.setObjectName("fxCard")
        self.dfx_anim_card.setStyleSheet(card_ss)
        amv = QVBoxLayout(self.dfx_anim_card)
        amv.setContentsMargins(10, 8, 10, 10)
        amv.setSpacing(6)
        amh = QLabel("ANIMATION")
        amh.setStyleSheet("color:#3BA166;font-weight:bold;font-size:11px;letter-spacing:0.8px;")
        amv.addWidget(amh)

        am_row = QHBoxLayout()
        am_lbl = QLabel("Animation")
        am_lbl.setMinimumWidth(86)
        self.dfx_anim_mode = QComboBox()
        for ak, albl in (
            ("none", "None (Constant)"),
            ("fade_in", "Fade In"),
            ("fade_out", "Fade Out"),
            ("fade_inout", "Fade In & Out"),
            ("pulse", "Pulse"),
            ("wave", "Wave"),
            ("ramp", "Ramp Up & Down"),
            ("flicker", "Flicker"),
        ):
            self.dfx_anim_mode.addItem(albl, ak)
        am_row.addWidget(am_lbl)
        am_row.addWidget(self.dfx_anim_mode, 1)
        amv.addLayout(am_row)

        spd_row = QHBoxLayout()
        spd_lbl = QLabel("Anim Speed")
        spd_lbl.setMinimumWidth(72)
        self.dfx_anim_speed = QSlider(Qt.Horizontal)
        self.dfx_anim_speed.setRange(2, 50)
        self.dfx_anim_speed_spin = QDoubleSpinBox()
        self.dfx_anim_speed_spin.setRange(0.2, 5.0)
        self.dfx_anim_speed_spin.setSingleStep(0.1)
        self.dfx_anim_speed_spin.setDecimals(1)
        self.dfx_anim_speed_spin.setSuffix("x")
        self.dfx_anim_speed_spin.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.dfx_anim_speed_spin.setAlignment(Qt.AlignCenter)
        self.dfx_anim_speed_spin.setFixedWidth(54)
        spd_row.addWidget(spd_lbl)
        spd_row.addWidget(self.dfx_anim_speed, 1)
        spd_row.addWidget(self.dfx_anim_speed_spin)
        amv.addLayout(spd_row)

        fade_row = QHBoxLayout()
        fade_lbl = QLabel("Fade / Ease")
        fade_lbl.setMinimumWidth(72)
        self.dfx_anim_fade = QSlider(Qt.Horizontal)
        self.dfx_anim_fade.setRange(5, 100)
        self.dfx_anim_fade_spin = QSpinBox()
        self.dfx_anim_fade_spin.setRange(5, 100)
        self.dfx_anim_fade_spin.setSuffix("%")
        self.dfx_anim_fade_spin.setButtonSymbols(QSpinBox.NoButtons)
        self.dfx_anim_fade_spin.setAlignment(Qt.AlignCenter)
        self.dfx_anim_fade_spin.setFixedWidth(54)
        fade_row.addWidget(fade_lbl)
        fade_row.addWidget(self.dfx_anim_fade, 1)
        fade_row.addWidget(self.dfx_anim_fade_spin)
        amv.addLayout(fade_row)
        v.addWidget(self.dfx_anim_card)

        # ---- ADVANCED CARD
        self.dfx_adv_card = QFrame()
        self.dfx_adv_card.setObjectName("fxCard")
        self.dfx_adv_card.setStyleSheet(card_ss)
        av = QVBoxLayout(self.dfx_adv_card)
        av.setContentsMargins(10, 8, 10, 10)
        av.setSpacing(6)
        ah = QLabel("ADVANCED")
        ah.setStyleSheet("color:#3BA166;font-weight:bold;font-size:11px;letter-spacing:0.8px;")
        av.addWidget(ah)
        self.dfx_adv_host = QWidget()
        self.dfx_adv_layout = QVBoxLayout(self.dfx_adv_host)
        self.dfx_adv_layout.setContentsMargins(0, 0, 0, 0)
        self.dfx_adv_layout.setSpacing(6)
        av.addWidget(self.dfx_adv_host)
        v.addWidget(self.dfx_adv_card)
        v.addStretch(1)

        self._dfx_adv_fid = None
        self.dfx_adv_ctrls = {}
        self.dfx_box_ctrls = (
            self.dfx_enabled, self.dfx_reset_all, self.dfx_start, self.dfx_dur,
            self.dfx_amt, self.dfx_amt_spin, self.dfx_amt_rst, here, dl,
            self.dfx_anim_card, self.dfx_anim_mode,
            self.dfx_anim_speed, self.dfx_anim_speed_spin,
            self.dfx_anim_fade, self.dfx_anim_fade_spin,
            self.dfx_adv_card,
        )
        for c_w in self.dfx_box_ctrls:
            c_w.setEnabled(False)

        self.dfx_enabled.toggled.connect(self._on_dfx_enabled)
        self.dfx_reset_all.clicked.connect(self._fx_det_reset_all)
        self.dfx_amt_rst.clicked.connect(self._fx_det_reset_strength)
        self.dfx_start.valueChanged.connect(lambda x: not getattr(self, "_syncing_dfx", False) and self._fx_set("start", x))
        self.dfx_dur.valueChanged.connect(lambda x: not getattr(self, "_syncing_dfx", False) and self._fx_set("dur", x))
        self.dfx_amt.sliderPressed.connect(self.push_undo)
        self.dfx_amt.valueChanged.connect(self._on_dfx_amt_slider)
        self.dfx_amt_spin.valueChanged.connect(self._on_dfx_amt_spin)
        self.dfx_anim_mode.currentIndexChanged.connect(self._on_dfx_anim_mode)
        self.dfx_anim_speed.sliderPressed.connect(self.push_undo)
        self.dfx_anim_speed.valueChanged.connect(self._on_dfx_anim_speed_slider)
        self.dfx_anim_speed_spin.valueChanged.connect(self._on_dfx_anim_speed_spin)
        self.dfx_anim_fade.sliderPressed.connect(self.push_undo)
        self.dfx_anim_fade.valueChanged.connect(self._on_dfx_anim_fade_slider)
        self.dfx_anim_fade_spin.valueChanged.connect(self._on_dfx_anim_fade_spin)
        # hand back the scroll area itself (detached from the throw-away wrapper) so the Details panel's
        # shared ScrollPage can host the content and report its real minimum width
        ov.removeWidget(sa)
        sa.setParent(None)
        self._fx_det_outer_unused = outer
        return sa

    def _on_dfx_enabled(self, checked: bool):
        if getattr(self, "_syncing_dfx", False):
            return
        e = self._fx_cur()
        if e is None:
            return
        self.push_undo()
        self._fx_set("enabled", bool(checked))

    def _on_dfx_amt_slider(self, val: int):
        if getattr(self, "_syncing_dfx", False):
            return
        self._syncing_dfx = True
        try:
            self.dfx_amt_spin.setValue(int(val))
        finally:
            self._syncing_dfx = False
        self._fx_set("amt", val / 100.0)

    def _on_dfx_amt_spin(self, val: int):
        if getattr(self, "_syncing_dfx", False):
            return
        self.push_undo()
        self._syncing_dfx = True
        try:
            self.dfx_amt.setValue(int(val))
        finally:
            self._syncing_dfx = False
        self._fx_set("amt", val / 100.0)

    def _fx_det_reset_strength(self):
        e = self._fx_cur()
        if e is None:
            return
        meta = FX.get_meta(e.get("fx", ""))
        dflt = meta["default_amt"] if meta else 0.8
        self.push_undo()
        self._fx_set("amt", dflt)

    def _fx_det_reset_all(self):
        e = self._fx_cur()
        if e is None:
            return
        fid = FX.resolve_id(e.get("fx", ""))
        meta = FX.get_meta(fid)
        self.push_undo()
        e["enabled"] = True
        e["amt"] = meta["default_amt"] if meta else 0.8
        e["anim_mode"] = "none"
        e["anim_speed"] = 1.0
        e["anim_fade"] = 0.25
        e["params"] = FX.default_params(fid)
        self.fx_refresh(select=e)

    def _on_dfx_anim_mode(self, _idx: int):
        if getattr(self, "_syncing_dfx", False):
            return
        self.push_undo()
        self._fx_set("anim_mode", self.dfx_anim_mode.currentData() or "none")

    def _on_dfx_anim_speed_slider(self, val: int):
        if getattr(self, "_syncing_dfx", False):
            return
        spd = round(val / 10.0, 1)
        self._syncing_dfx = True
        try:
            self.dfx_anim_speed_spin.setValue(spd)
        finally:
            self._syncing_dfx = False
        self._fx_set("anim_speed", spd)

    def _on_dfx_anim_speed_spin(self, val: float):
        if getattr(self, "_syncing_dfx", False):
            return
        self.push_undo()
        self._syncing_dfx = True
        try:
            self.dfx_anim_speed.setValue(int(round(val * 10)))
        finally:
            self._syncing_dfx = False
        self._fx_set("anim_speed", float(val))

    def _on_dfx_anim_fade_slider(self, val: int):
        if getattr(self, "_syncing_dfx", False):
            return
        self._syncing_dfx = True
        try:
            self.dfx_anim_fade_spin.setValue(int(val))
        finally:
            self._syncing_dfx = False
        self._fx_set("anim_fade", val / 100.0)

    def _on_dfx_anim_fade_spin(self, val: int):
        if getattr(self, "_syncing_dfx", False):
            return
        self.push_undo()
        self._syncing_dfx = True
        try:
            self.dfx_anim_fade.setValue(int(val))
        finally:
            self._syncing_dfx = False
        self._fx_set("anim_fade", val / 100.0)

    def _fx_det_set_param(self, key: str, raw_val, push: bool = False):
        e = self._fx_cur()
        if e is None:
            return
        if push:
            self.push_undo()
        FX.normalize_item(e)
        meta = FX.get_meta(e.get("fx", ""))
        spec = next((sp for sp in (meta["params"] if meta else ()) if sp["key"] == key), None)
        if spec is None:
            return
        if spec["type"] == "pct":
            e["params"][key] = max(0.0, min(1.0, float(raw_val) / 100.0))
        elif spec["type"] == "int":
            e["params"][key] = max(int(spec["min"]), min(int(spec["max"]), int(round(float(raw_val)))))
        elif spec["type"] == "angle":
            e["params"][key] = float(raw_val) % 360.0
        elif spec["type"] == "bool":
            e["params"][key] = bool(raw_val)
        elif spec["type"] == "choice":
            s = str(raw_val)
            if s in spec["choices"]:
                e["params"][key] = s
        elif spec["type"] == "color":
            e["params"][key] = str(raw_val)
        if hasattr(self, "tl"):
            self.tl.update()
        self.view.fx_items = self.fx_items()
        self.view.update()
        if hasattr(self, "autosave_soon"):
            self.autosave_soon()

    def _fx_det_reset_param(self, key: str):
        e = self._fx_cur()
        if e is None:
            return
        fid = FX.resolve_id(e.get("fx", ""))
        meta = FX.get_meta(fid)
        spec = next((sp for sp in (meta["params"] if meta else ()) if sp["key"] == key), None)
        if spec is None:
            return
        self.push_undo()
        FX.normalize_item(e)
        e["params"][key] = spec["default"]
        self._sync_fx_det(e["id"])
        self.view.fx_items = self.fx_items()
        self.view.update()
        if hasattr(self, "autosave_soon"):
            self.autosave_soon()

    def _rebuild_adv_controls(self, fid: str):
        while self.dfx_adv_layout.count():
            item = self.dfx_adv_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    ch = item.layout().takeAt(0)
                    if ch.widget():
                        ch.widget().deleteLater()
        self.dfx_adv_ctrls = {}
        self._dfx_adv_fid = fid
        meta = FX.get_meta(fid)
        specs = [sp for sp in (meta["params"] if meta else []) if not sp.get("hidden")]
        self.dfx_adv_card.setVisible(bool(specs))
        for sp in specs:
            key = sp["key"]
            ptype = sp["type"]
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(6)
            lbl = QLabel(sp["label"])
            lbl.setMinimumWidth(78)
            lbl.setWordWrap(True)
            rl.addWidget(lbl)

            rst = QPushButton("↺")
            rst.setFixedSize(24, 24)
            rst.setStyleSheet(icon_btn_css(24))
            rst.setToolTip(f"Reset {sp['label']} to default")
            rst.clicked.connect(lambda _=False, k=key: self._fx_det_reset_param(k))

            if ptype in ("pct", "int", "angle"):
                sl = QSlider(Qt.Horizontal)
                sb = QSpinBox()
                sb.setButtonSymbols(QSpinBox.NoButtons)
                sb.setAlignment(Qt.AlignCenter)
                sb.setFixedWidth(54)
                mn, mx = int(sp.get("min", 0)), int(sp.get("max", 100))
                sl.setRange(mn, mx)
                sb.setRange(mn, mx)
                if ptype == "pct":
                    sb.setSuffix("%")
                elif ptype == "angle":
                    sb.setSuffix("°")
                rl.addWidget(sl, 1)
                rl.addWidget(sb)
                rl.addWidget(rst)

                sl.sliderPressed.connect(self.push_undo)

                def _on_sl(v, k=key, _sb=sb):
                    if getattr(self, "_syncing_dfx", False):
                        return
                    self._syncing_dfx = True
                    try:
                        _sb.setValue(int(v))
                    finally:
                        self._syncing_dfx = False
                    self._fx_det_set_param(k, v, push=False)

                def _on_sb(v, k=key, _sl=sl):
                    if getattr(self, "_syncing_dfx", False):
                        return
                    self._syncing_dfx = True
                    try:
                        _sl.setValue(int(v))
                    finally:
                        self._syncing_dfx = False
                    self._fx_det_set_param(k, v, push=True)

                sl.valueChanged.connect(_on_sl)
                sb.valueChanged.connect(_on_sb)
                self.dfx_adv_ctrls[key] = {"type": ptype, "slider": sl, "spin": sb, "reset": rst}

            elif ptype == "bool":
                chk = QCheckBox("On")
                rl.addWidget(chk, 1)
                rl.addWidget(rst)

                def _on_chk(checked, k=key):
                    if getattr(self, "_syncing_dfx", False):
                        return
                    self._fx_det_set_param(k, bool(checked), push=True)

                chk.toggled.connect(_on_chk)
                self.dfx_adv_ctrls[key] = {"type": ptype, "check": chk, "reset": rst}

            elif ptype == "choice":
                cb = QComboBox()
                for c in sp["choices"]:
                    cb.addItem(str(c), str(c))
                rl.addWidget(cb, 1)
                rl.addWidget(rst)

                def _on_cb(_idx, k=key, _cb=cb):
                    if getattr(self, "_syncing_dfx", False):
                        return
                    self._fx_det_set_param(k, _cb.currentData(), push=True)

                cb.currentIndexChanged.connect(_on_cb)
                self.dfx_adv_ctrls[key] = {"type": ptype, "combo": cb, "reset": rst}

            elif ptype == "color":
                btn = QPushButton(sp["default"])
                btn.setFixedHeight(24)
                rl.addWidget(btn, 1)
                rl.addWidget(rst)

                def _pick_col(_=False, k=key, _btn=btn):
                    e0 = self._fx_cur()
                    if e0 is None:
                        return
                    cur_hex = FX.resolve_params(e0).get(k, "#FF9A3C")
                    col = QColorDialog.getColor(QColor(cur_hex), self, "Pick Effect Color")
                    if col.isValid():
                        hx = col.name().upper()
                        _btn.setText(hx)
                        _btn.setStyleSheet(f"background:{hx};color:#000;font-weight:bold;border-radius:4px;")
                        self._fx_det_set_param(k, hx, push=True)

                btn.clicked.connect(_pick_col)
                self.dfx_adv_ctrls[key] = {"type": ptype, "color_btn": btn, "reset": rst}

            self.dfx_adv_layout.addWidget(row)

    def _sync_fx_det(self, iid=None):
        if not hasattr(self, "dfx_lbl"):
            return
        items = self.fx_items()
        isel = getattr(getattr(self, "tl", None), "isel", None)
        if not iid and isel and isel[0] == "fx" and isinstance(isel[1], dict):
            iid = isel[1].get("id")
        row = self.fx_list.currentRow() if hasattr(self, "fx_list") else -1
        e = next((x for x in items if x["id"] == iid), None) if iid else (items[row] if 0 <= row < len(items) else None)
        if e is not None and hasattr(self, "fx_list") and e in items:
            idx = items.index(e)
            if self.fx_list.currentRow() != idx:
                self.fx_list.blockSignals(True)
                self.fx_list.setCurrentRow(idx)
                self.fx_list.blockSignals(False)
        ok = e is not None
        for c_w in self.dfx_box_ctrls:
            c_w.setEnabled(ok)
        if not ok:
            self.dfx_lbl.setText("Select an effect on the timeline.")
            if hasattr(self, "dfx_desc"):
                self.dfx_desc.setText("")
            if hasattr(self, "dfx_pic"):
                self.dfx_pic.clear()
            if self._dfx_adv_fid is not None:
                self._rebuild_adv_controls("")
            return

        FX.normalize_item(e)
        fid = FX.resolve_id(e["fx"])
        meta = FX.get_meta(fid)
        if self._dfx_adv_fid != fid:
            self._rebuild_adv_controls(fid)

        self.dfx_lbl.setText("✦ " + fx_name(fid))
        if hasattr(self, "dfx_desc"):
            vt = e.get("vtrack")
            if vt is None:
                trk_lbl = "Track 4 (Below Captions)" if e.get("below_cap") else "Effects Lane (Top)"
            elif int(vt) == 0:
                trk_lbl = "V1 (Main Video)"
            elif int(vt) == -1:
                trk_lbl = "A1 (Below V1)"
            elif int(vt) == -2:
                trk_lbl = "SFX (Bottom — Below V1)"
            else:
                trk_lbl = f"V{int(vt) + 1} (Overlay Track)"
            if fid.startswith("spec_") and hasattr(self, "_fx_audio_ctx"):
                from . import audio_spectrum as AS
                par_chk = FX.resolve_params(e)
                srcs = AS.resolve_project_sources(self._fx_audio_ctx(), self.cur_t(), par_chk)
                if not srcs:
                    desc_txt = f"Independent Generator • {trk_lbl} — ⚠ No active audio source at playhead."
                else:
                    desc_txt = f"Independent Generator • {trk_lbl} — Audio-reactive overlay."
            elif vt is not None and int(vt) < 0:
                desc_txt = f"Independent Effect • {trk_lbl} — ⚠ No eligible visual target below this layer."
            elif vt is not None and int(vt) == 0:
                desc_txt = f"Independent Effect • {trk_lbl} — Targets V1 Main Video only (V2+ above unaffected)."
            else:
                sc = str(e.get("target_scope") or "all")
                sc_txt = {"v1_only": "V1 Main Video only", "overlays_only": "B-Roll / Overlays only"}.get(sc, "All visual layers below")
                desc_txt = f"Independent Effect • {trk_lbl} — Targets: {sc_txt}."
            self.dfx_desc.setText(desc_txt)
        if hasattr(self, "dfx_pic"):
            try:
                self.dfx_pic.setPixmap(thumb(fid, w=104, h=58, src_im=self._fx_preview_frame()))
            except Exception:
                self.dfx_pic.clear()
        self.dfx_amt_lbl.setText((meta and meta.get("strength_label")) or tr("fx_strength"))
        self._syncing_dfx = True
        try:
            self.dfx_enabled.setChecked(bool(e.get("enabled", True)))
            self.dfx_start.setValue(float(e.get("start", 0.0)))
            self.dfx_dur.setValue(float(e.get("dur", 1.0)))
            amt_pct = int(round(float(e.get("amt", 0.8)) * 100))
            self.dfx_amt.setValue(amt_pct)
            self.dfx_amt_spin.setValue(amt_pct)

            am_idx = self.dfx_anim_mode.findData(str(e.get("anim_mode") or "none"))
            self.dfx_anim_mode.setCurrentIndex(max(0, am_idx))
            if hasattr(self, "dfx_scope"):
                sc_idx = self.dfx_scope.findData(str(e.get("target_scope") or "all"))
                self.dfx_scope.setCurrentIndex(max(0, sc_idx))
            spd_v = float(e.get("anim_speed", 1.0))
            self.dfx_anim_speed.setValue(int(round(spd_v * 10)))
            self.dfx_anim_speed_spin.setValue(spd_v)
            fade_pct = int(round(float(e.get("anim_fade", 0.25)) * 100))
            self.dfx_anim_fade.setValue(fade_pct)
            self.dfx_anim_fade_spin.setValue(fade_pct)

            par = FX.resolve_params(e)
            for key, ctl in self.dfx_adv_ctrls.items():
                pt = ctl["type"]
                val = par.get(key)
                if pt == "pct":
                    iv = int(round(float(val) * 100))
                    ctl["slider"].setValue(iv)
                    ctl["spin"].setValue(iv)
                elif pt in ("int", "angle"):
                    iv = int(round(float(val)))
                    ctl["slider"].setValue(iv)
                    ctl["spin"].setValue(iv)
                elif pt == "bool":
                    ctl["check"].setChecked(bool(val))
                elif pt == "choice":
                    idx = ctl["combo"].findData(str(val))
                    ctl["combo"].setCurrentIndex(max(0, idx))
                elif pt == "color":
                    hx = str(val).upper()
                    ctl["color_btn"].setText(hx)
                    ctl["color_btn"].setStyleSheet(f"background:{hx};color:#000;font-weight:bold;border-radius:4px;")
        finally:
            self._syncing_dfx = False

    def _fx_to_playhead(self):
        e = self._fx_cur()
        if e is not None:
            self.push_undo()
            e["start"] = round(self.cur_t(), 2)
            self.fx_refresh(select=e)

    def _fx_delete(self):
        e = self._fx_cur()
        if e is not None:
            self.push_undo()
            self.fx_items().remove(e)
            if hasattr(self, "tl") and getattr(self.tl, "isel", None) and self.tl.isel[1] is e:
                self.tl.isel = None
            if not any(FX.resolve_id(x.get("fx", "")).startswith("spec_") for x in self.fx_items()):
                from . import audio_spectrum as AS
                AS.clear_cache()
            self.fx_refresh()
