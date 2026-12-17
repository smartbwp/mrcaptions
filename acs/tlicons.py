"""Crisp painted vector icons for the timeline toolbar and headers (no random Unicode/emoji)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap

CYAN = QColor("#3EA76A")
GREEN = QColor("#3EA76A")
MUTED = QColor("#B4C0CE")


def _draw(p, name, col):
    pen = QPen(col, 1.55)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if name == "cursor":
        path = QPainterPath(QPointF(5, 3))
        path.lineTo(5, 14)
        path.lineTo(8.2, 11.2)
        path.lineTo(10.5, 15.2)
        path.lineTo(12.2, 14.3)
        path.lineTo(9.8, 10.3)
        path.lineTo(13.8, 10.3)
        path.closeSubpath()
        p.setBrush(col)
        p.setPen(Qt.NoPen)
        p.drawPath(path)
    elif name == "trim":
        p.drawLine(QPointF(3.5, 4), QPointF(3.5, 14))
        p.drawLine(QPointF(14.5, 4), QPointF(14.5, 14))
        p.drawLine(QPointF(6, 9), QPointF(12, 9))
    elif name == "trim_left":
        # Vertical playhead at center-right + remaining right clip bar + left cut arrow
        p.drawLine(QPointF(9.5, 3.0), QPointF(9.5, 15.0))
        p.drawRoundedRect(QRectF(9.5, 5.2, 5.2, 7.6), 1.0, 1.0)
        p.drawLine(QPointF(3.2, 9.0), QPointF(7.2, 9.0))
        p.drawLine(QPointF(5.0, 7.0), QPointF(3.2, 9.0))
        p.drawLine(QPointF(5.0, 11.0), QPointF(3.2, 9.0))
    elif name == "trim_right":
        # Vertical playhead at center-left + remaining left clip bar + right cut arrow
        p.drawLine(QPointF(8.5, 3.0), QPointF(8.5, 15.0))
        p.drawRoundedRect(QRectF(3.3, 5.2, 5.2, 7.6), 1.0, 1.0)
        p.drawLine(QPointF(10.8, 9.0), QPointF(14.8, 9.0))
        p.drawLine(QPointF(13.0, 7.0), QPointF(14.8, 9.0))
        p.drawLine(QPointF(13.0, 11.0), QPointF(14.8, 9.0))
    elif name == "prev":
        p.drawLine(QPointF(3.5, 4), QPointF(3.5, 14))
        p.drawLine(QPointF(14.5, 4), QPointF(14.5, 14))
        p.drawLine(QPointF(6.5, 9), QPointF(12.5, 9))
        p.drawLine(QPointF(9, 6.5), QPointF(6.5, 9))
        p.drawLine(QPointF(9, 11.5), QPointF(6.5, 9))
    elif name == "next":
        p.drawLine(QPointF(3.5, 4), QPointF(3.5, 14))
        p.drawLine(QPointF(14.5, 4), QPointF(14.5, 14))
        p.drawLine(QPointF(5.5, 9), QPointF(11.5, 9))
        p.drawLine(QPointF(9, 6.5), QPointF(11.5, 9))
        p.drawLine(QPointF(9, 11.5), QPointF(11.5, 9))
    elif name == "split":
        p.drawEllipse(QPointF(5.2, 12.8), 2.1, 2.1)
        p.drawEllipse(QPointF(12.8, 12.8), 2.1, 2.1)
        p.drawLine(QPointF(6.5, 11.1), QPointF(13.2, 3.8))
        p.drawLine(QPointF(11.5, 11.1), QPointF(4.8, 3.8))
    elif name == "duplicate":
        p.drawRoundedRect(QRectF(3.5, 6.5, 8, 8), 1.5, 1.5)
        path = QPainterPath(QPointF(6.5, 6.5))
        path.lineTo(6.5, 4.5)
        path.arcTo(QRectF(6.5, 3.5, 2, 2), 180, -90)
        path.lineTo(13.5, 3.5)
        path.lineTo(14.5, 4.5)
        path.lineTo(14.5, 11.5)
        path.lineTo(11.5, 11.5)
        p.drawPath(path)
    elif name == "trash":
        p.drawLine(QPointF(4, 5.2), QPointF(14, 5.2))
        p.drawLine(QPointF(7, 3.5), QPointF(11, 3.5))
        p.drawRoundedRect(QRectF(5, 5.2, 8, 9.5), 1.2, 1.2)
        p.drawLine(QPointF(7.5, 7.6), QPointF(7.5, 12.3))
        p.drawLine(QPointF(10.5, 7.6), QPointF(10.5, 12.3))
    elif name == "magnet":
        path = QPainterPath(QPointF(5, 4.5))
        path.lineTo(5, 10)
        path.arcTo(QRectF(5, 6, 8, 8), 180, 180)
        path.lineTo(13, 4.5)
        p.drawPath(path)
        p.drawLine(QPointF(4.2, 6.5), QPointF(6, 6.5))
        p.drawLine(QPointF(12, 6.5), QPointF(13.8, 6.5))
    elif name == "marker_add":
        path = QPainterPath(QPointF(4.5, 3.5))
        path.lineTo(11.5, 3.5)
        path.lineTo(11.5, 14.5)
        path.lineTo(8, 11.5)
        path.lineTo(4.5, 14.5)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(14, 5), QPointF(14, 9))
        p.drawLine(QPointF(12, 7), QPointF(16, 7))
    elif name == "bookmark":
        path = QPainterPath(QPointF(5, 3.5))
        path.lineTo(13, 3.5)
        path.lineTo(13, 14.5)
        path.lineTo(9, 11.4)
        path.lineTo(5, 14.5)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "keyframe":
        path = QPainterPath(QPointF(9, 3.5))
        path.lineTo(14.5, 9)
        path.lineTo(9, 14.5)
        path.lineTo(3.5, 9)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "adjust":
        for y, kx in ((5.0, 7.0), (9.0, 11.5), (13.0, 8.0)):
            p.drawLine(QPointF(3.5, y), QPointF(14.5, y))
            p.setBrush(col)
            p.drawEllipse(QPointF(kx, y), 1.5, 1.5)
            p.setBrush(Qt.NoBrush)
    elif name == "fx":
        f = QFont("Segoe UI", 10, QFont.Bold)
        f.setItalic(True)
        p.setFont(f)
        p.drawText(QRectF(1, 1, 16, 16), Qt.AlignCenter, "fx")
    elif name == "speaker":
        path = QPainterPath(QPointF(3.5, 7))
        path.lineTo(6.2, 7)
        path.lineTo(9.5, 4.2)
        path.lineTo(9.5, 13.8)
        path.lineTo(6.2, 11)
        path.lineTo(3.5, 11)
        path.closeSubpath()
        p.drawPath(path)
        p.drawArc(QRectF(10, 6.2, 3.2, 5.6), -60 * 16, 120 * 16)
        p.drawArc(QRectF(11.2, 4.2, 4.5, 9.6), -60 * 16, 120 * 16)
    elif name == "view":
        p.drawRoundedRect(QRectF(3, 4.5, 12, 9), 1.5, 1.5)
        p.drawLine(QPointF(6.5, 4.5), QPointF(6.5, 13.5))
        p.drawLine(QPointF(11.5, 4.5), QPointF(11.5, 13.5))
    elif name == "zoom_out":
        p.drawLine(QPointF(4.5, 9), QPointF(13.5, 9))
    elif name == "zoom_in":
        p.drawLine(QPointF(4.5, 9), QPointF(13.5, 9))
        p.drawLine(QPointF(9, 4.5), QPointF(9, 13.5))
    elif name == "fit":
        p.drawRoundedRect(QRectF(3.2, 4.5, 11.6, 9), 1.5, 1.5)
        p.drawLine(QPointF(5.2, 9), QPointF(12.8, 9))
        p.drawLine(QPointF(6.8, 7.2), QPointF(5.2, 9))
        p.drawLine(QPointF(6.8, 10.8), QPointF(5.2, 9))
        p.drawLine(QPointF(11.2, 7.2), QPointF(12.8, 9))
        p.drawLine(QPointF(11.2, 10.8), QPointF(12.8, 9))
    elif name == "plus":
        p.drawLine(QPointF(4.5, 9), QPointF(13.5, 9))
        p.drawLine(QPointF(9, 4.5), QPointF(9, 13.5))
    elif name == "layers":
        for dy in (0, 3.5, 7.0):
            path = QPainterPath(QPointF(9, 3 + dy))
            path.lineTo(14.5, 5.5 + dy)
            path.lineTo(9, 8 + dy)
            path.lineTo(3.5, 5.5 + dy)
            path.closeSubpath()
            p.drawPath(path)
    elif name == "undo":
        p.drawArc(QRectF(5, 6, 8.5, 7.5), -30 * 16, 210 * 16)
        p.drawLine(QPointF(4, 5.5), QPointF(6.2, 8.5))
        p.drawLine(QPointF(4, 5.5), QPointF(7.5, 5.5))
    elif name == "redo":
        p.drawArc(QRectF(4.5, 6, 8.5, 7.5), 0, 210 * 16)
        p.drawLine(QPointF(14, 5.5), QPointF(11.8, 8.5))
        p.drawLine(QPointF(14, 5.5), QPointF(10.5, 5.5))
    elif name == "copy":
        p.drawRoundedRect(QRectF(6.2, 5.8, 7.8, 8.8), 1.3, 1.3)
        p.drawLine(QPointF(4, 11.5), QPointF(4, 4.2))
        p.drawLine(QPointF(4, 4.2), QPointF(10.5, 4.2))
    elif name == "paste":
        p.drawRoundedRect(QRectF(4.5, 4.5, 9, 10.2), 1.3, 1.3)
        p.drawRoundedRect(QRectF(6.8, 3, 4.4, 2.5), 0.8, 0.8)
        p.drawLine(QPointF(6.6, 8.8), QPointF(11.4, 8.8))
        p.drawLine(QPointF(6.6, 11.4), QPointF(10.2, 11.4))
    elif name == "crop":
        p.drawLine(QPointF(5.5, 3), QPointF(5.5, 12.5))
        p.drawLine(QPointF(5.5, 12.5), QPointF(15, 12.5))
        p.drawLine(QPointF(3, 5.5), QPointF(12.5, 5.5))
        p.drawLine(QPointF(12.5, 5.5), QPointF(12.5, 15))
    elif name == "rotate":
        p.drawArc(QRectF(4.2, 4.5, 9.6, 9.6), 45 * 16, 275 * 16)
        p.drawLine(QPointF(13.6, 5.2), QPointF(10.6, 5.6))
        p.drawLine(QPointF(13.6, 5.2), QPointF(13.2, 8.2))
    elif name == "flip":
        p.drawLine(QPointF(9, 3.2), QPointF(9, 14.8))
        for sx in (-1, 1):
            tri = QPainterPath(QPointF(9 + sx * 2.2, 9))
            tri.lineTo(9 + sx * 6.0, 5.5)
            tri.lineTo(9 + sx * 6.0, 12.5)
            tri.closeSubpath()
            p.drawPath(tri)
    elif name == "transform":
        p.drawRect(QRectF(5.5, 5.5, 7, 7))
        for cx, cy in ((3.8, 3.8), (14.2, 3.8), (3.8, 14.2), (14.2, 14.2)):
            p.drawEllipse(QPointF(cx, cy), 1.1, 1.1)
    elif name == "speed":
        p.drawArc(QRectF(3.5, 4.5, 11, 11), -30 * 16, 240 * 16)
        p.drawLine(QPointF(9, 10), QPointF(12.4, 6.8))
        p.drawEllipse(QPointF(9, 10), 1.1, 1.1)
    elif name == "freeze":
        p.drawLine(QPointF(9, 3.2), QPointF(9, 14.8))
        p.drawLine(QPointF(3.8, 6.2), QPointF(14.2, 11.8))
        p.drawLine(QPointF(14.2, 6.2), QPointF(3.8, 11.8))
    elif name == "reverse":
        p.drawArc(QRectF(4.2, 4.5, 9.6, 9.6), 135 * 16, 275 * 16)
        p.drawLine(QPointF(4.4, 5.2), QPointF(7.4, 5.6))
        p.drawLine(QPointF(4.4, 5.2), QPointF(4.8, 8.2))
    elif name == "captions":
        p.drawRoundedRect(QRectF(3, 4.5, 12, 9), 1.8, 1.8)
        p.drawLine(QPointF(5.4, 8), QPointF(8.4, 8))
        p.drawLine(QPointF(9.8, 8), QPointF(12.6, 8))
        p.drawLine(QPointF(5.4, 10.6), QPointF(11.4, 10.6))
    elif name == "more":
        p.setBrush(col)
        for x in (4.5, 9.0, 13.5):
            p.drawEllipse(QPointF(x, 9), 1.1, 1.1)
    elif name == "link":
        p.drawRoundedRect(QRectF(3.2, 6.5, 5.8, 5), 2.5, 2.5)
        p.drawRoundedRect(QRectF(9.0, 6.5, 5.8, 5), 2.5, 2.5)
        p.drawLine(QPointF(7.2, 9), QPointF(10.8, 9))
    elif name == "wave":
        for x, hh in ((4.0, 2.5), (6.5, 5.0), (9.0, 6.5), (11.5, 4.2), (14.0, 2.5)):
            p.drawLine(QPointF(x, 9 - hh), QPointF(x, 9 + hh))
    elif name == "play":
        tri = QPainterPath(QPointF(6.0, 4.5))
        tri.lineTo(13.5, 9.0)
        tri.lineTo(6.0, 13.5)
        tri.closeSubpath()
        p.setBrush(col)
        p.drawPath(tri)


_CACHE = {}


def tl_icon(name, active=False, size=18):
    key = (name, bool(active), size)
    if key in _CACHE:
        return _CACHE[key]
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    _draw(p, name, CYAN if active else MUTED)
    p.end()
    ic = QIcon(pm)
    _CACHE[key] = ic
    return ic


def tl_check_icon(name, size=18):
    """QIcon with both Off (muted) and On (cyan #12DCEB) states for checkable QToolButtons."""
    key = ("chk", name, size)
    if key in _CACHE:
        return _CACHE[key]
    ic = QIcon()
    for state, col in ((QIcon.Off, MUTED), (QIcon.On, CYAN)):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        _draw(p, name, col)
        p.end()
        ic.addPixmap(pm, QIcon.Normal, state)
    _CACHE[key] = ic
    return ic


def _draw_nav(p, name, col):
    """Draw 20x20 crisp vector icon for the top left-panel tabs."""
    pen = QPen(col, 1.65)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if name == "media":
        p.drawRoundedRect(QRectF(3, 4, 14, 12), 2.5, 2.5)
        tri = QPainterPath(QPointF(8.2, 7.2))
        tri.lineTo(13.0, 10.0)
        tri.lineTo(8.2, 12.8)
        tri.closeSubpath()
        p.setBrush(col)
        p.setPen(Qt.NoPen)
        p.drawPath(tri)
    elif name == "broll":
        for x0, y0, dx, dy in ((3.5, 4.5, 4, 4), (16.5, 4.5, -4, 4), (3.5, 15.5, 4, -4), (16.5, 15.5, -4, -4)):
            p.drawLine(QPointF(x0, y0), QPointF(x0 + dx, y0))
            p.drawLine(QPointF(x0, y0), QPointF(x0, y0 + dy))
        p.drawRoundedRect(QRectF(6.5, 7, 7, 6), 1.2, 1.2)
    elif name == "audio":
        p.drawEllipse(QPointF(6.0, 14.2), 2.1, 1.7)
        p.drawEllipse(QPointF(13.5, 13.0), 2.1, 1.7)
        p.drawLine(QPointF(8.0, 14.0), QPointF(8.0, 5.2))
        p.drawLine(QPointF(15.5, 12.8), QPointF(15.5, 4.0))
        p.drawLine(QPointF(8.0, 5.2), QPointF(15.5, 4.0))
    elif name == "sfx":
        for x, h in ((4.0, 4.0), (7.0, 9.0), (10.0, 13.0), (13.0, 7.5), (16.0, 4.5)):
            p.drawLine(QPointF(x, 10 - h / 2), QPointF(x, 10 + h / 2))
    elif name == "text":
        p.drawLine(QPointF(4.5, 5.0), QPointF(15.5, 5.0))
        p.drawLine(QPointF(10.0, 5.0), QPointF(10.0, 15.5))
        p.drawLine(QPointF(7.5, 15.5), QPointF(12.5, 15.5))
    elif name == "stickers":
        import math
        path = QPainterPath()
        for k in range(10):
            ang = math.radians(-90 + k * 36)
            rad = 6.8 if k % 2 == 0 else 3.1
            pt = QPointF(10 + rad * math.cos(ang), 10.2 + rad * math.sin(ang))
            if k == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "transitions":
        t1 = QPainterPath(QPointF(4, 5.5))
        t1.lineTo(9.5, 10.0)
        t1.lineTo(4, 14.5)
        t1.closeSubpath()
        t2 = QPainterPath(QPointF(16, 5.5))
        t2.lineTo(10.5, 10.0)
        t2.lineTo(16, 14.5)
        t2.closeSubpath()
        p.setBrush(col)
        p.drawPath(t1)
        p.drawPath(t2)
    elif name == "effects":
        path = QPainterPath(QPointF(10, 3.2))
        for px, py in ((11.8, 8.2), (16.8, 10), (11.8, 11.8), (10, 16.8), (8.2, 11.8), (3.2, 10), (8.2, 8.2)):
            path.lineTo(px, py)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "captions":
        p.drawRoundedRect(QRectF(3, 4.5, 14, 11), 2.2, 2.2)
        p.drawLine(QPointF(5.8, 8.5), QPointF(14.2, 8.5))
        p.drawLine(QPointF(5.8, 11.8), QPointF(11.5, 11.8))
    elif name == "voice":
        p.drawRoundedRect(QRectF(7.5, 3.5, 5.0, 8.2), 2.5, 2.5)
        p.drawArc(QRectF(5.5, 6.2, 9.0, 7.8), 0, -180 * 16)
        p.drawLine(QPointF(10.0, 14.0), QPointF(10.0, 16.5))
        p.drawLine(QPointF(7.5, 16.5), QPointF(12.5, 16.5))
    elif name == "models":
        import math
        path = QPainterPath()
        for k in range(6):
            ang = math.radians(-90 + k * 60)
            pt = QPointF(10 + 6.5 * math.cos(ang), 10 + 6.5 * math.sin(ang))
            if k == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(10, 10), QPointF(10, 3.5))
        p.drawLine(QPointF(10, 10), QPointF(15.6, 13.2))
        p.drawLine(QPointF(10, 10), QPointF(4.4, 13.2))
    elif name == "ai":
        p.drawRoundedRect(QRectF(4.2, 4.2, 11.6, 11.6), 3.0, 3.0)
        p.drawEllipse(QPointF(8.0, 9.2), 1.0, 1.0)
        p.drawEllipse(QPointF(12.0, 9.2), 1.0, 1.0)
        p.drawLine(QPointF(7.6, 12.6), QPointF(12.4, 12.6))
        p.drawLine(QPointF(10.0, 2.2), QPointF(10.0, 4.2))


def nav_check_icon(name, size=20):
    """QIcon with Off (muted) and On (green #5DC387) states for top navigation tabs."""
    key = ("nav", name, size)
    if key in _CACHE:
        return _CACHE[key]
    ic = QIcon()
    for state, col in ((QIcon.Off, MUTED), (QIcon.On, GREEN)):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        _draw_nav(p, name, col)
        p.end()
        ic.addPixmap(pm, QIcon.Normal, state)
    _CACHE[key] = ic
    return ic


def _draw_ui(p, name, col):
    """Draw crisp Lucide-style 18x18 vector icons for forms, headers, buttons, sidebars & tabs."""
    import math
    pen = QPen(col, 1.5)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if name == "globe":
        p.drawEllipse(QRectF(2.5, 2.5, 13.0, 13.0))
        p.drawEllipse(QRectF(6.0, 2.5, 6.0, 13.0))
        p.drawLine(QPointF(2.8, 9.0), QPointF(15.2, 9.0))
        p.drawLine(QPointF(4.2, 5.5), QPointF(13.8, 5.5))
        p.drawLine(QPointF(4.2, 12.5), QPointF(13.8, 12.5))
    elif name == "cc":
        p.drawRoundedRect(QRectF(2.0, 3.8, 14.0, 10.4), 2.2, 2.2)
        f = QFont("Segoe UI", 7, QFont.Bold)
        p.setFont(f)
        p.drawText(QRectF(2.0, 3.8, 14.0, 10.4), Qt.AlignCenter, "CC")
    elif name == "cpu":
        p.drawRoundedRect(QRectF(5.0, 5.0, 8.0, 8.0), 1.5, 1.5)
        p.drawRect(QRectF(7.4, 7.4, 3.2, 3.2))
        for d in (6.8, 11.2):
            p.drawLine(QPointF(d, 2.5), QPointF(d, 5.0))
            p.drawLine(QPointF(d, 13.0), QPointF(d, 15.5))
            p.drawLine(QPointF(2.5, d), QPointF(5.0, d))
            p.drawLine(QPointF(13.0, d), QPointF(15.5, d))
    elif name == "gpu":
        p.drawRoundedRect(QRectF(2.5, 4.5, 13.0, 8.5), 1.8, 1.8)
        p.drawEllipse(QPointF(6.8, 8.75), 2.3, 2.3)
        p.drawLine(QPointF(11.0, 7.0), QPointF(13.4, 7.0))
        p.drawLine(QPointF(11.0, 9.2), QPointF(13.4, 9.2))
        p.drawLine(QPointF(11.0, 11.2), QPointF(12.8, 11.2))
        p.drawLine(QPointF(5.0, 13.0), QPointF(5.0, 15.0))
        p.drawLine(QPointF(9.0, 13.0), QPointF(9.0, 15.0))
    elif name == "hash":
        p.drawLine(QPointF(6.5, 3.2), QPointF(5.2, 14.8))
        p.drawLine(QPointF(12.5, 3.2), QPointF(11.2, 14.8))
        p.drawLine(QPointF(3.2, 6.8), QPointF(14.8, 6.8))
        p.drawLine(QPointF(2.8, 11.2), QPointF(14.4, 11.2))
    elif name == "layers":
        for dy in (0.0, 3.4, 6.8):
            path = QPainterPath(QPointF(9.0, 2.5 + dy))
            path.lineTo(15.2, 5.4 + dy)
            path.lineTo(9.0, 8.3 + dy)
            path.lineTo(2.8, 5.4 + dy)
            path.closeSubpath()
            if dy == 0.0:
                p.drawPath(path)
            else:
                p.drawLine(QPointF(2.8, 5.4 + dy), QPointF(9.0, 8.3 + dy))
                p.drawLine(QPointF(9.0, 8.3 + dy), QPointF(15.2, 5.4 + dy))
    elif name == "gear":
        p.drawEllipse(QPointF(9.0, 9.0), 2.6, 2.6)
        for k in range(8):
            a = math.radians(k * 45)
            p.drawLine(QPointF(9.0 + 4.3 * math.cos(a), 9.0 + 4.3 * math.sin(a)),
                       QPointF(9.0 + 6.4 * math.cos(a), 9.0 + 6.4 * math.sin(a)))
        p.drawEllipse(QPointF(9.0, 9.0), 4.8, 4.8)
    elif name == "crown":
        path = QPainterPath(QPointF(2.8, 13.5))
        path.lineTo(3.8, 5.8)
        path.lineTo(6.8, 9.2)
        path.lineTo(9.0, 4.5)
        path.lineTo(11.2, 9.2)
        path.lineTo(14.2, 5.8)
        path.lineTo(15.2, 13.5)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "bolt":
        path = QPainterPath(QPointF(10.2, 2.2))
        path.lineTo(4.2, 9.8)
        path.lineTo(8.8, 9.8)
        path.lineTo(7.8, 15.8)
        path.lineTo(13.8, 8.2)
        path.lineTo(9.2, 8.2)
        path.closeSubpath()
        p.setBrush(col)
        p.drawPath(path)
    elif name == "layout":
        p.drawRoundedRect(QRectF(2.8, 2.8, 12.4, 12.4), 1.8, 1.8)
        p.drawLine(QPointF(2.8, 7.2), QPointF(15.2, 7.2))
        p.drawLine(QPointF(7.8, 7.2), QPointF(7.8, 15.2))
    elif name == "star":
        path = QPainterPath()
        for k in range(10):
            r = 6.2 if k % 2 == 0 else 2.8
            ang = math.radians(-90 + k * 36)
            pt = QPointF(9.0 + r * math.cos(ang), 9.2 + r * math.sin(ang))
            if k == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "grid":
        for x in (3.0, 10.2):
            for y in (3.0, 10.2):
                p.drawRoundedRect(QRectF(x, y, 4.8, 4.8), 1.0, 1.0)
    elif name == "folder":
        path = QPainterPath(QPointF(2.8, 5.0))
        path.lineTo(7.2, 5.0)
        path.lineTo(8.6, 6.8)
        path.lineTo(15.2, 6.8)
        path.lineTo(15.2, 14.0)
        path.lineTo(2.8, 14.0)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "flame":
        path = QPainterPath(QPointF(9.2, 2.5))
        path.quadTo(14.0, 6.8, 13.5, 11.2)
        path.quadTo(13.0, 15.2, 9.0, 15.4)
        path.quadTo(4.8, 15.2, 4.5, 11.0)
        path.quadTo(4.4, 7.8, 7.0, 5.6)
        path.quadTo(6.8, 8.2, 8.8, 8.4)
        path.quadTo(7.8, 5.2, 9.2, 2.5)
        p.drawPath(path)
    elif name == "film":
        p.drawRoundedRect(QRectF(2.6, 3.6, 12.8, 10.8), 1.6, 1.6)
        p.drawLine(QPointF(5.6, 3.6), QPointF(5.6, 14.4))
        p.drawLine(QPointF(12.4, 3.6), QPointF(12.4, 14.4))
        p.drawLine(QPointF(2.6, 7.2), QPointF(5.6, 7.2))
        p.drawLine(QPointF(2.6, 10.8), QPointF(5.6, 10.8))
        p.drawLine(QPointF(12.4, 7.2), QPointF(15.4, 7.2))
        p.drawLine(QPointF(12.4, 10.8), QPointF(15.4, 10.8))
    elif name == "doc":
        path = QPainterPath(QPointF(4.2, 2.6))
        path.lineTo(10.8, 2.6)
        path.lineTo(13.8, 5.6)
        path.lineTo(13.8, 15.4)
        path.lineTo(4.2, 15.4)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(6.5, 8.6), QPointF(11.5, 8.6))
        p.drawLine(QPointF(6.5, 11.6), QPointF(10.2, 11.6))
    elif name == "gamepad":
        p.drawRoundedRect(QRectF(2.2, 5.2, 13.6, 7.8), 3.6, 3.6)
        p.drawLine(QPointF(5.8, 7.6), QPointF(5.8, 10.6))
        p.drawLine(QPointF(4.3, 9.1), QPointF(7.3, 9.1))
        p.setBrush(col)
        p.drawEllipse(QPointF(11.6, 8.2), 0.8, 0.8)
        p.drawEllipse(QPointF(13.2, 9.8), 0.8, 0.8)
    elif name == "smile":
        p.drawEllipse(QRectF(2.6, 2.6, 12.8, 12.8))
        p.setBrush(col)
        p.drawEllipse(QPointF(6.8, 7.4), 0.8, 0.8)
        p.drawEllipse(QPointF(11.2, 7.4), 0.8, 0.8)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(5.6, 7.4, 6.8, 5.2), -25 * 16, -130 * 16)
    elif name == "sparkle":
        path = QPainterPath(QPointF(9.0, 2.2))
        for px, py in ((10.6, 7.4), (15.8, 9.0), (10.6, 10.6), (9.0, 15.8), (7.4, 10.6), (2.2, 9.0), (7.4, 7.4)):
            path.lineTo(px, py)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "chart":
        p.drawLine(QPointF(4.2, 14.5), QPointF(4.2, 10.2))
        p.drawLine(QPointF(9.0, 14.5), QPointF(9.0, 5.2))
        p.drawLine(QPointF(13.8, 14.5), QPointF(13.8, 7.8))
    elif name == "home":
        path = QPainterPath(QPointF(2.5, 8.6))
        path.lineTo(9.0, 3.0)
        path.lineTo(15.5, 8.6)
        p.drawPath(path)
        p.drawLine(QPointF(4.5, 7.4), QPointF(4.5, 14.8))
        p.drawLine(QPointF(13.5, 7.4), QPointF(13.5, 14.8))
        p.drawLine(QPointF(4.5, 14.8), QPointF(13.5, 14.8))
    elif name == "export":
        p.drawLine(QPointF(9.0, 11.8), QPointF(9.0, 3.2))
        p.drawLine(QPointF(5.8, 6.4), QPointF(9.0, 3.2))
        p.drawLine(QPointF(12.2, 6.4), QPointF(9.0, 3.2))
        p.drawLine(QPointF(3.2, 11.4), QPointF(3.2, 14.6))
        p.drawLine(QPointF(3.2, 14.6), QPointF(14.8, 14.6))
        p.drawLine(QPointF(14.8, 14.6), QPointF(14.8, 11.4))
    elif name == "shield":
        path = QPainterPath(QPointF(9.0, 2.6))
        path.lineTo(14.4, 4.8)
        path.lineTo(14.4, 9.2)
        path.quadTo(14.4, 13.4, 9.0, 15.6)
        path.quadTo(3.6, 13.4, 3.6, 9.2)
        path.lineTo(3.6, 4.8)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "sliders":
        for y, kx in ((4.8, 6.8), (9.0, 11.4), (13.2, 7.8)):
            p.drawLine(QPointF(3.0, y), QPointF(15.0, y))
            p.setBrush(col)
            p.drawEllipse(QPointF(kx, y), 1.5, 1.5)
            p.setBrush(Qt.NoBrush)
    elif name == "type_aa":
        f = QFont("Segoe UI", 9, QFont.Bold)
        p.setFont(f)
        p.drawText(QRectF(1.0, 1.0, 16.0, 16.0), Qt.AlignCenter, "Aa")
    elif name == "transition":
        t1 = QPainterPath(QPointF(3.2, 4.5))
        t1.lineTo(8.5, 9.0)
        t1.lineTo(3.2, 13.5)
        t1.closeSubpath()
        t2 = QPainterPath(QPointF(14.8, 4.5))
        t2.lineTo(9.5, 9.0)
        t2.lineTo(14.8, 13.5)
        t2.closeSubpath()
        p.setBrush(col)
        p.drawPath(t1)
        p.drawPath(t2)
    elif name == "check":
        p.drawLine(QPointF(3.8, 9.4), QPointF(7.4, 13.0))
        p.drawLine(QPointF(7.4, 13.0), QPointF(14.4, 5.2))
    elif name == "merge":
        p.drawRoundedRect(QRectF(2.6, 5.2, 5.2, 7.6), 1.2, 1.2)
        p.drawRoundedRect(QRectF(10.2, 5.2, 5.2, 7.6), 1.2, 1.2)
        p.drawLine(QPointF(7.8, 9.0), QPointF(10.2, 9.0))
    elif name == "search":
        p.drawEllipse(QPointF(7.8, 7.8), 4.4, 4.4)
        p.drawLine(QPointF(11.1, 11.1), QPointF(14.8, 14.8))
    elif name == "clock":
        p.drawEllipse(QRectF(2.8, 2.8, 12.4, 12.4))
        p.drawLine(QPointF(9.0, 5.4), QPointF(9.0, 9.2))
        p.drawLine(QPointF(9.0, 9.2), QPointF(11.8, 10.8))
    elif name == "play_solid":
        tri = QPainterPath(QPointF(5.5, 3.8))
        tri.lineTo(14.2, 9.0)
        tri.lineTo(5.5, 14.2)
        tri.closeSubpath()
        p.setBrush(col)
        p.drawPath(tri)
    else:
        _draw(p, name, col)


def ui_pixmap(name, color="#B8C4D0", size=16):
    key = ("uipm", name, str(color), size)
    if key in _CACHE:
        return _CACHE[key]
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(2.0)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / 18.0, size / 18.0)
    _draw_ui(p, name, QColor(color))
    p.end()
    _CACHE[key] = pm
    return pm


def ui_icon(name, color="#B8C4D0", size=16):
    key = ("uiic", name, str(color), size)
    if key in _CACHE:
        return _CACHE[key]
    ic = QIcon(ui_pixmap(name, color=color, size=size))
    _CACHE[key] = ic
    return ic
