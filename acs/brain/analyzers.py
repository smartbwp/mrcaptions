"""What the brain looks for in a project. Each analyzer: analyze(project, ctx) -> [Suggestion].

    silences      long pauses on the main track (the editor's own silence finder)
    retakes       the same line said twice: keep the last take
    captions      learned spellings/names, captions split by the speaker's pauses, key word highlight, Roman Urdu
    retention     places viewers tend to leave (long intro, long shot with nothing new), using lessons learned from
                  the user's own videos when there are any
    hook          the strongest 30-60 s part for a Reel / Short
    audio         music not marked as background music (so it would not duck under the voice)
    copyright     music files that look like commercial songs (may be claimed on YouTube)
    habits        repeat-my-edit (see habits.py)
    broll         sentences with nothing on screen for a long time, with topic-aware searches (see topic.py)

All of them only read the project. Heavy ones (ffmpeg) run only when the UI asks for them (`ctx["deep"]`).
"""
import json
import os
import re
import subprocess

from .. import captions as C
from .. import captools as CT
from . import habits as H
from . import topic as T
from .suggest import Brain, Suggestion

try:
    from ..paths import tool
except Exception:  # pragma: no cover
    def tool(n):
        return n

NOWIN = 0x08000000 if os.name == "nt" else 0


def _fmt(t):
    t = max(0.0, float(t or 0))
    return "%02d:%02d" % (int(t // 60), int(t % 60))


def _norm_words(text):
    return [w for w in re.findall(r"\w+", (text or "").lower()) if len(w) > 1]


# ----------------------------------------------------------------------------- silences
def silences(project, ctx):
    if not ctx.get("deep"):
        return []
    from .. import audiotools as A
    clips = [c for c in project.get("clips") or []]
    st = ctx["settings"]
    try:
        ranges = A.find_silences(clips, min_len=float(st.get("sil_len", 0.6) or 0.6),
                                 noise_db=float(st.get("sil_db", -35) or -35))
    except Exception:
        return []
    ranges = [(a, b) for a, b in ranges if b - a >= 0.3]
    if not ranges:
        return []
    tot = sum(b - a for a, b in ranges)
    where = ", ".join(_fmt(a) for a, _b in ranges[:3]) + (" ..." if len(ranges) > 3 else "")
    n = len(ranges)
    return [Suggestion("silence", "%d quiet part%s where nobody talks (%.1f s in total)" % (n, "" if n == 1 else "s", tot),
                       "At %s. Cut %s out to make the video faster?" % (where, "it" if n == 1 else "them"),
                       action="Cut quiet parts", skip="Keep them", at=ranges[0][0], span=ranges[0],
                       data={"ranges": ranges})]


# ----------------------------------------------------------------------------- repeated takes
def similar(a, b):
    """0..1 word overlap of two sentences (order-free)."""
    wa, wb = _norm_words(a), _norm_words(b)
    if len(wa) < 3 or len(wb) < 3:
        return 0.0
    sa, sb = set(wa), set(wb)
    return len(sa & sb) / float(max(len(sa), len(sb)))


def find_retakes(caps, window=25.0, min_sim=0.7):
    """[(start, end, said_again_at)] for a caption whose words are said again soon after (a retake).
    The earlier take is the one to cut: people restart a line because the first try was wrong."""
    out = []
    caps = [c for c in caps or [] if c.get("words")]
    for i, c in enumerate(caps):
        t = C.text_of(c)
        for d in caps[i + 1:i + 6]:
            if d["s"] - c["e"] > window:
                break
            if similar(t, C.text_of(d)) >= min_sim:
                out.append((float(c["s"]), float(c["e"]), float(d["s"])))
                break
    return out


def retakes(project, ctx):
    found = find_retakes(project.get("caps"))
    if len(found) > 1:  # one card for all of them; the card's list shows each one
        return [Suggestion("retake", "%d lines are said twice in the video" % len(found),
                           "Each one is said again a few seconds later. Cut the first try of each and keep the "
                           "second?", action="Cut all repeats", skip="Keep all", at=found[0][0],
                           data={"ranges": [(s, e) for s, e, _a in found],
                                 "items": [{"s": s, "e": e, "label": "%s (said again at %s)" % (_fmt(s), _fmt(a)),
                                            "cut": True} for s, e, a in found]})]
    out = []
    for s, e, again in found:
        out.append(Suggestion("retake", "The same line is said twice in the video (%s and %s)" % (_fmt(s), _fmt(again)),
                              "Cut the first one and keep the second?",
                              action="Cut first one", skip="Keep both", at=s, span=(s, e),
                              data={"ranges": [(s, e)]}))
    return out


# ----------------------------------------------------------------------------- captions
def fix_with_dictionary(caps, store):
    """New captions with learned spellings applied, and how many words changed."""
    n = 0
    out = []
    for c in caps or []:
        ws = []
        for w in c.get("words", []):
            fx = store.word_fix(w.get("t", ""))
            if fx and fx != w.get("t"):
                n += 1
                w = dict(w, t=fx)
            ws.append(w)
        out.append(dict(c, words=ws))
    return out, n


def breathing_split(caps, max_words=6, min_pause=0.25, max_dur=3.2):
    """Captions re-cut where the speaker pauses or a sentence ends, never in the middle of a breath group.
    A new line starts at a pause >= min_pause, after end punctuation, or when the line is full."""
    words = [w for c in caps or [] for w in c.get("words", [])]
    if not words:
        return []
    out, cur = [], []
    for i, w in enumerate(words):
        if cur:
            gap = float(w["s"]) - float(cur[-1]["e"])
            full = len(cur) >= max_words or float(w["e"]) - float(cur[0]["s"]) > max_dur
            ended = cur[-1]["t"].rstrip().endswith(C.PUNCT_END)
            # a pause marks a breath; very short lines (1 word) only break on a real pause
            if gap >= min_pause and (len(cur) >= 2 or gap >= 0.6) or ended or full:
                out.append({"s": cur[0]["s"], "e": cur[-1]["e"], "words": cur})
                cur = []
        cur.append(dict(w))
    if cur:
        out.append({"s": cur[0]["s"], "e": cur[-1]["e"], "words": cur})
    return out


def _split_differs(a, b):
    return [len(c.get("words", [])) for c in a] != [len(c.get("words", [])) for c in b]


def emphasis(caps, energy=None):
    """Mark one word per caption to highlight: the loudest word when `energy` ({(s, e): level}) is known,
    else the strongest key word. Returns new captions with w["hl"] = True on that word."""
    out = []
    for c in caps or []:
        ws = [dict(w) for w in c.get("words", [])]
        best, best_v = None, -1.0
        for i, w in enumerate(ws):
            v = 0.0
            if energy:
                v = float(energy.get((round(w["s"], 2), round(w["e"], 2)), 0.0))
            if CT.is_keyword(w.get("t", "")):
                v += 0.5
            v += min(len(w.get("t", "")), 12) / 100.0
            if v > best_v:
                best, best_v = i, v
        for i, w in enumerate(ws):
            w.pop("hl", None)
            if i == best and len(ws) > 1:
                w["hl"] = True
        out.append(dict(c, words=ws))
    return out


def captions(project, ctx):
    caps = project.get("caps") or []
    if not caps:
        return []
    store = ctx["store"]
    out = []
    fixed, n = fix_with_dictionary(caps, store)
    if n:
        out.append(Suggestion("caption_fix", "%d word%s in your captions can be fixed" % (n, "" if n == 1 else "s"),
                              "You corrected these names or spellings before. Fix them here too?",
                              action="Fix words", skip="Leave them",
                              data={"caps": fixed}))
    split = breathing_split(caps)
    if split and _split_differs(caps, split):
        out.append(Suggestion("caption_split", "Change captions when you pause?",
                              "Now each caption ends after a set number of words. This ends it where the speaker "
                              "stops to breathe, and highlights one word.",
                              action="Change captions", skip="Keep as is", data={"caps": emphasis(split)}))
    # Roman Urdu: offered when captions are in Urdu script and the user kept Roman Urdu before
    urdu = sum(1 for c in caps if C.script_of(C.text_of(c)) == "ar")
    if urdu >= max(1, len(caps) // 2) and store.confidence("roman_urdu") > 0.5:
        out.append(Suggestion("roman_urdu", "Show captions in Roman Urdu?",
                              "You chose Roman Urdu on your earlier videos.", action="Use Roman Urdu",
                              skip="Keep as is",
                              data={"caps": CT.romanize_caps(caps)}))
    return out


# ----------------------------------------------------------------------------- retention coach
def intro_limit(store, default=10.0):
    """Seconds the intro may run before viewers leave: learned from the user's own videos when possible."""
    ls = store.lessons("intro_max")
    if ls:
        vals = sorted(float(x["value"]) for x in ls[-10:])
        return max(3.0, vals[len(vals) // 2])
    return default


def first_change(project):
    """Time of the first thing that changes the picture: a cut between clips or a B-roll / overlay."""
    spans = H.clip_spans([c for c in project.get("clips") or [] if not c.get("blank")])
    times = [e for _c, _s, e in spans[:-1]] if len(spans) > 1 else []
    times += [float(a.get("start", 0)) for a in project.get("audio") or [] if a.get("vt")]
    times = [t for t in times if t > 0.5]
    return min(times) if times else None


def long_still(project, limit=12.0):
    """[(start, end)] where the same main clip stays on screen longer than `limit` with no B-roll over it."""
    spans = H.clip_spans([c for c in project.get("clips") or [] if not c.get("blank")])
    overs = [(float(a.get("start", 0)), float(a.get("start", 0)) + (float(a.get("out", 0)) - float(a.get("in", 0))))
             for a in project.get("audio") or [] if a.get("vt")]
    out = []
    for _c, s, e in spans:
        t = s
        pieces = sorted((max(s, a), min(e, b)) for a, b in overs if b > s and a < e)
        for a, b in pieces + [(e, e)]:
            if a - t > limit:
                out.append((t, a))
            t = max(t, b)
    return out


def retention(project, ctx):
    store = ctx["store"]
    out = []
    dur = sum(e - s for _c, s, e in H.clip_spans(project.get("clips")))
    if dur < 15:
        return out
    lim = intro_limit(store)
    fc = first_change(project)
    learned = bool(store.lessons("intro_max"))
    if fc is None or fc > lim + 1.0:
        at = lim
        why = ("In your last videos many viewers left after %d s. Show a picture or a cut before that." % lim) \
            if learned else ("The screen shows the same thing until %s. Show a picture or a cut earlier so "
                             "people keep watching." % _fmt(fc or dur))
        out.append(Suggestion("retention", "People may stop watching at %s" % _fmt(at), why, action="Go there",
                              skip="Ignore", at=at,
                              span=(at, fc or dur), level="warn", data={"rule": "intro_max"}))
    stills = [(max(s, lim), e) for s, e in long_still(project)]  # the start is covered by the intro warning
    stills = [(s, e) for s, e in stills if e - s > 12.0]
    if len(stills) > 1:
        out.append(Suggestion("retention", "%d places where the same picture stays too long" % len(stills),
                              "Add a picture, a clip or a zoom in these places so people keep watching.",
                              action="Go to the first", skip="Ignore all", at=stills[0][0], span=stills[0],
                              data={"rule": "long_still",
                                    "items": [{"s": s, "e": e, "label": "%s to %s (%d s)" % (_fmt(s), _fmt(e), e - s)}
                                              for s, e in stills]}))
        stills = []
    for s, e in stills[:3]:
        out.append(Suggestion("retention", "The same picture stays for %d s (from %s)" % (e - s, _fmt(s)),
                              "Add a picture, a clip or a zoom here so people keep watching.", action="Go there",
                              skip="Ignore", at=s, span=(s, e),
                              data={"rule": "long_still"}))
    for ls in store.lessons("drop_at")[-3:]:
        t = float(ls.get("t", 0))
        if 0 < t < dur:
            out.append(Suggestion("retention", "Viewers left at %s last time" % _fmt(t),
                                  ls.get("why", "Check this part and make it shorter or more interesting."),
                                  action="Go there", skip="Ignore", at=t, level="warn", data={"rule": "drop_at"}))
    return out


# ----------------------------------------------------------------------------- hook / Reel finder
def best_hook(caps, length=45.0, min_len=30.0, max_len=60.0):
    """(start, end, score) of the strongest part for a Short: many key words, a question or surprise early on,
    starts at a sentence start. None when the video is too short."""
    caps = [c for c in caps or [] if c.get("words")]
    if not caps or caps[-1]["e"] - caps[0]["s"] < min_len + 5:
        return None
    best = None
    for i, c in enumerate(caps):
        s = float(c["s"])
        score, j = 0.0, i
        while j < len(caps) and caps[j]["e"] - s <= max_len:
            t = C.text_of(caps[j])
            score += sum(1 for w in caps[j]["words"] if CT.is_keyword(w["t"])) * 1.0
            if "?" in t or "؟" in t:
                score += 2.0 if caps[j]["s"] - s < 8 else 0.5
            if "!" in t:
                score += 1.0
            j += 1
        e = float(caps[j - 1]["e"])
        if e - s < min_len:
            continue
        # prefer parts close to the target length and that open on a question / key word
        first = C.text_of(c)
        if "?" in first or "؟" in first or any(CT.is_keyword(w["t"]) for w in c["words"][:3]):
            score += 2.0
        score -= abs((e - s) - length) / 15.0
        if best is None or score > best[2]:
            best = (s, e, round(score, 2))
    return best


def hook(project, ctx):
    h = best_hook(project.get("caps"))
    if not h:
        return []
    s, e, _sc = h
    return [Suggestion("hook", "Best part for a Short or Reel: %s to %s" % (_fmt(s), _fmt(e)),
                       "These %d s are the most interesting part of your video." % (e - s), action="Show me",
                       skip="Not now", at=s, span=(s, e),
                       data={"range": (s, e)})]


# ----------------------------------------------------------------------------- audio
MUSIC_HINTS = ("music", "song", "beat", "bgm", "instrumental", "lofi", "nasheed", "naat", "remix", "track", "mp3")


def looks_like_music(a):
    name = os.path.basename(a.get("src", "")).lower()
    long_ = float(a.get("out", 0)) - float(a.get("in", 0)) > 20
    info = a.get("info") or {}
    return (any(h in name for h in MUSIC_HINTS) or long_ and not info.get("has_video")) and not a.get("voice")


def audio(project, ctx):
    out = []
    for a in project.get("audio") or []:
        if a.get("vt") or a.get("music") or a.get("off") or a.get("tts") or a.get("rec"):
            continue
        if looks_like_music(a):
            out.append(Suggestion("audio_mix", "Is %s background music?" % os.path.basename(a.get("src", "")),
                                  "Make it go quiet by itself whenever someone talks?", action="Lower it during talking",
                                  skip="Leave it",
                                  at=float(a.get("start", 0)), data={"aclip_id": a.get("id")}))
    return out


# ----------------------------------------------------------------------------- copyright warning
SAFE_PLACES = ("sfx", "pixabay", "freesound", "builtin", "mrcaptions", "assets", "youtube audio library",
               "no copyright", "royalty", "ncs")
LABELS = ("t-series", "sony", "universal", "warner", "zee music", "tips", "saregama", "coke studio", "eros",
          "speed records", "white hill", "geo", "atlantic", "columbia", "emi", "vevo")


def read_tags(path):
    """Title/artist/album/publisher/copyright tags of an audio file (lower case), {} when none or unreadable."""
    try:
        r = subprocess.run([tool("ffprobe"), "-v", "error", "-show_entries", "format_tags", "-of", "json", path],
                           capture_output=True, text=True, timeout=15, creationflags=NOWIN)
        tags = (json.loads(r.stdout or "{}").get("format") or {}).get("tags") or {}
        return {k.lower(): str(v).lower() for k, v in tags.items()}
    except Exception:
        return {}


def copyright_risk(path, tags=None):
    """("high" | "maybe" | "", reason) for a music file. Only a hint: YouTube's own check is the real answer."""
    low = path.lower().replace("\\", "/")
    if any(p in low for p in SAFE_PLACES):
        return "", ""
    tags = read_tags(path) if tags is None else tags
    blob = " ".join(tags.get(k, "") for k in ("publisher", "copyright", "label", "album_artist", "artist",
                                              "album", "comment", "encoded_by"))
    if any(lb in blob for lb in LABELS):
        return "high", "The file says it comes from a music company"
    if tags.get("artist") and tags.get("title"):
        return "maybe", "It looks like a famous song (%s)" % tags.get("title")
    if re.search(r"official|lyrics|audio song|full song|\(from .*\)", low):
        return "maybe", "The file name looks like a downloaded song"
    return "", ""


def copyright(project, ctx):
    if not ctx.get("deep"):
        return []
    out = []
    for a in project.get("audio") or []:
        if a.get("vt") or a.get("tts") or a.get("rec") or not a.get("src"):
            continue
        risk, why = copyright_risk(a["src"])
        if risk:
            out.append(Suggestion("copyright", "YouTube may block or mute this music",
                                  "%s. Use free music instead to be safe." % why,
                                  action="Find free music", skip="Keep it", at=float(a.get("start", 0)), level="warn",
                                  data={"aclip_id": a.get("id"), "risk": risk}))
    return out


# ----------------------------------------------------------------------------- B-roll gaps (topic aware)
def broll(project, ctx):
    caps = project.get("caps") or []
    if not caps:
        return []
    stills = long_still(project, limit=8.0)
    if not stills:
        return []
    top = T.core_topic(caps)
    out = []
    for s, e in stills[:2]:
        text = " ".join(C.text_of(c) for c in caps if c["e"] > s and c["s"] < e)
        qs, _kws = T.queries_for(text, top, fill_vague=False)
        if not qs:
            continue
        out.append(Suggestion("broll", "Nothing changes on screen from %s to %s" % (_fmt(s), _fmt(e)),
                              "Add pictures or clips about \u201c%s\u201d (your video is about %s)?" % (
                                  qs[0], ", ".join(top["words"][:2]) or "this topic"),
                              action="Add pictures", skip="No thanks", at=s, span=(s, e), data={"queries": qs, "topic": top, "range": (s, e)}))
    return out


ALL = {"silences": silences, "retakes": retakes, "captions": captions, "retention": retention, "hook": hook,
       "audio": audio, "copyright": copyright, "habits": H.suggestions, "broll": broll}


def default_brain(store=None):
    return Brain(store, dict(ALL))
