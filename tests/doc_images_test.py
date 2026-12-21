"""Auto B-Roll: Image Mode picks pictures that match what each caption says, and with Image Mode off only
stock videos are placed, never a picture (no network needed).
Run: python tests/doc_images_test.py   (prints "doc images ok")"""
import os
import sys
import tempfile
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Run without PySide6 / requests installed: only the search logic is tested here
try:
    import PySide6.QtCore  # noqa: F401
except ImportError:
    qc = types.ModuleType("PySide6.QtCore")
    qc.QThread = object
    qc.Signal = lambda *a, **k: None
    sys.modules.setdefault("PySide6", types.ModuleType("PySide6")).QtCore = qc
    sys.modules["PySide6.QtCore"] = qc
try:
    import requests  # noqa: F401
except ImportError:
    sys.modules["requests"] = types.ModuleType("requests")

from acs import auto_broll as AB, broll_query as BQ  # noqa: E402

# ---- 1. keywords in the caption's own language, no filler words
cases = {
    "Dosto aaj hum baat karenge Pakistan ki economy ke baare mein": {"pakistan", "economy"},
    "Assalam o alaikum dosto, aaj main aap ko bataunga ke samandar mein paani kaisa hota hai": {"water", "sea"},
    "The Roman Empire collapsed after years of war": {"roman", "empire", "war"},
    "دوستو آج ہم بات کریں گے سمندر کے بارے میں": {"sea"},
    "दोस्तों आज हम बात करेंगे हिमालय पहाड़ के बारे में": {"mountain", "हिमालय"},
    "Mughal badshah Akbar ka qila Lahore mein hai": {"mughal", "king", "akbar", "fort", "lahore"},
    "NASA launched a rocket to the Moon": {"nasa", "rocket", "moon"},
}
for text, want in cases.items():
    got = set(BQ.keywords(text, max_k=6))
    assert want <= got, (text, got)
    assert not got & {"dosto", "aaj", "hum", "baat", "karenge", "baare", "bataunga", "دوستو", "आज"}, (text, got)
for filler in ("aur phir kya hua", "dosto aaj hum aap ko bataenge", "ہم آپ کو بتاتے ہیں", "तो दोस्तों चलिए"):
    q, k = AB.build_search_queries(filler)
    assert q == [] and k == [], (filler, q, k)
assert set(BQ.keywords("Botswana and the Himalaya")) == {"botswana", "himalaya"}, BQ.keywords("Botswana and the Himalaya")
assert BQ.script_lang("سمندر") == "ur" and BQ.script_lang("पहाड़") == "hi" and BQ.script_lang("sea") == "latin"
q, k = AB.build_search_queries("Mughal badshah Akbar ka qila Lahore mein hai")
assert len(q) == 4 and len(q[0].split()) == 3 and len(q[-1].split()) == 1, q

# ---- 2. relevance: a result must mention the topic
assert BQ.relevance("sea", "Seawater waves at dawn") == 1
assert BQ.relevance("sea", "Lahore street market", "https://example.pk/lahore.jpg") == 0
assert BQ.relevance("akbar fort lahore", "Lahore Fort, built by Akbar") == 3


# ---- 3. web searches: fixed market for English (not the PC's country), Urdu Wikipedia for Urdu words
class _Resp:
    def __init__(self, status=200, js=None, text=""):
        self.status_code, self._js, self.text = status, js or {}, text

    def json(self):
        return self._js


calls = []


def fake_get(url, params=None, headers=None, timeout=None, **kw):
    calls.append((url, dict(params or {})))
    if "bing.com" in url:
        html = ('<a class="iusc" m="{&quot;murl&quot;:&quot;https://img.example.com/rocket.jpg&quot;,'
                '&quot;t&quot;:&quot;Rocket launch at night&quot;,&quot;purl&quot;:&quot;https://example.com/r&quot;}">')
        return _Resp(text=html)
    if "wikipedia.org" in url:
        return _Resp(js={"query": {"pages": {"1": {"index": 1, "title": "سمندر",
                                                   "thumbnail": {"source": "https://upload.wikimedia.org/x.jpg"}}}}})
    if "pixabay.com" in url:
        return _Resp(js={"hits": [{"id": 7, "largeImageURL": "https://cdn.pixabay.com/a.jpg", "tags": "ocean, sea",
                                   "pageURL": "https://pixabay.com/p/7", "user": "u"}]})
    if "images-api.nasa.gov" in url:
        return _Resp(js={"collection": {"items": [{"data": [{"nasa_id": "PIA1", "title": "Moon rocket", "keywords": ["moon"]}],
                                                   "links": [{"rel": "preview", "href": "https://images-assets.nasa.gov/image/PIA1/PIA1~thumb.jpg"}]}]}})
    return _Resp(status=404)


AB.requests.get = fake_get
res = AB._search_bing_images("rocket launch")
assert res and res[0]["title"] == "Rocket launch at night" and res[0]["page"] == "https://example.com/r", res
assert calls[-1][1].get("mkt") == "en-US", calls[-1]
AB._search_bing_images("سمندر")
assert "mkt" not in calls[-1][1], calls[-1]
wp = AB._search_wikipedia_images("سمندر")
assert calls[-1][0].startswith("https://ur.wikipedia.org/") and wp and wp[0]["page"].startswith("https://ur.wikipedia.org/"), calls[-1]
AB._search_wikipedia_images("ocean")
assert calls[-1][0].startswith("https://en.wikipedia.org/"), calls[-1]
n0 = len(calls)
p1 = AB._search_pixabay_photos("sea", key="k")
p2 = AB._search_pixabay_photos("sea", key="k")
assert p1 == p2 and p1[0]["by"] == "u" and len(calls) == n0 + 1, "Pixabay searches are cached for 24 h"
assert AB._search_pixabay_photos("sea") == [], "no key -> no Pixabay search"
na = AB._search_nasa_images("moon rocket")
assert na[0]["url"].endswith("~large.jpg") and na[0]["alt_urls"][0].endswith("~medium.jpg") and na[0]["by"] == "NASA"

# ---- 4. resolver: off-topic results are never placed; earlier runs' picks only when nothing else fits
tmp = tempfile.mkdtemp()
fake_files = {}


def fake_download(url, media_type, cache_dir, source, keyword, timeout=0, cancel=None):
    p = os.path.join(tmp, str(abs(hash(url))) + ".jpg")
    open(p, "wb").write(b"\xff\xd8\xff" + b"0" * 2000)
    fake_files[p] = url
    return p


AB.download_and_verify_asset = fake_download
WEB = {
    "sea": [
        {"type": "image", "url": "https://pk.example/minar.jpg", "id": "a", "title": "Minar-e-Pakistan Lahore"},
        {"type": "image", "url": "https://x.example/sea1.jpg", "id": "b", "title": "Calm sea at sunset"},
        {"type": "image", "url": "https://x.example/sea2.jpg", "id": "c", "title": "Sea waves"},
    ],
}
empty = lambda *a, **k: []  # noqa: E731
for name in ("_search_bing_images", "_search_wikipedia_images", "_search_openverse_images", "_search_wikimedia_commons",
             "_search_internet_archive", "_search_nasa_images", "_search_pexels_photos", "_search_pixabay_photos"):
    setattr(AB, name, empty)
FLAG = [{"type": "image", "url": "https://pk.example/flag.jpg", "id": "z", "title": "Pakistan flag"}]
AB._search_web_images_ddgs = lambda kw, **k: [dict(c) for c in (WEB["sea"] if "sea" in kw.split() else FLAG)]
r = AB.resolve_broll_for_scene("sea", cache_dir=tmp, documentary_mode=True)
assert r and r["url"] == "https://x.example/sea1.jpg", r
assert AB.resolve_broll_for_scene("volcano", cache_dir=tmp, documentary_mode=True) is None, "unrelated result must be skipped"
r = AB.resolve_broll_for_scene("sea", cache_dir=tmp, documentary_mode=True, soft_avoid={"web_imagesb"})
assert r["url"] == "https://x.example/sea2.jpg", r
r = AB.resolve_broll_for_scene("sea", cache_dir=tmp, documentary_mode=True, soft_avoid={"web_imagesb", "web_imagesc"})
assert r["url"] == "https://x.example/sea1.jpg", "earlier pick reused when nothing else fits"

# ---- 5. whole run: filler-only and unmatched captions get no picture; matching ones do
AB.BL.register_file = lambda *a, **k: {}
AB.BL.ensure_layout = lambda *a, **k: None
AB.BL.search_local_best = lambda *a, **k: (None, 0)
caps = [
    {"s": 0.0, "e": 3.0, "text": "Assalam o alaikum dosto, aaj hum aap ko bataenge."},
    {"s": 3.2, "e": 7.0, "text": "Samandar ka paani bohat gehra hota hai."},
    {"s": 7.3, "e": 11.0, "text": "Volcano phat jaye to kya hota hai?"},
]
out = AB.auto_find_and_fetch(caps, root=tmp, orient="landscape", documentary_mode=True, max_slots=0, fill_gaps=False)
pls = out["placements"]
assert [fake_files[p["path"]] for p in pls] == ["https://x.example/sea1.jpg"], pls
assert out["stats"]["failed_segments"] == 2, out["stats"]

# ---- 6. Image Mode off: only stock videos, never a picture, even when a web picture matches the caption
VIDS = {1: [{"id": "v1", "url": "https://v.example/sea1.mp4", "title": "sea waves"},
            {"id": "v2", "url": "https://v.example/sea2.mp4", "title": "sea at dusk"}]}
stock_calls = []


def fake_stock_search(src, key, q, page=1, orient=""):
    stock_calls.append((src, q, page))
    return ([dict(c) for c in VIDS.get(page, [])] if src == "pexels" and "sea" in q.split() else []), False


def fake_stock_dl(cand, field="url", cancel=None):
    pth = os.path.join(tmp, cand["id"] + ".mp4")
    open(pth, "wb").write(b"\0" * 4000)
    return pth


AB.stock.search = fake_stock_search
AB.stock.have = lambda cand: None
AB.stock.download = fake_stock_dl
r = AB.resolve_broll_for_scene("sea", cache_dir=tmp, pexels_key="k")
assert r and r["type"] == "video" and r["url"].endswith("sea1.mp4"), r
assert AB.resolve_broll_for_scene("sea", cache_dir=tmp) is None, "no stock key and no archive clip -> nothing, no picture"
assert AB.resolve_broll_for_scene("Pakistan flag history", cache_dir=tmp, pexels_key="k") is None, \
    "a specific topic must not switch to web pictures with Image Mode off"
r = AB.resolve_broll_for_scene("sea", cache_dir=tmp, pexels_key="k", soft_avoid={"pexelsv1"})
assert r["url"].endswith("sea2.mp4"), "a video placed in an earlier run is skipped while a new one exists"
r = AB.resolve_broll_for_scene("sea", cache_dir=tmp, pexels_key="k", soft_avoid={"pexelsv1", "pexelsv2"})
assert r["url"].endswith("sea1.mp4"), "earlier video reused when nothing new fits"

# ---- 7. Image Mode on: pictures only, no stock video even when no picture is found
n_stock = len(stock_calls)
assert AB.resolve_broll_for_scene("volcano", cache_dir=tmp, pexels_key="k", documentary_mode=True) is None
assert len(stock_calls) == n_stock, "Image Mode must not search stock videos"

# ---- 8. whole run, Image Mode off: videos placed, library pictures never used, user's own clips first
local_calls = []


def fake_local(kws, orientation="", media_type="video", exclude_paths=None, category="all"):
    local_calls.append((media_type, category))
    return None, 0


AB.BL.search_local_best = fake_local
out = AB.auto_find_and_fetch(caps, root=tmp, orient="landscape", pexels_key="k", max_slots=0, fill_gaps=False)
pls = out["placements"]
assert pls and all(p["media_type"] == "video" for p in pls), pls
assert out["stats"]["image_fallbacks"] == 0, out["stats"]
assert local_calls and all(mt == "video" for mt, _ in local_calls), local_calls
assert local_calls[0][1] == "user", "the user's own B-roll is checked before new stock videos"
assert os.path.isfile(os.path.join(AB._cache_folder(tmp), "_video_recent_used.json")), "videos remembered for next run"
local_calls.clear()
AB.auto_find_and_fetch(caps, root=tmp, orient="landscape", documentary_mode=True, max_slots=0, fill_gaps=False)
assert local_calls and all(mt == "image" for mt, _ in local_calls), "Image Mode offline fallback uses pictures only"
print("doc images ok")
