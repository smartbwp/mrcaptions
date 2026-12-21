"""Details → Clip: Voice changer - a mixin of MainWindow.

Pick a voice (Deeper, Lighter, Older ...) and a feeling (Calm, Energetic ...), fine-tune with the sliders.
The changed voice is rendered in the background into the project's audio folder and the clip plays that file, so
the preview, the captions and the export all hear the new voice. The original file is never changed: "Original
voice" brings it back at any time, and the settings can be changed again later."""
import os

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSlider

from . import autotune as AT
from . import voicefx as VF
from .i18n import tr

# key, label key, slider min, max, slider steps per unit, suffix
V_ROWS = [("pitch", "vfx_pitch", -12, 12, 2, " st"), ("formant", "vfx_formant", -25, 25, 1, " %"),
          ("bass", "vfx_bass", -12, 12, 2, " dB"), ("treble", "vfx_treble", -12, 12, 2, " dB"),
          ("presence", "vfx_presence", -12, 12, 2, " dB"), ("energy", "vfx_energy", -1, 1, 100, "")]


PREVIEW_LEN = 10.0  # seconds made first, from the playhead, so the new voice is heard at once
PREVIEW_MIN = 16.0  # clips shorter than this are made whole straight away (that is quick)


class _VBridge(QObject):
    preview = Signal(object)
    progress = Signal(float)
    done = Signal(object)
    failed = Signal(str)


def _t(key, fallback):
    v = tr(key)
    return fallback if v == key else v


class VoiceFxMixin:
    # ------------------------------------------------------------------ building
    def _voice_box(self):
        from .ui_motion import _box
        box, v = _box("🎙  " + _t("vfx_title", "Voice changer"))
        self._vf_syncing = False
        self._vf_job = None       # the render that runs now
        self._vf_again = False    # settings changed while it ran: render once more when it ends
        self._vf_timer = QTimer(self)
        self._vf_timer.setSingleShot(True)
        self._vf_timer.setInterval(650)
        self._vf_timer.timeout.connect(self._vf_apply_sel)
        hint = QLabel(_t("vfx_hint", "Change how your voice sounds. The original file is kept."))
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        g = QGridLayout()
        g.setHorizontalSpacing(6)
        self.vf_mode = QComboBox()
        for k, nm, *_r in VF.MODES:
            self.vf_mode.addItem(_t("vfx_m_" + k, nm), k)
        self.vf_emotion = QComboBox()
        for k, nm, *_r in VF.EMOTIONS:
            self.vf_emotion.addItem(_t("vfx_e_" + k, nm), k)
        self.vf_effect = QComboBox()
        for k in VF.EFFECTS:
            self.vf_effect.addItem(_t("vfx_fx_" + k, k.capitalize() if k != "none" else "None"), k)
        g.addWidget(QLabel(_t("vfx_voice", "Voice")), 0, 0)
        g.addWidget(self.vf_mode, 0, 1, 1, 2)
        g.addWidget(QLabel(_t("vfx_feeling", "Feeling")), 1, 0)
        g.addWidget(self.vf_emotion, 1, 1, 1, 2)
        self.vf_sl, self.vf_val = {}, {}
        for r, (k, lab, lo, hi, steps, suf) in enumerate(V_ROWS, start=2):
            sl = QSlider(Qt.Horizontal)
            sl.setRange(int(lo * steps), int(hi * steps))
            sl.setMinimumWidth(60)
            val = QLabel()
            val.setStyleSheet("color:#9aa5b4;font-size:11px;min-width:52px;")
            sl.valueChanged.connect(lambda _x, k=k: self._vf_slider(k))
            g.addWidget(QLabel(_t(lab, k.capitalize())), r, 0)
            g.addWidget(sl, r, 1)
            g.addWidget(val, r, 2)
            self.vf_sl[k], self.vf_val[k] = sl, val
        r = 2 + len(V_ROWS)
        g.addWidget(QLabel(_t("vfx_effect", "Effect")), r, 0)
        g.addWidget(self.vf_effect, r, 1, 1, 2)
        # auto-tune: one pick, key found from the voice unless chosen
        self.vf_tune = QComboBox()
        for k, nm, _rt, _am in AT.PRESETS:
            self.vf_tune.addItem(_t("vfx_t_" + k, nm), k)
        self.vf_key = QComboBox()
        self.vf_key.addItem(_t("vfx_key_auto", "Auto (from the voice)"), "auto")
        for nt in AT.NOTES:
            self.vf_key.addItem(nt, nt)
        self.vf_scale = QComboBox()
        for k in ("major", "minor", "chromatic"):
            self.vf_scale.addItem(_t("vfx_sc_" + k, k.capitalize()), k)
        g.addWidget(QLabel(_t("vfx_tune", "Auto-tune")), r + 1, 0)
        g.addWidget(self.vf_tune, r + 1, 1, 1, 2)
        g.addWidget(QLabel(_t("vfx_key", "Key")), r + 2, 0)
        h_ = QHBoxLayout()
        h_.addWidget(self.vf_key, 1)
        h_.addWidget(self.vf_scale, 1)
        g.addLayout(h_, r + 2, 1, 1, 2)
        g.setColumnStretch(1, 1)
        v.addLayout(g)
        self.vf_all = QPushButton(_t("vfx_all", "Use on all voice clips"))
        self.vf_all.setToolTip(_t("vfx_all_tip", "Every clip with a voice gets these settings (music is left alone)."))
        self.vf_reset = QPushButton(_t("vfx_reset", "None (original voice)"))
        row = QHBoxLayout()
        row.addWidget(self.vf_all, 1)
        row.addWidget(self.vf_reset)
        v.addLayout(row)
        self.vf_prog = QProgressBar()
        self.vf_prog.setRange(0, 100)
        self.vf_prog.setTextVisible(False)
        self.vf_prog.setFixedHeight(6)
        self.vf_prog.hide()
        v.addWidget(self.vf_prog)
        self.vf_msg = QLabel("")
        self.vf_msg.setObjectName("hint")
        self.vf_msg.setWordWrap(True)
        v.addWidget(self.vf_msg)
        from .paths import tool
        if not VF.has_rubberband(tool("ffmpeg")):
            note = QLabel(_t("vfx_no_rb", "This FFmpeg has no Rubber Band filter: pitch changes use a simpler method "
                                          "and sound a little less smooth."))
            note.setObjectName("hint")
            note.setWordWrap(True)
            v.addWidget(note)
        self.vf_mode.currentIndexChanged.connect(self._vf_mode_changed)
        self.vf_emotion.currentIndexChanged.connect(lambda _i: self._vf_changed())
        self.vf_effect.currentIndexChanged.connect(lambda _i: self._vf_changed())
        for cb in (self.vf_tune, self.vf_key, self.vf_scale):
            cb.currentIndexChanged.connect(lambda _i: self._vf_tune_ui() or self._vf_changed())
        self.vf_all.clicked.connect(self._vf_apply_all)
        self.vf_reset.clicked.connect(self._vf_remove_sel)
        self._vf_box = box
        self._vf_fill(VF.preset("off"))
        return box

    # ------------------------------------------------------------------ controls <-> settings
    def _vf_fill(self, p):
        p = VF.norm(p)
        self._vf_syncing = True
        try:
            self.vf_mode.setCurrentIndex(max(0, self.vf_mode.findData(p["mode"])))
            self.vf_emotion.setCurrentIndex(max(0, self.vf_emotion.findData(p["emotion"])))
            self.vf_effect.setCurrentIndex(max(0, self.vf_effect.findData(p["effect"])))
            self.vf_tune.setCurrentIndex(max(0, self.vf_tune.findData(p["tune"])))
            self.vf_key.setCurrentIndex(max(0, self.vf_key.findData(p["tune_key"])))
            self.vf_scale.setCurrentIndex(max(0, self.vf_scale.findData(p["tune_scale"])))
            self._vf_tune_ui()
            for k, _lab, _lo, _hi, steps, _suf in V_ROWS:
                self.vf_sl[k].setValue(int(round(p[k] * steps)))
            self._vf_labels()
        finally:
            self._vf_syncing = False

    def _vf_read(self):
        p = {"mode": self.vf_mode.currentData(), "emotion": self.vf_emotion.currentData(),
             "effect": self.vf_effect.currentData(), "tune": self.vf_tune.currentData(),
             "tune_key": self.vf_key.currentData(), "tune_scale": self.vf_scale.currentData()}
        for k, _lab, _lo, _hi, steps, _suf in V_ROWS:
            p[k] = self.vf_sl[k].value() / float(steps)
        return VF.norm(p)

    def _vf_tune_ui(self):
        on = self.vf_tune.currentData() != "off"
        self.vf_key.setEnabled(on)
        self.vf_scale.setEnabled(on)

    def _vf_labels(self):
        for k, _lab, _lo, _hi, steps, suf in V_ROWS:
            x = self.vf_sl[k].value() / float(steps)
            self.vf_val[k].setText(("%+d%%" % round(x * 100)) if k == "energy" else ("%+g%s" % (x, suf)))

    def _vf_target(self):
        """The selected clip if the voice changer works on it: ('a'|'v', index, clip) or None."""
        kind, i = self.csel
        c = self._sel_clip()
        if c is None or not (c.get("info") or {}).get("has_audio"):
            return None
        if kind == "a" and c.get("vt"):  # a picture layer's own sound: not here
            return None
        if kind == "v" and c.get("detached"):
            return None
        return kind, i, c

    def _vf_sync(self):
        """Selection changed: show the clip's voice settings."""
        if not hasattr(self, "vf_mode"):
            return
        t = self._vf_target()
        self._vf_box.setEnabled(t is not None)
        if t is None:
            self.vf_msg.setText("" if self._vf_job else _t("vfx_pick", "Select a clip with a voice."))
            return
        if t[2].get("id") in getattr(self, "_vf_pending", set()):
            return  # its new voice is being made: keep the controls as they are
        if not self._vf_job:
            self.vf_msg.setText("")
        self._vf_fill(VF.settings_of(t[2]) if t[0] == "a" else VF.preset("off"))

    def _vf_mode_changed(self, _i):
        if self._vf_syncing:
            return
        cur = self._vf_read()
        p = VF.preset(self.vf_mode.currentData(), cur["emotion"])
        if p["mode"] == "custom":  # keep what the sliders show
            p = dict(cur, mode="custom")
        p.update({k: cur[k] for k in ("tune", "tune_key", "tune_scale")})  # auto-tune stays as picked
        self._vf_fill(p)
        self._vf_changed()

    def _vf_slider(self, k):
        self._vf_labels()
        if self._vf_syncing:
            return
        cur = self._vf_read()
        base = VF.preset(cur["mode"], cur["emotion"])
        if cur["mode"] != "custom" and any(abs(cur[x] - base[x]) > 1e-6 for x, *_r in V_ROWS):
            self._vf_syncing = True
            self.vf_mode.setCurrentIndex(self.vf_mode.findData("custom"))
            self._vf_syncing = False
        self._vf_changed()

    def _vf_changed(self):
        if self._vf_syncing or self._vf_target() is None:
            return
        self._vf_timer.start()  # the clip follows the controls once they stop moving

    # ------------------------------------------------------------------ applying
    def _vf_folder(self):
        from .paths import PROJECTS
        return os.path.join(PROJECTS, self.pid or "_", "audio")

    def _vf_detach_for(self, kind, i):
        """A main-track clip's sound becomes its own piece first (like Clean voice), so the video is untouched."""
        if kind == "v":
            self.detach_audio(i, undo=False)
            return self.aclips[-1]
        return self.aclips[i]

    def _vf_apply_sel(self):
        t = self._vf_target()
        if t is None:
            return
        p = self._vf_read()
        kind, i, c = t
        if VF.is_off(p):
            if kind == "a" and c.get("voice"):
                self._vf_remove_sel()
            return
        if kind == "a" and c.get("voice") and VF.norm(c["voice"]) == p:
            return
        self.push_undo()
        a = self._vf_detach_for(kind, i)
        self._vf_run([(a["id"], p)])

    def _vf_apply_all(self):
        p = self._vf_read()
        if VF.is_off(p):
            return self._vf_remove_all()
        self.push_undo()
        for i in [i for i, c in enumerate(self.clips) if (c.get("info") or {}).get("has_audio")
                  and not c.get("detached") and c.get("vol", 1.0) > 0]:
            self.detach_audio(i, undo=False)
        jobs = [(a["id"], p) for a in self.aclips if (a.get("info") or {}).get("has_audio")
                and not a.get("music") and not a.get("vt")]
        self._vf_run(jobs)

    def _vf_run(self, jobs):
        """Render the changed voices in the background; the newest settings win."""
        if not jobs:
            return
        if self._vf_job:
            self._vf_again = jobs
            return
        from .media import NOWIN
        from .paths import tool
        ff = tool("ffmpeg")
        folder = self._vf_folder()
        work = []
        for aid, p in jobs:
            a = next((x for x in self.aclips if x.get("id") == aid), None)
            if a is not None:
                pl = VF.plan(a, p, folder, ff)
                if pl:
                    work.append((aid, p, pl))
        if not work:
            return
        self._vf_pending = {aid for aid, _p, _pl in work}
        prev = self._vf_preview_plan(work, folder)
        for aid, *_r in work:  # an older preview of these clips no longer matches the settings
            self._vf_prev_drop(aid)
        br = _VBridge()
        br.preview.connect(self._vf_preview_ready)
        br.progress.connect(lambda f: self.vf_prog.setValue(int(f * 100)))
        br.done.connect(self._vf_done)
        br.failed.connect(self._vf_failed)
        self._vf_job = br
        self.vf_prog.setValue(0)
        self.vf_prog.show()
        self.vf_msg.setText(_t("vfx_working", "Changing the voice..."))

        def job():
            from . import media
            out = []
            if prev is not None:  # the part at the playhead first, so it can be heard while the rest is made
                aid, p, src, start, at, ln, pf = prev
                try:
                    if not os.path.exists(pf):
                        VF.render(src, pf, start + at, ln, p, ff, nowin=NOWIN)
                    br.preview.emit(dict(aid=aid, src=pf, at=at, len=ln, base_src=src, base=start, sig=os.path.basename(pf)))
                except Exception:
                    pass  # the whole render below still runs (and says what went wrong)
            for n, (aid, p, (src, start, length, f)) in enumerate(work):
                inf = {}
                if not os.path.exists(f):
                    VF.render(src, f, start, length, p, ff,
                              on_progress=lambda x, n=n: br.progress.emit((n + x) / len(work)), nowin=NOWIN, info=inf)
                out.append((aid, dict(p, tune_found=inf.get("key", "")), src, start, length, f, media.probe(f)))
            return out

        import threading

        def wrap():
            try:
                br.done.emit(job())
            except Exception as e:  # shown in the box, the clip keeps its sound
                br.failed.emit(str(e) or type(e).__name__)
        threading.Thread(target=wrap, daemon=True).start()

    # ------------------------------------------------------------------ hearing it at once
    def _vf_preview_plan(self, work, folder):
        """The part of one long clip to make first: from the playhead (or the clip's start when the playhead is
        not on it), PREVIEW_LEN seconds. None for short clips (their whole render is quick) or a ready file."""
        from . import sequence as Q
        t = getattr(self, "_t", 0.0)
        best = None
        for aid, p, (src, start, length, f) in work:
            if length < PREVIEW_MIN or os.path.exists(f):
                continue
            a = next((x for x in self.aclips if x.get("id") == aid), None)
            if a is None:
                continue
            on = a["start"] <= t < a["start"] + Q.dur(a)
            if best is not None and not on:
                continue
            at = max(0.0, (t - a["start"]) * Q.speed(a)) if on else 0.0
            at = max(0.0, min(at - 0.5, length - PREVIEW_LEN))  # a little before the playhead
            ln = min(PREVIEW_LEN, length - at)
            name = "vprev_%s_%s_%d.wav" % (aid, os.path.basename(f)[:-4].rsplit("_", 1)[-1], int(at * 1000))
            best = (aid, p, src, start, at, ln, os.path.join(folder, name))
            if on:
                break
        return best

    def _vf_preview_ready(self, pv):
        if pv["aid"] not in getattr(self, "_vf_pending", set()):
            return  # that render was replaced or ended meanwhile
        self.__dict__.setdefault("_vf_prev", {})[pv["aid"]] = pv
        if hasattr(self, "_sync_audio_track"):
            self._sync_audio_track(force=True)  # heard now if the playhead is in that part

    def _vf_prev_drop(self, aid):
        pv = self.__dict__.setdefault("_vf_prev", {}).pop(aid, None)
        if pv is not None:
            def rm(f=pv["src"]):
                try:
                    os.remove(f)
                except OSError:
                    pass  # a player still holds it open: it stays in the project's audio folder
            QTimer.singleShot(4000, rm)  # after the players moved on to the whole file

    def _vf_done(self, res):
        self._vf_job = None
        self._vf_pending = set()
        self.vf_prog.hide()
        n, keys = 0, set()
        for aid, p, src, start, length, f, info in res:
            k_ = p.pop("tune_found", "")
            if k_:
                keys.add(k_)
            a = next((x for x in self.aclips if x.get("id") == aid), None)
            if a is None:
                continue
            s2, st2, ln2 = VF.source_of(a)
            if s2 != src or abs(st2 - start) > 1e-3 or abs(ln2 - length) > 1e-3:
                continue  # the clip was trimmed or split meanwhile: the next change renders it again
            VF.apply_rendered(a, p, src, start, f, info)
            n += 1
        for aid, *_r in res:
            self._vf_prev_drop(aid)
        if n:
            self._seq_changed(keep_player=True)
        msg = "✔ " + _t("vfx_done", "Voice changed") + (" (%d)" % n if n > 1 else "")
        if keys:
            msg += "  ·  " + _t("vfx_key", "Key") + ": " + ", ".join(sorted(keys))
        self.vf_msg.setText(msg)
        again, self._vf_again = self._vf_again, False
        if again:
            self._vf_run(again)

    def _vf_failed(self, msg):
        for aid in list(getattr(self, "_vf_pending", set())):
            self._vf_prev_drop(aid)
        self._vf_job = None
        self._vf_pending = set()
        self.vf_prog.hide()
        self.vf_msg.setText("✖ " + msg[:200])
        again, self._vf_again = self._vf_again, False
        if again:
            self._vf_run(again)

    def _vf_remove_sel(self):
        t = self._vf_target()
        self._vf_timer.stop()
        if t is not None and t[0] == "a" and t[2].get("voice"):
            self.push_undo()
            VF.remove(t[2])
            self._seq_changed(keep_player=True)
            self.vf_msg.setText("✔ " + _t("vfx_removed", "Original voice back"))
        self._vf_fill(VF.preset("off"))

    def _vf_remove_all(self):
        clips = [a for a in self.aclips if a.get("voice")]
        if not clips:
            return
        self.push_undo()
        for a in clips:
            VF.remove(a)
        self._seq_changed(keep_player=True)
        self._vf_fill(VF.preset("off"))
        self.vf_msg.setText("✔ " + _t("vfx_removed", "Original voice back"))
