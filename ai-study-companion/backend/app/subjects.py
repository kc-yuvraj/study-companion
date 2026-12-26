"""Shared helpers for subject-scoped knowledge base data."""
from __future__ import annotations

import re
from typing import Optional

DEFAULT_SUBJECT_ID = "general"


def normalize_subject_id(value: Optional[str]) -> Optional[str]:
    """Return a stable slug for a subject id; preserve None for optional filters."""
    if value is None:
        return None
    slug = re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")
    return slug or DEFAULT_SUBJECT_ID
