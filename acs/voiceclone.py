"""Offline CPU-friendly Voice Matching for Libra-TTS (0 extra model downloads, works on any PC).
Extracts median fundamental pitch (F0) and a 10-band spectral envelope from a reference voice sample,
selects the closest Libra-TTS base speaker, and matches pitch + 10-band vocal timbre + dynamics via FFmpeg."""
import json
import os
import re
import subprocess
import numpy as np

from .media import NOWIN
from .paths import USERDATA, tool

CLONE_DIR = os.path.join(USERDATA, "voices")

# Approximate median F0 (Hz) of the 8 built-in Libra-TTS speakers
_BASE_F0 = {
    "omar": 122.0, "jon": 115.0, "bob": 108.0, "sam": 135.0,
    "nina": 205.0, "sofia": 215.0, "aliya": 195.0, "maya": 210.0,
}

# 10 vocal formant & timbre center frequencies (Hz)
_BANDS = (100, 180, 300, 500, 850, 1350, 2100, 3200, 4800, 6800)


def _slug(name):
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", (name or "").strip()).strip("_")
    return s or "my_voice"


def list_clones():
    os.makedirs(CLONE_DIR, exist_ok=True)
    out = []
    for fn in sorted(os.listdir(CLONE_DIR)):
        if fn.endswith(".json"):
            try:
                with open(os.path.join(CLONE_DIR, fn), "r", encoding="utf-8") as fh:
                    d = json.load(fh)
                    if isinstance(d, dict) and d.get("name"):
                        out.append(d)
            except Exception:
                pass
    return out


def get_clone(name):
    for d in list_clones():
        if d["name"] == name:
            return d
    return None


def delete_clone(name):
    p = os.path.join(CLONE_DIR, _slug(name) + ".json")
    if os.path.isfile(p):
        os.remove(p)
        return True
    return False


def _pcm16k(path, max_sec=20):
    sr = 16000
    cmd = [tool("ffmpeg"), "-nostdin", "-v", "error", "-t", str(max_sec), "-i", path,
           "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    r = subprocess.run(cmd, capture_output=True, creationflags=NOWIN)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("Could not read voice sample audio.")
    return np.frombuffer(r.stdout, np.float32), sr


def _band_envelope(a, sr):
    """Return normalized 10-band log-spectrum (dB relative to mean) over voiced frames."""
    n_fft = 4096
    hop = n_fft // 2
    win = np.hanning(n_fft).astype(np.float32)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    rms_all = max(1e-5, float(np.sqrt(np.mean(a ** 2))))
    acc = np.zeros(len(_BANDS), dtype=np.float64)
    cnt = 0
    for s in range(0, max(1, a.size - n_fft + 1), hop):
        fr = a[s:s + n_fft]
        if fr.size < n_fft:
            break
        if float(np.sqrt(np.mean(fr ** 2))) < rms_all * 0.35:
            continue
        spec = np.abs(np.fft.rfft(fr * win))
        for bi, fc in enumerate(_BANDS):
            lo, hi = fc * 0.78, fc * 1.28
            mask = (freqs >= lo) & (freqs <= hi)
            if np.any(mask):
                acc[bi] += float(np.mean(spec[mask]))
        cnt += 1
    if cnt == 0:
        return [0.0] * len(_BANDS)
    db = 20.0 * np.log10(acc / cnt + 1e-9)
    db -= float(np.mean(db))
    return [round(float(x), 2) for x in db]


def _analyze(sample_path):
    a, sr = _pcm16k(sample_path)
    if a.size < sr // 2:
        raise RuntimeError("Voice sample is too short (need at least 1 second).")
    frame_len = int(sr * 0.04)
    hop = int(sr * 0.02)
    min_lag, max_lag = sr // 340, sr // 70
    f0s = []
    energy_thresh = max(1e-4, float(np.sqrt(np.mean(a ** 2))) * 0.45)
    for start in range(0, a.size - frame_len, hop):
        fr = a[start:start + frame_len]
        if float(np.sqrt(np.mean(fr ** 2))) < energy_thresh:
            continue
        fr = fr - np.mean(fr)
        ac = np.correlate(fr, fr, mode="full")[frame_len - 1:]
        if ac[0] <= 1e-8:
            continue
        seg = ac[min_lag:max_lag]
        if seg.size == 0:
            continue
        pk = int(np.argmax(seg))
        if seg[pk] > 0.35 * ac[0]:
            f0s.append(sr / float(min_lag + pk))
    f0 = float(np.median(f0s)) if f0s else 145.0
    env = _band_envelope(a, sr)
    return round(f0, 1), env


def create_clone(name, sample_path):
    """Analyze a voice sample (F0 + 10-band spectral envelope) and save a voice profile."""
    name = (name or "").strip()[:40]
    if not name:
        raise ValueError("Voice name cannot be empty.")
    f0, env = _analyze(sample_path)
    base = min(_BASE_F0.keys(), key=lambda k: abs(_BASE_F0[k] - f0))
    ratio = float(np.clip(f0 / _BASE_F0[base], 0.78, 1.28))
    prof = {
        "name": name,
        "base": base,
        "f0": f0,
        "ratio": round(ratio, 4),
        "bands": env,
        "sample": sample_path,
    }
    os.makedirs(CLONE_DIR, exist_ok=True)
    with open(os.path.join(CLONE_DIR, _slug(name) + ".json"), "w", encoding="utf-8") as fh:
        json.dump(prof, fh, indent=2)
    return prof


def apply_clone(wav_path, profile, sr=24000):
    """Match synthesized speech to the reference voice's pitch and measured 10-band spectral envelope."""
    ratio = float(profile.get("ratio", 1.0))
    ref_env = profile.get("bands")
    af = []
    if abs(ratio - 1.0) > 0.015:
        af.append("asetrate=%d,aresample=%d,atempo=%.4f" % (int(sr * ratio), sr, 1.0 / ratio))
    if isinstance(ref_env, list) and len(ref_env) == len(_BANDS):
        try:
            syn_a, syn_sr = _pcm16k(wav_path, max_sec=15)
            syn_env = _band_envelope(syn_a, syn_sr)
            for fc, r_db, s_db in zip(_BANDS, ref_env, syn_env):
                diff = float(np.clip((r_db - s_db) * 0.65, -7.0, 7.0))
                if abs(diff) > 0.3:
                    af.append("equalizer=f=%d:width_type=o:width=0.9:g=%.2f" % (fc, diff))
        except Exception:
            pass
    af.append("acompressor=threshold=0.12:ratio=2.5:attack=12:release=180:makeup=1.5")
    tmp = wav_path + ".clone.wav"
    cmd = [tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-i", wav_path, "-af", ",".join(af), tmp]
    r = subprocess.run(cmd, capture_output=True, creationflags=NOWIN)
    if r.returncode == 0 and os.path.isfile(tmp):
        os.replace(tmp, wav_path)
    return wav_path
