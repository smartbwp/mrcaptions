"""Adaptive Export Manager: coordinates hardware detection, cached benchmarks, AI pipeline selection,
fast libass / cropped-PAM caption rendering, structured progress monitoring, and automatic fallback."""
import errno
import logging
import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtGui import QImage, QPainter

from . import ai_decision_engine as AI
from . import diskspace as DS
from . import assgen as AG
from . import encoder_benchmark as EB
from . import export_monitor as EM
from . import export_profiles as EP
from . import fallback_manager as FM
from . import ffmpeg_capability_scanner as FCS
from . import gpu_detector as GD
from . import hardware_cache as HC
from . import hardware_detector as HD
from . import media as M
from . import sequence as Q
from . import caption_stream as CS
from .paths import FONTS, TEMP, tool
from .render import anim_windows, draw_caption, sub_times

log = logging.getLogger("MrCaptions.export")

_MEM_PROFILE = None
_LOCK = threading.Lock()


def get_system_profile(output_path=None, run_benchmark=False, force_rescan=False):
    """Detect hardware/GPU/FFmpeg capabilities and load or run local benchmarks."""
    global _MEM_PROFILE
    with _LOCK:
        if _MEM_PROFILE is not None and not force_rescan and not (run_benchmark and not _MEM_PROFILE.get("benchmarks")):
            if output_path:  # quick: no PowerShell disk query while the Export window is open
                _MEM_PROFILE["hardware"]["storage"] = HD.storage_info(output_path, quick=True)
            return _MEM_PROFILE

        cached_disk = HC.load_cache()
        need_probe = force_rescan or not cached_disk.get("ffmpeg")
        hw = HD.detect_hardware(output_path)
        ff_caps = cached_disk.get("ffmpeg") if not need_probe else FCS.scan_capabilities(run_probe_tests=True)
        gpu = GD.detect_gpus(ff_caps)
        sig = HC.signature(hw, gpu, ff_caps)
        valid = HC.get_valid_cache(sig) if not force_rescan else None

        if valid:
            hw = valid.get("hardware", hw)
            if output_path:
                hw["storage"] = HD.storage_info(output_path)
            gpu = valid.get("gpu", gpu)
            ff_caps = valid.get("ffmpeg", ff_caps)
            benches = valid.get("benchmarks", {})
        else:
            if not need_probe:
                ff_caps = FCS.scan_capabilities(run_probe_tests=True)
                gpu = GD.detect_gpus(ff_caps)
                sig = HC.signature(hw, gpu, ff_caps)
            benches = EB.benchmark_candidates(ff_caps.get("tested_encoders"), low_end=hw.get("low_end_pc")) if run_benchmark else {}
            HC.save_cache({
                "signature": sig,
                "updated_at": time.time(),
                "hardware": hw,
                "gpu": gpu,
                "ffmpeg": ff_caps,
                "benchmarks": benches,
            })

        if run_benchmark and not benches:
            benches = EB.benchmark_candidates(ff_caps.get("tested_encoders"), low_end=hw.get("low_end_pc"))
            HC.save_cache({
                "signature": sig,
                "updated_at": time.time(),
                "hardware": hw,
                "gpu": gpu,
                "ffmpeg": ff_caps,
                "benchmarks": benches,
            })

        _MEM_PROFILE = {
            "signature": sig,
            "hardware": hw,
            "gpu": gpu,
            "ffmpeg": ff_caps,
            "benchmarks": benches,
        }
        return _MEM_PROFILE


def _esc_filter_path(path):
    return M.short_path(path).replace("\\", "/").replace(":", "\\:")


def _caption_plan(caps, st, total, anim_fps):
    caps = sorted([c for c in caps if c.get("words") and c["e"] > c["s"]], key=lambda c: c["s"])
    plan = []
    tcur = 0.0
    for i, c in enumerate(caps):
        s = max(c["s"], tcur)
        e = c["e"]
        if i + 1 < len(caps):
            e = min(e, caps[i + 1]["s"])
        e = min(e, total)
        if e <= s:
            continue
        if s > tcur:
            plan.append((tcur, s, None, 0.0))
        keys = {s, e}
        keys.update(x for x in sub_times(st, c) if s < x < e)
        for a, b in anim_windows(st, c):
            n = 0
            while a + n / anim_fps < b:
                keys.add(a + n / anim_fps)
                n += 1
            keys.add(b)
        keys = sorted(k for k in keys if s <= k <= e)
        for a, b in zip(keys, keys[1:]):
            if b - a > 1e-4:
                plan.append((a, b, c, a + 1e-4))
        tcur = e
    if total > tcur:
        plan.append((tcur, total, None, 0.0))
    return plan


def _caption_band(st, W, H):
    """Conservative safe vertical crop band (y0, band_h) that never clips multi-line captions, glow, or slide."""
    cy = st.get("cy")
    if cy is not None:
        mid = float(cy) * H
        y0 = max(0, int(mid - H * 0.30))
        y1 = min(H, int(mid + H * 0.30))
    elif st.get("pos") == "top":
        y0, y1 = 0, min(H, int(H * (0.48 + max(0.0, float(st.get("y_off", 0.0))))))
    elif st.get("pos") == "middle":
        off = float(st.get("y_off", 0.0)) * H
        y0 = max(0, int(H * 0.18 - max(0.0, off)))
        y1 = min(H, int(H * 0.82 + max(0.0, -off)))
    else:
        off = float(st.get("y_off", 0.0)) * H
        y0 = max(0, int(H * 0.48 - max(0.0, off)))
        y1 = H
    y0 = y0 & ~1
    bh = max(32, min(H - y0, (y1 - y0 + 1) & ~1))
    return y0, bh


def _write_pam(path, hdr, qimg):
    with open(path, "wb") as f:
        f.write(hdr)
        f.write(memoryview(qimg.constBits())[: qimg.sizeInBytes()])


def _draw_cropped_pam_captions(plan, st, W, H, work, prog, cancel, threads):
    """Draw Qt captions into reused RGBA buffers and save uncompressed cropped-band PAM (~10-15x faster than PNG 85).
    Unless MRC_CAPTION_FILES=1, nothing is drawn here: the captions are drawn during the encode and piped into
    FFmpeg (acs/caption_stream.py), and the returned "list" is a CaptionPipe that _run_attempt turns into that."""
    band_y, band_h = _caption_band(st, W, H)
    from . import caption_stream as CS
    if CS.enabled():
        return CS.CaptionPipe(plan, st, band_y, band_h, threads), band_y
    hdr = ("P7\nWIDTH %d\nHEIGHT %d\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n" % (W, band_h)).encode("ascii")

    blank = os.path.join(work, "blank.pam")
    bim = QImage(W, band_h, QImage.Format_RGBA8888)
    bim.fill(0)
    _write_pam(blank, hdr, bim)

    files = [blank if c is None else os.path.join(work, "f%06d.pam" % i) for i, (a, b, c, rt) in enumerate(plan)]
    todo = [i for i, (a, b, c, rt) in enumerate(plan) if c is not None]
    done = [0]
    done_lock = threading.Lock()
    tls = threading.local()
    failed = threading.Event()  # a full disk fails every worker: stop the rest at the first error

    def draw(i):
        if failed.is_set() or (cancel is not None and cancel.is_set()):
            return
        try:
            _draw_one(i)
        except Exception:
            failed.set()
            raise

    def _draw_one(i):
        im = getattr(tls, "im", None)
        if im is None:
            im = QImage(W, H, QImage.Format_RGBA8888)
            tls.im = im
        im.fill(0)
        _, _, c, rt = plan[i]
        p = QPainter(im)
        draw_caption(p, st, c, rt, W, H)
        p.end()
        crop = im.copy(0, band_y, W, band_h) if (band_y > 0 or band_h < H) else im
        _write_pam(files[i], hdr, crop)
        with done_lock:
            done[0] += 1
            cur = done[0]
        if cur % 15 == 0 or cur == len(todo):
            prog(0.30 * cur / max(1, len(todo)), "captions %d/%d" % (cur, len(todo)))

    if todo:
        with ThreadPoolExecutor(max_workers=max(1, int(threads))) as ex:
            list(ex.map(draw, todo))
    if cancel is not None and cancel.is_set():
        raise RuntimeError("Cancelled")

    lines = ["file '%s'\nduration %.6f\n" % (f.replace("\\", "/"), b - a) for f, (a, b, c, rt) in zip(files, plan)]
    if not lines:
        lines.append("file '%s'\nduration 0.1\n" % blank.replace("\\", "/"))
    lines.append("file '%s'\n" % lines[-1].split("'")[1])
    lst = os.path.join(work, "cap_list.txt")
    with open(lst, "w", encoding="utf-8") as fh:
        fh.write("ffconcat version 1.0\n" + "".join(lines))
    return lst, band_y


def _codec_flags(backend, codec, fast, quality, big, compress_lvl):
    """Build exact FFmpeg encoder arguments for the selected backend/codec."""
    if compress_lvl:
        lvl = compress_lvl if compress_lvl in ("extreme", "normal", "low") else "normal"
        if codec == "hevc_nvenc":
            cq = {"extreme": "28", "normal": "26", "low": "21"}[lvl]
            preset = ("p2" if lvl == "extreme" else "p1") if fast else ("p6" if lvl == "extreme" else ("p5" if lvl == "normal" else "p4"))
            v = ["-c:v", "hevc_nvenc", "-preset", preset, "-rc", "vbr", "-cq", cq, "-b:v", "0"]
            if fast:
                v += ["-rc-lookahead", "0", "-bf", "0"]
            elif lvl == "extreme":
                v += ["-spatial-aq", "1", "-temporal-aq", "1"]
            elif lvl == "normal":
                v += ["-spatial-aq", "1"]
            return v + ["-tag:v", "hvc1", "-pix_fmt", "yuv420p"]
        if codec == "hevc_qsv":
            gq = {"extreme": "28", "normal": "26", "low": "21"}[lvl]
            preset = "veryfast" if fast else ("slower" if lvl == "extreme" else ("medium" if lvl == "normal" else "fast"))
            return ["-c:v", "hevc_qsv", "-preset", preset, "-global_quality", gq, "-tag:v", "hvc1", "-pix_fmt", "yuv420p"]
        if codec == "hevc_amf":
            qp = {"extreme": ("26", "28", "29"), "normal": ("24", "26", "26"), "low": ("20", "21", "22")}[lvl]
            qual = "speed" if fast else ("quality" if lvl != "low" else "balanced")
            return ["-c:v", "hevc_amf", "-quality", qual, "-rc", "cqp", "-qp_i", qp[0], "-qp_p", qp[1], "-qp_b", qp[2], "-tag:v", "hvc1", "-pix_fmt", "yuv420p"]
        if codec == "av1_nvenc":
            cq = {"extreme": "31", "normal": "28", "low": "23"}[lvl]
            preset = ("p2" if lvl == "extreme" else "p1") if fast else ("p5" if lvl == "extreme" else "p4")
            v = ["-c:v", "av1_nvenc", "-preset", preset, "-rc", "vbr", "-cq", cq, "-b:v", "0"]
            if fast:
                v += ["-rc-lookahead", "0", "-bf", "0"]
            return v + ["-pix_fmt", "yuv420p"]
        if codec == "av1_qsv":
            gq = {"extreme": "30", "normal": "27", "low": "22"}[lvl]
            return ["-c:v", "av1_qsv", "-preset", "veryfast" if fast else "medium", "-global_quality", gq, "-pix_fmt", "yuv420p"]
        if codec in ("h264_nvenc", "h264_qsv", "h264_amf"):
            return _codec_flags(backend, codec, fast, "fast" if lvl == "extreme" else quality, big, None)
        crf = {"extreme": "25", "normal": "23", "low": "20"}[lvl]
        preset = "superfast" if fast else ("veryfast" if lvl != "low" else "faster")
        return ["-c:v", "libx264", "-profile:v", "high", "-preset", preset, "-crf", crf, "-threads", "0", "-pix_fmt", "yuv420p"]

    hi = quality == "high"
    if codec.endswith("_nvenc"):
        cq = ("21" if fast else "19") if hi else "25"
        v = ["-c:v", codec, "-preset", "p1" if fast else "p5", "-rc", "vbr", "-cq", cq, "-b:v", "0"]
        if fast:
            v += ["-rc-lookahead", "0", "-bf", "0"]
        if codec == "hevc_nvenc":
            v += ["-tag:v", "hvc1"]
        if big:
            v += ["-maxrate", "80M", "-bufsize", "160M"]
        return v + ["-pix_fmt", "yuv420p"]
    if codec.endswith("_qsv"):
        gq = ("22" if fast else "20") if hi else "26"
        v = ["-c:v", codec, "-preset", "veryfast" if fast else "medium", "-global_quality", gq, "-look_ahead", "0"]
        if codec == "hevc_qsv":
            v += ["-tag:v", "hvc1"]
        if big:
            v += ["-maxrate", "80M", "-bufsize", "160M"]
        return v + ["-pix_fmt", "yuv420p"]
    if codec.endswith("_amf"):
        q = ("22" if fast else "20") if hi else "26"
        v = ["-c:v", codec, "-quality", "speed" if fast else "quality", "-rc", "cqp", "-qp_i", q, "-qp_p", q, "-qp_b", q]
        if codec == "hevc_amf":
            v += ["-tag:v", "hvc1"]
        return v + ["-pix_fmt", "yuv420p"]
    # Optimized CPU x264 fallback: veryfast + all CPU threads (2.5-3.5x faster than medium). Fast = superfast,
    # not ultrafast: ultrafast turns off CABAC and the deblocker, so a long video comes out 2-3x bigger (a 3-hour
    # 720p export was heading for tens of GB) for little speed gained.
    preset = "superfast" if fast else "veryfast"
    crf = ("20" if fast else "18") if hi else "23"
    return ["-c:v", "libx264", "-profile:v", "high", "-preset", preset, "-crf", crf, "-threads", "0", "-pix_fmt", "yuv420p"]


def _prebake_clips(clips, W, H, fps, bg, fit, work, cancel, prog, hw, batch_size=50):
    out_clips = []
    batches = [clips[i : i + batch_size] for i in range(0, len(clips), batch_size)]
    nb = len(batches)
    flags = M.NOWIN | (0x00004000 if os.name == "nt" else 0)
    for bi, chunk in enumerate(batches):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("Cancelled")
        part = os.path.join(work, "part_%03d.mp4" % bi)
        cdur = max(0.1, sum(Q.dur(c) for c in chunk))
        args, fc, _ = Q.build_graph(chunk, [], W, H, fps, bg=bg, fast=True, fit=fit)
        for use_hw in ([hw, None] if hw and hw != "cpu" else [None]):
            venc = M.hw_venc(use_hw, fast=True, quality="high") if use_hw else [
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14", "-threads", "0", "-pix_fmt", "yuv420p"]
            cmd = [tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-progress", "pipe:1"] + args + [
                "-filter_complex", fc, "-map", "[vseq]", "-map", "[aseq]"] + venc + [
                "-r", "%.3f" % fps, "-c:a", "aac", "-b:a", "192k", part]
            cmd = M.safe_ffmpeg_cmd(cmd, work, "part_graph_%03d.txt" % bi)
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
            try:
                for line in iter(p.stdout.readline, b""):
                    if cancel is not None and cancel.is_set():
                        p.kill()
                        raise RuntimeError("Cancelled")
                    m = __import__("re").match(rb"out_time_us=(\d+)", line)
                    if m and prog:
                        frac = min(1.0, int(m.group(1)) / 1e6 / cdur)
                        prog(0.12 * (bi + frac) / nb, "pre-baking clips %d/%d" % (bi + 1, nb))
                p.wait()
                err = p.stderr.read().decode("utf-8", "replace")
            finally:
                p.stdout.close()
                p.stderr.close()
            if p.returncode == 0:
                break
            if use_hw is None:
                raise RuntimeError(err[-600:] or "FFmpeg prebake failed")
        out_clips.append(Q.make_clip(part, M.probe(part)))
    return out_clips


def _prebake_timeline_segments(clips, aclips, W, H, fps, bg, fit, work, cancel, prog, hw, below_ov=None,
                               max_aclips_per_seg=35, base_frac=0.04, span_frac=0.22):
    """Pre-bake heavy B-roll/overlay timelines (e.g. 200+ aclips on a 20-min project) in chronological
    time segments so FFmpeg never opens >40 files simultaneously or exceeds Windows command-line limits."""
    import re as _re
    total = Q.video_total(clips, aclips)
    if total <= 0.05:
        return clips, aclips, below_ov
    ordered = sorted(aclips, key=lambda a: float(a.get("start", 0.0)))
    bounds = [0.0]
    cur_t = 0.0
    while cur_t < total - 0.05:
        rem = [a for a in ordered if float(a.get("start", 0.0)) + Q.dur(a) > cur_t + 1e-3]
        if len(rem) <= max_aclips_per_seg:
            bounds.append(total)
            break
        nxt = float(rem[max_aclips_per_seg].get("start", total))
        if nxt <= cur_t + 2.0:
            nxt = min(total, cur_t + max(10.0, total / 8.0))
        if total - nxt < 2.0:
            nxt = total
        bounds.append(nxt)
        cur_t = nxt

    segs = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1) if bounds[i + 1] - bounds[i] > 0.02]
    nb = len(segs)
    if nb <= 1:
        return clips, aclips, below_ov

    flags = M.NOWIN | (0x00004000 if os.name == "nt" else 0)
    seg_files = []
    for si, (t0, t1) in enumerate(segs):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("Cancelled")
        seg_dur = max(0.1, t1 - t0)
        seg_work = os.path.join(work, "seg_%03d" % si)
        os.makedirs(seg_work, exist_ok=True)
        seg_out = os.path.join(work, "seg_%03d.mp4" % si)
        ov_in = below_ov if below_ov is not None else {"layers": []}
        s_clips, s_aclips, _nc, s_ov = Q.slice_edit(clips, aclips, [], t0, t1, ov_in)
        s_ov_clean = s_ov if (s_ov and s_ov.get("layers")) else None
        args, fc, _ = Q.build_graph(s_clips, s_aclips, W, H, fps, bg=bg, fast=True, fit=fit,
                                    below_overlays=s_ov_clean, work=seg_work)
        for use_hw in ([hw, None] if hw and hw != "cpu" else [None]):
            venc = M.hw_venc(use_hw, fast=True, quality="high") if use_hw else [
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14", "-threads", "0", "-pix_fmt", "yuv420p"]
            cmd = [tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-progress", "pipe:1"] + args + [
                "-filter_complex", fc, "-map", "[vseq]", "-map", "[aseq]"] + venc + [
                "-r", "%.3f" % fps, "-g", str(max(15, int(round(fps * 2)))),
                "-c:a", "aac", "-b:a", "192k", "-t", "%.3f" % seg_dur, seg_out]
            cmd = M.safe_ffmpeg_cmd(cmd, seg_work, "seg_graph_%03d.txt" % si)
            err_log = os.path.join(seg_work, "seg_err.log")
            err_fh = open(err_log, "wb")
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err_fh, creationflags=flags)
            try:
                for line in iter(p.stdout.readline, b""):
                    if cancel is not None and cancel.is_set():
                        p.kill()
                        raise RuntimeError("Cancelled")
                    m = _re.match(rb"out_time_us=(\d+)", line)
                    if m and prog:
                        frac = min(1.0, int(m.group(1)) / 1e6 / seg_dur)
                        prog(base_frac + span_frac * (si + frac) / nb,
                             "baking B-roll part %d/%d" % (si + 1, nb))
                p.wait()
            finally:
                try:
                    p.stdout.close()
                except Exception:
                    pass
                try:
                    err_fh.close()
                except Exception:
                    pass
            if p.returncode == 0 and os.path.isfile(seg_out) and os.path.getsize(seg_out) > 1024:
                break
            if use_hw is None:
                try:
                    err = open(err_log, "r", encoding="utf-8", errors="replace").read()
                except Exception:
                    err = ""
                raise RuntimeError(err[-600:] or ("FFmpeg B-roll segment %d failed" % (si + 1)))
        seg_files.append(seg_out)

    # Lossless stream-copy concat of all baked segments (< 0.5s)
    lst_path = os.path.join(work, "baked_segs.txt")
    with open(lst_path, "w", encoding="utf-8") as fh:
        for sf in seg_files:
            fh.write("file '%s'\n" % sf.replace("\\", "/").replace("'", "'\\''"))
    baked_out = os.path.join(work, "baked_base.mp4")
    r = M.run([tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "concat", "-safe", "0",
               "-i", lst_path, "-c", "copy", "-movflags", "+faststart", baked_out])
    if r.returncode != 0 or not os.path.isfile(baked_out) or os.path.getsize(baked_out) < 1024:
        raise RuntimeError("Concat baked segments failed: " + (r.stderr or b"").decode("utf-8", "replace")[-400:])
    return [Q.make_clip(baked_out, M.probe(baked_out))], [], None


def fx_progress_share(fx, total, base):
    """How much of the progress bar the frame-effects pass gets: in proportion to how much of the video it covers,
    up to 70% of what is left after the steps before it."""
    try:
        from . import fx as FX
        spans = [(max(0.0, float(e["start"])), min(float(total), float(e["start"]) + float(e["dur"])))
                 for e in (fx or ()) if e.get("enabled", True) and float(e.get("dur", 0.0)) > 0
                 and FX.resolve_id(e.get("fx", "")) in FX.OPS.RENDERERS]
    except Exception:
        spans = []
    spans.sort()
    cov, end = 0.0, 0.0
    for a, b in spans:
        a = max(a, end)
        if b > a:
            cov += b - a
            end = b
    frac = min(1.0, cov / max(0.01, float(total)))
    left = max(0.0, 0.98 - float(base))
    return max(0.12, left * 0.70 * frac) if frac > 0 else 0.12


def adaptive_export_edit(clips, aclips, caps, st, out, W, H, fps=30.0, bg="#000000", encoder="auto",
                         quality="high", fast=False, on_progress=None, cancel=None, _hw=True,
                         fit="fit", overlays=None, compress=False, fx=None, preset_name="Custom", codec="auto",
                         check_space=True, resume=None):
    """Full adaptive export orchestration preserving all timeline layers, audio tracks, effects, and captions.

    check_space: compare free space with what the export needs before starting (DiskFullError if short).
    A drive that fills mid-export also ends in DiskFullError, after the half-written files are removed.
    resume: write a long export so it can continue after a power cut (acs/export_resume.py); None = the setting."""
    from .task_scheduler import P_PROXY, SCHEDULER
    SCHEDULER.pause_low_priority(P_PROXY)
    SCHEDULER.cancel_low_priority(P_PROXY)
    t0 = time.time()
    try:
        return _adaptive_export_edit_impl(
            clips, aclips, caps, st, out, W, H, fps=fps, bg=bg, encoder=encoder,
            quality=quality, fast=fast, on_progress=on_progress, cancel=cancel, _hw=_hw,
            fit=fit, overlays=overlays, compress=compress, fx=fx, preset_name=preset_name, codec=codec,
            check_space=check_space, resume=resume,
        )
    except Exception as e:
        _raise_if_disk_full(e, out, t0)
        raise
    finally:
        SCHEDULER.resume_all()


def _raise_if_disk_full(e, out, t0):
    """Turn a full-disk failure (OSError ENOSPC, FFmpeg's "No space left on device", or an empty output while
    a drive is nearly full) into DiskFullError, after removing the export's temp folder and partial output."""
    work = os.path.join(TEMP, "export")
    full = DS.is_disk_full(e)
    if not full and "Export validation failed" in str(e):
        free = DS.tightest([out, TEMP])[1]
        full = free is not None and free < 512 * DS.MB
    if not full:
        return
    if isinstance(e, DS.DiskFullError) and e.precheck:
        shutil.rmtree(work, ignore_errors=True)
        raise e
    fname = None
    x = e
    while x is not None and fname is None:
        if isinstance(x, OSError) and x.filename:
            fname = x.filename
        x = x.__cause__ or x.__context__
    # measured before the clean-up gives the space back
    drive, free = (DS.drive_of(fname), DS.free_bytes(fname)) if fname else DS.tightest([out, TEMP])
    shutil.rmtree(work, ignore_errors=True)
    DS.remove_partial(out, t0)
    log.warning("Export stopped: drive %s is full (%s)", drive, str(e)[-200:])
    raise DS.DiskFullError(drive, free=free, job="export") from e


def _adaptive_export_edit_impl(clips, aclips, caps, st, out, W, H, fps=30.0, bg="#000000", encoder="auto",
                               quality="high", fast=False, on_progress=None, cancel=None, _hw=True,
                               fit="fit", overlays=None, compress=False, fx=None, preset_name="Custom", codec="auto",
                               check_space=True, resume=None):
    raw_prog = on_progress or (lambda f, msg="": None)
    _max_p = [0.0]

    def prog(f, msg=""):
        fv = max(_max_p[0], min(1.0, float(f or 0.0)))
        _max_p[0] = fv
        raw_prog(fv, msg)

    prog(0.01, "analyzing PC hardware...")
    W, H = Q._even(W), Q._even(H)
    total = Q.video_total(clips, aclips)
    rjob = _resume_job(clips, aclips, caps, st, out, W, H, fps, bg, encoder, quality, fast, _hw, fit, overlays,
                       compress, fx, preset_name, codec, total, resume)

    work = os.path.join(TEMP, "export")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)

    # Resolve preset + hardware decision plan
    prof = get_system_profile(output_path=out, run_benchmark=False)
    tl_ctx = AI.timeline_complexity(clips, aclips, caps, overlays, fx, W, H, fps)
    comp_lvl = ("normal" if compress is True else compress) if compress else None
    enc_req = encoder if _hw else "x264"
    plan = AI.decide_pipeline(
        prof["hardware"], prof["gpu"], prof["ffmpeg"], prof.get("benchmarks"),
        tl_ctx, encoder=enc_req, quality=quality, fast=fast, compress=bool(comp_lvl),
        caps=caps, st=st, codec_pref=codec,
    )
    from . import perf_profiles as _PP
    _cpu_n = int(((prof.get("hardware") or {}).get("cpu") or {}).get("threads") or (os.cpu_count() or 4))
    _lim = _PP.export_thread_limit(_cpu_n)
    if _lim:  # the user's CPU limit for exports (Performance settings)
        plan["ff_threads"] = _lim
        plan["cap_workers"] = max(1, min(plan["cap_workers"], _lim))
        plan["reason"] += " · CPU limited to %s%% (%d threads)" % (_PP.USER_LIMITS["export_cpu"], _lim)
    if _PP.USER_LIMITS.get("ffmpeg_mem_mb"):
        plan["reason"] += " · FFmpeg memory limit %d MB" % _PP.USER_LIMITS["ffmpeg_mem_mb"]
    log.info("Export Plan: method=%s caption=%s threads=%d low_end=%s reason=%s",
             plan["method_label"], plan["caption_mode"], plan["ff_threads"], plan["low_end_mode"], plan["reason"])
    prog(0.02, f"{plan['method_label']} · {plan['reason']}")

    single_pass_limit = 85 if plan["low_end_mode"] else 180
    long_out = os.name == "nt" and len(os.path.abspath(out)) > 240
    cplan = None
    if check_space:
        # 0. Enough free space? Output: the Export window's size estimate. Temp: caption frames (exact),
        #    intermediate pre-baked video (near-lossless, ~4x the output) and the long-path copy.
        #    Caption frames only count when they are written as files (MRC_CAPTION_FILES=1); normally
        #    they are piped into FFmpeg (acs/caption_stream.py) and use no disk.
        need_out = DS.video_bytes(total, W, H, fps, quality, comp_lvl)
        need_tmp = need_out if long_out else 0
        if len(clips) > single_pass_limit or len(aclips) > 35:
            need_tmp += 4 * DS.video_bytes(total, W, H, fps, "high")
        need_caps = 0
        if plan["caption_mode"] == "pam_crop" and not CS.enabled():
            cplan = _caption_plan(caps, st, total, plan["anim_fps"])
            _by, _bh = _caption_band(st, W, H)
            need_caps = sum(1 for x in cplan if x[2] is not None) * W * _bh * 4
        need_tmp += need_caps
        hint = ("Most of it is temporary caption frames. Fast export draws most caption styles without them."
                if need_caps > need_out and not fast else "")
        if rjob is not None:
            # the resumable copy is written in temp first, then copied to the export file
            try:
                DS.check_space([(out, need_out), (work, need_tmp), (rjob.folder, need_out)], job="export",
                               hint=hint)
            except DS.DiskFullError:
                log.info("Export resume off for this export: not enough room for its temp copy")
                rjob = None
        if rjob is None:
            DS.check_space([(out, need_out), (work, need_tmp)], job="export", hint=hint)

    # 1. Background removal masks
    from . import bgremove as BR
    if BR.missing(clips):
        BR.ensure(clips, lambda f, m="": prog(0.25 * f, m), cancel)

    # 2. Memory-safe clip batching only when needed (single-pass avoids intermediate video files!)
    if len(clips) > single_pass_limit:
        clips = _prebake_clips(clips, W, H, fps, bg, fit, work, cancel, prog=prog,
                               hw=plan["backend"], batch_size=plan["prebake_batch"])

    # 3. Build caption pipeline: libass (0 PNGs!), cropped PAM (~10x faster), or none
    cap_lst, band_y, ass_path = None, 0, None
    cap_mode = plan["caption_mode"]
    if cap_mode == "libass":
        try:
            ass_txt = AG.build_ass(caps, st, W, H, {})
            ass_path = os.path.join(work, "subs.ass")
            with open(ass_path, "w", encoding="utf-8") as fh:
                fh.write(ass_txt)
        except Exception as e:
            log.warning("Fast libass caption generation fell back to cropped PAM: %s", e)
            cap_mode = "pam_crop"
    if cap_mode == "pam_crop":
        if cplan is None:
            cplan = _caption_plan(caps, st, total, plan["anim_fps"])
        cap_lst, band_y = _draw_cropped_pam_captions(cplan, st, W, H, work, prog, cancel, plan["cap_workers"])

    cap_prog_base = 0.30 if cap_mode == "pam_crop" else 0.04

    # 4. Build FFmpeg graph preserving exact compositing order:
    #    5. Main Video -> 4. Below-B-roll Titles/Text -> 3. B-roll -> Above-B-roll Overlays -> 2. Captions -> 1. Effects
    def _is_below_broll(lay):
        if lay.get("below_cap"):
            return True
        vt = lay.get("vtrack")
        return vt is not None and int(vt) <= 0

    below_layers = [l for l in ((overlays or {}).get("layers") or []) if _is_below_broll(l)]
    above_layers = [l for l in ((overlays or {}).get("layers") or []) if not _is_below_broll(l)]
    below_ov = {"layers": below_layers} if below_layers else None
    above_ov = dict(overlays or {}, layers=above_layers) if overlays else None

    # Pre-bake heavy B-roll/overlay timelines (>35 aclips) in chronological segments so FFmpeg never opens 100-250+ files at once
    if len(aclips) > 35:
        bake_base = _max_p[0]
        clips, aclips, below_ov = _prebake_timeline_segments(
            clips, aclips, W, H, fps, bg, fit, work, cancel, prog=prog,
            hw=plan["backend"], below_ov=below_ov, max_aclips_per_seg=35,
            base_frac=bake_base, span_frac=0.22,
        )
        cap_prog_base = _max_p[0]

    base_args, base_fc, n = Q.build_graph(
        clips, aclips, W, H, fps, bg=bg, fast=fast, fit=fit,
        below_overlays=below_ov, work=work,
    )
    vin = "vseq"
    if above_ov and (above_layers or above_ov.get("chapters") or (above_ov.get("progress") or {}).get("on")):
        from .overlays import export_inputs
        oargs, ofc, n = export_inputs(above_ov, W, H, total, work, n, fps, include_extras=True, tag="a_")
        base_args += oargs
        base_fc += ";[vseq]null[vin];" + ofc
        vin = "vout"
    from . import fx as FX
    if fx:
        # The frame-effects pass is most of an effects export's time (the final encode after it is quick), so it
        # gets most of the bar: with only 12% the bar sat near 40% for minutes and "Remaining" was far too short.
        fx_share = fx_progress_share(fx, total, cap_prog_base)

        def _fx_op_prog(f, msg=""):
            prog(cap_prog_base + fx_share * max(0.0, min(1.0, float(f or 0.0))), msg)
        base_args, base_fc, vin, n = FX.apply_export_fx(
            base_args, base_fc, vin, n, fx, W, H, fps, total, work, cancel, prog=_fx_op_prog
        )

    # Stream indices: cap_lst (if present) goes before drawn FX concat list
    if cap_mode == "pam_crop" and cap_lst:
        cap_idx = n
        fx_idx = n + 1
    else:
        cap_idx = None
        fx_idx = n

    # 2. Captions (above B-roll & Titles)
    if cap_mode == "libass" and ass_path:
        fonts_esc = _esc_filter_path(FONTS)
        ass_esc = _esc_filter_path(ass_path)
        base_fc += ";[%s]ass='%s':fontsdir='%s',format=yuv420p[capv]" % (vin, ass_esc, fonts_esc)
        vin = "capv"
    elif cap_mode == "pam_crop" and cap_lst:
        base_fc += ";[%d:v]format=rgba[cap];[%s][cap]overlay=0:%d:eof_action=pass,format=yuv420p[capv]" % (cap_idx, vin, band_y)
        vin = "capv"

    # 1. Effects (highest visual priority — above Captions, B-roll, Titles, Main Video)
    draw_base = _max_p[0]
    def _fx_draw_prog(f, msg=""):
        prog(draw_base + 0.15 * max(0.0, min(1.0, float(f or 0.0))), msg)
    flst = FX.draw_frames(fx, W, H, total, work, cancel, prog=_fx_draw_prog) if fx else None
    ff_base = _max_p[0]
    if flst:
        base_fc += ";[%d:v]format=rgba[fxd];[%s][fxd]overlay=0:0:format=auto:eof_action=pass,format=yuv420p[v]" % (fx_idx, vin)
    else:
        base_fc += ";[%s]format=yuv420p[v]" % vin

    big = W * H > 2560 * 1440
    ab = EP.PRESETS.get(preset_name, {}).get("audio_bitrate") or {"extreme": "96k", "normal": "128k", "low": "160k"}.get(comp_lvl, "192k")
    render_out = os.path.join(work, "out" + (os.path.splitext(out)[1] or ".mp4")) if long_out else out
    flags = M.NOWIN | (0x00004000 if os.name == "nt" else 0)

    mon = EM.ExportMonitor(total, fps, plan["method_label"], render_out, on_update=prog)

    def _run_attempt(attempt):
        backend, codec = attempt
        lbl = f"{'NVIDIA NVENC' if backend == 'nvenc' else ('Intel QSV' if backend == 'qsv' else ('AMD AMF' if backend == 'amf' else 'CPU'))} ({codec})"
        mon.set_method(lbl)
        base, span = ff_base, max(0.05, 0.98 - ff_base)
        if rjob is not None:
            off = rjob.begin("%s %s" % (backend, codec))
            mon.total_duration = max(0.1, float(total) - off)
            if rjob.complete:
                log.info("Export resume: every part was already made, joining them")
                return 0, ""
            if off > 0:
                # FFmpeg reports the time from where it starts: the bar continues from the part already done
                from .export_resume import fmt_time
                done = off / max(0.01, float(total))
                base, span = ff_base + span * done, span * (1.0 - done)
                log.info("Export resume: continuing at %.2f s of %.2f s", off, total)
                prog(base, "Continuing from %s (made before the export stopped)" % fmt_time(off))
        venc = _codec_flags(backend, codec, fast, quality, big, comp_lvl)
        if _lim:
            venc = [str(_lim) if (i > 0 and venc[i - 1] == "-threads") else a for i, a in enumerate(venc)]
        cmd = [tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-progress", "pipe:1",
               "-threads", str(plan["ff_threads"]), "-filter_complex_threads", str(plan["ff_threads"])] + list(base_args)
        stream = None
        if cap_mode == "pam_crop" and isinstance(cap_lst, CS.CaptionPipe):
            # drawn while FFmpeg encodes and piped straight in: no temp frames on the disk
            stream = cap_lst.stream(W, H, fps, total, cancel)
            cmd += stream.input_args()
        elif cap_mode == "pam_crop" and cap_lst:
            cmd += ["-f", "concat", "-safe", "0", "-i", cap_lst]
        if flst:
            cmd += ["-f", "concat", "-safe", "0", "-i", flst]
        cmd += ["-filter_complex", base_fc, "-map", "[v]", "-map", "[aseq]"] + venc + [
            "-r", "%.3f" % fps, "-g", str(max(15, int(round(fps * 2)))), "-c:a", "aac", "-b:a", ab]
        if rjob is not None:
            cmd += rjob.output_args()   # a part file that survives a power cut, joined into the export below
        else:
            cmd += ["-movflags", "+faststart", "-t", "%.3f" % total, render_out]
        cmd = M.safe_ffmpeg_cmd(cmd, work, "graph.txt")
        err_log = os.path.join(work, "ffmpeg_err.log")
        err_fh = open(err_log, "wb")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err_fh, creationflags=flags,
                             stdin=subprocess.PIPE if stream is not None else subprocess.DEVNULL)
        if stream is not None:
            stream.start(p.stdin)
        done_ev = threading.Event()

        def _watch_cancel():
            while not done_ev.is_set() and p.poll() is None:
                if cancel is not None and cancel.is_set():
                    try:
                        p.kill()
                    except Exception:
                        pass
                    break
                done_ev.wait(0.15)

        if cancel is not None:
            threading.Thread(target=_watch_cancel, daemon=True).start()
        try:
            for line in iter(p.stdout.readline, b""):
                if cancel is not None and cancel.is_set():
                    p.kill()
                    raise RuntimeError("Cancelled")
                mon.feed_line(line, base_frac=base, span_frac=span)
            p.wait()
            if cancel is not None and cancel.is_set():
                raise RuntimeError("Cancelled")
        finally:
            done_ev.set()
            if stream is not None:
                if p.poll() is None and cancel is not None and cancel.is_set():
                    p.kill()
                stream.join(5)
            try:
                p.stdout.close()
            except Exception:
                pass
            try:
                err_fh.close()
            except Exception:
                pass
        try:
            err_txt = open(err_log, "r", encoding="utf-8", errors="replace").read()
        except Exception:
            err_txt = ""
        if p.returncode != 0 and DS.is_disk_full(err_txt):
            # every other encoder would hit the same full drive: stop here instead of falling back
            raise OSError(errno.ENOSPC, "No space left on device (FFmpeg): " + err_txt[-300:])
        return p.returncode, err_txt

    def _on_fb(old_att, new_att, reason):
        msg = f"Fallback: {old_att[1]} -> {new_att[1]} ({reason})"
        log.warning(msg)
        mon.set_method(f"{new_att[0].upper()} ({new_att[1]})", note=msg)
        prog(cap_prog_base, msg)

    try:
        FM.run_with_fallback(plan["fallback_chain"], _run_attempt, on_fallback=_on_fb)
        if rjob is not None:
            rjob.encoded()
            prog(0.985, "Putting the video together...")
            rjob.join(render_out)
    except BaseException as e:
        if rjob is not None:
            if (cancel is not None and cancel.is_set()) or DS.is_disk_full(e) or "Cancelled" in str(e):
                rjob.discard()   # the user stopped it, or the drive is full: give the space back
            else:
                rjob.failed()    # keep the parts: exporting again continues from them
        raise

    if long_out:
        dst = "\\\\?\\" + os.path.abspath(out)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(render_out, dst)
    # Strict final file validation (Phase 11): never report success unless output is valid & non-empty
    if not os.path.isfile(out) or os.path.getsize(out) < 1024:
        raise RuntimeError(f"Export validation failed: output file missing or empty ({out})")
    chk = M.probe(out)
    if (chk.get("duration") or 0.0) <= 0.05 or not (chk.get("has_video") or chk.get("has_audio")):
        raise RuntimeError(f"Export validation failed: corrupt output streams or zero duration ({out})")
    shutil.rmtree(work, ignore_errors=True)
    if rjob is not None:
        rjob.discard()
    prog(1.0, "done")
    return out


def _resume_job(clips, aclips, caps, st, out, W, H, fps, bg, encoder, quality, fast, hw, fit, overlays, compress,
                fx, preset_name, codec, total, resume):
    """The power-cut-safe job for this export (acs/export_resume.py), or None for a short export, with the
    setting off, or when another MrCaptions is exporting the same thing right now."""
    try:
        from . import export_resume as ER
        if not ER.wanted(total, resume):
            return None
        from . import __version__
        ER.cleanup()
        key = ER.fingerprint(clips=clips, aclips=aclips, caps=caps, st=st, out=os.path.abspath(out), W=W, H=H,
                             fps=fps, bg=bg, encoder=encoder, quality=quality, fast=fast, hw=hw, fit=fit,
                             overlays=overlays, compress=compress, fx=fx, preset=preset_name, codec=codec,
                             version=__version__)
        job = ER.ResumeJob(key, total, out=out)
        if job.busy_elsewhere():
            return None
        ER.drop_others(out, key)
        return job
    except Exception as e:
        log.warning("Export resume off for this export: %s", e)
        return None
