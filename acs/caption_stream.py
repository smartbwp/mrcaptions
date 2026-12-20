"""Captions straight into FFmpeg through a pipe, with no temp files.

Before, a normal (not Fast) export drew every caption state into an uncompressed PAM file in temp/export and FFmpeg
read them back through a concat list: about 2.5 GB for 40 seconds of 1080p with word captions, 45 GB for a
10-minute vertical video. Writing and reading that back was a large part of the export time on a hard disk, and it
filled small drives.

Now the same frames (same renderer, same caption band, same timing) are drawn by a few threads just ahead of FFmpeg
and written to its stdin as raw RGBA at the output frame rate. Nothing touches the disk, memory stays bounded (a few
frames ahead), and drawing overlaps with encoding instead of running before it.

MRC_CAPTION_FILES=1 (environment) brings back the old temp-file path.
"""
import bisect
import os
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtGui import QImage, QPainter

from .render import draw_caption


def enabled():
    return os.environ.get("MRC_CAPTION_FILES", "") not in ("1", "true", "yes")


class CaptionPipe(str):
    """Stands in for the caption concat list ("pipe:0") and carries what the stream needs."""

    def __new__(cls, plan, st, band_y, band_h, threads=2):
        o = str.__new__(cls, "pipe:0")
        o.plan, o.st, o.band_y, o.band_h, o.threads = plan, st, int(band_y), int(band_h), int(threads)
        return o

    def stream(self, W, H, fps, total, cancel=None):
        return CaptionStream(self.plan, self.st, W, H, self.band_y, self.band_h, fps, total,
                             threads=self.threads, cancel=cancel)


class CaptionStream:
    """plan: _caption_plan() entries (start, end, caption or None, render time). Feeds W x band_h RGBA frames, the
    band starting at band_y, one per output frame (k / fps), to a writable file object (FFmpeg's stdin)."""

    def __init__(self, plan, st, W, H, band_y, band_h, fps, total, threads=2, cancel=None, prog=None):
        self.plan, self.st = plan, st
        self.W, self.H, self.band_y, self.band_h = int(W), int(H), int(band_y), int(band_h)
        self.fps, self.total = float(fps), float(total)
        self.threads = max(1, int(threads))
        self.cancel = cancel
        self.prog = prog
        self.frames = max(1, int(round(self.total * self.fps)))
        self._starts = [p[0] for p in plan]
        self._th = None
        self.error = None
        self.written = 0

    def input_args(self):
        from .media import input_queue_args  # FFmpeg 9 refuses -thread_queue_size on an input
        return (["-f", "rawvideo", "-pix_fmt", "rgba", "-s", "%dx%d" % (self.W, self.band_h),
                 "-framerate", "%.6f" % self.fps] + input_queue_args(64) + ["-i", "pipe:0"])

    def _entry(self, t):
        i = bisect.bisect_right(self._starts, t) - 1
        if i < 0 or i >= len(self.plan):
            return -1
        a, b, c, _rt = self.plan[i]
        return i if (c is not None and t < b) else -1

    def _draw(self, i):
        if self.cancel is not None and self.cancel.is_set():
            return None
        _a, _b, c, rt = self.plan[i]
        im = QImage(self.W, self.H, QImage.Format_RGBA8888)
        im.fill(0)
        p = QPainter(im)
        draw_caption(p, self.st, c, rt, self.W, self.H)
        p.end()
        if self.band_y > 0 or self.band_h < self.H:
            im = im.copy(0, self.band_y, self.W, self.band_h)
        return bytes(memoryview(im.constBits())[: self.W * self.band_h * 4])

    def start(self, sink):
        """Write all frames to `sink` on a background thread (it closes `sink` at the end)."""
        self._th = threading.Thread(target=self._run, args=(sink,), name="mrc-caption-stream", daemon=True)
        self._th.start()

    def join(self, timeout=None):
        if self._th is not None:
            self._th.join(timeout)

    def _run(self, sink):
        blank = bytes(self.W * self.band_h * 4)
        # the caption state each output frame shows, in order (-1 = no caption)
        order = [self._entry((k + 1e-6) / self.fps) for k in range(self.frames)]
        need = []
        for i in order:
            if i >= 0 and (not need or need[-1] != i):
                need.append(i)
        ahead = self.threads * 3
        futs = deque()
        nxt = 0
        done = 0
        ex = ThreadPoolExecutor(max_workers=self.threads)
        try:
            cur_i, cur = -2, blank
            for k, i in enumerate(order):
                if self.cancel is not None and self.cancel.is_set():
                    return
                if i != cur_i:
                    if i < 0:
                        cur = blank
                    else:
                        while nxt < len(need) and len(futs) < ahead:
                            futs.append((need[nxt], ex.submit(self._draw, need[nxt])))
                            nxt += 1
                        j, f = futs.popleft()
                        cur = f.result() if j == i else None
                        if cur is None:
                            return  # cancelled
                        done += 1
                        if self.prog is not None and (done % 15 == 0 or done == len(need)):
                            self.prog(done, len(need))
                        while nxt < len(need) and len(futs) < ahead:
                            futs.append((need[nxt], ex.submit(self._draw, need[nxt])))
                            nxt += 1
                    cur_i = i
                sink.write(cur)
                self.written = k + 1
        except (BrokenPipeError, OSError, ValueError) as e:
            # FFmpeg stopped reading (finished, failed or was cancelled): its own exit code tells what happened
            self.error = e
        except Exception as e:
            self.error = e
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
            try:
                sink.close()
            except Exception:
                pass
