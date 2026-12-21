"""Find a sound, image or video by describing it, in Urdu, Roman Urdu, Hindi or English.

Order: the user's own folders and the built-in pack first (no internet), then the free online libraries the app
already supports with the user's keys (Freesound for sounds, Pexels / Pixabay for pictures and videos). Every result
carries its licence in plain words so a video doesn't get a copyright claim. When nothing is found the brain offers
other words to try. `ideas(caps)` reads the captions and suggests where a sound fits ("darwaza" -> a knock).
"""
import os
import re

from .. import broll_query as BQ

AUDIO_EXT = (".wav", ".mp3", ".ogg", ".m4a", ".flac", ".aac")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".m4v")

# sound words: Roman Urdu / Urdu / Hindi / English -> English search words for a sound library
SOUND_WORDS = """
door knock: darwaza darwaze dastak khatakna khatkhatana kundi دروازہ دستک کھٹکھٹانا दरवाज़ा दस्तक
knock: khatakna khatak dastak کھٹک दस्तक
phone ring: phone ring ghanti call فون گھنٹی घंटी
bell: ghanti گھنٹی घंटी
laugh: hansi hasna hansna qehqaha ہنسی قہقہہ हँसी
applause: taaliyan taali تالیاں ताली तालियाँ
crowd: hujoom bheer ہجوم भीड़
rain: barish baarish بارش बारिश
thunder: bijli garaj گرج बिजली
wind: hawa aandhi ہوا آندھی हवा आँधी
water: pani paani پانی पानी
car horn: horn hoorn ہارن हॉर्न
car: gari gaari gaadi گاڑی गाड़ी
footsteps: qadam chalna قدم कदम
heartbeat: dil dhadkan دھڑکن धड़कन
clock: ghari ghadi tick گھڑی घड़ी
money: paisa paise cash coins پیسے पैसे
camera shutter: tasveer photo click تصویر फोटो
cry: rona aansu رونا रोना
scream: cheekh چیخ चीख
dog: kutta کتا कुत्ता
cat: billi بلی बिल्ली
bird: chiriya parinda پرندہ चिड़िया
fire: aag آگ आग
glass break: sheesha toot شیشہ शीशा
explosion: dhamaka دھماکہ धमाका
whoosh: whoosh tez fast
"""
_SW = {}
for _row in SOUND_WORDS.strip().splitlines():
    _en, _, _ws = _row.partition(":")
    for _w in _ws.split():
        _SW.setdefault(_w.lower(), _en.strip())

LICENCE = {
    "mine": "Yours", "builtin": "Free to use", "freesound_cc0": "CC0 free", "pixabay": "Free to use",
    "pexels": "Free to use", "credit": "Credit needed", "open": "Check licence",
}


def english_query(text, kind="sound"):
    """'darwaza khatakna' -> 'door knock'. Unknown words stay as they are (sites still get the original)."""
    toks = re.findall(r"[^\W\d_]+", (text or "").lower())
    out = []
    for t in toks:
        en = _SW.get(t) if kind == "sound" else None
        en = en or BQ.TRANSLATE.get(t)
        if en and en not in out:
            out.append(en)
    if not out:
        return " ".join(BQ.keywords(text, max_k=3)) or (text or "").strip()
    # "door knock" + "knock" -> "door knock"
    out = [w for w in out if not any(w != o and w in o for o in out)]
    return " ".join(out[:2])


def _match(name, words):
    low = re.sub(r"[_\-.]+", " ", name.lower())
    return sum(1 for w in words if w in low)


def search_local(query, folders, kind="sound", limit=20):
    """Files in the user's folders whose names fit the query (both the typed and the English words)."""
    exts = {"sound": AUDIO_EXT, "image": IMAGE_EXT, "video": VIDEO_EXT}[kind]
    words = set(re.findall(r"\w+", (query or "").lower()) + re.findall(r"\w+", english_query(query, kind).lower()))
    words = {w for w in words if len(w) > 2}
    hits = []
    for folder in folders:
        if not folder or not os.path.isdir(folder):
            continue
        for root, _d, files in os.walk(folder):
            for f in files:
                if not f.lower().endswith(exts):
                    continue
                sc = _match(f, words)
                if sc:
                    hits.append((-sc, f.lower(), os.path.join(root, f)))
            if len(hits) > 500:
                break
    hits.sort()
    return [{"source": "mine", "name": os.path.splitext(os.path.basename(p))[0], "path": p,
             "licence": LICENCE["mine"]} for _s, _n, p in hits[:limit]]


def search(query, kind="sound", folders=(), keys=None, online=False, limit=20):
    """Results from the PC first, then free online libraries when `online` and a key is set.
    Returns (results, looked_in, errors)."""
    keys = keys or {}
    res, looked, errs = [], [], []
    res += search_local(query, folders, kind, limit)
    looked.append("My PC")
    if kind == "sound":
        try:
            from .. import sfx
            words = english_query(query).split()
            for s in sfx.builtin():
                if _match(s["name"] + " " + s["cat"], words):
                    res.append({"source": "builtin", "name": s["name"], "path": s["path"],
                                "licence": LICENCE["builtin"]})
        except Exception:
            pass
    if online:
        q = english_query(query, kind)
        if kind == "sound" and keys.get("freesound"):
            looked.append("Freesound")
            try:
                from .. import sfx
                items, _more = sfx.search_freesound(keys["freesound"], q)
                res += [dict(i, licence=LICENCE["freesound_cc0"]) for i in items]
            except Exception as e:
                errs.append("Freesound: %s" % str(e)[:80])
        if kind in ("image", "video"):
            from .. import stock
            from .. import auto_broll as AB
            for src in ("pixabay", "pexels"):
                if not keys.get(src):
                    continue
                looked.append(src.capitalize())
                try:
                    if kind == "video":
                        items, _more = stock.search(src, keys[src], q)
                    else:
                        fn = AB._search_pixabay_photos if src == "pixabay" else AB._search_pexels_photos
                        items = fn(q, key=keys[src])
                    res += [dict(i, licence=LICENCE[src]) for i in items]
                except Exception as e:
                    errs.append("%s: %s" % (src.capitalize(), str(e)[:80]))
        if kind == "image" and not any(r["source"] in ("pixabay", "pexels") for r in res):
            # no stock key: free-licence pictures from Wikimedia Commons / Openverse (credit may be needed)
            from .. import auto_broll as AB
            for name, fn in (("Wikimedia", AB._search_wikimedia_commons), ("Openverse", AB._search_openverse_images)):
                looked.append(name)
                try:
                    res += [dict(i, name=i.get("title") or q, licence=LICENCE["open"]) for i in fn(q)[:10]]
                except Exception as e:
                    errs.append("%s: %s" % (name, str(e)[:80]))
    return res[:limit * 2], looked, errs


def other_words(query):
    """What to try when nothing was found: the English words, and single words of the query."""
    en = english_query(query)
    out = []
    for w in [en] + en.split() + re.findall(r"\w{3,}", (query or "").lower()):
        if w and w != (query or "").lower() and w not in out:
            out.append(w)
    return out[:4]


def ideas(caps, limit=5):
    """[(time, sound words, caption text)]: places in the captions where a sound would fit."""
    out = []
    for c in caps or []:
        for w in c.get("words", []):
            t = re.sub(r"\W+", "", w.get("t", "").lower())
            en = _SW.get(t)
            if en and en not in ("whoosh", "car", "water"):
                out.append((float(w["s"]), en, " ".join(x["t"] for x in c["words"])))
                break
        if len(out) >= limit:
            break
    return out
