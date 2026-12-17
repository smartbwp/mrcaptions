"""Asynchronous Media Proxy Engine keeping original media intact & restricted to final export."""
import hashlib
import os
import subprocess
import threading
import time

from . import media as M
from .paths import TEMP, tool
from .task_scheduler import P_PROXY, SCHEDULER

PROXY_DIR = os.path.join(TEMP, "proxies")


def _bg_threads():
    """A proxy is background work: on a 4-thread PC give it 1 thread, never more than 4."""
    return max(1, min(4, (os.cpu_count() or 2) // 4))


def _run_background(cmd, cancel=None):
    """Run FFmpeg at idle priority so preview playback and the UI always win the CPU. Stops it at once when
    `cancel` is set (memory pressure, project closed) instead of letting a long proxy run to the end."""
    if os.name == "nt":
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             creationflags=M.NOWIN | 0x00000040)  # IDLE_PRIORITY_CLASS
    else:
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, preexec_fn=lambda: os.nice(15))
    err = []
    t = threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True)
    t.start()
    while p.poll() is None:
        if cancel is not None and cancel.wait(0.5):
            p.kill()
            break
        if cancel is None:
            time.sleep(0.5)
    p.wait()
    t.join(2)
    return subprocess.CompletedProcess(cmd, p.returncode, b"", err[0] if err else b"")


class MediaProxyEngine:
    """Generates lightweight edit proxies (360p/480p/720p/1080p) asynchronously while mapping exact frame timestamps."""

    def __init__(self, proxy_dir: str = PROXY_DIR):
        self.proxy_dir = proxy_dir
        self._lock = threading.RLock()
        self._map = {}  # (abs_src, mtime, size, target_h) -> proxy_path
        self.enabled = True
        self.target_height = 480

    def configure(self, proxy_dir: str = None, enabled: bool = None, target_height: int = None):
        with self._lock:
            if proxy_dir:
                self.proxy_dir = os.path.abspath(proxy_dir)
            if enabled is not None:
                self.enabled = bool(enabled)
            if target_height is not None:
                self.target_height = int(target_height)

    def _cache_key(self, src_path: str, height: int):
        ap = os.path.abspath(src_path)
        st = os.stat(ap)
        sig = f"{ap}|{st.st_mtime:.3f}|{st.st_size}|{height}"
        h = hashlib.sha256(sig.encode("utf-8", errors="ignore")).hexdigest()[:20]
        return (ap, st.st_mtime, st.st_size, int(height)), os.path.join(self.proxy_dir, f"px_{h}_{height}p.mp4")

    def proxy_for(self, src_path: str) -> str:
        """Return validated proxy path if ready & current; otherwise return original `src_path` cleanly."""
        if not self.enabled or not src_path or not os.path.isfile(src_path):
            return src_path
        try:
            key, ppath = self._cache_key(src_path, self.target_height)
        except OSError:
            return src_path
        with self._lock:
            cached = self._map.get(key)
            if cached and os.path.isfile(cached) and os.path.getsize(cached) > 2048:
                return cached
        if os.path.isfile(ppath) and os.path.getsize(ppath) > 2048:
            with self._lock:
                self._map[key] = ppath
            return ppath
        # After a profile change, keep editing on an existing proxy of another size until the new one is ready
        for h in (360, 480, 720, 1080):
            if h == self.target_height:
                continue
            try:
                _k, alt = self._cache_key(src_path, h)
            except OSError:
                break
            if os.path.isfile(alt) and os.path.getsize(alt) > 2048:
                return alt
        return src_path

    def request_proxy(self, src_path: str, info: dict = None, target_height: int = None, on_ready=None) -> str:
        """Schedule background FFmpeg proxy transcode if source exceeds target height cleanly."""
        if not self.enabled or not src_path or not os.path.isfile(src_path):
            return ""
        info = info or M.probe(src_path)
        if not info.get("has_video") or info.get("image"):
            return ""
        h_src = int(info.get("height") or 0)
        th = int(target_height or self.target_height)
        if h_src <= th + 60:
            return ""  # source is already lightweight enough for smooth native decode
        try:
            key, out_p = self._cache_key(src_path, th)
        except OSError:
            return ""
        if os.path.isfile(out_p) and os.path.getsize(out_p) > 2048:
            with self._lock:
                self._map[key] = out_p
            if on_ready:
                on_ready(src_path, out_p)
            return ""

        def _build(cancel):
            if cancel.is_set():
                return ""
            os.makedirs(os.path.dirname(out_p), exist_ok=True)
            tmp_p = out_p[:-4] + ".part.mp4"
            # Preserve exact source timestamps / audio layout while fast-decoding intra-friendly proxy
            cmd = [
                tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-threads", str(_bg_threads()),
                "-i", src_path,
                "-vf", f"scale=-2:{th}",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-g", "15", "-pix_fmt", "yuv420p",
                "-threads", str(_bg_threads()),
                "-c:a", "aac", "-b:a", "96k",
                "-movflags", "+faststart", "-f", "mp4",
                tmp_p,
            ]
            r = _run_background(cmd, cancel)
            if cancel.is_set():
                try:
                    os.remove(tmp_p)
                except OSError:
                    pass
                return ""
            if r.returncode == 0 and os.path.isfile(tmp_p) and os.path.getsize(tmp_p) > 2048:
                os.replace(tmp_p, out_p)
                with self._lock:
                    self._map[key] = out_p
                return out_p
            return ""

        def _done(res):
            if res and on_ready:
                on_ready(src_path, res)

        return SCHEDULER.submit(
            f"Proxy {th}p: {os.path.basename(src_path)}",
            _build, priority=P_PROXY, subsystem="proxy",
            dedupe_key=f"proxy:{out_p}", est_mb=96.0, on_done=_done,
        )

    def invalidate(self, src_path: str):
        ap = os.path.abspath(src_path or "")
        with self._lock:
            for k in [k for k in self._map if k[0] == ap]:
                p = self._map.pop(k, "")
                if p and os.path.isfile(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass

    def clear_disk_proxies(self):
        with self._lock:
            self._map.clear()
        freed = 0
        if os.path.isdir(self.proxy_dir):
            for fn in os.listdir(self.proxy_dir):
                fp = os.path.join(self.proxy_dir, fn)
                try:
                    freed += os.path.getsize(fp)
                    os.remove(fp)
                except OSError:
                    pass
        return round(freed / (1024.0 * 1024.0), 2)


PROXY_ENGINE = MediaProxyEngine()
