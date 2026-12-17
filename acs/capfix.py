"""Auto-fix captions (Urdu, Hindi, Roman Urdu, English): fast offline dictionary + optional free Groq / Gemini API."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

# Common Whisper phonetic/script mistakes in Urdu & Hindi (whole-word / safe regex pairs)
_URDU_MAP = (
    ("\u064a", "\u06cc"),  # Arabic Yeh -> Urdu Yeh
    ("\u0643", "\u06a9"),  # Arabic Kaf -> Urdu Kaf
    ("\u0629", "\u06c3"),  # Teh Marbuta -> Urdu Heh Goal
    ("مین ", "میں "),
    ("نہی ", "نہیں "),
    ("کیوں کہ", "کیونکہ"),
    ("اس لیئے", "اس لیے"),
    ("ہو گا", "ہوگا"),
    ("ہو گی", "ہوگی"),
    ("ہو گے", "ہوگے"),
    ("کر نا", "کرنا"),
    ("جا نا", "جانا"),
    ("رہ نا", "رہنا"),
)

_HINDI_MAP = (
    ("मे ", "में "),
    ("नही ", "नहीं "),
    ("क्यों की", "क्योंकि"),
    ("क्यूंकि", "क्योंकि"),
    ("इस लिए", "इसलिए"),
    ("हो गा", "होगा"),
    ("हो गी", "होगी"),
)


def _cap_text(c):
    ws = c.get("words") or []
    if ws:
        return " ".join(w.get("t", w.get("text", "")) for w in ws)
    return (c.get("text") or c.get("t") or "").strip()


def _apply_words(cap, new_text):
    """Map corrected line text back onto cap['words'] while keeping word-level timestamps synced."""
    new_words = [w for w in re.split(r"\s+", (new_text or "").strip()) if w]
    old = cap.get("words") or []
    if not new_words:
        return
    if not old:
        cap["words"] = [{"t": w, "s": cap["s"], "e": cap["e"]} for w in new_words]
        return
    if len(new_words) == len(old):
        for w, nw in zip(old, new_words):
            w["t" if "t" in w or "text" not in w else "text"] = nw
        return
    s0, e0 = float(old[0].get("s", cap["s"])), float(old[-1].get("e", cap["e"]))
    span = max(0.05, e0 - s0)
    step = span / len(new_words)
    cap["words"] = [{"t": nw, "s": round(s0 + i * step, 3), "e": round(s0 + (i + 1) * step, 3)}
                    for i, nw in enumerate(new_words)]


def offline_fix(caps, lang="auto"):
    """Fast 100% offline cleanup for common Whisper Urdu/Hindi/English caption errors."""
    out = []
    changed = 0
    for c in caps:
        nc = dict(c, words=[dict(w) for w in (c.get("words") or [])])
        txt = _cap_text(nc)
        orig = txt
        if lang in ("ur", "auto", "roman"):
            for a, b in _URDU_MAP:
                txt = txt.replace(a, b)
        if lang in ("hi", "auto"):
            for a, b in _HINDI_MAP:
                txt = txt.replace(a, b)
        txt = re.sub(r"\s+([,.!?،؟])", r"\1", txt)
        txt = re.sub(r"\s{2,}", " ", txt).strip()
        if txt != orig:
            _apply_words(nc, txt)
            changed += 1
        out.append(nc)
    return out, changed


def _call_groq(prompt_text, api_key):
    url = "https://api.groq.com/openai/v1/chat/completions"
    body = json.dumps({
        "model": "llama-3.3-70b-versatile",
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": "Fix spelling, grammar, punctuation, and script errors in these video subtitle lines "
             "in whatever language they are written (English, Urdu, Hindi, Arabic, Spanish, etc.). Keep the exact '[index] text' format and line count. "
             "Do not translate or add commentary."},
            {"role": "user", "content": prompt_text},
        ],
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + api_key.strip(),
        "User-Agent": "MrCaptions/1.2",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


def _gemini_models(api_key):
    """Discover available text Gemini models supporting generateContent when static fallbacks 404/429."""
    url = "https://generativelanguage.googleapis.com/v1beta/models?key=" + urllib.parse.quote(api_key.strip(), safe="")
    req = urllib.request.Request(url, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    skip = ("-tts", "tts-", "-image", "image-", "embedding", "aqa", "imagen", "veo", "lyria", "robotics", "computer-use", "deep-research")
    out = []
    for m in data.get("models") or []:
        if "generateContent" in (m.get("supportedGenerationMethods") or []):
            name = (m.get("name") or "").replace("models/", "")
            low = name.lower()
            if "gemini" in low and not any(s in low for s in skip):
                out.append(name)
    out.sort(key=lambda n: (0 if "flash" in n.lower() else 1, n))
    return out


def _call_gemini(prompt_text, api_key):
    key = urllib.parse.quote(api_key.strip(), safe="")
    body = json.dumps({
        "contents": [{"parts": [{"text": (
            "Fix spelling, script, and grammar mistakes in these video subtitle lines "
            "(especially Urdu, Hindi, Roman Urdu, and English). Keep the exact '[index] text' format and line count. "
            "Do not translate or add commentary.\n\n" + prompt_text)}]}],
        "generationConfig": {"temperature": 0.1},
    }).encode("utf-8")

    candidates = [
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-flash-latest",
        "gemini-flash-lite-latest",
        "gemini-3-flash-preview",
        "gemini-2.0-flash",
        "gemini-1.5-flash",
    ]
    tried = set()
    last_err = None

    def _try_model(model_name, to=20):
        nonlocal last_err
        tried.add(model_name)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={key}"
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=to) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except urllib.error.HTTPError as e:
            msg = ""
            try:
                err_j = json.loads(e.read().decode("utf-8", "ignore"))
                msg = (err_j.get("error") or {}).get("message") or ""
            except Exception:
                pass
            if e.code in (400, 404, 429, 500, 502, 503, 504):
                last_err = RuntimeError(f"Gemini HTTP {e.code}: {msg or e.reason}")
                return None
            raise RuntimeError(f"Gemini HTTP {e.code}: {msg or e.reason}") from e
        except TimeoutError as e:
            last_err = e
            return None

    for m in candidates:
        res = _try_model(m)
        if res is not None:
            return res

    # Fallback: query the API's active model list in case static aliases returned 404/429
    try:
        dyn = _gemini_models(api_key)
    except Exception:
        dyn = []
    extra = 0
    for m in dyn:
        if m in tried:
            continue
        res = _try_model(m, to=15)
        if res is not None:
            return res
        extra += 1
        if extra >= 4:
            break

    raise (last_err or RuntimeError("Gemini request failed (404/429)"))


def ai_fix(caps, lang="auto", provider="offline", api_key="", progress_cb=None, cancel=None):
    """Fix captions using offline rules first, and optionally a free Groq / Gemini API pass."""
    if cancel is not None and cancel.is_set():
        raise RuntimeError("Cancelled")
    out, changed = offline_fix(caps, lang)
    if provider == "offline" or not (api_key or "").strip() or not out:
        if progress_cb:
            progress_cb(len(out), len(out))
        return out, changed
    # process in batches of 40 lines to stay fast & within free-tier token limits
    total = len(out)
    for start in range(0, total, 40):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("Cancelled")
        if progress_cb:
            progress_cb(start, total)
        chunk = out[start:start + 40]
        lines = ["[%d] %s" % (i, _cap_text(c)) for i, c in enumerate(chunk)]
        prompt_text = "\n".join(lines)
        reply = _call_groq(prompt_text, api_key) if provider == "groq" else _call_gemini(prompt_text, api_key)
        for line in reply.splitlines():
            m = re.match(r"^\s*\[(\d+)\]\s*(.+)$", line)
            if m:
                idx = int(m.group(1))
                if 0 <= idx < len(chunk):
                    old_t = _cap_text(chunk[idx])
                    new_t = m.group(2).strip()
                    if new_t and new_t != old_t:
                        _apply_words(chunk[idx], new_t)
                        changed += 1
        if progress_cb:
            progress_cb(min(start + len(chunk), total), total)
    return out, changed
