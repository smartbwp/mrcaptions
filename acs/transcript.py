"""Transcript-based editing: the captions' words as text, synced with the playhead. Select words (or pause marks)
and delete them: those moments are cut out of the timeline. Also the filler-word / pause removal tool."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QCheckBox, QDialog, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton, QTextEdit,
                               QTextBrowser, QVBoxLayout, QWidget)

from . import audiotools as A
from .i18n import tr

PAUSE = 0.6  # a gap this long between words shows as a pause mark


def tokens(caps, pause=PAUSE):
    """Words and pauses in time order: [{"kind": "w"/"p", "t": text, "s", "e"}]."""
    ws = sorted((w for c in caps for w in c.get("words", [])), key=lambda w: w["s"])
    out, last = [], None
    for w in ws:
        if last is not None and w["s"] - last >= pause:
            out.append({"kind": "p", "t": "[\u2026 %.1fs]" % (w["s"] - last), "s": last, "e": w["s"]})
        out.append({"kind": "w", "t": w["t"].strip(), "s": w["s"], "e": w["e"]})
        last = w["e"]
    return out


def ranges_of(toks, picked):
    """Picked token indexes -> timeline ranges to cut; neighbours picked together become one cut (with the gap)."""
    out = []
    for i in sorted(picked):
        s, e = toks[i]["s"], toks[i]["e"]
        if out and i - 1 in picked:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return [(a, b) for a, b in out if b - a > 0.02]


def drop_words(caps, ranges):
    """Captions without the words whose middle falls in a cut range; a caption that a cut goes through is split
    there (each part then moves with its own picture). Empty captions go."""
    def cut_between(a, b):
        return any(a <= s and e <= b + 1e-6 for s, e in ranges)

    out = []
    for c in caps:
        ws = [w for w in c.get("words", []) if not any(a <= (w["s"] + w["e"]) / 2 < b for a, b in ranges)]
        runs = []
        for w in ws:
            if runs and not cut_between(runs[-1][-1]["e"], w["s"]):
                runs[-1].append(w)
            else:
                runs.append([w])
        for r in runs:
            out.append(dict(c, words=r, s=max(c["s"], r[0]["s"]) if len(runs) == 1 else r[0]["s"],
                            e=min(c["e"], r[-1]["e"]) if len(runs) == 1 else r[-1]["e"]))
    return out


class TranscriptPanel(QDialog):
    """Non-modal: follows the window's captions and playhead."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("\U0001F4DD  " + tr("transcript"))
        self.setModal(False)
        self.resize(520, 520)
        v = QVBoxLayout(self)
        self.hint = QLabel(tr("transcript_tip"))
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.setReadOnly(True)
        self.text.setStyleSheet("QTextBrowser{font-size:15px;line-height:150%;}")
        self.text.cursorPositionChanged.connect(self._clicked)
        self.text.keyPressEvent = self._key
        v.addWidget(self.text, 1)
        row = QHBoxLayout()
        self.gen = QPushButton("\u2728 " + tr("transcript_make"))
        self.gen.clicked.connect(self._generate)
        self.cut = QPushButton("\u2702 " + tr("transcript_cut"))
        self.cut.setObjectName("accent")
        self.cut.clicked.connect(self.delete_selection)
        self.pauses = QPushButton("\u23f8 " + tr("transcript_pauses"))
        self.pauses.clicked.connect(self.delete_pauses)
        self.fill = QPushButton("\U0001F5E3 " + tr("remove_fillers"))
        self.fill.clicked.connect(self.delete_fillers)
        for b in (self.gen, self.pauses, self.fill):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.cut)
        v.addLayout(row)
        self.toks, self.spans = [], []
        self._quiet = False
        self.refresh()

    # ---------------------------------------------------------------- text
    def refresh(self):
        self.toks = tokens(self.win.caps)
        self._quiet = True
        try:
            self.text.clear()
            cur = self.text.textCursor()
            fw, fp = QTextCharFormat(), QTextCharFormat()
            fw.setForeground(QColor("#e6e6e6"))
            fp.setForeground(QColor("#6f8f9a"))
            self.spans = []
            for t in self.toks:
                a = cur.position()
                cur.insertText(t["t"] or "\u00b7", fp if t["kind"] == "p" else fw)
                self.spans.append((a, cur.position()))
                cur.insertText(" ", fw)
            self.text.moveCursor(QTextCursor.Start)
        finally:
            self._quiet = False
        has = bool(self.toks)
        self.gen.setVisible(not has)
        for b in (self.cut, self.pauses, self.fill):
            b.setEnabled(has)
        self.follow(self.win.cur_t())

    def picked(self):
        cur = self.text.textCursor()
        a, b = cur.selectionStart(), cur.selectionEnd()
        if a == b:
            return set()
        return {i for i, (s, e) in enumerate(self.spans) if s < b and a < e}

    def follow(self, t):
        """The word being spoken now is highlighted."""
        i = next((k for k, x in enumerate(self.toks) if x["kind"] == "w" and x["s"] <= t < x["e"] + 0.05), -1)
        sels = []
        if i >= 0:
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(QColor(0, 229, 255, 70))
            c = QTextCursor(self.text.document())
            c.setPosition(self.spans[i][0])
            c.setPosition(self.spans[i][1], QTextCursor.KeepAnchor)
            sel.cursor = c
            sels.append(sel)
        self.text.setExtraSelections(sels)

    def _clicked(self):
        if self._quiet or self.text.textCursor().hasSelection():
            return
        p = self.text.textCursor().position()
        for i, (a, b) in enumerate(self.spans):
            if a <= p <= b:
                self.win.seek(self.toks[i]["s"])
                return

    def _key(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selection()
            return
        QTextBrowser.keyPressEvent(self.text, e)

    # ---------------------------------------------------------------- cuts
    def delete_selection(self):
        rs = ranges_of(self.toks, self.picked())
        if rs:
            self.win.cut_ranges_words(rs, "transcript_done")

    def delete_pauses(self):
        idx = {i for i, t in enumerate(self.toks) if t["kind"] == "p"}
        rs = [(a + 0.12, b - 0.12) for a, b in ranges_of(self.toks, idx) if b - a > 0.3]
        if rs:
            self.win.cut_ranges_words(rs, "silence_done")

    def delete_fillers(self):
        rs = A.find_fillers(self.win.caps)
        if rs:
            self.win.cut_ranges_words(rs, "fillers_done")
        else:
            self.win.status.setText(tr("nothing_found"))

    def _generate(self):
        self.win._tab("captions") if hasattr(self.win, "_tab") else None
        self.win.generate()


class FillerDialog(QDialog):
    """Remove filler words (from the transcript) and pauses (from the waveform) in one go."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("\U0001F5E3  " + tr("filler_tool"))
        v = QVBoxLayout(self)
        n = len(A.find_fillers(win.caps))
        self.cb_f = QCheckBox(tr("filler_words") + ("  (%d)" % n if win.caps else "  - " + tr("fillers_need_caps")))
        self.cb_f.setChecked(n > 0)
        self.cb_f.setEnabled(n > 0)
        v.addWidget(self.cb_f)
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        self.cb_p = QCheckBox(tr("filler_pauses"))
        self.cb_p.setChecked(True)
        self.min_p = QDoubleSpinBox()
        self.min_p.setRange(0.2, 5.0)
        self.min_p.setSingleStep(0.1)
        self.min_p.setValue(float(win.settings.get("sil_len", 0.6)))
        self.min_p.setSuffix(" s")
        self.db = QDoubleSpinBox()
        self.db.setRange(-70, -15)
        self.db.setValue(float(win.settings.get("sil_db", -35)))
        self.db.setSuffix(" dB")
        h.addWidget(self.cb_p)
        h.addWidget(self.min_p)
        h.addWidget(QLabel(tr("silence_level")))
        h.addWidget(self.db)
        v.addWidget(row)
        hint = QLabel(tr("filler_tip"))
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        row = QHBoxLayout()
        ok = QPushButton("\u2702 " + tr("filler_go"))
        ok.setObjectName("accent")
        ok.clicked.connect(self.accept)
        cancel = QPushButton(tr("cancel"))
        cancel.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(ok)
        v.addLayout(row)
