"""FFmpeg helpers: decode audio, probe, waveform, burn-in export."""
import json
import os
import re
import subprocess

import numpy as np

from .paths import tool, ROOT, TEMP

NOWIN = 0x08000000 if os.name == "nt" else 0  # no console window flashes


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, creationflags=NOWIN, **kw)


_PROBE_CACHE = {}
_IQS = {}


def input_queue_args(n):
    """["-thread_queue_size", n] for the next input, when this FFmpeg takes it as an input option. FFmpeg 9 dropped
    the input option (it is only a muxer option there) and refuses to start with it ("Error parsing options for
    input file"); older builds want it for live inputs (screen, microphone, pipes). Checked once per FFmpeg."""
    exe = tool("ffmpeg")
    ok = _IQS.get(exe)
    if ok is None:
        try:
            r = subprocess.run([exe, "-hide_banner", "-nostdin", "-v", "error", "-f", "lavfi", "-thread_queue_size", "8",
                                "-i", "nullsrc=s=16x16:d=0.04", "-f", "null", "-"],
                               capture_output=True, creationflags=NOWIN, timeout=15)
            ok = r.returncode == 0
        except Exception:
            ok = False
        _IQS[exe] = ok
    return ["-thread_queue_size", str(int(n))] if ok else []


_PROBE_LOCK = __import__("threading").Lock()


def probe(path):
    """Stream info of a file. Cached per (path, size, modified time), so the same file is not probed twice."""
    try:
        stt = os.stat(path)
        key = (os.path.normcase(os.path.abspath(path)), stt.st_size, stt.st_mtime_ns)
    except (OSError, TypeError, ValueError):
        key = None
    if key is not None:
        with _PROBE_LOCK:
            hit = _PROBE_CACHE.get(key)
        if hit is not None:
            return dict(hit)
    info = _probe(path)
    if key is not None and (info["has_video"] or info["has_audio"]):
        with _PROBE_LOCK:
            if len(_PROBE_CACHE) > 512:
                _PROBE_CACHE.clear()
            _PROBE_CACHE[key] = dict(info)
    return info


def cached_probe(path):
    """probe() only when the file was already probed (unchanged since): no FFprobe run, None otherwise."""
    try:
        stt = os.stat(path)
        key = (os.path.normcase(os.path.abspath(path)), stt.st_size, stt.st_mtime_ns)
    except (OSError, TypeError, ValueError):
        return None
    with _PROBE_LOCK:
        hit = _PROBE_CACHE.get(key)
    return dict(hit) if hit is not None else None


def probe_many(paths):
    """Probe several files at once (parallel ffprobe), so dropping 20 clips does not freeze the window 20 times."""
    paths = [p for p in dict.fromkeys(paths or []) if p]
    if len(paths) <= 1:
        return [probe(p) for p in paths]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(6, len(paths))) as ex:
        return list(ex.map(probe, paths))


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 0.0
    return x if x == x and x > 0 else 0.0  # "N/A", NaN and negatives count as unknown


def exact_audio_duration(path, timeout=30):
    """The real length of a file's first audio stream, read by copying its packets (no decoding, fast): for files
    whose header gives no length or only a guess from the bitrate (MP3 without a VBR header or with junk before
    the first frame, WAV written by a recorder that never closed its header). 0.0 when it cannot be read."""
    try:
        r = run([tool("ffmpeg"), "-nostdin", "-v", "error", "-i", path, "-map", "0:a:0", "-c", "copy", "-f", "null",
                 "-progress", "pipe:1", "-nostats", "-"], timeout=timeout)
    except Exception:
        return 0.0
    best = 0.0
    for line in (r.stdout or b"").decode("ascii", "replace").splitlines():
        k, _, v = line.partition("=")
        if k in ("out_time_us", "out_time_ms"):  # both are microseconds in FFmpeg's progress output
            try:
                best = max(best, int(v.strip()) / 1e6)
            except ValueError:
                pass
    return best


def _probe(path):
    try:
        r = run([tool("ffprobe"), "-v", "warning", "-print_format", "json", "-show_format", "-show_streams", path],
                timeout=60)
        out, err = r.stdout or b"", (r.stderr or b"").decode("utf-8", "replace")
    except Exception as ex:  # ffprobe missing, or hung on a dead network drive
        out, err = b"", str(ex)
    try:
        d = json.loads(out.decode("utf-8", "replace"))
    except ValueError:
        d = {}
    info = {"duration": 0.0, "width": 0, "height": 0, "fps": 30.0, "has_video": False, "has_audio": False}
    info["duration"] = _num(d.get("format", {}).get("duration"))
    fmt_name = (d.get("format", {}).get("format_name") or "").lower()
    fmt_parts = {x.strip() for x in fmt_name.split(",") if x.strip()}
    audio_fmts = {"wav", "mp3", "aac", "adts", "flac", "ogg", "oga", "opus", "aiff", "wma", "asf"}
    img_fmts = {"image2", "image2pipe"}
    streams = d.get("streams", []) or []
    has_audio_stream = any(s.get("codec_type") == "audio" for s in streams)
    for s in streams:
        ct = s.get("codec_type")
        if ct == "audio":
            info["has_audio"] = True
        elif ct == "video" and not info["has_video"]:
            if s.get("disposition", {}).get("attached_pic", 0) != 0:
                continue
            cname = (s.get("codec_name") or "").lower()
            nbf = str(s.get("nb_frames") or "")
            # Ignore unflagged cover-art pictures inside audio containers
            if has_audio_stream and (fmt_parts & audio_fmts) and cname in ("mjpeg", "png", "bmp", "webp") and nbf in ("", "0", "1"):
                continue
            info["has_video"] = True
            info["width"], info["height"] = int(s.get("width", 0)), int(s.get("height", 0))
            rot = 0
            for sd in s.get("side_data_list", []) or []:
                if "rotation" in sd:
                    rot = abs(int(sd["rotation"]))
            if rot in (90, 270):
                info["width"], info["height"] = info["height"], info["width"]
            try:
                a, b = s.get("avg_frame_rate", "30/1").split("/")
                info["fps"] = float(a) / float(b) if float(b) else 30.0
            except ValueError:
                pass
    is_img_fmt = bool(fmt_parts & img_fmts) or any(x.endswith("_pipe") for x in fmt_parts)
    is_img_ext = os.path.splitext(path)[1].lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
    if info["has_video"] and not info["has_audio"] and (is_img_fmt or is_img_ext):
        info.update(image=True, duration=3600.0, has_audio=False)  # a still: as long as it is stretched
        return info
    if info["has_audio"] and not info["has_video"]:
        # an audio file whose header has no length, or only a guess from the bitrate: count it (else the clip got
        # left off the timeline as "0 s long", or came out far longer than the sound)
        pcm = all((s.get("codec_name") or "").startswith("pcm_") for s in streams if s.get("codec_type") == "audio")
        guessed = "estimating duration from bitrate" in err.lower() and not pcm  # plain WAV: the bitrate is exact
        if not info["duration"]:
            info["duration"] = max([_num(s.get("duration")) for s in streams if s.get("codec_type") == "audio"] or [0.0])
        if guessed or not info["duration"]:
            real = exact_audio_duration(path)
            if real > 0:
                info["duration"] = real
    if not (info["has_audio"] or info["has_video"]):
        lines = [ln.strip() for ln in err.splitlines() if ln.strip()]
        info["error"] = (lines[-1] if lines else "no sound or picture found")[-300:]
    return info


def unreadable_reason(path, info=None):
    """Why a file cannot go on the timeline: ("", "") when it can, else (code, detail) with code one of
    "gone" (not there any more), "empty" (0 bytes: still downloading or saving), "locked" (Windows refuses to open
    it), "nolen" (no length: cut off) or "nosound" (no sound or picture FFmpeg can read); detail = FFmpeg's words."""
    if not path or not os.path.isfile(path):
        return "gone", ""
    try:
        if os.path.getsize(path) == 0:
            return "empty", ""
        with open(path, "rb") as f:
            f.read(16)
    except OSError as ex:
        return "locked", ex.strerror or str(ex)
    info = info if info is not None else probe(path)
    if info.get("has_audio") or info.get("has_video"):
        return ("nolen", "") if (info.get("duration") or 0) <= 0 else ("", "")
    return "nosound", (info.get("error") or "").replace(path + ": ", "").strip()


def probe_duration(path):
    """Fast format duration lookup via ffprobe (seconds, 0.0 on failure)."""
    try:
        r = run([tool("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", path])
        return max(0.0, float((r.stdout or b"").decode("utf-8", "replace").strip() or 0.0))
    except Exception:
        return 0.0


def decode_audio_slice(path, start=0.0, dur=None, sr=16000):
    """Decode only [start, start+dur] into mono float32 16 kHz PCM so multi-hour files use ~38 MB per chunk."""
    cmd = [tool("ffmpeg"), "-nostdin", "-v", "error"]
    if start and float(start) > 1e-4:
        cmd += ["-ss", "%.3f" % float(start)]
    if dur is not None and float(dur) > 0.0:
        cmd += ["-t", "%.3f" % float(dur)]
    cmd += ["-i", path, "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    r = run(cmd)
    if r.returncode != 0:
        raise RuntimeError("FFmpeg could not read the audio: " + r.stderr.decode("utf-8", "replace")[-400:])
    if not r.stdout:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def decode_audio(path, sr=16000):
    """Any audio/video file -> mono float32 at 16 kHz (what Whisper wants)."""
    r = run([tool("ffmpeg"), "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(sr),
             "-f", "f32le", "-"])
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("FFmpeg could not read the audio: " + r.stderr.decode("utf-8", "replace")[-400:])
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def waveform(path, per_sec=50):
    """Peak envelope, per_sec values per second, 0..1."""
    dur = probe_duration(path)
    if dur >= 3600.0:
        per_sec = min(per_sec, 25)
    sr = 2000
    r = run([tool("ffmpeg"), "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(sr),
             "-f", "f32le", "-"])
    a = np.abs(np.frombuffer(r.stdout, dtype=np.float32))
    if a.size == 0:
        return np.zeros(0, dtype=np.float32)
    step = max(1, sr // max(1, per_sec))
    n = a.size // step
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    env = a[: n * step].reshape(n, step).max(axis=1)
    m = float(np.percentile(env, 99)) or 1.0
    return np.clip(env / m, 0, 1).astype(np.float32)


_nvenc = None


_hwenc = {}
GPU_CODECS = {"nvenc": "h264_nvenc", "qsv": "h264_qsv", "amf": "h264_amf"}
GPU_NAMES = {"nvenc": "NVIDIA (NVENC)", "qsv": "Intel (Quick Sync)", "amf": "AMD (AMF)"}


def has_encoder(kind):
    """True when this PC's graphics card can really encode with `kind` (nvenc / qsv / amf): a 0.2 s test encode."""
    if kind not in _hwenc:
        r = run([tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.2",
                 "-pix_fmt", "yuv420p", "-c:v", GPU_CODECS[kind], "-f", "null", "-"])
        _hwenc[kind] = r.returncode == 0
    return _hwenc[kind]


def gpu_encoder():
    """The best graphics-card encoder on this PC: nvenc, then qsv (Intel), then amf (AMD); None = CPU only."""
    for k in ("nvenc", "qsv", "amf"):
        if has_encoder(k):
            return k
    return None


def gpu_encoders():
    return [k for k in ("nvenc", "qsv", "amf") if has_encoder(k)]


def detect_best_encoder():
    """Auto-detect best available H.264 encoder via dummy probe: (codec_name, backend_key)."""
    hw = gpu_encoder()
    if hw:
        return GPU_CODECS[hw], hw
    return "libx264", "cpu"


def has_nvenc():
    return has_encoder("nvenc")


def hw_venc(kind, fast=False, quality="high", big=False, wide=False):
    """FFmpeg video-encoder arguments for a graphics-card encoder."""
    hi = quality == "high"
    if kind == "nvenc":
        v = ["-c:v", "hevc_nvenc" if big and wide else "h264_nvenc", "-preset", "p1" if fast else "p5", "-rc", "vbr",
             "-cq", ("21" if fast else "19") if hi else "25", "-b:v", "0"]
        if fast:
            v += ["-rc-lookahead", "0", "-bf", "0"]
    elif kind == "qsv":
        v = ["-c:v", "hevc_qsv" if big and wide else "h264_qsv", "-preset", "veryfast" if fast else "medium",
             "-global_quality", ("22" if fast else "20") if hi else "26", "-look_ahead", "0"]
    else:  # amf
        q = ("22" if fast else "20") if hi else "26"
        v = ["-c:v", "hevc_amf" if big and wide else "h264_amf", "-quality", "speed" if fast else "quality",
             "-rc", "cqp", "-qp_i", q, "-qp_p", q, "-qp_b", q]
    if big:
        v += ["-maxrate", "80M", "-bufsize", "160M"]
    return v


def short_path(path):
    """Return Windows 8.3 short path when available so long paths/command lines do not hit WinError 206."""
    if os.name != "nt" or not isinstance(path, str) or not path:
        return path
    try:
        import ctypes
        GetShortPathNameW = ctypes.windll.kernel32.GetShortPathNameW
        GetShortPathNameW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        GetShortPathNameW.restype = ctypes.c_uint32
        target = path
        tail = ""
        if not os.path.exists(target):
            parent, name = os.path.split(target)
            if not parent or not os.path.exists(parent):
                return path
            target, tail = parent, name
        n = GetShortPathNameW(target, None, 0)
        if n > 0:
            buf = ctypes.create_unicode_buffer(n)
            if GetShortPathNameW(target, buf, n) > 0:
                sp = os.path.join(buf.value, tail) if tail else buf.value
                if len(sp) < len(path):
                    return sp
    except Exception:
        pass
    return path


def cmd_len(cmd):
    """Approximate Windows CreateProcess command-line length for a subprocess argv list."""
    return sum(len(str(a)) + 3 for a in cmd)


_FF_MAJOR = None


def ffmpeg_major():
    """Major version of the FFmpeg in use (cached). Git builds without a number count as new (99)."""
    global _FF_MAJOR
    if _FF_MAJOR is None:
        try:
            r = run([tool("ffmpeg"), "-hide_banner", "-version"])
            m = re.search(rb"ffmpeg version n?(\d+)\.", r.stdout or b"")
            _FF_MAJOR = int(m.group(1)) if m else 99
        except Exception:
            _FF_MAJOR = 99
    return _FF_MAJOR


def safe_ffmpeg_cmd(cmd, work_dir, graph_name="graph.txt"):
    """Keep FFmpeg commands under Windows' 32k CreateProcess / MAX_PATH limits (avoids WinError 206)."""
    out = list(cmd)
    if "-filter_complex" in out:
        idx = out.index("-filter_complex")
        if idx + 1 < len(out):
            fc = out[idx + 1]
            if len(fc) > 1500 or cmd_len(out) > 16000:
                os.makedirs(work_dir, exist_ok=True)
                fcf = os.path.join(work_dir, graph_name)
                with open(fcf, "w", encoding="utf-8") as f:
                    f.write(fc)
                # "-/opt file" exists only in FFmpeg 7+; older FFmpeg (a system one on PATH) needs the script option
                opt = "-/filter_complex" if ffmpeg_major() >= 7 else "-filter_complex_script"
                out[idx:idx + 2] = [opt, short_path(fcf)]
    if os.name == "nt" and (cmd_len(out) > 16000 or any(isinstance(a, str) and len(a) > 220 for a in out)):
        for i, a in enumerate(out):
            if isinstance(a, str) and (os.path.isabs(a) or "\\" in a or "/" in a) and not a.startswith("-"):
                out[i] = short_path(a)
    return out
