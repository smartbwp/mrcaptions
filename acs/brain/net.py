"""Online / PC-only switch for the brain, and a queue for work that has to wait for the internet.

Settings (settings.json):
    brain_net_mode   "auto"    - use online services when the internet works, the PC when it does not (default)
                     "pc_only" - never use the internet for brain work
    brain_server_url  optional MrCaptions brain server. Empty by default: there is no server yet, so "online" work
                      uses the free services the app already supports (Pexels, Pixabay, Freesound, Groq/Gemini with
                      the user's own keys) and everything else runs on the PC.

Work that needs the internet while the PC is offline (looking up stock clips, reading viewer drop-off from YouTube)
is put in the queue and runs by itself once the internet is back.
"""
import json
import os
import socket
import threading
import time

from .store import BRAIN_DIR

QUEUE_FILE = os.path.join(BRAIN_DIR, "queue.json")
MODES = ("auto", "pc_only")
CHECK_EVERY = 30.0       # seconds an online/offline answer is trusted
MAX_TRIES = 5
_PROBES = (("1.1.1.1", 443), ("8.8.8.8", 443), ("www.google.com", 443))

_state = {"t": 0.0, "online": False}
_lock = threading.Lock()


def mode(settings):
    m = (settings or {}).get("brain_net_mode", "auto")
    return m if m in MODES else "auto"


def is_online(force=False, timeout=1.5, probes=_PROBES):
    """True when a TCP connection to a well-known host works. Cached for CHECK_EVERY seconds so the UI can ask
    often without slowing down."""
    with _lock:
        if not force and time.monotonic() - _state["t"] < CHECK_EVERY:
            return _state["online"]
    ok = False
    for host, port in probes:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                ok = True
                break
        except OSError:
            continue
    with _lock:
        _state.update(t=time.monotonic(), online=ok)
    return ok


def can_use_internet(settings, online_fn=is_online):
    return mode(settings) == "auto" and bool(online_fn())


def status(settings, online_fn=is_online):
    """For the top-bar chip: ("online" | "offline" | "pc_only", plain text)."""
    if mode(settings) == "pc_only":
        return "pc_only", "Brain: this PC only"
    if online_fn():
        return "online", "Brain: internet on"
    return "offline", "Brain: no internet"


class WaitQueue:
    """Jobs that need the internet. Kept on disk so they survive closing the app or a power cut.

    job = {"id", "kind", "payload", "tries", "added", "error"}; `handlers[kind](payload)` does the work and returns
    True when done. A job that keeps failing is dropped after MAX_TRIES so it can never loop forever."""

    def __init__(self, path=QUEUE_FILE):
        self.path = path
        self._lock = threading.RLock()
        self.jobs = []
        try:
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
            if isinstance(d, list):
                self.jobs = [j for j in d if isinstance(j, dict) and j.get("kind")]
        except (OSError, ValueError):
            pass

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.jobs, fh, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def add(self, kind, payload, key=None):
        """Queue a job; a job with the same `key` replaces the older one (no duplicates)."""
        with self._lock:
            if key is not None:
                self.jobs = [j for j in self.jobs if j.get("key") != key]
            job = {"id": "%d_%d" % (int(time.time() * 1000), len(self.jobs)), "kind": kind, "payload": payload,
                   "key": key, "tries": 0, "added": time.time(), "error": ""}
            self.jobs.append(job)
            self._save()
            return job["id"]

    def pending(self, kind=None):
        return [j for j in self.jobs if kind is None or j["kind"] == kind]

    def run(self, handlers, settings=None, online_fn=is_online):
        """Run every waiting job whose kind has a handler, if the internet may be used now.
        Returns (done, failed, left)."""
        if settings is not None and not can_use_internet(settings, online_fn):
            return 0, 0, len(self.jobs)
        if settings is None and not online_fn():
            return 0, 0, len(self.jobs)
        done = failed = 0
        with self._lock:
            jobs = list(self.jobs)
        for j in jobs:
            fn = handlers.get(j["kind"])
            if fn is None:
                continue
            try:
                ok = bool(fn(j["payload"]))
                err = ""
            except Exception as e:  # a broken job must never stop the others
                ok, err = False, str(e)[:200]
            with self._lock:
                if ok:
                    self.jobs = [x for x in self.jobs if x["id"] != j["id"]]
                    done += 1
                else:
                    j["tries"] += 1
                    j["error"] = err
                    if j["tries"] >= MAX_TRIES:
                        self.jobs = [x for x in self.jobs if x["id"] != j["id"]]
                    failed += 1
                self._save()
        return done, failed, len(self.jobs)

    def clear(self):
        with self._lock:
            self.jobs = []
            self._save()
