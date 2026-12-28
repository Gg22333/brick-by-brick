#!/usr/bin/env python3
"""Orthogonal Consolidation Facades (v5.0.0 Anti-Bloat Invariants, Pure Python 3 Stdlib).

Enforces Chapter 8 Invariant #1 — converging overlapping mechanisms into 3 orthogonal primitives:
1. `HomeostasisController`: Single error/progress input -> single hysteresis-damped output
   (`temperature`, `lookahead_k`, `regime`, `circuit_break`), unified `--no-adaptive` kill-switch.
2. `ContextPipeline`: Single token-budget contract executing
   `Ingest MinHash Dedup -> Sink Anchor -> Priority Score -> Elastic Prefix Budget Pack`.
3. `DeterministicGate`: Single zero-trust mechanical gate combining OWASP LLM01 fencing,
   `RedactionEngine`, and `AntibodyLibrary` O(1) regex/AST screening into one structured receipt.
"""

from __future__ import annotations

import os
import sys
from typing import Any

_RUNTIME_DIR = os.path.dirname(os.path.abspath(__file__))
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from antibodies import AntibodyLibrary  # noqa: E402
from context_gateway import build_elastic_prefix_package  # noqa: E402
from goal_horizon import detect_no_progress  # noqa: E402
from pheromone_thermostat import PheromoneThermostat  # noqa: E402
from redaction import redact_text  # noqa: E402
from sleep_consolidate import deduplicate_texts  # noqa: E402
from swarm_speculator import SwarmSpeculator  # noqa: E402


class HomeostasisController:
    """Unified Homeostasis State Machine (NoProgress + Pheromone/PID + Swarm Speculation)."""

    SCHEMA_VERSION = "5.0"

    def __init__(self, project_root: str, *, no_adaptive: bool = False, initial_k: int = 2) -> None:
        self.project_root = os.path.abspath(project_root)
        self.no_adaptive = bool(no_adaptive)
        self._event_history: list[dict[str, Any]] = []
        self.thermostat = PheromoneThermostat(self.project_root, no_adaptive=self.no_adaptive)
        self.speculator = SwarmSpeculator(self.project_root, initial_k=initial_k, no_adaptive=self.no_adaptive)

    def step(
        self,
        *,
        verification_error: float,
        goal_score: float,
        is_high_risk: bool = False,
        in_merge_wave: bool = False,
    ) -> dict[str, Any]:
        self._event_history.append({'event_type': 'HOMEOSTASIS_STEP', 'state_to': 'FAILED' if verification_error >= 0.8 else 'RUNNING', 'payload': {'goal_score': float(goal_score)}})
        np_res = detect_no_progress(self._event_history, window=3)
        stalled = bool(np_res.get('no_progress', False) or np_res.get('stalled', False)) if isinstance(np_res, dict) else bool(np_res)
        ctrl = self.thermostat.step_control(
            verification_error=verification_error,
            lyapunov_v=goal_score,
            is_high_risk=is_high_risk,
            in_merge_wave=in_merge_wave,
        )
        effective_k = 0 if (self.no_adaptive or is_high_risk or in_merge_wave) else self.speculator.current_k
        return {
            "schema_version": self.SCHEMA_VERSION,
            "no_adaptive": self.no_adaptive,
            "temperature": ctrl["temperature"],
            "regime": ctrl["regime"],
            "lookahead_k": effective_k,
            "stalled": bool(stalled),
            "annealed": bool(ctrl["annealed"]),
            "circuit_break": bool(stalled and verification_error >= 0.8),
        }


class ContextPipeline:
    """Unified Context Distillation Pipeline (MinHash Dedup -> Sink Anchor -> Elastic Prefix Pack)."""

    SCHEMA_VERSION = "5.0"

    def __init__(self, *, max_chars: int = 4000, dedup_threshold: float = 0.75) -> None:
        self.max_chars = int(max_chars)
        self.dedup_threshold = float(dedup_threshold)

    def run(
        self,
        *,
        sink_origin_text: str,
        raw_chunks: list[str],
        heavy_hitters: list[dict[str, str]] | None = None,
        raw_context: bool = False,
    ) -> dict[str, Any]:
        dedup = deduplicate_texts(raw_chunks, threshold=self.dedup_threshold)
        active_items = [{"id": f"C{i + 1}", "text": txt} for i, txt in enumerate(dedup["kept"])]
        packed = build_elastic_prefix_package(
            sink_origin_text=sink_origin_text,
            active_window_items=active_items,
            heavy_hitters=heavy_hitters or [],
            max_chars=self.max_chars,
            raw_context=raw_context,
        )
        return {
            "schema_version": self.SCHEMA_VERSION,
            "ingest_input_count": dedup["input_count"],
            "ingest_dropped_duplicates": dedup["dropped_count"],
            "sink_preserved": packed["sink_preserved"],
            "total_chars": packed["total_chars"],
            "mode": packed["mode"],
            "nested_prefix_text": packed["nested_prefix_text"],
        }


class DeterministicGate:
    """Unified Zero-Trust Mechanical Gate (Redaction + Antibody Regex/AST Screening)."""

    SCHEMA_VERSION = "5.0"

    def __init__(self, project_root: str) -> None:
        self.project_root = os.path.abspath(project_root)
        self.antibodies = AntibodyLibrary(self.project_root)

    def inspect(self, *, text: str = "", python_code: str = "") -> dict[str, Any]:
        txt_res = self.antibodies.screen_text(text) if text else {"blocked": False, "matches": []}
        ast_res = self.antibodies.screen_python_ast(python_code) if python_code else {"blocked": False, "matches": []}
        redacted_text, red_count = redact_text(text) if text else ("", 0)
        blocked = bool(txt_res["blocked"] or ast_res["blocked"])
        return {
            "schema_version": self.SCHEMA_VERSION,
            "verdict": "BLOCKED" if blocked else "PASS",
            "blocked": blocked,
            "text_antibody_hits": txt_res["matches"],
            "ast_antibody_hits": ast_res["matches"],
            "redactions_applied": red_count,
            "sanitized_text": redacted_text,
        }
