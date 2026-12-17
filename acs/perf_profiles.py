"""Adaptive performance profiles (8GB Low Memory -> 64GB+ High Performance) & decision policy with hysteresis."""
from dataclasses import dataclass

PROFILE_MODES = ("Auto", "Low Memory", "Balanced", "Performance", "High Performance")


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


PROFILES = {
    "Low Memory": PerfProfile(
        name="Low Memory", proxy_height=360, frame_cache_mb=128, thumb_cache_items=120,
        fx_cache_mb=64, waveform_cache_items=24, max_bg_workers=2, prefetch_frames=1,
        allow_local_ai=False, os_headroom_gb=1.8,
    ),
    "Balanced": PerfProfile(
        name="Balanced", proxy_height=480, frame_cache_mb=320, thumb_cache_items=280,
        fx_cache_mb=160, waveform_cache_items=60, max_bg_workers=4, prefetch_frames=3,
        allow_local_ai=True, os_headroom_gb=2.5,
    ),
    "Performance": PerfProfile(
        name="Performance", proxy_height=720, frame_cache_mb=768, thumb_cache_items=600,
        fx_cache_mb=384, waveform_cache_items=120, max_bg_workers=6, prefetch_frames=5,
        allow_local_ai=True, os_headroom_gb=3.5,
    ),
    "High Performance": PerfProfile(
        name="High Performance", proxy_height=1080, frame_cache_mb=1536, thumb_cache_items=1200,
        fx_cache_mb=768, waveform_cache_items=240, max_bg_workers=8, prefetch_frames=8,
        allow_local_ai=True, os_headroom_gb=4.5,
    ),
}


def select_initial_profile(total_ram_gb: float, cpu_threads: int, has_dedicated_gpu: bool, mode_pref: str = "Auto") -> PerfProfile:
    if mode_pref in PROFILES:
        return PROFILES[mode_pref]
    if total_ram_gb <= 10.0 or cpu_threads <= 4:
        return PROFILES["Low Memory"]
    if total_ram_gb <= 20.0:
        return PROFILES["Balanced"]
    if total_ram_gb <= 48.0:
        return PROFILES["Performance"]
    return PROFILES["High Performance"]


def compute_protection_level(snap: dict, timeline_complexity: dict = None) -> tuple:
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

    # Critical checks (OS headroom / severe disk / severe thermal)
    min_crit_ram = max(0.85, tot_gb * 0.07) if tot_gb < 12.0 else max(1.3, tot_gb * 0.06)
    if (avail_gb > 0 and avail_gb < min_crit_ram) or load_pct >= 93.0:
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
    min_hp_ram = max(1.5, tot_gb * 0.12) if tot_gb < 12.0 else max(2.2, tot_gb * 0.10)
    if (avail_gb > 0 and avail_gb < min_hp_ram) or load_pct >= 86.0:
        reasons.append(f"Memory pressure ({avail_gb:.2f} GB free, {load_pct:.0f}% load)")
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
    if load_pct >= 76.0 or (disk_free_gb is not None and disk_free_gb < 3.0) or cpu_pct >= 80.0:
        if load_pct >= 76.0:
            reasons.append(f"RAM usage elevated ({load_pct:.0f}%)")
        if disk_free_gb is not None and disk_free_gb < 3.0:
            reasons.append(f"Disk space low ({disk_free_gb:.1f} GB)")
        if cpu_pct >= 80.0:
            reasons.append(f"CPU load elevated ({cpu_pct:.0f}%)")
        return "WARNING", reasons

    return "NORMAL", ["System healthy"]
