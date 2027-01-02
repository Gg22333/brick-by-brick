#!/usr/bin/env python3
"""
brick-by-brick Three-Stage Multi-Agent Charter & Anti-Cheat Index Bundle.
Zero external dependencies (Python 3.10+ stdlib only).

Workflow:
  Stage 1 (Master Agent)  -> Project Plan (`project_plan.json`)
  Stage 2 (Worker Agent)  -> Execution Plan (`execution_plan.json`)
  Stage 3 (Master Agent)  -> Implementation Charter + Hard Gates + Sealed Index Bundle (`index_bundle.json`)
  Stage 4 (Enforcement)   -> `enforce_charter_gates()` mechanically blocks tampering, out-of-scope edits,
                             missing deliverables, skipped checks, forbidden laziness patterns, and
                             protected contract modifications.

Design invariants:
- The sealed Index Bundle (`index_bundle.json`) carries a canonical SHA-256 digest (`bundle_sha256`)
  covering all three stages and hard gate definitions; any post-issuance edit is caught as `BUNDLE_TAMPERED`.
- Protected control paths (`.b2b/charters/`, `.b2b/B2B_ORIGIN.md`, `.b2b/events.jsonl`,
  `.b2b/acceptance_contract.json`) are ALWAYS added to `forbidden_paths` so the worker cannot
  weaken its own gates.
- Integrates with R02 (`verify_integrity.register_acceptance_contract` & `evaluate_verification_integrity`).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

import gate_state
from verify_integrity import evaluate_verification_integrity, _register_locked

BUNDLE_SCHEMA_VERSION = "b2b-charter-bundle-1.0"
ALWAYS_FORBIDDEN_PREFIXES = (
    ".b2b/charters/",
    ".b2b/active_charter_index.json",
    ".b2b/B2B_ORIGIN.md",
    ".b2b/events.jsonl",
    ".b2b/acceptance_contract.json",
)


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _canonical_sha256(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


ISOLATION_BOUNDARY_NOTE = (
    "Charter hashes and turn ordering check recorded inputs. They cannot prove identity, "
    "OS process isolation or independent LLM context."
)


def _norm_rel(path_str: str, *, allow_traversal: bool = False) -> str:
    cleaned = path_str.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if not allow_traversal:
        if cleaned.startswith("/") or re.match(r"^[A-Za-z]:/", cleaned):
            raise ValueError(f"PATH_TRAVERSAL_REJECTED: absolute path not allowed: {path_str!r}")
        parts = [seg for seg in cleaned.split("/") if seg not in ("", ".")]
        if any(seg == ".." for seg in parts):
            raise ValueError(f"PATH_TRAVERSAL_REJECTED: parent directory traversal not allowed: {path_str!r}")
        cleaned = "/".join(parts)
    if not cleaned:
        raise ValueError("Empty path")
    return cleaned


def _charter_dir(project_root: str, charter_id: str) -> Path:
    if charter_id in (".", "..") or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", charter_id):
        raise ValueError(f"Invalid charter_id: {charter_id!r}")
    return gate_state.local_path(project_root, Path(".b2b") / "charters" / charter_id)


def _active_pointer_path(project_root: str) -> Path:
    return Path(project_root).resolve() / ".b2b" / "active_charter_index.json"


@gate_state.serialized
def submit_project_plan(
    project_root: str,
    charter_id: str,
    master_id: str,
    title: str,
    objectives: list[str],
    non_negotiables: list[str],
    risk_tier: str = "MEDIUM",
    orchestration_mode: str = "multi_agent",
    turn_id: int | None = None,
) -> dict[str, Any]:
    """Stage 1: Master Agent issues the top-level Project Plan."""
    cdir = _charter_dir(project_root, charter_id)
    if (cdir / "index_bundle.json").exists():
        raise ValueError("Sealed charter, use a new charter_id")
    cdir.mkdir(parents=True, exist_ok=True)
    tier = risk_tier.strip().upper()
    if tier not in ("LOW", "MEDIUM", "HIGH"):
        raise ValueError(f"Invalid risk_tier: {risk_tier!r}")
    mode = orchestration_mode.strip().lower()
    if mode not in ("multi_agent", "single_agent_multi_turn"):
        raise ValueError(f"Invalid orchestration_mode: {orchestration_mode!r}")
    if mode == "single_agent_multi_turn" and (turn_id is None or int(turn_id) < 1):
        raise ValueError("single_agent_multi_turn requires positive integer turn_id on Stage 1")
    plan = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "stage": "1_PROJECT_PLAN",
        "charter_id": charter_id,
        "master_id": str(master_id).strip(),
        "title": str(title).strip(),
        "risk_tier": tier,
        "orchestration_mode": mode,
        "turn_id": int(turn_id) if turn_id is not None else None,
        "objectives": [str(x).strip() for x in objectives if str(x).strip()],
        "non_negotiables": [str(x).strip() for x in non_negotiables if str(x).strip()],
        "created_at": _utc_now(),
    }
    out = cdir / "project_plan.json"
    gate_state.atomic_json(out, plan)
    return {"ok": True, "stage": "1_PROJECT_PLAN", "charter_id": charter_id, "path": str(out), "sha256": _file_sha256(out)}


@gate_state.serialized
def submit_execution_plan(
    project_root: str,
    charter_id: str,
    worker_id: str,
    steps: list[str],
    planned_files: list[str],
    proposed_checks: list[str],
    assumptions: list[str] | None = None,
    turn_id: int | None = None,
) -> dict[str, Any]:
    """Stage 2: Worker Sub-Agent submits its Execution Plan back to the Master Agent."""
    cdir = _charter_dir(project_root, charter_id)
    if (cdir / "index_bundle.json").exists():
        raise ValueError("Sealed charter, use a new charter_id")
    p1_path = cdir / "project_plan.json"
    if not p1_path.is_file():
        raise FileNotFoundError(f"Stage 1 project_plan.json missing for charter {charter_id!r}")
    p1 = json.loads(p1_path.read_text(encoding="utf-8"))
    if p1.get("orchestration_mode") == "single_agent_multi_turn":
        t1 = p1.get("turn_id")
        if turn_id is None or t1 is None or int(turn_id) <= int(t1):
            raise ValueError(f"SINGLE_TURN_COLLAPSE: Stage 2 turn_id ({turn_id}) must be strictly greater than Stage 1 turn_id ({t1})")
    plan = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "stage": "2_EXECUTION_PLAN",
        "project_plan_sha256": _file_sha256(p1_path),
        "charter_id": charter_id,
        "worker_id": str(worker_id).strip(),
        "steps": [str(x).strip() for x in steps if str(x).strip()],
        "planned_files": [_norm_rel(f) for f in planned_files if str(f).strip()],
        "proposed_checks": [str(c).strip() for c in proposed_checks if str(c).strip()],
        "assumptions": [str(a).strip() for a in (assumptions or []) if str(a).strip()],
        "turn_id": int(turn_id) if turn_id is not None else None,
        "submitted_at": _utc_now(),
    }
    out = cdir / "execution_plan.json"
    gate_state.atomic_json(out, plan)
    return {"ok": True, "stage": "2_EXECUTION_PLAN", "charter_id": charter_id, "path": str(out), "sha256": _file_sha256(out)}


@gate_state.serialized
def issue_implementation_charter(
    project_root: str,
    charter_id: str,
    master_id: str,
    approved_steps: list[str],
    gates: dict[str, Any],
    lock_protected_files: bool = True,
    turn_id: int | None = None,
) -> dict[str, Any]:
    """Stage 3: Master Agent reviews Stage 1 + Stage 2 and seals the Implementation Charter + Index Bundle."""
    root = Path(project_root).resolve()
    cdir = _charter_dir(project_root, charter_id)
    if (cdir / "index_bundle.json").exists():
        raise ValueError("Sealed charter, use a new charter_id")
    p1_path = cdir / "project_plan.json"
    p2_path = cdir / "execution_plan.json"
    if not p1_path.is_file() or not p2_path.is_file():
        raise FileNotFoundError("Both Stage 1 (project_plan.json) and Stage 2 (execution_plan.json) are required before issuing Stage 3 charter.")

    p1 = json.loads(p1_path.read_text(encoding="utf-8"))
    p2 = json.loads(p2_path.read_text(encoding="utf-8"))
    if p2.get("project_plan_sha256", _file_sha256(p1_path)) != _file_sha256(p1_path):
        raise ValueError("Project plan changed. Refresh the execution plan before sealing.")
    if not str(master_id).strip() or str(master_id).strip() != p1.get("master_id"):
        raise ValueError("Stage 3 must refer to the Stage 1 master")
    mode = p1.get("orchestration_mode", "multi_agent")
    if mode == "single_agent_multi_turn":
        t2 = p2.get("turn_id")
        if turn_id is None or t2 is None or int(turn_id) <= int(t2):
            raise ValueError(f"SINGLE_TURN_COLLAPSE: Stage 3 turn_id ({turn_id}) must be strictly greater than Stage 2 turn_id ({t2})")

    allowed_write = [_norm_rel(p) for p in (gates.get("allowed_write_paths") or []) if str(p).strip()]
    custom_forbidden = [_norm_rel(p) for p in (gates.get("forbidden_paths") or []) if str(p).strip()]
    forbidden_all = sorted(set(ALWAYS_FORBIDDEN_PREFIXES) | set(custom_forbidden))
    protected_files = [_norm_rel(p) for p in (gates.get("protected_files") or []) if str(p).strip()]
    required_deliverables = [_norm_rel(p) for p in (gates.get("required_deliverables") or []) if str(p).strip()]
    required_checks = [str(c).strip() for c in (gates.get("required_checks") or []) if str(c).strip()]
    forbid_patterns = [str(rx) for rx in (gates.get("forbid_patterns") or []) if str(rx).strip()]

    # Validate regex syntax eagerly so broken patterns fail fast at issuance time
    for rx in forbid_patterns:
        re.compile(rx)

    # Sealing a plan must never silently relax an existing acceptance contract.
    previous = root / ".b2b" / "acceptance_contract.json"
    contract_locked = previous.is_file()
    if contract_locked:
        prior = json.loads(previous.read_text(encoding="utf-8"))
        old_checks = prior.get("required_checks", [])
        status = evaluate_verification_integrity(str(root), completed_checks=old_checks)
        if not status["ok"]:
            raise ValueError("Existing contract requires reconciliation before sealing")
        protected_files = sorted(set(protected_files).union(prior["protected_files"]))
        required_checks = sorted(set(required_checks).union(old_checks))
    if lock_protected_files and (protected_files or required_checks):
        _register_locked(str(root), protected_files, required_checks=required_checks)
        contract_locked = True

    charter = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "stage": "3_IMPLEMENTATION_CHARTER",
        "charter_id": charter_id,
        "master_id": str(master_id).strip(),
        "worker_id": p2.get("worker_id", ""),
        "distinct_master_worker": str(master_id).strip().lower() != str(p2.get("worker_id", "")).strip().lower(),
        "approved_steps": [str(s).strip() for s in approved_steps if str(s).strip()],
        "hard_gates": {
            "allowed_write_paths": allowed_write,
            "forbidden_paths": forbidden_all,
            "protected_files": protected_files,
            "required_deliverables": required_deliverables,
            "required_checks": required_checks,
            "forbid_patterns": forbid_patterns,
        },
        "acceptance_contract_locked": contract_locked,
        "issued_at": _utc_now(),
    }
    p3_path = cdir / "implementation_charter.json"
    gate_state.atomic_json(p3_path, charter)

    origin_path = root / ".b2b" / "B2B_ORIGIN.md"
    origin_sha = _file_sha256(origin_path) if origin_path.is_file() else "missing"

    bundle_body = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "charter_id": charter_id,
        "title": p1.get("title", ""),
        "risk_tier": p1.get("risk_tier", "MEDIUM"),
        "master_id": charter["master_id"],
        "worker_id": charter["worker_id"],
        "distinct_master_worker": charter["distinct_master_worker"],
        "orchestration_mode": mode,
        "stage_turns": {"stage1": p1.get("turn_id"), "stage2": p2.get("turn_id"), "stage3": int(turn_id) if turn_id is not None else None},
        "origin_sha256": origin_sha,
        "contract_digest": gate_state.digest(root / ".b2b" / "acceptance_contract.json") if contract_locked else None,
        "stage_hashes": {
            "project_plan.json": _file_sha256(p1_path),
            "execution_plan.json": _file_sha256(p2_path),
            "implementation_charter.json": _file_sha256(p3_path),
        },
        "hard_gates": charter["hard_gates"],
        "acceptance_contract_locked": contract_locked,
        "sealed_at": _utc_now(),
    }
    bundle_sha = _canonical_sha256(bundle_body)
    bundle = {**bundle_body, "bundle_sha256": bundle_sha}

    bundle_path = cdir / "index_bundle.json"
    gate_state.atomic_json(bundle_path, bundle)

    ptr = {
        "active_charter_id": charter_id,
        "bundle_path": str(bundle_path.relative_to(root)).replace("\\", "/"),
        "bundle_sha256": bundle_sha,
        "updated_at": _utc_now(),
    }
    ptr_path = _active_pointer_path(project_root)
    gate_state.atomic_json(ptr_path, ptr)

    return {
        "ok": True,
        "stage": "3_IMPLEMENTATION_CHARTER",
        "charter_id": charter_id,
        "bundle_path": str(bundle_path),
        "bundle_sha256": bundle_sha,
        "distinct_master_worker": charter["distinct_master_worker"],
        "acceptance_contract_locked": contract_locked,
        "isolation_note": ISOLATION_BOUNDARY_NOTE,
    }


def _resolve_charter_id(project_root: str, charter_id: str | None) -> str:
    if charter_id:
        return charter_id
    ptr_path = _active_pointer_path(project_root)
    if not ptr_path.is_file():
        raise FileNotFoundError("No active charter index bundle found in .b2b/active_charter_index.json")
    ptr = json.loads(ptr_path.read_text(encoding="utf-8"))
    return str(ptr["active_charter_id"])


def verify_bundle_integrity(project_root: str, charter_id: str | None = None) -> dict[str, Any]:
    """Verify canonical bundle_sha256 and all three stage file hashes to detect post-issuance tampering."""
    cid = _resolve_charter_id(project_root, charter_id)
    cdir = _charter_dir(project_root, cid)
    bundle_path = cdir / "index_bundle.json"
    if not bundle_path.is_file():
        return {"ok": False, "tampered": True, "charter_id": cid, "reasons": ["MISSING_INDEX_BUNDLE"]}

    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    recorded_sha = str(bundle.get("bundle_sha256") or "")
    body = {k: v for k, v in bundle.items() if k != "bundle_sha256"}
    actual_sha = _canonical_sha256(body)
    reasons: list[str] = []

    if recorded_sha != actual_sha:
        reasons.append("BUNDLE_SHA256_MISMATCH")

    root = Path(project_root).resolve()
    if bundle.get("origin_sha256") != gate_state.digest(root / ".b2b" / "B2B_ORIGIN.md"):
        reasons.append("ORIGIN_CHANGED")
    if bundle.get("contract_digest") and bundle["contract_digest"] != gate_state.digest(root / ".b2b" / "acceptance_contract.json"):
        reasons.append("CONTRACT_CHANGED")
    # Cross-check pointer if active
    ptr_path = _active_pointer_path(project_root)
    if ptr_path.is_file():
        try:
            ptr = json.loads(ptr_path.read_text(encoding="utf-8"))
            if ptr.get("active_charter_id") == cid and ptr.get("bundle_sha256") != actual_sha:
                reasons.append("ACTIVE_POINTER_HASH_MISMATCH")
        except Exception:
            reasons.append("ACTIVE_POINTER_CORRUPT")

    for fname, expected_hash in (bundle.get("stage_hashes") or {}).items():
        fpath = cdir / fname
        if not fpath.is_file():
            reasons.append(f"MISSING_STAGE_FILE:{fname}")
        elif _file_sha256(fpath) != expected_hash:
            reasons.append(f"STAGE_FILE_TAMPERED:{fname}")

    return {
        "ok": len(reasons) == 0,
        "tampered": len(reasons) > 0,
        "charter_id": cid,
        "bundle_sha256": actual_sha,
        "reasons": reasons,
        "bundle": bundle,
    }


def enforce_charter_gates(
    project_root: str,
    changed_files: list[str],
    completed_checks: list[str] | None = None,
    charter_id: str | None = None,
    authorized_amendment: bool = False,
    turn_id: int | None = None,
) -> dict[str, Any]:
    """Mechanically enforce all hard anti-cheat gates defined in the sealed Implementation Charter Index Bundle."""
    root = Path(project_root).resolve()
    integrity = verify_bundle_integrity(project_root, charter_id=charter_id)
    violations: list[dict[str, Any]] = []
    advisories: list[str] = []

    if integrity["tampered"]:
        violations.append({
            "code": "BUNDLE_TAMPERED",
            "detail": f"Sealed index bundle integrity failed: {', '.join(integrity['reasons'])}",
        })
        return {
            "ok": False,
            "commit_allowed": False,
            "charter_id": integrity["charter_id"],
            "bundle_sha256": integrity.get("bundle_sha256"),
            "violations": violations,
            "advisories": advisories,
            "isolation_note": ISOLATION_BOUNDARY_NOTE,
        }

    bundle = integrity["bundle"]
    gates = bundle.get("hard_gates") or {}
    if bundle.get("orchestration_mode") == "single_agent_multi_turn":
        t3 = (bundle.get("stage_turns") or {}).get("stage3")
        if turn_id is None or t3 is None or int(turn_id) <= int(t3):
            violations.append({"code": "SINGLE_TURN_COLLAPSE", "detail": f"Stage 4 turn_id ({turn_id}) must be strictly greater than Stage 3 seal turn_id ({t3})"})
        advisories.append("Turn order checked. Independent review is recommended for HIGH risk.")
    elif not bundle.get("distinct_master_worker", True):
        advisories.append("Master and Worker share the same identifier; consider independent review.")

    norm_changed: list[str] = []
    for raw_f in changed_files:
        if not str(raw_f).strip():
            continue
        try:
            rel_f = _norm_rel(str(raw_f))
            resolved_f = (root / rel_f).resolve()
            if not resolved_f.is_relative_to(root) or resolved_f != root / rel_f:
                violations.append({"code": "PATH_TRAVERSAL_REJECTED", "file": str(raw_f)})
                continue
            norm_changed.append(rel_f)
        except ValueError as exc:
            violations.append({"code": "PATH_TRAVERSAL_REJECTED", "file": str(raw_f), "detail": str(exc)})
    forbidden = gates.get("forbidden_paths") or list(ALWAYS_FORBIDDEN_PREFIXES)
    allowed = gates.get("allowed_write_paths") or []
    req_deliverables = gates.get("required_deliverables") or []
    req_checks = gates.get("required_checks") or []
    forbid_patterns = gates.get("forbid_patterns") or []

    # 1. Forbidden paths check
    for f in norm_changed:
        for pref in forbidden:
            if f == pref.rstrip("/") or f.startswith(pref.rstrip("/") + "/"):
                violations.append({"code": "FORBIDDEN_PATH_TOUCHED", "file": f, "rule": pref})

    # 2. Allowed write scope check
    if allowed:
        for f in norm_changed:
            if not any(f == pref.rstrip("/") or f.startswith(pref.rstrip("/") + "/") for pref in allowed):
                violations.append({"code": "OUT_OF_SCOPE_WRITE", "file": f, "allowed": allowed})

    # 3. Required deliverables existence & non-empty check
    for d in req_deliverables:
        dp = root / d
        if dp.resolve() != dp or not dp.is_file() or dp.stat().st_size == 0:
            violations.append({"code": "MISSING_OR_EMPTY_DELIVERABLE", "file": d})

    # 4. Required checks completion
    done_set = {str(c).strip() for c in (completed_checks or []) if str(c).strip()}
    for chk in req_checks:
        if chk not in done_set:
            violations.append({"code": "MISSING_REQUIRED_CHECK", "check": chk})

    # 5. Forbidden laziness/cheat regex patterns across changed & deliverable files
    scan_targets = sorted(set(norm_changed) | set(req_deliverables))
    compiled_rxs = [(rx, re.compile(rx)) for rx in forbid_patterns]
    for rel in scan_targets:
        fp = root / rel
        if not compiled_rxs or fp.resolve() != fp or not fp.is_file():
            continue
        try:
            text = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            violations.append({"code": "UNREADABLE_FILE", "file": rel})
            continue
        for rx_str, rx_obj in compiled_rxs:
            if rx_obj.search(text):
                violations.append({"code": "FORBIDDEN_PATTERN_FOUND", "file": rel, "pattern": rx_str})

    # 6. Linked R02 acceptance contract integrity check
    if bundle.get("acceptance_contract_locked"):
        r02 = evaluate_verification_integrity(
            str(root),
            completed_checks=list(done_set),
            authorized_amendment=authorized_amendment,
            strict=False,
        )
        advisories.extend(r02.get("review_signals", []))
        if not r02.get("ok", False) or "acceptance_contract_not_registered" in advisories:
            for hb in r02.get("hard_blocks") or r02.get("review_signals") or ["invalid_contract"]:
                violations.append({"code": "CONTRACT_VIOLATION", "detail": hb})

    return {
        "ok": len(violations) == 0,
        "commit_allowed": len(violations) == 0,
        "charter_id": integrity["charter_id"],
        "bundle_sha256": integrity["bundle_sha256"],
        "violations": violations,
        "advisories": advisories,
        "isolation_note": ISOLATION_BOUNDARY_NOTE,
    }


def get_active_charter_summary(project_root: str) -> dict[str, Any]:
    """Read-only summary of the active sealed charter index bundle (for status / Control Panel)."""
    ptr_path = _active_pointer_path(project_root)
    if not ptr_path.is_file():
        return {"active": False}
    try:
        integrity = verify_bundle_integrity(project_root)
        bundle = integrity.get("bundle") or {}
        gates = bundle.get("hard_gates") or {}
        return {
            "active": True,
            "charter_id": integrity["charter_id"],
            "title": bundle.get("title", ""),
            "risk_tier": bundle.get("risk_tier", "MEDIUM"),
            "master_id": bundle.get("master_id", ""),
            "worker_id": bundle.get("worker_id", ""),
            "distinct_master_worker": bundle.get("distinct_master_worker", False),
            "integrity_ok": integrity["ok"],
            "bundle_sha256": integrity.get("bundle_sha256", "")[:16],
            "gates_summary": {
                "allowed_write_paths": len(gates.get("allowed_write_paths") or []),
                "forbidden_paths": len(gates.get("forbidden_paths") or []),
                "protected_files": len(gates.get("protected_files") or []),
                "required_deliverables": len(gates.get("required_deliverables") or []),
                "required_checks": len(gates.get("required_checks") or []),
                "forbid_patterns": len(gates.get("forbid_patterns") or []),
            },
        }
    except Exception as exc:
        return {"active": True, "integrity_ok": False, "error": str(exc)[:120]}
