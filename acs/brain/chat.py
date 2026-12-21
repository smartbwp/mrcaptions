"""Brain chat: the AI tab's chat, now with the brain behind it.

Two things change compared with the old AI chat:
  1. Simple asks are understood on the PC, with no AI key and no internet: "B-roll laga do", "darwaze ki awaz
     dhoondo", "khamoshi kaat do", "Reel bana do", "captions Roman Urdu mein". They become brain actions the panel
     shows as a suggestion card (still applied only when the user presses its button).
  2. Anything else goes to the user's AI provider as before, with a short note of what the brain knows: the video's
     topic, the user's habits and learned spellings, so answers fit this user. No captions or file names are added
     beyond what the old chat already sent.
"""
import re

from . import finder as FD
from . import topic as T

# intent -> words that point to it (Roman Urdu, Urdu, Hindi, English); checked in this order
INTENTS = (
    ("find_sound", ("awaz", "aawaz", "sound", "sfx", "آواز", "आवाज़", "आवाज")),
    ("find_image", ("image", "images", "tasveer", "tasweer", "photo", "picture", "pic", "تصویر", "तस्वीर")),
    ("broll", ("b-roll", "broll", "b roll", "stock video", "footage")),
    ("silence", ("khamoshi", "khamosh", "silence", "pause", "خاموشی", "ख़ामोशी", "खामोशी", "umm", "filler")),
    ("hook", ("reel", "short", "shorts", "hook", "tiktok", "ریل")),
    ("roman_urdu", ("roman urdu", "roman", "رومن")),
    ("retakes", ("retake", "retakes", "repeated take")),
    ("retention", ("viewer", "viewers", "retention", "boring", "chhod", "chor")),
)
_FILLER = r"\b(dhoondo|dhundo|dhoond|find|search|laga|lagao|do|de|dein|karo|kar|please|plz|mujhe|meri|mere|ki|ka|ke|" \
          r"liye|chahiye|for|a|an|the|me|my|ek|koi|wali|wala|video|mein|main|par|pe)\b"


def _has(low, w):
    """Whole word (or phrase) match, also for Urdu / Hindi script."""
    return re.search(r"(?<![\w])%s(?![\w])" % re.escape(w), low) is not None


def intent(text):
    """(intent name or "", the words left to search for)."""
    low = (text or "").lower().replace("b-roll", "broll").replace("b roll", "broll")
    for name, words in INTENTS:
        if any(_has(low, w.replace("b-roll", "broll").replace("b roll", "broll")) for w in words):
            rest = low
            for _n, ws in INTENTS:  # every command word goes, only the subject stays
                for w in ws:
                    w = w.replace("b-roll", "broll").replace("b roll", "broll")
                    rest = re.sub(r"(?<![\w])%s(?![\w])" % re.escape(w), " ", rest)
            rest = re.sub(_FILLER, " ", rest)
            rest = re.sub(r"[^\w\s\u0600-\u06ff\u0900-\u097f]", " ", rest)
            return name, re.sub(r"\s+", " ", rest).strip()
    return "", ""


def local_answer(text, project=None):
    """A brain action for asks the PC can handle, or None to send the message to the AI provider.
    {"intent", "query", "say"}: `say` is the brain's one-line answer in the chat."""
    name, rest = intent(text)
    if not name:
        return None
    caps = (project or {}).get("caps") or []
    if name in ("find_sound", "find_image"):
        kind = "sound" if name == "find_sound" else "image"
        q = rest or (T.core_topic(caps)["words"][:1] or [""])[0]
        en = FD.english_query(q, kind) if q else ""
        return {"intent": name, "query": q, "english": en,
                "say": "Searching for %s: %s. The results are on the Find page (press Find at the top)." % (
                    "a sound" if kind == "sound" else "a picture", en or q or "...")}
    if name == "broll":
        top = T.core_topic(caps)
        return {"intent": "broll", "query": rest, "topic": top,
                "say": "Adding pictures and clips that fit the video (%s)." % (
                    ", ".join(top["words"][:3]) or "one for each line")}
    says = {"silence": "Looking for quiet parts where nobody talks. What I find shows on the Suggestions page.",
            "hook": "Looking for the best 30-60 s part for a Short or Reel. It shows on the Suggestions page.",
            "roman_urdu": "Getting the captions ready in Roman Urdu. Press its button on the Suggestions page.",
            "retakes": "Looking for lines that are said twice. What I find shows on the Suggestions page.",
            "retention": "Looking for places where viewers may stop watching. It shows on the Suggestions page."}
    return {"intent": name, "query": rest, "say": says[name]}


def context_note(store, project=None):
    """A few lines for the AI provider's system prompt: what the brain knows about this user and video."""
    lines = []
    caps = (project or {}).get("caps") or []
    if caps:
        top = T.core_topic(caps)
        if top["words"]:
            lines.append("Video topic: %s%s." % (", ".join(top["words"]),
                                                 (" (%s)" % top["category"]) if top["category"] else ""))
    habits = [h for h in store.data.get("habits", {}).values()
              if h.get("remember") or int(h.get("count", 0)) >= 3]
    if habits:
        lines.append("The user usually sets: %s." % ", ".join("%s=%s" % (h["name"], h["value"]) for h in habits[:6]))
    liked = [k for k in store.data.get("choices", {}) if store.decisions(k) >= 3 and store.confidence(k) >= 0.65]
    disliked = [k for k in store.data.get("choices", {}) if not store.wants(k)]
    if liked:
        lines.append("The user usually accepts: %s." % ", ".join(sorted(liked)))
    if disliked:
        lines.append("The user usually rejects: %s. Do not propose these." % ", ".join(sorted(disliked)))
    n = len(store.data.get("words", {}))
    if n:
        lines.append("The user has corrected %d caption words (names, spellings); keep their spellings." % n)
    return "\n".join(lines)
