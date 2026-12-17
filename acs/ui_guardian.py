"""Separate resizable System Guardian & Performance Dashboard window (single-instance, dark+green theme)."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
    QVBoxLayout, QWidget,
)

from .perf_profiles import EXPORT_CPU_CHOICES, FF_MEM_CHOICES, PROFILE_MODES, USER_LIMITS, apply_user_limits
from .system_guardian import GUARDIAN


class SystemGuardianDialog(QDialog):
    """Single-instance System Guardian & Performance Dashboard window.
    Closing or minimizing hides/minimizes without stopping background protection."""

    def __init__(self, win):
        super().__init__(win, Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.win = win
        self.setWindowTitle("System Guardian & Performance Dashboard")
        self.setMinimumSize(720, 520)
        self.resize(840, 600)
        self.setStyleSheet("""
            SystemGuardianDialog { background: #101416; color: #F5F7F6; }
            #sgCard { background: #151F1C; border: 1px solid #285D49; border-radius: 8px; }
            QLabel#sgTitle { color: #F5F7F6; font-size: 13px; font-weight: 700; }
            QLabel#sgK { color: #A7B2AD; font-size: 11px; }
            QLabel#sgV { color: #F5F7F6; font-size: 12px; font-weight: 600; }
            QPushButton#sgGreen {
                background: #328755; color: #FFFFFF; border: none; border-radius: 6px;
                padding: 5px 12px; font-weight: 600; min-height: 28px;
            }
            QPushButton#sgGreen:hover { background: #15803D; }
            QPushButton#sgDark {
                background: #20252B; color: #F5F7F6; border: 1px solid #343A40; border-radius: 6px;
                padding: 5px 10px; min-height: 28px;
            }
            QPushButton#sgDark:hover { border-color: #3BA166; }
            QPlainTextEdit { background: #0E1315; color: #D4DCD8; border: 1px solid #285D49; border-radius: 6px; font-family: Consolas, monospace; font-size: 11px; }
        """)

        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)

        # Header + Protection Level Pill
        hdr = QHBoxLayout()
        t = QLabel("🛡  MrCaptions System Guardian")
        t.setStyleSheet("font-size:16px;font-weight:700;color:#F5F7F6;")
        self.lvl_badge = QLabel("● NORMAL")
        self.lvl_badge.setStyleSheet("background:#153624;color:#3BA166;border:1px solid #3BA166;border-radius:12px;padding:3px 12px;font-weight:700;font-size:11px;")
        self.reason_lbl = QLabel("System healthy")
        self.reason_lbl.setObjectName("sgK")
        hdr.addWidget(t)
        hdr.addWidget(self.lvl_badge)
        hdr.addWidget(self.reason_lbl, 1)
        v.addLayout(hdr)

        # Hardware & Performance Cards Grid
        cards = QHBoxLayout()
        cards.setSpacing(10)

        def _card(title_txt):
            f = QFrame()
            f.setObjectName("sgCard")
            vl = QVBoxLayout(f)
            vl.setContentsMargins(12, 10, 12, 10)
            vl.setSpacing(6)
            lb = QLabel(title_txt)
            lb.setObjectName("sgTitle")
            vl.addWidget(lb)
            g = QGridLayout()
            g.setHorizontalSpacing(10)
            g.setVerticalSpacing(5)
            vl.addLayout(g)
            vl.addStretch(1)
            return f, g

        c_sys, g_sys = _card("💻  System & Hardware Telemetry")
        c_eng, g_eng = _card("⚡  Editor Engine & Safety State")
        cards.addWidget(c_sys, 1)
        cards.addWidget(c_eng, 1)
        v.addLayout(cards)

        self._vals = {}

        def _add_row(g, row, key, label):
            kl = QLabel(label); kl.setObjectName("sgK")
            vl = QLabel("—"); vl.setObjectName("sgV")
            g.addWidget(kl, row, 0)
            g.addWidget(vl, row, 1)
            self._vals[key] = vl

        for r, (k, lb) in enumerate((
            ("ram", "System RAM:"),
            ("app_mem", "App Working / Priv:"),
            ("cpu", "CPU Load:"),
            ("gpu", "GPU / VRAM:"),
            ("temp", "Temperature:"),
            ("disk", "Disk Free:"),
        )):
            _add_row(g_sys, r, k, lb)

        for r, (k, lb) in enumerate((
            ("tier", "PC Tier:"),
            ("profile", "Perf Profile / Proxy:"),
            ("playback", "Playback FPS / Drops:"),
            ("tasks", "Background Tasks:"),
            ("caches", "Cache Usage (LRU):"),
            ("autosave", "Auto-Save State:"),
            ("ai_state", "AI Protection:"),
        )):
            _add_row(g_eng, r, k, lb)

        # Controls Row
        ctrl_f = QFrame()
        ctrl_f.setObjectName("sgCard")
        cl = QHBoxLayout(ctrl_f)
        cl.setContentsMargins(12, 8, 12, 8)
        cl.setSpacing(8)
        self.auto_prot_cb = QCheckBox("Auto Protection")
        self.auto_prot_cb.setMinimumWidth(self.auto_prot_cb.sizeHint().width() + 12)
        self.auto_prot_cb.setChecked(GUARDIAN.auto_protect)
        self.auto_prot_cb.toggled.connect(lambda on: setattr(GUARDIAN, "auto_protect", bool(on)))

        self.mode_cb = QComboBox()
        for m in PROFILE_MODES:
            self.mode_cb.addItem(m, m)
        mi = self.mode_cb.findData(GUARDIAN.mode_pref)
        self.mode_cb.setCurrentIndex(max(0, mi))
        self.mode_cb.currentIndexChanged.connect(lambda _i: GUARDIAN.set_mode_pref(self.mode_cb.currentData()))

        opt_b = QPushButton("⚡ Auto Optimize")
        opt_b.setObjectName("sgGreen")
        opt_b.clicked.connect(self._auto_optimize)

        self.pause_b = QPushButton("⏸ Pause BG Tasks")
        self.pause_b.setObjectName("sgDark")
        self.pause_b.setCheckable(True)
        self.pause_b.setChecked(GUARDIAN.bg_paused_manual)
        self.pause_b.toggled.connect(GUARDIAN.set_pause_background)

        clr_b = QPushButton("🧹 Clear Safe Cache")
        clr_b.setObjectName("sgDark")
        clr_b.clicked.connect(self._clear_cache)

        rep_b = QPushButton("📋 Diagnostic Report")
        rep_b.setObjectName("sgDark")
        rep_b.clicked.connect(self._copy_report)

        cl.addWidget(self.auto_prot_cb)
        cl.addWidget(QLabel("Mode:"))
        cl.addWidget(self.mode_cb)
        cl.addStretch(1)
        btn_f = QWidget()
        bl = QHBoxLayout(btn_f)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        for b in (opt_b, self.pause_b, clr_b, rep_b):
            b.setMinimumWidth(b.sizeHint().width() + 8)  # never cut a label
            bl.addWidget(b)
        bl.addStretch(1)
        v.addWidget(ctrl_f)
        v.addWidget(btn_f)

        # Editing & export limits (saved in settings)
        lim_f = QFrame()
        lim_f.setObjectName("sgCard")
        ll = QHBoxLayout(lim_f)
        ll.setContentsMargins(12, 8, 12, 8)
        ll.setSpacing(8)
        self.proxy_cb = QCheckBox("Edit with light copies (proxies)")
        self.proxy_cb.setToolTip("Makes a small copy of big videos for smooth editing. Export always uses the original files.")
        self.proxy_cb.setChecked(bool(USER_LIMITS.get("proxy_enabled", True)))
        self.proxy_cb.toggled.connect(lambda on: self._set_limit("proxy_enabled", bool(on)))
        self.cpu_cb = QComboBox()
        for val, txt in EXPORT_CPU_CHOICES:
            self.cpu_cb.addItem(txt, val)
        self.cpu_cb.setCurrentIndex(max(0, self.cpu_cb.findData(USER_LIMITS.get("export_cpu", "auto"))))
        self.cpu_cb.setToolTip("How much of the CPU an export may use. Lower keeps the PC usable while it exports.")
        self.cpu_cb.currentIndexChanged.connect(lambda _i: self._set_limit("export_cpu", self.cpu_cb.currentData()))
        self.mem_cb = QComboBox()
        for val, txt in FF_MEM_CHOICES:
            self.mem_cb.addItem(txt, val)
        self.mem_cb.setCurrentIndex(max(0, self.mem_cb.findData(USER_LIMITS.get("ffmpeg_mem_mb", 0))))
        self.mem_cb.setToolTip("Most memory one FFmpeg job (export or proxy) may use on Windows. If an export needs more, "
                               "it stops with a clear message instead of freezing the PC.")
        self.mem_cb.currentIndexChanged.connect(lambda _i: self._set_limit("ffmpeg_mem_mb", self.mem_cb.currentData()))
        ll.addWidget(self.proxy_cb)
        ll.addStretch(1)
        ll.addWidget(QLabel("Export CPU:"))
        ll.addWidget(self.cpu_cb)
        ll.addWidget(QLabel("FFmpeg memory:"))
        ll.addWidget(self.mem_cb)
        v.addWidget(lim_f)

        # Decision & Audit Log
        log_lbl = QLabel("Guardian Decision & Optimization Log (Background monitor stays active when closed):")
        log_lbl.setObjectName("sgK")
        v.addWidget(log_lbl)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        v.addWidget(self.log_box, 1)

        GUARDIAN.snapshot_updated.connect(self.refresh)
        self.refresh(GUARDIAN._latest_snap or GUARDIAN.tick())

    def _set_limit(self, key, val):
        st = getattr(self.win, "settings", None)
        if not isinstance(st, dict):
            return
        st[key] = val
        apply_user_limits(st)
        try:
            from .ui import save_settings
            save_settings(st)
        except Exception:
            pass
        GUARDIAN._log_decision(GUARDIAN.protection_level, GUARDIAN.protection_level, "User setting", f"{key} = {val}")

    def _auto_optimize(self):
        msg = GUARDIAN.auto_optimize()
        mi = self.mode_cb.findData(GUARDIAN.mode_pref)
        if mi >= 0:
            self.mode_cb.blockSignals(True)
            self.mode_cb.setCurrentIndex(mi)
            self.mode_cb.blockSignals(False)
        QMessageBox.information(self, "Auto Optimize", msg)

    def _clear_cache(self):
        freed = GUARDIAN.clear_safe_caches()
        QMessageBox.information(self, "Clear Safe Cache", f"Cleared LRU buffers and {freed} MB proxy cache cleanly.")

    def _copy_report(self):
        txt = GUARDIAN.diagnostic_report()
        QApplication.clipboard().setText(txt)
        QMessageBox.information(self, "Diagnostic Report", "Full hardware & System Guardian report copied to clipboard.")

    def refresh(self, s: dict):
        if not isinstance(s, dict) or not self.isVisible():
            return
        lvl = s.get("protection_level", "NORMAL")
        cols = {
            "NORMAL": ("#153624", "#3BA166"),
            "RECOVERY": ("#16333B", "#22D3EE"),
            "WARNING": ("#3B2D12", "#FBBF24"),
            "HIGH_PRESSURE": ("#422014", "#FB923C"),
            "CRITICAL": ("#47151A", "#F87171"),
        }
        bg, fg = cols.get(lvl, ("#153624", "#3BA166"))
        self.lvl_badge.setText(f"● {lvl}")
        self.lvl_badge.setStyleSheet(f"background:{bg};color:{fg};border:1px solid {fg};border-radius:12px;padding:3px 12px;font-weight:700;font-size:11px;")
        self.reason_lbl.setText("; ".join(s.get("protection_reasons") or ["Healthy"]))

        self._vals["ram"].setText(f"{s.get('ram_used_gb', 0):.1f} / {s.get('ram_total_gb', 0):.0f} GB ({s.get('ram_avail_gb', 0):.2f} GB free, {s.get('ram_load_pct', 0)}%)")
        ws, priv = s.get("app_ws_mb"), s.get("app_private_mb")
        self._vals["app_mem"].setText(f"{ws} MB / {priv} MB" if ws is not None else "Unavailable")
        self._vals["cpu"].setText(f"{s.get('cpu_util_pct', 0):.1f}% ({s.get('cpu_cores', 0)}T)")
        gname = s.get("gpu_name")
        v_u, v_t = s.get("vram_used_gb"), s.get("vram_total_gb")
        if gname and v_t:
            util = f"{s.get('gpu_util_pct')}%" if s.get("gpu_util_pct") is not None else "N/A"
            self._vals["gpu"].setText(f"{gname} ({v_u:.1f}/{v_t:.1f} GB · {util})")
        else:
            self._vals["gpu"].setText(gname or "Unavailable (CPU/iGPU)")
        gt, ct = s.get("gpu_temp_c"), s.get("cpu_temp_c")
        t_parts = []
        t_parts.append(f"GPU {gt:.0f}°C" if gt is not None else "GPU N/A")
        t_parts.append(f"CPU {ct:.0f}°C" if ct is not None else "CPU N/A")
        self._vals["temp"].setText(" | ".join(t_parts))
        df = s.get("disk_free_gb")
        self._vals["disk"].setText(f"{df:.2f} GB free ({s.get('disk_type', 'Disk')})" if df is not None else "Unavailable")

        self._vals["tier"].setText(f"{s.get('tier', '—')} · {GUARDIAN.hw_summary}")
        self._vals["profile"].setText(f"{s.get('profile', 'Balanced')} · " + (f"{s.get('proxy_height', 480)}p proxy" if s.get("proxy_enabled", True) else "proxies off")
                                      + f" · target {s.get('app_budget_mb', 0)} MB")
        pb = s.get("playback") or {}
        self._vals["playback"].setText(f"{pb.get('fps', 0)} fps · dropped {pb.get('dropped_frames', 0)} · scale {int(pb.get('quality_scale', 1) * 100)}%")
        tk = s.get("tasks") or {}
        self._vals["tasks"].setText(f"{len(tk.get('running') or [])} running · {tk.get('queued', 0)} queued")
        cc = s.get("caches") or {}
        self._vals["caches"].setText(f"{cc.get('total_mb', 0)} MB ({len(cc.get('caches') or [])} bounded caches)")
        self._vals["autosave"].setText(str(s.get("autosave_status") or "Ready"))
        self._vals["ai_state"].setText("Paused (Pressure)" if s.get("ai_paused") else "Allowed")

        self.log_box.setPlainText("\n".join(
            f"[{d['time']}] {d['from']} -> {d['to']} | {d['reason']} => {d['action']}"
            for d in GUARDIAN.decision_log[-30:]
        ))

    def closeEvent(self, e):
        e.ignore()
        self.hide()
