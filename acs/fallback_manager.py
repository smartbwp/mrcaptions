"""Automatic export failure diagnosis & safe hardware -> hardware -> CPU fallback recovery."""


def classify_error(stderr_text):
    """Identify the human-readable root cause from FFmpeg stderr."""
    low = (stderr_text or "").lower()
    if "no nvenc capable devices" in low or "nvenc" in low and ("unsupported" in low or "cannot load" in low or "does not support" in low):
        return "NVIDIA NVENC unavailable or unsupported driver/codec"
    if "av1" in low and ("not support" in low or "capability" in low):
        return "AV1 hardware encoding unsupported on this GPU generation"
    if "qsv" in low and ("error" in low or "init" in low or "failed" in low):
        return "Intel QSV initialization failed"
    if "amf" in low and ("error" in low or "init" in low or "failed" in low):
        return "AMD AMF initialization failed"
    if "out of memory" in low or "cannot allocate memory" in low or "enomem" in low:
        return "Insufficient RAM or VRAM"
    if "hwaccel" in low or "cuvid" in low or "cuda" in low:
        return "Hardware decoder / CUDA error"
    return "FFmpeg encoder error"


def run_with_fallback(attempts, run_fn, on_fallback=None):
    """Execute `run_fn(attempt)` sequentially across `attempts` until returncode == 0.
    Raises RuntimeError with full FFmpeg stderr if all attempts fail (never silently hides errors)."""
    errors = []
    last_rc = 1
    for idx, att in enumerate(attempts):
        rc, err = run_fn(att)
        last_rc = rc
        if rc == 0:
            return att, errors
        reason = classify_error(err)
        errors.append({"attempt": att, "reason": reason, "stderr": err[-600:]})
        if idx + 1 < len(attempts) and on_fallback is not None:
            nxt = attempts[idx + 1]
            on_fallback(att, nxt, reason)
    tail = errors[-1]["stderr"] if errors else "Unknown export error"
    if errors and errors[-1]["reason"] == "Insufficient RAM or VRAM":
        import os
        lim = os.environ.get("MRC_FF_MEM_MB")
        hint = (f"FFmpeg reached the memory limit you set ({int(lim) / 1024.0:g} GB). Raise it in Performance "
                "settings, or export at a lower resolution.") if lim else \
            "The PC ran out of memory while exporting. Close other apps, or export at a lower resolution."
        raise RuntimeError(f"{hint}\n{tail}")
    raise RuntimeError(f"All export methods failed (last exit {last_rc}):\n{tail}")
