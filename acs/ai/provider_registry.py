"""Plugin registry for AI provider adapters."""
from .anthropic_adapter import AnthropicAdapter
from .g4f_adapter import G4FAdapter
from .gemini_adapter import GeminiAdapter
from .local_ai_adapter import LocalAIAdapter
from .openai_adapter import OpenAIAdapter
from .openai_compatible_adapter import OpenAICompatibleAdapter


class ProviderRegistry:
    """Extensible registry mapping `provider_type` strings to AIProviderAdapter instances."""

    def __init__(self):
        self._adapters = {}
        self.register(OpenAIAdapter())
        self.register(AnthropicAdapter())
        self.register(GeminiAdapter())
        self.register(OpenAICompatibleAdapter())
        self.register(LocalAIAdapter())
        self.register(G4FAdapter())

    def register(self, adapter):
        ptype = getattr(adapter, "provider_type", "")
        if not ptype:
            raise ValueError("Adapter must define provider_type")
        self._adapters[ptype] = adapter

    def get(self, provider_type):
        ad = self._adapters.get(provider_type)
        if ad is None:
            raise ValueError(f"Unknown AI provider type: {provider_type}")
        return ad

    def supported_types(self):
        return list(self._adapters.keys())


DEFAULT_REGISTRY = ProviderRegistry()
