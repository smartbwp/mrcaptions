"""Auto-tune: pulls the voice's pitch onto the notes of a key, from a gentle touch to the hard robotic jump.

How:
1. pitch track (autocorrelation, 5 ms steps) of the voice;
2. the key: picked by the user, or found from the voice's notes (Krumhansl key profiles);
3. each moment's target = nearest note of the scale; the correction glides there at the preset's speed
   (natural keeps vibrato and slides, hard snaps instantly - the well-known robotic style);
4. TD-PSOLA moves the pitch: grains of two periods, cut at each pitch period of the voice, are laid again at the
   target period. The grains carry the voice's own formants, so it stays the same person, and the length is kept.
Numpy only, block by block on memmaps, so long clips need little memory."""
import numpy as np

SR = 48000
NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
SCALES = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10), "chromatic": tuple(range(12))}
# key: (English name, retune time ms, amount 0..1)
PRESETS = [("off", "None", 0, 0.0), ("natural", "Natural (subtle)", 120.0, 0.6),
           ("medium", "Medium", 45.0, 0.9), ("hard", "Hard (robotic)", 0.0, 1.0)]
PRESET_KEYS = [p[0] for p in PRESETS]
_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
HOP = 240  # 5 ms at 48 kHz


def preset(key):
    for p in PRESETS:
        if p[0] == key:
            return p
    return PRESETS[0]


# ---------------------------------------------------------------- pitch track
def track(x, sr=SR):
    """Pitch (Hz, 0 = no pitch) every HOP samples of the mono signal x."""
    d = 4
    n = len(x)
    fs = sr / d
    nf = n // HOP + 1
    f0 = np.zeros(nf, dtype=np.float64)
    fl = 512  # 43 ms at 12 kHz: two periods of a 60 Hz voice
    lo, hi = int(fs / 900), int(fs / 60)
    B = 2048
    for b in range(0, nf, B):
        e = min(nf, b + B)
        s0 = b * HOP - fl * d // 2
        s1 = (e - 1) * HOP + fl * d // 2 + d
        a0, a1 = max(0, s0), min(n, s1)
        seg = np.zeros(s1 - s0, dtype=np.float32)
        seg[a0 - s0:a1 - s0] = x[a0:a1]
        seg = seg[:(len(seg) // d) * d].reshape(-1, d).mean(1)
        idx = (np.arange(e - b) * (HOP // d))[:, None] + np.arange(fl)
        idx = np.minimum(idx, len(seg) - 1)
        fr = seg[idx]
        fr = fr - fr.mean(1, keepdims=True)
        en = (fr ** 2).sum(1)
        ac = np.fft.irfft(np.abs(np.fft.rfft(fr * np.hanning(fl), 2048, axis=1)) ** 2, axis=1)[:, :hi + 2]
        ac /= np.maximum(ac[:, :1], 1e-12)
        lag = lo + np.argmax(ac[:, lo:hi], axis=1)
        rows = np.arange(len(ac))
        st = ac[rows, lag]
        half = lag // 2  # octave guard: a half period almost as strong is the real one
        okh = (half >= lo) & (ac[rows, np.maximum(half, 1)] > 0.85 * st)
        lag = np.where(okh, half, lag)
        st = np.where(okh, ac[rows, np.maximum(half, 1)], st)
        a_, c_ = ac[rows, lag - 1], ac[rows, np.minimum(lag + 1, ac.shape[1] - 1)]
        den = a_ - 2 * ac[rows, lag] + c_
        frac = np.where(np.abs(den) > 1e-9, 0.5 * (a_ - c_) / np.where(np.abs(den) > 1e-9, den, 1), 0.0)
        per = lag + np.clip(frac, -0.5, 0.5)
        loud = en > max(1e-7, float(np.percentile(en, 50)) * 0.05) if len(en) else en > 0
        f0[b:e] = np.where((st > 0.55) & loud, fs / per, 0.0)
    # 5-frame median: removes single wrong frames
    if nf >= 5:
        p = np.pad(f0, 2, mode="edge")
        m = np.median(np.stack([p[i:i + nf] for i in range(5)]), axis=0)
        f0 = np.where(f0 > 0, np.where(np.abs(np.log2(np.maximum(f0, 1) / np.maximum(m, 1))) > 0.4, m, f0), 0.0)
    return f0


# ---------------------------------------------------------------- key
def detect_key(f0):
    """(tonic 0..11, 'major'|'minor', confidence 0..1) from the pitch track's notes."""
    v = f0[f0 > 0]
    if len(v) < 40:
        return 0, "chromatic", 0.0
    midi = 69 + 12 * np.log2(v / 440.0)
    hist = np.bincount(np.round(midi).astype(int) % 12, minlength=12).astype(float)
    best = (-2.0, 0, "major")
    for t in range(12):
        h = np.roll(hist, -t)
        for name, prof in (("major", _MAJ), ("minor", _MIN)):
            r = float(np.corrcoef(h, prof)[0, 1])
            if r > best[0]:
                best = (r, t, name)
    return best[1], best[2], max(0.0, best[0])


def key_name(tonic, scale):
    return "Chromatic" if scale == "chromatic" else "%s %s" % (NOTES[tonic % 12], scale)


# ---------------------------------------------------------------- target pitch
def target(f0, tonic, scale, retune_ms, amount):
    """The corrected pitch (Hz) of each frame, 0 where the voice has no pitch."""
    out = np.zeros_like(f0)
    voiced = f0 > 0
    if not voiced.any() or amount <= 0:
        return np.where(voiced, f0, 0.0)
    allowed = np.array(sorted({(tonic + s) % 12 for s in SCALES.get(scale, SCALES["chromatic"])}))
    m = np.zeros_like(f0)
    m[voiced] = 69 + 12 * np.log2(f0[voiced] / 440.0)
    cands = (np.floor(m / 12)[:, None] - 1 + np.arange(3)[None, :])[:, :, None] * 12 + allowed[None, None, :]
    cands = cands.reshape(len(m), -1)
    note = cands[np.arange(len(m)), np.argmin(np.abs(cands - m[:, None]), axis=1)]
    off = note - m  # semitones to move this frame
    a = 1.0 if retune_ms <= 0 else 1.0 - np.exp(-(HOP / SR * 1000.0) / retune_ms)
    sm = np.zeros_like(off)
    prev = None
    for i in range(len(off)):  # one-pole glide of the correction, restarted at each new phrase
        if not voiced[i]:
            prev = None
            continue
        prev = off[i] if (prev is None or a >= 1.0) else prev + a * (off[i] - prev)
        sm[i] = prev
    out[voiced] = 440.0 * 2 ** ((m[voiced] + amount * sm[voiced] - 69) / 12.0)
    return out


# ---------------------------------------------------------------- PSOLA
def _marks(x, f0):
    """Analysis pitch marks (sample positions) and the period at each, through voiced stretches."""
    n = len(x)
    t_f = np.arange(len(f0)) * HOP
    marks, pers = [], []
    i = 0
    nf = len(f0)
    while i < nf:
        if f0[i] <= 0:
            i += 1
            continue
        j = i
        while j < nf and f0[j] > 0:
            j += 1
        s, e = t_f[i], min(n - 1, t_f[j - 1] + HOP)
        P = SR / f0[i]
        w0 = int(s)
        w1 = min(n, int(s + P))
        m = w0 + int(np.argmax(np.abs(x[w0:w1]))) if w1 > w0 else w0
        while m < e:
            fi = min(nf - 1, int(round(m / HOP)))
            P = SR / f0[fi] if f0[fi] > 0 else P
            marks.append(m)
            pers.append(P)
            nxt = m + P
            r = max(1, int(P * 0.2))  # land on the next waveform peak, near one period on
            a0, a1 = int(nxt) - r, min(n, int(nxt) + r + 1)
            if a1 <= a0 or a0 < 0:
                break
            m = a0 + int(np.argmax(np.abs(x[a0:a1])))
            if m <= marks[-1]:
                m = int(nxt)
        i = j
    return np.array(marks, dtype=np.int64), np.array(pers, dtype=np.float64)


def apply(y, out, f0, tgt, on_progress=None):
    """TD-PSOLA: out (n, ch) = y (n, ch) with the pitch moved from f0 to tgt (per HOP frame). Length kept.
    Where there is no pitch the sound is copied unchanged (overlap-add of 5 ms Hann grains)."""
    n, ch = y.shape
    xm = np.asarray(y[:, 0] if ch == 1 else y.mean(1), dtype=np.float32)
    marks, pers = _marks(xm, f0)
    out[:] = 0.0
    wsum = np.zeros(n, dtype=np.float32)
    nf = len(f0)
    t = 0.0
    UV = 240  # unvoiced grain half-length (5 ms)
    k = 0  # index into marks, moves forward
    step = 0
    wins = {}
    while t < n:
        fi = min(nf - 1, int(t // HOP))
        if f0[fi] > 0 and tgt[fi] > 0 and len(marks):
            while k + 1 < len(marks) and abs(marks[k + 1] - t) <= abs(marks[k] - t):
                k += 1
            c, P = int(marks[k]), int(round(pers[k]))
            s_c = int(round(t))
            adv = SR / tgt[fi]
        else:
            c = s_c = int(round(t))
            P = UV
            adv = UV
        g0, g1 = c - P, c + P
        a0, a1 = max(0, g0), min(n, g1)
        o0 = s_c - (c - a0)
        o1 = o0 + (a1 - a0)
        b0, b1 = max(0, o0), min(n, o1)
        if b1 > b0:
            w = wins.get(P)
            if w is None:
                w = wins[P] = np.hanning(2 * P + 2)[1:-1].astype(np.float32)
            win = w[a0 - g0 + (b0 - o0):a0 - g0 + (b0 - o0) + (b1 - b0)]
            src = y[a0 + (b0 - o0):a0 + (b0 - o0) + (b1 - b0)]
            out[b0:b1] += src * win[:, None]
            wsum[b0:b1] += win
        t += max(16.0, adv)
        step += 1
        if on_progress and step % 4000 == 0:
            on_progress(min(1.0, t / n))
    nz = wsum > 1e-3
    out[nz] /= wsum[nz][:, None]
    if on_progress:
        on_progress(1.0)


def tune(y, out, preset_key="medium", key="auto", scale="major", on_progress=None):
    """Auto-tune y into out (both (n, ch) float32). Returns the key used, as text ('A minor', 'Chromatic')."""
    _k, _nm, retune, amount = preset(preset_key)
    xm = np.asarray(y.mean(1), dtype=np.float32)
    f0 = track(xm)
    if on_progress:
        on_progress(0.15)
    if key == "auto" and scale != "chromatic":  # the key the voice is in; all 12 notes when it is not clear
        tonic, scale, conf = detect_key(f0)
        if conf < 0.45:
            tonic, scale = 0, "chromatic"
    elif key == "auto":
        tonic = 0
    else:
        tonic = NOTES.index(key) if key in NOTES else 0
    tgt = target(f0, tonic, scale, retune, amount)
    apply(y, out, f0, tgt, (lambda f: on_progress(0.15 + 0.85 * f)) if on_progress else None)
    return key_name(tonic, scale)
