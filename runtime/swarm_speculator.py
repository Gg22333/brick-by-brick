#!/usr/bin/env python3
"""Swarm Rolling-Horizon Speculative Execution Engine (v3.5.0, Zero-Dependency Lite Core).

Elevates Speculative Decoding to Action/Brick-level swarm speculation:
- Draft-Verify heterogeneous split: fast agents draft up to `k` lookahead steps in an
  isolated staging area; deterministic verifiers commit verified prefixes.
- Adaptive lookahead horizon `k`: expands on high acceptance rate, shrinks on mismatch.
- Spatial Branch-List rescue: at fork points, verified alternative branches are promoted
  before falling back to suffix rollback.
- Isolated visibility: speculative drafts never touch live `release/` or `.b2b/events.jsonl`
  until accepted by the verifier.
- Appendix B Kill-Switch: if sliding-window waste ratio exceeds `max_spec_waste_ratio`
  (default 0.50), consecutive suffix rollbacks >= 2, or `no_adaptive=True`, horizon `k`
  collapses to `0` (deterministic serial single-brick execution).
"""

from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class SpeculativeStep:
    """Single speculative draft step prepared by a fast worker."""

    step_id: str
    brick_id: str
    draft_artifacts: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class SpeculativeBranch:
    """Ordered sequence of lookahead steps (primary or spatial alternative)."""

    branch_id: str
    steps: list[SpeculativeStep] = field(default_factory=list)
    priority: float = 1.0


class SwarmSpeculator:
    """Rolling-horizon brick speculator with isolated staging and Appendix B kill-switch."""

    SCHEMA_VERSION = "3.5"

    def __init__(
        self,
        project_root: str,
        *,
        initial_k: int = 2,
        max_k: int = 4,
        max_spec_waste_ratio: float = 0.50,
        window_size: int = 10,
        no_adaptive: bool = False,
    ) -> None:
        self.project_root = os.path.abspath(project_root)
        self.staging_root = os.path.join(self.project_root, ".b2b", "spec_staging")
        self.max_k = max(1, int(max_k))
        self.max_spec_waste_ratio = float(max_spec_waste_ratio)
        self.window_size = max(2, int(window_size))
        self.no_adaptive = bool(no_adaptive)

        self.current_k = 0 if self.no_adaptive else max(0, min(int(initial_k), self.max_k))
        self.consecutive_suffix_rollbacks = 0
        self.kill_switch_tripped = self.no_adaptive
        self.kill_switch_reason = "no_adaptive=True" if self.no_adaptive else ""
        self._history: list[bool] = []  # True=accepted, False=rejected/wasted

    @property
    def waste_ratio(self) -> float:
        if not self._history:
            return 0.0
        wasted = sum(1 for ok in self._history if not ok)
        return round(wasted / len(self._history), 4)

    @property
    def acceptance_rate(self) -> float:
        if not self._history:
            return 1.0
        accepted = sum(1 for ok in self._history if ok)
        return round(accepted / len(self._history), 4)

    def _record_outcome(self, accepted: bool) -> None:
        self._history.append(bool(accepted))
        if len(self._history) > self.window_size:
            self._history = self._history[-self.window_size :]

    def _stage_step(self, run_dir: str, branch_id: str, step: SpeculativeStep) -> list[str]:
        """Write speculative draft artifacts strictly inside isolated staging dir."""
        step_dir = os.path.join(run_dir, branch_id, step.step_id)
        os.makedirs(step_dir, exist_ok=True)
        written: list[str] = []
        for rel_path, content in step.draft_artifacts.items():
            norm = os.path.normpath(rel_path).lstrip(os.sep)
            if norm.startswith("..") or os.path.isabs(rel_path):
                raise ValueError(f"Unsafe speculative artifact path: {rel_path}")
            target = os.path.join(step_dir, norm)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
            written.append(norm)
        return written

    def _promote_step(self, run_dir: str, branch_id: str, step: SpeculativeStep, target_dir: str) -> list[str]:
        """Commit verified step artifacts from isolated staging into target_dir."""
        step_dir = os.path.join(run_dir, branch_id, step.step_id)
        promoted: list[str] = []
        for rel_path in step.draft_artifacts:
            norm = os.path.normpath(rel_path).lstrip(os.sep)
            src = os.path.join(step_dir, norm)
            dst = os.path.join(target_dir, norm)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            promoted.append(norm)
        return promoted

    def _update_horizon_and_kill_switch(self, had_suffix_rollback: bool) -> None:
        if self.no_adaptive:
            self.current_k = 0
            self.kill_switch_tripped = True
            self.kill_switch_reason = "no_adaptive=True"
            return

        if had_suffix_rollback:
            self.consecutive_suffix_rollbacks += 1
        else:
            self.consecutive_suffix_rollbacks = 0

        if self.consecutive_suffix_rollbacks >= 2:
            self.current_k = 0
            self.kill_switch_tripped = True
            self.kill_switch_reason = "consecutive_suffix_rollbacks>=2"
            return

        if len(self._history) >= 2 and self.waste_ratio > self.max_spec_waste_ratio:
            self.current_k = 0
            self.kill_switch_tripped = True
            self.kill_switch_reason = (
                f"waste_ratio={self.waste_ratio:.2f} > max_spec_waste_ratio={self.max_spec_waste_ratio:.2f}"
            )
            return

        # Adaptive lookahead depth adjustment
        acc = self.acceptance_rate
        if acc >= 0.75 and not had_suffix_rollback:
            self.current_k = min(self.max_k, max(1, self.current_k + 1))
        elif acc < 0.50 or had_suffix_rollback:
            self.current_k = max(1, self.current_k - 1)

    def execute_wave(
        self,
        primary: SpeculativeBranch,
        verifier: Callable[[SpeculativeStep, str], tuple[bool, str]],
        *,
        alternatives: list[SpeculativeBranch] | None = None,
        commit_target_dir: str | None = None,
    ) -> dict[str, Any]:
        """Run isolated Draft-Verify speculation with Spatial Branch-List rescue & suffix rollback.

        Args:
            primary: Primary speculative branch drafted by fast agent.
            verifier: Deterministic callback `(step, staged_step_dir) -> (passed, detail)`.
            alternatives: Optional spatial alternative branches for fork rescue.
            commit_target_dir: Live directory to promote verified artifacts into (defaults to
                `<project_root>/release`). Unverified drafts NEVER touch this directory.
        """
        target_dir = os.path.abspath(commit_target_dir or os.path.join(self.project_root, "release"))

        if self.no_adaptive or self.kill_switch_tripped or self.current_k == 0:
            return {
                "schema_version": self.SCHEMA_VERSION,
                "mode": "deterministic_serial_fallback",
                "effective_k": 0,
                "kill_switch_tripped": True,
                "kill_switch_reason": self.kill_switch_reason or "k==0",
                "committed_steps": [],
                "rolled_back_suffix": [],
                "rescued_by_branch": None,
                "waste_ratio": self.waste_ratio,
                "acceptance_rate": self.acceptance_rate,
            }

        run_id = f"spec_{int(time.time() * 1000)}_{os.getpid()}"
        run_dir = os.path.join(self.staging_root, run_id)
        os.makedirs(run_dir, exist_ok=True)

        committed_steps: list[str] = []
        rolled_back_suffix: list[str] = []
        rescued_by_branch: str | None = None
        had_suffix_rollback = False
        effective_k = self.current_k
        window_steps = primary.steps[:effective_k]

        try:
            # Stage all lookahead steps in isolated staging dir first
            for step in window_steps:
                self._stage_step(run_dir, primary.branch_id, step)

            # Verify sequentially; on first mismatch, try Spatial Branch-List rescue before suffix rollback
            for idx, step in enumerate(window_steps):
                step_dir = os.path.join(run_dir, primary.branch_id, step.step_id)
                passed, _detail = verifier(step, step_dir)
                if passed:
                    self._promote_step(run_dir, primary.branch_id, step, target_dir)
                    committed_steps.append(step.step_id)
                    self._record_outcome(True)
                    continue

                # Mismatch at idx: record rejected step and check spatial alternatives
                self._record_outcome(False)
                rescued = False
                for alt in sorted(alternatives or [], key=lambda b: b.priority, reverse=True):
                    if idx >= len(alt.steps):
                        continue
                    alt_step = alt.steps[idx]
                    self._stage_step(run_dir, alt.branch_id, alt_step)
                    alt_dir = os.path.join(run_dir, alt.branch_id, alt_step.step_id)
                    alt_ok, _alt_detail = verifier(alt_step, alt_dir)
                    if alt_ok:
                        self._promote_step(run_dir, alt.branch_id, alt_step, target_dir)
                        committed_steps.append(alt_step.step_id)
                        self._record_outcome(True)
                        rescued_by_branch = alt.branch_id
                        rescued = True
                        break

                if rescued:
                    continue

                # No rescue available: roll back ONLY suffix [idx..] (verified prefix stays committed)
                had_suffix_rollback = True
                for rem in window_steps[idx:]:
                    rolled_back_suffix.append(rem.step_id)
                # Count additional unverified tail drafts as wasted only for the mismatched step
                break
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

        self._update_horizon_and_kill_switch(had_suffix_rollback)
        return {
            "schema_version": self.SCHEMA_VERSION,
            "mode": "speculative_wave",
            "effective_k": effective_k,
            "next_k": self.current_k,
            "committed_steps": committed_steps,
            "rolled_back_suffix": rolled_back_suffix,
            "rescued_by_branch": rescued_by_branch,
            "had_suffix_rollback": had_suffix_rollback,
            "kill_switch_tripped": self.kill_switch_tripped,
            "kill_switch_reason": self.kill_switch_reason,
            "waste_ratio": self.waste_ratio,
            "acceptance_rate": self.acceptance_rate,
        }

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "schema_version": self.SCHEMA_VERSION,
            "current_k": self.current_k,
            "max_k": self.max_k,
            "waste_ratio": self.waste_ratio,
            "acceptance_rate": self.acceptance_rate,
            "consecutive_suffix_rollbacks": self.consecutive_suffix_rollbacks,
            "kill_switch_tripped": self.kill_switch_tripped,
            "kill_switch_reason": self.kill_switch_reason,
        }
