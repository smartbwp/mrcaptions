"""Colour themes for the editor: every section gets its own shade (timeline darkest, panels a little lighter)
and a chosen accent colour. A theme does not change any layout or feature; it only changes colours.

How it works: the UI is styled with Qt style sheets written in many places with fixed hex colours. A theme
re-colours the known UI colours (dark greys and the brand greens listed in _UI_COLOURS) as the sheets are set,
re-colours the shared tokens in design_system, and adds a short sheet that gives each section its own shade.
Colours the user picks for captions are never in that list, so their swatches keep their real colour."""
from __future__ import annotations

import colorsys
import re

DEFAULT = "graphite"

# section shades: app (window), top (header bar), left (media / effects panel), player, right (properties),
# tl (timeline), bar (timeline toolbar), lane / lane2 (timeline tracks), line (dividers)
_LEVELS = {"app": 0.050, "top": 0.095, "left": 0.195, "right": 0.160, "player": 0.028, "tl": 0.062,
           "bar": 0.120, "lane": 0.074, "lane2": 0.090, "line": 0.235}

THEMES = {
    "classic": {"name": "Classic"},
    "graphite": {"name": "Graphite", "tint": (0.62, 0.05), "accent": "#3EA76A"},
    "slate": {"name": "Slate", "tint": (0.60, 0.18), "accent": "#2FB56E"},
    "midnight": {"name": "Midnight Blue", "tint": (0.62, 0.32), "accent": "#3B82F6"},
    "purple": {"name": "Studio Purple", "tint": (0.73, 0.16), "accent": "#8B5CF6"},
    "teal": {"name": "Ocean Teal", "tint": (0.52, 0.16), "accent": "#14B8A6"},
    "sunset": {"name": "Sunset", "tint": (0.07, 0.07), "accent": "#F97316"},
    "black": {"name": "Pure Black", "tint": (0.0, 0.0), "scale": 0.75, "accent": "#22C55E", "levels": 0.65},
    "soft": {"name": "Soft Gray", "tint": (0.60, 0.06), "scale": 1.2, "lift": 0.05, "accent": "#34C77B", "levels": 1.35},
}


def _sections(t):
    k = t.get("levels", 1.0)
    h, sat = t["tint"]
    return {name: "#" + _hex(h, lv * k if name != "line" else lv * (0.8 + 0.2 * k), sat) for name, lv in _LEVELS.items()}


# Fixed UI colours (dark greys and the brand greens) used in the app's style sheets. Only these are re-coloured.
_UI_COLOURS = frozenset((
    "000000", "04240F", "042611", "052210", "052611", "052E16", "06130A", "062612", "083B1A", "090B0E",
    "0B0D10", "0B0D11", "0B0E10", "0C6B2A", "0D0D0D", "0E1315", "0F1115", "101010", "101318", "101416",
    "102B18", "102B1B", "111318", "11141B", "121212", "121519", "12151B", "12181B", "121A18", "12261C",
    "123D27", "13161B", "13161C", "13171E", "13171F", "13201B", "13251B", "141414", "14171A", "14171D",
    "14181E", "141821", "141B15", "142B1E", "143B25", "143D26", "143F27", "151515", "15191C", "15191D",
    "151922", "151F1C", "15211E", "152A1D", "153624", "15803D", "161A20", "161A21", "161B21", "161B22",
    "161B23", "163B21", "164A30", "165C32", "171A1F", "171A20", "174B30", "181818", "181C20", "181D24",
    "181D25", "181E27", "18281C", "185235", "191E24", "192B25", "1A1A1A", "1A1F26", "1A2027", "1A212B",
    "1A2B25", "1B1B1B", "1B1E1C", "1B2128", "1B212A", "1B212C", "1B2C22", "1B3324", "1C1B12", "1C1F1D",
    "1C2125", "1C222B", "1C2B20", "1D2229", "1D2327", "1D2430", "1D2530", "1E1E1E", "1E2328", "1E2329",
    "1E242E", "1E252F", "1E3D31", "1E6B3A", "1F2530", "1F262E", "1F2822", "1F2A1D", "20252B", "20262E",
    "202630", "202733", "202834", "212623", "21262E", "212731", "222222", "22252B", "222825", "222830",
    "222832", "222A23", "222A33", "222A36", "222B2E", "222B36", "22543D", "232926", "232933", "232B35",
    "232B38", "232B39", "242B33", "242B35", "242C36", "24482F", "252A30", "252B33", "252C34", "252D37",
    "252D38", "253A2E", "262B34", "262E2A", "262E3A", "26303F", "27272A", "272C29", "285D49", "293442",
    "2A2A2A", "2A313A", "2A313C", "2A323C", "2A333E", "2A3342", "2A3544", "2A7148", "2B2A1A", "2B2B2B",
    "2B312D", "2B3136", "2B333D", "2B3542", "2B764A", "2C353F", "2C3540", "2C3644", "2C3746", "2D332F",
    "2D3745", "2D3748", "2D3847", "2E3846", "2E3947", "2E7A45", "2F2F2F", "2F7F50", "30373D", "303943",
    "303A35", "313C4A", "328755", "334155", "338B58", "343A40", "343B37", "343D47", "344152", "348E5A",
    "358F5A", "364354", "36935D", "374151", "37935D", "384658", "39475A", "399A61", "3A3A3A", "3A3F47",
    "3A4654", "3A9B62", "3A9C63", "3A9C71", "3B4755", "3B4758", "3BA166", "3C4B5E", "3CA166", "3D4C60",
    "3DA468", "3DA568", "3E4856", "3EA76A", "3F3F46", "3F4B43", "3FAF6E", "414F61", "41AF6E", "41B170",
    "42B371", "44505E", "44B774", "44B975", "45525F", "45556B", "46576D", "475569", "4A4A4A", "4A525C",
    "4ABC7A", "4B5563", "4BBC7A", "4DBD7C", "51BF7F", "53BF80", "54C081", "5A6470", "5AC285", "5B6F8A",
    "5DC387", "62C58B", "68C78F", "6B7773", "73CB98", "83D1A4", "85D2A5", "8AD4A9",
))

_REF = "#3EA76A"  # brand green the accent shades are built around
_HEX = re.compile(r"#([0-9A-Fa-f]{6})\b")
_RGBA = re.compile(r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,")
_active = None


def _hls(h):
    return colorsys.rgb_to_hls(int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255)


def _hex(h, l, s):
    r, g, b = colorsys.hls_to_rgb(h % 1.0, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))
    return "%02X%02X%02X" % (round(r * 255), round(g * 255), round(b * 255))


def _map_rgb(t, hx, force=False):
    """New colour for one UI colour (6 hex digits, no #), or None to keep it."""
    if not force and hx.upper() not in _UI_COLOURS:
        return None
    h, l, s = _hls(hx)
    if 0.28 < h < 0.47 and s >= 0.25:  # brand green family -> accent family
        h0, l0, s0 = _hls(_REF[1:])
        ha, la, sa = _hls(t["accent"][1:])
        nl = l * la / l0 if l <= l0 else 1 - (1 - l) * (1 - la) / (1 - l0)
        return _hex(ha + (h - h0), nl, s * sa / s0)
    if s < 0.45 and l < 0.25:  # dark grey -> theme grey
        th, ts = t["tint"]
        return _hex(th, l * t.get("scale", 1.0) + t.get("lift", 0.0), ts)
    return None


def remap(css):
    """Style sheet text with the UI colours changed to the active theme's colours."""
    t = _active
    if not t or not css or "sec" not in t:
        return css

    def one(m):
        n = _map_rgb(t, m.group(1))
        return "#" + n if n else m.group(0)

    def rgba(m):
        hx = "%02X%02X%02X" % tuple(int(m.group(i)) for i in (1, 2, 3))
        h, l, s = _hls(hx)
        if not (0.28 < h < 0.47 and s >= 0.25):
            return m.group(0)
        n = _map_rgb(t, hx, force=True)
        return "rgba(%d, %d, %d," % (int(n[0:2], 16), int(n[2:4], 16), int(n[4:6], 16))
    return _RGBA.sub(rgba, _HEX.sub(one, css))


def color(c):
    """One colour string ("#RRGGBB") in the active theme."""
    return remap(c) if isinstance(c, str) else c


def section_qss():
    t = _active
    if not t or "sec" not in t:
        return ""
    s = t["sec"]
    return f"""
QMainWindow, QDialog {{ background: {s['app']}; }}
QWidget#topHeaderBar {{ background: {s['top']}; border-bottom: 1px solid {s['line']}; }}
QFrame#panelLeft {{ background: {s['left']}; border: 1px solid {s['line']}; }}
QFrame#panelPlayer {{ background: {s['player']}; border: 1px solid {s['line']}; }}
QWidget#playerHdr {{ background: {s['player']}; border-bottom: 1px solid {s['line']}; }}
QFrame#panelDetails {{ background: {s['right']}; border: 1px solid {s['line']}; }}
QFrame#panelTimeline {{ background: {s['tl']}; border: 1px solid {s['line']}; }}
QFrame#panel {{ background: {s['left']}; border: 1px solid {s['line']}; }}
QFrame#panelLeft, QFrame#panelPlayer, QFrame#panelDetails, QFrame#panelTimeline {{ border-radius: 8px; }}
QSplitter::handle {{ background: {s['app']}; }}
QSplitter::handle:hover {{ background: {t.get('accent', '#3EA76A')}; }}
QLabel#time {{ color: {t.get('accent', '#3EA76A')}; }}
"""


def _patch_tokens(t):
    from . import design_system as DS
    for k, v in list(vars(DS).items()):
        if k.isupper() and isinstance(v, str) and v.startswith("#") and len(v) == 7:
            setattr(DS, k, color(v))
    s = t["sec"]
    for k, v in (("TL_BG", s["tl"]), ("TL_HEAD_BG", s["bar"]), ("TL_LANE", s["lane"]), ("TL_LANE_ALT", s["lane2"]),
                 ("TL_LANE_LINE", s["line"]), ("TL_RULER_TOP", s["bar"]), ("TL_RULER_BOTTOM", s["tl"]),
                 ("BG_PLAYER", s["player"]), ("BG_TIMELINE", s["tl"]), ("BG_LIBRARY", s["left"]),
                 ("BG_DETAILS", s["right"]), ("BG_PRIMARY", s["app"])):
        setattr(DS, k, v)


def install(theme_id):
    """Turn on a theme before any window is built. Returns the extra style sheet to add at the end of the
    app's sheet (empty for the Classic look). Safe to call once per start."""
    global _active
    t = THEMES.get(theme_id or DEFAULT) or THEMES[DEFAULT]
    if "tint" not in t:
        _active = None
        return ""
    t.setdefault("sec", _sections(t))
    _active = t
    _patch_tokens(t)
    from PySide6.QtWidgets import QWidget
    if not getattr(QWidget.setStyleSheet, "_mrc_theme", False):
        orig = QWidget.setStyleSheet

        def set_sheet(self, css, _orig=orig):
            _orig(self, remap(css))
        set_sheet._mrc_theme = True
        QWidget.setStyleSheet = set_sheet
    return section_qss()


def active_id():
    for k, v in THEMES.items():
        if v is _active:
            return k
    return DEFAULT
