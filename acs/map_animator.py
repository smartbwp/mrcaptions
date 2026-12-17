"""Documentary & War Animated Map Clip Generator for MrCaptions.
Uses bundled Natural Earth 50m vector borders (242 countries) + QPainter + FFmpeg to render
cinematic animated zoom, glowing country highlights, and curved invasion/route arrows directly to MP4."""
from __future__ import annotations

import gzip
import json
import math
import os
import subprocess

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath,
    QPen, QPolygonF, QRadialGradient,
)

from . import media as M
from .paths import ASSETS, ROOT, tool

MAP_GZ = os.path.join(ASSETS, "maps", "countries50m.geojson.gz")
MAP_OUT_DIR = os.path.join(ROOT, "broll", "maps")
_GEO_CACHE = None

MAP_STYLES = {
    "auto_new": {
        "name": "🎲 Auto New Style (Different Every Time)",
        "ocean": "#0B1628",
        "grid": "#13233B",
        "land": "#182A24",
        "border": "#2E4E42",
        "focus_fill": "#20D95B",
        "focus_edge": "#86EFAC",
        "target_fill": "#38BDF8",
        "target_edge": "#BAE6FD",
        "arrow": "#FBBF24",
        "text": "#F8FAFC",
        "badge_bg": "#0F172A",
    },
    "movie_story": {
        "name": "Story Movie (Night City & Road)",
        "ocean": "#0B1628",
        "grid": "#13233B",
        "land": "#182A24",
        "border": "#2E4E42",
        "focus_fill": "#20D95B",
        "focus_edge": "#86EFAC",
        "target_fill": "#38BDF8",
        "target_edge": "#BAE6FD",
        "arrow": "#FBBF24",
        "text": "#F8FAFC",
        "badge_bg": "#0F172A",
    },
    "emerald_earth": {
        "name": "Emerald Satellite (Daylight Earth)",
        "ocean": "#0C3559",
        "grid": "#134772",
        "land": "#244D36",
        "border": "#3E7A58",
        "focus_fill": "#22C55E",
        "focus_edge": "#BBF7D0",
        "target_fill": "#F59E0B",
        "target_edge": "#FEF08A",
        "arrow": "#FFFFFF",
        "text": "#F8FAFC",
        "badge_bg": "#0B253C",
    },
    "sunset_gold": {
        "name": "Sunset Adventure (Warm Cinema)",
        "ocean": "#1B1526",
        "grid": "#2A203B",
        "land": "#33262B",
        "border": "#6B4E42",
        "focus_fill": "#F97316",
        "focus_edge": "#FED7AA",
        "target_fill": "#EAB308",
        "target_edge": "#FEF08A",
        "arrow": "#FB923C",
        "text": "#FFFBEB",
        "badge_bg": "#1C1423",
    },
    "cyber_neon": {
        "name": "Cyber Neon (Viral Shorts)",
        "ocean": "#07090F",
        "grid": "#121A2B",
        "land": "#111827",
        "border": "#26344A",
        "focus_fill": "#20D95B",
        "focus_edge": "#86EFAC",
        "target_fill": "#EC4899",
        "target_edge": "#FBCFE8",
        "arrow": "#22D3EE",
        "text": "#F8FAFC",
        "badge_bg": "#090D16",
    },
    "war_red": {
        "name": "War Room (Dark Red)",
        "ocean": "#0B111A",
        "grid": "#172231",
        "land": "#1A2433",
        "border": "#2E3F54",
        "focus_fill": "#DC2626",
        "focus_edge": "#FCA5A5",
        "target_fill": "#F59E0B",
        "target_edge": "#FDE68A",
        "arrow": "#FF3B30",
        "text": "#F8FAFC",
        "badge_bg": "#111827",
    },
    "archive_paper": {
        "name": "Archive Paper (History)",
        "ocean": "#C9B99B",
        "grid": "#B8A584",
        "land": "#DFD1B5",
        "border": "#8C785B",
        "focus_fill": "#B91C1C",
        "focus_edge": "#7F1D1D",
        "target_fill": "#D97706",
        "target_edge": "#92400E",
        "arrow": "#991B1B",
        "text": "#1C1917",
        "badge_bg": "#F5EFE0",
    },
    "teal_dossier": {
        "name": "Teal Dossier (Intel)",
        "ocean": "#081217",
        "grid": "#12262F",
        "land": "#13232C",
        "border": "#224150",
        "focus_fill": "#14B8A6",
        "focus_edge": "#99F6E4",
        "target_fill": "#F43F5E",
        "target_edge": "#FECDD3",
        "arrow": "#2DD4BF",
        "text": "#F0FDFA",
        "badge_bg": "#0F1E26",
    },
    "blueprint": {
        "name": "Deep Blueprint (Tactical)",
        "ocean": "#071426",
        "grid": "#102B4D",
        "land": "#0D2340",
        "border": "#24548A",
        "focus_fill": "#38BDF8",
        "focus_edge": "#E0F2FE",
        "target_fill": "#F97316",
        "target_edge": "#FFEDD5",
        "arrow": "#38BDF8",
        "text": "#F0F9FF",
        "badge_bg": "#0A1B33",
    },
}


def _load_geo():
    global _GEO_CACHE
    if _GEO_CACHE is not None:
        return _GEO_CACHE
    if not os.path.isfile(MAP_GZ):
        raise RuntimeError("Bundled world map data (countries50m.geojson.gz) is missing.")
    with gzip.open(MAP_GZ, "rt", encoding="utf-8") as fh:
        raw = json.load(fh)
    countries = []
    by_name = {}
    for feat in raw.get("features") or []:
        props = feat.get("properties") or {}
        name = str(props.get("ADMIN") or props.get("NAME") or "").strip()
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        rings = []
        if gtype == "Polygon" and coords:
            rings.append(coords[0])
        elif gtype == "MultiPolygon":
            for poly in coords:
                if poly and poly[0]:
                    rings.append(poly[0])
        if not name or not rings:
            continue
        # Simplify rings slightly for crisp fast rendering & compute largest-ring centroid + bbox
        simp_rings = []
        best_area = -1.0
        cx, cy = 0.0, 0.0
        minx, maxx, miny, maxy = 180.0, -180.0, 90.0, -90.0
        for ring in rings:
            step = max(1, len(ring) // 160)
            pts = [(float(p[0]), float(p[1])) for p in ring[::step]]
            if len(pts) < 3:
                continue
            simp_rings.append(pts)
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            rminx, rmaxx, rminy, rmaxy = min(xs), max(xs), min(ys), max(ys)
            area = (rmaxx - rminx) * (rmaxy - rminy)
            if area > best_area:
                best_area = area
                cx = sum(xs) / len(xs)
                cy = sum(ys) / len(ys)
            minx, maxx = min(minx, rminx), max(maxx, rmaxx)
            miny, maxy = min(miny, rminy), max(maxy, rmaxy)
        if not simp_rings:
            continue
        # Clamp huge cross-dateline bboxes (like Russia/USA/France overseas) to main landmass around centroid
        if maxx - minx > 160.0:
            span_x = 36.0
            span_y = 22.0
            bbox = (max(-180.0, cx - span_x), min(180.0, cx + span_x), max(-80.0, cy - span_y), min(85.0, cy + span_y))
        else:
            bbox = (minx, maxx, miny, maxy)
        rec = {"name": name, "rings": simp_rings, "cx": cx, "cy": cy, "bbox": bbox}
        countries.append(rec)
        by_name[name.lower()] = rec
    countries.sort(key=lambda c: c["name"])
    _GEO_CACHE = (countries, by_name)
    return _GEO_CACHE


def list_countries() -> list[str]:
    countries, _ = _load_geo()
    return [c["name"] for c in countries]


def _find_country(name: str):
    if not name:
        return None
    countries, by_name = _load_geo()
    low = name.strip().lower()
    if low in by_name:
        return by_name[low]
    aliases = {
        "usa": "united states of america",
        "us": "united states of america",
        "uk": "united kingdom",
        "britain": "united kingdom",
        "uae": "united arab emirates",
        "korea": "south korea",
    }
    if low in aliases and aliases[low] in by_name:
        return by_name[aliases[low]]
    for k, rec in by_name.items():
        if low in k:
            return rec
    return None


# Animated Movie Characters / Movers
CHARACTERS = [
    ("auto", "🤖 Auto-Detect from Script (War / Health / Tech / Story)"),
    ("walker", "🚶 Walking Man (Animated Character)"),
    ("runner", "🏃 Running Character"),
    ("car", "🚗 Car / Road Trip"),
    ("plane", "✈ Airplane / Flight"),
    ("ship", "🚢 Ship / Sea Voyage"),
    ("missile", "🚀 Missile / Strike"),
    ("arrow", "🏹 Classic War Arrow"),
]

# Built-in major cities & story landmarks (lon, lat, landmark_kind)
CITIES = {
    "home": (-77.04, 38.90, "home"),
    "new york": (-74.006, 40.7128, "skyline"),
    "nyc": (-74.006, 40.7128, "skyline"),
    "los angeles": (-118.2437, 34.0522, "skyline"),
    "chicago": (-87.6298, 41.8781, "skyline"),
    "washington": (-77.0369, 38.9072, "monument"),
    "san francisco": (-122.4194, 37.7749, "skyline"),
    "miami": (-80.1918, 25.7617, "skyline"),
    "toronto": (-79.3832, 43.6532, "skyline"),
    "london": (-0.1276, 51.5072, "skyline"),
    "paris": (2.3522, 48.8566, "tower"),
    "berlin": (13.4050, 52.5200, "monument"),
    "rome": (12.4964, 41.9028, "monument"),
    "madrid": (-3.7038, 40.4168, "monument"),
    "moscow": (37.6173, 55.7558, "monument"),
    "kyiv": (30.5234, 50.4501, "monument"),
    "istanbul": (28.9784, 41.0082, "monument"),
    "dubai": (55.2708, 25.2048, "skyline"),
    "riyadh": (46.6753, 24.7136, "skyline"),
    "mecca": (39.8579, 21.3891, "monument"),
    "cairo": (31.2357, 30.0444, "monument"),
    "islamabad": (73.0479, 33.6844, "monument"),
    "lahore": (74.3587, 31.5204, "monument"),
    "karachi": (67.0011, 24.8607, "skyline"),
    "bahawalpur": (71.6836, 29.3956, "home"),
    "delhi": (77.2090, 28.6139, "monument"),
    "mumbai": (72.8777, 19.0760, "skyline"),
    "tokyo": (139.6917, 35.6895, "skyline"),
    "beijing": (116.4074, 39.9042, "monument"),
    "shanghai": (121.4737, 31.2304, "skyline"),
    "seoul": (126.9780, 37.5665, "skyline"),
    "singapore": (103.8198, 1.3521, "skyline"),
    "sydney": (151.2093, -33.8688, "skyline"),
    "tehran": (51.3890, 35.6892, "monument"),
    "kabul": (69.2075, 34.5553, "monument"),
    "gaza": (34.4668, 31.5017, "monument"),
    "jerusalem": (35.2137, 31.7683, "monument"),
    "europe": (10.45, 51.16, "monument"),
    "asia": (95.0, 34.0, "monument"),
    "africa": (21.0, 6.0, "monument"),
    "middle east": (45.0, 29.0, "monument"),
    "america": (-98.5, 39.8, "skyline"),
    "palestine": (35.21, 31.95, "monument"),
    "israel": (34.85, 31.05, "monument"),
    "soviet": (37.62, 55.76, "monument"),
}


def list_places() -> list[str]:
    """Return popular cities/landmarks + all 242 countries."""
    city_names = [
        "Home", "New York", "London", "Paris", "Dubai", "Tokyo", "Istanbul",
        "Islamabad", "Lahore", "Karachi", "Bahawalpur", "Los Angeles", "Chicago",
        "Washington", "Berlin", "Moscow", "Kyiv", "Cairo", "Mecca", "Mumbai",
        "Delhi", "Beijing", "Singapore", "Sydney",
    ]
    return city_names + list_countries()


def _find_place(name: str, is_first: bool = False):
    """Resolve a city, custom 'Home', or country name into a place dict with cx, cy, bbox, landmark."""
    if not name or not name.strip():
        return None
    raw = name.strip()
    low = raw.lower()
    if low in CITIES:
        lon, lat, lm = CITIES[low]
        return {
            "name": raw,
            "cx": lon,
            "cy": lat,
            "bbox": (lon - 6.0, lon + 6.0, lat - 4.0, lat + 4.0),
            "landmark": "home" if (is_first and low == "home") else lm,
            "country_rec": None,
        }
    c = _find_country(raw)
    if c is not None:
        return {
            "name": c["name"],
            "cx": c["cx"],
            "cy": c["cy"],
            "bbox": c["bbox"],
            "landmark": "home" if is_first else "skyline",
            "country_rec": c,
        }
    # Partial city match
    for ck, (lon, lat, lm) in CITIES.items():
        if low in ck or ck in low:
            return {
                "name": raw,
                "cx": lon,
                "cy": lat,
                "bbox": (lon - 6.0, lon + 6.0, lat - 4.0, lat + 4.0),
                "landmark": lm,
                "country_rec": None,
            }
    return None


def extract_route_from_captions(caps: list) -> list[str]:
    """Auto-scan timeline captions for mentioned cities/countries in chronological order."""
    res = analyze_content_for_map(caps, 60.0)
    return [p for _t, p, _lbl in res["timed_stops"]]


def analyze_content_for_map(caps: list, total_dur: float) -> dict:
    """Analyze timed captions/transcript from the user's video or audio to automatically build
    a timestamp-synced multi-stop map movie (places, character/vehicle, theme & chapter headers)."""
    import re
    countries, _ = _load_geo()
    # Build lookup of recognizable place names (longer names first so 'New York' beats 'York')
    place_keys = sorted(
        set(list(CITIES.keys()) + [c["name"].lower() for c in countries if len(c["name"]) >= 4])
        - {"home", "us", "uk", "oman"},
        key=len,
        reverse=True,
    )
    full_text_parts = []
    timed_stops = []  # (t_sec, place_name, chapter_label)
    last_place = ""

    for cap in (caps or []):
        s_t = float(cap.get("s") or 0.0)
        txt = str(cap.get("text") or " ".join(str(w.get("t") or w.get("w") or "") for w in (cap.get("words") or []))).strip()
        if not txt:
            continue
        low = " " + re.sub(r"[^a-z0-9\s]", " ", txt.lower()) + " "
        full_text_parts.append(low)
        for pk in place_keys:
            if f" {pk} " in low:
                pname = pk.title()
                if pname != last_place:
                    snippet = txt[:34].strip()
                    timed_stops.append((s_t, pname, f"{pname.upper()} · {snippet}"))
                    last_place = pname
                break
        if len(timed_stops) >= 12:
            break

    all_txt = " ".join(full_text_parts)

    # Auto-detect story genre -> Character + Map Theme from actual audio/video words
    war_hits = sum(all_txt.count(w) for w in (" war ", " army ", " attack ", " invasion ", " missile ", " bomb ", " battle ", " military ", " nuke ", " strike ", " soldier ", " jang ", " hamla "))
    flight_hits = sum(all_txt.count(w) for w in (" fly ", " flight ", " plane ", " airport ", " airline ", " jet ", " pilot ", " hawai ", " jahaz "))
    sea_hits = sum(all_txt.count(w) for w in (" ship ", " ocean ", " sea ", " navy ", " island ", " port ", " boat ", " titanic ", " samandar "))
    car_hits = sum(all_txt.count(w) for w in (" car ", " drive ", " highway ", " road ", " truck ", " bus ", " gari ", " sarak "))
    tech_hits = sum(all_txt.count(w) for w in (" ai ", " tech ", " youtube ", " money ", " dollar ", " billion ", " startup ", " crypto ", " google ", " apple ", " internet ", " channel "))

    if war_hits >= 2:
        character, style = "missile", "war_red"
    elif sea_hits >= 2:
        character, style = "ship", "blueprint"
    elif flight_hits >= 2:
        character, style = "plane", "emerald_earth"
    elif car_hits >= 2:
        character, style = "car", "sunset_gold"
    elif tech_hits >= 2:
        character, style = "plane", "cyber_neon"
    else:
        character, style = "walker", "auto_new"

    # If audio mentions only 1 place, add a logical cinematic origin/destination pair
    if len(timed_stops) == 1:
        t0, p0, lbl0 = timed_stops[0]
        timed_stops = [(0.0, "Home", f"JOURNEY TO {p0.upper()}"), (max(total_dur * 0.6, t0), p0, lbl0)]
    elif len(timed_stops) == 0:
        # No explicit city/country spoken -> pick topic-matched global journey with real spoken chapter headers
        if tech_hits >= 2:
            fallback = ["San Francisco", "London", "Dubai", "Tokyo"]
        elif war_hits >= 1:
            fallback = ["Berlin", "Kyiv", "Moscow", "Washington"]
        else:
            fallback = ["Home", "London", "Dubai", "New York"]
        n = len(fallback)
        cap_list = list(caps or [])
        for i, pl in enumerate(fallback):
            t_i = (i / float(max(1, n - 1))) * max(2.0, total_dur * 0.85)
            hdr = pl.upper()
            if cap_list:
                c_idx = min(len(cap_list) - 1, int((i / float(n)) * len(cap_list)))
                ct = str(cap_list[c_idx].get("text") or " ".join(str(w.get("t") or w.get("w") or "") for w in (cap_list[c_idx].get("words") or []))).strip()
                if ct:
                    hdr = ct[:36].strip().upper()
            timed_stops.append((t_i, pl, hdr))

    names = [p for _t, p, _l in timed_stops]
    return {
        "timed_stops": timed_stops,
        "character": character,
        "style": style,
        "summary": f"{' → '.join(names[:5])}{'…' if len(names) > 5 else ''} ({character})",
    }


def _draw_landmark(qp: QPainter, pt: QPointF, kind: str, accent: QColor, txt_col: QColor, t: float, arrived: bool = False):
    """Draw animated vector movie landmark: Cozy Home with smoke, New York Skyscraper Skyline, Tower, or Monument."""
    qp.save()
    qp.translate(pt)
    if kind == "home":
        # Cozy Home with warm lit windows + animated rising chimney smoke
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(0, 0, 0, 95))
        qp.drawEllipse(QPointF(0, 12), 20, 6)
        # Chimney + animated smoke puffs
        qp.setBrush(QColor("#78350F"))
        qp.drawRect(QRectF(7, -24, 6, 12))
        for si in range(3):
            sp = (t * 0.9 + si * 0.33) % 1.0
            sx = 10 + math.sin(t * 2.5 + si) * 4.0 + sp * 7.0
            sy = -26 - sp * 18.0
            sr = 2.5 + sp * 4.5
            qp.setBrush(QColor(226, 232, 240, int(150 * (1.0 - sp))))
            qp.drawEllipse(QPointF(sx, sy), sr, sr)
        # House body
        qp.setBrush(QColor("#F8FAFC"))
        qp.setPen(QPen(QColor("#1E293B"), 1.6))
        qp.drawRoundedRect(QRectF(-15, -10, 30, 22), 2, 2)
        # Roof
        qp.setBrush(QColor("#EF4444"))
        qp.drawPolygon(QPolygonF([QPointF(-19, -9), QPointF(0, -25), QPointF(19, -9)]))
        # Door & glowing warm windows
        qp.setBrush(QColor("#92400E"))
        qp.drawRect(QRectF(-4, 0, 8, 12))
        glow = int(200 + 55 * math.sin(t * 4.0))
        qp.setBrush(QColor(253, 224, 71, glow))
        qp.setPen(QPen(QColor("#78350F"), 1.0))
        qp.drawRect(QRectF(-12, -5, 6, 6))
        qp.drawRect(QRectF(6, -5, 6, 6))
    elif kind == "skyline":
        # New York / City Skyscraper Skyline with Empire State spire & twinkling lights
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(0, 0, 0, 110))
        qp.drawEllipse(QPointF(0, 14), 30, 7)
        if arrived:
            rad = 18.0 + 26.0 * ((t * 1.4) % 1.0)
            rc = QColor(accent)
            rc.setAlpha(int(180 * (1.0 - ((t * 1.4) % 1.0))))
            qp.setBrush(Qt.NoBrush)
            qp.setPen(QPen(rc, 2.2))
            qp.drawEllipse(QPointF(0, 4), rad, rad * 0.55)
        buildings = [
            (-24, -18, 11, 30, "#1E293B"),
            (-12, -32, 12, 44, "#334155"),
            (-2, -46, 13, 58, "#0F172A"),   # Center Empire State skyscraper
            (12, -26, 11, 38, "#1E293B"),
            (22, -16, 8, 28, "#334155"),
        ]
        for bx, by, bw, bh, col in buildings:
            qp.setBrush(QColor(col))
            qp.setPen(QPen(QColor("#64748B"), 1.0))
            qp.drawRect(QRectF(bx, by, bw, bh))
            # Glowing windows
            qp.setPen(Qt.NoPen)
            for wy in range(int(by) + 4, int(by + bh) - 4, 6):
                for wx in range(int(bx) + 2, int(bx + bw) - 2, 4):
                    tw = math.sin(t * 3.0 + wx * 1.7 + wy * 0.9)
                    qp.setBrush(QColor("#FDE047") if tw > -0.35 else QColor("#38BDF8"))
                    qp.drawRect(QRectF(wx, wy, 2.2, 3.0))
        # Empire State spire + pulsing red/cyan aviation beacon
        qp.setPen(QPen(QColor("#CBD5E1"), 1.6))
        qp.drawLine(QPointF(4.5, -46), QPointF(4.5, -58))
        beacon_a = int(140 + 115 * abs(math.sin(t * 5.0)))
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(239, 68, 68, beacon_a))
        qp.drawEllipse(QPointF(4.5, -59), 3.2, 3.2)
    elif kind == "tower":
        qp.setPen(QPen(QColor("#FDE68A"), 2.0))
        qp.drawLine(QPointF(-10, 12), QPointF(0, -34))
        qp.drawLine(QPointF(10, 12), QPointF(0, -34))
        qp.drawLine(QPointF(-7, -2), QPointF(7, -2))
        qp.drawLine(QPointF(-4, -15), QPointF(4, -15))
    else:
        # Monument / Capitol dome
        qp.setBrush(QColor("#E2E8F0"))
        qp.setPen(QPen(QColor("#334155"), 1.2))
        qp.drawRect(QRectF(-14, -4, 28, 16))
        qp.drawPie(QRectF(-10, -18, 20, 26), 0, 180 * 16)
        qp.setPen(QPen(accent, 2.0))
        qp.drawLine(QPointF(0, -18), QPointF(0, -26))
    qp.restore()


def _draw_character(qp: QPainter, pt: QPointF, ang: float, char_kind: str, accent: QColor, t: float):
    """Draw animated moving character/vehicle along the route facing `ang`."""
    qp.save()
    qp.translate(pt)
    facing_left = math.cos(ang) < 0.0
    if char_kind in ("walker", "runner"):
        speed = 13.0 if char_kind == "runner" else 8.5
        stride = math.sin(t * speed)
        bob = abs(math.cos(t * speed)) * (3.5 if char_kind == "runner" else 2.0)
        sx = -1.0 if facing_left else 1.0
        qp.scale(sx, 1.0)
        # Soft ground shadow
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(0, 0, 0, 110))
        qp.drawEllipse(QPointF(0, 4), 10, 3.5)
        # Glowing halo ring under character so always visible on any map theme
        qp.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 65))
        qp.drawEllipse(QPointF(0, -12 - bob), 18, 18)
        # Animated legs
        leg_amp = 10.5 if char_kind == "runner" else 7.5
        qp.setPen(QPen(QColor("#F8FAFC"), 3.2, Qt.SolidLine, Qt.RoundCap))
        qp.drawLine(QPointF(0, -9 - bob), QPointF(stride * leg_amp, 2))
        qp.drawLine(QPointF(0, -9 - bob), QPointF(-stride * leg_amp, 2))
        # Backpack
        qp.setBrush(QColor("#F59E0B"))
        qp.setPen(QPen(QColor("#78350F"), 1.2))
        qp.drawRoundedRect(QRectF(-9, -22 - bob, 6, 11), 2, 2)
        # Torso (jacket)
        qp.setPen(QPen(accent, 4.2, Qt.SolidLine, Qt.RoundCap))
        lean = 3.0 if char_kind == "runner" else 1.0
        qp.drawLine(QPointF(0, -9 - bob), QPointF(lean, -22 - bob))
        # Animated arms
        qp.setPen(QPen(QColor("#F8FAFC"), 2.6, Qt.SolidLine, Qt.RoundCap))
        qp.drawLine(QPointF(lean, -20 - bob), QPointF(lean - stride * 7.5, -12 - bob))
        qp.drawLine(QPointF(lean, -20 - bob), QPointF(lean + stride * 7.5, -12 - bob))
        # Head
        qp.setBrush(QColor("#FDE68A"))
        qp.setPen(QPen(QColor("#0F172A"), 1.4))
        qp.drawEllipse(QPointF(lean, -28 - bob), 5.5, 5.5)
    elif char_kind == "car":
        qp.rotate(math.degrees(ang))
        # Headlight beams
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(254, 240, 138, 80))
        qp.drawPolygon(QPolygonF([QPointF(14, -4), QPointF(42, -13), QPointF(42, 13), QPointF(14, 4)]))
        # Car body
        qp.setBrush(accent)
        qp.setPen(QPen(QColor("#0F172A"), 1.5))
        qp.drawRoundedRect(QRectF(-15, -8, 30, 16), 5, 5)
        qp.setBrush(QColor("#BAE6FD"))
        qp.drawRoundedRect(QRectF(-6, -6, 12, 12), 3, 3)
    elif char_kind == "plane":
        qp.rotate(math.degrees(ang))
        qp.setBrush(QColor("#F8FAFC"))
        qp.setPen(QPen(QColor("#0F172A"), 1.4))
        qp.drawPolygon(QPolygonF([
            QPointF(18, 0), QPointF(4, -4), QPointF(-4, -18), QPointF(-9, -18),
            QPointF(-3, -4), QPointF(-14, -3), QPointF(-18, -8), QPointF(-20, -8),
            QPointF(-17, 0), QPointF(-20, 8), QPointF(-18, 8), QPointF(-14, 3),
            QPointF(-3, 4), QPointF(-9, 18), QPointF(-4, 18), QPointF(4, 4),
        ]))
    elif char_kind == "ship":
        qp.rotate(math.degrees(ang))
        # Water wake
        qp.setPen(QPen(QColor(186, 230, 253, 140), 2.0))
        qp.drawLine(QPointF(-14, -4), QPointF(-30, -11))
        qp.drawLine(QPointF(-14, 4), QPointF(-30, 11))
        qp.setBrush(QColor("#E2E8F0"))
        qp.setPen(QPen(QColor("#0F172A"), 1.5))
        qp.drawPolygon(QPolygonF([QPointF(16, 0), QPointF(6, -7), QPointF(-14, -6), QPointF(-14, 6), QPointF(6, 7)]))
        qp.setBrush(accent)
        qp.drawRect(QRectF(-6, -4, 9, 8))
    elif char_kind == "missile":
        qp.rotate(math.degrees(ang))
        # Animated flame
        fl = 10.0 + 7.0 * abs(math.sin(t * 25.0))
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor("#F97316"))
        qp.drawPolygon(QPolygonF([QPointF(-12, -4), QPointF(-12 - fl, 0), QPointF(-12, 4)]))
        qp.setBrush(QColor("#F8FAFC"))
        qp.setPen(QPen(QColor("#DC2626"), 1.4))
        qp.drawPolygon(QPolygonF([QPointF(16, 0), QPointF(6, -4.5), QPointF(-12, -4.5), QPointF(-12, 4.5), QPointF(6, 4.5)]))
    else:
        # Classic sharp arrowhead
        qp.rotate(math.degrees(ang))
        qp.setBrush(QBrush(accent))
        qp.setPen(Qt.NoPen)
        qp.drawPolygon(QPolygonF([QPointF(8, 0), QPointF(-10, -8), QPointF(-6, 0), QPointF(-10, 8)]))
    qp.restore()


def _extract_big_number(txt: str) -> str:
    """Find a dramatic documentary number/year/stat in a sentence (e.g. '6 MILLION', '1939', '$100M')."""
    import re
    m = re.search(r"\b(\d+(?:[.,]\d+)?\s*(?:million|billion|thousand|%|percent)|\$\d+(?:[.,]\d+)?[kmb]?|six million|millions|19\d\d|20\d\d)\b", txt, re.I)
    if not m:
        return ""
    val = m.group(1).strip().upper()
    if val == "SIX MILLION":
        return "6,000,000"
    return val


def build_story_scenes(caps: list, total_dur: float) -> list[dict]:
    """Understand the script/audio's core ideas, keywords, numbers, places & mood (English + Roman Urdu)
    and build a unique multi-scene animated documentary storyboard synced to exact timestamps."""
    import random as _rnd
    import re
    rng = _rnd.Random()  # Different visual themes & angles every single generation!
    countries, _ = _load_geo()
    place_keys = sorted(
        set(list(CITIES.keys()) + [c["name"].lower() for c in countries if len(c["name"]) >= 4])
        - {"home", "us", "uk", "oman"},
        key=len,
        reverse=True,
    )
    if not caps:
        return [{"kind": "map", "s": 0.0, "e": max(5.0, total_dur), "title": "JOURNEY", "places": ["Home", "New York"], "character": "walker", "style": "auto_new"}]

    # Group short captions into ~4.5-7 second documentary beats
    beats = []
    cur_s, cur_e, cur_txt = None, 0.0, []
    for cap in caps:
        s_t = float(cap.get("s") or 0.0)
        e_t = float(cap.get("e") or (s_t + 3.0))
        t_str = str(cap.get("text") or " ".join(str(w.get("t") or w.get("w") or "") for w in (cap.get("words") or []))).strip()
        if not t_str:
            continue
        if cur_s is None:
            cur_s = s_t
        cur_txt.append(t_str)
        cur_e = max(cur_e, e_t)
        if (cur_e - cur_s) >= 2.8 or t_str.endswith((".", "!", "?")):
            beats.append((cur_s, cur_e, " ".join(cur_txt)))
            cur_s, cur_e, cur_txt = None, 0.0, []
    if cur_txt and cur_s is not None:
        beats.append((cur_s, max(cur_e, total_dur), " ".join(cur_txt)))

    if not beats:
        return [{"kind": "title", "s": 0.0, "e": max(5.0, total_dur), "title": "DOCUMENTARY", "sub": "", "accent": "#20D95B"}]

    beats[0] = (0.0, beats[0][1], beats[0][2])
    for i in range(len(beats) - 1):
        beats[i] = (beats[i][0], beats[i + 1][0], beats[i][2])
    beats[-1] = (beats[-1][0], max(total_dur, beats[-1][1]), beats[-1][2])

    # Pool of distinct map themes (keep war_red exclusively for war scripts so non-war maps stay fresh & fitting!)
    map_theme_pool = ["movie_story", "emerald_earth", "sunset_gold", "cyber_neon", "teal_dossier", "blueprint", "archive_paper"]
    rng.shuffle(map_theme_pool)
    map_idx = 0
    last_kind = ""
    used_kinds = set()
    scenes = []

    for idx, (bs, be, txt) in enumerate(beats):
        low = " " + re.sub(r"[^a-z0-9\s\$\%]", " ", txt.lower()) + " "
        found_places = []
        for pk in place_keys:
            if f" {pk} " in low and pk.title() not in found_places:
                found_places.append(pk.title())
                if len(found_places) >= 5:
                    break

        is_war = any(w in low for w in (" war ", " invasion", " invaded", " battle", " soldier", " nazi", " hitler", " missile", " army", " jang ", " hamla", " fauj"))
        is_boom = any(w in low for w in (" explosion", " bomb", " ruins", " disappearing", " falling apart", " catastrophe", " destroy", " fire ", " dhamaka", " tabah"))
        is_vs = any(w in low for w in (" alliance", " versus ", " vs ", " allied ", " axis ", " two major ", " muqabla"))
        is_winter = any(w in low for w in (" winter", " freezing", " snow", " hunger", " survive", " survival", " march", " families", " civilians", " barf", " bhook"))
        is_heart = any(w in low for w in (" heart", " blood", " pulse", " doctor", " hospital", " medical", " health", " disease", " pressure", " cardio", " breath", " lung", " sleep", " fitness", " exercise", " dil ", " sehat", " bimari"))
        is_dna = any(w in low for w in (" dna", " cell", " brain", " mind", " stress", " virus", " immune", " vitamin", " protein", " diet", " sugar", " water", " body", " muscle", " weight", " medicine", " science", " dimagh", " jism"))
        is_space = any(w in low for w in (" space", " planet", " universe", " galaxy", " star", " moon", " mars", " nasa", " rocket", " black hole", " cosmos", " solar", " gravity", " quantum", " kainat", " sitar", " chand"))
        is_crime = any(w in low for w in (" crime", " murder", " killer", " police", " detective", " mystery", " secret", " fbi", " cia", " evidence", " suspect", " prison", " court", " heist", " thriller", " jurm", " qatal", " raaz"))
        is_spiritual = any(w in low for w in (" islam", " allah", " quran", " prophet", " mosque", " masjid", " ramadan", " pray", " faith", " soul", " spiritual", " dua ", " namaz", " deen", " peace", " mindset", " wisdom", " success", " motiv"))
        is_nature = any(w in low for w in (" nature", " forest", " animal", " lion", " tiger", " ocean", " mountain", " river", " climate", " wild", " jungle", " tree", " bird", " shark", " whale", " pahad", " jangal"))
        is_sports = any(w in low for w in (" cricket", " football", " soccer", " match", " goal", " trophy", " champion", " game", " gaming", " esports", " player", " team", " stadium", " world cup", " score", " khel"))
        is_money = any(w in low for w in (" money", " dollar", " billion", " million", " youtube", " revenue", " economy", " market", " stock", " crypto", " profit", " business", " rich", " paise", " karobar", "$"))
        is_tech = any(w in low for w in (" ai ", " artificial", " tech", " internet", " algorithm", " google", " apple", " cyber", " digital", " network", " future", " robot", " software", " coding"))
        is_travel = any(w in low for w in (" walk", " journey", " travel", " road", " car ", " drive", " fly ", " flight", " ship ", " home", " safar", " man "))
        year_m = re.search(r"\b(1[789]\d\d|20[0-3]\d)\b", txt)
        big_num = _extract_big_number(txt)

        words = [w for w in txt.split() if len(w) > 1]
        short_hl = " ".join(words[:5]).upper().rstrip(".,;:")
        sub_hl = " ".join(words[:12])

        # Pick the strongest semantic scene matching this beat's core idea (avoid repeating identical scenes back-to-back)
        if found_places and (len(found_places) >= 2 or not any((is_boom, is_vs, is_heart, is_dna, is_space, is_crime, is_spiritual, is_nature, is_sports))):
            theme = "war_red" if (is_war and map_idx == 0) else map_theme_pool[map_idx % len(map_theme_pool)]
            map_idx += 1
            ch = "missile" if is_war else ("plane" if "flight" in low or "fly" in low else ("ship" if "ship" in low or "ocean" in low else ("car" if "car" in low or "drive" in low else "walker")))
            scenes.append({
                "kind": "map", "s": bs, "e": be, "title": short_hl, "sub": sub_hl,
                "places": found_places if len(found_places) >= 2 else [found_places[0], "London" if found_places[0] != "London" else "New York"],
                "character": ch, "style": theme, "arc_sign": rng.choice([-1.0, 1.0]), "arc_h": rng.uniform(5.0, 14.0),
            })
        elif is_space and last_kind != "space_cosmos":
            scenes.append({"kind": "space_cosmos", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "accent": "#A855F7"})
        elif is_crime and last_kind != "crime_mystery":
            scenes.append({"kind": "crime_mystery", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "accent": "#EF4444"})
        elif is_spiritual and last_kind != "islamic_spiritual":
            scenes.append({"kind": "islamic_spiritual", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "accent": "#EAB308"})
        elif is_nature and last_kind != "nature_wildlife":
            scenes.append({"kind": "nature_wildlife", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "accent": "#22C55E"})
        elif is_sports and last_kind != "sports_gaming":
            scenes.append({"kind": "sports_gaming", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "accent": "#38BDF8"})
        elif is_heart and last_kind != "health_heartbeat":
            scenes.append({"kind": "health_heartbeat", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "accent": "#F43F5E"})
        elif is_dna and last_kind != "health_dna":
            scenes.append({"kind": "health_dna", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "accent": "#14B8A6"})
        elif is_boom and last_kind != "explosion":
            scenes.append({"kind": "explosion", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "accent": "#EF4444"})
        elif is_vs:
            if "allied" in low or "axis" in low:
                left_s, right_s = "ALLIED POWERS", "AXIS POWERS"
            else:
                parts_vs = re.split(r"\b(?:vs\.?|versus|and)\b", txt, maxsplit=1, flags=re.I)
                left_s = (" ".join(parts_vs[0].split()[-2:]) if len(parts_vs) > 1 else "FORCE A").upper()
                right_s = (" ".join(parts_vs[1].split()[:2]) if len(parts_vs) > 1 else "FORCE B").upper()
            scenes.append({"kind": "versus", "s": bs, "e": be, "title": short_hl, "left": left_s, "right": right_s, "accent": "#F59E0B"})
        elif is_money and last_kind != "money_chart" and ("money_chart" not in used_kinds or not (big_num or year_m)):
            scenes.append({"kind": "money_chart", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "num": big_num or "$100M+", "accent": "#20D95B"})
        elif is_tech and last_kind != "tech_network":
            scenes.append({"kind": "tech_network", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "accent": "#38BDF8"})
        elif big_num and not is_boom and last_kind != "stat":
            scenes.append({"kind": "stat", "s": bs, "e": be, "num": big_num, "title": short_hl, "sub": sub_hl, "accent": "#EF4444" if is_war else "#20D95B"})
        elif year_m and last_kind != "timeline_year":
            scenes.append({"kind": "timeline_year", "s": bs, "e": be, "year": year_m.group(1), "title": short_hl, "sub": sub_hl, "accent": "#F59E0B"})
        elif is_winter:
            scenes.append({"kind": "winter_march", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "snow": ("winter" in low or "freezing" in low or "snow" in low or "barf" in low), "accent": "#38BDF8"})
        elif is_travel:
            theme = map_theme_pool[map_idx % len(map_theme_pool)]
            map_idx += 1
            scenes.append({"kind": "map", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "places": ["Home", "New York"], "character": "walker", "style": theme, "arc_sign": rng.choice([-1.0, 1.0]), "arc_h": rng.uniform(5.0, 14.0)})
        else:
            scenes.append({"kind": "title", "s": bs, "e": be, "title": short_hl, "sub": sub_hl, "accent": "#EF4444" if is_war else rng.choice(["#20D95B", "#38BDF8", "#F59E0B"])})
        last_kind = scenes[-1]["kind"]
        used_kinds.add(last_kind)
    return scenes


def _draw_story_scene_frame(qp: QPainter, sc: dict, W: int, H: int, local_u: float, t_sec: float, countries, rng_seed: int):
    """Draw one procedural animated documentary scene (explosion, versus, stat, winter_march, title, or map)."""
    kind = sc["kind"]
    accent = QColor(sc.get("accent") or "#EF4444")
    s_min = min(W, H)

    if kind == "explosion":
        # Dark fiery sky + silhouetted city skyline + animated shockwave blasts + rising embers
        grad = QLinearGradient(0, 0, 0, H)
        grad.setColorAt(0.0, QColor("#0B090C"))
        grad.setColorAt(0.65, QColor("#291010"))
        grad.setColorAt(1.0, QColor("#451A03"))
        qp.fillRect(0, 0, W, H, QBrush(grad))
        # Animated explosion fireballs behind buildings
        for bi, (bx_f, by_f, ph) in enumerate(((0.24, 0.62, 0.0), (0.55, 0.56, 0.35), (0.78, 0.65, 0.68))):
            eu = (local_u * 1.4 + ph) % 1.0
            rad = s_min * (0.04 + 0.24 * _ease_out_cubic(eu))
            cx, cy = W * bx_f, H * by_f
            rg = QRadialGradient(cx, cy, rad)
            a_core = int(230 * (1.0 - eu * 0.75))
            rg.setColorAt(0.0, QColor(254, 240, 138, a_core))
            rg.setColorAt(0.4, QColor(249, 115, 22, int(a_core * 0.85)))
            rg.setColorAt(0.75, QColor(185, 28, 28, int(a_core * 0.45)))
            rg.setColorAt(1.0, QColor(0, 0, 0, 0))
            qp.setPen(Qt.NoPen)
            qp.setBrush(QBrush(rg))
            qp.drawEllipse(QPointF(cx, cy), rad, rad)
            # Shockwave ring
            qp.setBrush(Qt.NoBrush)
            qp.setPen(QPen(QColor(254, 215, 170, int(170 * (1.0 - eu))), 2.5))
            qp.drawEllipse(QPointF(cx, cy), rad * 1.25, rad * 1.25)
        # City skyline silhouette (shaking slightly on impact)
        shake_x = math.sin(t_sec * 38.0) * 3.5
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor("#090A0F"))
        n_b = 18
        bw = W / float(n_b)
        for i in range(n_b):
            bh = H * (0.14 + 0.26 * abs(math.sin(i * 1.9 + rng_seed)))
            qp.drawRect(QRectF(i * bw + shake_x - 4, H - bh, bw + 6, bh + 10))
        # Flying glowing embers
        for ei in range(28):
            ex = ((ei * 73.1 + t_sec * (35 + (ei % 5) * 18)) % (W + 40)) - 20
            ey = H - ((ei * 41.7 + t_sec * (65 + (ei % 4) * 25)) % (H * 0.9))
            qp.setBrush(QColor(251, 146, 60, 195))
            qp.drawEllipse(QPointF(ex, ey), 2.5, 2.5)

    elif kind == "versus":
        # Dramatic split-screen Allied vs Axis / Clash scene
        qp.fillRect(0, 0, W, H, QColor("#0B0F17"))
        poly_l = QPolygonF([QPointF(0, 0), QPointF(W * 0.54, 0), QPointF(W * 0.46, H), QPointF(0, H)])
        poly_r = QPolygonF([QPointF(W * 0.54, 0), QPointF(W, 0), QPointF(W, H), QPointF(W * 0.46, H)])
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor("#0F2942"))
        qp.drawPolygon(poly_l)
        qp.setBrush(QColor("#3B0F14"))
        qp.drawPolygon(poly_r)
        # Glowing diagonal clash line
        qp.setPen(QPen(QColor("#FBBF24"), 4.0))
        qp.drawLine(QPointF(W * 0.54, 0), QPointF(W * 0.46, H))
        # Left & Right slide-in labels
        ez = _ease_out_cubic(min(1.0, local_u / 0.35))
        f_vs = QFont("Segoe UI", max(18, int(s_min * 0.052)), QFont.Black)
        qp.setFont(f_vs)
        qp.setPen(QColor("#93C5FD"))
        qp.drawText(QRectF(-W * 0.15 * (1 - ez), H * 0.36, W * 0.46, H * 0.22), Qt.AlignCenter, sc.get("left", "ALLIED"))
        qp.setPen(QColor("#FCA5A5"))
        qp.drawText(QRectF(W * 0.54 + W * 0.15 * (1 - ez), H * 0.36, W * 0.46, H * 0.22), Qt.AlignCenter, sc.get("right", "AXIS"))
        # Center VS badge
        qp.setBrush(QColor("#111827"))
        qp.setPen(QPen(QColor("#FBBF24"), 3.0))
        qp.drawEllipse(QPointF(W * 0.5, H * 0.47), s_min * 0.075, s_min * 0.075)
        qp.setPen(QColor("#FDE047"))
        qp.drawText(QRectF(W * 0.5 - 50, H * 0.47 - 25, 100, 50), Qt.AlignCenter, "VS")

    elif kind == "stat":
        # Vox/Documentary Big Animated Number & Memorial Spotlight
        grad = QRadialGradient(W * 0.5, H * 0.45, max(W, H) * 0.65)
        grad.setColorAt(0.0, QColor("#1E1B24"))
        grad.setColorAt(1.0, QColor("#08090D"))
        qp.fillRect(0, 0, W, H, QBrush(grad))
        # Subtle grid + floating dust motes
        qp.setPen(QPen(QColor(255, 255, 255, 14), 1.0))
        for gx in range(0, W, 64):
            qp.drawLine(gx, 0, gx, H)
        for gy in range(0, H, 64):
            qp.drawLine(0, gy, W, gy)
        # Animated big stat number
        ez = _ease_out_cubic(min(1.0, local_u / 0.45))
        num_str = sc.get("num", "1939")
        f_num = QFont("Segoe UI", max(32, int(s_min * 0.135)), QFont.Black)
        qp.setFont(f_num)
        qp.setPen(accent)
        qp.drawText(QRectF(40, H * 0.24 - 18 * (1 - ez), W - 80, H * 0.30), Qt.AlignCenter, num_str)
        # Expanding accent bar
        bw = (W * 0.36) * ez
        qp.fillRect(QRectF((W - bw) * 0.5, H * 0.54, bw, 4), accent)

    elif kind == "winter_march":
        # Freezing Winter Battlefield / Human Survival Silhouette Scene
        snow = sc.get("snow", True)
        grad = QLinearGradient(0, 0, 0, H)
        grad.setColorAt(0.0, QColor("#0B1626") if snow else QColor("#121318"))
        grad.setColorAt(0.7, QColor("#1E3A5F") if snow else QColor("#27272A"))
        grad.setColorAt(1.0, QColor("#0F172A"))
        qp.fillRect(0, 0, W, H, QBrush(grad))
        # Ground horizon (moody twilight snow so white documentary headlines stay 100% readable)
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor("#182234" if snow else "#141418"))
        qp.drawRect(QRectF(0, H * 0.72, W, H * 0.28))
        if snow:
            qp.setBrush(QColor(226, 232, 240, 140))
            qp.drawRect(QRectF(0, H * 0.72, W, 4))
        # Animated marching silhouettes walking across the winter horizon
        for si in range(5):
            sx = ((W * (0.12 + si * 0.16) + local_u * W * 0.25) % (W * 0.92)) + W * 0.04
            sy = H * 0.72
            _draw_character(qp, QPointF(sx, sy), 0.0, "walker", QColor("#94A3B8"), t_sec + si * 0.7)
        # Falling snow / cold rain particles
        qp.setPen(Qt.NoPen)
        for pi in range(55):
            px = ((pi * 97.3 + t_sec * (45 + (pi % 4) * 18)) % (W + 20)) - 10
            py = ((pi * 53.1 + t_sec * (95 + (pi % 5) * 30)) % (H + 20)) - 10
            qp.setBrush(QColor(226, 232, 240, 175 if snow else 90))
            qp.drawEllipse(QPointF(px, py), 2.8 if snow else 1.5, 2.8 if snow else 6.0)

    elif kind == "space_cosmos":
        # Animated Deep Space / Galaxy / Ringed Planet / Orbiting Moons
        grad = QRadialGradient(W * 0.5, H * 0.42, max(W, H) * 0.7)
        grad.setColorAt(0.0, QColor("#1E1038"))
        grad.setColorAt(0.6, QColor("#0B0D1F"))
        grad.setColorAt(1.0, QColor("#04050A"))
        qp.fillRect(0, 0, W, H, QBrush(grad))
        qp.setPen(Qt.NoPen)
        for si in range(70):
            sx = ((si * 137.5 + rng_seed * 11) % W)
            sy = ((si * 83.1 + rng_seed * 7) % H)
            tw = int(110 + 145 * abs(math.sin(t_sec * 2.5 + si)))
            qp.setBrush(QColor(248, 250, 252, tw))
            r = 1.2 + (si % 3) * 0.8
            qp.drawEllipse(QPointF(sx, sy), r, r)
        # Glowing ringed planet + orbiting moon
        pc = QPointF(W * 0.5, H * 0.42)
        pr = s_min * 0.14
        pg = QRadialGradient(pc.x() - pr * 0.3, pc.y() - pr * 0.3, pr * 1.4)
        pg.setColorAt(0.0, QColor("#C084FC"))
        pg.setColorAt(0.55, QColor("#6D28D9"))
        pg.setColorAt(1.0, QColor("#1E1B4B"))
        qp.setBrush(QBrush(pg))
        qp.drawEllipse(pc, pr, pr)
        qp.setBrush(Qt.NoBrush)
        qp.setPen(QPen(QColor(216, 180, 254, 165), 3.0))
        qp.save()
        qp.translate(pc)
        qp.rotate(-18.0)
        qp.drawEllipse(QPointF(0, 0), pr * 1.95, pr * 0.48)
        mx = math.cos(t_sec * 1.5) * pr * 2.25
        my = math.sin(t_sec * 1.5) * pr * 0.58
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor("#38BDF8"))
        qp.drawEllipse(QPointF(mx, my), 7.5, 7.5)
        qp.restore()

    elif kind == "crime_mystery":
        # Animated Investigation Evidence Board (Red Strings, Radar Scan & Suspect Pins)
        qp.fillRect(0, 0, W, H, QColor("#0C0A0E"))
        pts = [
            QPointF(W * 0.20, H * 0.26), QPointF(W * 0.46, H * 0.20),
            QPointF(W * 0.76, H * 0.28), QPointF(W * 0.34, H * 0.54), QPointF(W * 0.66, H * 0.52),
        ]
        # Red yarn strings connecting evidence cards
        qp.setPen(QPen(QColor("#DC2626"), 2.2))
        for a, b in ((0, 1), (1, 2), (0, 3), (1, 3), (1, 4), (2, 4), (3, 4)):
            qp.drawLine(pts[a], pts[b])
        for pi, pt in enumerate(pts):
            qp.setBrush(QColor("#1C1917"))
            qp.setPen(QPen(QColor("#57534E"), 1.5))
            qp.drawRoundedRect(QRectF(pt.x() - 34, pt.y() - 22, 68, 44), 4, 4)
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor("#EF4444"))
            qp.drawEllipse(QPointF(pt.x(), pt.y() - 18), 5.0, 5.0)
        # Moving spotlight / magnifying lens scan
        lx = W * (0.25 + 0.50 * (0.5 + 0.5 * math.sin(t_sec * 1.3)))
        ly = H * (0.36 + 0.12 * math.cos(t_sec * 1.7))
        qp.setBrush(QColor(239, 68, 68, 28))
        qp.setPen(QPen(QColor("#FCA5A5"), 2.5))
        qp.drawEllipse(QPointF(lx, ly), s_min * 0.13, s_min * 0.13)

    elif kind == "islamic_spiritual":
        # Animated Golden Crescent, Twinkling Stars & Sacred Geometric Mandala (Islamic / Spiritual / Mindset)
        grad = QLinearGradient(0, 0, 0, H)
        grad.setColorAt(0.0, QColor("#041C15"))
        grad.setColorAt(0.6, QColor("#0A2E23"))
        grad.setColorAt(1.0, QColor("#061310"))
        qp.fillRect(0, 0, W, H, QBrush(grad))
        # Rotating golden geometric star mandala
        qp.save()
        qp.translate(W * 0.5, H * 0.42)
        qp.rotate(t_sec * 8.0)
        qp.setBrush(Qt.NoBrush)
        qp.setPen(QPen(QColor(234, 179, 8, 70), 1.8))
        r_m = s_min * 0.24
        for rot in (0, 30, 60):
            qp.save()
            qp.rotate(rot)
            qp.drawRect(QRectF(-r_m * 0.7, -r_m * 0.7, r_m * 1.4, r_m * 1.4))
            qp.restore()
        qp.restore()
        # Glowing golden crescent moon
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor("#FACC15"))
        qp.drawEllipse(QPointF(W * 0.5, H * 0.40), 42, 42)
        qp.setBrush(QColor("#08271E"))
        qp.drawEllipse(QPointF(W * 0.5 + 14, H * 0.40 - 6), 36, 36)
        for si in range(28):
            sx = ((si * 119.0 + rng_seed * 9) % W)
            sy = ((si * 47.0) % (H * 0.65))
            tw = int(90 + 160 * abs(math.sin(t_sec * 3.0 + si)))
            qp.setBrush(QColor(254, 240, 138, tw))
            qp.drawEllipse(QPointF(sx, sy), 2.2, 2.2)

    elif kind == "nature_wildlife":
        # Animated Mountains, Rising Golden Sun, Shimmering River & Flying Birds
        grad = QLinearGradient(0, 0, 0, H)
        grad.setColorAt(0.0, QColor("#0B253C"))
        grad.setColorAt(0.55, QColor("#1D4E56"))
        grad.setColorAt(1.0, QColor("#0C261E"))
        qp.fillRect(0, 0, W, H, QBrush(grad))
        # Glowing rising sun
        sun_y = H * (0.48 - 0.08 * local_u)
        sg = QRadialGradient(W * 0.5, sun_y, s_min * 0.22)
        sg.setColorAt(0.0, QColor("#FEF08A"))
        sg.setColorAt(0.45, QColor(245, 158, 11, 180))
        sg.setColorAt(1.0, QColor(245, 158, 11, 0))
        qp.setPen(Qt.NoPen)
        qp.setBrush(QBrush(sg))
        qp.drawEllipse(QPointF(W * 0.5, sun_y), s_min * 0.22, s_min * 0.22)
        # Layered mountain silhouettes
        qp.setBrush(QColor("#0F2D27"))
        qp.drawPolygon(QPolygonF([QPointF(0, H), QPointF(0, H * 0.62), QPointF(W * 0.22, H * 0.36), QPointF(W * 0.48, H * 0.58), QPointF(W * 0.74, H * 0.32), QPointF(W, H * 0.56), QPointF(W, H)]))
        qp.setBrush(QColor("#091E1B"))
        qp.drawPolygon(QPolygonF([QPointF(0, H), QPointF(W * 0.15, H * 0.52), QPointF(W * 0.42, H * 0.68), QPointF(W * 0.68, H * 0.48), QPointF(W, H * 0.66), QPointF(W, H)]))
        # Flying birds silhouettes
        qp.setPen(QPen(QColor("#E2E8F0"), 2.0))
        for bi in range(5):
            bx = ((W * 0.15 + bi * 55 + t_sec * 42) % (W + 40)) - 20
            by = H * 0.24 + math.sin(t_sec * 3.0 + bi) * 14
            wing = math.sin(t_sec * 9.0 + bi) * 6
            qp.drawLine(QPointF(bx - 8, by + wing), QPointF(bx, by))
            qp.drawLine(QPointF(bx, by), QPointF(bx + 8, by + wing))

    elif kind == "sports_gaming":
        # Animated Stadium Spotlight Beams + Neon Energy Pulses
        qp.fillRect(0, 0, W, H, QColor("#070B16"))
        # Sweeping stadium light beams
        for si, (ox, col) in enumerate(((W * 0.15, QColor(56, 189, 248, 50)), (W * 0.85, QColor(32, 217, 91, 50)))):
            sw = math.sin(t_sec * 1.8 + si * 2.0) * W * 0.25
            qp.setPen(Qt.NoPen)
            qp.setBrush(col)
            qp.drawPolygon(QPolygonF([QPointF(ox, 0), QPointF(W * 0.5 + sw - 120, H), QPointF(W * 0.5 + sw + 120, H)]))
        # Pulsing arena energy rings
        for ri in range(3):
            ru = (t_sec * 0.8 + ri * 0.33) % 1.0
            rad = s_min * (0.08 + 0.34 * ru)
            qp.setBrush(Qt.NoBrush)
            qp.setPen(QPen(QColor(56, 189, 248, int(190 * (1.0 - ru))), 2.8))
            qp.drawEllipse(QPointF(W * 0.5, H * 0.44), rad, rad * 0.5)

    elif kind == "health_heartbeat":
        # Animated Medical ECG Heartbeat Waveform + Pulsing Heart Glow + Vital HUD
        grad = QRadialGradient(W * 0.5, H * 0.42, max(W, H) * 0.65)
        grad.setColorAt(0.0, QColor("#220D16"))
        grad.setColorAt(1.0, QColor("#070A10"))
        qp.fillRect(0, 0, W, H, QBrush(grad))
        # Subtle medical monitor grid
        qp.setPen(QPen(QColor(244, 63, 94, 22), 1.0))
        for gx in range(0, W, 48):
            qp.drawLine(gx, 0, gx, H)
        for gy in range(0, H, 48):
            qp.drawLine(0, gy, W, gy)
        # Pulsing glowing heart emblem at top-center
        beat = abs(math.sin(t_sec * 4.2)) ** 6
        h_scale = 1.0 + 0.16 * beat
        qp.save()
        qp.translate(W * 0.5, H * 0.27)
        qp.scale(h_scale, h_scale)
        glow = QRadialGradient(0, 0, 56)
        glow.setColorAt(0.0, QColor(244, 63, 94, int(140 + 80 * beat)))
        glow.setColorAt(1.0, QColor(244, 63, 94, 0))
        qp.setPen(Qt.NoPen)
        qp.setBrush(QBrush(glow))
        qp.drawEllipse(QPointF(0, 0), 56, 56)
        hp = QPainterPath()
        hp.moveTo(0, 18)
        hp.cubicTo(-32, -4, -26, -30, 0, -10)
        hp.cubicTo(26, -30, 32, -4, 0, 18)
        qp.setBrush(QColor("#F43F5E"))
        qp.setPen(QPen(QColor("#FDA4AF"), 2.0))
        qp.drawPath(hp)
        qp.restore()
        # Live scrolling ECG waveform across middle
        cy = H * 0.54
        path = QPainterPath(QPointF(40, cy))
        for x in range(40, W - 40, 4):
            phase = ((x * 0.014) - t_sec * 1.8) % 1.0
            dy = 0.0
            if 0.42 < phase < 0.46:
                dy = 14.0
            elif 0.46 <= phase < 0.50:
                dy = -72.0 * math.sin((phase - 0.46) / 0.04 * math.pi)
            elif 0.50 <= phase < 0.54:
                dy = 26.0 * math.sin((phase - 0.50) / 0.04 * math.pi)
            elif 0.60 <= phase < 0.68:
                dy = -16.0 * math.sin((phase - 0.60) / 0.08 * math.pi)
            path.lineTo(QPointF(x, cy + dy))
        qp.setBrush(Qt.NoBrush)
        qp.setPen(QPen(QColor(244, 63, 94, 70), 8.0, Qt.SolidLine, Qt.RoundCap))
        qp.drawPath(path)
        qp.setPen(QPen(QColor("#FB7185"), 2.8, Qt.SolidLine, Qt.RoundCap))
        qp.drawPath(path)

    elif kind == "health_dna":
        # Animated Rotating DNA Double Helix + Floating Bio-Cells (Health / Science / Brain)
        grad = QRadialGradient(W * 0.5, H * 0.45, max(W, H) * 0.68)
        grad.setColorAt(0.0, QColor("#0A2229"))
        grad.setColorAt(1.0, QColor("#060B10"))
        qp.fillRect(0, 0, W, H, QBrush(grad))
        # Floating translucent cells in background
        qp.setPen(Qt.NoPen)
        for ci in range(18):
            cx = ((ci * 91.0 + t_sec * (16 + (ci % 3) * 10)) % (W + 40)) - 20
            cy = ((ci * 57.0 - t_sec * (10 + (ci % 4) * 6)) % (H + 40)) - 20
            r = 10 + (ci % 4) * 6
            qp.setBrush(QColor(20, 184, 166, 38))
            qp.drawEllipse(QPointF(cx, cy), r, r)
            qp.setBrush(QColor(94, 234, 212, 65))
            qp.drawEllipse(QPointF(cx, cy), r * 0.35, r * 0.35)
        # Horizontal rotating DNA double helix across center
        cy_m = H * 0.44
        amp = s_min * 0.14
        pts1, pts2 = [], []
        for i in range(36):
            fx = W * 0.10 + (W * 0.80) * (i / 35.0)
            ph = i * 0.42 - t_sec * 3.2
            y1 = cy_m + math.sin(ph) * amp
            y2 = cy_m - math.sin(ph) * amp
            pts1.append(QPointF(fx, y1))
            pts2.append(QPointF(fx, y2))
            if i % 2 == 0:
                qp.setPen(QPen(QColor(94, 234, 212, 130), 2.0))
                qp.drawLine(QPointF(fx, y1), QPointF(fx, y2))
        for strand, col in ((pts1, "#14B8A6"), (pts2, "#38BDF8")):
            sp = QPainterPath(strand[0])
            for pt in strand[1:]:
                sp.lineTo(pt)
            qp.setBrush(Qt.NoBrush)
            qp.setPen(QPen(QColor(col), 4.0, Qt.SolidLine, Qt.RoundCap))
            qp.drawPath(sp)
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor("#F0FDFA"))
            for pt in strand[::2]:
                qp.drawEllipse(pt, 4.5, 4.5)

    elif kind == "money_chart":
        # Animated Vox-style Finance / YouTube / Business Rising Chart
        qp.fillRect(0, 0, W, H, QColor("#081018"))
        qp.setPen(QPen(QColor(32, 217, 91, 24), 1.0))
        for gy in range(80, int(H * 0.72), 64):
            qp.drawLine(60, gy, W - 60, gy)
        n_bars = 9
        ez = _ease_out_cubic(min(1.0, local_u / 0.65))
        pts = []
        bar_w = (W - 220) / float(n_bars)
        for bi in range(n_bars):
            frac = (0.18 + 0.75 * ((bi + 1) / float(n_bars)) ** 1.35) * ez
            bh = H * 0.44 * frac
            bx = 110 + bi * bar_w
            by = H * 0.66 - bh
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(32, 217, 91, 70 + bi * 16))
            qp.drawRoundedRect(QRectF(bx + 8, by, bar_w - 16, bh), 5, 5)
            pts.append(QPointF(bx + bar_w * 0.5, by - 6))
        if len(pts) >= 2:
            path = QPainterPath(pts[0])
            for pt in pts[1:]:
                path.lineTo(pt)
            qp.setBrush(Qt.NoBrush)
            qp.setPen(QPen(QColor("#3CF076"), 3.5, Qt.SolidLine, Qt.RoundCap))
            qp.drawPath(path)
            qp.setBrush(QColor("#FDE047"))
            qp.setPen(Qt.NoPen)
            qp.drawEllipse(pts[-1], 7, 7)

    elif kind == "tech_network":
        # Animated AI / Cyber / Global Network Nodes & Data Pulses
        qp.fillRect(0, 0, W, H, QColor("#070B14"))
        nodes = [
            QPointF(W * (0.12 + 0.76 * ((i * 37 + rng_seed) % 100) / 100.0),
                    H * (0.14 + 0.52 * ((i * 61 + rng_seed * 3) % 100) / 100.0))
            for i in range(14)
        ]
        qp.setPen(QPen(QColor(56, 189, 248, 70), 1.4))
        for i in range(len(nodes)):
            for j in range(i + 1, min(len(nodes), i + 4)):
                qp.drawLine(nodes[i], nodes[j])
                pu = (t_sec * 0.7 + (i + j) * 0.19) % 1.0
                px = nodes[i].x() + (nodes[j].x() - nodes[i].x()) * pu
                py = nodes[i].y() + (nodes[j].y() - nodes[i].y()) * pu
                qp.setBrush(QColor("#20D95B"))
                qp.drawEllipse(QPointF(px, py), 3.0, 3.0)
        for ni, nd in enumerate(nodes):
            rad = 6.0 + 2.5 * math.sin(t_sec * 4.0 + ni)
            qp.setBrush(QColor("#38BDF8"))
            qp.setPen(QPen(QColor("#E0F2FE"), 1.5))
            qp.drawEllipse(nd, rad, rad)

    elif kind == "timeline_year":
        # Animated Historical Timeline Scrubber zooming onto the Year
        qp.fillRect(0, 0, W, H, QColor("#0C0F16"))
        yr = int(sc.get("year") or 1939)
        cy = H * 0.44
        qp.setPen(QPen(QColor("#334155"), 3.0))
        qp.drawLine(QPointF(40, cy), QPointF(W - 40, cy))
        ez = _ease_out_cubic(min(1.0, local_u / 0.55))
        shift = (1.0 - ez) * 180.0
        for off in range(-4, 5):
            tx = W * 0.5 + off * 140.0 + shift
            is_c = (off == 0)
            qp.setPen(QPen(accent if is_c else QColor("#64748B"), 3.0 if is_c else 1.5))
            qp.drawLine(QPointF(tx, cy - (26 if is_c else 12)), QPointF(tx, cy + (26 if is_c else 12)))
            qp.setFont(QFont("Segoe UI", max(14, int(s_min * (0.065 if is_c else 0.025))), QFont.Black if is_c else QFont.DemiBold))
            qp.setPen(accent if is_c else QColor("#64748B"))
            qp.drawText(QRectF(tx - 90, cy - (95 if is_c else 48), 180, 60), Qt.AlignCenter, str(yr + off))

    else:
        # Cinematic Documentary Title / Chapter Card
        grad = QRadialGradient(W * 0.5, H * 0.48, max(W, H) * 0.65)
        grad.setColorAt(0.0, QColor("#19202B"))
        grad.setColorAt(1.0, QColor("#07090D"))
        qp.fillRect(0, 0, W, H, QBrush(grad))
        for di in range(22):
            dx = ((di * 113.0 + t_sec * 18.0) % W)
            dy = ((di * 67.0 - t_sec * 12.0) % H)
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 70))
            qp.drawEllipse(QPointF(dx, dy), 3.0, 3.0)

    # Bottom documentary headline + subtitle card (for all non-map scenes)
    ez = _ease_out_cubic(min(1.0, local_u / 0.25))
    title_txt = sc.get("title", "")
    sub_txt = sc.get("sub", "")
    if title_txt:
        f_t = QFont("Segoe UI", max(16, int(s_min * 0.038)), QFont.Black)
        qp.setFont(f_t)
        ty = H * (0.61 if kind == "stat" else (0.36 if kind == "title" else 0.75))
        qp.setPen(QColor(248, 250, 252, int(255 * ez)))
        qp.drawText(QRectF(48, ty, W - 96, 68), Qt.AlignCenter | Qt.TextWordWrap, title_txt)
    if sub_txt and kind != "versus":
        f_s = QFont("Segoe UI", max(12, int(s_min * 0.024)), QFont.DemiBold)
        qp.setFont(f_s)
        sy = H * (0.74 if kind == "stat" else (0.50 if kind == "title" else 0.85))
        qp.setPen(QColor(203, 213, 225, int(220 * ez)))
        qp.drawText(QRectF(64, sy, W - 128, 48), Qt.AlignCenter | Qt.TextWordWrap, sub_txt)


def render_story_movie(
    out_path: str,
    caps: list,
    duration: float,
    width: int = 1280,
    height: int = 720,
    fps: int = 24,
    on_progress=None,
    cancel=None,
) -> tuple[str, list[dict]]:
    """Render a FULL multi-scene animated documentary movie synced to the script/audio's keywords & core ideas!
    Combines animated maps, city explosions, versus clashes, big-number stats, winter marching scenes & title cards."""
    import random as _rnd
    countries, _ = _load_geo()
    scenes = build_story_scenes(caps, duration)
    W = max(320, int(width) // 2 * 2)
    H = max(240, int(height) // 2 * 2)
    dur = max(3.0, min(3600.0, float(duration)))
    fps_i = 24 if dur > 30.0 else max(15, min(30, int(fps)))
    n_frames = int(round(dur * fps_i))
    rng_seed = _rnd.randint(1, 9999)

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    hw = M.gpu_encoder()
    venc = (M.hw_venc(hw, fast=True, quality="high") + ["-pix_fmt", "yuv420p"]) if hw else [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p"
    ]
    flags = M.NOWIN | (0x00004000 if os.name == "nt" else 0)
    cmd = [
        tool("ffmpeg"), "-nostdin", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(fps_i), "-i", "-",
    ] + venc + ["-movflags", "+faststart", out_path]

    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    try:
        for fi in range(n_frames):
            if cancel is not None and cancel.is_set():
                p.kill()
                raise RuntimeError("Cancelled")
            t_sec = fi / float(fps_i)
            # Find active scene at timestamp t_sec
            sc = scenes[-1]
            for cand in scenes:
                if cand["s"] <= t_sec < cand["e"]:
                    sc = cand
                    break
            sc_dur = max(0.25, sc["e"] - sc["s"])
            local_u = max(0.0, min(1.0, (t_sec - sc["s"]) / sc_dur))

            qp = QPainter(img)
            qp.setRenderHint(QPainter.Antialiasing, True)
            if sc["kind"] == "map":
                # Render animated map scene directly inline for this beat!
                pal = MAP_STYLES.get(sc.get("style") or "war_red") or MAP_STYLES["war_red"]
                pl_objs = [_find_place(nm, is_first=(i == 0)) for i, nm in enumerate(sc.get("places") or ["Europe", "Germany"])]
                pl_objs = [x for x in pl_objs if x is not None]
                if not pl_objs:
                    pl_objs = [_find_place("Germany", is_first=True), _find_place("Poland", is_first=False)]
                lons = [x["cx"] for x in pl_objs]
                lats = [x["cy"] for x in pl_objs]
                cx = sum(lons) / len(lons)
                cy = sum(lats) / len(lats)
                span = max(24.0, min(145.0, max((max(lons) - min(lons)) * 2.0 + 16.0, (max(lats) - min(lats)) * 2.6 + 16.0))) * (1.12 - 0.18 * local_u)
                scale = W / max(10.0, span)
                proj = lambda lo, la: QPointF(W * 0.5 + (lo - cx) * scale, H * 0.5 - (la - cy) * scale * 1.15)
                qp.fillRect(0, 0, W, H, QColor(pal["ocean"]))
                qp.setPen(QPen(QColor(pal["border"]), 1.0))
                hnames = {x["country_rec"]["name"] for x in pl_objs if x.get("country_rec")}
                for rec in countries:
                    b = rec["bbox"]
                    if rec["name"] not in hnames and (b[1] < cx - span * 0.75 or b[0] > cx + span * 0.75):
                        continue
                    qp.setBrush(QColor(pal["focus_fill"]) if rec["name"] in hnames else QColor(pal["land"]))
                    for ring in rec["rings"]:
                        qp.drawPolygon(QPolygonF([proj(pt[0], pt[1]) for pt in ring]))
                # Animated invasion/journey routes between all places in this scene
                c_arr = QColor(pal["arrow"])
                n_legs = max(0, len(pl_objs) - 1)
                if n_legs > 0:
                    pos_l = local_u * n_legs
                    al = min(n_legs - 1, int(pos_l))
                    lu = _ease_in_out(min(1.0, max(0.0, pos_l - al)))
                    last_pt = proj(pl_objs[0]["cx"], pl_objs[0]["cy"])
                    prev_pt = last_pt
                    for li in range(al + 1):
                        pA, pB = pl_objs[li], pl_objs[li + 1]
                        su = 1.0 if li < al else lu
                        path = QPainterPath(proj(pA["cx"], pA["cy"]))
                        for s_i in range(1, max(2, int(28 * su)) + 1):
                            tb = s_i / 28.0
                            mid_lo = (pA["cx"] + pB["cx"]) * 0.5
                            mid_la = (pA["cy"] + pB["cy"]) * 0.5 + float(sc.get("arc_sign", 1.0)) * float(sc.get("arc_h", 8.0))
                            omt = 1.0 - tb
                            pt_s = proj(omt * omt * pA["cx"] + 2 * omt * tb * mid_lo + tb * tb * pB["cx"],
                                        omt * omt * pA["cy"] + 2 * omt * tb * mid_la + tb * tb * pB["cy"])
                            if li == al:
                                prev_pt, last_pt = last_pt, pt_s
                            path.lineTo(pt_s)
                        qp.setBrush(Qt.NoBrush)
                        qp.setPen(QPen(c_arr, 4.0, Qt.SolidLine, Qt.RoundCap))
                        qp.drawPath(path)
                    ang = math.atan2(last_pt.y() - prev_pt.y(), last_pt.x() - prev_pt.x())
                    _draw_character(qp, last_pt, ang, sc.get("character") or "missile", c_arr, t_sec)
                for pl in pl_objs:
                    _draw_landmark(qp, proj(pl["cx"], pl["cy"]), pl["landmark"], c_arr, QColor(pal["text"]), t_sec, arrived=True)
                # Scene header
                f_h = QFont("Segoe UI", max(14, int(min(W, H) * 0.03)), QFont.Bold)
                qp.setFont(f_h)
                qp.setBrush(QColor(15, 23, 42, 220))
                qp.setPen(QPen(c_arr, 1.8))
                hb = QRectF(26, 24, min(W - 52, qp.fontMetrics().horizontalAdvance(sc["title"]) + 32), 44)
                qp.drawRoundedRect(hb, 7, 7)
                qp.setPen(QColor("#F8FAFC"))
                qp.drawText(hb, Qt.AlignCenter, sc["title"])
            else:
                _draw_story_scene_frame(qp, sc, W, H, local_u, t_sec, countries, rng_seed)

            # Smooth cinema fade-in/out at scene cuts + vignette
            if local_u < 0.08:
                qp.fillRect(0, 0, W, H, QColor(0, 0, 0, int(180 * (1.0 - local_u / 0.08))))
            vg = QRadialGradient(W * 0.5, H * 0.5, max(W, H) * 0.72)
            vg.setColorAt(0.55, QColor(0, 0, 0, 0))
            vg.setColorAt(1.0, QColor(0, 0, 0, 125))
            qp.fillRect(0, 0, W, H, QBrush(vg))
            qp.end()

            p.stdin.write(bytes(img.constBits()))
            if on_progress and (fi % 6 == 0 or fi == n_frames - 1):
                on_progress((fi + 1) / float(n_frames), f"Scene {scenes.index(sc) + 1}/{len(scenes)} ({sc['kind']}) · frame {fi + 1}/{n_frames}")

        p.stdin.close()
        err = p.stderr.read().decode("utf-8", "replace")
        p.wait()
        if p.returncode != 0 or not os.path.isfile(out_path) or os.path.getsize(out_path) < 1024:
            raise RuntimeError("Story movie render failed: " + err[-300:])
        return out_path, scenes
    finally:
        try:
            if p.stdin and not p.stdin.closed:
                p.stdin.close()
        except Exception:
            pass
        try:
            p.stderr.close()
        except Exception:
            pass


def _ease_out_cubic(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1.0 - (1.0 - x) ** 3


def _ease_in_out(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3.0 - 2.0 * x)


def render_map_clip(
    out_path: str,
    focus_country: str,
    target_country: str = "",
    style: str = "auto_new",
    duration: float = 5.0,
    width: int = 1280,
    height: int = 720,
    fps: int = 30,
    label: str = "",
    character: str = "walker",
    stops: list[str] | None = None,
    timed_stops: list[tuple[float, str, str]] | None = None,
    on_progress=None,
    cancel=None,
) -> str:
    """Render a full-length animated documentary/story movie map to `out_path` (MP4).
    Supports multi-stop journeys, full 5–60 min audio durations, animated walking/vehicle characters,
    animated roads, Home & New York skyscraper landmarks, and cinematic follow-camera."""
    countries, _ = _load_geo()
    import random as _rnd
    rng = _rnd.Random()  # Fresh unique variation every single generation!
    real_styles = [k for k in MAP_STYLES.keys() if k != "auto_new"]
    chosen_style = rng.choice(real_styles) if (style == "auto_new" or style not in MAP_STYLES) else style
    pal = MAP_STYLES[chosen_style]
    # Per-render cinematic variation: unique curve arch height/direction, drifting clouds, camera framing
    arc_sign = rng.choice([-1.0, 1.0])
    arc_scale = rng.uniform(0.16, 0.30)
    cam_bias = rng.uniform(0.65, 0.80)
    clouds = [
        (rng.uniform(0.0, 1.0), rng.uniform(0.08, 0.92), rng.uniform(45.0, 115.0), rng.uniform(0.008, 0.022), rng.randint(14, 28))
        for _ in range(7)
    ]

    # Build ordered list of story stops (supports timestamp-synced audio stops, cities, and all 242 countries)
    places = []
    stop_times = []
    stop_headers = []
    if timed_stops:
        for idx, (st_t, name, hdr) in enumerate(timed_stops):
            pl = _find_place(name, is_first=(idx == 0))
            if pl is not None:
                places.append(pl)
                stop_times.append(max(0.0, float(st_t)))
                stop_headers.append(str(hdr or name.upper()))
    if not places:
        raw_stops = [s.strip() for s in (stops or []) if (s or "").strip()]
        if not raw_stops:
            if (focus_country or "").strip():
                raw_stops.append(focus_country.strip())
            if (target_country or "").strip():
                raw_stops.append(target_country.strip())
        for idx, name in enumerate(raw_stops):
            pl = _find_place(name, is_first=(idx == 0))
            if pl is not None:
                places.append(pl)
                stop_headers.append("")
    if not places:
        raise RuntimeError(f"Place / country not found: {focus_country}")

    W = max(320, int(width) // 2 * 2)
    H = max(240, int(height) // 2 * 2)
    dur = max(2.0, min(3600.0, float(duration)))
    # Use 24 fps for long full-video movies (>30s) for fast rendering + cinematic movie cadence
    fps_i = 24 if dur > 30.0 else max(15, min(60, int(fps)))
    n_frames = int(round(dur * fps_i))
    n_legs = max(0, len(places) - 1)

    # Precompute camera framing for single-place vs multi-stop journey
    all_lons = [pl["cx"] for pl in places]
    all_lats = [pl["cy"] for pl in places]
    route_dx = max(all_lons) - min(all_lons)
    route_dy = max(all_lats) - min(all_lats)
    overview_span = max(22.0, min(165.0, max(route_dx * 1.9 + 14.0, route_dy * 2.5 + 14.0)))
    closeup_span = max(14.0, min(42.0, overview_span * 0.55))

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    hw = M.gpu_encoder()
    venc = (M.hw_venc(hw, fast=True, quality="high") + ["-pix_fmt", "yuv420p"]) if hw else [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p"
    ]
    flags = M.NOWIN | (0x00004000 if os.name == "nt" else 0)
    cmd = [
        tool("ffmpeg"), "-nostdin", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(fps_i), "-i", "-",
    ] + venc + ["-movflags", "+faststart", out_path]

    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)

    c_ocean = QColor(pal["ocean"])
    c_grid = QColor(pal["grid"])
    c_land = QColor(pal["land"])
    c_border = QColor(pal["border"])
    c_f1 = QColor(pal["focus_fill"])
    c_e1 = QColor(pal["focus_edge"])
    c_f2 = QColor(pal["target_fill"])
    c_e2 = QColor(pal["target_edge"])
    c_arr = QColor(pal["arrow"])
    c_txt = QColor(pal["text"])
    c_bg = QColor(pal["badge_bg"])
    c_bg.setAlpha(220)
    highlight_recs = {pl["country_rec"]["name"]: idx for idx, pl in enumerate(places) if pl.get("country_rec")}

    def _leg_point(p0_lon, p0_lat, p1_lon, p1_lat, t_b):
        """Quadratic curved geographic path between two places (unique arc variation each render)."""
        mid_lon = (p0_lon + p1_lon) * 0.5
        mid_lat = (p0_lat + p1_lat) * 0.5
        dist = math.hypot(p1_lon - p0_lon, p1_lat - p0_lat)
        ctrl_lat = max(-78.0, min(82.0, mid_lat + arc_sign * min(20.0, dist * arc_scale)))
        omt = 1.0 - t_b
        lon = omt * omt * p0_lon + 2.0 * omt * t_b * mid_lon + t_b * t_b * p1_lon
        lat = omt * omt * p0_lat + 2.0 * omt * t_b * ctrl_lat + t_b * t_b * p1_lat
        return lon, lat

    try:
        for fi in range(n_frames):
            if cancel is not None and cancel.is_set():
                p.kill()
                raise RuntimeError("Cancelled")
            t_sec = fi / float(fps_i)
            u = fi / max(1.0, float(n_frames - 1))

            # Compute current traveler position & cinematic follow-camera
            if n_legs == 0:
                ez = _ease_in_out(min(1.0, u / 0.55))
                cx = places[0]["cx"] * (0.75 + 0.25 * ez)
                cy = places[0]["cy"] * (0.75 + 0.25 * ez)
                span = (overview_span * 2.1 + (closeup_span - overview_span * 2.1) * ez) * (1.0 - 0.06 * u)
                active_leg = 0
                leg_u = 0.0
                trav_lon, trav_lat = places[0]["cx"], places[0]["cy"]
            else:
                if len(stop_times) == len(places) and n_legs > 0:
                    # Timestamp-synced to actual spoken audio/video stops!
                    active_leg = 0
                    leg_u = 0.0
                    for li in range(n_legs):
                        tA = stop_times[li]
                        tB = max(tA + 0.4, stop_times[li + 1] if li + 1 < len(stop_times) else dur)
                        if t_sec >= tB:
                            active_leg = li
                            leg_u = 1.0
                        elif t_sec >= tA:
                            active_leg = li
                            leg_u = _ease_in_out((t_sec - tA) / max(0.25, tB - tA))
                            break
                        else:
                            active_leg = li
                            leg_u = 0.0
                            break
                    travel_u = (active_leg + leg_u) / float(n_legs)
                else:
                    # 0.00..0.10 intro zoom on Origin, 0.10..0.90 smooth travel across all legs, 0.90..1.00 arrival zoom
                    if u < 0.10:
                        travel_u = 0.0
                    elif u > 0.90:
                        travel_u = 1.0
                    else:
                        travel_u = (u - 0.10) / 0.80
                    leg_pos = travel_u * n_legs
                    active_leg = min(n_legs - 1, int(leg_pos))
                    leg_u = _ease_in_out(min(1.0, max(0.0, leg_pos - active_leg)))
                pA, pB = places[active_leg], places[active_leg + 1]
                trav_lon, trav_lat = _leg_point(pA["cx"], pA["cy"], pB["cx"], pB["cy"], leg_u)

                # Smooth cinematic follow camera: zoom in at Start & End, wide scenic pan mid-journey
                cam_zoom_env = math.sin(travel_u * math.pi)
                span = closeup_span + (overview_span - closeup_span) * (0.35 + 0.65 * cam_zoom_env)
                # Blend camera gently between traveler and current leg midpoint
                cx = trav_lon * cam_bias + ((pA["cx"] + pB["cx"]) * 0.5) * (1.0 - cam_bias)
                cy = trav_lat * cam_bias + ((pA["cy"] + pB["cy"]) * 0.5) * (1.0 - cam_bias)

            scale = W / max(8.0, span)

            def proj(lon: float, lat: float) -> QPointF:
                return QPointF(W * 0.5 + (lon - cx) * scale, H * 0.5 - (lat - cy) * scale * 1.15)

            img.fill(c_ocean)
            qp = QPainter(img)
            qp.setRenderHint(QPainter.Antialiasing, True)

            # 1. Tactical / Story map grid
            qp.setPen(QPen(c_grid, 1.0))
            step_g = 15 if span > 80 else (10 if span > 35 else 5)
            for lon in range(-180, 181, step_g):
                x = W * 0.5 + (lon - cx) * scale
                if -2 <= x <= W + 2:
                    qp.drawLine(QPointF(x, 0), QPointF(x, H))
            for lat in range(-75, 86, step_g):
                y = H * 0.5 - (lat - cy) * scale * 1.15
                if -2 <= y <= H + 2:
                    qp.drawLine(QPointF(0, y), QPointF(W, y))

            # 2. World landmasses (viewport culled for fast 5-minute movie renders)
            hi_alpha = int(200 * _ease_out_cubic(min(1.0, max(0.0, u / 0.15))))
            pulse = 0.88 + 0.12 * math.sin(t_sec * 3.0)
            land_pen = QPen(c_border, 1.05)
            lon_lo, lon_hi = cx - span * 0.75, cx + span * 0.75
            for rec in countries:
                h_idx = highlight_recs.get(rec["name"], -1)
                if h_idx < 0:
                    b = rec["bbox"]
                    if b[1] < lon_lo or b[0] > lon_hi:
                        continue
                if h_idx == 0:
                    col = QColor(c_f1)
                    col.setAlpha(int(hi_alpha * pulse))
                    qp.setBrush(QBrush(col))
                    qp.setPen(QPen(c_e1, 2.0))
                elif h_idx > 0:
                    col = QColor(c_f2)
                    col.setAlpha(int(hi_alpha * pulse))
                    qp.setBrush(QBrush(col))
                    qp.setPen(QPen(c_e2, 1.8))
                else:
                    qp.setBrush(QBrush(c_land))
                    qp.setPen(land_pen)
                for ring in rec["rings"]:
                    qp.drawPolygon(QPolygonF([proj(pt[0], pt[1]) for pt in ring]))

            # 3. Animated Road + Curved Journey Trail across all completed & active legs
            if n_legs > 0:
                is_road = character in ("walker", "runner", "car")
                # Faint upcoming dotted guide road so viewer sees the journey ahead
                for li in range(n_legs):
                    pA, pB = places[li], places[li + 1]
                    guide_path = QPainterPath(proj(pA["cx"], pA["cy"]))
                    for s in range(1, 33):
                        glon, glat = _leg_point(pA["cx"], pA["cy"], pB["cx"], pB["cy"], s / 32.0)
                        guide_path.lineTo(proj(glon, glat))
                    gpen = QPen(QColor(255, 255, 255, 55), 2.0, Qt.DotLine)
                    qp.setBrush(Qt.NoBrush)
                    qp.setPen(gpen)
                    qp.drawPath(guide_path)

                # Drawn traveled road / route behind the character
                last_pt = proj(places[0]["cx"], places[0]["cy"])
                prev_pt = last_pt
                for li in range(active_leg + 1):
                    pA, pB = places[li], places[li + 1]
                    seg_u = 1.0 if li < active_leg else leg_u
                    if seg_u <= 0.002:
                        continue
                    steps = 44
                    n_s = max(2, int(steps * seg_u))
                    rpath = QPainterPath(proj(pA["cx"], pA["cy"]))
                    for s in range(1, n_s + 1):
                        rlon, rlat = _leg_point(pA["cx"], pA["cy"], pB["cx"], pB["cy"], (s / float(steps)))
                        pt_s = proj(rlon, rlat)
                        if li == active_leg:
                            prev_pt = last_pt
                            last_pt = pt_s
                        rpath.lineTo(pt_s)
                    qp.setBrush(Qt.NoBrush)
                    if is_road:
                        # Realistic animated road: dark asphalt + glowing edge + scrolling dashed center line
                        qp.setPen(QPen(QColor("#0F172A"), 12.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                        qp.drawPath(rpath)
                        qp.setPen(QPen(QColor("#334155"), 8.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                        qp.drawPath(rpath)
                        dash_pen = QPen(c_arr, 2.2, Qt.CustomDashLine, Qt.FlatCap)
                        dash_pen.setDashPattern([5.0, 5.0])
                        dash_pen.setDashOffset(-t_sec * 18.0)
                        qp.setPen(dash_pen)
                        qp.drawPath(rpath)
                    else:
                        glow_c = QColor(c_arr)
                        glow_c.setAlpha(85)
                        qp.setPen(QPen(glow_c, 12.0, Qt.SolidLine, Qt.RoundCap))
                        qp.drawPath(rpath)
                        qp.setPen(QPen(c_arr, 4.0, Qt.SolidLine, Qt.RoundCap))
                        qp.drawPath(rpath)

                # 4. Landmarks & Buildings at every stop (Home, New York Skyline, etc.)
                for idx, pl in enumerate(places):
                    pt = proj(pl["cx"], pl["cy"])
                    acc = c_e1 if idx == 0 else c_e2
                    arrived = (idx == len(places) - 1 and u >= 0.88) or (idx < active_leg + 1 and idx > 0)
                    _draw_landmark(qp, pt, pl["landmark"], acc, c_txt, t_sec, arrived=arrived)
                    # Crisp place label under landmark
                    f = QFont("Segoe UI", max(10, int(min(W, H) * 0.020)), QFont.Bold)
                    qp.setFont(f)
                    fm = qp.fontMetrics()
                    txt = pl["name"].upper()
                    tw = fm.horizontalAdvance(txt) + 16
                    th = fm.height() + 6
                    box = QRectF(pt.x() - tw * 0.5, pt.y() + 18, tw, th)
                    qp.setBrush(QBrush(c_bg))
                    qp.setPen(QPen(acc, 1.4))
                    qp.drawRoundedRect(box, 5, 5)
                    qp.setPen(c_txt)
                    qp.drawText(box, Qt.AlignCenter, txt)

                # 5. Animated Moving Character / Vehicle at current route tip
                if u >= 0.06:
                    ang = math.atan2(last_pt.y() - prev_pt.y(), last_pt.x() - prev_pt.x())
                    if math.hypot(last_pt.x() - prev_pt.x(), last_pt.y() - prev_pt.y()) < 0.01:
                        p_nxt = proj(places[active_leg + 1]["cx"], places[active_leg + 1]["cy"])
                        ang = math.atan2(p_nxt.y() - last_pt.y(), p_nxt.x() - last_pt.x())
                    _draw_character(qp, last_pt, ang, character, c_arr, t_sec)
            else:
                pt = proj(places[0]["cx"], places[0]["cy"])
                _draw_landmark(qp, pt, places[0]["landmark"], c_e1, c_txt, t_sec, arrived=True)

            # 6. Movie Header / Active Chapter Banner (uses spoken audio chapter if synced!)
            hdr_txt = (label or "").strip().upper()
            if not hdr_txt and n_legs > 0:
                sh_idx = active_leg + (1 if leg_u > 0.65 else 0)
                if sh_idx < len(stop_headers) and stop_headers[sh_idx]:
                    hdr_txt = stop_headers[sh_idx].upper()
                elif u < 0.12:
                    hdr_txt = f"DEPARTING · {places[0]['name'].upper()}"
                elif u > 0.88:
                    hdr_txt = f"ARRIVED · {places[-1]['name'].upper()}"
                else:
                    hdr_txt = f"{places[active_leg]['name'].upper()}  →  {places[active_leg + 1]['name'].upper()}"
            if hdr_txt:
                f_hdr = QFont("Segoe UI", max(13, int(min(W, H) * 0.028)), QFont.Bold)
                qp.setFont(f_hdr)
                fm = qp.fontMetrics()
                tw = fm.horizontalAdvance(hdr_txt) + 28
                th = fm.height() + 14
                hdr_box = QRectF(26, 24, tw, th)
                qp.setBrush(QBrush(c_bg))
                qp.setPen(QPen(c_arr, 1.8))
                qp.drawRoundedRect(hdr_box, 7, 7)
                qp.setPen(c_txt)
                qp.drawText(hdr_box, Qt.AlignCenter, hdr_txt)

            # 7. Subtle journey progress bar along bottom edge (movie HUD)
            if n_legs > 0:
                bar_w = W * 0.34
                bar_x = (W - bar_w) * 0.5
                bar_y = H - 22
                qp.setPen(Qt.NoPen)
                qp.setBrush(QColor(15, 23, 42, 185))
                qp.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, 6), 3, 3)
                qp.setBrush(QBrush(c_arr))
                qp.drawRoundedRect(QRectF(bar_x, bar_y, max(6.0, bar_w * u), 6), 3, 3)

            # 7b. Drifting cinematic clouds + subtle compass rose (unique every render)
            qp.setPen(Qt.NoPen)
            for cx0, cy0, crad, cspd, calpha in clouds:
                clx = ((cx0 + t_sec * cspd) % 1.25 - 0.12) * W
                cly = cy0 * H
                qp.setBrush(QColor(255, 255, 255, calpha))
                qp.drawEllipse(QPointF(clx, cly), crad, crad * 0.42)
                qp.drawEllipse(QPointF(clx + crad * 0.45, cly - crad * 0.12), crad * 0.65, crad * 0.34)
            # Subtle compass rose (top-right)
            cr_x, cr_y = W - 44.0, 44.0
            qp.setBrush(QColor(c_bg.red(), c_bg.green(), c_bg.blue(), 160))
            qp.setPen(QPen(QColor(c_arr.red(), c_arr.green(), c_arr.blue(), 160), 1.2))
            qp.drawEllipse(QPointF(cr_x, cr_y), 18.0, 18.0)
            qp.setFont(QFont("Segoe UI", 8, QFont.Bold))
            qp.setPen(c_txt)
            qp.drawText(QRectF(cr_x - 10, cr_y - 16, 20, 14), Qt.AlignCenter, "N")
            qp.setPen(QPen(c_arr, 1.8))
            qp.drawLine(QPointF(cr_x, cr_y + 8), QPointF(cr_x, cr_y - 4))

            # 8. Subtle cinema vignette
            vg = QRadialGradient(W * 0.5, H * 0.5, max(W, H) * 0.72)
            vg.setColorAt(0.55, QColor(0, 0, 0, 0))
            vg.setColorAt(1.0, QColor(0, 0, 0, 120))
            qp.fillRect(0, 0, W, H, QBrush(vg))
            qp.end()

            p.stdin.write(bytes(img.constBits()))
            if on_progress and (fi % 6 == 0 or fi == n_frames - 1):
                on_progress((fi + 1) / float(n_frames), f"Rendering frame {fi + 1}/{n_frames}")

        p.stdin.close()
        err = p.stderr.read().decode("utf-8", "replace")
        p.wait()
        if p.returncode != 0 or not os.path.isfile(out_path) or os.path.getsize(out_path) < 1024:
            raise RuntimeError("Map render failed: " + err[-300:])
        return out_path
    finally:
        try:
            if p.stdin and not p.stdin.closed:
                p.stdin.close()
        except Exception:
            pass
        try:
            p.stderr.close()
        except Exception:
            pass
