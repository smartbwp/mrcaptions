"""Zero-key multi-model AI adapter powered by g4f (gpt4free) with verified working free models."""
import re
import time

from .provider_base import AIError, AIProviderAdapter, AIRequest, AIResponse, ProviderConfig, RateLimitError

G4F_WORKING_MODELS = [
    "gemini-2.5-flash",
    "gpt-4o",
    "mistral-small-3.1-24b",
    "llama-3.3-70b",
    "gpt-4o-mini",
    "default",
]


def _clean_g4f_text(txt: str) -> str:
    s = (txt or "").strip()
    # Some g4f backends prepend or return only empty markdown headings like "####" or "#### \n\n"
    s = re.sub(r"^#{1,6}\s*(?:\n+|$)", "", s).strip()
    if s and not any(ch.isalnum() for ch in s):
        return ""
    return s


class G4FAdapter(AIProviderAdapter):
    provider_type = "g4f"
    DEFAULT_MODELS = list(G4F_WORKING_MODELS)

    def _client(self):
        try:
            from g4f.client import Client
        except Exception as e:
            raise AIError(f"g4f package not installed: {e}") from e
        return Client()

    def list_models(self, cfg: ProviderConfig, api_key: str, cancel=None):
        return list(G4F_WORKING_MODELS)

    def test_connection(self, cfg: ProviderConfig, api_key: str, cancel=None):
        self._client()
        return True, f"g4f Free Multi-Model Ready ({len(G4F_WORKING_MODELS)} working models)", list(G4F_WORKING_MODELS)

    def generate(self, cfg: ProviderConfig, api_key: str, req: AIRequest, on_chunk=None, cancel=None) -> AIResponse:
        t0 = time.monotonic()
        client = self._client()
        model = (cfg.model or G4F_WORKING_MODELS[0]).strip()
        msgs = []
        if req.system_prompt:
            msgs.append({"role": "system", "content": req.system_prompt})
        for m in (req.messages or []):
            msgs.append({"role": m.get("role") or "user", "content": str(m.get("content") or "")})

        try:
            resp = client.chat.completions.create(
                model=model,
                messages=msgs,
            )
            txt = ""
            if getattr(resp, "choices", None):
                txt = _clean_g4f_text(getattr(resp.choices[0].message, "content", "") or "")
            if not txt:
                raise AIError(f"Empty response from g4f model '{model}'")
            if on_chunk is not None:
                on_chunk(txt)
            return AIResponse(
                text=txt,
                provider_id=cfg.id,
                provider_type=self.provider_type,
                model=model,
                raw_finish_reason="stop",
                elapsed_sec=time.monotonic() - t0,
                estimated_cost_usd=0.0,
            )
        except Exception as e:
            low = str(e).lower()
            if any(k in low for k in ("429", "402", "rate", "limit", "quota", "cake", "credit")):
                raise RateLimitError(str(e)) from e
            raise AIError(str(e)) from e
