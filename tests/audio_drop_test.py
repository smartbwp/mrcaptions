"""Drag and drop of sound files onto the timeline (real window, offscreen, Qt drag events sent by hand):
1. every kind of MP3 / WAV that FFmpeg reads goes on the timeline as an audio clip of the right length, from a row of
   the timeline and from a track's name on the left (that drop went to Media only), on an empty edit and on one with
   a video (the SFX row of an empty edit refused it);
2. a damaged, empty or missing file is not added and a card says which file and why (it was skipped silently),
   also through Import and when it is opened as a new edit;
3. a web link or a file still inside a zip is refused with a card;
4. a drag from a source that offers only "move" is never accepted as a move (Explorer would delete the file);
5. dragging over the timeline runs no FFprobe (the window froze while a drag probed the files);
6. a dropped voice is heard in the player (when a PulseAudio null sink "nul" is there; skipped otherwise).
usage: QT_QPA_PLATFORM=offscreen python tests/audio_drop_test.py [MEDIA_DIR]"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MRC_NO_TELEMETRY", "1")
from PySide6.QtCore import QMimeData, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import QApplication

import acs.main as M
from acs import media

for _st in (sys.stdout, sys.stderr):  # Urdu file names in the output: a Windows pipe is cp1252 otherwise
    try:
        _st.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
S = sys.argv[1] if len(sys.argv) > 1 else os.path.join(tempfile.gettempdir(), "mrc_drop_media")
MON = os.environ.get("MRC_TEST_MONITOR", "nul.monitor")
os.makedirs(S, exist_ok=True)


def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y"] + list(a), check=True)


SINE = ["-f", "lavfi", "-i", "sine=f=440:d=4"]
GOOD = {  # name: real length (s)
    "s16.wav": 4.0, "s24.wav": 4.0, "f32.wav": 4.0, "u8_8k.wav": 4.0, "adpcm.wav": 4.0, "alaw.wav": 4.0,
    "rf64.wav": 4.0, "UPPER.WAV": 4.0, "streamed.wav": 4.0, "cbr.mp3": 4.05, "vbr.mp3": 4.05, "vbr_noxing.mp3": 4.05,
    "cover.mp3": 4.05, "leading_zeros.mp3": 4.05, "mp3_named.wav": 4.05, "wav_named.mp3": 4.0,
    "آواز میری فائل.mp3": 4.05, "with space & (1).mp3": 4.05,
}


def make():
    j = lambda n: os.path.join(S, n)
    if os.path.exists(j("leading_zeros.mp3")):
        return
    ff(*SINE, "-c:a", "pcm_s16le", j("s16.wav"))
    ff(*SINE, "-c:a", "pcm_s24le", j("s24.wav"))
    ff(*SINE, "-c:a", "pcm_f32le", j("f32.wav"))
    ff(*SINE, "-ar", "8000", "-c:a", "pcm_u8", j("u8_8k.wav"))
    ff(*SINE, "-c:a", "adpcm_ms", j("adpcm.wav"))
    ff(*SINE, "-c:a", "pcm_alaw", j("alaw.wav"))
    ff(*SINE, "-c:a", "pcm_s16le", "-rf64", "always", j("rf64.wav"))
    ff(*SINE, "-c:a", "libmp3lame", "-b:a", "128k", j("cbr.mp3"))
    ff(*SINE, "-c:a", "libmp3lame", "-q:a", "4", j("vbr.mp3"))
    ff(*SINE, "-c:a", "libmp3lame", "-q:a", "4", "-write_xing", "0", j("vbr_noxing.mp3"))
    ff("-f", "lavfi", "-i", "color=red:s=300x300:d=1", "-frames:v", "1", j("cover.jpg"))
    ff("-i", j("cbr.mp3"), "-i", j("cover.jpg"), "-map", "0", "-map", "1", "-c", "copy", "-id3v2_version", "3",
       "-disposition:v", "attached_pic", j("cover.mp3"))
    with open(j("streamed.wav"), "wb") as f:  # a recorder's WAV: sizes in the header never filled in
        f.write(subprocess.run(["ffmpeg", "-v", "error"] + SINE + ["-c:a", "pcm_s16le", "-f", "wav", "pipe:1"],
                               capture_output=True, check=True).stdout)
    shutil.copy(j("s16.wav"), j("UPPER.WAV"))
    shutil.copy(j("cbr.mp3"), j("mp3_named.wav"))
    shutil.copy(j("s16.wav"), j("wav_named.mp3"))
    shutil.copy(j("cbr.mp3"), j("آواز میری فائل.mp3"))
    shutil.copy(j("cbr.mp3"), j("with space & (1).mp3"))
    with open(j("leading_zeros.mp3"), "wb") as f:  # junk before the first frame: FFprobe guessed 22 s
        f.write(b"\0" * 300000 + open(j("cbr.mp3"), "rb").read())
    with open(j("junk.mp3"), "wb") as f:
        f.write(os.urandom(5000))
    open(j("empty.wav"), "wb").close()
    ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=8", "-f", "lavfi", "-i", "sine=f=200:d=8", "-c:v", "libx264",
       "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", j("main.mp4"))


make()
ok = True
import faulthandler  # noqa: E402
faulthandler.dump_traceback_later(240, repeat=True)  # a hang shows where it is stuck (stderr)


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + ("  " + str(info) if info else ""), flush=True)
    ok = ok and bool(cond)


ALL = Qt.CopyAction | Qt.MoveAction | Qt.LinkAction


def send_drag(target, md, y, x=220, actions=ALL, prop=Qt.CopyAction):
    """Enter + move + drop at (x, y) of target; (move accepted, action, drop accepted)."""
    p = QPointF(x, y)
    e1 = QDragEnterEvent(p.toPoint(), actions, md, Qt.LeftButton, Qt.NoModifier)
    e1.setDropAction(prop)
    QApplication.sendEvent(target, e1)
    if not e1.isAccepted():
        return False, None, False
    e2 = QDragMoveEvent(p.toPoint(), actions, md, Qt.LeftButton, Qt.NoModifier)
    e2.setDropAction(prop)
    QApplication.sendEvent(target, e2)
    e3 = QDropEvent(p, actions, md, Qt.LeftButton, Qt.NoModifier)
    e3.setDropAction(prop)
    QApplication.sendEvent(target, e3)
    return e2.isAccepted(), e2.dropAction(), e3.isAccepted()


def files_md(paths):
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(p) for p in paths])
    return md


orig = QApplication.exec


def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    tl = w.tl

    def cards():
        return [" ".join(lb.text() for lb in t.findChildren(type(w.status))) for t in getattr(w, "_ntoasts", [])
                if t.isVisible()]

    def clear_cards():
        for t in list(getattr(w, "_ntoasts", [])):
            t.close_toast()

    def rows():
        return {"v": tl.VID_Y + 10, "a": tl.EXT_Y + 4, "s": tl.SFX_Y + 4}

    def audio_clips():
        return [a for a in w.aclips if not a.get("vt")] + [c for c in w.clips if not c["info"].get("has_video")]

    def drop_each(loaded):
        for row in ("a", "s", "v"):
            for name, real in GOOD.items():
                w.clips, w.aclips, w.caps = [], [], []
                w._seq_changed()
                if loaded:
                    w.load_media(os.path.join(S, "main.mp4"))
                media._PROBE_CACHE.clear()
                n0 = len(audio_clips())
                acc, act, dacc = send_drag(tl, files_md([os.path.join(S, name)]), rows()[row])
                new = [c for c in audio_clips()][n0:]
                d = (new[0]["out"] - new[0]["in"]) if new else 0
                check("%s video=%d row %s: %s added, %.2f s" % ("drop", loaded, row, name, d),
                      acc and dacc and len(new) == 1 and abs(d - real) < 0.08, (acc, act, dacc, len(new)))

    def s1():
        drop_each(False)
        drop_each(True)
        # 1b. a drop on a track's name (left column) goes on that track at the playhead
        w.clips, w.aclips = [], []
        w.load_media(os.path.join(S, "main.mp4"))
        w.seek(2.0)
        vb = w.tl_scroll.verticalScrollBar().value()
        for key, y, h in tl.rows():
            if key not in ("ext", "sfx"):
                continue
            n0 = len(w.aclips)
            acc, act, dacc = send_drag(w.heads, files_md([os.path.join(S, "cbr.mp3")]), y - vb + h / 2, x=40)
            new = w.aclips[n0:]
            check("drop on track name %s: on that track at the playhead" % key,
                  dacc and len(new) == 1 and abs(new[0]["start"] - 2.0) < 0.05
                  and (bool(new[0].get("sfx")) == (key == "sfx")), (acc, dacc, [(a["start"], a.get("sfx")) for a in new]))
        # 2. damaged / empty / missing: not added, a card names the file
        for name in ("junk.mp3", "empty.wav", "gone.mp3"):
            for row in ("a", "s"):
                clear_cards()
                n0 = len(w.aclips)
                send_drag(tl, files_md([os.path.join(S, name)]), rows()[row])
                cs = cards()
                check("bad file %s on row %s: not added, card shown" % (name, row),
                      len(w.aclips) == n0 and any(name in c for c in cs), cs[:1])
        # 2b. the same files through Import / a drop on the window (Media) and opened as a new edit
        for name in ("junk.mp3", "empty.wav"):
            clear_cards()
            w.to_bin([os.path.join(S, name), os.path.join(S, "s16.wav")])
            cs = cards()
            check("Import %s: kept out of Media, card shown" % name,
                  any(name in c for c in cs) and all(w.bin.item(k).data(Qt.UserRole) != os.path.join(S, name)
                                                     for k in range(w.bin.count())), cs[:1])
            clear_cards()
            n0 = len(w.clips) + len(w.aclips)
            w.load_media(os.path.join(S, name))
            cs = cards()
            check("open %s as a new edit: card shown" % name,
                  len(w.clips) + len(w.aclips) == n0 and any(name in c for c in cs), cs[:1])
        # 3. a web link, a file inside a zip
        clear_cards()
        md = QMimeData()
        md.setUrls([QUrl("https://example.com/voice.mp3")])
        acc, act, dacc = send_drag(tl, md, rows()["a"])
        check("web link: refused with a card", dacc and any("not a file" in c for c in cards()), cards()[:1])
        clear_cards()
        md = QMimeData()
        md.setData('application/x-qt-windows-mime;value="FileGroupDescriptorW"', b"\0" * 8)
        acc, act, dacc = send_drag(tl, md, rows()["a"])
        check("file inside a zip: refused with a card", dacc and any("not a file" in c for c in cards()), cards()[:1])
        # 4. move-only source: never accepted as a move
        acc, act, dacc = send_drag(tl, files_md([os.path.join(S, "s16.wav")]), rows()["a"], actions=Qt.MoveAction,
                                   prop=Qt.MoveAction)
        check("move-only drag is not taken as a move", not (dacc and act == Qt.MoveAction), (acc, act, dacc))
        acc, act, dacc = send_drag(tl, files_md([os.path.join(S, "s16.wav")]), rows()["a"],
                                   actions=Qt.CopyAction | Qt.MoveAction, prop=Qt.MoveAction)
        check("Shift (move) drag from Explorer is taken as a copy", dacc and act == Qt.CopyAction, (acc, act, dacc))
        # 5. the drag itself runs no FFprobe
        media._PROBE_CACHE.clear()
        calls = []
        real_probe = media._probe
        media._probe = lambda p: (calls.append(time.monotonic()), real_probe(p))[1]
        md = files_md([os.path.join(S, n) for n in ("vbr.mp3", "s24.wav", "adpcm.wav")])
        t0 = time.monotonic()
        e1 = QDragEnterEvent(QPointF(200, rows()["a"]).toPoint(), ALL, md, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(tl, e1)
        e2 = QDragMoveEvent(QPointF(200, rows()["a"]).toPoint(), ALL, md, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(tl, e2)
        took = time.monotonic() - t0
        tl.dragLeaveEvent(None)
        check("drag over the timeline: no FFprobe on the window's thread", took < 0.05 and e2.isAccepted(),
              "%.3f s" % took)
        time.sleep(1.0)
        media._probe = real_probe
        check("the files were probed in the background meanwhile", all(media.cached_probe(u.toLocalFile())
                                                                       for u in md.urls()))
        QTimer.singleShot(200, guarded(s2))

    hear = ["u8_8k.wav", "adpcm.wav", "cover.mp3"]

    def s2():
        if not shutil.which("pactl") or \
                b"nul" not in subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True).stdout:
            print("SKIP hearing (no PulseAudio null sink 'nul')")
            return finish()
        if not hear:
            return finish()
        name = hear.pop(0)
        w.clips, w.aclips, w.caps = [], [], []
        w._seq_changed()
        w.load_media(os.path.join(S, "main.mp4"))  # 200 Hz under the 440 Hz voice
        send_drag(tl, files_md([os.path.join(S, name)]), rows()["a"], x=tl.x_of(0) + 1)

        def play():
            w.seek(0.3)
            w.toggle_play()
            f = os.path.join(tempfile.gettempdir(), "_drop_rec.wav")
            p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "pulse", "-i", MON, "-t", "2.5", f])

            def stop():
                p.wait()
                if w._playing:
                    w.toggle_play()
                import numpy as np
                raw = subprocess.run(["ffmpeg", "-v", "error", "-i", f, "-ac", "1", "-ar", "48000", "-f", "f32le", "-"],
                                     capture_output=True).stdout
                x = np.frombuffer(raw, np.float32)[24000:]
                level = -99.0
                if x.size > 4800 and np.abs(x).max() > 1e-4:
                    sp = np.abs(np.fft.rfft(x * np.hanning(len(x))))
                    fr = np.fft.rfftfreq(len(x), 1 / 48000.0)
                    level = 20 * np.log10(max(sp[(fr > 420) & (fr < 460)].max(), 1e-12) / (sp.max() or 1))
                check("dropped %s is heard in the player" % name, level > -15, "440 Hz %.1f dB under the loudest" % -level)
                QTimer.singleShot(300, guarded(s2))
            QTimer.singleShot(2900, guarded(stop))
        QTimer.singleShot(1500, guarded(play))

    def finish():
        print("ALL OK" if ok else "SOME FAILED", flush=True)
        app.exit(0 if ok else 1)

    def watchdog():
        """A modal box would stop the test for good: close it and say what it was."""
        from PySide6.QtWidgets import QMessageBox
        m = QApplication.activeModalWidget()
        if m is not None:
            txt = m.text() if isinstance(m, QMessageBox) else m.windowTitle()
            print("modal closed by the test: %s %r" % (type(m).__name__, txt[:200]), flush=True)
            m.reject() if hasattr(m, "reject") else m.close()
    wd = QTimer(app)
    wd.timeout.connect(watchdog)
    wd.start(500)
    def guarded(fn):
        """An error inside a step ends the test as failed (an exception in a timer left the window waiting)."""
        def run():
            global ok
            try:
                fn()
            except Exception:
                import traceback
                traceback.print_exc()
                print("FAIL step %s raised" % fn.__name__, flush=True)
                ok = False
                finish()
        return run

    print("window up, media in", S, flush=True)
    QTimer.singleShot(400, guarded(s1))
    return orig()


QApplication.exec = staticmethod(fake)
M.main()
