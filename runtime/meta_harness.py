#!/usr/bin/env python3
"""Deterministic Rule-Based Heuristic Parameter Tuning (Meta-Harness, Pure Python 3 Stdlib).

Note: Uses transparent, threshold-based rules over historical failure/cost metrics
(not black-box RL/policy learning), gated by explicit human approval.

Meta-Harness Offline Policy Distillation (v5.0.0, Pure Python 3 Stdlib).

Reads historical `.b2b/events.jsonl` traces across one or more projects, evaluates
Score-vs-Expenditure efficiency & failure/rollback ratios per task archetype, and generates
an auditable tuning draft (`.b2b/profile_tuned.json`, `status="DRAFT_PENDING_APPROVAL"`).
Requires explicit human approval (`approve_tuned_profile`) before becoming `"APPROVED_ACTIVE"`.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any


def _read_events(project_root: str) -> list[dict[str, Any]]:
    p = os.path.join(os.path.abspath(project_root), ".b2b", "events.jsonl")
    if not os.path.isfile(p):
        return []
    out: list[dict[str, Any]] = []
    with open(p, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def distill_tuned_profile(
    target_project_root: str,
    *,
    source_project_roots: list[str] | None = None,
    task_archetype: str = "general",
) -> dict[str, Any]:
    """Analyze historical traces offline and write an auditable `profile_tuned.json` draft."""
    roots = [os.path.abspath(r) for r in (source_project_roots or [target_project_root])]
    all_events: list[dict[str, Any]] = []
    for r in roots:
        all_events.extend(_read_events(r))

    total = len(all_events)
    committed = sum(
        1 for e in all_events if e.get("state_to") == "COMMITTED" or e.get("event_type") == "BRICK_COMMITTED"
    )
    failed = sum(1 for e in all_events if e.get("state_to") == "FAILED")
    denom = max(1, committed + failed)
    fail_rate = round(failed / denom, 4)

    # Synthesize conservative vs. aggressive hyperparameters based on measured trace stability
    if fail_rate >= 0.30:
        rec_k = 1
        rec_rho = 0.22
        rec_temp = 0.15
        rec_max_chars = 6000
        rationale = f"High historical failure rate ({fail_rate:.2f}); tighten lookahead k=1 and lower temperature."
    elif fail_rate <= 0.10 and committed >= 3:
        rec_k = 3
        rec_rho = 0.12
        rec_temp = 0.25
        rec_max_chars = 4000
        rationale = f"Stable historical success rate ({1.0 - fail_rate:.2f}); widen lookahead k=3 for speed."
    else:
        rec_k = 2
        rec_rho = 0.15
        rec_temp = 0.20
        rec_max_chars = 4500
        rationale = f"Balanced trace stability (fail_rate={fail_rate:.2f}); retain nominal k=2."

    draft = {
        "schema_version": "5.0",
        "status": "DRAFT_PENDING_APPROVAL",
        "task_archetype": task_archetype,
        "generated_ts": time.time(),
        "sources_analyzed": len(roots),
        "events_analyzed": total,
        "measured_fail_rate": fail_rate,
        "recommended_params": {
            "speculative_k": rec_k,
            "pheromone_rho": rec_rho,
            "base_temperature": rec_temp,
            "context_max_chars": rec_max_chars,
        },
        "rationale": rationale,
        "approved_by": None,
        "approved_ts": None,
    }

    out_path = os.path.join(os.path.abspath(target_project_root), ".b2b", "profile_tuned.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = f"{out_path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(draft, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, out_path)
    return draft


def approve_tuned_profile(project_root: str, *, approver: str) -> dict[str, Any]:
    """Human approval gate: promote `profile_tuned.json` from DRAFT_PENDING_APPROVAL -> APPROVED_ACTIVE."""
    if not approver or not approver.strip():
        raise ValueError("approver identity is required")
    path = os.path.join(os.path.abspath(project_root), ".b2b", "profile_tuned.json")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"No profile_tuned.json draft found at {path}")
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    data["status"] = "APPROVED_ACTIVE"
    data["approved_by"] = approver.strip()
    data["approved_ts"] = time.time()
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)
    return data
