"""MrCaptions - entry point."""
import glob
import os
import sys

from .paths import DATA, FONTS, ROOT, setup_dll_dirs

setup_dll_dirs()


_JOB = None
_JOB_LIMIT_MB = 0


def _tie_to_app(proc):
    """Windows: put an FFmpeg child in a job that closes with the app, so a crash, End task or a forced close
    never leaves FFmpeg (a proxy or an export) running and slowing the PC down. When the user sets an FFmpeg
    memory limit (Performance settings, env MRC_FF_MEM_MB), the same job caps each FFmpeg process at it."""
    global _JOB, _JOB_LIMIT_MB
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IOC(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

    class EXT(ctypes.Structure):
        _fields_ = [("Basic", BASIC), ("Io", IOC), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    try:
        lim = max(0, int(os.environ.get("MRC_FF_MEM_MB") or 0))
    except ValueError:
        lim = 0
    if _JOB is None:
        _JOB = 0
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        h = k32.CreateJobObjectW(None, None)
        if h:
            _JOB = h
            _JOB_LIMIT_MB = -1
    if _JOB and lim != _JOB_LIMIT_MB:
        info = EXT()
        info.Basic.LimitFlags = 0x2000 | (0x100 if lim else 0)  # KILL_ON_JOB_CLOSE | PROCESS_MEMORY
        info.ProcessMemoryLimit = lim * 1024 * 1024
        if k32.SetInformationJobObject(wintypes.HANDLE(_JOB), 9, ctypes.byref(info), ctypes.sizeof(info)):
            _JOB_LIMIT_MB = lim
    if _JOB and getattr(proc, "_handle", None):
        k32.AssignProcessToJobObject(wintypes.HANDLE(_JOB), wintypes.HANDLE(int(proc._handle)))


def _hide_child_consoles():
    """Windows: every console program started from the app (ffmpeg, PowerShell, nvidia-smi, and the `cmd /c ver`
    that Python's platform module runs when WMI is slow) gets no console window, so no small black windows
    flash up while the app runs. A call that asks for its own console or a detached process keeps it."""
    if os.name != "nt":
        return
    import subprocess
    if getattr(subprocess.Popen, "_mrc_nowin", False):
        return
    orig = subprocess.Popen.__init__

    def init(self, *a, **kw):
        cf = int(kw.get("creationflags") or 0)
        if not cf & (0x00000010 | 0x00000008):  # CREATE_NEW_CONSOLE / DETACHED_PROCESS
            kw["creationflags"] = cf | 0x08000000  # CREATE_NO_WINDOW
        orig(self, *a, **kw)
        try:
            args = a[0] if a else kw.get("args")
            exe = os.path.basename(str(args[0] if isinstance(args, (list, tuple)) else args).split('"')[0]).lower()
            if exe.startswith(("ffmpeg", "ffprobe")):
                _tie_to_app(self)
        except Exception:
            pass
    subprocess.Popen.__init__ = init
    subprocess.Popen._mrc_nowin = True


_hide_child_consoles()
os.environ.setdefault("QT_MEDIA_BACKEND", "ffmpeg")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtGui import QFont, QFontDatabase, QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from . import i18n  # noqa: E402
from .design_system import ACCENT_GREEN, ACCENT_GREEN_TINT, BG_CARD, BG_HOVER, BORDER, global_qss  # noqa: E402

QSS = global_qss() + f"""
QToolButton#menubtn::menu-indicator {{ image: none; width: 0; }}
QCheckBox::indicator {{ width: 15px; height: 15px; }}
QFrame#tabsep {{ background: {BORDER}; }}
QFrame#tabline {{ background: {BORDER}; }}
QLabel#h3 {{ font-size: 13px; font-weight: 700; color: #ffffff; padding-top: 6px; }}
QFrame#card {{ background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 10px; }}
QPushButton#emoji {{ font-size: 18px; padding: 0; background: {BG_CARD}; border-radius: 8px; }}
QPushButton#emoji:hover {{ background: {ACCENT_GREEN_TINT}; }}
QPushButton#rec {{ color: #ff6b6b; font-weight: 600; }}
QComboBox {{ combobox-popup: 0; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView::item {{ min-height: 24px; padding: 3px 8px; }}
QPushButton#create {{ font-size: 26px; font-weight: 700; color: #052e16; border: none; border-radius: 16px;
  background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #73CB98, stop:0.5 {ACCENT_GREEN}, stop:1 #358F5A); }}
QPushButton#create:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #8AD4A9, stop:0.5 #44B774, stop:1 {ACCENT_GREEN}); }}
QToolButton#tile {{ background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 12px; padding: 12px;
  font-size: 14px; text-align: left; }}
QToolButton#tile:hover {{ background: {ACCENT_GREEN_TINT}; border-color: {ACCENT_GREEN}; }}
QPushButton#nav {{ text-align: left; background: transparent; border: none; border-radius: 8px; padding: 9px 10px; font-size: 13.5px; }}
QPushButton#nav:hover {{ background: {BG_HOVER}; }}
QPushButton#nav:checked {{ background: {ACCENT_GREEN_TINT}; color: {ACCENT_GREEN}; font-weight: 700; }}
QPushButton#topicon {{ font-size: 16px; padding: 4px 10px; min-width: 22px; }}
QLabel#h2 {{ font-size: 18px; font-weight: 700; }}
QListWidget#projgrid::item {{ border-radius: 12px; padding: 6px; color: #ddd; }}
QPushButton#chip {{ background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 13px; padding: 4px 12px; color: #cbd5e1; }}
QPushButton#chip:hover {{ background: {BG_HOVER}; color: #fff; border-color: {ACCENT_GREEN}; }}
QPushButton#chip:checked {{ background: {ACCENT_GREEN_TINT}; border-color: {ACCENT_GREEN}; color: {ACCENT_GREEN}; font-weight: 600; }}
QListWidget#projgrid::item:hover {{ background: {BG_HOVER}; }}
QListWidget#projgrid::item:selected {{ background: {ACCENT_GREEN_TINT}; }}
"""


def selftest(args):
    """MrCaptions.exe --selftest <media> <out.mp4> [model] [lang] [template] : transcribe + burn, no window."""
    import json
    import time
    app = QApplication(sys.argv[:1])
    for f in glob.glob(os.path.join(FONTS, "*.ttf")):
        QFontDatabase.addApplicationFont(f)
    from . import captions, engine, exporter, media, templates
    from .render import resolve
    src, out = args[0], args[1]
    model = args[2] if len(args) > 2 else (engine.installed_models() or ["tiny"])[0]
    lang = args[3] if len(args) > 3 and args[3] != "auto" else None
    tid = args[4] if len(args) > 4 else "word_hormozi"
    log = open(os.path.splitext(out)[0] + "_selftest.log", "w", encoding="utf-8")
    t = time.time()
    nl = chr(10)
    try:
        words, info = engine.transcribe(src, model, language=lang, on_log=lambda m: log.write(m + nl))
        caps = captions.build_chunks(words)
        log.write("captions: %d  lang=%s  %.1fs" % (len(caps), info.language, time.time() - t) + nl)
        log.write(" | ".join(captions.text_of(c) for c in caps) + nl)
        open(os.path.splitext(out)[0] + ".srt", "w", encoding="utf-8-sig").write(captions.to_srt(caps))
        mi = media.probe(src)
        exporter.export_video(src, caps, resolve(templates.get(tid), {}), mi, out, canvas=(1080, 1920))
    except Exception:
        import traceback
        log.write("selftest FAILED " + traceback.format_exc() + nl)
        log.close()
        os._exit(1)  # don't wait for background workers of the failed job: the test result is in the log
    log.write("export ok %.1fs gpu=%s" % (time.time() - t, engine.gpu_status()) + nl)
    log.close()
    return 0


def _windowed_io():
    """The installed exe has no console: sys.stdout / sys.stderr are None, and any library that prints progress
    (model downloads) crashed with "'NoneType' object has no attribute 'write'". Send them to a log file instead,
    and log every unexpected error there too (userdata/mrcaptions.log) so problems can be found."""
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("TQDM_DISABLE", "1")
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        from .paths import USERDATA
        os.makedirs(USERDATA, exist_ok=True)
        path = os.path.join(USERDATA, "mrcaptions.log")
        if os.path.isfile(path) and os.path.getsize(path) > 2_000_000:
            os.replace(path, path + ".old")
        log = open(path, "a", encoding="utf-8", buffering=1)
    except Exception:
        log = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = log
    if sys.stderr is None:
        sys.stderr = log
    import time
    import traceback
    from . import __version__
    from .feature_check import build_id
    log.write("\n=== MrCaptions %s (build %s) start %s ===\n" % (__version__, build_id(), time.strftime("%Y-%m-%d %H:%M:%S")))

    def hook(t, v, tb):
        log.write("ERROR %s\n%s\n" % (time.strftime("%H:%M:%S"), "".join(traceback.format_exception(t, v, tb))))
    sys.excepthook = hook


def switch_qss():
    """Check boxes drawn as on / off switches (two small pictures made once in the user's data folder)."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter
    from .paths import USERDATA
    d = os.path.join(USERDATA, "ui")
    try:
        os.makedirs(d, exist_ok=True)
        for name, on, en in (("sw_on", True, True), ("sw_off", False, True), ("sw_on_dis", True, False),
                             ("sw_off_dis", False, False), ("sw_mid", None, True)):
            f = os.path.join(d, name + ".png")
            if os.path.isfile(f):
                continue
            im = QImage(68, 40, QImage.Format_ARGB32_Premultiplied)  # drawn at 2x
            im.fill(0)
            p = QPainter(im)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setOpacity(1.0 if en else 0.45)
            p.setBrush(QColor("#2B764A" if on is None else ("#5DC387" if on else "#4a4a4a")))
            p.drawRoundedRect(QRectF(2, 4, 64, 32), 16, 16)
            p.setBrush(QColor("#0d0d0d" if on else "#d9d9d9"))
            p.drawEllipse(QRectF(23 if on is None else (38 if on else 8), 9, 22, 22))  # mixed: knob in the middle
            p.end()
            im.save(f)
        u = d.replace("\\", "/")
        return ("\nQCheckBox::indicator { width: 34px; height: 20px; }"
                "\nQCheckBox::indicator:unchecked { image: url(%s/sw_off.png); }"
                "\nQCheckBox::indicator:checked { image: url(%s/sw_on.png); }"
                "\nQCheckBox::indicator:unchecked:disabled { image: url(%s/sw_off_dis.png); }"
                "\nQCheckBox::indicator:checked:disabled { image: url(%s/sw_on_dis.png); }"
                "\nQCheckBox::indicator:indeterminate { image: url(%s/sw_mid.png); }"
                "\nQCheckBox { spacing: 8px; }" % (u, u, u, u, u))
    except Exception:
        return ""


_JOB_HANDLE = None


def _job_limit_struct():
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION for SetInformationJobObject (class 9)."""
    import ctypes
    from ctypes import wintypes

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]
    return JOBOBJECT_EXTENDED_LIMIT_INFORMATION


def _install_windows_job_guard():
    """Bind MrCaptions to a Windows Job Object with KILL_ON_JOB_CLOSE so the OS kernel
    immediately terminates every child ffmpeg.exe / ffprobe.exe when MrCaptions closes or crashes."""
    global _JOB_HANDLE
    if os.name != "nt" or _JOB_HANDLE is not None:
        return
    try:
        import ctypes
        from ctypes import wintypes

        JOBOBJECT_EXTENDED_LIMIT_INFORMATION = _job_limit_struct()
        k32 = ctypes.windll.kernel32
        k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.GetCurrentProcess.restype = wintypes.HANDLE

        job = k32.CreateJobObjectW(None, None)
        if not job:
            return
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (0x2000) | JOB_OBJECT_LIMIT_BREAKAWAY_OK (0x0800)
        info.BasicLimitInformation.LimitFlags = 0x2000 | 0x0800
        if k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            if k32.AssignProcessToJobObject(job, k32.GetCurrentProcess()):
                _JOB_HANDLE = job
    except Exception:
        pass


def release_job_guard():
    """Called just before the updater starts: the job keeps its processes alive when MrCaptions ends. Windows lets
    the updater leave the job (CREATE_BREAKAWAY_FROM_JOB) only when every job above it allows that; when MrCaptions was
    started from inside such a job, the updater stayed in ours and KILL_ON_JOB_CLOSE ended it together with the old
    app, so the update never finished and the new version never opened. Child ffmpeg.exe are still stopped when the
    app quits (_kill_child_ffmpeg)."""
    if os.name != "nt" or not _JOB_HANDLE:
        return False
    try:
        import ctypes
        info = _job_limit_struct()()
        info.BasicLimitInformation.LimitFlags = 0x0800  # JOB_OBJECT_LIMIT_BREAKAWAY_OK, no KILL_ON_JOB_CLOSE
        return bool(ctypes.windll.kernel32.SetInformationJobObject(ctypes.c_void_p(_JOB_HANDLE), 9,
                                                                   ctypes.byref(info), ctypes.sizeof(info)))
    except Exception:
        return False


def _kill_child_ffmpeg():
    """Explicitly terminate any child ffmpeg.exe / ffprobe.exe spawned by this MrCaptions process."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        TH32CS_SNAPPROCESS = 0x00000002
        PROCESS_TERMINATE = 0x0001

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        k32 = ctypes.windll.kernel32
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap == wintypes.HANDLE(-1).value:
            return
        try:
            me = os.getpid()
            pe = PROCESSENTRY32W()
            pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            if k32.Process32FirstW(snap, ctypes.byref(pe)):
                while True:
                    exe = (pe.szExeFile or "").lower()
                    if pe.th32ParentProcessID == me and exe in ("ffmpeg.exe", "ffprobe.exe"):
                        h = k32.OpenProcess(PROCESS_TERMINATE, False, pe.th32ProcessID)
                        if h:
                            k32.TerminateProcess(h, 1)
                            k32.CloseHandle(h)
                    if not k32.Process32NextW(snap, ctypes.byref(pe)):
                        break
        finally:
            k32.CloseHandle(snap)
    except Exception:
        pass


def main():
    _windowed_io()
    _install_windows_job_guard()
    if "--apply-update" in sys.argv or "--apply-patch" in sys.argv:  # new exe copying itself over the app
        is_patch = "--apply-patch" in sys.argv
        i = sys.argv.index("--apply-patch" if is_patch else "--apply-update")
        from . import updater
        try:
            updater.apply_update(sys.argv[i + 1], sys.argv[i + 2], patch=is_patch)
        except Exception:
            import traceback
            traceback.print_exc()
        sys.exit(0)
    if "--download-model" in sys.argv:  # MrCaptions.exe --download-model base : same download as the Models tab
        name = sys.argv[sys.argv.index("--download-model") + 1]
        from . import engine
        try:
            engine.download_model(name)
            print("download ok", name)
            sys.exit(0)
        except Exception:
            import traceback
            traceback.print_exc()
            sys.exit(1)
    if "--tts-selftest" in sys.argv:  # MrCaptions.exe --tts-selftest <out.wav> : Urdu text -> voice, no window
        out = sys.argv[sys.argv.index("--tts-selftest") + 1]
        with open(os.path.splitext(out)[0] + "_tts.log", "w", encoding="utf-8") as log:
            try:
                from . import tts
                a, sr = tts.synthesize("السلام علیکم دوستو، یہ ایک ٹیسٹ ہے۔", "ur", "omar")
                tts.save(a, sr, out)
                log.write("tts ok %.1fs" % (len(a) / sr))
            except Exception as e:
                import traceback
                log.write("tts FAILED " + traceback.format_exc())
        sys.exit(0)
    if "--bgrm-selftest" in sys.argv:  # MrCaptions.exe --bgrm-selftest <video> <out.mp4> : AI background removal
        i = sys.argv.index("--bgrm-selftest")
        src, out = sys.argv[i + 1], sys.argv[i + 2]
        with open(os.path.splitext(out)[0] + "_bgrm.log", "w", encoding="utf-8") as log:
            try:
                import time
                from . import media, exporter, sequence as Q
                info = media.probe(src)
                c = Q.make_clip(src, info)
                c["bgrm"] = {"mode": "ai", "fill": "color", "color": "#2060ff"}
                t = time.time()
                from .render import resolve
                from . import templates
                exporter.export_edit([c], [], [], resolve(templates.get("word_hormozi"), {}), out, info["width"], info["height"], info.get("fps") or 30)
                log.write("bgrm ok %.1fs" % (time.time() - t))
            except Exception:
                import traceback
                log.write("bgrm FAILED " + traceback.format_exc())
        sys.exit(0)
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        sys.exit(selftest(sys.argv[i + 1:]))
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("MrCaptions")
    for f in glob.glob(os.path.join(FONTS, "*.ttf")) + glob.glob(os.path.join(FONTS, "*.otf")):
        QFontDatabase.addApplicationFont(f)
    ico = os.path.join(DATA, "app.ico")
    if os.path.isfile(ico):
        app.setWindowIcon(QIcon(ico))
    app.setStyle("Fusion")
    from PySide6.QtGui import QPalette, QColor
    pal = QPalette()
    for role, col in ((QPalette.Window, "#181818"), (QPalette.WindowText, "#e6e6e6"), (QPalette.Base, "#2b2b2b"),
                      (QPalette.AlternateBase, "#222222"), (QPalette.Text, "#e6e6e6"), (QPalette.Button, "#2f2f2f"),
                      (QPalette.ButtonText, "#e6e6e6"), (QPalette.Highlight, "#3EA76A"),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#2b2b2b"),
                      (QPalette.ToolTipText, "#e6e6e6"), (QPalette.PlaceholderText, "#888888")):
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    from .ui import MainWindow, load_settings, save_settings
    settings = load_settings()
    from . import themes
    theme_qss = themes.install(settings.get("ui_theme"))
    app.setStyleSheet(themes.remap(QSS + switch_qss()) + theme_qss)
    holder = {}

    def build(state=None):
        code = settings.get("ui_lang", "en")
        i18n.set_lang(code)
        app.setLayoutDirection(Qt.RightToLeft if i18n.is_rtl() else Qt.LeftToRight)
        f = QFont("Segoe UI")
        f.setPixelSize(13)
        app.setFont(f)
        w = MainWindow(settings, state)
        from . import ui_simple
        ui_simple.apply(w)
        from . import ui_easy
        ui_easy.apply(w)

        def switch(code):
            settings["ui_lang"] = code
            save_settings(settings)
            st = w.project_state() if w.media_path else None
            old = holder.get("w")
            old.player.stop()
            nw = build(st or {"media": None, "caps": [], "tpl": w.tpl_id, "opts": w.opts})
            nw.setGeometry(old.geometry())
            nw.show()
            old.close()
            old.deleteLater()
        w.lang_changed.connect(switch)
        holder["w"] = w
        return w

    try:
        from . import updater
        updater.cleanup()
    except Exception:
        pass
    upd_test = None
    if "--update-restart-selftest" in sys.argv:  # CI: the Update button's last step (see _update_restart_selftest)
        upd_test = sys.argv[sys.argv.index("--update-restart-selftest") + 1]
    feat_log = None
    if "--features-selftest" in sys.argv:  # CI: the installed app checks its new features (see feature_check)
        feat_log = sys.argv[sys.argv.index("--features-selftest") + 1]
    files = [a for a in sys.argv[1:] if not a.startswith("--") and os.path.isfile(a) and a not in (upd_test, feat_log)]
    if feat_log is None and _hand_to_running(files):  # MrCaptions is already open: that window comes to the front
        return
    _listen(holder)  # before the window: a quick double-click start finds this one at once
    w = build()
    w.showMaximized()
    try:
        import threading
        from . import adaptive_export_manager as AEM
        from . import media as _M

        def _warm():  # GPU encoder tests + FFmpeg scan off the UI thread, so Export opens at once later
            AEM.get_system_profile(run_benchmark=False)
            _M.gpu_encoders()
        threading.Thread(target=_warm, daemon=True).start()
    except Exception:
        pass
    try:
        from . import telemetry as _tel
        _tel.init()
    except Exception:
        pass
    if files:  # MrCaptions.exe video.mp4 (Open with / drag onto the exe): a new project with that file
        def open_files():
            ww = holder["w"]
            ww.create_project("")
            ww.add_media(files, "end", None)
        QTimer.singleShot(300, open_files)
    if upd_test:
        _update_restart_selftest(holder, upd_test)
    if feat_log:
        from . import feature_check
        feature_check.run(holder, feat_log)

    def _cleanup():
        try:
            srv = holder.get("srv")
            if srv is not None:
                srv.close()
        except Exception:
            pass
        try:
            from . import ui_fx as _fx
            _fx.shutdown_hover_pool()
        except Exception:
            pass
        try:
            from .task_scheduler import SCHEDULER
            SCHEDULER.shutdown()
        except Exception:
            pass
        try:
            ww = holder.get("w")
            if ww is not None:
                for dlg in list(getattr(ww, "_bg_exports", []) or []):
                    if getattr(dlg, "cancel", None) is not None:
                        dlg.cancel.set()
                adlg = getattr(ww, "_active_export_dlg", None)
                if adlg is not None and getattr(adlg, "cancel", None) is not None:
                    adlg.cancel.set()
        except Exception:
            pass
        _kill_child_ffmpeg()
        try:
            from . import telemetry as _tel
            _tel.shutdown()
        except Exception:
            pass

    app.aboutToQuit.connect(_cleanup)
    rc = app.exec()
    _cleanup()
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    os._exit(rc)


def _update_restart_selftest(holder, new_dir):
    """MrCaptions.exe --update-restart-selftest <update folder | Setup.exe> [video] : for the Windows CI. The video
    opens as a project (the case where the old app used to stay open on the Home page), then 20 s later the app does
    what the Update button does once the download is ready. The CI checks that this process ends and that the new
    version starts by itself."""
    from PySide6.QtCore import QTimer
    from .paths import USERDATA

    def go():
        w = holder.get("w")
        try:
            with open(os.path.join(USERDATA, "update.log"), "a", encoding="utf-8") as f:
                f.write("selftest: page %s, clips %d, updating from %s\n" % (
                    w.pages.currentIndex(), len(getattr(w, "clips", []) or []), new_dir))
        except Exception:
            pass
        from . import ui_update
        ui_update.install_and_quit(w, new_dir)
    QTimer.singleShot(20000, go)


_PIPE = "MrCaptions-one-window-" + (os.environ.get("USERNAME") or "user")


def _hand_to_running(files):
    """True when another MrCaptions is open: it gets the files (if any) and shows its window; this one quits."""
    import json as _j
    from PySide6.QtNetwork import QLocalSocket
    s = QLocalSocket()
    s.connectToServer(_PIPE)
    if not s.waitForConnected(400):
        return False
    s.write(_j.dumps({"files": files}).encode("utf-8"))
    s.flush()
    s.waitForBytesWritten(1000)
    s.disconnectFromServer()
    return True


def _listen(holder):
    """The open MrCaptions answers a second start: window to the front, its files into a new project."""
    import json as _j
    from PySide6.QtNetwork import QLocalServer
    QLocalServer.removeServer(_PIPE)  # a pipe left by a crashed run
    srv = QLocalServer()
    srv.listen(_PIPE)
    holder["srv"] = srv

    def got():
        c = srv.nextPendingConnection()
        if c is None:
            return

        def read():
            try:
                msg = _j.loads(bytes(c.readAll()).decode("utf-8") or "{}")
            except Exception:
                msg = {}
            w = holder.get("w")
            if w is None:
                return
            w.showNormal() if w.isMinimized() else w.show()
            w.raise_()
            w.activateWindow()
            fs = [f for f in msg.get("files") or [] if os.path.isfile(f)]
            if fs:
                w.flush_save()
                w.create_project("")
                w.add_media(fs, "end", None)
        c.readyRead.connect(read)
        c.disconnected.connect(c.deleteLater)
    srv.newConnection.connect(got)


if __name__ == "__main__":
    main()
