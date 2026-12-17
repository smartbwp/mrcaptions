"""Caption data: a caption = {"s": start, "e": end, "words": [{"t": text, "s": start, "e": end}, ...]}.
Plain dicts so undo, save and load are just JSON."""
import copy
import re

PUNCT_END = tuple(".?!۔؟।॥,،;:")


def script_of(text):
    """'ar' for Urdu/Arabic/Persian script, 'hi' for Devanagari, 'latin' otherwise."""
    ar = hi = lat = 0
    for ch in text:
        o = ord(ch)
        if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F or 0xFB50 <= o <= 0xFEFF:
            ar += 1
        elif 0x0900 <= o <= 0x097F:
            hi += 1
        elif ch.isalpha():
            lat += 1
    if ar and ar >= hi and ar >= lat * 0.5:
        return "ar"
    if hi and hi >= lat * 0.5:
        return "hi"
    return "latin"


def is_rtl(text):
    return script_of(text) == "ar"


def text_of(c):
    return " ".join(w["t"] for w in c["words"])


def build_chunks(words, max_words=5, max_chars=36, max_gap=0.7, max_dur=5.0):
    """Group whisper words into on-screen captions."""
    caps, cur = [], []

    def flush():
        if cur:
            caps.append({"s": cur[0]["s"], "e": cur[-1]["e"], "words": list(cur)})
            cur.clear()

    for w in words:
        t = w["t"].strip()
        if not t:
            continue
        w = {"t": t, "s": float(w["s"]), "e": max(float(w["e"]), float(w["s"]) + 0.05)}
        prev = cur[-1] if cur else (caps[-1]["words"][-1] if caps else None)
        if prev is not None and re.match(r"^[,.]\d", t) and re.search(r"\d$", prev["t"]):
            # whisper splits numbers: "1" + ",000" -> "1,000" (one word, even across a caption break)
            prev["t"] += t
            prev["e"] = w["e"]
            if not cur:
                caps[-1]["e"] = w["e"]
            continue
        if cur:
            chars = len(" ".join(x["t"] for x in cur)) + 1 + len(t)
            if (len(cur) >= max_words or chars > max_chars or w["s"] - cur[-1]["e"] > max_gap
                    or w["e"] - cur[0]["s"] > max_dur or cur[-1]["t"].endswith(PUNCT_END)):
                flush()
        cur.append(w)
    flush()
    # small hold so captions do not flash off between words
    for a, b in zip(caps, caps[1:]):
        if b["s"] - a["e"] < 0.35:
            a["e"] = b["s"]
    return caps


def set_text(c, new_text):
    """Replace a caption's text; keep word timings when the word count is unchanged,
    otherwise spread the new words evenly over the caption."""
    toks = new_text.split()
    if not toks:
        return
    if len(toks) == len(c["words"]):
        for w, t in zip(c["words"], toks):
            w["t"] = t
        return
    dur = max(0.1, c["e"] - c["s"])
    weights = [max(1, len(t)) for t in toks]
    tot = float(sum(weights))
    s = c["s"]
    out = []
    for t, wt in zip(toks, weights):
        d = dur * wt / tot
        out.append({"t": t, "s": s, "e": s + d})
        s += d
    c["words"] = out


def retime(c, new_s, new_e):
    """Move/resize a caption, scaling its words with it."""
    new_e = max(new_e, new_s + 0.1)
    os_, oe = c["s"], c["e"]
    span = max(1e-6, oe - os_)
    k = (new_e - new_s) / span
    for w in c["words"]:
        w["s"] = new_s + (w["s"] - os_) * k
        w["e"] = new_s + (w["e"] - os_) * k
    c["s"], c["e"] = new_s, new_e


def delete_word(c, word_idx):
    """Delete a single word from caption c, preserving all unaffected word timestamps.
    Returns (word_s, word_e, word_text) of the removed word, or None if invalid."""
    ws = c.get("words") or []
    if not (0 <= word_idx < len(ws)):
        return None
    w = ws.pop(word_idx)
    ws_t, we_t, wt = float(w.get("s", c["s"])), float(w.get("e", c["e"])), str(w.get("t") or "").strip()
    if ws:
        c["s"] = float(ws[0]["s"])
        c["e"] = max(c["s"] + 0.05, float(ws[-1]["e"]))
    return (ws_t, we_t, wt)


def split_at(caps, i, t):
    c = caps[i]
    ws = c["words"]
    if len(ws) < 2:
        return False
    k = 1
    for j in range(1, len(ws)):
        if ws[j]["s"] <= t:
            k = j
    a = {"s": c["s"], "e": ws[k]["s"], "words": copy.deepcopy(ws[:k])}
    b = {"s": ws[k]["s"], "e": c["e"], "words": copy.deepcopy(ws[k:])}
    caps[i:i + 1] = [a, b]
    return True


def merge_next(caps, i):
    if i + 1 >= len(caps):
        return False
    a, b = caps[i], caps[i + 1]
    caps[i:i + 2] = [{"s": a["s"], "e": b["e"], "words": a["words"] + b["words"]}]
    return True


def at_time(caps, t):
    """Binary search active caption index at time t (O(log N) for 2-hour timelines)."""
    n = len(caps)
    if n == 0:
        return -1
    if n > 24:
        lo, hi = 0, n - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if caps[mid]["s"] <= t:
                lo = mid + 1
            else:
                hi = mid - 1
        start_i = max(0, hi - 3)
        end_i = min(n, hi + 2)
        for i in range(start_i, end_i):
            c = caps[i]
            if c["s"] <= t < c["e"]:
                return i
    for i, c in enumerate(caps):
        if c["s"] <= t < c["e"]:
            return i
    return -1


def _ts(t, sep=","):
    t = max(0.0, t)
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d%s%03d" % (h, m, s, sep, ms)


def to_srt(caps, upper=False):
    out = []
    for n, c in enumerate(caps, 1):
        txt = text_of(c)
        if upper and script_of(txt) == "latin":
            txt = txt.upper()
        if is_rtl(txt):
            txt = "‫" + txt + "‬"  # keep RTL order in players that need a hint
        out.append("%d\n%s --> %s\n%s\n" % (n, _ts(c["s"]), _ts(c["e"]), txt))
    return "\n".join(out)


def to_vtt(caps):
    out = ["WEBVTT\n"]
    for c in caps:
        out.append("%s --> %s\n%s\n" % (_ts(c["s"], "."), _ts(c["e"], "."), text_of(c)))
    return "\n".join(out)


def from_srt(text):
    """Import an existing SRT (words timed evenly)."""
    caps = []
    blocks = re.split(r"\n\s*\n", text.replace("\r", "").strip())
    rx = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
    for b in blocks:
        lines = b.split("\n")
        for k, ln in enumerate(lines):
            m = rx.search(ln)
            if m:
                g = [int(x) for x in m.groups()]
                s = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
                e = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
                txt = " ".join(lines[k + 1:]).replace("‫", "").replace("‬", "")
                txt = re.sub(r"<[^>]+>", "", txt).strip()
                if txt:
                    c = {"s": s, "e": e, "words": []}
                    set_text(c, txt)
                    caps.append(c)
                break
    return caps
