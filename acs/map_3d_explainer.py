"""3D Map Explainer Film Engine for MrCaptions (Lemo-Opuscar / Vox / Johnny Harris Documentary Style).
Renders 5 signature cinematic 3D map shots 100% offline using bundled Natural Earth 50m GeoJSON +
true 3D perspective camera, true 3D orthographic Earth globe with day/night terminator, shaded-relief
satellite coastlines, luminous golden glowing routes, 3D perspective corridors, and rising 3D stacked
data bars — automatically synced to the user's script, audio, or captions."""
from __future__ import annotations

import math
import os
import random
import subprocess
import urllib.request

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath,
    QPen, QPolygonF, QRadialGradient,
)

from . import media as M
from .paths import ROOT, tool

_TILE_CACHE_DIR = os.path.join(ROOT, "broll", "maps", "tile_cache")
_TILE_MEM: dict[tuple[int, int, int], QImage | None] = {}


def _lonlat_to_tile(lon: float, lat: float, z: int) -> tuple[float, float]:
    lat_c = max(-85.0, min(85.0, lat))
    n = float(2 ** z)
    x = (lon + 180.0) / 360.0 * n
    lr = math.radians(lat_c)
    y = (1.0 - math.log(math.tan(lr) + 1.0 / math.cos(lr)) / math.pi) * 0.5 * n
    return x, y


def _get_sat_tile(z: int, tx: int, ty: int) -> QImage | None:
    """Fetch & disk-cache a public Esri World Imagery satellite tile (falls back silently offline)."""
    n = 2 ** z
    tx = tx % n
    if ty < 0 or ty >= n:
        return None
    key = (z, tx, ty)
    if key in _TILE_MEM:
        return _TILE_MEM[key]
    os.makedirs(_TILE_CACHE_DIR, exist_ok=True)
    fp = os.path.join(_TILE_CACHE_DIR, f"sat_{z}_{tx}_{ty}.jpg")
    if os.path.isfile(fp) and os.path.getsize(fp) > 512:
        im = QImage(fp)
        _TILE_MEM[key] = im if not im.isNull() else None
        return _TILE_MEM[key]
    try:
        url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{ty}/{tx}"
        req = urllib.request.Request(url, headers={"User-Agent": "MrCaptions/1.4"})
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            data = resp.read()
        if len(data) > 512:
            with open(fp, "wb") as fh:
                fh.write(data)
            im = QImage.fromData(data)
            _TILE_MEM[key] = im if not im.isNull() else None
            return _TILE_MEM[key]
    except Exception:
        pass
    _TILE_MEM[key] = None
    return None


def _build_sat_basemap(lon_c: float, lat_c: float, span_deg: float, W: int, H: int) -> tuple[QImage | None, tuple]:
    """Composite a crisp satellite basemap patch covering the active map view (cached per region)."""
    z = 3 if span_deg > 75 else (4 if span_deg > 35 else (5 if span_deg > 16 else 6))
    tx_c, ty_c = _lonlat_to_tile(lon_c, lat_c, z)
    r_x = 2 if W >= H else 1
    r_y = 2
    x0, x1 = int(math.floor(tx_c)) - r_x, int(math.floor(tx_c)) + r_x
    y0, y1 = int(math.floor(ty_c)) - r_y, int(math.floor(ty_c)) + r_y
    cols = x1 - x0 + 1
    rows = y1 - y0 + 1
    canvas = QImage(cols * 256, rows * 256, QImage.Format_ARGB32_Premultiplied)
    canvas.fill(QColor("#081B24"))
    qp = QPainter(canvas)
    got = 0
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            t_im = _get_sat_tile(z, tx, ty)
            if t_im is not None:
                qp.drawImage((tx - x0) * 256, (ty - y0) * 256, t_im)
                got += 1
    qp.end()
    if got == 0:
        return None, (z, x0, y0, cols, rows)
    return canvas, (z, x0, y0, cols, rows)


def _ease_out(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1.0 - (1.0 - x) ** 3


def _ease_io(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3.0 - 2.0 * x)


def _draw_glow_path(qp: QPainter, path: QPainterPath, core_col: QColor, glow_col: QColor, w_core: float = 2.6):
    """Multi-pass luminous golden-white neon route glow (signature Lemo-Opuscar / Vox map trail)."""
    qp.setBrush(Qt.NoBrush)
    for width, alpha in ((w_core * 6.5, 28), (w_core * 3.8, 65), (w_core * 2.0, 145)):
        c = QColor(glow_col)
        c.setAlpha(alpha)
        qp.setPen(QPen(c, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        qp.drawPath(path)
    qp.setPen(QPen(core_col, w_core, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    qp.drawPath(path)


def _draw_editorial_footer(qp: QPainter, W: int, H: int, headline: str, sub: str, accent: QColor, local_u: float):
    """Clean editorial bottom-left caption bar with thin vertical gold accent line (Lemo-Opuscar style)."""
    ez = _ease_out(min(1.0, local_u / 0.22))
    if not headline and not sub:
        return
    s_min = min(W, H)
    x0 = int(W * 0.032)
    y0 = int(H * 0.855)
    # Subtle dark bottom gradient so text is always crisp
    bg = QLinearGradient(0, H * 0.76, 0, H)
    bg.setColorAt(0.0, QColor(0, 0, 0, 0))
    bg.setColorAt(1.0, QColor(4, 7, 11, 200))
    qp.fillRect(0, int(H * 0.76), W, int(H * 0.24), QBrush(bg))

    # Thin vertical gold bar
    bar_c = QColor(accent)
    bar_c.setAlpha(int(230 * ez))
    qp.fillRect(QRectF(x0, y0, 3.0, s_min * 0.072), bar_c)

    tx = x0 + 13
    if headline:
        qp.setFont(QFont("Segoe UI", max(11, int(s_min * 0.024)), QFont.DemiBold))
        qp.setPen(QColor(248, 250, 252, int(245 * ez)))
        qp.drawText(QRectF(tx, y0 - 2, W * 0.75, 28), Qt.AlignLeft | Qt.AlignVCenter, headline[:68])
    if sub:
        qp.setFont(QFont("Segoe UI", max(9, int(s_min * 0.017)), QFont.Normal))
        qp.setPen(QColor(203, 213, 225, int(205 * ez)))
        qp.drawText(QRectF(tx, y0 + 24, W * 0.78, 24), Qt.AlignLeft | Qt.AlignVCenter, sub[:96])


def _draw_leader_callout(qp: QPainter, pt: QPointF, title: str, coords: str, W: int, H: int, ez: float, align_right: bool = True):
    """Razor-sharp editorial callout with thin golden leader line + lat/lon coordinates."""
    s_min = min(W, H)
    dx = (W * 0.09) if align_right else (-W * 0.09)
    dy = -H * 0.06
    p_mid = QPointF(pt.x() + dx * 0.55, pt.y() + dy)
    p_end = QPointF(pt.x() + dx, pt.y() + dy)

    # Pin dot + glow
    qp.setPen(Qt.NoPen)
    qp.setBrush(QColor(253, 224, 71, int(90 * ez)))
    qp.drawEllipse(pt, 9.0, 9.0)
    qp.setBrush(QColor(255, 251, 235, int(255 * ez)))
    qp.drawEllipse(pt, 3.2, 3.2)

    # Thin leader line
    qp.setPen(QPen(QColor(251, 191, 36, int(210 * ez)), 1.3))
    qp.drawLine(pt, p_mid)
    qp.drawLine(p_mid, p_end)

    tx = p_end.x() + (8 if align_right else -218)
    al = Qt.AlignLeft if align_right else Qt.AlignRight
    if coords:
        qp.setFont(QFont("Consolas", max(8, int(s_min * 0.014)), QFont.DemiBold))
        qp.setPen(QColor(253, 230, 138, int(215 * ez)))
        qp.drawText(QRectF(tx, p_end.y() - 22, 210, 16), al | Qt.AlignVCenter, coords)
    qp.setFont(QFont("Segoe UI", max(12, int(s_min * 0.028)), QFont.Black))
    qp.setPen(QColor(255, 255, 255, int(250 * ez)))
    qp.drawText(QRectF(tx, p_end.y() - 6, 230, 30), al | Qt.AlignVCenter, title.upper()[:28])


def _draw_3d_satellite_or_tilted(
    qp: QPainter, W: int, H: int, countries: list, places: list, local_u: float, t_sec: float,
    tilted: bool, title: str, sub: str, palette_idx: int, sat_pack=None,
):
    """Shots 1 & 2: Real Satellite Earth Imagery basemap (with offline relief fallback) + log-scale
    cinematic zoom + Spotlight country highlight (#F39A1E / #5FB6F2) + luminous golden animated route."""
    palettes = [
        ("#082026", "#164A52", "#C7A678", "#8B6941", "#F59E0B", "#FFFBEB"),
        ("#071C29", "#13475E", "#A99B78", "#6E6045", "#FBBF24", "#FEFCE8"),
        ("#091924", "#174252", "#9EB08C", "#566B4A", "#38BDF8", "#F0F9FF"),
        ("#0A121C", "#1E3044", "#B0967B", "#69523F", "#FB923C", "#FFF7ED"),
    ]
    oc_hex, shelf_hex, land_hi, land_lo, glow_hex, core_hex = palettes[palette_idx % len(palettes)]

    lons = [p["cx"] for p in places]
    lats = [p["cy"] for p in places]
    cx0 = sum(lons) / len(lons)
    cy0 = sum(lats) / len(lats)
    dx = max(lons) - min(lons)
    dy = max(lats) - min(lats)
    span_end = max(16.0, min(110.0, max(dx * 1.85 + 12.0, dy * 2.4 + 12.0)))
    span_start = min(180.0, span_end * 1.85)
    # Log-scale zoom interpolation (buttery smooth cinema push-in!)
    ez_z = _ease_io(local_u)
    span = span_start * ((span_end / span_start) ** ez_z)
    cx = cx0 + math.sin(local_u * 1.1) * (span * 0.03)
    cy = cy0 - (0.035 * span * local_u if tilted else 0.0)
    scale = W / max(8.0, span)

    # Ocean base gradient
    og = QLinearGradient(0, 0, 0, H)
    og.setColorAt(0.0, QColor("#040D12") if tilted else QColor(oc_hex))
    og.setColorAt(0.28 if tilted else 0.5, QColor(oc_hex))
    og.setColorAt(1.0, QColor("#041317"))
    qp.fillRect(0, 0, W, H, QBrush(og))

    # Draw real satellite imagery basemap when available (slightly darkened for documentary pop!)
    sat_img, sat_meta = sat_pack if sat_pack else (None, None)
    has_sat = (sat_img is not None and not sat_img.isNull() and sat_meta is not None)
    if has_sat:
        z_t, x0_t, y0_t, cols_t, rows_t = sat_meta
        # Compute exact pixel rect of the satellite patch in current camera projection
        n_t = float(2 ** z_t)
        lon_w = (x0_t / n_t) * 360.0 - 180.0
        lon_e = ((x0_t + cols_t) / n_t) * 360.0 - 180.0
        lat_n = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y0_t / n_t))))
        lat_s = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * (y0_t + rows_t) / n_t))))
        rx0 = W * 0.5 + (lon_w - cx) * scale
        rx1 = W * 0.5 + (lon_e - cx) * scale
        ry0 = H * 0.5 - (lat_n - cy) * scale * 1.12
        ry1 = H * 0.5 - (lat_s - cy) * scale * 1.12
        qp.save()
        if tilted:
            qp.translate(W * 0.5, H * 0.56)
            qp.scale(1.08, 0.78)
            qp.translate(-W * 0.5, -H * 0.5)
        qp.setRenderHint(QPainter.SmoothPixmapTransform, True)
        qp.drawImage(QRectF(rx0, ry0, rx1 - rx0, ry1 - ry0), sat_img)
        # Cinematic spotlight dimming over satellite map so highlighted countries & golden routes POP!
        qp.fillRect(0, 0, W, H, QColor(5, 11, 16, 95))
        qp.restore()

    def proj(lon: float, lat: float) -> QPointF:
        fx = (lon - cx) * scale
        fy = -(lat - cy) * scale * 1.12
        if not tilted:
            return QPointF(W * 0.5 + fx, H * 0.5 + fy)
        z = 1.0 + (fy / (H * 1.05)) * 0.52
        z = max(0.34, z)
        px = W * 0.5 + (fx / z) * 1.05
        py = H * 0.56 + (fy * 0.64) / z
        return QPointF(px, py)

    lon_lo, lon_hi = cx - span * 0.85, cx + span * 0.85
    vis_recs = [r for r in countries if not (r["bbox"][1] < lon_lo or r["bbox"][0] > lon_hi)]
    hi_names = {p["country_rec"]["name"]: idx for idx, p in enumerate(places) if p.get("country_rec")}

    if not has_sat:
        # Offline fallback: shaded-relief 3D landmass rendering
        shelf_c = QColor(shelf_hex)
        shelf_c.setAlpha(140)
        shadow_c = QColor(4, 10, 14, 165)
        land_grad = QLinearGradient(0, 0, W, H)
        land_grad.setColorAt(0.0, QColor(land_hi))
        land_grad.setColorAt(0.55, QColor(land_lo))
        land_grad.setColorAt(1.0, QColor(land_hi).darker(135))
        proj_polys = [QPolygonF([proj(pt[0], pt[1]) for pt in ring]) for rec in vis_recs for ring in rec["rings"]]
        qp.setBrush(Qt.NoBrush)
        qp.setPen(QPen(shelf_c, 10.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for poly in proj_polys:
            qp.drawPolygon(poly)
        qp.save()
        qp.translate(4.5, 6.0)
        qp.setBrush(QBrush(shadow_c))
        qp.setPen(Qt.NoPen)
        for poly in proj_polys:
            qp.drawPolygon(poly)
        qp.restore()
        qp.setBrush(QBrush(land_grad))
        qp.setPen(QPen(QColor(255, 240, 210, 85), 1.1))
        for poly in proj_polys:
            qp.drawPolygon(poly)

    # Highlight mentioned countries right on top of the satellite map (Fire Orange #F39A1E & Sky Blue #5FB6F2 + crisp white border!)
    hi_alpha = int(175 * _ease_out(min(1.0, local_u / 0.30)))
    for rec in vis_recs:
        h_idx = hi_names.get(rec["name"], -1)
        if h_idx >= 0:
            hc = QColor("#F39A1E" if h_idx == 0 else "#5FB6F2")
            hc.setAlpha(hi_alpha)
            qp.setBrush(QBrush(hc))
            qp.setPen(QPen(QColor(255, 255, 255, min(240, hi_alpha + 65)), 2.0))
            for ring in rec["rings"]:
                qp.drawPolygon(QPolygonF([proj(pt[0], pt[1]) for pt in ring]))
        elif has_sat:
            qp.setBrush(Qt.NoBrush)
            qp.setPen(QPen(QColor(255, 255, 255, 42), 0.8))
            for ring in rec["rings"]:
                qp.drawPolygon(QPolygonF([proj(pt[0], pt[1]) for pt in ring]))

    # Luminous golden animated route between places
    glow_c = QColor(glow_hex)
    core_c = QColor(core_hex)
    if len(places) >= 2:
        route_u = _ease_io(min(1.0, local_u / 0.85))
        n_legs = len(places) - 1
        leg_pos = route_u * n_legs
        al = min(n_legs - 1, int(leg_pos))
        lu = min(1.0, max(0.0, leg_pos - al))
        tip_pt = proj(places[0]["cx"], places[0]["cy"])
        for li in range(al + 1):
            pA, pB = places[li], places[li + 1]
            su = 1.0 if li < al else lu
            if su <= 0.01:
                continue
            path = QPainterPath(proj(pA["cx"], pA["cy"]))
            steps = 36
            n_s = max(2, int(steps * su))
            mid_lo = (pA["cx"] + pB["cx"]) * 0.5
            mid_la = (pA["cy"] + pB["cy"]) * 0.5 + min(10.0, math.hypot(pB["cx"] - pA["cx"], pB["cy"] - pA["cy"]) * 0.16)
            for si in range(1, n_s + 1):
                tb = si / float(steps)
                omt = 1.0 - tb
                lo = omt * omt * pA["cx"] + 2 * omt * tb * mid_lo + tb * tb * pB["cx"]
                la = omt * omt * pA["cy"] + 2 * omt * tb * mid_la + tb * tb * pB["cy"]
                tip_pt = proj(lo, la)
                path.lineTo(tip_pt)
            _draw_glow_path(qp, path, core_c, glow_c, w_core=2.8)
        # Bright glowing pulse spark at route tip
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(255, 255, 255, 235))
        qp.drawEllipse(tip_pt, 4.5, 4.5)

    # Atmospheric horizon fog on tilted 3D shot
    if tilted:
        fog = QLinearGradient(0, 0, 0, H * 0.34)
        fog.setColorAt(0.0, QColor(9, 17, 23, 240))
        fog.setColorAt(0.55, QColor(20, 34, 42, 120))
        fog.setColorAt(1.0, QColor(20, 34, 42, 0))
        qp.fillRect(0, 0, W, int(H * 0.34), QBrush(fog))

    # Crisp editorial callout with real lat/lon coordinates
    ez_c = _ease_out(min(1.0, max(0.0, (local_u - 0.12) / 0.30)))
    if ez_c > 0.01 and places:
        p0 = places[0]
        p1 = places[-1] if len(places) >= 2 else None
        ns = "N" if p0["cy"] >= 0 else "S"
        ew = "E" if p0["cx"] >= 0 else "W"
        coord_str = f"{abs(p0['cy']):.2f}°{ns}  {abs(p0['cx']):.2f}°{ew}"
        p0_right = True if (p1 is None or p0["cx"] >= p1["cx"]) else False
        _draw_leader_callout(qp, proj(p0["cx"], p0["cy"]), p0["name"], coord_str, W, H, ez_c, align_right=p0_right)
        if p1 is not None and local_u > 0.35:
            ez2 = _ease_out(min(1.0, (local_u - 0.35) / 0.25))
            _draw_leader_callout(qp, proj(p1["cx"], p1["cy"]), p1["name"], "", W, H, ez2, align_right=(not p0_right))

    _draw_editorial_footer(qp, W, H, title, sub, glow_c, local_u)


def _draw_3d_corridor(qp: QPainter, W: int, H: int, local_u: float, t_sec: float, title: str, sub: str):
    """Shot 3: Low-angle 3D perspective twin-lane shipping/highway corridor receding into misty horizon
    with animated white dashed boundaries and luminous golden light trails."""
    # Atmospheric moody horizon sky -> dark deep water/asphalt surface
    bg = QLinearGradient(0, 0, 0, H)
    bg.setColorAt(0.0, QColor("#1E2429"))
    bg.setColorAt(0.24, QColor("#363D42"))
    bg.setColorAt(0.42, QColor("#171E24"))
    bg.setColorAt(1.0, QColor("#070B0F"))
    qp.fillRect(0, 0, W, H, QBrush(bg))

    # Subtle distant misty coastline on top-right
    qp.setPen(Qt.NoPen)
    qp.setBrush(QColor(186, 168, 136, 55))
    qp.drawEllipse(QPointF(W * 0.88, H * 0.18), W * 0.18, H * 0.06)

    # Project curved S-bend 3D corridor from near (z=0.18) to far horizon (z=1.0)
    def lane_pt(z: float, lane_off: float) -> QPointF:
        # Perspective depth: z=0 is bottom foreground, z=1 is vanishing horizon at y=0.12*H
        persp = 1.0 / (0.28 + z * 2.4)
        curve = math.sin(z * 3.8 + 0.5) * 0.26 * (1.0 - z * 0.45)
        cx_n = 0.48 + curve + lane_off * 0.11 * persp
        y = H * (1.04 - 0.94 * (z ** 0.72))
        return QPointF(cx_n * W, y)

    # Dashed white lane dividers (left outer, center divider, right outer)
    for l_off in (-1.35, -0.18, 0.18, 1.35):
        dp = QPainterPath(lane_pt(0.0, l_off))
        for si in range(1, 55):
            dp.lineTo(lane_pt(si / 54.0, l_off))
        pen = QPen(QColor(241, 245, 249, 175), 2.4, Qt.CustomDashLine)
        pen.setDashPattern([8.0, 9.0])
        pen.setDashOffset(t_sec * 36.0)
        qp.setBrush(Qt.NoBrush)
        qp.setPen(pen)
        qp.drawPath(dp)

    # Two luminous golden flowing traffic / tanker light-streams!
    for l_off, phase in ((-0.76, 0.0), (0.76, 0.45)):
        gp = QPainterPath(lane_pt(0.0, l_off))
        for si in range(1, 55):
            gp.lineTo(lane_pt(si / 54.0, l_off))
        _draw_glow_path(qp, gp, QColor("#FFFBEB"), QColor("#F59E0B"), w_core=3.2)
        # Moving bright vehicle/ship light nodes along each lane
        for vi in range(3):
            vz = ((t_sec * 0.22 + vi * 0.33 + phase) % 0.92) + 0.04
            vp = lane_pt(vz, l_off)
            rad = max(2.2, 7.5 * (1.0 - vz * 0.7))
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(255, 255, 255, 235))
            qp.drawEllipse(vp, rad, rad * 0.55)

    # Horizon mist depth-of-field fade
    mist = QLinearGradient(0, 0, 0, H * 0.28)
    mist.setColorAt(0.0, QColor(36, 43, 49, 245))
    mist.setColorAt(1.0, QColor(36, 43, 49, 0))
    qp.fillRect(0, 0, W, int(H * 0.28), QBrush(mist))

    _draw_editorial_footer(qp, W, H, title, sub, QColor("#F59E0B"), local_u)


def _draw_3d_bars_horizon(qp: QPainter, W: int, H: int, local_u: float, t_sec: float, title: str, sub: str, big_num: str):
    """Shot 4: Low-angle 3D horizon terrain with rising luminous 3D stacked amber & teal data cylinders."""
    # Warm cinematic horizon sky
    sky = QLinearGradient(0, 0, 0, H * 0.68)
    sky.setColorAt(0.0, QColor("#182534"))
    sky.setColorAt(0.65, QColor("#596873"))
    sky.setColorAt(0.92, QColor("#C6A47E"))
    sky.setColorAt(1.0, QColor("#25343C"))
    qp.fillRect(0, 0, W, int(H * 0.68), QBrush(sky))

    # Low-angle 3D dark teal ocean & desert shore foreground
    gnd = QLinearGradient(0, H * 0.65, 0, H)
    gnd.setColorAt(0.0, QColor("#18323A"))
    gnd.setColorAt(0.5, QColor("#0B1F26"))
    gnd.setColorAt(1.0, QColor("#061014"))
    qp.fillRect(0, int(H * 0.65), W, int(H * 0.35), QBrush(gnd))

    # Distant desert ridges along horizon
    qp.setPen(Qt.NoPen)
    qp.setBrush(QColor("#8C7355"))
    qp.drawPolygon(QPolygonF([
        QPointF(0, H * 0.68), QPointF(W * 0.14, H * 0.61), QPointF(W * 0.34, H * 0.66),
        QPointF(W * 0.68, H * 0.63), QPointF(W * 0.88, H * 0.59), QPointF(W, H * 0.67), QPointF(W, H * 0.72), QPointF(0, H * 0.72),
    ]))
    # Glowing golden route lines on the 3D horizon ground
    p_g = QPainterPath(QPointF(W * 0.12, H * 0.76))
    p_g.lineTo(W * 0.45, H * 0.86)
    p_g.lineTo(W * 0.88, H * 0.78)
    _draw_glow_path(qp, p_g, QColor("#FFFBEB"), QColor("#F59E0B"), w_core=2.0)

    # 3 Rising 3D Luminous Stacked Cylinders (Amber tall primary + 2 Teal comparison bars)
    ez = _ease_out(min(1.0, local_u / 0.58))
    bars = [
        (W * 0.44, H * 0.84, 30, int(H * 0.64 * ez), QColor("#F59E0B"), QColor("#FDE68A"), big_num or "100%"),
        (W * 0.51, H * 0.84, 24, int(H * 0.18 * ez), QColor("#06B6D4"), QColor("#A5F3FC"), "28%"),
        (W * 0.57, H * 0.84, 24, int(H * 0.28 * ez), QColor("#14B8A6"), QColor("#99F6E4"), "42%"),
    ]
    for bx, by, bw, bh, c_main, c_top, lbl in bars:
        if bh < 6:
            continue
        # Soft vertical glow aura
        ag = QRadialGradient(bx, by - bh * 0.5, max(bw * 2.5, bh * 0.6))
        ag.setColorAt(0.0, QColor(c_main.red(), c_main.green(), c_main.blue(), 85))
        ag.setColorAt(1.0, QColor(c_main.red(), c_main.green(), c_main.blue(), 0))
        qp.setPen(Qt.NoPen)
        qp.setBrush(QBrush(ag))
        qp.drawEllipse(QPointF(bx, by - bh * 0.5), bw * 2.4, bh * 0.65)

        # Cylindrical body gradient
        cg = QLinearGradient(bx - bw * 0.5, 0, bx + bw * 0.5, 0)
        cg.setColorAt(0.0, c_main.darker(150))
        cg.setColorAt(0.35, c_top)
        cg.setColorAt(0.7, c_main)
        cg.setColorAt(1.0, c_main.darker(170))
        qp.setBrush(QBrush(cg))
        qp.drawRect(QRectF(bx - bw * 0.5, by - bh, bw, bh))
        # Stacked segment rings (signature 3D cylinder slices!)
        qp.setPen(QPen(QColor(255, 255, 255, 85), 1.0))
        step_y = max(10, int(H * 0.025))
        for sy in range(int(by - bh) + step_y, int(by), step_y):
            qp.drawLine(QPointF(bx - bw * 0.5, sy), QPointF(bx + bw * 0.5, sy))
        # Glowing top ellipse cap
        qp.setPen(QPen(QColor("#FFFFFF"), 1.0))
        qp.setBrush(c_top)
        qp.drawEllipse(QPointF(bx, by - bh), bw * 0.5, 5.5)

        # Floating editorial number above cylinder
        qp.setFont(QFont("Segoe UI", max(14, int(min(W, H) * 0.036)), QFont.Black))
        qp.setPen(c_top)
        qp.drawText(QRectF(bx - 70, by - bh - 44, 140, 34), Qt.AlignCenter, lbl)

    _draw_editorial_footer(qp, W, H, title, sub, QColor("#F59E0B"), local_u)


def _draw_3d_globe_space(
    qp: QPainter, W: int, H: int, countries: list, places: list, local_u: float, t_sec: float,
    title: str, sub: str, big_stat: str,
):
    """Shot 5: True 3D Orthographic Earth Globe in deep space with day/night shadow terminator,
    atmospheric rim glow, luminous golden route arc around the curved globe, and right-side big stat!"""
    qp.fillRect(0, 0, W, H, QColor("#04060A"))
    # Deep space stars
    qp.setPen(Qt.NoPen)
    for si in range(65):
        sx = (si * 173.3) % W
        sy = (si * 97.7) % H
        qp.setBrush(QColor(248, 250, 252, int(70 + 120 * abs(math.sin(t_sec * 1.8 + si)))))
        qp.drawEllipse(QPointF(sx, sy), 1.2, 1.2)

    # Globe center (shifted slightly left so big editorial stat sits cleanly on right!)
    gcx = W * 0.36
    gcy = H * 0.50
    R = min(W, H) * 0.41

    # Center globe longitude/latitude smoothly over the route
    p0 = places[0]
    p1 = places[-1] if len(places) >= 2 else p0
    lon0_deg = p0["cx"] * (1.0 - local_u * 0.45) + p1["cx"] * (local_u * 0.45) + 12.0 * local_u
    lat0_deg = max(-45.0, min(50.0, (p0["cy"] + p1["cy"]) * 0.5))
    lon0 = math.radians(lon0_deg)
    lat0 = math.radians(lat0_deg)
    sin_lat0, cos_lat0 = math.sin(lat0), math.cos(lat0)

    def proj_globe(lon_d: float, lat_d: float):
        """True 3D orthographic sphere projection -> (QPointF, visible_z)."""
        lo = math.radians(lon_d) - lon0
        la = math.radians(lat_d)
        sin_la, cos_la = math.sin(la), math.cos(la)
        z = sin_lat0 * sin_la + cos_lat0 * cos_la * math.cos(lo)
        x = cos_la * math.sin(lo)
        y = cos_lat0 * sin_la - sin_lat0 * cos_la * math.cos(lo)
        return QPointF(gcx + x * R, gcy - y * R), z

    # Atmospheric outer rim glow
    atmo = QRadialGradient(gcx, gcy, R * 1.14)
    atmo.setColorAt(0.82, QColor(56, 189, 248, 0))
    atmo.setColorAt(0.92, QColor(147, 197, 253, 80))
    atmo.setColorAt(1.0, QColor(56, 189, 248, 0))
    qp.setBrush(QBrush(atmo))
    qp.drawEllipse(QPointF(gcx, gcy), R * 1.14, R * 1.14)

    # Clip inside Earth sphere
    qp.save()
    sphere_clip = QPainterPath()
    sphere_clip.addEllipse(QPointF(gcx, gcy), R, R)
    qp.setClipPath(sphere_clip)

    # Deep Earth ocean sphere shading
    og = QRadialGradient(gcx - R * 0.35, gcy - R * 0.30, R * 1.45)
    og.setColorAt(0.0, QColor("#12394A"))
    og.setColorAt(0.55, QColor("#081D2B"))
    og.setColorAt(1.0, QColor("#030810"))
    qp.fillRect(QRectF(gcx - R, gcy - R, R * 2, R * 2), QBrush(og))

    # Project all visible countries onto the 3D sphere!
    land_g = QLinearGradient(gcx - R, gcy - R, gcx + R, gcy + R)
    land_g.setColorAt(0.0, QColor("#D6B585"))
    land_g.setColorAt(0.55, QColor("#8D6D47"))
    land_g.setColorAt(1.0, QColor("#3B2D1F"))
    qp.setBrush(QBrush(land_g))
    qp.setPen(QPen(QColor(253, 230, 138, 65), 0.9))
    for rec in countries:
        _, cz = proj_globe(rec["cx"], rec["cy"])
        if cz < -0.25:
            continue
        for ring in rec["rings"]:
            pts = []
            vis = 0
            for lon_d, lat_d in ring:
                pt, z = proj_globe(lon_d, lat_d)
                if z > -0.05:
                    vis += 1
                pts.append(pt)
            if vis >= 3:
                qp.drawPolygon(QPolygonF(pts))

    # Realistic Day/Night Terminator shadow sweeping across right half of Earth!
    night = QLinearGradient(gcx - R * 0.15, gcy - R * 0.6, gcx + R * 0.72, gcy + R * 0.35)
    night.setColorAt(0.0, QColor(2, 5, 12, 0))
    night.setColorAt(0.42, QColor(2, 5, 12, 170))
    night.setColorAt(0.75, QColor(2, 5, 12, 232))
    night.setColorAt(1.0, QColor(2, 5, 12, 245))
    qp.fillRect(QRectF(gcx - R, gcy - R, R * 2, R * 2), QBrush(night))

    # Luminous golden route wrapping across the curved 3D Earth (shining brightly over the night side!)
    if len(places) >= 2:
        ru = _ease_io(min(1.0, local_u / 0.85))
        path = QPainterPath()
        started = False
        steps = 48
        n_s = max(2, int(steps * ru))
        for si in range(n_s + 1):
            tb = si / float(steps)
            lo = p0["cx"] + (p1["cx"] - p0["cx"]) * tb
            la = p0["cy"] + (p1["cy"] - p0["cy"]) * tb - math.sin(tb * math.pi) * 14.0
            pt, z = proj_globe(lo, la)
            if z > -0.02:
                if not started:
                    path.moveTo(pt)
                    started = True
                else:
                    path.lineTo(pt)
        if started:
            _draw_glow_path(qp, path, QColor("#FFFBEB"), QColor("#F59E0B"), w_core=2.8)

    # Crisp uppercase labels on the globe
    qp.setFont(QFont("Segoe UI", max(9, int(min(W, H) * 0.016)), QFont.Bold))
    qp.setPen(QColor("#F8FAFC"))
    for pl in places[:4]:
        pt, z = proj_globe(pl["cx"], pl["cy"])
        if z > 0.05:
            qp.drawText(QRectF(pt.x() - 60, pt.y() - 22, 120, 18), Qt.AlignCenter, pl["name"].upper())
    qp.restore()

    # Right-side Big Editorial Stat in Deep Space (signature "84%" shot!)
    ez_s = _ease_out(min(1.0, max(0.0, (local_u - 0.15) / 0.35)))
    rx = W * 0.67
    qp.setFont(QFont("Segoe UI", max(32, int(min(W, H) * 0.105)), QFont.Black))
    qp.setPen(QColor(255, 255, 255, int(250 * ez_s)))
    qp.drawText(QRectF(rx, H * 0.31, W * 0.30, 90), Qt.AlignLeft | Qt.AlignVCenter, big_stat or title[:10])
    qp.setFont(QFont("Segoe UI", max(10, int(min(W, H) * 0.019)), QFont.DemiBold))
    qp.setPen(QColor(203, 213, 225, int(215 * ez_s)))
    qp.drawText(QRectF(rx, H * 0.44, W * 0.29, 76), Qt.AlignLeft | Qt.TextWordWrap, (sub or title).upper()[:85])

    _draw_editorial_footer(qp, W, H, title, sub, QColor("#F59E0B"), local_u)


def _draw_3d_battlefield(qp: QPainter, W: int, H: int, local_u: float, t_sec: float, title: str, sub: str):
    """Animated War Ground & Fighting Scene: smoky battlefield horizon, glowing tracer arcs,
    artillery blasts, soldier combat silhouettes & subtle camera tremor."""
    s_min = min(W, H)
    shake_x = math.sin(t_sec * 42.0) * 2.5
    shake_y = math.cos(t_sec * 35.0) * 1.8
    qp.save()
    qp.translate(shake_x, shake_y)

    # Smoky war-torn twilight sky
    sky = QLinearGradient(0, 0, 0, H * 0.72)
    sky.setColorAt(0.0, QColor("#0B0C10"))
    sky.setColorAt(0.55, QColor("#291612"))
    sky.setColorAt(1.0, QColor("#572613"))
    qp.fillRect(-10, -10, W + 20, int(H * 0.75), QBrush(sky))

    # Distant artillery blasts & smoke plumes along the war ground horizon
    for bx_f, ph in ((0.18, 0.0), (0.52, 0.37), (0.82, 0.71)):
        eu = (t_sec * 0.75 + ph) % 1.0
        rad = s_min * (0.04 + 0.22 * _ease_out(eu))
        cx, cy = W * bx_f, H * 0.64
        rg = QRadialGradient(cx, cy, rad)
        a = int(225 * (1.0 - eu * 0.78))
        rg.setColorAt(0.0, QColor(254, 249, 195, a))
        rg.setColorAt(0.42, QColor(249, 115, 22, int(a * 0.8)))
        rg.setColorAt(1.0, QColor(127, 29, 29, 0))
        qp.setPen(Qt.NoPen)
        qp.setBrush(QBrush(rg))
        qp.drawEllipse(QPointF(cx, cy), rad, rad)

    # Glowing tracer bullet & mortar fire arcs streaking across the battlefield!
    for ti in range(5):
        tu = (t_sec * 1.15 + ti * 0.21) % 1.0
        from_l = (ti % 2 == 0)
        x0 = W * (0.06 if from_l else 0.94)
        x1 = W * (0.84 if from_l else 0.16)
        y0 = H * (0.68 - (ti % 3) * 0.04)
        y1 = H * (0.62 - ((ti + 1) % 3) * 0.05)
        xm = (x0 + x1) * 0.5
        ym = min(y0, y1) - H * (0.18 + (ti % 2) * 0.10)
        t_head = min(1.0, tu)
        t_tail = max(0.0, tu - 0.18)
        tp = QPainterPath()
        for si in range(9):
            tb = t_tail + (t_head - t_tail) * (si / 8.0)
            omt = 1.0 - tb
            px = omt * omt * x0 + 2 * omt * tb * xm + tb * tb * x1
            py = omt * omt * y0 + 2 * omt * tb * ym + tb * tb * y1
            if si == 0:
                tp.moveTo(px, py)
            else:
                tp.lineTo(px, py)
        _draw_glow_path(qp, tp, QColor("#FFFBEB"), QColor("#F97316" if from_l else "#EF4444"), w_core=2.0)

    # Rugged war ground terrain foreground
    qp.setPen(Qt.NoPen)
    qp.setBrush(QColor("#141110"))
    qp.drawPolygon(QPolygonF([
        QPointF(-10, H + 10), QPointF(-10, H * 0.67), QPointF(W * 0.18, H * 0.63),
        QPointF(W * 0.42, H * 0.69), QPointF(W * 0.68, H * 0.64), QPointF(W * 0.88, H * 0.68),
        QPointF(W + 10, H * 0.65), QPointF(W + 10, H + 10),
    ]))

    # Animated fighting soldier silhouettes + muzzle flashes on the ground
    for si, (sx_f, facing) in enumerate(((0.22, 1), (0.34, 1), (0.64, -1), (0.78, -1))):
        sx = W * sx_f + math.sin(t_sec * 2.0 + si) * 8.0
        sy = H * 0.67
        qp.save()
        qp.translate(sx, sy)
        qp.scale(facing, 1.0)
        qp.setPen(QPen(QColor("#09090B"), 4.2, Qt.SolidLine, Qt.RoundCap))
        qp.drawLine(QPointF(0, 0), QPointF(-6, 16))
        qp.drawLine(QPointF(0, 0), QPointF(7, 16))
        qp.drawLine(QPointF(0, 0), QPointF(3, -16))
        qp.setBrush(QColor("#09090B"))
        qp.drawEllipse(QPointF(3, -22), 5.0, 5.0)
        # Rifle silhouette
        qp.setPen(QPen(QColor("#18181B"), 2.8))
        qp.drawLine(QPointF(-2, -12), QPointF(22, -16))
        # Periodic bright muzzle flash
        if math.sin(t_sec * 18.0 + si * 2.3) > 0.72:
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(254, 240, 138, 235))
            qp.drawEllipse(QPointF(26, -16), 9.0, 4.5)
        qp.restore()

    qp.restore()
    _draw_editorial_footer(qp, W, H, title, sub, QColor("#EF4444"), local_u)


def _draw_3d_weapon(qp: QPainter, W: int, H: int, local_u: float, t_sec: float, title: str, sub: str, wkind: str = "missile"):
    """Animated Tactical Weapon Blueprint & Radar Target Showcase (Missile / Tank / Jet)."""
    s_min = min(W, H)
    qp.fillRect(0, 0, W, H, QColor("#070D14"))
    # Tactical blueprint grid
    qp.setPen(QPen(QColor(56, 189, 248, 22), 1.0))
    for gx in range(0, W, 44):
        qp.drawLine(gx, 0, gx, H)
    for gy in range(0, H, 44):
        qp.drawLine(0, gy, W, gy)

    # Rotating tactical radar rings at center
    cx, cy = W * 0.5, H * 0.44
    for rr in (0.14, 0.24, 0.34):
        qp.setBrush(Qt.NoBrush)
        qp.setPen(QPen(QColor(245, 158, 11, 55), 1.3))
        qp.drawEllipse(QPointF(cx, cy), s_min * rr, s_min * rr)
    ang = t_sec * 1.6
    qp.setPen(QPen(QColor(251, 191, 36, 165), 2.0))
    qp.drawLine(QPointF(cx, cy), QPointF(cx + math.cos(ang) * s_min * 0.34, cy + math.sin(ang) * s_min * 0.34))

    # Detailed glowing vector weapon silhouette (Tank or Missile/Rocket)
    ez = _ease_out(min(1.0, local_u / 0.35))
    qp.save()
    qp.translate(cx, cy)
    qp.scale(0.85 + 0.15 * ez, 0.85 + 0.15 * ez)
    if wkind == "tank":
        qp.setBrush(QColor("#1E293B"))
        qp.setPen(QPen(QColor("#FBBF24"), 2.4))
        qp.drawRoundedRect(QRectF(-110, 6, 220, 42), 18, 18)   # Tracks
        qp.drawPolygon(QPolygonF([QPointF(-95, 6), QPointF(-75, -18), QPointF(85, -18), QPointF(105, 6)]))  # Hull
        qp.drawRoundedRect(QRectF(-45, -48, 86, 32), 8, 8)     # Turret
        qp.drawRect(QRectF(40, -38, 110, 10))                  # Cannon barrel
        for wx in range(-85, 90, 34):
            qp.drawEllipse(QPointF(wx, 27), 13, 13)
    else:
        # Sleek supersonic missile / warhead blueprint
        qp.rotate(-14.0)
        fl = 24.0 + 18.0 * abs(math.sin(t_sec * 24.0))
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(249, 115, 22, 200))
        qp.drawPolygon(QPolygonF([QPointF(-115, -12), QPointF(-115 - fl, 0), QPointF(-115, 12)]))
        qp.setBrush(QColor("#1E293B"))
        qp.setPen(QPen(QColor("#FBBF24"), 2.5))
        qp.drawPolygon(QPolygonF([
            QPointF(135, 0), QPointF(85, -18), QPointF(-115, -18), QPointF(-115, 18), QPointF(85, 18),
        ]))
        qp.drawPolygon(QPolygonF([QPointF(-75, -18), QPointF(-115, -52), QPointF(-115, -18)]))
        qp.drawPolygon(QPolygonF([QPointF(-75, 18), QPointF(-115, 52), QPointF(-115, 18)]))
    qp.restore()

    _draw_leader_callout(qp, QPointF(cx + 45, cy - 22), wkind.upper() + " SYSTEM", "TACTICAL SPEC · LIVE", W, H, ez, align_right=True)
    _draw_editorial_footer(qp, W, H, title, sub, QColor("#F59E0B"), local_u)


def _ai_direct_shots(router, caps: list, total_dur: float) -> list[dict] | None:
    """Use any connected AI chatbot (Pollinations Free / GitHub Models / Groq / Gemini / OpenAI / Ollama)
    to understand the script and return a JSON list of 3D Map Explainer & Documentary shots."""
    if router is None or not caps:
        return None
    import json as _json
    import re as _re
    try:
        from .ai.provider_base import AIRequest
        lines = []
        for c in caps[:45]:
            s_t = float(c.get("s") or 0.0)
            txt = str(c.get("text") or " ".join(str(w.get("t") or w.get("w") or "") for w in (c.get("words") or []))).strip()
            if txt:
                lines.append(f"[{s_t:.1f}s] {txt}")
        if not lines:
            return None
        script_txt = "\n".join(lines)[:3200]
        sys_p = (
            "You are a 3D Map & Documentary Film Director. Return ONLY a JSON array of 4 to 14 scenes covering 0.0 to "
            f"{total_dur:.1f} seconds. Each item must have: s (float), e (float), shot (one of: 3d_satellite, 3d_tilted, "
            "3d_corridor, 3d_bars, 3d_globe, 3d_battlefield, 3d_weapon, health_heartbeat, health_dna, space_cosmos, "
            "crime_mystery, islamic_spiritual, nature_wildlife, sports_gaming, versus), title (2-5 words uppercase), "
            "sub (short subtitle), places (list of 1-3 real country/city names if relevant else []), stat (short number/year if any else ''), "
            "wkind ('tank' or 'missile'). Match every shot to the script's exact topic and keywords."
        )
        # Prefer user's active provider if keyed, else fall back cleanly to zero-key pollinations_free!
        pid = getattr(router, "default_provider_id", "") or "pollinations_free"
        cfg = router.providers.get(pid)
        if cfg and cfg.provider_type != "local" and pid != "pollinations_free" and not router.keys.get_key(pid):
            pid = "pollinations_free"
        req = AIRequest(
            system_prompt=sys_p,
            messages=[{"role": "user", "content": script_txt}],
            temperature=0.35,
            max_tokens=1400,
        )
        resp = router.route_generate(req, provider_id=pid)
        raw = str(getattr(resp, "text", "") or "").strip()
        m = _re.search(r"\[[\s\S]*\]", raw)
        if not m:
            return None
        arr = _json.loads(m.group(0))
        valid_shots = {
            "3d_satellite", "3d_tilted", "3d_corridor", "3d_bars", "3d_globe",
            "3d_battlefield", "3d_weapon", "health_heartbeat", "health_dna",
            "space_cosmos", "crime_mystery", "islamic_spiritual", "nature_wildlife",
            "sports_gaming", "versus",
        }
        out = []
        for it in arr:
            if not isinstance(it, dict):
                continue
            sk = str(it.get("shot") or "").strip()
            if sk not in valid_shots:
                sk = "3d_tilted"
            out.append({
                "shot": sk,
                "s": max(0.0, float(it.get("s") or 0.0)),
                "e": max(0.5, float(it.get("e") or 3.0)),
                "title": str(it.get("title") or "").upper()[:42],
                "sub": str(it.get("sub") or "")[:92],
                "places": [str(x) for x in (it.get("places") or []) if str(x).strip()],
                "stat": str(it.get("stat") or "")[:16],
                "wkind": str(it.get("wkind") or "missile"),
            })
        if len(out) >= 2:
            out.sort(key=lambda x: x["s"])
            out[0]["s"] = 0.0
            for i in range(len(out) - 1):
                out[i]["e"] = max(out[i]["s"] + 1.0, out[i + 1]["s"])
            out[-1]["e"] = max(total_dur, out[-1]["s"] + 1.0)
            return out
    except Exception:
        return None
    return None


def render_3d_explainer_film(
    out_path: str,
    caps: list,
    duration: float,
    width: int = 1280,
    height: int = 720,
    fps: int = 24,
    fallback_places: list[str] | None = None,
    router=None,
    on_progress=None,
    cancel=None,
) -> tuple[str, list[dict]]:
    """Render a full Lemo-Opuscar / Vox style 3D Map Explainer Film synced to the user's audio/script."""
    from . import map_animator as MA

    countries, _ = MA._load_geo()
    raw_scenes = MA.build_story_scenes(caps, duration) if caps else []
    rng = random.Random()
    W = max(320, int(width) // 2 * 2)
    H = max(240, int(height) // 2 * 2)
    dur = max(4.0, min(3600.0, float(duration)))
    fps_i = 24 if dur > 30.0 else max(15, min(30, int(fps)))
    n_frames = int(round(dur * fps_i))

    # Resolve fallback places if script didn't name countries
    def _res_places(names):
        out = []
        for idx, nm in enumerate(names or []):
            pl = MA._find_place(nm, is_first=(idx == 0))
            if pl is not None:
                out.append(pl)
        return out

    default_pl = _res_places(fallback_places or ["Germany", "Poland", "France"]) or _res_places(["Iran", "Oman", "India"])

    # Assign each beat one of the 5 signature 3D Map Explainer shots (AI Chatbot Director first, local 16-niche fallback!)
    shot_cycle = ["3d_satellite", "3d_tilted", "3d_corridor", "3d_bars", "3d_globe"]
    shots = []
    ai_plan = _ai_direct_shots(router, caps, dur) if (router is not None and caps) else None
    if ai_plan:
        for i, it in enumerate(ai_plan):
            pl_objs = _res_places(it.get("places")) if it.get("places") else default_pl
            shots.append({
                "shot": it["shot"],
                "s": it["s"], "e": it["e"],
                "title": it["title"],
                "sub": it["sub"],
                "places": pl_objs,
                "stat": it["stat"],
                "wkind": it["wkind"],
                "sc_raw": {"kind": it["shot"], "title": it["title"], "sub": it["sub"]},
                "pal": (i + rng.randint(0, 3)) % 4,
            })
    elif not raw_scenes or (len(raw_scenes) == 1 and dur > 10.0):
        n_auto = max(5, int(round(dur / 6.0)))
        step = dur / float(n_auto)
        for i in range(n_auto):
            sk = shot_cycle[i % len(shot_cycle)]
            shots.append({
                "shot": sk, "s": i * step, "e": (i + 1) * step,
                "title": (raw_scenes[0].get("title") if raw_scenes else "") or "GLOBAL EXPLAINER",
                "sub": (raw_scenes[0].get("sub") if raw_scenes else ""),
                "places": default_pl,
                "stat": "84%", "pal": i % 4,
            })
    else:
        for i, sc in enumerate(raw_scenes):
            kind = sc["kind"]
            low_txt = " " + (sc.get("title", "") + " " + sc.get("sub", "")).lower() + " "
            pl_objs = _res_places(sc.get("places")) if sc.get("places") else default_pl
            is_weapon = any(w in low_txt for w in (" weapon", " missile", " tank", " bomb", " nuclear", " gun", " rifle", " artillery", " jet", " hathyar", " bam "))
            is_fight = any(w in low_txt for w in (" fight", " fighting", " battlefield", " war ground", " combat", " soldier", " attack", " army", " frontline", " lada", " jang "))
            if is_weapon:
                sk = "3d_weapon"
            elif is_fight:
                sk = "3d_battlefield"
            elif kind in ("health_heartbeat", "health_dna", "space_cosmos", "crime_mystery", "islamic_spiritual", "nature_wildlife", "sports_gaming", "versus"):
                sk = kind
            elif kind in ("stat", "money_chart"):
                sk = "3d_bars" if (i % 2 == 0) else "3d_globe"
            elif kind == "explosion":
                sk = "3d_battlefield"
            elif kind in ("winter_march", "tech_network"):
                sk = "3d_corridor" if (i % 2 == 0) else "3d_tilted"
            elif kind == "map":
                sk = ("3d_satellite", "3d_tilted", "3d_globe")[i % 3]
            else:
                sk = shot_cycle[i % len(shot_cycle)]
            # Never repeat exact same shot twice in a row
            if shots and shots[-1]["shot"] == sk:
                sk = shot_cycle[(shot_cycle.index(sk) + 1) % len(shot_cycle)] if sk in shot_cycle else "3d_tilted"
            shots.append({
                "shot": sk,
                "s": sc["s"], "e": sc["e"],
                "title": sc.get("title", ""),
                "sub": sc.get("sub", ""),
                "places": pl_objs,
                "stat": sc.get("num") or sc.get("year") or "",
                "wkind": "tank" if "tank" in low_txt else "missile",
                "sc_raw": sc,
                "pal": (i + rng.randint(0, 3)) % 4,
            })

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

    # Pre-build real satellite basemap patches once per map shot (fast disk-cached tiles!)
    sat_cache = {}
    for sh in shots:
        if sh["shot"] in ("3d_satellite", "3d_tilted") and sh.get("places"):
            pls = sh["places"]
            lo_c = sum(p["cx"] for p in pls) / len(pls)
            la_c = sum(p["cy"] for p in pls) / len(pls)
            sp_c = max(18.0, min(110.0, max((max(p["cx"] for p in pls) - min(p["cx"] for p in pls)) * 1.9 + 14.0,
                                            (max(p["cy"] for p in pls) - min(p["cy"] for p in pls)) * 2.4 + 14.0)))
            k = (round(lo_c, 1), round(la_c, 1), int(sp_c // 15))
            if k not in sat_cache:
                sat_cache[k] = _build_sat_basemap(lo_c, la_c, sp_c, W, H)
            sh["sat_pack"] = sat_cache[k]

    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)

    try:
        for fi in range(n_frames):
            if cancel is not None and cancel.is_set():
                p.kill()
                raise RuntimeError("Cancelled")
            t_sec = fi / float(fps_i)
            sh = shots[-1]
            sh_i = len(shots) - 1
            for idx, cand in enumerate(shots):
                if cand["s"] <= t_sec < cand["e"]:
                    sh = cand
                    sh_i = idx
                    break
            local_u = max(0.0, min(1.0, (t_sec - sh["s"]) / max(0.25, sh["e"] - sh["s"])))

            qp = QPainter(img)
            qp.setRenderHint(QPainter.Antialiasing, True)
            sk = sh["shot"]
            if sk == "3d_satellite":
                _draw_3d_satellite_or_tilted(qp, W, H, countries, sh["places"], local_u, t_sec, False, sh["title"], sh["sub"], sh["pal"], sat_pack=sh.get("sat_pack"))
            elif sk == "3d_tilted":
                _draw_3d_satellite_or_tilted(qp, W, H, countries, sh["places"], local_u, t_sec, True, sh["title"], sh["sub"], sh["pal"], sat_pack=sh.get("sat_pack"))
            elif sk == "3d_corridor":
                _draw_3d_corridor(qp, W, H, local_u, t_sec, sh["title"], sh["sub"])
            elif sk == "3d_bars":
                _draw_3d_bars_horizon(qp, W, H, local_u, t_sec, sh["title"], sh["sub"], sh["stat"])
            elif sk == "3d_battlefield":
                _draw_3d_battlefield(qp, W, H, local_u, t_sec, sh["title"], sh["sub"])
            elif sk == "3d_weapon":
                _draw_3d_weapon(qp, W, H, local_u, t_sec, sh["title"], sh["sub"], sh.get("wkind", "missile"))
            elif sk == "3d_globe":
                _draw_3d_globe_space(qp, W, H, countries, sh["places"], local_u, t_sec, sh["title"], sh["sub"], sh["stat"])
            else:
                MA._draw_story_scene_frame(qp, sh.get("sc_raw") or {"kind": sk, "title": sh["title"], "sub": sh["sub"]}, W, H, local_u, t_sec, countries, sh["pal"] + 1)

            # Smooth film cross-fade at cuts + subtle cinema vignette
            if local_u < 0.07:
                qp.fillRect(0, 0, W, H, QColor(0, 0, 0, int(190 * (1.0 - local_u / 0.07))))
            vg = QRadialGradient(W * 0.5, H * 0.5, max(W, H) * 0.74)
            vg.setColorAt(0.58, QColor(0, 0, 0, 0))
            vg.setColorAt(1.0, QColor(0, 0, 0, 115))
            qp.fillRect(0, 0, W, H, QBrush(vg))
            qp.end()

            p.stdin.write(bytes(img.constBits()))
            if on_progress and (fi % 6 == 0 or fi == n_frames - 1):
                on_progress((fi + 1) / float(n_frames), f"3D Shot {sh_i + 1}/{len(shots)} ({sk}) · frame {fi + 1}/{n_frames}")

        p.stdin.close()
        err = p.stderr.read().decode("utf-8", "replace")
        p.wait()
        if p.returncode != 0 or not os.path.isfile(out_path) or os.path.getsize(out_path) < 1024:
            raise RuntimeError("3D Map Explainer render failed: " + err[-300:])
        return out_path, shots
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
