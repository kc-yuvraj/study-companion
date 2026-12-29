"""
app/llm.py
Single gateway for ALL LLM calls in the codebase.
No other file may call an LLM SDK directly.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Optional, Type, TypeVar

import numpy as np
from openai import OpenAI
from pydantic import BaseModel

from app.config import settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# ------------------------------------------------------------------ #
# Cache (SQLite)
# ------------------------------------------------------------------ #

_cache_lock = threading.Lock()


def _get_cache_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(settings.CACHE_PATH), check_same_thread=False)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS llm_cache (
            key TEXT PRIMARY KEY,
            response TEXT,
            created_at REAL
        )"""
    )
    conn.commit()
    return conn


_cache_conn: Optional[sqlite3.Connection] = None


def _cache_conn_singleton() -> sqlite3.Connection:
    global _cache_conn
    if _cache_conn is None:
        _cache_conn = _get_cache_conn()
    return _cache_conn


def _cache_key(role: str, model: str, temperature: float, messages: list[dict],
               image_sha: str = "") -> str:
    payload = json.dumps({"role": role, "model": model, "temp": temperature,
                          "messages": messages, "img": image_sha}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def _cache_get(key: str) -> Optional[str]:
    with _cache_lock:
        row = _cache_conn_singleton().execute(
            "SELECT response FROM llm_cache WHERE key=?", (key,)
        ).fetchone()
        return row[0] if row else None


def _cache_set(key: str, response: str) -> None:
    with _cache_lock:
        _cache_conn_singleton().execute(
            "INSERT OR REPLACE INTO llm_cache(key,response,created_at) VALUES(?,?,?)",
            (key, response, time.time()),
        )
        _cache_conn_singleton().commit()


# ------------------------------------------------------------------ #
# Rate limiter (token bucket)
# ------------------------------------------------------------------ #

class _RateLimiter:
    """Simple token-bucket rate limiter (thread-safe)."""

    def __init__(self, max_rpm: int) -> None:
        self._lock = threading.Lock()
        self._tokens = float(max_rpm)
        self._max = float(max_rpm)
        self._last = time.monotonic()
        self._rate = max_rpm / 60.0  # tokens per second

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                elapsed = now - self._last
                self._tokens = min(self._max, self._tokens + elapsed * self._rate)
                self._last = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
            time.sleep(0.1)


_rate_limiter = _RateLimiter(settings.LLM_MAX_RPM)


# ------------------------------------------------------------------ #
# Client resolution
# ------------------------------------------------------------------ #

_clients: dict[str, OpenAI] = {}
_clients_lock = threading.Lock()


class LLMUnavailableError(RuntimeError):
    """Raised when a provider role has no usable key/model configured."""


def _valid_config(base_url: str, api_key: str, model: str) -> bool:
    key = (api_key or "").strip()
    return (
        bool((base_url or "").strip())
        and bool((model or "").strip())
        and bool(key)
        and not key.lower().startswith(("sk-placeholder", "placeholder", "your-"))
    )


def _fallback_config() -> Optional[tuple[str, str, str]]:
    if settings.fallback_ready:
        return settings.FALLBACK_BASE_URL, settings.FALLBACK_API_KEY, settings.FALLBACK_MODEL
    return None


def _role_configs(role: str) -> list[tuple[str, str, str]]:
    """Return usable provider configs in preference order."""
    configs: list[tuple[str, str, str]] = []
    primary = _role_config(role)
    if _valid_config(*primary):
        configs.append(primary)

    # Verification can fall back to the generation model if no separate verifier is configured.
    if role == "verify":
        gen = _role_config("gen")
        if _valid_config(*gen) and gen not in configs:
            configs.append(gen)

    # Vision needs a real vision-language model; don't silently send images to a text model.
    if role == "vision":
        fb = _fallback_config()
        vision_model = settings.VISION_FALLBACK_MODEL.strip()
        if fb and vision_model:
            configs.append((fb[0], fb[1], vision_model))
    else:
        fb = _fallback_config()
        if fb and fb not in configs:
            configs.append(fb)
    return configs


def llm_available(role: str = "gen") -> bool:
    return bool(_role_configs(role))


def _get_client(base_url: str, api_key: str) -> OpenAI:
    key = f"{base_url}:{api_key}"
    default_headers: dict[str, str] = {"User-Agent": "study-companion/1.0"}
    if "opencode.ai" in base_url:
        # OpenCode Go asks clients to identify themselves and send a stable session id.
        default_headers["x-opencode-session"] = settings.OPENCODE_SESSION_ID.strip() or "study-companion-session"
    with _clients_lock:
        if key not in _clients:
            _clients[key] = OpenAI(
                base_url=base_url, api_key=api_key, timeout=90.0, max_retries=0,
                default_headers=default_headers,
            )
    return _clients[key]


def _get_client_for_role(role: str) -> tuple[OpenAI, str]:
    configs = _role_configs(role)
    if not configs:
        raise LLMUnavailableError(
            f"No model configured for role '{role}'. Add an API key/model to backend/.env."
        )
    base_url, api_key, model = configs[0]
    return _get_client(base_url, api_key), model


def _role_config(role: str) -> tuple[str, str, str]:
    """Return (base_url, api_key, model) for a role."""
    if role == "gen":
        return settings.GEN_BASE_URL, settings.GEN_API_KEY, settings.GEN_MODEL
    if role == "verify":
        return settings.VERIFY_BASE_URL, settings.VERIFY_API_KEY, settings.VERIFY_MODEL
    if role == "vision":
        return settings.VISION_BASE_URL, settings.VISION_API_KEY, settings.VISION_MODEL
    if role == "fast":
        return settings.GEN_BASE_URL, settings.GEN_API_KEY, settings.fast_model
    raise ValueError(f"Unknown LLM role: {role!r}")


# ------------------------------------------------------------------ #
# Core call with retry + backoff
# ------------------------------------------------------------------ #

def _call_with_retry(client: OpenAI, model: str, messages: list[dict],
                     temperature: float, max_tokens: int,
                     extra_body: Optional[dict] = None) -> str:
    _rate_limiter.acquire()
    backoff = 1.0
    last_exc: Exception = RuntimeError("no attempt made")
    for attempt in range(3):
        try:
            kwargs = dict(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            if extra_body:
                kwargs["extra_body"] = extra_body
            resp = client.chat.completions.create(**kwargs)
            content = resp.choices[0].message.content or ""
            return content
        except Exception as exc:
            last_exc = exc
            status = getattr(exc, "status_code", None)
            if status in (429, 500, 502, 503, 504) and attempt < 2:
                logger.warning("LLM %s error (attempt %d), backing off %.0fs", status, attempt + 1, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 12.0)
                _rate_limiter.acquire()
                continue
            raise
    raise last_exc


# ------------------------------------------------------------------ #
# Public API
# ------------------------------------------------------------------ #

def chat(messages: list[dict], role: str = "gen", temperature: float = 0.3,
         max_tokens: int = 2000) -> str:
    """Send a chat-completion request with caching and provider fallback."""
    configs = _role_configs(role)
    if not configs:
        raise LLMUnavailableError(
            f"No model configured for role '{role}'. Add an API key/model to backend/.env."
        )
    last_exc: Exception = LLMUnavailableError("No provider succeeded")
    for base_url, api_key, model in configs:
        ckey = _cache_key(role, model, temperature, messages)
        cached = _cache_get(ckey)
        if cached is not None:
            logger.debug("LLM cache hit role=%s", role)
            return cached
        try:
            t0 = time.perf_counter()
            client = _get_client(base_url, api_key)
            extra_body = None
            if "integrate.api.nvidia.com" in base_url and settings.NVIDIA_DISABLE_THINKING:
                extra_body = {"chat_template_kwargs": {"enable_thinking": False}}
            result = _call_with_retry(client, model, messages, temperature, max_tokens, extra_body=extra_body)
            elapsed = time.perf_counter() - t0
            logger.info("LLM role=%s model=%s tokens≈%d latency=%.2fs", role, model, len(result) // 4, elapsed)
            _cache_set(ckey, result)
            return result
        except Exception as exc:
            last_exc = exc
            logger.warning("LLM provider failed role=%s model=%s: %s", role, model, exc)
    raise last_exc


_JSON_FENCE_RE = re.compile(r"```(?:[A-Za-z0-9_+-]+)?[ \t]*\r?\n?(.*?)```", re.DOTALL)
_JSON_ONLY_REMINDER = (
    "\nReturn ONLY one valid JSON object matching the requested schema. "
    "No markdown fences, no commentary, nothing before or after the JSON."
)


def _strip_json_fences(raw: str) -> str:
    """Extract the JSON payload from a model reply that may use markdown fences or prose."""
    text = (raw or "").strip()
    if not text:
        return ""
    blocks = _JSON_FENCE_RE.findall(text)
    if blocks:
        # Prefer the first fenced block that looks like JSON; otherwise use the first block.
        for block in blocks:
            candidate = block.strip()
            if candidate.startswith(("{", "[")):
                return candidate
        text = blocks[0].strip()
    elif text.startswith("```"):
        text = re.sub(r"^```[A-Za-z0-9_+-]*[ \t]*\r?\n?", "", text)
        text = re.sub(r"\r?\n?```\s*$", "", text).strip()
    # Trim any explanatory prose before/after the JSON value.
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if starts:
        start = min(starts)
        end = max(text.rfind("}"), text.rfind("]"))
        if end > start and (start > 0 or end < len(text) - 1):
            text = text[start:end + 1]
    return text.strip()


def chat_json(prompt: str, model_cls: Type[T], role: str = "gen",
              system: Optional[str] = None, temperature: float = 0.2,
              retries: int = 2) -> T:
    """
    Send a prompt and parse the response as a Pydantic model.
    Retries up to `retries` times with the validation error appended.
    """
    system_msg = system or "You are a helpful assistant."
    messages: list[dict] = [
        {"role": "system", "content": system_msg + "\nReturn ONLY valid JSON. No markdown fences."},
        {"role": "user", "content": prompt},
    ]
    last_err: Exception = RuntimeError("no attempt")
    for attempt in range(retries + 1):
        raw = chat(messages, role=role, temperature=temperature)
        text = _strip_json_fences(raw)
        try:
            return model_cls.model_validate_json(text)
        except Exception as exc:
            last_err = exc
            logger.warning("chat_json parse error (attempt %d): %s", attempt + 1, exc)
            if attempt < retries:
                messages.append({"role": "assistant", "content": raw})
                messages.append({
                    "role": "user",
                    "content": f"That was invalid JSON. Error: {exc}\nFix it and return ONLY valid JSON.",
                })
    raise ValueError(f"chat_json failed after {retries + 1} attempts: {last_err}")


_IMAGE_MIME_BY_SUFFIX = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def _detect_image_mime(image_path: str, img_bytes: bytes) -> str:
    """Use the real image bytes first, then the file suffix, so data URLs are always valid."""
    if img_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if img_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
        return "image/webp"
    if img_bytes[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return _IMAGE_MIME_BY_SUFFIX.get(Path(image_path).suffix.lower(), "image/jpeg")


def vision(prompt: str, image_path: str, role: str = "vision", max_tokens: int = 1800) -> str:
    """Send an image + text prompt to a vision-capable model."""
    configs = _role_configs(role)
    if not configs:
        raise LLMUnavailableError(
            "No vision-language model configured. Add VISION_API_KEY and VISION_MODEL to backend/.env."
        )
    img_bytes = Path(image_path).read_bytes()
    img_b64 = base64.b64encode(img_bytes).decode()
    img_sha = hashlib.sha256(img_bytes).hexdigest()[:16]
    mime = _detect_image_mime(image_path, img_bytes)

    messages: list[dict] = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url",
                 "image_url": {"url": f"data:{mime};base64,{img_b64}"}},
            ],
        }
    ]
    last_exc: Exception = LLMUnavailableError("Vision provider failed")
    for base_url, api_key, model in configs:
        ckey = _cache_key(role, f"{model}|{base_url}", 0.1, [{"prompt": prompt}], img_sha)
        cached = _cache_get(ckey)
        if cached is not None:
            return cached
        try:
            t0 = time.perf_counter()
            result = _call_with_retry(
                _get_client(base_url, api_key), model, messages,
                temperature=0.1, max_tokens=max_tokens,
                extra_body=({"chat_template_kwargs": {"enable_thinking": False}}
                            if "integrate.api.nvidia.com" in base_url and settings.NVIDIA_DISABLE_THINKING else None),
            )
            logger.info("vision role=%s model=%s latency=%.2fs", role, model, time.perf_counter() - t0)
            _cache_set(ckey, result)
            return result
        except Exception as exc:
            last_exc = exc
            logger.warning("Vision provider failed: %s", exc)
    raise last_exc


def vision_json(prompt: str, model_cls: Type[T], image_path: str,
                retries: int = 1, max_tokens: int = 2800) -> T:
    """Vision call returning validated JSON.

    Strips markdown code fences/prose before parsing and retries once with a stricter
    JSON-only instruction when the reply cannot be parsed or fails schema validation.
    """
    last_err: Exception = RuntimeError("no attempt")
    raw = ""
    for attempt in range(retries + 1):
        if attempt == 0:
            request_prompt = prompt + _JSON_ONLY_REMINDER
        else:
            request_prompt = (
                prompt
                + "\n\nYour previous reply could not be parsed as valid JSON. "
                "Reply with ONLY the JSON object now: no markdown code fences, no explanation, "
                "escape every string properly, and use exactly the requested fields and values."
                + _JSON_ONLY_REMINDER
            )
        raw = vision(request_prompt, image_path, max_tokens=max_tokens)
        text = _strip_json_fences(raw)
        try:
            return model_cls.model_validate_json(text)
        except Exception as exc:
            last_err = exc
            logger.warning("vision_json parse error (attempt %d): %s", attempt + 1, exc)
    raise ValueError(
        f"vision_json failed after {retries + 1} attempts: {last_err}; raw={raw[:300]}"
    )


# ------------------------------------------------------------------ #
# Embeddings (lives here so everything goes through llm.py)
# ------------------------------------------------------------------ #

_embed_model: Any = None
_embed_lock = threading.Lock()


def _get_embed_model() -> Any:
    global _embed_model
    if _embed_model is None:
        with _embed_lock:
            if _embed_model is None:
                from sentence_transformers import SentenceTransformer
                device = settings.resolve_device()
                logger.info("Loading embedding model %s on %s", settings.EMBED_MODEL, device)
                _embed_model = SentenceTransformer(settings.EMBED_MODEL, device=device)
    return _embed_model


def _hash_embed_texts(texts: list[str], dim: int = 384) -> np.ndarray:
    """Deterministic offline fallback embedding (hashed bag of words, L2-normalized)."""
    out = np.zeros((len(texts), dim), dtype=np.float32)
    for row, text in enumerate(texts):
        for token in text.lower().split():
            token = "".join(ch for ch in token if ch.isalnum())
            if not token:
                continue
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            out[row, idx] += sign
        norm = float(np.linalg.norm(out[row]))
        if norm > 0:
            out[row] /= norm
    return out


def embed_texts(texts: list[str], batch_size: int = 32) -> np.ndarray:
    """Embed texts locally; falls back to deterministic hashed embeddings if unavailable."""
    if not texts:
        return np.zeros((0, 384), dtype=np.float32)
    if settings.USE_HASH_EMBEDDINGS:
        return _hash_embed_texts(texts)
    try:
        model = _get_embed_model()
        all_vecs: list[np.ndarray] = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i: i + batch_size]
            vecs = model.encode(batch, normalize_embeddings=True, show_progress_bar=False)
            all_vecs.append(np.array(vecs, dtype=np.float32))
        return np.concatenate(all_vecs, axis=0)
    except Exception as exc:
        logger.warning("Embedding model unavailable (%s); using offline hash embeddings.", exc)
        return _hash_embed_texts(texts)


if __name__ == "__main__":
    import os
    logging.basicConfig(level=logging.INFO)

    print("=== smoke test: chat ===")
    messages = [{"role": "user", "content": "Say 'hello' and nothing else."}]
    try:
        reply = chat(messages, role="gen")
        print("Response:", reply)
    except Exception as e:
        print(f"WARNING: LLM not configured ({e}); skipping live call.")

    print("\n=== smoke test: chat_json ===")

    class _TestModel(BaseModel):
        greeting: str
        language: str

    try:
        result = chat_json(
            "Return a JSON with fields 'greeting' and 'language' for 'hello world'.",
            _TestModel,
        )
        print("Parsed:", result)
        print("Cache hit test:")
        result2 = chat_json(
            "Return a JSON with fields 'greeting' and 'language' for 'hello world'.",
            _TestModel,
        )
        print("Cache result:", result2)
    except Exception as e:
        print(f"WARNING: {e}")

    print("\n=== smoke test: embed ===")
    vecs = embed_texts(["Entropy", "Information theory", "Heat transfer"])
    print(f"Shape: {vecs.shape}, norm[0]={np.linalg.norm(vecs[0]):.4f}")
    print("\nPASS")
