"""Off-UI-thread frame pipeline for the player (CapCut-style real-time preview).

Every video track plays in its own QMediaPlayer. Before, each new frame was converted (QVideoFrame -> QImage, ~6 ms
at 1080p) and coloured / given its effects (numpy, 50-500 ms at full size) on the UI thread, so a timeline with a
few layers froze the window for up to a second at a time.

Now the UI thread only hands the frame over (~0.1 ms). A small pool of worker threads converts it, shrinks it to the
size the player really shows it at, and runs the layer's crop / colour / effects. Each layer keeps only its newest
job ("latest frame wins"): when the PC can't keep up, stale frames are skipped instead of queueing up, so playback
stays in real time and the window never stalls. The player keeps showing the newest finished picture of each layer.

Qt supports QVideoFrame.toImage() on any thread (it uses a thread-local RHI or the CPU). numpy releases the GIL for
its array work, so the workers really run in parallel with the UI.

MRC_PREVIEW_THREADS=0 (environment) switches the pipeline off: everything runs on the UI thread as before.
"""
import os
import threading
import time

from PySide6.QtCore import QObject, Signal


def _workers():
    env = os.environ.get("MRC_PREVIEW_THREADS")
    if env is not None:
        try:
            return max(0, min(8, int(env)))
        except ValueError:
            pass
    n = os.cpu_count() or 2
    # leave the decoders, the audio and the UI their cores: 4 threads -> 2 workers, 8 -> 3, 16+ -> 4
    return max(1, min(4, n // 2 - (1 if n >= 8 else 0)))


class FramePipeline(QObject):
    """Latest-frame-wins worker pool. submit(key, job) runs job() on a worker; the result is kept per key and
    `ready(key)` is emitted (queued to the UI thread)."""

    ready = Signal(object)

    def __init__(self, parent=None, workers=None):
        super().__init__(parent)
        self.n = _workers() if workers is None else int(workers)
        self._lock = threading.Lock()
        self._cv = threading.Condition(self._lock)
        self._pending = {}   # key -> (seq, job) waiting to run (newest only)
        self._running = set()
        self._order = []     # keys with a pending job, oldest first
        self._out = {}       # key -> (seq, result)
        self._seq = 0
        self._stop = False
        self.dropped = 0     # frames skipped because a newer one came first
        self.done = 0
        self.busy_s = 0.0
        self._threads = []
        for i in range(self.n):
            th = threading.Thread(target=self._run, name="mrc-preview-%d" % i, daemon=True)
            th.start()
            self._threads.append(th)

    @property
    def enabled(self):
        return self.n > 0 and not self._stop

    def submit(self, key, job):
        """Queue job() for `key`, replacing a job of the same key that has not started yet. Returns its sequence."""
        with self._cv:
            self._seq += 1
            if key in self._pending:
                self.dropped += 1
            else:
                self._order.append(key)
            self._pending[key] = (self._seq, job)
            self._cv.notify()
            return self._seq

    def result(self, key):
        """(seq, result) of the newest finished job of `key`, or None."""
        with self._lock:
            return self._out.get(key)

    def forget(self, key=None):
        with self._lock:
            if key is None:
                self._out.clear()
                self._pending.clear()
                self._order.clear()
            else:
                self._out.pop(key, None)
                if self._pending.pop(key, None) is not None:
                    self._order.remove(key)

    def idle(self):
        with self._lock:
            return not self._pending and not self._running

    def stop(self):
        with self._cv:
            self._stop = True
            self._pending.clear()
            self._order.clear()
            self._cv.notify_all()
        for th in self._threads:
            th.join(0.5)

    def _run(self):
        if os.name == "nt":  # below normal: the UI, the audio and the decoders always come first
            try:
                import ctypes
                k32 = ctypes.windll.kernel32
                k32.SetThreadPriority(k32.GetCurrentThread(), -1)  # THREAD_PRIORITY_BELOW_NORMAL
            except Exception:
                pass
        while True:
            with self._cv:
                key = None
                while not self._stop:
                    # a key whose previous job still runs waits: one job per layer at a time, newest wins
                    key = next((k for k in self._order if k not in self._running), None)
                    if key is not None:
                        break
                    self._cv.wait(0.5)
                if self._stop:
                    return
                self._order.remove(key)
                seq, job = self._pending.pop(key)
                self._running.add(key)
            t0 = time.perf_counter()
            try:
                res = job()
            except Exception:
                res = None
            job = None  # drop the job (and the decoder frame it holds) at once: the player may wait for it
            dt = time.perf_counter() - t0
            with self._cv:
                self._running.discard(key)
                self.busy_s += dt
                if res is not None:
                    old = self._out.get(key)
                    if old is None or old[0] < seq:
                        self._out[key] = (seq, res)
                    self.done += 1
                self._cv.notify()
            if res is not None and not self._stop:
                try:
                    self.ready.emit(key)
                except RuntimeError:  # the window is gone
                    return


def scaled_for_view(img, max_h, smooth=False):
    """img shrunk to at most max_h rows (never enlarged); keeps the aspect ratio."""
    from PySide6.QtCore import Qt
    if img is None or img.isNull() or not max_h or img.height() <= max_h * 1.1:
        return img
    return img.scaledToHeight(int(max_h), Qt.SmoothTransformation if smooth else Qt.FastTransformation)
