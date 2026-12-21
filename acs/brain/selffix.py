"""Export and crash doctor.

The brain cannot (and must not) rewrite the app's own code on the user's PC. What it does instead:
  1. read why something failed and say it in plain words ("drive C: is full", "the file is open in another app");
  2. try the safe fixes it is allowed to make by itself (delete MrCaptions' own old preview/temp files, move temp work
     to the drive with most space, switch to the plain CPU encoder, lower the export size, pick a free file name);
  3. retry, at most a few times, and tell the user what it did;
  4. with the user's permission only, build a bug report with no file names, no user name and no captions.

Every fix here touches only MrCaptions' own temp/preview folders or export settings, never the user's videos.
"""
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field

try:
    from .. import diskspace as DS
except Exception:
    DS = None
try:
    from .. import fallback_manager as FM
except Exception:
    FM = None

MB = 1024 * 1024
MAX_AUTO_TRIES = 3


@dataclass
class Diagnosis:
    cause: str                  # disk_full | encoder | memory | file_locked | folder_locked | missing_input |
    #                             bad_input | unknown
    reason: str                 # plain words for the user
    fixes: list = field(default_factory=list)   # names of fixes to try, in order
    detail: str = ""            # short technical line (kept for the bug report)


def _out_of(exc, text, out_path=None):
    """The file the export was writing: given by the export dialog, or named by the exception."""
    if out_path:
        return out_path
    fn = getattr(exc, "filename", None)
    return str(fn) if fn else ""


def folder_writable(folder):
    """True when a file can be made in `folder` (it exists and isn't read-only)."""
    if not folder or not os.path.isdir(folder):
        return False
    probe = os.path.join(folder, ".mrc_write_test_%d" % os.getpid())
    try:
        with open(probe, "wb") as f:
            f.write(b"0")
        os.remove(probe)
        return True
    except OSError:
        return False


def writable_folder(avoid=""):
    """A folder MrCaptions can surely save an export in: Videos, Documents, the home folder, then temp."""
    home = os.path.expanduser("~")
    avoid = os.path.normcase(os.path.abspath(avoid)) if avoid else ""
    for c in (os.path.join(home, "Videos"), os.path.join(home, "Documents"), home, tempfile.gettempdir()):
        if c and os.path.normcase(os.path.abspath(c)) != avoid and folder_writable(c):
            return c
    return None


def diagnose(err_text="", exc=None, out_path=None):
    """Turn an FFmpeg stderr tail and/or an exception into a Diagnosis. `out_path` is the file being exported."""
    text = "%s\n%s" % (err_text or "", exc or "")
    low = text.lower()
    out = _out_of(exc, text, out_path)
    out_dir = os.path.dirname(out) if out else ""
    denied = ("permission denied" in low or "errno 13" in low or "read-only" in low or "access is denied" in low
              or isinstance(exc, PermissionError))
    missing = bool(out_path) and ("no such file or directory" in low or isinstance(exc, FileNotFoundError))
    if out_dir and (denied or missing) and not folder_writable(out_dir):
        return Diagnosis("folder_locked", "MrCaptions can't save in the folder %s (it is missing or read-only)."
                         % out_dir, ["other_folder"], _tail(text))
    full = DS.is_disk_full(exc) if (DS and exc is not None) else False
    if full or (DS and DS.is_disk_full(text)) or "no space left" in low:
        drive = getattr(exc, "drive", "") or _drive_in(text)
        where = ("Drive %s" % drive) if drive else "The drive"
        return Diagnosis("disk_full", "%s is full." % where, ["free_old_files", "move_temp"], _tail(text))
    if "permission denied" in low or "being used by another process" in low or "winerror 32" in low:
        return Diagnosis("file_locked", "The video file can't be saved. It may be open in another app, like a "
                         "video player.", ["new_name", "other_folder"], _tail(text))
    if isinstance(exc, MemoryError) or "out of memory" in low or "cannot allocate memory" in low or "enomem" in low or "memoryerror" in low:
        return Diagnosis("memory", "The PC ran out of memory while exporting.", ["lower_size", "cpu_encoder"],
                         _tail(text))
    if "no such file or directory" in low or "does not exist" in low:
        return Diagnosis("missing_input", "A video or audio file used in the project was moved or deleted.",
                         [], _tail(text))
    if "invalid data found" in low or "moov atom not found" in low or "error while decoding" in low:
        return Diagnosis("bad_input", "One of the files in the project is damaged or only half-downloaded.",
                         [], _tail(text))
    enc = FM.classify_error(text) if FM else "FFmpeg encoder error"
    if enc != "FFmpeg encoder error" or any(k in low for k in ("nvenc", "qsv", "amf", "cuda", "hwaccel")):
        return Diagnosis("encoder", "The graphics card's video encoder failed (%s)." % enc, ["cpu_encoder"],
                         _tail(text))
    return Diagnosis("unknown", "The export stopped for a reason the brain does not know yet.",
                     ["cpu_encoder", "lower_size"], _tail(text))


def _drive_in(text):
    m = re.search(r"\b([A-Za-z]):[\\/]", text or "")
    return (m.group(1).upper() + ":") if m else ""


def _tail(text, n=400):
    return (text or "").strip()[-n:]


# ---------------------------------------------------------------------------- safe fixes
def free_old_files(folders, older_than=6 * 3600, keep=(), now=None):
    """Delete files older than `older_than` seconds in MrCaptions' own temp/preview folders (never anything else).
    Returns (files_deleted, bytes_freed)."""
    now = now or time.time()
    keep = {os.path.normcase(os.path.abspath(k)) for k in keep if k}
    n = freed = 0
    for folder in folders:
        if not folder or not os.path.isdir(folder):
            continue
        for root, _dirs, files in os.walk(folder):
            for f in files:
                p = os.path.join(root, f)
                if os.path.normcase(os.path.abspath(p)) in keep:
                    continue
                try:
                    st = os.stat(p)
                    if now - st.st_mtime < older_than:
                        continue
                    os.remove(p)
                    n += 1
                    freed += st.st_size
                except OSError:
                    continue
    return n, freed


def roomiest_folder(candidates, need=0):
    """Of the candidate folders (on different drives), the one with the most free space, if it has `need` bytes."""
    best, best_free = None, -1
    for c in candidates:
        if not c:
            continue
        try:
            os.makedirs(c, exist_ok=True)
            free = shutil.disk_usage(c).free
        except OSError:
            continue
        if free > best_free:
            best, best_free = c, free
    return best if best_free >= need else None


def free_name(path):
    """`video.mp4` -> `video (2).mp4` (first name not taken)."""
    base, ext = os.path.splitext(path)
    base = re.sub(r" \(\d+\)$", "", base)
    for i in range(2, 1000):
        p = "%s (%d)%s" % (base, i, ext)
        if not os.path.exists(p):
            return p
    return "%s_%d%s" % (base, int(time.time()), ext)


def retry_settings(diag, export, attempt):
    """Changes to the export settings for retry number `attempt` (1-based). `export` is the export settings dict
    ({"w", "h", "encoder", "path", ...}); returns a new dict, or None when there is nothing safe left to try."""
    if attempt > MAX_AUTO_TRIES:
        return None
    new = dict(export)
    key = "path" if "path" in new or "out" not in new else "out"   # the export file, under either name
    tried = list(export.get("_tried", []))
    for fix in diag.fixes:
        if fix in tried:
            continue
        if fix == "cpu_encoder" and new.get("encoder") not in (None, "", "libx264", "cpu"):
            new["encoder"] = "libx264"
        elif fix == "lower_size" and int(new.get("h") or 0) > 720:
            w, h = int(new.get("w") or 0), int(new["h"])
            new["h"] = 720
            new["w"] = int(round(w * 720.0 / h / 2) * 2) if w else 0
        elif fix == "new_name" and new.get(key):
            new[key] = free_name(new[key])
        elif fix == "other_folder" and new.get(key) and writable_folder(os.path.dirname(new[key])):
            p = os.path.join(writable_folder(os.path.dirname(new[key])),
                             os.path.basename(new[key]) or "MrCaptions export.mp4")
            new[key] = free_name(p) if os.path.exists(p) else p
        elif fix in ("free_old_files", "move_temp"):
            pass  # done by the caller with free_old_files / roomiest_folder; the retry itself changes nothing
        else:
            tried.append(fix)
            continue
        tried.append(fix)
        new["_tried"] = tried
        new["_fix"] = fix
        return new
    return None


def fix_words(fix, info=None):
    """Plain words for a fix that was done, for the "brain fixed it" box."""
    info = info or {}
    return {
        "free_old_files": "Deleted %s of old MrCaptions preview files" % _human(info.get("freed", 0)),
        "move_temp": "Moved temporary files to drive %s" % (info.get("drive") or "with more space"),
        "cpu_encoder": "Switched to the safe CPU encoder",
        "lower_size": "Lowered the export size to 720p",
        "new_name": "Saved under a new name: %s" % os.path.basename(info.get("path", "")),
        "other_folder": "Saving in %s instead" % os.path.dirname(info.get("path", "")),
    }.get(fix, fix)


def _human(n):
    if DS:
        try:
            return DS.human(n)
        except Exception:
            pass
    return "%.1f GB" % (n / 1024.0 ** 3) if n >= 1024 ** 3 else "%d MB" % (n // MB)


# ---------------------------------------------------------------------------- bug report (opt-in)
_PATH_RE = re.compile(r"([A-Za-z]:[\\/][^\s\"']+|/(?:home|Users|tmp|mnt)/[^\s\"']+)")


def scrub(text):
    """Remove file paths (which carry user names and video names) from technical text."""
    return _PATH_RE.sub("<path>", text or "")


def bug_report(diag, fixes_done=(), version="", extra=None):
    """What would be sent if the user agrees. No paths, no captions, no project content."""
    rep = {"cause": diag.cause, "detail": scrub(diag.detail)[-400:], "fixes": list(fixes_done),
           "version": version}
    for k, v in (extra or {}).items():
        if isinstance(v, (int, float, bool)) or (isinstance(v, str) and len(v) < 60):
            rep[k] = scrub(v) if isinstance(v, str) else v
    return rep


def may_send_report(settings, asked_yes=False):
    """brain_bug_reports: "ask" (default) -> only after the user said yes in the box; "always"; "never"."""
    pref = (settings or {}).get("brain_bug_reports", "ask")
    if pref == "never":
        return False
    if pref == "always":
        return True
    return bool(asked_yes)


def send_report(report, settings, asked_yes=False):
    """Send through the app's existing error tracking, only when allowed. Returns True when sent."""
    if not may_send_report(settings, asked_yes):
        return False
    try:
        from .. import telemetry
        telemetry.capture("brain_bug_report", report)
        return True
    except Exception:
        return False
