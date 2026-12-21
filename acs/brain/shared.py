"""Shared learning: what all MrCaptions users keep or skip, so every user's brain starts smarter.

How it works (no video, audio, captions, names or file paths ever leave the PC):
  1. With "Share anonymous counts" ON (off by default), each kept / skipped / undone / changed suggestion sends one
     tiny event {kind, outcome, app version} through the app's existing usage-stats service (PostHog).
  2. Once a day a GitHub Actions job (.github/workflows/brain-shared.yml) adds up those events and publishes
     brain_shared.json on the repository's `brain-data` branch: per kind, how often users keep it.
  3. On start the app downloads that file when it is newer (a few KB, no app update needed) and blends it with this
     PC's own learning: the shared numbers are the starting point, the user's own choices count more over time.

Everyone gets the shared file, sharing on or off: downloading it sends nothing about the user.
"""
import json
import os
import time
import urllib.request

from .store import BRAIN_DIR, OUTCOMES

SHARED_URL = "https://raw.githubusercontent.com/smartbwp/mrcaptions/brain-data/brain_shared.json"
SHARED_FILE = os.path.join(BRAIN_DIR, "shared.json")
CHECK_EVERY = 12 * 3600


def load(path=SHARED_FILE):
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) and isinstance(d.get("kinds"), dict) else None
    except (OSError, ValueError):
        return None


def valid(d):
    """Only numbers per kind are accepted, so a bad file can never inject anything else."""
    if not isinstance(d, dict) or not isinstance(d.get("kinds"), dict) or not isinstance(d.get("version"), int):
        return False
    for k, v in d["kinds"].items():
        if not isinstance(k, str) or len(k) > 40 or not isinstance(v, dict):
            return False
        if not isinstance(v.get("keep_rate"), (int, float)) or not 0 <= v["keep_rate"] <= 1:
            return False
        if not isinstance(v.get("n", 0), int):
            return False
    return True


def update(path=SHARED_FILE, url=SHARED_URL, timeout=8, force=False, opener=urllib.request.urlopen):
    """Download the shared file when ours is old. Returns the data in use (new or old) or None."""
    cur = load(path)
    try:
        age = time.time() - os.path.getmtime(path)
    except OSError:
        age = 1e9
    if not force and cur and age < CHECK_EVERY:
        return cur
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MrCaptions"})
        with opener(req, timeout=timeout) as r:
            raw = r.read(256 * 1024)
        d = json.loads(raw.decode("utf-8"))
    except Exception:
        return cur
    if not valid(d) or (cur and d["version"] < cur.get("version", 0)):
        return cur
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh)
        os.replace(tmp, path)
    except OSError:
        pass
    return d


def install(store, data):
    """Blend shared rates into the store's starting point (see BrainStore.confidence)."""
    if data and valid(data):
        store.shared = {k: float(v["keep_rate"]) for k, v in data["kinds"].items() if v.get("n", 0) >= 20}


def report(kind, outcome, settings, version=""):
    """Send one anonymous choice, only when the user turned sharing on."""
    if not (settings or {}).get("brain_share_counts", False) or outcome not in OUTCOMES:
        return False
    try:
        from .. import telemetry
        telemetry.capture("brain_choice", {"kind": str(kind)[:40], "outcome": outcome, "v": version})
        return True
    except Exception:
        return False


def aggregate(events, version):
    """[{kind, outcome[, count]}] -> shared file data. Used by the daily GitHub job (and the tests)."""
    kinds = {}
    for e in events:
        k, o = str(e.get("kind", ""))[:40], e.get("outcome")
        if not k or o not in OUTCOMES:
            continue
        c = kinds.setdefault(k, {o2: 0 for o2 in OUTCOMES})
        c[o] += max(0, int(e.get("count", 1) or 0))
    out = {}
    for k, c in kinds.items():
        yes = c["kept"] + 0.5 * c["changed"]
        no = c["skipped"] + 2 * c["undone"]
        n = sum(c.values())
        out[k] = {"keep_rate": round(yes / max(1e-9, yes + no), 4) if yes + no else 0.5, "n": n}
    return {"version": int(version), "updated": time.strftime("%Y-%m-%d"), "kinds": out}
