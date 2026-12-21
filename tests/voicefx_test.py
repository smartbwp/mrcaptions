"""Voice changer checks (no Qt needed): python tests/voicefx_test.py

A synthetic voice (a vowel with a real pitch and real formants) goes through every mode, then the result is measured:
- the length stays exactly the same (captions and lip sync do not move),
- the pitch moves by the mode's semitones,
- the formants move only by the mode's formant %, not with the pitch (that is what keeps it human),
- a click stays at the same time (no delay), nothing clips,
- the export graph uses the rendered file, and the voice filters inline when that file is gone.
"""
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from acs import autotune as AT, sequence as Q, voicefx as VF  # noqa: E402
from acs.paths import tool  # noqa: E402

FF = os.environ.get("MRC_TEST_FFMPEG") or tool("ffmpeg")  # MRC_TEST_FFMPEG: try another FFmpeg build
SR = 48000
F0, FORMANTS = 120.0, (700.0, 1220.0, 2600.0)
fails = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


def write_wav(path, x, sr=SR):
    y = np.clip(x, -1, 1)
    y = (np.stack([y, y], 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(y.tobytes())


def read_wav(path):
    with wave.open(path) as w:
        n, sr, ch = w.getnframes(), w.getframerate(), w.getnchannels()
        x = np.frombuffer(w.readframes(n), dtype=np.int16).reshape(-1, ch)[:, 0].astype(float) / 32767
    return x, sr


def resonator(x, f, bw, sr):
    r = np.exp(-np.pi * bw / sr)
    a1, a2 = -2 * r * np.cos(2 * np.pi * f / sr), r * r
    y = np.zeros_like(x)
    for i in range(len(x)):
        y[i] = x[i] - a1 * (y[i - 1] if i else 0) - a2 * (y[i - 2] if i > 1 else 0)
    return y


def synth_voice(dur=3.0):
    """A sung /a/: glottal pulses at F0 (with a little vibrato) through three formant resonators."""
    t = np.arange(int(dur * SR)) / SR
    f = F0 * (1 + 0.01 * np.sin(2 * np.pi * 5 * t))
    ph = np.cumsum(f) / SR
    src = (ph % 1.0) ** 2 * (1 - (ph % 1.0)) * 6.75 - 0.5  # smooth glottal-like pulse
    src = np.diff(src, prepend=src[0])
    y = src
    for fm, bw in zip(FORMANTS, (90, 110, 160)):
        y = resonator(y, fm, bw, SR) * (1 - np.exp(-np.pi * bw / SR))
    y = y / np.max(np.abs(y)) * 0.5
    env = np.minimum(1, np.minimum(t / 0.05, (dur - t) / 0.05))
    return y * env


def synth_sentence(dur=4.0):
    """Speech-like: the pitch glides 100 -> 170 -> 110 Hz, the vowel changes every 0.4 s, breath noise bursts."""
    rng = np.random.default_rng(3)
    t = np.arange(int(dur * SR)) / SR
    f = np.interp(t, [0, dur * 0.4, dur], [100, 170, 110])
    ph = np.cumsum(f) / SR
    src = np.diff((ph % 1.0) ** 2 * (1 - (ph % 1.0)) * 6.75, prepend=0.0)
    vowels = [(700, 1220, 2600), (300, 2300, 3000), (350, 800, 2400)]
    out = np.zeros_like(t)
    seg = int(0.4 * SR)
    for k in range(0, len(t), seg):
        y = src[k:k + seg].copy()
        if (k // seg) % 3 == 2:
            y = y * 0.2 + rng.standard_normal(len(y)) * 0.02  # a breathy, consonant-like part
        for fm, bw in zip(vowels[(k // seg) % 3], (90, 110, 160)):
            y = resonator(y, fm, bw, SR) * (1 - np.exp(-np.pi * bw / SR))
        out[k:k + seg] = y
    out = out / np.max(np.abs(out)) * 0.5
    return out * np.minimum(1, np.minimum(t / 0.05, (dur - t) / 0.05))


def synth_notes(freqs, each=0.5, vib=0.012):
    """A sung line: one vowel, a note per `each` seconds (with vibrato), so a key can be heard in it."""
    t = np.arange(int(len(freqs) * each * SR)) / SR
    f = np.repeat(freqs, int(each * SR))[:len(t)] * (1 + vib * np.sin(2 * np.pi * 5.5 * t))
    ph = np.cumsum(f) / SR
    y = np.diff((ph % 1.0) ** 2 * (1 - (ph % 1.0)) * 6.75, prepend=0.0)
    for fm, bw in zip(FORMANTS, (90, 110, 160)):
        y = resonator(y, fm, bw, SR) * (1 - np.exp(-np.pi * bw / SR))
    return (y / np.max(np.abs(y)) * 0.5).astype(np.float32)


def cents_off(f):
    m = 69 + 12 * np.log2(f / 440.0)
    return np.abs(m - np.round(m)) * 100


def pitch(x, sr):
    seg = x[int(0.5 * sr):int(2.5 * sr)]
    vals = []
    hop = int(0.04 * sr)
    for k in range(0, len(seg) - 2048, hop):
        fr = seg[k:k + 2048] * np.hanning(2048)
        ac = np.fft.irfft(np.abs(np.fft.rfft(fr, 8192)) ** 2)
        lo, hi = int(sr / 500), int(sr / 50)
        lag = lo + int(np.argmax(ac[lo:hi]))
        vals.append(sr / lag)
    return float(np.median(vals))


def formants(x, sr):
    """F1, F2 (Hz): the peaks of the curve through the harmonics' levels."""
    f0 = pitch(x, sr)
    seg = x[int(0.5 * sr):int(2.5 * sr)]
    n = 1 << 16
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), n))
    f = np.fft.rfftfreq(n, 1 / sr)
    hs, amps, k = [], [], 1
    while k * f0 < 4000:
        m = (f > k * f0 - f0 / 4) & (f < k * f0 + f0 / 4)
        i = int(np.argmax(spec * m))
        hs.append(f[i])
        amps.append(np.log(spec[i] + 1e-9))
        k += 1
    hs, amps = np.array(hs), np.array(amps)

    def peak(lo, hi):
        """Strongest harmonic in [lo, hi], refined by a parabola through it and its neighbours."""
        m = np.where((hs >= lo) & (hs <= hi))[0]
        i = int(m[np.argmax(amps[m])])
        if 0 < i < len(hs) - 1:
            a_, b_, c_ = amps[i - 1], amps[i], amps[i + 1]
            d = 0.5 * (a_ - c_) / (a_ - 2 * b_ + c_) if (a_ - 2 * b_ + c_) else 0.0
            return float(hs[i] + max(-0.5, min(0.5, d)) * f0)
        return float(hs[i])
    p1 = peak(450, 1050)
    return p1, peak(p1 + 250, 1800)


def _lpc_env(sig, sr, order=14, d=4):
    """Smooth spectral envelope (LPC at 12 kHz, frames of 0.5-2.5 s averaged): the voice's shape without the
    harmonics, so the result does not jump with where the harmonics happen to fall."""
    y = np.asarray(sig, dtype=float)
    y = y[:len(y) // d * d].reshape(-1, d).mean(1)
    fs = sr / d
    fl, hop = 512, 128
    w = np.hanning(fl)
    acc, k = np.zeros(1025), 0
    for s in range(int(0.5 * fs), min(len(y) - fl, int(2.5 * fs)), hop):
        fr = y[s:s + fl] * w
        if np.sum(fr ** 2) < 1e-6:
            continue
        r = np.correlate(fr, fr, "full")[fl - 1:fl + order]
        R = np.array([[r[abs(i - j)] for j in range(order)] for i in range(order)]) + np.eye(order) * r[0] * 1e-6
        a = np.linalg.solve(R, r[1:order + 1])
        acc += -np.log(np.maximum(np.abs(np.fft.rfft(np.concatenate([[1.0], -a]), 2048)), 1e-9))
        k += 1
    return np.fft.rfftfreq(2048, 1 / fs), acc / max(1, k)


def shape_scale(ref, y, sr=SR):
    """How far the voice's shape (its formants) moved from ref to y: the frequency scale that makes ref's envelope
    fit y's best over 300-2800 Hz (1.0 = same shape). Replaces reading F1/F2 off single harmonics, which can be off
    by a whole harmonic and gave different answers with different FFmpeg builds for the same sound."""
    f, ex = _lpc_env(ref, sr)
    _f, ey = _lpc_env(y, sr)
    band = (f > 300) & (f < 2800)
    eyb = ey[band] - ey[band].mean()
    best, err = 1.0, None
    for sc in np.exp(np.linspace(np.log(0.6), np.log(1.6), 401)):
        exs = np.interp(f[band] / sc, f, ex)
        e = np.mean((eyb - (exs - exs.mean())) ** 2)
        if err is None or e < err:
            best, err = float(sc), e
    return best


def near(got, want, f0):
    return abs(got - want) <= max(0.10 * want, f0 / 2 + 10)


def main():
    tmp = tempfile.mkdtemp(prefix="voicefx_")
    src = os.path.join(tmp, "voice.wav")
    x = synth_voice()
    write_wav(src, x)
    f0, (f1, f2) = pitch(x, SR), formants(x, SR)
    print("source: F0 %.1f Hz, F1 %.0f Hz, F2 %.0f Hz" % (f0, f1, f2))
    rb = VF.has_rubberband(FF)
    try:  # results depend on the FFmpeg build: say which one this run used
        import subprocess as _sp
        ver = _sp.run([FF, "-hide_banner", "-version"], capture_output=True, timeout=20).stdout.decode(
            "utf-8", "replace").splitlines()[0]
    except Exception as e:
        ver = "? (%s)" % e
    print("FFmpeg used: %s | %s | numpy %s" % (FF, ver, np.__version__))
    print("(the app always uses its own bin\\ffmpeg; a different FFmpeg on PATH can measure differently)")
    check(rb, "this FFmpeg has Rubber Band (needed for natural voices)")

    for key in VF.MODE_KEYS:
        if key in ("off", "custom"):
            continue
        p = VF.preset(key)
        out = os.path.join(tmp, "out_%s.wav" % key)
        VF.render(src, out, 0.5, 2.5, p, FF)
        y, sr = read_wav(out)
        check(abs(len(y) / sr - 2.5) < 0.002, "%s: length kept (%.3f s)" % (key, len(y) / sr))
        check(np.max(np.abs(y)) <= 0.97, "%s: no clipping (peak %.2f)" % (key, np.max(np.abs(y))))
        if p["effect"] != "none":
            continue
        # pitch and voice shape are measured without the tone (bass / treble would tilt the measurement)
        VF.render(src, out, 0.5, 2.5, dict(p, bass=0, treble=0), FF)
        y, sr = read_wav(out)
        g0 = pitch(y, sr)
        want0 = f0 * 2 ** (p["pitch"] / 12)
        check(abs(g0 / want0 - 1) < 0.03, "%s: pitch %.1f Hz (want %.1f)" % (key, g0, want0))
        wf = 1 + p["formant"] / 100
        got = shape_scale(x[int(0.5 * SR):], y)  # how far the voice's shape moved (output starts at 0.5 s)
        pr = 2 ** (p["pitch"] / 12)
        # FFmpeg alone would move the shape with the pitch (x pr); it has to land near the formant setting instead
        check(abs(np.log(got / wf)) < 0.7 * abs(np.log(pr / wf)) + 0.05,
              "%s: voice shape x%.3f (want x%.3f, pitch alone would give x%.3f)" % (key, got, wf, pr))

    # formant setting on its own (pitch kept): the voice's shape moves by that much
    for fm in (-10, 10):
        out = os.path.join(tmp, "formant_%d.wav" % fm)
        VF.render(src, out, 0.0, 3.0, VF.norm({"mode": "custom", "formant": fm}), FF)
        y, sr = read_wav(out)
        got = shape_scale(x, y)
        check(abs(pitch(y, sr) - F0) < 2 and abs(np.log(got / (1 + fm / 100.0))) < 0.04,
              "formant %+d%% alone: shape x%.3f, pitch kept" % (fm, got))

    # speech-like sound: no level jumps, no silence, nothing broken
    sx = synth_sentence()
    ss = os.path.join(tmp, "sentence.wav")
    write_wav(ss, sx)
    fr_len = SR // 20
    rin = np.array([np.sqrt(np.mean(sx[i:i + fr_len] ** 2)) for i in range(0, len(sx) - fr_len, fr_len)])
    for key in VF.NATURAL:
        out = os.path.join(tmp, "sent_%s.wav" % key)
        VF.render(ss, out, 0.0, 4.0, VF.preset(key), FF)
        y, sr = read_wav(out)
        rout = np.array([np.sqrt(np.mean(y[i:i + fr_len] ** 2)) for i in range(0, len(sx) - fr_len, fr_len)])
        m = rin > 0.01
        db = 20 * np.log10(np.maximum(rout[m], 1e-6) / rin[m])
        tot = 20 * np.log10(np.sqrt(np.mean(y ** 2)) / np.sqrt(np.mean(sx ** 2)))
        check(np.isfinite(y).all() and abs(tot) < 4 and db.max() < 10 and db.min() > -12,
              "%s: speech-like level steady (total %+.1f dB, frames %+.1f..%+.1f dB)" % (key, tot, db.min(), db.max()))

    # feelings on top of a mode: same length, no clipping, and calm comes out softer than energetic
    lv = {}
    for em in VF.EMOTION_KEYS:
        out = os.path.join(tmp, "emo_%s.wav" % em)
        VF.render(ss, out, 0.0, 4.0, VF.preset("deeper", em), FF)
        y, sr = read_wav(out)
        lv[em] = 20 * np.log10(np.sqrt(np.mean(y ** 2)))
        check(abs(len(y) / sr - 4.0) < 0.002 and np.max(np.abs(y)) <= 0.97 and np.isfinite(y).all(),
              "feeling %s: length kept, no clipping (level %.1f dB)" % (em, lv[em]))
    check(lv["energetic"] > lv["calm"] + 1, "energetic is louder / punchier than calm")
    e = VF.effective(VF.preset("deeper", "happy"))
    check(abs(e["pitch"] - (-2.5 + 1.5)) < 1e-6 and VF.norm(VF.preset("deeper", "happy"))["pitch"] == -2.5,
          "a feeling adds to the mode's pitch without changing the slider")
    check(not VF.is_off(VF.preset("off", "calm")), "original voice + a feeling is still a change")

    # auto-tune
    t_ = np.arange(int(4.0 * SR)) / SR
    fg = np.interp(t_, [0, 2, 4], [118, 134, 121]) * (1 + 0.012 * np.sin(2 * np.pi * 5.5 * t_))
    ph = np.cumsum(fg) / SR
    gl = np.diff((ph % 1.0) ** 2 * (1 - (ph % 1.0)) * 6.75, prepend=0.0)
    for fm, bw in zip(FORMANTS, (90, 110, 160)):
        gl = resonator(gl, fm, bw, SR) * (1 - np.exp(-np.pi * bw / SR))
    gl = (gl / np.max(np.abs(gl)) * 0.5).astype(np.float32)
    g2 = np.stack([gl, gl], 1)
    f_in = AT.track(gl)
    check(np.median(np.abs(f_in[f_in > 0] / np.interp(np.arange(len(f_in))[f_in > 0] * AT.HOP / SR, t_, fg) - 1)) < 0.01,
          "auto-tune pitch tracker follows the voice")
    share = {}
    for pk in ("natural", "medium", "hard"):
        o = np.zeros_like(g2)
        AT.tune(g2, o, pk, "auto", "chromatic")
        f_o = AT.track(o.mean(1))
        share[pk] = float(np.mean(cents_off(f_o[f_o > 0]) < 15))
        g1, g2_ = formants(o.mean(1), SR)
        lv = 20 * np.log10(np.sqrt(np.mean(o ** 2)) / np.sqrt(np.mean(g2 ** 2)))
        check(o.shape == g2.shape and abs(lv) < 1.5 and abs(np.log(np.sqrt(g1 / f1 * g2_ / f2))) < 0.04,
              "auto-tune %s: length, level (%+.1f dB) and voice shape kept, %.0f%% of it on a note"
              % (pk, lv, 100 * share[pk]))
    base = float(np.mean(cents_off(f_in[f_in > 0]) < 15))
    check(share["hard"] > 0.9 and base < share["natural"] < share["medium"] < share["hard"],
          "auto-tune strength: input %.0f%% < natural < medium < hard %.0f%% on a note" % (100 * base, 100 * share["hard"]))
    # key: an A minor tune is found, and a note outside C major lands on a C major note
    am = [220.0, 246.9, 261.6, 293.7, 329.6, 349.2, 392.0, 440.0, 329.6, 261.6, 220.0, 329.6, 220.0, 261.6]
    k = AT.detect_key(AT.track(synth_notes(np.array(am) * 2 ** (0.3 / 12))))
    check(AT.key_name(k[0], k[1]) in ("A minor", "C major"), "key found from the voice: %s" % AT.key_name(k[0], k[1]))
    fs_ = synth_notes(np.array([369.99 * 2 ** (0.2 / 12)] * 4), vib=0.003)  # F#4, a little sharp
    o = np.zeros((len(fs_), 2), dtype=np.float32)
    AT.tune(np.stack([fs_, fs_], 1), o, "hard", "C", "major")
    f_o = AT.track(o.mean(1))
    nt = int(np.round(np.median(69 + 12 * np.log2(f_o[f_o > 0] / 440.0)))) % 12
    check(AT.NOTES[nt] in ("F", "G"), "C major: F# goes to %s" % AT.NOTES[nt])
    inf = {}
    out = os.path.join(tmp, "tuned.wav")
    VF.render(ss, out, 0.0, 4.0, VF.norm({"mode": "deeper", "tune": "medium"}), FF, info=inf)
    y, sr = read_wav(out)
    check(abs(len(y) / sr - 4.0) < 0.002 and inf.get("key"), "voice mode + auto-tune render (key %s)" % inf.get("key"))
    check(not VF.is_off(VF.norm({"mode": "off", "tune": "natural"})), "auto-tune alone is a change")

    # pitch alone keeps the formants (the voice keeps its human shape)
    p = VF.norm({"mode": "custom", "pitch": 4})
    out = os.path.join(tmp, "pitch_only.wav")
    VF.render(src, out, 0.0, 3.0, p, FF)
    y, sr = read_wav(out)
    got = shape_scale(x, y)
    check(abs(np.log(got)) < 0.035, "pitch +4 only: voice shape stays (x%.3f; FFmpeg alone gives x1.260)" % got)
    check(abs(VF.f0_median(x.astype(np.float32)) - F0) < 4, "pitch finder: %.1f Hz" % VF.f0_median(x.astype(np.float32)))

    # no delay: a click stays where it was
    clk = np.zeros(3 * SR)
    clk[SR:SR + 96] = 0.8
    cs = os.path.join(tmp, "click.wav")
    write_wav(cs, clk)
    for key in ("deeper", "soft"):
        out = os.path.join(tmp, "click_%s.wav" % key)
        VF.render(cs, out, 0.0, 3.0, VF.preset(key), FF)
        y, sr = read_wav(out)
        at = np.argmax(np.abs(y)) / sr
        check(abs(at - 1.0) < 0.012, "%s: no delay (click at %.4f s)" % (key, at))

    # settings are cleaned up
    n = VF.norm({"mode": "nope", "pitch": 99, "formant": "x", "effect": "laser"})
    check(n["mode"] == "custom" and n["pitch"] == 12 and n["formant"] == 0 and n["effect"] == "none", "norm() clamps")
    check(VF.is_off(VF.preset("off")) and VF.filters(VF.preset("off")) == [], "off changes nothing")
    fb = VF.chain(VF.preset("deeper"), rubberband=False)
    check("rubberband" not in fb and "asetrate" in fb and "atempo" in fb, "fallback without Rubber Band")
    VF._RB[FF] = False  # render as if this FFmpeg had no Rubber Band: formants are still fixed by numpy
    out = os.path.join(tmp, "norb.wav")
    VF.render(src, out, 0.0, 3.0, VF.preset("deeper"), FF)
    VF._RB.pop(FF)
    y, sr = read_wav(out)
    g0, (g1, g2) = pitch(y, sr), formants(y, sr)
    check(abs(len(y) / sr - 3.0) < 0.002 and abs(g0 / (F0 * 2 ** (-2.5 / 12)) - 1) < 0.03
          and near(g1, f1 * 0.94, g0), "no Rubber Band: pitch %.1f, F1 %.0f" % (g0, g1))

    # clip life cycle: apply, change again (from the original, not stacked), split half, remove
    from acs import media
    info = media.probe(src)
    a = Q.make_aclip(src, info, 1.0)
    a["id"] = "t1"
    a["in"], a["out"] = 0.5, 2.5
    folder = os.path.join(tmp, "audio")
    for key in ("deeper", "soft"):
        p = VF.preset(key)
        s_, st, ln, out = VF.plan(a, p, folder, FF)
        check(s_ == src and abs(st - 0.5) < 1e-6 and abs(ln - 2.0) < 1e-6, "%s: renders from the original" % key)
        VF.render(s_, out, st, ln, p, FF)
        VF.apply_rendered(a, p, s_, st, out, media.probe(out))
    check(a["voice"]["mode"] == "soft" and a["in"] == 0.0 and abs(a["out"] - 2.0) < 1e-6, "clip plays the new file")
    half = dict(a, **{"in": 1.0})
    s_, st, ln, _o = VF.plan(half, VF.preset("deeper"), folder, FF)
    check(abs(st - 1.5) < 1e-6 and abs(ln - 1.0) < 1e-6, "a split half maps back to its own part of the original")

    # export graph: rendered file used; inline filters when it is missing
    s2, i2, fx2 = VF.export_source(a)
    check(s2 == a["src"] and fx2 == "", "export_source: rendered file")
    s2, i2, fx2 = VF.export_source(dict(a, src=os.path.join(tmp, "missing.wav")))
    check(s2 == src and abs(i2 - 0.5) < 1e-6 and "rubberband" in fx2, "export_source: original + filters when gone")
    import importlib.util
    if importlib.util.find_spec("PySide6") is None:  # the export graph needs the app's Qt modules
        print("skip export graph (no PySide6 here)")
        return finish(a, src)
    args, fc, _ = Q.build_graph([Q.make_blank(4.0)], [a], 16, 16, 1)
    check(a["src"] in args and "rubberband" not in fc, "export uses the rendered voice file")
    gone = dict(a, src=os.path.join(tmp, "missing.wav"))
    args, fc, _ = Q.build_graph([Q.make_blank(4.0)], [gone], 16, 16, 1)
    check(src in args and "rubberband" in fc and "%.3f" % 0.5 in args, "missing file: original + inline voice filters")
    wav = os.path.join(tmp, "mix.wav")
    r = subprocess.run([FF, "-nostdin", "-y", "-v", "error"] + args +
                       ["-filter_complex", fc.replace("[vseq]", "[vn]") + ";[vn]nullsink", "-map", "[aseq]", wav],
                       capture_output=True)
    check(r.returncode == 0, "inline export graph runs in FFmpeg " + r.stderr.decode()[-300:])

    return finish(a, src)


def finish(a, src):
    check(VF.remove(a) and a["src"] == src and abs(a["in"] - 0.5) < 1e-6 and abs(a["out"] - 2.5) < 1e-6,
          "remove() brings back the original")
    print("\n%s" % ("ALL OK" if not fails else "%d FAILED" % len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
