"""Adaptive performance profiles (4GB Ultra Low -> 64GB+ High Performance) & decision policy with hysteresis.

Hardware tiers (classify_tier):
  Ultra Low-End  up to ~5.5 GB RAM      -> "Ultra Low"        (360p proxies, ~1.2 GB app budget)
  Low-End        up to ~10 GB or 2 CPU threads -> "Low Memory" (480p proxies)
  Mid-Range      up to ~20 GB           -> "Balanced"
  High-End       more                   -> "Performance" / "High Performance"
"""
from dataclasses import dataclass, field

PROFILE_MODES = ("Auto", "Ultra Low", "Low Memory", "Balanced", "Performance", "High Performance")
TIERS = ("Ultra Low-End", "Low-End", "Mid-Range", "High-End")

# User limits from Performance settings (System Guardian window), applied to exports and FFmpeg jobs.
EXPORT_CPU_CHOICES = (("auto", "Auto"), ("25", "25% (quietest)"), ("50", "50%"), ("75", "75%"), ("100", "100% (fastest)"))
FF_MEM_CHOICES = ((0, "No limit"), (1024, "1 GB"), (1536, "1.5 GB"), (2048, "2 GB"), (3072, "3 GB"), (4096, "4 GB"))
USER_LIMITS = {"export_cpu": "auto", "ffmpeg_mem_mb": 0, "proxy_enabled": True}


def apply_user_limits(settings: dict):
    """Read the limits from settings and apply them (FFmpeg memory cap travels in an env var to the job guard)."""
    import os
    st = settings or {}
    cpu = str(st.get("export_cpu", "auto"))
    USER_LIMITS["export_cpu"] = cpu if cpu in dict(EXPORT_CPU_CHOICES) else "auto"
    try:
        mem = int(st.get("ffmpeg_mem_mb", 0) or 0)
    except (TypeError, ValueError):
        mem = 0
    USER_LIMITS["ffmpeg_mem_mb"] = mem if mem in dict(FF_MEM_CHOICES) else 0
    USER_LIMITS["proxy_enabled"] = bool(st.get("proxy_enabled", True))
    if USER_LIMITS["ffmpeg_mem_mb"]:
        os.environ["MRC_FF_MEM_MB"] = str(USER_LIMITS["ffmpeg_mem_mb"])
    else:
        os.environ.pop("MRC_FF_MEM_MB", None)
    try:
        from .media_proxy import PROXY_ENGINE
        PROXY_ENGINE.configure(enabled=USER_LIMITS["proxy_enabled"])
    except Exception:
        pass
    return dict(USER_LIMITS)


def export_thread_limit(cpu_threads: int):
    """Threads an export may use under the user's CPU limit, or None for the automatic choice."""
    pct = USER_LIMITS.get("export_cpu", "auto")
    if pct == "auto":
        return None
    return max(1, int(round(max(1, int(cpu_threads or 1)) * int(pct) / 100.0)))


@dataclass
class PerfProfile:
    name: str
    proxy_height: int          # 360 | 480 | 720 | 1080
    frame_cache_mb: int        # decoded timeline frames LRU cap
    thumb_cache_items: int     # thumbnail QPixmap/QImage cap
    fx_cache_mb: int           # rendered effect preview cache cap
    waveform_cache_items: int  # cached waveform audio buffers
    max_bg_workers: int        # shared background worker ceiling
    prefetch_frames: int       # playback look-ahead frame count
    allow_local_ai: bool       # whether local GGUF/Ollama heavy inference allowed by default
    os_headroom_gb: float      # minimum RAM always reserved for OS + stability
    app_budget_mb: int = 3000  # MrCaptions' own memory target; above it caches are trimmed
    lightweight_fx: bool = False  # preview effects at reduced size while playing


PROFILES = {
    "Ultra Low": PerfProfile(
        name="Ultra Low", proxy_height=360, frame_cache_mb=64, thumb_cache_items=80,
        fx_cache_mb=32, waveform_cache_items=12, max_bg_workers=2, prefetch_frames=1,
        allow_local_ai=False, os_headroom_gb=0.6, app_budget_mb=1200, lightweight_fx=True,
    ),
    "Low Memory": PerfProfile(
        name="Low Memory", proxy_height=480, frame_cache_mb=128, thumb_cache_items=120,
        fx_cache_mb=64, waveform_cache_items=24, max_bg_workers=2, prefetch_frames=1,
        allow_local_ai=False, os_headroom_gb=1.2, app_budget_mb=1800, lightweight_fx=True,
    ),
    "Balanced": PerfProfile(
        name="Balanced", proxy_height=480, frame_cache_mb=320, thumb_cache_items=280,
        fx_cache_mb=160, waveform_cache_items=60, max_bg_workers=4, prefetch_frames=3,
        allow_local_ai=True, os_headroom_gb=2.5, app_budget_mb=3000,
    ),
    "Performance": PerfProfile(
        name="Performance", proxy_height=720, frame_cache_mb=768, thumb_cache_items=600,
        fx_cache_mb=384, waveform_cache_items=120, max_bg_workers=6, prefetch_frames=5,
        allow_local_ai=True, os_headroom_gb=3.5, app_budget_mb=6000,
    ),
    "High Performance": PerfProfile(
        name="High Performance", proxy_height=1080, frame_cache_mb=1536, thumb_cache_items=1200,
        fx_cache_mb=768, waveform_cache_items=240, max_bg_workers=8, prefetch_frames=8,
        allow_local_ai=True, os_headroom_gb=4.5, app_budget_mb=12000,
    ),
}


def classify_tier(total_ram_gb: float, cpu_threads: int, has_dedicated_gpu: bool = False, vram_gb: float = 0.0) -> tuple:
    """-> (tier name, profile name). RAM decides first; few CPU threads cap the tier; a real GPU lifts a big PC."""
    ram = float(total_ram_gb or 0.0)
    thr = int(cpu_threads or 0)
    if 0 < ram <= 5.5:
        return "Ultra Low-End", "Ultra Low"
    if ram <= 10.0 or (0 < thr <= 2):
        return "Low-End", "Low Memory"
    if ram <= 20.0 or thr <= 4:
        return "Mid-Range", "Balanced"
    if ram > 48.0 and thr >= 12:
        return "High-End", "High Performance"
    return "High-End", "Performance" if (has_dedicated_gpu or vram_gb >= 4.0 or ram > 28.0) else "Balanced"


def tier_of_profile(name: str) -> str:
    return {"Ultra Low": "Ultra Low-End", "Low Memory": "Low-End", "Balanced": "Mid-Range"}.get(name, "High-End")


def select_initial_profile(total_ram_gb: float, cpu_threads: int, has_dedicated_gpu: bool, mode_pref: str = "Auto",
                           vram_gb: float = 0.0) -> PerfProfile:
    if mode_pref in PROFILES:
        return PROFILES[mode_pref]
    return PROFILES[classify_tier(total_ram_gb, cpu_threads, has_dedicated_gpu, vram_gb)[1]]


def compute_protection_level(snap: dict, timeline_complexity: dict = None, app_budget_mb: float = None) -> tuple:
    """Deterministic multi-signal protection state -> (level, reasons).
    Levels: NORMAL | WARNING | HIGH_PRESSURE | CRITICAL | RECOVERY."""
    reasons = []
    avail_gb = float(snap.get("ram_avail_gb") or 0.0)
    tot_gb = max(1.0, float(snap.get("ram_total_gb") or 8.0))
    load_pct = float(snap.get("ram_load_pct") or 0.0)
    cpu_pct = float(snap.get("cpu_util_pct") or 0.0)
    disk_free_gb = snap.get("disk_free_gb")
    gpu_temp = snap.get("gpu_temp_c")
    cpu_temp = snap.get("cpu_temp_c")
    vram_free_ratio = None
    if snap.get("vram_total_gb") and float(snap["vram_total_gb"]) > 0 and snap.get("vram_used_gb") is not None:
        vram_free_ratio = 1.0 - (float(snap["vram_used_gb"]) / float(snap["vram_total_gb"]))
    ram_slope_mb_min = float(snap.get("ram_slope_mb_min") or 0.0)

    app_mb = float(snap.get("app_private_mb") or snap.get("app_ws_mb") or 0.0)
    small = tot_gb < 6.0  # a 4 GB PC normally runs at 75-90% load with under 1.5 GB free: that alone is not pressure

    # Critical checks (OS headroom / severe disk / severe thermal)
    if small:
        min_crit_ram, crit_load = 0.35, 97.0
    else:
        min_crit_ram, crit_load = (max(0.85, tot_gb * 0.07), 93.0) if tot_gb < 12.0 else (max(1.3, tot_gb * 0.06), 93.0)
    if (avail_gb > 0 and avail_gb < min_crit_ram) or load_pct >= crit_load:
        reasons.append(f"Low available RAM ({avail_gb:.2f} GB, {load_pct:.0f}% used)")
    if disk_free_gb is not None and disk_free_gb < 0.75:
        reasons.append(f"Critically low disk space ({disk_free_gb:.2f} GB free)")
    if gpu_temp is not None and gpu_temp >= 92.0:
        reasons.append(f"High GPU thermal ({gpu_temp:.0f}°C)")
    if cpu_temp is not None and cpu_temp >= 95.0:
        reasons.append(f"High CPU thermal ({cpu_temp:.0f}°C)")
    if reasons:
        return "CRITICAL", reasons

    # High Pressure checks
    if small:
        min_hp_ram, hp_load = 0.6, 94.0
    else:
        min_hp_ram, hp_load = (max(1.0, tot_gb * 0.12) if tot_gb < 12.0 else max(2.2, tot_gb * 0.10)), 86.0
    if (avail_gb > 0 and avail_gb < min_hp_ram) or load_pct >= hp_load:
        reasons.append(f"Memory pressure ({avail_gb:.2f} GB free, {load_pct:.0f}% load)")
    if app_budget_mb and app_mb > app_budget_mb * 1.15:
        reasons.append(f"MrCaptions is using {app_mb:.0f} MB (target {app_budget_mb:.0f} MB)")
    if vram_free_ratio is not None and vram_free_ratio < 0.10:
        reasons.append("GPU VRAM pressure (<10% free)")
    if cpu_pct >= 92.0:
        reasons.append(f"Sustained high CPU load ({cpu_pct:.0f}%)")
    if gpu_temp is not None and gpu_temp >= 85.0:
        reasons.append(f"Elevated GPU temp ({gpu_temp:.0f}°C)")
    if ram_slope_mb_min > 450.0 and load_pct >= 78.0:
        reasons.append(f"Rapid memory growth (+{ram_slope_mb_min:.0f} MB/min)")
    if reasons:
        return "HIGH_PRESSURE", reasons

    # Warning checks
    warn_load = 90.0 if small else 76.0
    over_budget = bool(app_budget_mb and app_mb > app_budget_mb * 0.9)
    if load_pct >= warn_load or (disk_free_gb is not None and disk_free_gb < 3.0) or cpu_pct >= 80.0 or over_budget:
        if over_budget:
            reasons.append(f"MrCaptions memory near its target ({app_mb:.0f}/{app_budget_mb:.0f} MB)")
        if load_pct >= warn_load:
            reasons.append(f"RAM usage elevated ({load_pct:.0f}%)")
        if disk_free_gb is not None and disk_free_gb < 3.0:
            reasons.append(f"Disk space low ({disk_free_gb:.1f} GB)")
        if cpu_pct >= 80.0:
            reasons.append(f"CPU load elevated ({cpu_pct:.0f}%)")
        return "WARNING", reasons

    return "NORMAL", ["System healthy"]
