"""What a caption is about, in the caption's own language: keywords for B-roll / documentary image search.

Captions come in English, Roman Urdu / Hindi, Urdu script or Hindi script. Search sites understand English best,
so common Urdu / Hindi nouns are turned into their English word ("pani" / "پانی" / "पानी" -> "water"); other
content words stay as they are, in their own script. Glue words ("hum", "aap", "dosto", "ہم", "आप") never become a
search: sent to a web image search they only bring back random pictures from Pakistani / Indian pages.

`relevance()` checks that a search result's title / tags / page mention the topic, so an unrelated result is
skipped instead of placed on the timeline."""
import re

EN_STOP = {
    "the", "and", "for", "that", "this", "with", "from", "have", "are", "was", "were", "will", "would",
    "could", "should", "about", "there", "their", "they", "them", "then", "than", "when", "what", "which",
    "where", "while", "into", "onto", "your", "you", "our", "out", "just", "like", "very", "much", "more",
    "also", "been", "being", "had", "has", "did", "does", "not", "can", "all", "any", "some", "such", "only",
    "over", "under", "after", "before", "because", "here", "make", "made", "know", "really", "actually",
    "today", "every", "these", "those", "going", "need", "want", "good", "great", "many", "most",
    "who", "whom", "whose", "why", "how", "its", "it's", "his", "her", "hers", "him", "she", "he", "we", "us",
    "me", "my", "mine", "yours", "ours", "theirs", "one", "two", "first", "next", "last", "other", "another",
    "each", "few", "lot", "lots", "thing", "things", "something", "anything", "nothing", "everything", "way",
    "ways", "time", "times", "year", "years", "day", "days", "people", "person", "said", "says", "say", "tell",
    "told", "get", "got", "gets", "getting", "go", "goes", "went", "gone", "come", "came", "comes", "take",
    "took", "taken", "give", "gave", "given", "see", "saw", "seen", "look", "looks", "looking", "think",
    "thought", "even", "still", "yet", "now", "ever", "never", "always", "again", "back", "well", "right",
    "okay", "yeah", "yes", "hey", "hello", "guys", "friends", "welcome", "video", "channel", "subscribe",
    "watch", "let", "lets", "let's", "gonna", "wanna", "kind", "sort", "maybe", "probably", "same", "own",
    "both", "either", "neither", "whether", "though", "although", "until", "since", "upon", "within",
    "without", "through", "during", "around", "between", "against", "among", "towards", "toward", "across",
    "behind", "below", "above", "near", "off", "down", "away", "able", "use", "used", "using", "called",
    "become", "became", "started", "start", "end", "part", "fact", "case", "point", "question", "answer",
    "important", "big", "small", "new", "old", "long", "high", "low", "best", "better", "bad", "worse",
    "worst", "sure", "true", "real", "really", "pretty", "quite", "enough", "almost", "already", "soon",
}

# Roman Urdu / Roman Hindi words that carry no picture (pronouns, verbs, glue, greetings, fillers)
ROMAN_STOP = {
    "hai", "hain", "hay", "hey", "tha", "thay", "thi", "thin", "the", "aur", "or", "par", "pe", "per", "mein",
    "main", "mai", "mien", "men", "ko", "ka", "ke", "ki", "kay", "se", "say", "sy", "ne", "nay", "ny", "bhi",
    "bi", "to", "toh", "tou", "ye", "yeh", "yah", "yahi", "wo", "woh", "vo", "voh", "wohi", "jo", "jab", "tab",
    "ab", "abhi", "kar", "kr", "karo", "kro", "karna", "karne", "karni", "karte", "karti", "karta", "karen",
    "karein", "karain", "kiya", "kia", "kiye", "kie", "kya", "kia", "kyun", "kyon", "kyu", "kaisa", "kaise",
    "kaisi", "kese", "kaun", "kon", "kab", "kahan", "kidhar", "lekin", "magar", "phir", "fir", "iss", "uss",
    "is", "us", "isi", "usi", "inn", "unn", "in", "un", "ek", "aik", "koi", "kuch", "kuchh", "sab", "sabhi",
    "bahut", "bohat", "bohot", "buhat", "boht", "bht", "hoon", "hun", "hu", "ho", "hota", "hoti", "hote",
    "hoga", "hogi", "honge", "hogaya", "raha", "rahi", "rahe", "rha", "rhi", "rhe", "gaya", "gayi", "gaye",
    "gya", "gyi", "liye", "liay", "lie", "liya", "liyaa", "diya", "diye", "di", "de", "do", "dena", "dete",
    "deta", "deti", "lena", "lete", "leta", "leti", "le", "lo", "hum", "ham", "hamara", "hamari", "hamare",
    "humara", "humari", "humare", "hamein", "humein", "hume", "hamen", "aap", "ap", "aapka", "aapki", "aapke",
    "apka", "apki", "apke", "aapko", "apko", "tum", "tumhara", "tumhari", "tumhare", "tu", "tera", "teri",
    "tere", "mera", "meri", "mere", "mujhe", "mujhay", "mjhe", "mai", "maine", "mainay", "unka", "unki",
    "unke", "unhe", "unhon", "unho", "inka", "inki", "inke", "inhe", "iska", "iski", "iske", "uska", "uski",
    "uske", "isko", "usko", "apna", "apni", "apne", "apnay", "khud", "dosto", "doston", "dost", "dosti",
    "bhaiyo", "bhaiyon", "bhai", "behno", "behnon", "assalam", "assalamualaikum", "salam", "alaikum",
    "walaikum", "shukriya", "meherbani", "please", "plz", "aaj", "aj", "kal", "parson", "yahan", "yahaan",
    "wahan", "wahaan", "idhar", "udhar", "upar", "neeche", "andar", "bahar", "saath", "sath", "pehle",
    "pehlay", "baad", "phle", "nahi", "nahin", "nai", "na", "mat", "haan", "han", "ji", "jee", "bas", "sirf",
    "zara", "jaise", "jese", "jaisa", "jesa", "waisa", "itna", "itni", "itne", "utna", "kitna", "kitni",
    "kitne", "jitna", "jitni", "wala", "wali", "wale", "walay", "waly", "cheez", "cheezen", "cheezein",
    "baat", "baaten", "baatein", "baton", "tarah", "tareeqa", "tarika", "tariqa", "matlab", "yaani",
    "yani", "shayad", "zaroor", "zarur", "bilkul", "sach", "asal", "asli", "waqai", "wakai", "achha", "acha",
    "accha", "theek", "thik", "sahi", "galat", "ghalat", "bara", "bada", "bari", "badi", "bare", "bade",
    "chota", "choti", "chote", "naya", "nayi", "naye", "purana", "purani", "purane", "zyada", "ziada",
    "kam", "thora", "thoda", "thori", "thodi", "pura", "poora", "puri", "poori", "saara", "sara", "saari",
    "sari", "har", "hr", "dono", "teeno", "pata", "maloom", "samajh", "samjho", "samjhe", "dekho", "dekhen",
    "dekhain", "dekhte", "dekha", "dekhiye", "suno", "suniye", "batao", "bataen", "batain", "batayenge",
    "bataenge", "bataunga", "bataya", "batata", "batati", "bolo", "bola", "boli", "kaha", "kehna", "kehte",
    "kehta", "kehti", "socho", "sochain", "sochen", "sochiye", "chalo", "chalein", "chalen", "chaliye",
    "jao", "jaana", "jana", "jaate", "jate", "jata", "jati", "aao", "aana", "ana", "aate", "ate", "aata",
    "ata", "aati", "ati", "aaya", "aya", "aayi", "ayi", "aaye", "aye", "mil", "mila", "mili", "mile",
    "milta", "milti", "milte", "lagta", "lagti", "lagte", "laga", "lagi", "lage", "sakta", "sakti", "sakte",
    "baare", "bare", "baray", "barey", "mutalliq", "hua", "hui", "hue", "huye", "huwa", "hoa",
    "ooncha", "oonchi", "oonche", "gehra", "gehri", "gehre", "jaye", "jaaye", "jae", "jayen", "jaen", "jaata", "jaati", "uncha", "unchi", "unche", "sake", "saka", "chahiye", "chahte", "chahta", "chahti", "pasand", "shuru", "khatam",
    "video", "videos", "channel", "subscribe", "like", "share", "comment", "comments", "bell", "icon",
    "kyunki", "kyonki", "chunke", "isliye", "islye", "agar", "agr", "warna", "taake", "taki", "jaise",
    "balki", "ya", "yaa", "aisa", "aise", "aisi", "esa", "ese", "esi", "waise", "wese", "kabhi", "kbhi",
    "hamesha", "humesha", "fauran", "turant", "jaldi", "der", "waqt", "time", "din", "saal",
    "mahina", "hafta", "log", "logon", "logo", "insaan", "aadmi", "admi", "banda", "bande",
}

# Urdu script / Hindi script / Arabic glue words
UR_STOP = set("""
ہے ہیں تھا تھے تھی تھیں اور پر میں کو کا کے کی سے نے بھی تو یہ وہ جو جب تب اب ابھی کر کرنا کرتے کرتی کرتا کریں
کیا کیوں کیسے کیسا کون کب کہاں لیکن مگر پھر اس اُس ان اُن ایک کوئی کچھ سب بہت ہوں ہو ہوتا ہوتی ہوتے ہوگا ہوگی
رہا رہی رہے گیا گئی گئے لیے لئے دیا دی دے دو لے لو ہم ہمارا ہماری ہمارے ہمیں آپ آپکا آپ_کا آپکی آپکے آپ_کو تم
تمہارا تمہاری میرا میری میرے مجھے میں نے ان_کا اپنا اپنی اپنے خود دوستو دوستوں دوست بھائیو السلام علیکم
شکریہ آج کل یہاں وہاں ساتھ پہلے بعد نہیں نہ ہاں جی بس صرف جیسے جیسا والا والی والے چیز چیزیں بات باتیں
طرح مطلب یعنی شاید ضرور بالکل بلکل سچ اچھا ٹھیک صحیح غلط بڑا بڑی بڑے چھوٹا چھوٹی نیا نئی نئے پرانا زیادہ
کم تھوڑا پورا سارا ہر دونوں پتہ دیکھو دیکھیں سنو بتاتے بتائیں گے گی گا سکتا سکتی سکتے چاہیے شروع ختم کیونکہ
چلیں چلو چلیے آئیے بتاؤں بتاتا بتاتی بارے متعلق ہوا ہوئی ہوئے اونچا اونچی اونچے اگر یا ایسا ایسے ویسا کبھی ہمیشہ وقت لوگ لوگوں ویڈیو چینل سبسکرائب لائک شیئر کمنٹ
है हैं था थे थी और पर में को का के की से ने भी तो यह ये वह वो जो जब तब अब अभी कर करना करते करती करता
करें क्या क्यों कैसे कैसा कौन कब कहाँ कहां लेकिन मगर फिर इस उस इन उन एक कोई कुछ सब बहुत हूँ हूं हो होता
होती होते होगा होगी रहा रही रहे गया गई गए लिए दिया दी दे दो ले लो हम हमारा हमारी हमारे हमें आप आपका आपकी
आपके तुम तुम्हारा मेरा मेरी मेरे मुझे अपना अपनी अपने खुद दोस्तो दोस्तों दोस्त भाइयो नमस्ते नमस्कार धन्यवाद आज
कल यहाँ यहां वहाँ वहां साथ पहले बाद नहीं ना हाँ हां जी बस सिर्फ जैसे जैसा वाला वाली वाले चीज़ चीज बात बातें
तरह मतलब यानी शायद ज़रूर जरूर बिल्कुल सच अच्छा ठीक सही गलत बड़ा बड़ी बड़े छोटा छोटी नया नई नए पुराना ज़्यादा
ज्यादा कम थोड़ा पूरा सारा हर दोनों पता देखो देखें सुनो बताते बताएं गे गी गा सकता सकती सकते चाहिए शुरू खत्म
चलिए चलो चलें आइए बताता बताती बताऊँगा बताऊंगा बारे हुआ हुई हुए ऊँचा ऊँचे ऊंचा ऊंचे क्योंकि अगर या ऐसा ऐसे वैसा कभी हमेशा वक्त समय लोग लोगों वीडियो चैनल सब्सक्राइब लाइक शेयर कमेंट
في من على إلى عن مع هذا هذه ذلك التي الذي هو هي هم أن إن كان كانت لا ما لم لن قد كل بعض ثم أو و يا
""".split())

# Common picture words: Roman Urdu / Hindi, Urdu script and Hindi script -> English, so search sites understand them
_TR_ROWS = """
water: pani paani پانی पानी
fire: aag آگ आग
sea: samandar samundar سمندر समुंदर समुद्र
river: darya dariya nadi دریا नदी
mountain: pahar pahad pahaar پہاڑ पहाड़
forest: jangal jungle جنگل जंगल
tree: darakht ped peyr درخت पेड़
flower: phool پھول फूल
desert: sehra registan صحرا ریگستان रेगिस्तान
rain: barish baarish بارش बारिश
snow: barf برف बर्फ
sun: suraj sooraj سورج सूरज
moon: chand chaand چاند चाँद चांद
star: sitara sitare ستارہ ستارے तारा तारे
sky: aasman asman آسمان आसमान
earth: zameen zamin زمین ज़मीन धरती
world: duniya dunya dunia دنیا दुनिया
universe: kainat kaynat کائنات ब्रह्मांड
space: khala خلا अंतरिक्ष
city: shehar shahar sheher شہر शहर
village: gaon gaaon gao گاؤں गाँव गांव
house: ghar makan مکان گھر घर मकान
road: sarak sadak سڑک सड़क
car: gari gaari gaadi گاڑی गाड़ी
train: rail railgari ریل ट्रेन
airplane: jahaz hawaijahaz جہاز ہوائی_جہاز हवाईजहाज़ विमान
ship: kashti کشتی नाव
money: paisa paise paisay pesa rupay rupee rupaye پیسہ پیسے روپے पैसा पैसे रुपये
gold: sona سونا सोना
market: bazaar bazar بازار बाज़ार बाजार
food: khana khaana کھانا खाना
bread: roti روٹی रोटी
tea: chai چائے चाय
milk: doodh dudh دودھ दूध
farm: khet کھیت खेत
farmer: kisan kissan کسان किसान
child: bacha bachcha bachay bache bachon بچہ بچے बच्चा बच्चे
woman: aurat aurtein عورت औरत महिला
man: mard مرد आदमी पुरुष
family: khandan khaandan ghar_wale خاندان परिवार
mother: maa ammi walida ماں امی माँ मां
father: baap abbu walid باپ ابو पिता
old_man: buzurg بزرگ बुज़ुर्ग
king: badshah baadshah raja بادشاہ राजा
queen: malka rani ملکہ रानी
palace: mahal محل महल
fort: qila قلعہ क़िला किला
mosque: masjid مسجد मस्जिद
temple: mandir مندر मंदिर
church: girja گرجا चर्च
war: jang jung جنگ युद्ध जंग
army: fauj فوج सेना फ़ौज
soldier: sipahi سپاہی सैनिक सिपाही
weapon: hathiyar hathyar ہتھیار हथियार
bomb: bum dhamaka دھماکا دھماکہ धमाका बम
gun: bandooq banduq بندوق बंदूक
police: polees پولیس पुलिस
court: adalat عدالت अदालत
prison: jail qaid جیل क़ैद
school: madrasa skool اسکول سکول मदरसा स्कूल
university: jamia یونیورسٹی विश्वविद्यालय
book: kitab kitaab کتاب किताब पुस्तक
teacher: ustad ustaad استاد शिक्षक
student: talib talba طالب_علم छात्र
doctor: daktar tabib ڈاکٹر डॉक्टर
hospital: haspatal aspatal ہسپتال अस्पताल
medicine: dawai dawa دوائی دوا दवाई दवा
disease: bimari beemari بیماری बीमारी
heart: dil دل दिल
brain: dimagh dimaag دماغ दिमाग़ दिमाग
body: jism badan جسم بدن शरीर
blood: khoon khun خون ख़ून खून
animal: janwar jaanwar جانور जानवर
bird: parinda chidiya پرندہ चिड़िया पक्षी
horse: ghora ghoda گھوڑا घोड़ा
cow: gaay گائے गाय
lion: sher شیر शेर
dog: kutta کتا कुत्ता
cat: billi بلی बिल्ली
fish: machli machhli مچھلی मछली
snake: saanp sanp سانپ साँप
elephant: hathi haathi ہاتھی हाथी
camel: oont unt اونٹ ऊँट
factory: karkhana کارخانہ फैक्ट्री कारख़ाना
work: kaam_ نوکری नौकरी
business: karobar kaarobar کاروبار कारोबार व्यापार
computer: kampyutar کمپیوٹر कंप्यूटर
mobile_phone: mobile mobail موبائل मोबाइल
electricity: bijli بجلی बिजली
light: roshni روشنی रोशनी
night: raat رات रात
morning: subah subha صبح सुबह
history: tareekh tarikh tareekhi تاریخ इतिहास
map: naqsha نقشہ नक्शा
flag: jhanda parcham جھنڈا پرچم झंडा
government: hukumat hakumat حکومت सरकार
election: intikhab election_ انتخابات चुनाव
crowd: hujoom ہجوم भीड़
protest: ehtijaj احتجاج विरोध
flood: selab sailab سیلاب बाढ़
earthquake: zalzala zalzalah زلزلہ भूकंप
storm: toofan tufan طوفان तूफ़ान तूफान
god: khuda خدا भगवान ईश्वर
prayer: namaz dua نماز دعا प्रार्थना
quran: quran qur'an قرآن क़ुरान
cricket: kirket کرکٹ क्रिकेट
football: futbal فٹبال फ़ुटबॉल फुटबॉल
"""

TRANSLATE = {}
for _row in _TR_ROWS.strip().splitlines():
    _en, _, _words = _row.partition(":")
    for _w in _words.split():
        if not _w.endswith("_"):
            TRANSLATE[_w.lower()] = _en.strip().replace("_", " ")

# Roman Urdu / Hindi verb endings ("karenge", "batayega", "jaoge"): actions, never a picture
_ROMAN_VERB_END = ("enge", "ainge", "ayenge", "yenge", "ayega", "ayegi", "jaega", "jaegi", "oge", "unga", "ungi",
                   "wana", "wani", "wane")
# Words that are Roman Urdu glue but also ordinary English: they do not mark a caption as Roman Urdu
_EN_LOOKALIKE = {"is", "in", "or", "us", "to", "do", "de", "di", "le", "lo", "main", "men", "the", "per", "on",
                 "log", "ate", "sake", "mat", "hum", "han", "der", "mile", "mil", "ana", "ata", "ya", "bas", "bus",
                 "kam", "pe", "par", "na", "time", "please", "like", "share", "comment", "comments", "bell",
                 "icon", "video", "videos", "channel", "subscribe", "logo", "sara", "sari", "har", "hey", "hay",
                 "ho", "hu", "un", "inn", "jo", "ab", "tab", "acha", "bill", "shuru", "aye", "aya", "kar"}
_ROMAN_MARKERS = ROMAN_STOP - EN_STOP - _EN_LOOKALIKE

# Letters plus the vowel signs of Devanagari / Arabic script (Python's \w alone splits "पहाड़" into pieces)
_TOKEN_RE = re.compile(r"[^\W\d_](?:[\w\u0300-\u036F\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED"
                       r"\u0900-\u097F\u200C\u200D]|['’](?=\w))*", re.UNICODE)
_URDU_ONLY = set("ٹڈڑںےۓہھیک")
_ARABIC_ONLY = set("ةىيكأإؤ")


def script_lang(text):
    """'ur' Urdu (Arabic letters, unless only Arabic-language letters such as ة ي ك show), 'ar' Arabic,
    'hi' Devanagari, 'latin' otherwise (by most letters)."""
    ar = hi = lat = 0
    urdu = arabic = False
    for ch in text or "":
        o = ord(ch)
        if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F or 0xFB50 <= o <= 0xFEFF:
            ar += 1
            urdu = urdu or ch in _URDU_ONLY
            arabic = arabic or ch in _ARABIC_ONLY
        elif 0x0900 <= o <= 0x097F:
            hi += 1
        elif ch.isalpha():
            lat += 1
    if ar and ar >= hi and ar >= lat:
        return "ar" if arabic and not urdu else "ur"
    if hi and hi >= lat:
        return "hi"
    return "latin"


def _is_native(tok):
    return any(ord(ch) > 0x024F for ch in tok)


def is_roman_urdu(text):
    """True when Latin-letter text reads as Roman Urdu / Roman Hindi ("aaj hum baat karenge")."""
    toks = [t.lower() for t in _TOKEN_RE.findall(text or "") if not _is_native(t)]
    if not toks:
        return False
    hits = sum(1 for t in toks if t in _ROMAN_MARKERS)
    return hits >= 1 and hits >= 0.1 * len(toks)


_HI_VERB_END = ("ेंगे", "ेगा", "ेगी", "ूँगा", "ूंगा", "ोगे")


def _is_stop(low, tok, roman):
    if low in EN_STOP or tok in UR_STOP or low in UR_STOP:
        return True
    if "'" in low or "’" in low:
        return True  # "can't", "don't", "we're"
    if _is_native(tok):
        return len(tok) < 2 or tok.endswith(_HI_VERB_END)
    if roman and low in ROMAN_STOP:
        return True
    if not roman and low in _ROMAN_MARKERS:
        return True
    if len(low) < 3 and not (tok.isupper() and len(tok) >= 2):
        return True
    return False


def keywords(text, max_k=5):
    """Picture keywords of a caption / section, most telling first: names, then known nouns (in English),
    then other long content words in their own script. Glue words, verbs and fillers are dropped."""
    toks = _TOKEN_RE.findall(text or "")
    roman = is_roman_urdu(text)
    scored = []
    seen = set()
    for i, tok in enumerate(toks):
        tok = re.sub(r"['’][sS]$", "", tok.strip("'’"))  # "Pakistan's" -> "Pakistan"
        low = tok.lower()
        if not low or _is_stop(low, tok, roman):
            continue
        prev = toks[i - 1] if i > 0 else ""
        sentence_start = i == 0 or prev.endswith((".", "!", "?", "۔", "।"))
        native = _is_native(tok)
        # Names (capital letter inside a sentence, or an acronym) say most about what to show
        is_name = (not native) and tok[:1].isupper() and (not sentence_start or tok.isupper())
        term = TRANSLATE.get(low) or TRANSLATE.get(tok)
        translated = bool(term)
        if roman and not translated and not is_name and low.endswith(_ROMAN_VERB_END):
            continue  # "karenge", "batayega": an action, not a picture
        term = term or low
        if term in seen:
            continue
        seen.add(term)
        score = (3 if is_name else 0) + (2 if translated else 0) + min(len(term), 10) / 10.0
        scored.append((-score, i, term))
    scored.sort()
    return [t for _s, _i, t in scored[:max_k]]


def _stem(w):
    w = w.lower()
    return w[:5] if len(w) > 5 else w


def relevance(query, *texts):
    """How many of the query's words appear (by stem) in a result's title / tags / description / URL."""
    q_terms = [t for t in re.split(r"\s+", (query or "").lower()) if t]
    if not q_terms:
        return 0
    hay = " ".join(str(t) for t in texts if t)
    hay = re.sub(r"[_\-/.+%,:;|()\[\]]+", " ", hay.lower())
    return sum(1 for t in q_terms if _stem(t) in hay)
