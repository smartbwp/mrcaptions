"""Export the edit: FFmpeg joins the clips of the main track (trimmed, scaled / letterboxed to one size, each with
its volume), mixes the extra audio track, and overlays the captions. Qt draws every caption state to a transparent
PNG (same renderer as the preview, several threads at once); NVENC on NVIDIA, x264 on any CPU.
Resolution: original or 720p / 1080p / 1440p / 4K (short side). Fast mode: quicker encoder preset, 15 fps caption
animation, GPU decoding when possible."""
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter

from . import media as M, sequence as Q
from .media import NOWIN, gpu_encoder, has_encoder, hw_venc
from .paths import TEMP, tool
from .render import anim_windows, draw_caption, sub_times


def _caption_plan(caps, st, total, anim_fps):
    caps = sorted([c for c in caps if c["words"] and c["e"] > c["s"]], key=lambda c: c["s"])
    plan = []  # (start, end, cap or None, render_time)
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
            plan.append((tcur, s, None, 0))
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
        plan.append((tcur, total, None, 0))
    return plan


def _draw_pictures(plan, st, W, H, work, prog, cancel, threads):
    blank = os.path.join(work, "blank.png")
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    img.save(blank, "PNG", 85)
    files = [blank if c is None else os.path.join(work, "f%06d.png" % i) for i, (a, b, c, rt) in enumerate(plan)]
    todo = [i for i, (a, b, c, rt) in enumerate(plan) if c is not None]
    done = [0]

    def draw(i):
        if cancel is not None and cancel.is_set():
            return
        a, b, c, rt = plan[i]
        im = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        im.fill(Qt.transparent)
        p = QPainter(im)
        draw_caption(p, st, c, rt, W, H)
        p.end()
        im.save(files[i], "PNG", 85)
        done[0] += 1
        if done[0] % 10 == 0:
            prog(0.35 * done[0] / max(1, len(todo)), "captions %d/%d" % (done[0], len(todo)))

    with ThreadPoolExecutor(max_workers=threads) as ex:
        list(ex.map(draw, todo))
    if cancel is not None and cancel.is_set():
        raise RuntimeError("Cancelled")
    lines = ["file '%s'\nduration %.6f\n" % (f.replace("\\", "/"), b - a) for f, (a, b, c, rt) in zip(files, plan)]
    if not lines:
        lines.append("file '%s'\nduration 0.1\n" % blank.replace("\\", "/"))
    lines.append("file '%s'\n" % lines[-1].split("'")[1])
    lst = os.path.join(work, "list.txt")
    with open(lst, "w", encoding="utf-8") as fh:
        fh.write("ffconcat version 1.0\n" + "".join(lines))
    return lst


def _prebake_clips(clips, W, H, fps, bg, fit, work, cancel, prog=None, hw=None):
    """Pre-render large main-track clip lists in batches of 50 with progress + GPU support."""
    out_clips = []
    batches = [clips[i:i + 50] for i in range(0, len(clips), 50)]
    nb = len(batches)
    flags = NOWIN | (0x00004000 if os.name == "nt" else 0)
    for bi, chunk in enumerate(batches):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("Cancelled")
        part = os.path.join(work, "part_%03d.mp4" % bi)
        cdur = max(0.1, sum(Q.dur(c) for c in chunk))
        args, fc, _ = Q.build_graph(chunk, [], W, H, fps, bg=bg, fast=True, fit=fit)
        for use_hw in ([hw, None] if hw else [None]):
            venc = hw_venc(use_hw, fast=True, quality="high") if use_hw else [
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14", "-pix_fmt", "yuv420p"]
            cmd = [tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-progress", "pipe:1"] + args + [
                "-filter_complex", fc, "-map", "[vseq]", "-map", "[aseq]"] + venc + [
                "-r", "%.3f" % fps, "-c:a", "aac", "-b:a", "192k", part]
            cmd = M.safe_ffmpeg_cmd(cmd, work, "part_graph_%03d.txt" % bi)
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
            for line in iter(p.stdout.readline, b""):
                if cancel is not None and cancel.is_set():
                    p.kill()
                    raise RuntimeError("Cancelled")
                m = re.match(rb"out_time_us=(\d+)", line)
                if m and prog:
                    frac = min(1.0, int(m.group(1)) / 1e6 / cdur)
                    prog(0.15 * (bi + frac) / nb, "part %d/%d" % (bi + 1, nb))
            p.wait()
            if p.returncode == 0:
                break
            if use_hw is None:
                err = p.stderr.read().decode("utf-8", "replace")
                raise RuntimeError(err[-600:] or "FFmpeg prebake failed")
        out_clips.append(Q.make_clip(part, M.probe(part)))
    return out_clips


def export_edit(clips, aclips, caps, st, out, W, H, fps=30.0, bg="#000000", encoder="auto", quality="high",
                fast=False, on_progress=None, cancel=None, _hw=True, fit="fit", overlays=None, compress=False, fx=None,
                preset_name="Custom", codec="auto", check_space=True, resume=None):
    from .adaptive_export_manager import adaptive_export_edit
    return adaptive_export_edit(
        clips, aclips, caps, st, out, W, H, fps=fps, bg=bg, encoder=encoder,
        quality=quality, fast=fast, on_progress=on_progress, cancel=cancel,
        _hw=_hw, fit=fit, overlays=overlays, compress=compress, fx=fx, preset_name=preset_name, codec=codec,
        check_space=check_space, resume=resume,
    )


def small_venc(hw, fast=False, level="normal"):
    """Compress: H.265 (HEVC) in 3 presets: extreme (smallest without quality loss), normal (~3x smaller), low (light).
    hvc1 = the tag Apple / QuickTime / Windows players need for H.265 in an MP4; YouTube takes it as it is."""
    lvl = level if level in ("extreme", "normal", "low") else "normal"
    if hw == "nvenc":
        cq = {"extreme": "28", "normal": "26", "low": "21"}[lvl]
        preset = ("p2" if lvl == "extreme" else "p1") if fast else ("p6" if lvl == "extreme" else ("p5" if lvl == "normal" else "p4"))
        v = ["-c:v", "hevc_nvenc", "-preset", preset, "-rc", "vbr", "-cq", cq, "-b:v", "0"]
        if lvl == "extreme" and not fast:
            v += ["-spatial-aq", "1", "-temporal-aq", "1"]
        elif lvl == "normal" and not fast:
            v += ["-spatial-aq", "1"]
    elif hw == "qsv":
        gq = {"extreme": "28", "normal": "26", "low": "21"}[lvl]
        preset = "veryfast" if fast else ("slower" if lvl == "extreme" else ("medium" if lvl == "normal" else "fast"))
        v = ["-c:v", "hevc_qsv", "-preset", preset, "-global_quality", gq]
    elif hw == "amf":
        qp = {"extreme": ("26", "28", "29"), "normal": ("24", "26", "26"), "low": ("20", "21", "22")}[lvl]
        qual = "speed" if fast else ("quality" if lvl != "low" else "balanced")
        v = ["-c:v", "hevc_amf", "-quality", qual, "-rc", "cqp",
             "-qp_i", qp[0], "-qp_p", qp[1], "-qp_b", qp[2]]
    else:
        # On CPU / old PCs, H.264 High Profile is 5-8x faster than libx265 and YouTube's native recommended codec
        crf = {"extreme": "25", "normal": "23", "low": "20"}[lvl]
        preset = "superfast" if fast else ("veryfast" if lvl != "low" else "faster")
        return ["-c:v", "libx264", "-profile:v", "high", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p"]
    return v + ["-tag:v", "hvc1", "-pix_fmt", "yuv420p"]


def export_video(src, caps, st, info, out, canvas=(1920, 1080), bg="#000000", encoder="auto", quality="high",
                 on_progress=None, cancel=None, anim_fps=30.0):
    """One whole file (the --selftest path and old callers)."""
    clips = [Q.make_clip(src, info)]
    W, H = (info["width"], info["height"]) if info["has_video"] else canvas
    return export_edit(clips, [], caps, st, out, W, H, info.get("fps") or 30, bg, encoder, quality, False,
                       on_progress, cancel)
