"""Voice changer: ready-made voice modes with adjustable settings, so a creator can disguise their own voice.

How the sound is changed:
- pitch with Rubber Band (FFmpeg's rubberband filter, in the gyan.dev and BtbN builds the app ships; without it
  a resample + atempo fallback);
- formants (the "shape" of the voice): FFmpeg's pitch shift moves them along with the pitch, which is what makes
  a shifted voice sound like a chipmunk or a monster. formant_fix() puts them back frame by frame (numpy,
  spectral envelope by cepstrum) and moves them only by the formant setting, so the voice stays human;
- tone (bass / treble shelves) and optional effects (phone, whisper, robot).

The clip's length never changes, so captions and lip sync stay where they were.

A changed clip keeps where its sound came from in clip["voice"] ("src", "base", "info"), so the settings can be
changed again or switched off at any time: the original file is never touched.
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading

import numpy as np

from . import autotune as AT

SR = 48000

# key: (English name, pitch semitones, formant %, bass dB, treble dB, effect)
# Natural modes first: small, matched pitch + formant moves sound like another person, not an effect.
MODES = [
    ("off", "None (original voice)", 0.0, 0.0, 0.0, 0.0, "none"),
    ("deeper", "Deeper (natural)", -2.5, -6.0, 1.5, -1.0, "none"),
    ("lighter", "Lighter (natural)", 2.5, 5.0, -1.0, 1.0, "none"),
    ("heavy", "Heavy man", -4.5, -10.0, 3.0, -1.5, "none"),
    ("soft", "Soft and higher", 5.0, 12.0, -3.0, 2.0, "none"),
    ("older", "Older", -1.5, -4.0, 0.0, -4.0, "none"),
    ("younger", "Younger", 3.5, 8.0, -2.0, 2.5, "none"),
    ("phone", "Phone call", -1.0, -4.0, 0.0, 0.0, "phone"),
    ("whisper", "Whisper", 0.0, 0.0, -2.0, 2.0, "whisper"),
    ("robot", "Robot", -2.0, 0.0, 0.0, 0.0, "robot"),
    ("custom", "Custom", 0.0, 0.0, 0.0, 0.0, "none"),
]
MODE_KEYS = [m[0] for m in MODES]
EFFECTS = ["none", "phone", "whisper", "robot"]
NATURAL = ("deeper", "lighter", "heavy", "soft", "older", "younger")

# Feeling, added on top of the voice mode. key: (English name, pitch +st, bass +dB, treble +dB, presence dB, energy)
# Done with tone and dynamics only, so it stays natural: a slightly lower, warmer, softer voice reads calm or
# serious; a little higher, brighter and more compressed (punchier) voice reads energetic. Real acting (how the
# pitch rises and falls, where the pauses are) is in the recording itself and is not changed here.
EMOTIONS = [
    ("none", "None (neutral)", 0.0, 0.0, 0.0, 0.0, 0.0),
    ("calm", "Calm", -0.5, 1.0, -2.0, -2.0, -0.4),
    ("warm", "Warm", -0.3, 3.0, -1.5, 0.0, 0.0),
    ("serious", "Serious", -1.0, 2.0, 0.0, 1.5, 0.3),
    ("energetic", "Energetic", 1.0, 0.0, 1.5, 3.0, 0.7),
    ("happy", "Happy", 1.5, -1.0, 2.0, 2.0, 0.4),
    ("sad", "Soft / sad", -1.0, 0.5, -3.5, -2.5, -0.6),
]
EMOTION_KEYS = [e[0] for e in EMOTIONS]

LIMITS = {"pitch": (-12.0, 12.0), "formant": (-25.0, 25.0), "bass": (-12.0, 12.0), "treble": (-12.0, 12.0),
          "presence": (-12.0, 12.0), "energy": (-1.0, 1.0)}


def emotion(key):
    for e in EMOTIONS:
        if e[0] == key:
            return e
    return EMOTIONS[0]


def preset(mode, feeling="none"):
    """Default settings of a mode (a dict with every parameter), with a feeling."""
    for k, _nm, p, f, b, t, e in MODES:
        if k == mode:
            em = emotion(feeling)
            return {"mode": k, "pitch": p, "formant": f, "bass": b, "treble": t, "effect": e, "clarity": "smooth",
                    "emotion": em[0], "presence": em[5], "energy": em[6],
                    "tune": "off", "tune_key": "auto", "tune_scale": "major"}
    return preset("off", feeling)


def mode_name(mode):
    for m in MODES:
        if m[0] == mode:
            return m[1]
    return mode


def norm(p):
    """Settings with every key present, numbers clamped, unknown words replaced by defaults."""
    p = dict(p or {})
    base = preset(p.get("mode") if p.get("mode") in MODE_KEYS else "custom",
                  p.get("emotion") if p.get("emotion") in EMOTION_KEYS else "none")
    out = {"mode": base["mode"], "emotion": base["emotion"]}
    for k, (lo, hi) in LIMITS.items():
        try:
            v = float(p.get(k, base[k]))
        except (TypeError, ValueError):
            v = base[k]
        out[k] = round(max(lo, min(hi, v)), 2)
    out["effect"] = p.get("effect") if p.get("effect") in EFFECTS else base["effect"]
    out["clarity"] = p.get("clarity") if p.get("clarity") in ("smooth", "crisp") else "smooth"
    out["tune"] = p.get("tune") if p.get("tune") in AT.PRESET_KEYS else "off"
    out["tune_key"] = p.get("tune_key") if p.get("tune_key") in ["auto"] + AT.NOTES else "auto"
    out["tune_scale"] = p.get("tune_scale") if p.get("tune_scale") in AT.SCALES else "major"
    return out


def effective(p):
    """The numbers that are really used: the sliders plus the feeling's small pitch / bass / treble moves."""
    p = norm(p)
    em = emotion(p["emotion"])
    e = dict(p)
    for k, d in (("pitch", em[2]), ("bass", em[3]), ("treble", em[4])):
        lo, hi = LIMITS[k]
        e[k] = round(max(lo, min(hi, p[k] + d)), 2)
    return e


def is_off(p):
    e = effective(p)
    return (abs(e["pitch"]) < 0.05 and abs(e["formant"]) < 0.25 and abs(e["bass"]) < 0.05 and abs(e["treble"]) < 0.05
            and abs(e["presence"]) < 0.05 and abs(e["energy"]) < 0.02 and e["effect"] == "none" and e["tune"] == "off")


# ---------------------------------------------------------------- FFmpeg
_RB = {}


def has_rubberband(ffmpeg):
    """True when this FFmpeg has the Rubber Band filter (high quality pitch with formant control)."""
    if ffmpeg in _RB:
        return _RB[ffmpeg]
    ok = False
    try:
        from .media import NOWIN
    except Exception:  # pragma: no cover - outside the app
        NOWIN = 0
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, timeout=20, creationflags=NOWIN)
        ok = bool(re.search(r"^\s*\S+\s+rubberband\s", r.stdout.decode("utf-8", "replace"), re.M))
    except Exception:
        ok = False
    _RB[ffmpeg] = ok
    return ok


def _atempo(x):
    out = []
    while x > 2.0:
        out.append("atempo=2.0")
        x /= 2.0
    while x < 0.5:
        out.append("atempo=0.5")
        x /= 0.5
    if abs(x - 1.0) > 1e-4:
        out.append("atempo=%.6f" % x)
    return out


def _pitch_filters(pr, rubberband, clarity="smooth"):
    """Pitch only (FFmpeg moves the formants along with it here; formant_fix() puts them back)."""
    if abs(pr - 1.0) < 0.001:
        return []
    if rubberband:
        rb = "pitchq=quality:channels=together"
        rb += ":transients=crisp:window=short" if clarity == "crisp" else ":transients=mixed"
        return ["rubberband=pitch=%.6f:%s" % (pr, rb)]
    # no Rubber Band in this FFmpeg: resample + WSOLA time stretch back to the same length
    return ["asetrate=%d" % int(round(SR * pr)), "aresample=%d" % SR] + _atempo(1.0 / pr)


def _tone_filters(p):
    """Tone (bass / treble) and the mode's effect, then a limiter so nothing clips."""
    out = []
    if p["energy"] >= 0.02:  # punchier: steady loudness, words stand out
        e = p["energy"]
        out.append("acompressor=threshold=%.3f:ratio=%.2f:attack=8:release=160:makeup=%.2f"
                   % (0.18 - 0.08 * e, 1.5 + 2.5 * e, 1.0 + 1.2 * e))
    elif p["energy"] <= -0.02:  # softer and a little quieter
        out.append("volume=%.2fdB" % (3.0 * p["energy"]))
    if abs(p["presence"]) >= 0.05:
        out.append("equalizer=f=3000:t=o:w=1.2:g=%.2f" % p["presence"])
    if abs(p["bass"]) >= 0.05:
        out.append("bass=g=%.2f:f=160:w=0.7" % p["bass"])
    if abs(p["treble"]) >= 0.05:
        out.append("treble=g=%.2f:f=5000:w=0.7" % p["treble"])
    e = p["effect"]
    if e == "phone":
        out += ["highpass=f=320:p=2", "lowpass=f=3300:p=2",
                "acompressor=threshold=0.125:ratio=4:attack=5:release=120:makeup=2"]
    elif e == "whisper":
        out.append("afftfilt=real='hypot(re,im)*cos((random(0)*2-1)*2*3.14)'"
                   ":imag='hypot(re,im)*sin((random(1)*2-1)*2*3.14)':win_size=128:overlap=0.8")
    elif e == "robot":
        out.append("afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512:overlap=0.75")
    if out:
        out.append("alimiter=limit=0.95:attack=1:level=0")
    return out


def needs_formant_fix(p):
    p = effective(p)
    return abs(p["pitch"]) >= 0.05 or abs(p["formant"]) >= 0.25


def filters(p, rubberband=True):
    """FFmpeg-only version of the voice (a list of filters). Used in the export only when a clip's rendered file
    is missing: it has the pitch, tone and effect, but not the formant correction of render()."""
    p = effective(p)
    if is_off(p):
        return []
    out = ["aformat=sample_fmts=fltp:sample_rates=%d" % SR]
    out += _pitch_filters(2.0 ** (p["pitch"] / 12.0), rubberband, p["clarity"])
    tone = _tone_filters(p)
    return out + (tone or ["alimiter=limit=0.95:attack=1:level=0"])


def chain(p, rubberband=True):
    """filters() as one FFmpeg filter string ("" when nothing changes)."""
    return ",".join(filters(p, rubberband))


def signature(p, src, start, length, rubberband=True):
    """A short id of one render: same source part + same settings = same file."""
    try:
        st = os.stat(src)
        stamp = (st.st_size, int(st.st_mtime))
    except OSError:
        stamp = (0, 0)
    blob = json.dumps([os.path.abspath(src), stamp, round(float(start), 3), round(float(length), 3),
                       norm(p), bool(rubberband), ENGINE], sort_keys=True)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:12]


ENGINE = 2  # bump when the sound of render() changes, so old renders are made again


# ---------------------------------------------------------------- formants (numpy)
N_FFT, HOP = 2048, 512


def f0_median(x, sr=SR):
    """Median pitch (Hz) of the voiced parts of a mono signal, or 0 when there is no clear voice."""
    d = 4
    n = len(x) // d * d
    if n < sr:
        return 0.0
    y = np.asarray(x[:n], dtype=np.float32).reshape(-1, d).mean(1)  # 12 kHz, enough for pitch
    fs = sr / d
    fl, hop = 1024, 256
    step = max(1, (len(y) - fl) // hop // 400)  # at most ~400 frames, spread over the clip
    idx = np.arange(0, len(y) - fl, hop * step)
    if not len(idx):
        return 0.0
    fr = y[idx[:, None] + np.arange(fl)] * np.hanning(fl).astype(np.float32)
    e = (fr ** 2).sum(1)
    keep = e > max(1e-8, np.percentile(e, 60) * 0.2)
    fr = fr[keep]
    if not len(fr):
        return 0.0
    ac = np.fft.irfft(np.abs(np.fft.rfft(fr, 4096, axis=1)) ** 2, axis=1)
    lo, hi = int(fs / 450), int(fs / 60)
    lag = lo + np.argmax(ac[:, lo:hi], axis=1)
    strength = ac[np.arange(len(ac)), lag] / np.maximum(ac[:, 0], 1e-12)
    v = strength > 0.45
    if v.sum() < 5:
        return 0.0
    return float(np.median(fs / lag[v]))


def _env(mag, cut, passes=0):
    """Spectral envelope (log), one row per frame; cut is one cepstral quefrency per row.
    passes > 0: "true envelope" (Roebel & Rodet): the curve is pushed up onto the harmonic peaks, so it does not
    depend on how far apart the harmonics are (a low voice and a high voice of the same shape get the same curve)."""
    L = np.log(np.maximum(mag, 1e-7))
    n = (L.shape[1] - 1) * 2
    q = np.minimum(np.arange(n), n - np.arange(n))
    keep = q[None, :] < np.asarray(cut, dtype=float).reshape(-1, 1)
    A = L
    for _ in range(passes + 1):
        c = np.fft.irfft(A, n, axis=1)
        c *= keep
        V = np.fft.rfft(c, axis=1).real
        A = np.maximum(L, V)
    return V


def _periods(mag):
    """Pitch period (samples) of each frame from its spectrum, 0 where the frame has no clear pitch.
    A half period that is almost as strong wins, so an octave mistake never makes the envelope too sharp."""
    n = (mag.shape[1] - 1) * 2
    ac = np.fft.irfft(mag.astype(np.float64) ** 2, n, axis=1)
    ac /= np.maximum(ac[:, :1], 1e-12)
    lo, hi = int(SR / 500), int(SR / 60)
    lag = lo + np.argmax(ac[:, lo:hi], axis=1)
    rows = np.arange(len(ac))
    st = ac[rows, lag]
    half = lag // 2
    ok_half = (half >= lo) & (ac[rows, np.maximum(half, 1)] > 0.85 * st)
    lag = np.where(ok_half, half, lag)
    st = np.where(ok_half, ac[rows, np.maximum(half, 1)], st)
    return np.where(st > VOICED, lag, 0)


CUT_FACTOR, CUT_UNVOICED, PASSES, VOICED = 0.6, 120, 8, 0.5


def formant_fix(y, x, out, fr, pr=1.0, on_progress=None):
    """out = y with the spectral envelope (formants) of x moved by fr. y, out: (n, 2) float32; x: (n,) float32.
    y is the pitch-shifted sound (pitch ratio pr; its formants moved with the pitch); x is the original. Frame by frame the shifted
    envelope is replaced by the original one (scaled in frequency by fr): the pitch stays new, the voice's shape
    is the one you asked for. Works in blocks, so hours of sound need little memory."""
    n = len(y)
    N, H = N_FFT, HOP
    w = np.hanning(N + 1)[:N].astype(np.float32)
    k = np.arange(N // 2 + 1)
    src = k / float(fr)
    i0 = np.clip(np.floor(src).astype(int), 0, N // 2)
    i1 = np.clip(i0 + 1, 0, N // 2)
    fa = np.clip(src - i0, 0.0, 1.0)
    first = -N  # frames start before 0 so the edges get full overlap
    nf = (n - first) // H + 1
    out[:] = 0.0

    def grab(arr, s0, s1):
        a0, a1 = max(0, s0), min(n, s1)
        shape = (s1 - s0,) + arr.shape[1:]
        buf = np.zeros(shape, dtype=np.float32)
        if a1 > a0:
            buf[a0 - s0:a1 - s0] = arr[a0:a1]
        return buf

    B = 192
    for b in range(0, nf, B):
        e = min(nf, b + B)
        s0 = first + b * H
        s1 = first + (e - 1) * H + N
        yb, xb = grab(y, s0, s1), grab(x, s0, s1)
        idx = (np.arange(e - b) * H)[:, None] + np.arange(N)
        X = np.fft.rfft(xb[idx] * w, axis=1)
        Ym = np.fft.rfft(yb[idx].mean(2) * w, axis=1)
        mx, my = np.abs(X), np.abs(Ym)
        per = _periods(mx)  # the envelope is as sharp as each frame's own pitch allows (y's pitch = x's * pr)
        ex, ey = _env(mx, CUT_UNVOICED), _env(my, CUT_UNVOICED)  # breath, consonants: plain smooth curve
        v = per > 0
        if v.any():  # voiced frames: true envelope on the harmonic peaks
            cx = np.clip(CUT_FACTOR * per[v], 30, 420)
            ex[v] = _env(mx[v], cx, PASSES)
            ey[v] = _env(my[v], np.clip(cx / float(pr), 30, 420), PASSES)
        g = np.exp(np.clip(ex[:, i0] * (1 - fa) + ex[:, i1] * fa - ey, -3.0, 3.0)).astype(np.float32)
        acc = np.zeros((s1 - s0, y.shape[1]), dtype=np.float32)
        for ch in range(y.shape[1]):
            Y = np.fft.rfft(yb[idx, ch] * w, axis=1)
            z = (np.fft.irfft(Y * g, N, axis=1) * w).astype(np.float32)
            for j in range(e - b):
                acc[j * H:j * H + N, ch] += z[j]
        acc /= 1.5  # Hann x Hann at 75 % overlap
        a0, a1 = max(0, s0), min(n, s1)
        if a1 > a0:
            out[a0:a1] += acc[a0 - s0:a1 - s0]
        if on_progress:
            on_progress(e / float(nf))


def _ff(cmd, nowin, on_progress=None, length=1.0):
    cmd = cmd[:1] + ["-nostdin", "-y", "-v", "error", "-progress", "pipe:1", "-nostats"] + cmd[1:]
    pr = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=nowin)
    err = []
    th = threading.Thread(target=lambda: err.append(pr.stderr.read()), daemon=True)
    th.start()
    for line in pr.stdout:
        m = re.match(rb"out_time_(?:us|ms)=(\d+)", line.strip())
        if m and on_progress:
            try:
                on_progress(min(1.0, int(m.group(1)) / 1e6 / max(0.05, length)))
            except Exception:
                pass
    pr.wait()
    th.join(5)
    if pr.returncode != 0:
        raise RuntimeError((b"".join(err)).decode("utf-8", "replace")[-500:] or "FFmpeg failed")


def render(src, out, start, length, p, ffmpeg, on_progress=None, nowin=0, info=None):
    """Write the changed voice of src[start : start+length] to out (48 kHz stereo wav, exactly `length` long).
    1) FFmpeg: the original part as raw float; 2) FFmpeg: new pitch (Rubber Band); 3) numpy: formants back in
    place / moved by the formant setting; 4) numpy: auto-tune (last, so the notes land in key);
    5) FFmpeg: tone, effect, limiter -> wav. info (a dict) gets "key": the auto-tune key used."""
    p = effective(p)
    rb = has_rubberband(ffmpeg)
    length = max(0.05, float(length))
    n = int(round(length * SR))
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="vfx_", dir=os.path.dirname(os.path.abspath(out)))
    fix = needs_formant_fix(p)
    tun = p["tune"] != "off"
    w_all = [0.15, 0.3 if fix else 0.0, 0.4 if fix else 0.0, 0.2 if tun else 0.0, 0.15]  # progress share per step

    def prog(stage):
        def f(x):
            if on_progress:
                on_progress(min(1.0, (sum(w_all[:stage]) + w_all[stage] * x) / sum(w_all)))
        return f
    trim = ["apad", "atrim=end_sample=%d" % n]
    raw = ["-f", "f32le", "-ar", str(SR), "-ac", "2"]
    try:
        xf = os.path.join(tmp, "x.f32")
        _ff([ffmpeg, "-ss", "%.3f" % max(0.0, float(start)), "-t", "%.3f" % length, "-i", src, "-vn",
             "-af", ",".join(["aformat=sample_fmts=flt:sample_rates=%d:channel_layouts=stereo" % SR] + trim)]
            + raw + [xf], nowin, prog(0), length)
        cur = xf
        if fix:
            pr_ = 2.0 ** (p["pitch"] / 12.0)
            fr_ = 1.0 + p["formant"] / 100.0
            yf = xf
            pf = _pitch_filters(pr_, rb, p["clarity"])
            if pf:
                yf = os.path.join(tmp, "y.f32")
                _ff([ffmpeg] + raw + ["-i", xf, "-af", ",".join(pf + trim)] + raw + [yf], nowin, prog(1), length)
            prog(1)(1.0)
            x2 = np.memmap(xf, dtype=np.float32, mode="r").reshape(-1, 2)[:n]
            y2 = np.memmap(yf, dtype=np.float32, mode="r").reshape(-1, 2)[:n]
            xm = x2.mean(1)
            zf = os.path.join(tmp, "z.f32")
            z = np.memmap(zf, dtype=np.float32, mode="w+", shape=(len(y2), 2))
            formant_fix(y2, xm, z, fr_, pr_, prog(2))
            z.flush()
            del z, x2, y2, xm
            cur = zf
        if tun:
            src2 = np.memmap(cur, dtype=np.float32, mode="r").reshape(-1, 2)[:n]
            tf = os.path.join(tmp, "t.f32")
            tz = np.memmap(tf, dtype=np.float32, mode="w+", shape=(len(src2), 2))
            used = AT.tune(src2, tz, p["tune"], p["tune_key"], p["tune_scale"], prog(3))
            tz.flush()
            del tz, src2
            cur = tf
            if info is not None:
                info["key"] = used
        part = out + ".part.wav"
        tone = _tone_filters(p) or ["alimiter=limit=0.99:attack=1:level=0"]
        _ff([ffmpeg] + raw + ["-i", cur, "-af", ",".join(tone + trim), "-ar", str(SR), "-ac", "2",
                              "-c:a", "pcm_s16le", part], nowin, prog(4), length)
        os.replace(part, out)
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    if on_progress:
        on_progress(1.0)
    return out


# ---------------------------------------------------------------- clips
def source_of(a):
    """(file, start, length) of the ORIGINAL sound under this clip, whether or not a voice is already applied."""
    v = a.get("voice")
    if v and v.get("src"):
        base = float(v.get("base", 0.0))
        return v["src"], base + float(a["in"]), float(a["out"]) - float(a["in"])
    return a["src"], float(a["in"]), float(a["out"]) - float(a["in"])


def plan(a, p, folder, ffmpeg):
    """What to render for clip a with settings p: (src, start, length, out_file) or None when p is off."""
    if is_off(p):
        return None
    src, start, length = source_of(a)
    sig = signature(p, src, start, length, has_rubberband(ffmpeg))
    return src, start, length, os.path.join(folder, "voice_%s_%s.wav" % (a.get("id", "x"), sig))


def apply_rendered(a, p, src, start, out, out_info):
    """Clip a now plays the rendered file `out` (made from src at `start`), remembering the original."""
    v = a.get("voice") or {}
    orig_info = v.get("info") if v.get("src") else a.get("info")
    a["voice"] = dict(norm(p), src=src, base=float(start), info=orig_info)
    length = float(a["out"]) - float(a["in"])
    a["src"], a["in"], a["out"] = out, 0.0, length
    a["info"] = out_info


def remove(a):
    """Back to the original voice (no file is deleted: undo may still need it)."""
    v = a.pop("voice", None)
    if not v or not v.get("src"):
        return False
    base = float(v.get("base", 0.0))
    a["src"], a["in"], a["out"] = v["src"], base + float(a["in"]), base + float(a["out"])
    if v.get("info"):
        a["info"] = v["info"]
    return True


def settings_of(a):
    """The voice settings of clip a (off when none)."""
    v = a.get("voice")
    return norm(v) if v else preset("off")


def export_source(a):
    """For the export: (src, in, extra_filter). When a rendered file went missing (project moved, temp cleaned),
    the original is used with the voice filters inline, so the export still has the changed voice."""
    v = a.get("voice")
    if not v or not v.get("src") or os.path.exists(a["src"]) or not os.path.exists(v["src"]):
        return a["src"], float(a["in"]), ""
    from .paths import tool
    ff = tool("ffmpeg")
    return v["src"], float(v.get("base", 0.0)) + float(a["in"]), chain(v, has_rubberband(ff))
