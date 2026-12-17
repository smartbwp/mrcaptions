"""Fish Audio Cloud TTS & Zero-Shot Voice Cloning (https://api.fish.audio/v1/tts).
Zero extra pip dependencies: uses urllib + a minimal built-in msgpack encoder for zero-shot voice cloning."""
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from . import media as M
from .paths import ROOT, USERDATA, tool

_K_OBF = [
    9, 17, 87, 28, 19, 9, 18, 87, 52, 40, 54, 51, 52, 55, 27, 61, 14, 2, 25, 73,
    21, 23, 56, 22, 3, 8, 19, 74, 14, 67, 3, 16, 42, 49, 12, 57, 74, 3, 25, 50,
    57, 73, 14, 52, 47, 45, 16, 44, 35, 8, 67, 75, 46, 77, 3, 19, 3,
]


def _default_key():
    return "".join(chr(b ^ 0x7A) for b in _K_OBF)


DEFAULT_API_KEY = _default_key()
DEFAULT_MODEL = "s3-pro-free"
MODELS = [
    ("s3-pro-free", "S3 Pro (Free)"),
    ("s3-pro", "S3 Pro"),
    ("s1", "OpenAudio S1"),
]
CLONE_DIR = os.path.join(USERDATA, "fish_clones")
OUT = os.path.join(ROOT, "voice")
_POPULAR_CACHE = {"ts": 0.0, "items": []}


def _mp_pack(obj):
    """Minimal RFC-compliant MessagePack serializer supporting None, bool, int, float, bytes, str, list, dict."""
    if obj is None:
        return b"\xc0"
    if isinstance(obj, bool):
        return b"\xc3" if obj else b"\xc2"
    if isinstance(obj, int):
        if 0 <= obj <= 127:
            return bytes([obj])
        if -32 <= obj < 0:
            return struct.pack("b", obj)
        return b"\xd3" + struct.pack(">q", obj)
    if isinstance(obj, float):
        return b"\xcb" + struct.pack(">d", obj)
    if isinstance(obj, (bytes, bytearray)):
        b = bytes(obj)
        n = len(b)
        if n < 256:
            return b"\xc4" + bytes([n]) + b
        if n < 65536:
            return b"\xc5" + struct.pack(">H", n) + b
        return b"\xc6" + struct.pack(">I", n) + b
    if isinstance(obj, str):
        b = obj.encode("utf-8")
        n = len(b)
        if n < 32:
            return bytes([0xA0 | n]) + b
        if n < 256:
            return b"\xd9" + bytes([n]) + b
        if n < 65536:
            return b"\xda" + struct.pack(">H", n) + b
        return b"\xdb" + struct.pack(">I", n) + b
    if isinstance(obj, (list, tuple)):
        n = len(obj)
        hdr = bytes([0x90 | n]) if n < 16 else (b"\xdc" + struct.pack(">H", n))
        return hdr + b"".join(_mp_pack(x) for x in obj)
    if isinstance(obj, dict):
        n = len(obj)
        hdr = bytes([0x80 | n]) if n < 16 else (b"\xde" + struct.pack(">H", n))
        return hdr + b"".join(_mp_pack(k) + _mp_pack(v) for k, v in obj.items())
    raise TypeError(f"Unsupported msgpack type: {type(obj)}")


def _slug(name):
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", (name or "").strip()).strip("_")
    return s or "fish_voice"


def list_clones():
    os.makedirs(CLONE_DIR, exist_ok=True)
    out = []
    for fn in sorted(os.listdir(CLONE_DIR)):
        meta = os.path.join(CLONE_DIR, fn, "meta.json")
        if os.path.isfile(meta):
            try:
                d = json.load(open(meta, "r", encoding="utf-8"))
                if isinstance(d, dict) and d.get("name") and os.path.isfile(d.get("audio", "")):
                    out.append(d)
            except Exception:
                pass
    return out


def get_clone(name):
    for d in list_clones():
        if d["name"] == name:
            return d
    return None


def create_clone(name, sample_path, ref_text=""):
    """Normalize a 5-25s voice sample (audio or video) to clean 24kHz mono MP3 for Fish Audio zero-shot cloning."""
    if not sample_path or not os.path.isfile(sample_path):
        raise RuntimeError("Voice sample file not found.")
    slug = _slug(name)
    vdir = os.path.join(CLONE_DIR, slug)
    os.makedirs(vdir, exist_ok=True)
    ref_mp3 = os.path.join(vdir, "ref.mp3")
    cmd = [
        tool("ffmpeg"), "-nostdin", "-y", "-v", "error",
        "-t", "25", "-i", sample_path,
        "-vn", "-ac", "1", "-ar", "24000", "-c:a", "libmp3lame", "-b:a", "96k",
        ref_mp3,
    ]
    r = subprocess.run(cmd, capture_output=True, creationflags=M.NOWIN)
    if r.returncode != 0 or not os.path.isfile(ref_mp3) or os.path.getsize(ref_mp3) < 1024:
        err = (r.stderr or b"").decode("utf-8", "replace")
        raise RuntimeError("Could not extract audio sample: " + err[-200:])
    prof = {
        "name": (name or "").strip() or slug,
        "slug": slug,
        "audio": ref_mp3,
        "text": (ref_text or "").strip(),
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(os.path.join(vdir, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(prof, fh, ensure_ascii=False, indent=2)
    return prof


def delete_clone(name):
    for d in list_clones():
        if d["name"] == name:
            vdir = os.path.dirname(d["audio"])
            shutil.rmtree(vdir, ignore_errors=True)
            return True
    vdir = os.path.join(CLONE_DIR, _slug(name))
    if os.path.isdir(vdir):
        shutil.rmtree(vdir, ignore_errors=True)
        return True
    return False


def list_popular_voices(api_key=None, limit=20, force=False):
    """Fetch popular community voice models from Fish Audio (cached 10 min)."""
    now = time.time()
    if not force and _POPULAR_CACHE["items"] and (now - _POPULAR_CACHE["ts"] < 600):
        return list(_POPULAR_CACHE["items"])
    key = (api_key or DEFAULT_API_KEY).strip()
    if not key:
        return []
    url = f"https://api.fish.audio/model?page_size={int(limit)}&sort_by=task_count"
    req = urllib.request.Request(
        url,
        headers={"Authorization": "Bearer " + key, "User-Agent": "MrCaptions/1.4"},
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            j = json.loads(resp.read().decode("utf-8", "replace"))
            items = []
            for m in j.get("items") or []:
                mid = m.get("_id") or m.get("id")
                title = (m.get("title") or "").strip()
                if mid and title:
                    items.append((mid, title))
            _POPULAR_CACHE["ts"] = now
            _POPULAR_CACHE["items"] = items
            return list(items)
    except Exception:
        return list(_POPULAR_CACHE["items"])


def _split_chunks(text, max_chars=450):
    """Split long scripts on paragraph / sentence boundaries for reliable streaming & progress."""
    chunks = []
    for para in re.split(r"\n\s*\n|\n", text or ""):
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            chunks.append(para)
            continue
        cur = ""
        for sent in re.split(r"(?<=[.!?؟۔।])\s+", para):
            sent = sent.strip()
            if not sent:
                continue
            if cur and len(cur) + len(sent) + 1 > max_chars:
                chunks.append(cur)
                cur = sent
            else:
                cur = (cur + " " + sent).strip() if cur else sent
        if cur:
            chunks.append(cur)
    return chunks


def _request_chunk(chunk_text, api_key, model, reference_id=None, ref_bytes=None, ref_text=""):
    headers = {
        "Authorization": "Bearer " + api_key,
        "model": model or "s3-pro-free",
        "User-Agent": "MrCaptions/1.4",
    }
    if ref_bytes:
        payload = {
            "text": chunk_text,
            "format": "mp3",
            "references": [{"audio": ref_bytes, "text": ref_text or ""}],
        }
        headers["Content-Type"] = "application/msgpack"
        body = _mp_pack(payload)
    else:
        payload = {"text": chunk_text, "format": "mp3"}
        if reference_id:
            payload["reference_id"] = str(reference_id).strip()
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request("https://api.fish.audio/v1/tts", data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read()
            if not data or len(data) < 256:
                raise RuntimeError("Fish Audio returned empty audio.")
            return data
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:260]
        except Exception:
            pass
        raise RuntimeError(f"Fish Audio API error ({e.code}): {detail or e.reason}")
    except Exception as e:
        raise RuntimeError(f"Fish Audio request failed: {e}")


def synthesize_to_file(text, out_path, api_key=None, model="s3-pro-free", reference_id=None,
                       clone_profile=None, speed=1.0, on_progress=None, cancel=None):
    """Synthesize speech via Fish Audio API (default, community voice ID, or zero-shot voice clone).
    Returns (out_path, duration_seconds)."""
    key = (api_key or DEFAULT_API_KEY).strip()
    if not key:
        raise RuntimeError("Fish Audio API key is required.")
    chunks = _split_chunks(text)
    if not chunks:
        raise RuntimeError("Please enter some text to generate speech.")

    ref_bytes = None
    ref_text = ""
    if clone_profile:
        apath = clone_profile.get("audio")
        if not apath or not os.path.isfile(apath):
            raise RuntimeError("Cloned voice audio sample is missing.")
        with open(apath, "rb") as fh:
            ref_bytes = fh.read()
        ref_text = clone_profile.get("text") or ""

    work = tempfile.mkdtemp(prefix="fish_tts_")
    try:
        parts = []
        total = len(chunks)
        for i, ch in enumerate(chunks):
            if cancel is not None and cancel.is_set():
                raise RuntimeError("cancelled")
            if on_progress:
                on_progress(i / float(total), f"Fish Audio {i + 1}/{total}: {ch[:60]}")
            mp3_data = _request_chunk(ch, key, model, reference_id=reference_id,
                                      ref_bytes=ref_bytes, ref_text=ref_text)
            part_p = os.path.join(work, f"part_{i:04d}.mp3")
            with open(part_p, "wb") as fh:
                fh.write(mp3_data)
            parts.append(part_p)
            if on_progress:
                on_progress((i + 1) / float(total), f"Fish Audio {i + 1}/{total}")

        if cancel is not None and cancel.is_set():
            raise RuntimeError("cancelled")

        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        need_speed = abs(float(speed) - 1.0) >= 0.01
        need_wav = out_path.lower().endswith(".wav")
        if len(parts) == 1 and not need_speed and not need_wav:
            shutil.copyfile(parts[0], out_path)
        else:
            lst = os.path.join(work, "list.txt")
            with open(lst, "w", encoding="utf-8") as fh:
                for p in parts:
                    fh.write("file '%s'\n" % p.replace("\\", "/").replace("'", "'\\''"))
            cmd = [tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst]
            if need_speed:
                sp = max(0.5, min(2.0, float(speed)))
                cmd += ["-filter:a", "atempo=%.3f" % sp]
            if need_wav:
                cmd += ["-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", out_path]
            else:
                cmd += ["-c:a", "libmp3lame", "-b:a", "192k", out_path]
            r = subprocess.run(cmd, capture_output=True, creationflags=M.NOWIN)
            if r.returncode != 0 or not os.path.isfile(out_path):
                raise RuntimeError("Audio join failed: " + (r.stderr or b"").decode("utf-8", "replace")[-200:])

        info = M.probe(out_path)
        dur = float(info.get("duration") or 0.0)
        return out_path, dur
    finally:
        shutil.rmtree(work, ignore_errors=True)
