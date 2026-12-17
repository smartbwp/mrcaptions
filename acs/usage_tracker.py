"""Reusable Usage Tracking & Smart Sorting service across all MrCaptions asset libraries."""
from __future__ import annotations

import json
import os
import time
from typing import Callable, Iterable, Sequence, TypeVar

from .paths import USERDATA

USAGE_FILE = os.path.join(USERDATA, "usage_history.json")
SORT_OPTIONS = (
    ("most_used", "Most Used"),
    ("recent", "Recently Used"),
    ("favorites", "Favorites"),
    ("az", "A–Z"),
    ("default", "Default"),
)

_T = TypeVar("_T")


class UsageTracker:
    """Persistent usage tracker & stable multi-mode sorter shared across all libraries."""

    def __init__(self, path: str = USAGE_FILE):
        self.path = path
        self._data: dict[str, dict[str, dict]] = {}
        self._last_fire: dict[tuple[str, str], float] = {}
        self._load()

    def _load(self):
        if os.path.isfile(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    self._data = raw
            except Exception:
                self._data = {}

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def record(self, asset_type: str, asset_id: str, dedup_sec: float = 0.25) -> bool:
        """Increment usage count ONLY on actual application; deduplicates rapid double-fires."""
        atype = str(asset_type or "").strip()
        aid = str(asset_id or "").strip()
        if not atype or not aid:
            return False
        now = time.time()
        key = (atype, aid)
        if dedup_sec > 0 and (now - self._last_fire.get(key, 0.0)) < dedup_sec:
            return False
        self._last_fire[key] = now

        bucket = self._data.setdefault(atype, {})
        rec = bucket.get(aid)
        if not isinstance(rec, dict):
            rec = {"asset_id": aid, "asset_type": atype, "count": 0, "first_used": now, "last_used": now}
            bucket[aid] = rec
        rec["count"] = int(rec.get("count", 0)) + 1
        if not rec.get("first_used"):
            rec["first_used"] = now
        rec["last_used"] = now
        self.save()
        return True

    def stats(self, asset_type: str, asset_id: str) -> dict:
        return dict(self._data.get(asset_type, {}).get(str(asset_id), {"count": 0, "last_used": 0.0, "first_used": 0.0}))

    def count(self, asset_type: str, asset_id: str) -> int:
        return int(self._data.get(asset_type, {}).get(str(asset_id), {}).get("count", 0))

    def last_used(self, asset_type: str, asset_id: str) -> float:
        return float(self._data.get(asset_type, {}).get(str(asset_id), {}).get("last_used", 0.0))

    def sort_items(
        self,
        asset_type: str,
        items: Sequence[_T],
        get_id: Callable[[_T], str],
        get_name: Callable[[_T], str],
        sort_mode: str = "most_used",
        favorites: Iterable[str] = (),
    ) -> list[_T]:
        """Stably sort any library item sequence according to sort_mode."""
        if sort_mode == "default" or not items:
            return list(items)
        favs = set(favorites or ())
        indexed = list(enumerate(items))

        if sort_mode == "az":
            indexed.sort(key=lambda pair: ((get_name(pair[1]) or "").lower(), pair[0]))
        elif sort_mode == "recent":
            indexed.sort(key=lambda pair: (-self.last_used(asset_type, get_id(pair[1])), pair[0]))
        elif sort_mode == "favorites":
            indexed.sort(
                key=lambda pair: (
                    0 if get_id(pair[1]) in favs else 1,
                    -self.count(asset_type, get_id(pair[1])),
                    -self.last_used(asset_type, get_id(pair[1])),
                    pair[0],
                )
            )
        else:  # most_used (default)
            indexed.sort(
                key=lambda pair: (
                    -self.count(asset_type, get_id(pair[1])),
                    -self.last_used(asset_type, get_id(pair[1])),
                    pair[0],
                )
            )
        return [pair[1] for pair in indexed]

    def reset_usage(self, asset_type: str | None = None):
        """Reset usage counts & timestamps for one library or all libraries, keeping Favorites untouched."""
        if asset_type:
            self._data.pop(asset_type, None)
        else:
            self._data.clear()
        self._last_fire.clear()
        self.save()


USAGE = UsageTracker()
