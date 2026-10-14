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
    # LLM roles
    # ------------------------------------------------------------------ #
    GEN_BASE_URL: str = "https://api.openai.com/v1"
    GEN_API_KEY: str = "sk-placeholder"
    GEN_MODEL: str = "gpt-4o"

    VERIFY_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    VERIFY_API_KEY: str = "placeholder"
    VERIFY_MODEL: str = "gemini-2.0-flash"

    VISION_BASE_URL: str = "https://api.openai.com/v1"
    VISION_API_KEY: str = "sk-placeholder"
    VISION_MODEL: str = "gpt-4o"

    FAST_MODEL: str = ""  # defaults to GEN_MODEL when empty

    # ------------------------------------------------------------------ #
    # Embedding / reranker
    # ------------------------------------------------------------------ #
    EMBED_MODEL: str = "BAAI/bge-m3"
    RERANK_MODEL: str = "BAAI/bge-reranker-v2-m3"
    DEVICE: str = "auto"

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

    # ------------------------------------------------------------------ #
    # Retrieval
    # ------------------------------------------------------------------ #
    TOP_K_DENSE: int = 30
    TOP_K_BM25: int = 30
    RRF_K: int = 60
    RERANK_CANDIDATES: int = 20
    RERANK_TOP_N: int = 5
    REFUSE_SCORE_THRESHOLD: float = 0.35  # tune on dev split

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

    @property
    def fast_model(self) -> str:
        return self.FAST_MODEL if self.FAST_MODEL else self.GEN_MODEL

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
