"""Lightweight continuous ResourceMonitor tracking RAM slope, CPU, GPU/VRAM/thermal, and disk space."""
from collections import deque
import os
import shutil
import threading
import time

from .gpu_detector import live_gpu_stats
from .hardware_detector import detect_hardware, live_memory_cpu
from .paths import TEMP


class ResourceMonitor:
    """Thread-safe sampler with non-blocking snapshots and memory-growth slope estimation."""

    def __init__(self, watch_path=TEMP):
        self.watch_path = watch_path
        self._lock = threading.RLock()
        self._hw_static = None
        self._last_gpu_poll = 0.0
        self._last_gpu = None
        self._gpu_busy = False
        self._ram_history = deque(maxlen=24)  # (ts, ram_used_gb)
        self._latest = {}

    def static_hardware(self):
        """Hardware facts. The first call answers at once (no PowerShell) and fills in the slow details
        (physical cores, SSD/HDD) on a background thread, so the window never waits for them."""
        with self._lock:
            if self._hw_static is None:
                self._hw_static = detect_hardware(self.watch_path, quick=True)
                threading.Thread(target=self._full_detect, daemon=True, name="HwDetect").start()
            return self._hw_static

    def _full_detect(self):
        try:
            full = detect_hardware(self.watch_path)
        except Exception:
            return
        with self._lock:
            self._hw_static = full

    def _poll_gpu(self):
        try:
            gpu = live_gpu_stats()
        except Exception:
            gpu = None
        with self._lock:
            self._last_gpu = gpu
            self._gpu_busy = False

    def set_watch_path(self, path):
        if path:
            self.watch_path = path

    def sample(self) -> dict:
        now = time.monotonic()
        mc = live_memory_cpu()
        with self._lock:
            gpu = self._last_gpu
            # nvidia-smi takes 0.1-2 s (it can wake a laptop GPU): never run it on the caller's (UI) thread
            if now - self._last_gpu_poll >= 5.0 and not self._gpu_busy:
                self._last_gpu_poll = now
                self._gpu_busy = True
                threading.Thread(target=self._poll_gpu, daemon=True, name="GpuPoll").start()

        disk_free_gb = None
        try:
            probe_dir = self.watch_path if os.path.exists(self.watch_path) else os.path.dirname(os.path.abspath(self.watch_path))
            if probe_dir and os.path.exists(probe_dir):
                disk_free_gb = round(shutil.disk_usage(probe_dir).free / float(1024 ** 3), 2)
        except OSError:
            disk_free_gb = None

        with self._lock:
            self._ram_history.append((now, mc["ram_used_gb"]))
            slope_mb_min = 0.0
            if len(self._ram_history) >= 3:
                t0, u0 = self._ram_history[0]
                dt_min = (now - t0) / 60.0
                if dt_min > 0.05:
                    slope_mb_min = round(((mc["ram_used_gb"] - u0) * 1024.0) / dt_min, 1)

            hw = self.static_hardware()
            snap = dict(mc)
            snap.update({
                "timestamp": time.time(),
                "cpu_model": hw["cpu"]["model"],
                "cpu_cores": hw["cpu"]["threads"],
                "disk_free_gb": disk_free_gb,
                "disk_type": hw["storage"]["type"],
                "ram_slope_mb_min": slope_mb_min,
                "gpu_name": (gpu or {}).get("name"),
                "gpu_util_pct": (gpu or {}).get("gpu_util_pct"),
                "vram_used_gb": (gpu or {}).get("vram_used_gb"),
                "vram_total_gb": (gpu or {}).get("vram_total_gb"),
                "gpu_temp_c": (gpu or {}).get("gpu_temp_c"),
            })
            self._latest = snap
            return snap

    def latest(self) -> dict:
        with self._lock:
            if not self._latest:
                return self.sample()
            return dict(self._latest)
