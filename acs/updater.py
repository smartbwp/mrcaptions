"""Updates from the public GitHub repo's latest Release. Never blocks startup: the check runs in a background thread
with a short timeout and stays silent when offline. Models, gpu\\, settings, user templates and temp\\ are kept."""
import datetime
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.request
import zipfile

from . import GITHUB_REPO, __version__
from .paths import ROOT, TEMP

API = "https://api.github.com/repos/%s/releases/latest" % GITHUB_REPO
KEEP = ["projects", "userdata", "voice", "models", "gpu", "temp", "broll", "sounds"]
KEEP_FILES = ["settings.json", "user_templates.json"]


def _ver(s):
    return tuple(int(x) for x in re.findall(r"\d+", s or "")[:3]) or (0,)


def frozen():
    return bool(getattr(sys, "frozen", False))


def _iso_ts(s):
    try:
        return datetime.datetime.fromisoformat((s or "").replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def _ssl_ctx():
    """Use certifi CA bundle so frozen PyInstaller builds on Windows never fail with CERTIFICATE_VERIFY_FAILED."""
    try:
        import certifi
        ca = certifi.where()
        if os.path.isfile(ca):
            return ssl.create_default_context(cafile=ca)
    except Exception:
        pass
    return ssl.create_default_context()


def is_network_error(e):
    """True for a failure of the internet itself (no connection, timeout, SSL handshake): the update check then
    just stays quiet and tries again later."""
    import socket
    import ssl
    import urllib.error
    if isinstance(e, urllib.error.HTTPError):
        return e.code >= 500 or e.code in (403, 429)
    return isinstance(e, (urllib.error.URLError, socket.timeout, TimeoutError, ssl.SSLError, ConnectionError,
                          OSError))


def check(timeout=6):
    """None when up to date / offline, else dict(version, notes, url, size, page)."""
    req = urllib.request.Request(API, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "MrCaptions-updater"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as r:
        rel = json.load(r)
    tag = rel.get("tag_name", "")
    assets = rel.get("assets", [])
    # Prefer tiny delta patch zip (~5-10 MB) over the full 700+ MB installer
    asset = (next((a for a in assets if re.match(r"mrcaptions-patch-.*\.zip$", a["name"].lower())), None)
             or next((a for a in assets if re.match(r"mrcaptions-setup-.*\.exe$", a["name"].lower())), None)
             or next((a for a in assets if a["name"].lower().endswith("-portable.zip")), None))
    is_patch = bool(asset and re.match(r"mrcaptions-patch-.*\.zip$", asset["name"].lower()))
    patch_key = "%s:%s:%s" % (tag, asset.get("id", ""), asset.get("updated_at", "")) if asset else ""

    cmp_new = _ver(tag) > _ver(__version__)
    if not cmp_new:
        if _ver(tag) < _ver(__version__) or not is_patch:
            return None
        # Same version: notify only if a newer mini-patch zip was uploaded after this exe was built/patched
        pid_file = os.path.join(ROOT, "patch_id.txt")
        cur_key = open(pid_file, encoding="utf-8").read().strip() if os.path.isfile(pid_file) else ""
        if cur_key == patch_key:
            return None
        exe_ts = os.path.getmtime(sys.executable) if frozen() and os.path.exists(sys.executable) else 0.0
        if _iso_ts(asset.get("updated_at")) <= exe_ts + 120:
            return None

    ver_label = tag.lstrip("v") + (" (patch)" if not cmp_new else "")
    return {"version": ver_label, "notes": (rel.get("body") or "").strip(), "page": rel.get("html_url"),
            "url": asset and asset["browser_download_url"], "size": asset and asset["size"],
            "patch": is_patch, "patch_key": patch_key}


def download(info, on_progress=None, cancel=None):
    """Download + unpack the release zip into temp\\update\\. Returns the folder holding MrCaptions.exe."""
    import shutil
    work = os.path.join(TEMP, "update")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    setup = info["url"].lower().endswith(".exe")
    zp = os.path.join(work, "MrCaptions-Setup.exe" if setup else "update.zip")
    req = urllib.request.Request(info["url"], headers={"User-Agent": "MrCaptions-updater"})
    got, total = 0, float(info.get("size") or 1)
    with urllib.request.urlopen(req, timeout=60, context=_ssl_ctx()) as r, open(zp, "wb") as f:
        while True:
            if cancel is not None and cancel.is_set():
                raise RuntimeError("Cancelled")
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            got += len(b)
            if on_progress:
                on_progress(min(1.0, got / total))
    if setup:
        if got < 1e6:
            raise RuntimeError("The update download was cut off - try again")
        return zp
    out = os.path.join(work, "new")
    with zipfile.ZipFile(zp) as z:
        for m in z.namelist():  # refuse paths that would leave the folder
            if m.startswith(("/", "\\")) or ".." in m.replace("\\", "/").split("/"):
                raise RuntimeError("Bad file in update zip: " + m)
        z.extractall(out)
    os.remove(zp)
    if info.get("patch") or "patch" in os.path.basename(info["url"]).lower():
        for r, _, fs in os.walk(out):
            if "MrCaptions.exe" in fs:
                with open(os.path.join(r, ".patch"), "w", encoding="utf-8") as pf:
                    pf.write(info.get("patch_key", ""))
                return r
    for r, _, fs in os.walk(out):
        if "MrCaptions.exe" in fs:
            return r
    raise RuntimeError("MrCaptions.exe not found in the update")


def _spawn_detached(cmd, base_flags, cwd=None):
    """Spawn an updater/relaunch process detached from the Windows Job Object (CREATE_BREAKAWAY_FROM_JOB)
    so it survives when MrCaptions.exe exits to let the patch copy itself over."""
    breakaway = 0x01000000 if os.name == "nt" else 0
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if cwd:
        kw["cwd"] = cwd
    try:
        return subprocess.Popen(cmd, creationflags=base_flags | breakaway, **kw)
    except OSError:
        return subprocess.Popen(cmd, creationflags=base_flags, **kw)


def _let_updater_outlive_app():
    """MrCaptions puts itself in a Windows Job Object that ends every child process when the app closes (so no
    ffmpeg.exe is left running). The updater must outlive the app. It asks Windows to leave that job
    (CREATE_BREAKAWAY_FROM_JOB), but when MrCaptions was started from inside another job that refuses that, the
    updater stayed in the job and was killed together with the old app: no copy, no new start. So before the
    updater starts, the job stops ending its processes (ffmpeg children are still stopped when the app quits)."""
    if os.name != "nt":
        return
    try:
        from . import main as _main
        _main.release_job_guard()
    except Exception:
        pass


def _ps_quote(s):
    return s.replace("'", "''")


def patch_script(new_dir, root, pid, pkey):
    """The PowerShell lines that apply a patch zip: wait for the old app (end it if it hangs), copy the new files
    over it, then start the new version. Each step goes to userdata\\update.log."""
    q = _ps_quote
    log = q(os.path.join(root, "userdata", "update.log"))
    exe = q(os.path.join(root, "MrCaptions.exe"))
    return (
        "$ErrorActionPreference='Continue';"
        "function L($m){try{Add-Content -Path '%(log)s' -Value ((Get-Date -Format s)+' '+$m) -Encoding UTF8}catch{}};"
        "L 'patch: waiting for the old app (pid %(pid)d) to close';"
        "$p=Get-Process -Id %(pid)d -ErrorAction SilentlyContinue;"
        "if($p){if(-not $p.WaitForExit(60000)){L 'patch: old app still open after 60 s, ending it';"
        "Stop-Process -Id %(pid)d -Force -ErrorAction SilentlyContinue;$p.WaitForExit(15000)|Out-Null}};"
        "Start-Sleep -Milliseconds 700;"
        "robocopy '%(src)s' '%(root)s' /E /R:10 /W:1 /NP /XF .patch | Out-Null;$rc=$LASTEXITCODE;"
        "L ('patch: robocopy exit '+$rc);"
        "if($rc -lt 8){Set-Content -Path '%(pidf)s' -Value '%(pkey)s' -Encoding UTF8};"
        "try{Start-Process -FilePath '%(exe)s' -WorkingDirectory '%(root)s' -ErrorAction Stop;L 'patch: new version started'}"
        "catch{L ('patch: start failed, trying again: '+$_);Start-Sleep 2;"
        "try{Start-Process -FilePath '%(exe)s' -WorkingDirectory '%(root)s' -ErrorAction Stop;L 'patch: new version started'}"
        "catch{L ('patch: start failed: '+$_)}}"
    ) % dict(log=log, pid=int(pid), src=q(new_dir), root=q(root), pidf=q(os.path.join(root, "patch_id.txt")),
             pkey=q(pkey), exe=exe)


def install_and_restart(new_dir):
    """Start the NEW MrCaptions.exe (still in temp\\update) with --apply-update: it waits until this app has closed,
    copies itself over the app folder (keeping the user's data) and starts the updated app. No .bat, no console
    window (an old .bat could hang forever on a pipe). The caller must quit the app right after.
    new_dir may also be the downloaded installer: it runs silently into this same folder (data kept: the installer
    only writes the app's own files) and opens the updated app when done (/RELAUNCH)."""
    _let_updater_outlive_app()
    if new_dir.lower().endswith(".exe"):
        _spawn_detached([new_dir, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                         "/RELAUNCH", "/DIR=" + ROOT], 0x00000008 | 0x00000200, cwd=os.path.dirname(new_dir))
        return
    pf = os.path.join(new_dir, ".patch")
    if os.path.isfile(pf):
        pkey = open(pf, encoding="utf-8").read().strip()
        ps = patch_script(new_dir, ROOT, os.getpid(), pkey)
        _spawn_detached(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                         "-Command", ps], 0x08000000 | 0x00000200)
        return
    exe = os.path.join(new_dir, "MrCaptions.exe")
    _spawn_detached([exe, "--apply-update", ROOT, str(os.getpid())], 0x00000008 | 0x00000200, cwd=new_dir)


def _wait_pid(pid, timeout=60):
    """Wait until process `pid` has ended (Windows). An old app that is still open after `timeout` is ended, so the
    copy over its files can't fail and the new version can start."""
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x00100001, False, int(pid))  # SYNCHRONIZE | PROCESS_TERMINATE
    if not h:
        h = k.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
    if not h:
        return  # already gone
    try:
        if k.WaitForSingleObject(h, int(timeout * 1000)) == 0x102:  # WAIT_TIMEOUT
            k.TerminateProcess(h, 1)
            k.WaitForSingleObject(h, 15000)
    finally:
        k.CloseHandle(h)


def apply_update(app, pid, log=print, patch=False):
    """Runs inside the new exe (from temp\\update\\new): copy the new files over `app`, then start it."""
    import time
    src = os.path.dirname(os.path.abspath(sys.executable))
    log("update: waiting for the old app (pid %s) to close" % pid)
    _wait_pid(pid)
    time.sleep(0.5)
    nowin = 0x08000000
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=nowin)
    for attempt in range(5):  # a virus scanner can hold a file for a moment
        if patch:
            # Delta patch: overlay only updated files without deleting unchanged DLLs/models
            r1 = 0
            r2 = subprocess.run(["robocopy", src, app, "/E", "/R:3", "/W:1", "/NP", "/XD"] + KEEP +
                                ["/XF", ".patch"] + KEEP_FILES, **quiet).returncode
        else:
            r1 = subprocess.run(["robocopy", os.path.join(src, "_internal"), os.path.join(app, "_internal"), "/MIR",
                                 "/R:3", "/W:1", "/NP"], **quiet).returncode
            r2 = subprocess.run(["robocopy", src, app, "/E", "/R:3", "/W:1", "/NP", "/XD", "_internal"] + KEEP +
                                ["/XF"] + KEEP_FILES, **quiet).returncode
        log("update: robocopy %s %s" % (r1, r2))
        if r1 < 8 and r2 < 8:  # robocopy: 0-7 = success
            break
        time.sleep(2)
    if patch:
        pf = os.path.join(src, ".patch")
        if os.path.isfile(pf):
            with open(os.path.join(app, "patch_id.txt"), "w", encoding="utf-8") as out_pf:
                out_pf.write(open(pf, encoding="utf-8").read().strip())
    _spawn_detached([os.path.join(app, "MrCaptions.exe")], 0x00000008 | 0x00000200, cwd=app)
    log("update: done, new version started")


def cleanup():
    """Remove what an update left in temp\\update (called when the app starts normally)."""
    import shutil
    work = os.path.join(TEMP, "update")
    if os.path.isdir(work) and not os.path.abspath(sys.executable).startswith(os.path.abspath(work)):
        shutil.rmtree(work, ignore_errors=True)
