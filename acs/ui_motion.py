"""Details → Clip: Transform (with keyframes), Animation and Color - a mixin of MainWindow.

Transform / Animation work on clips of the video tracks (layers); Color works on every video clip."""
import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QSlider, QToolButton, QVBoxLayout, QWidget)

from . import motion as M
from . import sequence as Q
from .i18n import tr

# prop: (label key, slider min, max, shown factor, suffix)
T_ROWS = [("x", "pos_x", -150, 150, 100, " %"), ("y", "pos_y", -150, 150, 100, " %"),
          ("s", "scale", 5, 400, 100, " %"), ("r", "rotation", -360, 360, 1, "°"),
          ("o", "opacity", 0, 100, 100, " %")]
A_ROWS = [("br", "brightness", -100, 100, 100), ("ct", "contrast", 50, 150, 100), ("sat", "saturation", 0, 200, 100),
          ("temp", "temperature", -100, 100, 100), ("vig", "vignette", 0, 100, 100)]


_FOLDED = set()  # titles of the boxes folded in this run


def _box(title):
    """A Details section with a title that folds it (▾ open, ▸ folded)."""
    box = QFrame()
    box.setObjectName("panel")
    outer = QVBoxLayout(box)
    outer.setContentsMargins(10, 6, 10, 8)
    outer.setSpacing(4)
    t = QPushButton()
    t.setObjectName("foldhead")
    t.setCheckable(True)
    t.setCursor(Qt.PointingHandCursor)
    t.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    body = QWidget()
    v = QVBoxLayout(body)
    v.setContentsMargins(0, 2, 0, 0)
    v.setSpacing(6)

    def show(open_):
        t.setText(("▾  " if open_ else "▸  ") + title)
        body.setVisible(open_)
        (_FOLDED.discard if open_ else _FOLDED.add)(title)
    t.setChecked(title not in _FOLDED)
    t.toggled.connect(show)
    show(t.isChecked())
    outer.addWidget(t)
    outer.addWidget(body)
    return box, v


class MotionMixin:
    # ------------------------------------------------------------------ building
    def _motion_boxes(self):
        """The three boxes for the Clip tab: Transform, Animation, Color."""
        self._mo_sync_on = False
        self._mo_last = (None, 0.0)
        self._mo_save = QTimer(self)
        self._mo_save.setSingleShot(True)
        self._mo_save.setInterval(500)
        self._mo_save.timeout.connect(self._mo_saved)
        out = []

        # Transform
        box, v = _box("⤧  " + tr("transform"))
        self.mo_hint = QLabel(tr("transform_tip"))
        self.mo_hint.setObjectName("hint")
        self.mo_hint.setWordWrap(True)
        v.addWidget(self.mo_hint)
        g = QGridLayout()
        g.setHorizontalSpacing(6)
        self.mo = {}
        for r, (k, lab, lo, hi, fac, suf) in enumerate(T_ROWS):
            sl = QSlider(Qt.Horizontal)
            sl.setRange(lo, hi)
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(0)
            sp.setSuffix(suf)
            sp.setFixedWidth(70)
            sp.setButtonSymbols(QDoubleSpinBox.NoButtons)
            sl.setMinimumWidth(50)
            kb = QPushButton("◇")
            kb.setFixedWidth(34)
            kb.setStyleSheet("padding: 0px; font-size: 15px;")
            kb.setToolTip(tr("kf_tip"))
            kb.setCheckable(True)
            sl.valueChanged.connect(lambda x, sp=sp: (sp.blockSignals(True), sp.setValue(x), sp.blockSignals(False)))
            sl.valueChanged.connect(lambda x, k=k, fac=fac: self._mo_set(k, x / float(fac)))
            sp.valueChanged.connect(lambda x, sl=sl: sl.setValue(int(round(x))))
            kb.clicked.connect(lambda _=False, k=k: self._mo_key(k))
            g.addWidget(QLabel(tr(lab)), r, 0)
            g.addWidget(sl, r, 1)
            g.addWidget(sp, r, 2)
            g.addWidget(kb, r, 3)
            self.mo[k] = (sl, sp, kb, fac)
        v.addLayout(g)
        self.mo_fh = QPushButton("⇋")
        self.mo_fv = QPushButton("⇅")
        for b, key in ((self.mo_fh, "fh"), (self.mo_fv, "fv")):
            b.setToolTip(tr("flip_h" if key == "fh" else "flip_v"))
            b.setFixedWidth(40)
            b.setCheckable(True)
            b.clicked.connect(lambda on, key=key: self._mo_flip(key, on))
        self.mo_prev = QPushButton("◀")
        self.mo_prev.setToolTip(tr("kf_prev"))
        self.mo_prev.setFixedWidth(40)
        self.mo_prev.clicked.connect(lambda: self._mo_jump(-1))
        self.mo_next = QPushButton("▶")
        self.mo_next.setToolTip(tr("kf_next"))
        self.mo_next.setFixedWidth(40)
        self.mo_next.clicked.connect(lambda: self._mo_jump(1))
        rs = QPushButton(tr("reset_short"))
        rs.clicked.connect(self._mo_reset)
        row = QHBoxLayout()
        for w in (self.mo_fh, self.mo_fv):
            row.addWidget(w)
        row.addStretch(1)
        for w in (self.mo_prev, self.mo_next, rs):
            row.addWidget(w)
        v.addLayout(row)
        self.mo_box = box
        out.append(box)

        # Animation
        box, v = _box("✦  " + tr("animation"))
        g = QGridLayout()
        self.an = {}
        for r, (k, ids, dk, dflt) in enumerate((("in", M.ANIM_IN, "in_d", 0.5), ("out", M.ANIM_OUT, "out_d", 0.5),
                                                ("loop", M.ANIM_LOOP, "loop_p", 1.0))):
            cb = QComboBox()
            for a in ids:
                cb.addItem(tr("an_" + a) if a != "none" else tr("none"), a)
            sp = QDoubleSpinBox()
            sp.setRange(0.1, 10.0)
            sp.setSingleStep(0.1)
            sp.setDecimals(1)
            sp.setSuffix(" s")
            sp.setValue(dflt)
            sp.setFixedWidth(70)
            cb.setMinimumWidth(60)
            sp.setToolTip(tr("anim_len") if k != "loop" else tr("anim_period"))
            cb.currentIndexChanged.connect(lambda _i, k=k: self._an_set())
            sp.valueChanged.connect(lambda _x, k=k: self._an_set())
            g.addWidget(QLabel(tr("anim_" + k)), r, 0)
            g.addWidget(cb, r, 1)
            g.addWidget(sp, r, 2)
            self.an[k] = (cb, sp, dk)
        v.addLayout(g)
        self.an_box = box
        out.append(box)

        # Color
        box, v = _box("🎨  " + tr("color_look"))
        self.lk = QComboBox()
        for lid, _vals in M.LOOKS:
            self.lk.addItem(tr("look_" + lid), lid)
        self.lk.currentIndexChanged.connect(lambda _i: self._adj_look())
        self.lut_btn = QPushButton(".cube LUT...")
        self.lut_btn.clicked.connect(self._adj_lut)
        hl = QHBoxLayout()
        hl.addWidget(QLabel(tr("look")))
        hl.addWidget(self.lk, 1)
        hl.addWidget(self.lut_btn)
        v.addLayout(hl)
        g = QGridLayout()
        self.aj = {}
        for r, (k, lab, lo, hi, fac) in enumerate(A_ROWS):
            sl = QSlider(Qt.Horizontal)
            sl.setRange(lo, hi)
            val = QLabel("")
            val.setFixedWidth(44)
            sl.setMinimumWidth(50)
            sl.valueChanged.connect(lambda x, val=val, fac=fac, k=k: val.setText(
                "%+d" % x if k in ("br", "temp") else "%d%%" % x))
            sl.valueChanged.connect(lambda x, k=k, fac=fac: self._adj_set(k, x / float(fac)))
            g.addWidget(QLabel(tr(lab)), r, 0)
            g.addWidget(sl, r, 1)
            g.addWidget(val, r, 2)
            self.aj[k] = (sl, fac)
        v.addLayout(g)
        ar = QPushButton(tr("reset_short"))
        ar.clicked.connect(self._adj_reset)
        self.aj_all = QPushButton(tr("color_all"))
        self.aj_all.setToolTip(tr("color_all_tip"))
        self.aj_all.clicked.connect(self._adj_all)
        hl = QHBoxLayout()
        hl.addWidget(self.aj_all)
        hl.addStretch(1)
        hl.addWidget(ar)
        v.addLayout(hl)
        self.aj_box = box
        out.append(box)
        return out

    # ------------------------------------------------------------------ helpers
    def _mo_clip(self):
        kind, i = self.csel
        if kind == "a" and 0 <= i < len(self.aclips) and self.aclips[i].get("vt"):
            return self.aclips[i]
        return None

    def _col_clip(self):
        c = self._sel_clip()
        return c if c is not None and c["info"].get("has_video") else None

    def _mo_lt(self, a):
        return max(0.0, min(Q.dur(a), self._t - a["start"]))

    def _mo_undo(self, key):
        """One undo step per gesture: a new one when the value changes after a pause or on another control."""
        now = time.time()
        if self._mo_last[0] != key or now - self._mo_last[1] > 1.2:
            self.push_undo()
        self._mo_last = (key, now)

    def _mo_refresh(self):
        """Redraw the player and the timeline now; save a moment later."""
        if self.clips:
            self.view.vlayers = self._vt_layers(self._t)
        self.view.update()
        self.tl.update()
        self._mo_save.start()

    def _mo_saved(self):
        if hasattr(self, "autosave"):
            self.autosave()

    # ------------------------------------------------------------------ transform
    def _mo_set(self, k, v):
        if self._mo_sync_on:
            return
        a = self._mo_clip()
        if a is None:
            return
        self._mo_undo(("t", id(a), k))
        M.set_value(a, k, self._mo_lt(a), v)  # opacity too: a keyframe when it has keyframes
        self._mo_refresh()

    def _mo_key(self, k):
        a = self._mo_clip()
        if a is None:
            return
        self.push_undo()
        M.toggle_key(a, k, self._mo_lt(a))
        self._mo_refresh()
        self._mo_sync()

    def _mo_flip(self, key, on):
        a = self._mo_clip()
        if a is None or self._mo_sync_on:
            return
        self.push_undo()
        if on:
            a.setdefault("tf", {})[key] = True
        else:
            (a.get("tf") or {}).pop(key, None)
        self._mo_refresh()

    def _mo_reset(self):
        a = self._mo_clip()
        if a is None:
            return
        self.push_undo()
        a.pop("tf", None)
        a.pop("kf", None)
        self._mo_refresh()
        self._mo_sync()

    def _mo_jump(self, d):
        a = self._mo_clip()
        if a is None:
            return
        lt = self._t - a["start"]
        ts = M.key_times(a)
        nxt = [t for t in ts if t > lt + 0.02] if d > 0 else [t for t in ts if t < lt - 0.02]
        if nxt:
            self.seek(a["start"] + (nxt[0] if d > 0 else nxt[-1]))

    # ------------------------------------------------------------------ animation
    def _an_set(self):
        if self._mo_sync_on:
            return
        a = self._mo_clip()
        if a is None:
            return
        self._mo_undo(("a", id(a)))
        an = {}
        for k, (cb, sp, dk) in self.an.items():
            if cb.currentData() != "none":
                an[k] = cb.currentData()
                an[dk] = round(sp.value(), 2)
        if an:
            a["anim"] = an
        else:
            a.pop("anim", None)
        self._mo_refresh()

    # ------------------------------------------------------------------ colour
    def _adj_set(self, k, v):
        if self._mo_sync_on:
            return
        c = self._col_clip()
        if c is None:
            return
        self._mo_undo(("c", id(c), k))
        c.setdefault("adj", {})[k] = v
        self._adj_changed(c)

    def _adj_look(self):
        if self._mo_sync_on:
            return
        c = self._col_clip()
        if c is None:
            return
        self.push_undo()
        lid = self.lk.currentData()
        c["adj"] = {} if lid == "none" else {"look": lid}  # a look starts from its own values
        self._adj_changed(c)
        self._mo_sync()

    def _adj_lut(self):
        c = self._sel_clip()
        if c is None:
            return
        from PySide6.QtWidgets import QFileDialog
        p, _ = QFileDialog.getOpenFileName(self, "Import .cube LUT", "", "3D LUT (*.cube)")
        if not p:
            return
        self.push_undo()
        c.setdefault("adj", {})["lut"] = p
        self._seq_changed(keep_player=True)
        self.status.setText("✔ LUT: " + os.path.basename(p))

    def _adj_reset(self):
        c = self._col_clip()
        if c is None:
            return
        self.push_undo()
        c.pop("adj", None)
        self._adj_changed(c)
        self._mo_sync()

    def _adj_all(self):
        """The selected clip's colour on every video clip (main track and layers)."""
        c = self._col_clip()
        if c is None:
            return
        self.push_undo()
        import copy
        for x in self.clips + [a for a in self.aclips if a.get("vt")]:
            if x is not c and x["info"].get("has_video"):
                if c.get("adj"):
                    x["adj"] = copy.deepcopy(c["adj"])
                else:
                    x.pop("adj", None)
        self._adj_changed(c)
        self.status.setText("✔ " + tr("applied"))

    def _adj_changed(self, c):
        if not c.get("adj"):
            c.pop("adj", None)
        self.view._adj_cache = (None, None)
        self.__dict__.get("_vt_adj", {}).pop(id(c), None)
        self._mo_refresh()

    # ------------------------------------------------------------------ show the selected clip's values
    def _mo_sync(self):
        if not hasattr(self, "mo"):
            return
        a = self._mo_clip()
        c = self._col_clip()
        self.mo_box.setVisible(a is not None)
        self.an_box.setVisible(a is not None)
        self.aj_box.setVisible(c is not None)
        self._mo_sync_on = True
        try:
            if a is not None:
                lt = self._mo_lt(a)
                t = M.tf(a)
                for k, (sl, sp, kb, fac) in self.mo.items():
                    v = M.base(a, k, lt)
                    sl.setValue(int(round(v * fac)))
                    sp.setValue(round(v * fac))
                    if True:
                        on = M.has_key(a, k, lt)
                        has = bool((a.get("kf") or {}).get(k))
                        kb.setChecked(on)
                        kb.setText("◆" if on else ("◈" if has else "◇"))
                self.mo_fh.setChecked(bool(t.get("fh")))
                self.mo_fv.setChecked(bool(t.get("fv")))
                ts = M.key_times(a)
                self.mo_prev.setEnabled(any(x < lt - 0.02 for x in ts))
                self.mo_next.setEnabled(any(x > lt + 0.02 for x in ts))
                an = a.get("anim") or {}
                for k, (cb, sp, dk) in self.an.items():
                    cb.setCurrentIndex(max(0, cb.findData(an.get(k, "none"))))
                    sp.setValue(float(an.get(dk, 1.0 if k == "loop" else 0.5)))
            if c is not None:
                v = M.adj(c)
                self.lk.setCurrentIndex(max(0, self.lk.findData((c.get("adj") or {}).get("look") or "none")))
                for k, (sl, fac) in self.aj.items():
                    sl.setValue(int(round(v[k] * fac)))
        finally:
            self._mo_sync_on = False

    def _mo_tick(self):
        """While a layer with keyframes is selected, its sliders follow the playhead."""
        a = self._mo_clip() if hasattr(self, "mo") else None
        if a is not None and a.get("kf"):
            if not any(sl.isSliderDown() for sl, _sp, _kb, _f in self.mo.values()):
                self._mo_sync()
