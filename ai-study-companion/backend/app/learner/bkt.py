"""
app/learner/bkt.py
Bayesian Knowledge Tracing (BKT) engine and forgetting decay curve.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Optional

from app.config import settings


def bkt_update(
    p: float,
    correct: bool,
    qtype: str,
    learn: Optional[float] = None,
    slip: Optional[float] = None,
) -> float:
    """One BKT Bayesian update step.
    
    Formula:
      P(L_{t-1} | Obs) posterior calculation:
      If correct:
        P(L|C) = P(L)(1 - S) / [ P(L)(1 - S) + (1 - P(L)) * G ]
      If incorrect:
        P(L|Incorrect) = P(L) * S / [ P(L) * S + (1 - P(L)) * (1 - G) ]
      Transition to next opportunity:
        P(L_t) = P(L|Obs) + (1 - P(L|Obs)) * T
    """
    learn = learn if learn is not None else settings.BKT_P_LEARN
    slip = slip if slip is not None else settings.BKT_P_SLIP
    guess = settings.bkt_guess.get(qtype, settings.BKT_GUESS_MCQ)

    # Numerator & denominator for Bayes rule
    if correct:
        num = p * (1.0 - slip)
        denom = num + (1.0 - p) * guess
    else:
        num = p * slip
        denom = num + (1.0 - p) * (1.0 - guess)

    posterior = (num / denom) if denom > 0 else p
    p_new = posterior + (1.0 - posterior) * learn

    # Smoothly cap the movement from a single interaction so one good answer
    # cannot jump mastery from ~29% to ~90%. tanh preserves ordering between
    # stronger/weaker evidence while keeping |delta| strictly below the cap.
    max_delta = max(0.0, float(settings.BKT_MAX_DELTA))
    raw_delta = p_new - p
    if max_delta > 0 and raw_delta != 0:
        p_new = p + max_delta * math.tanh(raw_delta / max_delta)

    # Clamp to [0.02, 0.98] to prevent probability freeze
    return max(0.02, min(0.98, p_new))


def stability_days(n_correct: int) -> float:
    """Memory stability in days, scaling exponentially with successful recalls."""
    return settings.STABILITY_BASE_DAYS * (settings.STABILITY_GROWTH ** max(0, n_correct))


def effective_mastery(
    p: float,
    last_seen_iso: Optional[str],
    n_correct: int,
    now: Optional[datetime] = None,
) -> float:
    """Apply exponential forgetting curve decay to raw BKT p_known."""
    if not last_seen_iso or p <= settings.BKT_P_INIT:
        return p

    try:
        last_seen = datetime.fromisoformat(last_seen_iso)
    except Exception:
        return p

    current_time = now or datetime.now(timezone.utc)
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)

    delta_days = max(0.0, (current_time - last_seen).total_seconds() / 86400.0)
    stab = stability_days(n_correct)

    # Decays exponentially back toward BKT_P_INIT baseline
    decayed = settings.BKT_P_INIT + (p - settings.BKT_P_INIT) * math.exp(-delta_days / stab)
    return max(0.0, min(1.0, decayed))


# ------------------------------------------------------------------ #
# Unit Tests
# ------------------------------------------------------------------ #

def test_correct_increases_p():
    p_init = 0.30
    p_after = bkt_update(p_init, correct=True, qtype="mcq")
    assert p_after > p_init, f"Expected increase: {p_after} <= {p_init}"


def test_wrong_decreases_p():
    p_init = 0.70
    p_after = bkt_update(p_init, correct=False, qtype="mcq")
    assert p_after < p_init, f"Expected decrease: {p_after} >= {p_init}"


def test_decay_toward_init():
    p_high = 0.90
    last_seen = datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat()
    now_30d = datetime(2026, 1, 31, tzinfo=timezone.utc)
    decayed = effective_mastery(p_high, last_seen, n_correct=1, now=now_30d)
    assert decayed < p_high, f"Expected decay: {decayed} >= {p_high}"
    assert decayed >= settings.BKT_P_INIT, f"Should not decay below baseline: {decayed}"


def test_clamps_hold():
    # Extreme low
    p_low = bkt_update(0.01, correct=False, qtype="mcq")
    assert 0.02 <= p_low <= 0.98
    # Extreme high
    p_high = bkt_update(0.99, correct=True, qtype="numerical")
    assert 0.02 <= p_high <= 0.98


if __name__ == "__main__":
    test_correct_increases_p()
    test_wrong_decreases_p()
    test_decay_toward_init()
    test_clamps_hold()
    print("bkt.py unit tests: ALL PASSED")
