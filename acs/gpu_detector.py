"""GPU & acceleration detector: NVIDIA (nvidia-smi + CUDA/NVENC/NVDEC), Intel QSV, AMD AMF, and live telemetry."""
import json
import os
import subprocess

NOWIN = 0x08000000 if os.name == "nt" else 0


def _run(cmd, timeout=4):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NOWIN)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _nvidia_smi():
    out = _run([
        "nvidia-smi",
        "--query-gpu=name,driver_version,memory.total,memory.free,utilization.gpu,temperature.gpu",
        "--format=csv,noheader,nounits",
    ])
    if not out:
        return None
    parts = [p.strip() for p in out.splitlines()[0].split(",")]
    if len(parts) < 5:
        return None
    try:
        vram_tot = round(float(parts[2]) / 1024.0, 2)
    except ValueError:
        vram_tot = 0.0
    try:
        vram_free = round(float(parts[3]) / 1024.0, 2)
    except ValueError:
        vram_free = 0.0
    try:
        util = float(parts[4])
    except ValueError:
        util = None
    temp = None
    if len(parts) >= 6:
        try:
            temp = float(parts[5])
        except ValueError:
            temp = None
    return {
        "vendor": "nvidia",
        "name": parts[0],
        "driver": parts[1],
        "vram_gb": vram_tot,
        "vram_free_gb": vram_free,
        "util_pct": util,
        "temp_c": temp,
    }


def _wmi_gpus():
    out = _run([
        "powershell", "-NoProfile", "-Command",
        "Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion,AdapterRAM | ConvertTo-Json -Compress",
    ], timeout=5)
    if not out:
        return []
    try:
        data = json.loads(out)
        if isinstance(data, dict):
            data = [data]
        gpus = []
        for g in data:
            name = (g.get("Name") or "").strip()
            if not name:
                continue
            low = name.lower()
            if "microsoft basic" in low or "virtual" in low or "remote" in low:
                continue
            vendor = "nvidia" if "nvidia" in low else ("amd" if ("amd" in low or "radeon" in low) else ("intel" if "intel" in low else "other"))
            try:
                ram_b = int(g.get("AdapterRAM") or 0)
                vram = round(ram_b / (1024 ** 3), 2) if ram_b > 0 else 0.0
            except Exception:
                vram = 0.0
            gpus.append({
                "vendor": vendor,
                "name": name,
                "driver": (g.get("DriverVersion") or "").strip(),
                "vram_gb": vram,
            })
        return gpus
    except Exception:
        return []


def detect_gpus(ffmpeg_caps=None):
    """Detect physical GPUs and correlate them with tested FFmpeg hardware acceleration capabilities."""
    gpus = []
    nv = _nvidia_smi()
    wmi = _wmi_gpus()
    seen_names = set()
    if nv:
        gpus.append(nv)
        seen_names.add(nv["name"].lower())
    for g in wmi:
        if g["name"].lower() not in seen_names:
            gpus.append(g)
            seen_names.add(g["name"].lower())

    primary = gpus[0] if gpus else {"vendor": "none", "name": "None / Integrated", "driver": "", "vram_gb": 0.0}
    has_nv_hw = bool(nv) or any(g["vendor"] == "nvidia" for g in gpus)
    has_intel_hw = any(g["vendor"] == "intel" for g in gpus)
    has_amd_hw = any(g["vendor"] == "amd" for g in gpus)

    ff_enc = set((ffmpeg_caps or {}).get("tested_encoders") or [])
    ff_dec = set((ffmpeg_caps or {}).get("hwaccels") or [])

    return {
        "gpus": gpus,
        "primary": primary,
        "nvidia": {
            "present": has_nv_hw,
            "cuda": has_nv_hw and ("cuda" in ff_dec or bool(nv)),
            "nvenc": "h264_nvenc" in ff_enc or "hevc_nvenc" in ff_enc,
            "nvenc_h264": "h264_nvenc" in ff_enc,
            "nvenc_hevc": "hevc_nvenc" in ff_enc,
            "nvenc_av1": "av1_nvenc" in ff_enc,
            "nvdec": has_nv_hw and ("cuda" in ff_dec or "nvdec" in ff_dec or bool(nv)),
            "vram_gb": nv["vram_gb"] if nv else primary.get("vram_gb", 0.0),
            "driver": nv["driver"] if nv else primary.get("driver", ""),
        },
        "intel": {
            "present": has_intel_hw,
            "qsv": "h264_qsv" in ff_enc or "hevc_qsv" in ff_enc,
            "qsv_h264": "h264_qsv" in ff_enc,
            "qsv_hevc": "hevc_qsv" in ff_enc,
            "qsv_av1": "av1_qsv" in ff_enc,
        },
        "amd": {
            "present": has_amd_hw,
            "amf": "h264_amf" in ff_enc or "hevc_amf" in ff_enc,
            "amf_h264": "h264_amf" in ff_enc,
            "amf_hevc": "hevc_amf" in ff_enc,
            "amf_av1": "av1_amf" in ff_enc,
        },
    }


def live_gpu_stats():
    """Lightweight NVIDIA telemetry for ExportMonitor (~30ms call; cache/throttle in caller)."""
    nv = _nvidia_smi()
    if not nv:
        return None
    vram_used = round(max(0.0, nv["vram_gb"] - nv["vram_free_gb"]), 2)
    return {
        "name": nv["name"],
        "gpu_util_pct": nv["util_pct"],
        "vram_used_gb": vram_used,
        "vram_total_gb": nv["vram_gb"],
        "gpu_temp_c": nv.get("temp_c"),
    }
