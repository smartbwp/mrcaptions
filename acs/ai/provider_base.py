"""Provider-independent interface, normalized messages, HTTP transport, and errors."""
from dataclasses import dataclass, field
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request


class AIError(RuntimeError):
    """Base error for AI provider calls."""


class AuthError(AIError):
    """Invalid, missing, or unauthorized API key."""


class RateLimitError(AIError):
    """HTTP 429 rate limit or quota exceeded."""


class TimeoutError_(AIError):
    """Network or generation timeout."""


class ContextOverflowError(AIError):
    """Prompt/context exceeds model limit."""


class ModelUnsupportedError(AIError):
    """Selected model is unsupported or not found."""


class NetworkError(AIError):
    """Connectivity or TLS verification failure."""


class CancelledError(AIError):
    """User cancelled active AI request."""


@dataclass
class ProviderConfig:
    id: str
    name: str
    provider_type: str  # openai | anthropic | gemini | openai_compatible | local
    base_url: str = ""
    model: str = ""
    custom_headers: dict = field(default_factory=dict)
    extra_params: dict = field(default_factory=dict)
    temperature: float = 0.2
    max_tokens: int = 2048
    timeout_sec: float = 45.0
    is_paid: bool = True
    enabled: bool = True
    chat_path: str = ""
    models_path: str = ""
    auth_header: str = "Authorization"
    auth_prefix: str = "Bearer "
    local_engine: str = "ollama"  # ollama | llamacpp | gguf

    def to_public_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "provider_type": self.provider_type,
            "base_url": self.base_url,
            "model": self.model,
            "custom_headers": dict(self.custom_headers or {}),
            "extra_params": dict(self.extra_params or {}),
            "temperature": float(self.temperature),
            "max_tokens": int(self.max_tokens),
            "timeout_sec": float(self.timeout_sec),
            "is_paid": bool(self.is_paid),
            "enabled": bool(self.enabled),
            "chat_path": self.chat_path,
            "models_path": self.models_path,
            "auth_header": self.auth_header,
            "auth_prefix": self.auth_prefix,
            "local_engine": self.local_engine,
        }

    @classmethod
    def from_dict(cls, d):
        allowed = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in (d or {}).items() if k in allowed})


@dataclass
class AIToolCall:
    id: str
    name: str
    arguments: dict = field(default_factory=dict)


@dataclass
class AIRequest:
    messages: list  # [{"role": "system"|"user"|"assistant", "content": str, "images": [b64_png]}]
    system_prompt: str = ""
    tools: list = field(default_factory=list)
    json_schema: dict = None
    temperature: float = None
    max_tokens: int = None
    stream: bool = True
    images_authorized: bool = False


@dataclass
class AIResponse:
    text: str
    provider_id: str = ""
    provider_type: str = ""
    model: str = ""
    tool_calls: list = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    raw_finish_reason: str = ""
    elapsed_sec: float = 0.0


def validate_endpoint_url(url, allow_local_http=False):
    u = (url or "").strip()
    if not u:
        raise AuthError("Empty provider base URL")
    parsed = urllib.parse.urlparse(u)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    is_local = host in ("localhost", "127.0.0.1", "::1")
    if scheme == "https":
        return u.rstrip("/")
    if scheme == "http" and (allow_local_http or is_local):
        return u.rstrip("/")
    raise NetworkError(f"Insecure URL rejected ({u}). HTTPS is required for remote endpoints.")


def http_json(url, method="GET", headers=None, payload=None, timeout=45.0, cancel=None):
    if cancel is not None and cancel.is_set():
        raise CancelledError("Cancelled")
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    hdrs = {"User-Agent": "MrCaptions-AI/1.0", "Accept": "application/json"}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    ctx = ssl.create_default_context() if url.lower().startswith("https://") else None
    try:
        with urllib.request.urlopen(req, timeout=float(timeout or 45.0), context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raw_err = ""
        try:
            raw_err = e.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        _raise_http_error(e.code, raw_err)
    except urllib.error.URLError as e:
        if "timed out" in str(e.reason).lower():
            raise TimeoutError_(f"Request timed out: {e.reason}")
        raise NetworkError(f"Network error: {e.reason}")
    except TimeoutError as e:
        raise TimeoutError_(f"Request timed out: {e}")


def http_sse_lines(url, headers=None, payload=None, timeout=45.0, cancel=None):
    """Yield decoded non-empty lines from an HTTP SSE or NDJSON streaming response."""
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    hdrs = {"User-Agent": "MrCaptions-AI/1.0", "Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=body, headers=hdrs, method="POST")
    ctx = ssl.create_default_context() if url.lower().startswith("https://") else None
    try:
        with urllib.request.urlopen(req, timeout=float(timeout or 45.0), context=ctx) as resp:
            for raw in resp:
                if cancel is not None and cancel.is_set():
                    raise CancelledError("Cancelled by user")
                line = raw.decode("utf-8", errors="replace").strip()
                if line:
                    yield line
    except urllib.error.HTTPError as e:
        raw_err = ""
        try:
            raw_err = e.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        _raise_http_error(e.code, raw_err)
    except urllib.error.URLError as e:
        if "timed out" in str(e.reason).lower():
            raise TimeoutError_(f"Stream timed out: {e.reason}")
        raise NetworkError(f"Network error: {e.reason}")
    except TimeoutError as e:
        raise TimeoutError_(f"Stream timed out: {e}")


def _raise_http_error(code, body_txt):
    lo = (body_txt or "").lower()
    if code in (401, 403):
        raise AuthError(f"Authentication failed (HTTP {code}): {body_txt}")
    if code == 429:
        raise RateLimitError(f"Rate limit exceeded (HTTP 429): {body_txt}")
    if code == 404 or ("model" in lo and ("not found" in lo or "does not exist" in lo or "unsupported" in lo)):
        raise ModelUnsupportedError(f"Model not found or unsupported (HTTP {code}): {body_txt}")
    if any(k in lo for k in ("context length", "maximum context", "token limit", "too many tokens", "max_tokens")):
        raise ContextOverflowError(f"Context limit exceeded (HTTP {code}): {body_txt}")
    if code in (408, 504):
        raise TimeoutError_(f"Gateway timeout (HTTP {code}): {body_txt}")
    raise AIError(f"Provider error HTTP {code}: {body_txt}")


class AIProviderAdapter:
    """Abstract adapter interface implemented by every AI provider plugin."""
    provider_type = "base"

    def test_connection(self, cfg: ProviderConfig, api_key: str, cancel=None) -> tuple:
        """Returns (ok: bool, message: str, models: list[str])."""
        raise NotImplementedError

    def list_models(self, cfg: ProviderConfig, api_key: str, cancel=None) -> list:
        raise NotImplementedError

    def generate(self, cfg: ProviderConfig, api_key: str, req: AIRequest, on_chunk=None, cancel=None) -> AIResponse:
        raise NotImplementedError
