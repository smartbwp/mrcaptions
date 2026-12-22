"""Standardized Audio, Sounds, Texts, YouTube Stickers workspaces & Details Panel integration."""
from __future__ import annotations

import math
import os

from PySide6.QtCore import QMimeData, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import media as M, overlays as O, sfx, stickers as STK
from .i18n import tr
from .ui_library import LIB_SIZES, LibraryCardDelegate, LibraryWorkspace
from .design_system import flow_row, hgroup
from .usage_tracker import USAGE

STICKER_ANIM_PRESETS = {
    "subscribe_pop": ("Subscribe Pop", {"anim": "pop", "anim_in_dur": 0.35, "loop_anim": "heartbeat", "exit_anim": "pop", "anim_out_dur": 0.25, "anim_speed": 1.0, "anim_ease": "ease_out", "anim_intensity": 1.0, "anim_loop": True}),
    "bell_ring": ("Bell Ring", {"anim": "bounce_in", "anim_in_dur": 0.40, "loop_anim": "swing", "exit_anim": "fade", "anim_out_dur": 0.30, "anim_speed": 1.8, "anim_ease": "ease_out", "anim_intensity": 1.15, "anim_loop": True}),
    "like_bounce": ("Like Bounce", {"anim": "zoom_in", "anim_in_dur": 0.30, "loop_anim": "bounce", "exit_anim": "zoom_out", "anim_out_dur": 0.25, "anim_speed": 1.2, "anim_ease": "ease_out", "anim_intensity": 1.0, "anim_loop": True}),
    "attention_shake": ("Attention Shake", {"anim": "pop", "anim_in_dur": 0.25, "loop_anim": "shake", "exit_anim": "fade", "anim_out_dur": 0.25, "anim_speed": 1.5, "anim_ease": "ease_out", "anim_intensity": 1.1, "anim_loop": True}),
    "smooth_fade": ("Smooth Fade", {"anim": "fade", "anim_in_dur": 0.50, "loop_anim": "none", "exit_anim": "fade", "anim_out_dur": 0.50, "anim_speed": 1.0, "anim_ease": "ease_in_out", "anim_intensity": 1.0, "anim_loop": False}),
    "social_pop": ("Social Media Pop", {"anim": "slide_bottom", "anim_in_dur": 0.35, "loop_anim": "float", "exit_anim": "slide_bottom", "anim_out_dur": 0.30, "anim_speed": 1.0, "anim_ease": "ease_out", "anim_intensity": 1.0, "anim_loop": True}),
    "gaming_bounce": ("Gaming Bounce", {"anim": "elastic_in", "anim_in_dur": 0.45, "loop_anim": "rubber_band", "exit_anim": "shrink_out", "anim_out_dur": 0.30, "anim_speed": 1.2, "anim_ease": "ease_out", "anim_intensity": 1.2, "anim_loop": True}),
    "cinematic_reveal": ("Cinematic Reveal", {"anim": "reveal", "anim_in_dur": 0.60, "loop_anim": "glow", "exit_anim": "fade", "anim_out_dur": 0.50, "anim_speed": 0.8, "anim_ease": "ease_in_out", "anim_intensity": 1.0, "anim_loop": True}),
    "notification_pulse": ("Notification Pulse", {"anim": "zoom_in", "anim_in_dur": 0.30, "loop_anim": "pulse", "exit_anim": "pop", "anim_out_dur": 0.25, "anim_speed": 1.4, "anim_ease": "ease_out", "anim_intensity": 1.1, "anim_loop": True}),
}

TEXT_PRESETS = [
    ("txt_basic", "Clean Basic", "Basic", {"kind": "text", "text": "Your Text Here", "color": "#FFFFFF", "bg": "", "font": "Montserrat", "weight": "bold", "outline": True, "shadow": False, "anim": "none"}),
    ("txt_title_bold", "Bold Title", "Titles", {"kind": "title", "text": "MAIN TITLE", "color": "#FFFFFF", "bg": "#16D94A", "font": "Montserrat", "weight": "bold", "outline": False, "shadow": True, "anim": "pop"}),
    ("txt_heading", "Clean Heading", "Headings", {"kind": "text", "text": "CHAPTER ONE", "color": "#F8FAFC", "bg": "#1E293B", "font": "Montserrat", "weight": "bold", "outline": False, "shadow": True, "anim": "fade"}),
    ("txt_sub", "Cinema Subtitle", "Subtitles", {"kind": "text", "text": "Subtitle line here", "color": "#FEF08A", "bg": "", "font": "Arial", "weight": "normal", "outline": True, "shadow": True, "anim": "fade", "y": 0.85}),
    ("txt_lower3", "Lower Third", "Lower Thirds", {"kind": "title", "text": "Saeed Bwp · Creator", "color": "#FFFFFF", "bg": "#0F172A", "font": "Montserrat", "weight": "bold", "outline": False, "shadow": True, "anim": "slide", "y": 0.84}),
    ("txt_callout", "Neon Callout", "Callouts", {"kind": "title", "text": "KEY POINT!", "color": "#052E16", "bg": "#5BFF3A", "font": "Montserrat", "weight": "bold", "outline": False, "shadow": False, "anim": "pop"}),
    ("txt_social", "Social Follow", "Social Media", {"kind": "title", "text": "@MrCaptions", "color": "#FFFFFF", "bg": "#E11D48", "font": "Montserrat", "weight": "bold", "outline": False, "shadow": True, "anim": "slide"}),
    ("txt_anim_fade", "Soft Fade", "Animated Text", {"kind": "text", "text": "Smooth Fade", "color": "#38BDF8", "bg": "", "font": "Montserrat", "weight": "bold", "outline": True, "shadow": True, "anim": "fade"}),
    ("txt_anim_pop", "Punch Pop", "Animated Text", {"kind": "text", "text": "WOW MOMENT!", "color": "#FACC15", "bg": "", "font": "Impact", "weight": "bold", "outline": True, "shadow": True, "anim": "pop"}),
    ("txt_anim_slide", "Slide Up", "Animated Text", {"kind": "title", "text": "NEXT SCENE", "color": "#FFFFFF", "bg": "#2563EB", "font": "Montserrat", "weight": "bold", "outline": False, "shadow": True, "anim": "slide"}),
    # 1.4.6: the text looks short videos use most (our own designs, bundled fonts)
    ("txt_hook_yellow", "Hook Title", "Titles", {"kind": "text", "text": "WAIT FOR IT...", "color": "#FFD60A", "bg": "", "font": "Anton", "weight": "bold", "outline": True, "shadow": True, "anim": "pop", "loop_anim": "pulse", "y": 0.18}),
    ("txt_pov", "POV Label", "Titles", {"kind": "title", "text": "POV: you finally did it", "color": "#111111", "bg": "#FFFFFF", "font": "Poppins", "weight": "bold", "outline": False, "shadow": False, "anim": "slide_top", "y": 0.14}),
    ("txt_question", "Question Bar", "Headings", {"kind": "title", "text": "Did you know?", "color": "#FFFFFF", "bg": "#7B3FF2", "font": "Poppins", "weight": "bold", "outline": False, "shadow": True, "anim": "bounce_in"}),
    ("txt_number_tip", "Numbered Tip", "Headings", {"kind": "title", "text": "TIP #1", "color": "#052E16", "bg": "#B6FF3B", "font": "Bebas Neue", "weight": "bold", "outline": False, "shadow": True, "anim": "slide_left"}),
    ("txt_before_after", "Before / After", "Headings", {"kind": "title", "text": "BEFORE  →  AFTER", "color": "#FFFFFF", "bg": "#0F172A", "font": "Oswald", "weight": "bold", "outline": False, "shadow": True, "anim": "reveal"}),
    ("txt_outline_big", "Big Outline", "Basic", {"kind": "text", "text": "BIG NEWS", "color": "#FFFFFF", "bg": "", "font": "Anton", "weight": "bold", "outline": True, "shadow": False, "anim": "zoom_in"}),
    ("txt_marker", "Marker Note", "Callouts", {"kind": "text", "text": "this part matters", "color": "#FF5DA2", "bg": "", "font": "Permanent Marker", "weight": "normal", "outline": True, "shadow": True, "anim": "pop", "loop_anim": "wobble"}),
    ("txt_warning", "Warning Tag", "Callouts", {"kind": "title", "text": "⚠ DON'T DO THIS", "color": "#111111", "bg": "#FFB800", "font": "Montserrat", "weight": "bold", "outline": False, "shadow": True, "anim": "pop", "loop_anim": "shake"}),
    ("txt_price", "Price Tag", "Callouts", {"kind": "title", "text": "ONLY $9.99", "color": "#FFFFFF", "bg": "#E11D48", "font": "Bebas Neue", "weight": "bold", "outline": False, "shadow": True, "anim": "elastic_in", "loop_anim": "heartbeat"}),
    ("txt_lower_pill", "Name Pill", "Lower Thirds", {"kind": "title", "text": "Your Name  |  Creator", "color": "#FFFFFF", "bg": "#111827", "font": "Poppins", "weight": "bold", "outline": False, "shadow": True, "anim": "slide_left", "y": 0.82}),
    ("txt_lower_accent", "Accent Lower Third", "Lower Thirds", {"kind": "title", "text": "Breaking: new update", "color": "#111111", "bg": "#FFD60A", "font": "Oswald", "weight": "bold", "outline": False, "shadow": True, "anim": "slide_left", "y": 0.84}),
    ("txt_handle", "Handle Tag", "Social Media", {"kind": "title", "text": "@yourhandle", "color": "#FFFFFF", "bg": "#111111", "font": "Poppins", "weight": "bold", "outline": False, "shadow": True, "anim": "slide_bottom", "loop_anim": "float", "y": 0.88}),
    ("txt_follow_more", "Follow for More", "Social Media", {"kind": "title", "text": "FOLLOW FOR PART 2", "color": "#FFFFFF", "bg": "#FF2D55", "font": "Montserrat", "weight": "bold", "outline": False, "shadow": True, "anim": "pop", "loop_anim": "pulse", "y": 0.86}),
    ("txt_link_bio", "Link in Bio", "Social Media", {"kind": "title", "text": "LINK IN BIO ↓", "color": "#111111", "bg": "#FFFFFF", "font": "Montserrat", "weight": "bold", "outline": False, "shadow": True, "anim": "bounce_in", "loop_anim": "bounce", "y": 0.86}),
    ("txt_typewriter", "Typewriter", "Animated Text", {"kind": "text", "text": "loading the story...", "color": "#E5FFE9", "bg": "", "font": "Roboto Mono", "weight": "bold", "outline": True, "shadow": True, "anim": "reveal"}),
    ("txt_neon_glow", "Neon Glow", "Animated Text", {"kind": "text", "text": "NIGHT MODE", "color": "#FF6BD5", "bg": "", "font": "Teko", "weight": "bold", "outline": True, "shadow": True, "anim": "fade", "loop_anim": "glow"}),
    ("txt_flip_title", "Flip Title", "Animated Text", {"kind": "title", "text": "PLOT TWIST", "color": "#FFFFFF", "bg": "#EA580C", "font": "Bangers", "weight": "bold", "outline": False, "shadow": True, "anim": "flip_in", "loop_anim": "rubber_band"}),
    ("txt_cinema_quote", "Cinema Quote", "Subtitles", {"kind": "text", "text": "“Every frame tells a story.”", "color": "#F5F5F5", "bg": "", "font": "Playfair Display", "weight": "normal", "outline": False, "shadow": True, "anim": "fade", "y": 0.78}),
]


def _fmt_dur_badge(sec):
    s = max(0, int(round(float(sec or 0))))
    return f"{s // 60}:{s % 60:02d}"


def _waveform_thumb(seed_key: str, w: int, h: int, accent: str = "#3BA166", label: str = "AUDIO") -> QIcon:
    im = QImage(w * 2, h * 2, QImage.Format_RGB32)
    p = QPainter(im)
    p.setRenderHint(QPainter.Antialiasing, True)
    g = QLinearGradient(0, 0, w * 2, h * 2)
    g.setColorAt(0.0, QColor("#0f172a"))
    g.setColorAt(1.0, QColor("#13201b"))
    p.fillRect(0, 0, w * 2, h * 2, g)

    # Deterministic waveform bars
    hv = abs(hash(seed_key))
    bars = 26
    bw = (w * 2 - 24) / bars
    cy = h
    for i in range(bars):
        val = 0.22 + 0.68 * abs(math.sin((hv % 97) * 0.1 + i * 0.55))
        bh = val * (h * 1.1)
        x = 12 + i * bw
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(accent) if i % 2 == 0 else QColor("#38bdf8"))
        p.drawRoundedRect(QRectF(x, cy - bh / 2.0, max(2.0, bw * 0.62), bh), 1.5, 1.5)

    p.setPen(QColor(255, 255, 255, 155))
    f = QFont("Montserrat")
    f.setPixelSize(16)
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(10, 6, w * 2 - 20, 22), Qt.AlignLeft | Qt.AlignVCenter, label)
    p.end()
    pm = QPixmap.fromImage(im)
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


def _layer_thumb(lay: dict, w: int, h: int, t: float = 0.5) -> QIcon:
    im = QImage(w * 2, h * 2, QImage.Format_RGB32)
    p = QPainter(im)
    p.setRenderHint(QPainter.Antialiasing, True)
    g = QLinearGradient(0, 0, w * 2, h * 2)
    g.setColorAt(0.0, QColor("#111827"))
    g.setColorAt(1.0, QColor("#1e293b"))
    p.fillRect(0, 0, w * 2, h * 2, g)
    preview_lay = dict(lay)
    preview_lay["s"] = 0.0
    preview_lay["e"] = 10.0
    if preview_lay.get("kind") != "ticker":
        preview_lay["x"] = 0.5
        preview_lay["y"] = 0.5
        preview_lay["size"] = 1.65
    else:
        preview_lay["y"] = 0.5
        preview_lay["height"] = 0.34
    O.draw_layer(p, preview_lay, w * 2, h * 2, t=t)
    p.end()
    pm = QPixmap.fromImage(im)
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


class _PresetGrid(QListWidget):
    """Shared gallery grid for Audio, Sounds, Texts, and Tickers matching TransGrid/FxGrid."""
    fav_toggled = None

    def __init__(self, mime_type: str, grid_sz: str = "md"):
        super().__init__()
        self._mime = mime_type
        self._grid_sz = grid_sz if grid_sz in LIB_SIZES else "md"
        self.setViewMode(QListWidget.IconMode)
        ic, gr = LIB_SIZES[self._grid_sz]
        self.setIconSize(ic)
        self.setGridSize(gr)
        self.setSpacing(4)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setUniformItemSizes(True)
        self.setWordWrap(True)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setItemDelegate(LibraryCardDelegate(self))

    def set_grid_size(self, sz: str):
        if sz in LIB_SIZES:
            self._grid_sz = sz
            ic, gr = LIB_SIZES[sz]
            self.setIconSize(ic)
            self.setGridSize(gr)

    def mimeTypes(self):
        return [self._mime, "text/uri-list"] if self._mime == "text/uri-list" else [self._mime]

    def mimeData(self, items):
        md = QMimeData()
        if not items:
            return md
        it = items[0]
        if self._mime == "text/uri-list":
            d = it.data(Qt.UserRole) or {}
            p = d.get("path") or d.get("local")
            if p:
                md.setUrls([QUrl.fromLocalFile(p)])
        else:
            val = str(it.data(Qt.UserRole) or "")
            md.setData(self._mime, val.encode("utf-8"))
        return md


class WorkspacesMixin:
    """Shared Audio, Sounds, Texts, Tickers workspaces + right-side Layer Details Panel."""

    def _ws_save_settings(self):
        try:
            from . import ui as _UI
            _UI.save_settings(self.settings)
        except Exception:
            pass

    # ------------------------------------------------------------------ 1. AUDIO SECTION
    def _audio_page(self):
        cats = [
            ("all", "♫  All Audio"),
            ("music", "🎵  Music"),
            ("bgm", "🎧  Background Music"),
            ("voice", "🎙  Voiceovers"),
            ("imported", "📂  Imported Audio"),
            ("favorites", "★  Favorites"),
            ("recent", "◔  Recent"),
        ]
        chips = [("all", "All"), ("music", "Music"), ("bgm", "BGM"), ("voice", "Voiceovers"), ("imported", "Imported")]
        ws = LibraryWorkspace(
            "♫  Audio",
            "Browse music, voiceovers and imported audio. Hover or click to preview, drag to timeline.",
            cats, chips, search_ph="Search audio...", grid_sz=self.settings.get("audio_grid_sz", "md"),
        )
        imp_btn = QPushButton("＋ Import Audio")
        imp_btn.setObjectName("accent")
        imp_btn.clicked.connect(self._audio_import_dialog)
        ws.add_action(imp_btn)

        self.audio_grid = _PresetGrid("text/uri-list", self.settings.get("audio_grid_sz", "md"))
        self.audio_grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.audio_grid.customContextMenuRequested.connect(self._audio_card_menu)
        self.audio_grid.itemClicked.connect(self._audio_preview_item)
        self.audio_grid.itemDoubleClicked.connect(self._audio_add_item)
        ws.set_gallery(self.audio_grid)

        # Compact bottom audio cleanup tools (existing Silence / Filler / Clean Voice preserved)
        tools = QFrame()
        tools.setObjectName("card_tools_1")
        tools.setStyleSheet("QFrame#card_tools_1{background:#15191c;border:1px solid #262e2a;border-radius:8px;padding:6px;}")
        tl = QVBoxLayout(tools)
        tl.setContentsMargins(8, 6, 8, 6)
        tl.setSpacing(6)

        self.sil_len = QDoubleSpinBox()
        self.sil_len.setRange(0.2, 3.0)
        self.sil_len.setSingleStep(0.1)
        self.sil_len.setValue(self.settings.get("sil_len", 0.5))
        self.sil_len.setSuffix(" s")
        self.sil_db = QSpinBox()
        self.sil_db.setRange(-60, -15)
        self.sil_db.setValue(self.settings.get("sil_db", -35))
        self.sil_db.setSuffix(" dB")

        b_add = QPushButton("＋ Add to Timeline")
        b_add.setObjectName("accent")
        b_add.clicked.connect(lambda: self._audio_add_item(self.audio_grid.currentItem()))
        b_sil = QPushButton("✂ " + tr("remove_silence"))
        b_sil.clicked.connect(self.remove_silences)
        b_fil = QPushButton("🗣 " + tr("remove_fillers"))
        b_fil.clicked.connect(self.remove_fillers)
        b_cs = QPushButton("✨ " + tr("clean_selected"))
        b_cs.clicked.connect(self.clean_voice)
        b_ca = QPushButton("✨ " + tr("clean_all"))
        b_ca.clicked.connect(lambda: self.clean_voice(all_clips=True))
        # wrapping rows: buttons move to the next line instead of being clipped in a narrow panel
        tl.addWidget(flow_row(b_add, b_sil, b_fil))
        tl.addWidget(flow_row(hgroup(tr("silence_min"), self.sil_len), hgroup(tr("silence_level"), self.sil_db), b_cs, b_ca))

        self.audio_log = QLabel("")
        self.audio_log.setObjectName("hint")
        self.audio_log.setWordWrap(True)
        tl.addWidget(self.audio_log)
        ws.add_footer(tools)

        self._audio_cat = "all"
        self.audio_prev = QMediaPlayer(self)
        self.audio_prev_out = QAudioOutput(self)
        self.audio_prev.setAudioOutput(self.audio_prev_out)

        self._audio_sort = "most_used"
        ws.category_changed.connect(lambda c: (setattr(self, "_audio_cat", c), self._audio_populate()))
        ws.search_changed.connect(lambda _q: self._audio_populate())
        ws.fav_only_changed.connect(lambda _f: self._audio_populate())
        ws.sort_changed.connect(lambda s: (setattr(self, "_audio_sort", s), self._audio_populate()))
        ws.reset_usage_requested.connect(lambda: self._ws_reset_usage("audio", "Audio", self._audio_populate))
        ws.grid_size_changed.connect(lambda sz: (
            self.settings.__setitem__("audio_grid_sz", sz),
            self._ws_save_settings(),
            self.audio_grid.set_grid_size(sz),
            self._audio_populate(),
        ))
        self.audio_ws = ws
        ws.sidebar.setCurrentRow(0)
        self._audio_populate()
        return ws

    def _audio_catalog(self):
        items = []
        seen = set()
        bin_paths = []
        b = getattr(self, "bin", None)
        if b is not None and hasattr(b, "count"):
            for i in range(b.count()):
                p = b.item(i).data(Qt.UserRole)
                if isinstance(p, str):
                    bin_paths.append(p)
        for p in list(self.settings.get("audio_library") or []) + bin_paths:
            if not p or not os.path.isfile(p) or p in seen:
                continue
            ext = os.path.splitext(p)[1].lower()
            if ext not in (".wav", ".mp3", ".aac", ".flac", ".ogg", ".m4a", ".opus", ".wma"):
                continue
            seen.add(p)
            low = os.path.basename(p).lower()
            cat = "voice" if ("voice" in low or "tts" in low) else ("bgm" if "bgm" in low else ("music" if "music" in low else "imported"))
            dur = 0.0
            try:
                dur = float(M.probe(p).get("duration") or 0.0)
            except Exception:
                pass
            items.append({"id": p, "name": os.path.splitext(os.path.basename(p))[0], "path": p, "cat": cat, "dur": dur})
        return items

    def _audio_populate(self):
        if not hasattr(self, "audio_grid"):
            return
        q = self.audio_ws.search_in.text().strip().lower()
        cat = getattr(self, "_audio_cat", "all")
        favs = set(self.settings.get("audio_favs") or [])
        fav_only = self.audio_ws.fav_btn.isChecked()
        rec = list(self.settings.get("audio_recent") or [])
        ic_sz = LIB_SIZES[self.audio_grid._grid_sz][0]
        self.audio_grid.clear()
        catalog = {it["path"]: it for it in self._audio_catalog()}
        ordered = [catalog[p] for p in rec if p in catalog] if cat == "recent" else list(catalog.values())
        if cat != "recent":
            ordered = USAGE.sort_items("audio", ordered, lambda d: d["path"], lambda d: d["name"],
                                       getattr(self, "_audio_sort", "most_used"), favs)
        for d in ordered:
            if cat == "favorites" and d["path"] not in favs:
                continue
            if cat not in ("all", "favorites", "recent") and d["cat"] != cat:
                continue
            if fav_only and d["path"] not in favs:
                continue
            if q and q not in d["name"].lower():
                continue
            it = QListWidgetItem(_waveform_thumb(d["path"], ic_sz.width(), ic_sz.height(), label=d["cat"].upper()), d["name"])
            it.setData(Qt.UserRole, d)
            it.setData(Qt.UserRole + 2, d["path"] in favs)
            it.setData(Qt.UserRole + 3, _fmt_dur_badge(d["dur"]) if d["dur"] > 0 else "")
            it.setToolTip(f"{d['name']} · {_fmt_dur_badge(d['dur'])}")
            self.audio_grid.addItem(it)

    def _audio_import_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("add_music"), self.settings.get("last_dir", ""),
            "Audio (*.mp3 *.wav *.aac *.m4a *.flac *.ogg *.opus);;All (*.*)",
        )
        if not paths:
            return
        lib = list(self.settings.get("audio_library") or [])
        for p in paths:
            if os.path.isfile(p) and p not in lib:
                lib.insert(0, p)
        self.settings["audio_library"] = lib[:80]
        self._ws_save_settings()
        self._audio_populate()
        if paths:
            self.add_media([paths[0]], "a", self.cur_t())

    def _audio_preview_item(self, it):
        if not it:
            return
        d = it.data(Qt.UserRole) or {}
        p = d.get("path")
        if p and os.path.isfile(p):
            self.audio_prev.stop()
            self.audio_prev.setSource(QUrl.fromLocalFile(p))
            self.audio_prev.play()
            self.audio_ws.hover_lbl.setText(f"▶ Playing preview: {d.get('name', '')}")

    def _audio_add_item(self, it):
        if not it:
            return
        d = it.data(Qt.UserRole) or {}
        p = d.get("path")
        if p and os.path.isfile(p):
            rec = [x for x in (self.settings.get("audio_recent") or []) if x != p]
            rec.insert(0, p)
            self.settings["audio_recent"] = rec[:20]
            self._ws_save_settings()
            USAGE.record("audio", p)
            self.add_media([p], "a", self.cur_t())
            self._audio_populate()

    def _audio_card_menu(self, pos):
        it = self.audio_grid.itemAt(pos)
        if not it:
            return
        d = it.data(Qt.UserRole) or {}
        p = d.get("path")
        favs = list(self.settings.get("audio_favs") or [])
        m = QMenu(self)
        a_add = m.addAction("▶  Add to Timeline")
        a_fav = m.addAction("☆  Remove from Favorites" if p in favs else "★  Add to Favorites")
        act = m.exec(self.audio_grid.viewport().mapToGlobal(pos))
        if act == a_add:
            self._audio_add_item(it)
        elif act == a_fav:
            if p in favs:
                favs.remove(p)
            else:
                favs.append(p)
            self.settings["audio_favs"] = favs
            self._ws_save_settings()
            self._audio_populate()

    # ------------------------------------------------------------------ 2. SOUNDS SECTION
    def _sfx_page(self):
        cats = [
            ("all", "♪  All Sounds"),
            ("whoosh", "💨  Whoosh"),
            ("impact", "💥  Impact"),
            ("click", "🖱  Clicks"),
            ("pop", "🫧  Pop"),
            ("riser", "⧓  Transitions"),
            ("ambient", "🌊  Ambient"),
            ("cinematic", "🎬  Cinematic"),
            ("nature", "🌿  Nature"),
            ("ui", "🔔  UI Sounds"),
            ("favorites", "★  Favorites"),
            ("recent", "◔  Recent"),
        ]
        chips = [("all", "All"), ("whoosh", "Whoosh"), ("impact", "Impact"), ("click", "Clicks"), ("pop", "Pop"), ("riser", "Transitions")]
        ws = LibraryWorkspace(
            "♪  Sounds",
            "Built-in & imported sound effects. Click to preview, drag or double-click to add.",
            cats, chips, search_ph="Search sounds...", grid_sz=self.settings.get("sfx_grid_sz", "md"),
        )
        imp_btn = QPushButton("＋ Import Sound")
        imp_btn.clicked.connect(self._sfx_import_dialog)
        ws.add_action(imp_btn)

        vol_sl = QSlider(Qt.Horizontal)
        vol_sl.setRange(0, 100)
        vol_sl.setValue(int(self.settings.get("sfx_prev_vol", 80)))
        vol_sl.setFixedWidth(72)
        vol_sl.setToolTip("Preview Volume")
        ws.add_tool(hgroup("🔊", vol_sl))

        self.sx_list = _PresetGrid("text/uri-list", self.settings.get("sfx_grid_sz", "md"))
        self.sx_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sx_list.customContextMenuRequested.connect(self._sfx_card_menu)
        ws.set_gallery(self.sx_list)

        # Compact bottom Auto SFX + Freesound drawer preserving existing functionality
        bot = QFrame()
        bot.setObjectName("card_bot_2")
        bot.setStyleSheet("QFrame#card_bot_2{background:#15191c;border:1px solid #262e2a;border-radius:8px;padding:6px;}")
        bv = QVBoxLayout(bot)
        bv.setContentsMargins(8, 6, 8, 6)
        bv.setSpacing(6)

        self.sx_cuts = QCheckBox(tr("sfx_on_cuts"))
        self.sx_zooms = QCheckBox(tr("sfx_on_zooms"))
        self.sx_words = QCheckBox(tr("sfx_on_words"))
        for cb in (self.sx_cuts, self.sx_zooms, self.sx_words):
            cb.setChecked(True)
        self.sx_vol = QComboBox()
        for k in ("low", "normal", "high"):
            self.sx_vol.addItem(tr("sfx_vol_" + k), k)
        self.sx_vol.setCurrentIndex(1)

        b_add = QPushButton("＋ " + tr("add_to_timeline"))
        b_add.setObjectName("accent")
        b_add.clicked.connect(lambda: self._sfx_add_item(self.sx_list.currentItem()))
        b_auto = QPushButton("✨ " + tr("sfx_auto_add"))
        b_auto.clicked.connect(self.auto_sfx)
        b_clr = QPushButton(tr("sfx_auto_clear"))
        b_clr.clicked.connect(self.clear_auto_sfx)

        # Keep Freesound controls intact in compact row
        self.fs_keybox = QFrame()
        self.fs_key = QLineEdit()
        self.fs_key.setPlaceholderText(tr("api_key"))
        self.fs_key.setEchoMode(QLineEdit.Password)
        sv = QPushButton(tr("save"))
        sv.clicked.connect(self._fs_save_key)
        kl = QHBoxLayout(self.fs_keybox)
        kl.setContentsMargins(0, 0, 0, 0)
        kl.addWidget(self.fs_key)
        kl.addWidget(sv)
        self.fs_keybox.setVisible(not (self.settings.get("stock_keys") or {}).get("freesound"))

        self.fs_q = QLineEdit()
        self.fs_q.setPlaceholderText("🔍 " + tr("sfx_search"))
        self.fs_q.returnPressed.connect(lambda: self.fs_search(1))
        go = QPushButton(tr("search_btn"))
        go.clicked.connect(lambda: self.fs_search(1))
        self.fs_list = _PresetGrid("text/uri-list", "sm")
        self.fs_list.setMaximumHeight(90)
        self.fs_list.hide()
        self.fs_more = QPushButton(tr("load_more"))
        self.fs_more.hide()
        self.fs_more.clicked.connect(lambda: self.fs_search(self._fs_page + 1))
        self.fs_info = QLabel("")
        self.fs_info.setObjectName("hint")

        bv.addWidget(flow_row(b_add, b_auto, b_clr))
        bv.addWidget(flow_row(self.sx_cuts, self.sx_zooms, self.sx_words, hgroup("Volume", self.sx_vol)))
        bv.addWidget(self.fs_keybox)
        bv.addLayout(h_row(self.fs_q, go))
        bv.addWidget(self.fs_list)
        bv.addWidget(self.fs_more)
        bv.addWidget(self.fs_info)
        ws.add_footer(bot)

        self._fs_page = 1
        self._sfx_cat = "all"
        self.sfx_prev = QMediaPlayer(self)
        self.sfx_prev_out = QAudioOutput(self)
        self.sfx_prev_out.setVolume(vol_sl.value() / 100.0)
        self.sfx_prev.setAudioOutput(self.sfx_prev_out)
        vol_sl.valueChanged.connect(lambda x: (
            self.sfx_prev_out.setVolume(x / 100.0),
            self.settings.__setitem__("sfx_prev_vol", x),
            self._ws_save_settings(),
        ))

        for lst in (self.sx_list, self.fs_list):
            lst.itemClicked.connect(self._sfx_preview)
            lst.itemDoubleClicked.connect(self._sfx_add_with_recent)

        self._sfx_sort = "most_used"
        ws.category_changed.connect(lambda c: (setattr(self, "_sfx_cat", c), self._sfx_fill()))
        ws.search_changed.connect(lambda _q: self._sfx_fill())
        ws.fav_only_changed.connect(lambda _f: self._sfx_fill())
        ws.sort_changed.connect(lambda s: (setattr(self, "_sfx_sort", s), self._sfx_fill()))
        ws.reset_usage_requested.connect(lambda: self._ws_reset_usage("sfx", "Sounds", self._sfx_fill))
        ws.grid_size_changed.connect(lambda sz: (
            self.settings.__setitem__("sfx_grid_sz", sz),
            self._ws_save_settings(),
            self.sx_list.set_grid_size(sz),
            self._sfx_fill(),
        ))
        self.sfx_ws = ws
        ws.sidebar.setCurrentRow(0)
        self._sfx_fill()
        return ws

    def _sfx_import_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Import Sound", self.settings.get("last_dir", ""),
            "Audio (*.wav *.mp3 *.aac *.ogg *.m4a);;All (*.*)",
        )
        if not paths:
            return
        imp = list(self.settings.get("sfx_imported") or [])
        for p in paths:
            if os.path.isfile(p) and p not in imp:
                imp.insert(0, p)
        self.settings["sfx_imported"] = imp[:60]
        self._ws_save_settings()
        self._sfx_fill()

    def _sfx_add_with_recent(self, it):
        if it:
            d = it.data(Qt.UserRole) or {}
            sid = d.get("id") or d.get("path")
            if sid:
                rec = [x for x in (self.settings.get("sfx_recent") or []) if x != sid]
                rec.insert(0, sid)
                self.settings["sfx_recent"] = rec[:20]
                self._ws_save_settings()
                USAGE.record("sfx", sid)
        self._sfx_add_item(it)
        self._sfx_fill()

    def _sfx_fill(self, *_):
        if not hasattr(self, "sx_list"):
            return
        cat = getattr(self, "_sfx_cat", "all")
        q = self.sfx_ws.search_in.text().strip().lower() if hasattr(self, "sfx_ws") else ""
        favs = set(self.settings.get("sfx_favs") or [])
        fav_only = bool(hasattr(self, "sfx_ws") and self.sfx_ws.fav_btn.isChecked())
        rec = list(self.settings.get("sfx_recent") or [])
        ic_sz = LIB_SIZES[self.sx_list._grid_sz][0]

        all_sfx = list(sfx.builtin())
        for p in (self.settings.get("sfx_imported") or []):
            if os.path.isfile(p):
                all_sfx.append({"id": p, "name": os.path.splitext(os.path.basename(p))[0], "cat": "ui", "path": p, "dur": 1.0})

        by_id = {s_.get("id") or s_.get("path"): s_ for s_ in all_sfx}
        ordered = [by_id[k] for k in rec if k in by_id] if cat == "recent" else all_sfx
        if cat != "recent":
            ordered = USAGE.sort_items("sfx", ordered, lambda s_: s_.get("id") or s_.get("path"), lambda s_: s_["name"],
                                       getattr(self, "_sfx_sort", "most_used"), favs)

        self.sx_list.clear()
        for s_ in ordered:
            sid = s_.get("id") or s_.get("path")
            sc = (s_.get("cat") or "").lower()
            if cat == "favorites" and sid not in favs:
                continue
            if cat not in ("all", "favorites", "recent") and cat not in sc and sc != cat:
                continue
            if fav_only and sid not in favs:
                continue
            if q and q not in s_["name"].lower() and q not in sc:
                continue
            it = QListWidgetItem(_waveform_thumb(sid, ic_sz.width(), ic_sz.height(), accent="#38bdf8", label=sc.upper() or "SFX"), s_["name"])
            it.setData(Qt.UserRole, s_)
            it.setData(Qt.UserRole + 2, sid in favs)
            it.setData(Qt.UserRole + 3, _fmt_dur_badge(s_.get("dur") or 0.5))
            it.setToolTip(f"{s_['name']} ({sc}) — Click to preview, double-click or drag to add")
            self.sx_list.addItem(it)

    def _sfx_card_menu(self, pos):
        it = self.sx_list.itemAt(pos)
        if not it:
            return
        d = it.data(Qt.UserRole) or {}
        sid = d.get("id") or d.get("path")
        favs = list(self.settings.get("sfx_favs") or [])
        m = QMenu(self)
        a_add = m.addAction("▶  Add to Timeline")
        a_fav = m.addAction("☆  Remove from Favorites" if sid in favs else "★  Add to Favorites")
        act = m.exec(self.sx_list.viewport().mapToGlobal(pos))
        if act == a_add:
            self._sfx_add_with_recent(it)
        elif act == a_fav:
            if sid in favs:
                favs.remove(sid)
            else:
                favs.append(sid)
            self.settings["sfx_favs"] = favs
            self._ws_save_settings()
            self._sfx_fill()

    # ------------------------------------------------------------------ 3. TEXTS SECTION
    def _text_page(self):
        cats = [
            ("all", "T  All Texts"),
            ("Basic", "◻  Basic"),
            ("Titles", "𝐓  Titles"),
            ("Headings", "H  Headings"),
            ("Subtitles", "CC  Subtitles"),
            ("Lower Thirds", "▬  Lower Thirds"),
            ("Callouts", "💬  Callouts"),
            ("Social Media", "★  Social Media"),
            ("Animated Text", "✦  Animated Text"),
            ("favorites", "★  Favorites"),
            ("recent", "◔  Recent"),
        ]
        chips = [("all", "All"), ("Basic", "Basic"), ("Titles", "Titles"), ("Lower Thirds", "Lower 3rd"), ("Animated Text", "Animated")]
        ws = LibraryWorkspace(
            "T  Texts",
            "Styled text presets with live previews. Hover to animate, click or drag to timeline.",
            cats, chips, search_ph="Search texts...", grid_sz=self.settings.get("text_grid_sz", "md"),
        )
        add_btn = QPushButton("＋ " + tr("add_text"))
        add_btn.setObjectName("accent")
        add_btn.clicked.connect(lambda: self.add_layer("text", text="Your Text Here"))
        ws.add_action(add_btn)

        self.text_grid = _PresetGrid("application/x-mrcaptions-text", self.settings.get("text_grid_sz", "md"))
        self.text_grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.text_grid.customContextMenuRequested.connect(self._text_card_menu)
        self.text_grid.itemClicked.connect(lambda it: self._apply_text_preset(it.data(Qt.UserRole)))
        self.text_grid.itemEntered.connect(self._text_hover_enter)
        ws.set_gallery(self.text_grid)

        # Hover timer for animated text presets
        self._txt_hot = None
        self._txt_k = 0
        self._txt_timer = QTimer(self)
        self._txt_timer.setInterval(55)
        self._txt_timer.timeout.connect(self._text_hover_step)

        # Compact Chapters + Progress Bar tools kept intact cleanly
        bot = QFrame()
        bot.setObjectName("card_bot_3")
        bot.setStyleSheet("QFrame#card_bot_3{background:#15191c;border:1px solid #262e2a;border-radius:8px;padding:6px;}")
        bv = QVBoxLayout(bot)
        bv.setContentsMargins(8, 6, 8, 6)
        bv.setSpacing(6)
        self.ch_list = QListWidget()
        self.ch_list.setMaximumHeight(68)
        b_ch1 = QPushButton("＋ " + tr("chapter_here"))
        b_ch1.clicked.connect(self.add_chapter)
        b_ch2 = QPushButton("🗑")
        b_ch2.setFixedWidth(34)
        b_ch2.clicked.connect(self.del_chapter)
        b_ch3 = QPushButton("📋 " + tr("copy_chapters"))
        b_ch3.clicked.connect(self.copy_chapters)

        self.pb_on = QCheckBox(tr("progress_on"))
        self.pb_on.toggled.connect(lambda on: self._pb_set("on", on))
        self.pb_top = QCheckBox(tr("progress_top"))
        self.pb_top.toggled.connect(lambda on: self._pb_set("top", on))
        self.pb_col = QPushButton(tr("color"))
        self.pb_col.clicked.connect(self._pb_color)

        bv.addWidget(self.ch_list)
        bv.addLayout(h_row(b_ch1, b_ch2, b_ch3))
        bv.addLayout(h_row(self.pb_on, self.pb_top, self.pb_col))
        ws.add_footer(bot)

        self._text_cat = "all"
        self._text_sort = "most_used"
        ws.category_changed.connect(lambda c: (setattr(self, "_text_cat", c), self._text_populate()))
        ws.search_changed.connect(lambda _q: self._text_populate())
        ws.fav_only_changed.connect(lambda _f: self._text_populate())
        ws.sort_changed.connect(lambda s: (setattr(self, "_text_sort", s), self._text_populate()))
        ws.reset_usage_requested.connect(lambda: self._ws_reset_usage("text", "Texts", self._text_populate))
        ws.grid_size_changed.connect(lambda sz: (
            self.settings.__setitem__("text_grid_sz", sz),
            self._ws_save_settings(),
            self.text_grid.set_grid_size(sz),
            self._text_populate(),
        ))
        self.text_ws = ws
        ws.sidebar.setCurrentRow(0)
        self._text_populate()
        return ws

    def _text_populate(self):
        if not hasattr(self, "text_grid"):
            return
        self._text_hover_stop()
        cat = getattr(self, "_text_cat", "all")
        q = self.text_ws.search_in.text().strip().lower()
        favs = set(self.settings.get("text_favs") or [])
        fav_only = self.text_ws.fav_btn.isChecked()
        rec = list(self.settings.get("text_recent") or [])
        by_id = {p[0]: p for p in TEXT_PRESETS}
        ordered = [by_id[k] for k in rec if k in by_id] if cat == "recent" else TEXT_PRESETS
        if cat != "recent":
            ordered = USAGE.sort_items("text", ordered, lambda p: p[0], lambda p: p[1],
                                       getattr(self, "_text_sort", "most_used"), favs)
        ic_sz = LIB_SIZES[self.text_grid._grid_sz][0]
        self.text_grid.clear()
        for pid, nm, pcat, kw in ordered:
            if cat == "favorites" and pid not in favs:
                continue
            if cat not in ("all", "favorites", "recent") and pcat != cat:
                continue
            if fav_only and pid not in favs:
                continue
            if q and q not in nm.lower() and q not in pcat.lower():
                continue
            kw2 = dict(kw)
            k_ = kw2.pop("kind", "text")
            lay = O.new_layer(k_, 0.0, 4.0, **kw2)
            it = QListWidgetItem(_layer_thumb(lay, ic_sz.width(), ic_sz.height(), t=0.5), nm)
            it.setData(Qt.UserRole, pid)
            it.setData(Qt.UserRole + 2, pid in favs)
            it.setToolTip(f"{nm} ({pcat}) — Hover to preview, click to add")
            self.text_grid.addItem(it)

    def _text_hover_enter(self, it):
        if it is self._txt_hot:
            return
        self._text_hover_stop()
        self._txt_hot, self._txt_k = it, 0
        self._txt_timer.start()

    def _text_hover_stop(self):
        self._txt_timer.stop()
        if self._txt_hot is not None:
            try:
                pid = self._txt_hot.data(Qt.UserRole)
                p = next((x for x in TEXT_PRESETS if x[0] == pid), None)
                if p:
                    ic_sz = LIB_SIZES[self.text_grid._grid_sz][0]
                    kw2 = dict(p[3])
                    k_ = kw2.pop("kind", "text")
                    lay = O.new_layer(k_, 0.0, 4.0, **kw2)
                    self._txt_hot.setIcon(_layer_thumb(lay, ic_sz.width(), ic_sz.height(), t=0.5))
            except RuntimeError:
                pass
        self._txt_hot = None

    def _text_hover_step(self):
        if self._txt_hot is None or not self.text_grid.isVisible():
            self._text_hover_stop()
            return
        pid = self._txt_hot.data(Qt.UserRole)
        p = next((x for x in TEXT_PRESETS if x[0] == pid), None)
        if not p:
            self._text_hover_stop()
            return
        self._txt_k = (self._txt_k + 1) % 24
        t = (self._txt_k / 24.0) * 1.2
        ic_sz = LIB_SIZES[self.text_grid._grid_sz][0]
        kw2 = dict(p[3])
        k_ = kw2.pop("kind", "text")
        lay = O.new_layer(k_, 0.0, 4.0, **kw2)
        self._txt_hot.setIcon(_layer_thumb(lay, ic_sz.width(), ic_sz.height(), t=t))

    def _apply_text_preset(self, pid: str):
        p = next((x for x in TEXT_PRESETS if x[0] == pid), None)
        if not p:
            return
        kw = dict(p[3])
        kind = kw.pop("kind", "text")
        rec = [x for x in (self.settings.get("text_recent") or []) if x != pid]
        rec.insert(0, pid)
        self.settings["text_recent"] = rec[:20]
        self._ws_save_settings()
        USAGE.record("text", pid)
        self.add_layer(kind, **kw)
        self._text_populate()

    def _text_card_menu(self, pos):
        it = self.text_grid.itemAt(pos)
        if not it:
            return
        pid = it.data(Qt.UserRole)
        favs = list(self.settings.get("text_favs") or [])
        m = QMenu(self)
        a_add = m.addAction("▶  Add Text to Timeline")
        a_fav = m.addAction("☆  Remove from Favorites" if pid in favs else "★  Add to Favorites")
        act = m.exec(self.text_grid.viewport().mapToGlobal(pos))
        if act == a_add:
            self._apply_text_preset(pid)
        elif act == a_fav:
            if pid in favs:
                favs.remove(pid)
            else:
                favs.append(pid)
            self.settings["text_favs"] = favs
            self._ws_save_settings()
            self._text_populate()

    # ------------------------------------------------------------------ 4. YOUTUBE STICKERS SECTION
    @staticmethod
    def _sticker_thumb(sid: str, w: int, h: int, t: float = 0.0, custom_path: str = "") -> QIcon:
        pm = QPixmap(w, h)
        pm.fill(QColor("#14171a"))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        # Subtle transparency checkerboard behind sticker
        sq = 10
        c1, c2 = QColor("#181c20"), QColor("#1e2328")
        for yy in range(0, h, sq):
            for xx in range(0, w, sq):
                p.fillRect(xx, yy, sq, sq, c1 if ((xx // sq + yy // sq) % 2 == 0) else c2)
        pad_x = max(8.0, w * 0.1)
        pad_y = max(6.0, h * 0.1)
        STK.draw_sticker(p, sid, QRectF(pad_x, pad_y, w - pad_x * 2, h - pad_y * 2), t=t, custom_path=custom_path)
        p.end()
        return QIcon(pm)

    def _stickers_page(self):
        cats = [
            ("all", "☆  All Stickers"),
            ("engagement", "👍  YT Engagement"),
            ("yt_icons", "▶  YT Icons"),
            ("social", "🌐  Social Media"),
            ("logos", "◉  Social Logos"),
            ("icons", "♥  Creator Icons"),
            ("graphics", "➤  Creator Graphics"),
            ("styles", "🎬  Content Styles"),
            ("animated", "✦  Animated"),
            ("imported", "📥  Imported"),
            ("favorites", "★  Favorites"),
            ("recent", "◔  Recent"),
        ]
        chips = [
            ("all", "All"),
            ("static", "Static"),
            ("animated", "Animated"),
            ("transparent", "Transparent"),
            ("imported", "Imported"),
            ("favorites", "Favorites"),
        ]
        ws = LibraryWorkspace(
            "☆  Stickers",
            "YouTube creator stickers, engagement buttons & animated graphics. Hover to preview, click or drag to timeline.",
            cats, None, search_ph="Search stickers...", grid_sz=self.settings.get("sticker_grid_sz", "md"),
        )
        # Format is a genuinely independent filter (static / animated / transparent), so it stays,
        # as one compact combo. "Imported" and "Favorites" chips were removed: they duplicated the
        # sidebar categories and the header's Favorites toggle.
        self.stk_format_box = QComboBox()
        for cid, cname in (("all", "All formats"), ("static", "Static"), ("animated", "Animated"), ("transparent", "Transparent")):
            self.stk_format_box.addItem(cname, cid)
        self.stk_format_box.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.stk_format_box.setToolTip("Sticker format")
        self.stk_format_box.currentIndexChanged.connect(lambda _i: self._sticker_set_chip(self.stk_format_box.currentData() or "all"))
        ws.add_tool(self.stk_format_box)
        imp_btn = QPushButton("＋ Import Sticker")
        imp_btn.setObjectName("accent")
        imp_btn.clicked.connect(self._sticker_import_dialog)
        ws.add_action(imp_btn)

        self.sticker_grid = _PresetGrid("application/x-mrcaptions-sticker", self.settings.get("sticker_grid_sz", "md"))
        self.sticker_grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sticker_grid.customContextMenuRequested.connect(self._sticker_card_menu)
        self.sticker_grid.itemClicked.connect(lambda it: self._apply_sticker(it.data(Qt.UserRole)))
        self.sticker_grid.itemEntered.connect(self._sticker_hover_enter)
        ws.set_gallery(self.sticker_grid)

        self._stk_hot = None
        self._stk_k = 0
        self._stk_timer = QTimer(self)
        self._stk_timer.setInterval(50)
        self._stk_timer.timeout.connect(self._sticker_hover_step)

        self._stk_cat = "all"
        self._stk_chip = "all"
        self._stk_sort = "most_used"
        ws.category_changed.connect(lambda c: (setattr(self, "_stk_cat", c), self._stickers_populate()))
        ws.search_changed.connect(lambda _q: self._stickers_populate())
        ws.fav_only_changed.connect(lambda _f: self._stickers_populate())
        ws.sort_changed.connect(lambda s: (setattr(self, "_stk_sort", s), self._stickers_populate()))
        ws.reset_usage_requested.connect(lambda: self._ws_reset_usage("sticker", "Stickers", self._stickers_populate))
        ws.grid_size_changed.connect(lambda sz: (
            self.settings.__setitem__("sticker_grid_sz", sz),
            self._ws_save_settings(),
            self.sticker_grid.set_grid_size(sz),
            self._stickers_populate(),
        ))
        self.sticker_ws = ws
        ws.sidebar.setCurrentRow(0)
        self._stickers_populate()
        return ws

    def _sticker_set_chip(self, cid: str):
        self._stk_chip = cid
        box = getattr(self, "stk_format_box", None)
        if box is not None:
            i = box.findData(cid)
            if i >= 0 and i != box.currentIndex():
                box.blockSignals(True)
                box.setCurrentIndex(i)
                box.blockSignals(False)
        self._stickers_populate()

    def _stickers_populate(self):
        if not hasattr(self, "sticker_grid"):
            return
        self._sticker_hover_stop()
        cat = getattr(self, "_stk_cat", "all")
        chip = getattr(self, "_stk_chip", "all")
        q = self.sticker_ws.search_in.text().strip().lower()
        favs = set(self.settings.get("sticker_favs") or [])
        fav_only = self.sticker_ws.fav_btn.isChecked()
        rec = list(self.settings.get("sticker_recent") or [])
        imported = [p for p in (self.settings.get("sticker_imported") or []) if isinstance(p, str) and os.path.isfile(p)]

        entries = []
        for sid, nm, scat, is_anim, lbl, *_rest in STK.CATALOG:
            entries.append((sid, nm, scat, is_anim, "", True))
        for path in imported:
            nm = os.path.splitext(os.path.basename(path))[0]
            ext = os.path.splitext(path)[1].lower()
            entries.append((f"custom::{path}", nm, "imported", STK.is_animated_file(path), path, ext in (".png", ".svg", ".gif", ".webp")))

        if cat == "recent":
            by_key = {e[0]: e for e in entries}
            entries = [by_key[k] for k in rec if k in by_key]
        else:
            entries = USAGE.sort_items("sticker", entries, lambda e: e[0], lambda e: e[1],
                                       getattr(self, "_stk_sort", "most_used"), favs)

        ic_sz = LIB_SIZES[self.sticker_grid._grid_sz][0]
        self.sticker_grid.clear()
        for key, nm, scat, is_anim, cpath, is_transp in entries:
            if cat == "favorites" and key not in favs:
                continue
            if cat == "imported" and not cpath:
                continue
            if cat not in ("all", "favorites", "recent", "imported") and scat != cat:
                continue
            if chip == "static" and is_anim:
                continue
            if chip == "animated" and not is_anim:
                continue
            if chip == "transparent" and not is_transp:
                continue
            if chip == "imported" and not cpath:
                continue
            if chip == "favorites" and key not in favs:
                continue
            if fav_only and key not in favs:
                continue
            if q and q not in nm.lower() and q not in scat.lower():
                continue

            sid = "" if cpath else key
            it = QListWidgetItem(self._sticker_thumb(sid, ic_sz.width(), ic_sz.height(), t=0.0, custom_path=cpath), nm)
            it.setData(Qt.UserRole, key)
            it.setData(Qt.UserRole + 2, key in favs)
            if is_anim:
                it.setData(Qt.UserRole + 3, "ANIMATED")
            elif cpath:
                it.setData(Qt.UserRole + 3, "CUSTOM")
            it.setToolTip(f"{nm} ({scat}) — Hover to preview, click or drag to timeline")
            self.sticker_grid.addItem(it)

    def _sticker_import_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Import Stickers", "",
            "Stickers (*.png *.svg *.gif *.webp *.jpg *.jpeg);;All Files (*.*)",
        )
        if not files:
            return
        cur = list(self.settings.get("sticker_imported") or [])
        added = 0
        for f in files:
            nf = os.path.normpath(f)
            if os.path.isfile(nf) and nf not in cur:
                cur.append(nf)
                added += 1
        if added:
            self.settings["sticker_imported"] = cur
            self._ws_save_settings()
            self._stickers_populate()

    def _sticker_hover_enter(self, it):
        if it is self._stk_hot:
            return
        self._sticker_hover_stop()
        self._stk_hot, self._stk_k = it, 0
        self._stk_timer.start()

    def _sticker_hover_stop(self):
        self._stk_timer.stop()
        if self._stk_hot is not None:
            try:
                key = self._stk_hot.data(Qt.UserRole) or ""
                cpath = key[8:] if key.startswith("custom::") else ""
                sid = "" if cpath else key
                ic_sz = LIB_SIZES[self.sticker_grid._grid_sz][0]
                self._stk_hot.setIcon(self._sticker_thumb(sid, ic_sz.width(), ic_sz.height(), t=0.0, custom_path=cpath))
            except RuntimeError:
                pass
        self._stk_hot = None

    def _sticker_hover_step(self):
        if self._stk_hot is None or not self.sticker_grid.isVisible() or not self.sticker_grid.underMouse():
            self._sticker_hover_stop()
            return
        key = self._stk_hot.data(Qt.UserRole) or ""
        cpath = key[8:] if key.startswith("custom::") else ""
        sid = "" if cpath else key
        self._stk_k += 1
        t = self._stk_k * 0.08
        ic_sz = LIB_SIZES[self.sticker_grid._grid_sz][0]
        self._stk_hot.setIcon(self._sticker_thumb(sid, ic_sz.width(), ic_sz.height(), t=t, custom_path=cpath))

    def _apply_sticker(self, key: str):
        if not key:
            return
        rec = [x for x in (self.settings.get("sticker_recent") or []) if x != key]
        rec.insert(0, key)
        self.settings["sticker_recent"] = rec[:24]
        self._ws_save_settings()
        if key.startswith("custom::"):
            cpath = key[8:]
            if os.path.isfile(cpath):
                nm = os.path.splitext(os.path.basename(cpath))[0]
                self.add_layer("sticker", sticker_id="", img=cpath, text=nm)
                USAGE.record("sticker", key)
        else:
            meta = STK.get_meta(key)
            if meta:
                self.add_layer("sticker", sticker_id=key, text=meta[1], anim=("pulse" if meta[3] else "none"))
                USAGE.record("sticker", key)
        self._sync_layer_det()
        self._stickers_populate()

    def _ws_reset_usage(self, asset_type: str, label: str, refresh_fn):
        ans = QMessageBox.question(
            self,
            "Reset Usage History",
            f"Reset usage counts and history for {label}?\n\nFavorites and project files will NOT be affected.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            USAGE.reset_usage(asset_type)
            refresh_fn()

    def _sticker_card_menu(self, pos):
        it = self.sticker_grid.itemAt(pos)
        if not it:
            return
        key = it.data(Qt.UserRole) or ""
        favs = list(self.settings.get("sticker_favs") or [])
        m = QMenu(self)
        a_add = m.addAction("▶  Add Sticker to Timeline")
        a_fav = m.addAction("☆  Remove from Favorites" if key in favs else "★  Add to Favorites")
        a_rem = m.addAction("🗑  Remove Imported Sticker") if key.startswith("custom::") else None
        act = m.exec(self.sticker_grid.viewport().mapToGlobal(pos))
        if act == a_add:
            self._apply_sticker(key)
        elif act == a_fav:
            if key in favs:
                favs.remove(key)
            else:
                favs.append(key)
            self.settings["sticker_favs"] = favs
            self._ws_save_settings()
            self._stickers_populate()
        elif a_rem is not None and act == a_rem:
            cpath = key[8:]
            cur = [p for p in (self.settings.get("sticker_imported") or []) if p != cpath]
            self.settings["sticker_imported"] = cur
            self._ws_save_settings()
            self._stickers_populate()

    # ------------------------------------------------------------------ 5. RIGHT-SIDE LAYER DETAILS PANEL (TEXT & STICKER)
    def _build_layer_det_tab(self):
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(6, 6, 6, 8)
        v.setSpacing(8)
        sa.setWidget(w)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.dly_pic = QLabel()
        self.dly_pic.setFixedSize(104, 58)
        self.dly_pic.setStyleSheet("background:#14171a;border:1px solid #2b3136;border-radius:6px;")
        hdr.addWidget(self.dly_pic)
        htxt = QVBoxLayout()
        self.dly_lbl = QLabel("Select a text or sticker on the timeline.")
        self.dly_lbl.setStyleSheet("font-weight:bold;font-size:13px;color:#f8fafc;")
        self.dly_lbl.setWordWrap(True)
        self.dly_desc = QLabel("")
        self.dly_desc.setObjectName("hint")
        self.dly_desc.setWordWrap(True)
        htxt.addWidget(self.dly_lbl)
        htxt.addWidget(self.dly_desc)
        htxt.addStretch(1)
        hdr.addLayout(htxt, 1)
        v.addLayout(hdr)

        f = QFormLayout()
        f.setSpacing(7)
        self.dly_text_lbl = QLabel("Text")
        self.dly_text = QLineEdit()
        self.dly_text.textEdited.connect(lambda t: self._dly_set("text", t))
        f.addRow(self.dly_text_lbl, self.dly_text)

        self.dly_font_lbl = QLabel("Font")
        self.dly_font = QComboBox()
        for fn in ("Montserrat", "Arial", "Segoe UI", "Impact", "Georgia", "Consolas"):
            self.dly_font.addItem(fn, fn)
        self.dly_font.currentIndexChanged.connect(lambda _i: self._dly_set("font", self.dly_font.currentData()))
        f.addRow(self.dly_font_lbl, self.dly_font)

        self.dly_size = QSlider(Qt.Horizontal)
        self.dly_size.setRange(20, 260)
        self.dly_size.valueChanged.connect(lambda x: self._dly_set("size", x / 100.0))
        f.addRow("Size", self.dly_size)

        self.dly_weight_lbl = QLabel("Weight")
        self.dly_weight = QComboBox()
        self.dly_weight.addItem("Bold", "bold")
        self.dly_weight.addItem("Normal", "normal")
        self.dly_weight.currentIndexChanged.connect(lambda _i: self._dly_set("weight", self.dly_weight.currentData()))
        f.addRow(self.dly_weight_lbl, self.dly_weight)

        self.dly_align = QComboBox()
        for k in ("center", "left", "right"):
            self.dly_align.addItem(k.capitalize(), k)
        self.dly_align.currentIndexChanged.connect(lambda _i: self._dly_set("align", self.dly_align.currentData()))
        self.dly_align_lbl = QLabel("Alignment")
        f.addRow(self.dly_align_lbl, self.dly_align)

        self.dly_colors_lbl = QLabel("Colors")
        self.dly_col_btn = QPushButton("Text Color")
        self.dly_col_btn.clicked.connect(lambda: self._dly_pick_color("color"))
        self.dly_bg_btn = QPushButton("Background")
        self.dly_bg_btn.clicked.connect(lambda: self._dly_pick_color("bg"))
        self.dly_colors_row = h_row(self.dly_col_btn, self.dly_bg_btn)
        f.addRow(self.dly_colors_lbl, self.dly_colors_row)

        self.dly_style_lbl = QLabel("Style")
        self.dly_outline = QCheckBox("Outline")
        self.dly_outline.toggled.connect(lambda on: self._dly_set("outline", bool(on)))
        self.dly_shadow = QCheckBox("Shadow")
        self.dly_shadow.toggled.connect(lambda on: self._dly_set("shadow", bool(on)))
        self.dly_style_row = h_row(self.dly_outline, self.dly_shadow)
        f.addRow(self.dly_style_lbl, self.dly_style_row)

        self.dly_anim = QComboBox()
        for k, nm in (
            ("none", "None"), ("fade", "Fade In"), ("zoom_in", "Zoom In"), ("pop", "Pop In"),
            ("slide_left", "Slide In Left"), ("slide_right", "Slide In Right"),
            ("slide_top", "Slide In Top"), ("slide_bottom", "Slide In Bottom"),
            ("bounce_in", "Bounce In"), ("rotate_in", "Rotate In"),
            ("flip_in", "Flip In"), ("elastic_in", "Elastic In"), ("reveal", "Reveal"),
        ):
            self.dly_anim.addItem(nm, k)
        self.dly_anim.currentIndexChanged.connect(lambda _i: self._dly_set("anim", self.dly_anim.currentData()))
        f.addRow("Entrance Anim", self.dly_anim)

        self.dly_exit_lbl = QLabel("Exit Anim")
        self.dly_exit = QComboBox()
        for k, nm in (
            ("none", "None"), ("fade", "Fade Out"), ("zoom_out", "Zoom Out"), ("pop", "Pop Out"),
            ("slide_left", "Slide Out Left"), ("slide_right", "Slide Out Right"),
            ("slide_top", "Slide Out Top"), ("slide_bottom", "Slide Out Bottom"),
            ("bounce_out", "Bounce Out"), ("rotate_out", "Rotate Out"),
            ("flip_out", "Flip Out"), ("shrink_out", "Shrink Out"),
        ):
            self.dly_exit.addItem(nm, k)
        self.dly_exit.currentIndexChanged.connect(lambda _i: self._dly_set("exit_anim", self.dly_exit.currentData()))
        f.addRow(self.dly_exit_lbl, self.dly_exit)

        self.dly_loop_lbl = QLabel("Loop Anim")
        self.dly_loop_anim = QComboBox()
        for k, nm in (
            ("none", "None"), ("pulse", "Pulse"), ("bounce", "Bounce"), ("shake", "Shake"),
            ("swing", "Swing"), ("wobble", "Wobble"), ("spin", "Spin"), ("float", "Float"),
            ("blink", "Blink"), ("heartbeat", "Heartbeat"), ("glow", "Glow"), ("rubber_band", "Rubber Band"),
        ):
            self.dly_loop_anim.addItem(nm, k)
        self.dly_loop_anim.currentIndexChanged.connect(lambda _i: self._dly_set("loop_anim", self.dly_loop_anim.currentData()))
        f.addRow(self.dly_loop_lbl, self.dly_loop_anim)

        self.dly_preset_lbl = QLabel("Anim Preset")
        self.dly_anim_preset = QComboBox()
        self.dly_anim_preset.addItem("Custom", "custom")
        for pk, (pnm, _pkw) in STICKER_ANIM_PRESETS.items():
            self.dly_anim_preset.addItem(pnm, pk)
        self.dly_anim_preset.currentIndexChanged.connect(self._dly_apply_anim_preset)
        f.addRow(self.dly_preset_lbl, self.dly_anim_preset)

        self.dly_in_dur = QDoubleSpinBox()
        self.dly_in_dur.setRange(0.05, 5.0)
        self.dly_in_dur.setSingleStep(0.05)
        self.dly_in_dur.setSuffix(" s")
        self.dly_in_dur.valueChanged.connect(lambda x: self._dly_set("anim_in_dur", round(float(x), 2)))
        self.dly_out_dur = QDoubleSpinBox()
        self.dly_out_dur.setRange(0.05, 5.0)
        self.dly_out_dur.setSingleStep(0.05)
        self.dly_out_dur.setSuffix(" s")
        self.dly_out_dur.valueChanged.connect(lambda x: self._dly_set("anim_out_dur", round(float(x), 2)))
        self.dly_inout_lbl = QLabel("In / Out Dur")
        self.dly_inout_row = h_row(self.dly_in_dur, self.dly_out_dur)
        f.addRow(self.dly_inout_lbl, self.dly_inout_row)

        self.dly_anim_spd = QDoubleSpinBox()
        self.dly_anim_spd.setRange(0.2, 4.0)
        self.dly_anim_spd.setSingleStep(0.1)
        self.dly_anim_spd.setSuffix("x")
        self.dly_anim_spd.valueChanged.connect(lambda x: self._dly_set("anim_speed", round(float(x), 2)))
        self.dly_anim_delay = QDoubleSpinBox()
        self.dly_anim_delay.setRange(0.0, 5.0)
        self.dly_anim_delay.setSingleStep(0.1)
        self.dly_anim_delay.setSuffix(" s")
        self.dly_anim_delay.valueChanged.connect(lambda x: self._dly_set("anim_delay", round(float(x), 2)))
        self.dly_spddel_lbl = QLabel("Speed / Delay")
        self.dly_spddel_row = h_row(self.dly_anim_spd, self.dly_anim_delay)
        f.addRow(self.dly_spddel_lbl, self.dly_spddel_row)

        self.dly_loop_on = QCheckBox("Loop")
        self.dly_loop_on.toggled.connect(lambda on: self._dly_set("anim_loop", bool(on)))
        self.dly_loop_cnt = QSpinBox()
        self.dly_loop_cnt.setRange(0, 20)
        self.dly_loop_cnt.setSpecialValueText("∞")
        self.dly_loop_cnt.valueChanged.connect(lambda x: self._dly_set("anim_loop_count", int(x)))
        self.dly_loopctl_lbl = QLabel("Loop / Count")
        self.dly_loopctl_row = h_row(self.dly_loop_on, self.dly_loop_cnt)
        f.addRow(self.dly_loopctl_lbl, self.dly_loopctl_row)

        self.dly_anim_dir = QComboBox()
        for dk, dnm in (("auto", "Auto"), ("left", "Left"), ("right", "Right"), ("up", "Up"), ("down", "Down")):
            self.dly_anim_dir.addItem(dnm, dk)
        self.dly_anim_dir.currentIndexChanged.connect(lambda _i: self._dly_set("anim_dir", self.dly_anim_dir.currentData()))
        self.dly_anim_ease = QComboBox()
        for ek, enm in (("linear", "Linear"), ("ease_in", "Ease In"), ("ease_out", "Ease Out"), ("ease_in_out", "Ease In-Out")):
            self.dly_anim_ease.addItem(enm, ek)
        self.dly_anim_ease.currentIndexChanged.connect(lambda _i: self._dly_set("anim_ease", self.dly_anim_ease.currentData()))
        self.dly_direase_lbl = QLabel("Dir / Easing")
        self.dly_direase_row = h_row(self.dly_anim_dir, self.dly_anim_ease)
        f.addRow(self.dly_direase_lbl, self.dly_direase_row)

        self.dly_anim_inten_lbl = QLabel("Anim Intensity")
        self.dly_anim_inten = QSlider(Qt.Horizontal)
        self.dly_anim_inten.setRange(10, 200)
        self.dly_anim_inten.valueChanged.connect(lambda x: self._dly_set("anim_intensity", round(x / 100.0, 2)))
        f.addRow(self.dly_anim_inten_lbl, self.dly_anim_inten)

        self.dly_x = QSlider(Qt.Horizontal)
        self.dly_x.setRange(5, 95)
        self.dly_x.valueChanged.connect(lambda x: self._dly_set("x", x / 100.0))
        f.addRow("Position X", self.dly_x)

        self.dly_y = QSlider(Qt.Horizontal)
        self.dly_y.setRange(5, 95)
        self.dly_y.valueChanged.connect(lambda x: self._dly_set("y", x / 100.0))
        f.addRow("Position Y", self.dly_y)

        self.dly_rot = QSlider(Qt.Horizontal)
        self.dly_rot.setRange(-180, 180)
        self.dly_rot.valueChanged.connect(lambda x: self._dly_set("rot", float(x)))
        f.addRow("Rotation", self.dly_rot)

        self.dly_flip_lbl = QLabel("Flip")
        self.dly_flip_h = QCheckBox("Flip H")
        self.dly_flip_h.toggled.connect(lambda on: self._dly_set("flip_h", bool(on)))
        self.dly_flip_v = QCheckBox("Flip V")
        self.dly_flip_v.toggled.connect(lambda on: self._dly_set("flip_v", bool(on)))
        self.dly_flip_row = h_row(self.dly_flip_h, self.dly_flip_v)
        f.addRow(self.dly_flip_lbl, self.dly_flip_row)

        self.dly_op = QSlider(Qt.Horizontal)
        self.dly_op.setRange(10, 100)
        self.dly_op.valueChanged.connect(lambda x: self._dly_set("opacity", x / 100.0))
        f.addRow("Opacity", self.dly_op)

        self.dly_start_t = QDoubleSpinBox()
        self.dly_start_t.setRange(0.0, 36000.0)
        self.dly_start_t.setSingleStep(0.1)
        self.dly_start_t.setSuffix(" s")
        self.dly_start_t.valueChanged.connect(self._dly_set_start)
        self.dly_end_t = QDoubleSpinBox()
        self.dly_end_t.setRange(0.2, 36000.0)
        self.dly_end_t.setSingleStep(0.1)
        self.dly_end_t.setSuffix(" s")
        self.dly_end_t.valueChanged.connect(self._dly_set_end)
        f.addRow("Start / End", h_row(self.dly_start_t, self.dly_end_t))

        self.dly_dur = QDoubleSpinBox()
        self.dly_dur.setRange(0.2, 3600.0)
        self.dly_dur.setSingleStep(0.5)
        self.dly_dur.setSuffix(" s")
        self.dly_dur.valueChanged.connect(self._dly_set_dur)
        f.addRow("Duration", self.dly_dur)
        v.addLayout(f)

        self.dly_dup = QPushButton("⧉  Duplicate")
        self.dly_dup.clicked.connect(self._dly_duplicate)
        self.dly_del = QPushButton("🗑  Delete")
        self.dly_del.clicked.connect(self.del_layer)
        v.addLayout(h_row(self.dly_dup, self.dly_del))
        v.addStretch(1)

        self._dly_syncing = False
        self._dly_widgets = (
            self.dly_text, self.dly_font, self.dly_size, self.dly_weight, self.dly_align,
            self.dly_col_btn, self.dly_bg_btn, self.dly_outline, self.dly_shadow,
            self.dly_anim, self.dly_exit, self.dly_loop_anim, self.dly_anim_preset,
            self.dly_in_dur, self.dly_out_dur, self.dly_anim_spd, self.dly_anim_delay,
            self.dly_loop_on, self.dly_loop_cnt, self.dly_anim_dir, self.dly_anim_ease,
            self.dly_anim_inten, self.dly_x, self.dly_y, self.dly_rot,
            self.dly_flip_h, self.dly_flip_v, self.dly_op, self.dly_start_t, self.dly_end_t,
            self.dly_dur, self.dly_dup, self.dly_del,
        )
        for wd in self._dly_widgets:
            wd.setEnabled(False)
        return sa

    def _dly_cur(self):
        lid = getattr(self, "cur_layer", None)
        return next((x for x in self.ov.get("layers", []) if x.get("id") == lid), None)

    def _dly_set(self, key, val):
        if getattr(self, "_dly_syncing", False):
            return
        lay = self._dly_cur()
        if lay is None:
            return
        self.push_undo()
        lay[key] = val
        self._dirty = True
        self._layers_refresh()
        self.view.update()
        if hasattr(self, "autosave_soon"):
            self.autosave_soon()
        self._sync_layer_det()

    def _dly_set_start(self, s_val):
        if getattr(self, "_dly_syncing", False):
            return
        lay = self._dly_cur()
        if lay is None:
            return
        self.push_undo()
        dur = max(0.2, float(lay["e"]) - float(lay["s"]))
        lay["s"] = round(max(0.0, float(s_val)), 2)
        lay["e"] = round(lay["s"] + dur, 2)
        self._dirty = True
        self._layers_refresh()
        self.view.update()
        if hasattr(self, "autosave_soon"):
            self.autosave_soon()
        self._sync_layer_det()

    def _dly_set_end(self, e_val):
        if getattr(self, "_dly_syncing", False):
            return
        lay = self._dly_cur()
        if lay is None:
            return
        self.push_undo()
        lay["e"] = round(max(float(lay["s"]) + 0.2, float(e_val)), 2)
        self._dirty = True
        self._layers_refresh()
        self.view.update()
        if hasattr(self, "autosave_soon"):
            self.autosave_soon()
        self._sync_layer_det()

    def _dly_apply_anim_preset(self, _idx: int):
        if getattr(self, "_dly_syncing", False):
            return
        pk = self.dly_anim_preset.currentData() or "custom"
        lay = self._dly_cur()
        if lay is None or pk == "custom" or pk not in STICKER_ANIM_PRESETS:
            return
        self.push_undo()
        lay["anim_preset"] = pk
        lay.update(STICKER_ANIM_PRESETS[pk][1])
        self._dirty = True
        self._layers_refresh()
        self.view.update()
        if hasattr(self, "autosave_soon"):
            self.autosave_soon()
        self._sync_layer_det()

    def _dly_set_dur(self, d):
        if getattr(self, "_dly_syncing", False):
            return
        lay = self._dly_cur()
        if lay is None:
            return
        self.push_undo()
        lay["e"] = round(float(lay["s"]) + max(0.2, float(d)), 2)
        self._dirty = True
        self._layers_refresh()
        self.view.update()
        if hasattr(self, "autosave_soon"):
            self.autosave_soon()

    def _dly_pick_color(self, key):
        lay = self._dly_cur()
        if lay is None:
            return
        c = QColorDialog.getColor(QColor(lay.get(key) or "#FFFFFF"), self)
        if c.isValid():
            self._dly_set(key, c.name())

    def _dly_duplicate(self):
        lay = self._dly_cur()
        if lay is None:
            return
        kw = dict(lay)
        kw.pop("id", None)
        kind = kw.pop("kind", "text")
        self.add_layer(kind, **kw)

    def _sync_layer_det(self):
        if not hasattr(self, "dly_lbl"):
            return
        lay = self._dly_cur()
        ok = lay is not None
        for wd in self._dly_widgets:
            wd.setEnabled(ok)
        if not ok:
            self.dly_lbl.setText("Select a text or sticker on the timeline.")
            self.dly_desc.setText("")
            self.dly_pic.clear()
            return
        kind = lay.get("kind", "text")
        is_stk = kind in ("sticker", "logo", "subscribe", "arrow", "emoji")
        for wd in (
            self.dly_text_lbl, self.dly_text, self.dly_font_lbl, self.dly_font,
            self.dly_weight_lbl, self.dly_weight, self.dly_align_lbl, self.dly_align,
            self.dly_colors_lbl, self.dly_col_btn, self.dly_bg_btn,
            self.dly_style_lbl, self.dly_outline, self.dly_shadow,
        ):
            wd.setVisible(not is_stk)
        for wd in (self.dly_flip_lbl, self.dly_flip_h, self.dly_flip_v):
            wd.setVisible(is_stk or kind == "image")

        self._dly_syncing = True
        try:
            if is_stk:
                meta = STK.get_meta(lay.get("sticker_id") or "")
                self.dly_lbl.setText(f"☆  {meta[1] if meta else (lay.get('text') or 'Sticker')}")
                self.dly_desc.setText("YouTube / Creator Sticker overlay")
            else:
                self.dly_lbl.setText("𝐓 Title" if kind == "title" else "T Text")
                self.dly_desc.setText("Text overlay layer")
            self.dly_text.setText(lay.get("text") or "")
            self.dly_font.setCurrentIndex(max(0, self.dly_font.findData(lay.get("font") or "Montserrat")))
            self.dly_size.setValue(int(round(float(lay.get("size", 1.0)) * 100)))
            self.dly_weight.setCurrentIndex(max(0, self.dly_weight.findData(lay.get("weight") or "bold")))
            self.dly_align.setCurrentIndex(max(0, self.dly_align.findData(lay.get("align") or "center")))
            self.dly_outline.setChecked(bool(lay.get("outline", True)))
            self.dly_shadow.setChecked(bool(lay.get("shadow", False)))
            self.dly_anim.setCurrentIndex(max(0, self.dly_anim.findData(lay.get("anim") or "none")))
            self.dly_exit.setCurrentIndex(max(0, self.dly_exit.findData(lay.get("exit_anim") or "none")))
            self.dly_loop_anim.setCurrentIndex(max(0, self.dly_loop_anim.findData(lay.get("loop_anim") or "none")))
            self.dly_anim_preset.setCurrentIndex(max(0, self.dly_anim_preset.findData(lay.get("anim_preset") or "custom")))
            self.dly_in_dur.setValue(float(lay.get("anim_in_dur", 0.35)))
            self.dly_out_dur.setValue(float(lay.get("anim_out_dur", 0.35)))
            self.dly_anim_spd.setValue(float(lay.get("anim_speed", 1.0)))
            self.dly_anim_delay.setValue(float(lay.get("anim_delay", 0.0)))
            self.dly_loop_on.setChecked(bool(lay.get("anim_loop", True)))
            self.dly_loop_cnt.setValue(int(lay.get("anim_loop_count", 0) or 0))
            self.dly_anim_dir.setCurrentIndex(max(0, self.dly_anim_dir.findData(lay.get("anim_dir") or "auto")))
            self.dly_anim_ease.setCurrentIndex(max(0, self.dly_anim_ease.findData(lay.get("anim_ease") or "ease_out")))
            self.dly_anim_inten.setValue(int(round(float(lay.get("anim_intensity", 1.0)) * 100)))
            self.dly_x.setValue(int(round(float(lay.get("x", 0.5)) * 100)))
            self.dly_y.setValue(int(round(float(lay.get("y", 0.5)) * 100)))
            self.dly_rot.setValue(int(round(float(lay.get("rot", 0.0)))))
            self.dly_flip_h.setChecked(bool(lay.get("flip_h", False)))
            self.dly_flip_v.setChecked(bool(lay.get("flip_v", False)))
            self.dly_op.setValue(int(round(float(lay.get("opacity", 1.0)) * 100)))
            self.dly_start_t.setValue(float(lay["s"]))
            self.dly_end_t.setValue(float(lay["e"]))
            self.dly_dur.setValue(max(0.2, float(lay["e"]) - float(lay["s"])))
            if is_stk:
                self.dly_pic.setPixmap(
                    self._sticker_thumb(lay.get("sticker_id") or "", 104, 58, t=0.4, custom_path=lay.get("img") or "").pixmap(104, 58)
                )
            else:
                self.dly_pic.setPixmap(_layer_thumb(lay, 104, 58, t=0.4).pixmap(104, 58))
        finally:
            self._dly_syncing = False


def h_row(*ws):
    lay = QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    for w in ws:
        lay.addWidget(w)
    return lay
