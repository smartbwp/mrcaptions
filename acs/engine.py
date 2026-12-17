"""Offline speech-to-text with faster-whisper (CTranslate2). CPU int8 works on old PCs; NVIDIA GPU is used
when the GPU pack (cuBLAS + cuDNN DLLs) is present."""
import os
import shutil
import threading

from .paths import MODELS

# name -> (approx download size, Hugging Face repo, note)
MODELS_INFO = [
    ("tiny", "75 MB", "Systran/faster-whisper-tiny", "fastest, old PCs"),
    ("base", "145 MB", "Systran/faster-whisper-base", "fast, old PCs"),
    ("small", "485 MB", "Systran/faster-whisper-small", "good balance"),
    ("medium", "1.5 GB", "Systran/faster-whisper-medium", "better Urdu/Hindi"),
    ("large-v3-turbo", "1.6 GB", "mobiuslabsgmbh/faster-whisper-large-v3-turbo", "best speed/quality (GPU)"),
    ("large-v3", "3.1 GB", "Systran/faster-whisper-large-v3", "best quality, slow on CPU"),
]
MODEL_BYTES = {"tiny": 75e6, "base": 145e6, "small": 485e6, "medium": 1.53e9, "large-v3-turbo": 1.62e9,
               "large-v3": 3.09e9}

# Whisper languages (code -> English name / native name)
LANGUAGES = [
    ("en", "English"), ("ur", "Urdu - اردو"), ("hi", "Hindi - हिन्दी"), ("pa", "Punjabi - ਪੰਜਾਬੀ"),
    ("ar", "Arabic - العربية"), ("bn", "Bengali - বাংলা"), ("fa", "Persian - فارسی"), ("ps", "Pashto - پښتو"),
    ("sd", "Sindhi - سنڌي"), ("mr", "Marathi - मराठी"), ("gu", "Gujarati - ગુજરાતી"), ("ta", "Tamil - தமிழ்"),
    ("te", "Telugu - తెలుగు"), ("kn", "Kannada - ಕನ್ನಡ"), ("ml", "Malayalam - മലയാളം"), ("ne", "Nepali - नेपाली"),
    ("tr", "Turkish"), ("es", "Spanish"), ("fr", "French"), ("de", "German"), ("pt", "Portuguese"),
    ("it", "Italian"), ("ru", "Russian"), ("uk", "Ukrainian"), ("pl", "Polish"), ("nl", "Dutch"),
    ("id", "Indonesian"), ("ms", "Malay"), ("th", "Thai"), ("vi", "Vietnamese"), ("zh", "Chinese"),
    ("ja", "Japanese"), ("ko", "Korean"), ("he", "Hebrew"), ("el", "Greek"), ("sv", "Swedish"),
    ("no", "Norwegian"), ("da", "Danish"), ("fi", "Finnish"), ("cs", "Czech"), ("sk", "Slovak"),
    ("hu", "Hungarian"), ("ro", "Romanian"), ("bg", "Bulgarian"), ("sr", "Serbian"), ("hr", "Croatian"),
    ("bs", "Bosnian"), ("sl", "Slovenian"), ("mk", "Macedonian"), ("lt", "Lithuanian"), ("lv", "Latvian"),
    ("et", "Estonian"), ("ca", "Catalan"), ("gl", "Galician"), ("eu", "Basque"), ("cy", "Welsh"),
    ("is", "Icelandic"), ("sq", "Albanian"), ("hy", "Armenian"), ("ka", "Georgian"), ("az", "Azerbaijani"),
    ("kk", "Kazakh"), ("uz", "Uzbek"), ("tg", "Tajik"), ("tk", "Turkmen"), ("mn", "Mongolian"),
    ("be", "Belarusian"), ("af", "Afrikaans"), ("sw", "Swahili"), ("so", "Somali"), ("yo", "Yoruba"),
    ("ha", "Hausa"), ("am", "Amharic"), ("ln", "Lingala"), ("sn", "Shona"), ("mg", "Malagasy"),
    ("tl", "Tagalog"), ("jw", "Javanese"), ("su", "Sundanese"), ("km", "Khmer"), ("lo", "Lao"),
    ("my", "Myanmar"), ("si", "Sinhala"), ("bo", "Tibetan"), ("as", "Assamese"), ("sa", "Sanskrit"),
    ("ml", "Malayalam"), ("mt", "Maltese"), ("lb", "Luxembourgish"), ("fo", "Faroese"), ("oc", "Occitan"),
    ("br", "Breton"), ("la", "Latin"), ("haw", "Hawaiian"), ("mi", "Maori"), ("ht", "Haitian Creole"),
    ("yi", "Yiddish"), ("tt", "Tatar"), ("ba", "Bashkir"), ("nn", "Nynorsk"), ("yue", "Cantonese"),
]
_seen = set()
LANGUAGES = [x for x in LANGUAGES if not (x[0] in _seen or _seen.add(x[0]))]


def model_dir(name):
    return os.path.join(MODELS, name)


def installed_models():
    out = []
    if os.path.isdir(MODELS):
        for n in sorted(os.listdir(MODELS)):
            if os.path.isfile(os.path.join(MODELS, n, "model.bin")):
                out.append(n)
    order = [m[0] for m in MODELS_INFO]
    return sorted(out, key=lambda n: order.index(n) if n in order else 99)


def folder_size(p):
    tot = 0
    for r, _, fs in os.walk(p):
        for f in fs:
            try:
                tot += os.path.getsize(os.path.join(r, f))
            except OSError:
                pass
    return tot


def download_model(name):
    """Download a model into models/<name> (internet needed only for this)."""
    from huggingface_hub import snapshot_download
    repo = dict((m[0], m[2]) for m in MODELS_INFO)[name]
    dest = model_dir(name)
    os.makedirs(dest, exist_ok=True)
    snapshot_download(repo, local_dir=dest,
                      allow_patterns=["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json",
                                      "vocabulary.*"])
    shutil.rmtree(os.path.join(dest, ".cache"), ignore_errors=True)
    return dest


def delete_model(name):
    shutil.rmtree(model_dir(name), ignore_errors=True)


def cuda_available():
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def cpu_threads():
    """Threads for Whisper on the CPU: leave one core free so the window, preview and audio stay responsive."""
    n = os.cpu_count() or 2
    return max(1, n - 1) if n >= 4 else max(1, n)


class Cancelled(Exception):
    pass


LONG_AUDIO_THRESHOLD = 600.0
CHUNK_SEC = 600.0
CHUNK_OVERLAP = 15.0


def _fmt_mmss(sec):
    s = max(0, int(sec))
    h, rem = divmod(s, 3600)
    m, sec_r = divmod(rem, 60)
    return "%d:%02d:%02d" % (h, m, sec_r) if h else "%02d:%02d" % (m, sec_r)


def transcribe(path, model_name, language=None, device="auto", fast=False, prompt=None, on_progress=None,
               on_log=None, cancel=None, task="transcribe", on_stats=None):
    """Returns (words, info). words = [{"t","s","e"}]. Streams >10 min audio in memory-safe 10-min chunks
    with overlap stitching so 2+ hour files run cleanly even on low-RAM PCs."""
    import gc
    from types import SimpleNamespace
    from faster_whisper import WhisperModel
    cancel = cancel or threading.Event()
    log = on_log or (lambda m: None)
    mdir = model_dir(model_name)
    if not os.path.isfile(os.path.join(mdir, "model.bin")):
        raise RuntimeError("Model '%s' is not downloaded yet." % model_name)

    tries = []
    if device in ("auto", "cuda") and cuda_available():
        tries += [("cuda", "float16"), ("cuda", "int8_float16")]
    tries += [("cpu", "int8")]
    model, err, used = None, None, "cpu"
    for dev, ct in tries:
        try:
            log("Loading %s on %s (%s)..." % (model_name, dev.upper(), ct))
            model = WhisperModel(mdir, device=dev, compute_type=ct, cpu_threads=cpu_threads())
            used = dev
            break
        except Exception as e:  # missing cuBLAS/cuDNN, old GPU, ...
            err = e
            log("  %s not usable: %s" % (dev.upper(), str(e).splitlines()[0][:160]))
    if model is None:
        raise RuntimeError(str(err))

    from .media import decode_audio, decode_audio_slice, probe_duration
    total_dur = probe_duration(path)
    acc_words = 0
    acc_segs = 0

    def _run_chunk(dev_model, audio, offset=0.0, max_end=None, full_dur=None, lang_override=None):
        nonlocal acc_words, acc_segs
        segs, info = dev_model.transcribe(
            audio, language=(lang_override or language) or None, task=task, beam_size=1 if fast else 5,
            best_of=1 if fast else 5, word_timestamps=True, vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500), initial_prompt=prompt or None,
            condition_on_previous_text=False)
        dur_ref = max(0.1, float(full_dur or getattr(info, "duration", 0.0) or 0.1))
        chunk_words = []
        last_end = 0.0
        for seg in segs:
            if cancel.is_set():
                raise Cancelled()
            # On non-final chunks stop before segments starting past max_end so boundaries never clip words
            if max_end is not None and float(seg.start) >= max_end:
                break
            seg_w = 0
            for w in (seg.words or []):
                t = w.word.strip()
                if t:
                    chunk_words.append({"t": t, "s": offset + float(w.start), "e": offset + float(w.end)})
                    seg_w += 1
            if seg_w:
                acc_words += seg_w
                acc_segs += 1
            last_end = max(last_end, float(seg.end))
            if on_stats:
                on_stats(acc_words, acc_segs)
            if on_progress:
                on_progress(min(0.99, (offset + float(seg.end)) / dur_ref), seg.text.strip())
        return chunk_words, info, last_end

    def _run_with_fallback(audio, offset=0.0, max_end=None, full_dur=None, lang_override=None):
        nonlocal model, used
        try:
            return _run_chunk(model, audio, offset=offset, max_end=max_end, full_dur=full_dur, lang_override=lang_override)
        except Cancelled:
            raise
        except Exception as e:
            if used != "cuda":
                raise
            log("GPU failed during run (%s) - switching to CPU." % str(e).splitlines()[0][:160])
            model = WhisperModel(mdir, device="cpu", compute_type="int8", cpu_threads=cpu_threads())
            used = "cpu"
            return _run_chunk(model, audio, offset=offset, max_end=max_end, full_dur=full_dur, lang_override=lang_override)

    # Short audio (<= 10 min): single-pass fast path
    if total_dur <= LONG_AUDIO_THRESHOLD:
        log("Reading audio...")
        audio = decode_audio(path)
        words, info, _ = _run_with_fallback(audio)
        del audio
        if on_progress:
            on_progress(1.0, "")
        log("Done on %s. Language: %s (%.0f%%)" % (used.upper(), info.language, info.language_probability * 100))
        return words, info

    # Long audio (> 10 min, supports 2+ hour files cleanly in ~39 MB PCM chunks)
    all_words = []
    chunk_start = 0.0
    chunk_idx = 0
    est_chunks = max(1, int((total_dur + CHUNK_SEC - 1) // CHUNK_SEC))
    locked_lang = language or None
    best_info = SimpleNamespace(language=language or "en", language_probability=1.0, duration=total_dur)

    while chunk_start < total_dur - 0.15:
        if cancel.is_set():
            raise Cancelled()
        chunk_idx += 1
        is_last = (chunk_start + CHUNK_SEC + CHUNK_OVERLAP >= total_dur)
        slice_dur = (total_dur - chunk_start) if is_last else (CHUNK_SEC + CHUNK_OVERLAP)
        end_lbl = min(total_dur, chunk_start + slice_dur)
        log("Reading chunk %d/%d (%s - %s)..." % (chunk_idx, max(est_chunks, chunk_idx), _fmt_mmss(chunk_start), _fmt_mmss(end_lbl)))
        audio = decode_audio_slice(path, start=chunk_start, dur=slice_dur)
        if audio.size < 800:
            del audio
            break
        max_end = None if is_last else CHUNK_SEC
        cw, cinfo, last_end = _run_with_fallback(
            audio, offset=chunk_start, max_end=max_end, full_dur=total_dur, lang_override=locked_lang
        )
        del audio
        all_words.extend(cw)
        if getattr(cinfo, "language", None) and (cw or chunk_idx == 1):
            prob = float(getattr(cinfo, "language_probability", 0.0) or 0.0)
            best_info = SimpleNamespace(language=cinfo.language, language_probability=prob, duration=total_dur)
            if not locked_lang and prob >= 0.50 and cw:
                locked_lang = cinfo.language
        if on_progress:
            prog_t = total_dur if is_last else (chunk_start + max(CHUNK_SEC, last_end))
            on_progress(min(1.0, prog_t / max(0.1, total_dur)), "")
        if is_last:
            break
        chunk_start += max(CHUNK_SEC, last_end)
        gc.collect()

    log("Done on %s (%d words). Language: %s (%.0f%%)" % (
        used.upper(), len(all_words), best_info.language, best_info.language_probability * 100
    ))
    return all_words, best_info


# ---------------------------------------------------------------- optional NVIDIA GPU pack
GPU_WHEELS = [("nvidia-cublas-cu12", "12.9.2.10", ["cublas64_12.dll", "cublasLt64_12.dll"]),
              ("nvidia-cudnn-cu12", "9.29.0.40", ["cudnn64_9.dll", "cudnn_cnn64_9.dll",
                                                  "cudnn_engines_precompiled64_9.dll",
                                                  "cudnn_engines_runtime_compiled64_9.dll",
                                                  "cudnn_engines_tensor_ir64_9.dll", "cudnn_ext64_9.dll",
                                                  "cudnn_graph64_9.dll", "cudnn_heuristic64_9.dll",
                                                  "cudnn_ops64_9.dll"])]


def gpu_status():
    """'ready' (NVIDIA + DLLs), 'no_pack' (NVIDIA card, GPU pack missing) or 'none' (no NVIDIA card)."""
    if not cuda_available():
        return "none"
    import ctypes
    try:
        ctypes.WinDLL("cublas64_12.dll")
        ctypes.WinDLL("cudnn_ops64_9.dll")
        return "ready"
    except OSError:
        return "no_pack"


def download_gpu_pack(on_progress=None, cancel=None):
    """Fetch cuBLAS + cuDNN from PyPI (NVIDIA's official wheels) and keep only the DLLs Whisper needs."""
    import json as _json
    import urllib.request
    import zipfile
    from .paths import GPU, TEMP
    os.makedirs(GPU, exist_ok=True)
    plan = []
    for name, ver, dlls in GPU_WHEELS:
        meta = _json.load(urllib.request.urlopen("https://pypi.org/pypi/%s/%s/json" % (name, ver), timeout=60))
        url = [u for u in meta["urls"] if u["filename"].endswith("win_amd64.whl")][0]
        plan.append((url["url"], url["size"], dlls))
    total = float(sum(p[1] for p in plan))
    done = 0
    for url, size, dlls in plan:
        tmp = os.path.join(TEMP, "gpu_pack.whl")
        with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
                done += len(b)
                if on_progress:
                    on_progress(done / total)
        with zipfile.ZipFile(tmp) as z:
            for m in z.namelist():
                if os.path.basename(m) in dlls:
                    with z.open(m) as src, open(os.path.join(GPU, os.path.basename(m)), "wb") as dst:
                        shutil.copyfileobj(src, dst, 1 << 20)
        os.remove(tmp)
    return GPU
