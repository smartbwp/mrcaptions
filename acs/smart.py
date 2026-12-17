"""Offline "smart" helpers: auto colour adjust from a frame, subject tracking for auto reframe (the AI person model
the app already has, else the picture's centre), and syncing camera angles by their sound (multi-camera)."""
import subprocess

import numpy as np

from .media import NOWIN
from .paths import tool


# --------------------------------------------------------------------------- auto adjust
def auto_adjust_values(rgb):
    """rgb: H x W x 3 uint8 -> {"br", "ct", "sat"} that bring the picture to a balanced exposure, contrast and
    colour (same units as the Color sliders: br -1..1, ct 0.5..1.5, sat 0..2)."""
    f = rgb.astype(np.float32) / 255.0
    y = 0.299 * f[..., 0] + 0.587 * f[..., 1] + 0.114 * f[..., 2]
    m, s = float(y.mean()), float(y.std())
    mx, mn = f.max(axis=2), f.min(axis=2)
    sat = float(((mx - mn) / np.maximum(mx, 1e-3)).mean())
    br = max(-0.5, min(0.5, (0.48 - m) / 0.3 * 0.8))
    ct = max(0.85, min(1.35, 0.22 / max(0.05, s)))
    sa = max(0.85, min(1.45, 0.38 / max(0.08, sat))) if sat > 0.02 else 1.0  # grey pictures stay grey
    return {"br": round(br, 3), "ct": round(ct, 3), "sat": round(sa, 3)}


def frame_rgb(src, t, width=320):
    """One frame of a file at t seconds as H x W x 3 uint8 (or None)."""
    r = subprocess.run([tool("ffmpeg"), "-v", "error", "-ss", "%.3f" % max(0.0, t), "-i", src, "-frames:v", "1",
                        "-vf", "scale=%d:-2,format=rgb24" % width, "-f", "rawvideo", "-"], capture_output=True,
                       creationflags=NOWIN)
    if r.returncode or not r.stdout:
        return None
    n = len(r.stdout) // 3
    h = n // width
    return np.frombuffer(r.stdout[: width * h * 3], np.uint8).reshape(h, width, 3) if h else None


# --------------------------------------------------------------------------- auto reframe
def reframe_size(iw, ih, ratio):
    """(w, h) fractions of the source for the largest box of picture ratio (w/h) inside it."""
    k = ratio * ih / max(1, iw)  # w_frac / h_frac
    return (round(k, 5), 1.0) if k <= 1.0 else (1.0, round(1.0 / k, 5))


def track_subject(src, t0, t1, every=0.5, on_progress=None, cancel=None):
    """Where the subject is between source times t0..t1: [[src_t, cx, cy], ...] (centre, fractions of the frame).
    Uses the AI person model when it is there (the centre of the person), else the centre of the frame."""
    from . import bgremove as BR
    use_ai = BR.available()
    try:
        if use_ai:
            BR.session()
    except Exception:
        use_ai = False
    w, h = 256, 144
    fps = 1.0 / every
    r = subprocess.run([tool("ffmpeg"), "-v", "error", "-ss", "%.3f" % t0, "-t", "%.3f" % max(0.1, t1 - t0), "-i", src,
                        "-vf", "fps=%.4f,scale=%d:%d,format=rgb24" % (fps, w, h), "-f", "rawvideo", "-"],
                       capture_output=True, creationflags=NOWIN)
    n = len(r.stdout) // (w * h * 3)
    out = []
    for k in range(n):
        if cancel is not None and cancel.is_set():
            break
        cx, cy = 0.5, 0.5
        if use_ai:
            fr = np.frombuffer(r.stdout[k * w * h * 3:(k + 1) * w * h * 3], np.uint8).reshape(h, w, 3)
            mw, mh = BR.model_size(w, h)
            from PySide6.QtGui import QImage
            q = QImage(fr.data, w, h, w * 3, QImage.Format_RGB888).scaled(mw, mh)
            q = q.convertToFormat(QImage.Format_RGB888)
            arr = np.frombuffer(q.constBits(), np.uint8, count=q.sizeInBytes()).reshape(mh, q.bytesPerLine())[:, :mw * 3]
            m = BR.matte(arr.reshape(mh, mw, 3).copy()).astype(np.float32)
            tot = float(m.sum())
            if tot > mw * mh * 255 * 0.01:  # a person is there: the middle of the person (weighted)
                ys, xs = np.mgrid[0:mh, 0:mw]
                cx = float((m * xs).sum() / tot) / mw
                cy = float((m * ys).sum() / tot) / mh
        out.append([round(t0 + k * every, 3), round(cx, 4), round(cy, 4)])
        if on_progress:
            on_progress((k + 1) / max(1, n))
    if not out:
        out = [[round(t0, 3), 0.5, 0.5]]
    return out, use_ai


def smooth_track(pts, strength=3):
    """Calm the camera: moving average of the centre (no jitter)."""
    if len(pts) < 3:
        return pts
    xs = np.array([p[1] for p in pts])
    ys = np.array([p[2] for p in pts])
    k = max(1, int(strength))
    ker = np.ones(2 * k + 1) / (2 * k + 1)
    xs2 = np.convolve(np.pad(xs, k, mode="edge"), ker, mode="valid")
    ys2 = np.convolve(np.pad(ys, k, mode="edge"), ker, mode="valid")
    return [[p[0], round(float(x), 4), round(float(y), 4)] for p, x, y in zip(pts, xs2, ys2)]


def reframe_boxes(pts, wf, hf):
    """Centres -> left / top of the crop box (kept inside the frame): [[src_t, x, y], ...]."""
    return [[t, round(min(max(0.0, cx - wf / 2), 1.0 - wf), 5), round(min(max(0.0, cy - hf / 2), 1.0 - hf), 5)]
            for t, cx, cy in pts]


# --------------------------------------------------------------------------- multi-camera: sync by sound
def _pcm(src, t0, length, sr):
    r = subprocess.run([tool("ffmpeg"), "-v", "error", "-ss", "%.3f" % max(0.0, t0), "-t", "%.3f" % length, "-i", src,
                        "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True, creationflags=NOWIN)
    return np.frombuffer(r.stdout, np.float32).copy() if r.stdout else np.zeros(0, np.float32)


def audio_offset(ref_src, ref_t, other_src, other_t, length=60.0, sr=4000, max_lag=30.0):
    """How many seconds later the same sound happens in other (from other_t) than in ref (from ref_t): the lag that
    lines the two recordings up (cross-correlation of their loudness envelopes). None when there is no sound."""
    a = _pcm(ref_src, ref_t, length, sr)
    b = _pcm(other_src, max(0.0, other_t - max_lag), length + 2 * max_lag, sr)
    if a.size < sr or b.size < sr or float(np.abs(a).max()) < 1e-4 or float(np.abs(b).max()) < 1e-4:
        return None
    hop = sr // 100  # 10 ms envelope
    ea = np.abs(a[: a.size // hop * hop]).reshape(-1, hop).mean(axis=1)
    eb = np.abs(b[: b.size // hop * hop]).reshape(-1, hop).mean(axis=1)
    ea = (ea - ea.mean()) / (ea.std() + 1e-9)
    eb = (eb - eb.mean()) / (eb.std() + 1e-9)
    n = 1
    while n < ea.size + eb.size:
        n *= 2
    cc = np.fft.irfft(np.fft.rfft(eb, n) * np.conj(np.fft.rfft(ea, n)), n)
    # cc[k] = sum eb[t + k] * ea[t]; negative k (other started later than ref) sit at the end of the array
    pre = min(max_lag, other_t)  # where b started relative to other_t
    L = int(max_lag * 100)
    p0 = int(round(pre * 100))
    lags = np.arange(max(-(ea.size - 1), p0 - L), min(eb.size, p0 + L + 1))
    vals = cc[lags % n]
    lag = int(lags[int(np.argmax(vals))])
    return round(lag * hop / sr - pre, 3)


def detect_silences(src, in_t=0.0, out_t=None, noise_db=-35.0, min_dur=0.45):
    """Return list of (start_s, end_s) silent intervals inside [in_t, out_t] relative to in_t."""
    import re
    dur = max(0.1, (out_t - in_t)) if out_t is not None else 36000.0
    cmd = [tool("ffmpeg"), "-nostdin", "-v", "info", "-ss", "%.3f" % max(0.0, in_t), "-t", "%.3f" % dur,
           "-i", src, "-vn", "-af", "silencedetect=noise=%.1fdB:d=%.2f" % (noise_db, min_dur),
           "-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NOWIN)
    silences = []
    cur_s = None
    for line in (r.stderr or "").splitlines():
        m1 = re.search(r"silence_start:\s*([0-9.]+)", line)
        if m1:
            cur_s = float(m1.group(1))
        m2 = re.search(r"silence_end:\s*([0-9.]+)", line)
        if m2 and cur_s is not None:
            e = float(m2.group(1))
            if e - cur_s >= min_dur:
                silences.append((round(cur_s, 3), round(e, 3)))
            cur_s = None
    return silences


def detect_beats(src, in_t=0.0, out_t=None, min_gap=0.35, sr=8000):
    """Return beat timestamps (seconds relative to in_t) using onset energy peaks."""
    dur = max(0.5, (out_t - in_t)) if out_t is not None else 600.0
    a = _pcm(src, in_t, min(dur, 600.0), sr)
    if a.size < sr:
        return []
    hop = sr // 50  # 20 ms frames
    n_frames = a.size // hop
    rms = np.sqrt((a[:n_frames * hop].reshape(n_frames, hop) ** 2).mean(axis=1) + 1e-12)
    diff = np.maximum(0.0, np.diff(rms, prepend=rms[0]))
    win = 25  # 0.5 s local mean
    ker = np.ones(win) / win
    local = np.convolve(diff, ker, mode="same")
    thresh = local * 1.8 + float(diff.std()) * 0.6
    beats = []
    last_t = -min_gap
    for idx in range(1, n_frames - 1):
        if diff[idx] > thresh[idx] and diff[idx] >= diff[idx - 1] and diff[idx] >= diff[idx + 1]:
            t = idx * (hop / sr)
            if t - last_t >= min_gap:
                beats.append(round(t, 3))
                last_t = t
    return beats
