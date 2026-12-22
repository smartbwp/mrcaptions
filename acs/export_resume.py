"""Continue an export after a power cut (or a crash, or the PC turning off).

A long export is first written to a part file in a folder of its own (temp/resume/<job>/part_001.mp4) with a small
journal (job.json). The part is a fragmented MP4: FFmpeg adds a finished fragment at every key frame (about every
2 s), so after a power cut everything up to the last key frame that can be read is a complete, playable video.
When the user exports the same project again with the same settings, the export:
  1. finds the job by a fingerprint of the project, the export settings and the media files (size + time changed),
  2. measures how much of each part is good (up to its last key frame),
  3. tells FFmpeg to start there (output seek: the part before is not encoded again) and writes the next part,
  4. joins the parts into the final file without encoding again (stream copy, +faststart) and deletes the folder.
An export that is never stopped has one part, which is copied into the final file (like +faststart did before).

What a resumed export does again: the steps before the final encode (background masks, effect frames, caption
set-up). Only the encode itself, which is most of a plain export's time, continues from where it stopped.

Nothing here needs Qt, so it is tested on its own (tests/export_resume_test.py).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time

from .paths import TEMP, tool

RESUME_DIR = os.path.join(TEMP, "resume")
ENABLED = True          # the Brain settings switch ("Continue an export after a power cut"); set by the UI
MIN_SECONDS = 60.0      # shorter exports are quick to redo: they are written in one piece, as before
KEEP_DAYS = 7           # unfinished jobs older than this are deleted
NOWIN = 0x08000000 if os.name == "nt" else 0
_STAMP_KEYS = ("src", "path", "file", "audio", "image", "img", "mask", "video", "font", "music", "sfx")


# ---------------------------------------------------------------------------- fingerprint
def _files_in(obj, out, depth=0):
    """Every existing media file named in the project (by size and modified time), so a changed video, picture or
    song never mixes into parts made from the old one."""
    if depth > 8:
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _files_in(v, out, depth + 1)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _files_in(v, out, depth + 1)
    elif isinstance(obj, str) and 3 < len(obj) < 520 and ("/" in obj or "\\" in obj):
        if obj in out:
            return
        try:
            st = os.stat(obj)
        except (OSError, ValueError):
            return
        if not os.path.isdir(obj):
            out[obj] = (st.st_size, int(st.st_mtime))


_LABELS = {"id", "root", "uid", "sel", "selected"}   # names the editor gives things, not what they look like


def _plain(obj, depth=0):
    """The project without the editor's own labels: a clip gets a new random id each time a project is opened,
    and that must not make the same export look like another one."""
    if depth > 12:
        return obj
    if isinstance(obj, dict):
        return {str(k): _plain(v, depth + 1) for k, v in obj.items() if k not in _LABELS}
    if isinstance(obj, (list, tuple)):
        return [_plain(v, depth + 1) for v in obj]
    return obj


def fingerprint(**parts):
    """A short id for "this export": same project, same settings, same media files -> same id."""
    files = {}
    _files_in(parts, files)
    blob = json.dumps({"parts": _plain(parts), "files": sorted(files.items())}, sort_keys=True, default=str,
                      ensure_ascii=True)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:20]


# ---------------------------------------------------------------------------- helpers
def _alive(pid):
    """Is that process still running? (An export in another MrCaptions window must not be taken over.)"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        try:
            import ctypes
            k = ctypes.windll.kernel32
            h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            code = ctypes.c_ulong()
            ok = k.GetExitCodeProcess(h, ctypes.byref(code))
            k.CloseHandle(h)
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _probe_duration(path):
    """Length of a finished piece in seconds, or None when it can't be opened (cut off by the power cut)."""
    try:
        r = subprocess.run([tool("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                            "-of", "default=nw=1:nk=1", path], capture_output=True, timeout=30,
                           creationflags=NOWIN)
        d = float(r.stdout.decode("ascii", "replace").strip().splitlines()[0])
        return d if d > 0 else None
    except Exception:
        return None


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


def fmt_time(t):
    t = max(0, int(round(float(t))))
    return "%d:%02d" % (t // 60, t % 60) if t < 3600 else "%d:%02d:%02d" % (t // 3600, t % 3600 // 60, t % 60)


# ---------------------------------------------------------------------------- one export job
def safe_end(path):
    """How much of a part file can be trusted, in seconds from its start: up to the start of its last fragment
    (the last one may be cut off). The part is a fragmented MP4 (a new fragment at every key frame, ~2 s), so after
    a power cut everything before the last key frame that can be read is complete. None when nothing is usable."""
    try:
        r = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "packet=pts_time,flags", "-of", "csv=p=0", path], capture_output=True, timeout=600,
                           creationflags=NOWIN)
    except Exception:
        return None
    keys = []
    for line in r.stdout.decode("ascii", "replace").splitlines():
        a = line.split(",")
        try:
            t = float(a[0])
        except (ValueError, IndexError):
            continue
        if len(a) > 1 and "K" in a[1]:
            keys.append(t)
    if len(keys) < 2:
        return None
    return round(max(keys) - min(keys), 6)  # from the first key frame (the part's start) to the last


class ResumeJob:
    """The parts and journal of one export (see the module text).

    Each run of the encoder writes one part file (part_001.mp4, part_002.mp4 ...) that starts where the last good
    piece of the run before it ends. job.json keeps, per part, its start ("offset") and, once a later run took
    over, how much of it is used ("end")."""

    def __init__(self, key, total, out="", name="", root=None):
        self.key = key
        self.total = float(total)
        self.out = out
        self.name = name or os.path.basename(out or "") or "video"
        self.root = root or RESUME_DIR
        self.folder = os.path.join(self.root, key)
        self.journal = os.path.join(self.folder, "job.json")
        self.data = self._load() or {}
        self.offset = 0.0          # where the current run starts (seconds)
        self.resumed_from = 0.0    # > 0 when this run continues an earlier one
        self.complete = False      # every part is already there: nothing left to encode, only the join
        self.part = None

    # ------------------------------------------------------------------ journal
    def _load(self):
        try:
            with open(self.journal, encoding="utf-8") as fh:
                d = json.load(fh)
            return d if isinstance(d, dict) and d.get("key") == self.key else None
        except (OSError, ValueError):
            return None

    def _save(self, **changes):
        self.data.update(changes)
        self.data.update(key=self.key, total=self.total, out=self.out, name=self.name, pid=os.getpid(),
                         updated=time.time())
        os.makedirs(self.folder, exist_ok=True)
        _write_json(self.journal, self.data)

    def busy_elsewhere(self):
        """Another MrCaptions is exporting this very job right now."""
        return self.data.get("status") == "running" and self.data.get("pid") != os.getpid() \
            and _alive(self.data.get("pid"))

    # ------------------------------------------------------------------ parts
    def good_parts(self):
        """[(file, start, end)] in timeline seconds, each starting where the one before ends. The last part's end is
        measured (safe_end); parts after a gap or a broken one are left out."""
        good = []
        parts = self.data.get("parts") or []
        for i, pt in enumerate(parts):
            name = os.path.basename(str(pt.get("file", "")))
            p = os.path.join(self.folder, name)
            try:
                a = float(pt.get("offset", 0.0))
            except (TypeError, ValueError):
                break
            if abs(a - (good[-1][2] if good else 0.0)) > 0.05 or not os.path.isfile(p):
                break
            if pt.get("end") is not None and i + 1 < len(parts):
                b = float(pt["end"])
            else:
                rel = safe_end(p)
                if rel is None:
                    break
                b = a + rel
                if pt.get("done") and self.total - b < 2.5:
                    b = self.total     # this part ran to the end: all of it is good
            if b <= a + 0.01:
                break
            good.append((name, a, min(b, self.total)))
            if b >= self.total - 0.01:
                break
        return good

    def begin(self, enc):
        """Start (or continue) the encode with encoder `enc` ("backend codec"). Returns the offset (seconds) the
        encoder starts at. Parts made with another encoder are thrown away (they would not join)."""
        os.makedirs(self.folder, exist_ok=True)
        good = self.good_parts() if self.data.get("enc") == enc else []
        keep = {g[0] for g in good}
        for f in os.listdir(self.folder):
            if f.startswith("part_") and f not in keep:
                try:
                    os.remove(os.path.join(self.folder, f))
                except OSError:
                    pass
        parts = [{"file": n, "offset": a, "end": b} for n, a, b in good]
        self.offset = good[-1][2] if good else 0.0
        self.resumed_from = self.offset
        self.complete = bool(good) and self.offset >= self.total - 0.01
        if self.complete:
            parts[-1]["done"] = True
        else:
            n = max([int(m.group(1)) for m in (re.match(r"part_(\d+)", g[0]) for g in good) if m] + [0]) + 1
            self.part = "part_%03d.mp4" % n
            parts.append({"file": self.part, "offset": self.offset, "end": None})
        self._save(enc=enc, parts=parts, status="running", started=time.time())
        return self.offset

    def output_args(self):
        """FFmpeg output options for this run, in place of "-t TOTAL -movflags +faststart OUTFILE": start at the
        offset, and write a fragmented MP4 (stays readable when the PC turns off mid-way)."""
        args = []
        if self.offset > 0:
            args += ["-ss", "%.6f" % self.offset]
        args += ["-t", "%.6f" % max(0.05, self.total - self.offset),
                 "-movflags", "+frag_keyframe+empty_moov+default_base_moof+negative_cts_offsets", "-f", "mp4",
                 os.path.join(self.folder, self.part)]
        return args

    def part_path(self):
        return os.path.join(self.folder, self.part) if self.part else ""

    def encoded(self):
        """The encoder finished this run without an error."""
        parts = self.data.get("parts") or []
        if parts:
            parts[-1]["done"] = True
        self._save(parts=parts, status="encoded")

    def progress_done(self):
        """Seconds already safe in finished parts (for the "stopped at" line)."""
        g = self.good_parts()
        return g[-1][2] if g else 0.0

    def join(self, out, timeout=None):
        """Put the parts together into `out` without encoding again (+faststart). RuntimeError when FFmpeg fails."""
        good = self.good_parts()
        if not good:
            raise RuntimeError("Export parts missing in %s" % self.folder)
        if good[-1][2] < self.total - 2.5:
            raise RuntimeError("Export parts end at %.1f s of %.1f s" % (good[-1][2], self.total))
        d = os.path.dirname(os.path.abspath(out))
        if d:
            os.makedirs(d, exist_ok=True)
        base = [tool("ffmpeg"), "-nostdin", "-y", "-v", "error"]
        if len(good) == 1:
            cmd = base + ["-i", os.path.join(self.folder, good[0][0])]
        else:
            lst = os.path.join(self.folder, "join.txt")
            with open(lst, "w", encoding="utf-8") as fh:
                fh.write("ffconcat version 1.0\n")
                for i, (name, a, b) in enumerate(good):
                    fh.write("file '%s'\n" % name)   # a name only: the list sits next to the parts
                    if i + 1 < len(good):
                        fh.write("outpoint %.6f\n" % (b - a))
            cmd = base + ["-f", "concat", "-safe", "0", "-i", lst]
        cmd += ["-map", "0", "-c", "copy", "-movflags", "+faststart", out]
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NOWIN)
        if r.returncode != 0:
            raise RuntimeError("Joining the export parts failed: " + r.stderr.decode("utf-8", "replace")[-400:])
        return out

    def failed(self):
        """The encode stopped with an error: keep the parts, so trying again continues."""
        if os.path.isdir(self.folder):
            try:
                self._save(status="stopped")
            except OSError:
                pass

    def discard(self):
        shutil.rmtree(self.folder, ignore_errors=True)


# ---------------------------------------------------------------------------- whole folder
def jobs(root=None):
    """Unfinished exports on this PC: [{"key", "name", "out", "done", "total", "updated", "status"}], newest first.
    A job whose MrCaptions is still running is left out."""
    root = root or RESUME_DIR
    out = []
    try:
        names = os.listdir(root)
    except OSError:
        return out
    for k in names:
        j = ResumeJob(k, 0, root=root)
        d = j.data
        if not d or d.get("status") not in ("running", "stopped", "encoded"):
            continue
        if d.get("status") == "running" and d.get("pid") != os.getpid() and _alive(d.get("pid")):
            continue
        j.total = float(d.get("total") or 0)
        done = j.progress_done()
        if done <= 0:
            continue
        out.append({"key": k, "name": d.get("name") or "video", "out": d.get("out", ""), "done": done,
                    "total": j.total, "updated": float(d.get("updated") or 0), "status": d.get("status")})
    out.sort(key=lambda x: -x["updated"])
    return out


def drop_others(out, key, root=None):
    """A new export to the same file with other settings (or an edited project): the old unfinished job for that
    file can never be used again, so its parts are deleted now instead of in a week."""
    root = root or RESUME_DIR
    want = os.path.normcase(os.path.abspath(out or ""))
    try:
        names = os.listdir(root)
    except OSError:
        return 0
    n = 0
    for k in names:
        if k == key:
            continue
        j = ResumeJob(k, 0, root=root)
        if j.data and os.path.normcase(os.path.abspath(j.data.get("out") or "")) == want \
                and not (j.data.get("status") == "running" and j.data.get("pid") != os.getpid()
                         and _alive(j.data.get("pid"))):
            j.discard()
            n += 1
    return n


def cleanup(root=None, keep_days=KEEP_DAYS, now=None):
    """Delete unfinished jobs nobody came back to. Returns how many were deleted."""
    root = root or RESUME_DIR
    now = now or time.time()
    n = 0
    try:
        names = os.listdir(root)
    except OSError:
        return 0
    for k in names:
        p = os.path.join(root, k)
        if not os.path.isdir(p):
            continue
        try:
            age = now - max(os.path.getmtime(os.path.join(p, f)) for f in os.listdir(p) or ["."])
        except (OSError, ValueError):
            age = now - os.path.getmtime(p)
        if age > keep_days * 86400:
            shutil.rmtree(p, ignore_errors=True)
            n += 1
    return n


def notice(root=None):
    """One plain line about the newest unfinished export, for the editor to show on start, or ""."""
    js = jobs(root)
    if not js:
        return ""
    j = js[0]
    return ("Your last export (%s) stopped at %s of %s. Export it again with the same settings and it continues "
            "from %s." % (j["name"], fmt_time(j["done"]), fmt_time(j["total"]), fmt_time(j["done"])))


def wanted(total, enabled=None):
    """Write this export so it can continue after a power cut? Only long ones, while the setting is on."""
    on = ENABLED if enabled is None else enabled
    return bool(on) and float(total or 0) >= MIN_SECONDS
