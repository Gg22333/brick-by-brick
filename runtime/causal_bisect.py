"""Counterfactual Causal Bisect for Ledger Root-Cause Isolation (v5.1.2).

Honest Monotonicity Semantics & No-Early-Return Full Verification:
  - Binary search is exact in O(log N) evaluations ONLY when prefix health is
    monotonic (healthy -> permanently unhealthy).
  - Default mode (`full_linear_verify=False`) performs O(log N) binary search
    plus a lightweight 1-probe sentinel check before `first_bad_idx`:
      * If the sentinel detects an earlier failure, it escalates to a full
        linear scan (`monotonic=False`, `monotonicity_status="non_monotonic_detected"`).
      * Otherwise it reports `monotonic=None` and `monotonicity_status="sampled_no_anomaly"`
        (or `"assumed_monotonic"` when final state is healthy) — NEVER falsely
        claiming `monotonic=True` without checking every prefix.
  - Full verification mode (`full_linear_verify=True`) NEVER early-returns on a
    healthy final state: it scans every prefix `0..n-1` so even transient /
    recovered failures (e.g. fails at idx 5, recovers by idx 19) are guaranteed
    to be found (`found=True`, `suspect_index=5`, `monotonic=False`).
"""

from __future__ import annotations

from typing import Any, Callable

from antibodies import AntibodyLibrary


def bisect_causal_root(
    events: list[dict[str, Any]],
    evaluator: Callable[[list[dict[str, Any]]], bool],
    *,
    verify_monotonicity: bool = True,
    full_linear_verify: bool = False,
) -> dict[str, Any]:
    """Find the earliest event causing a failing state, with honest monotonicity reporting."""
    n = len(events)
    if n == 0:
        return {
            "found": False,
            "suspect_index": None,
            "suspect_seq": None,
            "suspect_event": None,
            "evaluations": 0,
            "total_events": 0,
            "monotonic": True,
            "monotonicity_status": "verified_linear",
            "fallback_used": None,
            "failure_transitions": [],
            "reason": "empty_ledger",
        }

    eval_cache: dict[int, bool] = {}

    def _probe(idx: int) -> bool:
        if idx not in eval_cache:
            eval_cache[idx] = bool(evaluator(events[: idx + 1]))
        return eval_cache[idx]

    # Full linear scan mode: NEVER early-return on healthy final state!
    # Catches both oscillating failures and transient failures that later recovered.
    if full_linear_verify:
        prev_ok = True
        first_bad: int | None = None
        failure_transitions: list[int] = []
        saw_recovery = False
        for i in range(n):
            ok = _probe(i)
            if not ok and prev_ok:
                failure_transitions.append(i)
                if first_bad is None:
                    first_bad = i
            elif ok and not prev_ok:
                saw_recovery = True
            prev_ok = ok

        is_mono = (not saw_recovery) and (len(failure_transitions) <= 1)
        if first_bad is None:
            return {
                "found": False,
                "suspect_index": None,
                "suspect_seq": None,
                "suspect_event": None,
                "evaluations": len(eval_cache),
                "total_events": n,
                "monotonic": True,
                "monotonicity_status": "verified_linear",
                "fallback_used": "linear_scan",
                "failure_transitions": [],
                "reason": "all_prefixes_healthy",
            }
        suspect = events[first_bad]
        return {
            "found": True,
            "suspect_index": first_bad,
            "suspect_seq": suspect.get("seq", first_bad + 1),
            "suspect_event": suspect,
            "evaluations": len(eval_cache),
            "total_events": n,
            "monotonic": is_mono,
            "monotonicity_status": "verified_linear" if is_mono else "non_monotonic_detected",
            "fallback_used": "linear_scan",
            "failure_transitions": failure_transitions,
            "reason": "linear_earliest_failure" if not is_mono else "verified_monotonic_earliest_failure",
        }

    # Fast O(log N) mode: check final state first
    if _probe(n - 1):
        return {
            "found": False,
            "suspect_index": None,
            "suspect_seq": None,
            "suspect_event": None,
            "evaluations": len(eval_cache),
            "total_events": n,
            "monotonic": None,
            "monotonicity_status": "assumed_monotonic",
            "fallback_used": None,
            "failure_transitions": [],
            "reason": "final_state_healthy_unverified_prefixes",
        }

    lo, hi = 0, n - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if _probe(mid):
            lo = mid + 1
        else:
            hi = mid

    first_bad = lo
    if not verify_monotonicity:
        suspect = events[first_bad]
        return {
            "found": True,
            "suspect_index": first_bad,
            "suspect_seq": suspect.get("seq", first_bad + 1),
            "suspect_event": suspect,
            "evaluations": len(eval_cache),
            "total_events": n,
            "monotonic": None,
            "monotonicity_status": "assumed_monotonic",
            "fallback_used": None,
            "failure_transitions": [first_bad],
            "reason": "binary_search_assumed_monotonic",
        }

    # Lightweight 1-probe sentinel check before `first_bad` (preserves O(log N) budget)
    sentinel_anomaly = False
    if first_bad >= 2:
        sentinel_idx = first_bad // 4
        if not _probe(sentinel_idx):
            sentinel_anomaly = True

    if sentinel_anomaly:
        prev_ok = True
        earliest: int | None = None
        transitions: list[int] = []
        for i in range(n):
            ok = _probe(i)
            if not ok and prev_ok:
                transitions.append(i)
                if earliest is None:
                    earliest = i
            prev_ok = ok
        target = earliest if earliest is not None else first_bad
        suspect = events[target]
        return {
            "found": True,
            "suspect_index": target,
            "suspect_seq": suspect.get("seq", target + 1),
            "suspect_event": suspect,
            "evaluations": len(eval_cache),
            "total_events": n,
            "monotonic": False,
            "monotonicity_status": "non_monotonic_detected",
            "fallback_used": "linear_scan",
            "failure_transitions": transitions,
            "reason": "non_monotonic_fallback_linear_scan",
        }

    suspect = events[first_bad]
    return {
        "found": True,
        "suspect_index": first_bad,
        "suspect_seq": suspect.get("seq", first_bad + 1),
        "suspect_event": suspect,
        "evaluations": len(eval_cache),
        "total_events": n,
        "monotonic": None,
        "monotonicity_status": "sampled_no_anomaly",
        "fallback_used": None,
        "failure_transitions": [first_bad],
        "reason": "binary_search_sampled_sentinel",
    }


def counterfactual_replay(
    events: list[dict[str, Any]],
    suspect_index: int,
    evaluator: Callable[[list[dict[str, Any]]], bool],
) -> dict[str, Any]:
    """Counterfactual verification: remove `suspect_index` and test if full trace recovers."""
    if not (0 <= suspect_index < len(events)):
        return {
            "causal_confirmed": False,
            "verdict": "INVALID_SUSPECT_INDEX",
            "suspect_index": suspect_index,
        }
    original_healthy = bool(evaluator(events))
    counterfactual_events = events[:suspect_index] + events[suspect_index + 1 :]
    counterfactual_healthy = bool(evaluator(counterfactual_events))
    confirmed = (not original_healthy) and counterfactual_healthy
    return {
        "causal_confirmed": confirmed,
        "verdict": "CAUSAL_ROOT_CONFIRMED" if confirmed else "CORRELATION_ONLY",
        "suspect_index": suspect_index,
        "suspect_seq": events[suspect_index].get("seq", suspect_index + 1),
        "original_healthy": original_healthy,
        "counterfactual_healthy": counterfactual_healthy,
    }


def promote_causal_antibody(
    project_root: str,
    *,
    causal_result: dict[str, Any],
    pattern: str,
    kind: str = "regex",
    reason: str = "Counterfactually confirmed causal root",
    severity: str = "BLOCK",
) -> dict[str, Any]:
    """Only allow counterfactually confirmed causal roots to promote into `.b2b/antibodies.json`."""
    if not causal_result or not causal_result.get("causal_confirmed"):
        return {
            "promoted": False,
            "reason": "REJECTED_UNCONFIRMED_CAUSALITY",
        }
    lib = AntibodyLibrary(project_root)
    ab = lib.compile_antibody(
        pattern=pattern,
        kind=kind,
        reason=reason,
    )
    return {
        "promoted": True,
        "antibody": ab,
    }
