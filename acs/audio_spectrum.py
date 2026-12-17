"""Real-time & deterministic FFmpeg-parity Audio Analysis Engine + 23 Audio Spectrum Visualizers."""
from __future__ import annotations

import math
import os
import subprocess
import threading
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

SAMPLE_RATE = 22050
FFT_SIZE = 1024
_MAX_CACHE_FILES = 10
_PCM_CACHE: OrderedDict[tuple[str, float, int], np.ndarray] = OrderedDict()
_PCM_LOCK = threading.Lock()
_PREWARM_INFLIGHT: set[str] = set()


@dataclass
class SpectrumFrame:
    bins: np.ndarray
    wave: np.ndarray
    rms: float
    bass: float
    mid: float
    treble: float
    beat: float
    has_audio: bool


def clear_cache():
    _PCM_CACHE.clear()


def _decode_pcm_mono(path: str) -> np.ndarray | None:
    """Decode audio/video file to mono float32 PCM at SAMPLE_RATE using PyAV with FFmpeg fallback."""
    if not path or not os.path.isfile(path):
        return None
    try:
        st = os.stat(path)
        key = (os.path.normcase(os.path.abspath(path)), float(st.st_mtime), int(st.st_size))
    except OSError:
        return None
    with _PCM_LOCK:
        if key in _PCM_CACHE:
            _PCM_CACHE.move_to_end(key)
            return _PCM_CACHE[key]

    arr = None
    # 1. Fast in-process PyAV decode + resample
    try:
        import av
        with av.open(path) as container:
            astreams = [s for s in container.streams if s.type == "audio"]
            if not astreams:
                return None
            resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
            chunks = []
            for frame in container.decode(astreams[0]):
                for rf in resampler.resample(frame):
                    chunks.append(rf.to_ndarray().reshape(-1))
            for rf in resampler.resample(None):
                chunks.append(rf.to_ndarray().reshape(-1))
            if chunks:
                arr = np.concatenate(chunks).astype(np.float32, copy=False)
    except Exception:
        arr = None

    # 2. FFmpeg subprocess fallback
    if arr is None:
        try:
            from .paths import tool
            ff = tool("ffmpeg")
            cmd = [ff, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "pipe:1"]
            si = None
            if os.name == "nt":
                si = subprocess.STARTUPINFO()
                si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            cf = 0x08000000 if os.name == "nt" else 0
            p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, startupinfo=si, creationflags=cf, timeout=600)
            if p.returncode == 0 and p.stdout:
                arr = np.frombuffer(p.stdout, dtype=np.float32).copy()
        except Exception:
            arr = None

    if arr is None or arr.size == 0:
        return None

    with _PCM_LOCK:
        _PCM_CACHE[key] = arr
        while len(_PCM_CACHE) > _MAX_CACHE_FILES:
            _PCM_CACHE.popitem(last=False)
    return arr


def prewarm_sources(paths):
    """Pre-decode audio/video PCM in a background daemon thread so Audio Spectrum starts with zero lag."""
    todo = []
    for p in paths or ():
        if p and os.path.isfile(p):
            ap = os.path.abspath(p)
            try:
                st = os.stat(ap)
                key = (os.path.normcase(ap), float(st.st_mtime), int(st.st_size))
            except OSError:
                continue
            with _PCM_LOCK:
                if key in _PCM_CACHE:
                    continue
            if ap not in _PREWARM_INFLIGHT:
                _PREWARM_INFLIGHT.add(ap)
                todo.append(ap)
    if not todo:
        return

    def _run():
        try:
            for ap in todo:
                try:
                    _decode_pcm_mono(ap)
                finally:
                    _PREWARM_INFLIGHT.discard(ap)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True, name="SpectrumPrewarm").start()


def _extract_window(pcm: np.ndarray, t_sec: float, size: int = FFT_SIZE) -> np.ndarray:
    if pcm is None or pcm.size == 0 or t_sec < 0.0:
        return np.zeros(size, dtype=np.float32)
    center = int(round(t_sec * SAMPLE_RATE))
    start = center - size // 2
    end = start + size
    if end <= 0 or start >= pcm.size:
        return np.zeros(size, dtype=np.float32)
    out = np.zeros(size, dtype=np.float32)
    src_a = max(0, start)
    src_b = min(pcm.size, end)
    dst_a = src_a - start
    out[dst_a:dst_a + (src_b - src_a)] = pcm[src_a:src_b]
    return out


_HANN = np.hanning(FFT_SIZE).astype(np.float32)
_FREQS = np.fft.rfftfreq(FFT_SIZE, 1.0 / SAMPLE_RATE)


def _fft_bands(win: np.ndarray, n_bins: int, min_hz: float, max_hz: float,
               bass_b: float, mid_b: float, treb_b: float):
    mag = np.abs(np.fft.rfft(win * _HANN)) / (FFT_SIZE * 0.25)
    lo = max(20.0, float(min_hz))
    hi = max(lo + 40.0, min(16000.0, float(max_hz)))
    edges = np.geomspace(lo, hi, n_bins + 1)
    bins = np.zeros(n_bins, dtype=np.float32)
    for i in range(n_bins):
        mask = (_FREQS >= edges[i]) & (_FREQS <= edges[i + 1])
        if np.any(mask):
            val = float(np.mean(mag[mask]))
        else:
            idx = int(np.argmin(np.abs(_FREQS - 0.5 * (edges[i] + edges[i + 1]))))
            val = float(mag[idx])
        fc = 0.5 * (edges[i] + edges[i + 1])
        if fc < 250.0:
            val *= bass_b
        elif fc < 4000.0:
            val *= mid_b
        else:
            val *= treb_b
        bins[i] = math.log1p(max(0.0, val) * 4.5) / math.log1p(4.5)

    bass = float(np.mean(mag[(_FREQS >= 20.0) & (_FREQS < 250.0)])) * bass_b if np.any((_FREQS >= 20.0) & (_FREQS < 250.0)) else 0.0
    mid = float(np.mean(mag[(_FREQS >= 250.0) & (_FREQS < 4000.0)])) * mid_b if np.any((_FREQS >= 250.0) & (_FREQS < 4000.0)) else 0.0
    treb = float(np.mean(mag[(_FREQS >= 4000.0) & (_FREQS <= 16000.0)])) * treb_b if np.any((_FREQS >= 4000.0) & (_FREQS <= 16000.0)) else 0.0
    return (
        np.clip(bins, 0.0, 1.5),
        min(1.5, math.log1p(max(0.0, bass) * 4.0) / math.log1p(4.0)),
        min(1.5, math.log1p(max(0.0, mid) * 4.0) / math.log1p(4.0)),
        min(1.5, math.log1p(max(0.0, treb) * 4.0) / math.log1p(4.0)),
    )


def _preview_frame(t: float, n_bins: int, min_hz: float, max_hz: float, freq_mode: str) -> SpectrumFrame:
    """Deterministic multi-band preview signal ONLY for library card thumbnails when no project audio exists."""
    xs = np.linspace(0.0, 1.0, n_bins, dtype=np.float32)
    b_env = 0.55 + 0.45 * math.sin(t * 4.2) ** 2
    m_env = 0.45 + 0.45 * math.sin(t * 6.5 + 1.1) ** 2
    t_env = 0.35 + 0.45 * math.sin(t * 9.0 + 2.3) ** 2
    bins = (
        b_env * np.exp(-((xs - 0.14) / 0.16) ** 2)
        + m_env * np.exp(-((xs - 0.48) / 0.22) ** 2)
        + t_env * np.exp(-((xs - 0.82) / 0.18) ** 2)
    ).astype(np.float32)
    if freq_mode == "Bass":
        bins *= np.exp(-((xs - 0.15) / 0.25) ** 2) * 1.25
    elif freq_mode == "Mid":
        bins *= np.exp(-((xs - 0.50) / 0.25) ** 2) * 1.25
    elif freq_mode == "Treble":
        bins *= np.exp(-((xs - 0.85) / 0.25) ** 2) * 1.25
    wt = np.linspace(0.0, 4.0 * math.pi, 96, dtype=np.float32)
    wave = (0.45 * np.sin(wt + t * 6.0) * b_env + 0.25 * np.sin(wt * 2.7 - t * 9.0) * m_env).astype(np.float32)
    return SpectrumFrame(np.clip(bins, 0.04, 1.0), wave, float(np.mean(bins)), b_env * 0.85, m_env * 0.7, t_env * 0.6, max(0.0, b_env - 0.6) * 2.0, True)


def analyze_sources(sources: list[tuple[str, float, float]], t: float, par: dict, preview_fallback: bool = False) -> SpectrumFrame:
    """Analyze real audio sources at timeline timestamp t using deterministic smoothed FFT."""
    n_bins = max(8, min(128, int(par.get("bar_count", 40))))
    freq_mode = str(par.get("freq_mode") or "Full Range")
    min_hz = float(par.get("min_freq", 20))
    max_hz = float(par.get("max_freq", 16000))
    if freq_mode == "Bass":
        min_hz, max_hz = 20.0, 250.0
    elif freq_mode == "Mid":
        min_hz, max_hz = 250.0, 4000.0
    elif freq_mode == "Treble":
        min_hz, max_hz = 4000.0, 16000.0

    sens = max(0.1, min(3.5, float(par.get("sensitivity", 0.65)) * 2.5))
    smooth = max(0.0, min(0.95, float(par.get("smoothing", 0.55))))
    thresh = max(0.0, min(0.5, float(par.get("threshold", 0.04)) * 0.25))
    bass_b = max(0.2, min(2.5, float(par.get("bass_boost", 0.55)) * 2.0))
    mid_b = max(0.2, min(2.5, float(par.get("mid_boost", 0.50)) * 2.0))
    treb_b = max(0.2, min(2.5, float(par.get("treble_boost", 0.50)) * 2.0))
    beat_sens = max(0.2, min(2.5, float(par.get("beat_sens", 0.55)) * 2.0))

    if not sources:
        if preview_fallback:
            return _preview_frame(t, n_bins, min_hz, max_hz, freq_mode)
        return SpectrumFrame(np.zeros(n_bins, dtype=np.float32), np.zeros(96, dtype=np.float32), 0.0, 0.0, 0.0, 0.0, 0.0, False)

    # Mix active PCM windows (current + 2 prior frames for deterministic temporal smoothing & beat onset)
    taps = (0.0, -0.028, -0.056)
    weights = (1.0 - smooth * 0.55, smooth * 0.35, smooth * 0.20)
    w_sum = sum(weights)

    acc_bins = np.zeros(n_bins, dtype=np.float32)
    acc_bass = acc_mid = acc_treb = 0.0
    cur_bass_raw = prev_bass_raw = 0.0
    cur_wave = np.zeros(FFT_SIZE, dtype=np.float32)
    decoded_any = False

    for ti, (dt, wt) in enumerate(zip(taps, weights)):
        mixed = np.zeros(FFT_SIZE, dtype=np.float32)
        for path, local_t, gain in sources:
            pcm = _decode_pcm_mono(path)
            if pcm is None:
                continue
            decoded_any = True
            mixed += _extract_window(pcm, local_t + dt, FFT_SIZE) * float(gain)
        if ti == 0:
            cur_wave = mixed
        b, ba, mi, tr = _fft_bands(mixed, n_bins, min_hz, max_hz, bass_b, mid_b, treb_b)
        acc_bins += b * (wt / w_sum)
        acc_bass += ba * (wt / w_sum)
        acc_mid += mi * (wt / w_sum)
        acc_treb += tr * (wt / w_sum)
        if ti == 0:
            cur_bass_raw = ba
        elif ti == 2:
            prev_bass_raw = ba

    if not decoded_any:
        if preview_fallback or sources:
            return _preview_frame(t, n_bins, min_hz, max_hz, freq_mode)
        return SpectrumFrame(np.zeros(n_bins, dtype=np.float32), np.zeros(96, dtype=np.float32), 0.0, 0.0, 0.0, 0.0, 0.0, False)

    acc_bins = np.clip((acc_bins - thresh) * sens, 0.0, 1.35)
    rms = float(min(1.35, np.sqrt(np.mean(cur_wave * cur_wave)) * sens * 2.2))
    beat = float(max(0.0, min(1.0, (cur_bass_raw - prev_bass_raw * 0.92) * 2.4 * beat_sens)))
    ds = cur_wave[::max(1, FFT_SIZE // 96)][:96] * sens
    return SpectrumFrame(acc_bins, np.clip(ds, -1.2, 1.2), rms, min(1.35, acc_bass * sens), min(1.35, acc_mid * sens), min(1.35, acc_treb * sens), beat, True)


def resolve_project_sources(ctx: dict | None, t: float, par: dict) -> list[tuple[str, float, float]]:
    """Resolve active (file_path, local_time_sec, gain) tuples from project clips & aclips at time t."""
    if not ctx:
        return []
    src_mode = str(par.get("audio_source") or "Auto Select")
    trk_idx = int(par.get("audio_track", 1))
    sel_id = str(ctx.get("sel_clip_id") or "")
    flags = ctx.get("flags") or {}
    clips = ctx.get("clips") or ()
    aclips = ctx.get("aclips") or ()

    out: list[tuple[str, float, float]] = []

    def _add_main():
        if (flags.get("main") or {}).get("mute"):
            return
        cur_t = 0.0
        for c in clips:
            spd = max(0.25, float(c.get("spd", 1.0)))
            dur = max(0.0, (float(c.get("out", 0.0)) - float(c.get("in", 0.0))) / spd)
            if cur_t <= t < cur_t + dur:
                if not c.get("blank") and not c.get("mute") and c.get("src"):
                    has_a = (c.get("info") or {}).get("has_audio", True)
                    if has_a:
                        loc = float(c.get("in", 0.0)) + (t - cur_t) * spd
                        out.append((c["src"], loc, float(c.get("vol", 1.0))))
                break
            cur_t += dur

    def _match_aclip(a, idx):
        if a.get("mute") or not a.get("src"):
            return False
        tkey = "sfx" if a.get("sfx") else ("v" + str(int(a["vt"])) if a.get("vt") else "ext")
        if (flags.get(tkey) or {}).get("mute"):
            return False
        if src_mode == "Music Track":
            return bool(a.get("music"))
        if src_mode == "Voiceover Track":
            return not a.get("music") and not a.get("sfx")
        if src_mode == "Individual Audio Track":
            return (idx + 1) == trk_idx
        if src_mode == "Selected Audio Clip":
            return bool(sel_id and str(a.get("id")) == sel_id)
        return True

    if src_mode in ("Auto Select", "All Audio Tracks"):
        for idx, a in enumerate(aclips):
            spd = max(0.25, float(a.get("spd", 1.0)))
            st = float(a.get("start", 0.0))
            dur = max(0.0, (float(a.get("out", 0.0)) - float(a.get("in", 0.0))) / spd)
            if st <= t < st + dur and _match_aclip(a, idx):
                out.append((a["src"], float(a.get("in", 0.0)) + (t - st) * spd, float(a.get("vol", 1.0))))
        if src_mode == "All Audio Tracks" or not out:
            _add_main()
    elif src_mode in ("Music Track", "Voiceover Track", "Individual Audio Track"):
        for idx, a in enumerate(aclips):
            spd = max(0.25, float(a.get("spd", 1.0)))
            st = float(a.get("start", 0.0))
            dur = max(0.0, (float(a.get("out", 0.0)) - float(a.get("in", 0.0))) / spd)
            if st <= t < st + dur and _match_aclip(a, idx):
                out.append((a["src"], float(a.get("in", 0.0)) + (t - st) * spd, float(a.get("vol", 1.0))))
    elif src_mode == "Selected Audio Clip":
        for idx, a in enumerate(aclips):
            if str(a.get("id")) == sel_id:
                spd = max(0.25, float(a.get("spd", 1.0)))
                st = float(a.get("start", 0.0))
                dur = max(0.0, (float(a.get("out", 0.0)) - float(a.get("in", 0.0))) / spd)
                if st <= t < st + dur and not a.get("mute") and a.get("src"):
                    out.append((a["src"], float(a.get("in", 0.0)) + (t - st) * spd, float(a.get("vol", 1.0))))
        if not out:
            cur_t = 0.0
            for c in clips:
                spd = max(0.25, float(c.get("spd", 1.0)))
                dur = max(0.0, (float(c.get("out", 0.0)) - float(c.get("in", 0.0))) / spd)
                if str(c.get("id")) == sel_id and cur_t <= t < cur_t + dur and not c.get("mute") and c.get("src"):
                    out.append((c["src"], float(c.get("in", 0.0)) + (t - cur_t) * spd, float(c.get("vol", 1.0))))
                cur_t += dur
    return out


def _make_brush(par: dict, rect: QRectF, op: float):
    cmode = str(par.get("color_mode") or "Two-Color Gradient")
    c1 = QColor(str(par.get("color1") or "#16D94A"))
    c2 = QColor(str(par.get("color2") or "#12DCEB"))
    c1.setAlphaF(max(0.0, min(1.0, op)))
    c2.setAlphaF(max(0.0, min(1.0, op)))
    if cmode == "Solid Color":
        return c1
    gdir = str(par.get("grad_dir") or "Vertical")
    if gdir == "Horizontal":
        g = QLinearGradient(rect.left(), rect.center().y(), rect.right(), rect.center().y())
    elif gdir == "Radial":
        g = QRadialGradient(rect.center(), max(rect.width(), rect.height()) * 0.65)
    else:
        g = QLinearGradient(rect.center().x(), rect.bottom(), rect.center().x(), rect.top())
    if cmode == "Multi-Color Gradient":
        c3 = QColor("#A855F7")
        c3.setAlphaF(max(0.0, min(1.0, op)))
        g.setColorAt(0.0, c1)
        g.setColorAt(0.5, c2)
        g.setColorAt(1.0, c3)
    else:
        g.setColorAt(0.0, c1)
        g.setColorAt(1.0, c2)
    return g


def draw_spectrum(p: QPainter, fid: str, e: dict, par: dict, t: float, W: int, H: int,
                  k: float, ctx: dict | None = None, is_preview_card: bool = False):
    """Render any of the 23 Audio Spectrum visualizers onto QPainter p."""
    sources = resolve_project_sources(ctx, t, par)
    sf = analyze_sources(sources, t, par, preview_fallback=is_preview_card)
    t_anim = float(t) * max(0.2, float(e.get("anim_speed", 1.0) or 1.0))

    cx = float(par.get("pos_x", 0.50)) * W
    cy = float(par.get("pos_y", 0.72 if fid.startswith("spec_classic") or fid in ("spec_vert_eq", "spec_mirrored", "spec_minimal_eq", "spec_glow_eq", "spec_neon_bars", "spec_retro") else 0.50)) * H
    vw = max(40.0, float(par.get("width", 0.75)) * W)
    vh = max(30.0, float(par.get("height", 0.35)) * H)
    rot = float(par.get("rotation", 0.0))
    rect = QRectF(-vw / 2.0, -vh / 2.0, vw, vh)

    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(cx, cy)
    if abs(rot) > 0.1:
        p.rotate(rot)

    if not bool(par.get("bg_transparent", True)):
        bg_c = QColor(str(par.get("bg_color") or "#0B1017"))
        bg_c.setAlphaF(max(0.0, min(1.0, k * 0.92)))
        p.setPen(Qt.NoPen)
        p.setBrush(bg_c)
        p.drawRoundedRect(rect, 8.0, 8.0)

    bins = sf.bins
    if str(par.get("direction") or "Forward") == "Reverse":
        bins = bins[::-1]
    n = len(bins)
    beat_boost = 1.0 + (sf.beat * 0.28 * float(par.get("beat_react", 0.6)))
    bass_boost = 1.0 + (sf.bass * 0.22 * float(par.get("bass_react", 0.6)))
    scale_amp = k * beat_boost
    brush = _make_brush(par, rect, min(1.0, k))
    glow_i = float(par.get("glow_intensity", 0.45)) * k
    glow_c = QColor(str(par.get("glow_color") or "#12DCEB"))
    glow_c.setAlphaF(max(0.0, min(0.42, glow_i * 0.35)))

    # 1. CIRCULAR FAMILY
    if fid in ("spec_circular", "spec_circ_wave", "spec_radial", "spec_circ_eq", "spec_double_ring", "spec_full_circle", "spec_pulse_ring", "spec_trap_nation", "spec_ncs_circle", "spec_cyber_orbit"):
        rad_base = min(vw, vh) * (0.20 + 0.25 * float(par.get("circle_radius", 0.55))) * (1.0 + sf.bass * 0.08 * float(par.get("bass_react", 0.6)))
        max_len = min(vw, vh) * 0.26 * float(par.get("spec_height", 0.65))
        bw = max(1.5, float(par.get("bar_width", 0.55)) * (2.0 * math.pi * rad_base / max(12, n)) * 0.65)
        if glow_i > 0.05:
            p.setPen(QPen(glow_c, bw + 4.0, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(0, 0), rad_base, rad_base)

        if fid == "spec_circ_wave":
            path = QPainterPath()
            for i in range(n + 1):
                ang = (i % n) / float(n) * 2.0 * math.pi - math.pi / 2.0
                r_i = rad_base + bins[i % n] * max_len * scale_amp * (1.0 if i % 2 == 0 else -0.45)
                pt = QPointF(math.cos(ang) * r_i, math.sin(ang) * r_i)
                path.moveTo(pt) if i == 0 else path.lineTo(pt)
            p.setPen(QPen(brush, max(2.0, bw * 0.6), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
        elif fid == "spec_pulse_ring":
            inner_r = rad_base * 0.74 * (1.0 + sf.bass * 0.12)
            p.setPen(QPen(brush, max(2.2, 3.2 * bass_boost)))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(0, 0), inner_r, inner_r)
            p.setPen(QPen(brush, max(1.8, bw * 0.85), Qt.SolidLine, Qt.RoundCap))
            for i in range(n):
                ang = (i / float(n)) * 2.0 * math.pi - math.pi / 2.0
                bl = max(2.0, float(bins[i]) * max_len * scale_amp)
                r0 = rad_base * 0.88
                r1 = r0 + bl
                p.drawLine(QPointF(math.cos(ang) * r0, math.sin(ang) * r0), QPointF(math.cos(ang) * r1, math.sin(ang) * r1))
        elif fid == "spec_trap_nation":
            # Smooth closed cubic/quad-interpolated circular wave + bass-reactive core ring & outward particles
            core_r = rad_base * (0.72 + sf.bass * 0.14)
            pts = []
            for i in range(n):
                ang = (i / float(n)) * 2.0 * math.pi - math.pi / 2.0
                sym_b = float(bins[i if i <= n // 2 else n - i])
                ri = core_r + sym_b * max_len * 1.15 * scale_amp
                pts.append(QPointF(math.cos(ang) * ri, math.sin(ang) * ri))
            wpath = QPainterPath()
            if pts:
                mid0 = QPointF((pts[-1].x() + pts[0].x()) * 0.5, (pts[-1].y() + pts[0].y()) * 0.5)
                wpath.moveTo(mid0)
                for i in range(n):
                    p0 = pts[i]
                    p1 = pts[(i + 1) % n]
                    mid = QPointF((p0.x() + p1.x()) * 0.5, (p0.y() + p1.y()) * 0.5)
                    wpath.quadTo(p0, mid)
                wpath.closeSubpath()
            aura_c = QColor(str(par.get("color2") or "#A855F7"))
            aura_c.setAlphaF(max(0.0, min(0.32, 0.24 * k)))
            p.setPen(Qt.NoPen)
            p.setBrush(aura_c)
            p.drawPath(wpath)
            p.setPen(QPen(brush, max(2.5, 3.6 * bass_boost), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(wpath)
            # Crisp inner core ring + drifting bass sparks
            p.setPen(QPen(QColor(255, 255, 255, int(220 * k)), 2.2))
            p.drawEllipse(QPointF(0, 0), core_r * 0.88, core_r * 0.88)
            p.setPen(Qt.NoPen)
            for si in range(18):
                ang = si * 2.39996 + t * 0.7
                dist = core_r * 1.05 + ((t * (0.4 + sf.bass * 0.8) + si * 0.17) % 1.0) * max_len * 1.4
                pr = max(1.5, 3.2 * (0.5 + sf.bass * 0.6))
                sc = QColor(str(par.get("color1") or "#00FFA3"))
                sc.setAlphaF(max(0.0, min(0.85, (1.0 - (dist - core_r) / max(1.0, max_len * 1.5)) * k)))
                p.setBrush(sc)
                p.drawEllipse(QPointF(math.cos(ang) * dist, math.sin(ang) * dist), pr, pr)
        elif fid == "spec_ncs_circle":
            # Dual opposing radial sunburst spokes + beat-reactive core
            core_r = rad_base * (0.68 + sf.beat * 0.12)
            p.setPen(QPen(brush, max(1.8, bw * 0.72), Qt.SolidLine, Qt.RoundCap))
            for i in range(n):
                ang = (i / float(n)) * 2.0 * math.pi - math.pi / 2.0 + t * 0.25
                bl = max(2.0, float(bins[i]) * max_len * scale_amp)
                p.drawLine(QPointF(math.cos(ang) * core_r, math.sin(ang) * core_r),
                           QPointF(math.cos(ang) * (core_r + bl), math.sin(ang) * (core_r + bl)))
                p.drawLine(QPointF(math.cos(ang) * (core_r * 0.92), math.sin(ang) * (core_r * 0.92)),
                           QPointF(math.cos(ang) * max(4.0, core_r * 0.92 - bl * 0.42), math.sin(ang) * max(4.0, core_r * 0.92 - bl * 0.42)))
            p.setPen(QPen(QColor(255, 255, 255, int(210 * k)), 2.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(0, 0), core_r * 0.96, core_r * 0.96)
        elif fid == "spec_cyber_orbit":
            # Rotating segmented neon arcs + outer spikes
            rot_deg = (t * 48.0) % 360.0
            for ai, r_mul, span_d, w_p in ((0, 0.62, 70, 3.0), (1, 0.80, 55, 2.4)):
                rc = rad_base * r_mul * (1.0 + sf.bass * 0.10)
                p.setPen(QPen(brush if ai == 0 else QColor(str(par.get("color2") or "#25C7E8")), w_p, Qt.SolidLine, Qt.RoundCap))
                for seg in range(3):
                    p.drawArc(QRectF(-rc, -rc, rc * 2, rc * 2), int((rot_deg * (1 if ai == 0 else -1) + seg * 120) * 16), int(span_d * 16))
            p.setPen(QPen(brush, max(1.6, bw * 0.7), Qt.SolidLine, Qt.RoundCap))
            for i in range(n):
                ang = (i / float(n)) * 2.0 * math.pi - math.pi / 2.0
                bl = max(2.0, float(bins[i]) * max_len * scale_amp)
                p.drawLine(QPointF(math.cos(ang) * rad_base, math.sin(ang) * rad_base),
                           QPointF(math.cos(ang) * (rad_base + bl), math.sin(ang) * (rad_base + bl)))
        else:
            p.setPen(QPen(brush, bw, Qt.SolidLine, Qt.RoundCap))
            for i in range(n):
                ang = (i / float(n)) * 2.0 * math.pi - math.pi / 2.0
                bl = max(2.0, float(bins[i]) * max_len * scale_amp)
                r0 = rad_base - (bl * 0.35 if fid == "spec_full_circle" else 0.0)
                r1 = rad_base + bl
                p.drawLine(QPointF(math.cos(ang) * r0, math.sin(ang) * r0), QPointF(math.cos(ang) * r1, math.sin(ang) * r1))
                if fid == "spec_double_ring":
                    r_in = max(6.0, rad_base * 0.68 - bl * 0.35)
                    p.drawLine(QPointF(math.cos(ang) * rad_base * 0.68, math.sin(ang) * rad_base * 0.68),
                               QPointF(math.cos(ang) * r_in, math.sin(ang) * r_in))

    # 2. WAVEFORM FAMILY
    elif fid in ("spec_waveform", "spec_smooth_wave", "spec_mirrored_wave", "spec_freq_waves", "spec_dyn_waves", "spec_cyber_wave", "spec_minimal_line", "spec_smooth_bezier"):
        wv = sf.wave
        thick = max(1.5, float(par.get("wave_thick", 0.45)) * (4.0 if fid == "spec_minimal_line" else 7.0))
        amp_h = vh * 0.42 * float(par.get("wave_amp", 0.65)) * scale_amp
        if fid == "spec_smooth_bezier":
            # 3 layered smooth Bezier frequency ribbons with glowing crest
            for li, (mul, alp, col_s) in enumerate((
                (1.0, 0.24, str(par.get("color1") or "#00FFA3")),
                (0.72, 0.20, str(par.get("color2") or "#38BDF8")),
                (0.45, 0.16, "#A855F7"),
            )):
                pts = []
                for i in range(n):
                    px = rect.left() + (i / max(1, n - 1)) * vw
                    py = rect.bottom() - max(4.0, float(bins[i]) * vh * 0.82 * mul * scale_amp)
                    pts.append(QPointF(px, py))
                rib = QPainterPath()
                rib.moveTo(rect.left(), rect.bottom())
                rib.lineTo(pts[0])
                for i in range(len(pts) - 1):
                    mid = QPointF((pts[i].x() + pts[i + 1].x()) * 0.5, (pts[i].y() + pts[i + 1].y()) * 0.5)
                    rib.quadTo(pts[i], mid)
                rib.lineTo(pts[-1])
                rib.lineTo(rect.right(), rect.bottom())
                rib.closeSubpath()
                fc = QColor(col_s)
                fc.setAlphaF(max(0.0, min(0.35, alp * k)))
                p.setPen(Qt.NoPen)
                p.setBrush(fc)
                p.drawPath(rib)
                if li == 0:
                    crest = QPainterPath()
                    crest.moveTo(pts[0])
                    for i in range(len(pts) - 1):
                        mid = QPointF((pts[i].x() + pts[i + 1].x()) * 0.5, (pts[i].y() + pts[i + 1].y()) * 0.5)
                        crest.quadTo(pts[i], mid)
                    crest.lineTo(pts[-1])
                    p.setPen(QPen(brush, max(2.2, thick * 0.75), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    p.setBrush(Qt.NoBrush)
                    p.drawPath(crest)
        elif fid == "spec_cyber_wave":
            m = len(wv)
            top_pts = [QPointF(rect.left() + (j / max(1, m - 1)) * vw, float(wv[j]) * amp_h) for j in range(m)]
            bot_pts = [QPointF(rect.left() + (j / max(1, m - 1)) * vw, -float(wv[j]) * amp_h * 0.55) for j in range(m - 1, -1, -1)]
            poly = QPainterPath()
            poly.moveTo(top_pts[0])
            for pt in top_pts[1:]:
                poly.lineTo(pt)
            for pt in bot_pts:
                poly.lineTo(pt)
            poly.closeSubpath()
            fill_c = QColor(str(par.get("color1") or "#25C7E8"))
            fill_c.setAlphaF(max(0.0, min(0.28, 0.22 * k)))
            p.setPen(Qt.NoPen)
            p.setBrush(fill_c)
            p.drawPath(poly)
            line_p = QPainterPath()
            line_p.moveTo(top_pts[0])
            for pt in top_pts[1:]:
                line_p.lineTo(pt)
            if glow_i > 0.05:
                p.setPen(QPen(glow_c, thick + 4.0, Qt.SolidLine, Qt.RoundCap))
                p.drawPath(line_p)
            p.setPen(QPen(brush, thick, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(line_p)
        else:
            layers = 3 if fid == "spec_freq_waves" else (2 if fid == "spec_dyn_waves" else 1)
            for li in range(layers):
                path = QPainterPath()
                m = len(wv)
                for j in range(m):
                    x = rect.left() + (j / max(1, m - 1)) * vw
                    val = float(wv[j]) * (1.0 - li * 0.25)
                    if li > 0:
                        val *= math.cos(j * 0.2 + t * (3.0 + li))
                    y = val * amp_h
                    path.moveTo(x, y) if j == 0 else path.lineTo(x, y)
                if glow_i > 0.05 and li == 0:
                    p.setPen(QPen(glow_c, thick + 5.0, Qt.SolidLine, Qt.RoundCap))
                    p.drawPath(path)
                p.setPen(QPen(brush if li == 0 else QColor(18, 220, 235, int(170 * k)), thick, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPath(path)
                if fid == "spec_mirrored_wave" or bool(par.get("mirror_mode", False)):
                    mpath = QPainterPath()
                    for j in range(m):
                        x = rect.left() + (j / max(1, m - 1)) * vw
                        y = -float(wv[j]) * amp_h
                        mpath.moveTo(x, y) if j == 0 else mpath.lineTo(x, y)
                    p.drawPath(mpath)

    # 3. PARTICLE & BASS STAGE FAMILY
    elif fid in ("spec_particles", "spec_bass_reactive", "spec_neon_particles"):
        p_count = max(18, min(90, n))
        p.setPen(Qt.NoPen)
        for i in range(p_count):
            b_val = float(bins[i % n]) * scale_amp
            t = t_anim
            seed_a = (i * 2.39996 + t * float(par.get("anim_speed", 0.5)) * 1.4)
            rr = min(vw, vh) * (0.12 + 0.36 * ((i / float(p_count)) ** 0.7)) * (1.0 + b_val * 0.45)
            px = math.cos(seed_a) * rr
            py = math.sin(seed_a) * rr * (0.65 if fid == "spec_particles" else 1.0)
            pr = max(2.0, (2.5 + b_val * 7.5) * float(par.get("bar_width", 0.55) + 0.4))
            if glow_i > 0.05:
                p.setBrush(glow_c)
                p.drawEllipse(QPointF(px, py), pr * 1.8, pr * 1.8)
            p.setBrush(brush)
            p.drawEllipse(QPointF(px, py), pr, pr)
        if fid == "spec_bass_reactive":
            ring_r = min(vw, vh) * 0.28 * bass_boost
            p.setPen(QPen(brush, max(2.0, 4.0 * sf.bass + 1.5)))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(0, 0), ring_r, ring_r)

    # 4. CLASSIC / EQUALIZER / CINEMATIC / RETRO / FULLSCREEN BARS FAMILY
    else:
        sp = float(par.get("bar_spacing", 0.35))
        step = vw / max(1, n)
        bw = max(2.0, step * (1.0 - sp * 0.65) * (0.6 + 0.6 * float(par.get("bar_width", 0.55))))
        max_h = vh * max(0.25, float(par.get("spec_height", 0.65)))
        mirrored = fid in ("spec_mirrored", "spec_cinematic", "spec_dual_mirror") or bool(par.get("mirror_mode", False))
        if fid == "spec_dual_mirror":
            base_c = QColor(str(par.get("color2") or "#A855F7"))
            base_c.setAlphaF(max(0.0, min(0.55, 0.45 * k)))
            p.setPen(QPen(base_c, 1.2))
            p.drawLine(QPointF(rect.left(), 0), QPointF(rect.right(), 0))
        p.setPen(Qt.NoPen)
        for i in range(n):
            bx = rect.left() + i * step + (step - bw) * 0.5
            bh = max(3.0, float(bins[i]) * max_h * scale_amp)
            if mirrored:
                r_bar = QRectF(bx, -bh * 0.5, bw, bh)
            else:
                r_bar = QRectF(bx, rect.bottom() - bh, bw, bh)
            if glow_i > 0.05 and fid in ("spec_glow_eq", "spec_neon_bars", "spec_cinematic", "spec_fullscreen", "spec_dual_mirror", "spec_pill_bars"):
                p.setBrush(glow_c)
                p.drawRoundedRect(r_bar.adjusted(-2, -2, 2, 2), bw * 0.45, bw * 0.45)
            p.setBrush(brush)
            if fid in ("spec_vert_eq", "spec_dot_matrix"):
                seg_h = max(3.0, bw * (0.85 if fid == "spec_dot_matrix" else 0.55))
                rad = seg_h * 0.5 if fid == "spec_dot_matrix" else 1.5
                gap = 2.5 if fid == "spec_dot_matrix" else 2.0
                yy = r_bar.bottom() - seg_h
                while yy >= r_bar.top():
                    p.drawRoundedRect(QRectF(bx, yy, bw, seg_h), rad, rad)
                    yy -= (seg_h + gap)
            elif fid == "spec_pill_bars":
                p.drawRoundedRect(r_bar, bw * 0.5, bw * 0.5)
                cap_c = QColor(str(par.get("color2") or "#25C7E8"))
                cap_c.setAlphaF(max(0.0, min(1.0, k)))
                p.setBrush(cap_c)
                p.drawRoundedRect(QRectF(bx, max(rect.top(), r_bar.top() - 5.0), bw, min(3.5, bw * 0.6)), 1.75, 1.75)
            elif fid in ("spec_monstercat", "spec_mirror_reflect"):
                base_y = rect.top() + vh * (0.68 if fid == "spec_monstercat" else 0.64)
                top_h = bh * (0.72 if fid == "spec_monstercat" else 0.68)
                top_r = QRectF(bx, max(rect.top(), base_y - top_h), bw, top_h)
                p.setBrush(brush)
                p.drawRoundedRect(top_r, min(3.0, bw * 0.4), min(3.0, bw * 0.4))
                # Soft floor reflection underneath
                ref_h = min(rect.bottom() - base_y, top_h * 0.42)
                if ref_h > 2.0:
                    rc = QColor(str(par.get("color2") or "#25C7E8"))
                    rc.setAlphaF(max(0.0, min(0.28, 0.24 * k)))
                    p.setBrush(rc)
                    p.drawRoundedRect(QRectF(bx, base_y + 2.0, bw, ref_h), min(2.5, bw * 0.3), min(2.5, bw * 0.3))
                if fid == "spec_mirror_reflect":
                    cap_c = QColor("#FFFFFF")
                    cap_c.setAlphaF(max(0.0, min(0.95, k)))
                    p.setBrush(cap_c)
                    p.drawRoundedRect(QRectF(bx, max(rect.top(), top_r.top() - 4.5), bw, min(3.0, bw * 0.5)), 1.5, 1.5)
            else:
                p.drawRoundedRect(r_bar, min(4.0, bw * 0.35), min(4.0, bw * 0.35))

    p.restore()
