"""Timeline playback optimizer: dropped-frame adaptation, bounded frame cache, and quality recovery."""
from collections import deque
import threading
import time

from .resource_budget import BUDGET


class PlaybackOptimizer:
    """Monitors live frame cadence, throttles background prefetch/quality cleanly, and restores when stable."""

    def __init__(self, budget=BUDGET):
        self.budget = budget
        self.frame_cache = budget.get_cache("frames", max_items=96, max_mb=256.0)
        self.waveform_cache = budget.get_cache("waveforms", max_items=60, max_mb=48.0)
        self._lock = threading.RLock()
        self._frame_times = deque(maxlen=60)
        self.dropped_frames = 0
        self.total_frames = 0
        self.current_fps = 0.0
        self.quality_scale = 1.0  # 1.0 | 0.75 | 0.5 | 0.375
        self.prefetch_count = 3
        self.lightweight = False  # low-end profile: lighter preview while playing
        self._last_drop_adapt = 0.0
        self._last_good_sec = 0.0

    def record_frame(self, target_fps: float = 30.0, dropped: bool = False):
        now = time.monotonic()
        with self._lock:
            self.total_frames += 1
            if dropped:
                self.dropped_frames += 1
            self._frame_times.append(now)
            if len(self._frame_times) >= 6:
                span = max(0.05, self._frame_times[-1] - self._frame_times[0])
                self.current_fps = round((len(self._frame_times) - 1) / span, 1)

            drop_pct = (self.dropped_frames / max(1, self.total_frames)) * 100.0
            # Adapt down gracefully when frame pacing lags
            if dropped and (now - self._last_drop_adapt >= 2.0) and (self.current_fps < target_fps * 0.65 or drop_pct > 10.0):
                self._last_drop_adapt = now
                if self.quality_scale > 0.75:
                    self.quality_scale = 0.75
                elif self.quality_scale > 0.5:
                    self.quality_scale = 0.5
                self.prefetch_count = max(0, self.prefetch_count - 1)
                self.frame_cache.trim_fraction(0.5)
            elif not dropped and self.current_fps >= target_fps * 0.85:
                if self._last_good_sec == 0.0:
                    self._last_good_sec = now
                elif now - self._last_good_sec >= 5.0 and self.quality_scale < 1.0:
                    self._last_good_sec = now
                    self.quality_scale = min(1.0, round(self.quality_scale + 0.25, 2))
            else:
                self._last_good_sec = 0.0

    def put_frame(self, src_id: str, frame_ts: float, image):
        key = (str(src_id), round(float(frame_ts), 3), self.quality_scale)
        self.frame_cache.put(key, image)

    def get_frame(self, src_id: str, frame_ts: float):
        key = (str(src_id), round(float(frame_ts), 3), self.quality_scale)
        return self.frame_cache.get(key)

    def stats(self) -> dict:
        with self._lock:
            return {
                "fps": self.current_fps,
                "dropped_frames": self.dropped_frames,
                "quality_scale": self.quality_scale,
                "prefetch_frames": self.prefetch_count,
                "frame_cache": self.frame_cache.stats(),
                "waveform_cache": self.waveform_cache.stats(),
            }


PLAYBACK_OPT = PlaybackOptimizer()
