"""Understand what the whole video is about before looking for B-roll.

Searching each sentence on its own brings back pictures that match one word but not the video ("bank" in a video about
a river, "apple" in a cooking video). So the brain first reads the whole transcript and finds:
    * the core topic words (the picture words said most often across the video, names count more);
    * the kind of video (cooking, tech, travel, cricket, ...), which also says what kind of shots suit it;
then every sentence's search is built from its own words plus that context, and results are checked against both.

Works in English, Roman Urdu / Hindi, Urdu script and Hindi script (through broll_query's keywords/translations).
Runs on the PC in a few milliseconds; no internet needed.
"""
import re
from collections import Counter

from .. import broll_query as BQ

# kind of video -> (words that point to it, shot style words added to searches that are too vague)
CATEGORIES = {
    "cooking": ({"food", "bread", "tea", "milk", "recipe", "cook", "cooking", "kitchen", "spice", "masala", "biryani",
                 "chicken", "rice", "salan", "handi", "karahi", "taste", "oven", "khana", "chawal", "daal"},
                "food close up"),
    "tech": ({"computer", "mobile phone", "phone", "laptop", "app", "software", "ai", "internet", "website",
              "coding", "code", "gadget", "android", "iphone", "camera", "editing", "video editor", "electricity"},
             "technology"),
    "travel": ({"city", "village", "mountain", "river", "sea", "desert", "road", "airplane", "train", "hotel",
                "tour", "travel", "lahore", "karachi", "islamabad", "hunza", "swat", "murree", "skardu"},
               "travel cinematic"),
    "cricket": ({"cricket", "bat", "ball", "wicket", "match", "babar", "pcb", "psl", "stadium", "six", "boundary"},
                "cricket match"),
    "football": ({"football", "goal", "messi", "ronaldo", "fifa", "stadium"}, "football match"),
    "finance": ({"money", "gold", "market", "business", "bank", "dollar", "rupee", "stock", "investment", "price",
                 "tax", "salary", "loan", "crypto"}, "business finance"),
    "religion": ({"god", "prayer", "quran", "mosque", "masjid", "ramzan", "ramadan", "eid", "hajj", "makkah",
                  "madina", "allah", "islam"}, "mosque"),
    "news": ({"government", "election", "protest", "crowd", "flood", "earthquake", "storm", "minister", "court",
              "police", "army", "war"}, "news"),
    "health": ({"doctor", "hospital", "medicine", "health", "exercise", "gym", "diet", "weight", "fitness",
                "yoga", "sleep"}, "healthy lifestyle"),
    "education": ({"school", "student", "teacher", "exam", "book", "study", "university", "class", "history",
                   "map", "science"}, "education"),
    "nature": ({"forest", "tree", "flower", "rain", "snow", "sun", "moon", "star", "sky", "animal", "lion", "bird",
                "fish", "water"}, "nature"),
    "gaming": ({"game", "gaming", "pubg", "freefire", "minecraft", "gta", "level", "player"}, "gaming"),
}


def _text(c):
    if isinstance(c, str):
        return c
    ws = c.get("words") or []
    return " ".join(w.get("t", "") for w in ws) if ws else c.get("text", "")


def core_topic(caps, max_words=4):
    """{"words": [...], "category": str or "", "style": str, "confidence": 0..1} for a list of captions
    (or plain sentences)."""
    counts = Counter()
    names = Counter()
    n_sent = 0
    for c in caps or []:
        t = _text(c)
        if not t.strip():
            continue
        n_sent += 1
        kws = BQ.keywords(t, max_k=6)
        for k in set(kws):
            counts[k] += 1
        # names in the original words (capitalised mid-sentence) weigh more
        for m in re.finditer(r"(?<=\w\s)([A-Z][a-z]{2,})", t):
            names[m.group(1).lower()] += 1
    if not counts:
        return {"words": [], "category": "", "style": "", "confidence": 0.0}
    score = Counter()
    for k, v in counts.items():
        score[k] = v + 0.5 * names.get(k, 0)
    words = [k for k, v in score.most_common(max_words * 2) if v >= 2 or n_sent <= 3][:max_words]
    if not words:
        words = [score.most_common(1)[0][0]]
    cat_score = Counter()
    for cat, (vocab, _style) in CATEGORIES.items():
        for k, v in counts.items():
            if k in vocab or any(p in vocab for p in k.split()):
                cat_score[cat] += v
    category, cs = (cat_score.most_common(1)[0] if cat_score else ("", 0))
    total = sum(counts.values())
    conf = min(1.0, (cs / float(total)) * 2.0) if total else 0.0
    if conf < 0.2:
        category = ""
    style = CATEGORIES[category][1] if category else ""
    return {"words": words, "category": category, "style": style, "confidence": round(conf, 3)}


def queries_for(text, topic, max_q=4, fill_vague=True):
    """Searches for one sentence, best first, using the video's topic:
        sentence words that already fit the topic -> searched as they are;
        vague sentence (one word, or no picture word) -> sentence word + topic word, or the topic alone;
    Returns (queries, keywords)."""
    kws = BQ.keywords(text or "", max_k=5)
    tw = (topic or {}).get("words") or []
    main = tw[0] if tw else ""
    style = (topic or {}).get("style") or ""
    qs = []
    if not kws:
        if not fill_vague:
            return [], kws
        # only glue words ("dosto aaj hum baat karenge"): show the video's subject instead of nothing
        if main:
            qs.append(main)
            if len(tw) > 1:
                qs.append("%s %s" % (tw[0], tw[1]))
            if style:
                qs.append(style)
        return _uniq(qs)[:max_q], kws
    on_topic = any(k in tw for k in kws)
    if len(kws) >= 3:
        qs.append(" ".join(kws[:3]))
    if len(kws) >= 2:
        qs.append(" ".join(kws[:2]))
    if not on_topic and main and kws[0] != main:
        # "bank" in a river video -> "bank river"; keeps the picture on the video's subject
        qs.insert(0 if len(kws) == 1 else 1, "%s %s" % (kws[0], main))
    qs.append(kws[0])
    if len(kws) >= 2:
        qs.append(kws[1])
    return _uniq(qs)[:max_q], kws


def _uniq(qs):
    out = []
    for q in qs:
        q = q.strip().lower()
        if q and q not in out:
            out.append(q)
    return out


def topic_match(topic, *texts):
    """How well a search result (title, tags, page) fits the video's topic: number of topic words found."""
    tw = (topic or {}).get("words") or []
    return BQ.relevance(" ".join(tw), *texts) if tw else 0
