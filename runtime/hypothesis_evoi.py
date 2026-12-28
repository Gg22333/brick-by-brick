#!/usr/bin/env python3
"""Hypothesis Ledger & Expected Value of Information (EVOI) Gating (v5.0.0, Pure Stdlib).

Addresses open-ended/ambiguous tasks where hard deterministic unit tests do not yet exist:
- Registers unverified assumptions into `.b2b/hypotheses.jsonl` (`schema_version: "5.0"`)
  with confidence, rework impact cost, falsification probe, and rollback boundary.
- Computes EVOI = (1 - confidence) * impact_cost * probe_accuracy:
  - If EVOI > interruption_cost -> `ASK_USER_CLARIFY` (asking saves more rework than the pause costs).
  - Otherwise -> `PROCEED_WITH_DEFAULT` with an explicit auditable rollback boundary.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any


class HypothesisLedger:
    """Append-safe hypothesis ledger persisted in `.b2b/hypotheses.jsonl`."""

    SCHEMA_VERSION = "5.0"

    def __init__(self, project_root: str) -> None:
        self.project_root = os.path.abspath(project_root)
        self.path = os.path.join(self.project_root, ".b2b", "hypotheses.jsonl")

    def _read_all(self) -> list[dict[str, Any]]:
        if not os.path.isfile(self.path):
            return []
        rows: list[dict[str, Any]] = []
        with open(self.path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows

    def _write_all(self, rows: list[dict[str, Any]]) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = f"{self.path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            for rec in rows:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        os.replace(tmp, self.path)

    def register_hypothesis(
        self,
        statement: str,
        *,
        confidence: float = 0.5,
        impact_cost: float = 10.0,
        falsification_probe: str = "",
        rollback_boundary: str = "checkpoint:latest",
    ) -> dict[str, Any]:
        conf = max(0.0, min(1.0, float(confidence)))
        impact = max(0.0, float(impact_cost))
        hid = "hyp_" + hashlib.sha256(f"{statement}:{time.time()}".encode("utf-8")).hexdigest()[:10]
        rec = {
            "schema_version": self.SCHEMA_VERSION,
            "hypothesis_id": hid,
            "statement": statement,
            "confidence": round(conf, 4),
            "impact_cost": round(impact, 4),
            "falsification_probe": falsification_probe,
            "rollback_boundary": rollback_boundary,
            "status": "OPEN",
            "created_ts": time.time(),
            "evidence": [],
        }
        rows = self._read_all()
        rows.append(rec)
        self._write_all(rows)
        return rec

    def evaluate_evoi_gate(
        self,
        hypothesis_id: str,
        *,
        interruption_cost: float = 2.0,
        probe_accuracy: float = 0.9,
    ) -> dict[str, Any]:
        """Compute EVOI and decide whether to ask the user or proceed with default + rollback."""
        rows = self._read_all()
        target = next((r for r in rows if r["hypothesis_id"] == hypothesis_id), None)
        if target is None:
            raise KeyError(f"Unknown hypothesis_id: {hypothesis_id}")

        uncertainty = 1.0 - float(target["confidence"])
        evoi = round(uncertainty * float(target["impact_cost"]) * max(0.0, min(1.0, float(probe_accuracy))), 4)
        inter_cost = max(0.0, float(interruption_cost))
        should_ask = evoi > inter_cost

        return {
            "schema_version": self.SCHEMA_VERSION,
            "hypothesis_id": hypothesis_id,
            "confidence": target["confidence"],
            "impact_cost": target["impact_cost"],
            "evoi": evoi,
            "interruption_cost": inter_cost,
            "decision": "ASK_USER_CLARIFY" if should_ask else "PROCEED_WITH_DEFAULT",
            "rollback_boundary": target["rollback_boundary"],
            "falsification_probe": target["falsification_probe"],
        }

    def record_probe_result(
        self,
        hypothesis_id: str,
        *,
        falsified: bool,
        evidence: str,
    ) -> dict[str, Any]:
        """Update hypothesis status after executing a low-cost falsification probe."""
        rows = self._read_all()
        updated = None
        for rec in rows:
            if rec["hypothesis_id"] == hypothesis_id:
                rec["status"] = "FALSIFIED" if falsified else "VERIFIED"
                rec["confidence"] = 0.0 if falsified else 1.0
                rec.setdefault("evidence", []).append({"falsified": bool(falsified), "detail": evidence, "ts": time.time()})
                updated = dict(rec)
                break
        if updated is None:
            raise KeyError(f"Unknown hypothesis_id: {hypothesis_id}")
        self._write_all(rows)
        return updated

    def list_hypotheses(self, status: str | None = None) -> list[dict[str, Any]]:
        rows = self._read_all()
        if status:
            return [r for r in rows if r.get("status") == status]
        return rows
