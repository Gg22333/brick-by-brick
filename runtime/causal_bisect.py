#!/usr/bin/env python3
"""Trace Causal Bisect & Counterfactual Replay (v5.0.0, Pure Python 3 Stdlib).

Delta-Debugging / `git bisect` over `.b2b/events.jsonl`:
- Locates the earliest causal event (`O(log N)` evaluations) where a health predicate flips
  from `True` (healthy) to `False` (broken).
- Runs counterfactual replay (omitting the suspect event) to verify whether removing that
  single decision restores health (`causal_confirmed=True`).
- Only promotes causally confirmed root causes into `.b2b/antibodies.json`, preventing
  correlation-only symptom overfitting.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Callable

_RUNTIME_DIR = os.path.dirname(os.path.abspath(__file__))
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from antibodies import AntibodyLibrary  # noqa: E402


def bisect_causal_root(
    events: list[dict[str, Any]],
    health_predicate: Callable[[list[dict[str, Any]]], bool],
) -> dict[str, Any]:
    """Binary-search the earliest event index in `events` where `health_predicate` turns False."""
    n = len(events)
    if n == 0:
        return {"schema_version": "5.0", "found": False, "reason": "empty_trace", "evaluations": 0}

    evals = 0
    if health_predicate(events):
        return {"schema_version": "5.0", "found": False, "reason": "final_state_healthy", "evaluations": 1}
    evals += 1

    lo = 0
    hi = n - 1
    first_bad_idx = n - 1

    while lo <= hi:
        mid = (lo + hi) // 2
        evals += 1
        if health_predicate(events[: mid + 1]):
            lo = mid + 1
        else:
            first_bad_idx = mid
            hi = mid - 1

    suspect = events[first_bad_idx]
    return {
        "schema_version": "5.0",
        "found": True,
        "suspect_index": first_bad_idx,
        "suspect_seq": suspect.get("seq", first_bad_idx + 1),
        "suspect_brick_id": suspect.get("brick_id"),
        "suspect_event_type": suspect.get("event_type"),
        "evaluations": evals,
    }


def counterfactual_replay(
    events: list[dict[str, Any]],
    suspect_index: int,
    health_predicate: Callable[[list[dict[str, Any]]], bool],
) -> dict[str, Any]:
    """Remove `events[suspect_index]` and test whether health recovers (causal confirmation)."""
    if suspect_index < 0 or suspect_index >= len(events):
        raise IndexError(f"Invalid suspect_index: {suspect_index}")
    counterfactual_trace = [ev for idx, ev in enumerate(events) if idx != suspect_index]
    recovered = bool(health_predicate(counterfactual_trace))
    return {
        "schema_version": "5.0",
        "suspect_index": suspect_index,
        "suspect_seq": events[suspect_index].get("seq", suspect_index + 1),
        "causal_confirmed": recovered,
        "verdict": "CAUSAL_ROOT_CONFIRMED" if recovered else "CORRELATION_ONLY_UNCONFIRMED",
    }


def promote_causal_antibody(
    project_root: str,
    *,
    causal_result: dict[str, Any],
    pattern: str,
    kind: str = "regex",
    reason: str = "",
) -> dict[str, Any]:
    """Promote root cause into `.b2b/antibodies.json` ONLY when `causal_confirmed` is True."""
    if not causal_result.get("causal_confirmed"):
        return {
            "promoted": False,
            "reason": "REJECTED_UNCONFIRMED_CAUSALITY",
        }
    ab = AntibodyLibrary(project_root)
    rule = ab.compile_antibody(
        pattern=pattern,
        kind=kind,
        category="causal_root_cause",
        reason=reason or f"Causally confirmed at seq={causal_result.get('suspect_seq')}",
    )
    return {"promoted": True, "rule": rule}
