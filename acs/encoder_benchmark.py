"""Lightweight safe encoder benchmark: measures real FPS + RAM/GPU utilization for supported encoders."""
import os
import subprocess
import time

from . import hardware_detector as HD, gpu_detector as GD
from .paths import tool

NOWIN = 0x08000000 if os.name == "nt" else 0


def _codec_args(codec):
    if codec == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p1", "-rc-lookahead", "0", "-bf", "0", "-cq", "23", "-b:v", "0"]
    if codec == "hevc_nvenc":
        return ["-c:v", "hevc_nvenc", "-preset", "p2", "-rc-lookahead", "0", "-bf", "0", "-cq", "26", "-b:v", "0", "-tag:v", "hvc1"]
    if codec == "av1_nvenc":
        return ["-c:v", "av1_nvenc", "-preset", "p2", "-cq", "28", "-b:v", "0"]
    if codec == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "23", "-look_ahead", "0"]
    if codec == "hevc_qsv":
        return ["-c:v", "hevc_qsv", "-preset", "veryfast", "-global_quality", "26", "-tag:v", "hvc1"]
    if codec == "av1_qsv":
        return ["-c:v", "av1_qsv", "-preset", "veryfast", "-global_quality", "28"]
    if codec == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "23", "-qp_p", "23", "-qp_b", "23"]
    if codec == "hevc_amf":
        return ["-c:v", "hevc_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "25", "-qp_p", "25", "-qp_b", "26", "-tag:v", "hvc1"]
    if codec == "libx265":
        return ["-c:v", "libx265", "-preset", "ultrafast", "-crf", "26", "-tag:v", "hvc1"]
    return ["-c:v", "libx264", "-preset", "superfast", "-crf", "23"]


def benchmark_encoder(codec, width=1280, height=720, seconds=1.5, fps=30):
    """Run a tiny synthetic encode to measure actual achievable throughput on this PC."""
    n_frames = int(round(seconds * fps))
    mem0 = HD.live_memory_cpu()
    t0 = time.perf_counter()
    try:
        cmd = [
            tool("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error",
            "-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate={fps}:duration={seconds}",
            "-pix_fmt", "yuv420p",
        ] + _codec_args(codec) + ["-f", "null", "-"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20, creationflags=NOWIN)
        dt = max(1e-3, time.perf_counter() - t0)
        if r.returncode != 0:
            return {"ok": False, "codec": codec, "fps": 0.0, "seconds": round(dt, 3), "error": (r.stderr or "")[-200:]}
        gpu = GD.live_gpu_stats()
        mem1 = HD.live_memory_cpu()
        return {
            "ok": True,
            "codec": codec,
            "fps": round(n_frames / dt, 1),
            "realtime_x": round(seconds / dt, 2),
            "seconds": round(dt, 3),
            "cpu_util_pct": mem1.get("cpu_util_pct"),
            "ram_used_gb": mem1["ram_used_gb"],
            "ram_load_pct": mem1["ram_load_pct"],
            "gpu_util_pct": gpu["gpu_util_pct"] if gpu else None,
            "vram_used_gb": gpu["vram_used_gb"] if gpu else None,
        }
    except Exception as e:
        return {"ok": False, "codec": codec, "fps": 0.0, "seconds": round(time.perf_counter() - t0, 3), "error": str(e)}


def benchmark_candidates(tested_encoders, low_end=False):
    """Benchmark available encoders (prioritizing hardware candidates + x264 baseline)."""
    if not tested_encoders:
        tested_encoders = ["libx264"]
    order = []
    for c in ("h264_nvenc", "hevc_nvenc", "av1_nvenc", "h264_qsv", "hevc_qsv", "h264_amf", "hevc_amf", "libx264"):
        if c in tested_encoders:
            order.append(c)
    if not order:
        order = list(tested_encoders[:2])
    # Lighter 720p 1.0s benchmark on low-end PCs so it finishes in ~2s total
    w, h, dur = (960, 540, 1.0) if low_end else (1280, 720, 1.2)
    results = {}
    for c in order:
        results[c] = benchmark_encoder(c, width=w, height=h, seconds=dur, fps=30)
    return results
