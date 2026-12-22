"""PySide6 UI for the MrCaptions Multi-Provider AI Auto Editor (Chat + Plan Preview + Provider Settings)."""
import json
import threading
import uuid

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame,
    QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from .ai.api_key_manager import APIKeyManager
from .design_system import flow_row
from .ai.conversation_manager import ConversationManager
from .ai.editing_planner import EditingPlanner
from .ai.model_discovery import supports_vision
from .ai.preview_manager import build_preview
from .ai.provider_base import ProviderConfig
from .ai.provider_router import AIProviderRouter
from .ai.project_context_analyzer import extract_project_context, sample_preview_frame_b64
from .ai.timeline_executor import TimelineExecutor


class _AIBridge(QObject):
    chunk = Signal(str)
    finished = Signal(object)
    failed = Signal(str)
    conn_done = Signal(bool, str, object)
    models_done = Signal(object, str)
    confirm_fallback = Signal(str, str, str, object)


class AIEditPlanWidget(QFrame):
    """Dark + green editing plan preview card with Preview, Apply Edits, Edit Plan, and Discard actions."""
    apply_clicked = Signal()
    edit_clicked = Signal()
    discard_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("aiPlanCard")
        self.setStyleSheet("""
            #aiPlanCard { background: #151F1C; border: 1.2px solid #328755; border-radius: 7px; }
            QLabel#aiPlanHdr { color: #3BA166; font-weight: 700; font-size: 12px; }
            QLabel#aiPlanBody { color: #E4E4E7; font-size: 11px; }
            QLabel#aiPlanWarn { color: #FBBF24; font-size: 11px; font-weight: 600; }
        """)
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(5)
        self.hdr = QLabel("✦ Proposed Editing Plan")
        self.hdr.setObjectName("aiPlanHdr")
        self.body = QLabel("")
        self.body.setObjectName("aiPlanBody")
        self.body.setWordWrap(True)
        self.warn = QLabel("")
        self.warn.setObjectName("aiPlanWarn")
        self.warn.setWordWrap(True)
        self.warn.hide()

        self.apply_btn = QPushButton("✔ Apply Edits")
        self.apply_btn.setObjectName("aiGreenBtn")
        self.apply_btn.clicked.connect(self.apply_clicked.emit)
        self.edit_btn = QPushButton("✎ Edit Plan")
        self.edit_btn.setObjectName("aiNeutralBtn")
        self.edit_btn.clicked.connect(self.edit_clicked.emit)
        self.disc_btn = QPushButton("✕ Discard")
        self.disc_btn.setObjectName("aiNeutralBtn")
        self.disc_btn.clicked.connect(self.discard_clicked.emit)

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.apply_btn)
        row.addWidget(self.edit_btn)
        row.addWidget(self.disc_btn)
        row.addStretch(1)
        v.addWidget(self.hdr)
        v.addWidget(self.body)
        v.addWidget(self.warn)
        v.addLayout(row)
        self.hide()

    def show_preview(self, preview: dict):
        self.hdr.setText(f"✦ Edit Plan ({preview['operation_count']} op(s) · ~{preview['estimated_sec']}s)")
        lines = [preview.get("summary") or ""]
        for r in preview.get("rows") or []:
            tag = " [DESTRUCTIVE]" if r.get("destructive") else ""
            lines.append(f"{r['step']}. {r['type']} ({r['track']}): {r['after']}{tag}")
        if preview.get("affected_tracks"):
            lines.append(f"Tracks: {', '.join(preview['affected_tracks'])}")
        self.body.setText("\n".join(lines))
        warns = list(preview.get("warnings") or [])
        if preview.get("destructive"):
            warns.insert(0, "Contains destructive timeline changes — confirmation required before applying.")
        if warns:
            self.warn.setText("⚠ " + " | ".join(warns))
            self.warn.show()
        else:
            self.warn.hide()
        self.show()


class AIProviderSettingsWidget(QWidget):
    """Multi-provider configuration, credential-manager API key entry, model discovery, and routing settings."""
    providers_changed = Signal()

    def __init__(self, router: AIProviderRouter, parent=None):
        super().__init__(parent)
        self.router = router
        self._bridge = _AIBridge(self)
        self._bridge.conn_done.connect(self._on_test_done)
        self._bridge.models_done.connect(self._on_models_done)
        self._cur_id = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # Provider selector & add/remove/default row
        top = QHBoxLayout()
        self.prov_list = QComboBox()
        self.prov_list.currentIndexChanged.connect(self._load_selected)
        add_b = QPushButton("＋ New")
        add_b.setObjectName("aiNeutralBtn")
        add_b.clicked.connect(self._add_new_provider)
        def_b = QPushButton("★ Set Default")
        def_b.setObjectName("aiNeutralBtn")
        def_b.clicked.connect(self._set_default)
        rem_b = QPushButton("🗑 Remove")
        rem_b.setObjectName("aiNeutralBtn")
        rem_b.clicked.connect(self._remove_current)
        self.prov_list.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.prov_list.setMinimumContentsLength(8)
        top.addWidget(self.prov_list, 1)
        top.addWidget(flow_row(add_b, def_b, rem_b))
        root.addLayout(top)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        form_w = QWidget()
        fl = QFormLayout(form_w)
        fl.setContentsMargins(4, 4, 4, 4)
        fl.setSpacing(6)

        self.p_name = QLineEdit()
        self.p_type = QComboBox()
        for label, key in (
            ("Free Multi-Model AI (g4f · No Key)", "g4f"),
            ("OpenAI (Official API)", "openai"),
            ("Anthropic Claude (Official API)", "anthropic"),
            ("Google Gemini (Official API)", "gemini"),
            ("OpenAI-Compatible Custom Gateway", "openai_compatible"),
            ("Local AI (Ollama / llama.cpp)", "local"),
        ):
            self.p_type.addItem(label, key)
        self.p_local_eng = QComboBox()
        self.p_local_eng.addItem("Ollama (11434)", "ollama")
        self.p_local_eng.addItem("llama.cpp Server (8080)", "llamacpp")
        self.p_url = QLineEdit()
        self.p_url.setPlaceholderText("https://api.openai.com  or  http://127.0.0.1:11434")

        self.p_key = QLineEdit()
        self.p_key.setEchoMode(QLineEdit.Password)
        self.p_key_lbl = QLabel("No key stored")
        self.p_key_lbl.setStyleSheet("color:#A1A1AA;font-size:10px;")

        self.p_model = QComboBox()
        self.p_model.setEditable(True)
        fetch_b = QPushButton("↻ Fetch Models")
        fetch_b.setObjectName("aiNeutralBtn")
        fetch_b.clicked.connect(self._fetch_models)
        mrow = QHBoxLayout()
        mrow.setSpacing(6)
        mrow.addWidget(self.p_model, 1)
        mrow.addWidget(fetch_b)

        self.p_cpath = QLineEdit()
        self.p_cpath.setPlaceholderText("Optional (e.g. /v1/chat/completions)")
        self.p_ahdr = QLineEdit()
        self.p_ahdr.setPlaceholderText("Authorization")
        self.p_aprx = QLineEdit()
        self.p_aprx.setPlaceholderText("Bearer ")
        self.p_headers = QLineEdit()
        self.p_headers.setPlaceholderText('Optional JSON headers: {"HTTP-Referer": "..."}')

        self.p_temp = QDoubleSpinBox()
        self.p_temp.setRange(0.0, 2.0)
        self.p_temp.setSingleStep(0.1)
        self.p_max_tok = QSpinBox()
        self.p_max_tok.setRange(128, 32768)
        self.p_timeout = QSpinBox()
        self.p_timeout.setRange(5, 180)
        self.p_paid = QCheckBox("Paid API (require approval before fallback)")

        self.p_fallback = QComboBox()
        self.p_task_plan = QComboBox()

        fl.addRow("Provider Name:", self.p_name)
        fl.addRow("Provider Type:", self.p_type)
        fl.addRow("Local Engine:", self.p_local_eng)
        fl.addRow("API Base URL:", self.p_url)
        fl.addRow("API Key (OS Store):", self.p_key)
        fl.addRow("Stored Key Status:", self.p_key_lbl)
        fl.addRow("Model ID:", mrow)
        fl.addRow("Chat Path:", self.p_cpath)
        fl.addRow("Auth Header / Prefix:", self._pair(self.p_ahdr, self.p_aprx))
        fl.addRow("Custom Headers JSON:", self.p_headers)
        fl.addRow("Temp / Tokens / Timeout:", self._triple(self.p_temp, self.p_max_tok, self.p_timeout))
        fl.addRow("", self.p_paid)
        fl.addRow("Fallback Provider:", self.p_fallback)
        fl.addRow("Planner Task Provider:", self.p_task_plan)
        sc.setWidget(form_w)
        root.addWidget(sc, 1)

        self.status_lbl = QLabel("Configure provider and click Save or Test Connection.")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color:#A1A1AA;font-size:11px;")
        root.addWidget(self.status_lbl)

        btns = QHBoxLayout()
        self.test_btn = QPushButton("🔌 Test Connection")
        self.test_btn.setObjectName("aiNeutralBtn")
        self.test_btn.clicked.connect(self._test_connection)
        save_b = QPushButton("💾 Save Provider")
        save_b.setObjectName("aiGreenBtn")
        save_b.clicked.connect(self._save_current)
        btns.addWidget(self.test_btn)
        btns.addStretch(1)
        btns.addWidget(save_b)
        root.addLayout(btns)

        self.p_type.currentIndexChanged.connect(self._on_type_changed)
        self.refresh_list()

    @staticmethod
    def _pair(a, b):
        w = QWidget()
        l = QHBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.addWidget(a, 1)
        l.addWidget(b, 1)
        return w

    @staticmethod
    def _triple(a, b, c):
        w = QWidget()
        l = QHBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.addWidget(a, 1)
        l.addWidget(b, 1)
        l.addWidget(c, 1)
        return w

    def _on_type_changed(self):
        pt = self.p_type.currentData()
        self.p_local_eng.setEnabled(pt == "local")

    def refresh_list(self, select_id=""):
        self.prov_list.blockSignals(True)
        self.prov_list.clear()
        self.p_fallback.clear()
        self.p_fallback.addItem("None", "")
        self.p_task_plan.clear()
        self.p_task_plan.addItem("Use Default / Active Chat", "")
        for pid, cfg in self.router.providers.items():
            tag = " ★ Default" if pid == self.router.default_provider_id else ""
            self.prov_list.addItem(f"{cfg.name} ({cfg.provider_type}){tag}", pid)
            self.p_fallback.addItem(cfg.name, pid)
            self.p_task_plan.addItem(cfg.name, pid)
        target = select_id or self._cur_id or self.router.default_provider_id
        idx = self.prov_list.findData(target)
        self.prov_list.setCurrentIndex(max(0, idx))
        fb_i = self.p_fallback.findData(self.router.fallback_provider_id)
        self.p_fallback.setCurrentIndex(max(0, fb_i))
        tp_i = self.p_task_plan.findData(self.router.task_providers.get("editing_plan", ""))
        self.p_task_plan.setCurrentIndex(max(0, tp_i))
        self.prov_list.blockSignals(False)
        self._load_selected()

    def _load_selected(self):
        pid = self.prov_list.currentData()
        if not pid or pid not in self.router.providers:
            return
        self._cur_id = pid
        cfg = self.router.providers[pid]
        self.p_name.setText(cfg.name)
        ti = self.p_type.findData(cfg.provider_type)
        self.p_type.setCurrentIndex(max(0, ti))
        li = self.p_local_eng.findData(cfg.local_engine or "ollama")
        self.p_local_eng.setCurrentIndex(max(0, li))
        self.p_url.setText(cfg.base_url)
        self.p_cpath.setText(cfg.chat_path)
        self.p_ahdr.setText(cfg.auth_header or "Authorization")
        self.p_aprx.setText(cfg.auth_prefix if cfg.auth_prefix is not None else "Bearer ")
        self.p_headers.setText(json.dumps(cfg.custom_headers) if cfg.custom_headers else "")
        self.p_temp.setValue(float(cfg.temperature))
        self.p_max_tok.setValue(int(cfg.max_tokens))
        self.p_timeout.setValue(int(cfg.timeout_sec))
        self.p_paid.setChecked(bool(cfg.is_paid))
        self.p_model.blockSignals(True)
        self.p_model.clear()
        if cfg.model:
            self.p_model.addItem(cfg.model)
            self.p_model.setCurrentText(cfg.model)
        self.p_model.blockSignals(False)
        # Never expose full saved secret in plain text
        self.p_key.clear()
        secret = self.router.keys.get_key(pid)
        if secret:
            masked = APIKeyManager.mask_key(secret)
            self.p_key.setPlaceholderText(f"Stored in OS Credential Store ({masked}) — leave blank to keep")
            self.p_key_lbl.setText(f"🔒 Encrypted in OS store ({masked})")
            self.p_key_lbl.setStyleSheet("color:#3BA166;font-size:10px;")
        else:
            if pid in ("g4f_free", "pollinations_free", "llm7_free"):
                self.p_key.setPlaceholderText("No API key required — auto-rotates working free models")
                self.p_key_lbl.setText("🟢 100% Free · Auto-Rotates Working Models (No API Key Needed)")
                self.p_key_lbl.setStyleSheet("color:#3BA166;font-size:10px;font-weight:600;")
            else:
                self.p_key.setPlaceholderText("Paste API key (stored securely in OS Credential Manager)")
                self.p_key_lbl.setText("No key stored" if cfg.provider_type != "local" else "Local AI (no cloud key needed)")
                self.p_key_lbl.setStyleSheet("color:#A1A1AA;font-size:10px;")
        self._on_type_changed()

    def _collect_cfg(self):
        hdrs = {}
        raw_h = self.p_headers.text().strip()
        if raw_h:
            hdrs = json.loads(raw_h)
            if not isinstance(hdrs, dict):
                raise ValueError("Custom Headers JSON must be an object.")
        return ProviderConfig(
            id=self._cur_id or f"prov_{uuid.uuid4().hex[:6]}",
            name=self.p_name.text().strip() or "AI Provider",
            provider_type=self.p_type.currentData() or "openai_compatible",
            base_url=self.p_url.text().strip(),
            model=self.p_model.currentText().strip(),
            custom_headers=hdrs,
            temperature=float(self.p_temp.value()),
            max_tokens=int(self.p_max_tok.value()),
            timeout_sec=float(self.p_timeout.value()),
            is_paid=self.p_paid.isChecked(),
            chat_path=self.p_cpath.text().strip(),
            auth_header=self.p_ahdr.text().strip() or "Authorization",
            auth_prefix=self.p_aprx.text(),
            local_engine=self.p_local_eng.currentData() or "ollama",
        )

    def _save_current(self):
        try:
            cfg = self._collect_cfg()
        except Exception as e:
            QMessageBox.warning(self, "AI Provider", str(e))
            return False
        typed_key = self.p_key.text().strip()
        self.router.fallback_provider_id = self.p_fallback.currentData() or ""
        tp = self.p_task_plan.currentData() or ""
        if tp:
            self.router.task_providers["editing_plan"] = tp
        else:
            self.router.task_providers.pop("editing_plan", None)
        self.router.upsert_provider(cfg, api_key=(typed_key if typed_key else None))
        self.refresh_list(cfg.id)
        self.status_lbl.setText(f"✔ Saved '{cfg.name}' (key stored securely outside JSON).")
        self.providers_changed.emit()
        return True

    def _add_new_provider(self):
        pid = f"custom_{uuid.uuid4().hex[:6]}"
        cfg = ProviderConfig(id=pid, name="Custom AI Provider", provider_type="openai_compatible",
                             base_url="https://openrouter.ai/api/v1", model="openai/gpt-4o-mini", is_paid=True)
        self.router.upsert_provider(cfg)
        self._cur_id = pid
        self.refresh_list(pid)

    def _set_default(self):
        if self._cur_id and self._cur_id in self.router.providers:
            self.router.default_provider_id = self._cur_id
            self.router.save()
            self.refresh_list(self._cur_id)
            self.status_lbl.setText("★ Set as default AI provider.")
            self.providers_changed.emit()

    def _remove_current(self):
        if not self._cur_id or len(self.router.providers) <= 1:
            QMessageBox.information(self, "AI Providers", "Keep at least one AI provider configuration.")
            return
        name = self.router.providers[self._cur_id].name
        if QMessageBox.question(self, "Remove Provider", f"Remove '{name}' and delete its stored API key?") != QMessageBox.Yes:
            return
        self.router.remove_provider(self._cur_id)
        self._cur_id = ""
        self.refresh_list()
        self.providers_changed.emit()

    def _test_connection(self):
        if not self._save_current():
            return
        pid = self._cur_id
        self.test_btn.setEnabled(False)
        self.status_lbl.setText("🔌 Testing connection...")
        br = self._bridge

        def work():
            try:
                ok, msg, models = self.router.test_connection(pid)
                br.conn_done.emit(bool(ok), msg, models)
            except Exception as e:
                br.conn_done.emit(False, str(e), [])
        threading.Thread(target=work, daemon=True).start()

    def _on_test_done(self, ok, msg, models):
        self.test_btn.setEnabled(True)
        self.status_lbl.setText(("✔ " if ok else "✖ ") + msg)
        self.status_lbl.setStyleSheet(f"color:{'#3BA166' if ok else '#F87171'};font-size:11px;")
        if ok and models:
            cur = self.p_model.currentText()
            self.p_model.clear()
            self.p_model.addItems(models)
            if cur:
                self.p_model.setCurrentText(cur)

    def _fetch_models(self):
        if not self._save_current():
            return
        pid = self._cur_id
        self.status_lbl.setText("↻ Fetching models...")
        br = self._bridge

        def work():
            try:
                models = self.router.list_models(pid)
                br.models_done.emit(models, "")
            except Exception as e:
                br.models_done.emit([], str(e))
        threading.Thread(target=work, daemon=True).start()

    def _on_models_done(self, models, err):
        if err:
            self.status_lbl.setText("✖ Model discovery failed: " + err)
            return
        cur = self.p_model.currentText()
        self.p_model.clear()
        self.p_model.addItems(models)
        if cur and cur in models:
            self.p_model.setCurrentText(cur)
        self.status_lbl.setText(f"✔ Loaded {len(models)} model(s).")


class AIEditorPanel(QWidget):
    """Unified left-pane AI Editor tab: Chat Assistant + Plan Preview + Provider Settings."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.router = AIProviderRouter()
        self.convs = ConversationManager()
        self.planner = EditingPlanner(self.router)
        self.executor = TimelineExecutor()
        self._pending_plan = None
        self._cancel = threading.Event()
        self._last_prompt = ""
        self._last_reply = ""
        self._busy = False
        self._fb_wait = None
        self._fb_ans = False
        self._ref_dna = None

        self.setObjectName("aiEditorPage")
        self.setStyleSheet("""
            #aiEditorPage { background: #101416; color: #F5F7F6; }
            #aiTopBar { background: #121519; border-bottom: 1px solid #285D49; }
            #aiMsgBox { background: #12181B; border: 1px solid #285D49; border-radius: 7px; color: #F5F7F6; }
            QPushButton#aiGreenBtn {
                background: #328755; color: #FFFFFF; border: none; border-radius: 6px;
                font-weight: 600; padding: 4px 12px; min-height: 28px;
            }
            QPushButton#aiGreenBtn:hover { background: #15803D; }
            QPushButton#aiGreenBtn:disabled { background: #222B2E; color: #6B7773; }
            QPushButton#aiNeutralBtn {
                background: #20252B; color: #E4E4E7; border: 1px solid #343A40; border-radius: 6px;
                padding: 4px 9px; min-height: 26px; font-size: 11px;
            }
            QPushButton#aiNeutralBtn:hover { border-color: #328755; color: #FFFFFF; }
        """)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # Top sub-tab header (single sleek row — no awkward 2-row wrapping)
        bar = QFrame()
        bar.setObjectName("aiTopBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(8, 6, 8, 6)
        bl.setSpacing(4)
        self.chat_tab_btn = QPushButton("🧠 Brain")
        self.chat_tab_btn.setObjectName("aiNeutralBtn")
        self.chat_tab_btn.setCheckable(True)
        self.chat_tab_btn.setChecked(True)
        self.doc_tab_btn = QPushButton("🎬 Templates")
        self.doc_tab_btn.setObjectName("aiNeutralBtn")
        self.doc_tab_btn.setCheckable(True)
        self.map_tab_btn = QPushButton("🗺 Maps")
        self.map_tab_btn.setObjectName("aiNeutralBtn")
        self.map_tab_btn.setCheckable(True)
        self.cin_tab_btn = QPushButton("🎥 Cinema")
        self.cin_tab_btn.setObjectName("aiNeutralBtn")
        self.cin_tab_btn.setCheckable(True)
        self.cfg_tab_btn = QPushButton("⚙ Keys")
        self.cfg_tab_btn.setObjectName("aiNeutralBtn")
        self.cfg_tab_btn.setCheckable(True)
        self.conn_dot = QLabel("●")
        self.conn_dot.setToolTip("AI Provider Status")
        self.conn_dot.setStyleSheet("font-size:10px;font-weight:700;color:#3BA166;")
        bl.addWidget(self.chat_tab_btn)
        bl.addWidget(self.doc_tab_btn)
        bl.addWidget(self.map_tab_btn)
        bl.addWidget(self.cin_tab_btn)
        bl.addWidget(self.cfg_tab_btn)
        bl.addStretch(1)
        bl.addWidget(self.conn_dot)
        v.addWidget(bar)

        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)

        # ---- Page 0: AI Brain (suggestions, sound / image finder) + its chat & plan preview ----
        chat_w = QWidget()
        cl = QVBoxLayout(chat_w)
        cl.setContentsMargins(10, 8, 10, 8)
        cl.setSpacing(6)
        from .ui_brain import BrainPanel, start_resume_check, start_shared_update, start_youtube_learn
        self.brain = BrainPanel(win, chat_w)
        cl.addWidget(self.brain, 1)
        bl_ = self.brain.chat_layout  # the chat lives on the Brain's own Chat page (full height, never hidden)
        start_shared_update(getattr(win, "settings", {}) or {})
        start_resume_check(win)       # "your export can continue" after a power cut
        start_youtube_learn(win)      # lessons from the user's own channel, once a day, when signed in

        # Active Provider & Model Bar + Session controls
        pr_row = QHBoxLayout()
        pr_row.setSpacing(5)
        self.chat_prov = QComboBox()
        self.chat_prov.currentIndexChanged.connect(self._on_chat_provider_changed)
        self.chat_model = QComboBox()
        self.chat_model.setEditable(True)
        self.chat_model.currentTextChanged.connect(self._on_chat_model_changed)
        new_b = QPushButton("＋ New")
        new_b.setObjectName("aiNeutralBtn")
        new_b.clicked.connect(self._new_chat)
        clr_b = QPushButton("Clear")
        clr_b.setObjectName("aiNeutralBtn")
        clr_b.clicked.connect(self._clear_chat)
        # provider/model combos share the row and may shrink; session buttons wrap below when narrow
        for cb_ in (self.chat_prov, self.chat_model):
            cb_.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb_.setMinimumContentsLength(6)
        pr_row.addWidget(self.chat_prov, 1)
        pr_row.addWidget(self.chat_model, 1)
        pr_row.addWidget(flow_row(new_b, clr_b, spacing=5))
        # The Brain tab stays clean: the AI provider for chat questions is picked on the Keys page
        self.chat_ai_row = QWidget()
        self.chat_ai_row.setLayout(pr_row)
        new_b.hide()  # the Brain tab has its own Clear chat
        clr_b.hide()

        # Chat transcript display
        self.chat_box = QPlainTextEdit()
        self.chat_box.setObjectName("aiMsgBox")
        self.chat_box.setReadOnly(True)
        self.chat_box.setPlaceholderText("Ask the Brain about your video, in any language. Its answers show "
                                         "here in full; scroll for older ones.")
        bl_.addWidget(self.chat_box, 1)

        # Edit Plan Preview Card
        self.plan_card = AIEditPlanWidget(self)
        self.plan_card.apply_clicked.connect(self._apply_pending_plan)
        self.plan_card.edit_clicked.connect(self._edit_pending_plan)
        self.plan_card.discard_clicked.connect(self._discard_pending_plan)
        bl_.addWidget(self.plan_card)

        # Suggested command chips + prominent 1-click Reference Video Style Clone button
        sug_row = QHBoxLayout()
        sug_row.setSpacing(4)
        for label, cmd in (
            ("Remove silence", "Remove unnecessary silence from my main video"),
            ("Add B-roll", "Add B-roll matching my captions without changing caption timings"),
            ("Pro captions", "Make caption style cleaner and more professional preserving timing"),
        ):
            sb = QPushButton(label)
            sb.setObjectName("aiNeutralBtn")
            sb.clicked.connect(lambda _c=False, txt=cmd: self.inp.setPlainText(txt))
            sug_row.addWidget(sb)
        # old AI-chat shortcuts: the Brain's suggestions and chat do these now
        old_sug = QWidget()
        old_sug.setLayout(sug_row)
        old_sug.hide()

        self.ref_btn = QPushButton("🎬 Reference Video (Clone Style)")
        self.ref_btn.setStyleSheet(
            "QPushButton { background: #142B1E; color: #51BF7F; border: 1px solid #328755; "
            "border-radius: 6px; padding: 5px 10px; font-weight: 700; font-size: 11.5px; }"
            "QPushButton:hover { background: #328755; color: #FFFFFF; }"
        )
        self.ref_btn.setToolTip("Select any reference video (.mp4) so AI clones its editing style (colors, evidence board, zoom, transitions, captions & SFX)")
        self.ref_btn.clicked.connect(self._pick_ref_video)
        self.ref_btn.hide()

        # Context toggles + Undo AI + Copy/Retry
        opt_row = QHBoxLayout()
        opt_row.setSpacing(8)
        self.attach_ctx_cb = QCheckBox("Attach project context")
        self.attach_ctx_cb.setChecked(True)
        self.vision_cb = QCheckBox("Sample preview frame")
        self.vision_cb.setToolTip("Requires explicit confirmation & vision-capable model")
        self.undo_ai_btn = QPushButton("↩ Undo AI changes")
        self.undo_ai_btn.setObjectName("aiNeutralBtn")
        self.undo_ai_btn.setEnabled(False)
        self.undo_ai_btn.clicked.connect(self._undo_ai_changes)
        copy_b = QPushButton("Copy")
        copy_b.setObjectName("aiNeutralBtn")
        copy_b.clicked.connect(lambda: self._last_reply and QApplication.clipboard().setText(self._last_reply))
        self.vision_cb.setChecked(False)
        self._old_opts = flow_row(self.attach_ctx_cb, self.vision_cb, copy_b, spacing=6)
        self._old_opts.hide()  # the Brain always sends what it knows about the project with a question

        # Attached Reference Video pill (hidden until user selects a reference video)
        self.ref_bar = QFrame()
        self.ref_bar.setStyleSheet("QFrame { background: #13251B; border: 1px solid #328755; border-radius: 6px; }")
        rbl = QHBoxLayout(self.ref_bar)
        rbl.setContentsMargins(8, 3, 6, 3)
        rbl.setSpacing(6)
        self.ref_lbl = QLabel("")
        self.ref_lbl.setStyleSheet("color:#51BF7F;font-size:10.5px;font-weight:600;border:none;background:transparent;")
        self.ref_lbl.setWordWrap(True)
        ref_clr = QPushButton("✕")
        ref_clr.setFixedSize(20, 20)
        ref_clr.setObjectName("aiNeutralBtn")
        ref_clr.clicked.connect(self._clear_ref_video)
        rbl.addWidget(self.ref_lbl, 1)
        rbl.addWidget(ref_clr)
        self.ref_bar.hide()
        bl_.addWidget(self.ref_bar)

        # Input box + Send/Stop/Retry
        self.inp = QPlainTextEdit()
        self.inp.setPlaceholderText("Ask the Brain in any language, like 'khamoshi kaat do' or 'darwaze ki awaz dhoondo'")
        self.inp.setMaximumHeight(56)
        act_row = QHBoxLayout()
        act_row.setSpacing(6)
        self.meta_lbl = QLabel("Tokens: 0 · Est cost: $0.00")
        self.meta_lbl.setStyleSheet("color:#A7B2AD;font-size:10px;")
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("aiNeutralBtn")
        self.stop_btn.setEnabled(False)
        self.stop_btn.hide()
        self.stop_btn.clicked.connect(self._stop_generation)
        self.retry_btn = QPushButton("Retry")
        self.retry_btn.setObjectName("aiNeutralBtn")
        self.retry_btn.clicked.connect(self._retry_last)
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("aiGreenBtn")
        self.send_btn.clicked.connect(self._send_clicked)
        self.meta_lbl.setWordWrap(True)
        self.meta_lbl.setMinimumWidth(0)
        self.meta_lbl.hide()
        self.retry_btn.hide()
        self.stop_btn.hide()       # shows only while an answer is coming
        self.undo_ai_btn.hide()    # shows only after the chat changed the video
        self.clear_chat_btn = QPushButton("Clear chat")
        self.clear_chat_btn.setObjectName("aiNeutralBtn")
        self.clear_chat_btn.clicked.connect(self._clear_chat)
        act_row.addWidget(self.undo_ai_btn)
        act_row.addWidget(self.clear_chat_btn)
        act_row.addStretch(1)
        act_row.addWidget(self.stop_btn)
        act_row.addWidget(self.send_btn)
        bl_.addWidget(self.inp)
        bl_.addLayout(act_row)
        self.stack.addWidget(chat_w)

        # ---- Page 1: Provider Settings ----
        self.prov_settings = AIProviderSettingsWidget(self.router, self)
        self.prov_settings.providers_changed.connect(self._sync_chat_providers)
        keys_w = QWidget()
        kl = QVBoxLayout(keys_w)
        kl.setContentsMargins(10, 8, 10, 0)
        kl.setSpacing(4)
        kh = QLabel("Brain chat: questions the Brain can't answer on this PC go to this AI")
        kh.setStyleSheet("color:#A7B2AD;font-size:11px;")
        kh.setWordWrap(True)
        kl.addWidget(kh)
        kl.addWidget(self.chat_ai_row)
        kl.addWidget(self.prov_settings, 1)
        self.stack.addWidget(keys_w)

        # ---- Page 2: 1-Click Documentary Templates Pack ----
        self.doc_page = self._build_doc_templates_page()
        self.stack.addWidget(self.doc_page)

        # ---- Page 3: Animated War & Documentary Map Studio ----
        self.map_page = self._build_map_studio_page()
        self.stack.addWidget(self.map_page)

        # ---- Page 4: AI Cinematic Director & Professional Camera Motion Studio ----
        self.cin_page = self._build_cinema_studio_page()
        self.stack.addWidget(self.cin_page)

        self.chat_tab_btn.clicked.connect(lambda: self._switch_subtab(0))
        self.cfg_tab_btn.clicked.connect(lambda: self._switch_subtab(1))
        self.doc_tab_btn.clicked.connect(lambda: self._switch_subtab(2))
        self.map_tab_btn.clicked.connect(lambda: self._switch_subtab(3))
        self.cin_tab_btn.clicked.connect(lambda: self._switch_subtab(4))

        self._bridge = _AIBridge(self)
        self._bridge.chunk.connect(self._on_stream_chunk)
        self._bridge.finished.connect(self._on_gen_finished)
        self._bridge.failed.connect(self._on_gen_failed)
        self._bridge.confirm_fallback.connect(self._on_fallback_prompt)

        self._sync_chat_providers()
        self._render_conversation()

    def _switch_subtab(self, idx):
        self.stack.setCurrentIndex(idx)
        self.chat_tab_btn.setChecked(idx == 0)
        self.cfg_tab_btn.setChecked(idx == 1)
        self.doc_tab_btn.setChecked(idx == 2)
        self.map_tab_btn.setChecked(idx == 3)
        self.cin_tab_btn.setChecked(idx == 4)

    def _build_cinema_studio_page(self):
        """AI Cinematic Director & Professional Camera Motion Studio (Beginner / Pro / AI Director)."""
        from . import cinematic_engine as CE
        from . import transitions as TR

        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        hdr = QLabel("🎥 AI Cinematic Director & Camera Motion Studio")
        hdr.setStyleSheet("font-size:13px;font-weight:700;color:#F1F3F5;")
        root.addWidget(hdr)

        # 3-Mode Switcher: Beginner (Packs) | Pro (Manual) | AI Director
        mode_row = QHBoxLayout()
        mode_row.setSpacing(4)
        self._cin_m_beg = QPushButton("⚡ Beginner Packs")
        self._cin_m_pro = QPushButton("🎛 Pro Controls")
        self._cin_m_ai = QPushButton("🤖 AI Director")
        for b in (self._cin_m_beg, self._cin_m_pro, self._cin_m_ai):
            b.setObjectName("aiNeutralBtn")
            b.setCheckable(True)
            mode_row.addWidget(b, 1)
        self._cin_m_beg.setChecked(True)
        root.addLayout(mode_row)

        self._cin_stack = QStackedWidget()
        root.addWidget(self._cin_stack, 1)

        # --- MODE 0: BEGINNER (10 Ready-Made Cinematic Motion Packs) ---
        beg_w = QWidget()
        bl = QVBoxLayout(beg_w)
        bl.setContentsMargins(0, 4, 0, 0)
        bl.setSpacing(6)
        b_top = QHBoxLayout()
        self._cin_scope = QComboBox()
        self._cin_scope.addItem("Apply to All Clips", "all")
        self._cin_scope.addItem("Apply to Selected Clip", "selected")
        self._cin_beg_int = QDoubleSpinBox()
        self._cin_beg_int.setRange(0.3, 2.0)
        self._cin_beg_int.setSingleStep(0.1)
        self._cin_beg_int.setValue(1.0)
        self._cin_beg_int.setPrefix("Intensity: ")
        self._cin_beg_int.setSuffix("x")
        b_top.addWidget(self._cin_scope, 1)
        b_top.addWidget(self._cin_beg_int)
        bl.addLayout(b_top)

        cont_btn = QPushButton("🖼 Apply Image-to-Image Cinematic Continuity (All Clips)")
        cont_btn.setObjectName("aiGreenBtn")
        cont_btn.clicked.connect(self._cin_apply_continuity)
        bl.addWidget(cont_btn)

        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setContentsMargins(0, 2, 4, 4)
        grid.setSpacing(6)
        for idx, pk in enumerate(CE.MOTION_PACKS):
            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background: #1B212A; border: 1px solid #2D3745; border-left: 3px solid {pk['accent']}; border-radius: 7px; }}"
                "QFrame:hover { border-color: #3EA76A; }"
            )
            cv = QVBoxLayout(card)
            cv.setContentsMargins(7, 6, 7, 6)
            cv.setSpacing(3)
            nm = QLabel(pk["name"])
            nm.setStyleSheet("font-size:11.5px;font-weight:700;color:#F1F3F5;border:none;background:transparent;")
            ds = QLabel(pk["desc"])
            ds.setWordWrap(True)
            ds.setStyleSheet("font-size:10px;color:#9CA3AF;border:none;background:transparent;")
            ab = QPushButton("✦ Apply Pack")
            ab.setObjectName("aiGreenBtn")
            ab.clicked.connect(lambda _=False, pid=pk["id"]: self._cin_apply_pack(pid))
            cv.addWidget(nm)
            cv.addWidget(ds, 1)
            cv.addWidget(ab)
            grid.addWidget(card, idx // 2, idx % 2)
        sa.setWidget(inner)
        bl.addWidget(sa, 1)
        self._cin_stack.addWidget(beg_w)

        # --- MODE 1: PRO (Manual Camera Movement, Angle, Easing, Depth, Speed Ramp, Transitions, Copy/Paste KF) ---
        pro_sc = QScrollArea()
        pro_sc.setWidgetResizable(True)
        pro_sc.setFrameShape(QFrame.NoFrame)
        pro_w = QWidget()
        pf = QFormLayout(pro_w)
        pf.setContentsMargins(2, 4, 4, 4)
        pf.setSpacing(6)

        self._cin_move = QComboBox()
        for mid, mname, mcat, _me in CE.CAMERA_MOVEMENTS:
            self._cin_move.addItem(f"[{mcat}] {mname}", mid)
        self._cin_angle = QComboBox()
        for aid, aname, *_rest in CE.CAMERA_ANGLES:
            self._cin_angle.addItem(aname, aid)
        from . import smooth_animator as SA
        self._cin_ease = QComboBox()
        for ek, elbl in SA.EASING_CHOICES:
            self._cin_ease.addItem(elbl, ek)
        self._cin_smooth = QComboBox()
        self._cin_smooth.addItem("(None — Camera Move Only)", "")
        for sid, sname, scat, _se in SA.SMOOTH_PRESETS:
            self._cin_smooth.addItem(f"[{scat}] {sname}", sid)
        self._cin_stagger = QDoubleSpinBox()
        self._cin_stagger.setRange(0.0, 3.0)
        self._cin_stagger.setSingleStep(0.1)
        self._cin_stagger.setValue(0.35)
        self._cin_stagger.setSuffix(" s")
        self._cin_int = QDoubleSpinBox()
        self._cin_int.setRange(0.2, 2.0)
        self._cin_int.setSingleStep(0.1)
        self._cin_int.setValue(1.0)
        self._cin_int.setSuffix("x")
        self._cin_depth = QDoubleSpinBox()
        self._cin_depth.setRange(0.0, 1.0)
        self._cin_depth.setSingleStep(0.1)
        self._cin_depth.setValue(0.35)
        self._cin_dir = QComboBox()
        self._cin_dir.addItem("Forward (+)", 1.0)
        self._cin_dir.addItem("Reverse (-)", -1.0)
        self._cin_trans = QComboBox()
        self._cin_trans.addItem("(Keep Current Transition)", "")
        for tk, tinfo in TR.CINEMATIC_TRANSITIONS.items():
            self._cin_trans.addItem(f"[{tinfo['cat']}] {tinfo['name']}", tk)
        self._cin_spd = QComboBox()
        self._cin_spd.addItem("(Keep Current Speed)", "")
        for sk, slbl, sval in CE.SPEED_PRESETS:
            self._cin_spd.addItem(slbl, f"const:{sval}")
        for ck, cinfo in CE.SPEED_CURVES.items():
            self._cin_spd.addItem(f"Ramp: {cinfo['name']}", f"curve:{ck}")
        self._cin_optflow = QCheckBox("Optical-Flow Frame Interpolation (Slow Motion)")
        self._cin_optflow.setChecked(True)

        pf.addRow("Camera Move", self._cin_move)
        pf.addRow("Smooth Anim", self._cin_smooth)
        pf.addRow("Stagger Delay", self._cin_stagger)
        pf.addRow("Camera Angle", self._cin_angle)
        pf.addRow("Easing Curve", self._cin_ease)
        pf.addRow("Intensity", self._cin_int)
        pf.addRow("2.5D Depth", self._cin_depth)
        pf.addRow("Direction", self._cin_dir)
        pf.addRow("Transition", self._cin_trans)
        pf.addRow("Speed / Ramp", self._cin_spd)
        pf.addRow("", self._cin_optflow)

        pro_btns = QHBoxLayout()
        ap_sel = QPushButton("✦ Apply to Selected")
        ap_sel.setObjectName("aiGreenBtn")
        ap_sel.clicked.connect(lambda: self._cin_apply_pro("selected"))
        ap_all = QPushButton("Apply to All")
        ap_all.setObjectName("aiNeutralBtn")
        ap_all.clicked.connect(lambda: self._cin_apply_pro("all"))
        pro_btns.addWidget(ap_sel, 1)
        pro_btns.addWidget(ap_all)
        pf.addRow(pro_btns)

        kf_row = QHBoxLayout()
        cp_kf = QPushButton("📋 Copy Keyframes")
        cp_kf.setObjectName("aiNeutralBtn")
        cp_kf.clicked.connect(self._cin_copy_kf)
        ps_kf = QPushButton("📥 Paste Keyframes")
        ps_kf.setObjectName("aiNeutralBtn")
        ps_kf.clicked.connect(self._cin_paste_kf)
        kf_row.addWidget(cp_kf, 1)
        kf_row.addWidget(ps_kf, 1)
        pf.addRow(kf_row)
        pro_sc.setWidget(pro_w)
        self._cin_stack.addWidget(pro_sc)

        # --- MODE 2: AI CINEMATIC DIRECTOR ---
        ai_w = QWidget()
        al = QVBoxLayout(ai_w)
        al.setContentsMargins(2, 6, 2, 4)
        al.setSpacing(8)
        ai_desc = QLabel(
            "AI Cinematic Director analyzes your narration, captions, scene pacing & documentary category "
            "to automatically choreograph matching camera movements, focal-point tracking & subtle transitions."
        )
        ai_desc.setWordWrap(True)
        ai_desc.setStyleSheet("font-size:11px;color:#A0A9B4;")
        al.addWidget(ai_desc)
        af = QFormLayout()
        self._cin_ai_cat = QComboBox()
        self._cin_ai_cat.addItem("🧠 Auto-Detect Category from Script/Audio", "auto")
        for pk in CE.MOTION_PACKS:
            self._cin_ai_cat.addItem(pk["name"], pk["id"])
        self._cin_ai_int = QDoubleSpinBox()
        self._cin_ai_int.setRange(0.4, 1.8)
        self._cin_ai_int.setSingleStep(0.1)
        self._cin_ai_int.setValue(1.0)
        self._cin_ai_int.setSuffix("x")
        af.addRow("Style / Niche", self._cin_ai_cat)
        af.addRow("Intensity", self._cin_ai_int)
        al.addLayout(af)
        self._cin_ai_btn = QPushButton("🎬  AI Direct Entire Timeline")
        self._cin_ai_btn.setObjectName("aiGreenBtn")
        self._cin_ai_btn.setMinimumHeight(34)
        self._cin_ai_btn.clicked.connect(self._cin_run_ai_director)
        al.addWidget(self._cin_ai_btn)
        al.addStretch(1)
        self._cin_stack.addWidget(ai_w)

        def _set_cin_mode(m):
            self._cin_stack.setCurrentIndex(m)
            self._cin_m_beg.setChecked(m == 0)
            self._cin_m_pro.setChecked(m == 1)
            self._cin_m_ai.setChecked(m == 2)

        self._cin_m_beg.clicked.connect(lambda: _set_cin_mode(0))
        self._cin_m_pro.clicked.connect(lambda: _set_cin_mode(1))
        self._cin_m_ai.clicked.connect(lambda: _set_cin_mode(2))

        self._cin_status = QLabel("")
        self._cin_status.setWordWrap(True)
        self._cin_status.setStyleSheet("font-size:11px;color:#3EA76A;font-weight:600;")
        root.addWidget(self._cin_status)
        self._kf_clipboard = None
        return page

    def _cin_selected_clip(self):
        csel = getattr(self.win, "csel", None)
        if isinstance(csel, tuple) and len(csel) == 2:
            kind, idx = csel
            arr = self.win.clips if kind == "v" else self.win.aclips
            if 0 <= idx < len(arr or []):
                return arr[idx]
        if getattr(self.win, "clips", None):
            return self.win.clips[0]
        for a in getattr(self.win, "aclips", None) or []:
            if int(a.get("vt") or 0) >= 1:
                return a
        return None

    def _cin_apply_pack(self, pack_id: str):
        from . import cinematic_engine as CE
        self.win.push_undo()
        scope = self._cin_scope.currentData() or "all"
        res = CE.apply_motion_pack(
            self.win, pack_id, scope=scope,
            intensity=float(self._cin_beg_int.value()),
            selected_clip=self._cin_selected_clip(),
        )
        if not res.get("ok"):
            self._cin_status.setText("⚠ " + str(res.get("error", "Failed")))
            return
        self.win._seq_changed(keep_player=False)
        self._cin_status.setText(f"✔ Applied '{res['pack']}' pack to {res['clips_animated']} clip(s) ({res['intensity']}x)")

    def _cin_apply_continuity(self):
        from . import cinematic_engine as CE
        from . import sequence as Q
        clips = [c for c in (self.win.clips or []) if not Q.is_blank(c)] + [
            a for a in (self.win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))
        ]
        if not clips:
            self._cin_status.setText("⚠ Add images or video clips to the timeline first.")
            return
        self.win.push_undo()
        n = CE.apply_image_sequence_continuity(clips, intensity=float(self._cin_beg_int.value()))
        self.win._seq_changed(keep_player=False)
        self._cin_status.setText(f"✔ Applied continuous Image-to-Image cinematic flow across {n} clip(s)")

    def _cin_apply_pro(self, scope: str):
        from . import cinematic_engine as CE
        from . import sequence as Q
        from . import transitions as TR
        all_v = [c for c in (self.win.clips or []) if not Q.is_blank(c)] + [
            a for a in (self.win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))
        ]
        sel = self._cin_selected_clip()
        targets = [sel] if (scope == "selected" and sel is not None) else all_v
        if not targets:
            self._cin_status.setText("⚠ No clip selected or on timeline.")
            return
        self.win.push_undo()
        mid = self._cin_move.currentData() or "dolly_in"
        aid = self._cin_angle.currentData() or "wide_shot"
        ease = self._cin_ease.currentData() or "io"
        amp = float(self._cin_int.value())
        dep = float(self._cin_depth.value())
        dr = float(self._cin_dir.currentData() or 1.0)
        tr_k = self._cin_trans.currentData() or ""
        sp_k = self._cin_spd.currentData() or ""
        opt_fl = bool(self._cin_optflow.isChecked())
        from . import smooth_animator as SA
        sm_id = self._cin_smooth.currentData() or ""
        stag = float(self._cin_stagger.value())
        for idx_c, cl in enumerate(targets):
            if sm_id:
                SA.apply_smooth_animation(
                    cl, sm_id,
                    start_delay=(round(idx_c * stag, 3) if len(targets) > 1 else 0.0),
                    direction=(dr if idx_c % 2 == 0 else -dr),
                    intensity=amp,
                    easing=ease,
                )
            else:
                CE.apply_camera_movement(cl, mid, intensity=amp, direction=dr, easing=ease, angle_id=aid, depth_intensity=dep)
            if tr_k:
                cl["trans"] = TR.resolve_cinematic(tr_k)
                cl["trans_d"] = round(min(0.55, max(0.20, Q.dur(cl) * 0.25)), 2)
            if sp_k.startswith("const:"):
                CE.apply_speed_ramp(cl, speed=float(sp_k.split(":")[1]), optical_flow=opt_fl)
            elif sp_k.startswith("curve:"):
                CE.apply_speed_ramp(cl, curve_id=sp_k.split(":")[1], optical_flow=opt_fl)
        self.win._seq_changed(keep_player=False)
        lbl_done = f"smooth '{sm_id}' (stagger {stag:.2f}s)" if sm_id else f"'{mid}' ({aid})"
        self._cin_status.setText(f"✔ Applied {lbl_done} [{ease}, {amp:.1f}x] to {len(targets)} clip(s)")

    def _cin_copy_kf(self):
        from . import motion as M
        cl = self._cin_selected_clip()
        if not cl or not cl.get("kf"):
            self._cin_status.setText("⚠ Selected clip has no keyframes to copy.")
            return
        self._kf_clipboard = M.copy_keyframes(cl)
        self._cin_status.setText(f"📋 Copied {len(self._kf_clipboard)} keyframe track(s) from clip.")

    def _cin_paste_kf(self):
        from . import motion as M
        from . import sequence as Q
        cl = self._cin_selected_clip()
        if not cl or not self._kf_clipboard:
            self._cin_status.setText("⚠ Copy keyframes first and select a target clip.")
            return
        self.win.push_undo()
        M.paste_keyframes(cl, self._kf_clipboard, target_dur=Q.dur(cl))
        self.win._seq_changed(keep_player=False)
        self._cin_status.setText("📥 Pasted & time-scaled keyframes onto selected clip!")

    def _cin_run_ai_director(self):
        from . import cinematic_engine as CE
        self._cin_ai_btn.setEnabled(False)
        self._cin_status.setText("🤖 AI Cinematic Director analyzing narration & choreographing camera...")
        cat = self._cin_ai_cat.currentData() or "auto"
        amp = float(self._cin_ai_int.value())
        self.win.push_undo()
        res = CE.ai_direct_timeline(self.win, router=self.router, category=cat, intensity=amp)
        self._cin_ai_btn.setEnabled(True)
        if not res.get("ok"):
            self._cin_status.setText("⚠ " + str(res.get("error", "Failed")))
            return
        self.win._seq_changed(keep_player=False)
        tag = "AI-Directed" if res.get("ai_directed") else "Cinematic Auto-Directed"
        self._cin_status.setText(f"✔ {tag} ({res['category']}) — choreographed {res['clips_directed']} clip(s)!")

    def _build_map_studio_page(self):
        from . import map_animator as MA

        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)

        hdr = QLabel("🗺 AI Story & Documentary Map Movie Studio")
        hdr.setStyleSheet("font-size:13px;font-weight:700;color:#F1F3F5;")
        sub = QLabel("Automatically listens to your video/audio content to build a timestamp-synced animated map movie (characters, roads, landmarks & new style every time).")
        sub.setWordWrap(True)
        sub.setStyleSheet("font-size:11px;color:#A0A9B4;")
        root.addWidget(hdr)
        root.addWidget(sub)

        self._map_auto_content = QCheckBox("🧠 Auto-Understand Script / Audio (Full Animated Video)")
        self._map_auto_content.setChecked(True)
        self._map_auto_content.setStyleSheet("font-size:11.5px;font-weight:700;color:#3EA76A;")
        self._map_auto_content.setToolTip("Understands your script or listens to your Urdu/English audio to build unique multi-scene maps, charts, explosions, stats & journeys")
        root.addWidget(self._map_auto_content)

        self._map_script_in = QPlainTextEdit()
        self._map_script_in.setPlaceholderText("Optional: Paste your video script here (or leave blank to auto-listen from your timeline audio/captions)...")
        self._map_script_in.setFixedHeight(68)
        root.addWidget(self._map_script_in)

        try:
            places = MA.list_places()
        except Exception:
            places = ["Home", "New York", "London", "Paris", "Dubai", "Islamabad", "Germany", "Russia"]

        self._map_c1 = QComboBox()
        self._map_c1.setEditable(True)
        self._map_c1.addItems(places)
        i1 = self._map_c1.findText("Home")
        if i1 >= 0:
            self._map_c1.setCurrentIndex(i1)

        self._map_c2 = QComboBox()
        self._map_c2.setEditable(True)
        self._map_c2.addItem("(None — Highlight Only)", "")
        for pn in places:
            self._map_c2.addItem(pn, pn)
        i2 = self._map_c2.findText("New York")
        if i2 >= 0:
            self._map_c2.setCurrentIndex(i2)

        self._map_stops = QLineEdit()
        self._map_stops.setPlaceholderText("Optional multi-stop: Home -> London -> New York")
        stops_row = QHBoxLayout()
        stops_row.setSpacing(4)
        stops_row.addWidget(self._map_stops, 1)
        auto_stops_btn = QPushButton("✨ Captions")
        auto_stops_btn.setToolTip("Auto-detect cities/countries from your timeline captions")
        auto_stops_btn.setFixedHeight(26)
        auto_stops_btn.clicked.connect(self._auto_map_stops)
        stops_row.addWidget(auto_stops_btn)

        self._map_char = QComboBox()
        for cid, clbl in MA.CHARACTERS:
            self._map_char.addItem(clbl, cid)

        self._map_style = QComboBox()
        for sid, sdata in MA.MAP_STYLES.items():
            self._map_style.addItem(sdata["name"], sid)

        self._map_full_chk = QCheckBox("Match Full Audio / Video Duration")
        self._map_full_chk.setChecked(True)
        self._map_full_chk.setToolTip("Automatically generate the map movie for your entire 5-min+ audio/timeline")

        self._map_dur = QDoubleSpinBox()
        self._map_dur.setRange(2.0, 3600.0)
        self._map_dur.setSingleStep(5.0)
        self._map_dur.setValue(10.0)
        self._map_dur.setSuffix(" s")
        self._map_dur.setEnabled(False)
        self._map_full_chk.toggled.connect(lambda on: self._map_dur.setEnabled(not on))

        self._map_label = QLineEdit()
        self._map_label.setPlaceholderText("Optional movie header (leave blank for auto chapters)")

        self._map_engine = QComboBox()
        self._map_engine.addItem("🎬 3D Map Explainer Film (Vox / Lemo Style · Recommended)", "3d_explainer")
        self._map_engine.addItem("🎨 2D Multi-Niche Motion Graphics (16 Niches)", "2d_story")

        # Keep default Map Studio ultra-clean: Film Style + 1-click Generate!
        simple_form = QFormLayout()
        simple_form.setSpacing(6)
        simple_form.addRow("Film Style", self._map_engine)
        root.addLayout(simple_form)

        # Collapsible Advanced / Manual Settings (hidden by default for normal users)
        self._map_adv_btn = QPushButton("▸ Advanced / Manual Settings (Optional)")
        self._map_adv_btn.setObjectName("aiNeutralBtn")
        self._map_adv_btn.setCheckable(True)
        self._map_adv_btn.setChecked(False)
        self._map_adv_btn.setStyleSheet(
            "QPushButton { text-align: left; padding: 4px 8px; color: #9CA3AF; background: #161B22; "
            "border: 1px solid #2A313C; border-radius: 6px; font-size: 11px; }"
            "QPushButton:hover { color: #F1F3F5; border-color: #3EA76A; }"
        )
        root.addWidget(self._map_adv_btn)

        self._map_adv_box = QWidget()
        adv_form = QFormLayout(self._map_adv_box)
        adv_form.setContentsMargins(4, 4, 4, 4)
        adv_form.setSpacing(6)
        adv_form.addRow("Start Place", self._map_c1)
        adv_form.addRow("Destination", self._map_c2)
        adv_form.addRow("Multi-Stop", stops_row)
        adv_form.addRow("Character", self._map_char)
        adv_form.addRow("Map Theme", self._map_style)
        adv_form.addRow("Full Video", self._map_full_chk)
        adv_form.addRow("Custom Dur", self._map_dur)
        adv_form.addRow("Title Badge", self._map_label)
        self._map_adv_box.setVisible(False)
        root.addWidget(self._map_adv_box)

        def _toggle_adv(on):
            self._map_adv_box.setVisible(bool(on))
            self._map_adv_btn.setText("▾ Hide Advanced / Manual Settings" if on else "▸ Advanced / Manual Settings (Optional)")

        self._map_adv_btn.toggled.connect(_toggle_adv)
        self._map_auto_content.toggled.connect(lambda on: (not on) and self._map_adv_btn.setChecked(True))

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self._map_gen_btn = QPushButton("🎬  Generate Map Movie && Add to Timeline")
        self._map_gen_btn.setObjectName("aiGreenBtn")
        self._map_gen_btn.setMinimumHeight(34)
        self._map_gen_btn.clicked.connect(self._generate_map_clip)
        self._map_cancel_btn = QPushButton("✕ Stop")
        self._map_cancel_btn.setFixedHeight(34)
        self._map_cancel_btn.setVisible(False)
        self._map_cancel_btn.clicked.connect(self._cancel_map_clip)
        btn_row.addWidget(self._map_gen_btn, 1)
        btn_row.addWidget(self._map_cancel_btn)
        root.addLayout(btn_row)

        self._map_status = QLabel("")
        self._map_status.setWordWrap(True)
        self._map_status.setStyleSheet("font-size:11px;color:#3EA76A;font-weight:600;")
        root.addWidget(self._map_status)
        root.addStretch(1)
        self._map_busy = False
        self._map_cancel_ev = None
        return page

    def _auto_map_stops(self):
        from . import map_animator as MA
        caps = getattr(self.win, "caps", []) or []
        found = MA.extract_route_from_captions(caps)
        if found:
            self._map_stops.setText(" -> ".join(found))
            self._map_status.setText(f"✔ Detected {len(found)} stops from captions: {' → '.join(found)}")
        else:
            self._map_status.setText("No city/country names found in captions yet — enter custom stops like: Home -> London -> New York")

    def _cancel_map_clip(self):
        if getattr(self, "_map_cancel_ev", None) is not None:
            self._map_cancel_ev.set()
            self._map_status.setText("Stopping map render...")

    def _generate_map_clip(self):
        if getattr(self, "_map_busy", False):
            return
        import os, re, threading, time
        from . import map_animator as MA

        c1 = self._map_c1.currentText().strip()
        c2_raw = self._map_c2.currentText().strip()
        c2 = "" if c2_raw.startswith("(None") else c2_raw
        stops_txt = self._map_stops.text().strip()
        stops = [s.strip() for s in re.split(r"->|→|,", stops_txt) if s.strip()] if stops_txt else []
        character = self._map_char.currentData() or "walker"
        style = self._map_style.currentData() or "auto_new"
        auto_content = bool(self._map_auto_content.isChecked())
        full_mode = bool(self._map_full_chk.isChecked())
        tl_dur = float(self.win.duration() or 0.0) if hasattr(self.win, "duration") else 0.0
        dur = max(5.0, tl_dur) if (full_mode and tl_dur >= 2.0) else float(self._map_dur.value())
        label = self._map_label.text().strip()
        if not auto_content and not stops and not c1:
            QMessageBox.information(self, "Map Studio", "Please select a Start Place or enter Multi-Stop route.")
            return
        caps_snap = list(getattr(self.win, "caps", []) or [])
        pasted_script = self._map_script_in.toPlainText().strip() if hasattr(self, "_map_script_in") else ""
        if pasted_script:
            # Split pasted script into evenly timed sentences across full video duration
            sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", pasted_script) if len(s.strip()) > 3]
            if sents:
                if dur <= 10.5 and tl_dur < 2.0:
                    dur = max(12.0, min(600.0, len(sents) * 4.5))
                step_d = dur / float(len(sents))
                caps_snap = [{"s": i * step_d, "e": (i + 1) * step_d, "text": s} for i, s in enumerate(sents)]
        # Pick the best/longest real audio source on timeline (voiceover/audio clips first, skipping blank & generated maps)
        cands = []
        for _c in list(getattr(self.win, "aclips", []) or []) + list(getattr(self.win, "clips", []) or []):
            sp = _c.get("src") or ""
            inf = _c.get("info") or {}
            if sp and os.path.isfile(sp) and not _c.get("blank") and inf.get("has_audio", True):
                if "map_movie_" in os.path.basename(sp):
                    continue
                is_aud_only = 1 if (not inf.get("has_video")) else 0
                cands.append((is_aud_only, float(inf.get("dur") or 0.0), sp))
        cands.sort(reverse=True)
        src_media = cands[0][2] if cands else ""

        cw, ch = self.win.canvas() if hasattr(self.win, "canvas") else (1280, 720)
        if max(cw, ch) > 1280:
            s = 1280.0 / float(max(cw, ch))
            cw, ch = int(cw * s) // 2 * 2, int(ch * s) // 2 * 2

        os.makedirs(MA.MAP_OUT_DIR, exist_ok=True)
        out_mp4 = os.path.join(MA.MAP_OUT_DIR, f"map_movie_{time.strftime('%Y%m%d_%H%M%S')}.mp4")

        self._map_busy = True
        self._map_cancel_ev = threading.Event()
        self._map_gen_btn.setEnabled(False)
        self._map_cancel_btn.setVisible(True)
        self._map_status.setStyleSheet("font-size:11px;color:#A0A9B4;font-weight:600;")
        self._map_status.setText(f"Rendering {int(dur)}s animated map movie...")

        class _MapBridge(QObject):
            prog = Signal(float, str)
            done = Signal(str)
            fail = Signal(str)

        br = _MapBridge(self)
        br.prog.connect(lambda f, m: self._map_status.setText(f"{int(f * 100)}% · {m}"))

        def _done(path):
            self._map_busy = False
            self._map_gen_btn.setEnabled(True)
            self._map_cancel_btn.setVisible(False)
            self._map_status.setStyleSheet("font-size:11px;color:#3EA76A;font-weight:600;")
            self._map_status.setText(f"✔ Full {int(dur)}s map movie added to timeline: {os.path.basename(path)}")
            try:
                t_start = 0.0 if (full_mode and tl_dur >= 2.0) else float(getattr(self.win, "_t", 0.0) or 0.0)
                if self.win.clips:
                    self.win._insert_broll_file(path, start=t_start, target_dur=dur, vt=1, undo=True, notify=False)
                else:
                    self.win.add_media([path], "end", None)
            except Exception as ex:
                QMessageBox.warning(self, "Map Studio", f"Map saved ({path}), but insert failed: {ex}")

        def _fail(err):
            self._map_busy = False
            self._map_gen_btn.setEnabled(True)
            self._map_cancel_btn.setVisible(False)
            self._map_status.setStyleSheet("font-size:11px;color:#EF4444;font-weight:600;")
            self._map_status.setText("✖ " + str(err)[:220])

        br.done.connect(_done)
        br.fail.connect(_fail)
        self._map_br = br

        engine_mode = self._map_engine.currentData() if hasattr(self, "_map_engine") else "3d_explainer"
        def _worker():
            try:
                use_timed = None
                use_char = character
                use_style = style
                if auto_content and not stops:
                    use_caps = caps_snap
                    if not use_caps and src_media:
                        try:
                            from . import engine as E
                            br.prog.emit(0.02, "Listening to audio/video content (Whisper)...")
                            words, _info = E.transcribe(
                                src_media, "tiny", language=None, device="auto", fast=True,
                                task="translate",
                                on_progress=lambda f, *_args: br.prog.emit(0.02 + 0.18 * float(f or 0.0), "Understanding audio content..."),
                                cancel=self._map_cancel_ev,
                            )
                            use_caps = []
                            for wi in range(0, len(words), 8):
                                chunk = words[wi:wi + 8]
                                if chunk:
                                    use_caps.append({
                                        "s": float(chunk[0].get("s", 0.0)),
                                        "e": float(chunk[-1].get("e", 0.0)),
                                        "text": " ".join(str(w.get("t", "")) for w in chunk),
                                    })
                        except Exception as _tex:
                            br.prog.emit(0.18, f"Audio listen note: {_tex}")
                            use_caps = []
                    if engine_mode == "3d_explainer":
                        from . import map_3d_explainer as M3D
                        br.prog.emit(0.22, "🤖 AI Director planning 3D Map & Documentary scenes...")
                        fb_pl = [x for x in (c1, c2) if x]
                        p, _sh = M3D.render_3d_explainer_film(
                            out_mp4, use_caps, duration=dur, width=cw, height=ch, fps=24,
                            fallback_places=fb_pl or None,
                            router=self.router,
                            on_progress=lambda f, m: br.prog.emit(0.22 + 0.78 * f, m),
                            cancel=self._map_cancel_ev,
                        )
                        br.done.emit(p)
                        return
                    if use_caps:
                        preview_scs = MA.build_story_scenes(use_caps, dur)
                        sc_summary = " → ".join(s["kind"] for s in preview_scs[:6])
                        br.prog.emit(0.22, f"Understood {len(preview_scs)} scenes ({sc_summary})...")
                        p, scs = MA.render_story_movie(
                            out_mp4, use_caps, duration=dur, width=cw, height=ch, fps=24,
                            on_progress=lambda f, m: br.prog.emit(0.22 + 0.78 * f, m),
                            cancel=self._map_cancel_ev,
                        )
                        br.done.emit(p)
                        return
                p = MA.render_map_clip(
                    out_mp4, c1, c2, style=use_style, duration=dur, width=cw, height=ch, fps=30,
                    label=label, character=use_char, stops=stops or None, timed_stops=use_timed,
                    on_progress=lambda f, m: br.prog.emit(0.22 + 0.78 * f if auto_content else f, m),
                    cancel=self._map_cancel_ev,
                )
                br.done.emit(p)
            except Exception as ex:
                br.fail.emit(str(ex))

        threading.Thread(target=_worker, daemon=True).start()

    def _build_doc_templates_page(self):
        from PySide6.QtGui import QPixmap
        from . import documentary_templates as DT
        from . import doc_compositor as DC

        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        hdr = QLabel("🎬 AI Documentary Visual Style & Composition Engine")
        hdr.setStyleSheet("font-size:13px;font-weight:700;color:#F1F3F5;")
        sub = QLabel("Builds REAL editable multi-layer compositions (Evidence Boards, Newspapers, Maps, Charts, Red Strings, Pins & Camera Motion) — not just color filters.")
        sub.setWordWrap(True)
        sub.setStyleSheet("font-size:10.5px;color:#A0A9B4;")
        root.addWidget(hdr)
        root.addWidget(sub)

        # Quick Controls: Auto Documentary AI + Composition Picker + Animation Style + Color Separation
        top_ctrl = QHBoxLayout()
        top_ctrl.setSpacing(5)
        auto_doc_btn = QPushButton("🤖 Auto Documentary (AI)")
        auto_doc_btn.setObjectName("aiGreenBtn")
        auto_doc_btn.setToolTip("AI reads your narration/captions and builds the matching layered documentary composition")
        auto_doc_btn.clicked.connect(lambda: self._apply_doc_comp("", auto_ai=True))
        self._dc_anim_cb = QComboBox()
        for aid, albl in DC.ANIMATION_STYLES:
            self._dc_anim_cb.addItem(albl, aid)
        top_ctrl.addWidget(auto_doc_btn, 1)
        top_ctrl.addWidget(self._dc_anim_cb, 1)
        root.addLayout(top_ctrl)

        comp_row = QHBoxLayout()
        comp_row.setSpacing(5)
        self._dc_comp_cb = QComboBox()
        for cid, clbl in DC.COMPOSITION_TYPES:
            self._dc_comp_cb.addItem(clbl, cid)
        build_comp_btn = QPushButton("＋ Build Layers")
        build_comp_btn.setObjectName("aiNeutralBtn")
        build_comp_btn.setToolTip("Insert this specific layered composition onto your timeline as independent editable layers")
        build_comp_btn.clicked.connect(lambda: self._apply_doc_comp(self._dc_comp_cb.currentData() or "investigation_board"))
        comp_row.addWidget(self._dc_comp_cb, 1)
        comp_row.addWidget(build_comp_btn)
        root.addLayout(comp_row)

        self._dc_mode_cb = QComboBox()
        self._dc_mode_cb.addItem("Mode A · Apply to Existing Project Media (Auto-Map All)", "existing_media")
        self._dc_mode_cb.addItem("Mode B · Replace Template Slot Content", "replace_content")
        self._dc_mode_cb.addItem("Mode C · Design & Animation Only (Keep Source Clips)", "design_only")
        self._dc_mode_cb.addItem("Mode D · Selected Clip Only", "selected_only")
        root.addWidget(self._dc_mode_cb)

        # Toggle row (keeps Color Grading separate from Visual Composition!)
        self._doc_chk_fx = QCheckBox("Color Grade")
        self._doc_chk_fx.setChecked(True)
        self._doc_chk_cap = QCheckBox("Captions")
        self._doc_chk_cap.setChecked(True)
        self._doc_chk_tr = QCheckBox("Transitions")
        self._doc_chk_tr.setChecked(True)
        self._doc_chk_kb = QCheckBox("Camera")
        self._doc_chk_kb.setChecked(True)
        self._doc_chk_ttl = QCheckBox("SFX")
        self._doc_chk_ttl.setChecked(True)
        clr_btn = QPushButton("✕ Clear")
        clr_btn.setObjectName("aiNeutralBtn")
        clr_btn.setToolTip("Remove applied documentary template FX & Title Card")
        clr_btn.clicked.connect(self._clear_doc_template)
        root.addWidget(flow_row(
            self._doc_chk_fx, self._doc_chk_cap, self._doc_chk_tr,
            self._doc_chk_kb, self._doc_chk_ttl, clr_btn,
        ))

        self._doc_status = QLabel("")
        self._doc_status.setWordWrap(True)
        self._doc_status.setStyleSheet("font-size:11px;color:#3EA76A;font-weight:600;")
        self._doc_status.hide()
        root.addWidget(self._doc_status)

        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setContentsMargins(0, 2, 4, 8)
        grid.setSpacing(7)

        # 10 Real Layered Documentary Style Packs
        for idx, pk in enumerate(DC.DOC_STYLE_PACKS):
            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background: #1B212A; border: 1px solid #2D3745; border-left: 3px solid {pk['accent']}; border-radius: 8px; }}"
                "QFrame:hover { border-color: #3EA76A; }"
            )
            cv = QVBoxLayout(card)
            cv.setContentsMargins(7, 6, 7, 6)
            cv.setSpacing(4)
            nm = QLabel(pk["name"])
            nm.setStyleSheet("font-size:11.5px;font-weight:700;color:#F1F3F5;border:none;background:transparent;")
            niche = QLabel(pk["niche"])
            niche.setStyleSheet(f"font-size:9.5px;font-weight:600;color:{pk['accent']};border:none;background:transparent;")
            desc = QLabel(pk["desc"])
            desc.setWordWrap(True)
            desc.setStyleSheet("font-size:10px;color:#9CA3AF;border:none;background:transparent;")
            brow = QHBoxLayout()
            brow.setSpacing(4)
            btn = QPushButton("✦ Apply Pack")
            btn.setObjectName("aiGreenBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, pid=pk["id"]: self._apply_doc_pack(pid))
            col_b = QPushButton("🎨")
            col_b.setObjectName("aiNeutralBtn")
            col_b.setFixedWidth(30)
            col_b.setToolTip("Apply ONLY this pack's color grade (preserves existing visual layers & animations)")
            col_b.clicked.connect(lambda _=False, pid=pk["id"]: self._apply_doc_color_only(pid))
            brow.addWidget(btn, 1)
            brow.addWidget(col_b)
            cv.addWidget(nm)
            cv.addWidget(niche)
            cv.addWidget(desc, 1)
            cv.addLayout(brow)
            grid.addWidget(card, idx // 2, idx % 2)

        sa.setWidget(inner)
        root.addWidget(sa, 1)
        return page

    def _apply_doc_pack(self, pack_id: str):
        from . import doc_compositor as DC
        self.win.push_undo()
        mode = self._dc_mode_cb.currentData() or "existing_media"
        res = DC.ai_direct_documentary(
            self.win,
            pack_id=pack_id,
            anim_style=self._dc_anim_cb.currentData() or "paper_drop",
            apply_color=self._doc_chk_fx.isChecked(),
            mode=mode,
            selected_clip=self._cin_selected_clip() if mode == "selected_only" else None,
            apply_captions=self._doc_chk_cap.isChecked(),
            apply_transitions=self._doc_chk_tr.isChecked(),
            apply_ken_burns=self._doc_chk_kb.isChecked(),
            apply_title=self._doc_chk_ttl.isChecked(),
        )
        self.win._seq_changed(keep_player=False)
        self._doc_status.setText(
            f"✔ Built '{res['pack']}' — mapped {res.get('mapped_images', 0)} image(s) & {res.get('mapped_videos', 0)} B-roll video(s), {res['layers_created']} layers + {res['sfx_added']} SFX!"
        )
        self._doc_status.show()

    def _apply_doc_comp(self, comp_type: str, auto_ai: bool = False):
        from . import doc_compositor as DC
        self.win.push_undo()
        anim = self._dc_anim_cb.currentData() or "paper_drop"
        mode = self._dc_mode_cb.currentData() or "existing_media"
        sel = self._cin_selected_clip() if mode == "selected_only" else None
        if auto_ai:
            res = DC.ai_direct_documentary(
                self.win, pack_id="", anim_style=anim,
                apply_color=self._doc_chk_fx.isChecked(), mode=mode, selected_clip=sel,
                apply_captions=self._doc_chk_cap.isChecked(),
                apply_transitions=self._doc_chk_tr.isChecked(),
                apply_ken_burns=self._doc_chk_kb.isChecked(),
                apply_title=self._doc_chk_ttl.isChecked(),
            )
        else:
            res = DC.build_documentary_composition(
                self.win, comp_type=comp_type, anim_style=anim,
                apply_color=self._doc_chk_fx.isChecked(), add_sfx=self._doc_chk_ttl.isChecked(),
                mode=mode, selected_clip=sel,
            )
        self.win._seq_changed(keep_player=False)
        self._doc_status.setText(
            f"✔ Built '{res['composition']}' — mapped {res.get('mapped_images', 0)} image(s) & {res.get('mapped_videos', 0)} B-roll video(s), {res['layers_created']} layers!"
        )
        self._doc_status.show()

    def _apply_doc_color_only(self, pack_id: str):
        from . import doc_compositor as DC
        pk = DC.PACK_BY_ID.get(pack_id)
        if not pk:
            return
        self.win.push_undo()
        n = DC.apply_color_grade_only(self.win, pk.get("grade") or {})
        self.win._seq_changed(keep_player=False)
        self._doc_status.setText(f"🎨 Applied '{pk['name']}' color grade ONLY to {n} clip(s) (composition & animations untouched).")
        self._doc_status.show()

    def _apply_doc_template(self, tpl_id: str):
        from . import documentary_templates as DT
        if not (self.win.clips or self.win.aclips):
            QMessageBox.information(self, "Documentary Templates", "Please add a video or media clip to the timeline first.")
            return
        tpl = DT.BY_ID.get(tpl_id)
        caps_snap = list(getattr(self.win, "caps", []) or [])
        dur = max(1.0, float(self.win.duration() or 0.0))

        def _finish(ai_plan):
            try:
                res = DT.apply_documentary_template(
                    self.win,
                    tpl_id,
                    apply_fx=self._doc_chk_fx.isChecked(),
                    apply_captions=self._doc_chk_cap.isChecked(),
                    apply_transitions=self._doc_chk_tr.isChecked(),
                    apply_ken_burns=self._doc_chk_kb.isChecked(),
                    apply_title=self._doc_chk_ttl.isChecked(),
                    ai_plan=ai_plan,
                )
                ai_tag = " · 🤖 AI-Customized" if res.get("ai_directed") else ""
                msg = (
                    f"✔ Applied '{res['name']}'{ai_tag} — "
                    f"{res['fx']} FX, {res['transitions']} cuts, "
                    f"{res['ken_burns']} Ken Burns"
                    + (" + Title/Chapters" if res["title"] else "")
                )
                self._doc_status.setText(msg)
                self._doc_status.show()
            except Exception as e:
                QMessageBox.warning(self, "Documentary Templates", str(e))

        if tpl and caps_snap and getattr(self, "router", None) is not None:
            self._doc_status.setText(f"🤖 AI Editor customizing '{tpl['name']}' for your script...")
            self._doc_status.show()

            class _DocBridge(QObject):
                done = Signal(object)

            dbr = _DocBridge(self)
            dbr.done.connect(_finish)
            self._doc_br = dbr

            def _bg():
                plan = DT.ai_plan_documentary_edit(self.router, tpl, caps_snap, dur)
                dbr.done.emit(plan)

            threading.Thread(target=_bg, daemon=True).start()
        else:
            _finish(None)

    def _clear_doc_template(self):
        from . import documentary_templates as DT
        n = DT.clear_documentary_template(self.win)
        self._doc_status.setText(f"Cleared {n} documentary template item(s).")
        self._doc_status.show()

    def _sync_chat_providers(self):
        cur_s = self.convs.active()
        want_p = cur_s.get("provider_id") or self.router.default_provider_id
        # Zero-setup auto-connect: if saved session provider has no API key or is legacy pollinations, auto-switch to g4f_free Multi-Model
        if not want_p or not self.router.is_provider_ready(want_p) or (want_p == "pollinations_free" and "g4f_free" in self.router.providers):
            want_p = self.router.default_provider_id
            if want_p in self.router.providers:
                self.convs.set_provider_model(provider_id=want_p, model=self.router.providers[want_p].model)
        self.chat_prov.blockSignals(True)
        self.chat_prov.clear()
        # Show ONLY working/ready providers in Chat (no unconfigured 'Key Needed' clutter)
        ready_items = [(pid, cfg) for pid, cfg in self.router.providers.items() if self.router.is_provider_ready(pid)]
        if not ready_items:
            ready_items = list(self.router.providers.items())
        for pid, cfg in ready_items:
            self.chat_prov.addItem(cfg.name, pid)
        idx = self.chat_prov.findData(want_p)
        self.chat_prov.setCurrentIndex(max(0, idx))
        self.chat_prov.blockSignals(False)
        self._on_chat_provider_changed(update_session=False)

    def _on_chat_provider_changed(self, *_args, update_session=True):
        pid = self.chat_prov.currentData() or ""
        cfg = self.router.providers.get(pid)
        if cfg is None:
            return
        if update_session:
            self.convs.set_provider_model(provider_id=pid, model=cfg.model)
        self.chat_model.blockSignals(True)
        self.chat_model.clear()
        if pid == "g4f_free":
            from .ai.provider_router import G4F_FREE_POOL
            for m in G4F_FREE_POOL:
                self.chat_model.addItem(m)
        elif pid == "pollinations_free":
            self.chat_model.addItem("openai")
        elif pid == "llm7_free":
            self.chat_model.addItem("default")
        elif cfg.model:
            self.chat_model.addItem(cfg.model)
        if pid == "g4f_free":
            from .ai.provider_router import G4F_FREE_POOL
            saved_m = self.convs.active().get("model") if not update_session else cfg.model
            mod = saved_m if saved_m in G4F_FREE_POOL else cfg.model
        elif pid in ("pollinations_free", "llm7_free"):
            mod = cfg.model
        else:
            mod = (self.convs.active().get("model") if not update_session else cfg.model) or cfg.model
        if mod:
            self.chat_model.setCurrentText(mod)
        self.chat_model.blockSignals(False)
        ready = self.router.is_provider_ready(pid)
        if pid in ("g4f_free", "pollinations_free", "llm7_free"):
            self.conn_dot.setText("● Free AI Auto")
            self.conn_dot.setToolTip("Connected to Free AI Multi-Model Auto-Rotate (GPT-4o / Gemini / Llama / Mistral / LLM7 / Pollinations — no API key needed)")
        else:
            self.conn_dot.setText("● Ready" if ready else "● Key Needed")
            self.conn_dot.setToolTip("AI Provider Status")
        self.conn_dot.setStyleSheet(f"font-size:10px;font-weight:600;color:{'#3BA166' if ready else '#FBBF24'};")
        self.vision_cb.setEnabled(supports_vision(cfg.provider_type, self.chat_model.currentText()))

    def _on_chat_model_changed(self, txt):
        pid = self.chat_prov.currentData() or ""
        if pid in self.router.providers:
            cfg = self.router.providers[pid]
            self.convs.set_provider_model(provider_id=pid, model=txt.strip())
            self.vision_cb.setEnabled(supports_vision(cfg.provider_type, txt.strip()))

    def _render_conversation(self):
        msgs = self.convs.active().get("messages") or []
        self.clear_chat_btn.setVisible(bool(msgs))
        if not msgs:
            self.chat_box.setPlainText("")
            return
        blocks = []
        for m in msgs:
            who = "You" if m["role"] == "user" else "Brain"
            blocks.append(f"[{who}]\n{m.get('content', '').strip()}")
        self.chat_box.setPlainText("\n\n".join(blocks))
        sb = self.chat_box.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _new_chat(self):
        pid = self.chat_prov.currentData() or ""
        mod = self.chat_model.currentText().strip()
        self.convs.new_chat(provider_id=pid, model=mod)
        self._discard_pending_plan()
        self._render_conversation()

    def _clear_chat(self):
        if QMessageBox.question(self, "Clear Chat", "Clear messages in the active AI session?") != QMessageBox.Yes:
            return
        self.convs.clear_active()
        self._discard_pending_plan()
        self._render_conversation()

    def _clear_ref_video(self):
        self._ref_dna = None
        self.ref_bar.hide()

    def _pick_ref_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Reference Video to Clone Style", "",
            "Video Files (*.mp4 *.mov *.mkv *.webm *.avi);;All Files (*)",
        )
        if not path:
            return
        self.ref_lbl.setText("⏳ Analyzing reference video style DNA...")
        self.ref_bar.show()

        class _RefBridge(QObject):
            done = Signal(object, str)

        rbr = _RefBridge(self)

        def _on_done(dna, err):
            if err or not dna:
                self._ref_dna = None
                self.ref_bar.hide()
                QMessageBox.warning(self, "Reference Video", f"Could not analyze reference video:\n{err}")
                return
            self._ref_dna = dna
            self.ref_lbl.setText(
                f"🎬 Ref: {dna['file']} ({dna['aspect_ratio']} · {dna['mood']} · {dna['pacing']} · tpl: {dna['suggested_documentary_template']})"
            )
            self.ref_bar.show()
            if not self.inp.toPlainText().strip():
                self.inp.setPlainText(
                    "Edit my video in the exact style of my attached reference video (match aspect ratio, documentary look, camera zoom, pacing, captions & SFX)"
                )

        rbr.done.connect(_on_done)
        self._ref_br = rbr

        def _bg():
            try:
                from .ai.reference_analyzer import analyze_reference_video
                dna = analyze_reference_video(path)
                rbr.done.emit(dna, "")
            except Exception as ex:
                rbr.done.emit(None, str(ex))

        threading.Thread(target=_bg, daemon=True).start()

    def _send_clicked(self):
        txt = self.inp.toPlainText().strip()
        if not txt or self._busy:
            return
        if getattr(self, "brain", None):
            self.brain.show_page(2)  # the answer shows on the Chat page
        # simple asks ("B-roll laga do", "darwaze ki awaz dhoondo") are done by the brain on this PC, no AI key needed
        said = self.brain.chat_ask(txt) if getattr(self, "brain", None) else None
        if said:
            self.convs.add_message("user", txt)
            self.convs.add_message("assistant", said)
            self._render_conversation()
            self.inp.clear()
            return
        self._start_request(txt)
        self.inp.clear()

    def _retry_last(self):
        if self._last_prompt and not self._busy:
            self._start_request(self._last_prompt, record_user=False)

    def _stop_generation(self):
        self._cancel.set()

    def _start_request(self, prompt_txt, record_user=True):
        pid = self.chat_prov.currentData() or ""
        mod = self.chat_model.currentText().strip()
        cfg = self.router.providers.get(pid)
        if cfg and not self.router.is_provider_ready(pid):
            if not cfg.is_paid and "pollinations_free" in self.router.providers:
                # Auto-route to working Free AI Auto-Rotate instead of blocking the user
                pid = "pollinations_free"
                mod = ""
            else:
                QMessageBox.information(self, "AI Provider", f"Add an API key for '{cfg.name}' in ⚙ Keys first (or switch to Free AI Auto-Rotate).")
                self._switch_subtab(1)
                return

        images = []
        img_auth = False
        if self.vision_cb.isChecked() and self.vision_cb.isEnabled():
            if QMessageBox.question(self, "Vision Frame Permission",
                                    "Allow sending the current preview frame image to the selected AI provider?") == QMessageBox.Yes:
                b64 = sample_preview_frame_b64(self.win)
                if b64:
                    images = [b64]
                    img_auth = True

        self._last_prompt = prompt_txt
        hist = self.convs.api_messages()
        if record_user:
            self.convs.add_message("user", prompt_txt)
        self._render_conversation()
        self.chat_box.appendPlainText("\n[Brain]\nThinking...")

        self._busy = True
        self._cancel.clear()
        self._stream_buf = []
        self.send_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.stop_btn.show()
        self._discard_pending_plan()

        ctx = extract_project_context(self.win) if self.attach_ctx_cb.isChecked() else {"project_id": "current_project"}
        if self._ref_dna:
            ctx["reference_video_style"] = dict(self._ref_dna)
        if self.attach_ctx_cb.isChecked() and getattr(self, "brain", None):
            note = self.brain.context_note()  # what the brain learned: topic, habits, likes / dislikes
            if note:
                ctx["brain_notes"] = note
        br = self._bridge

        def confirm_cb(from_cfg, to_cfg, reason):
            ev = threading.Event()
            self._fb_wait = ev
            self._fb_ans = False
            br.confirm_fallback.emit(from_cfg.name, to_cfg.name, reason, ev)
            ev.wait(timeout=60.0)
            return self._fb_ans

        def work():
            try:
                res = self.planner.ask_and_plan(
                    prompt_txt, ctx, hist, provider_id=pid, model_override=mod,
                    attach_context=self.attach_ctx_cb.isChecked(),
                    images=images, images_authorized=img_auth,
                    on_chunk=lambda c: br.chunk.emit(c),
                    cancel=self._cancel,
                    on_fallback_confirm=confirm_cb,
                )
                res["context"] = ctx
                br.finished.emit(res)
            except Exception as e:
                br.failed.emit(str(e))
        threading.Thread(target=work, daemon=True).start()

    def _on_fallback_prompt(self, from_name, to_name, reason, ev):
        ans = QMessageBox.question(
            self,
            "Paid Provider Fallback Approval",
            f"Primary provider '{from_name}' failed:\n{reason}\n\nSwitch to paid fallback provider '{to_name}'?",
        )
        self._fb_ans = (ans == QMessageBox.Yes)
        ev.set()

    def _on_stream_chunk(self, c):
        self._stream_buf.append(c)
        # Replace final placeholder cleanly on first chunk
        if len(self._stream_buf) == 1:
            self._render_conversation()
            self.chat_box.appendPlainText("\n[Brain]\n")
        self.chat_box.insertPlainText(c)

    def _on_gen_finished(self, res):
        self._busy = False
        self.send_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.stop_btn.hide()
        resp = res["response"]
        self._last_reply = resp.text
        plan = res.get("plan")
        val_err = res.get("validation_error") or ""
        self.convs.add_message("assistant", resp.text, plan=(plan.to_dict() if plan else None))
        self._render_conversation()
        self.meta_lbl.setText(f"Tokens: {self.router.total_tokens} · Est cost: ${self.router.total_cost_usd:.4f}")
        if plan and plan.operations:
            self._pending_plan = (plan, res.get("context") or {})
            self.plan_card.show_preview(build_preview(plan, res.get("context") or {}))
        elif val_err:
            self.chat_box.appendPlainText(f"\n[Brain]\nI did not change the video, because: {val_err}")

    def _on_gen_failed(self, msg):
        self._busy = False
        self.send_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.stop_btn.hide()
        self._render_conversation()
        self.chat_box.appendPlainText(f"\n[Brain]\nSorry, the AI could not answer this time: {msg}")

    def _edit_pending_plan(self):
        if not self._pending_plan:
            return
        plan, ctx = self._pending_plan
        raw = json.dumps(plan.to_dict(), indent=2)
        edited, ok = QInputDialog.getMultiLineText(self, "Edit AI Plan JSON", "Modify plan JSON:", raw)
        if not ok or not edited.strip():
            return
        from .ai.command_validator import extract_json_object, validate_plan
        try:
            obj = extract_json_object(edited)
            new_plan = validate_plan(obj, ctx)
            self._pending_plan = (new_plan, ctx)
            self.plan_card.show_preview(build_preview(new_plan, ctx))
        except Exception as e:
            QMessageBox.warning(self, "Invalid Plan", str(e))

    def _discard_pending_plan(self):
        self._pending_plan = None
        self.plan_card.hide()

    def _apply_pending_plan(self):
        if not self._pending_plan:
            return
        plan, _ctx = self._pending_plan
        if plan.requires_confirmation:
            if QMessageBox.question(
                self, "Confirm Destructive AI Edits",
                f"Apply {len(plan.operations)} operation(s)?\nThis includes destructive changes ({plan.summary}).",
            ) != QMessageBox.Yes:
                return
        res = self.executor.execute_plan(self.win, plan)
        self._discard_pending_plan()
        self.undo_ai_btn.setEnabled(self.executor.history.can_undo(self.win))
        self.undo_ai_btn.setVisible(self.undo_ai_btn.isEnabled())
        if res.get("ok"):
            lines = [f"\n✔ Applied {res['applied']}/{res['total']} edit(s)."]
            for st in (res.get("results") or []):
                icon = "✔" if st.get("ok") else "⚠"
                lines.append(f"  {icon} {st.get('type')}: {st.get('message')}")
            self.chat_box.appendPlainText("\n".join(lines))
            if hasattr(self.win, "status"):
                self.win.status.setText(f"✔ AI applied {res['applied']}/{res['total']} edit(s).")
        else:
            self.chat_box.appendPlainText(f"\n✖ {res.get('error', 'Failed')}")

    def _undo_ai_changes(self):
        entry = self.executor.history.undo_last(self.win)
        self.undo_ai_btn.setEnabled(self.executor.history.can_undo(self.win))
        self.undo_ai_btn.setVisible(self.undo_ai_btn.isEnabled())
        if entry:
            self.chat_box.appendPlainText(f"\n↩ Undid AI batch: {entry['summary']}")
