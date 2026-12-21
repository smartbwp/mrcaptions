"""The update window and the "update available" notifications.

UpdateDialog: what's new (the release notes), the version you have -> the new one, the download size, then the
download with MB and speed in the same window, and Update now / Later / Skip this version.
UpdateToast: a small card in the window's corner when a check finds a new version (plus a Windows notification
when the app is in the background). Both follow the "update_notify" setting (on by default)."""
import os
import re
import threading
import time

from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, QPoint
from PySide6.QtGui import QPixmap, QIcon
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QStackedWidget, QSystemTrayIcon, QTextBrowser, QVBoxLayout, QWidget,
                               QGraphicsDropShadowEffect)

from . import APP_NAME, __version__
from . import updater
from .i18n import tr
from .paths import ASSETS

CSS = """
QDialog#upd { background: #11141B; }
QFrame#updhead { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #102B1B, stop:1 #13171F);
                 border-bottom: 1px solid #222A36; }
QLabel#updtitle { font-size: 19px; font-weight: 700; color: #F8FAFC; }
QLabel#updsub { color: #94A3B8; font-size: 12.5px; }
QLabel#verold { background: #1B212C; color: #CBD5E1; border: 1px solid #2A3342; border-radius: 8px; padding: 3px 10px; font-weight: 600; }
QLabel#vernew { background: #3EA76A; color: #04240F; border-radius: 8px; padding: 3px 10px; font-weight: 700; }
QLabel#updsec { color: #E2E8F0; font-weight: 700; font-size: 12.5px; }
QTextBrowser#notes { background: #151922; border: 1px solid #232B38; border-radius: 8px; padding: 10px 12px;
                     color: #CBD5E1; font-size: 12.5px; }
QLabel#updnote { color: #8B95A5; font-size: 11.5px; }
QProgressBar#updbar { background: #1B212C; border: none; border-radius: 5px; height: 8px; }
QProgressBar#updbar::chunk { background: #3EA76A; border-radius: 5px; }
QPushButton#updlink { background: transparent; border: none; color: #8B95A5; text-decoration: underline; }
QPushButton#updlink:hover { color: #F1F5F9; }
QFrame#toast { background: #141821; border: 1px solid #263244; border-left: 3px solid #3EA76A; border-radius: 10px; }
QLabel#toasttitle { color: #F8FAFC; font-weight: 700; font-size: 13px; background: transparent; }
QLabel#toasttext { color: #94A3B8; font-size: 11.5px; background: transparent; }
QPushButton#toastx { background: transparent; border: none; color: #64748B; font-size: 13px; padding: 0 4px; }
QPushButton#toastx:hover { color: #F8FAFC; }
"""


def clean_notes(md):
    """GitHub release notes -> what the window shows: no pictures, no download line, no SmartScreen tip, no footer."""
    out = []
    for line in (md or "").replace("\r", "").split("\n"):
        s = line.strip()
        if s.startswith("![") or s.startswith("<img"):
            continue
        if re.match(r"^\*\*New PC\?", s) or "Windows protected your PC" in s or s.startswith("Made by"):
            continue
        if re.match(r"^#{1,2}\s*MrCaptions v", s):
            continue
        out.append(line)
    text = "\n".join(out).strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def notify_on(settings):
    return settings.get("update_notify", True)


def _logo(h):
    p = os.path.join(ASSETS, "icon.png")
    pm = QPixmap(p) if os.path.isfile(p) else QPixmap()
    return pm.scaledToHeight(h, Qt.SmoothTransformation) if not pm.isNull() else pm


class UpdateDialog(QDialog):
    """Ask -> download -> install, in one window."""

    def __init__(self, win, info):
        super().__init__(win)
        self.win, self.info = win, info
        self.setObjectName("upd")
        self.setStyleSheet(CSS)
        self.setWindowTitle("%s %s" % (APP_NAME, tr("update_avail")))
        self.setMinimumSize(560, 520)
        self.cancel = threading.Event()
        self.running = False
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        head = QFrame()
        head.setObjectName("updhead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(24, 20, 24, 18)
        hl.setSpacing(16)
        ic = QLabel()
        pm = _logo(64)
        if not pm.isNull():
            ic.setPixmap(pm)
        ic.setFixedSize(68, 68)
        ic.setAlignment(Qt.AlignCenter)
        hl.addWidget(ic)
        tv = QVBoxLayout()
        tv.setSpacing(6)
        t = QLabel(tr("upd_title"))
        t.setObjectName("updtitle")
        t.setWordWrap(True)
        tv.addWidget(t)
        vr = QHBoxLayout()
        vr.setSpacing(8)
        a = QLabel("v" + __version__)
        a.setObjectName("verold")
        a.setToolTip(tr("upd_current"))
        arrow = QLabel("→")
        arrow.setObjectName("updsub")
        b = QLabel("v" + info["version"])
        b.setObjectName("vernew")
        b.setToolTip(tr("upd_new"))
        vr.addWidget(a)
        vr.addWidget(arrow)
        vr.addWidget(b)
        size = info.get("size") or 0
        if size:
            sz = QLabel("·  %s %.0f MB" % (tr("upd_size"), size / 1e6))
            sz.setObjectName("updsub")
            vr.addWidget(sz)
        vr.addStretch(1)
        tv.addLayout(vr)
        hl.addLayout(tv, 1)
        root.addWidget(head)

        body = QVBoxLayout()
        body.setContentsMargins(24, 16, 24, 18)
        body.setSpacing(10)
        sec = QLabel("✨ " + tr("upd_whatsnew"))
        sec.setObjectName("updsec")
        body.addWidget(sec)
        self.notes = QTextBrowser()
        self.notes.setObjectName("notes")
        self.notes.setOpenExternalLinks(True)
        self.notes.setMarkdown(clean_notes(info.get("notes")) or tr("upd_nonotes"))
        body.addWidget(self.notes, 1)
        keep = QLabel("🔒 " + tr("upd_keep"))
        keep.setObjectName("updnote")
        keep.setWordWrap(True)
        body.addWidget(keep)
        manual = QLabel(
            'Manual download: <a style="color:#3EA76A;" href="https://saeedai.com/free-auto-caption-generator/">'
            'saeedai.com/free-auto-caption-generator</a> &nbsp;·&nbsp; '
            'Channel: <a style="color:#3EA76A;" href="https://www.youtube.com/@SaeedBwp">Saeed Bwp (YouTube)</a>'
        )
        manual.setObjectName("updnote")
        manual.setOpenExternalLinks(True)
        manual.setWordWrap(True)
        body.addWidget(manual)

        # bottom: the buttons, or the download progress
        self.stack = QStackedWidget()
        ask = QWidget()
        al = QHBoxLayout(ask)
        al.setContentsMargins(0, 6, 0, 0)
        self.notify = QCheckBox(tr("upd_notify"))
        self.notify.setChecked(notify_on(win.settings))
        self.notify.toggled.connect(self._set_notify)
        body.addWidget(self.notify)
        al.addStretch(1)
        skip = QPushButton(tr("upd_skip"))
        skip.setObjectName("updlink")
        skip.setCursor(Qt.PointingHandCursor)
        skip.clicked.connect(self._skip)
        later = QPushButton(tr("upd_later"))
        later.setMinimumSize(100, 38)
        later.clicked.connect(self.reject)
        self.go = QPushButton("⬇  " + tr("upd_now"))
        self.go.setObjectName("accent")
        self.go.setMinimumSize(150, 38)
        self.go.setDefault(True)
        self.go.clicked.connect(self.start)
        for w in (skip, later, self.go):
            al.addWidget(w)
        self.stack.addWidget(ask)

        prog = QWidget()
        pl = QVBoxLayout(prog)
        pl.setContentsMargins(0, 6, 0, 0)
        pl.setSpacing(8)
        self.bar = QProgressBar()
        self.bar.setObjectName("updbar")
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(10)
        pl.addWidget(self.bar)
        row = QHBoxLayout()
        self.msg = QLabel(tr("updating"))
        self.msg.setObjectName("updsub")
        row.addWidget(self.msg, 1)
        self.stop = QPushButton(tr("cancel"))
        self.stop.setMinimumSize(100, 36)
        self.stop.clicked.connect(self.reject)
        row.addWidget(self.stop)
        pl.addLayout(row)
        self.stack.addWidget(prog)
        body.addWidget(self.stack)
        root.addLayout(body, 1)

        if not updater.frozen() or not info.get("url"):  # running from source: nothing to install here
            self.go.setEnabled(False)
            self.go.setToolTip(tr("update_src"))
            keep.setText("ℹ " + tr("update_src"))

    def _set_notify(self, on):
        self.win.settings["update_notify"] = bool(on)
        self.win.save_settings_now()

    def _skip(self):
        self.win.settings["update_skip"] = self.info["version"]
        self.win.save_settings_now()
        self.win.update_btn.hide()
        self.reject()

    def start(self):
        from .ui import Bridge, run_bg
        self.running = True
        self.stack.setCurrentIndex(1)
        total = float(self.info.get("size") or 0)
        t0 = time.time()
        br = Bridge(self)

        def prog(f, _m):
            self.bar.setValue(int(f * 1000))
            got = f * total
            sp = got / max(0.5, time.time() - t0)
            left = (total - got) / sp if sp > 0 else 0
            self.msg.setText(tr("upd_dl") % (got / 1e6, total / 1e6) +
                             "  ·  %.1f MB/s  ·  %s" % (sp / 1e6, _left(left)))

        def done(new_dir):
            self.running = False
            self.bar.setValue(1000)
            self.msg.setText("✔ " + tr("upd_install"))
            self.stop.setEnabled(False)
            self.win.autosave()
            QTimer.singleShot(900, lambda: self._install(new_dir))

        def failed(msg):
            self.running = False
            if "Cancelled" in msg:
                return
            self.stack.setCurrentIndex(0)
            self.go.setText("↻  " + tr("upd_retry"))
            self.msg.setText("")
            self.notes.setMarkdown("**✖ %s**\n\n%s" % (tr("upd_failed"), msg[:300]))

        br.progress.connect(prog)
        br.done.connect(done)
        br.failed.connect(failed)
        self._br = br
        self.cancel.clear()
        run_bg(lambda: updater.download(self.info, lambda f: br.progress.emit(f, ""), self.cancel), br)

    def _install(self, new_dir):
        install_and_quit(self.win, new_dir)

    def reject(self):
        self.cancel.set()
        super().reject()


def install_and_quit(win, new_dir):
    """Start the updater, then close MrCaptions for sure so it can copy the new files and open the new version.
    The updater waits for this app to end. Before, a plain quit() asked the windows to close, and the editor window
    answers a close by going back to Home (or asking "Save changes?"), so the old app stayed open and the new one
    never started. Now the project is saved first, the window closes without those steps, and a timer ends the
    process if something still holds it open."""
    from PySide6.QtWidgets import QApplication
    try:
        win.flush_save()  # the open project is written now: no "Save changes?" question while closing
    except Exception:
        pass
    updater.install_and_restart(new_dir)
    win._updating = True
    win._exiting_app = True
    win._dirty = False
    t = threading.Timer(25, lambda: os._exit(0))  # safety net: the updater can't start the new app while we run
    t.daemon = True
    t.start()
    try:
        win.close()
    except Exception:
        pass
    QApplication.instance().quit()


def _left(sec):
    sec = int(sec)
    if sec >= 60:
        return tr("upd_left") % ("%d min" % ((sec + 59) // 60))
    return tr("upd_left") % ("%d s" % max(1, sec))


class UpdateToast(QFrame):
    """A small card in the bottom-right corner of the window: "MrCaptions x.y.z is out" + See what's new."""

    def __init__(self, win, info):
        super().__init__(win)
        self.win = win
        self.setObjectName("toast")
        self.setStyleSheet(CSS)
        sh = QGraphicsDropShadowEffect(self)
        sh.setBlurRadius(28)
        sh.setOffset(0, 6)
        sh.setColor(Qt.black)
        self.setGraphicsEffect(sh)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 10, 12)
        lay.setSpacing(12)
        ic = QLabel()
        pm = _logo(40)
        if not pm.isNull():
            ic.setPixmap(pm)
        lay.addWidget(ic, 0, Qt.AlignTop)
        tv = QVBoxLayout()
        tv.setSpacing(3)
        t = QLabel("⬆ " + tr("update_avail") + "  ·  v" + info["version"])
        t.setObjectName("toasttitle")
        tv.addWidget(t)
        s = QLabel(tr("upd_toast"))
        s.setObjectName("toasttext")
        s.setWordWrap(True)
        tv.addWidget(s)
        br = QHBoxLayout()
        br.setSpacing(8)
        see = QPushButton(tr("upd_see"))
        see.setObjectName("accent")
        see.setMinimumHeight(32)
        see.clicked.connect(self._open)
        later = QPushButton(tr("upd_later"))
        later.setMinimumHeight(32)
        later.clicked.connect(self.close_toast)
        br.addWidget(see)
        br.addWidget(later)
        br.addStretch(1)
        tv.addLayout(br)
        lay.addLayout(tv, 1)
        x = QPushButton("✕")
        x.setObjectName("toastx")
        x.clicked.connect(self.close_toast)
        lay.addWidget(x, 0, Qt.AlignTop)
        self.setFixedWidth(360)
        self.adjustSize()
        self._place(hidden=True)
        self.show()
        self.raise_()
        self.anim = QPropertyAnimation(self, b"pos", self)
        self.anim.setDuration(380)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.setStartValue(self.pos())
        self.anim.setEndValue(self._spot())
        self.anim.start()
        QTimer.singleShot(20000, self.close_toast)

    def _spot(self):
        p = self.parentWidget()
        return QPoint(max(12, p.width() - self.width() - 18), max(12, p.height() - self.height() - 42))

    def _place(self, hidden=False):
        sp = self._spot()
        self.move(sp.x(), sp.y() + 24 if hidden else sp.y())

    def _open(self):
        self.close_toast()
        self.win.ask_update()

    def close_toast(self):
        if self.isVisible():
            self.hide()
            self.deleteLater()
        if getattr(self.win, "_upd_toast", None) is self:
            self.win._upd_toast = None


def windows_notice(win, info):
    """A real Windows notification when MrCaptions is not the window in front (click = open the update window)."""
    if not QSystemTrayIcon.isSystemTrayAvailable():
        return
    tray = getattr(win, "_tray", None)
    if tray is None:
        p = os.path.join(ASSETS, "icon.png")
        tray = QSystemTrayIcon(QIcon(p) if os.path.isfile(p) else win.windowIcon(), win)
        tray.setToolTip(APP_NAME)
        tray.messageClicked.connect(lambda: (win.showNormal(), win.activateWindow(), win.ask_update()))
        tray.activated.connect(lambda _r: (win.showNormal(), win.activateWindow()))
        win._tray = tray
    tray.show()
    tray.showMessage("%s v%s" % (tr("update_avail"), info["version"]), tr("upd_toast"),
                     tray.icon(), 15000)
