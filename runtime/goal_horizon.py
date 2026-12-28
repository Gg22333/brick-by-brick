#!/usr/bin/env python3
"""Goal-Weighted Autonomous Horizon Planning, Loop Engineering & Referee Gates (v3.1.0).

Pure Python 3 stdlib module implementing:
  - GOAL_WEIGHTS parsing (from B2B_ORIGIN.md or plan.json) and normalization
  - Weighted goal coverage auditing (HORIZON_INSUFFICIENT detection against premature victory)
  - Deficit-ranked horizon extension proposals with EXTEND_HORIZON_GATE anti-scope-creep brake
  - No-Progress Detector (NO_PROGRESS_HALT on consecutive zero-progress cycles)
  - Blue-Red-Mechanical Referee (Evaluator Split), Zero-Trust Fast Loop & Slow Loop promotion gate
  - Full v3.0.0 backward compatibility (no-op when goal_weights is not configured)
"""

from __future__ import annotations

import math
import os
import re
from typing import Any

SCHEMA_VERSION = "3.1"
_DONE_STATES = {"COMMITTED", "COMPLETED", "SKIPPED_CACHED"}
_FAILED_STATES = {"BLOCKED", "PARKED", "FAILED", "CIRCUIT_OPEN_BLOCKED"}

_GOAL_WEIGHT_LINE_RE = re.compile(
    r"^\s*[-*]\s+`?([A-Za-z0-9_.\-]+)`?\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)\s*$"
)


def parse_origin_goal_weights(origin_path: str) -> dict[str, float]:
    """Parse optional `## GOAL_WEIGHTS` bullet list from B2B_ORIGIN.md."""
    if not origin_path or not os.path.isfile(origin_path):
        return {}
    weights: dict[str, float] = {}
    in_section = False
    with open(origin_path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.rstrip("\r\n")
            stripped = line.strip()
            if stripped.startswith("## "):
                heading = stripped[3:].strip().upper()
                in_section = heading.startswith("GOAL_WEIGHTS")
                continue
            if not in_section:
                continue
            m = _GOAL_WEIGHT_LINE_RE.match(line)
            if m:
                dim = m.group(1).strip()
                val = float(m.group(2))
                weights[dim] = val
    return normalize_goal_weights(weights) if weights else {}


def normalize_goal_weights(raw_weights: dict[str, Any] | None) -> dict[str, float]:
    """Validate and normalize positive goal dimension weights so they sum to 1.0."""
    if not raw_weights:
        return {}
    cleaned: dict[str, float] = {}
    for k, v in raw_weights.items():
        dim = str(k or "").strip()
        if not dim:
            raise ValueError("Goal dimension name must be non-empty")
        fv = float(v)
        if not math.isfinite(fv) or fv < 0.0:
            raise ValueError(f"Goal weight for '{dim}' must be a finite non-negative number, got {v!r}")
        if fv > 0.0:
            cleaned[dim] = fv
    total = sum(cleaned.values())
    if total <= 0.0:
        raise ValueError("Sum of goal_weights must be positive")
    normalized = {k: round(v / total, 6) for k, v in cleaned.items()}
    # Adjust rounding drift on the largest dimension so sum == 1.0
    drift = round(1.0 - sum(normalized.values()), 6)
    if drift != 0.0 and normalized:
        max_dim = max(normalized, key=lambda d: normalized[d])
        normalized[max_dim] = round(normalized[max_dim] + drift, 6)
    return normalized


def _brick_dim_contributions(brick: dict[str, Any]) -> dict[str, float]:
    """Extract per-dimension gain contributions declared on a brick."""
    raw_dims = brick.get("goal_dims")
    if not raw_dims:
        return {}
    if isinstance(raw_dims, dict):
        out: dict[str, float] = {}
        for k, v in raw_dims.items():
            dim = str(k or "").strip()
            if dim:
                out[dim] = max(0.0, float(v))
        return out
    if isinstance(raw_dims, (list, tuple)):
        gain = max(0.0, float(brick.get("expected_gain", 1.0)))
        return {str(d).strip(): gain for d in raw_dims if str(d or "").strip()}
    return {}


def evaluate_goal_coverage(
    plan: dict[str, Any],
    effective_states: dict[str, str] | None = None,
    *,
    threshold: float = 0.80,
    core_dim_min_weight: float = 0.20,
    origin_weights: dict[str, float] | None = None,
    count_planned: bool = False,
) -> dict[str, Any]:
    """Audit goal coverage across weighted dimensions to prevent premature victory."""
    raw_weights = plan.get("goal_weights") or origin_weights or {}
    norm_weights = normalize_goal_weights(raw_weights) if raw_weights else {}

    if not norm_weights:
        return {
            "schema_version": SCHEMA_VERSION,
            "configured": False,
            "status": "NOT_CONFIGURED",
            "sufficient": True,
            "threshold": float(threshold),
            "core_dim_min_weight": float(core_dim_min_weight),
            "goal_weights": {},
            "dimension_coverage": {},
            "weighted_coverage": 1.0,
            "zero_coverage_core_dims": [],
            "gaps": [],
            "counted_bricks": [],
        }

    eff = effective_states or {}
    bricks = plan.get("bricks") or []
    dim_cov: dict[str, float] = {d: 0.0 for d in norm_weights}
    counted_bricks: list[str] = []

    for b in bricks:
        bid = str(b.get("id", "")).strip()
        if not bid:
            continue
        st = eff.get(bid, "READY")
        if count_planned:
            if st in _FAILED_STATES:
                continue
        else:
            if st not in _DONE_STATES:
                continue
        contribs = _brick_dim_contributions(b)
        if not contribs:
            continue
        counted_bricks.append(bid)
        for d, gain in contribs.items():
            if d in dim_cov:
                dim_cov[d] = min(1.0, round(dim_cov[d] + gain, 6))

    weighted_cov = round(sum(norm_weights[d] * dim_cov[d] for d in norm_weights), 4)
    zero_core = sorted(
        d for d, w in norm_weights.items() if w >= float(core_dim_min_weight) and dim_cov[d] <= 0.0
    )
    gaps: list[dict[str, Any]] = []
    for d, w in norm_weights.items():
        cov = round(dim_cov[d], 4)
        deficit = round(max(0.0, 1.0 - cov), 4)
        if deficit > 0.0:
            gaps.append(
                {
                    "dim": d,
                    "weight": round(w, 4),
                    "coverage": cov,
                    "deficit": deficit,
                    "gap_weight": round(w * deficit, 4),
                    "is_core": w >= float(core_dim_min_weight),
                }
            )
    gaps.sort(key=lambda g: (-g["gap_weight"], -g["weight"], g["dim"]))

    sufficient = (weighted_cov >= float(threshold)) and (len(zero_core) == 0)
    return {
        "schema_version": SCHEMA_VERSION,
        "configured": True,
        "status": "SUFFICIENT" if sufficient else "HORIZON_INSUFFICIENT",
        "sufficient": sufficient,
        "threshold": float(threshold),
        "core_dim_min_weight": float(core_dim_min_weight),
        "goal_weights": {d: round(w, 4) for d, w in norm_weights.items()},
        "dimension_coverage": {d: round(c, 4) for d, c in dim_cov.items()},
        "weighted_coverage": weighted_cov,
        "zero_coverage_core_dims": zero_core,
        "gaps": gaps,
        "counted_bricks": counted_bricks,
    }


def propose_horizon_extension(
    plan: dict[str, Any],
    coverage_report: dict[str, Any],
    *,
    max_candidates: int = 3,
    max_extensions: int = 2,
) -> dict[str, Any]:
    """Generate deficit-ranked candidate bricks with EXTEND_HORIZON_GATE anti-scope-creep brake."""
    extensions_used = int(plan.get("horizon_extensions_used", 0) or 0)
    if coverage_report.get("status") != "HORIZON_INSUFFICIENT":
        return {
            "schema_version": SCHEMA_VERSION,
            "action": "NONE",
            "gate_status": "NOT_NEEDED",
            "requires_human_approval": False,
            "extensions_used": extensions_used,
            "max_extensions": int(max_extensions),
            "proposed_bricks": [],
        }

    if extensions_used >= int(max_extensions):
        return {
            "schema_version": SCHEMA_VERSION,
            "action": "HALT_MAX_EXTENSIONS",
            "gate_status": "EXTEND_HORIZON_GATE_EXHAUSTED",
            "requires_human_approval": True,
            "extensions_used": extensions_used,
            "max_extensions": int(max_extensions),
            "reason": (
                f"Anti-scope-creep brake triggered: horizon_extensions_used ({extensions_used}) "
                f">= max_extensions ({max_extensions})."
            ),
            "proposed_bricks": [],
        }

    existing_bricks = plan.get("bricks") or []
    existing_ids = {str(b.get("id", "")) for b in existing_bricks}
    dep_targets = {d for b in existing_bricks for d in (b.get("deps") or [])}
    tail_ids = [
        str(b["id"])
        for b in existing_bricks
        if str(b.get("id", "")) and str(b["id"]) not in dep_targets
    ]
    base_deps = tail_ids[:2] if tail_ids else []

    wave_num = extensions_used + 1
    gaps = coverage_report.get("gaps") or []
    proposed: list[dict[str, Any]] = []
    for idx, gap in enumerate(gaps[: max(1, int(max_candidates))], start=1):
        cand_id = f"EXT{wave_num}_{idx:02d}"
        suffix = 1
        while cand_id in existing_ids:
            cand_id = f"EXT{wave_num}_{idx:02d}_{suffix}"
            suffix += 1
        existing_ids.add(cand_id)
        dim = gap["dim"]
        deficit = float(gap["deficit"])
        proposed.append(
            {
                "id": cand_id,
                "title": f"Close goal deficit on '{dim}' (gap_weight={gap['gap_weight']})",
                "deps": list(base_deps),
                "owned_paths": [f"src/{dim}/**"],
                "access": "rw",
                "priority": 2 if gap.get("is_core") else 1,
                "goal_dims": {dim: round(deficit, 4)},
                "expected_gain": round(deficit, 4),
                "extension_wave": wave_num,
            }
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "action": "PROPOSE_EXTENSION",
        "gate_status": "EXTEND_HORIZON_GATE_REQUIRED",
        "requires_human_approval": True,
        "extensions_used": extensions_used,
        "max_extensions": int(max_extensions),
        "next_extension_wave": wave_num,
        "proposed_bricks": proposed,
    }


def detect_no_progress(
    events: list[dict[str, Any]],
    *,
    window: int = 3,
) -> dict[str, Any]:
    """Detect consecutive zero-progress cycles to trigger NO_PROGRESS_HALT."""
    win = max(1, int(window))
    streak = 0
    last_cov: float | None = None

    for ev in events:
        et = str(ev.get("event_type", ""))
        st_to = str(ev.get("state_to", ""))
        payload = ev.get("payload") or {}

        if st_to in _DONE_STATES or et == "WAVE_MERGED":
            streak = 0
            continue

        if et == "GOAL_COVERAGE_AUDITED":
            cov = payload.get("weighted_coverage")
            if cov is not None:
                cov_f = float(cov)
                if last_cov is not None and cov_f > last_cov + 1e-6:
                    streak = 0
                elif last_cov is not None and cov_f <= last_cov + 1e-6:
                    streak += 1
                last_cov = cov_f
            continue

        if st_to in ("FAILED", "RECOVERY", "BLOCKED") or et in (
            "WAVE_MERGE_FAILED",
            "VERIFY_FAILED",
            "NO_PROGRESS_TICK",
        ):
            streak += 1

    stalled = streak >= win
    return {
        "schema_version": SCHEMA_VERSION,
        "stalled": stalled,
        "status": "NO_PROGRESS_HALT" if stalled else "PROGRESSING",
        "stalled_streak": streak,
        "window": win,
        "reason": (
            f"Zero effective progress across {streak} consecutive cycles (threshold={win})."
            if stalled
            else ""
        ),
    }


def evaluate_fast_slow_and_referee(
    brick_id: str,
    *,
    generator_id: str = "",
    evaluator_id: str = "",
    mechanical_receipt: dict[str, Any] | None = None,
    red_findings: list[dict[str, Any]] | None = None,
    slow_loop_target: str | None = None,
    slow_loop_approved: bool = False,
) -> dict[str, Any]:
    """Enforce Evaluator Split, Zero-Trust Fast Loop, Blue-Red-Mechanical Referee, and Slow Loop."""
    reasons: list[str] = []

    # 1. Evaluator / Generator role split (prevent self-grading collusion)
    gen = str(generator_id or "").strip()
    ev = str(evaluator_id or "").strip()
    if gen and ev and gen == ev:
        reasons.append(f"SELF_GRADING_REJECTED: evaluator_id '{ev}' cannot equal generator_id")

    # 2. Zero-Trust "Self / Non-Self" Fast Loop: require mechanical verification receipt
    if not isinstance(mechanical_receipt, dict) or not (
        mechanical_receipt.get("verdict") == "VERIFIED"
        and mechanical_receipt.get("commit_allowed") is True
    ):
        reasons.append("UNVERIFIED_NON_SELF_REJECTED: mechanical verify_gate receipt is missing or not VERIFIED")

    # 3. Blue-Red-Mechanical Referee: red findings only score & block if mechanically reproduced
    scored_red: list[dict[str, Any]] = []
    reproduced_blockers = 0
    for item in red_findings or []:
        reproduced = bool(item.get("reproduced_by_gate", False))
        severity = str(item.get("severity", "high")).lower()
        score = 1.0 if reproduced else 0.0
        scored_red.append(
            {
                "id": str(item.get("id", "")),
                "reproduced_by_gate": reproduced,
                "severity": severity,
                "referee_score": score,
            }
        )
        if reproduced and severity in ("critical", "high", "blocking"):
            reproduced_blockers += 1
    if reproduced_blockers > 0:
        reasons.append(f"RED_FINDING_REPRODUCED: {reproduced_blockers} blocking finding(s) verified by mechanical gate")

    # 4. Slow Loop gate for cross-session memory/rule promotion
    slow_target = str(slow_loop_target or "").strip()
    if slow_target and not slow_loop_approved:
        reasons.append(f"SLOW_LOOP_REVIEW_REQUIRED: promotion to '{slow_target}' requires independent slow-loop approval")

    approved = len(reasons) == 0
    return {
        "schema_version": SCHEMA_VERSION,
        "brick_id": brick_id,
        "approved": approved,
        "verdict": "REFEREE_APPROVED" if approved else "REFEREE_REJECTED",
        "reasons": reasons,
        "red_team_score": round(sum(x["referee_score"] for x in scored_red), 2),
        "red_team_findings": scored_red,
        "slow_loop_target": slow_target or None,
    }
