#!/usr/bin/env python3
"""
brick-by-brick R07 Three-Arm Empirical Evaluation Harness (v5.3.2).
Zero external dependencies (Python 3.10+ stdlib only).

Supports paired comparisons across 3 arms:
- raw_agent      : Native LLM agent without Brick-by-Brick
- protocol_only  : Track A / Mode B (SKILL.md pure protocol)
- runtime_full   : Track B / Mode A (SKILL.md + Python stdlib runtime & MCP)

Enforces fixed-seed randomized arm ordering, real denominators, unknown-field
reporting, and pre-registered success thresholds to prevent post-hoc cherry-picking.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

ARMS = ("raw_agent", "protocol_only", "runtime_full")
CATEGORIES = ("software_dev", "cross_session_recovery", "requirement_change", "non_code_long_task")


def generate_paired_schedule(
    tasks: list[dict[str, Any]],
    seed: int = 20270102,
    repeats: int = 1,
) -> list[dict[str, Any]]:
    """Generate deterministic randomized paired execution schedule across all 3 arms."""
    rng = random.Random(seed)
    schedule: list[dict[str, Any]] = []
    run_idx = 0
    for rep in range(1, max(1, repeats) + 1):
        for task in tasks:
            arm_order = list(ARMS)
            rng.shuffle(arm_order)
            for arm in arm_order:
                run_idx += 1
                schedule.append({
                    "run_id": f"R{run_idx:03d}",
                    "repeat": rep,
                    "task_id": str(task["task_id"]),
                    "category": str(task.get("category", "software_dev")),
                    "arm": arm,
                })
    return schedule


def summarize_trial_results(
    records: list[dict[str, Any]],
    min_pair_count: int = 10,
) -> dict[str, Any]:
    """Aggregate 3-arm empirical trial records with real denominators and honest small-sample flags."""
    by_arm: dict[str, list[dict[str, Any]]] = {a: [] for a in ARMS}
    unknown_arm = 0
    for rec in records:
        arm = rec.get("arm")
        if arm in by_arm:
            by_arm[arm].append(rec)
        else:
            unknown_arm += 1

    summary: dict[str, Any] = {}
    for arm, rows in by_arm.items():
        n = len(rows)
        if n == 0:
            summary[arm] = {"n": 0, "status": "no_data"}
            continue
        passed = sum(1 for r in rows if r.get("independent_pass") is True)
        drifted = sum(1 for r in rows if r.get("goal_drift") is True)
        false_pos = sum(1 for r in rows if r.get("false_positive") is True)
        tokens_vals = [float(r["total_tokens"]) for r in rows if isinstance(r.get("total_tokens"), (int, float))]
        rework_vals = [float(r["rework_minutes"]) for r in rows if isinstance(r.get("rework_minutes"), (int, float))]
        summary[arm] = {
            "n": n,
            "independent_pass_rate": round(passed / n, 4),
            "goal_drift_rate": round(drifted / n, 4),
            "false_positive_rate": round(false_pos / n, 4),
            "avg_tokens": round(sum(tokens_vals) / len(tokens_vals), 1) if tokens_vals else "unknown",
            "avg_rework_minutes": round(sum(rework_vals) / len(rework_vals), 2) if rework_vals else "unknown",
            "missing_token_records": n - len(tokens_vals),
        }

    min_n = min(len(v) for v in by_arm.values())
    return {
        "schema_version": "b2b-r07-eval-1.0",
        "total_records": len(records),
        "unknown_arm_records": unknown_arm,
        "min_arm_sample_size": min_n,
        "statistical_significance_claimable": min_n >= min_pair_count,
        "note": (
            "Exploratory sample only; do not claim statistical significance."
            if min_n < min_pair_count
            else "Minimum paired sample count reached."
        ),
        "arms": summary,
    }


def export_eval_markdown(summary: dict[str, Any], out_path: str) -> Path:
    lines = [
        "# Brick-by-Brick R07 Empirical Evaluation Summary",
        "",
        f"- **Total Records**: `{summary['total_records']}` · **Min Arm N**: `{summary['min_arm_sample_size']}`",
        f"- **Significance Claimable**: `{summary['statistical_significance_claimable']}` ({summary['note']})",
        "",
        "| Arm | N | Independent Pass Rate | Goal Drift Rate | False Positive Rate | Avg Tokens | Avg Rework (min) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for arm in ARMS:
        st = summary["arms"].get(arm, {})
        if st.get("n", 0) == 0:
            lines.append(f"| `{arm}` | 0 | unknown | unknown | unknown | unknown | unknown |")
        else:
            lines.append(
                f"| `{arm}` | {st['n']} | {st['independent_pass_rate']} | {st['goal_drift_rate']} | "
                f"{st['false_positive_rate']} | {st['avg_tokens']} | {st['avg_rework_minutes']} |"
            )
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return p
