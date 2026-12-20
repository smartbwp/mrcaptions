"""Free disk space checks, and one clear "disk full" error for export and voice-over generation.

A full drive used to surface as raw "[Errno 28] No space left on device" text, an FFmpeg error dump, or
"output file missing or empty", and was reported to PostHog as a crash. Now:
  * before a job starts, check_space() compares the free space on each drive the job writes to with an
    estimate of what it needs, and raises DiskFullError(precheck=True) with the drive and the amount;
  * when a drive fills mid-job anyway, the job converts the error with is_disk_full() / DiskFullError,
    removes its half-written files, and the UI shows the same kind of message.
"""
import errno
import os
import shutil
import time

MB = 1024 ** 2
GB = 1024 ** 3

# Windows: ERROR_HANDLE_DISK_FULL (39), ERROR_DISK_FULL (112)
_WIN_FULL = (39, 112)
_TEXT_MARKERS = (
    "no space left on device",
    "not enough space on the disk",
    "there is not enough space",
    "disk full",
    "disk is full",
    "errno 28",
    "enospc",
    # our own DiskFullError messages
    "not enough free space on drive",
    "ran out of space while",
)


def human(n):
    """1.2 GB / 350 MB, for messages."""
    n = max(0, int(n or 0))
    if n >= GB:
        return "%.1f GB" % (n / GB)
    return "%d MB" % max(1, round(n / MB))


def _existing(path):
    """The nearest folder of `path` that exists (the output file and its folder may not exist yet)."""
    p = os.path.abspath(path or os.getcwd())
    while p and not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    if os.path.isfile(p):
        p = os.path.dirname(p) or p
    return p


def drive_of(path):
    """What the user calls the drive: "C:" on Windows (or the \\\\server\\share), the mount point elsewhere."""
    p = _existing(path)
    drv = os.path.splitdrive(p)[0]
    if drv:
        return drv.upper() if len(drv) == 2 else drv
    while p and not os.path.ismount(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return p or "/"


def _drive_key(path):
    p = _existing(path)
    drv = os.path.splitdrive(p)[0]
    if drv:
        return drv.lower()
    try:
        return os.stat(p).st_dev
    except OSError:
        return p


def free_bytes(path):
    """Free bytes on the drive holding `path`, or None when it can't be read."""
    try:
        return shutil.disk_usage(_existing(path)).free
    except OSError:
        return None


def is_disk_full(obj):
    """True for an OSError with ENOSPC / Windows disk-full codes (anywhere in the exception chain), or for
    text (an exception message or FFmpeg stderr) that says the disk is full."""
    if obj is None:
        return False
    if isinstance(obj, DiskFullError):
        return True
    if isinstance(obj, BaseException):
        seen = set()
        e = obj
        while e is not None and id(e) not in seen:
            seen.add(id(e))
            if isinstance(e, DiskFullError):
                return True
            if isinstance(e, OSError) and (e.errno == errno.ENOSPC or getattr(e, "winerror", None) in _WIN_FULL):
                return True
            if is_disk_full(str(e)):
                return True
            e = e.__cause__ or e.__context__
        return False
    low = str(obj).lower()
    return any(m in low for m in _TEXT_MARKERS)


_JOB = {
    "export": ("export this video", "exporting", "export"),
    "voice": ("make this voice-over", "making the voice-over", "voice-over"),
}


class DiskFullError(RuntimeError):
    """A drive is (or would be) too full for the job. The message is the one shown to the user."""

    def __init__(self, drive, needed=None, free=None, precheck=False, job="export", hint=""):
        self.drive = drive
        self.hint = hint
        self.needed = needed
        self.free = free
        self.precheck = precheck
        self.job = job
        super().__init__(self.friendly())

    def friendly(self):
        todo, doing, _ = _JOB.get(self.job, _JOB["export"])
        tip = ("Free up space on %s (empty the Recycle Bin, delete old exports or downloads), "
               "or choose a folder on another drive." % self.drive)
        if self.precheck and self.needed:
            free = self.free if self.free is not None else 0
            msg = ("Not enough free space on drive %s to %s. It needs about %s, and only %s is free."
                   % (self.drive, todo, human(self.needed), human(free)))
            return " ".join(x for x in (msg, self.hint, tip) if x)
        return ("Drive %s ran out of space while %s, so it stopped. The half-written files were removed. %s"
                % (self.drive, doing, tip))


def check_space(needs, job="export", reserve=200 * MB, hint=""):
    """needs: [(path, bytes), ...]. Needs on the same drive add up. Raises DiskFullError(precheck=True) for the
    first drive whose free space is below its need plus `reserve` (Windows and other apps need room too).
    A drive whose free space can't be read is not blocked."""
    by_drive = {}
    for path, n in needs:
        if not path or not n or n <= 0:
            continue
        k = _drive_key(path)
        ent = by_drive.setdefault(k, [path, 0])
        ent[1] += int(n)
    for path, n in by_drive.values():
        free = free_bytes(path)
        if free is None:
            continue
        need = n + reserve
        if free < need:
            raise DiskFullError(drive_of(path), needed=need, free=free, precheck=True, job=job, hint=hint)


def run_guarded(fn, needs, partials=(), job="voice", reserve=50 * MB):
    """Run fn() after check_space(needs). If the drive fills while it runs, remove the job's half-written
    files (`partials`, only ones written since it started) and raise DiskFullError instead."""
    check_space(needs, job=job, reserve=reserve)
    t0 = time.time()
    try:
        return fn()
    except Exception as e:
        if isinstance(e, DiskFullError) or not is_disk_full(e):
            raise
        drive, free = tightest([p for p, _n in needs])  # before the clean-up gives space back
        for f in partials:
            remove_partial(f, t0)
        raise DiskFullError(drive, free=free, job=job) from e


def tightest(paths):
    """(drive, free bytes) of the path whose drive has the least free space: the one that most likely filled."""
    best = None
    for p in paths:
        if not p:
            continue
        f = free_bytes(p)
        if f is not None and (best is None or f < best[1]):
            best = (drive_of(p), f)
    return best or (drive_of(paths[0] if paths else None), None)


def remove_partial(path, since):
    """Delete a half-written output file, but only one this job wrote (modified at or after `since`)."""
    try:
        if path and os.path.isfile(path) and os.path.getmtime(path) >= since - 2.0:
            os.remove(path)
    except OSError:
        pass


def video_bytes(duration, W, H, fps, quality="high", compress=None, audio_kbps=None):
    """Expected size of an exported video (same model as the Export window's "Estimated Size")."""
    mbps = 8.0 * ((W * H * float(fps or 30)) / (1920 * 1080 * 30.0)) ** 0.75
    mbps *= 1.0 if quality == "high" else 0.55
    if compress:
        lvl = compress if compress in ("extreme", "normal", "low") else "normal"
        mbps *= {"extreme": 0.22, "normal": 0.33, "low": 0.52}[lvl]
        ab = {"extreme": 0.10, "normal": 0.13, "low": 0.16}[lvl]
    else:
        ab = 0.19
    if audio_kbps:
        ab = audio_kbps / 1000.0
    return int(max(0.0, float(duration or 0.0)) * (mbps + ab) / 8.0 * MB)


def voice_bytes(text, mp3=False):
    """Room a voice-over job needs: ~13 spoken characters a second, 24 kHz 16-bit WAV (or 192k MP3), and room
    for the temporary parts and the cloned/pitch-shifted copy made next to it."""
    secs = max(5.0, len(text or "") / 13.0)
    per_s = 24 * 1024 if mp3 else 48 * 1024
    return int(secs * per_s * 3)
