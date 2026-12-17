"""Remove a video's background, offline.

Two ways, chosen per clip (clip["bgrm"]):
  mode "ai"  - MODNet portrait matting (Apache-2.0, assets/modnet.onnx, ONNX Runtime on the CPU): a person in front
               of any background. The masks are made once, in 10-second pieces of the source file at 15 frames a
               second, and kept in temp/masks/ - cutting or moving the clip later needs no new work.
  mode "key" - green / blue screen (FFmpeg chromakey): no AI, as fast as a normal export.
What goes behind: fill "color" (a colour), "blur" (the video itself, blurred), "image" or "video" (a file).
"""
import hashlib
import math
import os
import subprocess
import threading

import numpy as np

from .paths import ASSETS, TEMP, tool

MODEL = os.path.join(ASSETS, "modnet.onnx")
CHUNK = 10.0  # seconds of source per mask file
MFPS = 15.0  # mask frames a second (FFmpeg blends them up to the video's frame rate)
SHORT = 288  # the model's short side: fast on a normal CPU, clean enough for a talking head
NOWIN = 0x08000000 if os.name == "nt" else 0
FILLS = ("color", "blur", "image", "video")

_sess = None
_lock = threading.Lock()


def available():
    return os.path.isfile(MODEL)


def active(c):
    """The clip's background setting when it really applies, else None."""
    b = c.get("bgrm")
    if not b or not c.get("info", {}).get("has_video"):
        return None
    if b.get("mode") == "ai" and not available():
        return None
    if b.get("mode") not in ("ai", "key"):
        return None
    if b.get("fill") in ("image", "video") and not os.path.isfile(b.get("file") or ""):
        b = dict(b, fill="color")
    return b


# ------------------------------------------------------------------ the model
def session():
    global _sess
    with _lock:
        if _sess is None:
            import onnxruntime as ort
            so = ort.SessionOptions()
            so.intra_op_num_threads = max(1, min(8, (os.cpu_count() or 2) - 1))
            _sess = ort.InferenceSession(MODEL, so, providers=["CPUExecutionProvider"])
        return _sess


def model_size(w, h):
    """Model input size for a w x h picture: short side SHORT, both sides a multiple of 32."""
    w, h = max(2, int(w)), max(2, int(h))
    k = SHORT / min(w, h)
    mw = max(32, int(round(w * k / 32.0)) * 32)
    mh = max(32, int(round(h * k / 32.0)) * 32)
    return mw, mh


def matte(rgb):
    """rgb: H x W x 3 uint8 at a model size -> H x W uint8 alpha (255 = person)."""
    s = session()
    x = (rgb.astype(np.float32) * (2.0 / 255.0) - 1.0).transpose(2, 0, 1)[None]
    m = s.run(None, {s.get_inputs()[0].name: x})[0][0, 0]
    return np.clip(m * 255.0 + 0.5, 0, 255).astype(np.uint8)


# ------------------------------------------------------------------ mask files
def _key(src):
    p = os.path.abspath(src)
    try:
        st = os.stat(p)
        sig = "%s|%d|%d" % (os.path.normcase(p), st.st_size, int(st.st_mtime))
    except OSError:
        sig = os.path.normcase(p)
    return hashlib.sha1(sig.encode("utf-8")).hexdigest()[:16]


def mask_dir(src):
    return os.path.join(TEMP, "masks", _key(src))


def chunk_path(src, k):
    return os.path.join(mask_dir(src), "%05d.mkv" % k)


def chunks_for(c):
    a, b = float(c["in"]), float(c["out"])
    first = int(math.floor(a / CHUNK))
    last = max(first, int(math.ceil(b / CHUNK - 1e-6)) - 1)
    return list(range(first, last + 1))


def missing(clips):
    """[(src, info, k)] mask pieces that still have to be made for the clips with AI background removal."""
    out, seen = [], set()
    for c in clips:
        b = active(c)
        if not b or b.get("mode") != "ai":
            continue
        for k in chunks_for(c):
            key = (os.path.normcase(os.path.abspath(c["src"])), k)
            if key in seen or os.path.isfile(chunk_path(c["src"], k)):
                continue
            seen.add(key)
            out.append((c["src"], c["info"], k))
    return out


def _chunk_frames(info, k):
    dur = max(0.0, min(CHUNK, float(info["duration"]) - k * CHUNK))
    return max(1, int(round(dur * MFPS)))


def frames_to_make(clips):
    return sum(_chunk_frames(info, k) for _, info, k in missing(clips))


_speed = [None]


def seconds_per_frame():
    """Measured once on this PC (3 frames)."""
    if _speed[0] is None:
        import time
        x = np.zeros((SHORT, SHORT * 16 // 9 // 32 * 32, 3), np.uint8)
        matte(x)
        t = time.time()
        for _ in range(3):
            matte(x)
        _speed[0] = (time.time() - t) / 3 + 0.004  # + decoding
    return _speed[0]


def make_chunk(src, info, k, cancel=None, on_frame=None):
    """Make the mask of source seconds [k*CHUNK, k*CHUNK+CHUNK) -> chunk_path(src, k)."""
    out = chunk_path(src, k)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    mw, mh = model_size(info["width"], info["height"])
    n = _chunk_frames(info, k)
    t0 = k * CHUNK
    dec = subprocess.Popen([tool("ffmpeg"), "-nostdin", "-v", "error", "-ss", "%.3f" % t0, "-t", "%.3f" % (n / MFPS),
                            "-i", src, "-an", "-vf", "fps=%g,scale=%d:%d:flags=bilinear" % (MFPS, mw, mh),
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           creationflags=NOWIN)
    tmp = out + ".part.mkv"
    enc = subprocess.Popen([tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray",
                            "-s", "%dx%d" % (mw, mh), "-r", "%g" % MFPS, "-i", "-", "-c:v", "ffv1", "-pix_fmt", "gray",
                            tmp], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=NOWIN)
    size = mw * mh * 3
    last = np.full((mh, mw), 255, np.uint8)
    done = 0
    try:
        while done < n:
            if cancel is not None and cancel.is_set():
                raise RuntimeError("Cancelled")
            buf = dec.stdout.read(size)
            if len(buf) < size:
                break
            last = matte(np.frombuffer(buf, np.uint8).reshape(mh, mw, 3))
            enc.stdin.write(last.tobytes())
            done += 1
            if on_frame:
                on_frame()
        while done < n:  # the file ended early: keep the timing exact
            enc.stdin.write(last.tobytes())
            done += 1
            if on_frame:
                on_frame()
        enc.stdin.close()
        enc.wait()
    except BaseException:
        for p in (dec, enc):
            try:
                p.kill()
            except Exception:
                pass
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    finally:
        try:
            dec.kill()
        except Exception:
            pass
    if enc.returncode != 0 or not os.path.isfile(tmp):
        raise RuntimeError("Could not save the background mask")
    os.replace(tmp, out)
    return out


def ensure(clips, on_progress=None, cancel=None):
    """Make every missing mask piece of these clips. on_progress(fraction, text)."""
    todo = missing(clips)
    total = sum(_chunk_frames(info, k) for _, info, k in todo)
    if not total:
        return
    got = [0]

    def tick():
        got[0] += 1
        if on_progress and got[0] % 5 == 0:
            on_progress(got[0] / total, "removing background")

    for src, info, k in todo:
        make_chunk(src, info, k, cancel, tick)
    if on_progress:
        on_progress(1.0, "removing background")


def mask_input(c):
    """FFmpeg input args for the clip's mask (its [in, out] part), from a concat list of the pieces."""
    ks = chunks_for(c)
    d = mask_dir(c["src"])
    lst = os.path.join(d, "list_%05d_%05d.txt" % (ks[0], ks[-1]))
    with open(lst, "w", encoding="utf-8") as f:
        for k in ks:
            f.write("file '%s'\n" % chunk_path(c["src"], k).replace("\\", "/").replace("'", "'\\''"))
    off = float(c["in"]) - ks[0] * CHUNK
    return ["-f", "concat", "-safe", "0", "-ss", "%.3f" % off, "-t", "%.3f" % (c["out"] - c["in"]), "-i", lst]


# ------------------------------------------------------------------ green screen
def key_filter(b):
    col = (b.get("key_color") or "#00ff00").replace("#", "0x")
    sim = float(b.get("sim") or 0.15)
    f = "format=yuva420p,chromakey=color=%s:similarity=%.3f:blend=0.06" % (col, sim)
    r, g, bl = _rgb(b.get("key_color") or "#00ff00")
    if g >= bl and g > r:
        f += ",format=gbrap,despill=type=green"
    elif bl > g and bl > r:
        f += ",format=gbrap,despill=type=blue"
    return f


def _rgb(h):
    h = (h or "#000000").lstrip("#")
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return 0, 255, 0


def key_alpha(rgb, b):
    """Preview of the green screen: H x W x 3 uint8 -> H x W uint8 alpha (like chromakey, in RGB)."""
    r, g, bl = _rgb(b.get("key_color") or "#00ff00")
    x = rgb.astype(np.float32)
    # chroma distance (Cb/Cr like FFmpeg)
    def cbcr(a):
        cb = -0.1687 * a[..., 0] - 0.3313 * a[..., 1] + 0.5 * a[..., 2]
        cr = 0.5 * a[..., 0] - 0.4187 * a[..., 1] - 0.0813 * a[..., 2]
        return cb, cr
    cb, cr = cbcr(x)
    kcb, kcr = cbcr(np.array([[r, g, bl]], np.float32))
    d = np.sqrt((cb - kcb[0]) ** 2 + (cr - kcr[0]) ** 2) / (255.0 * 1.4142)
    sim = float(b.get("sim") or 0.15)
    a = np.clip((d - sim) / 0.06, 0, 1)
    return (a * 255).astype(np.uint8)
