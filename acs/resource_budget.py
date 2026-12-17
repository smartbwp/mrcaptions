"""Centralized Resource Budget Manager & Bounded LRU caches shared across all subsystems."""
from collections import OrderedDict
import threading


class BoundedLRUCache:
    """Thread-safe size- & memory-bounded LRU cache."""

    def __init__(self, name: str, max_items: int = 256, max_mb: float = 128.0):
        self.name = name
        self.max_items = max(1, int(max_items))
        self.max_bytes = max(1024 * 1024, int(max_mb * 1024 * 1024))
        self._od = OrderedDict()
        self._cur_bytes = 0
        self._lock = threading.RLock()
        self.hits = 0
        self.misses = 0

    def configure(self, max_items: int = None, max_mb: float = None):
        with self._lock:
            if max_items is not None:
                self.max_items = max(1, int(max_items))
            if max_mb is not None:
                self.max_bytes = max(1024 * 1024, int(max_mb * 1024 * 1024))
            self._evict()

    def get(self, key, default=None):
        with self._lock:
            item = self._od.get(key)
            if item is None:
                self.misses += 1
                return default
            self._od.move_to_end(key)
            self.hits += 1
            return item[0]

    def put(self, key, value, size_bytes: int = 0):
        sz = max(0, int(size_bytes or 0))
        if sz == 0 and hasattr(value, "sizeInBytes"):
            sz = int(value.sizeInBytes())
        elif sz == 0 and isinstance(value, (bytes, bytearray)):
            sz = len(value)
        with self._lock:
            if key in self._od:
                self._cur_bytes -= self._od.pop(key)[1]
            self._od[key] = (value, sz)
            self._cur_bytes += sz
            self._evict()

    def _evict(self):
        while self._od and (len(self._od) > self.max_items or self._cur_bytes > self.max_bytes):
            _k, (_v, sz) = self._od.popitem(last=False)
            self._cur_bytes = max(0, self._cur_bytes - sz)

    def trim_fraction(self, keep_fraction: float = 0.5):
        with self._lock:
            target_items = max(0, int(len(self._od) * max(0.0, min(1.0, keep_fraction))))
            while len(self._od) > target_items:
                _k, (_v, sz) = self._od.popitem(last=False)
                self._cur_bytes = max(0, self._cur_bytes - sz)

    def clear(self):
        with self._lock:
            self._od.clear()
            self._cur_bytes = 0

    def stats(self):
        with self._lock:
            return {
                "name": self.name,
                "items": len(self._od),
                "max_items": self.max_items,
                "mb": round(self._cur_bytes / (1024.0 * 1024.0), 2),
                "max_mb": round(self.max_bytes / (1024.0 * 1024.0), 1),
                "hits": self.hits,
                "misses": self.misses,
            }


QUICK_SUBSYSTEMS = ("thumbs",)


class ResourceBudgetManager:
    """Coordinates shared RAM budgets, worker slots, and bounded LRU caches across subsystems."""

    def __init__(self):
        self._lock = threading.RLock()
        self.caches = {}
        self.active_workers = {}  # subsystem -> count
        self.max_workers = 4
        self.reserved_mb = {}     # subsystem -> MB
        self.os_headroom_gb = 2.0
        self.protection_level = "NORMAL"
        self.thumb_items = 280         # current thumbnail/filmstrip item cap (profile x pressure)
        self._trim_hooks = []          # fn(keep_fraction): caches that live in widgets (filmstrip, previews)

    def add_trim_hook(self, fn):
        """Let a cache that is not a BoundedLRUCache (e.g. the timeline filmstrip) shrink under memory pressure."""
        with self._lock:
            if fn not in self._trim_hooks:
                self._trim_hooks.append(fn)

    def _run_hooks(self, keep_fraction):
        for fn in list(self._trim_hooks):
            try:
                fn(keep_fraction)
            except Exception:
                pass

    def register_cache(self, cache: BoundedLRUCache):
        with self._lock:
            self.caches[cache.name] = cache
            return cache

    def get_cache(self, name: str, max_items: int = 256, max_mb: float = 128.0) -> BoundedLRUCache:
        with self._lock:
            c = self.caches.get(name)
            if c is None:
                c = BoundedLRUCache(name, max_items=max_items, max_mb=max_mb)
                self.caches[name] = c
            return c

    def apply_profile(self, profile, protection_level: str = "NORMAL"):
        scale = {"NORMAL": 1.0, "RECOVERY": 0.75, "WARNING": 0.65, "HIGH_PRESSURE": 0.40, "CRITICAL": 0.15}.get(protection_level, 1.0)
        with self._lock:
            self.protection_level = protection_level
            self.os_headroom_gb = profile.os_headroom_gb
            self.max_workers = max(1, int(round(profile.max_bg_workers * (1.0 if protection_level in ("NORMAL", "RECOVERY") else 0.5))))
            self.thumb_items = max(40, int(profile.thumb_cache_items * scale))
            if "frames" in self.caches:
                self.caches["frames"].configure(max_mb=max(32.0, profile.frame_cache_mb * scale))
            if "thumbs" in self.caches:
                self.caches["thumbs"].configure(max_items=max(40, int(profile.thumb_cache_items * scale)))
            if "effects" in self.caches:
                self.caches["effects"].configure(max_mb=max(24.0, profile.fx_cache_mb * scale))
            if "waveforms" in self.caches:
                self.caches["waveforms"].configure(max_items=max(8, int(profile.waveform_cache_items * scale)))

    def request_budget(self, subsystem: str, worker_slots: int = 1, est_mb: float = 64.0,
                       avail_ram_gb: float = None, allow_under_critical: bool = False) -> tuple:
        """Gate admission before expensive operations allocate workers or large buffers."""
        with self._lock:
            if self.protection_level == "CRITICAL" and not allow_under_critical:
                return False, "Denied: System Guardian in CRITICAL protection state"
            cur_w = sum(self.active_workers.values())
            # One extra lane for tiny jobs (a single filmstrip frame), so a long proxy never starves the timeline
            lane = 1 if (subsystem in QUICK_SUBSYSTEMS and not self.active_workers.get(subsystem)
                         and self.protection_level != "CRITICAL") else 0
            if worker_slots > 0 and cur_w + worker_slots > self.max_workers + lane and not allow_under_critical:
                return False, f"Denied: worker budget full ({cur_w}/{self.max_workers})"
            if avail_ram_gb is not None and avail_ram_gb > 0:
                needed_gb = est_mb / 1024.0
                if avail_ram_gb - needed_gb < self.os_headroom_gb and not allow_under_critical:
                    return False, f"Denied: preserves OS headroom ({avail_ram_gb:.2f}GB < {self.os_headroom_gb:.1f}GB)"
            if worker_slots > 0:
                self.active_workers[subsystem] = self.active_workers.get(subsystem, 0) + worker_slots
            if est_mb > 0:
                self.reserved_mb[subsystem] = self.reserved_mb.get(subsystem, 0.0) + float(est_mb)
            return True, "ok"

    def release_budget(self, subsystem: str, worker_slots: int = 1, est_mb: float = 64.0):
        with self._lock:
            if worker_slots > 0 and subsystem in self.active_workers:
                self.active_workers[subsystem] = max(0, self.active_workers[subsystem] - worker_slots)
            if est_mb > 0 and subsystem in self.reserved_mb:
                self.reserved_mb[subsystem] = max(0.0, self.reserved_mb[subsystem] - float(est_mb))

    def trim_caches(self, keep_fraction: float = 0.3):
        with self._lock:
            for c in self.caches.values():
                c.trim_fraction(keep_fraction)
        self._run_hooks(keep_fraction)

    def clear_safe_caches(self):
        with self._lock:
            for c in self.caches.values():
                c.clear()
        self._run_hooks(0.0)

    def cache_report(self):
        with self._lock:
            stats = [c.stats() for c in self.caches.values()]
            total_mb = round(sum(s["mb"] for s in stats), 2)
            return {"total_mb": total_mb, "caches": stats, "active_workers": dict(self.active_workers), "max_workers": self.max_workers}


BUDGET = ResourceBudgetManager()
