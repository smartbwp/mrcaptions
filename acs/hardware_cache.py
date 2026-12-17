"""Persistent local hardware + benchmark cache (userdata/hardware_profile.json).
Detects when CPU/GPU/driver/FFmpeg changes so benchmarks are reused without wasting time on every export."""
import json
import os

from .paths import USERDATA

CACHE_FILE = os.path.join(USERDATA, "hardware_profile.json")


def signature(hw_info, gpu_info, ff_caps):
    """Stable fingerprint of the current PC + GPU driver + FFmpeg binary."""
    pri = (gpu_info or {}).get("primary") or {}
    cpu = (hw_info or {}).get("cpu") or {}
    return "|".join([
        str(cpu.get("model", "")),
        str(cpu.get("threads", 0)),
        str(hw_info.get("ram_total_gb", 0)),
        str(pri.get("name", "")),
        str(pri.get("driver", "")),
        str((ff_caps or {}).get("ffmpeg_version", "")),
    ])


def load_cache():
    if not os.path.isfile(CACHE_FILE):
        return {}
    try:
        with open(CACHE_FILE, encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_cache(data):
    try:
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def get_valid_cache(sig):
    d = load_cache()
    if d.get("signature") == sig and isinstance(d.get("benchmarks"), dict):
        return d
    return None
