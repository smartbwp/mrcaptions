"""Home screen (CapCut-like): Create project, quick starts, projects browser and Trash/Restore library."""
import os
import threading
import time

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QKeySequence, QLinearGradient, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QSizePolicy,
                               QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from . import APP_NAME, AUTHOR, CHANNEL_URL, __version__
from . import projects
from .i18n import LANGS, lang, tr
from .paths import ASSETS

CARD_W, CARD_H = 220, 124


def _fmt_dur(s):
    s = int(round(s))
    return "%02d:%02d" % divmod(s, 60) if s < 3600 else "%d:%02d:%02d" % (s // 3600, (s % 3600) // 60, s % 60)


def _ago(t):
    d = time.time() - t
    if d < 60:
        return tr("just_now")
    if d < 3600:
        return "%d %s" % (d // 60, tr("min_ago"))
    if d < 86400:
        return "%d %s" % (d // 3600, tr("hours_ago"))
    return time.strftime("%d %b %Y", time.localtime(t))


def _fmt_date(t):
    try:
        return time.strftime("%d %b %Y, %H:%M", time.localtime(float(t)))
    except Exception:
        return "-"


def _card_pixmap(thumb, dpr, w=CARD_W, h=CARD_H):
    pm = QPixmap(int(w * dpr), int(h * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(QColor("#151515"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.setRenderHint(QPainter.Antialiasing, True)
    src = QPixmap(thumb) if thumb else QPixmap()
    if not src.isNull():
        k = max(w / src.width(), h / src.height())  # cover, centred
        sw, sh = src.width() * k, src.height() * k
        p.drawPixmap(int((w - sw) / 2), int((h - sh) / 2), int(sw), int(sh), src)
    else:
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0, QColor("#1f2a1d"))
        g.setColorAt(1, QColor("#121212"))
        p.fillRect(0, 0, w, h, g)
        p.setPen(QColor("#5DC387"))
        f = QFont()
        f.setPixelSize(max(18, int(h * 0.25)))
        p.setFont(f)
        p.drawText(0, 0, w, h, Qt.AlignCenter, "🎞")
    p.end()
    return pm


class _ProjectCardWidget(QFrame):
    """Project card supporting mouse multi-select (click / drag / Ctrl+Click / Shift+Click) and double-click open."""
    open_requested = Signal(str)
    delete_requested = Signal(str, str)
    context_requested = Signal(str, QPoint)

    def __init__(self, pj, dpr, parent=None):
        super().__init__(parent)
        self.pid = pj["id"]
        self.pname = pj["name"]
        self._selected = False
        self.setObjectName("projCard")
        self.setFixedSize(CARD_W + 14, CARD_H + 56)
        self._apply_card_style()
        v = QVBoxLayout(self)
        v.setContentsMargins(7, 7, 7, 6)
        v.setSpacing(5)
        self.thumb_lbl = QLabel()
        self.thumb_lbl.setFixedSize(CARD_W, CARD_H)
        self.thumb_lbl.setPixmap(_card_pixmap(pj["thumb"], dpr))
        self.thumb_lbl.setStyleSheet("border:none; border-radius:6px; background:#141414;")
        self.thumb_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        v.addWidget(self.thumb_lbl)

        bot = QHBoxLayout()
        bot.setContentsMargins(2, 0, 2, 0)
        bot.setSpacing(4)
        txt = QVBoxLayout()
        txt.setContentsMargins(0, 0, 0, 0)
        txt.setSpacing(1)
        nm = QLabel(pj["name"])
        nm.setStyleSheet("border:none; background:transparent; color:#f1f5f9; font-weight:600; font-size:12px;")
        nm.setToolTip("%s\n%d %s · %d %s" % (pj["name"], pj["clips"], tr("clips"), pj["caps"], tr("captions")))
        nm.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        sub = QLabel("%s  ·  %s" % (_fmt_dur(pj["duration"]), _ago(pj["mtime"])))
        sub.setStyleSheet("border:none; background:transparent; color:#94a3b8; font-size:11px;")
        sub.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        txt.addWidget(nm)
        txt.addWidget(sub)
        bot.addLayout(txt, 1)
        v.addLayout(bot)

    def _apply_card_style(self):
        if self._selected:
            self.setStyleSheet(
                "QFrame#projCard { background:#1c2b20; border:2px solid #3BA166; border-radius:10px; }"
            )
        else:
            self.setStyleSheet(
                "QFrame#projCard { background:#1c1f1d; border:1px solid #2b312d; border-radius:10px; }"
                "QFrame#projCard:hover { border:1px solid #5DC387; background:#222a23; }"
            )

    def set_selected(self, sel):
        self._selected = bool(sel)
        self._apply_card_style()

    def set_thumb(self, thumb, dpr):
        self.thumb_lbl.setPixmap(_card_pixmap(thumb, dpr))

    def contextMenuEvent(self, ev):
        ev.accept()
        self.context_requested.emit(self.pid, ev.globalPos())

    def mousePressEvent(self, ev):
        ev.ignore()

    def mouseMoveEvent(self, ev):
        ev.ignore()

    def mouseReleaseEvent(self, ev):
        ev.ignore()

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            ev.accept()
            self.open_requested.emit(self.pid)
            return
        ev.ignore()


class _TrashItemWidget(QFrame):
    """Dedicated Trash entry widget displaying thumbnail, name, original path, deleted date, Restore & Delete."""
    restore_requested = Signal(str)
    perm_delete_requested = Signal(str, str)

    def __init__(self, item, dpr, parent=None):
        super().__init__(parent)
        self.tid = item["trash_id"]
        self.tname = item["name"]
        self.setObjectName("trashCard")
        self.setStyleSheet(
            "QFrame#trashCard { background:#1b1e1c; border:1px solid #2d332f; border-radius:10px; }"
            "QFrame#trashCard:hover { border:1px solid #3f4b43; background:#212623; }"
        )
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 10, 12, 10)
        h.setSpacing(12)

        thumb_lbl = QLabel()
        thumb_lbl.setFixedSize(144, 82)
        thumb_lbl.setPixmap(_card_pixmap(item.get("thumb"), dpr, w=144, h=82))
        thumb_lbl.setStyleSheet("border:none; border-radius:6px; background:#141414;")
        h.addWidget(thumb_lbl)

        info = QVBoxLayout()
        info.setSpacing(3)
        name_lbl = QLabel(item["name"])
        name_lbl.setStyleSheet("border:none; background:transparent; color:#f8fafc; font-weight:700; font-size:14px;")
        meta_lbl = QLabel("%s  ·  %d %s · %d %s  ·  Deleted: %s" % (
            _fmt_dur(item.get("duration") or 0.0),
            item.get("clips") or 0, tr("clips"),
            item.get("caps") or 0, tr("captions"),
            _fmt_date(item.get("deleted_at")),
        ))
        meta_lbl.setStyleSheet("border:none; background:transparent; color:#cbd5e1; font-size:12px;")
        orig_lbl = QLabel("Original location: " + str(item.get("orig_dir") or "-"))
        orig_lbl.setStyleSheet("border:none; background:transparent; color:#94a3b8; font-size:11px;")
        orig_lbl.setWordWrap(False)
        info.addWidget(name_lbl)
        info.addWidget(meta_lbl)
        info.addWidget(orig_lbl)
        h.addLayout(info, 1)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        res_btn = QPushButton("↩  Restore")
        res_btn.setCursor(Qt.PointingHandCursor)
        res_btn.setStyleSheet(
            "QPushButton { background:#328755; color:#ffffff; border:none; border-radius:7px; padding:7px 14px; font-weight:600; }"
            "QPushButton:hover { background:#15803D; }"
        )
        res_btn.clicked.connect(lambda: self.restore_requested.emit(self.tid))

        del_btn = QPushButton("🗑  Delete Permanently")
        del_btn.setCursor(Qt.PointingHandCursor)
        del_btn.setStyleSheet(
            "QPushButton { background:#27272a; color:#fca5a5; border:1px solid #3f3f46; border-radius:7px; padding:7px 12px; font-weight:600; }"
            "QPushButton:hover { background:#991b1b; color:#ffffff; border-color:#ef4444; }"
        )
        del_btn.clicked.connect(lambda: self.perm_delete_requested.emit(self.tid, self.tname))
        btns.addWidget(res_btn)
        btns.addWidget(del_btn)
        h.addLayout(btns)


class HomePage(QWidget):
    create = Signal(str)          # "" = empty project, "media", "join", "voice", "file"
    open_project = Signal(str)    # project id
    lang_changed = Signal(str)
    about = Signal()
    status_note = Signal(str)
    thumb_ready = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("home")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("QWidget#home { background: #0F1115; }")
        self.is_pid_open = projects.is_open
        self._active_view = "home"
        self.thumb_ready.connect(self._on_thumb_ready)
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(14)

        # ---- CapCut-inspired sleek Obsidian Sidebar
        side = QFrame()
        side.setObjectName("panel")
        side.setFixedWidth(212)
        side.setStyleSheet("QFrame#panel { background: #13161C; border: 1px solid #202630; border-radius: 10px; }")
        sv = QVBoxLayout(side)
        sv.setContentsMargins(12, 16, 12, 14)
        sv.setSpacing(4)
        logo = QLabel()
        lp = os.path.join(ASSETS, "logo.png")
        if os.path.isfile(lp):
            dpr = self.devicePixelRatioF()
            pm = QPixmap(lp).scaledToWidth(int(164 * dpr), Qt.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            logo.setPixmap(pm)
        else:
            logo.setText(APP_NAME)
        logo.setAlignment(Qt.AlignCenter)
        sv.addWidget(logo)

        free_pill = QLabel("✦  100% FREE · PRO EDITION")
        free_pill.setAlignment(Qt.AlignCenter)
        free_pill.setStyleSheet(
            "background: #102B1B; color: #3EA76A; border: 1px solid #1E6B3A;"
            "border-radius: 10px; padding: 3px 8px; font-size: 10px; font-weight: 700; letter-spacing: 0.6px;"
        )
        sv.addSpacing(6)
        sv.addWidget(free_pill)
        sv.addSpacing(12)

        self.nav_btns = {}
        for icon, label, view_id in (
            ("🏠", tr("home"), "home"),
            ("🕒", "Recent Projects", "recent"),
            ("📁", "All Projects", "all"),
            ("🗑", "Trash", "trash"),
        ):
            b = QPushButton("  %s   %s" % (icon, label))
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setChecked(view_id == "home")
            b.clicked.connect(lambda _=False, vid=view_id: self.set_view(vid))
            sv.addWidget(b)
            self.nav_btns[view_id] = b

        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color:#202630; margin:8px 0;")
        sv.addWidget(sep)

        for icon, label, fn in (
            ("＋", tr("create_project"), lambda: self.create.emit("")),
            ("🎬", "Doc Templates", lambda: self.create.emit("doc")),
            ("🗺", "War && Route Maps", lambda: self.create.emit("maps")),
            ("🎙", tr("tts_tile"), lambda: self.create.emit("voice")),
            ("ℹ", tr("about"), lambda: self.about.emit()),
        ):
            b = QPushButton("  %s   %s" % (icon, label))
            b.setObjectName("nav")
            b.setCheckable(False)
            b.clicked.connect(fn)
            sv.addWidget(b)

        sv.addStretch(1)
        self.lang_combo = QComboBox()
        for code, name in LANGS:
            self.lang_combo.addItem("🌐  " + name, code)
        self.lang_combo.setCurrentIndex([c for c, _ in LANGS].index(lang()))
        self.lang_combo.currentIndexChanged.connect(lambda i: self.lang_changed.emit(self.lang_combo.itemData(i)))
        sv.addWidget(self.lang_combo)
        from .feature_check import build_id
        bid = build_id()
        credit = QLabel('%s v%s%s<br>%s <a href="%s" style="color:#3EA76A;text-decoration:none">%s</a>'
                        % (APP_NAME, __version__, (" · build %s" % bid.split()[0]) if bid != "source" else "",
                           tr("built_by"), CHANNEL_URL, AUTHOR))
        credit.setObjectName("status")
        credit.setTextFormat(Qt.RichText)
        credit.setOpenExternalLinks(True)
        credit.setAlignment(Qt.AlignCenter)
        sv.addWidget(credit)
        root.addWidget(side)

        # ---- main right column
        right_w = QWidget()
        main = QVBoxLayout(right_w)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(10)

        self.notice = QLabel("")
        self.notice.setObjectName("hint")
        self.notice.setVisible(False)
        self.notice.setStyleSheet(
            "background:#18281c; color:#85D2A5; border:1px solid #22543d; border-radius:8px; padding:6px 10px; font-size:12px;"
        )
        main.addWidget(self.notice)

        self.stack = QStackedWidget()
        main.addWidget(self.stack, 1)
        root.addWidget(right_w, 1)

        # Page 0: Projects page (Home banner + quick tiles + Projects grid, also used for Recent / All Projects)
        self.proj_page = QWidget()
        pv = QVBoxLayout(self.proj_page)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(14)

        self.hero_box = QWidget()
        hv = QVBoxLayout(self.hero_box)
        hv.setContentsMargins(0, 0, 0, 0)
        hv.setSpacing(10)

        # CapCut-style sleek wide Hero Create Project banner
        banner = QPushButton()
        banner.setObjectName("create")
        banner.setFixedHeight(104)
        banner.setCursor(Qt.PointingHandCursor)
        banner.setStyleSheet(
            "QPushButton#create { border: 1px solid #54C081; border-radius: 14px; padding: 0;"
            " background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #53BF80, stop:0.55 #3EA76A, stop:1 #348E5A); }"
            "QPushButton#create:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #68C78F, stop:0.55 #44B774, stop:1 #3A9C63); }"
        )
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(20, 14, 20, 14)
        bl.setSpacing(4)
        bl.setAlignment(Qt.AlignCenter)
        bt = QLabel("＋   " + tr("create_project"))
        bt.setAlignment(Qt.AlignCenter)
        bt.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        bt.setStyleSheet("font-size: 22px; font-weight: 800; color: #052611; background: transparent; border: none;")
        bs = QLabel("4K Export · 235 FPS GPU Shaders · Free AI Captions & Voice Clone")
        bs.setAlignment(Qt.AlignCenter)
        bs.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        bs.setStyleSheet("font-size: 12.5px; font-weight: 600; color: #083B1A; background: transparent; border: none;")
        bl.addWidget(bt)
        bl.addWidget(bs)
        banner.clicked.connect(lambda: self.create.emit(""))
        hv.addWidget(banner)

        # CapCut-style compact Quick Tools strip (5 sleek horizontal action cards)
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        for icon, badge_col, title_txt, sub_txt, act in (
            ("🎬", "#3EA76A", tr("tile_captions"), "Auto-sync captions", "media"),
            ("🎞", "#F59E0B", "Documentary", "8 1-click doc styles", "doc"),
            ("🎙", "#38BDF8", "AI Voice Clone", "Fish Audio Cloud TTS", "voice"),
            ("🗺", "#EF4444", "War & Maps", "242-country animator", "maps"),
            ("🧩", "#A855F7", tr("tile_join"), "Combine clips fast", "join"),
        ):
            card = QPushButton()
            card.setCursor(Qt.PointingHandCursor)
            card.setFixedHeight(68)
            card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            card.setStyleSheet(
                "QPushButton { background: #161A20; border: 1px solid #242B35; border-radius: 10px; text-align: left; padding: 0; }"
                "QPushButton:hover { background: #1C222B; border-color: #3EA76A; }"
            )
            cl = QHBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(9)
            ic_lbl = QLabel(icon)
            ic_lbl.setFixedSize(36, 36)
            ic_lbl.setAlignment(Qt.AlignCenter)
            ic_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            ic_lbl.setStyleSheet(
                f"background: #101318; border: 1px solid {badge_col}; border-radius: 9px; font-size: 16px;"
            )
            tv = QVBoxLayout()
            tv.setContentsMargins(0, 0, 0, 0)
            tv.setSpacing(1)
            tl = QLabel(title_txt)
            tl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            tl.setStyleSheet("font-size: 12.5px; font-weight: 700; color: #F1F3F5; background: transparent; border: none;")
            sl = QLabel(sub_txt)
            sl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            sl.setStyleSheet("font-size: 10.5px; color: #8B95A5; background: transparent; border: none;")
            tv.addWidget(tl)
            tv.addWidget(sl)
            cl.addWidget(ic_lbl)
            cl.addLayout(tv, 1)
            card.clicked.connect(lambda _=False, a=act: self.create.emit(a))
            tiles.addWidget(card)
        hv.addLayout(tiles)
        pv.addWidget(self.hero_box)

        head = QHBoxLayout()
        self.proj_title = QLabel(tr("projects"))
        self.proj_title.setObjectName("h2")
        self.count = QLabel("")
        self.count.setObjectName("hint")
        self.select_all_btn = QPushButton("Select All")
        self.select_all_btn.setCursor(Qt.PointingHandCursor)
        self.select_all_btn.setStyleSheet(
            "QPushButton { background:#222825; color:#d4d4d8; border:1px solid #343b37; border-radius:7px; padding:5px 11px; font-size:12px; font-weight:600; }"
            "QPushButton:hover { border-color:#5DC387; color:#ffffff; }"
            "QPushButton:disabled { color:#64748b; border-color:#272c29; }"
        )
        self.select_all_btn.clicked.connect(self.toggle_select_all_projects)

        self.bulk_del_btn = QPushButton("🗑  Move to Trash")
        self.bulk_del_btn.setCursor(Qt.PointingHandCursor)
        self.bulk_del_btn.setVisible(False)
        self.bulk_del_btn.setStyleSheet(
            "QPushButton { background:#7f1d1d; color:#ffffff; border:1px solid #ef4444; border-radius:7px; padding:5px 12px; font-size:12px; font-weight:600; }"
            "QPushButton:hover { background:#991b1b; }"
        )
        self.bulk_del_btn.clicked.connect(self._delete_selected_card)

        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍  " + tr("search_projects"))
        self.search.setFixedWidth(240)
        self.search.textChanged.connect(self.refresh)
        head.addWidget(self.proj_title)
        head.addSpacing(8)
        head.addWidget(self.count)
        head.addSpacing(12)
        head.addWidget(self.select_all_btn)
        head.addWidget(self.bulk_del_btn)
        head.addStretch(1)
        head.addWidget(self.search)
        pv.addLayout(head)

        self.grid = QListWidget()
        self.grid.setObjectName("projgrid")
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setIconSize(QSize(CARD_W, CARD_H))
        self.grid.setGridSize(QSize(CARD_W + 26, CARD_H + 68))
        self.grid.setSpacing(10)
        self.grid.setWordWrap(True)
        self.grid.setUniformItemSizes(True)
        self.grid.setDragEnabled(False)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.setLayoutDirection(Qt.LeftToRight)
        self.grid.setStyleSheet(
            "QListWidget#projgrid { background:transparent; border:none; }"
            "QListWidget#projgrid::item { background:transparent; border:none; padding:2px; }"
            "QListWidget#projgrid::item:selected { background:transparent; border:none; }"
        )
        self.grid.itemActivated.connect(lambda it: self.open_project.emit(it.data(Qt.UserRole)))
        self.grid.itemDoubleClicked.connect(lambda it: self.open_project.emit(it.data(Qt.UserRole)))
        self.grid.itemSelectionChanged.connect(self._sync_grid_selection_ui)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._menu)
        pv.addWidget(self.grid, 1)

        del_sc = QShortcut(QKeySequence(Qt.Key_Delete), self.grid)
        del_sc.setContext(Qt.WidgetWithChildrenShortcut)  # only while the project grid has focus: the
        del_sc.activated.connect(self._delete_selected_card)  # editor's own Delete / Ctrl+A must not clash
        all_sc = QShortcut(QKeySequence.SelectAll, self.grid)
        all_sc.setContext(Qt.WidgetWithChildrenShortcut)
        all_sc.activated.connect(lambda: self.select_all_projects(True))

        self.empty = QLabel(tr("no_projects"))
        self.empty.setObjectName("hint")
        self.empty.setAlignment(Qt.AlignCenter)
        pv.addWidget(self.empty)
        self.stack.addWidget(self.proj_page)

        # Page 1: Dedicated Trash page
        self.trash_page = QWidget()
        tv = QVBoxLayout(self.trash_page)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(12)

        thead = QHBoxLayout()
        self.trash_title = QLabel("🗑  Trash")
        self.trash_title.setObjectName("h2")
        self.trash_count = QLabel("")
        self.trash_count.setObjectName("hint")
        self.trash_search = QLineEdit()
        self.trash_search.setPlaceholderText("🔍  Search Trash")
        self.trash_search.setFixedWidth(240)
        self.trash_search.textChanged.connect(self._refresh_trash)
        self.empty_trash_btn = QPushButton("🗑  Empty Trash")
        self.empty_trash_btn.setCursor(Qt.PointingHandCursor)
        self.empty_trash_btn.setStyleSheet(
            "QPushButton { background:#7f1d1d; color:#ffffff; border:1px solid #ef4444; border-radius:7px; padding:6px 14px; font-weight:600; }"
            "QPushButton:hover { background:#991b1b; }"
            "QPushButton:disabled { background:#27272a; color:#71717a; border-color:#3f3f46; }"
        )
        self.empty_trash_btn.clicked.connect(self.empty_trash_prompt)
        thead.addWidget(self.trash_title)
        thead.addSpacing(8)
        thead.addWidget(self.trash_count)
        thead.addStretch(1)
        thead.addWidget(self.trash_search)
        thead.addWidget(self.empty_trash_btn)
        tv.addLayout(thead)

        self.trash_list = QListWidget()
        self.trash_list.setObjectName("trashlist")
        self.trash_list.setSpacing(8)
        self.trash_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.trash_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.trash_list.customContextMenuRequested.connect(self._trash_menu)
        self.trash_list.setStyleSheet("QListWidget#trashlist { background:transparent; border:none; }")
        tv.addWidget(self.trash_list, 1)

        self.trash_empty = QLabel("Trash is empty.\nDeleted projects stay here safely until you restore them or empty Trash.")
        self.trash_empty.setObjectName("hint")
        self.trash_empty.setAlignment(Qt.AlignCenter)
        tv.addWidget(self.trash_empty)
        self.stack.addWidget(self.trash_page)

        self.refresh()

    def _show_notice(self, msg, error=False):
        if not msg:
            self.notice.hide()
            return
        if error:
            self.notice.setStyleSheet(
                "background:#351618; color:#fca5a5; border:1px solid #7f1d1d; border-radius:8px; padding:6px 10px; font-size:12px;"
            )
        else:
            self.notice.setStyleSheet(
                "background:#18281c; color:#85D2A5; border:1px solid #22543d; border-radius:8px; padding:6px 10px; font-size:12px;"
            )
        self.notice.setText(msg)
        self.notice.show()
        self.status_note.emit(msg)

    def set_view(self, view_id):
        self._active_view = view_id if view_id in ("home", "recent", "all", "trash") else "home"
        for vid, btn in self.nav_btns.items():
            btn.setChecked(vid == self._active_view)
        if self._active_view == "trash":
            self.stack.setCurrentWidget(self.trash_page)
            self._refresh_trash()
        else:
            self.stack.setCurrentWidget(self.proj_page)
            self.hero_box.setVisible(self._active_view == "home")
            titles = {"home": tr("projects"), "recent": "Recent Projects", "all": "All Projects"}
            self.proj_title.setText(titles.get(self._active_view, tr("projects")))
            self.refresh()

    def refresh(self, *_):
        q = self.search.text().strip().lower()
        items = projects.listing()
        if self._active_view == "recent":
            items = items[:12]
        self.grid.clear()
        dpr = self.devicePixelRatioF()
        shown = 0
        missing_thumbs = []
        for pj in items:
            if q and q not in pj["name"].lower():
                continue
            it = QListWidgetItem()
            it.setData(Qt.UserRole, pj["id"])
            it.setData(Qt.UserRole + 1, pj["name"])
            it.setToolTip("%s\n%d %s · %d %s" % (pj["name"], pj["clips"], tr("clips"), pj["caps"], tr("captions")))
            card = _ProjectCardWidget(pj, dpr)
            card.open_requested.connect(self.open_project.emit)
            card.delete_requested.connect(self.delete_project_prompt)
            card.context_requested.connect(self._on_card_context)
            it.setSizeHint(card.size())
            self.grid.addItem(it)
            self.grid.setItemWidget(it, card)
            if not pj["thumb"]:
                missing_thumbs.append(pj["id"])
            shown += 1
        self.count.setText("(%d)" % len(items) if items else "")
        self.empty.setVisible(not items)
        self.grid.setVisible(bool(items))
        self._sync_grid_selection_ui()
        self._update_trash_badge()
        if missing_thumbs:
            self._hydrate_thumbs(missing_thumbs)

    def _hydrate_thumbs(self, pids):
        def _work():
            for pid in pids:
                try:
                    tp = projects.ensure_thumb(pid)
                    if tp:
                        self.thumb_ready.emit(pid, tp)
                except Exception:
                    pass
        threading.Thread(target=_work, name="ACS-HomeThumbs", daemon=True).start()

    def _on_thumb_ready(self, pid, tp):
        dpr = self.devicePixelRatioF()
        for r in range(self.grid.count()):
            it = self.grid.item(r)
            if it is not None and it.data(Qt.UserRole) == pid:
                card = self.grid.itemWidget(it)
                if card is not None and hasattr(card, "set_thumb"):
                    card.set_thumb(tp, dpr)
                break

    def _sync_grid_selection_ui(self):
        tot = self.grid.count()
        sel_n = 0
        for r in range(tot):
            it = self.grid.item(r)
            if it is None:
                continue
            sel = it.isSelected()
            if sel:
                sel_n += 1
            card = self.grid.itemWidget(it)
            if card is not None and hasattr(card, "set_selected"):
                card.set_selected(sel)
        if hasattr(self, "select_all_btn"):
            self.select_all_btn.setEnabled(tot > 0)
            if tot > 0 and sel_n == tot:
                self.select_all_btn.setText("Unselect All")
            else:
                self.select_all_btn.setText("Select All")
        if hasattr(self, "bulk_del_btn"):
            self.bulk_del_btn.setVisible(sel_n > 0)
            if sel_n > 0:
                self.bulk_del_btn.setText(f"🗑  Move to Trash ({sel_n})")

    def select_all_projects(self, select=True):
        self.grid.blockSignals(True)
        for r in range(self.grid.count()):
            it = self.grid.item(r)
            if it is not None:
                it.setSelected(bool(select))
        self.grid.blockSignals(False)
        self._sync_grid_selection_ui()

    def toggle_select_all_projects(self):
        tot = self.grid.count()
        all_sel = tot > 0 and len(self.grid.selectedItems()) == tot
        self.select_all_projects(not all_sel)

    def _update_trash_badge(self):
        t_items = projects.trash_listing()
        n = len(t_items)
        if "trash" in self.nav_btns:
            self.nav_btns["trash"].setText("  🗑   Trash (%d)" % n if n else "  🗑   Trash")

    def _refresh_trash(self, *_):
        q = self.trash_search.text().strip().lower()
        items = projects.trash_listing()
        self.trash_list.clear()
        dpr = self.devicePixelRatioF()
        shown = 0
        for item in items:
            if q and q not in item["name"].lower() and q not in (item.get("orig_dir") or "").lower():
                continue
            it = QListWidgetItem()
            it.setData(Qt.UserRole, item["trash_id"])
            it.setData(Qt.UserRole + 1, item["name"])
            w = _TrashItemWidget(item, dpr)
            w.restore_requested.connect(self.restore_trashed_project)
            w.perm_delete_requested.connect(self.delete_trashed_permanently_prompt)
            it.setSizeHint(QSize(max(520, w.sizeHint().width()), 104))
            self.trash_list.addItem(it)
            self.trash_list.setItemWidget(it, w)
            shown += 1
        self.trash_count.setText("(%d)" % len(items) if items else "")
        self.empty_trash_btn.setEnabled(bool(items))
        self.trash_empty.setVisible(not items)
        self.trash_list.setVisible(bool(items))
        self._update_trash_badge()

    def selected_projects(self):
        """Return list of (pid, name) for all currently selected project cards."""
        out = []
        for it in self.grid.selectedItems():
            pid = it.data(Qt.UserRole)
            if pid:
                out.append((pid, it.data(Qt.UserRole + 1) or pid))
        if not out:
            it = self.grid.currentItem()
            if it is not None and it.data(Qt.UserRole):
                out.append((it.data(Qt.UserRole), it.data(Qt.UserRole + 1) or it.data(Qt.UserRole)))
        return out

    def _delete_selected_card(self):
        sel = self.selected_projects()
        if sel:
            self.delete_projects_prompt(sel)

    def delete_project_prompt(self, pid, name=None):
        """Soft-delete confirmation dialog moving project cleanly to Trash (never permanently deletes)."""
        if not pid:
            return
        self.delete_projects_prompt([(pid, name or pid)])

    def delete_projects_prompt(self, items):
        """Soft-delete confirmation dialog for one or multiple selected projects (moves cleanly to Trash)."""
        items = [(pid, name or pid) for pid, name in (items or []) if pid]
        if not items:
            return
        for pid, pname in items:
            if self.is_pid_open(pid) or projects.is_open(pid):
                QMessageBox.warning(
                    self,
                    "Project In Use",
                    f"Cannot delete '{pname}' while it is currently open.\n\nClose the project first before moving it to Trash.",
                )
                return
        mb = QMessageBox(self)
        mb.setIcon(QMessageBox.Question)
        if len(items) == 1:
            pname = items[0][1]
            mb.setWindowTitle("Delete Project?")
            mb.setText(f"This project will be moved to Trash. You can restore it later.\n\n{pname}")
        else:
            mb.setWindowTitle(f"Move {len(items)} Projects to Trash?")
            preview = "\n".join(f"• {nm}" for _, nm in items[:8])
            if len(items) > 8:
                preview += f"\n• ... and {len(items) - 8} more"
            mb.setText(f"Move {len(items)} selected projects to Trash? You can restore them later.\n\n{preview}")
        btn_move = mb.addButton("Move to Trash", QMessageBox.DestructiveRole)
        btn_cancel = mb.addButton("Cancel", QMessageBox.RejectRole)
        mb.setDefaultButton(btn_cancel)
        mb.exec()
        if mb.clickedButton() is not btn_move:
            return
        moved = 0
        errors = []
        for pid, pname in items:
            try:
                projects.move_to_trash(pid)
                moved += 1
            except Exception as e:
                errors.append(f"{pname}: {e}")
        self.refresh()
        if self._active_view == "trash":
            self._refresh_trash()
        if moved and not errors:
            msg = f"✔ Moved '{items[0][1]}' to Trash." if moved == 1 else f"✔ Moved {moved} projects to Trash."
            self._show_notice(msg)
        elif moved:
            self._show_notice(f"⚠ Moved {moved} project(s); failed: {errors[0]}", error=True)
            QMessageBox.warning(self, "Delete Project", "\n".join(errors))
        elif errors:
            QMessageBox.warning(self, "Delete Project", "\n".join(errors))
            self._show_notice(f"✖ Failed to move project to Trash: {errors[0]}", error=True)

    def restore_trashed_project(self, trash_id):
        """Restore a trashed project back to Active Projects, handling occupied paths safely."""
        if not trash_id:
            return
        try:
            conflict = projects.restore_conflict(trash_id)
            target_pid, target_name = None, None
            if conflict:
                msg = QMessageBox(self)
                msg.setIcon(QMessageBox.Warning)
                msg.setWindowTitle("Original Location Occupied")
                msg.setText(
                    f"Another project already exists at:\n{conflict['orig_dir']}\n\n"
                    f"Choose 'Restore as Copy' to save safely with a new project ID without overwriting."
                )
                btn_copy = msg.addButton("Restore as Copy", QMessageBox.AcceptRole)
                btn_cancel = msg.addButton("Cancel", QMessageBox.RejectRole)
                msg.setDefaultButton(btn_copy)
                msg.exec()
                if msg.clickedButton() is not btn_copy:
                    return
                new_name, ok = QInputDialog.getText(
                    self, "Restore Project As", "Project name:", text=conflict["suggested_name"]
                )
                if not ok or not new_name.strip():
                    return
                target_pid = conflict["suggested_pid"]
                target_name = new_name.strip()
            res = projects.restore(trash_id, target_pid=target_pid, target_name=target_name)
            self._refresh_trash()
            self.refresh()
            self._show_notice(f"✔ Restored project '{res['name']}' to All Projects.")
        except Exception as e:
            QMessageBox.warning(self, "Restore Project", str(e))
            self._show_notice(f"✖ Restore failed: {e}", error=True)

    def delete_trashed_permanently_prompt(self, trash_id, name=None):
        """Confirm and permanently delete ONLY the selected project in Trash."""
        if not trash_id:
            return
        pname = name or trash_id
        mb = QMessageBox(self)
        mb.setIcon(QMessageBox.Warning)
        mb.setWindowTitle("Delete Permanently?")
        mb.setText(f"Permanently delete '{pname}' from Trash?\n\nThis action cannot be undone.")
        btn_del = mb.addButton("Delete Permanently", QMessageBox.DestructiveRole)
        btn_cancel = mb.addButton("Cancel", QMessageBox.RejectRole)
        mb.setDefaultButton(btn_cancel)
        mb.exec()
        if mb.clickedButton() is not btn_del:
            return
        try:
            projects.delete_permanently(trash_id)
            self._refresh_trash()
            self._show_notice(f"🗑 Permanently deleted '{pname}'.")
        except Exception as e:
            QMessageBox.warning(self, "Delete Permanently", str(e))
            self._show_notice(f"✖ Permanent delete failed: {e}", error=True)

    def empty_trash_prompt(self):
        """Confirm and permanently delete all projects currently inside Trash."""
        items = projects.trash_listing()
        if not items:
            return
        mb = QMessageBox(self)
        mb.setIcon(QMessageBox.Warning)
        mb.setWindowTitle("Empty Trash?")
        mb.setText("This will permanently delete all projects in Trash. This action cannot be undone.")
        btn_empty = mb.addButton("Empty Trash", QMessageBox.DestructiveRole)
        btn_cancel = mb.addButton("Cancel", QMessageBox.RejectRole)
        mb.setDefaultButton(btn_cancel)
        mb.exec()
        if mb.clickedButton() is not btn_empty:
            return
        try:
            n = projects.empty_trash()
            self._refresh_trash()
            self._show_notice(f"🗑 Emptied Trash ({n} project(s) permanently deleted).")
        except Exception as e:
            QMessageBox.warning(self, "Empty Trash", str(e))
            self._show_notice(f"✖ Empty Trash failed: {e}", error=True)

    def _trash_menu(self, pos):
        it = self.trash_list.itemAt(pos)
        if not it:
            return
        tid = it.data(Qt.UserRole)
        tname = it.data(Qt.UserRole + 1) or tid
        m = QMenu(self)
        a_res = m.addAction("↩  Restore")
        m.addSeparator()
        a_del = m.addAction("🗑  Delete Permanently")
        a = m.exec(self.trash_list.viewport().mapToGlobal(pos))
        if a == a_res:
            self.restore_trashed_project(tid)
        elif a == a_del:
            self.delete_trashed_permanently_prompt(tid, tname)

    def _on_card_context(self, pid, gpos):
        vp_pos = self.grid.viewport().mapFromGlobal(gpos)
        it = self.grid.itemAt(vp_pos)
        if it is None:
            for r in range(self.grid.count()):
                cand = self.grid.item(r)
                if cand is not None and cand.data(Qt.UserRole) == pid:
                    it = cand
                    break
        if it is None:
            return
        if not it.isSelected():
            self.grid.clearSelection()
            it.setSelected(True)
        self._show_grid_menu(it, gpos)

    def _menu(self, pos):
        it = self.grid.itemAt(pos)
        if not it:
            return
        if not it.isSelected():
            self.grid.clearSelection()
            it.setSelected(True)
        self._show_grid_menu(it, self.grid.viewport().mapToGlobal(pos))

    def _delete_project_permanently_prompt(self, pid, pname):
        if self.is_pid_open(pid):
            QMessageBox.warning(self, "Project Is Open", f"Cannot delete '{pname}' while it is open. Close the project first.")
            return
        mb = QMessageBox(self)
        mb.setIcon(QMessageBox.Warning)
        mb.setWindowTitle("Delete Project Permanently")
        mb.setText(f"Permanently delete '{pname}'?")
        mb.setInformativeText("This will permanently remove the project files and cannot be undone.")
        btn_del = mb.addButton("Delete Permanently", QMessageBox.DestructiveRole)
        btn_cancel = mb.addButton(QMessageBox.Cancel)
        mb.setDefaultButton(btn_cancel)
        mb.exec()
        if mb.clickedButton() is not btn_del:
            return
        try:
            res = projects.move_to_trash(pid)
            tid = res.get("trash_id") if isinstance(res, dict) else None
            if tid:
                projects.delete_permanently(tid)
            self.refresh()
            self._show_notice(f"✖ Permanently deleted '{pname}'.")
        except Exception as e:
            QMessageBox.warning(self, "Delete Permanently", str(e))
            self._show_notice(f"✖ Failed to delete project: {e}", error=True)

    def _show_grid_menu(self, it, gpos):
        sel = self.selected_projects()
        m = QMenu(self)
        if len(sel) > 1:
            a_del_multi = m.addAction(f"🗑  Move {len(sel)} Selected Projects to Trash")
            a_clear = m.addAction("Clear Selection")
            a = m.exec(gpos)
            if a == a_del_multi:
                self.delete_projects_prompt(sel)
            elif a == a_clear:
                self.select_all_projects(False)
            return
        pid = it.data(Qt.UserRole)
        pname = it.data(Qt.UserRole + 1) or pid
        a_open = m.addAction("▶  " + tr("open"))
        a_ren = m.addAction("✎  " + tr("rename"))
        a_dup = m.addAction("⧉  " + tr("duplicate"))
        a_dir = m.addAction("📂  " + tr("open_folder"))
        m.addSeparator()
        a_del = m.addAction("🗑  Move to Trash")
        a_perm = m.addAction("✖  Delete Permanently")
        a = m.exec(gpos)
        if a == a_open:
            self.open_project.emit(pid)
        elif a == a_ren:
            new, ok = QInputDialog.getText(self, tr("rename"), tr("project_name"), text=pname)
            if ok and new.strip():
                projects.rename(pid, new.strip())
                self.refresh()
        elif a == a_dup:
            projects.duplicate(pid)
            self.refresh()
        elif a == a_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(projects.thumb_path(pid))))
        elif a == a_del:
            self.delete_project_prompt(pid, pname)
        elif a == a_perm:
            self._delete_project_permanently_prompt(pid, pname)
