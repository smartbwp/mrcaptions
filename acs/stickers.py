"""Comprehensive YouTube Creator Sticker Library (6 categories + Animated + Custom Imported)."""
from __future__ import annotations

import math
import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QMovie,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)

CATEGORIES = [
    ("engagement", "YT Engagement"),
    ("yt_icons", "YT Icons"),
    ("social", "Social Media"),
    ("graphics", "Creator Graphics"),
    ("styles", "Content Styles"),
    ("animated", "Animated"),
    ("logos", "Social Logos"),
    ("icons", "Creator Icons"),
]

# (id, name, category, animated, badge_text, bg_color, fg_color, icon_glyph)
CATALOG = [
    # 1. YouTube Engagement
    ("stk_sub", "Subscribe", "engagement", False, "SUBSCRIBE", "#DC2626", "#FFFFFF", "▶"),
    ("stk_subd", "Subscribed", "engagement", False, "SUBSCRIBED ✓", "#334155", "#E2E8F0", "🔔"),
    ("stk_sub_btn", "Subscribe Button", "engagement", False, "SUBSCRIBE", "#EF4444", "#FFFFFF", "🔔"),
    ("stk_bell", "Bell Notification", "engagement", False, "TURN ON BELL", "#F59E0B", "#111827", "🔔"),
    ("stk_like", "Like", "engagement", False, "LIKE", "#2563EB", "#FFFFFF", "👍"),
    ("stk_dislike", "Dislike", "engagement", False, "DISLIKE", "#475569", "#F8FAFC", "👎"),
    ("stk_share", "Share", "engagement", False, "SHARE", "#16A34A", "#FFFFFF", "↗"),
    ("stk_comment", "Comment", "engagement", False, "COMMENT", "#0EA5E9", "#FFFFFF", "💬"),
    ("stk_follow", "Follow", "engagement", False, "FOLLOW +", "#7C3AED", "#FFFFFF", "★"),
    ("stk_join", "Join", "engagement", False, "JOIN", "#059669", "#FFFFFF", "✦"),
    ("stk_thanks", "Thanks", "engagement", False, "THANKS ♥", "#DB2777", "#FFFFFF", "♥"),
    ("stk_superchat", "Super Chat", "engagement", False, "$ SUPER CHAT", "#15803D", "#FEF08A", "💬"),

    # 2. YouTube Icons
    ("stk_yt_play", "Play Button", "yt_icons", False, "", "#DC2626", "#FFFFFF", "▶"),
    ("stk_shorts", "Shorts Icon", "yt_icons", False, "SHORTS", "#E11D48", "#FFFFFF", "⚡"),
    ("stk_studio", "Studio Gear", "yt_icons", False, "STUDIO", "#1E293B", "#38BDF8", "⚙"),
    ("stk_channel", "Channel Badge", "yt_icons", False, "CHANNEL", "#0F172A", "#5BFF3A", "📺"),
    ("stk_notif", "Notification", "yt_icons", False, "9+", "#EF4444", "#FFFFFF", "🔔"),
    ("stk_pause", "Pause Icon", "yt_icons", False, "", "#1E293B", "#F8FAFC", "⏸"),
    ("stk_replay", "Replay Icon", "yt_icons", False, "REPLAY", "#0284C7", "#FFFFFF", "↺"),

    # 3. Social Media
    ("stk_fb", "Facebook", "social", False, "Facebook", "#1877F2", "#FFFFFF", "f"),
    ("stk_ig", "Instagram", "social", False, "Instagram", "#E1306C", "#FFFFFF", "◎"),
    ("stk_tt", "TikTok", "social", False, "TikTok", "#111827", "#22D3EE", "♪"),
    ("stk_x", "X", "social", False, "X", "#0F172A", "#FFFFFF", "𝕏"),
    ("stk_wa", "WhatsApp", "social", False, "WhatsApp", "#16A34A", "#FFFFFF", "✆"),
    ("stk_tg", "Telegram", "social", False, "Telegram", "#0284C7", "#FFFFFF", "✈"),
    ("stk_dc", "Discord", "social", False, "Discord", "#5865F2", "#FFFFFF", "🎮"),

    # 4. Video Editing & Creator Graphics
    ("stk_arr_r", "Arrow Right", "graphics", False, "", "#FACC15", "#111827", "➜"),
    ("stk_arr_u", "Arrow Up", "graphics", False, "", "#22C55E", "#FFFFFF", "⬆"),
    ("stk_circle_hl", "Circle Highlight", "graphics", False, "", "#EF4444", "#EF4444", "⭕"),
    ("stk_box_hl", "Box Highlight", "graphics", False, "", "#5BFF3A", "#5BFF3A", "▢"),
    ("stk_pointer", "Pointer Hand", "graphics", False, "LOOK", "#F59E0B", "#FFFFFF", "👉"),
    ("stk_click", "Click Indicator", "graphics", False, "CLICK", "#38BDF8", "#082F49", "🖱"),
    ("stk_cursor", "Mouse Cursor", "graphics", False, "", "#FFFFFF", "#0F172A", "➤"),
    ("stk_tap", "Tap Indicator", "graphics", False, "TAP", "#A855F7", "#FFFFFF", "👆"),
    ("stk_swipe", "Swipe Left", "graphics", False, "SWIPE", "#06B6D4", "#FFFFFF", "⇄"),
    ("stk_check", "Checkmark", "graphics", False, "", "#16D94A", "#052E16", "✔"),
    ("stk_cross", "Cross Mark", "graphics", False, "", "#EF4444", "#FFFFFF", "✖"),
    ("stk_num1", "Number 1", "graphics", False, "#1", "#16D94A", "#052E16", "1"),
    ("stk_num2", "Number 2", "graphics", False, "#2", "#38BDF8", "#082F49", "2"),
    ("stk_num3", "Number 3", "graphics", False, "#3", "#FACC15", "#111827", "3"),
    ("stk_emoji_fire", "Fire Emoji", "graphics", False, "", "", "#FFFFFF", "🔥"),
    ("stk_emoji_wow", "Wow Reaction", "graphics", False, "", "", "#FFFFFF", "😮"),
    ("stk_speech", "Speech Bubble", "graphics", False, "WOW!", "#FFFFFF", "#111827", "💬"),
    ("stk_badge_new", "NEW Badge", "graphics", False, "NEW", "#16D94A", "#052E16", "★"),

    # 5. YouTube Content Styles
    ("stk_gaming", "Gaming", "styles", False, "GAMING", "#7C3AED", "#FFFFFF", "🎮"),
    ("stk_reaction", "Reaction", "styles", False, "REACTION", "#F59E0B", "#111827", "🤯"),
    ("stk_meme", "Funny & Meme", "styles", False, "LOL!", "#EC4899", "#FFFFFF", "😂"),
    ("stk_news", "News Badge", "styles", False, "LIVE NEWS", "#DC2626", "#FFFFFF", "📰"),
    ("stk_edu", "Education", "styles", False, "LEARN", "#0284C7", "#FFFFFF", "🎓"),
    ("stk_tut", "Tutorial", "styles", False, "STEP BY STEP", "#059669", "#FFFFFF", "🛠"),
    ("stk_pod", "Podcast", "styles", False, "PODCAST", "#9333EA", "#FFFFFF", "🎙"),
    ("stk_vlog", "Vlogging", "styles", False, "DAILY VLOG", "#EA580C", "#FFFFFF", "📷"),
    ("stk_tech", "Technology", "styles", False, "TECH", "#0EA5E9", "#FFFFFF", "💻"),
    ("stk_doc", "Documentary", "styles", False, "STORY", "#334155", "#FACC15", "🎞"),
    ("stk_biz", "Business", "styles", False, "FINANCE", "#15803D", "#FFFFFF", "📈"),
    ("stk_cine", "Cinematic", "styles", False, "CINEMA", "#0F172A", "#E2E8F0", "🎬"),

    # 6. Animated Stickers
    ("stk_anim_sub", "Animated Subscribe", "animated", True, "SUBSCRIBE", "#DC2626", "#FFFFFF", "🔔"),
    ("stk_anim_bell", "Bell Ringing", "animated", True, "RING!", "#F59E0B", "#111827", "🔔"),
    ("stk_anim_like", "Like Pop", "animated", True, "LIKE!", "#2563EB", "#FFFFFF", "👍"),
    ("stk_anim_click", "Click Ripple", "animated", True, "CLICK", "#38BDF8", "#082F49", "🖱"),
    ("stk_anim_arr", "Arrow Bounce", "animated", True, "", "#5BFF3A", "#052E16", "➜"),
    ("stk_anim_load", "Loading Spinner", "animated", True, "", "#0EA5E9", "#FFFFFF", "◌"),
    ("stk_anim_emoji", "Emoji Pop", "animated", True, "", "", "#FFFFFF", "😍"),
    ("stk_anim_fire", "Fire Sparks", "animated", True, "HOT!", "#EA580C", "#FEF08A", "🔥"),
    ("stk_anim_spark", "Sparkles", "animated", True, "", "#FACC15", "#FFFFFF", "✨"),
    ("stk_anim_social", "Social Pulse", "animated", True, "FOLLOW", "#DB2777", "#FFFFFF", "★"),
]

# 7. Social logos (Simple Icons shapes, CC0): a round logo badge for each service, and Follow / Subscribe pills
from .social_logos import LOGOS as _LOGOS  # noqa: E402

_PILL = {"youtube": "SUBSCRIBE", "instagram": "FOLLOW", "tiktok": "FOLLOW", "facebook": "FOLLOW", "x": "FOLLOW",
         "whatsapp": "JOIN", "telegram": "JOIN", "discord": "JOIN", "twitch": "LIVE", "spotify": "LISTEN",
         "snapchat": "ADD ME", "threads": "FOLLOW"}
for _slug, (_nm, _hex, _d) in _LOGOS.items():
    CATALOG.append(("stk_logo_" + _slug, _nm + " Logo", "logos", False, "", _hex, "", ""))
for _slug, _word in _PILL.items():
    CATALOG.append(("stk_pill_" + _slug, _LOGOS[_slug][0] + " " + _word.title(), "logos", False, _word,
                    _LOGOS[_slug][1], "", ""))

# 8. Creator icons (Lucide shapes, ISC): a white icon on a round colour badge
from .creator_icons import ICONS as _ICONS  # noqa: E402

for _slug, (_nm, _col, _body) in _ICONS.items():
    CATALOG.append(("stk_icon_" + _slug, _nm, "icons", False, "", _col, "", ""))

BY_ID = {s[0]: s for s in CATALOG}
_LOGO_CACHE: dict = {}


def _ink_for(bg_hex):
    """Black or white, whichever reads on this brand colour."""
    c = QColor(bg_hex)
    lum = 0.299 * c.redF() + 0.587 * c.greenF() + 0.114 * c.blueF()
    return "#111111" if lum > 0.62 else "#FFFFFF"


def _logo_image(slug, color, px, icon=False):
    """The logo (filled) or icon (2 px round stroke) drawn from its own SVG shape data with QPainterPath, so no
    Qt SVG module is needed (older installs updated by the patch don't have it)."""
    key = (slug, color, int(px), icon)
    im = _LOGO_CACHE.get(key)
    if im is None:
        from .svgpath import path_from_d, shapes_path
        if icon:
            from .creator_icons import ICONS
            path = shapes_path(ICONS[slug][2])
        else:
            from .social_logos import LOGOS
            path = path_from_d(LOGOS[slug][2])
            path.setFillRule(Qt.WindingFill)
        im = QImage(int(px), int(px), QImage.Format_ARGB32_Premultiplied)
        im.fill(Qt.transparent)
        q = QPainter(im)
        try:
            q.setRenderHint(QPainter.Antialiasing, True)
            q.scale(px / 24.0, px / 24.0)
            if icon:
                q.setBrush(Qt.NoBrush)
                q.setPen(QPen(QColor(color), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            else:
                q.setPen(Qt.NoPen)
                q.setBrush(QColor(color))
            q.drawPath(path)
        finally:
            q.end()
        if len(_LOGO_CACHE) > 200:
            _LOGO_CACHE.clear()
        _LOGO_CACHE[key] = im
    return im


def _draw_logo_sticker(p, sid, r, meta):
    _id, _nm, _cat, _a, label, bg_hex, _fg, _g = meta
    slug = sid.split("_", 2)[2]
    ink = _ink_for(bg_hex)
    icon = sid.startswith("stk_icon_")
    if not label:  # round badge with the logo
        rad = min(r.width(), r.height()) * 0.42
        cx, cy = r.center().x(), r.center().y()
        p.setPen(QPen(QColor(255, 255, 255, 90) if ink == "#FFFFFF" else QColor(0, 0, 0, 60), 1.5))
        p.setBrush(QColor(bg_hex))
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        px = max(8, int(rad * (1.05 if icon else 1.15)))
        p.drawImage(QPointF(cx - px / 2.0, cy - px / 2.0), _logo_image(slug, ink, px, icon))
        return
    bh = min(r.height() * 0.62, max(22.0, r.height() * 0.56))
    bw = min(r.width() * 0.94, max(bh * 3.2, r.width() * 0.88))
    pr = QRectF(r.center().x() - bw / 2.0, r.center().y() - bh / 2.0, bw, bh)
    p.setPen(QPen(QColor(255, 255, 255, 70), 1.2))
    p.setBrush(QColor(bg_hex))
    p.drawRoundedRect(pr, bh * 0.5, bh * 0.5)
    px = max(8, int(bh * 0.62))
    p.drawImage(QPointF(pr.left() + bh * 0.28, pr.center().y() - px / 2.0), _logo_image(slug, ink, px))
    f = QFont("Montserrat")
    f.setPixelSize(max(9, int(bh * 0.38)))
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor(ink))
    p.drawText(pr.adjusted(bh * 0.28 + px + 6, 0, -bh * 0.3, 0), Qt.AlignCenter, label)
_CUSTOM_CACHE: dict[str, QImage] = {}
_MOVIE_CACHE: dict[str, QMovie] = {}


def get_meta(sid: str):
    return BY_ID.get(sid)


def is_animated_file(path: str) -> bool:
    return os.path.splitext(path or "")[1].lower() in (".gif", ".webp")


def _load_custom_frame(path: str, t: float = 0.0) -> QImage:
    if not path or not os.path.isfile(path):
        return QImage()
    if is_animated_file(path):
        mv = _MOVIE_CACHE.get(path)
        if mv is None:
            mv = QMovie(path)
            mv.setCacheMode(QMovie.CacheAll)
            _MOVIE_CACHE[path] = mv
        cnt = mv.frameCount()
        if cnt > 1:
            mv.jumpToFrame(int((t * 15.0) % cnt))
            im = mv.currentImage()
            if not im.isNull():
                return im
    if path not in _CUSTOM_CACHE:
        _CUSTOM_CACHE[path] = QImage(path)
    return _CUSTOM_CACHE[path]


def draw_sticker(p: QPainter, sid: str, r: QRectF, t: float = 0.0, custom_path: str = ""):
    """Render any built-in YouTube sticker or custom transparent PNG/SVG/GIF cleanly into QRectF r."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    if custom_path:
        im = _load_custom_frame(custom_path, t=t)
        if not im.isNull():
            scaled = im.scaled(r.size().toSize(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            x = r.center().x() - scaled.width() / 2.0
            y = r.center().y() - scaled.height() / 2.0
            p.drawImage(QPointF(x, y), scaled)
        p.restore()
        return

    meta = BY_ID.get(sid)
    if not meta:
        p.restore()
        return
    _id, nm, _cat, is_anim, label, bg_hex, fg_hex, glyph = meta
    if sid.startswith(("stk_logo_", "stk_pill_", "stk_icon_")):
        try:
            _draw_logo_sticker(p, sid, r, meta)
        except Exception:  # never leave the painter half-used: that can close the app
            import traceback
            traceback.print_exc()
        p.restore()
        return

    # Animated sticker subtle live motion
    if is_anim:
        if sid in ("stk_anim_sub", "stk_anim_like", "stk_anim_emoji", "stk_anim_social"):
            sc = 1.0 + 0.08 * math.sin(t * 7.0)
            p.translate(r.center())
            p.scale(sc, sc)
            p.translate(-r.center())
        elif sid == "stk_anim_bell":
            ang = 12.0 * math.sin(t * 12.0)
            p.translate(r.center())
            p.rotate(ang)
            p.translate(-r.center())
        elif sid == "stk_anim_arr":
            dx = r.width() * 0.08 * math.sin(t * 7.0)
            p.translate(dx, 0)

    # Special geometric shapes
    if sid in ("stk_circle_hl", "stk_box_hl"):
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(bg_hex), max(3.0, min(r.width(), r.height()) * 0.08)))
        pad = min(r.width(), r.height()) * 0.14
        rr = r.adjusted(pad, pad, -pad, -pad)
        if sid == "stk_circle_hl":
            p.drawEllipse(rr)
        else:
            p.drawRoundedRect(rr, 8.0, 8.0)
        p.restore()
        return

    if sid in ("stk_anim_click",):
        cx, cy = r.center().x(), r.center().y()
        rad = min(r.width(), r.height()) * (0.18 + 0.25 * ((t * 1.5) % 1.0))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#38BDF8"), 2.5))
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(cx, cy), min(r.width(), r.height()) * 0.12, min(r.width(), r.height()) * 0.12)
        p.restore()
        return

    if sid == "stk_anim_load":
        cx, cy = r.center().x(), r.center().y()
        rad = min(r.width(), r.height()) * 0.30
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#1E293B"), 4.0))
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.setPen(QPen(QColor("#38BDF8"), 4.0, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(cx - rad, cy - rad, rad * 2, rad * 2), int(-t * 360 * 16), 110 * 16)
        p.restore()
        return

    if sid == "stk_anim_spark":
        cx, cy = r.center().x(), r.center().y()
        for k, (ox, oy, sz) in enumerate(((-0.22, -0.15, 0.18), (0.20, 0.10, 0.15), (0.05, -0.22, 0.12))):
            sc = 0.7 + 0.4 * abs(math.sin(t * 5.0 + k * 1.4))
            rad = min(r.width(), r.height()) * sz * sc
            px, py = cx + r.width() * ox, cy + r.height() * oy
            star = QPolygonF([
                QPointF(px, py - rad), QPointF(px + rad * 0.28, py - rad * 0.28),
                QPointF(px + rad, py), QPointF(px + rad * 0.28, py + rad * 0.28),
                QPointF(px, py + rad), QPointF(px - rad * 0.28, py + rad * 0.28),
                QPointF(px - rad, py), QPointF(px - rad * 0.28, py - rad * 0.28),
            ])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FACC15" if k % 2 == 0 else "#5BFF3A"))
            p.drawPolygon(star)
        p.restore()
        return

    if not bg_hex:
        # Pure emoji/reaction icon on transparent background
        f = QFont("Segoe UI Emoji")
        f.setPixelSize(max(12, int(min(r.width(), r.height()) * 0.68)))
        p.setFont(f)
        p.setPen(QColor(fg_hex or "#FFFFFF"))
        p.drawText(r, Qt.AlignCenter, glyph or "🔥")
        p.restore()
        return

    if not label:
        # Icon badge (e.g. Play Button, Pause, Arrow, Checkmark, Cross)
        rad = min(r.width(), r.height()) * 0.36
        cx, cy = r.center().x(), r.center().y()
        p.setPen(QPen(QColor(0, 0, 0, 120), 2.0))
        p.setBrush(QColor(bg_hex))
        if sid == "stk_yt_play":
            rr = QRectF(cx - rad * 1.35, cy - rad * 0.92, rad * 2.7, rad * 1.84)
            p.drawRoundedRect(rr, rad * 0.42, rad * 0.42)
        else:
            p.drawEllipse(QPointF(cx, cy), rad, rad)
        f = QFont("Segoe UI Symbol")
        f.setPixelSize(max(10, int(rad * 1.05)))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(fg_hex))
        p.drawText(r, Qt.AlignCenter, glyph)
        p.restore()
        return

    # Pill / Badge sticker (Subscribe, Social, Content Style, etc.)
    bh = min(r.height() * 0.64, max(22.0, r.height() * 0.56))
    bw = min(r.width() * 0.92, max(bh * 1.8, r.width() * 0.86))
    pr = QRectF(r.center().x() - bw / 2.0, r.center().y() - bh / 2.0, bw, bh)
    grad = QLinearGradient(pr.topLeft(), pr.bottomRight())
    c0 = QColor(bg_hex)
    grad.setColorAt(0.0, c0.lighter(115))
    grad.setColorAt(1.0, c0.darker(115))
    p.setPen(QPen(QColor(255, 255, 255, 70), 1.2))
    p.setBrush(grad)
    p.drawRoundedRect(pr, bh * 0.28, bh * 0.28)

    f_txt = QFont("Montserrat")
    f_txt.setPixelSize(max(9, int(bh * 0.36)))
    f_txt.setBold(True)
    p.setFont(f_txt)
    p.setPen(QColor(fg_hex))
    txt = f"{glyph}  {label}".strip() if glyph else label
    p.drawText(pr.adjusted(6, 0, -6, 0), Qt.AlignCenter, txt)
    p.restore()
