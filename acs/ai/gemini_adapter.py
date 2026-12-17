"""Dedicated Google Gemini API adapter (`generativelanguage.googleapis.com`)."""
import json
import time
import urllib.parse

from .provider_base import (
    AIProviderAdapter, AIRequest, AIResponse, AIToolCall, AuthError,
    ProviderConfig, http_json, http_sse_lines, validate_endpoint_url,
)


class GeminiAdapter(AIProviderAdapter):
    provider_type = "gemini"
    DEFAULT_BASE = "https://generativelanguage.googleapis.com"
    DEFAULT_MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.5-pro"]

    def _key(self, api_key: str):
        k = (api_key or "").strip()
        if not k:
            raise AuthError("Google Gemini API key is required.")
        return k

    def list_models(self, cfg: ProviderConfig, api_key: str, cancel=None):
        k = self._key(api_key)
        base = validate_endpoint_url(cfg.base_url or self.DEFAULT_BASE)
        data = http_json(f"{base}/v1beta/models?key={urllib.parse.quote(k)}", timeout=15.0, cancel=cancel)
        out = []
        for m in data.get("models") or []:
            if "generateContent" in (m.get("supportedGenerationMethods") or []):
                name = (m.get("name") or "").replace("models/", "")
                if name:
                    out.append(name)
        return out or list(self.DEFAULT_MODELS)

    def test_connection(self, cfg: ProviderConfig, api_key: str, cancel=None):
        models = self.list_models(cfg, api_key, cancel=cancel)
        return True, f"Gemini connected ({len(models)} models)", models

    def generate(self, cfg: ProviderConfig, api_key: str, req: AIRequest, on_chunk=None, cancel=None):
        t0 = time.monotonic()
        k = self._key(api_key)
        base = validate_endpoint_url(cfg.base_url or self.DEFAULT_BASE)
        model = (cfg.model or self.DEFAULT_MODELS[0]).strip().replace("models/", "")

        contents = []
        for m in req.messages:
            role = "model" if m.get("role") == "assistant" else "user"
            parts = [{"text": m.get("content") or ""}]
            imgs = m.get("images") if req.images_authorized else None
            if imgs and role == "user":
                for b64 in imgs:
                    parts.append({"inlineData": {"mimeType": "image/png", "data": b64}})
            contents.append({"role": role, "parts": parts})

        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": float(req.temperature if req.temperature is not None else cfg.temperature),
                "maxOutputTokens": int(req.max_tokens if req.max_tokens is not None else cfg.max_tokens),
            },
        }
        if req.system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": req.system_prompt}]}
        if req.json_schema is not None:
            payload["generationConfig"]["responseMimeType"] = "application/json"
        if req.tools:
            payload["tools"] = [{"functionDeclarations": req.tools}]

        hdrs = dict(cfg.custom_headers or {})
        use_stream = bool(req.stream and on_chunk is not None)
        ep = "streamGenerateContent?alt=sse&" if use_stream else "generateContent?"
        url = f"{base}/v1beta/models/{urllib.parse.quote(model)}:{ep}key={urllib.parse.quote(k)}"

        if use_stream:
            chunks = []
            calls = []
            in_tok, out_tok = 0, 0
            for line in http_sse_lines(url, headers=hdrs, payload=payload, timeout=cfg.timeout_sec, cancel=cancel):
                if not line.startswith("data:"):
                    continue
                ev = json.loads(line[5:].strip())
                um = ev.get("usageMetadata") or {}
                in_tok = int(um.get("promptTokenCount") or in_tok)
                out_tok = int(um.get("candidatesTokenCount") or out_tok)
                for cand in ev.get("candidates") or []:
                    for part in (cand.get("content") or {}).get("parts") or []:
                        if part.get("text"):
                            chunks.append(part["text"])
                            on_chunk(part["text"])
                        if part.get("functionCall"):
                            fc = part["functionCall"]
                            calls.append(AIToolCall(id=f"gem_{len(calls)}", name=fc.get("name") or "", arguments=fc.get("args") or {}))
            return AIResponse(
                text="".join(chunks),
                provider_id=cfg.id,
                provider_type=self.provider_type,
                model=model,
                tool_calls=calls,
                input_tokens=in_tok,
                output_tokens=out_tok,
                elapsed_sec=time.monotonic() - t0,
            )

        data = http_json(url, method="POST", headers=hdrs, payload=payload, timeout=cfg.timeout_sec, cancel=cancel)
        texts = []
        calls = []
        for cand in data.get("candidates") or []:
            for part in (cand.get("content") or {}).get("parts") or []:
                if part.get("text"):
                    texts.append(part["text"])
                if part.get("functionCall"):
                    fc = part["functionCall"]
                    calls.append(AIToolCall(id=f"gem_{len(calls)}", name=fc.get("name") or "", arguments=fc.get("args") or {}))
        full = "".join(texts)
        if full and on_chunk is not None:
            on_chunk(full)
        um = data.get("usageMetadata") or {}
        return AIResponse(
            text=full,
            provider_id=cfg.id,
            provider_type=self.provider_type,
            model=model,
            tool_calls=calls,
            input_tokens=int(um.get("promptTokenCount") or 0),
            output_tokens=int(um.get("candidatesTokenCount") or 0),
            elapsed_sec=time.monotonic() - t0,
        )
