"""Real-time export monitor fed strictly by FFmpeg `-progress pipe:1` and live OS/GPU telemetry."""
import os
import re
import time

from . import hardware_detector as HD, gpu_detector as GD


class ExportMonitor:
    def __init__(self, total_duration, target_fps, method_label, out_path, on_update=None):
        self.total_duration = max(0.1, float(total_duration or 1.0))
        self.target_fps = max(1.0, float(target_fps or 30.0))
        self.method_label = method_label
        self.out_path = out_path
        self.on_update = on_update
        self.t_start = time.perf_counter()
        self.last_sys_ts = 0.0
        self.sys_cache = {"ram_used_gb": 0.0, "ram_total_gb": 0.0, "ram_load_pct": 0, "cpu_util_pct": 0.0,
                          "gpu_util_pct": None, "vram_used_gb": None, "vram_total_gb": None}
        self.fallback_note = ""
        self.cur_state = {
            "method": method_label,
            "frac": 0.0,
            "fps": 0.0,
            "speed_x": 0.0,
            "eta_s": None,
            "out_mb": 0.0,
            "frame": 0,
        }

    def set_method(self, label, note=""):
        self.method_label = label
        self.cur_state["method"] = label
        if note:
            self.fallback_note = note

    def _refresh_telemetry(self):
        now = time.perf_counter()
        if now - self.last_sys_ts < 1.2:
            return
        self.last_sys_ts = now
        mem = HD.live_memory_cpu()
        self.sys_cache["ram_used_gb"] = mem["ram_used_gb"]
        self.sys_cache["ram_total_gb"] = mem["ram_total_gb"]
        self.sys_cache["ram_load_pct"] = mem["ram_load_pct"]
        self.sys_cache["cpu_util_pct"] = mem.get("cpu_util_pct", 0.0)
        gpu = GD.live_gpu_stats()
        if gpu:
            self.sys_cache["gpu_util_pct"] = gpu["gpu_util_pct"]
            self.sys_cache["vram_used_gb"] = gpu["vram_used_gb"]
            self.sys_cache["vram_total_gb"] = gpu["vram_total_gb"]

    def feed_line(self, line_bytes, base_frac=0.0, span_frac=1.0):
        """Parse one line from FFmpeg `-progress pipe:1`. Emit only on `out_time_us=` or `progress=`."""
        s = line_bytes.decode("utf-8", "replace").strip()
        if "=" not in s:
            return
        k, v = s.split("=", 1)
        if k == "frame":
            try:
                self.cur_state["frame"] = int(v)
            except ValueError:
                pass
        elif k == "fps":
            try:
                self.cur_state["fps"] = float(v)
            except ValueError:
                pass
        elif k == "total_size":
            try:
                self.cur_state["out_mb"] = round(int(v) / (1024 * 1024), 1)
            except ValueError:
                pass
        elif k == "speed":
            m = re.search(r"([\d.]+)\s*x", v)
            if m:
                try:
                    self.cur_state["speed_x"] = float(m.group(1))
                except ValueError:
                    pass
        elif k == "out_time_us":
            try:
                sec = max(0.0, int(v) / 1e6)
            except ValueError:
                return
            frac = min(1.0, sec / self.total_duration)
            overall = base_frac + span_frac * frac
            elapsed = max(0.1, time.perf_counter() - self.t_start)
            eta = int(round((elapsed / frac) * (1.0 - frac))) if frac > 0.02 else None
            if self.cur_state["fps"] <= 0 and sec > 0.1:
                self.cur_state["fps"] = round((sec * self.target_fps) / elapsed, 1)
            if os.path.isfile(self.out_path):
                try:
                    self.cur_state["out_mb"] = round(os.path.getsize(self.out_path) / (1024 * 1024), 1)
                except OSError:
                    pass
            self._refresh_telemetry()
            msg_parts = [self.method_label]
            if self.cur_state["fps"] > 0:
                msg_parts.append("%.0f fps" % self.cur_state["fps"])
            if eta is not None:
                m_, s_ = divmod(max(0, eta), 60)
                msg_parts.append("ETA %d:%02d" % (m_, s_))
            if self.cur_state["out_mb"] > 0:
                msg_parts.append("%.1f MB" % self.cur_state["out_mb"])
            if self.sys_cache.get("cpu_util_pct") is not None:
                msg_parts.append("CPU %d%%" % int(round(self.sys_cache["cpu_util_pct"])))
            if self.sys_cache["gpu_util_pct"] is not None:
                vram_s = " VRAM %.1f/%.0fGB" % (self.sys_cache["vram_used_gb"], self.sys_cache["vram_total_gb"]) if self.sys_cache.get("vram_total_gb") else ""
                msg_parts.append("GPU %d%%%s" % (int(round(self.sys_cache["gpu_util_pct"])), vram_s))
            if self.sys_cache["ram_total_gb"]:
                msg_parts.append("RAM %.1f/%.0fGB" % (self.sys_cache["ram_used_gb"], self.sys_cache["ram_total_gb"]))
            if self.fallback_note:
                msg_parts.append(self.fallback_note)
            if self.on_update:
                self.on_update(min(0.99, overall), " · ".join(msg_parts))
