"""Standalone background System Guardian service monitoring resources independently of any GUI window."""
import os
import platform
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from .effects_cache import FX_CACHE
from .media_proxy import PROXY_ENGINE
from .paths import USERDATA
from .perf_profiles import (PROFILE_MODES, PROFILES, classify_tier, compute_protection_level, select_initial_profile,
                            tier_of_profile)
from .playback_optimizer import PLAYBACK_OPT
from .recovery_manager import RECOVERY
from .resource_budget import BUDGET
from .resource_monitor import ResourceMonitor
from .task_scheduler import P_AUDIO, P_AI_OPTIONAL, P_INDEXING, P_PROXY, SCHEDULER


class SystemGuardian(QObject):
    """Coordinates hardware monitoring, hysteresis protection levels, caches, proxy tuning, and recovery signals."""
    snapshot_updated = Signal(object)
    level_changed = Signal(str, str)  # new_level, reason
    recovery_needed = Signal(str)     # tag

    def __init__(self, parent=None):
        super().__init__(parent)
        self.monitor = ResourceMonitor()
        self.mode_pref = "Auto"
        self.auto_protect = True
        self.protection_level = "NORMAL"
        self.protection_reasons = ["System healthy"]
        self.bg_paused_manual = False
        self.ai_inference_paused = False
        self.profile = PROFILES["Balanced"]
        self.decision_log = []
        self._last_level_change = 0.0
        self._pending_level = None
        self._pending_streak = 0
        self._latest_snap = {}
        self._init_done = False
        self.tier = "Mid-Range"
        self.hw_summary = ""
        self._log_path = os.path.join(USERDATA, "logs", "performance.log")

        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self.tick)

    def _gpu_hint(self):
        """(has_dedicated_gpu, vram_gb) from the cached export hardware scan; never runs a slow query here."""
        try:
            from .hardware_cache import load_cache
            g = (load_cache().get("gpu") or {})
            pri = g.get("primary") or {}
            vram = float(pri.get("vram_gb") or 0.0)
            return bool(pri.get("vendor") in ("nvidia", "amd") and vram >= 2.0), vram
        except Exception:
            return False, 0.0

    def _pick_profile(self):
        hw = self.monitor.static_hardware()
        dgpu, vram = self._gpu_hint()
        ram, thr = hw["ram_total_gb"], hw["cpu"]["threads"]
        self.tier = classify_tier(ram, thr, dgpu, vram)[0]
        self.hw_summary = "%.1f GB RAM, %s CPU threads%s" % (ram, thr, (", GPU %.0f GB VRAM" % vram) if vram else "")
        self.profile = select_initial_profile(ram, thr, dgpu, self.mode_pref, vram)
        PLAYBACK_OPT.lightweight = bool(self.profile.lightweight_fx)
        return self.profile

    def start(self, mode_pref: str = "Auto", auto_protect: bool = True):
        self.mode_pref = mode_pref if mode_pref in PROFILE_MODES else "Auto"
        self.auto_protect = bool(auto_protect)
        if not self._init_done:
            self._init_done = True
            self._pick_profile()
            self._log_decision("START", "NORMAL", "Detected %s: %s" % (self.tier, self.hw_summary),
                               "Profile %s (mode %s): %dp proxies, %d background workers, app target %d MB"
                               % (self.profile.name, self.mode_pref, self.profile.proxy_height,
                                  self.profile.max_bg_workers, self.profile.app_budget_mb))
            BUDGET.apply_profile(self.profile, self.protection_level)
            PROXY_ENGINE.configure(target_height=self.profile.proxy_height)
            PLAYBACK_OPT.prefetch_count = self.profile.prefetch_frames
            SCHEDULER.start(max(4, self.profile.max_bg_workers))  # threads are cheap; BUDGET.max_workers gates how many run
        if not self._timer.isActive():
            self._timer.start()
        QTimer.singleShot(150, self.tick)

    def set_mode_pref(self, mode_pref: str):
        self.mode_pref = mode_pref if mode_pref in PROFILE_MODES else "Auto"
        self._pick_profile()
        BUDGET.apply_profile(self.profile, self.protection_level)
        PROXY_ENGINE.configure(target_height=self.profile.proxy_height)
        PLAYBACK_OPT.prefetch_count = self.profile.prefetch_frames
        self._log_decision(self.protection_level, self.protection_level,
                           f"User selected '{self.mode_pref}' profile",
                           f"Applied {self.profile.name} (proxy={self.profile.proxy_height}p, cache={self.profile.frame_cache_mb}MB)")
        self.tick()

    def set_pause_background(self, paused: bool):
        self.bg_paused_manual = bool(paused)
        if self.bg_paused_manual:
            SCHEDULER.pause_low_priority(P_PROXY)
            self._log_decision(self.protection_level, self.protection_level, "Manual pause", "Paused background proxy/thumbnail/AI jobs")
        elif self.protection_level in ("NORMAL", "RECOVERY"):
            SCHEDULER.resume_all()
            self._log_decision(self.protection_level, self.protection_level, "Manual resume", "Resumed background task queue")
        self.tick()

    def clear_safe_caches(self) -> float:
        BUDGET.clear_safe_caches()
        FX_CACHE.clear_all()
        freed_mb = PROXY_ENGINE.clear_disk_proxies()
        self._log_decision(self.protection_level, self.protection_level, "Safe cache clear", f"Cleared LRU caches & {freed_mb} MB proxies")
        self.tick()
        return freed_mb

    def auto_optimize(self) -> str:
        """One-click Auto Optimize selecting profile, proxy resolution & bounded cache cleanup."""
        snap = self.monitor.sample()
        avail = float(snap.get("ram_avail_gb") or 0.0)
        tot = float(snap.get("ram_total_gb") or 8.0)
        if tot <= 5.5:
            self.set_mode_pref("Ultra Low")
            BUDGET.trim_caches(0.35)
            msg = f"Switched to Ultra Low profile ({self.profile.proxy_height}p proxies, smallest caches) for {tot:.0f}GB PC."
        elif avail < 2.2 or tot <= 10.0:
            self.set_mode_pref("Low Memory")
            BUDGET.trim_caches(0.35)
            msg = f"Switched to Low Memory profile ({self.profile.proxy_height}p proxies, tight LRU caps) for {tot:.0f}GB PC."
        elif avail >= 8.0 and tot >= 28.0:
            self.set_mode_pref("Performance")
            msg = f"Enabled Performance profile ({self.profile.proxy_height}p proxies, {self.profile.max_bg_workers} workers)."
        else:
            self.set_mode_pref("Balanced")
            BUDGET.trim_caches(0.6)
            msg = f"Enabled Balanced profile ({self.profile.proxy_height}p proxies)."
        self._log_decision(self.protection_level, self.protection_level, "Auto Optimize", msg)
        return msg

    def tick(self):
        snap = self.monitor.sample()
        raw_lvl, reasons = compute_protection_level(snap, app_budget_mb=self.profile.app_budget_mb)
        now = time.monotonic()

        if self.auto_protect:
            # Hysteresis: escalate fast (1-2 ticks) on WARNING/CRITICAL; recover only after 3 calm ticks & cooldown
            if raw_lvl != self.protection_level:
                if raw_lvl == self._pending_level:
                    self._pending_streak += 1
                else:
                    self._pending_level = raw_lvl
                    self._pending_streak = 1

                is_escalation = (
                    ("CRITICAL", "HIGH_PRESSURE", "WARNING", "NORMAL").index(raw_lvl)
                    < ("CRITICAL", "HIGH_PRESSURE", "WARNING", "NORMAL").index(self.protection_level if self.protection_level != "RECOVERY" else "NORMAL")
                )
                req_streak = 1 if (raw_lvl == "CRITICAL" or is_escalation) else 3
                cooldown_ok = (now - self._last_level_change >= 4.0) or raw_lvl == "CRITICAL"
                if self._pending_streak >= req_streak and cooldown_ok:
                    target_lvl = "RECOVERY" if (not is_escalation and self.protection_level in ("HIGH_PRESSURE", "CRITICAL") and raw_lvl == "NORMAL") else raw_lvl
                    self._apply_protection_transition(target_lvl, reasons)
                    self._last_level_change = now
                    self._pending_level = None
                    self._pending_streak = 0
            else:
                self._pending_level = None
                self._pending_streak = 0
                if self.protection_level == "RECOVERY" and (now - self._last_level_change >= 6.0):
                    self._apply_protection_transition("NORMAL", ["Resources stabilized after recovery"])
                    self._last_level_change = now

        snap.update({
            "protection_level": self.protection_level,
            "protection_reasons": list(self.protection_reasons),
            "profile": self.profile.name,
            "tier": self.tier,
            "app_budget_mb": self.profile.app_budget_mb,
            "proxy_height": self.profile.proxy_height,
            "proxy_enabled": PROXY_ENGINE.enabled,
            "ai_paused": self.ai_inference_paused,
            "caches": BUDGET.cache_report(),
            "tasks": SCHEDULER.snapshot(),
            "playback": PLAYBACK_OPT.stats(),
            "autosave_status": RECOVERY.last_status,
            "autosave_ts": RECOVERY.last_saved_at,
        })
        self._latest_snap = snap
        self.snapshot_updated.emit(snap)
        return snap

    def _apply_protection_transition(self, new_lvl: str, reasons: list):
        old_lvl = self.protection_level
        self.protection_level = new_lvl
        self.protection_reasons = list(reasons)
        BUDGET.apply_profile(self.profile, new_lvl)

        if new_lvl == "NORMAL":
            self.ai_inference_paused = False
            if not self.bg_paused_manual:
                SCHEDULER.resume_all()
            action = "Normal caching & background scheduling active"
        elif new_lvl == "WARNING":
            self.ai_inference_paused = False
            BUDGET.trim_caches(0.65)
            action = "Trimmed non-critical caches to 65%"
        elif new_lvl == "HIGH_PRESSURE":
            self.ai_inference_paused = True
            SCHEDULER.pause_low_priority(P_PROXY)
            PLAYBACK_OPT.quality_scale = min(PLAYBACK_OPT.quality_scale, 0.75)
            BUDGET.trim_caches(0.4)
            action = "Paused proxy/thumbnail/AI jobs & lowered preview quality"
        elif new_lvl == "CRITICAL":
            self.ai_inference_paused = True
            SCHEDULER.pause_low_priority(P_AUDIO)
            SCHEDULER.cancel_low_priority(P_PROXY)
            BUDGET.trim_caches(0.15)
            self.recovery_needed.emit("critical_pressure")
            action = "Saved recovery checkpoint, trimmed caches to 15%, cancelled non-essential jobs"
        else:  # RECOVERY
            self.ai_inference_paused = False
            if not self.bg_paused_manual:
                SCHEDULER.pause_low_priority(P_INDEXING)
            action = "Stabilizing resources before resuming full background queue"

        reason_str = "; ".join(reasons) if reasons else new_lvl
        self._log_decision(old_lvl, new_lvl, reason_str, action)
        self.level_changed.emit(new_lvl, f"{reason_str} -> {action}")

    def _log_decision(self, old_l: str, new_l: str, reason: str, action: str):
        self.decision_log.append({
            "time": time.strftime("%H:%M:%S"),
            "from": old_l,
            "to": new_l,
            "reason": reason,
            "action": action,
        })
        if len(self.decision_log) > 80:
            self.decision_log = self.decision_log[-80:]
        self._write_log("%s %s -> %s | %s => %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), old_l, new_l, reason, action))

    def _write_log(self, line):
        """Keep a small on-disk performance log (userdata/logs/performance.log, ~256 KB, one old copy)."""
        try:
            os.makedirs(os.path.dirname(self._log_path), exist_ok=True)
            if os.path.isfile(self._log_path) and os.path.getsize(self._log_path) > 256 * 1024:
                os.replace(self._log_path, self._log_path + ".1")
            with open(self._log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    def diagnostic_report(self) -> str:
        s = self._latest_snap or self.tick()
        lines = [
            f"=== MrCaptions System Guardian Report ({time.strftime('%Y-%m-%d %H:%M:%S')}) ===",
            f"OS: {platform.platform()}",
            f"Protection Level: {s.get('protection_level')} ({'; '.join(s.get('protection_reasons') or [])})",
            f"PC tier: {self.tier} ({self.hw_summary})",
            f"Profile: {s.get('profile')} (mode pref={self.mode_pref}, proxy={s.get('proxy_height')}p, proxies {'on' if s.get('proxy_enabled') else 'off'}, app target {s.get('app_budget_mb')} MB)",
            f"RAM: {s.get('ram_used_gb')}/{s.get('ram_total_gb')} GB used ({s.get('ram_avail_gb')} GB free, {s.get('ram_load_pct')}% load, slope {s.get('ram_slope_mb_min')} MB/min)",
            f"App Memory: WS={s.get('app_ws_mb')} MB | Private={s.get('app_private_mb')} MB",
            f"CPU: {s.get('cpu_model')} ({s.get('cpu_cores')} threads) @ {s.get('cpu_util_pct')}%",
            f"GPU: {s.get('gpu_name') or 'Unavailable'} | Util={s.get('gpu_util_pct')}% | VRAM={s.get('vram_used_gb')}/{s.get('vram_total_gb')} GB | Temp={s.get('gpu_temp_c')}°C",
            f"Disk ({s.get('disk_type')}): {s.get('disk_free_gb')} GB free",
            f"Caches: {(s.get('caches') or {}).get('total_mb')} MB across {len((s.get('caches') or {}).get('caches') or [])} LRU caches",
            f"Playback: {(s.get('playback') or {}).get('fps')} fps, dropped={(s.get('playback') or {}).get('dropped_frames')}, scale={(s.get('playback') or {}).get('quality_scale')}",
            f"Recovery: {s.get('autosave_status')}",
            "",
            "--- Recent Guardian Decisions ---",
        ]
        for d in self.decision_log[-15:]:
            lines.append(f"[{d['time']}] {d['from']} -> {d['to']} | {d['reason']} => {d['action']}")
        return "\n".join(lines)


GUARDIAN = SystemGuardian()
