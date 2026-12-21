"""Standard layout polish for the editor (simpler, CapCut-like conventions in MrCaptions' own look).

Runs once after the main window is built and only rearranges or restyles widgets that already exist, so every
feature, shortcut and saved setting keeps working exactly as before:
  - timeline toolbar: one slim row of icon buttons in groups (labels move to tooltips), quick toggles as icons
  - caption Style tab: the long single form is split into titled sections that open and close, and every
    slider gets a number box next to it
  - View menu: a Theme choice (colour shade for each section)
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QMenu, QPushButton, QSizePolicy, QSlider,
                               QSpinBox, QToolButton, QVBoxLayout, QWidget)

from . import design_system as DS

# ------------------------------------------------------------------ timeline toolbar
# tools in the order users reach for them; a new group starts at each id in _GROUP_STARTS
_TL_ORDER = ["select", "trim", "undo", "redo", "split", "trim_left", "trim_right", "delete", "copy", "paste",
             "crop", "rotate", "flip", "transform", "speed", "freeze", "reverse", "keyframe", "captions"]
_GROUP_STARTS = {"undo", "split", "copy", "crop", "speed", "captions"}
_TL_BTN = 32
_SEP_W = 11


def _tool_css():
    return (
        "QToolButton{background:transparent;color:%s;border:1px solid transparent;border-radius:6px;padding:0;}"
        "QToolButton:hover{background:%s;border-color:%s;}"
        "QToolButton:pressed{background:%s;}"
        "QToolButton:checked{background:%s;border-color:%s;}"
        "QToolButton:disabled{background:transparent;border-color:transparent;}"
        "QToolButton::menu-indicator{image:none;width:0;}"
    ) % (DS.TEXT_SECONDARY, DS.BG_HOVER, DS.BORDER, DS.ACCENT_GREEN_TINT, DS.ACCENT_GREEN_TINT, DS.ACCENT_GREEN_BORDER)


def _sep():
    s = QFrame()
    s.setObjectName("tlgroupsep")
    s.setFixedSize(1, 18)
    s.setStyleSheet("background:%s;" % DS.BORDER)
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(5, 0, 5, 0)
    lay.addWidget(s)
    w.setFixedWidth(_SEP_W)
    return w


def simplify_timeline_toolbar(w):
    items = getattr(w, "_tl_bar_items", None)
    row = getattr(w, "_tl_row1", None)
    if not items or row is None:
        return
    lay = row.layout()
    acts = list(getattr(w, "_tl_overflow_acts", []))
    by_id = {}
    for i, it in enumerate(items):
        by_id[it[0]] = (it, acts[i] if i < len(acts) else None)
    order = [t for t in _TL_ORDER if t in by_id] + [it[0] for it in items if it[0] not in _TL_ORDER]
    css = _tool_css()
    for it in items:
        lay.removeWidget(it[5])
    pos = 0
    new_items, new_acts = [], []
    w._tl_group_seps = []
    for k, tid in enumerate(order):
        it, act = by_id[tid]
        tid_, ic, lbl, sc, fn, b, _bw = it
        bw = _TL_BTN
        if k and tid in _GROUP_STARTS:
            sp = _sep()
            lay.insertWidget(pos, sp)
            pos += 1
            w._tl_group_seps.append((sp, b))
            bw += _SEP_W
        b.setToolButtonStyle(Qt.ToolButtonIconOnly)
        b.setIconSize(QSize(18, 18))
        b.setFixedSize(_TL_BTN, 30)
        b.setStyleSheet(css)
        b.setToolTip("%s%s" % (lbl, ("  (%s)" % sc) if sc else ""))
        lay.insertWidget(pos, b)
        pos += 1
        new_items.append((tid_, ic, lbl, sc, fn, b, bw))
        if act is not None:
            new_acts.append(act)
    w._tl_bar_items = new_items
    w._tl_overflow_acts = new_acts
    more = getattr(w, "_tl_more_btn", None)
    if more is not None:
        more.setToolButtonStyle(Qt.ToolButtonIconOnly)
        more.setIconSize(QSize(18, 18))
        more.setFixedSize(_TL_BTN, 30)
        more.setStyleSheet(css)
        more.setToolTip("More tools")
        w._tl_more_bw = _TL_BTN
    toggles = list(getattr(w, "_tl_quick_toggles", []))
    for tg, _lbl in toggles:
        tg.setToolButtonStyle(Qt.ToolButtonIconOnly)
        tg.setIconSize(QSize(17, 17))
        tg.setFixedSize(_TL_BTN, 30)
        tg.setStyleSheet(css)
    if toggles:
        # the toggles are always icon-only now: keep the toolbar's width budget right without the
        # text/icon switching the window does for them
        w._tl_quick_toggles = []
        w._tl_more_bw = _TL_BTN + len(toggles) * (_TL_BTN + 2) + 8
    lay.setSpacing(2)
    sa = getattr(w, "_tl_tab_sa", None)
    if sa is not None:
        sa.setFixedHeight(40)  # one slim row now that the labels are tooltips

    def relayout():
        """Tools that do not fit the toolbar's visible width go to the More menu, in order (same rule as
        before)."""
        sa = getattr(w, "_tl_tab_sa", None)
        avail = sa.viewport().width() if sa is not None else row.width()
        if avail <= 0:
            return
        budget = max(0, avail - 16 - w._tl_more_bw - 2)
        used, overflow = 0, False
        acts = getattr(w, "_tl_overflow_acts", [])
        for idx, it in enumerate(w._tl_bar_items):
            need = it[6] + lay.spacing()
            fits = idx == 0 or (not overflow and used + need <= budget)
            if fits:
                used += need
            else:
                overflow = True
            it[5].setVisible(fits)
            if idx < len(acts):
                acts[idx][1].setVisible(not fits)
        for sp, b in getattr(w, "_tl_group_seps", []):
            sp.setVisible(not b.isHidden())
        if hasattr(w, "_tl_overflow_sep"):
            w._tl_overflow_sep.setVisible(overflow)
    w._relayout_tl_toolbar = relayout
    relayout()


# ------------------------------------------------------------------ caption style tab
# section title, open by default, widget attribute names that belong to it (first match wins)
_STYLE_SECTIONS = [
    ("Text", True, ["cap_font_in", "size_in", "uni_in", "sx_in", "sy_in", "bold_in", "italic_in", "col_btn", "upper_in"]),
    ("Highlight", True, ["hi_btn", "hi_anim_in", "hi_scale_in"]),
    ("Position", True, ["pos_in", "align_in", "off_in", "cap_w_in"]),
    ("Spacing & lines", False, ["ls_in", "ws_in", "lns_in", "max_wpl_in", "max_lines_in"]),
    ("Urdu & Hindi", False, ["urfont_in", "urboost_in", "hifont_in"]),
    ("Emoji", False, ["em_pos_in", "em_size_in", "em_ent_in", "em_ext_in", "em_loop_in"]),
]
_PERCENT = {"size_in", "sx_in", "sy_in", "urboost_in", "hi_scale_in", "ws_in", "cap_w_in", "em_size_in", "off_in"}


def _item_widgets(item):
    if item is None:
        return []
    if item.widget() is not None:
        return [item.widget()]
    lay = item.layout()
    out = []
    if lay is not None:
        for i in range(lay.count()):
            out += _item_widgets(lay.itemAt(i))
    return out


def _slider_box(slider, suffix=""):
    """A slider with a small number box beside it; both stay in step."""
    sp = QSpinBox()
    sp.setObjectName("valbox")
    sp.setRange(slider.minimum(), slider.maximum())
    sp.setValue(slider.value())
    sp.setSuffix(suffix)
    sp.setButtonSymbols(QSpinBox.NoButtons)
    sp.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    sp.setFixedWidth(58)
    sp.setKeyboardTracking(False)

    def from_slider(v):
        sp.blockSignals(True)
        sp.setValue(v)
        sp.blockSignals(False)
    slider.valueChanged.connect(from_slider)
    slider.rangeChanged.connect(lambda lo, hi: sp.setRange(lo, hi))
    sp.valueChanged.connect(slider.setValue)
    row = QWidget()
    row.setObjectName("sliderRow")  # the window can hide the whole row (e.g. Scale Width while Uniform scale is on)
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    lay.addWidget(slider, 1)
    lay.addWidget(sp)
    return row, sp


class _Section(QFrame):
    def __init__(self, title, opened, on_toggle):
        super().__init__()
        self.setObjectName("inspCard")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 6, 10, 8)
        v.setSpacing(6)
        self.head = QPushButton()
        self.head.setObjectName("inspHead")
        self.head.setCheckable(True)
        self.head.setChecked(opened)
        self.head.setFlat(True)
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.head.setFixedHeight(26)
        self.title = title
        v.addWidget(self.head)
        self.body = QWidget()
        self.grid = QGridLayout(self.body)
        self.grid.setContentsMargins(0, 2, 0, 0)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(1, 1)
        v.addWidget(self.body)
        self._rows = 0
        self.head.toggled.connect(self._show)
        self.head.toggled.connect(lambda on: on_toggle(title, on))
        self._show(opened)

    def _show(self, on):
        self.head.setText(("▾   " if on else "▸   ") + self.title)
        self.body.setVisible(on)

    def add(self, label, field):
        if label is not None:
            label.setObjectName("inspLabel")
            self.grid.addWidget(label, self._rows, 0, Qt.AlignLeft | Qt.AlignVCenter)
            self._add_field(field, self._rows, 1, 1)
        else:
            self._add_field(field, self._rows, 0, 2)
        self._rows += 1

    def _add_field(self, field, r, c, span):
        if isinstance(field, QLayout):
            self.grid.addLayout(field, r, c, 1, span)
        elif field is not None:
            self.grid.addWidget(field, r, c, 1, span)


def section_css():
    return (
        "QFrame#inspCard{background:%s;border:1px solid %s;border-radius:8px;}"
        "QPushButton#inspHead,QPushButton#inspHead:checked{background:transparent;border:none;color:%s;font-weight:700;"
        "font-size:12.5px;text-align:left;padding:0;min-height:24px;max-height:24px;}"
        "QPushButton#inspHead:hover{color:%s;}"
        "QLabel#inspLabel{color:%s;font-size:12px;min-width:84px;}"
        "QSpinBox#valbox{padding:2px 6px;min-height:22px;}"
    ) % (DS.BG_CARD, DS.BORDER_SOFT, DS.TEXT_PRIMARY, DS.ACCENT_GREEN, DS.TEXT_SECONDARY)


def regroup_style_tab(w):
    from .i18n import tr
    reset_txt = tr("reset")
    anchor = getattr(w, "size_in", None)
    sw = anchor.parentWidget() if anchor is not None else None
    form = sw.layout() if sw is not None else None
    if not isinstance(form, QFormLayout):
        return
    rows = []
    while form.rowCount():
        res = form.takeRow(0)
        lbl = res.labelItem.widget() if res.labelItem is not None else None
        fld = None
        if res.fieldItem is not None:
            fld = res.fieldItem.widget() or res.fieldItem.layout()
        rows.append((lbl, fld, _item_widgets(res.fieldItem)))
    w._style_tab_widget = sw
    # drop the old form: hand it to a throwaway widget so sw can take a new layout
    QWidget().setLayout(form)
    owner = {}
    for name, _o, attrs in _STYLE_SECTIONS:
        for a in attrs:
            wid = getattr(w, a, None)
            if wid is not None:
                owner[id(wid)] = name
    names = {id(getattr(w, a)): a for _n, _o, attrs in _STYLE_SECTIONS for a in attrs if getattr(w, a, None) is not None}
    opened = dict(w.settings.get("style_sections", {})) if isinstance(w.settings.get("style_sections"), dict) else {}

    def remember(title, on):
        st = w.settings.get("style_sections")
        st = dict(st) if isinstance(st, dict) else {}
        st[title] = bool(on)
        w.settings["style_sections"] = st

    v = QVBoxLayout(sw)
    v.setContentsMargins(8, 8, 8, 8)
    v.setSpacing(8)
    sections = {}
    for name, op, _attrs in _STYLE_SECTIONS:
        sections[name] = _Section(name, bool(opened.get(name, op)), remember)
    head_rows, tail_rows = [], []
    order = []
    cur = None
    w._style_value_boxes = {}
    for lbl, fld, wids in rows:
        sec = next((owner[id(x)] for x in wids if id(x) in owner), None)
        if sec is None:
            # rows the map does not name (the template name, a tip, the reset button, rows added later) stay
            # next to the row before them, or above / below the sections when there is none
            if cur is None:
                head_rows.append((lbl, fld, wids))
                continue
            if any(hasattr(x, "text") and x.text() == reset_txt for x in wids):
                tail_rows.append((lbl, fld, wids))
                continue
            sec = cur
        cur = sec
        if sec not in order:
            order.append(sec)
        if isinstance(fld, QSlider):
            attr = names.get(id(fld), "")
            fld, box = _slider_box(fld, "%" if attr in _PERCENT else "")
            w._style_value_boxes[attr or str(id(box))] = box
        sections[sec].add(lbl, fld)
    for lbl, fld, _w in head_rows:
        if lbl is not None and fld is not None:
            v.addLayout(_pair(lbl, fld))
        elif fld is not None:
            v.addWidget(fld) if isinstance(fld, QWidget) else v.addLayout(fld)
    for name, _o, _a in _STYLE_SECTIONS:
        if name in order:
            v.addWidget(sections[name])
    for lbl, fld, _w in tail_rows:
        if fld is not None:
            v.addWidget(fld) if isinstance(fld, QWidget) else v.addLayout(fld)
    v.addStretch(1)
    sw.setStyleSheet(section_css())
    if hasattr(w, "_show_stretch_rows") and hasattr(w, "uni_in"):  # rows moved: hide / show them again
        w._show_stretch_rows(not w.uni_in.isChecked())


def _pair(lbl, fld):
    lay = QHBoxLayout()
    lay.setSpacing(8)
    lay.addWidget(lbl)
    if isinstance(fld, QWidget):
        lay.addWidget(fld)
    else:
        lay.addLayout(fld)
    lay.addStretch(1)
    return lay


def regroup_caption_tab(w):
    """Caption tab: clear 'This caption' and 'All captions' headings, so the two halves of the tab read
    as two sections. The rows themselves stay in place (several of them wrap with the panel's width)."""
    anchor = getattr(w, "cap_text", None)
    cw = anchor.parentWidget() if anchor is not None else None
    cv = cw.layout() if cw is not None else None
    lst = getattr(w, "cap_list", None)
    if not isinstance(cv, QVBoxLayout) or lst is None:
        return
    idx = cv.indexOf(lst)
    if idx < 0:
        return
    prev = cv.itemAt(idx - 1).widget() if idx > 0 else None
    if prev is not None and prev.__class__.__name__ == "QLabel":
        prev.setObjectName("inspTitle")
    else:
        t = QLabel("All captions")
        t.setObjectName("inspTitle")
        cv.insertWidget(idx, t)
    top = QLabel("This caption")
    top.setObjectName("inspTitle")
    cv.insertWidget(0, top)
    cv.setSpacing(8)
    cw.setStyleSheet(section_css() + "QLabel#inspTitle{font-weight:700;font-size:12.5px;color:%s;padding-top:4px;}"
                     % DS.TEXT_PRIMARY)


def widen_sidebars(w):
    """Category lists wide enough for their longest name, so 'Auto captions' is not cut to 'Auto capti...'."""
    side = getattr(w, "side", None)
    if side is None:
        return
    fm = side.fontMetrics()
    longest = max((fm.horizontalAdvance(side.item(i).text()) for i in range(side.count())), default=0)
    need = longest + side.iconSize().width() + 44
    if need > side.width():
        side.setFixedWidth(min(need, 190))


# ------------------------------------------------------------------ theme menu
def add_theme_menu(w):
    from . import themes
    from .i18n import tr
    view_btn = None
    for b in w.findChildren(QToolButton, "menubtn"):
        if b.text() == tr("menu_view") and b.menu() is not None:
            view_btn = b
            break
    if view_btn is None:
        return
    m = QMenu("Theme", w)
    cur = w.settings.get("ui_theme") or themes.DEFAULT
    for tid, t in themes.THEMES.items():
        a = m.addAction(t["name"])
        a.setCheckable(True)
        a.setChecked(tid == cur)
        a.triggered.connect(lambda _=False, k=tid: _pick_theme(w, k))
    view_btn.menu().addSeparator()
    view_btn.menu().addMenu(m)
    w._theme_menu = m


def _pick_theme(w, tid):
    from PySide6.QtWidgets import QMessageBox
    from . import themes
    from .ui import save_settings
    w.settings["ui_theme"] = tid
    save_settings(w.settings)
    for a in w._theme_menu.actions():
        a.setChecked(a.text() == themes.THEMES[tid]["name"])
    QMessageBox.information(w, "Theme", "The new theme shows the next time you open MrCaptions.")


def apply(w):
    """Turn on the Standard layout polish for a freshly built main window. Each part is independent: one
    failing (for example after another change renamed a widget) leaves the others and the window working."""
    import traceback
    for fn in (simplify_timeline_toolbar, regroup_style_tab, regroup_caption_tab, widen_sidebars, add_theme_menu):
        try:
            fn(w)
        except Exception:
            traceback.print_exc()
