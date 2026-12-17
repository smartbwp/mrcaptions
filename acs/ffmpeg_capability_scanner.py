"""FFmpeg capability scanner: probes FFmpeg version, encoders, decoders, filters, hwaccels, pixel formats,
and actually tests candidate hardware encoders instead of trusting GPU names alone."""
import os
import re
import subprocess

from .paths import tool

NOWIN = 0x08000000 if os.name == "nt" else 0

CANDIDATE_HW_ENCODERS = (
    "h264_nvenc", "hevc_nvenc", "av1_nvenc",
    "h264_qsv", "hevc_qsv", "av1_qsv",
    "h264_amf", "hevc_amf", "av1_amf",
)
KEY_SW_ENCODERS = ("libx264", "libx265", "libsvtav1")
KEY_FILTERS = ("ass", "subtitles", "overlay", "scale_cuda", "overlay_cuda", "yadif_cuda", "hwupload_cuda")


def _run(args, timeout=5):
    try:
        r = subprocess.run([tool("ffmpeg"), "-hide_banner"] + args, capture_output=True, text=True,
                           timeout=timeout, creationflags=NOWIN)
        return r.returncode, r.stdout or "", r.stderr or ""
    except Exception as e:
        return 1, "", str(e)


def ffmpeg_version():
    rc, out, _ = _run(["-version"])
    if rc != 0 or not out:
        return "unknown"
    return out.splitlines()[0].strip()


def _parse_encoders():
    rc, out, _ = _run(["-encoders"])
    found = []
    if rc == 0:
        for ln in out.splitlines():
            m = re.match(r"^\s*[VAS\.][A-Za-z\.]{5}\s+([a-zA-Z0-9_]+)\s+", ln)
            if m:
                found.append(m.group(1))
    return found


def _parse_list(flag):
    rc, out, _ = _run([flag])
    if rc != 0:
        return []
    items = []
    for ln in out.splitlines():
        ln = ln.strip()
        if not ln or ln.endswith(":"):
            continue
        items.append(ln.split()[0])
    return items


def _parse_filters():
    rc, out, _ = _run(["-filters"])
    if rc != 0:
        return []
    items = []
    for ln in out.splitlines():
        m = re.match(r"^\s*[TSC\.]{2,4}\s+([a-zA-Z0-9_]+)\s+", ln)
        if m:
            items.append(m.group(1))
    return items


def test_encoder(codec):
    """Actually execute a tiny 0.1s null encode with `codec` to prove hardware/driver support."""
    sz = "256x256" if "nvenc" in codec or "qsv" in codec or "amf" in codec else "128x128"
    rc, _, _ = _run([
        "-v", "error", "-f", "lavfi", "-i", f"color=black:s={sz}:r=30:d=0.1",
        "-pix_fmt", "yuv420p", "-c:v", codec, "-f", "null", "-",
    ], timeout=6)
    return rc == 0


def scan_capabilities(run_probe_tests=True):
    """Scan local FFmpeg build + validate candidate encoders via real probe runs."""
    ver = ffmpeg_version()
    all_enc = _parse_encoders()
    enc_set = set(all_enc)
    hwaccels = _parse_list("-hwaccels")
    filters_all = set(_parse_filters())
    filters = [f for f in KEY_FILTERS if f in filters_all]
    pix_fmts = [p for p in ("yuv420p", "nv12", "p010le", "bgra", "rgba") if p in set(_parse_list("-pix_fmts"))]

    tested_encoders = []
    for c in CANDIDATE_HW_ENCODERS:
        if c in enc_set and (not run_probe_tests or test_encoder(c)):
            tested_encoders.append(c)
    for c in KEY_SW_ENCODERS:
        if c in enc_set:
            if not run_probe_tests or c == "libx264" or test_encoder(c):
                tested_encoders.append(c)

    return {
        "ffmpeg_version": ver,
        "encoders_reported": [c for c in CANDIDATE_HW_ENCODERS + KEY_SW_ENCODERS if c in enc_set],
        "tested_encoders": tested_encoders,
        "hwaccels": hwaccels,
        "filters": filters,
        "pix_fmts": pix_fmts,
        "supports_ass": "ass" in filters_all,
        "supports_overlay_cuda": "overlay_cuda" in filters_all,
    }
