"""Caption tools: Roman Urdu / Roman Hindi, keyword highlight, emoji."""
import re

# ---------------------------------------------------------------- Roman Urdu
# common words first (Urdu script has no short vowels, so letters alone guess badly)
UR_WORDS = {
    "اور": "aur", "ہے": "hai", "ہیں": "hain", "تھا": "tha", "تھی": "thi", "تھے": "thay", "کا": "ka", "کی": "ki",
    "کے": "ke", "کو": "ko", "سے": "se", "میں": "mein", "پر": "par", "پہ": "pe", "نے": "ne", "یہ": "ye", "وہ": "wo",
    "ہم": "hum", "تم": "tum", "آپ": "aap", "میرا": "mera", "میری": "meri", "میرے": "mere", "تیرا": "tera",
    "آپکا": "aapka", "آپ کا": "aap ka", "اس": "is", "اسے": "ise", "ان": "in", "انہوں": "unhon", "جو": "jo",
    "کیا": "kya", "کیوں": "kyun", "کیسے": "kaise", "کب": "kab", "کہاں": "kahan", "کون": "kaun", "کتنا": "kitna",
    "نہیں": "nahi", "ہاں": "haan", "جی": "ji", "بھی": "bhi", "ہی": "hi", "تو": "to", "لیکن": "lekin", "اگر": "agar",
    "پھر": "phir", "اب": "ab", "آج": "aaj", "کل": "kal", "یہاں": "yahan", "وہاں": "wahan", "بہت": "bohat",
    "زیادہ": "zyada", "کم": "kam", "سب": "sab", "کچھ": "kuch", "ایک": "aik", "دو": "do", "تین": "teen",
    "چار": "chaar", "پانچ": "paanch", "کر": "kar", "کرو": "karo", "کریں": "karein", "کرنا": "karna",
    "کرتے": "karte", "کرتا": "karta", "کرتی": "karti", "کیا ہے": "kiya hai", "ہو": "ho", "ہوں": "hoon",
    "ہوا": "hua", "ہوئی": "hui", "ہوتا": "hota", "ہوتی": "hoti", "ہوتے": "hote", "گا": "ga", "گی": "gi", "گے": "ge",
    "رہا": "raha", "رہی": "rahi", "رہے": "rahe", "دیں": "dein", "دیا": "diya", "دی": "di", "دے": "de", "لیں": "lein",
    "لیا": "liya", "لے": "le", "جا": "ja", "جائے": "jaye", "جاتا": "jata", "جاتی": "jati", "آ": "aa", "آیا": "aaya",
    "آئی": "aai", "آئے": "aaye", "دیکھیں": "dekhein", "دیکھو": "dekho", "دیکھا": "dekha", "بتائیں": "batayein",
    "بتاتا": "batata", "بات": "baat", "کام": "kaam", "نام": "naam", "وقت": "waqt", "دن": "din", "رات": "raat",
    "سال": "saal", "لوگ": "log", "لوگوں": "logon", "دوست": "dost", "دوستو": "dosto", "ویڈیو": "video",
    "چینل": "channel", "سبسکرائب": "subscribe", "لائک": "like", "شیئر": "share", "کمنٹ": "comment",
    "ٹول": "tool", "ٹولز": "tools", "ویب": "web", "سائٹ": "site", "ایپ": "app", "فری": "free", "مفت": "muft",
    "پیسے": "paise", "پیسہ": "paisa", "زبردست": "zabardast", "اچھا": "acha", "اچھی": "achi", "اچھے": "ache",
    "بڑا": "bara", "بڑی": "bari", "چھوٹا": "chota", "نیا": "naya", "نئی": "nayi", "نئے": "naye", "پہلے": "pehle",
    "بعد": "baad", "ساتھ": "saath", "لیے": "liye", "لئے": "liye", "والا": "wala", "والی": "wali", "والے": "wale",
    "سکتے": "sakte", "سکتا": "sakta", "سکتی": "sakti", "چاہیے": "chahiye", "اپنا": "apna", "اپنی": "apni",
    "اپنے": "apne", "خود": "khud", "ابھی": "abhi", "جب": "jab", "تب": "tab", "سارے": "saare", "ساری": "saari",
    "طرح": "tarah", "طریقہ": "tareeqa", "مدد": "madad", "شکریہ": "shukriya", "السلام": "assalam", "علیکم": "alaikum",
    "اللہ": "Allah", "پاکستان": "Pakistan", "انڈیا": "India", "یوٹیوب": "YouTube", "گوگل": "Google",
    "اے": "A", "آئی": "AI", "کلاؤڈ": "Claude", "چیٹ": "chat", "جی پی ٹی": "GPT",
}
UR_CHARS = {
    "ا": "a", "آ": "aa", "ب": "b", "پ": "p", "ت": "t", "ٹ": "t", "ث": "s", "ج": "j", "چ": "ch", "ح": "h", "خ": "kh",
    "د": "d", "ڈ": "d", "ذ": "z", "ر": "r", "ڑ": "r", "ز": "z", "ژ": "zh", "س": "s", "ش": "sh", "ص": "s", "ض": "z",
    "ط": "t", "ظ": "z", "ع": "a", "غ": "gh", "ف": "f", "ق": "q", "ک": "k", "گ": "g", "ل": "l", "م": "m", "ن": "n",
    "ں": "n", "و": "o", "ہ": "h", "ھ": "h", "ء": "", "ی": "i", "ے": "e", "ئ": "", "ۓ": "e", "ة": "a", "ك": "k",
    "ي": "i", "ى": "a", "ؤ": "o", "أ": "a", "إ": "i", "َ": "a", "ِ": "i", "ُ": "u", "ّ": "", "ْ": "", "ٰ": "a",
    "۔": ".", "،": ",", "؟": "?", "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4", "۵": "5", "۶": "6", "۷": "7",
    "۸": "8", "۹": "9",
}


def _ur_word(w):
    core = w.strip()
    if core in UR_WORDS:
        return UR_WORDS[core]
    out = []
    for i, ch in enumerate(core):
        r = UR_CHARS.get(ch, ch)
        # و / ی in the middle after a consonant read as vowels, at the start as consonants
        if ch == "و" and i == 0:
            r = "w"
        if ch == "ی" and i == 0:
            r = "y"
        if ch == "ی" and i == len(core) - 1:
            r = "i"
        if ch == "ہ" and i == len(core) - 1 and i > 0:
            r = "a"
        if ch == "ا" and 0 < i:
            r = "a"
        out.append(r)
    s = "".join(out)
    # add a short "a" between two consonant clusters that would be unreadable
    s = re.sub(r"([bcdfghjklmnpqrstvwxz])([bcdfgjklmnpqrstvwxz])([bcdfgjklmnpqrstvwxz])", r"\1a\2\3", s)
    return s


# ---------------------------------------------------------------- Roman Hindi (Devanagari)
HI_CONS = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
           "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
           "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
           "ष": "sh", "स": "s", "ह": "h", "क़": "q", "ख़": "kh", "ग़": "gh", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f"}
HI_VOW = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o",
          "औ": "au", "ऑ": "o"}
HI_SIGN = {"ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
           "ॉ": "o"}
HI_WORDS = {"है": "hai", "हैं": "hain", "में": "mein", "नहीं": "nahi", "और": "aur", "का": "ka", "की": "ki", "के": "ke",
            "को": "ko", "से": "se", "यह": "ye", "वह": "wo", "क्या": "kya", "आप": "aap", "हम": "hum"}


def _hi_word(w):
    if w in HI_WORDS:
        return HI_WORDS[w]
    out = []
    chars = list(w)
    for i, ch in enumerate(chars):
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        if ch in HI_CONS:
            out.append(HI_CONS[ch])
            if nxt not in HI_SIGN and nxt != "्" and nxt not in ("़",) and i + 1 < len(chars):
                out.append("a")  # inherent vowel (dropped at the word end)
        elif ch in HI_VOW:
            out.append(HI_VOW[ch])
        elif ch in HI_SIGN:
            out.append(HI_SIGN[ch])
        elif ch in ("ं", "ँ"):
            out.append("n")
        elif ch == "ः":
            out.append("h")
        elif ch in ("्", "़"):
            pass
        elif ch == "।":
            out.append(".")
        elif "०" <= ch <= "९":
            out.append(str(ord(ch) - ord("०")))
        else:
            out.append(ch)
    return "".join(out)


def roman(text):
    """Urdu or Hindi script -> Roman letters (Latin words stay as they are)."""
    words = text.split()
    out = []
    for w in words:
        if re.search(r"[؀-ۿ]", w):
            out.append(_ur_word(w))
        elif re.search(r"[ऀ-ॿ]", w):
            out.append(_hi_word(w))
        else:
            out.append(w)
    return " ".join(out)


def romanize_caps(caps):
    out = []
    for c in caps:
        ws = [dict(w, t=roman(w["t"])) for w in c.get("words", [])]
        out.append(dict(c, words=[w for w in ws if w["t"].strip()]))
    return out


# ---------------------------------------------------------------- keywords + emoji
EMOJI = {
    "money": "💰", "paisa": "💰", "paise": "💰", "پیسے": "💰", "پیسہ": "💰", "पैसे": "💰", "dollar": "💵", "rupees": "💵",
    "free": "🆓", "فری": "🆓", "مفت": "🆓", "फ्री": "🆓", "ai": "🤖", "robot": "🤖", "fire": "🔥", "zabardast": "🔥",
    "زبردست": "🔥", "amazing": "🤩", "best": "🏆", "win": "🏆", "number": "🔢", "video": "🎬", "ویڈیو": "🎬",
    "वीडियो": "🎬", "youtube": "▶️", "یوٹیوب": "▶️", "subscribe": "🔔", "سبسکرائب": "🔔", "like": "👍", "لائک": "👍",
    "love": "❤️", "پیار": "❤️", "time": "⏰", "وقت": "⏰", "fast": "⚡", "tez": "⚡", "تیز": "⚡", "idea": "💡",
    "secret": "🤫", "warning": "⚠️", "danger": "⚠️", "خطرہ": "⚠️", "phone": "📱", "فون": "📱", "computer": "💻",
    "laptop": "💻", "game": "🎮", "گیم": "🎮", "music": "🎵", "world": "🌍", "دنیا": "🌍", "happy": "😄", "sad": "😢",
    "wow": "😮", "new": "✨", "نیا": "✨", "نئی": "✨", "tool": "🛠️", "ٹول": "🛠️", "link": "🔗", "لنک": "🔗",
    "google": "🔎", "search": "🔎", "chat": "💬", "voice": "🎙️", "آواز": "🎙️", "image": "🖼️", "تصویر": "🖼️",
    "car": "🚗", "house": "🏠", "گھر": "🏠", "food": "🍔", "success": "✅", "yes": "✅", "no": "❌", "نہیں": "❌",
}
EMOJI.update({k: v for k, v in {'cash': '💵', 'rich': '🤑', 'profit': '📈', 'growth': '📈', 'sale': '🏷️', 'price': '🏷️', 'buy': '🛒', 'shop': '🛒', 'gift': '🎁', 'win': '🏆', 'winner': '🏆', 'top': '🔝', 'star': '⭐', 'king': '👑', 'boss': '😎', 'cool': '😎', 'crazy': '🤯', 'shock': '😱', 'scary': '😱', 'funny': '😂', 'laugh': '😂', 'lol': '😂', 'cry': '😭', 'angry': '😡', 'heart': '❤️', 'friend': '🤝', 'family': '👨\u200d👩\u200d👧', 'baby': '👶', 'kids': '🧒', 'school': '🏫', 'study': '📚', 'book': '📚', 'learn': '📚', 'work': '💼', 'job': '💼', 'business': '💼', 'camera': '📸', 'photo': '📸', 'picture': '🖼️', 'watch': '👀', 'look': '👀', 'see': '👀', 'listen': '🎧', 'song': '🎵', 'dance': '💃', 'sleep': '😴', 'eat': '🍽️', 'water': '💧', 'coffee': '☕', 'tea': '☕', 'sun': '☀️', 'rain': '🌧️', 'night': '🌙', 'day': '☀️', 'today': '📅', 'tomorrow': '📅', 'health': '💪', 'gym': '💪', 'strong': '💪', 'power': '⚡', 'energy': '⚡', 'rocket': '🚀', 'launch': '🚀', 'boost': '🚀', 'target': '🎯', 'goal': '🎯', 'plan': '🗺️', 'map': '🗺️', 'travel': '✈️', 'plane': '✈️', 'bike': '🏍️', 'home': '🏠', 'city': '🏙️', 'country': '🌍', 'earth': '🌍', 'doctor': '🩺', 'medicine': '💊', 'police': '🚓', 'law': '⚖️', 'question': '❓', 'answer': '✅', 'tip': '💡', 'tips': '💡', 'trick': '🪄', 'magic': '🪄', 'hack': '🛠️', 'code': '💻', 'app': '📱', 'mobile': '📱', 'internet': '🌐', 'website': '🌐', 'email': '📧', 'message': '💬', 'comment': '💬', 'share': '🔁', 'follow': '➕', 'click': '👆', 'stop': '🛑', 'wait': '⏳', 'start': '▶️', 'finish': '🏁', 'end': '🏁', 'fail': '❌', 'wrong': '❌', 'right': '✅', 'correct': '✅', 'true': '✅', 'false': '❌', 'think': '🤔', 'why': '🤔', 'how': '🤔', 'mind': '🧠', 'brain': '🧠', 'smart': '🧠', 'god': '🙏', 'pray': '🙏', 'thanks': '🙏', 'please': '🙏', 'hello': '👋', 'bye': '👋', 'party': '🎉', 'celebrate': '🎉', 'birthday': '🎂', 'cake': '🎂', 'pizza': '🍕', 'burger': '🍔', 'chicken': '🍗', 'dog': '🐶', 'cat': '🐱', 'football': '⚽', 'cricket': '🏏', 'goal!': '⚽', 'chatgpt': '🤖', 'claude': '🤖', 'gemini': '🤖', 'skills': '🛠️', 'skill': '🛠️', 'animation': '🎞️', '3d': '🧊', 'design': '🎨', 'color': '🎨', 'art': '🎨', 'edit': '✂️', 'editing': '✂️', 'channel': '📺', 'views': '👀', 'paisay': '💰', 'pesa': '💰', 'amir': '🤑', 'dost': '🤝', 'dosto': '👋', 'pyar': '❤️', 'mohabbat': '❤️', 'dil': '❤️', 'khush': '😄', 'khushi': '😄', 'dukh': '😢', 'dar': '😱', 'ghar': '🏠', 'khana': '🍽️', 'pani': '💧', 'chai': '☕', 'raat': '🌙', 'din': '☀️', 'aaj': '📅', 'kal': '📅', 'kaam': '💼', 'naukri': '💼', 'karobar': '💼', 'sawal': '❓', 'jawab': '✅', 'sahi': '✅', 'ghalat': '❌', 'galat': '❌', 'jaldi': '⚡', 'asaan': '👌', 'aasan': '👌', 'mushkil': '😓', 'zaroori': '⚠️', 'important': '⚠️', 'bilkul': '💯', 'sach': '💯', 'dekho': '👀', 'dekhen': '👀', 'suno': '🎧', 'sochain': '🤔', 'socho': '🤔', 'duniya': '🌍', 'mulk': '🌍', 'pakistan': '🇵🇰', 'india': '🇮🇳', 'allah': '🤲', 'shukriya': '🙏', 'bachay': '🧒', 'parhai': '📚', 'kitab': '📚', 'seekho': '📚', 'seekhen': '📚', 'jeet': '🏆', 'haar': '😞', 'taqat': '💪', 'sehat': '💪', 'دوستو': '👋', 'دوست': '🤝', 'دل': '❤️', 'محبت': '❤️', 'خوش': '😄', 'خوشی': '😄', 'کام': '💼', 'سوال': '❓', 'جواب': '✅', 'صحیح': '✅', 'غلط': '❌', 'جلدی': '⚡', 'آسان': '👌', 'مشکل': '😓', 'ضروری': '⚠️', 'بالکل': '💯', 'بلکل': '💯', 'دیکھو': '👀', 'دیکھیں': '👀', 'سوچیں': '🤔', 'پاکستان': '🇵🇰', 'اللہ': '🤲', 'شکریہ': '🙏', 'موبائل': '📱', 'بچے': '🧒', 'کتاب': '📚', 'سیکھیں': '📚', 'جیت': '🏆', 'طاقت': '💪', 'صحت': '💪', 'پانی': '💧', 'کھانا': '🍽️', 'چائے': '☕', 'رات': '🌙', 'آج': '📅', 'اینیمیشن': '🎞️', 'سکلز': '🛠️', 'چینل': '📺', 'کلاڈ': '🤖', 'ٹیکنالوجی': '💻', 'کمپیوٹر': '💻', 'پیسوں': '💰', 'امیر': '🤑', 'दोस्तो': '👋', 'दोस्त': '🤝', 'दिल': '❤️', 'प्यार': '❤️', 'खुश': '😄', 'काम': '💼', 'सवाल': '❓', 'जवाब': '✅', 'सही': '✅', 'गलत': '❌', 'जल्दी': '⚡', 'आसान': '👌', 'मुश्किल': '😓', 'ज़रूरी': '⚠️', 'बिल्कुल': '💯', 'देखो': '👀', 'भारत': '🇮🇳', 'धन्यवाद': '🙏', 'मोबाइल': '📱', 'बच्चे': '🧒', 'किताब': '📚', 'जीत': '🏆', 'ताकत': '💪', 'पानी': '💧', 'खाना': '🍽️', 'चाय': '☕', 'रात': '🌙', 'आज': '📅', 'दुनिया': '🌍', 'घर': '🏠', 'गेम': '🎮', 'टाइम': '⏰', 'आइडिया': '💡', 'नया': '✨'}.items() if k not in EMOJI})

KEYWORDS = {"free", "best", "new", "secret", "ai", "money", "million", "billion", "never", "always", "only", "first",
            "biggest", "fastest", "important", "warning", "mistake", "fact", "zabardast", "muft",
            "فری", "مفت", "زبردست", "سب", "اہم", "پہلا", "صرف", "کبھی", "نیا", "خطرہ", "राज़", "फ्री", "सबसे", "नया"}


def _key(t):
    return re.sub(r"[\s.,!?،۔…'\"]+", "", t.lower())


def is_keyword(t):
    k = _key(t)
    return k in KEYWORDS or k in EMOJI or bool(re.search(r"\d", k)) or ("$" in t) or ("%" in t)


def mark_keywords(caps, on=True):
    out = []
    for c in caps:
        ws = []
        for w in c.get("words", []):
            w = dict(w)
            if w.get("emoji_auto"):
                if not on:
                    continue
            if on and is_keyword(w["t"]):
                w["kw"] = True
            else:
                w.pop("kw", None)
            ws.append(w)
        out.append(dict(c, words=ws))
    return out


def add_emoji(caps, on=True):
    """One emoji after a word that has one (at most one per caption)."""
    out = []
    for c in caps:
        ws = [w for w in c.get("words", []) if not w.get("emoji_auto")]
        if on:
            for i, w in enumerate(ws):
                e = EMOJI.get(_key(w["t"]))
                if e:
                    ws.insert(i + 1, {"t": e, "s": w["s"], "e": w["e"], "emoji_auto": True})
                    break
        out.append(dict(c, words=ws))
    return out


def is_emoji(t):
    return any(ord(ch) >= 0x1F000 or 0x2600 <= ord(ch) <= 0x27BF or ord(ch) in (0x2B50, 0x203C) for ch in t)
