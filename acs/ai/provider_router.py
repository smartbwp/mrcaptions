"""Central AIProviderRouter: routes requests, normalizes outputs, handles retries/costs/paid fallback approval."""
import json
import os
import threading
import time

from ..paths import USERDATA
from .api_key_manager import DEFAULT_KEY_MANAGER, APIKeyManager
from .model_discovery import estimate_cost_usd
from .provider_base import (
    AIError, AIRequest, AIResponse, CancelledError, NetworkError,
    ProviderConfig, RateLimitError, TimeoutError_,
)
from .provider_registry import DEFAULT_REGISTRY, ProviderRegistry

PROVIDERS_PATH = os.path.join(USERDATA, "ai_providers.json")

ZERO_KEY_PROVIDER_IDS = {"g4f_free", "llm7_free", "pollinations_free"}

# Verified working zero-key free models that auto-rotate when any slot hits a token/rate limit
G4F_FREE_POOL = ["gemini-2.5-flash", "gpt-4o", "mistral-small-3.1-24b", "llama-3.3-70b", "gpt-4o-mini", "default"]
LLM7_FREE_POOL = ["default"]
POLLINATIONS_FREE_POOL = ["openai"]

STARTER_PROVIDERS = [
    ProviderConfig(id="g4f_free", name="Free AI Multi-Model (GPT-4o / Gemini / Llama)", provider_type="g4f",
                   base_url="https://g4f.dev", model="gemini-2.5-flash", is_paid=False),
    ProviderConfig(id="llm7_free", name="LLM7 Free Cloud (Working · No Key)", provider_type="openai_compatible",
                   base_url="https://api.llm7.io/v1", model="default", is_paid=False),
    ProviderConfig(id="pollinations_free", name="Pollinations Free Cloud (Working · No Key)", provider_type="openai_compatible",
                   base_url="https://text.pollinations.ai", chat_path="/openai", models_path="/models",
                   model="openai", is_paid=False),
    ProviderConfig(id="groq_free", name="Groq Free Cloud (API Key)", provider_type="openai_compatible",
                   base_url="https://api.groq.com/openai/v1", model="llama-3.3-70b-versatile", is_paid=False),
    ProviderConfig(id="gemini_default", name="Google Gemini Free (API Key)", provider_type="gemini",
                   base_url="https://generativelanguage.googleapis.com", model="gemini-2.5-flash", is_paid=False),
    ProviderConfig(id="custom_openrouter", name="OpenRouter Free (API Key)", provider_type="openai_compatible",
                   base_url="https://openrouter.ai/api/v1", model="meta-llama/llama-3.3-70b-instruct:free", is_paid=False),
    ProviderConfig(id="openai_default", name="OpenAI (API Key)", provider_type="openai",
                   base_url="https://api.openai.com", model="gpt-4o-mini", is_paid=True),
    ProviderConfig(id="anthropic_default", name="Anthropic Claude (API Key)", provider_type="anthropic",
                   base_url="https://api.anthropic.com", model="claude-3-5-haiku-20241022", is_paid=True),
]

_RETIRED_UNKEYED_IDS = {
    "freellmapi_local", "cerebras_free", "github_models_free",
    "nvidia_nim_free", "mistral_free", "local_ollama",
}


def is_zero_key_provider(cfg: ProviderConfig) -> bool:
    if cfg is None:
        return False
    return cfg.provider_type == "local" or cfg.id in ZERO_KEY_PROVIDER_IDS


class AIProviderRouter:
    """Manages saved AI providers cleanly (never saves plain-text keys in JSON) and routes requests."""

    def __init__(self, store_path=PROVIDERS_PATH, key_manager: APIKeyManager = None, registry: ProviderRegistry = None):
        self.store_path = store_path
        self.keys = key_manager or DEFAULT_KEY_MANAGER
        self.registry = registry or DEFAULT_REGISTRY
        self._lock = threading.RLock()
        self.providers = {}
        self.default_provider_id = ""
        self.fallback_provider_id = ""
        self.task_providers = {}
        self.total_tokens = 0
        self.total_cost_usd = 0.0
        self._cooldowns = {}       # (provider_id, model) -> monotonic expiry
        self._rot_idx = 0
        self.last_active_model = "openai"
        self.last_active_provider = "pollinations_free"
        self.load()

    def is_provider_ready(self, provider_id: str) -> bool:
        cfg = self.providers.get(provider_id)
        if cfg is None:
            return False
        if is_zero_key_provider(cfg):
            return True
        return self.keys.has_key(provider_id)

    def load(self):
        with self._lock:
            self.providers = {}
            data = {}
            if os.path.isfile(self.store_path):
                try:
                    with open(self.store_path, encoding="utf-8") as fh:
                        data = json.load(fh)
                except Exception:
                    data = {}
            raw_list = data.get("providers") or []
            if not raw_list:
                for p in STARTER_PROVIDERS:
                    self.providers[p.id] = ProviderConfig.from_dict(p.to_public_dict())
                self.default_provider_id = "g4f_free"
                self.fallback_provider_id = ""
                self.task_providers = {}
                self.save()
                return
            for pd in raw_list:
                cfg = ProviderConfig.from_dict(pd)
                if cfg.id:
                    self.providers[cfg.id] = cfg
            # Remove unkeyed/unconfigured clutter providers from older versions
            changed = False
            for rid in list(self.providers.keys()):
                if rid in _RETIRED_UNKEYED_IDS and not self.keys.has_key(rid):
                    self.providers.pop(rid, None)
                    changed = True
            # Ensure core working free providers are always available
            for sp in STARTER_PROVIDERS:
                if not sp.is_paid and sp.id not in self.providers:
                    self.providers[sp.id] = ProviderConfig.from_dict(sp.to_public_dict())
                    changed = True
            # Upgrade legacy pollinations_free endpoint config cleanly
            pf = self.providers.get("pollinations_free")
            if pf is not None:
                if pf.base_url.rstrip("/").endswith("/openai") or not pf.chat_path or pf.model != "openai" or "Working" not in pf.name:
                    pf.name = "Free AI (Auto-Rotate · Working)"
                    pf.base_url = "https://text.pollinations.ai"
                    pf.chat_path = "/openai"
                    pf.models_path = "/models"
                    pf.model = "openai"
                    changed = True
            l7 = self.providers.get("llm7_free")
            if l7 is not None and (l7.model != "default" or "Working" not in l7.name):
                l7.name = "LLM7 Free Cloud (Working · No Key)"
                l7.model = "default"
                changed = True
            # Ensure g4f_free is always first in insertion order for clean dropdown display
            if "g4f_free" in self.providers:
                ordered = {"g4f_free": self.providers["g4f_free"]}
                for k, v in self.providers.items():
                    if k != "g4f_free":
                        ordered[k] = v
                self.providers = ordered
            self.default_provider_id = data.get("default_provider_id") or "g4f_free"
            # Zero-setup auto-connect: upgrade unkeyed or legacy default to g4f_free Multi-Model Auto-Rotate!
            if (self.default_provider_id not in self.providers
                    or not self.is_provider_ready(self.default_provider_id)
                    or self.default_provider_id == "pollinations_free"):
                if "g4f_free" in self.providers:
                    self.default_provider_id = "g4f_free"
                    changed = True
            if changed:
                self.save()
            self.fallback_provider_id = data.get("fallback_provider_id") or ""
            self.task_providers = dict(data.get("task_providers") or {})

    def save(self):
        with self._lock:
            os.makedirs(os.path.dirname(self.store_path), exist_ok=True)
            doc = {
                "default_provider_id": self.default_provider_id,
                "fallback_provider_id": self.fallback_provider_id,
                "task_providers": self.task_providers,
                "providers": [p.to_public_dict() for p in self.providers.values()],
            }
            with open(self.store_path, "w", encoding="utf-8") as fh:
                json.dump(doc, fh, indent=2)

    def upsert_provider(self, cfg: ProviderConfig, api_key: str = None, set_default=False):
        with self._lock:
            self.providers[cfg.id] = cfg
            if api_key is not None:
                self.keys.set_key(cfg.id, api_key)
            if set_default or not self.default_provider_id:
                self.default_provider_id = cfg.id
            self.save()

    def remove_provider(self, provider_id: str):
        with self._lock:
            self.providers.pop(provider_id, None)
            self.keys.delete_key(provider_id)
            if self.default_provider_id == provider_id:
                self.default_provider_id = next(iter(self.providers), "")
            if self.fallback_provider_id == provider_id:
                self.fallback_provider_id = ""
            for t, pid in list(self.task_providers.items()):
                if pid == provider_id:
                    self.task_providers.pop(t, None)
            self.save()

    def get_provider(self, provider_id: str = "", task: str = "") -> ProviderConfig:
        pid = provider_id or (self.task_providers.get(task) if task else "") or self.default_provider_id
        cfg = self.providers.get(pid)
        if cfg is None and self.providers:
            cfg = next(iter(self.providers.values()))
        if cfg is None:
            raise AIError("No AI provider configured.")
        return cfg

    def test_connection(self, provider_id: str, cancel=None):
        cfg = self.get_provider(provider_id)
        secret = self.keys.get_key(cfg.id)
        ad = self.registry.get(cfg.provider_type)
        try:
            return ad.test_connection(cfg, secret, cancel=cancel)
        except Exception as e:
            raise type(e)(APIKeyManager.redact_text(str(e), [secret])) from e

    def list_models(self, provider_id: str, cancel=None):
        cfg = self.get_provider(provider_id)
        secret = self.keys.get_key(cfg.id)
        ad = self.registry.get(cfg.provider_type)
        try:
            return ad.list_models(cfg, secret, cancel=cancel)
        except Exception as e:
            raise type(e)(APIKeyManager.redact_text(str(e), [secret])) from e

    def _is_cooled_down(self, pid: str, model: str) -> bool:
        with self._lock:
            exp = self._cooldowns.get((pid, model), 0.0)
            return exp > time.monotonic()

    def _mark_cooldown(self, pid: str, model: str, err: Exception):
        msg = str(err).lower()
        is_limit = isinstance(err, RateLimitError) or any(
            k in msg for k in ("429", "rate", "quota", "limit", "token", "402", "exhausted", "overloaded")
        )
        if is_limit:
            if pid == "llm7_free":
                secs = 22.0
            elif pid == "pollinations_free":
                secs = 46.0
            else:
                secs = 60.0
        else:
            secs = 18.0
        with self._lock:
            self._cooldowns[(pid, model)] = time.monotonic() + secs
            self._rot_idx = (self._rot_idx + 1) % max(1, len(G4F_FREE_POOL))

    def _free_rotation_candidates(self, primary_cfg: ProviderConfig, model_override: str = ""):
        """Build ordered list of (ProviderConfig, secret, model_id) across all healthy working free slots."""
        cands = []
        seen = set()

        def _add(cfg_obj: ProviderConfig, mod_id: str, sec: str):
            key = (cfg_obj.id, mod_id)
            if key in seen:
                return
            seen.add(key)
            c = ProviderConfig.from_dict(cfg_obj.to_public_dict())
            c.model = mod_id
            cands.append((c, sec, mod_id))

        g4 = self.providers.get("g4f_free")
        l7 = self.providers.get("llm7_free")
        pf = self.providers.get("pollinations_free")
        with self._lock:
            ri = self._rot_idx
        g4_pool = G4F_FREE_POOL[ri % len(G4F_FREE_POOL):] + G4F_FREE_POOL[:ri % len(G4F_FREE_POOL)]

        # 1. If user chose a specific provider/model, try it first
        if primary_cfg.id == "g4f_free":
            if model_override and model_override in G4F_FREE_POOL:
                g4_pool = [model_override] + [m for m in g4_pool if m != model_override]
            elif model_override:
                g4_pool = [model_override] + g4_pool
            # Prefer user-keyed fast free providers (Groq/Gemini/OpenRouter) if user saved a key
            for alt_id, alt_cfg in list(self.providers.items()):
                if alt_id in ZERO_KEY_PROVIDER_IDS or alt_cfg.is_paid or alt_cfg.provider_type == "local":
                    continue
                alt_sec = self.keys.get_key(alt_id)
                if alt_sec:
                    _add(alt_cfg, alt_cfg.model, alt_sec)
            if g4 is not None:
                for m in g4_pool:
                    _add(g4, m, "")
            if l7 is not None:
                for m in LLM7_FREE_POOL:
                    _add(l7, m, "")
            if pf is not None:
                for m in POLLINATIONS_FREE_POOL:
                    _add(pf, m, "")
        elif primary_cfg.id in ("llm7_free", "pollinations_free"):
            _add(primary_cfg, model_override or primary_cfg.model, "")
            if g4 is not None:
                for m in g4_pool:
                    _add(g4, m, "")
            if l7 is not None and primary_cfg.id != "llm7_free":
                for m in LLM7_FREE_POOL:
                    _add(l7, m, "")
            if pf is not None and primary_cfg.id != "pollinations_free":
                for m in POLLINATIONS_FREE_POOL:
                    _add(pf, m, "")
        else:
            p_sec = self.keys.get_key(primary_cfg.id)
            if is_zero_key_provider(primary_cfg) or p_sec:
                _add(primary_cfg, model_override or primary_cfg.model, p_sec)
            for alt_id, alt_cfg in list(self.providers.items()):
                if alt_id == primary_cfg.id or alt_id in ZERO_KEY_PROVIDER_IDS or alt_cfg.is_paid or alt_cfg.provider_type == "local":
                    continue
                alt_sec = self.keys.get_key(alt_id)
                if alt_sec:
                    _add(alt_cfg, alt_cfg.model, alt_sec)
            if g4 is not None:
                for m in g4_pool:
                    _add(g4, m, "")
            if l7 is not None:
                for m in LLM7_FREE_POOL:
                    _add(l7, m, "")
            if pf is not None:
                for m in POLLINATIONS_FREE_POOL:
                    _add(pf, m, "")

        healthy = [x for x in cands if not self._is_cooled_down(x[0].id, x[2])]
        cooled = [x for x in cands if self._is_cooled_down(x[0].id, x[2])]
        return healthy + cooled

    def route_generate(self, req: AIRequest, provider_id: str = "", task: str = "",
                       model_override: str = "", on_chunk=None, cancel=None,
                       on_fallback_confirm=None) -> AIResponse:
        """Execute AI generation with automatic free-model rotation on token/rate limits."""
        cfg = ProviderConfig.from_dict(self.get_provider(provider_id, task).to_public_dict())
        if model_override:
            cfg.model = model_override
        secret = self.keys.get_key(cfg.id)

        # Free providers (and unkeyed default providers): use automatic rotation across all healthy free models/providers
        if not cfg.is_paid:
            cands = self._free_rotation_candidates(cfg, model_override=model_override)
            last_err = None
            for cand_cfg, cand_sec, cand_mod in cands:
                if cancel is not None and cancel.is_set():
                    raise CancelledError("Cancelled")
                ad = self.registry.get(cand_cfg.provider_type)
                try:
                    # Free zero-key gateways (LLM7/Pollinations) are much more reliable non-streaming;
                    # Pollinations SSE streaming triggers HTTP 400 model-alias bugs.
                    use_req = req
                    use_chunk = on_chunk
                    if cand_cfg.id in ZERO_KEY_PROVIDER_IDS and req.stream:
                        use_req = AIRequest(
                            messages=req.messages,
                            system_prompt=req.system_prompt,
                            temperature=req.temperature,
                            max_tokens=req.max_tokens,
                            stream=False,
                            json_schema=req.json_schema,
                            tools=req.tools,
                            images_authorized=req.images_authorized,
                        )
                        use_chunk = None
                    resp = ad.generate(cand_cfg, cand_sec, use_req, on_chunk=use_chunk, cancel=cancel)
                    if use_chunk is None and on_chunk is not None and resp.text:
                        on_chunk(resp.text)
                    resp.estimated_cost_usd = 0.0
                    with self._lock:
                        self.total_tokens += int(resp.input_tokens + resp.output_tokens)
                        self.last_active_provider = cand_cfg.id
                        self.last_active_model = cand_mod or resp.model
                    return resp
                except CancelledError:
                    raise
                except Exception as e:
                    self._mark_cooldown(cand_cfg.id, cand_mod, e)
                    last_err = type(e)(APIKeyManager.redact_text(str(e), [cand_sec]))
                    continue
        else:
            ad = self.registry.get(cfg.provider_type)
            last_err = None
            for attempt in range(2):
                if cancel is not None and cancel.is_set():
                    raise CancelledError("Cancelled")
                try:
                    resp = ad.generate(cfg, secret, req, on_chunk=on_chunk, cancel=cancel)
                    resp.estimated_cost_usd = estimate_cost_usd(resp.model, resp.input_tokens, resp.output_tokens, cfg.is_paid)
                    with self._lock:
                        self.total_tokens += int(resp.input_tokens + resp.output_tokens)
                        self.total_cost_usd = round(self.total_cost_usd + resp.estimated_cost_usd, 6)
                        self.last_active_provider = cfg.id
                        self.last_active_model = resp.model
                    return resp
                except CancelledError:
                    raise
                except (RateLimitError, TimeoutError_, NetworkError) as e:
                    last_err = type(e)(APIKeyManager.redact_text(str(e), [secret]))
                    if attempt == 0:
                        time.sleep(0.35)
                        continue
                    break
                except Exception as e:
                    last_err = type(e)(APIKeyManager.redact_text(str(e), [secret]))
                    break

        # Never silently switch to a paid fallback provider
        fb_id = self.fallback_provider_id
        if fb_id and fb_id != cfg.id and fb_id in self.providers:
            fb_cfg = self.providers[fb_id]
            approved = True
            if fb_cfg.is_paid:
                if on_fallback_confirm is None:
                    approved = False
                else:
                    approved = bool(on_fallback_confirm(cfg, fb_cfg, str(last_err)))
            if approved:
                fb_secret = self.keys.get_key(fb_cfg.id)
                fb_ad = self.registry.get(fb_cfg.provider_type)
                try:
                    resp = fb_ad.generate(fb_cfg, fb_secret, req, on_chunk=on_chunk, cancel=cancel)
                    resp.estimated_cost_usd = estimate_cost_usd(resp.model, resp.input_tokens, resp.output_tokens, fb_cfg.is_paid)
                    with self._lock:
                        self.total_tokens += int(resp.input_tokens + resp.output_tokens)
                        self.total_cost_usd = round(self.total_cost_usd + resp.estimated_cost_usd, 6)
                    return resp
                except Exception as e2:
                    raise type(e2)(APIKeyManager.redact_text(str(e2), [secret, fb_secret])) from e2
        raise last_err or AIError("No working AI provider available.")
