"""Official OpenAI API adapter + shared OpenAI-compatible protocol logic."""
import json
import time

from .provider_base import (
    AIProviderAdapter, AIRequest, AIResponse, AIToolCall, AuthError,
    ProviderConfig, http_json, http_sse_lines, validate_endpoint_url,
)


def _format_openai_messages(req: AIRequest):
    msgs = []
    if req.system_prompt:
        msgs.append({"role": "system", "content": req.system_prompt})
    for m in req.messages:
        role = m.get("role") or "user"
        txt = m.get("content") or ""
        imgs = m.get("images") if req.images_authorized else None
        if imgs and role == "user":
            parts = [{"type": "text", "text": txt}]
            for b64 in imgs:
                parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
            msgs.append({"role": role, "content": parts})
        else:
            msgs.append({"role": role, "content": txt})
    return msgs


class OpenAIAdapter(AIProviderAdapter):
    provider_type = "openai"
    DEFAULT_BASE = "https://api.openai.com"
    DEFAULT_MODELS = ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"]

    def _headers(self, cfg: ProviderConfig, api_key: str):
        hdrs = dict(cfg.custom_headers or {})
        key = (api_key or "").strip()
        if key:
            prefix = cfg.auth_prefix if cfg.auth_prefix is not None else "Bearer "
            hdrs[cfg.auth_header or "Authorization"] = f"{prefix}{key}"
        return hdrs

    def _base(self, cfg: ProviderConfig, allow_local=False):
        return validate_endpoint_url(cfg.base_url or self.DEFAULT_BASE, allow_local_http=allow_local)

    def _chat_url(self, cfg: ProviderConfig, allow_local=False):
        base = self._base(cfg, allow_local=allow_local)
        path = (cfg.chat_path or "").strip()
        if not path:
            path = "/chat/completions" if base.endswith("/v1") else "/v1/chat/completions"
        elif not path.startswith("/"):
            path = "/" + path
        return base + path

    def _models_url(self, cfg: ProviderConfig, allow_local=False):
        base = self._base(cfg, allow_local=allow_local)
        path = (cfg.models_path or "").strip()
        if not path:
            path = "/models" if base.endswith("/v1") else "/v1/models"
        elif not path.startswith("/"):
            path = "/" + path
        return base + path

    def list_models(self, cfg: ProviderConfig, api_key: str, cancel=None, allow_local=False):
        if self.provider_type == "openai" and not (api_key or "").strip():
            raise AuthError("OpenAI API key is required.")
        data = http_json(
            self._models_url(cfg, allow_local=allow_local),
            headers=self._headers(cfg, api_key),
            timeout=min(15.0, float(cfg.timeout_sec or 30.0)),
            cancel=cancel,
        )
        if isinstance(data, list):
            models = []
            for m in data:
                if isinstance(m, dict):
                    nm = m.get("name") or m.get("id") or ""
                    if nm and nm not in models:
                        models.append(nm)
                    for al in (m.get("aliases") or []):
                        if al and al not in models:
                            models.append(str(al))
                elif isinstance(m, str) and m not in models:
                    models.append(m)
            return models or list(self.DEFAULT_MODELS)
        models = sorted({m.get("id", "") for m in (data.get("data") or []) if m.get("id")})
        return models or list(self.DEFAULT_MODELS)

    def test_connection(self, cfg: ProviderConfig, api_key: str, cancel=None, allow_local=False):
        models = self.list_models(cfg, api_key, cancel=cancel, allow_local=allow_local)
        return True, f"Connected ({len(models)} model(s) available)", models

    def generate(self, cfg: ProviderConfig, api_key: str, req: AIRequest, on_chunk=None, cancel=None, allow_local=False):
        if self.provider_type == "openai" and not (api_key or "").strip():
            raise AuthError("OpenAI API key is required.")
        t0 = time.monotonic()
        model = (cfg.model or self.DEFAULT_MODELS[0]).strip()
        payload = {
            "model": model,
            "messages": _format_openai_messages(req),
            "temperature": float(req.temperature if req.temperature is not None else cfg.temperature),
            "max_tokens": int(req.max_tokens if req.max_tokens is not None else cfg.max_tokens),
            "stream": bool(req.stream and on_chunk is not None),
        }
        if cfg.extra_params:
            for k, v in cfg.extra_params.items():
                if k not in ("messages", "model", "stream"):
                    payload[k] = v
        if req.json_schema is not None:
            payload["response_format"] = {"type": "json_object"}
        if req.tools:
            payload["tools"] = [{"type": "function", "function": t} for t in req.tools]

        url = self._chat_url(cfg, allow_local=allow_local)
        hdrs = self._headers(cfg, api_key)

        if payload["stream"]:
            chunks = []
            tool_buf = {}
            finish = ""
            for line in http_sse_lines(url, headers=hdrs, payload=payload, timeout=cfg.timeout_sec, cancel=cancel):
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw == "[DONE]":
                    break
                ev = json.loads(raw)
                chs = ev.get("choices") or []
                if not chs:
                    continue
                ch = chs[0]
                finish = ch.get("finish_reason") or finish
                delta = ch.get("delta") or {}
                if delta.get("content"):
                    c_txt = delta["content"]
                    chunks.append(c_txt)
                    on_chunk(c_txt)
                for tc in delta.get("tool_calls") or []:
                    idx = tc.get("index", 0)
                    b = tool_buf.setdefault(idx, {"id": tc.get("id") or f"tc_{idx}", "name": "", "args": ""})
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        b["name"] += fn["name"]
                    if fn.get("arguments"):
                        b["args"] += fn["arguments"]
            calls = []
            for _idx, b in sorted(tool_buf.items()):
                try:
                    args = json.loads(b["args"] or "{}")
                except ValueError:
                    args = {"raw": b["args"]}
                calls.append(AIToolCall(id=b["id"], name=b["name"], arguments=args))
            return AIResponse(
                text="".join(chunks),
                provider_id=cfg.id,
                provider_type=self.provider_type,
                model=model,
                tool_calls=calls,
                raw_finish_reason=finish,
                elapsed_sec=time.monotonic() - t0,
            )

        data = http_json(url, method="POST", headers=hdrs, payload=payload, timeout=cfg.timeout_sec, cancel=cancel)
        chs = data.get("choices") or [{}]
        msg = chs[0].get("message") or {}
        usage = data.get("usage") or {}
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = {}
            calls.append(AIToolCall(id=tc.get("id") or "", name=fn.get("name") or "", arguments=args))
        txt = msg.get("content") or ""
        if txt and on_chunk is not None:
            on_chunk(txt)
        return AIResponse(
            text=txt,
            provider_id=cfg.id,
            provider_type=self.provider_type,
            model=data.get("model") or model,
            tool_calls=calls,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            raw_finish_reason=chs[0].get("finish_reason") or "",
            elapsed_sec=time.monotonic() - t0,
        )
