"""Local AI adapter: Ollama, llama.cpp server, and optional local Qwen/GGUF model discovery."""
import json
import os
import time

from ..paths import MODELS
from .openai_adapter import OpenAIAdapter
from .provider_base import (
    AIProviderAdapter, AIRequest, AIResponse, ProviderConfig,
    http_json, http_sse_lines, validate_endpoint_url,
)


def scan_local_gguf_models():
    """List already-installed .gguf models in user MODELS directory without loading weights into RAM."""
    found = []
    if not os.path.isdir(MODELS):
        return found
    for root_dir, _dirs, files in os.walk(MODELS):
        for fn in files:
            if fn.lower().endswith(".gguf"):
                found.append(os.path.join(root_dir, fn))
    return sorted(found)


class LocalAIAdapter(AIProviderAdapter):
    provider_type = "local"
    DEFAULT_OLLAMA = "http://127.0.0.1:11434"
    DEFAULT_LLAMACPP = "http://127.0.0.1:8080"

    def _is_llamacpp(self, cfg: ProviderConfig):
        return (cfg.local_engine or "").lower() == "llamacpp"

    def _base(self, cfg: ProviderConfig):
        default = self.DEFAULT_LLAMACPP if self._is_llamacpp(cfg) else self.DEFAULT_OLLAMA
        return validate_endpoint_url(cfg.base_url or default, allow_local_http=True)

    def list_models(self, cfg: ProviderConfig, api_key: str = "", cancel=None):
        if self._is_llamacpp(cfg):
            oa = OpenAIAdapter()
            oa.provider_type = "local"
            models = oa.list_models(cfg, api_key, cancel=cancel, allow_local=True)
            return models + [f"gguf:{os.path.basename(p)}" for p in scan_local_gguf_models()]
        base = self._base(cfg)
        data = http_json(f"{base}/api/tags", timeout=8.0, cancel=cancel)
        models = [m.get("name") for m in (data.get("models") or []) if m.get("name")]
        for gp in scan_local_gguf_models():
            tag = f"gguf:{os.path.basename(gp)}"
            if tag not in models:
                models.append(tag)
        return models

    def test_connection(self, cfg: ProviderConfig, api_key: str = "", cancel=None):
        models = self.list_models(cfg, api_key, cancel=cancel)
        eng = "llama.cpp" if self._is_llamacpp(cfg) else "Ollama"
        return True, f"{eng} connected ({len(models)} local model(s))", models

    def generate(self, cfg: ProviderConfig, api_key: str, req: AIRequest, on_chunk=None, cancel=None):
        if self._is_llamacpp(cfg):
            oa = OpenAIAdapter()
            oa.provider_type = "local"
            return oa.generate(cfg, api_key, req, on_chunk=on_chunk, cancel=cancel, allow_local=True)

        t0 = time.monotonic()
        base = self._base(cfg)
        model = (cfg.model or "qwen2.5:7b").strip()
        if model.startswith("gguf:"):
            model = model[5:]
        msgs = []
        if req.system_prompt:
            msgs.append({"role": "system", "content": req.system_prompt})
        for m in req.messages:
            item = {"role": m.get("role") or "user", "content": m.get("content") or ""}
            if req.images_authorized and m.get("images"):
                item["images"] = list(m["images"])
            msgs.append(item)

        payload = {
            "model": model,
            "messages": msgs,
            "stream": bool(req.stream and on_chunk is not None),
            "options": {"temperature": float(req.temperature if req.temperature is not None else cfg.temperature)},
        }
        if req.json_schema is not None:
            payload["format"] = "json"
        url = f"{base}/api/chat"
        if payload["stream"]:
            chunks = []
            for line in http_sse_lines(url, payload=payload, timeout=cfg.timeout_sec, cancel=cancel):
                ev = json.loads(line)
                txt = (ev.get("message") or {}).get("content") or ""
                if txt:
                    chunks.append(txt)
                    on_chunk(txt)
                if ev.get("done"):
                    break
            return AIResponse(
                text="".join(chunks),
                provider_id=cfg.id,
                provider_type=self.provider_type,
                model=model,
                elapsed_sec=time.monotonic() - t0,
            )

        data = http_json(url, method="POST", payload=payload, timeout=cfg.timeout_sec, cancel=cancel)
        txt = (data.get("message") or {}).get("content") or ""
        if txt and on_chunk is not None:
            on_chunk(txt)
        return AIResponse(
            text=txt,
            provider_id=cfg.id,
            provider_type=self.provider_type,
            model=model,
            input_tokens=int(data.get("prompt_eval_count") or 0),
            output_tokens=int(data.get("eval_count") or 0),
            elapsed_sec=time.monotonic() - t0,
        )
