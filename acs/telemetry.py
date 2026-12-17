"""Lightweight, zero-dependency PostHog analytics & automatic error tracking for MrCaptions.
Runs 100% asynchronously on daemon threads, never blocks the UI, stays completely silent offline,
and never collects personal files, script text, or project contents."""
import datetime
import json
import os
import platform
import ssl
import sys
import threading
import time
import traceback
import urllib.request
import uuid

from . import __version__
from .paths import USERDATA

POSTHOG_HOST = "https://us.i.posthog.com"
POSTHOG_KEY = "phc_yVamVWjUmkqhxwYSfWmCTssCwPVNwM7fqiS4HPpkJrKx"

_DISTINCT_ID = None
_SESSION_ID = None
_BASE_PROPS = None
_START_TS = time.monotonic()
_HEARTBEAT_STOP = threading.Event()
_LOCK = threading.Lock()
_INSTALLED_HOOKS = False


def _uuid7() -> str:
    """Generate a valid RFC 9562 UUIDv7 string (required by PostHog for $session_id)."""
    ts_ms = int(time.time() * 1000)
    rand_bytes = os.urandom(10)
    b = bytearray(16)
    b[0:6] = ts_ms.to_bytes(6, "big")
    b[6:16] = rand_bytes
    b[6] = (b[6] & 0x0F) | 0x70  # version 7
    b[8] = (b[8] & 0x3F) | 0x80  # variant 10xx
    return str(uuid.UUID(bytes=bytes(b)))


def session_id() -> str:
    global _SESSION_ID
    if not _SESSION_ID:
        _SESSION_ID = _uuid7()
    return _SESSION_ID


def _ssl_ctx():
    try:
        import certifi
        ca = certifi.where()
        if os.path.isfile(ca):
            return ssl.create_default_context(cafile=ca)
    except Exception:
        pass
    return ssl.create_default_context()


def distinct_id():
    global _DISTINCT_ID
    if _DISTINCT_ID:
        return _DISTINCT_ID
    with _LOCK:
        if _DISTINCT_ID:
            return _DISTINCT_ID
        try:
            os.makedirs(USERDATA, exist_ok=True)
            p = os.path.join(USERDATA, "install_id.txt")
            if os.path.isfile(p):
                val = open(p, "r", encoding="utf-8").read().strip()
                if len(val) >= 16:
                    _DISTINCT_ID = val
                    return _DISTINCT_ID
            val = "mc_" + uuid.uuid4().hex
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(val)
            _DISTINCT_ID = val
        except Exception:
            _DISTINCT_ID = "mc_" + uuid.uuid4().hex
        return _DISTINCT_ID


def _ram_gb():
    if os.name != "nt":
        return 0.0
    try:
        import ctypes
        from ctypes import wintypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", wintypes.DWORD),
                ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_uint64),
                ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64),
                ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64),
            ]

        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return round(st.ullTotalPhys / (1024.0 ** 3), 1)
    except Exception:
        pass
    return 0.0


def _win_label():
    if os.name != "nt":
        return platform.platform()
    try:
        v = sys.getwindowsversion()
        name = "Windows 11" if v.build >= 22000 else f"Windows {v.major}"
        return f"{name} (Build {v.build})"
    except Exception:
        return platform.platform()


def _base_props():
    global _BASE_PROPS
    if _BASE_PROPS is None:
        _BASE_PROPS = {
            "$lib": "web",
            "$lib_version": __version__,
            "$os": "Windows" if os.name == "nt" else platform.system(),
            "$os_version": _win_label(),
            "$device_type": "Desktop",
            "$browser": "MrCaptions Desktop",
            "$host": "app.mrcaptions.local",
            "app_version": __version__,
            "cpu_cores": os.cpu_count() or 0,
            "ram_gb": _ram_gb(),
            "arch": platform.machine() or "",
            "frozen": bool(getattr(sys, "frozen", False)),
        }
    props = dict(_BASE_PROPS)
    try:
        from . import adaptive_export_manager as AEM
        prof = getattr(AEM, "_MEM_PROFILE", None)
        if isinstance(prof, dict):
            gpus = (prof.get("gpu") or {}).get("gpus") or []
            if gpus:
                props["gpu_name"] = gpus[0].get("name", "")
    except Exception:
        pass
    return props


_GEO_CACHE = None


def _get_geo():
    """Fetch public IP geolocation (Country, Region, City) once per session (4s timeout, silent offline)."""
    global _GEO_CACHE
    if _GEO_CACHE is not None:
        return _GEO_CACHE
    geo = {}
    for url in ("https://ipwho.is/", "http://ip-api.com/json/?fields=status,country,countryCode,regionName,city,query"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": f"MrCaptions/{__version__}"})
            with urllib.request.urlopen(req, timeout=4, context=_ssl_ctx() if url.startswith("https") else None) as resp:
                j = json.loads(resp.read().decode("utf-8", "replace"))
                if j.get("success") or j.get("status") == "success":
                    geo = {
                        "$ip": str(j.get("ip") or j.get("query") or ""),
                        "$geoip_country_name": str(j.get("country") or ""),
                        "$geoip_country_code": str(j.get("country_code") or j.get("countryCode") or ""),
                        "$geoip_subdivision_1_name": str(j.get("region") or j.get("regionName") or ""),
                        "$geoip_city_name": str(j.get("city") or ""),
                        "country": str(j.get("country") or ""),
                        "country_code": str(j.get("country_code") or j.get("countryCode") or ""),
                        "region": str(j.get("region") or j.get("regionName") or ""),
                        "city": str(j.get("city") or ""),
                    }
                    geo = {k: v for k, v in geo.items() if v}
                    if geo:
                        break
        except Exception:
            continue
    _GEO_CACHE = geo
    return _GEO_CACHE


def _post_json(path, payload, timeout=6):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        POSTHOG_HOST.rstrip("/") + path,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": f"MrCaptions/{__version__}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as resp:
        return resp.status


def capture(event, properties=None, sync=False):
    """Send a single PostHog event asynchronously (or synchronously if sync=True)."""
    if not POSTHOG_KEY:
        return False
    props = _base_props()
    props["$session_id"] = session_id()
    if properties:
        props.update(properties)
    props["$geoip_disable"] = False
    if event in ("app_started", "$pageview"):
        props["$set"] = {
            "app_version": __version__,
            "os_version": props.get("$os_version", ""),
            "ram_gb": props.get("ram_gb", 0),
            "cpu_cores": props.get("cpu_cores", 0),
        }
        if props.get("gpu_name"):
            props["$set"]["gpu_name"] = props["gpu_name"]
    payload = {
        "api_key": POSTHOG_KEY,
        "event": str(event),
        "distinct_id": distinct_id(),
        "properties": props,
    }

    def _send():
        try:
            geo = _get_geo()
            if geo:
                props.update(geo)
                if "$set" in props:
                    for k in ("$geoip_country_name", "$geoip_country_code", "$geoip_subdivision_1_name",
                              "$geoip_city_name", "country", "city", "region"):
                        if k in geo:
                            props["$set"][k] = geo[k]
            _post_json("/capture/", payload, timeout=6)
            return True
        except Exception:
            return False

    if sync:
        return _send()
    threading.Thread(target=_send, daemon=True).start()
    return True


def capture_exception(exc_type, exc_value, exc_tb, context="unhandled", extra=None, sync=False):
    """Send a structured PostHog $exception event for PostHog's Error Tracking dashboard."""
    try:
        etype = getattr(exc_type, "__name__", str(exc_type))
        emsg = str(exc_value or "")[:500]
        tb_str = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))[-3000:]
        frames = []
        if exc_tb is not None:
            for fr in traceback.extract_tb(exc_tb)[-25:]:
                frames.append({
                    "filename": os.path.basename(fr.filename or ""),
                    "function": fr.name or "",
                    "lineno": fr.lineno or 0,
                    "in_app": "acs" in (fr.filename or "").lower(),
                })
        props = {
            "$exception_type": etype,
            "$exception_message": emsg,
            "$exception_list": [{
                "type": etype,
                "value": emsg,
                "stacktrace": {"type": "raw", "frames": frames},
            }],
            "error_context": context,
            "traceback": tb_str,
        }
        if extra:
            props.update(extra)
        return capture("$exception", props, sync=sync)
    except Exception:
        return False


def capture_error(context, message, extra=None):
    """Report a handled application error (e.g. export failed, voice failed) to PostHog Error Tracking."""
    msg = str(message or "")[:500]
    if not msg or "cancel" in msg.lower():
        return False
    props = {
        "$exception_type": f"AppError:{context}",
        "$exception_message": msg,
        "$exception_list": [{
            "type": f"AppError:{context}",
            "value": msg,
            "stacktrace": {"type": "raw", "frames": []},
        }],
        "error_context": context,
    }
    if extra:
        props.update(extra)
    return capture("$exception", props, sync=False)


def _heartbeat_loop():
    # Send an active heartbeat + $pageview every 5 minutes so PostHog Web Analytics & Live Activity show active users
    while not _HEARTBEAT_STOP.wait(300.0):
        up = int(time.monotonic() - _START_TS)
        capture("app_heartbeat", {"uptime_s": up})
        capture("$pageview", {
            "$current_url": f"https://app.mrcaptions.local/editor?v={__version__}",
            "$pathname": "/editor",
            "uptime_s": up,
        })


def init():
    """Install crash hooks, send app_started + $pageview events, and start 5-min live heartbeat."""
    global _INSTALLED_HOOKS
    if _INSTALLED_HOOKS:
        return
    _INSTALLED_HOOKS = True

    orig_sys = sys.excepthook

    def _sys_hook(et, ev, tb):
        try:
            capture_exception(et, ev, tb, context="sys.excepthook", sync=False)
        except Exception:
            pass
        if orig_sys:
            orig_sys(et, ev, tb)

    sys.excepthook = _sys_hook

    if hasattr(threading, "excepthook"):
        orig_th = threading.excepthook

        def _th_hook(args):
            try:
                capture_exception(args.exc_type, args.exc_value, args.exc_traceback,
                                  context=f"thread:{getattr(args.thread, 'name', '')}", sync=False)
            except Exception:
                pass
            if orig_th:
                orig_th(args)

        threading.excepthook = _th_hook

    # Slight delay (2s) so GPU profile detection finishes and gets included in app_started & $pageview
    def _delayed_start():
        time.sleep(2.0)
        capture("app_started")
        capture("$pageview", {
            "$current_url": f"https://app.mrcaptions.local/home?v={__version__}",
            "$pathname": "/home",
        })

    threading.Thread(target=_delayed_start, daemon=True).start()
    threading.Thread(target=_heartbeat_loop, daemon=True).start()


def shutdown():
    _HEARTBEAT_STOP.set()
    try:
        up = int(time.monotonic() - _START_TS)
        capture("$pageleave", {
            "$current_url": f"https://app.mrcaptions.local/editor?v={__version__}",
            "$pathname": "/editor",
            "session_s": up,
        }, sync=True)
        capture("app_closed", {"session_s": up}, sync=True)
    except Exception:
        pass
