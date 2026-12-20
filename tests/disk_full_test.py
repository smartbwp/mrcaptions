"""Full-disk handling for export and voice-over: free-space pre-check, clear DiskFullError, clean-up of
half-written files, and no $exception crash report for it.

Run:  python tests/disk_full_test.py      (or: python -m pytest tests/disk_full_test.py)
Needs FFmpeg for the two export tests. Runs without PySide6 too (Qt is stubbed: no caption is drawn here).
"""
import errno
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("MRC_NO_TELEMETRY", "1")

try:
    import PySide6  # noqa: F401
except ImportError:  # stub Qt so the export code imports on a machine without PySide6
    class _Stub(types.ModuleType):
        def __getattr__(self, n):
            if n.startswith("__"):
                raise AttributeError(n)
            v = mock.MagicMock(name=n)
            setattr(self, n, v)
            return v
    _root = _Stub("PySide6")
    _root.__path__ = []
    sys.modules["PySide6"] = _root
    for _sub in ("QtCore", "QtGui", "QtWidgets", "QtMultimedia", "QtMultimediaWidgets", "QtSvg", "QtNetwork"):
        sys.modules["PySide6." + _sub] = _Stub("PySide6." + _sub)

from acs import diskspace as DS  # noqa: E402

MB, GB = DS.MB, DS.GB
FFMPEG = shutil.which("ffmpeg") is not None


def _enospc():
    return OSError(errno.ENOSPC, "No space left on device")


def test_detects_disk_full():
    assert DS.is_disk_full(_enospc())
    wrapped = RuntimeError("export failed")
    wrapped.__cause__ = _enospc()
    assert DS.is_disk_full(wrapped)
    for txt in ("[Errno 28] No space left on device",
                "Error writing trailer: No space left on device",
                "[WinError 112] There is not enough space on the disk",
                "av_interleaved_write_frame(): Disk full"):
        assert DS.is_disk_full(txt), txt
    for txt in ("Invalid argument", "cancelled", "Export validation failed: output file missing or empty (x.mp4)", ""):
        assert not DS.is_disk_full(txt), txt
    assert not DS.is_disk_full(ValueError("bad value"))
    if os.path.exists("/dev/full"):  # a real ENOSPC from the OS
        try:
            with open("/dev/full", "wb") as fh:
                fh.write(b"x" * 4096)
            raise AssertionError("/dev/full accepted data")
        except OSError as e:
            assert DS.is_disk_full(e)


def test_check_space():
    d = tempfile.mkdtemp()
    try:
        a, b = os.path.join(d, "out.mp4"), os.path.join(d, "temp", "export")  # same drive, b doesn't exist yet
        with mock.patch.object(DS, "free_bytes", lambda p: 100 * MB):
            DS.check_space([(a, 40 * MB), (b, 40 * MB)], reserve=0)  # 80 of 100 MB: fine
            try:
                DS.check_space([(a, 60 * MB), (b, 60 * MB)], reserve=0)  # adds up to 120 MB on one drive
                raise AssertionError("expected DiskFullError")
            except DS.DiskFullError as e:
                assert e.precheck and e.needed == 120 * MB and e.free == 100 * MB
            try:
                DS.check_space([(a, 1 * MB)], reserve=200 * MB)  # the reserve counts too
                raise AssertionError("expected DiskFullError")
            except DS.DiskFullError:
                pass
        with mock.patch.object(DS, "free_bytes", lambda p: None):
            DS.check_space([(a, 10 * GB)])  # unreadable free space never blocks
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_messages():
    pre = str(DS.DiskFullError("C:", needed=int(3.2 * GB), free=1 * GB, precheck=True))
    assert "drive C:" in pre and "3.2 GB" in pre and "1.0 GB" in pre and "export this video" in pre
    mid = str(DS.DiskFullError("D:", free=0, job="voice"))
    assert "Drive D: ran out of space" in mid and "voice-over" in mid and "removed" in mid
    assert "Errno" not in pre + mid
    assert DS.human(350 * MB) == "350 MB" and DS.human(int(1.25 * GB)) == "1.2 GB"


def test_run_guarded_cleans_partial():
    d = tempfile.mkdtemp()
    try:
        old = os.path.join(d, "old.wav")
        with open(old, "wb") as fh:
            fh.write(b"keep")
        os.utime(old, (time.time() - 3600, time.time() - 3600))
        part = os.path.join(d, "voice.wav")

        def job():
            with open(part, "wb") as fh:
                fh.write(b"half")
            raise _enospc()

        try:
            DS.run_guarded(job, [(part, 1 * MB)], partials=(part, old), job="voice", reserve=0)
            raise AssertionError("expected DiskFullError")
        except DS.DiskFullError as e:
            assert not e.precheck and e.job == "voice"
        assert not os.path.exists(part), "half-written file left behind"
        assert os.path.exists(old), "a file from before the job was deleted"

        def other():
            raise ValueError("not a disk problem")
        try:
            DS.run_guarded(other, [(part, 1)], reserve=0)
            raise AssertionError("expected ValueError")
        except ValueError:
            pass
        with mock.patch.object(DS, "free_bytes", lambda p: 1 * MB):  # pre-check: the job never runs
            ran = []
            try:
                DS.run_guarded(lambda: ran.append(1), [(part, 10 * MB)], job="voice")
                raise AssertionError("expected DiskFullError")
            except DS.DiskFullError as e:
                assert e.precheck and not ran
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_export_wrapper_cleans_up():
    from acs import adaptive_export_manager as AEM
    d = tempfile.mkdtemp()
    try:
        out = os.path.join(d, "out.mp4")
        with mock.patch.object(AEM, "TEMP", os.path.join(d, "temp")):
            work = os.path.join(AEM.TEMP, "export")

            def fill(*a, **k):
                os.makedirs(work, exist_ok=True)
                for i in range(3):
                    with open(os.path.join(work, "f%06d.pam" % i), "wb") as fh:
                        fh.write(b"\0" * 1024)
                with open(out, "wb") as fh:
                    fh.write(b"half an mp4")
                raise _enospc()

            with mock.patch.object(AEM, "_adaptive_export_edit_impl", fill):
                try:
                    AEM.adaptive_export_edit([], [], [], {}, out, 640, 360)
                    raise AssertionError("expected DiskFullError")
                except DS.DiskFullError as e:
                    assert not e.precheck and "ran out of space" in str(e)
            assert not os.path.exists(work), "temp caption frames left behind"
            assert not os.path.exists(out), "half-written output left behind"

            def empty_out(*a, **k):
                raise RuntimeError("Export validation failed: output file missing or empty (%s)" % out)

            with mock.patch.object(AEM, "_adaptive_export_edit_impl", empty_out):
                with mock.patch.object(DS, "free_bytes", lambda p: 20 * MB):  # nearly full: a full disk
                    try:
                        AEM.adaptive_export_edit([], [], [], {}, out, 640, 360)
                        raise AssertionError("expected DiskFullError")
                    except DS.DiskFullError:
                        pass
                with mock.patch.object(DS, "free_bytes", lambda p: 50 * GB):  # plenty of space: not a disk problem
                    try:
                        AEM.adaptive_export_edit([], [], [], {}, out, 640, 360)
                        raise AssertionError("expected RuntimeError")
                    except DS.DiskFullError:
                        raise AssertionError("not a full disk")
                    except RuntimeError as e:
                        assert "validation failed" in str(e)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_caption_frames_stop_at_first_full_disk():
    from acs import adaptive_export_manager as AEM
    d = tempfile.mkdtemp()
    calls = []

    def write(path, hdr, img):
        calls.append(path)
        if len(calls) > 5:  # the drive fills after 5 frames
            raise _enospc()
        with open(path, "wb") as fh:
            fh.write(hdr)

    caps = [{"s": i * 0.5, "e": i * 0.5 + 0.5, "words": [{"t": "w", "s": i * 0.5, "e": i * 0.5 + 0.5}]}
            for i in range(400)]
    plan = [(c["s"], c["e"], c, c["s"] + 1e-4) for c in caps]
    try:
        # the old temp-file path (MRC_CAPTION_FILES=1); normally captions are piped into FFmpeg (no files)
        with mock.patch.object(AEM, "_write_pam", write), mock.patch.object(AEM, "draw_caption", lambda *a: None), \
                mock.patch.dict(os.environ, {"MRC_CAPTION_FILES": "1"}):
            try:
                AEM._draw_cropped_pam_captions(plan, {}, 64, 64, d, lambda *a: None, None, 4)
                raise AssertionError("expected OSError")
            except OSError as e:
                assert DS.is_disk_full(e)
        assert len(calls) < 40, "kept writing %d frames to a full disk" % len(calls)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _source(d):
    src = os.path.join(d, "src.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=4",
                    "-f", "lavfi", "-i", "sine=d=4", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    "-shortest", src], check=True)
    return src


def test_export_precheck_and_ffmpeg_disk_full():
    if not FFMPEG:
        print("  (skipped: no ffmpeg)")
        return
    from acs import adaptive_export_manager as AEM, exporter, media as M, sequence as Q
    d = tempfile.mkdtemp()
    try:
        with mock.patch.object(AEM, "TEMP", os.path.join(d, "temp")):
            clips = [Q.make_clip(_source(d), M.probe(os.path.join(d, "src.mp4")))]
            out = os.path.join(d, "out.mp4")
            # 1. pre-check: 30 MB free -> refused before any work, nothing written
            with mock.patch.object(DS, "free_bytes", lambda p: 30 * MB):
                try:
                    exporter.export_edit(clips, [], [], {}, out, 640, 360, 30, fast=True)
                    raise AssertionError("expected DiskFullError")
                except DS.DiskFullError as e:
                    assert e.precheck and e.needed > 200 * MB
            assert not os.path.exists(out)
            # ... and "Export anyway" (check_space=False) exports normally
            exporter.export_edit(clips, [], [], {}, out, 640, 360, 30, fast=True, check_space=False)
            assert os.path.getsize(out) > 1024
            # 2. FFmpeg itself hits a full device: one clean DiskFullError, no encoder fallback chain
            if os.path.exists("/dev/full"):
                full = os.path.join(d, "full.mp4")  # every write to it fails with ENOSPC
                os.symlink("/dev/full", full)
                runs = []
                real_popen = subprocess.Popen

                def popen(cmd, *a, **k):
                    if "ffmpeg" in os.path.basename(str(cmd[0])):  # not the hardware probes
                        runs.append(cmd)
                    return real_popen(cmd, *a, **k)

                real_decide = AEM.AI.decide_pipeline

                def decide(*a, **k):  # two encoders to try, like NVENC -> CPU on a PC with a GPU
                    plan = real_decide(*a, **k)
                    plan["fallback_chain"] = list(plan["fallback_chain"]) * 2
                    return plan

                with mock.patch.object(AEM.subprocess, "Popen", popen), mock.patch.object(AEM.AI, "decide_pipeline", decide):
                    try:
                        exporter.export_edit(clips, [], [], {}, full, 640, 360, 30, fast=True, check_space=False)
                        raise AssertionError("expected DiskFullError")
                    except DS.DiskFullError as e:
                        assert not e.precheck and DS.is_disk_full(e.__cause__)
                assert len(runs) == 1, "ran %d more encoders on a full disk" % (len(runs) - 1)
                assert not os.path.exists(os.path.join(AEM.TEMP, "export"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_precheck_counts_caption_frames_only_as_files():
    """Captions piped into FFmpeg (the default) take no disk, so the pre-check must not ask room for them;
    with MRC_CAPTION_FILES=1 the frames are files again and are counted."""
    if not FFMPEG:
        print("  (skipped: no ffmpeg)")
        return
    from acs import adaptive_export_manager as AEM, media as M, sequence as Q
    d = tempfile.mkdtemp()
    seen = []

    class Stop(Exception):
        pass

    def check(needs, job="export", reserve=0, hint=""):
        seen.append(dict((os.path.basename(p), n) for p, n in needs))
        raise Stop()

    real_decide = AEM.AI.decide_pipeline

    def decide(*a, **k):
        plan = real_decide(*a, **k)
        plan["caption_mode"] = "pam_crop"
        return plan

    caps = [{"s": i * 0.5, "e": i * 0.5 + 0.5, "text": "w", "words": [{"t": "w", "s": i * 0.5, "e": i * 0.5 + 0.5}]}
            for i in range(4)]
    try:
        with mock.patch.object(AEM, "TEMP", os.path.join(d, "temp")):
            clips = [Q.make_clip(_source(d), M.probe(os.path.join(d, "src.mp4")))]
            out = os.path.join(d, "out.mp4")
            for env in ("", "1"):
                with mock.patch.object(AEM.DS, "check_space", check), \
                        mock.patch.object(AEM.AI, "decide_pipeline", decide), \
                        mock.patch.dict(os.environ, {"MRC_CAPTION_FILES": env}):
                    try:
                        AEM.adaptive_export_edit(clips, [], caps, {"mode": "word", "anim": "none", "hi_scale": 1.0}, out, 640, 360, 30)
                    except Stop:
                        pass
        assert len(seen) == 2, seen
        assert seen[0]["export"] == 0, "piped captions counted as temp files: %r" % seen[0]
        assert seen[1]["export"] > 0, "caption files not counted: %r" % seen[1]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_telemetry_counts_disk_full_not_as_crash():
    from acs import telemetry as T
    sent = []
    with mock.patch.object(T, "capture", lambda ev, props=None, sync=False: sent.append((ev, props)) or True):
        T._SENT_ERRORS.clear()
        T.capture_error("voice", "[Errno 28] No space left on device")
        T.capture_error("export", str(DS.DiskFullError("C:", free=0)), exc=(DS.DiskFullError, DS.DiskFullError("C:"), None))
        T.capture_error("export", "Something else broke")
        T._SENT_ERRORS.clear()
        T.capture_error("voice", str(DS.DiskFullError("C:", job="voice")))  # our own message, no exc
    events = [e for e, _ in sent]
    assert events.count("disk_full") == 3 and events.count("$exception") == 1, events
    assert sent[0][1]["error_context"] == "voice"


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:
                fails += 1
                import traceback
                traceback.print_exc()
                print("FAIL", name, e)
    print("%d failed" % fails)
    sys.exit(1 if fails else 0)
