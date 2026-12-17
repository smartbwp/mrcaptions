"""Automatic PC hardware detection: CPU, RAM, OS, architecture, ISA features, and storage type/space."""
import ctypes
import os
import platform
import shutil
import subprocess

NOWIN = 0x08000000 if os.name == "nt" else 0


def _run(cmd, timeout=5):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NOWIN)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _win_mem():
    """Return (total_gb, avail_gb, load_pct). MRC_SIMULATE_RAM_GB=4 makes a bigger PC report itself as a
    4 GB one (diagnostics and testing of the low-end profile)."""
    tot, avail, load = _real_mem()
    sim = os.environ.get("MRC_SIMULATE_RAM_GB")
    if sim:
        try:
            st = float(sim)
            if st > 0 and (tot <= 0 or st < tot):
                used = max(0.0, tot - avail) if tot > 0 else 0.0
                avail = round(max(0.1, min(avail, st - max(used, st * 0.7))), 2)  # a 4 GB Windows PC is ~70% used at idle
                tot, load = st, int(round(100.0 * (st - avail) / st))
        except ValueError:
            pass
    return tot, avail, load


def _real_mem():
    """(total_gb, avail_gb, load_pct) using GlobalMemoryStatusEx, or /proc/meminfo off Windows."""
    if os.name != "nt":
        try:
            kv = {}
            for ln in open("/proc/meminfo"):
                k, v = ln.split(":", 1)
                kv[k] = float(v.split()[0]) / (1024.0 ** 2)
            tot, avail = kv["MemTotal"], kv.get("MemAvailable", kv.get("MemFree", 0.0))
            return round(tot, 2), round(avail, 2), int(round(100.0 * (tot - avail) / tot)) if tot else 0
        except Exception:
            return 0.0, 0.0, 0
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    try:
        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        gb = 1024 ** 3
        return round(m.ullTotalPhys / gb, 2), round(m.ullAvailPhys / gb, 2), int(m.dwMemoryLoad)
    except Exception:
        return 0.0, 0.0, 0


def _cpu_details(quick=False):
    model = platform.processor() or "Unknown CPU"
    phys_cores = None
    logical = os.cpu_count() or 2
    isa = []
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                val, _ = winreg.QueryValueEx(k, "ProcessorNameString")
                if val:
                    model = str(val).strip()
        except Exception:
            pass
        # Windows IsProcessorFeaturePresent flags
        PF = {
            6: "SSE2",
            10: "SSE3",
            36: "SSE4.1",
            37: "SSE4.2",
            39: "AVX",
            40: "AVX2",
            41: "AVX512F",
        }
        try:
            fn = ctypes.windll.kernel32.IsProcessorFeaturePresent
            for code, name in PF.items():
                if fn(code):
                    isa.append(name)
        except Exception:
            pass
        out = "" if quick else _run(["powershell", "-NoProfile", "-Command",
                    "(Get-CimInstance Win32_Processor | Select-Object -First 1 -Property NumberOfCores,NumberOfLogicalProcessors | ConvertTo-Json -Compress)"], timeout=4)
        if out.startswith("{"):
            try:
                import json
                d = json.loads(out)
                phys_cores = int(d.get("NumberOfCores") or 0) or None
                logical = int(d.get("NumberOfLogicalProcessors") or logical)
            except Exception:
                pass
    return {
        "model": model,
        "physical_cores": phys_cores or max(1, logical // 2),
        "threads": logical,
        "arch": platform.machine() or "AMD64",
        "isa": isa,
    }


_DRIVE_TYPE_CACHE = {}


def storage_info(path=None, quick=False):
    """Detect free disk space and likely drive media type (SSD/NVMe/HDD/Unknown) for target path."""
    target = os.path.abspath(path or os.getcwd())
    while target and not os.path.exists(target):
        parent = os.path.dirname(target)
        if parent == target:
            break
        target = parent
    free_gb, total_gb = 0.0, 0.0
    try:
        du = shutil.disk_usage(target)
        gb = 1024 ** 3
        total_gb = round(du.total / gb, 1)
        free_gb = round(du.free / gb, 1)
    except Exception:
        pass
    drive = os.path.splitdrive(target)[0].rstrip(":")
    media_type = _DRIVE_TYPE_CACHE.get(drive, "Unknown")
    if os.name == "nt" and drive and drive not in _DRIVE_TYPE_CACHE and not quick:
        ps = (
            f"$p = Get-Partition -DriveLetter '{drive}' -ErrorAction SilentlyContinue; "
            f"if ($p) {{ $d = Get-PhysicalDisk -DeviceNumber $p.DiskNumber -ErrorAction SilentlyContinue; "
            f"if ($d) {{ \"$($d.BusType)|$($d.MediaType)\" }} }}"
        )
        res = _run(["powershell", "-NoProfile", "-Command", ps], timeout=4)
        if "|" in res:
            bus, mt = (x.strip() for x in res.split("|", 1))
            if "nvme" in bus.lower():
                media_type = "NVMe SSD"
            elif mt in ("SSD", "4"):
                media_type = "SSD"
            elif mt in ("HDD", "3"):
                media_type = "HDD"
            elif mt and mt != "Unspecified":
                media_type = mt
        _DRIVE_TYPE_CACHE[drive] = media_type
    return {"path": target, "drive": drive or "/", "type": media_type, "free_gb": free_gb, "total_gb": total_gb}


def detect_hardware(output_path=None, quick=False):
    """Gather CPU, RAM, OS, and storage specs. quick=True skips the PowerShell queries (each one can take
    1-4 s on an old PC), so it is safe to call from the UI thread."""
    cpu = _cpu_details(quick)
    total_ram, avail_ram, load_pct = _win_mem()
    stor = storage_info(output_path, quick)
    low_end = (cpu["threads"] <= 4 and total_ram < 8.5) or total_ram < 6.0 or avail_ram < 1.8
    return {
        "os": platform.system(),
        "os_version": platform.version(),
        "os_release": platform.release(),
        "arch": platform.machine(),
        "cpu": cpu,
        "ram_total_gb": total_ram,
        "ram_avail_gb": avail_ram,
        "ram_load_pct": load_pct,
        "storage": stor,
        "low_end_pc": bool(low_end),
    }


_LAST_CPU_TIMES = None


def cpu_load_pct():
    """Return total Windows CPU utilization percentage (0.0..100.0) from GetSystemTimes delta."""
    global _LAST_CPU_TIMES
    if os.name != "nt":
        return 0.0
    try:
        from ctypes import wintypes
        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return 0.0
        def _ft(f):
            return (f.dwHighDateTime << 32) | f.dwLowDateTime
        cur = (_ft(idle), _ft(kernel), _ft(user))
        prev = _LAST_CPU_TIMES
        _LAST_CPU_TIMES = cur
        if prev is None:
            return 0.0
        di = cur[0] - prev[0]
        dk = cur[1] - prev[1]
        du = cur[2] - prev[2]
        tot = dk + du
        if tot <= 0:
            return 0.0
        return round(max(0.0, min(100.0, (tot - di) * 100.0 / tot)), 1)
    except Exception:
        return 0.0


def app_memory_mb():
    """Return current process (working_set_mb, private_mb) or (None, None) if unavailable."""
    if os.name != "nt":
        try:
            kv = {}
            for ln in open("/proc/self/status"):
                if ln.startswith(("VmRSS", "RssAnon")):
                    k, v = ln.split(":", 1)
                    kv[k] = round(float(v.split()[0]) / 1024.0, 1)
            return kv.get("VmRSS"), kv.get("RssAnon", kv.get("VmRSS"))
        except Exception:
            return None, None
    try:
        from ctypes import wintypes
        class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t),
            ]
        pmc = PROCESS_MEMORY_COUNTERS_EX()
        pmc.cb = ctypes.sizeof(pmc)
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        fn = getattr(k32, "K32GetProcessMemoryInfo", None) or ctypes.windll.psapi.GetProcessMemoryInfo
        fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS_EX), wintypes.DWORD]
        fn.restype = wintypes.BOOL
        hproc = k32.GetCurrentProcess()
        if fn(hproc, ctypes.byref(pmc), pmc.cb):
            mb = 1024 * 1024
            return round(pmc.WorkingSetSize / mb, 1), round(pmc.PrivateUsage / mb, 1)
    except Exception:
        pass
    return None, None


def system_commit_gb():
    """Return (commit_used_gb, commit_limit_gb) or (None, None) when unavailable."""
    if os.name != "nt":
        return None, None
    try:
        from ctypes import wintypes
        class PERFORMANCE_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("CommitTotal", ctypes.c_size_t),
                ("CommitLimit", ctypes.c_size_t),
                ("CommitPeak", ctypes.c_size_t),
                ("PhysicalTotal", ctypes.c_size_t),
                ("PhysicalAvailable", ctypes.c_size_t),
                ("SystemCache", ctypes.c_size_t),
                ("KernelTotal", ctypes.c_size_t),
                ("KernelPaged", ctypes.c_size_t),
                ("KernelNonpaged", ctypes.c_size_t),
                ("PageSize", ctypes.c_size_t),
                ("HandleCount", wintypes.DWORD),
                ("ProcessCount", wintypes.DWORD),
                ("ThreadCount", wintypes.DWORD),
            ]
        pi = PERFORMANCE_INFORMATION()
        pi.cb = ctypes.sizeof(pi)
        if ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(pi), pi.cb):
            gb = float(1024 ** 3)
            pg = float(pi.PageSize or 4096)
            return round((pi.CommitTotal * pg) / gb, 2), round((pi.CommitLimit * pg) / gb, 2)
    except Exception:
        pass
    return None, None


def live_memory_cpu():
    """Fast live snapshot of RAM availability, commit, process memory, and CPU utilization % (non-blocking)."""
    tot, avail, load = _win_mem()
    ws_mb, priv_mb = app_memory_mb()
    com_used, com_lim = system_commit_gb()
    return {
        "ram_total_gb": tot,
        "ram_avail_gb": avail,
        "ram_used_gb": round(max(0.0, tot - avail), 2),
        "ram_load_pct": load,
        "cpu_util_pct": cpu_load_pct(),
        "cpu_temp_c": None,  # standard user-mode Windows WMI thermal zone rarely reliable -> distinct None
        "app_ws_mb": ws_mb,
        "app_private_mb": priv_mb,
        "commit_used_gb": com_used,
        "commit_limit_gb": com_lim,
    }
