"""
app/config.py
All configuration lives here. Reads from .env via pydantic-settings.
No magic numbers anywhere else in the codebase.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # ------------------------------------------------------------------ #
    # API providers (all OpenAI-compatible). Empty keys = offline demo mode.
    # Primary: NVIDIA NIM. Optional fallback: OpenCode Go / another provider.
    # ------------------------------------------------------------------ #
    GEN_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    GEN_API_KEY: str = ""
    GEN_MODEL: str = ""

    VERIFY_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    VERIFY_API_KEY: str = ""
    VERIFY_MODEL: str = ""

    VISION_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    VISION_API_KEY: str = ""
    VISION_MODEL: str = ""

    FAST_MODEL: str = ""  # defaults to GEN_MODEL when empty

    FALLBACK_BASE_URL: str = ""
    FALLBACK_API_KEY: str = ""
    FALLBACK_MODEL: str = ""
    # OpenCode Go expects a stable x-opencode-session header on chat requests.
    OPENCODE_SESSION_ID: str = "study-companion-session"
    # Optional vision model on the fallback provider, used only if the primary vision call fails.
    VISION_FALLBACK_MODEL: str = ""

    # Optional voice input provider. Browser Web Speech is the free fallback.
    SARVAM_API_KEY: str = ""
    SARVAM_STT_MODEL: str = "saaras:v4"

    # ------------------------------------------------------------------ #
    # Embedding / reranker (small local models by default; CPU is reliable)
    # ------------------------------------------------------------------ #
    EMBED_MODEL: str = "BAAI/bge-small-en-v1.5"
    RERANK_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    DEVICE: str = "cpu"
    # Test/very-low-resource options; defaults use the real local models.
    USE_HASH_EMBEDDINGS: bool = False
    USE_RERANKER: bool = True
    # NVIDIA NIM reasoning models spend a long time "thinking" by default;
    # disabling thinking keeps tutoring responses fast and structured outputs reliable.
    NVIDIA_DISABLE_THINKING: bool = True

    # ------------------------------------------------------------------ #
    # Uploads / CORS
    # ------------------------------------------------------------------ #
    MAX_UPLOAD_MB: int = 25
    MAX_UPLOAD_FILES: int = 10
    CORS_ORIGINS: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ]

    # ------------------------------------------------------------------ #
    # Chunking
    # ------------------------------------------------------------------ #
    CHUNK_MAX_WORDS: int = 300
    CHUNK_OVERLAP_WORDS: int = 40

    # ------------------------------------------------------------------ #
    # Video / frames
    # ------------------------------------------------------------------ #
    VIDEO_WINDOW_MIN_S: int = 40
    VIDEO_WINDOW_MAX_S: int = 75
    FRAME_STEP_S: int = 2
    FRAME_DIFF_THRESH: int = 12
    MAX_FRAMES_PER_VIDEO: int = 60
    VISION_MAX_WORKERS: int = 3

    # ------------------------------------------------------------------ #
    # Retrieval
    # ------------------------------------------------------------------ #
    TOP_K_DENSE: int = 30
    TOP_K_BM25: int = 30
    RRF_K: int = 60
    RERANK_CANDIDATES: int = 20
    RERANK_TOP_N: int = 5
    REFUSE_SCORE_THRESHOLD: float = 0.35  # reranker logit that is accepted regardless of lexical overlap
    # Long reading passages can have a modest reranker logit even when the answer is clearly
    # present. Accept a hit with a small positive-ish reranker probability when enough of the
    # question's content terms appear in the top chunk; unrelated questions stay refused.
    REFUSE_PROB_THRESHOLD: float = 0.02
    REFUSE_MIN_LEXICAL_COVERAGE: float = 0.5
    REFUSE_MIN_LEXICAL_MATCHES: int = 2

    # ------------------------------------------------------------------ #
    # Concept / question dedup
    # ------------------------------------------------------------------ #
    CONCEPT_MERGE_SIM: float = 0.85
    QUESTION_DEDUP_SIM: float = 0.85

    # ------------------------------------------------------------------ #
    # BKT learner model
    # ------------------------------------------------------------------ #
    BKT_P_INIT: float = 0.30
    BKT_P_LEARN: float = 0.15
    BKT_P_SLIP: float = 0.10
    BKT_GUESS_MCQ: float = 0.25
    BKT_GUESS_SHORT: float = 0.05
    BKT_GUESS_NUMERICAL: float = 0.02
    BKT_MAX_DELTA: float = 0.15          # max mastery movement from one interaction (smoothly capped)

    # ------------------------------------------------------------------ #
    # Forgetting curve
    # ------------------------------------------------------------------ #
    STABILITY_BASE_DAYS: float = 2.0
    STABILITY_GROWTH: float = 1.5

    # ------------------------------------------------------------------ #
    # Verification
    # ------------------------------------------------------------------ #
    VERIFY_CITATIONS: bool = True

    # ------------------------------------------------------------------ #
    # Rate limiting
    # ------------------------------------------------------------------ #
    LLM_MAX_RPM: int = 60

    # ------------------------------------------------------------------ #
    # Paths (computed from DATA_DIR)
    # ------------------------------------------------------------------ #
    DATA_DIR: str = "data"

    @property
    def data_path(self) -> Path:
        return Path(self.DATA_DIR)

    @property
    def UPLOAD_DIR(self) -> Path:
        p = self.data_path / "uploads"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def MEDIA_DIR(self) -> Path:
        p = self.data_path / "media"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def PAGES_DIR(self) -> Path:
        p = self.MEDIA_DIR / "pages"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def FRAMES_DIR(self) -> Path:
        p = self.MEDIA_DIR / "frames"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def CHUNKS_PATH(self) -> Path:
        return self.data_path / "chunks.jsonl"

    @property
    def CONCEPTS_PATH(self) -> Path:
        return self.data_path / "concepts.json"

    @property
    def GRAPH_PATH(self) -> Path:
        return self.data_path / "graph.json"

    @property
    def QDRANT_DIR(self) -> Path:
        p = self.data_path / "qdrant"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def BM25_PATH(self) -> Path:
        p = self.data_path / "index"
        p.mkdir(parents=True, exist_ok=True)
        return p / "bm25.pkl"

    @property
    def BANK_PATH(self) -> Path:
        return self.data_path / "bank.jsonl"

    @property
    def DB_PATH(self) -> Path:
        return self.data_path / "app.db"

    @property
    def CACHE_PATH(self) -> Path:
        return self.data_path / "cache.db"

    @property
    def ASR_CACHE_DIR(self) -> Path:
        p = self.data_path / "cache_asr"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @staticmethod
    def _key_present(value: str | None) -> bool:
        key = (value or "").strip()
        return bool(key) and not key.lower().startswith(("sk-placeholder", "placeholder", "your-"))

    @property
    def gen_ready(self) -> bool:
        return self._key_present(self.GEN_API_KEY) and bool(self.GEN_MODEL.strip())

    @property
    def verify_ready(self) -> bool:
        return self._key_present(self.VERIFY_API_KEY) and bool(self.VERIFY_MODEL.strip())

    @property
    def vision_ready(self) -> bool:
        return self._key_present(self.VISION_API_KEY) and bool(self.VISION_MODEL.strip())

    @property
    def fallback_ready(self) -> bool:
        return self._key_present(self.FALLBACK_API_KEY) and bool(self.FALLBACK_MODEL.strip()) and bool(self.FALLBACK_BASE_URL.strip())

    @property
    def llm_ready(self) -> bool:
        return self.gen_ready or self.fallback_ready

    @property
    def sarvam_ready(self) -> bool:
        return self._key_present(self.SARVAM_API_KEY)

    @property
    def backend_dir(self) -> Path:
        return Path(__file__).resolve().parents[1]

    @property
    def seed_dir(self) -> Path:
        return self.backend_dir / "seed" / "demo"

    @property
    def frontend_dist(self) -> Path:
        return self.backend_dir.parent / "frontend" / "dist"

    @property
    def fast_model(self) -> str:
        if not self.FAST_MODEL.strip():
            return self.GEN_MODEL
        return self.FAST_MODEL

    @property
    def bkt_guess(self) -> dict[str, float]:
        return {
            "mcq": self.BKT_GUESS_MCQ,
            "short": self.BKT_GUESS_SHORT,
            "numerical": self.BKT_GUESS_NUMERICAL,
        }

    def resolve_device(self) -> str:
        if self.DEVICE == "auto":
            try:
                import torch
                return "cuda" if torch.cuda.is_available() else "cpu"
            except ImportError:
                return "cpu"
        return self.DEVICE

    def _ensure_dirs(self) -> None:
        """Create all required directories on import."""
        for attr in ("UPLOAD_DIR", "MEDIA_DIR", "PAGES_DIR", "FRAMES_DIR",
                     "QDRANT_DIR", "ASR_CACHE_DIR"):
            getattr(self, attr)  # triggers mkdir


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    s = Settings()
    s._ensure_dirs()
    return s


settings: Settings = get_settings()


if __name__ == "__main__":
    print("Settings loaded:")
    print(f"  GEN_MODEL      : {settings.GEN_MODEL}")
    print(f"  VERIFY_MODEL   : {settings.VERIFY_MODEL}")
    print(f"  EMBED_MODEL    : {settings.EMBED_MODEL}")
    print(f"  DATA_DIR       : {settings.data_path.resolve()}")
    print(f"  CHUNKS_PATH    : {settings.CHUNKS_PATH}")
    print(f"  DB_PATH        : {settings.DB_PATH}")
    print(f"  REFUSE_THRESHOLD: {settings.REFUSE_SCORE_THRESHOLD}")
    print("PASS")
