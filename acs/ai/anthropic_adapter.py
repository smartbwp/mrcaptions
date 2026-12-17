"""Dedicated Anthropic Claude Messages API adapter (`/v1/messages`)."""
import json
import time

from .provider_base import (
    AIProviderAdapter, AIRequest, AIResponse, AIToolCall, AuthError,
    ProviderConfig, http_json, http_sse_lines, validate_endpoint_url,
)


class AnthropicAdapter(AIProviderAdapter):
    provider_type = "anthropic"
    DEFAULT_BASE = "https://api.anthropic.com"
    API_VERSION = "2023-06-01"
    DEFAULT_MODELS = [
        "claude-sonnet-4-20250514",
        "claude-3-7-sonnet-20250219",
        "claude-3-5-haiku-20241022",
    ]

    def _headers(self, cfg: ProviderConfig, api_key: str):
        key = (api_key or "").strip()
        if not key:
            raise AuthError("Anthropic API key is required.")
        hdrs = {
            "x-api-key": key,
            "anthropic-version": self.API_VERSION,
        }
        if cfg.custom_headers:
            hdrs.update(cfg.custom_headers)
        return hdrs

    def list_models(self, cfg: ProviderConfig, api_key: str, cancel=None):
        base = validate_endpoint_url(cfg.base_url or self.DEFAULT_BASE)
        try:
            data = http_json(f"{base}/v1/models", headers=self._headers(cfg, api_key), timeout=15.0, cancel=cancel)
            ms = [m.get("id") for m in (data.get("data") or []) if m.get("id")]
            return ms or list(self.DEFAULT_MODELS)
        except Exception as e:
            if isinstance(e, AuthError):
                raise
            return list(self.DEFAULT_MODELS)

    def test_connection(self, cfg: ProviderConfig, api_key: str, cancel=None):
        models = self.list_models(cfg, api_key, cancel=cancel)
        return True, f"Claude connected ({len(models)} models)", models

    def generate(self, cfg: ProviderConfig, api_key: str, req: AIRequest, on_chunk=None, cancel=None):
        t0 = time.monotonic()
        base = validate_endpoint_url(cfg.base_url or self.DEFAULT_BASE)
        model = (cfg.model or self.DEFAULT_MODELS[0]).strip()
        hdrs = self._headers(cfg, api_key)

        msgs = []
        for m in req.messages:
            role = "assistant" if m.get("role") == "assistant" else "user"
            txt = m.get("content") or ""
            imgs = m.get("images") if req.images_authorized else None
            if imgs and role == "user":
                blocks = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b}} for b in imgs]
                blocks.append({"type": "text", "text": txt})
                msgs.append({"role": role, "content": blocks})
            else:
                msgs.append({"role": role, "content": txt})

        payload = {
            "model": model,
            "messages": msgs,
            "max_tokens": int(req.max_tokens if req.max_tokens is not None else cfg.max_tokens),
            "temperature": float(req.temperature if req.temperature is not None else cfg.temperature),
            "stream": bool(req.stream and on_chunk is not None),
        }
        if req.system_prompt:
            payload["system"] = req.system_prompt
        if req.tools:
            payload["tools"] = [
                {"name": t["name"], "description": t.get("description", ""), "input_schema": t.get("parameters", {"type": "object"})}
                for t in req.tools
            ]

        url = f"{base}/v1/messages"
        if payload["stream"]:
            chunks = []
            calls = []
            cur_tool = None
            cur_json = []
            in_tok, out_tok = 0, 0
            finish = ""
            for line in http_sse_lines(url, headers=hdrs, payload=payload, timeout=cfg.timeout_sec, cancel=cancel):
                if not line.startswith("data:"):
                    continue
                ev = json.loads(line[5:].strip())
                et = ev.get("type")
                if et == "message_start":
                    u = (ev.get("message") or {}).get("usage") or {}
                    in_tok = int(u.get("input_tokens") or 0)
                elif et == "content_block_start":
                    blk = ev.get("content_block") or {}
                    if blk.get("type") == "tool_use":
                        cur_tool = {"id": blk.get("id") or "", "name": blk.get("name") or ""}
                        cur_json = []
                elif et == "content_block_delta":
                    d = ev.get("delta") or {}
                    if d.get("type") == "text_delta" and d.get("text"):
                        chunks.append(d["text"])
                        on_chunk(d["text"])
                    elif d.get("type") == "input_json_delta" and cur_tool is not None:
                        cur_json.append(d.get("partial_json") or "")
                elif et == "content_block_stop" and cur_tool is not None:
                    try:
                        args = json.loads("".join(cur_json) or "{}")
                    except ValueError:
                        args = {}
                    calls.append(AIToolCall(id=cur_tool["id"], name=cur_tool["name"], arguments=args))
                    cur_tool = None
                elif et == "message_delta":
                    u = ev.get("usage") or {}
                    out_tok = int(u.get("output_tokens") or out_tok)
                    finish = (ev.get("delta") or {}).get("stop_reason") or finish
            return AIResponse(
                text="".join(chunks),
                provider_id=cfg.id,
                provider_type=self.provider_type,
                model=model,
                tool_calls=calls,
                input_tokens=in_tok,
                output_tokens=out_tok,
                raw_finish_reason=finish,
                elapsed_sec=time.monotonic() - t0,
            )

        data = http_json(url, method="POST", headers=hdrs, payload=payload, timeout=cfg.timeout_sec, cancel=cancel)
        texts = []
        calls = []
        for blk in data.get("content") or []:
            if blk.get("type") == "text":
                texts.append(blk.get("text") or "")
            elif blk.get("type") == "tool_use":
                calls.append(AIToolCall(id=blk.get("id") or "", name=blk.get("name") or "", arguments=blk.get("input") or {}))
        full = "".join(texts)
        if full and on_chunk is not None:
            on_chunk(full)
        usage = data.get("usage") or {}
        return AIResponse(
            text=full,
            provider_id=cfg.id,
            provider_type=self.provider_type,
            model=data.get("model") or model,
            tool_calls=calls,
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
            raw_finish_reason=data.get("stop_reason") or "",
            elapsed_sec=time.monotonic() - t0,
        )
