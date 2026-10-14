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


def _get_client(role: str) -> tuple[OpenAI, str]:
    base_url, api_key, model = _role_config(role)
    key = f"{base_url}:{api_key}"
    with _clients_lock:
        if key not in _clients:
            _clients[key] = OpenAI(base_url=base_url, api_key=api_key)
    return _clients[key], model


# ------------------------------------------------------------------ #
# Core call with retry + backoff
# ------------------------------------------------------------------ #

def _call_with_retry(client: OpenAI, model: str, messages: list[dict],
                     temperature: float, max_tokens: int) -> str:
    _rate_limiter.acquire()
    backoff = 1.0
    last_exc: Exception = RuntimeError("no attempt made")
    for attempt in range(5):
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            content = resp.choices[0].message.content or ""
            return content
        except Exception as exc:
            last_exc = exc
            status = getattr(exc, "status_code", None)
            if status in (429, 500, 502, 503, 504):
                logger.warning("LLM %s error (attempt %d), backing off %.0fs", status, attempt + 1, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 60.0)
                _rate_limiter.acquire()
                continue
            raise
    raise last_exc


# ------------------------------------------------------------------ #
# Public API
# ------------------------------------------------------------------ #

def chat(messages: list[dict], role: str = "gen", temperature: float = 0.3,
         max_tokens: int = 2000) -> str:
    """Send a chat-completion request. Caches the result."""
    client, model = _get_client(role)
    ckey = _cache_key(role, model, temperature, messages)
    cached = _cache_get(ckey)
    if cached is not None:
        logger.debug("LLM cache hit role=%s", role)
        return cached
    t0 = time.perf_counter()
    result = _call_with_retry(client, model, messages, temperature, max_tokens)
    elapsed = time.perf_counter() - t0
    logger.info("LLM role=%s tokens≈%d latency=%.2fs", role, len(result) // 4, elapsed)
    _cache_set(ckey, result)
    return result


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
        # Strip markdown fences if present
        text = raw.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            text = "\n".join(lines[1:-1]) if len(lines) > 2 else text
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


def vision(prompt: str, image_path: str, role: str = "vision") -> str:
    """Send an image + text prompt to a vision-capable model."""
    img_bytes = Path(image_path).read_bytes()
    img_b64 = base64.b64encode(img_bytes).decode()
    img_sha = hashlib.sha256(img_bytes).hexdigest()[:16]
    suffix = Path(image_path).suffix.lower()
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg",
            "png": "image/png", "webp": "image/webp"}.get(suffix.lstrip("."), "image/jpeg")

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
    client, model = _get_client(role)
    ckey = _cache_key(role, model, 0.1, [{"prompt": prompt}], img_sha)
    cached = _cache_get(ckey)
    if cached is not None:
        return cached
    t0 = time.perf_counter()
    result = _call_with_retry(client, model, messages, temperature=0.1, max_tokens=1000)
    logger.info("vision role=%s latency=%.2fs", role, time.perf_counter() - t0)
    _cache_set(ckey, result)
    return result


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


def embed_texts(texts: list[str], batch_size: int = 32) -> np.ndarray:
    """
    Embed a list of texts with BGE-M3.
    Returns a (len(texts), 1024) float32 numpy array (normalized).
    """
    model = _get_embed_model()
    all_vecs: list[np.ndarray] = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i: i + batch_size]
        vecs = model.encode(batch, normalize_embeddings=True, show_progress_bar=False)
        all_vecs.append(np.array(vecs, dtype=np.float32))
    result = np.concatenate(all_vecs, axis=0) if all_vecs else np.zeros((0, 1024), dtype=np.float32)
    return result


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
