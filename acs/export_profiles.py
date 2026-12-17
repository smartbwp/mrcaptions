"""Intelligent export quality presets without silently altering output resolution or frame rate."""

PRESETS = {
    "Fastest Export": {
        "key": "fastest",
        "quality": "fast",
        "fast": True,
        "compress": False,
        "compress_level": "low",
        "codec_pref": "h264",
        "audio_bitrate": "192k",
        "desc": "Maximum speed with clean YouTube quality",
    },
    "Balanced": {
        "key": "balanced",
        "quality": "high",
        "fast": True,
        "compress": False,
        "compress_level": "normal",
        "codec_pref": "h264",
        "audio_bitrate": "192k",
        "desc": "Fast export with high visual fidelity",
    },
    "High Quality": {
        "key": "high_quality",
        "quality": "high",
        "fast": False,
        "compress": False,
        "compress_level": "low",
        "codec_pref": "h264",
        "audio_bitrate": "256k",
        "desc": "Crispest rendering with highest detail",
    },
    "Best Compression": {
        "key": "best_compression",
        "quality": "high",
        "fast": True,
        "compress": "extreme",
        "compress_level": "extreme",
        "codec_pref": "hevc",
        "audio_bitrate": "96k",
        "desc": "Smallest file size (H.265/HEVC) without visible loss",
    },
    "Custom": {
        "key": "custom",
        "desc": "User-customized export settings",
    },
}

PRESET_NAMES = ("Fastest Export", "Balanced", "High Quality", "Best Compression", "Custom")


def preset_config(name, fast=None, quality=None, compress=None):
    """Resolve preset defaults merged with any explicit Custom overrides."""
    p = PRESETS.get(name) or PRESETS["Balanced"]
    if name == "Custom" or not p.get("key") or p["key"] == "custom":
        lvl = compress if compress in ("extreme", "normal", "low") else ("normal" if compress else False)
        return {
            "name": "Custom",
            "quality": quality or "high",
            "fast": bool(fast),
            "compress": lvl,
            "codec_pref": "hevc" if lvl else "h264",
            "audio_bitrate": {"extreme": "96k", "normal": "128k", "low": "160k"}.get(lvl, "192k"),
        }
    out = dict(p)
    out["name"] = name
    return out
