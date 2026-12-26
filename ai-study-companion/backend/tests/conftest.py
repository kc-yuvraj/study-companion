"""Test environment: isolated data dir, deterministic hash embeddings, no model/API calls."""
from __future__ import annotations

import os
import shutil
import tempfile

import pytest

_TEST_DATA = tempfile.mkdtemp(prefix="study_companion_test_")
os.environ["DATA_DIR"] = _TEST_DATA
os.environ["USE_HASH_EMBEDDINGS"] = "true"
os.environ["USE_RERANKER"] = "false"
os.environ["REFUSE_SCORE_THRESHOLD"] = "0.0"
# Explicit empty values override any real backend/.env keys during tests.
for _key in ("GEN_API_KEY", "VERIFY_API_KEY", "VISION_API_KEY", "FALLBACK_API_KEY", "SARVAM_API_KEY"):
    os.environ[_key] = ""
os.environ["VISION_FALLBACK_MODEL"] = ""
os.environ["GEN_MODEL"] = ""
os.environ["VERIFY_MODEL"] = ""
os.environ["VISION_MODEL"] = ""
os.environ["FALLBACK_MODEL"] = ""
os.environ["FAST_MODEL"] = ""


@pytest.fixture(scope="session", autouse=True)
def seeded_demo_environment():
    from app.demo_seed import ensure_demo_ready

    ensure_demo_ready()
    yield
    # Qdrant's local client may hold a handle; cleanup is best-effort.
    shutil.rmtree(_TEST_DATA, ignore_errors=True)
