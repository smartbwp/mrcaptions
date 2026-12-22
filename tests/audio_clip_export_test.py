"""Audio-only export and exporting single timeline items (1.4.6).
Part A, no window: the mix, the file types, the picked-items timeline, cancel.
Part B, the app (offscreen): the Export window's Audio Only card, and Export this clip / Export selected.

    python tests/audio_clip_export_test.py          (QT_QPA_PLATFORM=offscreen works)
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import wave

os.environ.setdefault("MRC_NO_TELEMETRY", "1")
try:  # Windows' console code page can't print the window's emoji labels
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np  # noqa: E402

from acs import item_export as IE  # noqa: E402
from acs import media  # noqa: E402
from acs import sequence as Q  # noqa: E402
from acs.paths import tool  # noqa: E402

FF = tool("ffmpeg")
FP = tool("ffprobe")
WORK = tempfile.mkdtemp(prefix="mrc_audio_clip_")
NOWIN = 0x08000000 if os.name == "nt" else 0
ok = True


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + (("  " + str(info)) if info != "" else ""), flush=True)
    ok = ok and bool(cond)


def run(cmd):
    subprocess.run(cmd, check=True, creationflags=NOWIN)


VID = os.path.join(WORK, "talk.mp4")      # 10 s picture + 440 Hz
SND = os.path.join(WORK, "knock.wav")     # 6 s of 1500 Hz
PIC = os.path.join(WORK, "photo.png")
run([FF, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=10:r=25", "-f", "lavfi",
     "-i", "sine=f=440:d=10:sample_rate=48000", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
     "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", VID])
run([FF, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=1500:d=6:sample_rate=48000", "-ac", "2", SND])
run([FF, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:d=1", "-frames:v", "1", PIC])


def probe(p):
    r = subprocess.run([FP, "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,channels,"
                        "sample_rate,width,height", "-of", "json", p], capture_output=True, text=True, creationflags=NOWIN)
    return json.loads(r.stdout or "{}")


def pcm(p):
    """Decoded sound as mono float samples at 48 kHz."""
    r = subprocess.run([FF, "-nostdin", "-v", "error", "-i", p, "-ac", "1", "-ar", "48000", "-f", "f32le", "-"],
                       capture_output=True, creationflags=NOWIN)
    return np.frombuffer(r.stdout, dtype=np.float32)


def tone(x, a, b, f):
    """How strong frequency f is between a and b seconds (0..1-ish)."""
    s = x[int(a * 48000):int(b * 48000)]
    if len(s) < 4800:
        return 0.0
    win = np.hanning(len(s))
    sp = np.abs(np.fft.rfft(s * win)) / (len(s) / 4.0)
    fr = np.fft.rfftfreq(len(s), 1 / 48000.0)
    band = (fr > f - 15) & (fr < f + 15)
    return float(sp[band].max())


info_v = media.probe(VID)
info_s = media.probe(SND)
info_p = media.probe(PIC)
main = Q.make_clip(VID, info_v)
main["in"], main["out"] = 2.0, 8.0                      # 6 s on the timeline
knock = Q.make_aclip(SND, info_s, start=3.0)
knock["out"] = 4.0                                      # 3..7 s, 4 s long
knock["vol"] = 0.5
photo = Q.make_aclip(PIC, info_p, start=1.0, vt=1)      # a picture on video track 1
clips, aclips = [main], [knock, photo]

# ---------------------------------------------------------------- A1: the whole edit's sound
for fmt in ("mp3", "wav", "m4a"):
    out = os.path.join(WORK, "edit." + fmt)
    seen = []
    IE.audio_only(clips, aclips, out, FF, on_progress=lambda f, m="": seen.append(f), nowin=NOWIN)
    pr = probe(out)
    st = [s for s in pr.get("streams", []) if s.get("codec_type") == "audio"]
    vs = [s for s in pr.get("streams", []) if s.get("codec_type") == "video"]
    dur = float((pr.get("format") or {}).get("duration") or 0)
    want = {"mp3": "mp3", "wav": "pcm_s16le", "m4a": "aac"}[fmt]
    check("%s: audio only, no picture" % fmt.upper(), len(st) == 1 and not vs, pr.get("streams"))
    check("%s: right codec, stereo, 48 kHz" % fmt.upper(),
          st and st[0].get("codec_name") == want and st[0].get("channels") == 2 and str(st[0].get("sample_rate")) == "48000",
          st[0] if st else "")
    check("%s: as long as the edit (6 s)" % fmt.upper(), abs(dur - 6.0) < 0.15, "%.2f s" % dur)
    check("%s: progress reached the end" % fmt.upper(), seen and seen[-1] == 1.0, seen[-3:])
    check("%s: no half-written file left" % fmt.upper(), not any(n.endswith((".part.mp3", ".part.wav", ".part.m4a"))
                                                                 for n in os.listdir(WORK)))
x = pcm(os.path.join(WORK, "edit.wav"))
check("mix: the video's sound plays all the way", tone(x, 0.5, 2.5, 440) > 0.05 and tone(x, 4, 6, 440) > 0.05,
      "%.3f %.3f" % (tone(x, 0.5, 2.5, 440), tone(x, 4, 6, 440)))
check("mix: the sound effect plays at its own place (3-7 s, cut at the end)",
      tone(x, 3.3, 5.8, 1500) > 0.03 and tone(x, 0.3, 2.7, 1500) < 0.01,
      "%.3f in, %.3f before" % (tone(x, 3.3, 5.8, 1500), tone(x, 0.3, 2.7, 1500)))
knock_full = dict(knock, vol=1.0)
IE.audio_only(clips, [knock_full], os.path.join(WORK, "loud.wav"), FF, nowin=NOWIN)
y = pcm(os.path.join(WORK, "loud.wav"))
ratio = tone(y, 3.3, 5.8, 1500) / max(1e-6, tone(x, 3.3, 5.8, 1500))
check("mix: the clip's own volume is used (50% is half as loud)", 1.6 < ratio < 2.5, "%.2fx" % ratio)

# a timeline that is only sounds (no main clip) still exports
IE.audio_only([], [knock], os.path.join(WORK, "only_sound.mp3"), FF, nowin=NOWIN)
d2 = float(probe(os.path.join(WORK, "only_sound.mp3"))["format"]["duration"])
check("sounds-only timeline exports (7 s: up to the sound's end)", abs(d2 - 7.0) < 0.2, "%.2f s" % d2)

# cancel: stops FFmpeg and leaves nothing behind
cancel = threading.Event()
cancel.set()
try:
    IE.audio_only(clips, aclips, os.path.join(WORK, "cancelled.wav"), FF, cancel=cancel, nowin=NOWIN)
    check("cancel stops the audio export", False)
except RuntimeError as e:
    check("cancel stops the audio export", "Cancel" in str(e), e)
check("cancel leaves no file", not any(n.startswith("cancelled") for n in os.listdir(WORK)))
check("file type follows the choice", IE.with_audio_ext("C:/a/b.mp4", "wav").endswith("b.wav")
      and IE.with_audio_ext("x.mp3", "bad").endswith("x.mp3"))
check("has_sound: a picture alone has none", not IE.has_sound([], [photo]) and IE.has_sound([main], []))

# ---------------------------------------------------------------- A2: picked items only
c2, a2, s0, e0 = IE.selection_timeline(clips, aclips, [("a", knock)])
check("pick a sound: only that sound, from 0", not c2 and len(a2) == 1 and abs(a2[0]["start"]) < 1e-6
      and abs(Q.dur(a2[0]) - 4.0) < 1e-3, (c2, [(a["start"], Q.dur(a)) for a in a2]))
check("pick a sound: exports as audio", IE.plan_item_export([("a", knock)]) == "audio")
IE.audio_only(c2, a2, os.path.join(WORK, "knock_only.wav"), FF, nowin=NOWIN)
z = pcm(os.path.join(WORK, "knock_only.wav"))
check("sound alone: its tone, nothing of the video's sound",
      tone(z, 0.3, 3.7, 1500) > 0.02 and tone(z, 0.3, 3.7, 440) < 0.005,
      "%.3f / %.4f" % (tone(z, 0.3, 3.7, 1500), tone(z, 0.3, 3.7, 440)))
check("pick a picture: exports as a picture", IE.plan_item_export([("a", photo)]) == "image")
IE.export_image(photo, os.path.join(WORK, "photo_copy.png"))
IE.export_image(photo, os.path.join(WORK, "photo_copy.jpg"))
check("picture: same type is the same file",
      open(os.path.join(WORK, "photo_copy.png"), "rb").read() == open(PIC, "rb").read())
check("picture: another type is converted", os.path.getsize(os.path.join(WORK, "photo_copy.jpg")) > 500
      and open(os.path.join(WORK, "photo_copy.jpg"), "rb").read(2) == b"\xff\xd8")
check("pick a video clip: exports as video", IE.plan_item_export([("v", main)]) == "video")
c3, a3, s3, e3 = IE.selection_timeline(clips, aclips, [("v", main), ("a", knock)])
check("pick video + sound: both, the sound still at 3 s", len(c3) == 1 and len(a3) == 1 and abs(a3[0]["start"] - 3.0) < 1e-6
      and abs(e3 - s3 - 7.0) < 1e-3, (s3, e3))
check("pick video + sound: exports as video", IE.plan_item_export([("v", main), ("a", knock)]) == "video")
check("video size follows the clip", IE.item_size("v", main) == (640, 360), IE.item_size("v", main))
lay = dict(Q.make_aclip(VID, info_v, start=2.0, vt=1), tf={"x": 0.3, "y": 0.2, "s": 0.5}, out=3.0)
m2 = IE.as_main_clip(lay)
check("a video-track clip exports full frame (no on-screen place)", "tf" not in m2 and "vt" not in m2
      and "start" not in m2 and m2["out"] == 3.0)
check("nothing picked: nothing to export", IE.plan_item_export([("c", {})]) is None
      and IE.selection_timeline(clips, aclips, [])[:2] == ([], []))

print("PART A " + ("OK" if ok else "FAILED"), flush=True)
if os.environ.get("MRC_PART_A_ONLY"):
    print("ALL OK" if ok else "SOME FAILED")
    sys.exit(0 if ok else 1)

# ---------------------------------------------------------------- B: in the app
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402

import acs.main as M  # noqa: E402
import acs.ui as U  # noqa: E402

U.save_settings = lambda *_a, **_k: None  # never touch the user's real settings
answers = []
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (answers.pop(0), "") if answers else ("", ""))


def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    st = {}

    def s1():
        w._show_editor()
        w.load_media(VID)
        QTimer.singleShot(2000, guarded(s2))

    def s2():
        w.aclips.append(Q.make_aclip(SND, info_s, start=1.0))
        w.aclips[-1]["out"] = 3.0
        w._seq_changed(keep_player=True)
        from acs.ui import ExportDialog
        d = ExportDialog(w)
        st["d"] = d
        d.folder.setText(WORK)
        d.name.setText("whole_sound")
        d.c_audio.setChecked(False)
        d.c_video.setChecked(True)
        d.c_audio.setChecked(True)
        check("Audio only turns video off", not d.c_video.isChecked() and not d.c_video.isEnabled())
        check("Audio only: the file name ends in .mp3", d.out.text().endswith("whole_sound.mp3"), d.out.text())
        d.a_fmt.setCurrentIndex(d.a_fmt.findData("wav"))
        check("WAV picked: the file name ends in .wav", d.out.text().endswith("whole_sound.wav"), d.out.text())
        check("size line speaks of the audio file", "Audio file" in d.info.text(), d.info.text())
        d.c_audio.setChecked(False)
        check("untick: video comes back", d.c_video.isChecked() and d.c_video.isEnabled() and d.out.text().endswith(".mp4"))
        d.c_video.setChecked(False)
        d.c_files.setChecked(False)
        d.start()
        check("nothing ticked: says there is nothing to export", "Nothing to export" in d.msg.text() and not d.running,
              d.msg.text())
        d.c_audio.setChecked(True)
        d.show()
        d.start()
        check("audio export starts", d.running)
        QTimer.singleShot(500, guarded(s3))

    def s3():
        d = st["d"]
        if d.running:
            QTimer.singleShot(400, guarded(s3))
            return
        p = os.path.join(WORK, "whole_sound.wav")
        pr = probe(p) if os.path.isfile(p) else {}
        dur = float((pr.get("format") or {}).get("duration") or 0)
        check("Export window: the WAV is written, as long as the edit", os.path.isfile(p) and abs(dur - w.duration()) < 0.2,
              "%.2f s vs %.2f s, %s" % (dur, w.duration(), d.msg.text()[:100]))
        v = pcm(p) if os.path.isfile(p) else np.zeros(1, np.float32)
        check("Export window: the WAV has the video's sound and the added sound",
              tone(v, 3.2, 5.8, 440) > 0.05 and tone(v, 1.2, 3.8, 1500) > 0.02)
        d.close()
        # Export this clip: the sound clip only
        ai = len(w.aclips) - 1
        answers.append(os.path.join(WORK, "picked_sound.mp3"))
        w.export_clip("a", ai)
        st["t"] = 0
        QTimer.singleShot(500, guarded(s4))

    def s4():
        p = os.path.join(WORK, "picked_sound.mp3")
        if getattr(w, "_item_export_cancel", None) is not None and st["t"] < 60:
            st["t"] += 1
            QTimer.singleShot(500, guarded(s4))
            return
        pr = probe(p) if os.path.isfile(p) else {}
        dur = float((pr.get("format") or {}).get("duration") or 0)
        check("Export this clip (sound): an MP3 of just that clip", os.path.isfile(p) and abs(dur - 3.0) < 0.15,
              "%.2f s, status: %s" % (dur, w.status.text()[:120]))
        v = pcm(p) if os.path.isfile(p) else np.zeros(1, np.float32)
        check("Export this clip (sound): none of the video's sound", tone(v, 0.3, 2.7, 440) < 0.01,
              "%.4f" % tone(v, 0.3, 2.7, 440))
        # Export selected: the main clip and the sound
        w.tl.msel = {("v", id(w.clips[0])), ("a", id(w.aclips[-1]))}
        answers.append(os.path.join(WORK, "picked_both.mp4"))
        w.export_selected()
        st["t"] = 0
        QTimer.singleShot(800, guarded(s5))

    def s5():
        p = os.path.join(WORK, "picked_both.mp4")
        if getattr(w, "_item_export_cancel", None) is not None and st["t"] < 120:
            st["t"] += 1
            QTimer.singleShot(500, guarded(s5))
            return
        pr = probe(p) if os.path.isfile(p) else {}
        kinds = sorted(s.get("codec_type") for s in pr.get("streams", []))
        dur = float((pr.get("format") or {}).get("duration") or 0)
        check("Export selected: one MP4 with picture and sound", kinds == ["audio", "video"], (kinds, w.status.text()[:120]))
        check("Export selected: as long as the picked clips cover", abs(dur - w.duration()) < 0.3,
              "%.2f vs %.2f" % (dur, w.duration()))
        acts = []
        from PySide6.QtWidgets import QMenu

        class RecMenu(QMenu):  # records what the menu offers instead of opening it
            def exec(self, *a, **k):
                acts.extend(x.text() for x in self.actions())
                return None

        orig_menu = U.QMenu
        U.QMenu = RecMenu
        try:
            w._tl_menu("m", -1, 0.0, w.mapToGlobal(w.rect().center()))
            w._tl_menu("a", len(w.aclips) - 1, 0.0, w.mapToGlobal(w.rect().center()))
        finally:
            U.QMenu = orig_menu
        check("right-click menus offer Export selected and Export this clip",
              any("Export selected" in t for t in acts) and any("Export this clip" in t for t in acts),
              [t for t in acts if "xport" in t])
        finish()

    def finish():
        print("ALL OK" if ok else "SOME FAILED", flush=True)
        app.exit(0 if ok else 1)

    def guarded(fn):
        def runner():
            global ok
            try:
                fn()
            except Exception:
                import traceback
                traceback.print_exc()
                print("FAIL step %s raised" % fn.__name__, flush=True)
                ok = False
                finish()
        return runner

    def watchdog():
        m = QApplication.activeModalWidget()
        if m is not None and m is not st.get("d"):
            print("modal closed by the test: %s" % type(m).__name__, flush=True)
            m.reject() if hasattr(m, "reject") else m.close()

    wd = QTimer(app)
    wd.timeout.connect(watchdog)
    wd.start(500)
    QTimer.singleShot(180000, lambda: (print("FAIL timed out", flush=True), finish()))
    QTimer.singleShot(400, guarded(s1))
    return orig()


orig = QApplication.exec
QApplication.exec = staticmethod(fake)
M.main()
