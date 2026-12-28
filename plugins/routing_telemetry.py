#!/usr/bin/env python3
"""Telemetry-Driven Routing Advisor with Minimum Dwell-Time Hysteresis (v3.4.0).

Implements `RoutingAdvisor` ABC:
  - Reads historical `.b2b/events.jsonl` failure/retry rates to adapt model tier selection.
  - Enforces control-theoretic Hysteresis (minimum dwell steps) to prevent high-frequency
    tier oscillation near decision thresholds, while allowing immediate upward escalation
    on high-risk bricks or repeated retries.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from routing_advisor import RoutingAdvisor, StaticRoutingAdvisor  # noqa: E402

_TIER_ORDER = {"fast": 0, "standard": 1, "reasoning": 2}


class TelemetryRoutingAdvisor(RoutingAdvisor):
    """Adaptive RoutingAdvisor backed by .b2b/events.jsonl telemetry + Hysteresis anti-chatter."""

    def __init__(
        self,
        project_root: str,
        *,
        min_dwell_steps: int = 2,
        failure_escalate_rate: float = 0.35,
    ) -> None:
        self.project_root = os.path.abspath(project_root)
        self.min_dwell_steps = max(1, int(min_dwell_steps))
        self.failure_escalate_rate = float(failure_escalate_rate)
        self._static = StaticRoutingAdvisor()
        self._last_tier: str | None = None
        self._dwell_count: int = 0

    def _read_failure_rate(self) -> float:
        events_path = os.path.join(self.project_root, ".b2b", "events.jsonl")
        if not os.path.isfile(events_path):
            return 0.0
        total = 0
        failed = 0
        with open(events_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                st = str(ev.get("state_to", ""))
                if st in ("COMMITTED", "COMPLETED", "FAILED", "RECOVERY"):
                    total += 1
                    if st in ("FAILED", "RECOVERY"):
                        failed += 1
        return round(failed / float(total), 4) if total > 0 else 0.0

    def recommend_tier(
        self,
        brick: dict[str, Any],
        *,
        retry_count: int = 0,
        is_merge_wave: bool = False,
        budget_ratio: float = 0.0,
    ) -> dict[str, Any]:
        base = self._static.recommend_tier(
            brick,
            retry_count=retry_count,
            is_merge_wave=is_merge_wave,
            budget_ratio=budget_ratio,
        )
        fail_rate = self._read_failure_rate()
        candidate_tier = base["tier"]
        reasons = list(base.get("reasons") or [])

        if fail_rate >= self.failure_escalate_rate and _TIER_ORDER[candidate_tier] < _TIER_ORDER["reasoning"]:
            candidate_tier = "reasoning" if candidate_tier == "standard" else "standard"
            reasons.append(f"telemetry_escalate(fail_rate={fail_rate})")

        hysteresis_held = False
        if self._last_tier is not None and candidate_tier != self._last_tier:
            # Allow immediate upward escalation, but apply min_dwell_steps Hysteresis on downward de-escalation
            if _TIER_ORDER[candidate_tier] < _TIER_ORDER[self._last_tier] and self._dwell_count < self.min_dwell_steps:
                candidate_tier = self._last_tier
                hysteresis_held = True
                self._dwell_count += 1
                reasons.append(f"hysteresis_hold(dwell={self._dwell_count}/{self.min_dwell_steps})")
            else:
                self._last_tier = candidate_tier
                self._dwell_count = 1
        else:
            self._last_tier = candidate_tier
            self._dwell_count += 1

        out = dict(base)
        out["tier"] = candidate_tier
        out["reasons"] = reasons
        out["telemetry_failure_rate"] = fail_rate
        out["hysteresis_held"] = hysteresis_held
        out["dwell_count"] = self._dwell_count
        return out
