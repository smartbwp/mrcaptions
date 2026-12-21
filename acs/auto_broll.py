"""Intelligent Auto B-Roll engine:
1. Analyzes selected captions or timeline caption segments to extract clean visual keywords.
2. Searches local SQLite B-Roll library first (MY B-ROLL + already-downloaded stock).
3. Searches Pixabay and Pexels when local match is missing, downloads into user B-Roll folder, and registers in SQLite.
4. Returns timed non-overlapping placements ready to insert onto the B-roll timeline track."""
import hashlib
import logging
import os
import re
import threading
from urllib.parse import quote

import requests
from PySide6.QtCore import QThread, Signal

from . import broll_library as BL, broll_query as BQ, stock

_LOG = logging.getLogger("mrcaptions.auto_broll")
_HTTP_TIMEOUT = 10
_WIKI_UA = {"User-Agent": "AutoBRollEditor/1.0 (https://saeedai.com/mr-captions)"}
_DL_UA = {"User-Agent": "AutoBRollEditor/1.0 (compatible; MrCaptions/1.3)"}
_WIKI_BY_SCRIPT = {"ur": "ur", "hi": "hi", "ar": "ar"}

STOPWORDS = BQ.EN_STOP | BQ.ROMAN_STOP  # kept for older callers; keywords now come from broll_query


def extract_keywords(text, max_k=4):
    """Picture keywords of a transcript segment in its own language (English, Roman Urdu / Hindi, Urdu or
    Hindi script). Common Urdu / Hindi nouns come back in English so every search site understands them."""
    return BQ.keywords(text, max_k=max_k)


def build_search_queries(text, topic=None):
    """Ordered queries for one segment: its 3 strongest keywords together, then 2, then each of the top 2 alone.
    With `topic` (the whole video's subject, from brain.topic.core_topic) a vague sentence word is searched together
    with the video's subject ("bank" in a river video -> "bank river").
    Returns ([], []) when the segment has nothing to picture (only glue words), so nothing unrelated is searched."""
    if topic and topic.get("words"):
        from .brain import topic as BT
        return BT.queries_for(text, topic, fill_vague=False)
    kws = extract_keywords(text, max_k=5)
    if not kws:
        return [], []
    queries = []
    if len(kws) >= 3:
        queries.append(" ".join(kws[:3]))
    if len(kws) >= 2:
        queries.append(" ".join(kws[:2]))
    queries.append(kws[0])
    if len(kws) >= 2:
        queries.append(kws[1])
    uniq = []
    for q in queries:
        qn = q.strip().lower()
        if qn and qn not in uniq:
            uniq.append(qn)
    return uniq, kws


def _cap_text(c):
    txt = (c.get("text") or "").strip()
    if not txt and c.get("words"):
        txt = " ".join(str(w.get("t", "")).strip() for w in c["words"] if str(w.get("t", "")).strip())
    return txt


def build_visual_segments(caps=None, raw_words=None, selected_idx=-1, min_dur=2.8, target_dur=4.8,
                          max_dur=7.0, max_slots=0, timeline_end=0.0, fill_gaps=True):
    """Convert existing Caption Generator data (`caps` or `raw_words`) into coherent timed visual segments.
    Never re-transcribes audio; preserves exact start/end timestamps from the single transcript source of truth.
    When `max_slots` <= 0 (default), covers 100% of the video without truncating halfway."""
    caps = caps or []
    if 0 <= selected_idx < len(caps):
        c = caps[selected_idx]
        s, e = float(c.get("s", 0.0)), float(c.get("e", 0.0))
        return [{"s": s, "e": max(s + 0.5, e), "text": _cap_text(c), "words": list(c.get("words") or [])}]

    source_items = []
    if caps:
        for c in caps:
            s, e = float(c.get("s", 0.0)), float(c.get("e", 0.0))
            txt = _cap_text(c)
            if e > s and txt:
                source_items.append({"s": s, "e": e, "text": txt, "words": list(c.get("words") or [])})
    elif raw_words:
        for w in raw_words:
            s, e = float(w.get("s", 0.0)), float(w.get("e", 0.0))
            t = str(w.get("t", "")).strip()
            if e > s and t:
                source_items.append({"s": s, "e": e, "text": t, "words": [w]})

    if not source_items:
        return []

    # If a finite max_slots cap is set on a long video, scale segment duration proportionally
    # so segments cover 0%..100% of the full video instead of stopping at 50% and looping the last clip.
    total_span = max(float(timeline_end or 0.0), float(source_items[-1]["e"]) - float(source_items[0]["s"]))
    eff_min = float(min_dur)
    eff_target = float(target_dur)
    eff_max = float(max_dur)
    if max_slots and max_slots > 0 and total_span > max_slots * eff_target:
        eff_target = max(eff_target, total_span / float(max_slots))
        eff_min = max(eff_min, eff_target * 0.65)
        eff_max = max(eff_max, eff_target * 1.35)

    segments = []
    cur = None
    for item in source_items:
        if cur is None:
            cur = {"s": item["s"], "e": item["e"], "texts": [item["text"]], "words": list(item["words"])}
            continue
        gap = item["s"] - cur["e"]
        cur_dur = cur["e"] - cur["s"]
        next_dur = item["e"] - cur["s"]
        ends_sentence = cur["texts"][-1].rstrip().endswith((".", "!", "?", "۔"))
        should_split = (
            gap > 1.2
            or next_dur > eff_max
            or (cur_dur >= eff_min and ends_sentence)
            or cur_dur >= eff_target
        )
        if should_split:
            segments.append({
                "s": cur["s"],
                "e": cur["e"],
                "text": " ".join(cur["texts"]).strip(),
                "words": cur["words"],
            })
            if max_slots and max_slots > 0 and len(segments) >= max_slots:
                cur = None
                break
            cur = {"s": item["s"], "e": item["e"], "texts": [item["text"]], "words": list(item["words"])}
        else:
            cur["e"] = item["e"]
            cur["texts"].append(item["text"])
            cur["words"].extend(item["words"])

    if cur is not None and (not max_slots or max_slots <= 0 or len(segments) < max_slots):
        segments.append({
            "s": cur["s"],
            "e": cur["e"],
            "text": " ".join(cur["texts"]).strip(),
            "words": cur["words"],
        })
    if fill_gaps and selected_idx < 0 and segments:
        if 0.0 < float(segments[0]["s"]) <= 3.0:
            segments[0]["s"] = 0.0
        for i in range(len(segments) - 1):
            nxt_s = float(segments[i + 1]["s"])
            if float(segments[i]["e"]) < nxt_s:
                segments[i]["e"] = nxt_s
        # Only close a small trailing gap at the end of the video (never stretch 1 clip across half the video)
        if timeline_end and 0.05 < (float(timeline_end) - float(segments[-1]["e"])) <= max(12.0, eff_max * 2.0):
            segments[-1]["e"] = float(timeline_end)
    return segments


def select_target_captions(caps, selected_idx=-1, min_gap=3.5, max_slots=12):
    """Backward-compatible wrapper returning visual segments derived from `caps`."""
    return build_visual_segments(caps=caps, selected_idx=selected_idx, min_dur=min_gap, max_slots=max_slots)


def _cache_folder(root=""):
    base = root or stock.get_broll_root()
    out = os.path.join(base, "fallback_cache")
    os.makedirs(out, exist_ok=True)
    return out


_NSFW_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"nsfw|18\+|xxx|porn|porno|pornography|hentai|erotic|erotica|nudity|nude|naked|"
    r"topless|sex|sexual|sexy|lingerie|bikini\s*model|onlyfans|playboy|penthouse|"
    r"xvideos|pornhub|xnxx|xhamster|redtube|youporn|brazzers|chaturbate|camgirl|"
    r"stripper|striptease|fetish|bdsm|boobs|breasts|nipple|genital|penis|vagina|asshole"
    r")(?:$|[^a-z0-9])",
    re.IGNORECASE,
)


def _is_nsfw_text(*parts) -> bool:
    """Return True if any metadata string (title, URL, subject, tag, keyword) contains 18+/NSFW terms."""
    for part in parts:
        if not part:
            continue
        if isinstance(part, (list, tuple, set)):
            if _is_nsfw_text(*part):
                return True
            continue
        if _NSFW_RE.search(str(part)):
            return True
    return False


def _search_internet_archive(keyword, timeout=_HTTP_TIMEOUT, cancel=None):
    """Layer 3 (No API key): Internet Archive movies search -> list of candidate MP4 URLs."""
    if cancel is not None and cancel.is_set():
        return []
    if _is_nsfw_text(keyword):
        return []
    out = []
    try:
        resp = requests.get(
            "https://archive.org/advancedsearch.php",
            params={
                "q": f"{keyword} AND mediatype:(movies) AND -collection:(erotica OR adult OR nsfw OR xxx)",
                "fl[]": ["identifier", "title", "subject"],
                "rows": 4,
                "output": "json",
            },
            headers=_DL_UA,
            timeout=timeout,
        )
        if resp.status_code != 200:
            return []
        docs = ((resp.json() or {}).get("response") or {}).get("docs") or []
    except Exception:
        return []

    for doc in docs:
        if cancel is not None and cancel.is_set():
            break
        ident = str(doc.get("identifier") or "").strip()
        if not ident or _is_nsfw_text(ident, doc.get("title"), doc.get("subject")):
            continue
        try:
            mresp = requests.get(
                f"https://archive.org/metadata/{quote(ident)}/files",
                headers=_DL_UA,
                timeout=timeout,
            )
            if mresp.status_code != 200:
                continue
            files = (mresp.json() or {}).get("result") or []
        except Exception:
            continue
        mp4s = []
        for f in files:
            name = str(f.get("name") or "")
            if not name.lower().endswith(".mp4"):
                continue
            try:
                sz = int(f.get("size") or 0)
            except Exception:
                sz = 0
            # Skip tiny stubs (<20KB) and huge multi-hundred-MB raw files (>150MB) when possible
            if 0 < sz < 20_000:
                continue
            mp4s.append((sz if sz > 0 else 50_000_000, name))
        if not mp4s:
            continue
        # Prefer smaller web-ready MP4s first
        mp4s.sort(key=lambda x: x[0])
        for sz, fname in mp4s[:2]:
            if sz > 150_000_000 and len(mp4s) > 1:
                continue
            url = f"https://archive.org/download/{quote(ident)}/{quote(fname)}"
            out.append({
                "source": "internet_archive",
                "type": "video",
                "url": url,
                "id": f"{ident}/{fname}",
                "title": ident,
                "page": f"https://archive.org/details/{quote(ident)}",
            })
    return out


def _search_wikimedia_commons(keyword, timeout=_HTTP_TIMEOUT, cancel=None):
    """Layer 4 (No API key): Wikimedia Commons image search (strictly JPEG/PNG, custom User-Agent)."""
    if cancel is not None and cancel.is_set():
        return []
    try:
        resp = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": keyword,
                "gsrnamespace": 6,
                "gsrlimit": 5,
                "prop": "imageinfo",
                "iiprop": "url|mime",
                "format": "json",
            },
            headers=_WIKI_UA,
            timeout=timeout,
        )
        if resp.status_code != 200:
            return []
        pages = ((resp.json() or {}).get("query") or {}).get("pages") or {}
    except Exception:
        return []

    out = []
    for pid, page in pages.items():
        if cancel is not None and cancel.is_set():
            break
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        mime = str(info.get("mime") or "").lower().strip()
        url = str(info.get("url") or "").strip()
        if mime not in ("image/jpeg", "image/png") or not url.startswith(("http://", "https://")):
            continue
        low = url.lower()
        if any(low.endswith(bad) for bad in (".svg", ".pdf", ".tiff", ".tif", ".webp", ".gif")):
            continue
        if _is_nsfw_text(page.get("title"), url):
            continue
        out.append({
            "source": "wikimedia",
            "type": "image",
            "url": url,
            "id": str(pid),
            "title": str(page.get("title") or keyword),
            "mime": mime,
            "page": f"https://commons.wikimedia.org/?curid={pid}",
        })
    return out


def _search_wikipedia_images(keyword, timeout=_HTTP_TIMEOUT, cancel=None):
    """Layer 4A (No API key): Wikipedia PageImages API — exact real historical, war, person & place photos (1280px).
    Searches the Wikipedia of the keyword's script (Urdu / Hindi / Arabic), English otherwise."""
    if (cancel is not None and cancel.is_set()) or _is_nsfw_text(keyword):
        return []
    wiki = _WIKI_BY_SCRIPT.get(BQ.script_lang(keyword), "en")
    try:
        resp = requests.get(
            f"https://{wiki}.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": keyword,
                "gsrlimit": 6,
                "prop": "pageimages",
                "piprop": "thumbnail",
                "pithumbsize": 1280,
                "format": "json",
            },
            headers=_WIKI_UA,
            timeout=timeout,
        )
        if resp.status_code != 200:
            return []
        j = resp.json() or {}
    except Exception:
        return []
    pages = (j.get("query") or {}).get("pages") or {}
    out = []
    for pid, p in sorted(pages.items(), key=lambda kv: int((kv[1] or {}).get("index", 999))):
        if cancel is not None and cancel.is_set():
            break
        thumb = (p.get("thumbnail") or {})
        img_url = str(thumb.get("source") or "").strip()
        if not img_url.startswith(("http://", "https://")):
            continue
        low = img_url.lower().split("?")[0]
        if ".svg" in low or low.endswith((".pdf", ".tif", ".tiff")):
            continue
        title = str(p.get("title") or keyword)
        if _is_nsfw_text(title, img_url):
            continue
        out.append({
            "source": "wikimedia",
            "type": "image",
            "url": img_url,
            "id": f"wp_{pid}",
            "title": title,
            "page": f"https://{wiki}.wikipedia.org/?curid={pid}",
        })
    return out


def _search_openverse_images(keyword, timeout=_HTTP_TIMEOUT, cancel=None, orientation=""):
    """Layer 4B (No API key): Openverse API — Creative Commons & Public Domain HD photos (war, history, documentary)."""
    if (cancel is not None and cancel.is_set()) or _is_nsfw_text(keyword):
        return []
    try:
        params = {"q": keyword, "page_size": 10, "mature": "false"}
        if orientation == "landscape":
            params["aspect_ratio"] = "wide"
        elif orientation == "portrait":
            params["aspect_ratio"] = "tall"
        resp = requests.get(
            "https://api.openverse.org/v1/images/",
            params=params,
            headers=_WIKI_UA,
            timeout=timeout,
        )
        if resp.status_code != 200:
            return []
        j = resp.json() or {}
    except Exception:
        return []
    out = []
    for idx, item in enumerate((j or {}).get("results") or []):
        if cancel is not None and cancel.is_set():
            break
        img_url = str(item.get("url") or "").strip()
        if not img_url.startswith(("http://", "https://")):
            continue
        low = img_url.lower().split("?")[0]
        if any(low.endswith(bad) for bad in (".svg", ".pdf", ".tiff", ".tif", ".gif")):
            continue
        title = str(item.get("title") or keyword)
        if _is_nsfw_text(title, img_url, item.get("foreign_landing_url")):
            continue
        out.append({
            "source": "web_fallback",
            "type": "image",
            "url": img_url,
            "id": str(item.get("id") or hashlib.sha1(img_url.encode("utf-8", "ignore")).hexdigest()[:12]) + f"_{idx}",
            "title": title,
            "page": str(item.get("foreign_landing_url") or ""),
            "w": int(item.get("width") or 0),
            "h": int(item.get("height") or 0),
        })
    return out


def _search_web_fallback(keyword, timeout=_HTTP_TIMEOUT, cancel=None, orientation=""):
    """Layer 5 (No API key): Openverse HD CC/PD web photos + Wikipedia PageImages (reliable replacement for ddgs)."""
    out = _search_openverse_images(keyword, timeout=timeout, cancel=cancel, orientation=orientation)
    if not out:
        out = _search_wikipedia_images(keyword, timeout=timeout, cancel=cancel)
    return out


def _valid_downloaded_file(path, media_type):
    if not path or not os.path.isfile(path):
        return False
    try:
        sz = os.path.getsize(path)
        if sz < 1024:
            return False
        with open(path, "rb") as f:
            head = f.read(32)
        if media_type == "image":
            # Valid JPEG, PNG, or WebP header (reject HTML error pages)
            if head.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF")):
                return True
            return False
        # Video: reject obvious HTML/XML responses
        low = head.lstrip().lower()
        if low.startswith((b"<!doctype", b"<html", b"<?xml")):
            return False
        return True
    except Exception:
        return False


def download_and_verify_asset(url, media_type, cache_dir, source, keyword, timeout=_HTTP_TIMEOUT, cancel=None):
    """Download URL to local cache, verify HTTP 200 and non-empty valid file. Returns local path or None."""
    if not url or (cancel is not None and cancel.is_set()):
        return None
    os.makedirs(cache_dir, exist_ok=True)
    hkey = hashlib.sha1(f"{source}:{url}".encode("utf-8", "ignore")).hexdigest()[:14]
    slug = re.sub(r"[^a-z0-9]+", "_", (keyword or "clip").lower()).strip("_")[:24] or "clip"
    ext = ".mp4" if media_type == "video" else (".png" if ".png" in url.lower().split("?")[0] else ".jpg")
    dest = os.path.join(cache_dir, f"{source}_{slug}_{hkey}{ext}")
    if _valid_downloaded_file(dest, media_type):
        return dest
    tmp = dest + ".part"
    headers = _WIKI_UA if source == "wikimedia" else _DL_UA
    max_bytes = 35 * 1024 * 1024 if media_type == "video" else 20 * 1024 * 1024
    import time as _t
    deadline = _t.monotonic() + (18.0 if media_type == "video" else 12.0)
    try:
        with requests.get(url, headers=headers, stream=True, timeout=timeout, allow_redirects=True) as r:
            if r.status_code != 200:
                return None
            ctype = (r.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype or "application/json" in ctype:
                return None
            total = 0
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    if (cancel is not None and cancel.is_set()) or _t.monotonic() > deadline:
                        return None
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        return None
                    f.write(chunk)
        if not _valid_downloaded_file(tmp, media_type):
            try:
                os.remove(tmp)
            except OSError:
                pass
            return None
        os.replace(tmp, dest)
        return dest
    except Exception:
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return None


def _search_web_images_ddgs(keyword, timeout=_HTTP_TIMEOUT, cancel=None, orientation=""):
    """Layer 5 (No API key): Live Web Image Search via ddgs (Google/Bing/DDG web images)."""
    if (cancel is not None and cancel.is_set()) or _is_nsfw_text(keyword):
        return []
    try:
        from ddgs import DDGS
        out = []
        # English keywords: US-English results; other scripts: no region. Never the PC's own country, which
        # filled documentaries with unrelated local pictures.
        ddgs_kw = {"max_results": 10, "safesearch": "moderate",
                   "region": "us-en" if BQ.script_lang(keyword) == "latin" else "wt-wt"}
        if orientation == "landscape":
            ddgs_kw["layout"] = "Wide"
        elif orientation == "portrait":
            ddgs_kw["layout"] = "Tall"
        with DDGS() as ddgs:
            for idx, item in enumerate(ddgs.images(keyword, **ddgs_kw) or []):
                if cancel is not None and cancel.is_set():
                    break
                img_url = str(item.get("image") or "").strip()
                if not img_url.startswith(("http://", "https://")):
                    continue
                low = img_url.lower().split("?")[0]
                if any(low.endswith(bad) for bad in (".svg", ".pdf", ".tif", ".tiff", ".gif")):
                    continue
                title = str(item.get("title") or keyword)
                if _is_nsfw_text(title, img_url, item.get("url")):
                    continue
                iw = int(item.get("width") or 0)
                ih = int(item.get("height") or 0)
                if orientation == "landscape" and iw > 0 and ih > 0 and ih > iw * 1.05:
                    continue
                if orientation == "portrait" and iw > 0 and ih > 0 and iw > ih * 1.05:
                    continue
                out.append({
                    "source": "web_images",
                    "type": "image",
                    "url": img_url,
                    "id": f"web_{idx}_{abs(hash(img_url)) % 999999}",
                    "title": title,
                    "page": str(item.get("url") or ""),
                    "w": iw,
                    "h": ih,
                })
        return out
    except Exception:
        return []


def _bing_results(html):
    """(image url, title, page url) for each result of a Bing Images page (its `m` JSON), or bare URLs as fallback."""
    import html as _html
    import json as _json
    out = []
    for raw in re.findall(r'\bm="(\{[^"]*?\})"', html or ""):
        try:
            d = _json.loads(_html.unescape(raw))
        except Exception:
            continue
        u = str(d.get("murl") or "").strip()
        if u.startswith(("http://", "https://")):
            out.append((u, str(d.get("t") or d.get("desc") or ""), str(d.get("purl") or "")))
    if not out:
        out = [(u, "", "") for u in re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;', html or "")]
    return out


def _search_bing_images(keyword, timeout=_HTTP_TIMEOUT, cancel=None, orientation=""):
    """Layer 5B (No API key): Fast Bing Web HD Image Search — finds any real-world person, brand, news, war, or topic."""
    if (cancel is not None and cancel.is_set()) or _is_nsfw_text(keyword):
        return []
    try:
        params = {"q": keyword, "first": 1}
        if BQ.script_lang(keyword) == "latin":
            # A fixed market: without it Bing localises results to the PC's country (Pakistan -> Pakistani pictures)
            params.update({"mkt": "en-US", "setlang": "en", "cc": "US"})
        if orientation == "landscape":
            params["qft"] = "+filterui:aspect-wide"
        elif orientation == "portrait":
            params["qft"] = "+filterui:aspect-tall"
        resp = requests.get(
            "https://www.bing.com/images/search",
            params=params,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            return []
        out = []
        for idx, (img_url, title, page) in enumerate(_bing_results(resp.text)[:12]):
            if cancel is not None and cancel.is_set():
                break
            low = img_url.lower().split("?")[0]
            if any(low.endswith(bad) for bad in (".svg", ".pdf", ".tif", ".tiff", ".gif", ".webp")):
                continue
            if _is_nsfw_text(keyword, img_url, title, page):
                continue
            out.append({
                "source": "bing_images",
                "type": "image",
                "url": img_url,
                "id": f"bing_{hashlib.sha1(img_url.encode('utf-8', 'ignore')).hexdigest()[:12]}",
                "title": title,
                "page": page,
            })
        return out
    except Exception:
        return []


_PIXABAY_CACHE = {}  # Pixabay asks API users to cache searches for 24 hours
_PIXABAY_TTL = 24 * 3600


def _search_pexels_photos(keyword, key="", timeout=_HTTP_TIMEOUT, cancel=None, orientation=""):
    """Pexels photos (free with the same Pexels key as videos). Credit: photographer + Pexels page."""
    if not key or (cancel is not None and cancel.is_set()) or _is_nsfw_text(keyword):
        return []
    try:
        params = {"query": keyword, "per_page": 15}
        if orientation in ("landscape", "portrait"):
            params["orientation"] = orientation
        resp = requests.get("https://api.pexels.com/v1/search", params=params,
                            headers={"Authorization": key, **_DL_UA}, timeout=timeout)
        if resp.status_code != 200:
            return []
        photos = (resp.json() or {}).get("photos") or []
    except Exception:
        return []
    out = []
    for ph in photos:
        src = ph.get("src") or {}
        url = str(src.get("large2x") or src.get("large") or src.get("original") or "")
        if not url.startswith(("http://", "https://")):
            continue
        alt = str(ph.get("alt") or "")
        if _is_nsfw_text(alt, ph.get("url")):
            continue
        out.append({
            "source": "pexels", "type": "image", "url": url, "id": f"pxp_{ph.get('id')}",
            "title": alt or keyword, "page": str(ph.get("url") or ""), "by": str(ph.get("photographer") or ""),
            "w": int(ph.get("width") or 0), "h": int(ph.get("height") or 0),
        })
    return out


def _search_pixabay_photos(keyword, key="", timeout=_HTTP_TIMEOUT, cancel=None, orientation=""):
    """Pixabay photos (free with the same Pixabay key as videos). Results cached 24 h as Pixabay's API rules ask."""
    if not key or (cancel is not None and cancel.is_set()) or _is_nsfw_text(keyword):
        return []
    import time as _t
    ck = (keyword.lower(), orientation)
    hit = _PIXABAY_CACHE.get(ck)
    if hit and _t.time() - hit[0] < _PIXABAY_TTL:
        return [dict(c) for c in hit[1]]
    try:
        params = {"key": key, "q": keyword[:100], "image_type": "photo", "safesearch": "true", "per_page": 20}
        if orientation == "landscape":
            params["orientation"] = "horizontal"
        elif orientation == "portrait":
            params["orientation"] = "vertical"
        resp = requests.get("https://pixabay.com/api/", params=params, headers=_DL_UA, timeout=timeout)
        if resp.status_code != 200:
            return []
        hits = (resp.json() or {}).get("hits") or []
    except Exception:
        return []
    out = []
    for h in hits:
        url = str(h.get("largeImageURL") or h.get("webformatURL") or "")
        if not url.startswith(("http://", "https://")) or _is_nsfw_text(h.get("tags"), h.get("pageURL")):
            continue
        out.append({
            "source": "pixabay", "type": "image", "url": url, "id": f"pbp_{h.get('id')}",
            "title": str(h.get("tags") or keyword), "page": str(h.get("pageURL") or ""), "by": str(h.get("user") or ""),
            "w": int(h.get("imageWidth") or 0), "h": int(h.get("imageHeight") or 0),
        })
    _PIXABAY_CACHE[ck] = (_t.time(), [dict(c) for c in out])
    return out


def _search_nasa_images(keyword, timeout=_HTTP_TIMEOUT, cancel=None, orientation=""):
    """NASA Image and Video Library (no key; NASA media is generally free to use, credit "NASA", no endorsement).
    Space, Earth-from-orbit, aviation and science photos."""
    if (cancel is not None and cancel.is_set()) or _is_nsfw_text(keyword) or BQ.script_lang(keyword) != "latin":
        return []
    try:
        resp = requests.get("https://images-api.nasa.gov/search",
                            params={"q": keyword, "media_type": "image", "page_size": 20},
                            headers=_DL_UA, timeout=timeout)
        if resp.status_code != 200:
            return []
        items = ((resp.json() or {}).get("collection") or {}).get("items") or []
    except Exception:
        return []
    out = []
    for it in items:
        data = (it.get("data") or [{}])[0] or {}
        nid = str(data.get("nasa_id") or "").strip()
        thumb = ""
        for ln in it.get("links") or []:
            if ln.get("rel") == "preview" and str(ln.get("href") or "").startswith("https://"):
                thumb = str(ln["href"])
                break
        if not nid or "~thumb" not in thumb:
            continue
        title = str(data.get("title") or "")
        kws = data.get("keywords") or []
        if _is_nsfw_text(title, kws):
            continue
        out.append({
            "source": "nasa", "type": "image", "url": thumb.replace("~thumb", "~large"),
            "alt_urls": [thumb.replace("~thumb", "~medium")], "id": f"nasa_{nid}",
            "title": title, "tags": " ".join(str(k) for k in kws), "description": str(data.get("description") or "")[:400],
            "page": f"https://images.nasa.gov/details/{quote(nid)}", "by": "NASA",
        })
    return out


def resolve_broll_for_scene(keyword: str, orientation: str = "portrait",
                            pexels_key: str = "", pixabay_key: str = "",
                            cache_dir: str = "", used_remote_ids=None, used_paths=None,
                            cancel=None, download: bool = True, on_status=None,
                            documentary_mode: bool = False, images_only: bool = False, soft_avoid=None):
    """Unified multi-layer B-Roll waterfall resolver (stops at first valid, unused, on-topic downloadable asset).
    Image mode (`documentary_mode=True`, shown as "Image Mode" in the app) places pictures only:
    Web images -> Bing -> Wikipedia -> Openverse -> Wikimedia -> NASA -> Pexels / Pixabay photos.
    Image mode off places videos only, never a picture: Pexels -> Pixabay videos -> Internet Archive videos.
    `images_only` is kept as another name for Image mode.
    Web / archive results must mention the keyword in their title, tags or page, so nothing off-topic is placed.
    `soft_avoid` (ids used in earlier runs) is skipped only while another on-topic result exists, so each run
    gets new pictures or new stock videos where the sites have them.
    """
    kw = (keyword or "").strip()
    if not kw:
        return None
    used = used_remote_ids if used_remote_ids is not None else set()
    used_p = used_paths if used_paths is not None else set()
    cdir = cache_dir or _cache_folder()

    soft = soft_avoid if soft_avoid is not None else set()

    def _fetch_stock(src, cand):
        """Download one stock video candidate; None when it is taken already or the download fails."""
        cid = src + str(cand.get("id", ""))
        if cid in used:
            return None
        url = cand.get("url") or ""
        if not download:
            return {"source": src, "type": "video", "url": url, "keyword": kw, "cand": cand}
        dl_path = stock.have(cand)
        if dl_path and os.path.abspath(dl_path) in used_p:
            used.add(cid)
            return None
        if not dl_path or not os.path.isfile(dl_path) or os.path.getsize(dl_path) <= 0:
            try:
                dl_path = stock.download(cand, "url", cancel=cancel)
            except Exception:
                return None
        if not (dl_path and os.path.isfile(dl_path) and os.path.getsize(dl_path) > 0):
            return None
        ap = os.path.abspath(dl_path)
        used.add(cid)
        if ap in used_p:
            return None
        used_p.add(ap)
        _LOG.info("[Auto B-Roll] '%s' -> %s (%s)", kw, src, os.path.basename(dl_path))
        return {
            "source": src, "type": "video", "url": url, "path": dl_path,
            "keyword": kw, "id": str(cand.get("id", "")),
            "title": cand.get("title") or kw, "by": cand.get("by") or "",
            "page": cand.get("page") or "", "duration": float(cand.get("duration") or 0.0),
            "w": int(cand.get("w") or 0), "h": int(cand.get("h") or 0),
        }

    def _try_stock():
        """Pexels then Pixabay videos. Videos placed in earlier runs (`soft_avoid`) are used only when no new
        video for the keyword is left on the first two result pages."""
        for src, key in (("pexels", pexels_key), ("pixabay", pixabay_key)):
            if not key or (cancel is not None and cancel.is_set()):
                continue
            if on_status:
                on_status(f"Searching {src.title()} for '{kw}'...")
            earlier = []
            for page in (1, 2):
                if cancel is not None and cancel.is_set():
                    return None
                try:
                    items, more = stock.search(src, key, kw, page=page, orient=orientation)
                except Exception:
                    items, more = [], False
                for cand in items[:15]:
                    if _is_nsfw_text(cand.get("title"), cand.get("url"), cand.get("tags")):
                        continue
                    if src + str(cand.get("id", "")) in soft:
                        earlier.append(cand)
                        continue
                    res = _fetch_stock(src, cand)
                    if res is not None:
                        return res
                if not more:
                    break
            for cand in earlier:
                if cancel is not None and cancel.is_set():
                    return None
                res = _fetch_stock(src, cand)
                if res is not None:
                    return res
        return None

    def _ori_rank(c):
        cw, ch = int(c.get("w") or 0), int(c.get("h") or 0)
        if orientation not in ("landscape", "portrait") or cw <= 0 or ch <= 0:
            return 1
        if orientation == "landscape":
            return 0 if cw >= ch else 2
        return 0 if ch >= cw else 2

    def _try_fallbacks(layers):
        for src, fn in layers:
            if cancel is not None and cancel.is_set():
                return None
            if on_status:
                on_status(f"Searching [{src}] for '{kw}'...")
            try:
                try:
                    cands = list(fn(kw, timeout=_HTTP_TIMEOUT, cancel=cancel, orientation=orientation) or [])
                except TypeError:
                    cands = list(fn(kw, timeout=_HTTP_TIMEOUT, cancel=cancel) or [])
            except Exception:
                cands = []
            # Keep only results about the keyword (1 of 1-2 words, 2 of 3); best match first, then the site's order
            need = max(1, (len(kw.split()) + 1) // 2)
            ranked = []
            for pos, c in enumerate(cands):
                rel = BQ.relevance(kw, c.get("title"), c.get("tags"), c.get("description"), c.get("page"), c.get("url"))
                if rel < need:
                    continue
                ranked.append((-rel, _ori_rank(c), pos, c))
            ranked.sort(key=lambda r: r[:3])
            cands = [r[3] for r in ranked]
            fresh = [c for c in cands if src + str(c.get("id") or c.get("url") or "") not in soft]
            cands = fresh + [c for c in cands if c not in fresh]  # earlier runs' picks only when nothing else fits
            for cand in cands:
                if cancel is not None and cancel.is_set():
                    return None
                cid = src + str(cand.get("id") or cand.get("url") or "")
                if cid in used:
                    continue
                if not download:
                    return {"source": src, "type": cand["type"], "url": cand["url"], "keyword": kw}
                dl_path = None
                dl_url = cand["url"]
                for u in [cand["url"]] + list(cand.get("alt_urls") or []):
                    dl_path = download_and_verify_asset(
                        u, cand["type"], cdir, src, kw, timeout=_HTTP_TIMEOUT, cancel=cancel,
                    )
                    if dl_path:
                        dl_url = u
                        break
                if dl_path:
                    ap = os.path.abspath(dl_path)
                    if ap in used_p:
                        used.add(cid)
                        continue
                    used.add(cid)
                    used_p.add(ap)
                    _LOG.info("[Auto B-Roll] '%s' -> %s (%s)", kw, src, os.path.basename(dl_path))
                    return {
                        "source": cand.get("source") or src,
                        "type": cand["type"],
                        "url": dl_url,
                        "path": dl_path,
                        "keyword": kw,
                        "id": str(cand.get("id") or ""),
                        "title": cand.get("title") or kw,
                        "by": cand.get("by") or "",
                        "page": cand.get("page") or "",
                        "w": int(cand.get("w") or 0),
                        "h": int(cand.get("h") or 0),
                        "ken_burns": cand["type"] == "image",
                    }
        return None

    def _photos(fn, key):
        return lambda k, timeout=_HTTP_TIMEOUT, cancel=None, orientation="": fn(
            k, key=key, timeout=timeout, cancel=cancel, orientation=orientation)

    photo_layers = (
        ("nasa", _search_nasa_images),
        ("pexels_photos", _photos(_search_pexels_photos, pexels_key)),
        ("pixabay_photos", _photos(_search_pixabay_photos, pixabay_key)),
    )

    image_layers = (
        ("web_images", _search_web_images_ddgs),
        ("bing_images", _search_bing_images),
        ("wikipedia", _search_wikipedia_images),
        ("openverse", _search_openverse_images),
        ("wikimedia", _search_wikimedia_commons),
    ) + photo_layers

    if images_only or documentary_mode:
        # Image Mode: pictures about the caption's topic only, never a stock video
        return _try_fallbacks(image_layers)

    # Image Mode off: stock videos only, never a picture (Pexels / Pixabay first, then Internet Archive clips)
    res = _try_stock()
    if res is not None:
        return res
    return _try_fallbacks((("internet_archive", _search_internet_archive),))


def auto_find_and_fetch(caps, raw_words=None, selected_idx=-1, root="", orient="",
                        pexels_key="", pixabay_key="", google_key="", google_cx="",
                        max_slots=16, timeline_end=0.0, fill_gaps=True, cancel=None,
                        on_progress=None, on_placement=None, documentary_mode=False,
                        images_only=False, topic=None, use_topic=True):
    """Find B-roll for each visual transcript segment.
    The brain first reads the whole transcript for the video's core topic (`topic`, or worked out here when
    `use_topic`), so each sentence's search stays on the video's subject.
    Image Mode (`documentary_mode` or `images_only`): pictures about the caption's topic from the web image layers
    (see resolve_broll_for_scene); offline, matching pictures from the local library.
    Image Mode off: videos only, never a picture:
    1) the user's own B-roll videos that match the caption
    2) new Pexels / Pixabay stock videos (ones placed in earlier runs only when nothing new fits)
    3) Internet Archive clips
    4) offline: stock videos downloaded before
    Returns {"ok": True, "placements": [...], "stats": {...}}."""
    image_mode = bool(documentary_mode or images_only)
    if topic is None and use_topic:
        try:
            from .brain import topic as BT
            topic = BT.core_topic(caps or [])
        except Exception:
            topic = None
    segments = build_visual_segments(
        caps=caps, raw_words=raw_words, selected_idx=selected_idx,
        max_slots=max_slots, timeline_end=timeline_end, fill_gaps=fill_gaps,
    )
    stats = {
        "segments_analyzed": len(segments),
        "video_matches": 0,
        "videos_downloaded": 0,
        "image_fallbacks": 0,
        "images_downloaded": 0,
        "clips_inserted": 0,
        "failed_segments": 0,
        "failed_details": [],
        "warnings": [],
        "source_log": [],
        "google_unconfigured": False,
        "topic": topic or {},
    }
    if not segments:
        return {"ok": True, "placements": [], "stats": stats}

    if root:
        stock.set_broll_root(root)
        BL.ensure_layout(root)
    eff_root = root or stock.get_broll_root()
    fb_cache = _cache_folder(eff_root)

    placements = []
    used_paths = set()
    used_remote_ids = set()
    # Prefer pictures / stock videos not used in recent runs (fresh look each time), but never at the cost of
    # placing an off-topic one: an earlier pick is still used when it is the only on-topic result.
    recent_file = os.path.join(fb_cache, "_doc_recent_used.json" if image_mode else "_video_recent_used.json")
    recent_ids = []
    if os.path.isfile(recent_file):
        try:
            import json as _rj
            with open(recent_file, encoding="utf-8") as fh:
                recent_ids = [str(x) for x in (_rj.load(fh) or [])][-120:]
        except Exception:
            recent_ids = []
    soft_avoid = set(recent_ids)
    tot = len(segments)

    def _aspect_warn(w, h, q):
        if not orient or not w or not h:
            return ""
        cand_ori = "portrait" if h > w else ("landscape" if w > h else "square")
        if orient == "portrait" and cand_ori == "landscape":
            return f"Landscape image ({w}x{h}) for '{q}' may crop subjects on portrait canvas."
        if orient == "landscape" and cand_ori == "portrait":
            return f"Portrait image ({w}x{h}) for '{q}' may crop subjects on landscape canvas."
        return ""

    for idx, seg in enumerate(segments):
        if cancel is not None and cancel.is_set():
            break
        queries, kws = build_search_queries(seg.get("text") or "", topic)
        if not queries:
            stats["failed_segments"] += 1
            # Only filler words here ("dosto aaj hum baat karenge"): no search, the clip before it stays on screen
            stats["failed_details"].append(f"{seg['s']:.1f}s-{seg['e']:.1f}s (no visual keywords)")
            continue
        q_primary = queries[0]
        seg_start = float(seg["s"])
        seg_dur = max(0.5, float(seg["e"]) - seg_start)
        if on_progress:
            on_progress((idx + 0.05) / tot, f"Segment {idx + 1}/{tot}: resolving '{q_primary}'...")

        # 0. The user's own B-roll videos first (Image Mode off). Downloaded stock in the library is only the offline
        #    fallback below, so each run fetches new stock videos / new pictures when the internet is there.
        local_vid, sc = (None, 0) if image_mode else BL.search_local_best(
            kws, orientation=orient, media_type="video", exclude_paths=used_paths, category="user")
        if local_vid is not None and sc >= 2:
            p = local_vid["path"]
            used_paths.add(os.path.abspath(p))
            stats["video_matches"] += 1
            v_dur = float(local_vid.get("duration") or seg_dur)
            src_name = local_vid.get("source") or "user"
            stats["source_log"].append({"keyword": q_primary, "source": src_name, "type": "video", "start": seg_start})
            pl = {
                "start": seg_start,
                "dur": seg_dur,
                "src_duration": v_dur,
                "path": p,
                "keyword": q_primary,
                "source": src_name,
                "media_type": "video",
                "w": int(local_vid.get("width") or 0),
                "h": int(local_vid.get("height") or 0),
                "license_info": local_vid.get("license_info") or "",
            }
            placements.append(pl)
            if on_placement:
                on_placement(pl)
            continue

        # 1..5. Unified 5-layer waterfall: Pexels -> Pixabay -> Internet Archive -> Wikimedia -> ddgs Web Fallback
        resolved = None
        for q_try in queries[:4]:
            if cancel is not None and cancel.is_set():
                break
            resolved = resolve_broll_for_scene(
                q_try,
                orientation=orient or "portrait",
                pexels_key=pexels_key,
                pixabay_key=pixabay_key,
                cache_dir=fb_cache,
                used_remote_ids=used_remote_ids,
                used_paths=used_paths,
                cancel=cancel,
                download=True,
                on_status=(lambda s_msg, i_=idx: on_progress((i_ + 0.45) / tot, f"Segment {i_ + 1}/{tot}: {s_msg}")) if on_progress else None,
                documentary_mode=documentary_mode,
                images_only=images_only,
                soft_avoid=soft_avoid,
            )
            if resolved is not None:
                break

        # Offline fallback: if internet search failed, reuse the local library (pictures in Image Mode, else videos)
        if resolved is None and not (cancel is not None and cancel.is_set()):
            loc_fb, _sc_fb = BL.search_local_best(kws, orientation=orient, media_type="image" if image_mode else "video",
                                                  exclude_paths=used_paths)
            if loc_fb is not None and os.path.isfile(loc_fb.get("path") or ""):
                p_fb = loc_fb["path"]
                used_paths.add(os.path.abspath(p_fb))
                mt_fb = "image" if image_mode else "video"
                if mt_fb == "video":
                    stats["video_matches"] += 1
                else:
                    stats["image_fallbacks"] += 1
                pl_fb = {
                    "start": seg_start, "dur": seg_dur,
                    "src_duration": float(loc_fb.get("duration") or seg_dur),
                    "path": p_fb, "keyword": q_primary, "source": loc_fb.get("source") or "local_offline",
                    "media_type": mt_fb, "w": int(loc_fb.get("width") or 0), "h": int(loc_fb.get("height") or 0),
                    "license_info": loc_fb.get("license_info") or "",
                    "ken_burns": image_mode,
                }
                placements.append(pl_fb)
                if on_placement:
                    on_placement(pl_fb)
                continue

        if resolved is not None and resolved.get("path"):
            dl_path = resolved["path"]
            src_name = resolved["source"]
            mtype = resolved["type"]
            q_used = resolved.get("keyword") or q_primary
            reg = BL.register_file(
                eff_root, dl_path, source=src_name, remote_id=str(resolved.get("id") or ""),
                title=resolved.get("title") or q_used, tags=q_used, by_author=resolved.get("by") or "",
                page_url=resolved.get("page") or "", source_url=resolved.get("url") or "",
                search_query=q_used, media_type=mtype,
            )
            used_paths.add(os.path.abspath(dl_path))
            if mtype == "video":
                stats["video_matches"] += 1
                stats["videos_downloaded"] += 1
            else:
                stats["image_fallbacks"] += 1
                stats["images_downloaded"] += 1
            iw = int((reg or {}).get("width") or resolved.get("w") or 0)
            ih = int((reg or {}).get("height") or resolved.get("h") or 0)
            v_dur = float(resolved.get("duration") or (reg or {}).get("duration") or seg_dur)
            aw = _aspect_warn(iw, ih, q_used) if mtype == "image" else ""
            if aw:
                stats["warnings"].append(aw)
            stats["source_log"].append({"keyword": q_used, "source": src_name, "type": mtype, "start": seg_start})
            pl = {
                "start": seg_start,
                "dur": seg_dur,
                "src_duration": v_dur,
                "path": dl_path,
                "keyword": q_used,
                "source": src_name,
                "media_type": mtype,
                "w": iw,
                "h": ih,
                "ken_burns": (mtype == "image"),
                "license_info": resolved.get("page") or "",
                "aspect_warning": aw,
            }
            placements.append(pl)
            if on_placement:
                on_placement(pl)
            continue

        # Fallback: Neither video nor image resolved across all 5 layers
        stats["failed_segments"] += 1
        stats["failed_details"].append(f"{seg_start:.1f}s-{seg_start + seg_dur:.1f}s ({q_primary})")

    if used_remote_ids:
        try:
            import json as _rj
            os.makedirs(fb_cache, exist_ok=True)
            keep = [x for x in recent_ids if x not in used_remote_ids] + sorted(used_remote_ids)
            with open(recent_file, "w", encoding="utf-8") as fh:
                _rj.dump(keep[-120:], fh)
        except Exception:
            pass
    stats["clips_inserted"] = len(placements)
    if on_progress:
        on_progress(1.0, f"Done: {stats['video_matches']} video(s), {stats['image_fallbacks']} image(s), {stats['failed_segments']} missing")
    return {"ok": True, "placements": placements, "stats": stats}


class AutoBRollWorker(QThread):
    """Non-blocking PySide6 worker running the 5-layer Auto B-Roll waterfall with live per-scene drops."""
    progress = Signal(int, int, str)
    asset_ready = Signal(dict)
    finished_work = Signal(dict)
    error = Signal(str)

    def __init__(self, caps, raw_words=None, selected_idx=-1, root="", orient="portrait",
                 pexels_key="", pixabay_key="", google_key="", google_cx="",
                 max_slots=0, timeline_end=0.0, fill_gaps=True, documentary_mode=False, parent=None):
        super().__init__(parent)
        self._kw = dict(
            caps=caps, raw_words=raw_words, selected_idx=selected_idx, root=root, orient=orient,
            pexels_key=pexels_key, pixabay_key=pixabay_key, google_key=google_key, google_cx=google_cx,
            max_slots=max_slots, timeline_end=timeline_end, fill_gaps=fill_gaps,
            documentary_mode=bool(documentary_mode),
        )
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def is_cancelled(self):
        return self._cancel.is_set()

    def run(self):
        try:
            segs = build_visual_segments(
                caps=self._kw["caps"], raw_words=self._kw["raw_words"],
                selected_idx=self._kw["selected_idx"], max_slots=self._kw["max_slots"],
                timeline_end=self._kw["timeline_end"], fill_gaps=self._kw["fill_gaps"],
            )
            tot = max(1, len(segs))

            def _on_prog(frac, msg):
                cur = min(tot, max(0, int(round(frac * tot))))
                self.progress.emit(cur, tot, str(msg))

            res = auto_find_and_fetch(
                **self._kw,
                cancel=self._cancel,
                on_progress=_on_prog,
                on_placement=lambda pl: self.asset_ready.emit(pl),
            )
            self.finished_work.emit(res)
        except Exception as e:
            self.error.emit(str(e))
            self.finished_work.emit({"ok": False, "error": str(e)})
