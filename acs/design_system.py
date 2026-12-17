"""Shared MrCaptions Design System — Single Source of Truth for Colors, Typography, Spacing & Reusable QSS."""
from __future__ import annotations

# ------------------------------------------------------------------ Color Tokens
# Controlled commercial neutral-charcoal + green design system (MrCaptions Master UI/UX Spec):
#   App #171A1F | Panels #1D2229 | Cards #222830 | Elevated #252C34 | Inputs #252B33 | Borders #343D47
#   Timeline #191E24 | Toolbar #20262E | Tracks #161B21 | Track borders #303943 | Player #0B0D10
BG_PRIMARY = "#171A1F"      # main application background
BG_LIBRARY = "#1D2229"      # left content browser panel
BG_LIBRARY_SIDE = "#191E24" # category sidebar inside content browsers
BG_PLAYER = "#0B0D10"       # nearly black video preview background
BG_DETAILS = "#1D2229"      # right details panel
BG_TIMELINE = "#191E24"     # timeline background
BG_SECONDARY = "#20262E"    # toolbars / tab strips
BG_PANEL = "#1D2229"        # default panel body
BG_CARD = "#222830"         # card background
BG_INPUT = "#252B33"        # input background
BG_HOVER = "#2A323C"
PANEL_TOP = "#1D2229"
PANEL_BOTTOM = "#1D2229"
SURFACE_RAISED = "#252C34"  # elevated panel / secondary buttons

BORDER = "#343D47"
BORDER_SOFT = "#2B333D"
BORDER_HOVER = "#44505E"

ACCENT_GREEN = "#3EA76A"    # primary brand green
ACCENT_GREEN_HOVER = "#3A9C63"
ACCENT_GREEN_DARK = "#062612"
ACCENT_GREEN_TINT = "#123D27"
ACCENT_GREEN_BORDER = "#2B764A"
ACCENT_CYAN = "#3EA76A"     # unified brand green (no competing cyan theme)
ACCENT_CYAN_TINT = "#123D27"

TEXT_PRIMARY = "#E4E8EC"   # soft white: easier on the eyes than pure white on near-black
TEXT_SECONDARY = "#A0A9B4"
TEXT_MUTED = "#737E8A"

# Timeline palette (CapCut-inspired Obsidian Pro dark tracks + MrCaptions emerald accent)
TL_BG = "#111318"
TL_HEAD_BG = "#14171D"
TL_LANE = "#13161C"
TL_LANE_ALT = "#161A21"
TL_LANE_LINE = "#1F2530"
TL_RULER_TOP = "#161A21"
TL_RULER_BOTTOM = "#12151B"
TL_TICK = "#3E4856"
TL_TICK_TEXT = "#8B95A5"
TL_VIDEO = "#212731"        # video clips: crisp slate-obsidian with thumbnails
TL_AUDIO = "#12261C"        # audio clips: deep emerald
TL_WAVE = "#3EA76A"         # crisp emerald waveform
TL_CAPTION = "#165C32"      # refined emerald caption pills
TL_CAPTION_SEL = "#2A7148"
TL_CLIP_EDGE = "#0B0D11"
TL_SELECT = ACCENT_GREEN

ERR = "#EF4444"
WARN = "#F59E0B"
OK = "#3BA166"

# ------------------------------------------------------------------ Layout Tokens
SIDEBAR_W = 148
BTN_H = 30
COMPACT_BTN_H = 24
INPUT_H = 30
RADIUS = 8
RADIUS_SM = 6


def sidebar_css() -> str:
    # active category: tinted row + green text + slim left indicator (no full neon fill)
    return (
        f"QListWidget{{background:{BG_LIBRARY_SIDE};border:1px solid {BORDER_SOFT};border-radius:10px;padding:6px 4px;}}"
        f"QListWidget::item{{color:#c8d3df;padding:8px 10px;border-radius:7px;font-size:12px;font-weight:500;margin:1px 0;"
        f"border-left:3px solid transparent;}}"
        f"QListWidget::item:hover{{background:{BG_HOVER};color:#ffffff;}}"
        f"QListWidget::item:selected{{background:{ACCENT_GREEN_TINT};color:{ACCENT_GREEN};font-weight:700;"
        f"border-left:3px solid {ACCENT_GREEN};}}"
    )


def fav_btn_css() -> str:
    return (
        f"QPushButton{{background:{BG_INPUT};color:#cbd5e1;border:1px solid {BORDER};"
        f"border-radius:7px;padding:0 10px;font-size:11px;font-weight:600;min-height:{BTN_H}px;}}"
        f"QPushButton:hover{{border-color:{ACCENT_GREEN};color:#ffffff;}}"
        f"QPushButton:checked{{background:{ACCENT_GREEN_TINT};color:#facc15;border-color:{ACCENT_GREEN};}}"
    )


def sort_combo_css() -> str:
    return (
        f"QComboBox{{background:{BG_CARD};color:#e2e8f0;border:1px solid {BORDER};"
        f"border-radius:{RADIUS_SM}px;padding:0 8px;font-size:11px;min-height:{COMPACT_BTN_H}px;}}"
        f"QComboBox:hover,QComboBox:focus{{border-color:{ACCENT_GREEN};}}"
    )


def icon_btn_css(size: int = 24) -> str:
    return (
        f"QPushButton,QToolButton{{background:{BG_CARD};color:{TEXT_SECONDARY};border:1px solid {BORDER};"
        f"border-radius:{RADIUS_SM}px;padding:0;min-width:{size}px;min-height:{size}px;font-size:11px;}}"
        f"QPushButton:hover,QToolButton:hover{{color:#ffffff;border-color:{ACCENT_GREEN};background:{BG_HOVER};}}"
        f"QPushButton:disabled,QToolButton:disabled{{color:{TEXT_MUTED};border-color:#1e2329;}}"
    )


def card_css(obj_name: str = "fxCard") -> str:
    return f"QFrame#{obj_name}{{background:{BG_CARD};border:1px solid {BORDER};border-radius:{RADIUS}px;}}"


def section_heading_css() -> str:
    return f"color:{ACCENT_GREEN};font-weight:700;font-size:11px;letter-spacing:0.8px;"


def global_qss() -> str:
    """CapCut-inspired Pro Obsidian-Graphite Theme with MrCaptions Signature Emerald Green (#3EA76A).
    Razor-sharp flat-modern surfaces, crisp 1px dividers, zero heavy 3D clutter, fast pure QSS for low-end PCs."""
    btn_grad = "#21262E"
    btn_grad_hover = "#2A313C"
    acc_grad = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #41AF6E, stop:1 #3A9C63)"
    acc_grad_hover = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #4ABC7A, stop:1 #3DA568)"
    panel_3d = "#161A20"
    hdr_3d = "#13161C"
    inp_3d = "#12151B"
    return f"""
* {{ color: {TEXT_PRIMARY}; font-size: 12.5px; }}
QMainWindow, QDialog {{ background: #13161B; }}
QFrame#panel {{ background: {panel_3d}; border: 1px solid #242B35; border-radius: 8px; }}
QFrame#panelLeft {{ background: {panel_3d}; border: 1px solid #242B35; border-radius: 8px; }}
QFrame#panelPlayer {{ background: #090B0E; border: 1px solid #222832; border-radius: 8px; }}
QFrame#panelDetails {{ background: {panel_3d}; border: 1px solid #242B35; border-radius: 8px; }}
QFrame#panelTimeline {{ background: #14181E; border: 1px solid #242B35; border-radius: 8px; }}
QWidget#topHeaderBar {{ background: {hdr_3d}; border-bottom: 1px solid #232933; }}
QWidget#playerHdr {{ background: #161A20; border-bottom: 1px solid #232933; border-top-left-radius: 7px; border-top-right-radius: 7px; }}
QScrollArea, QScrollArea > QWidget > QWidget, QStackedWidget, QTabWidget > QWidget {{ background: transparent; }}
QLabel#logo {{ font-weight: 700; font-size: 14px; color: {TEXT_PRIMARY}; }}
QLabel#title {{
  font-weight: 600; font-size: 12.5px; color: {TEXT_PRIMARY};
  background: {inp_3d}; border: 1px solid #2B3542;
  border-radius: 7px; padding: 4px 14px;
}}
QLabel#phead {{
  color: {TEXT_SECONDARY}; font-weight: 700; font-size: 11.5px; letter-spacing: 0.6px;
  padding: 9px 8px; border-bottom: 1px solid {BORDER_SOFT};
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,0.025), stop:1 rgba(255,255,255,0));
  border-top-left-radius: 10px; border-top-right-radius: 10px;
}}
QLabel#hint {{ color: {TEXT_SECONDARY}; font-size: 11.5px; }}
QLabel#status {{ color: {TEXT_SECONDARY}; font-size: 11px; }}
QLabel#time {{
  color: #E8EEF4; font-family: Consolas, "Cascadia Mono", monospace; font-size: 12.5px; font-weight: 600;
  background: {BG_INPUT}; border: 1px solid {BORDER}; border-radius: 6px; padding: 3px 9px;
}}
QLabel#tplname {{ color: {ACCENT_GREEN}; font-weight: 700; }}
QLabel#status a {{ color: {ACCENT_GREEN}; }}

QPushButton, QToolButton {{
  background: {btn_grad}; color: {TEXT_PRIMARY}; border: 1px solid #313C4A;
  border-top: 1px solid #3B4758;
  border-radius: 7px; padding: 5px 11px; font-weight: 600;
}}
QPushButton:hover, QToolButton:hover {{
  background: {btn_grad_hover}; border-color: #414F61;
}}
QPushButton:pressed, QToolButton:pressed {{
  background: #1B212A; border-color: #2B3542;
}}
QPushButton:focus, QToolButton:focus {{ border-color: {ACCENT_GREEN}; }}
QPushButton:checked {{
  background: #143D26;
  border: 1px solid #2B764A; color: {ACCENT_GREEN};
}}
QPushButton:disabled, QToolButton:disabled {{ color: {TEXT_MUTED}; background: #181D24; border-color: #242C36; }}

QPushButton#accent {{
  background: {acc_grad}; color: {ACCENT_GREEN_DARK};
  border: 1px solid #399A61;
  font-weight: 700; border-radius: 7px;
}}
QPushButton#accent:hover {{ background: {acc_grad_hover}; border-color: #42B371; }}
QPushButton#accent:pressed {{ background: #36935D; }}
QPushButton#accent:disabled {{ background: #163b21; color: #64748b; border-color: #163b21; }}

QPushButton#secondary {{ background: {btn_grad}; color: {TEXT_PRIMARY}; border: 1px solid {BORDER}; font-weight: 600; }}
QPushButton#ghost {{ background: transparent; color: {TEXT_SECONDARY}; border: 1px solid transparent; }}
QPushButton#ghost:hover {{ background: {BG_HOVER}; color: {TEXT_PRIMARY}; border-color: {BORDER}; }}
QPushButton#danger {{ background: #241416; color: #fca5a5; border: 1px solid #5f1d1d; font-weight: 600; }}
QPushButton#danger:hover {{ background: {ERR}; color: #ffffff; border-color: {ERR}; }}

QPushButton#update {{
  background: {acc_grad}; color: {ACCENT_GREEN_DARK}; border: none;
  border-radius: 15px; padding: 5px 14px; font-weight: 700;
}}
QPushButton#update:hover {{ background: {acc_grad_hover}; }}

QPushButton#drop {{
  border: 2px dashed {BORDER_HOVER}; background: {BG_SECONDARY}; color: {TEXT_SECONDARY}; font-size: 13px; border-radius: {RADIUS}px;
}}
QPushButton#drop:hover {{ border-color: {ACCENT_GREEN}; color: {TEXT_PRIMARY}; }}

QToolButton#tabbtn {{
  background: transparent; border: 1px solid transparent;
  border-radius: 8px; color: {TEXT_SECONDARY}; padding: 4px 6px; font-size: 11px; font-weight: 600;
}}
QToolButton#tabbtn:hover {{ background: {BG_HOVER}; color: {TEXT_PRIMARY}; }}
QToolButton#tabbtn:checked {{
  background: {ACCENT_GREEN_TINT}; border: 1px solid rgba(22, 217, 74, 0.5); color: {ACCENT_GREEN}; font-weight: 700;
}}
QToolButton#tool {{ background: transparent; border: 1px solid transparent; font-size: 15px; padding: 4px 9px; border-radius: {RADIUS_SM}px; }}
QToolButton#tool:hover {{ background: {BG_HOVER}; border-color: {BORDER}; }}
QToolButton#tool:pressed {{ background: {ACCENT_CYAN_TINT}; border-color: rgba(18, 220, 235, 0.5); }}

QListWidget {{ background: transparent; border: none; outline: 0; }}
QListWidget#side::item {{ padding: 7px 10px; border-radius: 7px; margin: 1px 0; border-left: 3px solid transparent; }}
QListWidget#side::item:selected {{
  background: #143F27;
  color: {ACCENT_GREEN}; font-weight: 700; border-left: 3px solid {ACCENT_GREEN};
}}
QListWidget::item:selected {{ background: {ACCENT_GREEN_TINT}; border-radius: 7px; }}
QListWidget::item:hover {{ background: {BG_HOVER}; border-radius: 7px; }}

QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
  background: {inp_3d}; color: {TEXT_PRIMARY};
  border: 1px solid #2E3846;
  border-radius: 7px; padding: 4px 8px; min-height: 22px;
  selection-background-color: {ACCENT_GREEN_TINT}; selection-color: #ffffff;
}}
QSpinBox, QDoubleSpinBox {{ padding-right: 22px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {{
  subcontrol-origin: border; width: 18px; background: #232B35; border: none; border-left: 1px solid #2E3846;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
  subcontrol-position: top right; border-top-right-radius: 6px; border-bottom: 1px solid #2E3846;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
  subcontrol-position: bottom right; border-bottom-right-radius: 6px;
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: #2E3947; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
  width: 0; height: 0; border-left: 4px solid transparent; border-right: 4px solid transparent; border-bottom: 5px solid #A0A9B4;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
  width: 0; height: 0; border-left: 4px solid transparent; border-right: 4px solid transparent; border-top: 5px solid #A0A9B4;
}}
QLineEdit:hover, QPlainTextEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {BORDER_HOVER}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
  border-color: {ACCENT_GREEN};
}}
QComboBox QAbstractItemView {{
  background: {BG_CARD}; border: 1px solid {BORDER}; selection-background-color: {ACCENT_GREEN_TINT};
  selection-color: {ACCENT_GREEN}; outline: 0;
}}

QTabWidget::pane {{ border: none; border-top: 1px solid {BORDER_SOFT}; }}
QTabBar::tab {{
  background: transparent; padding: 7px 11px; color: {TEXT_SECONDARY}; font-weight: 600;
  border-bottom: 2px solid transparent; border-top-left-radius: 6px; border-top-right-radius: 6px;
}}
QTabBar::tab:hover {{ color: {TEXT_PRIMARY}; background: rgba(255, 255, 255, 0.03); }}
QTabBar::tab:selected {{ color: {TEXT_PRIMARY}; border-bottom: 2px solid {ACCENT_GREEN}; background: rgba(22, 217, 74, 0.06); }}
QFrame#panelDetails QLabel#phead {{
  font-size: 13px; font-weight: 700; color: {TEXT_PRIMARY}; padding: 9px 12px;
  border-bottom: 1px solid {BORDER_SOFT};
}}
QFrame#panelDetails QTabBar::tab {{
  font-size: 11px; font-weight: 600; padding: 6px 5px; color: {TEXT_SECONDARY};
  border-bottom: 2px solid transparent; border-top-left-radius: 7px; border-top-right-radius: 7px;
}}
QFrame#panelDetails QTabBar::tab:hover {{ color: {TEXT_PRIMARY}; background: rgba(255, 255, 255, 0.04); }}
QFrame#panelDetails QTabBar::tab:selected {{
  color: {ACCENT_GREEN};
  background: #143B25;
  border-bottom: 2px solid {ACCENT_GREEN};
}}
QFrame#panelDetails QLabel {{ font-size: 12.5px; color: {TEXT_PRIMARY}; }}
QFrame#panelDetails QLabel#hint {{ font-size: 11.5px; color: {TEXT_SECONDARY}; }}
QFrame#panelDetails QComboBox,
QFrame#panelDetails QSpinBox,
QFrame#panelDetails QDoubleSpinBox,
QFrame#panelDetails QLineEdit {{
  font-size: 12.5px; min-height: 29px; padding: 3px 9px;
  background: {inp_3d}; border: 1px solid #2E3846; border-radius: 7px;
}}
QFrame#panelDetails QPushButton {{
  font-size: 12px; min-height: 29px; padding: 4px 11px; border-radius: 6px;
}}
QFrame#panelDetails QCheckBox {{ font-size: 12.5px; spacing: 8px; }}
QTabBar::scroller {{ width: 34px; }}
QTabBar QToolButton {{
  background: {BG_INPUT}; border: 1px solid {BORDER}; border-radius: 5px;
  padding: 2px; margin: 2px 1px; color: {TEXT_PRIMARY};
}}
QTabBar QToolButton:hover {{ background: {BG_HOVER}; border-color: {BORDER_HOVER}; }}
QTabBar QToolButton:disabled {{ color: {TEXT_MUTED}; border-color: {BORDER_SOFT}; background: {BG_PRIMARY}; }}

QSlider::groove:horizontal {{ height: 4px; background: #252D37; border-radius: 2px; }}
QSlider::handle:horizontal {{
  background: #F2F5F7; border: 2px solid {ACCENT_GREEN}; width: 10px; height: 10px; margin: -5px 0; border-radius: 7px;
}}
QSlider::handle:horizontal:hover {{ background: #ffffff; border-color: {ACCENT_GREEN_HOVER}; }}
QSlider::sub-page:horizontal {{ background: {ACCENT_GREEN}; border-radius: 2px; }}

QProgressBar {{ background: {BG_INPUT}; border: 1px solid {BORDER_SOFT}; border-radius: 3px; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT_CYAN}, stop:1 {ACCENT_GREEN}); border-radius: 3px; }}

QScrollBar:horizontal {{ height: 10px; background: transparent; margin: 0; }}
QScrollBar::handle:horizontal {{ background: #2A333E; border-radius: 4px; min-width: 32px; margin: 2px; }}
QScrollBar::handle:horizontal:hover {{ background: #3B4755; }}
QScrollBar:vertical {{ width: 10px; background: transparent; margin: 0; }}
QScrollBar::handle:vertical {{ background: #2A333E; border-radius: 4px; min-height: 32px; margin: 2px; }}
QScrollBar::handle:vertical:hover {{ background: #3B4755; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSplitter::handle {{ background: {BG_PRIMARY}; width: 6px; height: 6px; }}
QSplitter::handle:hover {{ background: {ACCENT_CYAN_TINT}; }}
QMenu {{ background: {BG_CARD}; border: 1px solid {BORDER_HOVER}; padding: 5px; border-radius: {RADIUS}px; }}
QMenu::item {{ padding: 6px 26px 6px 12px; border-radius: 5px; color: {TEXT_PRIMARY}; }}
QMenu::item:selected {{ background: {ACCENT_GREEN_TINT}; color: {ACCENT_GREEN}; font-weight: 600; }}
QMenu::item:disabled {{ color: {TEXT_MUTED}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}

QToolButton#snapbtn {{ background: transparent; color: {TEXT_SECONDARY}; border: none; border-radius: 5px; padding: 3px 5px; }}
QToolButton#snapbtn:checked {{ background: rgba(22, 217, 74, 0.16); color: {ACCENT_GREEN}; border: none; }}
QToolButton#snapbtn:hover {{ background: rgba(255, 255, 255, 0.08); border: none; }}
QToolButton#menubtn {{ background: transparent; border: none; padding: 5px 10px; border-radius: {RADIUS_SM}px; font-size: 12.5px; }}
QToolButton#menubtn:hover, QToolButton#menubtn:open {{ background: {BG_HOVER}; }}

QPushButton#playbig {{
  background: {acc_grad}; color: {ACCENT_GREEN_DARK}; border: 1px solid #37935D; border-radius: 19px;
  min-width: 38px; max-width: 38px; min-height: 38px; max-height: 38px; font-size: 15px; padding: 0;
}}
QPushButton#playbig:hover {{ background: {acc_grad_hover}; border-color: {ACCENT_GREEN_HOVER}; }}
QPushButton#playbig:pressed {{ background: #37935D; }}
QPushButton#foldhead, QPushButton#foldhead:checked {{
  background: transparent; border: none; font-weight: 700; font-size: 12.5px; text-align: left; padding: 5px 0; min-height: 0;
  color: {TEXT_PRIMARY};
}}
QPushButton#foldhead:hover {{ color: {ACCENT_GREEN}; }}
QGroupBox {{ border: 1px solid {BORDER_SOFT}; border-radius: 8px; margin-top: 14px; padding-top: 8px; background: rgba(255,255,255,0.012); }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {TEXT_SECONDARY}; font-weight: 700; }}
QToolTip {{ background: #1E252F; color: {TEXT_PRIMARY}; border: 1px solid #364354; border-radius: 6px; padding: 6px 9px; font-size: 12px; }}
QMessageBox {{
  background: #13171F;
  border: 1px solid #26303F;
  border-radius: 10px;
}}
QMessageBox QLabel {{
  color: {TEXT_PRIMARY};
  font-size: 13px;
  background: transparent;
}}
QMessageBox QLabel#qt_msgbox_label {{
  min-width: 280px;
  padding: 6px 4px;
  line-height: 1.45;
}}
QMessageBox QLabel#qt_msgboxex_icon_label {{
  min-width: 0px;
  padding: 4px 8px 4px 4px;
}}
QMessageBox QPushButton {{
  background: #1B212C;
  color: {TEXT_PRIMARY};
  border: 1px solid #2D3748;
  border-radius: 7px;
  padding: 6px 18px;
  min-width: 82px;
  min-height: 28px;
  font-weight: 600;
}}
QMessageBox QPushButton:hover {{
  background: #232B39;
  border-color: {ACCENT_GREEN};
}}
QMessageBox QPushButton:default {{
  background: #3EA76A;
  color: #04240F;
  border: 1px solid #54C081;
  font-weight: 700;
}}
QMessageBox QPushButton:default:hover {{
  background: #54C081;
}}
QInputDialog {{
  background: #13171F;
}}
QInputDialog QLabel {{
  color: {TEXT_PRIMARY};
  font-size: 13px;
  font-weight: 600;
  padding-bottom: 4px;
}}
QInputDialog QLineEdit {{
  min-width: 300px;
  min-height: 30px;
  padding: 5px 10px;
  font-size: 13px;
}}
QInputDialog QPushButton {{
  min-width: 82px;
  min-height: 28px;
  padding: 6px 16px;
  border-radius: 7px;
}}
"""


# ====================================================================== Shared layout primitives
# Root cause found in the UI audit: rows built with QHBoxLayout add up the widths of every button /
# chip / combo, so a panel's content minimum (650-1100 px) was far wider than the space the editor
# gives it (290-530 px at 1280x720). The panels' explicit minimum widths hid this and Qt clipped the
# overflow ("Import Audi", "Origin", unreadable chips). These primitives keep content minimums honest:
#   FlowLayout   - wraps items onto the next line instead of clipping them.
#   FormGrid     - label | control two-column form that stacks when narrow; controls fill the column.
#   LibraryHeader- the one header used by every asset library (title, search, favorites, sort, size).
from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt, Signal  # noqa: E402
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLayout,  # noqa: E402
                               QLineEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

FORM_STACK_W = 300  # below this width a FormGrid puts labels above their controls


class FlowLayout(QLayout):
    """Left-to-right layout that wraps to a new line when the width runs out (heightForWidth aware).
    center=True centres every line (used for the player transport)."""

    def __init__(self, parent=None, spacing: int = 6, v_spacing: int | None = None, center: bool = False):
        super().__init__(parent)
        self._items = []
        self._h = spacing
        self._v = spacing if v_spacing is None else v_spacing
        self._center = center
        self.setContentsMargins(0, 0, 0, 0)

    # QLayout interface -------------------------------------------------------------------------
    def addItem(self, item):
        self._items.append(item)

    def insertWidget(self, index: int, w: QWidget):
        self.addChildWidget(w)
        from PySide6.QtWidgets import QWidgetItem
        index = len(self._items) if index < 0 or index > len(self._items) else index
        self._items.insert(index, QWidgetItem(w))
        self.invalidate()

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do_layout(QRect(0, 0, w, 0), dry=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, dry=False)

    def sizeHint(self):
        # preferred = everything on one line
        m = self.contentsMargins()
        vis = [it for it in self._items if not it.isEmpty()]
        w = sum(it.sizeHint().width() for it in vis) + self._h * max(0, len(vis) - 1)
        h = max((it.sizeHint().height() for it in vis), default=0)
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def minimumSize(self):
        # minimum = the widest single item (everything else wraps)
        m = self.contentsMargins()
        s = QSize()
        for it in self._items:
            if not it.isEmpty():
                s = s.expandedTo(it.minimumSize()).expandedTo(QSize(it.sizeHint().width(), 0))
        return QSize(s.width() + m.left() + m.right(), s.height() + m.top() + m.bottom())

    def _do_layout(self, rect, dry):
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = r.x(), r.y(), 0
        line = []

        def flush(line, y, line_h):
            if not line or dry:
                return
            used = line[-1][1].x() + line[-1][1].width() - r.x()
            off = (r.width() - used) // 2 if self._center else 0
            for it, g in line:
                g.translate(off, (line_h - g.height()) // 2)
                it.setGeometry(g)

        for it in self._items:
            if it.isEmpty():
                continue
            hint = it.sizeHint()
            iw = min(hint.width(), r.width()) if r.width() > 0 else hint.width()
            if line and x + iw > r.right() + 1:
                flush(line, y, line_h)
                line = []
                x = r.x()
                y += line_h + self._v
                line_h = 0
            line.append((it, QRect(QPoint(x, y), QSize(iw, hint.height()))))
            x += iw + self._h
            line_h = max(line_h, hint.height())
        flush(line, y, line_h)
        return y + line_h - rect.y() + m.bottom()


def flow_row(*widgets, spacing: int = 6, center: bool = False) -> QWidget:
    """A widget whose children wrap instead of being clipped (action rows, toggle rows, chips)."""
    host = QWidget()
    host.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
    fl = FlowLayout(host, spacing=spacing, center=center)
    for w in widgets:
        if w is not None:
            fl.addWidget(w)
    host.flow = fl
    return host


def hgroup(*widgets, spacing: int = 6) -> QWidget:
    """Keeps a label and its control together on one line inside a FlowLayout."""
    host = QWidget()
    lay = QHBoxLayout(host)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for w in widgets:
        if isinstance(w, str):
            lab = QLabel(w)
            lab.setStyleSheet(f"color:{TEXT_SECONDARY};font-size:11px;")
            lay.addWidget(lab)
        elif w is not None:
            lay.addWidget(w)
    host.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    return host


class FormGrid(QWidget):
    """Two-column settings form: label column (~35 %, never wider than the longest label) and a
    control column that fills the rest, so every control shares one left and one right edge.
    Narrower than FORM_STACK_W it stacks each label above its control (no horizontal overflow)."""

    def __init__(self, rows=(), parent=None, stack_w: int = FORM_STACK_W):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._stack_w = stack_w
        self._g = QGridLayout(self)
        self._g.setContentsMargins(0, 0, 0, 0)
        self._g.setHorizontalSpacing(14)
        self._g.setVerticalSpacing(8)
        # let the parent shrink this below the two-column minimum so resizeEvent can stack rows
        self._g.setSizeConstraint(QLayout.SetNoConstraint)
        self._rows = []
        self._stacked = None
        for text, ctl in rows:
            self.add_row(text, ctl, _relayout=False)
        self._relayout(False, force=True)

    def add_row(self, text, ctl, _relayout=True):
        if isinstance(text, tuple) and len(text) == 2:
            ic_name, lbl_txt = text
            from .tlicons import ui_pixmap
            row_w = QWidget()
            row_w.setMinimumWidth(0)
            row_w.setStyleSheet("background:transparent;border:none;")
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(7)
            ic_l = QLabel()
            ic_l.setPixmap(ui_pixmap(ic_name, "#9AA8B8", 15))
            ic_l.setFixedSize(16, 16)
            ic_l.setAlignment(Qt.AlignCenter)
            tx_l = QLabel(str(lbl_txt))
            tx_l.setWordWrap(True)
            tx_l.setMinimumWidth(0)
            rl.addWidget(ic_l, 0, Qt.AlignVCenter)
            rl.addWidget(tx_l, 1, Qt.AlignVCenter)
            row_w._tx_lbl = tx_l
            lbl = row_w
        elif isinstance(text, QWidget):
            lbl = text
        else:
            lbl = QLabel(str(text))
            lbl.setWordWrap(True)
            lbl.setMinimumWidth(0)
        if isinstance(ctl, QWidget):
            ctl.setMinimumWidth(0)
            pol = ctl.sizePolicy()
            ctl.setSizePolicy(QSizePolicy.Expanding, pol.verticalPolicy())
            if isinstance(ctl, QComboBox):
                ctl.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                ctl.setMinimumContentsLength(4)
        self._rows.append((lbl, ctl))
        if _relayout:
            self._relayout(self._stacked, force=True)
        return lbl

    def _relayout(self, stacked, force=False):
        if stacked == self._stacked and not force:
            return
        self._stacked = stacked
        g = self._g
        for lbl, ctl in self._rows:
            g.removeWidget(lbl)
            g.removeWidget(ctl)
        for c in range(2):
            g.setColumnStretch(c, 0)
            g.setColumnMinimumWidth(c, 0)
        for lbl, _ in self._rows:
            _wlbl = getattr(lbl, "_tx_lbl", lbl)
            if hasattr(_wlbl, "setWordWrap"):
                _wlbl.setWordWrap(not stacked)
        if stacked:
            for i, (lbl, ctl) in enumerate(self._rows):
                g.addWidget(lbl, i * 2, 0, 1, 2, Qt.AlignLeft | Qt.AlignBottom)
                g.addWidget(ctl, i * 2 + 1, 0, 1, 2)
            g.setColumnStretch(0, 1)
        else:
            for i, (lbl, ctl) in enumerate(self._rows):
                g.addWidget(lbl, i, 0, Qt.AlignLeft | Qt.AlignVCenter)
                g.addWidget(ctl, i, 1)
            g.setColumnStretch(1, 1)
        self._fit_label_col()

    def _fit_label_col(self):
        if self._stacked or not self._rows:
            return
        want = max(
            (l._tx_lbl.fontMetrics().horizontalAdvance(l._tx_lbl.text()) + 24)
            if hasattr(l, "_tx_lbl") else l.fontMetrics().horizontalAdvance(l.text())
            for l, _ in self._rows
        ) + 6
        self._g.setColumnMinimumWidth(0, int(min(want, max(90, self.width() * 0.35))))

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout(self.width() < self._stack_w)
        self._fit_label_col()


GRID_SIZE_BTN_CSS = (
    f"QPushButton{{background:{BG_INPUT};color:{TEXT_SECONDARY};border:1px solid {BORDER};border-radius:5px;"
    f"font-size:11px;font-weight:700;padding:0;}}"
    f"QPushButton:hover{{color:#ffffff;border-color:{BORDER_HOVER};}}"
    f"QPushButton:checked{{background:{ACCENT_GREEN};color:{ACCENT_GREEN_DARK};border-color:{ACCENT_GREEN};}}"
)


class LibraryHeader(QWidget):
    """The single header every asset library uses (Audio, Sounds, Text, Stickers, Transitions, Effects).

    Row 1  title ............................ primary actions (Import / Add)
    Row 2  one-line description (wraps only when the panel is narrow)
    Row 3  toolbar that WRAPS instead of clipping: search · favorites · section filters · sort · reset · S/M/L

    Category navigation lives only in the library's left sidebar; this header has no category chips."""

    search_changed = Signal(str)
    fav_toggled = Signal(bool)
    sort_changed = Signal(str)
    reset_usage_requested = Signal()
    grid_size_changed = Signal(str)

    def __init__(self, title: str, subtitle: str, search_ph: str = "Search...", grid_sz: str = "md",
                 sort_options=None, reset_tip: str = "Reset usage history for this library", parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        self.title_lbl = QLabel(title)
        self.title_lbl.setStyleSheet(f"font-size:16px;font-weight:700;color:{TEXT_PRIMARY};")
        self.title_lbl.setMinimumWidth(0)
        top.addWidget(self.title_lbl, 1)
        self.actions_layout = QHBoxLayout()
        self.actions_layout.setSpacing(6)
        top.addLayout(self.actions_layout)
        v.addLayout(top)

        self.sub_lbl = QLabel(subtitle)
        self.sub_lbl.setStyleSheet(f"font-size:11px;color:{TEXT_SECONDARY};")
        self.sub_lbl.setWordWrap(True)
        self.sub_lbl.setVisible(bool(subtitle))
        v.addWidget(self.sub_lbl)

        bar = QWidget()
        self.toolbar = FlowLayout(bar, spacing=6, v_spacing=6)
        self.search_in = QLineEdit()
        self.search_in.setPlaceholderText("🔍  " + search_ph)
        self.search_in.setFixedSize(190, INPUT_H)
        self.search_in.setClearButtonEnabled(True)
        self.fav_btn = QPushButton("★  Favorites")
        self.fav_btn.setCheckable(True)
        self.fav_btn.setFixedHeight(INPUT_H)
        self.fav_btn.setCursor(Qt.PointingHandCursor)
        self.fav_btn.setStyleSheet(fav_btn_css())
        self.fav_btn.setToolTip("Show only favorites")
        self.toolbar.addWidget(self.search_in)
        self.toolbar.addWidget(self.fav_btn)

        if sort_options is None:
            from .usage_tracker import SORT_OPTIONS as sort_options
        self.sort_box = QComboBox()
        for sk, snm in sort_options:
            self.sort_box.addItem(snm, sk)
        self.sort_box.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.sort_box.setFixedHeight(INPUT_H)
        self.sort_box.setStyleSheet(sort_combo_css())
        self.sort_box.setToolTip("Sort order")
        self.sort_box.currentIndexChanged.connect(lambda _i: self.sort_changed.emit(self.sort_box.currentData() or "most_used"))
        self.reset_usage_btn = QPushButton("↺")
        self.reset_usage_btn.setFixedSize(INPUT_H, INPUT_H)
        self.reset_usage_btn.setToolTip(reset_tip)
        self.reset_usage_btn.setCursor(Qt.PointingHandCursor)
        self.reset_usage_btn.setStyleSheet(icon_btn_css(INPUT_H))
        self.reset_usage_btn.clicked.connect(self.reset_usage_requested.emit)
        self._sort_group = hgroup(self.sort_box, self.reset_usage_btn)
        self.toolbar.addWidget(self._sort_group)

        self.size_group = QButtonGroup(self)
        self.size_btns = {}
        sz_host = QWidget()
        sz_l = QHBoxLayout(sz_host)
        sz_l.setContentsMargins(0, 0, 0, 0)
        sz_l.setSpacing(3)
        for sz_k, sz_lbl, tip in (("sm", "S", "Small cards"), ("md", "M", "Medium cards"), ("lg", "L", "Large cards")):
            gb = QPushButton(sz_lbl)
            gb.setCheckable(True)
            gb.setFixedSize(26, INPUT_H)
            gb.setChecked(sz_k == grid_sz)
            gb.setToolTip("Grid size: " + tip)
            gb.setCursor(Qt.PointingHandCursor)
            gb.setStyleSheet(GRID_SIZE_BTN_CSS)
            gb.clicked.connect(lambda _=False, s=sz_k: self.grid_size_changed.emit(s))
            self.size_group.addButton(gb)
            self.size_btns[sz_k] = gb
            sz_l.addWidget(gb)
        sz_host.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._size_host = sz_host
        self.toolbar.addWidget(sz_host)
        v.addWidget(bar)

        self.search_in.textChanged.connect(self.search_changed.emit)
        self.fav_btn.toggled.connect(self.fav_toggled.emit)

    def add_action(self, w: QWidget):
        """Primary section action (Import / Add) at the right of the title row."""
        if isinstance(w, QPushButton):
            w.setFixedHeight(INPUT_H)
            w.setCursor(Qt.PointingHandCursor)
        self.actions_layout.addWidget(w)
        return w

    def add_tool(self, w: QWidget):
        """Section-specific filter / toggle, placed in the wrapping toolbar before the sort group."""
        self.toolbar.insertWidget(self.toolbar.indexOf(self._sort_group), w)
        return w


class ResponsiveToolButtons(QObject):
    """Event filter: shows tool buttons as icon + text when the row fits in `host`, and switches them
    to icon-only (label kept as tooltip and accessible name) when it would overflow. Used by the
    top section tabs so all 12 sections stay reachable without a horizontal scrollbar."""

    def __init__(self, host: QWidget, buttons, full_style=Qt.ToolButtonTextUnderIcon, spare: int = 12):
        super().__init__(host)
        self._host = host
        self._btns = list(buttons)
        self._full = full_style
        self._spare = spare
        self._full_w = None
        self.compact = False
        for b in self._btns:
            b.setToolTip(b.toolTip() or b.text())
            b.setAccessibleName(b.text())
        host.installEventFilter(self)

    _SMALL_CSS = "QToolButton{font-size:9.5px;padding:2px 1px;}"

    def _texts(self, b):
        full = b.property("fullText") or b.text()
        if not b.property("fullText"):
            b.setProperty("fullText", full)
        return full, (b.property("shortText") or full)

    def _measure(self, tier):
        total = 0
        for b in self._btns:
            st, css, txt = b.toolButtonStyle(), b.styleSheet(), b.text()
            full, short = self._texts(b)
            b.setToolButtonStyle(self._full)
            b.setStyleSheet(self._SMALL_CSS if tier else "")
            b.setText(short if tier == 2 else full)
            total += b.sizeHint().width() + 3
            b.setToolButtonStyle(st)
            b.setStyleSheet(css)
            b.setText(txt)
        return total + self._spare

    def _measure_full(self):
        return self._measure(0)

    def apply(self, width: int):
        # Steps instead of jumping straight to bare icons: full labels, smaller labels, short labels,
        # and icons only when even short labels cannot fit (unlabeled icons were hard to tell apart).
        if self._full_w is None:
            self._full_w = self._measure(0)
            self._small_w = self._measure(1)
            self._short_w = self._measure(2)
        tier = 0 if width >= self._full_w else (1 if width >= self._small_w else (2 if width >= self._short_w else 3))
        if tier == getattr(self, "_tier", None):
            return
        self._tier = tier
        self.compact = tier == 3
        for b in self._btns:
            full, short = self._texts(b)
            b.setText(short if tier == 2 else full)
            b.setToolButtonStyle(Qt.ToolButtonIconOnly if tier == 3 else self._full)
            b.setStyleSheet(self._SMALL_CSS if tier in (1, 2) else "")

    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent
        if obj is self._host and ev.type() in (QEvent.Resize, QEvent.Show):
            self.apply(self._host.width())
        return False


def _scroll_area_cls():
    from PySide6.QtWidgets import QScrollArea

    class ScrollPage(QScrollArea):
        """Vertical-only scroll container for a page / Details tab. It reports the page's real minimum
        WIDTH (so the splitter can never squeeze it into clipping) but only a small minimum HEIGHT, so a
        tall page scrolls instead of forcing the whole editor taller than a 768 px screen."""

        def __init__(self, inner: QWidget):
            super().__init__()
            from PySide6.QtWidgets import QFrame
            # sized manually: the page fills the viewport and only grows past it when the viewport is
            # smaller than the page's real MINIMUM height (QScrollArea's own resizing uses the
            # preferred height-for-width, which made pages scroll although they fit)
            self.setWidgetResizable(False)
            self.setFrameShape(QFrame.NoFrame)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.setWidget(inner)
            self.inner = inner
            inner.installEventFilter(self)

        def _min_h(self, w):
            inner = self.widget()
            lay = inner.layout() if inner is not None else None
            if lay is None:
                return inner.minimumSizeHint().height() if inner is not None else 0
            # Pages that already own an internal QScrollArea (e.g. Auto Captions with fixed header +
            # scrollable settings + fixed progress bar + fixed bottom buttons) must not be expanded
            # past their real minimum height, or the fixed footer gets pushed below the viewport.
            if inner.findChildren(QScrollArea):
                return lay.minimumSize().height()
            if lay.hasHeightForWidth():
                return lay.minimumHeightForWidth(w)
            return lay.minimumSize().height()

        def _fit(self):
            inner = self.widget()
            if inner is None:
                return
            vw = self.viewport().width()
            vh = self.viewport().height()
            mh = self._min_h(vw)
            if mh > vh:  # the vertical scrollbar takes width: recompute for the narrower viewport
                vw = max(0, self.width() - self.verticalScrollBar().sizeHint().width())
                mh = self._min_h(vw)
            inner.resize(vw, max(vh, mh))

        def resizeEvent(self, e):
            super().resizeEvent(e)
            self._fit()

        def eventFilter(self, obj, ev):
            from PySide6.QtCore import QEvent
            if obj is self.widget() and ev.type() == QEvent.LayoutRequest:
                self._fit()
            return super().eventFilter(obj, ev)

        def minimumSizeHint(self):
            w = self.widget().minimumSizeHint().width() if self.widget() is not None else 0
            return QSize(w + self.verticalScrollBar().sizeHint().width(), 80)

        def sizeHint(self):
            s = self.widget().sizeHint() if self.widget() is not None else QSize(0, 0)
            return QSize(s.width() + self.verticalScrollBar().sizeHint().width(), s.height())

    return ScrollPage


def scroll_page(w: QWidget) -> QWidget:
    return _scroll_area_cls()(w)


def scroll_tab(w: QWidget) -> QWidget:
    """Wraps a Details-panel tab in a vertical-only ScrollPage so a tall tab never forces the whole
    editor taller than the screen (horizontal scrolling stays off: contents must fit the width)."""
    from PySide6.QtWidgets import QAbstractScrollArea, QScrollArea
    if isinstance(w, QScrollArea) and w.widget() is not None and not hasattr(w, "inner"):
        # a plain QScrollArea reports a tiny minimum width, so the panel could squeeze its content into
        # clipping; re-host the content in a ScrollPage, which reports the real minimum width
        return scroll_page(w.takeWidget())
    if isinstance(w, QAbstractScrollArea):
        w.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return w
    return scroll_page(w)


def elide_text(font, text: str, width) -> str:
    """Card labels: 'Full Screen Music Vi…' instead of a name cut off on both sides."""
    from PySide6.QtGui import QFontMetrics
    return QFontMetrics(font).elidedText(str(text), Qt.ElideRight, max(0, int(width)))


def paint_card_frame(p, r, sel: bool, hov: bool):
    """The one asset-card frame used by every library grid (Transitions, Effects, Audio, Sounds, Text,
    Stickers): raised charcoal card with a soft top-light gradient, hairline border, calm hover
    (lighter surface + brighter edge, no neon) and a clear 2 px green border when selected."""
    from PySide6.QtGui import QColor, QLinearGradient, QPen
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    if sel:
        g.setColorAt(0, QColor("#1B3324"))
        g.setColorAt(1, QColor("#152A1D"))
        pen = QPen(QColor(ACCENT_GREEN), 2.0)
    elif hov:
        g.setColorAt(0, QColor("#222A33"))
        g.setColorAt(1, QColor("#1B2128"))
        pen = QPen(QColor("#45525F"), 1.0)
    else:
        g.setColorAt(0, QColor("#1A2027"))
        g.setColorAt(1, QColor("#161B21"))
        pen = QPen(QColor(BORDER), 1.0)
    p.setBrush(g)
    p.setPen(pen)
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5) if sel else r, 7.0, 7.0)
