"""OpenAI-compatible custom endpoint adapter (OpenRouter, Groq, DeepSeek, custom gateways)."""
from .openai_adapter import OpenAIAdapter
from .provider_base import AuthError, ProviderConfig


class OpenAICompatibleAdapter(OpenAIAdapter):
    provider_type = "openai_compatible"
    DEFAULT_BASE = "https://openrouter.ai/api/v1"
    DEFAULT_MODELS = ["openai/gpt-4o-mini", "anthropic/claude-3.5-sonnet", "meta-llama/llama-3.3-70b-instruct"]

    def list_models(self, cfg: ProviderConfig, api_key: str, cancel=None, allow_local=True):
        if not (cfg.base_url or "").strip():
            raise AuthError("Custom Base URL is required.")
        return super().list_models(cfg, api_key, cancel=cancel, allow_local=True)

    def test_connection(self, cfg: ProviderConfig, api_key: str, cancel=None, allow_local=True):
        models = self.list_models(cfg, api_key, cancel=cancel, allow_local=True)
        return True, f"Endpoint connected ({len(models)} models)", models

    def generate(self, cfg: ProviderConfig, api_key: str, req, on_chunk=None, cancel=None, allow_local=True):
        if not (cfg.base_url or "").strip():
            raise AuthError("Custom Base URL is required.")
        return super().generate(cfg, api_key, req, on_chunk=on_chunk, cancel=cancel, allow_local=True)
