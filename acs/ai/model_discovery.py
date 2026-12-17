"""Model discovery and static cost estimation metadata."""
from .provider_base import ProviderConfig


_KNOWN_COST_PER_1K_USD = {
    "gpt-4o-mini": (0.00015, 0.00060),
    "gpt-4o": (0.0025, 0.010),
    "gpt-4.1-mini": (0.0004, 0.0016),
    "claude-sonnet-4": (0.003, 0.015),
    "claude-3-7-sonnet": (0.003, 0.015),
    "claude-3-5-haiku": (0.0008, 0.004),
    "gemini-2.5-flash": (0.00015, 0.0006),
    "gemini-2.0-flash": (0.0001, 0.0004),
    "gemini-2.5-pro": (0.00125, 0.005),
}


def estimate_cost_usd(model: str, in_tok: int, out_tok: int, is_paid: bool = True) -> float:
    if not is_paid or (in_tok <= 0 and out_tok <= 0):
        return 0.0
    m = (model or "").lower()
    for prefix, (pin, pout) in _KNOWN_COST_PER_1K_USD.items():
        if prefix in m:
            return round((in_tok / 1000.0) * pin + (out_tok / 1000.0) * pout, 6)
    return 0.0


def supports_vision(provider_type: str, model: str) -> bool:
    m = (model or "").lower()
    if provider_type == "openai":
        return any(k in m for k in ("4o", "4.1", "vision", "gpt-5"))
    if provider_type == "anthropic":
        return "claude-3" in m or "claude-sonnet-4" in m or "claude-opus-4" in m
    if provider_type == "gemini":
        return "gemini" in m
    if provider_type == "local":
        return any(k in m for k in ("llava", "qwen2-vl", "qwen2.5-vl", "vision", "minicpm"))
    return any(k in m for k in ("vision", "gpt-4o", "claude-3", "gemini"))


def discover_models(registry, cfg: ProviderConfig, api_key: str = "", cancel=None) -> list:
    adapter = registry.get(cfg.provider_type)
    return adapter.list_models(cfg, api_key, cancel=cancel)
