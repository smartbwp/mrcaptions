"""Hears what the player plays (Linux with PulseAudio, a null sink as the default output):
1. a video with its sound + a music clip on the audio track at the same time: both are heard;
2. the voice changer on the video's sound: the changed voice is heard in the player (not only in the export),
   together with the music;
3. a second change of the voice while the project stays open: the newer voice is heard.
The sound is recorded from the null sink's monitor and checked by frequency (sine tones stand in for the voice
and the music; levels are relative, the voice changer makes a pure sine much quieter than a real voice).
usage: QT_QPA_PLATFORM=offscreen python tests/audio_preview_test.py MEDIA_DIR
MEDIA_DIR gets main.mp4 (200 Hz tone, 8 s) and music.wav (1000 Hz tone, 8 s) made if they are missing."""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import shutil  # noqa: E402
if os.name == "nt" or not shutil.which("pactl"):
    # this test listens to a PulseAudio null sink (Linux); on Windows the player's sound can't be recorded this way
    print("SKIP audio_preview_test: needs Linux with PulseAudio (pactl); nothing to check on this PC")
    sys.exit(0)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MRC_NO_TELEMETRY", "1")
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

import acs.main as M
from acs import sequence as Q

S = sys.argv[1] if len(sys.argv) > 1 else "/tmp/mrc_audio_media"
MON = os.environ.get("MRC_TEST_MONITOR", "nul.monitor")
os.makedirs(S, exist_ok=True)
if not os.path.exists(os.path.join(S, "main.mp4")):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=8", "-f", "lavfi",
                    "-i", "sine=f=200:d=8:sample_rate=48000", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", os.path.join(S, "main.mp4")], check=True)
if not os.path.exists(os.path.join(S, "long300.wav")):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=90:sample_rate=48000",
                    "-ac", "2", os.path.join(S, "long300.wav")], check=True)
if not os.path.exists(os.path.join(S, "long_main.mp4")):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=15:d=90", "-f", "lavfi",
                    "-i", "anullsrc=r=48000:cl=stereo", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-t", "90", os.path.join(S, "long_main.mp4")], check=True)
if not os.path.exists(os.path.join(S, "music.wav")):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=1000:d=8:sample_rate=48000",
                    "-ac", "2", os.path.join(S, "music.wav")], check=True)

ok = True
result = {}


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + ("  " + str(info) if info else ""), flush=True)
    ok = ok and bool(cond)


def bands(f):
    """Loudness (dB, relative to the loudest) of the test tones in a recording."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", f, "-ac", "1", "-ar", "48000", "-f", "f32le", "-"],
                         capture_output=True).stdout
    x = np.frombuffer(raw, np.float32)
    x = x[len(x) // 5:]  # skip the start (players coming up)
    if len(x) < 4800 or np.abs(x).max() < 1e-4:
        return {}
    sp = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    fr = np.fft.rfftfreq(len(x), 1 / 48000.0)
    out = {k: float(sp[(fr > k * 0.94) & (fr < k * 1.06)].max()) for k in (100, 200, 300, 400, 600, 800, 1000)}
    top = max(out.values())
    return {k: round(20 * np.log10(max(v, 1e-12) / top), 1) for k, v in out.items()}


orig = QApplication.exec


def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    from acs import voicefx as VF
    steps = []

    def rec(tag, secs=2.6, at=0.6, play=True):
        f = "/tmp/_rec_%s.wav" % tag
        if play:
            w.seek(at)
            w.toggle_play()
        time.sleep(0.05)
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "pulse", "-i", MON, "-t", str(secs), f])

        def stop():
            p.wait()
            if w._playing:
                w.toggle_play()
            result[tag] = bands(f)
            print(tag, "t=%.2f" % w._t, "sounding:", [(os.path.basename(a["src"]), round(a["start"], 2), round(Q.dur(a), 2))
                                       for a in w._ext_audio_at(w._t)],
                  "slots:", [(os.path.basename(x["src"] or ""), x["player"].playbackState().name, x["out"].volume())
                             for x in w._ext_slots()], flush=True)
            print(tag, result[tag], "| aclips:", [(os.path.basename(a["src"]), a.get("voice") is not None)
                                                   for a in w.aclips], flush=True)
        QTimer.singleShot(int(secs * 1000) + 400, stop)

    def voice(pitch):
        mine = [i for i, a in enumerate(w.aclips) if not a["src"].endswith("music.wav") and not a.get("music")
                and "music" not in str((a.get("voice") or {}).get("src", ""))]
        w.csel = w.tl.csel = ("a", mine[0]) if w.clips[0].get("detached") else ("v", 0)
        p = VF.norm(dict(VF.preset("off"), mode="custom", pitch=pitch))
        kind, i = w.csel
        w.push_undo()
        a = w._vf_detach_for(kind, i)
        w._vf_run([(a["id"], p)])

    def wait_voice(then):
        t0 = time.time()

        def poll():
            if not w._vf_job or time.time() - t0 > 60:
                print("voice rendered in %.1f s: %s" % (time.time() - t0, w.vf_msg.text()), flush=True)
                QTimer.singleShot(300, then)
            else:
                QTimer.singleShot(200, poll)
        poll()

    def s1():
        w.load_media(os.path.join(S, "main.mp4"))
        w.add_media([os.path.join(S, "music.wav")], "auto", None)
        w.aclips[0]["vol"] = 0.08  # quieter music, so the (quiet) changed sine tone is easy to measure
        print("clips", len(w.clips), "aclips", [(os.path.basename(a["src"]), a["start"]) for a in w.aclips], flush=True)
        QTimer.singleShot(1500, lambda: rec("plain"))
        QTimer.singleShot(6000, s2)

    def s2():
        p = result.get("plain", {})
        check("video sound heard (200 Hz)", p.get(200, -99) > -35, p)
        check("music heard with it (1000 Hz)", p.get(1000, -99) > -35, p)
        voice(12.0)  # one octave up: 200 Hz -> 400 Hz
        wait_voice(lambda: rec("up"))
        QTimer.singleShot(1000, lambda: wait_more("up", s3))

    def wait_more(key, nxt):
        if key in result:
            QTimer.singleShot(400, nxt)
        else:
            QTimer.singleShot(300, lambda: wait_more(key, nxt))

    def s3():
        p = result.get("up", {})
        check("changed voice heard in the player (400 Hz)", p.get(400, -99) > -35, p)
        check("original voice gone (200 Hz)", p.get(400, -99) - p.get(200, 0) > 15, p)
        check("music still heard (1000 Hz)", p.get(1000, -99) > -35, p)
        voice(-12.0)  # change it again: 200 Hz -> 100 Hz
        wait_voice(lambda: rec("down"))
        QTimer.singleShot(1000, lambda: wait_more("down", s4))

    def s4():
        p = result.get("down", {})
        check("newer voice heard after a second change (100 Hz)", p.get(100, -99) > -35, p)
        check("older voice gone (400 Hz)", p.get(100, -99) - p.get(400, 0) > 25, p)
        check("music still heard (1000 Hz)", p.get(1000, -99) > -35, p)
        # 4. a long clip: the part at the playhead is heard changed long before the whole clip is made
        w.load_media(os.path.join(S, "long_main.mp4"))  # 90 s of silent video ...
        w.add_media([os.path.join(S, "long300.wav")], "auto", None)  # ... with a 90 s voice under it
        lc = next(a for a in w.aclips if a["src"].endswith("long300.wav"))
        lc["start"] = 0.0
        w._seq_changed(keep_player=True)
        print("long phase:", round(w.duration(), 1), [(os.path.basename(a["src"]), a["start"]) for a in w.aclips])
        w.seek(40.0)
        w.toggle_play()
        QTimer.singleShot(1500, s5)

    def s5():
        i = next(i for i, a in enumerate(w.aclips) if a["src"].endswith("long300.wav"))
        w.csel = w.tl.csel = ("a", i)
        w.push_undo()
        w._vf_run([(w.aclips[i]["id"], VF.norm(dict(VF.preset("off"), mode="custom", pitch=12.0)))])
        t0 = time.time()

        def poll():
            if getattr(w, "_vf_prev", {}) or not w._vf_job or time.time() - t0 > 30:
                result["prev_s"] = round(time.time() - t0, 1)
                result["busy"] = bool(w._vf_job)
                QTimer.singleShot(600, lambda: rec("preview", secs=2.0, play=False))
                QTimer.singleShot(3400, s6)
            else:
                QTimer.singleShot(100, poll)
        poll()

    def s6():
        p = result.get("preview", {})
        print("first part ready after %s s, whole clip still being made: %s" % (result.get("prev_s"), result.get("busy")))
        check("long clip: changed part heard while the rest is made (600 Hz)",
              result.get("busy") and p.get(600, -99) > -35 and p.get(600, -99) - p.get(300, 0) > 15, p)
        t0 = time.time()

        def poll():
            if not w._vf_job or time.time() - t0 > 120:
                result["whole_s"] = round(time.time() - t0 + result.get("prev_s", 0), 1)
                w.seek(70.0)  # past the first part: heard from the whole file now
                QTimer.singleShot(200, lambda: rec("whole", secs=2.0, at=70.0))
                QTimer.singleShot(3200, s7)
            else:
                QTimer.singleShot(200, poll)
        poll()

    def s7():
        p = result.get("whole", {})
        print("whole clip made after %s s" % result.get("whole_s"))
        check("long clip: changed voice heard everywhere once made (600 Hz)",
              p.get(600, -99) > -35 and p.get(600, -99) - p.get(300, 0) > 15, p)
        # 5. the changed voice's file went missing: the player plays the original and makes it again
        lc = next(a for a in w.aclips if a.get("voice") and a["voice"]["src"].endswith("long300.wav"))
        gone = lc["src"]
        os.remove(gone)
        rec("missing", secs=2.0, at=70.0)
        QTimer.singleShot(2800, s8)

    def s8():
        p = result.get("missing", {})
        check("missing voice file: sound still plays (300 Hz)", p.get(300, -99) > -35, p)
        check("missing voice file: being made again", bool(w._vf_job) or any(
            a.get("voice") and os.path.exists(a["src"]) for a in w.aclips if a["src"] != gone), w.vf_msg.text())
        print("ALL OK" if ok else "SOME FAILED", flush=True)
        app.exit(0 if ok else 1)

    QTimer.singleShot(400, s1)
    QTimer.singleShot(240000, lambda: (print("TIMEOUT", flush=True), app.exit(2)))
    return orig()


QApplication.exec = staticmethod(fake)
M.main()
