"""Sound tools: find silences (auto jump cut), filler words, clean a voice, record the screen."""
import os
import re
import subprocess
import time

from . import sequence as Q
from .media import NOWIN, input_queue_args
from .paths import tool

FILLERS = {"um", "umm", "ummm", "uh", "uhh", "uhm", "hmm", "hmmm", "mm", "mmm", "er", "erm", "ah", "ahh", "aa", "aaa",
           "eh", "ehh", "اں", "آں", "ہمم", "ہم", "ام", "اممم", "آ", "اے", "ऊँ", "हम्म", "अं", "आ", "उम्म", "ए"}


def find_silences(clips, min_len=0.45, noise_db=-35, keep=0.12, on_progress=None):
    """Silent stretches of the main track's sound -> timeline ranges to cut (a little breath kept on each side)."""
    out = []
    starts = Q.starts(clips)
    for i, c in enumerate(clips):
        if on_progress:
            on_progress(i / max(1, len(clips)))
        if not c["info"].get("has_audio") or c.get("detached") or c["vol"] == 0:
            continue
        cmd = [tool("ffmpeg"), "-nostdin", "-v", "info", "-ss", "%.3f" % c["in"], "-t", "%.3f" % (c["out"] - c["in"]),
               "-i", c["src"], "-vn", "-af", "silencedetect=noise=%ddB:d=%.2f" % (noise_db, min_len), "-f", "null", "-"]
        r = subprocess.run(cmd, capture_output=True, creationflags=NOWIN)
        err = r.stderr.decode("utf-8", "replace")
        ss = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", err)]
        es = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
        src_len = c["out"] - c["in"]
        for k, s in enumerate(ss):
            e = es[k] if k < len(es) else src_len
            s, e = max(0.0, s) + keep, e - keep
            if e - s >= 0.1:
                out.append((starts[i] + s / Q.speed(c), starts[i] + e / Q.speed(c)))
    return out


def norm_word(t):
    return re.sub(r"[\s.,!?،۔…\-]+", "", t.lower())


def find_fillers(caps):
    """'umm', 'aaa', 'hmm'... in the captions' words -> timeline ranges to cut."""
    out = []
    for c in caps:
        for w in c.get("words", []):
            if norm_word(w["t"]) in FILLERS:
                out.append((w["s"], w["e"]))
    return out


def drop_filler_words(caps):
    out = []
    for c in caps:
        ws = [w for w in c.get("words", []) if norm_word(w["t"]) not in FILLERS]
        if ws:
            out.append(dict(c, words=ws, s=min(c["s"], ws[0]["s"]), e=c["e"]))
    return out


CLEAN = ("highpass=f=80,lowpass=f=12000,afftdn=nr=14:nf=-30:tn=1,"
         "agate=threshold=0.012:ratio=2:attack=5:release=200,"
         "acompressor=threshold=0.09:ratio=3:attack=10:release=250:makeup=2,loudnorm=I=-16:TP=-1.5:LRA=9")


def clean_voice(src, out, start=0.0, length=None):
    """Remove fan / AC hiss, rumble and room noise, then even the loudness. Writes a new wav."""
    cmd = [tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-ss", "%.3f" % start]
    if length:
        cmd += ["-t", "%.3f" % length]
    cmd += ["-i", src, "-vn", "-af", CLEAN, "-ar", "48000", "-ac", "2", out]
    r = subprocess.run(cmd, capture_output=True, creationflags=NOWIN)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[-500:])
    return out


# ---------------------------------------------------------------- screen recorder
def mic_devices():
    r = subprocess.run([tool("ffmpeg"), "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                       capture_output=True, creationflags=NOWIN)
    err = r.stderr.decode("utf-8", "replace")
    return re.findall(r'"([^"]+)" \(audio\)', err)


class Recorder:
    """Records the whole screen (and a microphone) with FFmpeg until stop()."""

    def __init__(self, out, mic=None, fps=30, nvenc=False, hw=None):
        self.out = out
        q = input_queue_args(1024)  # [] on FFmpeg 9, which refuses it on an input
        cmd = [tool("ffmpeg"), "-hide_banner", "-y", "-v", "error"] + q + [
               "-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", "1", "-i", "desktop"]
        if mic:
            cmd += q + ["-f", "dshow", "-i", "audio=" + mic]
        hw = hw or ("nvenc" if nvenc else None)
        if hw == "nvenc":
            cmd += ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "21"]
        elif hw == "qsv":
            cmd += ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "22"]
        elif hw == "amf":
            cmd += ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "21", "-qp_p", "21"]
        else:
            cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20"]
        cmd += ["-pix_fmt", "yuv420p", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
        if mic:
            cmd += ["-c:a", "aac", "-b:a", "160k"]
        cmd += [out]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NOWIN)
        self.t0 = time.time()

    def elapsed(self):
        return time.time() - self.t0

    def running(self):
        return self.p.poll() is None

    def stop(self):
        try:
            self.p.stdin.write(b"q")
            self.p.stdin.flush()
            self.p.wait(timeout=15)
        except Exception:
            self.p.kill()
        err = self.p.stderr.read().decode("utf-8", "replace") if self.p.stderr else ""
        if not os.path.isfile(self.out) or os.path.getsize(self.out) < 1000:
            raise RuntimeError(err[-500:] or "Recording failed")
        return self.out
