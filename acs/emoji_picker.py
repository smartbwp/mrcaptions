"""Searchable Full Unicode Emoji Picker Dialog with Categories, Skin Tones, Recent & Favorites."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
)

from . import emoji_data as ED


class EmojiPickerDialog(QDialog):
    def __init__(self, parent=None, settings: dict | None = None, on_save=None):
        super().__init__(parent)
        self.setWindowTitle("Unicode Emoji Picker")
        self.resize(620, 480)
        self.settings = settings if settings is not None else {}
        self._on_save = on_save
        self.selected_emoji = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Top Search + Skin Tone
        top = QHBoxLayout()
        self.search_in = QLineEdit()
        self.search_in.setPlaceholderText("🔍 Search all Unicode emojis (e.g. fire, flag, family, heart, rocket)...")
        self.search_in.setClearButtonEnabled(True)
        self.search_in.textChanged.connect(self._populate)
        top.addWidget(self.search_in, 1)

        self.tone_box = QComboBox()
        for tone_ch, tone_nm in ED.SKIN_TONES:
            self.tone_box.addItem((tone_ch + " " if tone_ch else "") + tone_nm, tone_ch)
        self.tone_box.currentIndexChanged.connect(self._populate)
        top.addWidget(QLabel("Tone:"))
        top.addWidget(self.tone_box)
        root.addLayout(top)

        # Body: Categories + Grid
        body = QHBoxLayout()
        self.cat_list = QListWidget()
        self.cat_list.setFixedWidth(155)
        self.cat_list.setStyleSheet(
            "QListWidget{background:#121519;border:1px solid #232926;border-radius:8px;padding:4px;}"
            "QListWidget::item{color:#cbd5e1;padding:6px 8px;border-radius:6px;font-size:12px;}"
            "QListWidget::item:selected{background:#3BA166;color:#052e16;font-weight:700;}"
        )
        cats = [("all", "🌐 All Emojis"), ("recent", "◔ Recent"), ("favorites", "★ Favorites")] + list(ED.EMOJI_CATEGORIES)
        for ck, cnm in cats:
            it = QListWidgetItem(cnm)
            it.setData(Qt.UserRole, ck)
            self.cat_list.addItem(it)
        self.cat_list.setCurrentRow(0)
        self.cat_list.currentRowChanged.connect(self._populate)
        body.addWidget(self.cat_list)

        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setSpacing(4)
        self.grid.setGridSize(QSize(44, 44))
        self.grid.setIconSize(QSize(28, 28))
        self.grid.setStyleSheet(
            "QListWidget{background:#15191d;border:1px solid #232926;border-radius:8px;padding:6px;}"
            "QListWidget::item{border-radius:6px;}"
            "QListWidget::item:hover{background:#1f2822;}"
            "QListWidget::item:selected{background:#102b18;border:1px solid #3BA166;}"
        )
        self.grid.itemClicked.connect(self._pick_item)
        self.grid.itemDoubleClicked.connect(self._accept_item)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._ctx_menu)
        body.addWidget(self.grid, 1)
        root.addLayout(body, 1)

        # Bottom bar
        bot = QHBoxLayout()
        self.count_lbl = QLabel("")
        self.count_lbl.setStyleSheet("color:#94a3b8;font-size:11px;")
        bot.addWidget(self.count_lbl, 1)
        copy_btn = QPushButton("Copy")
        copy_btn.clicked.connect(self._copy_selected)
        ok_btn = QPushButton("Insert Emoji")
        ok_btn.setObjectName("accent")
        ok_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        bot.addWidget(copy_btn)
        bot.addWidget(ok_btn)
        bot.addWidget(cancel_btn)
        root.addLayout(bot)

        self._populate()

    def _populate(self):
        cur = self.cat_list.currentItem()
        cat = cur.data(Qt.UserRole) if cur else "all"
        q = self.search_in.text().strip().lower()
        tone = self.tone_box.currentData() or ""
        favs = list(self.settings.get("emoji_favs") or [])
        rec = list(self.settings.get("emoji_recent") or [])

        self.grid.clear()
        if cat == "recent":
            items = [(ch, "recent", "recent") for ch in rec if not q or q in ch]
        elif cat == "favorites":
            items = [(ch, "favorite", "favorites") for ch in favs if not q or q in ch]
        else:
            items = ED.search_emojis(q, cat, tone)

        shown = items[:450]
        for ch, kw, _c in shown:
            im = ED.render_emoji_image(ch, 28)
            it = QListWidgetItem(QIcon(QPixmap.fromImage(im)), "")
            it.setData(Qt.UserRole, ch)
            it.setToolTip(f"{ch}  {kw}")
            self.grid.addItem(it)
        self.count_lbl.setText(f"Showing {len(shown)} of {len(items)} Unicode emojis")

    def _pick_item(self, it: QListWidgetItem):
        self.selected_emoji = it.data(Qt.UserRole) or ""

    def _accept_item(self, it: QListWidgetItem):
        self.selected_emoji = it.data(Qt.UserRole) or ""
        self._record_recent(self.selected_emoji)
        self.accept()

    def _copy_selected(self):
        if self.selected_emoji:
            QApplication.clipboard().setText(self.selected_emoji)

    def _record_recent(self, ch: str):
        if not ch:
            return
        rec = [x for x in (self.settings.get("emoji_recent") or []) if x != ch]
        rec.insert(0, ch)
        self.settings["emoji_recent"] = rec[:36]
        if self._on_save:
            self._on_save()

    def _ctx_menu(self, pos):
        it = self.grid.itemAt(pos)
        if not it:
            return
        ch = it.data(Qt.UserRole) or ""
        favs = list(self.settings.get("emoji_favs") or [])
        m = QMenu(self)
        a_fav = m.addAction("☆ Remove Favorite" if ch in favs else "★ Add Favorite")
        a_cpy = m.addAction("Copy Emoji")
        act = m.exec(self.grid.viewport().mapToGlobal(pos))
        if act == a_fav:
            if ch in favs:
                favs.remove(ch)
            else:
                favs.append(ch)
            self.settings["emoji_favs"] = favs
            if self._on_save:
                self._on_save()
            self._populate()
        elif act == a_cpy:
            QApplication.clipboard().setText(ch)

    def accept(self):
        if self.selected_emoji:
            self._record_recent(self.selected_emoji)
        super().accept()
