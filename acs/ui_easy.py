"""Easy editing (1.4.6): the timeline, the Details panel and the settings work the way people know from popular
phone / desktop editors, in MrCaptions' own look.

Runs once after the main window and the Standard layout (ui_simple) are built. It only adds and rearranges; every
old button, menu entry, shortcut and saved setting keeps working:

  timeline toolbar  one cursor-mode button with a list (Select / Split / Select left / Select right), Marker and
                    Voice-over buttons, the switches on the right in the usual order (main track magnet, auto
                    snapping, linkage, preview axis, waveforms) next to the zoom slider and Fit
  keyboard          the usual editor keys that were missing (J / K / L shuttle, keyframe keys, nudge, markers,
                    speed panel, extract audio, add text, ...), all listed in Settings > Shortcuts
  empty timeline    a big drop area with an Import button until the first clip is in
  Details > Clip    sub-tabs Video / Audio / Speed / Animation / Adjust, so one clip's settings are no longer one
                    long page; Speed gets a free 0.1x-10x slider with the new length, next to the curve presets
  Settings          one simple window (gear button + File menu): General, Editing, Playback, Export, Shortcuts
"""
from __future__ import annotations

import traceback

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGridLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QMenu,
                               QPushButton, QSlider, QStackedWidget, QTableWidget, QTableWidgetItem,
                               QToolButton, QVBoxLayout, QWidget)

from . import design_system as DS
from . import sequence as Q

# ====================================================================================== small drawn icons
_MUTED = "#A0A9B4"
_ON = "#3EA76A"


def _icon(draw, size=18):
    """Two-state icon (off muted, on green) from a small drawing function draw(painter, colour, size)."""
    ic = QIcon()
    for state, col in ((QIcon.Off, _MUTED), (QIcon.On, _ON)):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        draw(p, QColor(col), size)
        p.end()
        ic.addPixmap(pm, QIcon.Normal, state)
        ic.addPixmap(pm, QIcon.Active, state)
    return ic


def _pen(col, w=1.6):
    pn = QPen(col, w)
    pn.setCapStyle(Qt.RoundCap)
    pn.setJoinStyle(Qt.RoundJoin)
    return pn


def _draw_snap(p, col, s):
    """Auto snapping: two blocks meeting on a dashed line."""
    p.setPen(_pen(col))
    p.drawRoundedRect(QRectF(s * 0.12, s * 0.30, s * 0.30, s * 0.40), 1.5, 1.5)
    p.drawRoundedRect(QRectF(s * 0.58, s * 0.30, s * 0.30, s * 0.40), 1.5, 1.5)
    dp = _pen(col, 1.2)
    dp.setStyle(Qt.DashLine)
    p.setPen(dp)
    p.drawLine(QPointF(s * 0.50, s * 0.12), QPointF(s * 0.50, s * 0.88))


def _draw_axis(p, col, s):
    """Preview axis: a thin line with a small head over a strip."""
    p.setPen(_pen(col, 1.2))
    p.drawRoundedRect(QRectF(s * 0.10, s * 0.45, s * 0.80, s * 0.32), 1.5, 1.5)
    p.setPen(_pen(col, 1.8))
    p.drawLine(QPointF(s * 0.55, s * 0.22), QPointF(s * 0.55, s * 0.92))
    path = QPainterPath()
    path.moveTo(s * 0.43, s * 0.10)
    path.lineTo(s * 0.67, s * 0.10)
    path.lineTo(s * 0.55, s * 0.24)
    path.closeSubpath()
    p.fillPath(path, col)


def _draw_magnet(p, col, s):
    """Main track magnet: a U magnet over one long strip."""
    p.setPen(_pen(col, 1.8))
    path = QPainterPath()
    path.moveTo(s * 0.28, s * 0.10)
    path.lineTo(s * 0.28, s * 0.38)
    path.arcTo(QRectF(s * 0.28, s * 0.20, s * 0.44, s * 0.36), 180, 180)
    path.lineTo(s * 0.72, s * 0.10)
    p.drawPath(path)
    p.setPen(_pen(col, 1.2))
    p.drawRoundedRect(QRectF(s * 0.08, s * 0.70, s * 0.84, s * 0.20), 1.5, 1.5)


def _draw_gear(p, col, s):
    p.setPen(_pen(col, 1.6))
    c = QPointF(s / 2, s / 2)
    import math
    for k in range(8):
        a = k * math.pi / 4
        p.drawLine(QPointF(c.x() + math.cos(a) * s * 0.30, c.y() + math.sin(a) * s * 0.30),
                   QPointF(c.x() + math.cos(a) * s * 0.42, c.y() + math.sin(a) * s * 0.42))
    p.drawEllipse(c, s * 0.27, s * 0.27)
    p.drawEllipse(c, s * 0.10, s * 0.10)


# ====================================================================================== timeline toolbar
_MODES = [("select", "cursor", "Select", "A"), ("blade", "trim", "Split", "B"),
          ("left", "prev", "Select left", "["), ("right", "next", "Select right", "]")]


def _mode_button(w, css):
    from .tlicons import tl_icon
    b = QToolButton()
    b.setObjectName("tlModeBtn")
    b.setPopupMode(QToolButton.InstantPopup)
    b.setToolButtonStyle(Qt.ToolButtonIconOnly)
    b.setIconSize(QSize(18, 18))
    b.setFixedSize(42, 30)
    b.setStyleSheet(css + "QToolButton{padding-right:8px;}"
                    "QToolButton::menu-indicator{image:none;width:0;}")
    m = QMenu(b)
    grp = QActionGroup(m)
    grp.setExclusive(True)
    w._easy_mode_acts = {}
    for mode, ic, lbl, sc in _MODES:
        a = m.addAction(tl_icon(ic, size=16), "%s\t%s" % (lbl, sc))
        a.setCheckable(True)
        grp.addAction(a)
        a.triggered.connect(lambda _=False, md=mode: w.set_mode(md))
        w._easy_mode_acts[mode] = a
    b.setMenu(m)

    def look():
        mode = getattr(w.tl, "mode", "select")
        for md, ic, lbl, sc in _MODES:
            if md == mode:
                pm = tl_icon(ic, active=md != "select", size=18).pixmap(18, 18)
                # a small arrow so it reads as a list
                big = QPixmap(30, 18)
                big.fill(Qt.transparent)
                pp = QPainter(big)
                pp.setRenderHint(QPainter.Antialiasing, True)
                pp.drawPixmap(0, 0, pm)
                pp.setPen(Qt.NoPen)
                pp.setBrush(QColor(_MUTED))
                tri = QPainterPath()
                tri.moveTo(22, 8)
                tri.lineTo(28, 8)
                tri.lineTo(25, 12)
                tri.closeSubpath()
                pp.drawPath(tri)
                pp.end()
                b.setIcon(QIcon(big))
                b.setIconSize(QSize(30, 18))
                b.setToolTip("Cursor: %s  (%s)\nClick to change: Select (A), Split (B), Select left ([), "
                             "Select right (])" % (lbl, sc))
                w._easy_mode_acts[md].setChecked(True)
    w._easy_mode_look = look
    look()
    return b


def _icon_toggle(css, icon, tip, checked):
    b = QToolButton()
    b.setCheckable(True)
    b.setChecked(bool(checked))
    b.setIcon(icon)
    b.setIconSize(QSize(18, 18))
    b.setToolButtonStyle(Qt.ToolButtonIconOnly)
    b.setFixedSize(32, 30)
    b.setStyleSheet(css)
    b.setToolTip(tip)
    return b


def easy_toolbar(w):
    from . import ui_simple
    from .tlicons import tl_icon
    row = getattr(w, "_tl_row1", None)
    items = list(getattr(w, "_tl_bar_items", []) or [])
    if row is None or not items:
        return
    lay = row.layout()
    css = ui_simple._tool_css()
    acts = list(getattr(w, "_tl_overflow_acts", []) or [])
    by_id = {it[0]: (it, acts[n] if n < len(acts) else None) for n, it in enumerate(items)}

    # 1) one cursor-mode button in place of the separate Select and Blade buttons
    first_w = items[0][5]
    mb = _mode_button(w, css)
    lay.insertWidget(max(0, lay.indexOf(first_w)), mb)
    w._easy_mode_btn = mb
    for tid in ("select", "trim"):
        if tid in by_id:
            it, act = by_id[tid]
            it[5].hide()
            lay.removeWidget(it[5])
            if act is not None:
                act[1].setVisible(False)
    keep = [(it, act) for it, act in ((by_id[it[0]][0], by_id[it[0]][1]) for it in items)
            if it[0] not in ("select", "trim")]
    new_items = [("mode", "cursor", "Cursor", "A", None, mb, 42)]
    ph = QAction("Cursor", mb)  # the cursor button never overflows: its More entry stays hidden
    ph.setVisible(False)
    new_acts = [(mb, ph)]

    # 2) Marker and Voice-over on the bar (their More-menu entries become the overflow entries: no duplicates)
    reg = getattr(w, "_tl_registry", {})
    extra = {"delete": ("marker", "marker_add", "Add marker", "M", w.add_marker, "add_marker"),
             "captions": ("voiceover", "voice", "Record voice-over", "", w.record_voiceover, "record_voiceover")}
    for it, act in keep:
        new_items.append(it)
        new_acts.append(act)
        add = extra.get(it[0])
        if add is None:
            continue
        tid, ic, lbl, sc, fn, reg_key = add
        b = QToolButton()
        b.setIcon(tl_icon(ic, size=18))
        b.setIconSize(QSize(18, 18))
        b.setToolButtonStyle(Qt.ToolButtonIconOnly)
        b.setFixedSize(32, 30)
        b.setStyleSheet(css)
        b.setAccessibleName(lbl)
        b.setToolTip("%s%s" % (lbl, ("  (%s)" % sc) if sc else ""))
        b.clicked.connect(lambda _=False, f=fn: f())
        bw = 32
        lay.insertWidget(lay.indexOf(it[5]) + 1, b)
        if tid == "marker":
            sp = ui_simple._sep()
            lay.insertWidget(lay.indexOf(b), sp)
            w._tl_group_seps = list(getattr(w, "_tl_group_seps", [])) + [(sp, b)]
            bw += ui_simple._SEP_W
        new_items.append((tid, ic, lbl, sc, fn, b, bw))
        ra = reg.get(reg_key)
        if not isinstance(ra, QAction):
            ra = QAction(lbl, b)
            ra.triggered.connect(lambda _=False, f=fn: f())
        new_acts.append((b, ra))
        ra.setVisible(False)
        w._tl_registry["bar_" + tid] = b
    w._tl_bar_items = new_items
    w._tl_overflow_acts = new_acts

    # 3) switches on the right, in the usual order, all icons; then the zoom slider and Fit
    snap = getattr(w, "snap_btn", None)          # main track magnet (P)
    tog = getattr(w, "tog", {})
    autosnap = tog.get("snapping")               # auto snapping (N)
    link = tog.get("linkage")
    wave = tog.get("waveform")
    for b in (snap, autosnap, link, wave):
        if b is not None:
            lay.removeWidget(b)
    if snap is not None:
        snap.setIcon(_icon(_draw_magnet))
        snap.setToolTip("Main track magnet  (P)\nOn: clips on the main track stay together, a deleted clip leaves "
                        "no gap.\nOff: gaps stay where they are.")
        try:
            snap.toggled.disconnect(w._snap_look)  # its old tooltip text described the button differently
        except (RuntimeError, TypeError):
            pass
    if autosnap is not None:
        autosnap.setIcon(_icon(_draw_snap))
        autosnap.setToolTip("Auto snapping  (N)\nOn: clips, the playhead and edges catch on each other while you "
                            "drag.")
    if link is not None:
        link.setToolTip("Linkage  (`)\nOn: texts, stickers and layers on a main-track clip move with it.")
    pa = _icon_toggle(css, _icon(_draw_axis), "Preview axis  (S)\nOn: the player shows the frame under the mouse "
                      "while it moves over the timeline.", bool(w.settings.get("preview_axis", False)))
    pa.toggled.connect(lambda on: w._set_toggle("preview_axis", on))
    w._easy_axis_btn = pa
    if wave is not None:
        wave.setToolTip("Audio waveforms on the clips")
    right = [b for b in (snap, autosnap, link, pa, wave) if b is not None]
    zpill = w.zoom.parentWidget() if hasattr(w, "zoom") else None
    fit_b = None
    hb = getattr(w, "_tl_hdr_hb", None)
    if zpill is not None and hb is not None:
        idx = hb.indexOf(zpill)
        nxt = hb.itemAt(idx + 1).widget() if idx >= 0 and idx + 1 < hb.count() else None
        if isinstance(nxt, QToolButton):
            fit_b = nxt
        hb.removeWidget(zpill)
        if fit_b is not None:
            hb.removeWidget(fit_b)
        w.zoom.setFixedWidth(84)
        zpill.setFixedHeight(28)
    sep = ui_simple._sep()
    lay.addWidget(right[0]) if right else None
    for b in right[1:]:
        lay.addWidget(b)
    extra_w = len(right) * 34 + 10
    if zpill is not None:
        lay.addWidget(sep)
        lay.addWidget(zpill)
        extra_w += ui_simple._SEP_W + zpill.sizeHint().width() + 4
        if fit_b is not None:
            fit_b.setFixedSize(30, 28)
            fit_b.setToolTip("Fit the whole edit in view  (Shift+Z)")
            lay.addWidget(fit_b)
            extra_w += 32
    w._tl_more_bw = ui_simple._TL_BTN + extra_w + 8

    # the cursor button and the preview-axis button follow every other way of switching
    old_mode = w.set_mode

    def set_mode(mode):
        old_mode(mode)
        look = getattr(w, "_easy_mode_look", None)
        if look:
            look()
    w.set_mode = set_mode
    old_tog = w._set_toggle

    def set_toggle(key, on):
        old_tog(key, on)
        if key == "preview_axis" and pa.isChecked() != bool(on):
            pa.blockSignals(True)
            pa.setChecked(bool(on))
            pa.blockSignals(False)
    w._set_toggle = set_toggle
    rl = getattr(w, "_relayout_tl_toolbar", None)
    if rl:
        QTimer.singleShot(0, rl)


# ====================================================================================== keyboard
def _sel(w):
    """(kind, index, clip) of the selected clip, or (None, -1, None)."""
    try:
        return w._pick()
    except Exception:
        return None, -1, None


class Shuttle:
    """J / K / L: L plays forward (again: faster, up to 2x), K stops, J plays backward (again: faster, up to 4x).
    The player has no backward mode, so backward play steps the playhead back a frame at a time."""

    def __init__(self, w):
        self.w = w
        self.back = 0.0
        self.timer = QTimer(w)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._step)

    def stop(self):
        self.timer.stop()
        self.back = 0.0

    def k(self):
        w = self.w
        self.stop()
        if getattr(w, "_playing", False):
            w.toggle_play()
        if abs(getattr(w, "_preview_speed", 1.0) - 1.0) > 1e-3:
            w.set_preview_speed(1.0)

    def l(self):
        w = self.w
        if self.back:
            self.stop()
        if getattr(w, "_playing", False):
            sp = getattr(w, "_preview_speed", 1.0)
            w.set_preview_speed(min(2.0, sp * 2.0 if sp >= 1.0 else 1.0))
        else:
            if abs(getattr(w, "_preview_speed", 1.0) - 1.0) > 1e-3:
                w.set_preview_speed(1.0)
            w.toggle_play()

    def j(self):
        w = self.w
        if getattr(w, "_playing", False):
            w.toggle_play()
        self.back = min(4.0, self.back * 2.0) if self.back else 1.0
        self.timer.start()
        w.status.setText("◀◀  %gx" % self.back)

    def _step(self):
        w = self.w
        t = w.cur_t() - self.back * self.timer.interval() / 1000.0
        if t <= 0.0:
            w.seek(0.0)
            self.stop()
            return
        w.seek(t)


def _nudge(w, frames):
    """Alt+Left / Alt+Right: the selected piece one frame earlier / later. Main-track clips sit end to end, so
    for them it is the selected text, sticker, layer, audio clip or caption that moves."""
    fps = max(1.0, float(getattr(w.tl, "fps", 30.0) or 30.0))
    d = frames / fps
    kind, i, c = _sel(w)
    if kind == "a" and c is not None:
        tkey = ("v%d" % int(c["vt"])) if c.get("vt") else ("sfx" if c.get("sfx") else "ext")
        if w._track_locked(tkey):
            return
        w.push_undo()
        c["start"] = round(max(0.0, float(c["start"]) + d), 3)
        w._seq_changed(keep_player=True)
        return
    isel = getattr(w.tl, "isel", None)
    if isel and isel[1] is not None and "s" in isel[1] and "e" in isel[1]:
        it = isel[1]
        w.push_undo()
        ln = it["e"] - it["s"]
        it["s"] = round(max(0.0, it["s"] + d), 3)
        it["e"] = round(it["s"] + ln, 3)
        if hasattr(w, "_layers_changed"):
            w._layers_changed()
        w.tl.update()
        return
    ci = getattr(w.tl, "sel", -1)
    if 0 <= ci < len(getattr(w, "caps", [])):
        cap = w.caps[ci]
        w.push_undo()
        dd = max(-cap["s"], d)
        cap["s"] = round(cap["s"] + dd, 3)
        cap["e"] = round(cap["e"] + dd, 3)
        for wd in cap.get("words") or []:
            wd["s"] = round(wd["s"] + dd, 3)
            wd["e"] = round(wd["e"] + dd, 3)
        w.caps_changed()
        return
    w.status.setText("Select a text, sticker, layer, audio clip or caption to nudge it")


def _layer_move(w, d):
    """Ctrl+Up / Ctrl+Down: the selected layer clip one track up / down (from the first track: to the main
    track, like dragging it down)."""
    kind, i, c = _sel(w)
    if kind != "a" or c is None or not c.get("vt"):
        w.status.setText("Select a clip on a video layer to move it up or down")
        return
    if d < 0 and int(c["vt"]) == 1 and hasattr(w, "layer_to_main") and not c["info"].get("image"):
        w.layer_to_main(i, w.cur_t())
        return
    w.clip_layer_move(i, d)


def _key_clip(w):
    """The clip whose keyframes the keyframe keys work on, and the playhead's time inside it."""
    kind, i, c = _sel(w)
    if c is None:
        return None, 0.0
    s0 = float(c["start"]) if kind == "a" else w.clip_start(c)
    return c, w.cur_t() - s0


def _kf_jump(w, d):
    from . import motion as M
    c, lt = _key_clip(w)
    if c is None:
        return
    ts = sorted(set(M.key_times(c)) | {float(q[0]) for q in ((c.get("kf") or {}).get("vol") or [])})
    nxt = [t for t in ts if t > lt + 0.02] if d > 0 else [t for t in ts if t < lt - 0.02]
    if not nxt:
        w.status.setText("No %s keyframe on this clip" % ("next" if d > 0 else "previous"))
        return
    s0 = w.cur_t() - lt
    w.seek(s0 + (nxt[0] if d > 0 else nxt[-1]))


def _kf_props(c):
    """Position, scale, rotation and opacity: the picture properties that take keyframes (motion.base reads "o"
    from keyframes too)."""
    return ["x", "y", "s", "r", "o"]


def _kf_add(w):
    """Shift+= : a keyframe at the playhead for every picture property of the selected layer clip (position,
    scale, rotation, opacity) - the same as clicking each diamond."""
    from . import motion as M
    c, lt = _key_clip(w)
    kind, _i, _c = _sel(w)
    main = kind == "v" and c is not None and c is _main_clip(w)
    if c is None or not (main or (kind == "a" and c.get("vt"))):
        w.status.setText("Select a video clip to add a keyframe")
        return
    lt = max(0.0, min(Q.dur(c), lt))
    w.push_undo()
    n = 0
    for k in (_MAIN_PROPS if main else _kf_props(c)):
        if not M.has_key(c, k, lt):
            M.toggle_key(c, k, lt)
            n += 1
    if hasattr(w, "_mo_refresh"):
        w._mo_refresh()
        w._mo_sync()
    if main:
        w._on_tick(w._t)
    w.status.setText("✔ Keyframe added" if n else "A keyframe is already here")


def _kf_delete(w):
    """Ctrl+Shift+K: the keyframes at the playhead on the selected clip go."""
    from . import motion as M
    c, lt = _key_clip(w)
    if c is None or not c.get("kf"):
        return
    w.push_undo()
    n = 0
    for k in list((c.get("kf") or {}).keys()):
        if M.has_key(c, k, lt) if k != "vol" else any(abs(float(q[0]) - lt) < 0.02 for q in c["kf"][k]):
            if k == "vol":
                c["kf"][k] = [q for q in c["kf"][k] if abs(float(q[0]) - lt) >= 0.02]
                if not c["kf"][k]:
                    c["kf"].pop(k)
            else:
                M.toggle_key(c, k, lt)
            n += 1
    if not c.get("kf"):
        c.pop("kf", None)
    if hasattr(w, "_mo_refresh"):
        w._mo_refresh()
        w._mo_sync()
    w.kf_changed()
    w.status.setText("✔ Keyframe removed" if n else "No keyframe at the playhead")


def _markers_sorted(w):
    return sorted(w._markers(), key=lambda m: float(m.get("t", 0.0)))


def _marker_jump(w, d):
    mks = _markers_sorted(w)
    if not mks:
        w.status.setText("No markers yet: press M to add one")
        return
    t = w.cur_t()
    if d > 0:
        nxt = [m for m in mks if float(m["t"]) > t + 0.02]
        m = nxt[0] if nxt else None
    else:
        prv = [m for m in mks if float(m["t"]) < t - 0.02]
        m = prv[-1] if prv else None
    if m is None:
        w.status.setText("No %s marker" % ("next" if d > 0 else "previous"))
        return
    w.seek(float(m["t"]))


def _marker_new_colour(w):
    """Alt+M: a marker on the ruler in the next colour after the last one."""
    before = len(w._markers())
    w.add_marker(on_clip=False)
    mks = w._markers()
    if len(mks) > before and before:
        cols = list(w.MK_COLORS)
        last = _markers_sorted(w)
        prev = [m for m in last if m is not None]
        # the newest one is the one nearest the playhead
        t = w.cur_t()
        new = min(mks, key=lambda m: abs(float(m["t"]) - t))
        others = [m for m in prev if m is not new]
        used = others[-1].get("color") if others else cols[0]
        k = (cols.index(used) + 1) % len(cols) if used in cols else 0
        new["color"] = cols[k]
        w.tl.update()
        w.autosave()


def _extract_restore(w):
    """Ctrl+Shift+S: the selected video clip's sound goes to its own clip; on a clip whose sound is already
    separate it comes back (the separate sound clip goes)."""
    kind, i, c = _sel(w)
    if kind == "v" and c is not None and c.get("detached"):
        s0 = w.clip_start(c)
        match = [n for n, a in enumerate(w.aclips) if not a.get("vt") and a.get("src") == c.get("src")
                 and abs(float(a["start"]) - s0) < 0.05]
        w.push_undo()
        if match:
            a = w.aclips[match[0]]
            c["vol"] = a.get("vol", 1.0)
            del w.aclips[match[0]]
        else:
            c["vol"] = 1.0
        c.pop("detached", None)
        w._seq_changed(keep_player=True)
        w.status.setText("✔ Sound back on the clip")
        return
    w.extract_audio()


def _volume_step(w, db):
    """Ctrl+. / Ctrl+, : the selected clip a little louder / quieter."""
    kind, i, c = _sel(w)
    if c is None:
        return
    import math
    v = max(1e-4, float(c.get("vol", 1.0)))
    nv = max(0.0, min(2.0, v * math.pow(10.0, db / 20.0)))
    w.push_undo()
    c["vol"] = round(nv, 4)
    w._apply_volume()
    w.tl.update()
    if hasattr(w, "_clip_tab_sync"):
        w._clip_tab_sync()
    w.autosave()
    w.status.setText("Volume %s" % w._fmt_db(nv * 100))


def _select_at_playhead(w):
    """Shift+X: select the main-track clip under the playhead."""
    j, _st = Q.locate(w.clips, w.cur_t())
    if 0 <= j < len(w.clips) and not Q.is_blank(w.clips[j]):
        w.csel = w.tl.csel = ("v", j)
        w._clip_selected("v", j)
        w.tl.update()


def _reset_transform(w):
    kind, i, c = _sel(w)
    if kind == "a" and c is not None and c.get("vt") and hasattr(w, "_mo_reset"):
        w._mo_reset()
    elif c is not None:
        w.push_undo()
        for k in ("crop", "rot", "flip", "flipv"):
            c.pop(k, None)
        w._seq_changed(keep_player=True)


def _delete_close_gap(w):
    """Ctrl+Shift+D: delete the selected clip and close the gap it leaves, magnet on or off."""
    if w._sel_clip() is not None:
        w.synchronized_ripple_delete()
    else:
        w.delete_any()


def _play_from_in(w):
    r = w.inout()
    w.seek(r[0] if r is not None else 0.0)
    if not getattr(w, "_playing", False):
        w.toggle_play()


def _fit(w):
    w.zoom_fit()


def _speed_panel(w):
    _open_clip_page(w, "speed")


def _curve_speed(w):
    _open_clip_page(w, "speed", curve=True)


# (keys, what it does, function) - the keys MrCaptions did not have yet. Keys it already had are listed too, in
# the Shortcuts page, from ALL_KEYS.
NEW_KEYS = [
    ("J", "Play backward (press again: faster)", lambda w: w._easy_shuttle.j()),
    ("K", "Stop", lambda w: w._easy_shuttle.k()),
    ("L", "Play forward (press again: faster)", lambda w: w._easy_shuttle.l()),
    ("Shift+Return", "Play from the In point", _play_from_in),
    ("Alt+M", "Add a marker in a new colour", _marker_new_colour),
    ("Shift+M", "Go to the next marker", lambda w: _marker_jump(w, 1)),
    ("Alt+Shift+M", "Go to the previous marker", lambda w: _marker_jump(w, -1)),
    ("Ctrl+R", "Speed settings of the selected clip", _speed_panel),
    ("Shift+B", "Curve speed of the selected clip", _curve_speed),
    ("Ctrl+Shift+S", "Extract / restore the clip's audio", _extract_restore),
    ("Ctrl+.", "Volume up (selected clip)", lambda w: _volume_step(w, 1.0)),
    ("Ctrl+,", "Volume down (selected clip)", lambda w: _volume_step(w, -1.0)),
    ("`", "Linkage on / off", lambda w: w._set_toggle("linkage", not w.settings.get("linkage", True))),
    ("Shift+=", "Add a keyframe at the playhead", _kf_add),
    ("Alt+J", "Go to the previous keyframe", lambda w: _kf_jump(w, -1)),
    ("Alt+L", "Go to the next keyframe", lambda w: _kf_jump(w, 1)),
    ("Ctrl+Shift+K", "Delete the keyframe at the playhead", _kf_delete),
    ("Alt+Left", "Nudge the selection one frame earlier", lambda w: _nudge(w, -1)),
    ("Alt+Right", "Nudge the selection one frame later", lambda w: _nudge(w, 1)),
    ("Ctrl+Up", "Move the layer clip one track up", lambda w: _layer_move(w, 1)),
    ("Ctrl+Down", "Move the layer clip one track down", lambda w: _layer_move(w, -1)),
    ("Ctrl+Shift+D", "Delete and close the gap", _delete_close_gap),
    ("Ctrl+T", "Add text at the playhead", lambda w: w.add_layer("text", text="Default text")),
    ("Ctrl+Shift+C", "Crop the selected clip", lambda w: w.crop_clip()),
    ("Ctrl+Shift+F", "Mirror the selected clip", lambda w: w.mirror_clip()),
    ("Ctrl+Shift+R", "Reset the clip's transform", _reset_transform),
    ("Shift+X", "Select the clip under the playhead", _select_at_playhead),
    ("Ctrl+0", "Fit the whole edit in view", _fit),
    ("Ctrl+N", "New project", lambda w: w.new_project()),
]

# the keys MrCaptions already had (for the Shortcuts page)
OLD_KEYS = [
    ("Space", "Play / pause"), ("Ctrl+Z", "Undo"), ("Ctrl+Y / Ctrl+Shift+Z", "Redo"), ("Ctrl+B", "Split"),
    ("Ctrl+Shift+B", "Split all tracks"), ("Q", "Delete left of the playhead"), ("W", "Delete right of the playhead"),
    ("Delete / Backspace", "Delete"), ("Ctrl+C / Ctrl+X / Ctrl+V", "Copy / cut / paste"), ("Ctrl+D", "Duplicate"),
    ("Ctrl+A", "Select all"), ("Esc", "Deselect, back to Select"), ("A", "Select mode"), ("B", "Split mode"),
    ("[", "Select left"), ("]", "Select right"), ("V", "Turn the clip off / on"), ("M", "Add marker"),
    ("I / O", "In / Out point"), ("Alt+X", "Clear In / Out"), ("Ctrl+G", "Group"), ("Ctrl+Shift+G", "Ungroup"),
    ("Alt+G", "Compound clip"), ("Alt+Shift+G", "Undo compound clip"), ("Ctrl+Alt+C / Ctrl+Alt+V", "Copy / paste attributes"),
    ("Alt+K", "Keyframe graph"), ("Ctrl+J", "Match cut"), ("Left / Right", "One frame back / forward"),
    ("Shift+Left / Shift+Right", "One second back / forward"), ("Up / Down", "Previous / next cut"),
    ("Home / End", "Start / end"), ("P", "Main track magnet"), ("N", "Auto snapping"), ("S", "Preview axis"),
    ("Ctrl+= / Ctrl+-", "Zoom in / out"), ("Ctrl + mouse wheel", "Zoom at the mouse"), ("Shift+Z", "Fit the edit in view"),
    ("Ctrl+I", "Import media"), ("Ctrl+O", "Open project"), ("Ctrl+S", "Save"), ("Ctrl+E", "Export"),
    ("Ctrl+F", "Find and replace in captions"), ("F11", "Full screen"), ("Enter", "Start the export (export window)"),
]


def easy_keys(w):
    w._easy_shuttle = Shuttle(w)
    w._easy_keys = []
    taken = {s.key().toString() for s in w.findChildren(QShortcut)}
    for a in w.findChildren(QAction):
        for ks in a.shortcuts():
            taken.add(ks.toString())
    for key, _what, fn in NEW_KEYS:
        ks = QKeySequence(key)
        if ks.toString() in taken:  # never take a key the window already uses
            continue
        s = QShortcut(ks, w)
        s.setContext(Qt.WindowShortcut)
        s.activated.connect(lambda f=fn: None if w._typing() else _guard(w, f))
        w._easy_keys.append((key, s))
        if key in ("Alt+Left", "Alt+Right", "Ctrl+Up", "Ctrl+Down", "Shift+Return"):
            getattr(w, "_nav_shortcuts", []).append(s)  # lists and text boxes keep these keys for themselves
    # anything that starts normal playback or a seek by hand stops the backward shuttle
    old_play = w.toggle_play

    def toggle_play():
        w._easy_shuttle.stop()
        old_play()
    w.toggle_play = toggle_play


def _guard(w, fn):
    try:
        fn(w)
    except Exception:
        traceback.print_exc()


# ====================================================================================== empty timeline
class _DropHint(QFrame):
    """An Import button under the "Drag material here" text of an empty timeline (drag and drop already works;
    this gives a click as well)."""

    def __init__(self, w, parent):
        super().__init__(parent)
        self.w = w
        self.setObjectName("easyDropHint")
        self.setStyleSheet("QFrame#easyDropHint{background:transparent;border:none;}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        b = QPushButton("＋  Import media")
        b.setCursor(Qt.PointingHandCursor)
        b.setObjectName("accent")
        b.setToolTip("Import video, audio or pictures  (Ctrl+I)")
        b.clicked.connect(lambda: w.import_media())
        lay.addWidget(b)
        self.btn = b

    def place(self):
        tl = self.w.tl
        p = self.parentWidget()
        if p is None:
            return
        empty = not self.w.clips and not self.w.aclips
        self.setVisible(empty)
        if not empty:
            return
        cap_y = getattr(tl, "CAP_Y", 30)
        bot = min(tl.height() - 12, getattr(tl, "SFX_Y", 200) + getattr(tl, "SFX_H", 30))
        h = max(60, bot - cap_y - 8)
        cx = 20 + max(300, tl.width() - 40) / 2.0
        cy = cap_y + 4 + h / 2.0
        pt = tl.mapTo(p, QPointF(cx, cy).toPoint()) if p is not tl else QPointF(cx, cy).toPoint()
        sz = self.btn.sizeHint()
        self.setGeometry(int(pt.x() - sz.width() / 2), int(pt.y() + 16), sz.width(), sz.height())
        self.raise_()


def easy_drop_hint(w):
    sa = w.tl._scroll_area() if hasattr(w.tl, "_scroll_area") else None
    host = sa.viewport() if sa is not None else w.tl
    hint = _DropHint(w, host)
    w._easy_drop_hint = hint
    hint.setAttribute(Qt.WA_TransparentForMouseEvents, False)
    tm = QTimer(w)
    tm.setInterval(400)
    tm.timeout.connect(hint.place)
    tm.start()
    w._easy_drop_timer = tm
    hint.place()


# ====================================================================================== Details > Clip sub-tabs
_PAGES = [("video", "Video"), ("audio", "Audio"), ("speed", "Speed"), ("animation", "Animation"), ("adjust", "Adjust")]


def _sub_tab_css():
    return ("QPushButton{background:transparent;color:%s;border:none;border-bottom:2px solid transparent;"
            "padding:6px 10px;font-weight:600;}"
            "QPushButton:hover{color:%s;}"
            "QPushButton:checked{color:%s;border-bottom:2px solid %s;}"
            "QPushButton:disabled{color:#4A535E;}") % (DS.TEXT_SECONDARY, DS.TEXT_PRIMARY, DS.TEXT_PRIMARY, _ON)


def _card(title, *rows_or_widgets, reset=None, toggle=None):
    """A section card: title (+ optional on/off switch, reset button), then rows."""
    box = QFrame()
    box.setObjectName("panel")
    v = QVBoxLayout(box)
    v.setContentsMargins(10, 8, 10, 10)
    v.setSpacing(6)
    hd = QHBoxLayout()
    t = QLabel(title)
    t.setStyleSheet("font-weight:600;")
    hd.addWidget(t)
    hd.addStretch(1)
    if toggle is not None:
        hd.addWidget(toggle)
    if reset is not None:
        rb = QToolButton()
        rb.setText("Reset")
        rb.setToolTip("Reset %s" % title.lower())
        rb.setFixedHeight(22)
        rb.clicked.connect(reset)
        hd.addWidget(rb)
        box._reset_btn = rb
    v.addLayout(hd)
    for r in rows_or_widgets:
        if isinstance(r, QWidget):
            v.addWidget(r)
        else:
            v.addLayout(r)
    return box


def _form(*pairs):
    f = QFormLayout()
    f.setRowWrapPolicy(QFormLayout.WrapLongRows)
    f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    f.setVerticalSpacing(8)
    for lbl, fld in pairs:
        f.addRow(lbl, fld)
    return f


def _hrow(*ws):
    h = QHBoxLayout()
    h.setSpacing(6)
    for x in ws:
        if x is None:
            h.addStretch(1)
        else:
            h.addWidget(x)
    return h


def _take_rows(form, fields):
    """Take these field widgets (and their labels) out of a QFormLayout; returns [(label text, field)]."""
    out = []
    for fld in fields:
        lbl = form.labelForField(fld)
        txt = lbl.text() if isinstance(lbl, QLabel) else ""
        if isinstance(fld, QWidget):
            form.removeRow(fld) if False else None
        out.append((txt, fld))
    # QFormLayout.takeRow keeps the widgets alive (removeRow would delete them)
    for fld in fields:
        try:
            res = form.takeRow(fld)
            if res.labelItem is not None and res.labelItem.widget() is not None:
                res.labelItem.widget().hide()  # the card shows its own label
        except Exception:
            pass
    return out


class SpeedPanel(QWidget):
    """Speed page: Normal (one speed 0.1x-10x, slider + number, new length) or Curve (the ramp presets)."""

    def __init__(self, w):
        super().__init__()
        self.w = w
        self._sync = False
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        seg = QHBoxLayout()
        self.b_norm = QPushButton("Normal")
        self.b_curve = QPushButton("Curve")
        for b in (self.b_norm, self.b_curve):
            b.setCheckable(True)
            b.setStyleSheet(_sub_tab_css())
            seg.addWidget(b)
        seg.addStretch(1)
        grp = QButtonGroup(self)
        grp.setExclusive(True)
        grp.addButton(self.b_norm, 0)
        grp.addButton(self.b_curve, 1)
        self.b_norm.setChecked(True)
        v.addLayout(seg)
        self.stack = QStackedWidget()
        v.addWidget(self.stack)
        # Normal
        pn = QWidget()
        pv = QVBoxLayout(pn)
        pv.setContentsMargins(0, 0, 0, 0)
        self.sl = QSlider(Qt.Horizontal)
        self.sl.setRange(0, 1000)      # log scale 0.1x .. 10x, 1x in the middle
        self.sp = QDoubleSpinBox()
        self.sp.setRange(0.1, 10.0)
        self.sp.setDecimals(2)
        self.sp.setSingleStep(0.1)
        self.sp.setSuffix(" x")
        self.sp.setFixedWidth(84)
        self.len_lbl = QLabel("")
        self.len_lbl.setObjectName("hint")
        presets = QHBoxLayout()
        presets.setSpacing(4)
        for val in (0.5, 1.0, 1.5, 2.0, 3.0):
            b = QPushButton("%gx" % val)
            b.setFixedHeight(24)
            b.clicked.connect(lambda _=False, x=val: self.set_speed(x))
            presets.addWidget(b)
        presets.addStretch(1)
        self.pitch = QCheckBox("Change pitch (the voice goes higher when faster, lower when slower)")
        self.pitch.setToolTip("Off: the voice keeps its own pitch at any speed.")
        self.pitch.toggled.connect(self._pitch)
        pv.addWidget(_card("Speed", _hrow(self.sl, self.sp), presets, self.len_lbl, self.pitch,
                           reset=lambda: self.set_speed(1.0)))
        self.stack.addWidget(pn)
        # Curve: the existing ramp list moves here
        self.curve_box = QWidget()
        self.curve_v = QVBoxLayout(self.curve_box)
        self.curve_v.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(self.curve_box)
        grp.idClicked.connect(self._mode)
        self.sl.sliderPressed.connect(w.push_undo)
        self.sl.valueChanged.connect(self._from_slider)
        self.sl.sliderReleased.connect(self._commit_slider)
        self.sp.editingFinished.connect(lambda: self.set_speed(self.sp.value()))

    @staticmethod
    def to_pos(sp):
        import math
        return int(round((math.log10(max(0.1, min(10.0, sp))) + 1.0) * 500))

    @staticmethod
    def from_pos(pos):
        return round(10 ** (pos / 500.0 - 1.0), 2)

    def _mode(self, i):
        self.stack.setCurrentIndex(i)

    def show_curve(self, on):
        (self.b_curve if on else self.b_norm).setChecked(True)
        self.stack.setCurrentIndex(1 if on else 0)

    def _from_slider(self, pos):
        if self._sync:
            return
        sp = self.from_pos(pos)
        self._sync = True
        self.sp.setValue(sp)
        self._sync = False
        self._show_len(sp)
        if not self.sl.isSliderDown():
            self.set_speed(sp)

    def _commit_slider(self):
        self.set_speed(self.from_pos(self.sl.value()), undo=False)

    def _show_len(self, sp):
        c = self.w._sel_clip()
        if c is None:
            self.len_lbl.setText("")
            return
        src_len = max(0.0, float(c.get("out", 0.0)) - float(c.get("in", 0.0)))
        from .ui import fmt_time
        self.len_lbl.setText("Length: %s  →  %s" % (fmt_time(src_len / max(1e-6, Q.speed(c))), fmt_time(src_len / sp)))

    def set_speed(self, sp, undo=True):
        if self._sync:
            return
        w = self.w
        c = w._sel_clip()
        if c is None:
            return
        sp = round(max(0.1, min(10.0, float(sp))), 2)
        if abs(Q.speed(c) - sp) < 1e-3:
            self.sync()
            return
        kind, i = w.csel
        old = [dict(x) for x in w.clips]
        if undo:
            w.push_undo()
        c.pop("ramp", None)
        if abs(sp - 1.0) < 1e-3:
            c.pop("speed", None)
        else:
            c["speed"] = sp
        if kind == "v":
            w.caps = Q.remap_captions(old, w.clips, w.caps)
        w._seq_changed(keep_player=False)
        w._clip_tab_sync()

    def _pitch(self, on):
        if self._sync:
            return
        c = self.w._sel_clip()
        if c is None:
            return
        self.w.push_undo()
        if on:
            c["pitch"] = True
        else:
            c.pop("pitch", None)
        self.w.autosave()

    def sync(self):
        c = self.w._sel_clip()
        self.setEnabled(c is not None)
        if c is None:
            return
        sp = Q.speed(c)
        self._sync = True
        self.sl.setValue(self.to_pos(sp))
        self.sp.setValue(sp)
        self.pitch.setChecked(bool(c.get("pitch")))
        self.pitch.setVisible(bool((c.get("info") or {}).get("has_audio")))
        self._sync = False
        self._show_len(sp)


def easy_clip_pages(w):
    """Details > Clip: the long page becomes sub-tabs. The same controls move (nothing is rebuilt), so every
    connection and the existing sync code keep working."""
    page = w.clip_lbl.parentWidget() if hasattr(w, "clip_lbl") else None
    if page is None or page.layout() is None:
        return
    tabs = getattr(w, "details_tabs", None)
    if tabs is not None:
        # the Clip tab's real page in the Details tabs (the scroll area made in _clip_tab is emptied by
        # scroll_tab, so code that opened the Clip tab through it did nothing)
        for n in range(tabs.count()):
            pg = tabs.widget(n)
            if pg is not None and pg.isAncestorOf(page):
                w._clip_tab_w = pg
                break
    v = page.layout()
    # what is on the page now, in order
    widgets, form = [], None
    for k in range(v.count()):
        it = v.itemAt(k)
        if it.widget() is not None:
            widgets.append(it.widget())
        elif isinstance(it.layout(), QFormLayout):
            form = it.layout()
    if form is None:
        return
    _take_rows(form, [w.c_speed, w.c_ramp, w.c_mask, w.c_zoom, w.c_trans])
    # the volume / fade rows are layouts (h(...)) in the form: take them by row
    vol_row = fade_row = None
    for r in range(form.rowCount() - 1, -1, -1):
        li = form.itemAt(r, QFormLayout.LabelRole)
        fi = form.itemAt(r, QFormLayout.FieldRole)
        if li is None or fi is None:
            continue
        txt = li.widget().text() if li.widget() is not None else ""
        res = form.takeRow(r)
        if res.labelItem is not None and res.labelItem.widget() is not None:
            res.labelItem.widget().hide()
        lay_ = res.fieldItem.layout() if res.fieldItem is not None else None
        wid_ = res.fieldItem.widget() if res.fieldItem is not None else None
        if txt.startswith("Volume"):
            vol_row = lay_ or wid_
        elif txt.startswith("Fade"):
            fade_row = lay_ or wid_
    for wd in widgets:
        v.removeWidget(wd)
    # find the moved boxes by name
    mo_box, an_box, aj_box = getattr(w, "mo_box", None), getattr(w, "an_box", None), getattr(w, "aj_box", None)
    rest = [x for x in widgets if x not in (w.clip_lbl, mo_box, an_box, aj_box, w.c_clean, w.c_music)]
    voice_box = rest[0] if len(rest) > 0 else None
    bgrm_box = rest[1] if len(rest) > 1 else None

    # sub-tab bar
    bar = QHBoxLayout()
    bar.setSpacing(0)
    grp = QButtonGroup(page)
    grp.setExclusive(True)
    stack = QStackedWidget()
    btns = {}
    pages = {}
    for n, (key, lbl) in enumerate(_PAGES):
        b = QPushButton(lbl)
        b.setCheckable(True)
        b.setStyleSheet(_sub_tab_css())
        b.setCursor(Qt.PointingHandCursor)
        grp.addButton(b, n)
        bar.addWidget(b)
        btns[key] = b
        pg = QWidget()
        pl = QVBoxLayout(pg)
        pl.setContentsMargins(0, 4, 0, 0)
        pl.setSpacing(10)
        pages[key] = pl
        stack.addWidget(pg)
    bar.addStretch(1)
    grp.idClicked.connect(lambda i: (stack.setCurrentIndex(i), w.settings.__setitem__("clip_page", _PAGES[i][0])))

    def mk_widget(x):
        if x is None:
            return None
        if isinstance(x, QWidget):
            return x
        holder = QWidget()
        holder.setLayout(x)
        return holder

    # Video: mask, picture zoom, transition, transform (layers), background removal
    if mo_box is not None:
        pages["video"].addWidget(mo_box)  # position, scale, rotation first, like other editors
    pages["video"].addWidget(_card("Basic", _form(("Mask", w.c_mask), ("Zoom", w.c_zoom), ("Transition", w.c_trans))))
    tools = QWidget()
    tg = QGridLayout(tools)
    tg.setContentsMargins(0, 0, 0, 0)
    tg.setSpacing(6)
    for n, (lbl, fn, tip) in enumerate((
            ("Crop", w.crop_clip, "Crop the picture  (Ctrl+Shift+C)"),
            ("Mirror", w.mirror_clip, "Flip left-right  (Ctrl+Shift+F)"),
            ("Rotate 90°", w.rotate_clip, "Turn the picture a quarter"),
            ("Freeze", w.freeze_frame, "A still of the frame at the playhead"),
            ("Reverse", w.reverse_clip, "Play the clip backward"),
            ("Auto adjust", w.auto_adjust, "Brightness, contrast and colour from the picture"),
            ("Enhance", w.enhance_visual, "Cleaner, crisper picture (press again: off)"),
            ("Auto reframe", w.auto_reframe, "Follow the person into another shape (16:9 to 9:16)"))):
        b = QPushButton(lbl)
        b.setToolTip(tip)
        b.clicked.connect(lambda _=False, f=fn: _guard(w, lambda _w: f()))
        tg.addWidget(b, n // 2, n % 2)
    pages["video"].addWidget(_card("Quick tools", tools))
    if bgrm_box is not None:
        pages["video"].addWidget(bgrm_box)
    pages["video"].addStretch(1)

    # Audio: volume, fades, clean voice, voice changer, music
    def reset_audio():
        c = w._sel_clip()
        if c is None:
            return
        w.push_undo()
        c["vol"] = 1.0
        c.pop("fi", None)
        c.pop("fo", None)
        w._apply_volume()
        w._clip_tab_sync()
        w.tl.update()
        w.autosave()
    pages["audio"].addWidget(_card("Basic", _form(("Volume", mk_widget(vol_row)), ("Fade in / out", mk_widget(fade_row))),
                                   reset=reset_audio))
    pages["audio"].addWidget(w.c_clean)
    ext = QPushButton("Extract audio to its own clip  (Ctrl+Shift+S)")
    ext.clicked.connect(lambda: _guard(w, _extract_restore))
    pages["audio"].addWidget(ext)
    w._easy_extract_btn = ext
    if voice_box is not None:
        pages["audio"].addWidget(voice_box)
    pages["audio"].addWidget(w.c_music)
    pages["audio"].addStretch(1)

    # Speed: Normal / Curve
    spd = SpeedPanel(w)
    w._easy_speed = spd

    def follow_pitch():
        """The player: pitch kept (default) or going with the speed, for the clip under the playhead."""
        pl = getattr(w, "player", None)
        if pl is None or not hasattr(pl, "setPitchCompensation") or not w.clips:
            return
        j, _st = Q.locate(w.clips, w.cur_t())
        want = not (0 <= j < len(w.clips) and w.clips[j].get("pitch"))
        if getattr(w, "_easy_pitch_comp", None) != want:
            try:
                pl.setPitchCompensation(want)
            except Exception:
                pass
            w._easy_pitch_comp = want
    pt = QTimer(w)
    pt.setInterval(300)
    pt.timeout.connect(follow_pitch)
    pt.start()
    w._easy_pitch_timer = pt
    spd.curve_v.addWidget(_card("Curve", _form(("Preset", w.c_ramp)),
                                QLabel("Montage, Hero and Bullet change the speed over the clip.")))
    w.c_speed.hide()  # the free slider replaces the short list (the list stays for old code that reads it)
    pages["speed"].addWidget(spd)
    pages["speed"].addStretch(1)

    if an_box is not None:
        pages["animation"].addWidget(an_box)
    pages["animation"].addStretch(1)
    if aj_box is not None:
        pages["adjust"].addWidget(aj_box)
    pages["adjust"].addStretch(1)

    v.insertWidget(0, w.clip_lbl)
    v.insertLayout(1, bar)
    v.insertWidget(2, stack, 1)
    w._easy_clip_stack = stack
    w._easy_clip_btns = btns
    w._easy_clip_pages = pages
    first = w.settings.get("clip_page") or "video"
    idx = max(0, [k for k, _ in _PAGES].index(first) if first in [k for k, _ in _PAGES] else 0)
    btns[_PAGES[idx][0]].setChecked(True)
    stack.setCurrentIndex(idx)

    old_sync = w._clip_tab_sync

    def clip_tab_sync():
        old_sync()
        _pages_for_clip(w)
        spd.sync()
        c = w._sel_clip()
        kind = w.csel[0]
        ext.setVisible(kind == "v" and c is not None and bool((c.get("info") or {}).get("has_audio")))
        ext.setText("Put the audio back on the clip  (Ctrl+Shift+S)" if c is not None and c.get("detached")
                    else "Extract audio to its own clip  (Ctrl+Shift+S)")
    w._clip_tab_sync = clip_tab_sync
    old_focus = w._focus_clip_prop

    def focus_clip_prop(prop=None):
        old_focus(prop)
        if prop in ("speed", "transform"):
            _open_clip_page(w, "speed" if prop == "speed" else "video")
    w._focus_clip_prop = focus_clip_prop
    clip_tab_sync()


def _pages_for_clip(w):
    """Show only the sub-tabs that mean something for the selected clip (a sound file has no Video page)."""
    btns = getattr(w, "_easy_clip_btns", None)
    if not btns:
        return
    kind, i = w.csel
    c = w._sel_clip()
    if c is None:
        on = {k: True for k, _ in _PAGES}
    else:
        info = c.get("info") or {}
        has_v = bool(info.get("has_video")) or bool(info.get("image"))
        has_a = bool(info.get("has_audio")) and not c.get("detached")
        layer = kind == "a" and bool(c.get("vt"))
        on = {"video": has_v, "audio": has_a or (kind == "a" and not layer), "speed": not info.get("image"),
              "animation": layer, "adjust": has_v}
    cur = w._easy_clip_stack.currentIndex()
    for n, (k, _l) in enumerate(_PAGES):
        btns[k].setVisible(on[k])
    if not on[_PAGES[cur][0]]:
        for n, (k, _l) in enumerate(_PAGES):
            if on[k]:
                btns[k].setChecked(True)
                w._easy_clip_stack.setCurrentIndex(n)
                break


def _open_clip_page(w, key, curve=False):
    if w._sel_clip() is None:
        kind, i, c = w._quick_target(need_video=False)
        if c is None:
            return
        w._clip_selected(kind, i)
    if hasattr(w, "details_tabs") and hasattr(w, "_clip_tab_w"):
        if hasattr(w, "_det_stack"):
            w._det_stack.setCurrentIndex(1)
        if w.details_tabs.indexOf(w._clip_tab_w) >= 0:
            w.details_tabs.setCurrentWidget(w._clip_tab_w)
    btns = getattr(w, "_easy_clip_btns", {})
    keys = [k for k, _ in _PAGES]
    if key in btns:
        btns[key].setChecked(True)
        w._easy_clip_stack.setCurrentIndex(keys.index(key))
    if key == "speed" and hasattr(w, "_easy_speed"):
        w._easy_speed.show_curve(curve)


# ====================================================================================== Details > Layer sub-tabs
_LAYER_PAGES = [
    ("text", "Text", ("Text", "Font", "Size", "Weight", "Alignment", "Colors", "Style")),
    ("animation", "Animation", ("Entrance Anim", "Exit Anim", "Loop Anim", "Anim Preset", "In / Out Dur",
                                "Speed / Delay", "Loop / Count", "Dir / Easing", "Anim Intensity")),
    ("basic", "Position", ("Position X", "Position Y", "Rotation", "Flip", "Opacity", "Start / End", "Duration")),
]


def easy_layer_pages(w):
    """Details > Layer (a text or sticker): the long form becomes Text / Animation / Position sub-tabs. The rows
    move with their own labels, so the code that shows and hides them for stickers keeps working."""
    fld = getattr(w, "dly_text", None)
    if fld is None or fld.parentWidget() is None:
        return
    page = fld.parentWidget()
    v = page.layout()
    form = None
    for k in range(v.count()):
        lay = v.itemAt(k).layout()
        if isinstance(lay, QFormLayout) and lay.indexOf(fld) >= 0:
            form = lay
            break
    if form is None:
        return
    rows = []
    while form.rowCount():
        res = form.takeRow(0)
        lw = res.labelItem.widget() if res.labelItem is not None else None
        fi = res.fieldItem
        field = (fi.widget() or fi.layout()) if fi is not None else None
        rows.append((lw.text() if isinstance(lw, QLabel) else "", lw, field))
    idx = v.indexOf(form)
    v.removeItem(form)
    bar = QHBoxLayout()
    bar.setSpacing(0)
    grp = QButtonGroup(page)
    grp.setExclusive(True)
    stack = QStackedWidget()
    btns, forms = {}, {}
    for n, (key, lbl, _names) in enumerate(_LAYER_PAGES):
        b = QPushButton(lbl)
        b.setCheckable(True)
        b.setStyleSheet(_sub_tab_css())
        b.setCursor(Qt.PointingHandCursor)
        grp.addButton(b, n)
        bar.addWidget(b)
        btns[key] = b
        pg = QWidget()
        f = QFormLayout(pg)
        f.setContentsMargins(0, 6, 0, 0)
        f.setSpacing(7)
        f.setRowWrapPolicy(QFormLayout.WrapLongRows)
        f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        forms[key] = f
        stack.addWidget(pg)
    bar.addStretch(1)
    grp.idClicked.connect(stack.setCurrentIndex)
    where = {}
    for key, _lbl, names in _LAYER_PAGES:
        for nm in names:
            where[nm] = key
    for txt, lw, field in rows:
        key = where.get(txt, "basic")
        if field is None:
            continue
        if lw is not None:
            if isinstance(field, QWidget):
                forms[key].addRow(lw, field)
            else:
                forms[key].addRow(lw, field)
        else:
            forms[key].addRow(field) if isinstance(field, QWidget) else forms[key].addRow(field)
    v.insertLayout(idx, bar)
    v.insertWidget(idx + 1, stack)
    btns["text"].setChecked(True)
    w._easy_layer_btns = btns
    w._easy_layer_stack = stack
    old_sync = w._sync_layer_det

    def sync_layer_det():
        old_sync()
        lay = w._dly_cur() if hasattr(w, "_dly_cur") else None
        is_text = lay is None or lay.get("kind", "text") not in ("sticker", "logo", "subscribe", "arrow", "emoji")
        btns["text"].setVisible(is_text)
        if not is_text and stack.currentIndex() == 0:
            btns["basic"].setChecked(True)
            stack.setCurrentIndex(2)
    w._sync_layer_det = sync_layer_det


# ====================================================================================== main-track transform
_MAIN_PROPS = ("x", "y", "s", "r")


def _main_clip(w):
    kind, i = w.csel
    if kind == "v" and 0 <= i < len(w.clips) and not Q.is_blank(w.clips[i]):
        c = w.clips[i]
        info = c.get("info") or {}
        if info.get("has_video") or info.get("image"):
            return c
    return None


def easy_main_transform(w):
    """Details > Clip > Video > Transform for main-track clips too (position, scale, rotation with keyframes),
    not only for layer clips. The player and the export already move main-track clips (motion.main_state /
    main_filters); this only lets people set it. Opacity, flips and in / out animations stay layer-only: the
    main track has nothing under it to show through."""
    if not hasattr(w, "mo") or not hasattr(w, "_mo_clip"):
        return
    old_clip, old_lt, old_refresh, old_sync = w._mo_clip, w._mo_lt, w._mo_refresh, w._mo_sync

    def mo_clip():
        return old_clip() or _main_clip(w)

    def mo_lt(a):
        if a is _main_clip(w):
            return max(0.0, min(Q.dur(a), w._t - w.clip_start(a)))
        return old_lt(a)

    def mo_refresh():
        old_refresh()
        if _main_clip(w) is not None and w._mo_clip() is _main_clip(w):
            w._on_tick(w._t)

    def mo_jump(d):
        from . import motion as M
        a = w._mo_clip()
        if a is None:
            return
        lt = w._mo_lt(a)
        s0 = w._t - lt
        ts = M.key_times(a)
        nxt = [t for t in ts if t > lt + 0.02] if d > 0 else [t for t in ts if t < lt - 0.02]
        if nxt:
            w.seek(s0 + (nxt[0] if d > 0 else nxt[-1]))

    def mo_reset():
        a = w._mo_clip()
        if a is None:
            return
        if a is _main_clip(w):
            w.push_undo()
            tf = a.get("tf") or {}
            for k in _MAIN_PROPS:
                tf.pop(k, None)
            if not tf:
                a.pop("tf", None)
            kf = a.get("kf") or {}
            for k in _MAIN_PROPS:
                kf.pop(k, None)  # volume keyframes stay
            if not kf:
                a.pop("kf", None)
            w._mo_refresh()
            w._mo_sync()
        else:
            w.__class__._mo_reset(w)

    def mo_sync():
        old_sync()
        main = _main_clip(w) is not None and w._mo_clip() is _main_clip(w)
        lay_ok = not main
        if hasattr(w, "an_box"):
            w.an_box.setVisible(old_clip() is not None)
        row = w.mo.get("o")
        if row is not None:
            for x in row[:3]:
                x.setVisible(lay_ok)
            lab = getattr(w, "_easy_op_lbl", None)
            if lab is not None:
                lab.setVisible(lay_ok)
        for b in (getattr(w, "mo_fh", None), getattr(w, "mo_fv", None)):
            if b is not None:
                b.setVisible(lay_ok)

    w._mo_clip, w._mo_lt, w._mo_refresh, w._mo_jump, w._mo_sync = mo_clip, mo_lt, mo_refresh, mo_jump, mo_sync
    w._mo_reset = mo_reset
    # the Reset button was connected to the class method: send it to the new one
    from .i18n import tr
    for b in w.mo_box.findChildren(QPushButton):
        if b.text() == tr("reset_short"):
            try:
                b.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            b.clicked.connect(lambda _=False: mo_reset())
    # the opacity row's label, to hide it with the row
    sl = w.mo["o"][0]
    g = sl.parentWidget().layout() if sl.parentWidget() else None
    from PySide6.QtWidgets import QGridLayout as _G
    for lay in w.mo_box.findChildren(_G):
        idx = lay.indexOf(sl)
        if idx >= 0:
            r, _c, _rs, _cs = lay.getItemPosition(idx)
            it = lay.itemAtPosition(r, 0)
            if it is not None and it.widget() is not None:
                w._easy_op_lbl = it.widget()
    _ = g


# ====================================================================================== video cover
def cover_path(w):
    p = (getattr(w, "ov", None) or {}).get("cover")
    import os
    return p if p and os.path.isfile(p) else None


def _cover_set(w, path):
    w.push_undo()
    w.ov["cover"] = path
    w.autosave()
    _cover_look(w)


def cover_from_frame(w):
    """The picture in the player now (with its captions and texts) becomes the cover."""
    import os
    import time as _t
    img = w.view.grab_composite_frame()
    if img.isNull():
        w.status.setText("Open a video first")
        return
    d = w._proj_dir("cover")
    p = os.path.join(d, "cover_%d.jpg" % int(_t.time()))
    img.save(p, "JPG", 92)
    _cover_set(w, p)
    w.status.setText("✔ Cover set from the frame at the playhead")


def cover_from_file(w):
    import os
    import shutil
    p, _ = QFileDialog.getOpenFileName(w, "Cover picture", w.settings.get("last_dir", ""),
                                       "Pictures (*.jpg *.jpeg *.png *.webp)")
    if not p:
        return
    d = w._proj_dir("cover")
    dst = os.path.join(d, "cover_pick" + os.path.splitext(p)[1].lower())
    try:
        shutil.copyfile(p, dst)
    except OSError:
        dst = p
    _cover_set(w, dst)
    w.status.setText("✔ Cover picture set")


def cover_clear(w):
    if (w.ov or {}).get("cover"):
        w.push_undo()
        w.ov.pop("cover", None)
        w.autosave()
    _cover_look(w)


def _cover_look(w):
    lbl = getattr(w, "_easy_cover_lbl", None)
    if lbl is None:
        return
    p = cover_path(w)
    if p:
        pm = QPixmap(p)
        lbl.setPixmap(pm.scaled(176, 99, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lbl.setToolTip(p)
    else:
        lbl.setPixmap(QPixmap())
        lbl.setText("No cover yet")
    w._easy_cover_rm.setEnabled(bool(p))


def embed_cover(mp4, img, ffmpeg_path, nowin=0):
    """The cover goes into the MP4 as its thumbnail (players and Explorer show it) and next to it as
    <name>_cover.jpg (for YouTube). The video and sound are copied, not encoded again. Returns True when the
    thumbnail went in."""
    import os
    import subprocess
    base = os.path.splitext(mp4)[0]
    jpg = base + "_cover.jpg"
    try:
        subprocess.run([ffmpeg_path, "-nostdin", "-y", "-v", "error", "-i", img, "-frames:v", "1",
                        "-vf", "scale='min(1920,iw)':-2", "-q:v", "2", jpg], capture_output=True, timeout=60,
                       creationflags=nowin)
    except Exception:
        pass
    if not os.path.isfile(jpg):
        return False
    tmp = base + ".cover_tmp.mp4"
    try:
        r = subprocess.run([ffmpeg_path, "-nostdin", "-y", "-v", "error", "-i", mp4, "-i", jpg, "-map", "0",
                            "-map", "1", "-c", "copy", "-disposition:v:1", "attached_pic", "-movflags", "+faststart",
                            tmp], capture_output=True, timeout=600, creationflags=nowin)
        if r.returncode == 0 and os.path.isfile(tmp) and os.path.getsize(tmp) >= os.path.getsize(mp4) * 0.9:
            os.replace(tmp, mp4)
            return True
    except Exception:
        pass
    try:
        if os.path.isfile(tmp):
            os.remove(tmp)
    except OSError:
        pass
    return False


def easy_cover(w):
    """A Cover card on the Project page (shown when nothing is selected), like the cover button other editors put
    in front of the main track; and the export puts the cover into the video."""
    page = getattr(w, "_proj_det_w", None)
    if page is None:
        return
    head = next((l for l in page.findChildren(QLabel) if l.text() == "PROJECT SETTINGS"), None)
    lay = head.parentWidget().layout() if head is not None else None
    if lay is None:
        return
    lbl = QLabel("No cover yet")
    lbl.setFixedSize(176, 99)
    lbl.setAlignment(Qt.AlignCenter)
    lbl.setStyleSheet("background:#11151A;border:1px solid %s;border-radius:6px;color:%s;" % (DS.BORDER, DS.TEXT_SECONDARY))
    w._easy_cover_lbl = lbl
    b1 = QPushButton("Frame at playhead")
    b1.clicked.connect(lambda: _guard(w, cover_from_frame))
    b2 = QPushButton("Picture...")
    b2.clicked.connect(lambda: _guard(w, cover_from_file))
    rm = QPushButton("Remove")
    rm.clicked.connect(lambda: _guard(w, cover_clear))
    w._easy_cover_rm = rm
    note = QLabel("The export puts the cover into the video as its thumbnail and saves it next to the video as "
                  "a JPG.")
    note.setObjectName("hint")
    note.setWordWrap(True)
    card = _card("Cover", _hrow(lbl, None), _hrow(b1, b2, rm), note)
    k = lay.count() - 1 if lay.count() and lay.itemAt(lay.count() - 1).spacerItem() is not None else lay.count()
    lay.insertWidget(k, card)
    _cover_look(w)
    # the export: after a finished MP4, put the cover in
    from . import ui as U
    dlg_cls = U.ExportDialog
    if not getattr(dlg_cls, "_easy_cover_patched", False):
        orig = dlg_cls._finish

        def _finish(self, files):
            try:
                if not self.cancel.is_set():
                    win = self.win
                    img = cover_path(win)
                    mp4 = next((f for f in reversed(files or []) if isinstance(f, str) and f.lower().endswith(".mp4")),
                               None)
                    if img and mp4:
                        from . import media
                        from .paths import tool
                        if embed_cover(mp4, img, tool("ffmpeg"), media.NOWIN):
                            import os
                            files = list(files) + [os.path.splitext(mp4)[0] + "_cover.jpg"]
            except Exception:
                traceback.print_exc()
            return orig(self, files)
        dlg_cls._finish = _finish
        dlg_cls._easy_cover_patched = True
    old_restore = w.restore_state

    def restore_state(st):
        r = old_restore(st)
        _cover_look(w)
        return r
    w.restore_state = restore_state


# ====================================================================================== settings window
class SettingsDialog(QDialog):
    """One small settings window: what most people change, in five pages."""

    def __init__(self, w):
        super().__init__(w)
        self.w = w
        self.setWindowTitle("Settings")
        self.setMinimumSize(640, 460)
        self.setStyleSheet("QDialog{background:%s;}" % DS.BG_PANEL if hasattr(DS, "BG_PANEL") else "")
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setFixedWidth(150)
        self.nav.setObjectName("easySettingsNav")
        self.nav.setStyleSheet("QListWidget#easySettingsNav{background:%s;border:none;border-right:1px solid %s;"
                               "padding:10px 6px;outline:0;}"
                               "QListWidget#easySettingsNav::item{padding:8px 10px;border-radius:6px;}"
                               "QListWidget#easySettingsNav::item:selected{background:%s;color:%s;}"
                               % (DS.BG_HOVER, DS.BORDER, DS.ACCENT_GREEN_TINT, DS.TEXT_PRIMARY))
        self.stack = QStackedWidget()
        h.addWidget(self.nav)
        right = QVBoxLayout()
        right.setContentsMargins(18, 14, 18, 14)
        right.addWidget(self.stack, 1)
        close = QPushButton("Close")
        close.setObjectName("accent")
        close.clicked.connect(self.accept)
        right.addLayout(_hrow(None, close))
        h.addLayout(right, 1)
        for name, page in (("General", self._general()), ("Editing", self._editing()), ("Playback", self._playback()),
                           ("Export", self._export()), ("Shortcuts", self._shortcuts())):
            self.nav.addItem(name)
            self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

    def _page(self, title, *rows):
        pg = QWidget()
        v = QVBoxLayout(pg)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        t = QLabel(title)
        t.setStyleSheet("font-size:15px;font-weight:700;")
        v.addWidget(t)
        grow = False
        for r in rows:
            if isinstance(r, QTableWidget):
                v.addWidget(r, 1)
                grow = True
            elif isinstance(r, QWidget):
                v.addWidget(r)
            else:
                v.addLayout(r)
        if not grow:
            v.addStretch(1)
        return pg

    def _check(self, text, key, default, fn, tip=""):
        cb = QCheckBox(text)
        cb.setChecked(bool(self.w.settings.get(key, default)))
        cb.setToolTip(tip)
        cb.toggled.connect(fn)
        return cb

    def _general(self):
        w = self.w
        lang = QComboBox()
        src = getattr(w, "lang_combo", None) or getattr(w, "lang_box", None)
        if isinstance(src, QComboBox):
            for k in range(src.count()):
                lang.addItem(src.itemText(k), src.itemData(k))
            lang.setCurrentIndex(src.currentIndex())
            lang.currentIndexChanged.connect(src.setCurrentIndex)
        else:
            lang.addItem("English")
            lang.setEnabled(False)
        theme = QComboBox()
        try:
            from . import themes
            cur = w.settings.get("ui_theme") or themes.DEFAULT
            for tid, t in themes.THEMES.items():
                theme.addItem(t["name"], tid)
            theme.setCurrentIndex(max(0, theme.findData(cur)))

            def pick(_i):
                from . import ui_simple
                ui_simple._pick_theme(w, theme.currentData())
            theme.currentIndexChanged.connect(pick)
        except Exception:
            theme.setEnabled(False)
        upd = self._check("Tell me when a new version is out", "update_notify", True,
                          lambda on: self._set("update_notify", on))
        return self._page("General", _form(("Language", lang), ("Theme", theme)), upd)

    def _set(self, key, val):
        from .ui import save_settings
        self.w.settings[key] = val
        save_settings(self.w.settings)

    def _editing(self):
        w = self.w
        magnet = self._check("Main track magnet (P): no gaps on the main track", "snap", True,
                             lambda on: w.act_snap.setChecked(on) if hasattr(w, "act_snap") else w._set_snap(on))
        snap = self._check("Auto snapping (N): clips catch on edges and the playhead", "snapping", True,
                           lambda on: w._set_toggle("snapping", on))
        link = self._check("Linkage (`): texts and layers move with their main-track clip", "linkage", True,
                           lambda on: w._set_toggle("linkage", on))
        axis = self._check("Preview axis (S): preview the frame under the mouse", "preview_axis", False,
                           lambda on: w._set_toggle("preview_axis", on))
        wave = self._check("Show audio waveforms on clips", "waveform", True, lambda on: w._set_toggle("waveform", on))
        sz = self._check("Safe zone guides in the player", "safe_zone", False, lambda on: w._set_toggle("safe_zone", on))
        return self._page("Editing", magnet, snap, link, axis, wave, sz)

    def _playback(self):
        w = self.w
        half = self._check("Smoother preview on slow PCs (half-size preview)", "half", False,
                           lambda on: w.act_half.setChecked(on) if hasattr(w, "act_half") else w._set_half(on))
        speed = QComboBox()
        for s in (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            speed.addItem("%gx" % s, s)
        speed.setCurrentIndex(max(0, speed.findData(float(getattr(w, "_preview_speed", 1.0)))))
        speed.currentIndexChanged.connect(lambda _i: w.set_preview_speed(speed.currentData()))
        loop = QCheckBox("Loop playback")
        loop.setChecked(bool(getattr(w, "_loop_playback", False)))
        loop.toggled.connect(w.set_loop_playback)
        return self._page("Playback", half, _form(("Preview speed", speed)), loop)

    def _export(self):
        w = self.w
        folder = QLineEdit(w.settings.get("export_folder") or "")
        folder.setPlaceholderText("Next to the video (default)")
        folder.setReadOnly(True)
        pick = QPushButton("Change...")

        def choose():
            d = QFileDialog.getExistingDirectory(self, "Export folder", folder.text() or "")
            if d:
                folder.setText(d)
                self._set("export_folder", d)
        pick.clicked.connect(choose)
        clear = QPushButton("Default")
        clear.clicked.connect(lambda: (folder.setText(""), self._set("export_folder", "")))
        bg = self._check("Keep editing while it exports (export in the background)", "export_bg", False,
                         lambda on: self._set("export_bg", on))
        note = QLabel("Resolution, quality and format are picked in the Export window each time.")
        note.setObjectName("hint")
        note.setWordWrap(True)
        return self._page("Export", _form(("Export folder", _hrow_w(folder, pick, clear))), bg, note)

    def _shortcuts(self):
        tbl = QTableWidget(0, 2)
        tbl.setHorizontalHeaderLabels(["Keys", "What it does"])
        tbl.verticalHeader().hide()
        tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        tbl.setSelectionMode(QTableWidget.NoSelection)
        rows = list(OLD_KEYS) + [(k, wh) for k, wh, _f in NEW_KEYS]
        live = {k for k, _s in getattr(self.w, "_easy_keys", [])}
        for k, wh in rows:
            if (k, wh) in [(a, b) for a, b, _ in NEW_KEYS] and k not in live:
                continue
            r = tbl.rowCount()
            tbl.insertRow(r)
            tbl.setItem(r, 0, QTableWidgetItem(k))
            tbl.setItem(r, 1, QTableWidgetItem(wh))
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        tbl.horizontalHeader().setStretchLastSection(True)
        self.keys_table = tbl
        return self._page("Shortcuts", tbl)


def _hrow_w(*ws):
    holder = QWidget()
    holder.setLayout(_hrow(*ws))
    return holder


def open_settings(w):
    d = SettingsDialog(w)
    w._easy_settings_dlg = d
    d.exec()


def easy_settings(w):
    """A gear button next to Export and Settings... in the File menu."""
    from .i18n import tr
    btn = QToolButton()
    btn.setObjectName("easySettingsBtn")
    btn.setIcon(_icon(_draw_gear, 18))
    btn.setIconSize(QSize(18, 18))
    btn.setFixedSize(32, 30)
    btn.setToolTip("Settings")
    btn.setStyleSheet("QToolButton{background:transparent;border:1px solid transparent;border-radius:6px;}"
                      "QToolButton:hover{background:%s;border-color:%s;}" % (DS.BG_HOVER, DS.BORDER))
    btn.clicked.connect(lambda: open_settings(w))
    w._easy_settings_btn = btn
    exp = getattr(w, "export_btn", None) or getattr(w, "top_export_btn", None)
    placed = False
    if exp is not None and exp.parentWidget() is not None and exp.parentWidget().layout() is not None:
        lay = exp.parentWidget().layout()
        k = lay.indexOf(exp)
        if k >= 0:
            lay.insertWidget(k, btn)
            placed = True
    top = w.findChild(QWidget, "topHeaderBar")
    if not placed and top is not None:
        for b in top.findChildren(QPushButton):
            if b.text().strip().endswith("Export") and b.parentWidget() is not None and b.parentWidget().layout():
                lay = b.parentWidget().layout()
                k = lay.indexOf(b)
                if k >= 0:
                    lay.insertWidget(k, btn)
                    placed = True
                    break
    for b in w.findChildren(QToolButton, "menubtn"):
        if b.text() == tr("menu_file") and b.menu() is not None:
            m = b.menu()
            a = QAction("Settings...", w)
            a.triggered.connect(lambda _=False: open_settings(w))
            acts = m.actions()
            sep_after = next((x for x in acts if x.isSeparator()), None)
            m.insertAction(sep_after, a) if sep_after is not None else m.addAction(a)
            break


# ====================================================================================== apply
def apply(w):
    """Each part on its own: one failing leaves the others and the window working."""
    for fn in (easy_toolbar, easy_keys, easy_drop_hint, easy_main_transform, easy_clip_pages, easy_layer_pages,
               easy_settings, easy_cover):
        try:
            fn(w)
        except Exception:
            traceback.print_exc()
