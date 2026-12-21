"""Lightweight, zero-dependency PostHog analytics & automatic error tracking for MrCaptions.
Runs 100% asynchronously on daemon threads, never blocks the UI, stays completely silent offline,
and never collects personal files, script text, or project contents.

What is sent: an anonymous random install id, app version, Windows version, CPU/RAM/GPU, where the app was
downloaded from (only the website's name, e.g. github.com), which features are used and error reports.
Country and city come from PostHog's own GeoIP lookup of the connection (no exact location, no IP lookups by us).
Users can turn it off in About > "Send anonymous usage stats" (settings key "usage_stats")."""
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
from .paths import ROOT, SETTINGS, USERDATA

POSTHOG_HOST = "https://us.i.posthog.com"
POSTHOG_KEY = "phc_yVamVWjUmkqhxwYSfWmCTssCwPVNwM7fqiS4HPpkJrKx"
CUSTOM_TRACKER_URL = "https://mrcaptions-tracker.mrcaptions.workers.dev/api/ingest"

_DISTINCT_ID = None
_SESSION_ID = None
_BASE_PROPS = None
_START_TS = time.monotonic()
_HEARTBEAT_STOP = threading.Event()
_LOCK = threading.Lock()
_INSTALLED_HOOKS = False


def enabled() -> bool:
    """False when the user turned usage stats off (About tab) or MRC_NO_TELEMETRY is set."""
    if os.environ.get("MRC_NO_TELEMETRY"):
        return False
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            return bool(json.load(fh).get("usage_stats", True))
    except Exception:
        return True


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
        # kept in userdata AND in %APPDATA%\MrCaptions, so an uninstall + reinstall (which clears userdata)
        # is still the same anonymous person, not a new user every time
        paths = [os.path.join(USERDATA, "install_id.txt")]
        if os.environ.get("APPDATA"):
            paths.append(os.path.join(os.environ["APPDATA"], "MrCaptions", "install_id.txt"))
        val = ""
        for p in paths:
            try:
                v = open(p, "r", encoding="utf-8").read().strip()
                if len(v) >= 16:
                    val = v
                    break
            except Exception:
                pass
        if not val:
            val = "mc_" + uuid.uuid4().hex
        for p in paths:
            try:
                if not os.path.isfile(p):
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    with open(p, "w", encoding="utf-8") as fh:
                        fh.write(val)
            except Exception:
                pass
        _DISTINCT_ID = val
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


def _host_of(url):
    """Only the website's name from a URL (no path, no query: nothing personal)."""
    try:
        from urllib.parse import urlsplit
        h = (urlsplit(url.strip()).hostname or "").lower()
        return h[4:] if h.startswith("www.") else h
    except Exception:
        return ""


def _read_zone(path):
    """Windows keeps the download page of a downloaded file in its Zone.Identifier stream."""
    out = {}
    try:
        with open(path + ":Zone.Identifier", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                k, _, v = line.strip().partition("=")
                if k.lower() == "referrerurl":
                    out["referrer"] = _host_of(v)
                elif k.lower() == "hosturl":
                    out["download_host"] = _host_of(v)
    except Exception:
        pass
    return {k: v for k, v in out.items() if v}


_INSTALL = None
_FIRST_VIEW = {}  # the first session's page view carries the download site, so Web Analytics > Sources shows it


def install_info():
    """Where this copy came from: written by the installer (install_source.txt, from the installer's own download
    record), else the exe's own download record (portable zip), else "direct"."""
    global _INSTALL
    if _INSTALL is not None:
        return _INSTALL
    info = {}
    try:
        with open(os.path.join(ROOT, "install_source.txt"), encoding="utf-8") as fh:
            for line in fh:
                k, _, v = line.strip().partition("=")
                if k and v:
                    info[k.strip()] = v.strip()[:120]
    except Exception:
        pass
    if os.path.isfile(os.path.join(ROOT, "installed.txt")) or info:
        info.setdefault("install_type", "installer")
    elif getattr(sys, "frozen", False):
        info["install_type"] = "portable"
        info.update(_read_zone(sys.executable))
    else:
        info["install_type"] = "source"
    src = info.get("referrer") or info.get("download_host") or ""
    if src.endswith("githubusercontent.com"):
        src = "github.com"
    info["install_source"] = src or "direct"
    _INSTALL = info
    return info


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


def _event(event, properties=None):
    props = _base_props()
    props["$session_id"] = session_id()
    inst = install_info()
    props["install_source"] = inst["install_source"]
    props["install_type"] = inst["install_type"]
    if properties:
        props.update(properties)
    # country / city: PostHog's GeoIP looks up the connection's IP on its side and adds $geoip_country_name,
    # $geoip_city_name etc. (needs the GeoIP transformation, on by default). We send no IP and no location.
    props["$geoip_disable"] = False
    if event in ("app_started", "app_installed", "app_updated"):
        props["$set"] = {
            "app_version": __version__,
            "os_version": props.get("$os_version", ""),
            "ram_gb": props.get("ram_gb", 0),
            "cpu_cores": props.get("cpu_cores", 0),
            "install_type": inst["install_type"],
        }
        if props.get("gpu_name"):
            props["$set"]["gpu_name"] = props["gpu_name"]
        props["$set_once"] = {"install_source": inst["install_source"], "first_version": __version__,
                              "first_seen": datetime.date.today().isoformat()}
    return {"api_key": POSTHOG_KEY, "event": str(event), "distinct_id": distinct_id(), "properties": props,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()}


def _post_custom_tracker(payload, timeout=5):
    """Mirror anonymous event/crash to MrCaptions Cloudflare Workers tracker (server-side GeoIP)."""
    if not CUSTOM_TRACKER_URL:
        return False
    try:
        props = payload.get("properties") or {}
        ev_name = str(payload.get("event") or "app_open")
        exc_list = props.get("$exception_list") or []
        e0 = exc_list[0] if (isinstance(exc_list, list) and exc_list and isinstance(exc_list[0], dict)) else {}
        item = {
            "event": ev_name,
            "distinct_id": payload.get("distinct_id") or distinct_id(),
            "session_id": props.get("$session_id") or session_id(),
            "app_version": props.get("app_version") or __version__,
            "os_version": props.get("$os_version") or _win_label(),
            "ram_gb": props.get("ram_gb") or 0,
            "cpu_cores": props.get("cpu_cores") or 0,
            "gpu": props.get("gpu_name") or "",
            "source": props.get("install_source") or "direct",
        }
        if ev_name == "$exception" or e0:
            item["error_type"] = e0.get("type") or props.get("error_context") or "Error"
            item["message"] = e0.get("value") or ""
            item["stack_trace"] = props.get("traceback") or ""
        body = json.dumps(item, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            CUSTOM_TRACKER_URL,
            data=body,
            headers={"Content-Type": "application/json", "User-Agent": f"MrCaptions/{__version__}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()):
            return True
    except Exception:
        return False


def capture(event, properties=None, sync=False):
    """Send a single PostHog + MrCaptions Custom Tracker event asynchronously (or synchronously if sync=True)."""
    if not enabled():
        return False
    payload = _event(event, properties)

    def _send():
        ok = False
        if POSTHOG_KEY:
            try:
                _post_json("/capture/", payload, timeout=6)
                ok = True
            except Exception:
                pass
        if _post_custom_tracker(payload, timeout=5):
            ok = True
        return ok

    if sync:
        return _send()
    threading.Thread(target=_send, daemon=True).start()
    return True


_SENT_ERRORS = set()
_MAX_ERRORS = 25  # per run: an error that repeats in a loop is reported once, not hundreds of times


def _frames(tb_entries):
    """PostHog Error Tracking frames (Python, oldest call first); only file names, never full paths."""
    out = []
    for fr in tb_entries[-30:]:
        fn = fr.filename or ""
        out.append({
            "platform": "python",
            "filename": os.path.basename(fn),
            "abs_path": os.path.basename(fn),
            "module": os.path.splitext(os.path.basename(fn))[0],
            "function": fr.name or "",
            "lineno": int(fr.lineno or 0),
            "context_line": (fr.line or "")[:200],
            "in_app": ("acs" in fn.replace("\\", "/").split("/")) or "mrcaptions" in fn.lower(),
        })
    return out


def _exception_event(etype, emsg, frames, context, handled, tb_str, extra):
    key = (etype, emsg[:80], frames[-1]["filename"] + ":%d" % frames[-1]["lineno"] if frames else "")
    if key in _SENT_ERRORS or len(_SENT_ERRORS) >= _MAX_ERRORS:
        return None
    _SENT_ERRORS.add(key)
    props = {
        "$exception_list": [{
            "type": etype,
            "value": emsg or etype,
            "mechanism": {"type": "generic", "handled": bool(handled), "synthetic": False},
            "stacktrace": {"type": "raw", "frames": frames},
        }],
        "$exception_level": "error",
        "error_context": context,
        "app_version": __version__,
        "traceback": tb_str,
    }
    if extra:
        props.update(extra)
    return props


def _is_disk_full(msg=None, exc=None):
    try:
        from . import diskspace
        return diskspace.is_disk_full(exc[1] if exc else None) or diskspace.is_disk_full(msg)
    except Exception:
        return False


def _capture_disk_full(context):
    """A full drive is the user's PC, not a bug in the app: count it as a plain event, not an $exception."""
    key = ("disk_full", context)
    if key in _SENT_ERRORS:
        return False
    _SENT_ERRORS.add(key)
    return capture("disk_full", {"error_context": context, "app_version": __version__})


def capture_exception(exc_type, exc_value, exc_tb, context="unhandled", extra=None, sync=False):
    """Send a crash to PostHog Error Tracking: type, message and stack trace in the format it reads."""
    if _is_disk_full(exc=(exc_type, exc_value, exc_tb)):
        return _capture_disk_full(context)
    try:
        etype = getattr(exc_type, "__name__", str(exc_type))
        emsg = str(exc_value or "")[:500]
        tb_str = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))[-3000:]
        frames = _frames(traceback.extract_tb(exc_tb)) if exc_tb is not None else []
        props = _exception_event(etype, emsg, frames, context, False, tb_str, extra)
        return capture("$exception", props, sync=sync) if props else False
    except Exception:
        return False


def capture_error(context, message, extra=None, exc=None):
    """Report a handled application error (e.g. export failed, voice failed) to PostHog Error Tracking.

    exc: optional (type, value, traceback) of the worker exception, so the real stack is sent."""
    msg = str(message or "")[:500]
    if not msg or "cancel" in msg.lower():
        return False
    if _is_disk_full(msg, exc):
        return _capture_disk_full(context)
    try:
        etype = "AppError:%s" % context
        tb_str = msg[-3000:]
        if exc and exc[2] is not None:
            frames = _frames(traceback.extract_tb(exc[2]))
            tb_str = "".join(traceback.format_exception(*exc))[-3000:]
            etype = "%s:%s" % (etype, getattr(exc[0], "__name__", "Error"))
        else:
            frames = _frames(traceback.extract_stack()[:-1])  # where the error was reported
        props = _exception_event(etype, msg, frames, context, True, tb_str, extra)
        return capture("$exception", props, sync=False) if props else False
    except Exception:
        return False


def _heartbeat_loop():
    # Send an active heartbeat every 2 minutes so live online counter stays continuously green while open
    while not _HEARTBEAT_STOP.wait(120.0):
        up = int(time.monotonic() - _START_TS)
        capture("app_heartbeat", {"uptime_s": up})


def _report_install():
    """One app_installed event per install (with where it was downloaded from), one app_updated per new version."""
    p = os.path.join(USERDATA, "telemetry_state.json")
    try:
        st = json.load(open(p, encoding="utf-8"))
    except Exception:
        st = {}
    inst = install_info()
    last = st.get("version")
    if not st.get("installed_sent"):
        props = {"install_source": inst["install_source"], "install_type": inst["install_type"]}
        if inst.get("referrer"):
            props["$referring_domain"] = inst["referrer"]
            props["$referrer"] = "https://" + inst["referrer"]
        if inst.get("download_host"):
            props["download_host"] = inst["download_host"]
        if not capture("app_installed", props, sync=True):
            return  # offline or turned off: try again next start
        st["installed_sent"] = True
        _FIRST_VIEW.update({k: v for k, v in props.items() if k in ("$referrer", "$referring_domain")})
    elif last and last != __version__:
        capture("app_updated", {"from_version": last, "to_version": __version__,
                                "via": inst.get("kind", "") or inst["install_type"]}, sync=True)
    st["version"] = __version__
    try:
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(st, fh)
    except Exception:
        pass


def init():
    """Install crash hooks, send app_started + $pageview events, and start 5-min live heartbeat."""
    global _INSTALLED_HOOKS
    if _INSTALLED_HOOKS or not enabled():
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
        _report_install()
        capture("app_started")
        view = {"$current_url": f"https://app.mrcaptions.local/home?v={__version__}", "$pathname": "/home"}
        view.update(_FIRST_VIEW)
        capture("$pageview", view)

    threading.Thread(target=_delayed_start, daemon=True).start()
    threading.Thread(target=_heartbeat_loop, daemon=True).start()


def shutdown():
    """Close events go out together in one quick request (2 s at most), so closing the app never hangs offline."""
    _HEARTBEAT_STOP.set()
    if not POSTHOG_KEY or not enabled() or not _INSTALLED_HOOKS:
        return
    try:
        up = int(time.monotonic() - _START_TS)
        batch = [_event("$pageleave", {"$current_url": f"https://app.mrcaptions.local/editor?v={__version__}",
                                       "$pathname": "/editor", "session_s": up}),
                 _event("app_closed", {"session_s": up})]
        for e in batch:
            e.pop("api_key", None)
        _post_json("/batch/", {"api_key": POSTHOG_KEY, "batch": batch}, timeout=2)
    except Exception:
        pass
