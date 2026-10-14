"""
tests/test_bkt.py
Unit tests for Bayesian Knowledge Tracing (BKT) and forgetting decay.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

from app.config import settings
from app.learner.bkt import bkt_update, effective_mastery, stability_days


def test_correct_increases_p():
    p_init = 0.30
    p_after = bkt_update(p_init, correct=True, qtype="mcq")
    assert p_after > p_init, f"Expected increase: {p_after} <= {p_init}"


def test_wrong_decreases_p():
    p_init = 0.70
    p_after = bkt_update(p_init, correct=False, qtype="mcq")
    assert p_after < p_init, f"Expected decrease: {p_after} >= {p_init}"


def test_qtype_guess_effects():
    # Numerical has lower guess probability than MCQ, so correct answer gives stronger signal
    p_init = 0.30
    p_mcq = bkt_update(p_init, correct=True, qtype="mcq")
    p_num = bkt_update(p_init, correct=True, qtype="numerical")
    assert p_num > p_mcq, f"Numerical correct should yield higher mastery than MCQ: {p_num} <= {p_mcq}"


def test_forgetting_decay():
    p_high = 0.85
    last_seen = datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat()
    now_10d = datetime(2026, 1, 11, tzinfo=timezone.utc)
    decayed = effective_mastery(p_high, last_seen, n_correct=2, now=now_10d)
    assert decayed < p_high, f"Expected forgetting decay: {decayed} >= {p_high}"
    assert decayed >= settings.BKT_P_INIT, "Should not decay below baseline prior"


def test_stability_growth():
    s0 = stability_days(0)
    s1 = stability_days(1)
    s3 = stability_days(3)
    assert s0 < s1 < s3, "Stability should increase with consecutive successful recalls"


def test_clamps():
    assert bkt_update(0.001, correct=False, qtype="mcq") >= 0.02
    assert bkt_update(0.999, correct=True, qtype="numerical") <= 0.98


if __name__ == "__main__":
    test_correct_increases_p()
    test_wrong_decreases_p()
    test_qtype_guess_effects()
    test_forgetting_decay()
    test_stability_growth()
    test_clamps()
    print("test_bkt.py: ALL 6 TESTS PASSED")
