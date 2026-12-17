"""MrCaptions – AI Documentary Visual Style & Layered Composition Engine.

Builds REAL, multi-layer, keyframe-animated documentary compositions directly on the
existing MrCaptions timeline (`win.clips`, `win.aclips` V2..V6+, `win.ov["layers"]`, SFX track)
so every element is independently selectable/editable AND renders identically in preview & FFmpeg export.
"""
from __future__ import annotations

import copy
import math
import os
import re
import time
import uuid

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontDatabase, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient,
)

from . import cinematic_engine as CE
from . import media
from . import motion as M
from . import sequence as Q
from . import transitions as TR
from .paths import ASSETS, FONTS, USERDATA

_DOC_FONT_FAMILY = ""


def _doc_font(size: int, bold: bool = True) -> QFont:
    global _DOC_FONT_FAMILY
    if not _DOC_FONT_FAMILY and os.path.isdir(FONTS):
        for fn in sorted(os.listdir(FONTS)):
            if fn.lower().endswith((".ttf", ".otf")) and any(k in fn.lower() for k in ("montserrat", "inter", "roboto", "bebas", "poppins", "arial", "noto")):
                fid = QFontDatabase.addApplicationFont(os.path.join(FONTS, fn))
                fams = QFontDatabase.applicationFontFamilies(fid)
                if fams:
                    _DOC_FONT_FAMILY = fams[0]
                    break
    f = QFont(_DOC_FONT_FAMILY or "Segoe UI", size, QFont.Bold if bold else QFont.Normal)
    return f

# ============================================================================
# 1. 10 DOCUMENTARY VISUAL STYLE PACKS (REAL LAYERED COMPOSITIONS)
# ============================================================================
DOC_STYLE_PACKS = [
    {
        "id": "crime_investigation",
        "name": "01 · Crime Investigation",
        "niche": "Crime · True Crime · Evidence",
        "desc": "Dark evidence wall, pinned suspect photos, animated red strings, pushpins, red marker circles & case labels.",
        "accent": "#EF4444",
        "compositions": ["investigation_board", "suspect_reveal", "digital_evidence"],
        "camera_move": "slow_suspense_zoom",
        "transition": "match_cut",
        "grade": {"br": -0.07, "ct": 1.22, "sat": 0.74, "temp": -0.18, "vig": 0.50},
        "sfx_tags": ["whoosh", "hit", "click"],
    },
    {
        "id": "historical_archive",
        "name": "02 · Historical Archive",
        "niche": "History · Archival · Heritage",
        "desc": "Aged vintage newspaper cutouts, red marker highlights, archival photo frames & animated historical timeline.",
        "accent": "#EAB308",
        "compositions": ["newspaper_investigation", "timeline_investigation"],
        "camera_move": "dolly_in",
        "transition": "film_dissolve",
        "grade": {"br": -0.02, "ct": 1.14, "sat": 0.68, "temp": 0.32, "vig": 0.42},
        "sfx_tags": ["whoosh", "pop", "click"],
    },
    {
        "id": "geopolitical",
        "name": "03 · Geopolitical",
        "niche": "World Affairs · Borders · Maps",
        "desc": "Tactical world map canvas, highlighted regions, animated route arrows, borders & political dossier cards.",
        "accent": "#38BDF8",
        "compositions": ["geopolitical_map", "newspaper_investigation"],
        "camera_move": "aerial_reveal",
        "transition": "smooth_camera_match",
        "grade": {"br": -0.04, "ct": 1.18, "sat": 0.88, "temp": -0.22, "vig": 0.35},
        "sfx_tags": ["whoosh", "click", "pop"],
    },
    {
        "id": "mystery_conspiracy",
        "name": "04 · Mystery & Conspiracy",
        "niche": "Unsolved · Classified · Secrets",
        "desc": "Classified redacted documents, surveillance digital evidence cards, evidence board & suspense camera drift.",
        "accent": "#8B5CF6",
        "compositions": ["digital_evidence", "investigation_board", "suspect_reveal"],
        "camera_move": "subtle_drift",
        "transition": "blur_reveal",
        "grade": {"br": -0.10, "ct": 1.24, "sat": 0.66, "temp": -0.30, "vig": 0.60},
        "sfx_tags": ["riser", "whoosh", "click"],
    },
    {
        "id": "financial_investigation",
        "name": "05 · Financial Investigation",
        "niche": "Finance · Markets · Scams",
        "desc": "Animated financial bar & trend charts, currency callouts, newspaper clippings & data comparison cards.",
        "accent": "#22C55E",
        "compositions": ["financial_investigation", "newspaper_investigation"],
        "camera_move": "push_in",
        "transition": "cross_dissolve",
        "grade": {"br": 0.00, "ct": 1.16, "sat": 0.96, "temp": -0.08, "vig": 0.25},
        "sfx_tags": ["cash", "click", "whoosh"],
    },
    {
        "id": "science_technology",
        "name": "06 · Science & Technology",
        "niche": "Tech · Space · Diagrams",
        "desc": "Technical blueprint grid, animated orbital/system diagrams, clean callout lines & smooth parallax orbit.",
        "accent": "#06B6D4",
        "compositions": ["science_tech", "timeline_investigation"],
        "camera_move": "orbit_camera",
        "transition": "smooth_zoom",
        "grade": {"br": 0.02, "ct": 1.18, "sat": 1.12, "temp": -0.22, "vig": 0.20},
        "sfx_tags": ["click", "pop", "whoosh"],
    },
    {
        "id": "war_military",
        "name": "07 · War & Military History",
        "niche": "Military · Battles · Strategy",
        "desc": "Tactical war-room map, animated movement routes, archival battle photos, timeline & war dispatches.",
        "accent": "#F97316",
        "compositions": ["geopolitical_map", "timeline_investigation", "newspaper_investigation"],
        "camera_move": "dramatic_push_in",
        "transition": "match_cut",
        "grade": {"br": -0.06, "ct": 1.30, "sat": 0.72, "temp": 0.16, "vig": 0.50},
        "sfx_tags": ["boom", "hit", "whoosh"],
    },
    {
        "id": "biographical_doc",
        "name": "08 · Biographical Documentary",
        "niche": "Biography · Founders · Icons",
        "desc": "Framed hero portraits, life-event timeline with date markers, personal photo cards & warm storytelling glide.",
        "accent": "#F59E0B",
        "compositions": ["suspect_reveal", "timeline_investigation"],
        "camera_move": "dolly_in",
        "transition": "film_dissolve",
        "grade": {"br": 0.00, "ct": 1.14, "sat": 0.94, "temp": 0.18, "vig": 0.32},
        "sfx_tags": ["whoosh", "pop"],
    },
    {
        "id": "political_investigation",
        "name": "09 · Political Investigation",
        "niche": "Politics · Policy · Newsroom",
        "desc": "Newsroom headline cutouts, digital evidence posts, geopolitical maps & side-by-side comparison cards.",
        "accent": "#F43F5E",
        "compositions": ["newspaper_investigation", "geopolitical_map", "digital_evidence"],
        "camera_move": "push_in",
        "transition": "directional_wipe",
        "grade": {"br": -0.02, "ct": 1.18, "sat": 0.84, "temp": -0.10, "vig": 0.28},
        "sfx_tags": ["click", "whoosh", "hit"],
    },
    {
        "id": "cinematic_explainer",
        "name": "10 · Cinematic Explainer",
        "niche": "Vox · Editorial · Modern Docs",
        "desc": "Clean editorial paper layouts, bold visual callouts, animated timeline & crisp modern motion graphics.",
        "accent": "#A855F7",
        "compositions": ["newspaper_investigation", "science_tech", "timeline_investigation"],
        "camera_move": "parallax_camera",
        "transition": "cross_dissolve",
        "grade": {"br": 0.04, "ct": 1.12, "sat": 1.04, "temp": 0.06, "vig": 0.18},
        "sfx_tags": ["pop", "whoosh", "click"],
    },
]
PACK_BY_ID = {p["id"]: p for p in DOC_STYLE_PACKS}

COMPOSITION_TYPES = [
    ("investigation_board",     "A · Crime Investigation Board (Photos, Pins, Red Strings)"),
    ("newspaper_investigation", "B · Newspaper Investigation (Cutouts, Headlines, Red Marker)"),
    ("suspect_reveal",          "C · Suspect / Portrait Reveal (Hero Frame, Redaction, Dossier)"),
    ("digital_evidence",        "D · Digital Evidence (Floating Posts, Timestamps, Tags)"),
    ("timeline_investigation",  "E · Timeline Investigation (Dates, Axis, Event Cards)"),
    ("geopolitical_map",        "F · Geopolitical / War Map (Tactical Grid, Arrows, Callouts)"),
    ("financial_investigation", "G · Financial Investigation (Animated Charts & Reports)"),
    ("science_tech",            "H · Science & Tech Blueprint (Orbital Diagram & Callouts)"),
]

ANIMATION_STYLES = [
    ("paper_drop",   "Paper Drop & Pin Impact"),
    ("slide_in",     "Smooth Editorial Slide In"),
    ("scale_reveal", "Cinematic Scale Reveal"),
    ("rotate_in",    "Tilted Collage Rotate In"),
    ("camera_push",  "Slow Suspense Camera Push"),
    ("glitch_reveal","Classified Glitch / Snap"),
]


# ============================================================================
# 2. TRANSPARENT RGBA GRAPHIC ASSET RENDERER (REAL EDITABLE LAYERS!)
# ============================================================================
def _comp_dir() -> str:
    d = os.path.join(USERDATA, "doc_comps", f"comp_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:5]}")
    os.makedirs(d, exist_ok=True)
    return d


def _draw_wall_backdrop(out_path: str, kind: str, w: int = 1280, h: int = 720) -> str:
    img = QImage(w, h, QImage.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    if kind == "cork_wall":
        grad = QRadialGradient(w * 0.5, h * 0.45, max(w, h) * 0.72)
        grad.setColorAt(0.0, QColor("#4A4032"))
        grad.setColorAt(0.55, QColor("#2D261D"))
        grad.setColorAt(1.0, QColor("#120F0B"))
        p.fillRect(0, 0, w, h, grad)
        p.setPen(QPen(QColor(255, 255, 255, 16), 1.5))
        for y in range(0, h, max(44, h // 9)):
            p.drawLine(0, y, w, y)
        for x in range(0, w, max(72, w // 11)):
            p.drawLine(x, 0, x, h)
    elif kind == "vintage_paper":
        grad = QRadialGradient(w * 0.5, h * 0.5, max(w, h) * 0.72)
        grad.setColorAt(0.0, QColor("#EDE4CE"))
        grad.setColorAt(0.65, QColor("#D5C7A8"))
        grad.setColorAt(1.0, QColor("#8F7E5F"))
        p.fillRect(0, 0, w, h, grad)
        p.setPen(QPen(QColor(80, 68, 50, 32), 1.0))
        for y in range(40, h, 28):
            p.drawLine(30, y, w - 30, y)
    elif kind == "tactical_map":
        grad = QRadialGradient(w * 0.5, h * 0.5, max(w, h) * 0.75)
        grad.setColorAt(0.0, QColor("#162A3E"))
        grad.setColorAt(0.6, QColor("#0D1B2A"))
        grad.setColorAt(1.0, QColor("#050B12"))
        p.fillRect(0, 0, w, h, grad)
        p.setPen(QPen(QColor(95, 182, 242, 34), 1.0))
        for y in range(0, h, 48):
            p.drawLine(0, y, w, y)
        for x in range(0, w, 64):
            p.drawLine(x, 0, x, h)
        # Subtle stylized continents silhouette
        p.setPen(QPen(QColor(95, 182, 242, 90), 1.8))
        p.setBrush(QColor(30, 68, 102, 130))
        for rx, ry, rw, rh in ((0.12, 0.22, 0.22, 0.28), (0.42, 0.18, 0.26, 0.26), (0.48, 0.48, 0.16, 0.30), (0.72, 0.26, 0.20, 0.28)):
            p.drawRoundedRect(QRectF(w * rx, h * ry, w * rw, h * rh), 26, 26)
        # Highlighted focus region glow
        hg = QRadialGradient(w * 0.54, h * 0.32, w * 0.18)
        hg.setColorAt(0.0, QColor(243, 154, 30, 145))
        hg.setColorAt(1.0, QColor(243, 154, 30, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(hg)
        p.drawEllipse(QPointF(w * 0.54, h * 0.32), w * 0.18, w * 0.14)
    elif kind == "cyber_grid":
        grad = QRadialGradient(w * 0.5, h * 0.5, max(w, h) * 0.72)
        grad.setColorAt(0.0, QColor("#182032"))
        grad.setColorAt(0.65, QColor("#0D121D"))
        grad.setColorAt(1.0, QColor("#06080D"))
        p.fillRect(0, 0, w, h, grad)
        p.setPen(QPen(QColor(139, 92, 246, 30), 1.0))
        for y in range(0, h, 40):
            p.drawLine(0, y, w, y)
        for x in range(0, w, 40):
            p.drawLine(x, 0, x, h)
    elif kind == "blueprint":
        grad = QRadialGradient(w * 0.5, h * 0.5, max(w, h) * 0.72)
        grad.setColorAt(0.0, QColor("#0C3559"))
        grad.setColorAt(0.7, QColor("#07223B"))
        grad.setColorAt(1.0, QColor("#03101D"))
        p.fillRect(0, 0, w, h, grad)
        p.setPen(QPen(QColor(56, 189, 248, 38), 1.0))
        for y in range(0, h, 36):
            p.drawLine(0, y, w, y)
        for x in range(0, w, 36):
            p.drawLine(x, 0, x, h)
    else:  # dark_studio / financial_slate
        grad = QRadialGradient(w * 0.5, h * 0.45, max(w, h) * 0.72)
        grad.setColorAt(0.0, QColor("#1F2937"))
        grad.setColorAt(0.65, QColor("#111827"))
        grad.setColorAt(1.0, QColor("#05070B"))
        p.fillRect(0, 0, w, h, grad)
    p.end()
    img.save(out_path, "PNG")
    return out_path


def _draw_evidence_card(out_path: str, title: str, subtitle: str, photo_path: str = "",
                        theme: str = "polaroid", accent: str = "#DC2626", redacted: bool = False) -> str:
    """Render an independent transparent-background evidence/newspaper/digital card PNG."""
    cw, ch = 560, 440
    img = QImage(cw, ch, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    # Drop shadow
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(0, 0, 0, 120))
    p.drawRoundedRect(QRectF(26, 28, cw - 44, ch - 44), 10, 10)

    # Card surface
    if theme == "newspaper":
        bg_c = QColor("#F3EBD8")
        fg_c = QColor("#1C1917")
        border_c = QColor("#A89878")
    elif theme == "digital":
        bg_c = QColor("#111827")
        fg_c = QColor("#F3F4F6")
        border_c = QColor("#374151")
    else:  # polaroid / dossier
        bg_c = QColor("#F5F2EB")
        fg_c = QColor("#18181B")
        border_c = QColor("#D4CFC2")

    card_rect = QRectF(18, 18, cw - 44, ch - 44)
    p.setBrush(bg_c)
    p.setPen(QPen(border_c, 2.0))
    p.drawRoundedRect(card_rect, 8, 8)

    # Photo area (uses user's actual media image when available, or honest labeled placeholder!)
    photo_rect = QRectF(36, 46, cw - 80, 250)
    drawn_photo = False
    if photo_path and os.path.isfile(photo_path):
        src_img = QImage(photo_path)
        if not src_img.isNull():
            scaled = src_img.scaled(int(photo_rect.width()), int(photo_rect.height()),
                                    Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            sx = max(0, (scaled.width() - int(photo_rect.width())) // 2)
            sy = max(0, (scaled.height() - int(photo_rect.height())) // 2)
            p.drawImage(photo_rect, scaled, QRectF(sx, sy, photo_rect.width(), photo_rect.height()))
            drawn_photo = True
    if not drawn_photo:
        p.fillRect(photo_rect, QColor("#27272A" if theme == "digital" else "#2A2622"))
        p.setPen(QColor("#A1A1AA"))
        p.setFont(_doc_font(13, True))
        p.drawText(photo_rect, Qt.AlignCenter, "ADD / REPLACE MEDIA\n(Editable Layer)")

    if redacted:
        # Dramatic black redaction bar across upper-middle of portrait
        p.fillRect(QRectF(photo_rect.left() + 30, photo_rect.top() + 85, photo_rect.width() - 60, 42), QColor("#09090B"))
        p.setPen(QColor("#EF4444"))
        p.setFont(_doc_font(14, True))
        p.drawText(QRectF(photo_rect.left() + 30, photo_rect.top() + 85, photo_rect.width() - 60, 42), Qt.AlignCenter, "REDACTED")

    # Header bar / accent tag
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(accent))
    p.drawRoundedRect(QRectF(36, 22, 160, 18), 4, 4)
    p.setPen(QColor("#FFFFFF"))
    p.setFont(_doc_font(9, True))
    p.drawText(QRectF(36, 22, 160, 18), Qt.AlignCenter, subtitle.upper()[:22])

    # Title text
    p.setPen(fg_c)
    p.setFont(_doc_font(17, True))
    p.drawText(QRectF(36, 308, cw - 80, 48), Qt.AlignLeft | Qt.AlignVCenter, title[:34])

    # Subtle body text lines (editorial texture)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(120, 120, 125, 110))
    p.drawRect(QRectF(36, 362, cw - 120, 8))
    p.drawRect(QRectF(36, 378, cw - 180, 8))

    p.end()
    img.save(out_path, "PNG")
    return out_path


def _draw_strings_and_pins(out_path: str, w: int = 1280, h: int = 720, accent: str = "#DC2626") -> str:
    """Transparent RGBA layer of red pushpins + connecting investigative yarn strings."""
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    pts = [QPointF(w * 0.26, h * 0.34), QPointF(w * 0.50, h * 0.22), QPointF(w * 0.75, h * 0.36), QPointF(w * 0.50, h * 0.54)]
    # Connecting red strings pinned directly into the top of each evidence card
    p.setPen(QPen(QColor(accent), 4.0, Qt.SolidLine, Qt.RoundCap))
    for a, b in ((0, 1), (1, 2), (0, 3), (2, 3), (1, 3)):
        p.drawLine(pts[a], pts[b])
    # 3D-shaded pushpins
    for pt in pts:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 120))
        p.drawEllipse(QPointF(pt.x() + 3, pt.y() + 4), 10, 10)
        p.setBrush(QColor(accent))
        p.drawEllipse(pt, 10, 10)
        p.setBrush(QColor(255, 255, 255, 160))
        p.drawEllipse(QPointF(pt.x() - 3, pt.y() - 3), 3.5, 3.5)
    p.end()
    img.save(out_path, "PNG")
    return out_path


def _draw_marker_circle_and_stamp(out_path: str, stamp_text: str = "CLASSIFIED", accent: str = "#DC2626") -> str:
    """Transparent RGBA red marker highlight circle + bold documentary stamp overlay."""
    w, h = 640, 320
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    # Hand-drawn double red marker ellipse
    p.setPen(QPen(QColor(accent), 7.0, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QRectF(40, 36, w - 80, h - 72))
    p.setPen(QPen(QColor(accent), 3.5))
    p.drawEllipse(QRectF(48, 44, w - 92, h - 84))
    # Tilted stamp badge
    p.save()
    p.translate(w * 0.5, h * 0.5)
    p.rotate(-6.0)
    r_st = QRectF(-190, -38, 380, 76)
    p.setPen(QPen(QColor(accent), 5.0))
    p.setBrush(QColor(20, 10, 10, 150))
    p.drawRoundedRect(r_st, 8, 8)
    p.setPen(QColor("#FCA5A5"))
    p.setFont(_doc_font(28, True))
    p.drawText(r_st, Qt.AlignCenter, stamp_text.upper()[:18])
    p.restore()
    p.end()
    img.save(out_path, "PNG")
    return out_path


def _draw_chart_overlay(out_path: str, title: str = "MARKET IMPACT", accent: str = "#22C55E") -> str:
    """Transparent RGBA animated financial bar/line chart overlay."""
    w, h = 760, 440
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setBrush(QColor(12, 18, 28, 225))
    p.setPen(QPen(QColor(accent), 2.5))
    p.drawRoundedRect(QRectF(14, 14, w - 28, h - 28), 14, 14)
    p.setPen(QColor("#F8FAFC"))
    p.setFont(_doc_font(20, True))
    p.drawText(QRectF(40, 30, w - 80, 38), Qt.AlignLeft, title.upper()[:30])
    # Bars + rising trend line
    vals = [0.28, 0.44, 0.38, 0.62, 0.78, 0.92]
    bw = 72
    pts = []
    for i, v in enumerate(vals):
        bx = 68 + i * 108
        bh = int(v * 250)
        by = 360 - bh
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(accent) if i >= 4 else QColor("#38BDF8"))
        p.drawRoundedRect(QRectF(bx, by, bw, bh), 6, 6)
        pts.append(QPointF(bx + bw * 0.5, by - 14))
    p.setPen(QPen(QColor("#FBBF24"), 4.0))
    for a, b in zip(pts, pts[1:]):
        p.drawLine(a, b)
    for pt in pts:
        p.setBrush(QColor("#FBBF24"))
        p.drawEllipse(pt, 6, 6)
    p.end()
    img.save(out_path, "PNG")
    return out_path


def _draw_timeline_axis(out_path: str, accent: str = "#EAB308") -> str:
    """Transparent RGBA horizontal timeline axis with date nodes."""
    w, h = 1120, 220
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    y_mid = h * 0.52
    p.setPen(QPen(QColor(accent), 6.0, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(60, y_mid), QPointF(w - 60, y_mid))
    labels = ["PHASE 01", "KEY EVENT", "TURNING POINT", "OUTCOME"]
    for i, lbl in enumerate(labels):
        x = 140 + i * 280
        p.setBrush(QColor("#0F172A"))
        p.setPen(QPen(QColor(accent), 5.0))
        p.drawEllipse(QPointF(x, y_mid), 16, 16)
        p.setPen(QColor("#F8FAFC"))
        p.setFont(_doc_font(13, True))
        p.drawText(QRectF(x - 95, y_mid + 26, 190, 32), Qt.AlignCenter, lbl)
    p.end()
    img.save(out_path, "PNG")
    return out_path


def _draw_tactical_arrows(out_path: str, accent: str = "#F39A1E") -> str:
    """Transparent RGBA curved geopolitical route arrows + radar rings."""
    w, h = 1280, 720
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    # Radar rings
    p.setPen(QPen(QColor(accent), 3.0, Qt.DashLine))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(w * 0.55, h * 0.36), 95, 95)
    p.drawEllipse(QPointF(w * 0.55, h * 0.36), 145, 145)
    # Curved route arrow
    path = QPainterPath(QPointF(w * 0.22, h * 0.58))
    path.quadTo(QPointF(w * 0.38, h * 0.18), QPointF(w * 0.55, h * 0.36))
    p.setPen(QPen(QColor(accent), 7.0, Qt.SolidLine, Qt.RoundCap))
    p.drawPath(path)
    p.setBrush(QColor(accent))
    p.setPen(Qt.NoPen)
    p.drawEllipse(QPointF(w * 0.22, h * 0.58), 11, 11)
    p.drawEllipse(QPointF(w * 0.55, h * 0.36), 14, 14)
    p.end()
    img.save(out_path, "PNG")
    return out_path


def _draw_science_diagram(out_path: str, accent: str = "#06B6D4") -> str:
    """Transparent RGBA orbital/technical schematic ring overlay."""
    w, h = 640, 640
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    cx, cy = w * 0.5, h * 0.5
    for rad, dash in ((240, Qt.DashLine), (175, Qt.SolidLine), (105, Qt.DotLine)):
        p.setPen(QPen(QColor(accent), 3.5, dash))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), rad, rad)
    p.setBrush(QColor(accent))
    p.setPen(Qt.NoPen)
    for ang in (0, 75, 160, 245):
        px = cx + math.cos(math.radians(ang)) * 175
        py = cy + math.sin(math.radians(ang)) * 175
        p.drawEllipse(QPointF(px, py), 9, 9)
    p.end()
    img.save(out_path, "PNG")
    return out_path


# ============================================================================
# 3. KEYFRAME ANIMATION BUILDER FOR COMPOSITION LAYERS
# ============================================================================
def _animate_layer(ac: dict, target_x: float, target_y: float, target_s: float, target_r: float,
                   anim_style: str = "paper_drop", entry_d: float = 0.55):
    d = max(0.8, Q.dur(ac))
    ed = min(entry_d, d * 0.35)
    tr = ac.setdefault("tf", dict(M.DEF))
    tr.update({"x": target_x, "y": target_y, "s": target_s, "r": target_r, "o": 1.0})
    kf = {}
    if anim_style == "paper_drop":
        kf["s"] = [[0.0, round(target_s * 1.24, 3), "cinematic"], [ed, round(target_s, 3), "io"], [d, round(target_s * 1.04, 3), "lin"]]
        kf["y"] = [[0.0, round(target_y - 0.14, 4), "cinematic"], [ed, round(target_y, 4), "lin"], [d, round(target_y, 4), "lin"]]
        kf["x"] = [[0.0, round(target_x, 4), "lin"], [d, round(target_x, 4), "lin"]]
        kf["r"] = [[0.0, round(target_r - 6.0, 2), "cinematic"], [ed, round(target_r, 2), "io"], [d, round(target_r + 1.2, 2), "lin"]]
        kf["o"] = [[0.0, 0.0, "out"], [min(0.25, ed), 1.0, "lin"], [d, 1.0, "lin"]]
    elif anim_style == "slide_in":
        side = -0.35 if target_x <= 0 else 0.35
        kf["x"] = [[0.0, round(target_x + side, 4), "cinematic"], [ed, round(target_x, 4), "io"], [d, round(target_x, 4), "lin"]]
        kf["y"] = [[0.0, round(target_y, 4), "lin"], [d, round(target_y, 4), "lin"]]
        kf["s"] = [[0.0, round(target_s, 3), "io"], [d, round(target_s * 1.05, 3), "lin"]]
        kf["r"] = [[0.0, round(target_r, 2), "lin"], [d, round(target_r, 2), "lin"]]
        kf["o"] = [[0.0, 0.0, "out"], [min(0.28, ed), 1.0, "lin"], [d, 1.0, "lin"]]
    elif anim_style == "scale_reveal":
        kf["s"] = [[0.0, round(target_s * 0.45, 3), "snap"], [ed, round(target_s * 1.03, 3), "io"], [d, round(target_s * 1.07, 3), "lin"]]
        kf["x"] = [[0.0, round(target_x, 4), "lin"], [d, round(target_x, 4), "lin"]]
        kf["y"] = [[0.0, round(target_y, 4), "lin"], [d, round(target_y, 4), "lin"]]
        kf["r"] = [[0.0, round(target_r, 2), "lin"], [d, round(target_r, 2), "lin"]]
        kf["o"] = [[0.0, 0.0, "out"], [min(0.22, ed), 1.0, "lin"], [d, 1.0, "lin"]]
    elif anim_style == "rotate_in":
        kf["r"] = [[0.0, round(target_r - 14.0, 2), "cinematic"], [ed, round(target_r, 2), "io"], [d, round(target_r + 2.0, 2), "lin"]]
        kf["s"] = [[0.0, round(target_s * 0.80, 3), "cinematic"], [ed, round(target_s, 3), "io"], [d, round(target_s * 1.05, 3), "lin"]]
        kf["x"] = [[0.0, round(target_x, 4), "lin"], [d, round(target_x, 4), "lin"]]
        kf["y"] = [[0.0, round(target_y, 4), "lin"], [d, round(target_y, 4), "lin"]]
        kf["o"] = [[0.0, 0.0, "out"], [min(0.25, ed), 1.0, "lin"], [d, 1.0, "lin"]]
    else:  # camera_push / glitch_reveal
        kf["s"] = [[0.0, round(target_s * 0.92, 3), "io"], [d, round(target_s * 1.08, 3), "io"]]
        kf["x"] = [[0.0, round(target_x, 4), "lin"], [d, round(target_x, 4), "lin"]]
        kf["y"] = [[0.0, round(target_y, 4), "lin"], [d, round(target_y, 4), "lin"]]
        kf["r"] = [[0.0, round(target_r, 2), "lin"], [d, round(target_r, 2), "lin"]]
        kf["o"] = [[0.0, 0.0, "out"], [min(0.20, ed), 1.0, "lin"], [d, 1.0, "lin"]]
    ac["kf"] = kf


def _pick_bundled_sfx(tags: list[str], idx: int = 0) -> str:
    sfx_dir = os.path.join(ASSETS, "sfx")
    if not os.path.isdir(sfx_dir):
        return ""
    files = sorted(os.path.join(sfx_dir, f) for f in os.listdir(sfx_dir) if f.lower().endswith((".wav", ".mp3")))
    for tag in tags:
        hits = [fp for fp in files if tag in os.path.basename(fp).lower()]
        if hits:
            return hits[idx % len(hits)]
    return files[idx % len(files)] if files else ""


def _extract_video_thumb(video_path: str, out_jpg: str) -> str:
    """Extract a crisp mid-clip frame from a real project video for framed evidence/newspaper slots."""
    if not video_path or not os.path.isfile(video_path):
        return ""
    try:
        import subprocess
        from .media import NOWIN
        from .paths import tool
        info = media.probe(video_path)
        t_mid = min(2.0, max(0.2, float(info.get("duration") or 2.0) * 0.3))
        cmd = [tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-ss", f"{t_mid:.2f}",
               "-i", video_path, "-frames:v", "1", "-vf", "scale=640:-1", out_jpg]
        r = subprocess.run(cmd, capture_output=True, timeout=8, creationflags=NOWIN)
        if r.returncode == 0 and os.path.isfile(out_jpg) and os.path.getsize(out_jpg) > 500:
            return out_jpg
    except Exception:
        pass
    return ""


def collect_project_media(win) -> dict:
    """Retrieve ALL existing user project media (main clips, B-roll videos, overlay images, Media Bin)
    preserving original source paths, IDs, in/out points, and order — never losing or duplicating assets."""
    images = []
    videos = []
    seen_paths = set()

    def _is_generated(sp: str, cl: dict | None = None) -> bool:
        if cl and (cl.get("doc_comp_group") or cl.get("doc_tpl")):
            return True
        bn = os.path.basename(sp).lower()
        return bn.startswith(("doc_comp_", "ai_bg_"))

    def _register(sp: str, cl: dict | None = None, origin: str = "timeline"):
        if not sp or not os.path.isfile(sp) or _is_generated(sp, cl):
            return
        ap = os.path.abspath(sp)
        if ap in seen_paths:
            return
        low = sp.lower()
        inf = (cl.get("info") if cl else None) or {}
        is_img = bool(inf.get("image")) or low.endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp"))
        is_vid = (not is_img) and (bool(inf.get("has_video")) or low.endswith((".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")))
        if not is_img and not is_vid:
            return
        seen_paths.add(ap)
        entry = {
            "src": sp,
            "abs": ap,
            "is_image": is_img,
            "is_video": is_vid,
            "origin": origin,
            "clip": cl,
            "id": (cl.get("id") if cl else "") or "",
            "in": float(cl.get("in", 0.0)) if cl else 0.0,
            "out": float(cl.get("out", 0.0)) if cl else 0.0,
            "start": float(cl.get("start", 0.0)) if cl else 0.0,
            "info": inf,
        }
        if is_img:
            images.append(entry)
        else:
            videos.append(entry)

    # 1. Existing main video/image clips (V1)
    for cl in list(getattr(win, "clips", None) or []):
        if not Q.is_blank(cl):
            _register(str(cl.get("src") or ""), cl, origin="main")
    # 2. Existing B-roll & overlay clips (V2+)
    for ac in list(getattr(win, "aclips", None) or []):
        if int(ac.get("vt") or 0) >= 1:
            _register(str(ac.get("src") or ""), ac, origin="broll")
    # 3. Project Media Bin items (supports both MainWindow QListWidget `self.bin` and plain lists!)
    for attr in ("bin", "_bin_paths", "media_bin"):
        bin_items = getattr(win, attr, None)
        if bin_items is None:
            continue
        if hasattr(bin_items, "count") and hasattr(bin_items, "item"):
            try:
                for k in range(int(bin_items.count())):
                    it = bin_items.item(k)
                    if it is None:
                        continue
                    sp = it.data(Qt.UserRole) or ""
                    inf_b = it.data(Qt.UserRole + 1)
                    fake_cl = {"info": inf_b} if isinstance(inf_b, dict) else None
                    _register(str(sp), fake_cl, origin="bin")
            except Exception:
                pass
        elif isinstance(bin_items, (list, tuple, set)):
            for it in bin_items:
                sp = it.get("path") or it.get("src") if isinstance(it, dict) else str(it or "")
                _register(str(sp), None, origin="bin")

    return {"images": images, "videos": videos, "all": images + videos}


def _collect_user_photos(win) -> list[str]:
    """Backwards-compatible helper returning list of real user image paths."""
    return [x["src"] for x in collect_project_media(win)["images"]]


# ============================================================================
# 4. BUILD REAL MULTI-LAYER DOCUMENTARY COMPOSITION ON EXISTING TIMELINE
# ============================================================================
def build_documentary_composition(
    win,
    comp_type: str = "investigation_board",
    pack_id: str = "",
    start_t: float = 0.0,
    duration: float | None = None,
    anim_style: str = "paper_drop",
    apply_color: bool = True,
    add_sfx: bool = True,
    intensity: float = 1.0,
    clear_previous: bool = True,
    mode: str = "existing_media",
    selected_clip: dict | None = None,
) -> dict:
    """Create a real multi-layer documentary composition with intelligent auto-mapping of ALL
    existing project images & B-roll videos into template slots (plus sequential distribution).

    Modes:
      - 'existing_media' (default): Preserve & map all existing project images & B-roll videos into slots.
      - 'replace_content': Replace media inside template slots cleanly.
      - 'design_only': Apply visual composition, backdrop & animation without altering existing media clips.
      - 'selected_only': Apply template framing/animation only to the selected clip.
    """
    pack = PACK_BY_ID.get(pack_id) if pack_id else None
    accent = (pack or {}).get("accent") or "#DC2626"
    dur = float(duration if duration is not None else (win.duration() if hasattr(win, "duration") else 0.0) or 12.0)
    dur = max(4.0, dur)
    cw, ch = win.canvas() if hasattr(win, "canvas") else (1280, 720)
    cw, ch = max(640, min(1920, int(cw))), max(360, min(1080, int(ch)))

    # 0. Mode D: Selected Scene / Clip Only
    if mode == "selected_only" and selected_clip is not None:
        CE.apply_camera_movement(selected_clip, (pack or {}).get("camera_move") or "dolly_in", intensity=intensity)
        if apply_color and pack and pack.get("grade"):
            adj = dict(M.ADJ_DEF)
            adj.update(pack["grade"])
            selected_clip["adj"] = adj
        return {
            "ok": True,
            "group_id": f"sel_{uuid.uuid4().hex[:5]}",
            "composition": comp_type,
            "pack": (pack["name"] if pack else comp_type),
            "layers_created": 1,
            "mapped_images": 1 if (selected_clip.get("info") or {}).get("image") else 0,
            "mapped_videos": 0 if (selected_clip.get("info") or {}).get("image") else 1,
            "sfx_added": 0,
        }

    # 1. Snapshot ALL existing user project media BEFORE clearing previous template layers!
    proj_media = collect_project_media(win)
    user_images = proj_media["images"]
    user_videos = proj_media["videos"]

    if clear_previous:
        # Auto-remove ALL previous template/documentary layers, backgrounds, Look FX, title cards & template SFX
        # while 100% preserving the user's own voiceover/audio & real video/image clips!
        def _is_tpl_clip(item: dict) -> bool:
            if item.get("doc_comp_group") or item.get("doc_tpl") or item.get("doc_mapped_slot"):
                return True
            bn = os.path.basename(str(item.get("src") or "")).lower()
            return bn.startswith(("doc_comp_", "ai_bg_"))

        win.aclips = [a for a in (win.aclips or []) if not _is_tpl_clip(a)]
        if getattr(win, "clips", None):
            win.clips = [c for c in win.clips if not _is_tpl_clip(c)]
        if hasattr(win, "ov") and isinstance(win.ov, dict):
            win.ov.pop("active_doc_tpl", None)
            win.ov["fx"] = [
                e for e in (win.ov.get("fx") or [])
                if not e.get("doc_tpl") and not e.get("doc_comp_group")
            ]
            win.ov["layers"] = [
                l for l in (win.ov.get("layers") or [])
                if not l.get("doc_comp_group") and not l.get("doc_tpl")
            ]
            if hasattr(win, "view"):
                win.view.fx_items = win.fx_items() if hasattr(win, "fx_items") else win.ov["fx"]
            if hasattr(win, "tl") and hasattr(win.tl, "set_items"):
                win.tl.set_items(win.ov["fx"], win.ov["layers"])
            if hasattr(win, "fx_refresh"):
                win.fx_refresh()
            if hasattr(win, "_layers_refresh"):
                win._layers_refresh()

    group_id = f"doc_{comp_type}_{uuid.uuid4().hex[:5]}"
    cdir = _comp_dir()
    used_image_abs = set()
    used_video_abs = set()

    def _take_photo_for_slot(idx: int) -> str:
        """Intelligently pick an existing project image (or a crisp frame from a project B-roll video) for a card slot."""
        if idx < len(user_images):
            used_image_abs.add(user_images[idx]["abs"])
            return user_images[idx]["src"]
        v_idx = idx - len(user_images)
        if 0 <= v_idx < len(user_videos):
            thumb = _extract_video_thumb(user_videos[v_idx]["src"], os.path.join(cdir, f"doc_comp_vthumb_{idx}.jpg"))
            if thumb:
                return thumb
        return ""

    # 2. Backdrop wall (V1)
    wall_map = {
        "investigation_board": "cork_wall",
        "newspaper_investigation": "vintage_paper",
        "suspect_reveal": "dark_studio",
        "digital_evidence": "cyber_grid",
        "timeline_investigation": "vintage_paper",
        "geopolitical_map": "tactical_map",
        "financial_investigation": "dark_studio",
        "science_tech": "blueprint",
    }
    bg_path = _draw_wall_backdrop(os.path.join(cdir, f"doc_comp_bg_{comp_type}.png"), wall_map.get(comp_type, "cork_wall"), cw, ch)
    bg_info = media.probe(bg_path)

    # Preserve any remaining non-template V1 clips cleanly (lift to V2 without duplicating)
    existing_overlay_abs = {os.path.abspath(str(a.get("src") or "")) for a in (win.aclips or []) if a.get("src") and int(a.get("vt") or 0) >= 1}
    if win.clips:
        max_vt = max([int(a.get("vt") or 0) for a in (win.aclips or [])] + [0])
        t_off = 0.0
        for vc in list(win.clips):
            sp_v = str(vc.get("src") or "")
            if not Q.is_blank(vc) and sp_v and os.path.abspath(sp_v) not in existing_overlay_abs:
                lifted = copy.deepcopy(vc)
                lifted["start"] = round(t_off, 3)
                lifted["vt"] = max_vt + 1
                lifted["doc_lifted_from_v1"] = True
                win.aclips.append(lifted)
                existing_overlay_abs.add(os.path.abspath(sp_v))
            t_off += Q.dur(vc)

    bg_clip = Q.make_clip(bg_path, bg_info)
    bg_clip["in"] = 0.0
    bg_clip["out"] = dur
    bg_clip["doc_comp_group"] = group_id
    bg_clip["doc_layer_role"] = "background_wall"
    CE.apply_camera_movement(bg_clip, (pack or {}).get("camera_move") or "slow_suspense_zoom", intensity=0.65 * intensity, duration=dur)
    win.clips = [bg_clip]

    # 3. Map & style ALL existing timeline B-roll/overlay clips + distribute remaining project media!
    mapped_images_cnt = 0
    mapped_videos_cnt = 0
    cam_move = (pack or {}).get("camera_move") or "dolly_in"
    tr_id = TR.resolve_cinematic((pack or {}).get("transition") or "cross_dissolve")

    # 3A. Style existing user B-roll / overlay clips already on timeline so they fit the documentary frame!
    user_timeline_overlays = [
        a for a in (win.aclips or [])
        if int(a.get("vt") or 0) >= 1 and not a.get("doc_comp_group")
    ]
    if mode != "design_only":
        for oi, oa in enumerate(user_timeline_overlays):
            sp_o = str(oa.get("src") or "")
            if sp_o:
                ap_o = os.path.abspath(sp_o)
                if (oa.get("info") or {}).get("image"):
                    used_image_abs.add(ap_o)
                    mapped_images_cnt += 1
                else:
                    used_video_abs.add(ap_o)
                    mapped_videos_cnt += 1
            # Frame user's B-roll cleanly inside the documentary stage with subject-aware focal point!
            fx, fy = CE.detect_focal_point(sp_o)
            oa.setdefault("tf", dict(M.DEF))
            oa["tf"]["s"] = 0.78
            oa["tf"]["r"] = -2.2 if (oi % 2 == 0) else 2.2
            CE.apply_camera_movement(oa, cam_move, intensity=0.85 * intensity, direction=(1.0 if oi % 2 == 0 else -1.0),
                                     focal_point=(fx, fy), preserve_base_scale=True)
            if oi > 0:
                oa["trans"] = tr_id
                oa["trans_d"] = 0.35

    # Helper to add an independent editable V2+ template graphic/card layer
    base_vt = max([int(a.get("vt") or 0) for a in (win.aclips or [])] + [0]) + 1
    added_layers = 1  # V1 background

    def _add_layer(path: str, vt_off: int, delay: float, x: float, y: float, s: float, r: float, role: str, a_style: str = anim_style, slot_dur: float | None = None):
        nonlocal added_layers
        st = start_t + min(delay, dur * 0.45)
        ldur = slot_dur if slot_dur is not None else max(1.5, dur - (st - start_t))
        info = media.probe(path)
        ac = Q.make_aclip(path, info, start=round(st, 2), vt=base_vt + vt_off)
        ac["in"] = 0.0
        ac["out"] = round(ldur, 2)
        ac["doc_comp_group"] = group_id
        ac["doc_layer_role"] = role
        _animate_layer(ac, x, y, s, r, anim_style=a_style)
        win.aclips.append(ac)
        added_layers += 1
        return ac

    # 4. Build Hero Documentary Composition Slots (populated with real project images/video thumbs!)
    hero_dur = min(dur, max(4.5, dur * 0.45)) if (len(user_images) + len(user_videos) > 3 and mode != "design_only") else dur
    if comp_type == "investigation_board":
        p1 = _draw_evidence_card(os.path.join(cdir, "doc_comp_ev1.png"), "EXHIBIT A · PRIMARY LEAD", "EVIDENCE #01", _take_photo_for_slot(0), "polaroid", accent)
        p2 = _draw_evidence_card(os.path.join(cdir, "doc_comp_ev2.png"), "EXHIBIT B · CONNECTION", "EVIDENCE #02", _take_photo_for_slot(1), "polaroid", accent)
        p3 = _draw_evidence_card(os.path.join(cdir, "doc_comp_ev3.png"), "CASE NOTES · VERIFIED", "CASE FILE", _take_photo_for_slot(2), "polaroid", "#F59E0B")
        p_str = _draw_strings_and_pins(os.path.join(cdir, "doc_comp_strings.png"), cw, ch, accent)
        p_mk = _draw_marker_circle_and_stamp(os.path.join(cdir, "doc_comp_stamp.png"), "KEY EVIDENCE", accent)
        _add_layer(p1, 0, 0.20, -0.24, -0.04, 0.44, -4.5, "evidence_photo_1", anim_style, slot_dur=hero_dur)
        _add_layer(p2, 1, 0.85,  0.25, -0.02, 0.44,  4.0, "evidence_photo_2", anim_style, slot_dur=hero_dur)
        _add_layer(p3, 2, 1.45,  0.00,  0.14, 0.42, -1.5, "evidence_photo_3", "rotate_in", slot_dur=hero_dur)
        _add_layer(p_str, 3, 1.95, 0.0, 0.0, 1.00, 0.0, "red_strings_pins", "scale_reveal", slot_dur=hero_dur)
        _add_layer(p_mk, 4, 2.55, 0.0, -0.18, 0.40, 0.0, "red_marker_stamp", "scale_reveal", slot_dur=hero_dur)

    elif comp_type == "newspaper_investigation":
        n1 = _draw_evidence_card(os.path.join(cdir, "doc_comp_news1.png"), "BREAKING REPORT", "ARCHIVAL PRESS", _take_photo_for_slot(0), "newspaper", accent)
        n2 = _draw_evidence_card(os.path.join(cdir, "doc_comp_news2.png"), "SPECIAL INVESTIGATION", "FRONT PAGE", _take_photo_for_slot(1), "newspaper", "#B91C1C")
        n_mk = _draw_marker_circle_and_stamp(os.path.join(cdir, "doc_comp_highlight.png"), "HIGHLIGHTED", "#DC2626")
        _add_layer(n1, 0, 0.15, -0.16, 0.02, 0.56, -3.0, "newspaper_clip_1", "paper_drop", slot_dur=hero_dur)
        _add_layer(n2, 1, 0.90,  0.20, -0.04, 0.54,  3.5, "newspaper_clip_2", "rotate_in", slot_dur=hero_dur)
        _add_layer(n_mk, 2, 1.75, 0.02, -0.12, 0.46, 0.0, "red_marker_line", "scale_reveal", slot_dur=hero_dur)

    elif comp_type == "suspect_reveal":
        s1 = _draw_evidence_card(os.path.join(cdir, "doc_comp_subj.png"), "SUBJECT PROFILE", "DOSSIER", _take_photo_for_slot(0), "polaroid", accent, redacted=True)
        s2 = _draw_evidence_card(os.path.join(cdir, "doc_comp_sub2.png"), "TIMELINE NOTE", "RECORD", _take_photo_for_slot(1), "digital", accent)
        s_mk = _draw_marker_circle_and_stamp(os.path.join(cdir, "doc_comp_redacted.png"), "CONFIDENTIAL", accent)
        _add_layer(s1, 0, 0.20, -0.10, 0.00, 0.62, -1.5, "hero_portrait", "camera_push", slot_dur=hero_dur)
        _add_layer(s2, 1, 1.00,  0.28, 0.08, 0.38,  2.5, "side_dossier", "slide_in", slot_dur=hero_dur)
        _add_layer(s_mk, 2, 1.70, 0.18, -0.22, 0.36, 0.0, "confidential_stamp", "scale_reveal", slot_dur=hero_dur)

    elif comp_type == "digital_evidence":
        d1 = _draw_evidence_card(os.path.join(cdir, "doc_comp_dig1.png"), "CAPTURED POST · 01", "DIGITAL LOG", _take_photo_for_slot(0), "digital", accent)
        d2 = _draw_evidence_card(os.path.join(cdir, "doc_comp_dig2.png"), "MESSAGE ARCHIVE · 02", "TIMESTAMPED", _take_photo_for_slot(1), "digital", "#38BDF8")
        d_mk = _draw_marker_circle_and_stamp(os.path.join(cdir, "doc_comp_ver.png"), "DIGITAL PROOF", accent)
        _add_layer(d1, 0, 0.15, -0.20, -0.05, 0.50, -2.0, "digital_card_1", "slide_in", slot_dur=hero_dur)
        _add_layer(d2, 1, 0.90,  0.22,  0.06, 0.50,  2.0, "digital_card_2", "slide_in", slot_dur=hero_dur)
        _add_layer(d_mk, 2, 1.70, 0.00, -0.22, 0.38, 0.0, "digital_tag", "scale_reveal", slot_dur=hero_dur)

    elif comp_type == "timeline_investigation":
        ax = _draw_timeline_axis(os.path.join(cdir, "doc_comp_axis.png"), accent)
        e1 = _draw_evidence_card(os.path.join(cdir, "doc_comp_tl1.png"), "ORIGIN EVENT", "CHAPTER 01", _take_photo_for_slot(0), "newspaper", accent)
        e2 = _draw_evidence_card(os.path.join(cdir, "doc_comp_tl2.png"), "TURNING POINT", "CHAPTER 02", _take_photo_for_slot(1), "polaroid", accent)
        _add_layer(ax, 0, 0.10,  0.00,  0.28, 0.88, 0.0, "timeline_axis", "slide_in", slot_dur=hero_dur)
        _add_layer(e1, 1, 0.65, -0.22, -0.14, 0.44, -2.5, "timeline_event_1", "paper_drop", slot_dur=hero_dur)
        _add_layer(e2, 2, 1.45,  0.22, -0.14, 0.44,  2.5, "timeline_event_2", "paper_drop", slot_dur=hero_dur)

    elif comp_type == "geopolitical_map":
        arw = _draw_tactical_arrows(os.path.join(cdir, "doc_comp_arrows.png"), accent)
        g1 = _draw_evidence_card(os.path.join(cdir, "doc_comp_geo1.png"), "REGIONAL BRIEFING", "INTEL BRIEF", _take_photo_for_slot(0), "digital", accent)
        _add_layer(arw, 0, 0.30, 0.00, 0.00, 1.00, 0.0, "tactical_arrows", "scale_reveal", slot_dur=hero_dur)
        _add_layer(g1, 1, 1.00, -0.26, 0.12, 0.42, -1.5, "geo_dossier", "slide_in", slot_dur=hero_dur)

    elif comp_type == "financial_investigation":
        ch_p = _draw_chart_overlay(os.path.join(cdir, "doc_comp_chart.png"), "FINANCIAL IMPACT", accent)
        f1 = _draw_evidence_card(os.path.join(cdir, "doc_comp_fin1.png"), "MARKET REPORT", "AUDIT FILE", _take_photo_for_slot(0), "newspaper", accent)
        _add_layer(ch_p, 0, 0.25, -0.16, 0.02, 0.56, 0.0, "financial_chart", "scale_reveal", slot_dur=hero_dur)
        _add_layer(f1, 1, 1.05,  0.26, -0.04, 0.42, 2.5, "financial_clipping", "paper_drop", slot_dur=hero_dur)

    else:  # science_tech
        dg = _draw_science_diagram(os.path.join(cdir, "doc_comp_diag.png"), accent)
        t1 = _draw_evidence_card(os.path.join(cdir, "doc_comp_sci1.png"), "SYSTEM ANALYSIS", "SPECIFICATION", _take_photo_for_slot(0), "digital", accent)
        _add_layer(dg, 0, 0.20, -0.22, 0.00, 0.52, 0.0, "science_diagram", "rotate_in", slot_dur=hero_dur)
        _add_layer(t1, 1, 0.90,  0.22, 0.00, 0.48, 0.0, "science_card", "slide_in", slot_dur=hero_dur)

    # 5. INTELLIGENT DISTRIBUTION OF ALL REMAINING PROJECT IMAGES & B-ROLL VIDEOS (ZERO LOST MEDIA!)
    if mode in ("existing_media", "replace_content"):
        rem_assets = [m for m in user_images if m["abs"] not in used_image_abs] + [
            m for m in user_videos if m["abs"] not in used_video_abs
        ]
        if rem_assets:
            stage_vt = max([int(a.get("vt") or 0) for a in (win.aclips or [])] + [base_vt]) + 1
            t_cur = start_t + (hero_dur if hero_dur < dur - 1.0 else 0.0)
            rem_span = max(float(len(rem_assets)) * 2.5, (start_t + dur) - t_cur)
            slot_len = max(2.2, min(6.0, rem_span / float(len(rem_assets))))
            for ri, asset in enumerate(rem_assets):
                sp_a = asset["src"]
                inf_a = asset["info"] or media.probe(sp_a)
                ac_m = Q.make_aclip(sp_a, inf_a, start=round(t_cur, 2), vt=stage_vt)
                max_d = slot_len if asset["is_image"] else min(slot_len, float(inf_a.get("duration") or slot_len))
                ac_m["in"] = asset["in"] if (asset["out"] > asset["in"] + 0.1) else 0.0
                ac_m["out"] = round(ac_m["in"] + max(1.0, max_d), 2)
                ac_m["doc_comp_group"] = group_id
                ac_m["doc_mapped_slot"] = True
                ac_m["doc_layer_role"] = f"mapped_{'image' if asset['is_image'] else 'broll'}_{ri + 1}"
                # Subject-aware framing & template camera animation (never stretch or crop faces!)
                fx, fy = CE.detect_focal_point(sp_a)
                ac_m.setdefault("tf", dict(M.DEF))
                ac_m["tf"]["s"] = 0.78
                ac_m["tf"]["r"] = -2.4 if (ri % 2 == 0) else 2.4
                CE.apply_camera_movement(ac_m, cam_move, intensity=0.85 * intensity, direction=(1.0 if ri % 2 == 0 else -1.0),
                                         focal_point=(fx, fy), preserve_base_scale=True)
                if ri > 0:
                    ac_m["trans"] = tr_id
                    ac_m["trans_d"] = 0.35
                win.aclips.append(ac_m)
                t_cur += max(1.0, max_d)
                added_layers += 1
                if asset["is_image"]:
                    used_image_abs.add(asset["abs"])
                else:
                    used_video_abs.add(asset["abs"])
            # Extend V1 backdrop to cover all distributed media seamlessly
            if t_cur > bg_clip["out"]:
                bg_clip["out"] = round(t_cur, 2)

    mapped_images_cnt = len(used_image_abs)
    mapped_videos_cnt = len(used_video_abs)

    # 6. Editable Title / Evidence Callout Text Layer (in win.ov["layers"])
    if hasattr(win, "ov") and isinstance(win.ov, dict):
        layers = list(win.ov.get("layers") or [])
        title_txt = (pack["name"].split("·")[-1].strip() if pack else comp_type.replace("_", " ")).upper()
        layers.append({
            "id": Q.new_id(),
            "kind": "text",
            "text": title_txt,
            "s": round(start_t, 2),
            "e": round(start_t + min(3.8, dur), 2),
            "x": 0.5,
            "y": 0.10,
            "size": 1.05,
            "color": "#F8FAFC",
            "bg": "#0F172A",
            "vtrack": None,
            "doc_comp_group": group_id,
        })
        win.ov["layers"] = layers

    # 7. Separate optional Color Grading (NEVER overwrites or removes composition layers!)
    if apply_color and pack and pack.get("grade"):
        apply_color_grade_only(win, pack["grade"])

    # 8. Synced Documentary SFX triggers on layer entrances
    sfx_added = 0
    if add_sfx:
        tags = (pack or {}).get("sfx_tags") or ["whoosh", "pop", "click"]
        for s_i, delay_t in enumerate((0.18, 0.85, 1.50)):
            if start_t + delay_t >= start_t + dur:
                break
            sp = _pick_bundled_sfx(tags, s_i)
            if sp:
                try:
                    s_inf = media.probe(sp)
                    ac_s = Q.make_aclip(sp, s_inf, start=round(start_t + delay_t, 2), vt=0)
                    ac_s["sfx"] = True
                    ac_s["vol"] = 0.48
                    ac_s["doc_comp_group"] = group_id
                    win.aclips.append(ac_s)
                    sfx_added += 1
                except Exception:
                    continue

    return {
        "ok": True,
        "group_id": group_id,
        "composition": comp_type,
        "pack": (pack["name"] if pack else comp_type),
        "layers_created": added_layers,
        "mapped_images": mapped_images_cnt,
        "mapped_videos": mapped_videos_cnt,
        "sfx_added": sfx_added,
        "assets_dir": cdir,
    }


def apply_color_grade_only(win, grade: dict) -> int:
    """Apply ONLY color grading (`adj`) without touching or replacing any documentary composition layers or animations."""
    cnt = 0
    for cl in list(getattr(win, "clips", None) or []) + [
        a for a in (getattr(win, "aclips", None) or []) if int(a.get("vt") or 0) >= 1
    ]:
        adj = dict(M.ADJ_DEF)
        adj.update({k: float(v) for k, v in grade.items() if k in M.ADJ_DEF})
        cl["adj"] = adj
        cnt += 1
    return cnt


# ============================================================================
# 5. AI DOCUMENTARY DIRECTOR (TRANSCRIPT -> CONTEXT-MATCHED COMPOSITIONS)
# ============================================================================
_SCENE_COMP_RULES = [
    (("suspect", "crime", "murder", "detective", "police", "evidence", "board", "killer", "fbi"), "investigation_board", "crime_investigation"),
    (("newspaper", "reported", "headline", "press", "article", "journalist", "magazine"), "newspaper_investigation", "historical_archive"),
    (("financial", "crisis", "money", "billion", "million", "market", "economy", "bank", "crash", "dollar", "profit"), "financial_investigation", "financial_investigation"),
    (("country", "border", "war", "nation", "invaded", "europe", "asia", "map", "military", "army", "president"), "geopolitical_map", "geopolitical"),
    (("message", "tweet", "youtube", "post", "screenshot", "social", "email", "chat", "channel", "online", "hack"), "digital_evidence", "mystery_conspiracy"),
    (("science", "space", "ai", "quantum", "technology", "algorithm", "brain", "dna", "planet", "system"), "science_tech", "science_technology"),
    (("1939", "1945", "19", "20", "timeline", "decade", "century", "history", "years", "born", "era"), "timeline_investigation", "historical_archive"),
]


def ai_select_composition_for_narration(script_text: str) -> tuple[str, str]:
    """Analyze narration transcript and choose the best matching documentary composition & pack."""
    low = (script_text or "").lower()
    best_comp, best_pack, best_score = "investigation_board", "crime_investigation", 0
    for kws, comp, pk in _SCENE_COMP_RULES:
        sc = sum(1 for k in kws if k in low)
        if sc > best_score:
            best_comp, best_pack, best_score = comp, pk, sc
    return best_comp, best_pack


def apply_style_pack_direct(
    win,
    pack_id: str = "",
    anim_style: str = "paper_drop",
    apply_color: bool = True,
    add_sfx: bool = True,
    intensity: float = 1.0,
    mode: str = "existing_media",
    selected_clip: dict | None = None,
    apply_captions: bool = True,
    apply_transitions: bool = True,
    apply_ken_burns: bool = True,
    apply_title: bool = True,
) -> dict:
    """Apply a Documentary Style Pack directly onto the user's REAL timeline & Media Bin clips
    (color grade, Look FX, camera motion, framing, transitions, title card & SFX) WITHOUT dropping
    generated `doc_comp_*.png` placeholder images onto the timeline!"""
    from . import fx as FX
    caps = list(getattr(win, "caps", None) or [])
    script = " ".join(str(c.get("text") or "") for c in caps).strip()
    if not pack_id or pack_id not in PACK_BY_ID:
        _comp, pack_id = ai_select_composition_for_narration(script)
    pack = PACK_BY_ID[pack_id]
    group_id = f"docpack_{pack_id}_{uuid.uuid4().hex[:5]}"

    # 1. Cleanly remove any previous template FX, title cards, template SFX & legacy doc_comp_/ai_bg_ PNGs
    def _is_tpl_gen(item: dict) -> bool:
        if item.get("doc_comp_group") or item.get("doc_tpl"):
            return True
        bn = os.path.basename(str(item.get("src") or "")).lower()
        return bn.startswith(("doc_comp_", "ai_bg_"))

    win.aclips = [a for a in (win.aclips or []) if not _is_tpl_gen(a)]
    if getattr(win, "clips", None):
        win.clips = [c for c in win.clips if not _is_tpl_gen(c)]
    if hasattr(win, "ov") and isinstance(win.ov, dict):
        win.ov.pop("active_doc_tpl", None)
        win.ov["fx"] = [e for e in (win.ov.get("fx") or []) if not e.get("doc_tpl") and not e.get("doc_comp_group")]
        win.ov["layers"] = [l for l in (win.ov.get("layers") or []) if not l.get("doc_tpl") and not l.get("doc_comp_group")]

    # 2. Collect real user visual clips on timeline (or pull real Media Bin clips if timeline has no visuals yet)
    real_v = [c for c in (win.clips or []) if not Q.is_blank(c)] + [
        a for a in (win.aclips or []) if int(a.get("vt") or 0) >= 1 and ((a.get("info") or {}).get("has_video") or (a.get("info") or {}).get("image"))
    ]
    if mode == "selected_only" and selected_clip is not None:
        targets = [selected_clip]
    else:
        if not real_v and mode != "design_only":
            pm = collect_project_media(win)
            bin_all = pm["all"]
            if bin_all:
                dur_tl = max(10.0, float(win.duration() or 0.0)) if hasattr(win, "duration") else 20.0
                slot_d = max(2.5, min(6.0, dur_tl / float(len(bin_all))))
                t_c = 0.0
                for asset in bin_all:
                    inf_a = asset["info"] or media.probe(asset["src"])
                    ac_m = Q.make_aclip(asset["src"], inf_a, start=round(t_c, 2), vt=1)
                    d_use = slot_d if asset["is_image"] else min(slot_d, float(inf_a.get("duration") or slot_d))
                    ac_m["in"] = 0.0
                    ac_m["out"] = round(max(1.0, d_use), 2)
                    win.aclips.append(ac_m)
                    real_v.append(ac_m)
                    t_c += max(1.0, d_use)
        targets = real_v

    # 3. Apply pack's distinct camera movement, color grade, and transitions directly to user's real clips!
    cam_move = pack.get("camera_move") or "dolly_in"
    tr_id = TR.resolve_cinematic(pack.get("transition") or "cross_dissolve")
    grade = pack.get("grade") or {}
    mapped_imgs = 0
    mapped_vids = 0
    for idx, cl in enumerate(targets):
        sp = str(cl.get("src") or "")
        if (cl.get("info") or {}).get("image") or sp.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp")):
            mapped_imgs += 1
        else:
            mapped_vids += 1
        if apply_ken_burns:
            fx_pt = CE.detect_focal_point(sp)
            CE.apply_camera_movement(cl, cam_move, intensity=0.90 * intensity, direction=(1.0 if idx % 2 == 0 else -1.0), focal_point=fx_pt)
        if apply_color and grade:
            adj = dict(M.ADJ_DEF)
            adj.update(grade)
            cl["adj"] = adj
        if apply_transitions and idx > 0:
            cl["trans"] = tr_id
            cl["trans_d"] = 0.38

    # 4. Pack-specific top-lane GPU Look FX (no PNGs!)
    pack_fx_map = {
        "crime_investigation": [("dark_cinema", 0.78), ("grain", 0.38)],
        "historical_archive":  [("vintage_fade", 0.80), ("film_8mm", 0.55)],
        "geopolitical":        [("dark_cinema", 0.65), ("soft_light", 0.35)],
        "mystery_conspiracy":  [("dark_cinema", 0.82), ("wobble", 0.25)],
        "financial_investigation": [("retro_color", 0.65), ("glow", 0.38)],
        "science_technology":  [("bloom", 0.55), ("soft_light", 0.35)],
        "war_military":        [("vintage_fade", 0.72), ("dust_scratches", 0.48)],
        "biographical_doc":    [("soft_light", 0.50), ("film_8mm", 0.35)],
        "political_investigation": [("old_tv", 0.42), ("vintage_fade", 0.50)],
        "cinematic_explainer": [("paper_texture", 0.68), ("soft_light", 0.42)],
    }
    dur_tot = max(4.0, float(win.duration() or 0.0)) if hasattr(win, "duration") else 12.0
    if hasattr(win, "ov") and isinstance(win.ov, dict):
        win.ov["active_doc_tpl"] = pack_id
        if apply_color:
            fxl = list(win.ov.get("fx") or [])
            for fx_id, amt in pack_fx_map.get(pack_id, [("dark_cinema", 0.70)]):
                if fx_id in FX.BY_ID:
                    fxl.append(FX.normalize_item({
                        "id": Q.new_id(), "fx": fx_id, "start": 0.0, "dur": dur_tot,
                        "amt": amt, "enabled": True, "vtrack": None, "target_scope": "all", "doc_tpl": pack_id,
                    }))
            win.ov["fx"] = fxl
        if apply_title:
            title_txt = (pack["name"].split("·")[-1].strip() if "·" in pack["name"] else pack["name"]).upper()
            accent_hex = pack.get("accent") or "#E11D48"
            layers = list(win.ov.get("layers") or [])
            layers.append({
                "id": Q.new_id(), "kind": "text", "text": title_txt,
                "s": 0.0, "e": round(min(3.5, dur_tot), 2),
                "x": 0.5, "y": 0.12, "size": 1.05,
                "color": "#F8FAFC", "bg": accent_hex,
                "vtrack": None, "doc_tpl": pack_id,
            })
            win.ov["layers"] = layers

    # 4b. Apply pack's coordinated caption style (preserving timings)
    pack_cap_map = {
        "crime_investigation": "cine_noir",
        "historical_archive": "cine_gold",
        "geopolitical": "news",
        "mystery_conspiracy": "cine_noir",
        "financial_investigation": "news",
        "science_technology": "clean",
        "war_military": "cine_gold",
        "biographical_doc": "cine_gold",
        "political_investigation": "news",
        "cinematic_explainer": "vox_doc",
    }
    if apply_captions and hasattr(win, "apply_template"):
        cap_id = pack_cap_map.get(pack_id, "cine_gold")
        try:
            win.apply_template(cap_id)
        except Exception:
            pass

    # 5. Synced Documentary SFX on real clip cuts (no PNGs!)
    sfx_added = 0
    if add_sfx:
        tags = pack.get("sfx_tags") or ["whoosh", "pop", "click"]
        cut_times = sorted({round(float(cl.get("start", 0.0)), 2) for cl in targets if float(cl.get("start", 0.0)) >= 0.0})[:8]
        if not cut_times:
            cut_times = [0.2]
        for si, st in enumerate(cut_times):
            sp_s = _pick_bundled_sfx(tags, si)
            if sp_s:
                try:
                    s_inf = media.probe(sp_s)
                    ac_s = Q.make_aclip(sp_s, s_inf, start=st, vt=0)
                    ac_s["sfx"] = True
                    ac_s["vol"] = 0.45
                    ac_s["doc_tpl"] = pack_id
                    win.aclips.append(ac_s)
                    sfx_added += 1
                except Exception:
                    continue

    # 6. Clear preview caches & force full timeline/FX/player refresh so template changes show immediately!
    try:
        win.__dict__.get("_vt_adj", {}).clear()
        win.__dict__.get("_vt_fx", {}).clear()
        if hasattr(win, "view"):
            win.view._clip_fx_cache = (None, None)
            if hasattr(win, "fx_items"):
                win.view.fx_items = win.fx_items()
        if hasattr(win, "tl") and hasattr(win, "fx_items"):
            win.tl.set_items(win.fx_items(), (win.ov or {}).get("layers"))
        if hasattr(win, "fx_refresh"):
            win.fx_refresh()
        if hasattr(win, "_layers_refresh"):
            win._layers_refresh()
        if hasattr(win, "view") and hasattr(win, "_vt_layers"):
            win.view.vlayers = win._vt_layers(getattr(win, "_t", 0.0))
            win.view.update()
    except Exception:
        pass

    return {
        "ok": True,
        "group_id": group_id,
        "composition": "direct_style",
        "pack": pack["name"],
        "layers_created": len(targets),
        "mapped_images": mapped_imgs,
        "mapped_videos": mapped_vids,
        "sfx_added": sfx_added,
    }


def ai_direct_documentary(
    win,
    pack_id: str = "",
    anim_style: str = "paper_drop",
    apply_color: bool = True,
    mode: str = "existing_media",
    selected_clip: dict | None = None,
    add_png_layers: bool = False,
    apply_captions: bool = True,
    apply_transitions: bool = True,
    apply_ken_burns: bool = True,
    apply_title: bool = True,
) -> dict:
    """Auto-Documentary Director: applies the documentary style directly to user's real clips
    (no generated PNGs dropped on timeline unless `add_png_layers=True` is explicitly requested)."""
    if not add_png_layers:
        return apply_style_pack_direct(
            win, pack_id=pack_id, anim_style=anim_style, apply_color=apply_color,
            mode=mode, selected_clip=selected_clip,
            apply_captions=apply_captions, apply_transitions=apply_transitions,
            apply_ken_burns=apply_ken_burns, apply_title=apply_title,
        )
    caps = list(getattr(win, "caps", None) or [])
    script = " ".join(str(c.get("text") or "") for c in caps).strip()
    if pack_id and pack_id in PACK_BY_ID:
        pk = PACK_BY_ID[pack_id]
        comp = pk["compositions"][0]
        return build_documentary_composition(
            win, comp_type=comp, pack_id=pack_id, anim_style=anim_style,
            apply_color=apply_color, mode=mode, selected_clip=selected_clip,
        )
    comp, pk_id = ai_select_composition_for_narration(script)
    return build_documentary_composition(
        win, comp_type=comp, pack_id=pk_id, anim_style=anim_style,
        apply_color=apply_color, mode=mode, selected_clip=selected_clip,
    )
