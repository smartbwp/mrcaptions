"""Settings advice for this PC: what it has (graphics card, its memory, RAM, CPU cores) -> the caption model,
the processor and Quick captions that suit it, and what is still missing (the model, the GPU pack)."""
import ctypes
import os
import subprocess

_INFO = None


def _ram_gb():
    class MS(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    ("avail", ctypes.c_ulonglong), ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong),
                    ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ave", ctypes.c_ulonglong)]
    try:
        m = MS()
        m.len = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return round(m.total / 1024 ** 3)
    except Exception:
        return 0


def _run(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=6, creationflags=0x08000000)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def pc_info():
    """{"gpu": name or "", "vram": GB (NVIDIA only), "nvidia": bool, "ram": GB, "cores": n} - read once."""
    global _INFO
    if _INFO is not None:
        return _INFO
    gpu, vram, nv = "", 0, False
    out = _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    if out:
        name, _, mem = out.splitlines()[0].rpartition(",")
        gpu, nv = name.strip(), True
        try:
            vram = round(float(mem) / 1024)
        except ValueError:
            vram = 0
    else:
        out = _run(["powershell", "-NoProfile", "-Command",
                    "(Get-CimInstance Win32_VideoController | Select-Object -First 1).Name"])
        gpu = out.splitlines()[0].strip() if out else ""
        nv = "nvidia" in gpu.lower()
    _INFO = {"gpu": gpu, "vram": vram, "nvidia": nv, "ram": _ram_gb(), "cores": os.cpu_count() or 2}
    return _INFO


def advise(info, installed, gpu_state):
    """-> {"model", "device", "fast", "why", "missing": [("model", name) / ("gpu_pack", "")]}"""
    ram, cores = info.get("ram") or 0, info.get("cores") or 2
    if info.get("nvidia") and (info.get("vram") or 0) >= 6:
        model, device, fast, why = "large-v3-turbo", "auto", False, "strong_gpu"
    elif info.get("nvidia") and (info.get("vram") or 0) >= 4:
        model, device, fast, why = "medium", "auto", False, "gpu"
    elif info.get("nvidia"):
        model, device, fast, why = "small", "auto", False, "gpu"
    elif ram >= 16 and cores >= 8:
        model, device, fast, why = "small", "cpu", False, "good_cpu"
    elif ram >= 8 and cores >= 4:
        model, device, fast, why = "base", "cpu", False, "mid_cpu"
    else:
        model, device, fast, why = "tiny", "cpu", True, "old_pc"
    missing = []
    if model not in installed:
        missing.append(("model", model))
    if info.get("nvidia") and gpu_state == "no_pack":
        missing.append(("gpu_pack", ""))
    return {"model": model, "device": device, "fast": fast, "why": why, "missing": missing}
