"""Text to speech with Libra-TTS (Apache-2.0, Ekam/Libra-TTS): offline, CPU (ONNX Runtime), 16 languages, 8 voices."""
import os
import re
import threading

import numpy as np

from .paths import MODELS, ROOT

REPO = "Ekam/Libra-TTS"
DIR = os.path.join(MODELS, "libra-tts")
BYTES = 1.76e9
VOICES = ["omar", "jon", "bob", "sam", "nina", "sofia", "aliya", "maya"]
STYLES = ["documentary", "warm", "cheerful", "excited", "calm", "serious", "dramatic", "sad", "tender",
          "whispering", "wry", "frightened"]
LANGS = [("auto", "Auto"), ("ur", "Urdu"), ("hi", "Hindi"), ("en", "English"), ("ar", "Arabic"),
         ("pa", "Punjabi"), ("bn", "Bengali"), ("es", "Spanish"), ("fr", "French"), ("de", "German"),
         ("pt", "Portuguese"), ("it", "Italian"), ("ru", "Russian"), ("id", "Indonesian"), ("zh", "Chinese"),
         ("ja", "Japanese"), ("ko", "Korean")]
OUT = os.path.join(ROOT, "voice")
_tts = None
_lock = threading.Lock()


def installed():
    return all(os.path.isfile(os.path.join(DIR, *p)) for p in
               (("config.json",), ("tokenizer.json",), ("onnx", "talker.onnx"), ("onnx", "predictor.onnx"),
                ("onnx", "decoder.onnx")))


def download():
    from huggingface_hub import snapshot_download
    snapshot_download(REPO, local_dir=DIR, allow_patterns=["config.json", "tokenizer.json", "frontend/*", "onnx/*",
                                                          "LICENSE"])
    import shutil
    shutil.rmtree(os.path.join(DIR, ".cache"), ignore_errors=True)
    if not installed():
        raise RuntimeError("voice model download incomplete")


def delete():
    global _tts
    _tts = None
    import shutil
    shutil.rmtree(DIR, ignore_errors=True)


def load():
    global _tts
    with _lock:
        if _tts is None:
            from .libra_tts import LibraTTS
            _tts = LibraTTS(DIR, backend="onnx", threads=max(1, (os.cpu_count() or 4) - 1))
        return _tts


def pieces(text):
    """Paragraphs, then sentences of a paragraph, so progress moves and a long script never runs out of frames."""
    out = []
    for para in re.split(r"\n\s*\n|\n", text):
        para = para.strip()
        if not para:
            continue
        sents = [s.strip() for s in re.split(r"(?<=[.!?؟۔।])\s+", para) if s.strip()]
        out.append(sents)
    return out


def synthesize(text, lang="auto", voice="omar", style=None, pace=None, speed=1.0, on_progress=None, cancel=None):
    """Returns float32 audio at 24 kHz."""
    tts = load()
    paras = pieces(text)
    total = sum(len(p) for p in paras) or 1
    done = 0
    sr = tts.sample_rate
    parts = []
    for pi, para in enumerate(paras):
        for si, s in enumerate(para):
            if cancel is not None and cancel.is_set():
                raise RuntimeError("cancelled")
            a = tts.synthesize(s, voice=voice, lang=lang, style=style or None, pace=pace if style else None)
            parts.append(a)
            parts.append(np.zeros(int(sr * (0.25 if si < len(para) - 1 else 0.55)), np.float32))
            done += 1
            if on_progress:
                on_progress(done / total, s)
    if not parts:
        return np.zeros(0, np.float32), sr
    return np.concatenate(parts[:-1]), sr


def save(audio, sr, path, speed=1.0):
    """WAV directly; MP3 / other formats (and speed changes) through the bundled ffmpeg."""
    import subprocess
    import tempfile
    import wave
    from .paths import tool
    from .media import NOWIN
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if path.lower().endswith(".wav") and abs(speed - 1.0) < 0.01:
        with wave.open(path, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm)
        return path
    tmp = tempfile.mktemp(suffix=".wav")
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm)
    cmd = [tool("ffmpeg"), "-v", "error", "-y", "-i", tmp]
    if abs(speed - 1.0) >= 0.01:
        cmd += ["-filter:a", "atempo=%.3f" % speed]
    if path.lower().endswith(".mp3"):
        cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
    cmd.append(path)
    subprocess.run(cmd, check=True, creationflags=NOWIN)
    os.remove(tmp)
    return path
