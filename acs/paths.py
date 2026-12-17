"""Where everything lives. Portable: all folders sit next to the exe (or the source folder)."""
import glob
import os
import shutil
import sys


def _root():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT = _root()
# the app's own files (fonts, ffmpeg, logo, licences) live in _internal next to the exe, so the main folder shows
# only MrCaptions.exe + models; older copies kept them next to the exe
DATA = getattr(sys, "_MEIPASS", ROOT)
if not os.path.isdir(os.path.join(DATA, "fonts")):
    DATA = ROOT
MODELS = os.path.join(ROOT, "models")
FONTS = os.path.join(DATA, "fonts")
BIN = os.path.join(DATA, "bin")
ASSETS = os.path.join(DATA, "assets")
GPU = os.path.join(ROOT, "gpu")
TEMP = os.path.join(ROOT, "temp")
PROJECTS = os.path.join(ROOT, "projects")  # every project, saved by itself while you work
USERDATA = os.path.join(ROOT, "userdata")  # settings, autosave (hidden folder; updates never touch it)
SETTINGS = os.path.join(USERDATA, "settings.json")

for _d in (MODELS, TEMP, USERDATA, PROJECTS):
    os.makedirs(_d, exist_ok=True)
_old = os.path.join(ROOT, "settings.json")  # v1.0.0 kept it next to the exe
if os.path.isfile(_old) and not os.path.isfile(SETTINGS):
    try:
        shutil.move(_old, SETTINGS)
    except OSError:
        SETTINGS = _old


def hide(path):
    """Hidden in Explorer (Windows): keeps the main folder tidy."""
    if os.name == "nt" and os.path.exists(path):
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x2)
        except Exception:
            pass


if getattr(sys, "frozen", False):
    hide(TEMP)
    hide(USERDATA)


def tool(name):
    """bin/ffmpeg.exe next to the app first, then the system PATH."""
    exe = name + (".exe" if os.name == "nt" else "")
    p = os.path.join(BIN, exe)
    if os.path.isfile(p):
        return p
    return shutil.which(name) or name


def setup_dll_dirs():
    """Make the optional NVIDIA GPU pack (gpu/ folder, or pip nvidia-* wheels in dev) findable."""
    dirs = []
    if os.path.isdir(GPU):
        dirs.append(GPU)
        dirs += [d for d in glob.glob(os.path.join(GPU, "*")) if os.path.isdir(d)]
    for sp in ([] if os.environ.get("ACS_NO_PIP_NVIDIA") else sys.path):
        nv = os.path.join(sp, "nvidia")
        if os.path.isdir(nv):
            dirs += glob.glob(os.path.join(nv, "*", "bin"))
    for d in dirs:
        try:
            os.add_dll_directory(d)
        except (OSError, AttributeError):
            pass
    if dirs:
        os.environ["PATH"] = os.pathsep.join(dirs) + os.pathsep + os.environ.get("PATH", "")
