#!/usr/bin/env python3
"""
brick-by-brick Independent Review Protocol (R03 — v5.3.0).
Zero external dependencies (Python 3.10+ stdlib only).

Design invariants:
- Reviewers receive Origin digest, Acceptance Contract digest, artifact digest, and
  objective evidence — never executor self-evaluation by default.
- Read-only review records stored in .b2b/independent_reviews.jsonl.
- Explicitly distinguishes verified external reviews vs self-declared reviews.
- Explicit user risk acceptance is permitted by policy, but NEVER forges APPROVED.
"""

from __future__ import annotations

import gate_state
import hashlib
import json
import time
from pathlib import Path
from typing import Any

VALID_SOURCES = frozenset({"external_human", "cross_model_independent", "clean_context_self_declared"})
VALID_VERDICTS = frozenset({"APPROVED", "REJECTED", "NEEDS_CHANGES"})


def _reviews_path(project_root: str) -> Path:
    return Path(project_root).resolve() / ".b2b" / "independent_reviews.jsonl"


def build_review_packet(
    project_root: str,
    brick_id: str,
    artifact_sha256: str,
    objective_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a minimal read-only review packet excluding executor self-evaluation prose."""
    root = Path(project_root).resolve()
    origin_path = root / ".b2b" / "B2B_ORIGIN.md"
    if not origin_path.is_file():
        origin_path = root / "B2B_ORIGIN.md"
    contract_path = root / ".b2b" / "acceptance_contract.json"
    origin_sha = (
        hashlib.sha256(origin_path.read_bytes()).hexdigest()[:16]
        if origin_path.is_file()
        else "missing"
    )
    contract_sha = (
        json.loads(contract_path.read_text(encoding="utf-8")).get("contract_sha256", "missing")[:16]
        if contract_path.is_file()
        else "missing"
    )
    return {
        "schema_version": "b2b-review-packet-1.0",
        "brick_id": brick_id,
        "origin_sha256": origin_sha,
        "acceptance_contract_sha256": contract_sha,
        "artifact_sha256": artifact_sha256,
        "objective_evidence": objective_evidence or {},
        "executor_self_eval_included": False,
        "reviewer_permissions": "read_only",
    }


def _context(project_root):
    base = Path(project_root).resolve() / ".b2b"
    return {name: gate_state.digest(base / name) for name in (
        "B2B_ORIGIN.md", "acceptance_contract.json", "active_charter_index.json")}


@gate_state.serialized
def record_independent_review(
    project_root: str,
    brick_id: str,
    artifact_sha256: str,
    reviewer_source: str,
    verdict: str,
    independence_verified: bool = False,
    open_issues: list[str] | None = None,
) -> dict[str, Any]:
    """Append an independent review decision bound to artifact_sha256."""
    if reviewer_source not in VALID_SOURCES:
        raise ValueError(f"Invalid reviewer_source: {reviewer_source}")
    v = verdict.upper()
    if v not in VALID_VERDICTS:
        raise ValueError(f"Invalid verdict: {verdict}")

    path = _reviews_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    independence_claim = (
        "verified_external"
        if (independence_verified and reviewer_source != "clean_context_self_declared")
        else "self_declared"
    )
    rec = {
        "context": _context(project_root),
        "record_type": "REVIEW",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "brick_id": brick_id,
        "artifact_sha256": artifact_sha256,
        "reviewer_source": reviewer_source,
        "independence_claim": independence_claim,
        "verdict": v,
        "open_issues": list(open_issues or []),
    }
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {"ok": True, "record": rec}


@gate_state.serialized
def record_risk_acceptance(
    project_root: str,
    brick_id: str,
    artifact_sha256: str,
    authorized_by: str,
    reason: str,
) -> dict[str, Any]:
    """Record explicit user risk acceptance without forging an APPROVED review verdict."""
    if not authorized_by.strip() or not reason.strip():
        raise ValueError("authorized_by and reason are required")
    path = _reviews_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "context": _context(project_root),
        "record_type": "RISK_ACCEPTANCE",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "brick_id": brick_id,
        "artifact_sha256": artifact_sha256,
        "authorized_by": authorized_by.strip()[:64],
        "reason": reason.strip()[:240],
    }
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {"ok": True, "record": rec}


def evaluate_review_gate(
    project_root: str,
    brick_id: str,
    current_artifact_sha256: str,
    strict: bool = False,
    allow_risk_acceptance: bool = True,
) -> dict[str, Any]:
    """Evaluate independent review state: MISSING, STALE, REJECTED, CONFLICT, APPROVED, or RISK_ACCEPTED."""
    path = _reviews_path(project_root)
    records: list[dict[str, Any]] = []
    if path.is_file():
        try:
            with path.open(encoding="utf-8") as stream:
                for line in stream:
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    if not isinstance(obj, dict) or not obj.get("brick_id"):
                        raise ValueError
                    if obj["brick_id"] != brick_id:
                        continue
                    kind = obj.get("record_type")
                    if not obj.get("artifact_sha256") or kind not in ("REVIEW", "RISK_ACCEPTANCE"):
                        raise ValueError
                    if kind == "REVIEW" and (obj.get("verdict") not in VALID_VERDICTS
                                              or obj.get("reviewer_source") not in VALID_SOURCES):
                        raise ValueError
                    if kind == "RISK_ACCEPTANCE" and not (obj.get("authorized_by") and obj.get("reason")):
                        raise ValueError
                    records.append(obj)
        except (ValueError, TypeError, OSError):
            return {"ok": False, "status": "INVALID_REVIEW_LOG", "approved": False,
                    "strict": strict, "risk_accepted": False}

    context = _context(project_root)
    reviews = [r for r in records if r["record_type"] == "REVIEW"]
    current = [r for r in records if r["artifact_sha256"] == current_artifact_sha256
               and (r.get("context") == context or ("context" not in r and not strict))]
    current_reviews = [r for r in current if r["record_type"] == "REVIEW"]
    # An acceptance cannot pre-authorize a later adverse verdict.
    acceptances = bool(current and current[-1]["record_type"] == "RISK_ACCEPTANCE")

    if not current_reviews:
        if acceptances:
            return {
                "ok": bool(allow_risk_acceptance),
                "status": "RISK_ACCEPTED_NOT_APPROVED",
                "strict": bool(strict),
                "approved": False,
                "risk_accepted": True,
                "allow_risk_acceptance": bool(allow_risk_acceptance),
                "stale_reviews": len(reviews),
            }
        status = "STALE_REVIEW" if reviews else "MISSING_REVIEW"
        return {
            "ok": not strict,
            "status": status,
            "strict": bool(strict),
            "approved": False,
            "risk_accepted": False,
            "stale_reviews": len(reviews),
        }

    verdicts = {r.get("verdict") for r in current_reviews}
    if "REJECTED" in verdicts or "NEEDS_CHANGES" in verdicts:
        status = "CONFLICT" if "APPROVED" in verdicts else "REJECTED"
        if acceptances:
            return {
                "ok": bool(allow_risk_acceptance),
                "status": "RISK_ACCEPTED_NOT_APPROVED",
                "strict": bool(strict),
                "approved": False,
                "risk_accepted": True,
                "allow_risk_acceptance": bool(allow_risk_acceptance),
                "underlying_status": status,
            }
        return {
            "ok": False,
            "status": status,
            "strict": bool(strict),
            "approved": False,
            "risk_accepted": False,
            "verdicts": sorted(verdicts),
        }

    latest = current_reviews[-1]
    if strict and (latest.get("independence_claim") != "verified_external"
                   or latest.get("reviewer_source") == "clean_context_self_declared"
                   or latest.get("open_issues")):
        return {"ok": False, "status": "NEEDS_INDEPENDENT_REVIEW", "strict": True,
                "approved": False, "risk_accepted": False}
    return {
        "ok": True,
        "status": "APPROVED",
        "strict": bool(strict),
        "approved": True,
        "risk_accepted": False,
        "independence_claim": latest.get("independence_claim", "self_declared"),
        "reviewer_source": latest.get("reviewer_source"),
    }
