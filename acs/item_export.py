"""Export only the sound, or only some timeline items (1.4.6).

audio_only(): the whole edit's sound (main clips, sounds, voice-over, voice effects, volumes) as MP3 / WAV / M4A.
selection_timeline(): a timeline that holds only the picked clips, at their own times, cut to the span they cover.
plan_item_export(): what one picked item, or a selection, becomes: an audio file, an image file or a video.
No Qt here, so it can be tested on its own."""
from __future__ import annotations

import copy
import os
import shutil
import subprocess
import threading

from . import sequence as Q

AUDIO_EXTS = (".mp3", ".wav", ".m4a")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")


def audio_codec_args(path):
    """FFmpeg audio settings for the file type the user picked."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".wav":
        return ["-c:a", "pcm_s16le"]
    if ext == ".m4a":
        return ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    return ["-c:a", "libmp3lame", "-b:a", "192k"]


def with_audio_ext(path, fmt):
    """path with the extension of fmt ("mp3" / "wav" / "m4a"), whatever extension it had."""
    fmt = (fmt or "mp3").lower().lstrip(".")
    if fmt not in ("mp3", "wav", "m4a"):
        fmt = "mp3"
    return os.path.splitext(path)[0] + "." + fmt


def _sound_only(clips, aclips):
    """The same timeline with every picture switched off, so FFmpeg reads only the sound."""
    base = clips or [Q.make_blank(max(0.1, Q.total(clips, aclips)))]
    c2 = [dict(c, info=dict(c["info"], has_video=False), trans=None) for c in base]
    a2 = [dict(a, info=dict(a["info"], has_video=False)) for a in aclips
          if a["info"].get("has_audio") and not a["info"].get("image")]
    return c2, a2


def has_sound(clips, aclips):
    return any(c["info"].get("has_audio") and not c.get("off") and float(c.get("vol", 1.0)) > 0 for c in clips
               if not Q.is_blank(c)) or any(
        a["info"].get("has_audio") and not a.get("off") and float(a.get("vol", 1.0)) > 0 for a in aclips)


def audio_only(clips, aclips, out, ffmpeg, on_progress=None, cancel=None, nowin=0, length=None):
    """Write the timeline's sound, as the video export mixes it (48 kHz stereo), to out (.mp3 / .wav / .m4a)."""
    from .media import safe_ffmpeg_cmd
    total = float(length if length else Q.total(clips, aclips))
    if total <= 0.01:
        raise RuntimeError("The timeline has nothing to export.")
    c2, a2 = _sound_only(clips, aclips)
    args, fc, _ = Q.build_graph(c2, a2, 16, 16, 1)
    fc = fc.replace("[vseq]", "[vnull]") + ";[vnull]nullsink"
    work = os.path.dirname(os.path.abspath(out)) or "."
    part = out + ".part" + os.path.splitext(out)[1]
    cmd = [ffmpeg, "-nostdin", "-y", "-v", "error", "-progress", "pipe:1"] + args + [
        "-filter_complex", fc, "-map", "[aseq]", "-ac", "2", "-ar", "48000", "-t", "%.3f" % total
    ] + audio_codec_args(out) + [part]
    import tempfile
    cmd = safe_ffmpeg_cmd(cmd, tempfile.gettempdir(), "audio_export_graph.txt")
    err_path = os.path.join(tempfile.gettempdir(), "mrc_audio_export_err.log")
    with open(err_path, "wb") as err:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, stdin=subprocess.DEVNULL, creationflags=nowin)
        stop = threading.Event()

        def watch():
            while not stop.wait(0.15):
                if cancel is not None and cancel.is_set() and p.poll() is None:
                    try:
                        p.kill()
                    except Exception:
                        pass
                    return

        threading.Thread(target=watch, daemon=True).start()
        try:
            for raw in p.stdout:
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("out_time_us=") and on_progress:
                    try:
                        us = float(line.split("=", 1)[1])
                        on_progress(max(0.0, min(0.99, us / 1e6 / total)), "Audio")
                    except ValueError:
                        pass
            p.wait()
        finally:
            stop.set()
    if cancel is not None and cancel.is_set():
        _rm(part)
        raise RuntimeError("Cancelled")
    if p.returncode != 0 or not os.path.isfile(part) or os.path.getsize(part) < 64:
        try:
            msg = open(err_path, "r", encoding="utf-8", errors="replace").read()[-500:]
        except Exception:
            msg = ""
        _rm(part)
        raise RuntimeError("Audio export failed. " + (msg or "FFmpeg stopped (code %s)." % p.returncode))
    os.replace(part, out)
    if on_progress:
        on_progress(1.0, "Audio")
    return out


def _rm(p):
    try:
        os.remove(p)
    except OSError:
        pass


def _is_image(o):
    return bool(o["info"].get("image"))


def _shows_picture(kind, o):
    return bool(o["info"].get("has_video") or o["info"].get("image")) and not (kind == "a" and not o.get("vt") and not _is_image(o))


def selection_timeline(clips, aclips, picked):
    """picked: [(kind, obj)] with kind "v" (main track) or "a" (sound / video-track clip), objects from clips / aclips.
    Returns (clips, aclips, start, end): the other clips left out (main-track ones become empty gaps, so the
    picked ones keep their times), cut to start..end and moved so start is 0."""
    want = {id(o) for k, o in picked if k in ("v", "a")}
    if not want:
        return [], [], 0.0, 0.0
    sts = Q.starts(clips)
    keep_c, spans = [], []
    for c, s in zip(clips, sts):
        if id(c) in want and not Q.is_blank(c):
            keep_c.append(copy.deepcopy(c))
            spans.append((s, s + Q.dur(c)))
        else:
            keep_c.append(Q.make_blank(Q.dur(c)))
    keep_a = []
    for a in aclips:
        if id(a) in want:
            keep_a.append(copy.deepcopy(a))
            spans.append((float(a["start"]), float(a["start"]) + Q.dur(a)))
    if not spans:
        return [], [], 0.0, 0.0
    a0, b0 = min(s for s, _ in spans), max(e for _, e in spans)
    nc, na, _caps = Q.slice_edit(keep_c, keep_a, [], a0, b0)[:3]
    # a main track of only gaps would make a black picture under the sounds: leave it out
    if not any(not Q.is_blank(c) for c in nc):
        nc = []
    if nc:
        nc[0].pop("trans", None)  # nothing comes before it now to blend from
    return nc, na, a0, b0


def plan_item_export(picked):
    """What the picked items export as: "audio" (no picture in any of them), "image" (one still picture),
    or "video". picked: [(kind, obj)]."""
    items = [(k, o) for k, o in picked if k in ("v", "a") and not Q.is_blank(o)]
    if not items:
        return None
    if len(items) == 1 and _is_image(items[0][1]):
        return "image"
    if not any(_shows_picture(k, o) for k, o in items):
        return "audio"
    return "video"


def item_size(kind, o, fallback=(1920, 1080)):
    """Frame size for one exported video clip: its own picture after crop / turn (even numbers)."""
    inf = o.get("info") or {}
    w, h = int(inf.get("width") or 0), int(inf.get("height") or 0)
    if w <= 0 or h <= 0:
        return fallback
    w, h = Q.tf_size(o, w, h)
    return Q._even(w), Q._even(h)


def as_main_clip(a):
    """A video-track clip as a main-track clip (same part of its file, speed, volume, look), for exporting it alone."""
    c = copy.deepcopy(a)
    for k in ("start", "vt", "tf", "anim", "kf", "fit"):  # where it sat on screen over the main track
        c.pop(k, None)
    return c


def export_image(o, out, ffmpeg=None, nowin=0):
    """A still picture item: the original file when the type stays, otherwise converted to the new type."""
    src = o["src"]
    se, oe = os.path.splitext(src)[1].lower(), os.path.splitext(out)[1].lower()
    if se == oe or (se in (".jpg", ".jpeg") and oe in (".jpg", ".jpeg")):
        shutil.copyfile(src, out)
        return out
    if ffmpeg is None:
        from .paths import tool
        ffmpeg = tool("ffmpeg")
    q = ["-q:v", "2"] if oe in (".jpg", ".jpeg") else []
    r = subprocess.run([ffmpeg, "-nostdin", "-y", "-v", "error", "-i", src, "-frames:v", "1"] + q + [out],
                       capture_output=True, creationflags=nowin)
    if r.returncode != 0 or not os.path.isfile(out):
        raise RuntimeError("Could not save the picture as %s. %s" % (
            oe.lstrip(".").upper(), r.stderr.decode("utf-8", "replace")[-200:]))
    return out
