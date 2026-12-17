"""Complete Unicode 15.0 Emoji Catalog, Grapheme Splitter, Color Renderer & Contextual AI Suggester."""
from __future__ import annotations

import os
import re
import unicodedata
from collections import OrderedDict

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter

EMOJI_CATEGORIES = [
    ("smileys", "Smileys & Emotion"),
    ("people", "People & Body"),
    ("animals", "Animals & Nature"),
    ("food", "Food & Drink"),
    ("travel", "Travel & Places"),
    ("activities", "Activities"),
    ("objects", "Objects"),
    ("symbols", "Symbols"),
    ("flags", "Flags"),
]

SKIN_TONES = [
    ("", "Default"),
    ("\U0001F3FB", "Light"),
    ("\U0001F3FC", "Medium-Light"),
    ("\U0001F3FD", "Medium"),
    ("\U0001F3FE", "Medium-Dark"),
    ("\U0001F3FF", "Dark"),
]

_SKIN_BASES = set(range(0x1F442, 0x1F488)) | set(range(0x1F574, 0x1F597)) | set(range(0x1F645, 0x1F650)) | {
    0x261D, 0x26F9, 0x270A, 0x270B, 0x270C, 0x270D, 0x1F385, 0x1F3C2, 0x1F3C3, 0x1F3C4, 0x1F3C7, 0x1F3CA,
    0x1F3CB, 0x1F3CC, 0x1F6A3, 0x1F6B4, 0x1F6B5, 0x1F6B6, 0x1F6C0, 0x1F918, 0x1F919, 0x1F91A, 0x1F91B,
    0x1F91C, 0x1F91E, 0x1F91F, 0x1F926, 0x1F930, 0x1F931, 0x1F932, 0x1F933, 0x1F934, 0x1F935, 0x1F936,
    0x1F937, 0x1F938, 0x1F939, 0x1F93D, 0x1F93E, 0x1F9B5, 0x1F9B6, 0x1F9B8, 0x1F9B9, 0x1F9BB, 0x1F9CD,
    0x1F9CE, 0x1F9CF, 0x1F9D1, 0x1F9D2, 0x1F9D3, 0x1F9D4, 0x1F9D5, 0x1F9D6, 0x1F9D7, 0x1F9D8, 0x1F9D9,
    0x1F9DA, 0x1F9DB, 0x1F9DC, 0x1F9DD, 0x1FAC3, 0x1FAC4, 0x1FAC5, 0x1FAF0, 0x1FAF1, 0x1FAF2, 0x1FAF3,
    0x1FAF4, 0x1FAF5, 0x1FAF6, 0x1FAF7, 0x1FAF8,
}

# ISO 3166-1 alpha-2 country/region codes for full Flags category
_FLAG_CODES = [
    ("US", "United States"), ("GB", "United Kingdom"), ("PK", "Pakistan"), ("IN", "India"),
    ("AE", "UAE"), ("SA", "Saudi Arabia"), ("CA", "Canada"), ("AU", "Australia"),
    ("DE", "Germany"), ("FR", "France"), ("IT", "Italy"), ("ES", "Spain"),
    ("BR", "Brazil"), ("JP", "Japan"), ("KR", "South Korea"), ("CN", "China"),
    ("TR", "Turkey"), ("ID", "Indonesia"), ("MY", "Malaysia"), ("BD", "Bangladesh"),
    ("EG", "Egypt"), ("NG", "Nigeria"), ("ZA", "South Africa"), ("MX", "Mexico"),
    ("AR", "Argentina"), ("RU", "Russia"), ("UA", "Ukraine"), ("PL", "Poland"),
    ("NL", "Netherlands"), ("SE", "Sweden"), ("NO", "Norway"), ("CH", "Switzerland"),
    ("SG", "Singapore"), ("TH", "Thailand"), ("VN", "Vietnam"), ("PH", "Philippines"),
    ("NZ", "New Zealand"), ("IE", "Ireland"), ("PT", "Portugal"), ("GR", "Greece"),
    ("QA", "Qatar"), ("KW", "Kuwait"), ("OM", "Oman"), ("BH", "Bahrain"),
    ("AF", "Afghanistan"), ("IR", "Iran"), ("IQ", "Iraq"), ("JO", "Jordan"),
    ("LB", "Lebanon"), ("MA", "Morocco"), ("DZ", "Algeria"), ("TN", "Tunisia"),
    ("KE", "Kenya"), ("GH", "Ghana"), ("CO", "Colombia"), ("CL", "Chile"),
    ("PE", "Peru"), ("VE", "Venezuela"), ("BE", "Belgium"), ("AT", "Austria"),
    ("DK", "Denmark"), ("FI", "Finland"), ("CZ", "Czechia"), ("RO", "Romania"),
    ("HU", "Hungary"), ("IL", "Israel"), ("PS", "Palestine"), ("LK", "Sri Lanka"),
    ("NP", "Nepal"), ("MM", "Myanmar"), ("KH", "Cambodia"), ("TW", "Taiwan"),
    ("HK", "Hong Kong"), ("IS", "Iceland"), ("LU", "Luxembourg"), ("HR", "Croatia"),
    ("RS", "Serbia"), ("BG", "Bulgaria"), ("SK", "Slovakia"), ("SI", "Slovenia"),
    ("EE", "Estonia"), ("LV", "Latvia"), ("LT", "Lithuania"), ("KZ", "Kazakhstan"),
    ("UZ", "Uzbekistan"), ("AZ", "Azerbaijan"), ("GE", "Georgia"), ("AM", "Armenia"),
]

_ZWJ_SEQUENCES = [
    ("\U0001F468\u200D\U0001F469\u200D\U0001F467\u200D\U0001F466", "family man woman girl boy", "people"),
    ("\U0001F468\u200D\U0001F469\u200D\U0001F467", "family man woman girl", "people"),
    ("\U0001F468\u200D\U0001F4BB", "man technologist developer coder", "people"),
    ("\U0001F469\u200D\U0001F4BB", "woman technologist developer coder", "people"),
    ("\U0001F9D1\u200D\U0001F4BB", "technologist developer laptop", "people"),
    ("\U0001F468\u200D\U0001F3A8", "man artist", "people"),
    ("\U0001F469\u200D\U0001F3A8", "woman artist", "people"),
    ("\U0001F9D1\u200D\U0001F680", "astronaut space rocket", "people"),
    ("\U0001F468\u200D\u2695\uFE0F", "man health worker doctor", "people"),
    ("\U0001F469\u200D\u2695\uFE0F", "woman health worker doctor", "people"),
    ("\U0001F468\u200D\U0001F373", "man cook chef", "people"),
    ("\U0001F469\u200D\U0001F373", "woman cook chef", "people"),
    ("\U0001F468\u200D\U0001F3EB", "man teacher", "people"),
    ("\U0001F469\u200D\U0001F3EB", "woman teacher", "people"),
    ("\U0001F468\u200D\U0001F3A4", "man singer", "people"),
    ("\U0001F469\u200D\U0001F3A4", "woman singer", "people"),
    ("\u2764\uFE0F\u200D\U0001F525", "heart on fire passion love", "smileys"),
    ("\U0001F62E\u200D\U0001F4A8", "face exhaling sigh", "smileys"),
    ("\U0001F635\u200D\U0001F4AB", "face with spiral eyes dizzy", "smileys"),
    ("\U0001F43B\u200D\u2744\uFE0F", "polar bear", "animals"),
    ("\U0001F426\u200D\u2B1B", "black bird", "animals"),
    ("\U0001F3F3\uFE0F\u200D\U0001F308", "rainbow flag pride", "flags"),
    ("\U0001F3F4\u200D\u2620\uFE0F", "pirate flag", "flags"),
]

_EMOJI_CATALOG: list[tuple[str, str, str, bool]] | None = None


def _categorize_cp(cp: int, name: str) -> str:
    n = name.lower()
    if 0x1F600 <= cp <= 0x1F64F or (0x1F910 <= cp <= 0x1F92F) or (0x1F970 <= cp <= 0x1F979) or "heart" in n or "kiss" in n:
        return "smileys"
    if cp in _SKIN_BASES or any(w in n for w in ("person", "man ", "woman ", "boy", "girl", "baby", "hand", "finger", "thumb", "clap", "wave", "muscle", "ear", "nose", "eye", "brain", "foot")):
        return "people"
    if (0x1F400 <= cp <= 0x1F43F) or (0x1F980 <= cp <= 0x1F9AE) or (0x1F330 <= cp <= 0x1F343) or any(w in n for w in ("dog", "cat", "bird", "fish", "tree", "flower", "sun", "moon", "star", "cloud", "rain", "fire", "water", "earth")):
        return "animals"
    if (0x1F344 <= cp <= 0x1F37F) or (0x1F950 <= cp <= 0x1F96F) or (0x1FAD0 <= cp <= 0x1FADF):
        return "food"
    if (0x1F680 <= cp <= 0x1F6FF) or (0x1F3D4 <= cp <= 0x1F3DF) or any(w in n for w in ("car", "bus", "train", "plane", "rocket", "ship", "house", "building", "map", "compass")):
        return "travel"
    if (0x1F380 <= cp <= 0x1F3CF) or (0x26BD <= cp <= 0x26BE) or (0x1F940 <= cp <= 0x1F94F) or any(w in n for w in ("trophy", "medal", "ball", "game", "music", "party", "dice")):
        return "activities"
    if (0x1F4A0 <= cp <= 0x1F4FF) or (0x1F500 <= cp <= 0x1F53D) or (0x1F5A4 <= cp <= 0x1F5FF) or (0x1FA70 <= cp <= 0x1FAAC) or any(w in n for w in ("phone", "computer", "camera", "money", "book", "lock", "key", "bell", "clock", "watch", "lamp", "mic")):
        return "objects"
    if 0x1F3C1 <= cp <= 0x1F3F4 or "flag" in n:
        return "flags"
    return "symbols"


def get_all_emojis() -> list[tuple[str, str, str, bool]]:
    """Enumerate full Unicode 15.0 emoji catalog: (char, keywords, category, supports_skin_tone)."""
    global _EMOJI_CATALOG
    if _EMOJI_CATALOG is not None:
        return _EMOJI_CATALOG

    out: list[tuple[str, str, str, bool]] = []
    seen: set[str] = set()

    ranges = [
        (0x231A, 0x23FF),
        (0x2600, 0x27BF),
        (0x2B00, 0x2B59),
        (0x1F004, 0x1F0CF),
        (0x1F170, 0x1F19A),
        (0x1F300, 0x1F64F),
        (0x1F680, 0x1F6FF),
        (0x1F7E0, 0x1F7EB),
        (0x1F90C, 0x1F9FF),
        (0x1FA70, 0x1FAFF),
    ]
    for a, b in ranges:
        for cp in range(a, b + 1):
            if 0x1F3FB <= cp <= 0x1F3FF:
                continue  # skin tone modifiers applied separately
            ch = chr(cp)
            nm = unicodedata.name(ch, "")
            if not nm or unicodedata.category(ch) in ("Cn", "Cc", "Cs"):
                continue
            # Filter out non-emoji dingbats/technical symbols that render monochrome
            if cp < 0x1F000 and unicodedata.category(ch) not in ("So", "Sk"):
                continue
            # Prefer VS16 for BMP symbols so they render in color
            disp = ch + ("\uFE0F" if cp < 0x1F000 else "")
            if disp in seen:
                continue
            seen.add(disp)
            cat = _categorize_cp(cp, nm)
            out.append((disp, nm.lower().replace("-", " "), cat, cp in _SKIN_BASES))

    for ch, kw, cat in _ZWJ_SEQUENCES:
        if ch not in seen:
            seen.add(ch)
            out.append((ch, kw, cat, False))

    for kc, knm in [("0", "zero"), ("1", "one"), ("2", "two"), ("3", "three"), ("4", "four"),
                    ("5", "five"), ("6", "six"), ("7", "seven"), ("8", "eight"), ("9", "nine"),
                    ("#", "hash"), ("*", "star asterisk")]:
        ch = kc + "\uFE0F\u20E3"
        out.append((ch, f"keycap {knm} number", "symbols", False))

    for code, cname in _FLAG_CODES:
        flag = chr(0x1F1E6 + ord(code[0]) - 65) + chr(0x1F1E6 + ord(code[1]) - 65)
        out.append((flag, f"flag {cname.lower()} {code.lower()}", "flags", False))

    _EMOJI_CATALOG = out
    return _EMOJI_CATALOG


def apply_skin_tone(emoji_char: str, tone: str) -> str:
    if not tone or not emoji_char:
        return emoji_char
    base_cp = ord(emoji_char[0])
    if base_cp in _SKIN_BASES and "\u200D" not in emoji_char:
        return emoji_char[0] + tone
    return emoji_char


def search_emojis(query: str = "", category: str = "all", skin_tone: str = "") -> list[tuple[str, str, str]]:
    q = (query or "").strip().lower()
    out = []
    for ch, kw, cat, has_skin in get_all_emojis():
        if category not in ("all", "") and cat != category:
            continue
        if q and q not in kw and q not in ch:
            continue
        disp = apply_skin_tone(ch, skin_tone) if has_skin and skin_tone else ch
        out.append((disp, kw, cat))
    return out


# ------------------------------------------------------------------ Grapheme cluster splitter & color emoji check

def is_emoji_grapheme(g: str) -> bool:
    if not g:
        return False
    for ch in g:
        cp = ord(ch)
        if cp >= 0x1F000 or (0x2600 <= cp <= 0x27BF) or cp in (0x2B50, 0x203C, 0x2049, 0x20E3, 0x231A, 0x231B, 0x23F0, 0x23F3, 0x2934, 0x2935):
            return True
    return False


def split_graphemes(text: str) -> list[str]:
    """Split text into Unicode grapheme clusters preserving ZWJ, skin-tones, flags, VS16 & keycaps."""
    if not text:
        return []
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        cp = ord(ch)
        # Regional indicator flag pair
        if 0x1F1E6 <= cp <= 0x1F1FF and i + 1 < n and 0x1F1E6 <= ord(text[i + 1]) <= 0x1F1FF:
            out.append(text[i:i + 2])
            i += 2
            continue
        cluster = ch
        i += 1
        while i < n:
            nxt = text[i]
            ncp = ord(nxt)
            if ncp in (0xFE0E, 0xFE0F, 0x20E3) or (0x1F3FB <= ncp <= 0x1F3FF) or unicodedata.combining(nxt):
                cluster += nxt
                i += 1
            elif ncp == 0x200D and i + 1 < n:
                cluster += nxt + text[i + 1]
                i += 2
            else:
                break
        out.append(cluster)
    return out


# ------------------------------------------------------------------ Color Emoji -> QImage cache

_EMOJI_IMG_CACHE: OrderedDict[tuple[str, int], QImage] = OrderedDict()
_MAX_IMG_CACHE = 512


def clear_emoji_cache():
    _EMOJI_IMG_CACHE.clear()


def render_emoji_image(emoji_char: str, px_size: int) -> QImage:
    """Render a Unicode emoji grapheme cluster to a transparent color QImage (cached)."""
    sz = max(16, int(round(px_size / 4.0) * 4))
    key = (emoji_char, sz)
    if key in _EMOJI_IMG_CACHE:
        _EMOJI_IMG_CACHE.move_to_end(key)
        return _EMOJI_IMG_CACHE[key]

    pad = max(4, sz // 5)
    dim = sz + pad * 2
    im = QImage(dim, dim, QImage.Format_ARGB32_Premultiplied)
    im.fill(Qt.transparent)
    p = QPainter(im)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    f = QFont()
    f.setFamilies(["Segoe UI Emoji", "Noto Color Emoji", "Apple Color Emoji", "Segoe UI Symbol"])
    f.setPixelSize(max(12, int(round(sz * 0.86))))
    p.setFont(f)
    p.setPen(QColor("#FFFFFF"))
    p.drawText(QRectF(0, 0, dim, dim), Qt.AlignCenter, emoji_char)
    p.end()

    _EMOJI_IMG_CACHE[key] = im
    while len(_EMOJI_IMG_CACHE) > _MAX_IMG_CACHE:
        _EMOJI_IMG_CACHE.popitem(last=False)
    return im


# ------------------------------------------------------------------ Contextual AI Emoji Suggester

_CONTEXT_RULES = [
    (r"\b(subscribe|subscribers|channel)\b", "🔔"),
    (r"\b(amazing|awesome|incredible|mind.?blowing|epic)\b", "🤩"),
    (r"\b(crazy|wild|unreal|mindblown)\b", "🤯"),
    (r"\b(insane|fire|lit|hot|burn|trending|viral)\b", "🔥"),
    (r"\b(oh my god|omg|unbelievable|shocking|shocked|whoa)\b", "😱"),
    (r"\b(we did it|did it|win|won|victory|finally did it|champion|success|achieved|goal)\b", "🏆"),
    (r"\b(funny|hilarious|laugh|lol|haha|comedy|joke)\b", "😂"),
    (r"\b(money|cash|rich|dollar|profit|income|revenue|million|earn|paid)\b", "💰"),
    (r"\b(tech|technology|ai|artificial intelligence|robot|software|code|coding|app)\b", "🤖"),
    (r"\b(love|heart|favorite|favourite|adore|lovely)\b", "❤️"),
    (r"\b(like|thumbs up|agree|approved|great job)\b", "👍"),
    (r"\b(dislike|bad|terrible|worst|hate|awful)\b", "👎"),
    (r"\b(warning|danger|careful|alert|stop|mistake|error|problem)\b", "⚠️"),
    (r"\b(fast|quick|speed|rocket|launch|boost|growth|skyrocket)\b", "🚀"),
    (r"\b(idea|tip|smart|think|brain|genius|learn|secret)\b", "💡"),
    (r"\b(music|song|beat|audio|sound|podcast|sing|listen)\b", "🎧"),
    (r"\b(video|camera|film|movie|watch|youtube|record|edit)\b", "🎬"),
    (r"\b(game|gaming|play|gamer|stream|level)\b", "🎮"),
    (r"\b(time|clock|wait|minutes|hours|fast|deadline)\b", "⏱️"),
    (r"\b(world|global|earth|travel|country|everywhere)\b", "🌍"),
    (r"\b(celebrate|party|congrats|birthday|congratulations)\b", "🎉"),
    (r"\b(star|best|top|perfect|100|premium)\b", "⭐"),
    (r"\b(question|why|how|what|confused|curious)\b", "🤔"),
    (r"\b(check|done|verified|correct|yes|fixed)\b", "✅"),
    (r"\b(sad|cry|crying|sorry|unfortunately|lost)\b", "😢"),
    (r"\b(views|algorithm|monetize|monetized|viral|reach|audience|click)\b", "📈"),
    (r"\b(welcome|hello|hey|hi everyone|greetings)\b", "👋"),
    (r"\b(free|gift|bonus|giveaway|reward)\b", "🎁"),
    (r"\b(new|update|upgrade|feature|fresh|brand new)\b", "✨"),
    (r"\b(important|remember|must|crucial|key|focus|attention)\b", "📌"),
    (r"\b(easy|simple|step|guide|tutorial|how to|trick|hack)\b", "🎯"),
    (r"\b(work|business|company|startup|brand|career|office)\b", "💼"),
    (r"\b(phone|mobile|iphone|android|laptop|computer|screen)\b", "📱"),
    (r"\b(food|eat|coffee|cook|recipe|hungry|tasty)\b", "🍔"),
    (r"\b(car|drive|driving|road|race|speeding)\b", "🚗"),
    (r"\b(book|read|study|school|college|learn|learning)\b", "📚"),
    (r"\b(home|house|room|studio|desk|setup)\b", "🏠"),
    (r"\b(health|gym|workout|fitness|strong|power|energy)\b", "💪"),
    (r"\b(magic|wow|boom|explode|mind|shock)\b", "💥"),
    (r"\b(truth|fact|real|honest|actually|seriously)\b", "💯"),
    (r"\b(watch|look|see|eyes|check out|notice)\b", "👀"),
    (r"\b(build|create|make|design|craft|tool)\b", "🛠️"),
    (r"\b(thank|thanks|grateful|appreciate)\b", "🙏"),
    (r"\b(night|sleep|dream|moon|dark)\b", "🌙"),
    (r"\b(sun|morning|day|bright|light)\b", "☀️"),
]


def suggest_emojis_for_caption(text: str, frequency: str = "Balanced", max_emojis: int = 1,
                               prev_emojis: set[str] | None = None) -> list[str]:
    """Context-aware emoji suggestion from full Unicode set without replacing spoken words."""
    if max_emojis <= 0 or not (text or "").strip():
        return []
    low = text.lower()
    hits: list[str] = []
    prev = prev_emojis or set()
    for pat, emo in _CONTEXT_RULES:
        if re.search(pat, low):
            if emo not in hits and emo not in prev:
                hits.append(emo)
            if len(hits) >= max_emojis:
                break
    if not hits and frequency == "Expressive":
        for pat, emo in _CONTEXT_RULES:
            if re.search(pat, low) and emo not in hits:
                hits.append(emo)
                if len(hits) >= max_emojis:
                    break
    return hits[:max_emojis]


def apply_ai_emojis(caps: list[dict], enabled: bool = True, frequency: str = "Balanced",
                    max_emojis: int = 1, respect_manual: bool = True) -> list[dict]:
    """Attach contextual emojis to caption dicts without modifying spoken words or manual edits."""
    if not caps:
        return caps
    step = {"Minimal": 3, "Balanced": 1, "Expressive": 1, "Custom": 1}.get(frequency, 1)
    prev: set[str] = set()
    for idx, c in enumerate(caps):
        if respect_manual and c.get("manual_emojis"):
            continue
        if not enabled or max_emojis <= 0 or (idx % step != 0):
            c["emojis"] = []
            continue
        txt = " ".join(w.get("t", "") for w in c.get("words", []))
        chosen = suggest_emojis_for_caption(txt, frequency=frequency, max_emojis=max_emojis, prev_emojis=prev)
        c["emojis"] = [{"char": ch, "size": 1.0, "rot": 0.0, "opacity": 1.0} for ch in chosen]
        prev = set(chosen)
    return caps
