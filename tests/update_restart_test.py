"""The Update button's last step: MrCaptions must really close so the updater can copy the patch and start the new
version. Runs without a window: python tests/update_restart_test.py  (on Windows it also checks the PowerShell
script with PowerShell's own parser)."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import types
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if importlib.util.find_spec("PySide6") is None:  # Linux test box without Qt: ui_update only needs the names
    class _Any(mock.MagicMock):
        pass
    for name in ("PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets"):
        sys.modules[name] = _Any(name=name)

from acs import updater  # noqa: E402
from acs import ui_update  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


# 1. install_and_quit: saves, starts the updater, marks the window so closeEvent can't go back to Home, closes, quits
calls = []


class Win:
    def flush_save(self):
        calls.append("save")

    def close(self):
        calls.append("close:%s:%s:%s" % (self._updating, self._exiting_app, self._dirty))


app = mock.MagicMock()
w = Win()
w._dirty = True
with mock.patch.object(updater, "install_and_restart", lambda d: calls.append("updater:" + d)), \
        mock.patch.object(ui_update.threading, "Timer") as timer, \
        mock.patch.dict(sys.modules, {"PySide6.QtWidgets": types.SimpleNamespace(
            QApplication=types.SimpleNamespace(instance=lambda: app))}):
    ui_update.install_and_quit(w, r"C:\x\new")
check(calls == ["save", r"updater:C:\x\new", "close:True:True:False"], "order: save, updater, close (%s)" % calls)
check(app.quit.called, "app quit asked")
check(timer.called and timer.call_args[0][0] <= 30 and timer.return_value.start.called,
      "safety timer that ends the process is started")
check(timer.return_value.daemon is True, "safety timer is a daemon thread")

# 2. closeEvent: an open project must not stop the quit while updating
src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "acs", "ui.py"),
           encoding="utf-8").read()
ce = src[src.index("    def closeEvent(self, e):\n        # The updater"):]
ce = ce[:ce.index("\n    def ", 10)] if "\n    def " in ce[10:] else ce
check(ce.count("not updating and") == 2, "closeEvent skips Home / Save question while updating")

# 3. the PowerShell that applies a patch
root = r"C:\Users\O'Neil\AppData\Local\Programs\MrCaptions"
new = r"C:\Users\O'Neil\AppData\Local\Programs\MrCaptions\temp\update\new"
ps = updater.patch_script(new, root, 4321, "v1.4.5:99:2026-12-21T00:00:00Z")
check("O''Neil" in ps and "O'Neil" not in ps.replace("O''Neil", ""), "single quotes in paths are doubled")
check('"' not in ps, "no double quotes (they would break the -Command argument)")
check("Stop-Process -Id 4321 -Force" in ps, "an old app that hangs is ended")
check(ps.index("WaitForExit") < ps.index("robocopy") < ps.index("Start-Process"), "wait, copy, then start")
check(ps.count("Start-Process -FilePath") == 2, "start is tried twice")
check(os.path.join("userdata", "update.log") in ps, "steps are written to userdata\\update.log")
if os.name == "nt":
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "s.ps1")
        open(f, "w", encoding="utf-8").write(ps)
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "$e=$null;[System.Management.Automation.Language.Parser]::ParseFile('%s',[ref]$null,"
                            "[ref]$e)|Out-Null;$e.Count" % f], capture_output=True, text=True)
        check(r.stdout.strip() == "0", "PowerShell parses the script (%s %s)" % (r.stdout.strip(), r.stderr[-200:]))

    # 4. really run it: a stand-in "old app" that stays open is ended, files copied, the new exe started
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:  # the started exe may still be closing
        app_dir = os.path.join(d, "app O'Neil")
        upd = os.path.join(d, "upd")
        os.makedirs(os.path.join(app_dir, "userdata"))
        os.makedirs(upd)
        open(os.path.join(upd, "new.txt"), "w").write("new")
        # the "new MrCaptions.exe": any small program that starts and ends (where.exe)
        import shutil
        shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "where.exe"), os.path.join(upd, "MrCaptions.exe"))
        old = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
        s = updater.patch_script(upd, app_dir, old.pid, "key1").replace("60000", "3000")
        p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", s], timeout=120)
        check(old.poll() is not None, "old app that stayed open was ended")
        check(os.path.isfile(os.path.join(app_dir, "new.txt")), "patch files copied")
        pid_txt = os.path.join(app_dir, "patch_id.txt")
        check(os.path.isfile(pid_txt) and "key1" in open(pid_txt, encoding="utf-8-sig").read(), "patch_id.txt written")
        log = open(os.path.join(app_dir, "userdata", "update.log"), encoding="utf-8-sig").read()
        print(log)
        check("new version started" in log, "new exe started")

# a slow or broken internet at startup: the update check stays quiet (no traceback), other errors still show
import ssl  # noqa: E402
import urllib.error  # noqa: E402
check(updater.is_network_error(urllib.error.URLError(ssl.SSLError("_ssl.c:993: The handshake operation timed out"))),
      "SSL handshake timeout counts as no internet")
check(updater.is_network_error(TimeoutError()) and updater.is_network_error(ConnectionResetError()),
      "timeout and dropped connection count as no internet")
check(not updater.is_network_error(ValueError("bad json")), "a real bug is not hidden")

print("update_restart_test: %d failed" % fails)
sys.exit(1 if fails else 0)
