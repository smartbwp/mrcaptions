"""The AI Brain in the editor: suggestions panel (top of the AI tab), sound / image finder, settings dialog,
top-bar status chip, and the hooks that let the brain learn from what the user does.

Everything the brain suggests is applied only when the user presses the card's button, through the editor's own
undo. Pressing Skip, or undoing right after, teaches the brain; so do repeated clip edits and caption corrections.
"""
import copy
import dataclasses
import os
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QStackedWidget, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QPushButton, QRadioButton, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

from .brain import analyzers as AN, chat as CH, finder as FD, habits as H, marks as MK, net, selffix, shared
from .brain import youtube_auth as YA
from .brain.store import BrainStore

GREEN, AMBER, TEXT, SUB, CARD, LINE = "#3EA76A", "#F0B43C", "#F0F2F5", "#969CA4", "#232427", "#34363A"
CSS = """
#brainPanel { background: transparent; }
#brainCard { background: %(card)s; border: 1px solid %(line)s; border-radius: 8px; }
#brainCard[warn="true"] { border-color: #7A5A1E; }
#brainTitle { color: %(text)s; font-size: 12.5px; font-weight: 600; }
#brainSub { color: %(sub)s; font-size: 11px; }
QPushButton#brainGo { background: %(green)s; color: #08200F; border: none; border-radius: 6px; font-weight: 700;
                      padding: 4px 10px; min-height: 24px; }
QPushButton#brainGo:hover { background: #4FBF7F; }
QPushButton#brainFlat { background: transparent; color: %(sub)s; border: none; font-weight: 600; padding: 4px 6px; }
QPushButton#brainFlat:hover { color: %(text)s; }
QPushButton#brainLink { background: transparent; color: %(green)s; border: none; font-weight: 600; padding: 2px 4px; }
QPushButton#brainSeg { background: %(card)s; color: %(sub)s; border: 1px solid %(line)s; border-radius: 6px;
                       font-weight: 600; padding: 4px 6px; }
QPushButton#brainSeg:checked { background: #173323; color: %(green)s; border-color: %(green)s; }
QPushButton#brainSeg:hover { color: %(text)s; }
""" % {"card": CARD, "line": LINE, "text": TEXT, "sub": SUB, "green": GREEN}


class _Sig(QObject):
    found = Signal(object)
    finder = Signal(object)
    msg = Signal(str)
    chip = Signal(str, str)


_STORE = None


def store():
    """One BrainStore for the whole app (also used by the chat and the export doctor)."""
    global _STORE
    if _STORE is None:
        _STORE = BrainStore()
    return _STORE


def start_shared_update(settings):
    """Fetch the all-users brain file in the background (a few KB; skipped in PC-only mode)."""
    if net.mode(settings) == "pc_only":
        data = shared.load()
        shared.install(store(), data)
        return

    def work():
        data = shared.update()
        shared.install(store(), data)
    threading.Thread(target=work, daemon=True).start()


class _Bus(QObject):
    """Results of background work, delivered on the window's thread."""
    done = Signal(object)


def start_resume_check(win):
    """On start: apply the "continue an export" setting, and say once if an export stopped half-way (power cut)."""
    from . import export_resume as ER
    s = getattr(win, "settings", {}) or {}
    ER.ENABLED = bool(s.get("brain_resume_export", True))
    if not ER.ENABLED:
        return
    bus = _Bus(win)

    def show(line):
        if not line:
            return
        try:
            from .notify import notify
            notify(win, "Your export can continue", line, kind="info", key="export_resume", tray=False)
        except Exception:
            pass
        st = getattr(win, "status", None)
        if st is not None and hasattr(st, "setText"):
            st.setText(line)
    bus.done.connect(show)

    def work():
        try:
            line = ER.notice()
        except Exception:
            line = ""
        bus.done.emit(line)
    threading.Thread(target=work, daemon=True).start()
    win._resume_bus = bus   # keep it alive until the answer comes


def start_youtube_learn(win, force=False, on_done=None):
    """Learn from the user's own channel in the background (signed in and switched on; once a day)."""
    s = getattr(win, "settings", {}) or {}
    if not (s.get("brain_youtube") and YA.available(s) and YA.signed_in()) or net.mode(s) == "pc_only":
        return False
    bus = _Bus(win)

    def done(res):
        try:
            from .ui import save_settings
            save_settings(s)
        except Exception:
            pass
        if on_done is not None:
            on_done(res)
    bus.done.connect(done)

    def work():
        if not net.can_use_internet(s):
            return   # no internet now: next start tries again
        try:
            res = YA.learn(store(), s, force=force)
        except YA.SignInError as e:
            res = str(e)
        except Exception as e:
            res = "Could not read your channel: %s" % str(e)[:120]
        bus.done.emit(res)
    threading.Thread(target=work, daemon=True).start()
    win._yt_bus = bus
    return True


def project_of(win):
    return {"clips": copy.deepcopy(getattr(win, "clips", []) or []),
            "audio": copy.deepcopy(getattr(win, "aclips", []) or []),
            "caps": copy.deepcopy(getattr(win, "caps", []) or [])}


def decide(s, outcome, settings):
    store().record(s.kind, outcome)
    shared.report(s.kind, outcome, settings)


class SuggestionCard(QFrame):
    """One suggestion. A card for many of the same kind (lines said twice, long shots) has a "Show list" button
    that opens each one: its time jumps the playhead there, and each can be cut or kept on its own."""

    def __init__(self, s, on_go, on_skip, on_alt=None, parent=None, on_item=None):
        super().__init__(parent)
        self.s = s
        self.setObjectName("brainCard")
        self.setProperty("warn", "true" if s.level == "warn" else "false")
        # words on top, buttons under them: the card fits a narrow panel without cutting a button off
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 8, 8)
        outer.setSpacing(6)
        h = QHBoxLayout()
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        txt = QVBoxLayout()
        txt.setSpacing(2)
        t = QLabel(s.title)
        t.setObjectName("brainTitle")
        t.setWordWrap(True)
        d = QLabel(s.detail)
        d.setObjectName("brainSub")
        d.setWordWrap(True)
        txt.addWidget(t)
        if s.detail:
            txt.addWidget(d)
        outer.addLayout(txt)
        outer.addLayout(h)
        h.addStretch(1)
        go = QPushButton(s.action)
        go.setObjectName("brainGo")
        go.clicked.connect(lambda: on_go(s))
        h.addWidget(go, 0, Qt.AlignVCenter)
        if on_alt is not None:
            alt = QPushButton("Only clips with talking")
            alt.setObjectName("brainFlat")
            alt.clicked.connect(lambda: on_alt(s))
            h.addWidget(alt, 0, Qt.AlignVCenter)
        sk = QPushButton(getattr(s, "skip", "") or "Skip")
        sk.setObjectName("brainFlat")
        sk.clicked.connect(lambda: on_skip(s))
        h.addWidget(sk, 0, Qt.AlignVCenter)
        items = s.data.get("items") or []
        if items and on_item is not None:
            self.list_w = QWidget()
            lv = QVBoxLayout(self.list_w)
            lv.setContentsMargins(8, 0, 0, 0)
            lv.setSpacing(2)
            for it in items:
                row = QWidget()
                rh = QHBoxLayout(row)
                rh.setContentsMargins(0, 0, 0, 0)
                rh.setSpacing(6)
                at = QPushButton(it.get("label") or AN._fmt(it["s"]))
                at.setObjectName("brainLink")
                at.setToolTip("Go to this place in the video")
                at.clicked.connect(lambda _c=False, i=it: on_item(s, i, "seek", None))
                rh.addWidget(at)
                rh.addStretch(1)
                if it.get("cut"):
                    cut = QPushButton("Cut")
                    cut.setObjectName("brainGo")
                    cut.clicked.connect(lambda _c=False, i=it, r=row: on_item(s, i, "cut", r))
                    rh.addWidget(cut)
                    keep = QPushButton("Keep")
                    keep.setObjectName("brainFlat")
                    keep.clicked.connect(lambda _c=False, i=it, r=row: on_item(s, i, "keep", r))
                    rh.addWidget(keep)
                lv.addWidget(row)
            self.list_w.hide()
            outer.addWidget(self.list_w)
            tg = QPushButton("Show list (%d)" % len(items))
            tg.setObjectName("brainLink")

            def toggle():
                vis = not self.list_w.isVisible()
                self.list_w.setVisible(vis)
                tg.setText(("Hide list (%d)" if vis else "Show list (%d)") % len(items))
            tg.clicked.connect(toggle)
            outer.insertWidget(1, tg, 0, Qt.AlignLeft)  # own line under the words, so the buttons still fit


class BrainPanel(QWidget):
    """Top of the AI tab: what the brain noticed in this project, and the sound / image finder."""

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.brain = AN.default_brain(store())
        self.sig = _Sig()
        self.sig.found.connect(self._show)
        self.sig.finder.connect(self._show_found)
        self.sig.msg.connect(lambda m: self.status.setText(m))
        self.sig.chip.connect(self._set_chip)
        self._busy = False
        self._applying = False
        self._undo_mark = None     # (suggestion, undo depth right after applying it)
        self._seen = {}            # clip id -> watched fields, to notice repeated edits
        self._gone = set()         # (suggestion id, list place) already cut or kept from a card's list
        self._marks_hooked = False
        self.setObjectName("brainPanel")
        self.setStyleSheet(CSS)
        # One simple, full layout: a title row, three big buttons (Suggestions / Find / Chat) and one page at a
        # time that gets all the height, so a search or a chat answer never pushes another part out of sight.
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        top = QHBoxLayout()
        title = QLabel("AI Brain")
        title.setStyleSheet("color:%s;font-size:15px;font-weight:700;" % TEXT)
        self.chip = QLabel("")
        self.scan_btn = QPushButton("Check my video")
        self.scan_btn.setObjectName("brainGo")
        self.scan_btn.setToolTip("Look for quiet parts, lines said twice and music that YouTube may block. "
                                 "Takes a few seconds.")
        self.scan_btn.clicked.connect(lambda: self.refresh(deep=True))
        top.addWidget(title)
        top.addStretch(1)
        self.skip_all_btn = QPushButton("Skip all")
        self.skip_all_btn.setObjectName("brainFlat")
        self.skip_all_btn.setToolTip("Hide all these suggestions. The Brain learns that you didn't want them.")
        self.skip_all_btn.clicked.connect(self.skip_all)
        self.skip_all_btn.hide()
        top.addWidget(self.chip)
        v.addLayout(top)

        seg = QHBoxLayout()
        seg.setSpacing(4)
        self.seg_btns = []
        for i, name in enumerate(("Suggestions", "Find", "Chat")):
            b = QPushButton(name)
            b.setObjectName("brainSeg")
            b.setCheckable(True)
            b.setMinimumHeight(30)
            b.clicked.connect(lambda _c=False, k=i: self.show_page(k))
            seg.addWidget(b, 1)
            self.seg_btns.append(b)
        v.addLayout(seg)
        self.pages = QStackedWidget()
        v.addWidget(self.pages, 1)

        # ---- page 0: suggestions
        sp = QWidget()
        sv = QVBoxLayout(sp)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(6)
        hint = QLabel("The Brain looks at your video and suggests fixes. Nothing changes until you press a button.")
        hint.setObjectName("brainSub")
        hint.setWordWrap(True)
        sv.addWidget(hint)
        row2 = QHBoxLayout()  # own row, so a narrow panel never cuts these buttons off
        row2.addWidget(self.scan_btn)
        row2.addStretch(1)
        row2.addWidget(self.skip_all_btn)
        sv.addLayout(row2)
        self.cards_w = QWidget()
        self.cards = QVBoxLayout(self.cards_w)
        self.cards.setContentsMargins(0, 0, 0, 0)
        self.cards.setSpacing(6)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setWidget(self.cards_w)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # cards fit the width; they never scroll sideways
        sa.setMinimumHeight(80)
        self.cards_area = sa
        sv.addWidget(sa, 1)
        self.pages.addWidget(sp)

        # ---- page 1: finder (the results get all the room under the search box)
        fp = QWidget()
        fv = QVBoxLayout(fp)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.setSpacing(6)
        fh = QHBoxLayout()
        self.f_q = QLineEdit()
        self.f_q.setPlaceholderText("Find a sound, picture or video in any language: darwaza khatakna, barish...")
        self.f_q.returnPressed.connect(self.find)
        self.f_kind = QComboBox()
        for lbl, k in (("Sound", "sound"), ("Picture", "image"), ("Video", "video")):
            self.f_kind.addItem(lbl, k)
        fb = QPushButton("Find")
        fb.setObjectName("brainGo")
        fb.clicked.connect(self.find)
        self.f_kind.setMinimumContentsLength(5)
        self.f_kind.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        fh.addWidget(self.f_q, 1)
        fh.addWidget(self.f_kind)
        fh.addWidget(fb)
        fv.addLayout(fh)
        self.f_list = QListWidget()
        self.f_list.setWordWrap(True)  # long lines ("Nothing found ...") wrap instead of being cut
        self.f_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.f_list.setResizeMode(QListWidget.Adjust)  # rows follow the list's width (Add button stays in view)
        self.f_list.addItem("Type what you need, in any language, and press Find.")
        fv.addWidget(self.f_list, 1)
        self.pages.addWidget(fp)

        # ---- page 2: chat (the AI tab puts its chat box, answer area and Send here)
        cp = QWidget()
        self.chat_layout = QVBoxLayout(cp)
        self.chat_layout.setContentsMargins(0, 0, 0, 0)
        self.chat_layout.setSpacing(6)
        self.pages.addWidget(cp)

        bot = QHBoxLayout()
        self.status = QLabel("")
        self.status.setObjectName("brainSub")
        self.status.setWordWrap(True)
        st_btn = QPushButton("Brain settings")
        st_btn.setObjectName("brainLink")
        st_btn.clicked.connect(self.open_settings)
        bot.addWidget(self.status, 1)
        bot.addWidget(st_btn)
        v.addLayout(bot)
        self.show_page(0)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self.refresh(deep=False))
        self.update_chip()
        self._learned_line()

    def show_page(self, k):
        """0 = Suggestions, 1 = Find, 2 = Chat."""
        self.pages.setCurrentIndex(k)
        for i, b in enumerate(self.seg_btns):
            b.setChecked(i == k)

    def _seg_counts(self, n_sug=None, n_found=None):
        if n_sug is not None:
            self.seg_btns[0].setText("Suggestions (%d)" % n_sug if n_sug else "Suggestions")
        if n_found is not None:
            self.seg_btns[1].setText("Find (%d)" % n_found if n_found else "Find")

    # ------------------------------------------------------------------ status
    @property
    def settings(self):
        return getattr(self.win, "settings", {}) or {}

    def update_chip(self):
        settings = dict(self.settings)

        def work():
            self.sig.chip.emit(*net.status(settings))
        threading.Thread(target=work, daemon=True).start()

    def _set_chip(self, state, text):
        col = {"online": GREEN, "offline": AMBER, "pc_only": SUB}[state]
        self.chip.setText("\u25cf " + text.replace("Brain: ", "").capitalize())
        self.chip.setToolTip({"online": "The Brain can search the internet for pictures, clips and sounds.",
                              "offline": "No internet right now. The Brain still works on this PC.",
                              "pc_only": "You set the Brain to never use the internet (Brain settings)."}[state])
        self.chip.setStyleSheet("color:%s;font-size:11px;font-weight:600;padding:2px 8px;border:1px solid %s;"
                                "border-radius:6px;" % (col, col))
        btn = getattr(self.win, "brain_btn", None)
        if btn is not None:
            btn.setText("\u25cf " + text)
            btn.setStyleSheet("QPushButton{background:#151F1C;color:%s;border:1px solid %s;border-radius:6px;"
                              "padding:3px 10px;font-size:11px;font-weight:600;}" % (col, col))

    def _learned_line(self):
        s = store().summary()
        line = ("The Brain has learned from %d of your choices" % s["choices"]) if s["choices"] else \
            "The Brain learns from what you keep and skip"
        if s["words"]:
            line += " and %d word%s you fixed in captions" % (s["words"], "" if s["words"] == 1 else "s")
        self.status.setText(line + ".")

    # ------------------------------------------------------------------ suggestions
    def schedule(self, ms=1500):
        """Look again a little after the project changed (cheap checks only)."""
        self._timer.start(ms)

    def refresh(self, deep=False):
        if self._busy:
            return
        self._busy = True
        self.scan_btn.setEnabled(False)
        if deep:
            self.status.setText("Checking your video...")
        proj = project_of(self.win)
        settings = dict(self.settings)

        def work():
            try:
                out = self.brain.analyze(proj, settings, online=net.can_use_internet(settings), deep=deep)
            except Exception:
                out = []
            self.sig.found.emit(out)
        threading.Thread(target=work, daemon=True).start()

    def _show(self, out):
        self._busy = False
        self.scan_btn.setEnabled(True)
        while self.cards.count():
            it = self.cards.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for s in out[:12]:
            alt = self._go_talking if (s.kind == "habit" and s.data.get("talking_ids")) else None
            self.cards.addWidget(SuggestionCard(s, self._go, self._skip, alt, on_item=self._item))
        if not out:
            none = QLabel("Nothing to fix right now. Press Check my video for a full check.")
            none.setObjectName("brainSub")
            none.setWordWrap(True)
            self.cards.addWidget(none)
        self.cards.addStretch(1)
        self.skip_all_btn.setVisible(len(out) > 1)
        self._seg_counts(n_sug=len(out[:12]))
        self._learned_line()
        self._gone = set()
        self.sync_marks()

    # ------------------------------------------------------------------ coloured marks on the timeline
    def sync_marks(self):
        """Show the cards' places on the timeline (Brain settings can turn this off)."""
        tl = getattr(self.win, "tl", None)
        if tl is None or not hasattr(tl, "set_brain_marks"):
            return
        if not self._marks_hooked:
            tl.brain_mark_clicked.connect(self._mark_clicked)
            self._marks_hooked = True
        if not self.settings.get("brain_marks", True):
            tl.set_brain_marks([])
            return
        ms = MK.marks_for([c.s for c in self._live_cards()], getattr(tl, "duration", None))
        tl.set_brain_marks([m for m in ms if (m["id"], m["item"]) not in self._gone])

    def _mark_clicked(self, sid, item, act):
        card = next((c for c in self._live_cards() if c.s.id == sid), None)
        if card is None:
            return
        s = card.s
        items = s.data.get("items") or []
        ranges = s.data.get("ranges") or []
        place = None
        if item >= 0 and item < len(items):
            place = items[item]
        elif item >= 0 and item < len(ranges):
            place = {"s": ranges[item][0], "e": ranges[item][1]}
        if act == "cut":
            if place is not None:
                self._gone.add((sid, item))
                self._item(s, place, "cut", None)
            else:
                self._go(s)
            self.sync_marks()
            return
        t = place["s"] if place is not None else (s.at if s.at is not None else (s.span or (0,))[0])
        if hasattr(self.win, "seek"):
            self.win.seek(float(t))
        self.show_page(0)
        try:
            self.cards_area.ensureWidgetVisible(card)
        except Exception:
            pass

    def _card_list(self):
        return [self.cards.itemAt(i).widget() for i in range(self.cards.count())
                if isinstance(self.cards.itemAt(i).widget(), SuggestionCard) and not self.cards.itemAt(i).widget().isHidden()]

    def _live_cards(self):
        """The cards in the list that weren't used or skipped (also right after _show, before Qt shows them)."""
        return [self.cards.itemAt(i).widget() for i in range(self.cards.count())
                if isinstance(self.cards.itemAt(i).widget(), SuggestionCard)
                and not self.cards.itemAt(i).widget().property("brainGone")]

    def skip_all(self):
        for c in self._card_list():
            self._skip(c.s)
        self.skip_all_btn.hide()

    def _item(self, s, it, what, row):
        """One entry of a grouped card: jump there, cut just that one, or keep it."""
        w = self.win
        if what == "seek":
            if hasattr(w, "seek"):
                w.seek(float(it["s"]))
            return
        if row is not None:
            row.hide()
        try:
            self._gone.add((s.id, (s.data.get("items") or []).index(it)))
        except ValueError:
            pass
        self.sync_marks()
        if what == "keep":
            decide(s, "skipped", self.settings)
            self._learned_line()
            return
        one = dataclasses.replace(s, id="", data={"ranges": [(it["s"], it["e"])]})
        self._go(one)
        self.schedule(400)  # the other times moved after the cut: look again

    def _remove_card(self, s):
        for i in range(self.cards.count()):
            w = self.cards.itemAt(i).widget()
            if isinstance(w, SuggestionCard) and w.s.id == s.id:
                w.setProperty("brainGone", True)
                w.hide()
                w.deleteLater()
        self._seg_counts(n_sug=len(self._card_list()))
        self.sync_marks()

    def _skip(self, s):
        decide(s, "skipped", self.settings)
        self._remove_card(s)
        self._learned_line()

    def _go_talking(self, s):
        s2 = copy.copy(s)
        s2.data = dict(s.data, clip_ids=s.data.get("talking_ids") or [])
        self._go(s2)

    def _go(self, s):
        """Apply one suggestion through the editor's own undo."""
        w = self.win
        depth = len(getattr(w, "undo_stack", []))
        self._applying = True
        try:
            done = self._apply(s)
        except Exception as e:
            done = False
            QMessageBox.warning(self, "AI Brain", "That did not work: %s" % str(e)[:200])
        finally:
            self._applying = False
        if done:
            decide(s, "kept", self.settings)
            if len(getattr(w, "undo_stack", [])) > depth:
                self._undo_mark = (s, len(w.undo_stack))
            self._remove_card(s)
            self._remember_clips()
            self._learned_line()

    def _apply(self, s):
        w, d = self.win, s.data
        if s.kind in ("silence", "retake"):
            w.cut_ranges_words(d["ranges"], "silence_done")
            return True
        if s.kind in ("caption_fix", "caption_split", "roman_urdu"):
            w.push_undo()
            w.caps = copy.deepcopy(d["caps"])
            w.caps_changed()
            return True
        if s.kind == "habit":
            w.push_undo()
            w.clips = H.apply(w.clips, d["fields"], d["clip_ids"])
            w._seq_changed(keep_player=True)
            return True
        if s.kind == "audio_mix":
            w.push_undo()
            for a in w.aclips:
                if a.get("id") == d.get("aclip_id"):
                    a["music"] = True
                    a["vol"] = min(float(a.get("vol", 1.0)), 0.35)
            w._seq_changed(keep_player=True)
            return True
        if s.kind == "broll":
            w.run_auto_broll()  # topic-aware auto B-roll (the brain reads the whole video first)
            return True
        if s.kind == "copyright":
            self.f_kind.setCurrentIndex(0)
            self.f_q.setText("background music")
            self.find()
            return True
        if s.at is not None and hasattr(w, "seek"):
            w.seek(float(s.at))
            if s.kind == "hook" and hasattr(w, "status"):
                a, b = d.get("range", (s.at, s.at))
                w.status.setText("Best part for a Short: %s to %s. Cut the video to this part, then export it in "
                                 "9:16 (phone size)." % (
                    AN._fmt(a), AN._fmt(b)))
            return True
        return False

    # ------------------------------------------------------------------ learning hooks (called by the editor)
    def on_undo(self):
        """The user pressed Undo: if it undid the brain's last change, that is a strong "no"."""
        m = self._undo_mark
        if m and len(getattr(self.win, "undo_stack", [])) == m[1] - 1:
            decide(m[0], "undone", self.settings)
        self._undo_mark = None

    def _remember_clips(self):
        self._seen = {c.get("id"): {f: copy.deepcopy(c.get(f)) for f in H.WATCHED}
                      for c in getattr(self.win, "clips", []) or []}

    def clips_changed(self):
        """After any change of the clips: note repeated edits (not the brain's own), then look again."""
        if not self._applying:
            for c in getattr(self.win, "clips", []) or []:
                old = self._seen.get(c.get("id"))
                if old is not None:
                    H.observe(store(), old, c)
        self._remember_clips()
        self.schedule()

    def caption_edited(self, old_text, new_text):
        """The user corrected a caption: learn each word they replaced (same number of words, few changes)."""
        a, b = (old_text or "").split(), (new_text or "").split()
        if len(a) != len(b) or not a:
            return
        pairs = [(x, y) for x, y in zip(a, b) if x != y]
        if 0 < len(pairs) <= 3:
            for x, y in pairs:
                if x.lower() != y.lower() or x != y:
                    store().learn_word(x.strip(".,!?\u06d4\u060c"), y.strip(".,!?\u06d4\u060c"))

    # ------------------------------------------------------------------ chat
    def chat_ask(self, text):
        """Handle a chat message on the PC when it's a simple ask. Returns the brain's answer line, or None."""
        a = CH.local_answer(text, project_of(self.win))
        if not a:
            return None
        it = a["intent"]
        if it in ("find_sound", "find_image"):
            self.f_kind.setCurrentIndex(0 if it == "find_sound" else 1)
            self.f_q.setText(a.get("query") or a.get("english") or "")
            self.find()
        elif it == "broll":
            self.win.run_auto_broll()
        else:
            only = {"silence": ["silences"], "hook": ["hook"], "roman_urdu": ["captions"],
                    "retakes": ["retakes"], "retention": ["retention"]}.get(it)
            self._run_only(only, deep=(it == "silence"))
        return a["say"]

    def _run_only(self, only, deep=False):
        proj = project_of(self.win)
        settings = dict(self.settings)

        def work():
            out = self.brain.analyze(proj, settings, deep=deep, only=only)
            if only == ["captions"] and not any(s.kind == "roman_urdu" for s in out):
                from . import captools as CT
                from .brain.suggest import Suggestion
                out.insert(0, Suggestion("roman_urdu", "Show captions in Roman Urdu?", "", action="Use Roman Urdu",
                                         skip="Keep as is",
                                         data={"caps": CT.romanize_caps(proj["caps"])}))
            self.sig.found.emit(out)
        self._busy = True
        threading.Thread(target=work, daemon=True).start()

    def context_note(self):
        return CH.context_note(store(), project_of(self.win))

    # ------------------------------------------------------------------ finder
    def find(self):
        q = self.f_q.text().strip()
        if not q:
            return
        kind = self.f_kind.currentData()
        w = self.win
        folders = []
        try:
            folders.append(w._broll_root())
        except Exception:
            pass
        try:
            from . import sfx
            folders.append(sfx.SOUNDS)
        except Exception:
            pass
        keys = {}
        for k in ("freesound", "pixabay", "pexels"):
            try:
                keys[k] = (self.settings.get("stock_keys") or {}).get(k) or (w._stock_key(k) if k != "freesound" else "")
            except Exception:
                keys[k] = ""
        settings = dict(self.settings)
        self.f_list.clear()
        self.f_list.addItem("Searching...")
        self._seg_counts(n_found=0)

        def work():
            res, looked, errs = FD.search(q, kind, folders, keys, online=net.can_use_internet(settings))
            self.sig.finder.emit((q, kind, res, looked, errs))
        threading.Thread(target=work, daemon=True).start()

    def _show_found(self, payload):
        q, kind, res, looked, errs = payload
        self.f_list.clear()
        self._seg_counts(n_found=len(res))
        if not res:
            self.f_list.addItem("Nothing found (looked in %s). Try other words: %s" % (", ".join(looked),
                                                                                  ", ".join(FD.other_words(q))))
            return
        for r in res[:30]:
            # two lines: the name and where it is from, then its licence and the Add button (fits a narrow panel)
            row = QWidget()
            rv = QVBoxLayout(row)
            rv.setContentsMargins(6, 3, 6, 3)
            rv.setSpacing(2)
            src = {"mine": "My PC", "builtin": "Built-in", "openverse_audio": "Openverse",
                   "commons_audio": "Wikimedia"}.get(r.get("source", ""), (r.get("source") or "").capitalize())
            name = QLabel("%s  \u00b7  %s" % (r.get("name") or r.get("title") or "result", src))
            name.setStyleSheet("color:%s;font-size:11.5px;" % TEXT)
            name.setWordWrap(True)
            lic = QLabel(r.get("licence", ""))
            lic.setWordWrap(True)
            lic.setStyleSheet("color:%s;font-size:10.5px;" % (
                AMBER if (("credit the maker" in r.get("licence", "").lower()) or r.get("licence", "") == "Credit needed"
                          or r.get("licence", "").startswith("Check")) else GREEN))  # amber only when the user has to do something (give credit, check the licence)
            add = QPushButton("Add to video")
            add.setObjectName("brainGo")
            add.clicked.connect(lambda _c=False, it=r, k=kind: self._add_found(it, k))
            h = QHBoxLayout()
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(lic, 1)
            h.addWidget(add)
            rv.addWidget(name)
            rv.addLayout(h)
            from PySide6.QtCore import QSize
            from PySide6.QtWidgets import QListWidgetItem
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, row.sizeHint().height() + 6))
            self.f_list.addItem(item)
            self.f_list.setItemWidget(item, row)
        if errs:
            self.f_list.addItem("Some websites did not answer: " + "; ".join(errs))
        ideas = FD.ideas(getattr(self.win, "caps", []) or [])
        if kind == "sound" and ideas:
            t, en, line = ideas[0]
            self.f_list.addItem("Tip: at %s the video says \u201c%s\u201d. A %s sound fits there." % (
                AN._fmt(t), line[:40], en))

    def _add_found(self, item, kind):
        w = self.win
        t = w.cur_t() if hasattr(w, "cur_t") else 0.0

        def work():
            path = item.get("path")
            if not path:
                if item.get("source") == "freesound":
                    from . import sfx
                    path = sfx.download(item)
                elif item.get("source") in ("openverse_audio", "commons_audio"):
                    path = FD.download_sound(item)
                elif kind == "image":
                    from . import stock
                    path = stock.download_image(item)
                else:
                    from . import stock
                    path = stock.download(item)
            return path
        sig = _Sig()
        sig.msg.connect(lambda p: self._place(p, kind, t))
        self._add_sig = sig

        def run():
            try:
                p = work()
            except Exception as e:
                self.sig.msg.emit("Could not download it: %s" % str(e)[:120])
                return
            if p:
                sig.msg.emit(p)
        self.status.setText("Downloading %s..." % (item.get("name") or "the file"))
        threading.Thread(target=run, daemon=True).start()

    def _place(self, path, kind, t):
        w = self.win
        if kind == "sound":
            w.add_sfx(path, t)
        else:
            w._insert_broll_file(path, start=t)
        self.status.setText("Added to your video at %s" % AN._fmt(t))

    # ------------------------------------------------------------------ settings
    def open_settings(self):
        BrainSettingsDialog(self.win, self).exec()
        self.update_chip()
        self._learned_line()
        self.sync_marks()


class BrainSettingsDialog(QDialog):
    def __init__(self, win, panel=None):
        super().__init__(win)
        self.win, self.panel = win, panel
        self.setWindowTitle("AI Brain settings")
        self.setObjectName("brainSettings")
        self.setMinimumWidth(680)  # wide enough that no option is cut off at the right edge
        try:
            from . import design_system as DS
            bg = getattr(DS, "BG_DETAILS", None) or getattr(DS, "BG_PRIMARY", None) or "#1B1D20"
        except Exception:
            bg = "#1B1D20"
        # the app's dark look (a dialog does not get the editor's section colours by itself)
        self.setStyleSheet(CSS + """
QDialog#brainSettings { background: %(bg)s; }
QDialog#brainSettings QLabel, QDialog#brainSettings QRadioButton, QDialog#brainSettings QCheckBox {
    color: %(text)s; font-size: 12.5px; background: transparent; }
QDialog#brainSettings QRadioButton:disabled, QDialog#brainSettings QCheckBox:disabled { color: %(sub)s; }
QDialog#brainSettings QComboBox { background: %(card)s; color: %(text)s; border: 1px solid %(line)s;
    border-radius: 5px; padding: 3px 8px; min-height: 22px; }
QDialog#brainSettings QComboBox QAbstractItemView { background: %(card)s; color: %(text)s;
    selection-background-color: %(green)s; }
""" % {"bg": bg, "text": TEXT, "sub": SUB, "card": CARD, "line": LINE, "green": GREEN})
        s = win.settings
        v = QVBoxLayout(self)
        v.setSpacing(8)

        def head(t):
            lb = QLabel(t)
            lb.setStyleSheet("color:%s;font-weight:700;margin-top:6px;" % GREEN)
            v.addWidget(lb)

        def sub(t):
            lb = QLabel(t)
            lb.setStyleSheet("color:%s;font-size:11px;" % SUB)
            lb.setWordWrap(True)
            v.addWidget(lb)
            return lb

        head("INTERNET")
        self.r_auto = QRadioButton("Use the internet when it works, and this PC when it doesn't (best)")
        self.r_pc = QRadioButton("Never use the internet, only this PC")
        grp = QButtonGroup(self)
        grp.addButton(self.r_auto)
        grp.addButton(self.r_pc)
        (self.r_pc if net.mode(s) == "pc_only" else self.r_auto).setChecked(True)
        v.addWidget(self.r_auto)
        v.addWidget(self.r_pc)
        n_wait = len(net.WaitQueue().pending())
        if n_wait:
            sub("%d task(s) are waiting for the internet and will run by themselves when it comes back." % n_wait)

        head("WITHOUT INTERNET")
        try:
            from .paths import MODELS
            size = sum(os.path.getsize(os.path.join(r, f)) for r, _d, fs in os.walk(MODELS) for f in fs)
        except Exception:
            size = 0
        sub("Captions, cutting quiet parts, caption fixes and the Brain's checks all work on this PC without "
            "internet. Speech files on this PC: %d MB." % (size // (1024 * 1024)))

        head("CHAT")
        sub("Simple asks like 'khamoshi kaat do' are done on this PC. Other questions go to the AI you pick on "
            "the Keys tab.")

        head("LEARNING")
        self.c_learn = QCheckBox("Learn from what I keep, skip and undo")
        self.c_learn.setChecked(store().learning)
        v.addWidget(self.c_learn)
        sm = store().summary()
        self.learned = sub("The Brain has learned: %d choices, %d editing habits, %d word fixes, "
                           "%d lessons from your videos." % (sm["choices"], sm["habits"], sm["words"], sm["lessons"]))
        self.c_yt = QCheckBox("Learn from my YouTube channel (where viewers stop watching)")
        self.c_yt.setChecked(bool(s.get("brain_youtube")))
        yrow = QHBoxLayout()
        yrow.addWidget(self.c_yt, 1)
        self.yt_btn = QPushButton("")
        self.yt_btn.setObjectName("brainLink")
        self.yt_btn.clicked.connect(self._yt_button)
        yrow.addWidget(self.yt_btn)
        v.addLayout(yrow)
        self.yt_line = sub("")
        self._yt_busy = False
        self._yt_cancel = False
        self._yt_bus = _Bus(self)
        self._yt_bus.done.connect(self._yt_finished)
        self._yt_refresh()

        head("TIMELINE")
        self.c_marks = QCheckBox("Show what the Brain finds as coloured marks on the timeline")
        self.c_marks.setChecked(bool(s.get("brain_marks", True)))
        v.addWidget(self.c_marks)
        sub("Amber: something to cut. Red: viewers may stop watching. Green: best part for a Short. "
            "Blue: pictures fit here. Click a mark to go there.")

        head("SHARING AND FIXES")
        self.c_share = QCheckBox("Help other users: share which suggestions people keep (no names)")
        self.c_share.setChecked(bool(s.get("brain_share_counts", False)))
        v.addWidget(self.c_share)
        sub("Only counts of kept and skipped suggestions are shared. Never your video, names or captions.")
        self.c_fix = QCheckBox("Try to fix a failed export by itself")
        self.c_fix.setChecked(bool(s.get("brain_selffix", True)))
        v.addWidget(self.c_fix)
        sub("If the drive is full, the Brain deletes MrCaptions' own old temporary files and tries once more.")
        self.c_resume = QCheckBox("Continue an export after a power cut")
        self.c_resume.setChecked(bool(s.get("brain_resume_export", True)))
        v.addWidget(self.c_resume)
        sub("Exports longer than a minute are kept safe while they run. If the PC turns off, export again with the "
            "same settings and it continues from where it stopped.")
        rh = QHBoxLayout()
        rh.addWidget(QLabel("Send bug reports to MrCaptions:"))
        self.rep = QComboBox()
        for lbl, k in (("Ask each time", "ask"), ("Always", "always"), ("Never", "never")):
            self.rep.addItem(lbl, k)
        self.rep.setCurrentIndex(max(0, self.rep.findData(s.get("brain_bug_reports", "ask"))))
        rh.addWidget(self.rep)
        rh.addStretch(1)
        v.addLayout(rh)

        bh = QHBoxLayout()
        forget = QPushButton("Forget everything")
        forget.setStyleSheet("QPushButton{color:#E65550;border:1px solid #E65550;border-radius:6px;padding:5px 12px;}")
        forget.clicked.connect(self._forget)
        ok = QPushButton("Done")
        ok.setObjectName("brainGo")
        ok.setStyleSheet(CSS)
        ok.clicked.connect(self._save)
        bh.addWidget(forget)
        bh.addStretch(1)
        bh.addWidget(ok)
        v.addLayout(bh)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    # ------------------------------------------------------------------ YouTube sign-in
    def _yt_refresh(self):
        s = self.win.settings
        if self._yt_busy:
            self.c_yt.setEnabled(False)
            self.yt_btn.setText("Cancel")
            self.yt_btn.show()
            self.yt_line.setText("Finish signing in on the Google page in your browser...")
            return
        if not YA.available(s):
            self.c_yt.setEnabled(False)
            self.c_yt.setToolTip("Coming later: this needs a YouTube sign-in that MrCaptions doesn't have yet")
            self.yt_btn.hide()
            self.yt_line.hide()
            return
        self.yt_line.show()
        self.yt_btn.show()
        if YA.signed_in():
            n = len([x for x in store().lessons() if x.get("source") == "youtube" and x.get("rule") != "read"])
            self.c_yt.setEnabled(True)
            self.yt_btn.setText("Sign out")
            self.yt_line.setText("Signed in to YouTube. Lessons from your videos: %d. MrCaptions only reads your "
                                 "channel's numbers; it can't upload or change anything." % n)
        else:
            self.c_yt.setEnabled(False)
            self.c_yt.setChecked(False)
            self.yt_btn.setText("Sign in with YouTube")
            self.yt_line.setText("Sign in with your channel's Google account. MrCaptions only reads your channel's "
                                 "numbers; it can't upload or change anything.")

    def _yt_button(self):
        if self._yt_busy:
            self._yt_cancel = True
            return
        if YA.signed_in():
            threading.Thread(target=lambda: (YA.sign_out(), self._yt_bus.done.emit("signed_out")),
                             daemon=True).start()
            return
        self._yt_busy, self._yt_cancel = True, False
        self._yt_refresh()
        settings = dict(self.win.settings)

        def work():
            try:
                YA.sign_in(settings, cancel=lambda: self._yt_cancel)
                res = "signed_in"
            except YA.SignInError as e:
                res = str(e)
            except Exception as e:
                res = "The sign-in did not work: %s" % str(e)[:120]
            self._yt_bus.done.emit(res)
        threading.Thread(target=work, daemon=True).start()

    def _yt_finished(self, res):
        self._yt_busy = False
        self._yt_refresh()
        if res == "signed_in":
            self.c_yt.setChecked(True)
            self.yt_line.setText("Signed in. The Brain will read your newest videos when you press Done.")
        elif res != "signed_out" and res:
            self.yt_line.setText(str(res))

    def reject(self):
        self._yt_cancel = True
        super().reject()

    def _forget(self):
        if QMessageBox.question(self, "Forget everything",
                                "Delete everything the brain learned on this PC? This can't be undone.") \
                == QMessageBox.Yes:
            store().forget_all()
            self.learned.setText("The Brain has learned: nothing yet.")

    def _save(self):
        s = self.win.settings
        s["brain_net_mode"] = "pc_only" if self.r_pc.isChecked() else "auto"
        s["brain_youtube"] = self.c_yt.isChecked()
        s["brain_share_counts"] = self.c_share.isChecked()
        s["brain_selffix"] = self.c_fix.isChecked()
        s["brain_bug_reports"] = self.rep.currentData()
        s["brain_marks"] = self.c_marks.isChecked()
        s["brain_resume_export"] = self.c_resume.isChecked()
        self._yt_cancel = True
        try:
            from . import export_resume as ER
            ER.ENABLED = s["brain_resume_export"]
        except Exception:
            pass
        store().set_learning(self.c_learn.isChecked())
        try:
            from .ui import save_settings
            save_settings(s)
        except Exception:
            pass
        if s.get("brain_youtube"):
            start_youtube_learn(self.win, force=True)
        self.accept()


# ---------------------------------------------------------------------------- export doctor
def export_failed(dlg, message, exc=None):
    """Called by the export dialog when an export fails. Shows the cause in plain words, does the safe fixes
    the user allowed, and offers to try again. Returns True when it retried by itself."""
    win = dlg.win
    s = getattr(win, "settings", {}) or {}
    exc_v = exc[1] if exc else None
    out_w = getattr(dlg, "out", None)
    out_path = out_w.text().strip() if hasattr(out_w, "text") else ""
    diag = selffix.diagnose(message or "", exc_v, out_path or None)
    done = []
    if diag.cause == "folder_locked" and s.get("brain_selffix", True) and out_path:
        new = selffix.retry_settings(diag, {"path": out_path}, 1)
        if new and new.get("path") and new["path"] != out_path:
            out_w.setText(new["path"])
            done.append(selffix.fix_words("other_folder", new))
    if diag.cause == "disk_full" and s.get("brain_selffix", True):
        try:
            from .paths import TEMP
            n, freed = selffix.free_old_files([TEMP], older_than=6 * 3600)
            if freed:
                done.append(selffix.fix_words("free_old_files", {"freed": freed}))
        except Exception:
            pass
    tried = getattr(dlg, "_brain_retried", False)
    if done and not tried and s.get("brain_selffix", True):
        dlg._brain_retried = True
        if hasattr(dlg, "msg"):
            dlg.msg.setText("Brain: %s %s. Trying again..." % (diag.reason, "; ".join(done)))
        QTimer.singleShot(600, lambda: dlg.go.click())
        return True
    dlg._brain_retried = False
    box = QMessageBox(QMessageBox.Warning, "Export stopped", "", QMessageBox.NoButton,
                      dlg if isinstance(dlg, QWidget) else win)
    lines = ["Why: " + diag.reason] + ["\u2713 " + d for d in done]
    if diag.cause == "file_locked":
        lines.append("Close the video in your player, or export under a new name.")
    elif diag.cause == "folder_locked":
        lines.append("Pick another folder for the export, like Videos or Documents.")
    elif diag.cause == "missing_input":
        lines.append("Put the file back where it was, or replace it in the project.")
    elif diag.cause == "bad_input":
        lines.append("Download that file again, or remove it from the project.")
    elif diag.cause in ("encoder", "memory", "unknown"):
        lines.append("Try again with a lower export size, or close other apps.")
    box.setText("\n".join(lines))
    again = box.addButton("Try again", QMessageBox.AcceptRole)
    send = None if s.get("brain_bug_reports", "ask") == "never" else box.addButton("Send bug report",
                                                                                   QMessageBox.ActionRole)
    box.addButton("Close", QMessageBox.RejectRole)
    box.exec()
    if send is not None and box.clickedButton() is send:
        from . import __version__
        rep = selffix.bug_report(diag, done, __version__)
        ok = selffix.send_report(rep, s, asked_yes=True)
        if hasattr(dlg, "msg"):
            dlg.msg.setText("Bug report sent. Thank you." if ok else "The report could not be sent.")
    elif box.clickedButton() is again:
        QTimer.singleShot(200, lambda: dlg.go.click())
    return False
