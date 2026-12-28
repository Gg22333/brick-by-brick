#!/usr/bin/env python3
"""Pluggable Model Tier Routing Advisor (fast / standard / reasoning) for Brick Economics (v2.9.0).

Lite default: StaticRoutingAdvisor (zero-dep deterministic rules based on brick
task_type, access mode, priority, retry/circuit-breaker count, and budget pressure).
Heavy opt-in: Custom RoutingAdvisor implementations can incorporate live telemetry.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

FAST_TASK_TYPES = {"slice", "chunk", "format", "lint", "extract", "status", "copy", "cleanup"}
REASONING_TASK_TYPES = {"architecture", "design", "security", "replan", "merge", "debug", "audit"}


class RoutingAdvisor(ABC):
    """Abstract interface for brick-level model tier recommendation."""

    @abstractmethod
    def recommend_tier(
        self,
        brick: dict[str, Any],
        retry_count: int = 0,
        is_merge_wave: bool = False,
        budget_ratio: float = 0.0,
    ) -> dict[str, Any]:
        """Return {'tier': 'fast'|'standard'|'reasoning', 'reasons': [...], 'budget_downgraded': bool}."""


class StaticRoutingAdvisor(RoutingAdvisor):
    """Zero-dependency deterministic routing advisor."""

    def recommend_tier(
        self,
        brick: dict[str, Any],
        retry_count: int = 0,
        is_merge_wave: bool = False,
        budget_ratio: float = 0.0,
    ) -> dict[str, Any]:
        task_type = str(brick.get("task_type") or "").strip().lower()
        access = str(brick.get("access") or "rw").strip().lower()
        priority = int(brick.get("priority", 1) or 1)
        retries = int(retry_count or 0)
        reasons: list[str] = []

        if is_merge_wave:
            tier = "reasoning"
            reasons.append("merge_wave_integration")
        elif retries >= 1:
            tier = "reasoning"
            reasons.append(f"retry_escalation:{retries}")
        elif task_type in REASONING_TASK_TYPES or priority >= 3:
            tier = "reasoning"
            reasons.append(f"high_complexity:{task_type or 'priority_' + str(priority)}")
        elif access == "ro" or task_type in FAST_TASK_TYPES:
            tier = "fast"
            reasons.append(f"mechanical_or_readonly:{task_type or access}")
        else:
            tier = "standard"
            reasons.append("default_implementation")

        budget_downgraded = False
        if float(budget_ratio) >= 0.85 and retries == 0 and task_type != "security" and not is_merge_wave:
            if tier == "reasoning":
                tier = "standard"
                budget_downgraded = True
                reasons.append("budget_pressure_downgrade")
            elif tier == "standard":
                tier = "fast"
                budget_downgraded = True
                reasons.append("budget_pressure_downgrade")

        return {
            "brick_id": brick.get("id", ""),
            "tier": tier,
            "reasons": reasons,
            "budget_downgraded": budget_downgraded,
        }


_DEFAULT_ADVISOR: RoutingAdvisor = StaticRoutingAdvisor()


def recommend_brick_model_tier(
    brick: dict[str, Any],
    retry_count: int = 0,
    is_merge_wave: bool = False,
    budget_ratio: float = 0.0,
    advisor: RoutingAdvisor | None = None,
) -> dict[str, Any]:
    active = advisor if isinstance(advisor, RoutingAdvisor) else _DEFAULT_ADVISOR
    try:
        return active.recommend_tier(brick, retry_count=retry_count, is_merge_wave=is_merge_wave, budget_ratio=budget_ratio)
    except Exception:
        return _DEFAULT_ADVISOR.recommend_tier(
            brick, retry_count=retry_count, is_merge_wave=is_merge_wave, budget_ratio=budget_ratio
        )
