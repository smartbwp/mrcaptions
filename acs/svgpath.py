"""Small SVG shape reader for the built-in logos and icons (1.4.6): turns SVG path data and basic shapes into a
QPainterPath, so no Qt SVG module is needed (an update patch only brings the exe, and PCs that started on an
older version have no Qt SVG files)."""
from __future__ import annotations

import math
import re

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainterPath

_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _arc(path, x0, y0, rx, ry, phi, large, sweep, x, y):
    """SVG elliptical arc from (x0, y0) to (x, y) as cubic Beziers (endpoint to centre form, SVG spec F.6)."""
    if rx == 0 or ry == 0:
        path.lineTo(x, y)
        return
    rx, ry = abs(rx), abs(ry)
    cp, sp = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (x0 - x) / 2.0, (y0 - y) / 2.0
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        co = -co
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (x0 + x) / 2.0
    cy = sp * cxp + cp * cyp + (y0 + y) / 2.0

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(1, int(math.ceil(abs(dt) / (math.pi / 2) - 1e-9)))
    step = dt / n
    k = 4.0 / 3.0 * math.tan(step / 4.0)
    for i in range(n):
        a1, a2 = t1 + i * step, t1 + (i + 1) * step
        c1, s1, c2, s2 = math.cos(a1), math.sin(a1), math.cos(a2), math.sin(a2)
        e1 = (c1 - k * s1, s1 + k * c1)
        e2 = (c2 + k * s2, s2 - k * c2)
        pts = []
        for ex, ey in (e1, e2, (c2, s2)):
            px, py = rx * ex, ry * ey
            pts.append((cp * px - sp * py + cx, sp * px + cp * py + cy))
        path.cubicTo(pts[0][0], pts[0][1], pts[1][0], pts[1][1], pts[2][0], pts[2][1])


_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _tokens(d):
    """Commands and numbers of SVG path data. Arc flags are single 0 / 1 characters that may touch the next
    number ("a5 5 0 00-4 1" = flags 0, 0 then -4), so after an A they are read one character at a time."""
    out, i, n = [], 0, len(d or "")
    cmd, argi = None, 0
    while i < n:
        ch = d[i]
        if ch in " \t\r\n,":
            i += 1
            continue
        if ch.isalpha():
            cmd, argi = ch, 0
            out.append(ch)
            i += 1
            continue
        if cmd in ("A", "a") and argi % 7 in (3, 4) and ch in "01":
            out.append(ch)
            argi += 1
            i += 1
            continue
        m = _NUM.match(d, i)
        if not m:
            i += 1
            continue
        out.append(m.group(0))
        argi += 1
        i = m.end()
    return out


def path_from_d(d, path=None):
    """SVG path data (all commands, relative and absolute) into a QPainterPath."""
    path = path if path is not None else QPainterPath()
    toks = _tokens(d or "")
    i, cmd = 0, None
    x = y = sx = sy = 0.0
    lc = None  # last control point, for S / T
    while i < len(toks):
        tk = toks[i]
        if tk.isalpha():
            cmd = tk
            i += 1
            if cmd in "Zz":
                path.closeSubpath()
                x, y = sx, sy
                lc = None
                continue
        if cmd is None:
            break
        up = cmd.upper()
        nargs = _ARGS[up]
        if i + nargs > len(toks) or any(t.isalpha() for t in toks[i:i + nargs]):
            break
        a = [float(t) for t in toks[i:i + nargs]]
        i += nargs
        rel = cmd.islower()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if up == "M":
            x, y = a[0] + ox, a[1] + oy
            path.moveTo(x, y)
            sx, sy = x, y
            cmd = "l" if rel else "L"  # more pairs after M are lines
            lc = None
        elif up == "L":
            x, y = a[0] + ox, a[1] + oy
            path.lineTo(x, y)
            lc = None
        elif up == "H":
            x = a[0] + (x if rel else 0.0)
            path.lineTo(x, y)
            lc = None
        elif up == "V":
            y = a[0] + (y if rel else 0.0)
            path.lineTo(x, y)
            lc = None
        elif up == "C":
            c1 = (a[0] + ox, a[1] + oy)
            c2 = (a[2] + ox, a[3] + oy)
            x, y = a[4] + ox, a[5] + oy
            path.cubicTo(c1[0], c1[1], c2[0], c2[1], x, y)
            lc = ("C", c2)
        elif up == "S":
            c1 = (2 * x - lc[1][0], 2 * y - lc[1][1]) if lc and lc[0] == "C" else (x, y)
            c2 = (a[0] + ox, a[1] + oy)
            x, y = a[2] + ox, a[3] + oy
            path.cubicTo(c1[0], c1[1], c2[0], c2[1], x, y)
            lc = ("C", c2)
        elif up == "Q":
            c = (a[0] + ox, a[1] + oy)
            x, y = a[2] + ox, a[3] + oy
            path.quadTo(c[0], c[1], x, y)
            lc = ("Q", c)
        elif up == "T":
            c = (2 * x - lc[1][0], 2 * y - lc[1][1]) if lc and lc[0] == "Q" else (x, y)
            x, y = a[0] + ox, a[1] + oy
            path.quadTo(c[0], c[1], x, y)
            lc = ("Q", c)
        elif up == "A":
            nx, ny = a[5] + ox, a[6] + oy
            _arc(path, x, y, a[0], a[1], a[2], bool(a[3]), bool(a[4]), nx, ny)
            x, y = nx, ny
            lc = None
    return path


_ATTR = re.compile(r'([a-zA-Z_-]+)="([^"]*)"')


def shapes_path(body):
    """Lucide-style SVG elements (path, circle, ellipse, rect, line, polyline, polygon) into one QPainterPath."""
    out = QPainterPath()
    for tag, attrs in re.findall(r"<(path|circle|ellipse|rect|line|polyline|polygon)\b([^>]*)/?>", body or ""):
        at = dict(_ATTR.findall(attrs))
        f = lambda k, dv=0.0: float(at.get(k, dv) or dv)  # noqa: E731
        if tag == "path":
            path_from_d(at.get("d", ""), out)
        elif tag == "circle":
            out.addEllipse(QPointF(f("cx"), f("cy")), f("r"), f("r"))
        elif tag == "ellipse":
            out.addEllipse(QPointF(f("cx"), f("cy")), f("rx"), f("ry"))
        elif tag == "rect":
            rx = f("rx", at.get("ry", 0) or 0)
            ry = f("ry", rx)
            out.addRoundedRect(QRectF(f("x"), f("y"), f("width"), f("height")), rx, ry)
        elif tag == "line":
            out.moveTo(f("x1"), f("y1"))
            out.lineTo(f("x2"), f("y2"))
        else:
            nums = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)", at.get("points", ""))]
            pts = list(zip(nums[0::2], nums[1::2]))
            if pts:
                out.moveTo(*pts[0])
                for px, py in pts[1:]:
                    out.lineTo(px, py)
                if tag == "polygon":
                    out.closeSubpath()
    return out
