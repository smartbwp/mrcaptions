"""Sound effects: a built-in CC0 pack (assets/sfx, free in monetised videos, no credit needed), auto placement on
cuts / zoom punches / key words, and an optional Freesound search with the user's own free key (CC0 sounds only).

A sound effect on the timeline is an extra-audio clip (sequence.make_aclip) with "sfx": "auto" | "user"; the timeline
shows them on their own row under the audio track."""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from .paths import ASSETS, ROOT

PACK = os.path.join(ASSETS, "sfx")
SOUNDS = os.path.join(ROOT, "sounds")          # sounds downloaded from Freesound (updates keep this folder)
CATS = ["whoosh", "swoosh", "impact", "pop", "ding", "click", "riser", "glitch", "cash", "paper", "typing"]
FREESOUND_KEY_PAGE = "https://freesound.org/apiv2/apply"


def builtin():
    """[{"path", "cat", "name"}] of the built-in pack, by category."""
    out = []
    if not os.path.isdir(PACK):
        return out
    for f in sorted(os.listdir(PACK)):
        m = re.match(r"([a-z]+)-cc0-([a-z]+)-(\d+)\.wav$", f)
        if m:
            name = "%s %s" % (m.group(2).capitalize(), m.group(1))
            if m.group(3) != "01":
                name += " %d" % int(m.group(3))
            out.append({"path": os.path.join(PACK, f), "cat": m.group(1), "name": name})
    out.sort(key=lambda s: (CATS.index(s["cat"]) if s["cat"] in CATS else 99, s["name"]))
    return out


def pick(cat, n=0):
    """The n-th built-in sound of a category (cycles), or None."""
    xs = [s["path"] for s in builtin() if s["cat"] == cat]
    return xs[n % len(xs)] if xs else None


# ------------------------------------------------------------------ auto sound effects
SHORT_WHOOSH = ["whoosh-cc0-quick-01.wav", "whoosh-cc0-fast-01.wav", "whoosh-cc0-fast-02.wav",
                "whoosh-cc0-medium-01.wav", "whoosh-cc0-short-01.wav", "whoosh-cc0-low-01.wav"]
HITS = ["impact-cc0-hit-01.wav", "impact-cc0-punch-01.wav", "swoosh-cc0-fast-01.wav"]
POPS = ["pop-cc0-pop-01.wav", "pop-cc0-bubble-01.wav", "ding-cc0-ting-01.wav", "pop-cc0-plop-01.wav",
        "click-cc0-soft-01.wav"]
VOL = {"low": 0.35, "normal": 0.6, "high": 0.9}


def _f(name):
    p = os.path.join(PACK, name)
    return p if os.path.isfile(p) else None


def auto_plan(clips, caps, cuts=True, zooms=True, words=True, min_gap=0.5):
    """[(time, path, kind)]: a whoosh into every cut, a hit on every auto-zoom punch, a pop on key words / numbers
    (at most one every ~3 s). Never two sounds closer than min_gap."""
    from . import captools as CT
    from . import sequence as Q
    plan = []
    sts = Q.starts(clips)
    if cuts:
        for k in range(1, len(clips)):
            p = _f(SHORT_WHOOSH[k % len(SHORT_WHOOSH)])
            if p:
                plan.append((max(0.0, sts[k] - 0.22), p, "cut"))  # the whoosh peaks right on the cut
    if zooms:
        n = 0
        for i, c in enumerate(clips):
            for a, _b in Q.punches_local(c):
                p = _f(HITS[n % len(HITS)])
                n += 1
                if p:
                    plan.append((sts[i] + a, p, "zoom"))
    if words:
        last, n = -1e9, 0
        for cap in caps or ():
            for w in cap.get("words") or ():
                t = w["t"]
                if CT.is_emoji(t) or not (w.get("kw") or CT.is_keyword(t)):
                    continue
                if w["s"] - last < 3.0:
                    continue
                p = _f(POPS[n % len(POPS)])
                n += 1
                if p:
                    plan.append((w["s"], p, "word"))
                    last = w["s"]
    plan.sort()
    rank = {"cut": 0, "zoom": 1, "word": 2}
    out = []
    for t, p, kind in plan:
        if out and t - out[-1][0] < min_gap:
            if rank[kind] < rank[out[-1][2]]:
                out[-1] = (t, p, kind)
            continue
        out.append((t, p, kind))
    end = Q.main_total(clips)
    return [x for x in out if x[0] < end - 0.1]


# ------------------------------------------------------------------ Freesound (the user's own free key)
class KeyError_(Exception):
    pass


def search_freesound(key, q, page=1):
    """CC0 sounds only (free in monetised videos, no credit needed). Returns (items, has_more)."""
    p = {"query": q[:100], "page": page, "page_size": 30, "token": key,
         "filter": 'license:"Creative Commons 0" duration:[0 TO 30]',
         "fields": "id,name,username,duration,previews,url,license"}
    url = "https://freesound.org/apiv2/search/text/?" + urllib.parse.urlencode(p)
    req = urllib.request.Request(url, headers={"User-Agent": "MrCaptions"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            js = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403):
            raise KeyError_("Freesound did not accept this key")
        if e.code == 429:
            raise RuntimeError("Freesound: too many searches right now - wait a minute")
        raise
    out = []
    for s in js.get("results") or []:
        pv = s.get("previews") or {}
        u = pv.get("preview-hq-mp3") or pv.get("preview-lq-mp3")
        if not u:
            continue
        out.append({"source": "freesound", "id": s["id"], "name": s.get("name") or str(s["id"]),
                    "by": s.get("username") or "", "duration": float(s.get("duration") or 0),
                    "preview": u, "page": s.get("url") or ""})
    return out, bool(js.get("next"))


def local_path(item):
    safe = re.sub(r"[^\w\-]+", "_", item["name"])[:40].strip("_") or "sound"
    return os.path.join(SOUNDS, "freesound_%s_%s.mp3" % (item["id"], safe))


def download(item):
    out = local_path(item)
    if os.path.isfile(out):
        return out
    os.makedirs(SOUNDS, exist_ok=True)
    req = urllib.request.Request(item["preview"], headers={"User-Agent": "MrCaptions"})
    tmp = out + ".part"
    with urllib.request.urlopen(req, timeout=30) as r, open(tmp, "wb") as f:
        f.write(r.read())
    os.replace(tmp, out)
    try:  # a source trail (CC0: credit is optional)
        with open(os.path.join(SOUNDS, "CREDITS.txt"), "a", encoding="utf-8") as f:
            f.write("%s  -  %s by %s on Freesound (CC0)  -  %s\n" % (os.path.basename(out), item["name"],
                                                                     item["by"], item["page"]))
    except OSError:
        pass
    return out
