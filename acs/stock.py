"""Free stock videos (B-roll) from Pexels and Pixabay, searched inside MrCaptions.

Each user adds their own free API key once (pexels.com/api, pixabay.com/api/docs) - keys are kept in their own
settings, never shared. Downloads go to <app>/broll/ and stay there (projects point at them; updates keep them).
A result is a dict: source, id, title, by, page, duration, w, h, thumb, preview (small mp4), url (HD mp4).
"""
import json
import os
import re
import urllib.parse
import urllib.request

from .paths import ROOT, ASSETS

BROLL = os.path.join(ROOT, "broll")
_DEF = None


def set_broll_root(path):
    """Point stock downloads to the user-selected B-roll root folder (subfolders Pexels/ and Pixabay/)."""
    global BROLL
    if path:
        BROLL = os.path.abspath(path)


def get_broll_root():
    return BROLL


def default_keys():
    """The app's own keys (assets/stock_keys.json, shipped with the app, kept out of git): used until a user saves
    their own key. Every user shares their limits (Pexels 200 searches an hour, Pixabay 100 a minute)."""
    global _DEF
    if _DEF is None:
        try:
            with open(os.path.join(ASSETS, "stock_keys.json"), encoding="utf-8") as f:
                _DEF = {k: v for k, v in json.load(f).items() if isinstance(v, str) and v.strip()}
        except (OSError, ValueError):
            _DEF = {}
    return _DEF
UA = "MrCaptions (desktop app)"
SOURCES = ("pexels", "pixabay", "google_images")
KEY_PAGES = {
    "pexels": "https://www.pexels.com/api/",
    "pixabay": "https://pixabay.com/api/docs/",
    "google_images": "https://developers.google.com/custom-search/v1/overview",
}
SITES = {"pexels": "https://www.pexels.com", "pixabay": "https://pixabay.com", "google_images": "https://images.google.com"}


class KeyError_(Exception):
    """The API key is missing or wrong."""


def _get_json(url, headers=None, timeout=20):
    req = urllib.request.Request(url, headers=dict({"User-Agent": UA}, **(headers or {})))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403):
            raise KeyError_("key")
        if e.code == 429:
            raise RuntimeError("Too many searches this hour - try again later")
        raise


def _pick(files, want_h):
    """The mp4 closest to want_h (not above it when a smaller one exists)."""
    files = [f for f in files if f.get("link") or f.get("url")]
    if not files:
        return None
    under = [f for f in files if (f.get("height") or 0) <= want_h and (f.get("height") or 0) > 0]
    pool = under or files
    return max(pool, key=lambda f: (f.get("height") or 0)) if under else min(pool, key=lambda f: f.get("height") or 9e9)


def search_pexels(key, q, page=1, orient="", hd=1080):
    if not key:
        raise KeyError_("key")
    p = {"query": q, "per_page": 30, "page": page}
    if orient:
        p["orientation"] = orient  # landscape / portrait
    d = _get_json("https://api.pexels.com/videos/search?" + urllib.parse.urlencode(p), {"Authorization": key})
    out = []
    for v in d.get("videos", []):
        files = [f for f in v.get("video_files", []) if (f.get("file_type") or "").endswith("mp4")]
        big = _pick([dict(f, height=min(f.get("width") or 0, f.get("height") or 0)) for f in files], hd)
        small = _pick([dict(f, height=min(f.get("width") or 0, f.get("height") or 0)) for f in files], 540)
        if not big:
            continue
        pics = v.get("video_pictures") or []
        out.append({"source": "pexels", "id": str(v["id"]), "by": (v.get("user") or {}).get("name", ""),
                    "page": v.get("url", ""), "title": _slug_title(v.get("url", "")),
                    "duration": float(v.get("duration") or 0), "w": v.get("width"), "h": v.get("height"),
                    "thumb": v.get("image") or (pics[0]["picture"] if pics else ""),
                    "preview": (small or big)["link"], "url": big["link"]})
    return out, bool(d.get("next_page"))


def search_pixabay(key, q, page=1, orient="", hd=1080):
    if not key:
        raise KeyError_("key")
    per = 200 if orient == "portrait" else 30  # Pixabay has no shape filter for videos: look through more
    p = {"key": key, "q": q[:100], "per_page": per, "page": page, "safesearch": "true"}
    d = _get_json("https://pixabay.com/api/videos/?" + urllib.parse.urlencode(p))
    out = []
    for v in d.get("hits", []):
        vs = v.get("videos") or {}
        files = [dict(f, link=f.get("url"), height=min(f.get("width") or 0, f.get("height") or 0))
                 for f in vs.values() if f.get("url")]
        big = _pick(files, hd)
        small = _pick(files, 540)
        if not big:
            continue
        ref = vs.get("large") if (vs.get("large") or {}).get("width") else big
        w0, h0 = ref.get("width") or 0, ref.get("height") or 0
        if orient == "portrait" and w0 > h0 or orient == "landscape" and h0 > w0:
            continue
        thumb = ""
        for k in ("medium", "small", "large", "tiny"):
            if (vs.get(k) or {}).get("thumbnail"):
                thumb = vs[k]["thumbnail"]
                break
        if not thumb and v.get("picture_id"):
            thumb = "https://i.vimeocdn.com/video/%s_295x166.jpg" % v["picture_id"]
        out.append({"source": "pixabay", "id": str(v["id"]), "by": v.get("user", ""), "page": v.get("pageURL", ""),
                    "title": v.get("tags", ""), "duration": float(v.get("duration") or 0),
                    "w": w0, "h": h0,
                    "thumb": thumb, "preview": (small or big)["link"], "url": big["link"]})
    total = int(d.get("totalHits") or 0)
    return out, page * per < total


def search_google_images(api_key, cx, q, orient="", num=10):
    """Official Google Custom Search JSON API (image mode). Never scrapes HTML."""
    api_key = (api_key or "").strip()
    cx = (cx or "").strip()
    if not api_key or not cx:
        raise KeyError_("google_images_config")
    p = {
        "key": api_key,
        "cx": cx,
        "q": (q or "").strip()[:128],
        "searchType": "image",
        "num": max(1, min(10, int(num or 10))),
        "safe": "active",
        "imgSize": "large",
        "imgType": "photo",
    }
    d = _get_json("https://www.googleapis.com/customsearch/v1?" + urllib.parse.urlencode(p))
    out = []
    for it in d.get("items") or []:
        link = (it.get("link") or "").strip()
        if not link.lower().startswith(("http://", "https://")):
            continue
        img_meta = it.get("image") or {}
        w0 = int(img_meta.get("width") or 0)
        h0 = int(img_meta.get("height") or 0)
        if w0 and h0 and (min(w0, h0) < 400):
            continue
        # Score orientation alignment cleanly without rejecting usable fallback images when none match strictly
        is_port = h0 > w0 if (w0 and h0) else False
        is_land = w0 >= h0 if (w0 and h0) else True
        orient_ok = (not orient) or (orient == "portrait" and is_port) or (orient == "landscape" and is_land)
        rid = urllib.parse.quote(link, safe="")[-48:]
        import hashlib as _hl
        hid = _hl.sha256(link.encode("utf-8", errors="ignore")).hexdigest()[:16]
        ctx_link = (img_meta.get("contextLink") or it.get("displayLink") or "").strip()
        out.append({
            "source": "google_images",
            "media_type": "image",
            "id": hid,
            "by": (it.get("displayLink") or "").strip(),
            "page": ctx_link,
            "title": (it.get("title") or "").strip(),
            "snippet": (it.get("snippet") or "").strip(),
            "duration": 0.0,
            "w": w0,
            "h": h0,
            "orient_ok": orient_ok,
            "thumb": (img_meta.get("thumbnailLink") or link).strip(),
            "preview": link,
            "url": link,
            "license_info": f"Source: {it.get('displayLink') or 'Web'} ({ctx_link})" if ctx_link else (it.get("displayLink") or ""),
        })
    # Sort matching project orientation first, then highest resolution
    out.sort(key=lambda x: (1 if x.get("orient_ok") else 0, (x.get("w") or 0) * (x.get("h") or 0)), reverse=True)
    return out


def search(source, key, q, page=1, orient="", hd=1080):
    fn = search_pexels if source == "pexels" else search_pixabay
    return fn(key.strip(), q.strip(), page, orient, hd)


def _slug_title(url):
    m = re.search(r"/video/([^/]+?)-\d+/?$", url or "")
    return m.group(1).replace("-", " ") if m else ""


def get_bytes(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _ext_from_url_or_mime(url, mime=""):
    m = (mime or "").lower().split(";")[0].strip()
    by_mime = {"image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png",
               "image/webp": ".webp", "image/bmp": ".bmp"}
    if m in by_mime:
        return by_mime[m]
    path = urllib.parse.urlparse(url or "").path.lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
        if path.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    return ".jpg"


def local_path(item, kind="url"):
    """Where the clip/image is kept inside <BROLL>/<Provider>/."""
    src = (item.get("source") or "stock").lower()
    if src == "google_images" or item.get("media_type") == "image":
        ext = _ext_from_url_or_mime(item.get("url") or "", item.get("_mime", ""))
        fname = f"gimg_{item['id']}{ext}"
        return os.path.join(BROLL, "GoogleImages", fname)
    sub = {"pexels": "Pexels", "pixabay": "Pixabay"}.get(src, "")
    fname = "%s_%s%s.mp4" % (src, item["id"], "_preview" if kind == "preview" else "")
    p_sub = os.path.join(BROLL, sub, fname) if sub else os.path.join(BROLL, fname)
    p_flat = os.path.join(BROLL, fname)
    if os.path.isfile(p_flat) and not os.path.isfile(p_sub):
        return p_flat
    return p_sub


def have(item):
    if (item.get("source") or "").lower() == "google_images" or item.get("media_type") == "image":
        gdir = os.path.join(BROLL, "GoogleImages")
        for ext in (".jpg", ".png", ".webp", ".bmp"):
            p = os.path.join(gdir, f"gimg_{item['id']}{ext}")
            if os.path.isfile(p):
                return p
        return None
    p = local_path(item)
    return p if os.path.isfile(p) else None


def download_image(item, on_progress=None, cancel=None, min_short_side=360):
    """Download an image URL, verify Content-Type/magic bytes and decode validity via QImage."""
    existing = have(item)
    if existing:
        return existing
    url = item.get("url") or item.get("preview")
    if not url:
        raise RuntimeError("Missing image URL")
    gdir = os.path.join(BROLL, "GoogleImages")
    os.makedirs(gdir, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/*,*/*;q=0.8"})
    tmp = os.path.join(gdir, f"gimg_{item['id']}.part")
    mime = ""
    with urllib.request.urlopen(req, timeout=25) as r, open(tmp, "wb") as f:
        mime = (r.headers.get("Content-Type") or "").lower()
        if mime and not mime.startswith("image/"):
            f.close()
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise RuntimeError(f"Non-image response ({mime})")
        total = float(r.headers.get("Content-Length") or 0) or None
        got = 0
        while True:
            if cancel is not None and cancel.is_set():
                f.close()
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise RuntimeError("Cancelled")
            b = r.read(1 << 16)
            if not b:
                break
            f.write(b)
            got += len(b)
            if got > 25 * 1024 * 1024:
                raise RuntimeError("Image file too large")
            if on_progress and total:
                on_progress(min(1.0, got / total))
    # Verify actual image decode & minimum resolution
    try:
        from PySide6.QtGui import QImage
        im = QImage(tmp)
        if im.isNull() or im.width() < min_short_side or im.height() < min_short_side:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise RuntimeError(f"Invalid or low-res image ({im.width()}x{im.height()})")
        item["w"] = im.width()
        item["h"] = im.height()
    except ImportError:
        pass
    ext = _ext_from_url_or_mime(url, mime)
    out = os.path.join(gdir, f"gimg_{item['id']}{ext}")
    os.replace(tmp, out)
    _credit(item)
    return out


def download(item, kind="url", on_progress=None, cancel=None):
    """Download the HD clip (kind "url") or the small preview; returns the local file."""
    out = local_path(item, kind)
    if os.path.isfile(out):
        if os.path.getsize(out) > 0:
            return out
        try:
            os.remove(out)
        except OSError:
            pass
    if kind == "preview" and have(item):
        return have(item)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = out + ".part"
    req = urllib.request.Request(item[kind], headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = float(r.headers.get("Content-Length") or 0) or None
        got = 0
        while True:
            if cancel is not None and cancel.is_set():
                f.close()
                os.remove(tmp)
                raise RuntimeError("Cancelled")
            b = r.read(1 << 18)
            if not b:
                break
            f.write(b)
            got += len(b)
            if on_progress and total:
                on_progress(min(1.0, got / total))
    if not os.path.isfile(tmp) or os.path.getsize(tmp) <= 0:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise RuntimeError("Downloaded file is empty or incomplete")
    os.replace(tmp, out)
    _credit(item)
    return out


def _credit(item):
    """broll/CREDITS.txt: who made each clip (Pexels / Pixabay ask for credit where possible)."""
    line = "%s  -  video by %s on %s  -  %s\n" % (os.path.basename(local_path(item)), item.get("by") or "?",
                                                 item["source"].capitalize(), item.get("page") or "")
    p = os.path.join(BROLL, "CREDITS.txt")
    try:
        old = open(p, encoding="utf-8").read() if os.path.isfile(p) else ""
        if os.path.basename(local_path(item)) not in old:
            with open(p, "a", encoding="utf-8") as f:
                f.write(line)
    except OSError:
        pass
