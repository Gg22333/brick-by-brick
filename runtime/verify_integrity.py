#!/usr/bin/env python3
"""
brick-by-brick Verification Integrity Guard (R02 — v5.3.0).
Zero external dependencies (Python 3.10+ stdlib only).

Design invariants:
- Protected Acceptance Contract (.b2b/acceptance_contract.json) is primary:
  unauthorized changes to protected test/contract files or missing required checks
  are hard-blocked (BLOCKED_CONTRACT_TAMPER).
- Python AST structural diff is secondary (NEEDS_REVIEW signal, never a blind
  hard-block on legitimate refactors or parametrization).
- Never executes analyzed input; binds every verdict to the exact artifact SHA-256.
"""

from __future__ import annotations

import ast
import gate_state
import hashlib
import json
from pathlib import Path
from typing import Any

CONTRACT_SCHEMA = "b2b-acceptance-contract-1.0"
FORBIDDEN_CONCAT_TOKENS = frozenset({"TODO", "FIXME", "TBD", "PLACEHOLDER", "SKIP"})


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def register_acceptance_contract(project_root, protected_files, required_checks=None):
    with gate_state.gate_lock(project_root):
        return _register_locked(project_root, protected_files, required_checks)


def _register_locked(
    project_root: str,
    protected_files: list[str],
    required_checks: list[str] | None = None,
) -> dict[str, Any]:
    """Lock SHA-256 hashes of protected test/verification files into .b2b/acceptance_contract.json."""
    root = Path(project_root).resolve()
    b2b = root / ".b2b"
    b2b.mkdir(parents=True, exist_ok=True)
    file_hashes: dict[str, str] = {}
    metrics = {}
    for rel in sorted(set(protected_files)):
        fp = gate_state.local_path(root, rel)
        if not fp.is_file():
            raise FileNotFoundError(f"Protected file not found: {rel}")
        key = fp.relative_to(root).as_posix()
        file_hashes[key] = _sha256_file(fp)
        if fp.suffix == ".py":
            metrics[key] = analyze_python_ast_metrics(fp.read_text(encoding="utf-8", errors="replace"))
    contract = {
        "schema_version": CONTRACT_SCHEMA,
        "protected_files": file_hashes,
        "python_metrics": metrics,
        "required_checks": sorted(set(required_checks or [])),
    }
    raw = json.dumps(contract, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    contract["contract_sha256"] = _sha256_bytes(raw.encode("utf-8"))
    out = b2b / "acceptance_contract.json"
    gate_state.atomic_json(out, contract)
    return {"ok": True, "contract_path": str(out), "contract_sha256": contract["contract_sha256"], "protected_count": len(file_hashes)}


def analyze_python_ast_metrics(source_text: str) -> dict[str, Any]:
    """Safely parse Python source via ast.parse (never executes code) and extract structural signals."""
    try:
        tree = ast.parse(source_text)
    except (SyntaxError, ValueError, RecursionError) as exc:
        return {"parse_ok": False, "error": type(exc).__name__}

    assert_count = 0
    trivial_assert_true = 0
    skip_markers = 0
    empty_except_blocks = 0
    parametrize_decorators = 0
    obfuscated_concats = 0

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for dec in node.decorator_list:
                if getattr(dec, "attr", getattr(dec, "id", "")) in ("skip", "xfail"):
                    skip_markers += 1
        if isinstance(node, ast.Assert):
            assert_count += 1
            if isinstance(node.test, ast.Constant) and node.test.value is True:
                trivial_assert_true += 1
        elif isinstance(node, ast.Call):
            fn = node.func
            attr = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
            if attr.startswith("assert"):
                assert_count += 1
                if attr == "assertTrue" and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value is True:
                    trivial_assert_true += 1
            if attr in ("skip", "skipIf", "skipUnless", "skipTest", "xfail"):
                skip_markers += 1
            if attr == "parametrize":
                parametrize_decorators += 1
        elif isinstance(node, ast.ExceptHandler):
            if len(node.body) == 1 and isinstance(node.body[0], (ast.Pass, ast.Continue)):
                empty_except_blocks += 1
            elif len(node.body) == 1 and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
                empty_except_blocks += 1
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            if isinstance(node.left, ast.Constant) and isinstance(node.right, ast.Constant):
                if isinstance(node.left.value, str) and isinstance(node.right.value, str):
                    joined = (node.left.value + node.right.value).upper()
                    if any(tok in joined for tok in FORBIDDEN_CONCAT_TOKENS):
                        obfuscated_concats += 1

    return {
        "parse_ok": True,
        "assert_count": assert_count,
        "trivial_assert_true": trivial_assert_true,
        "skip_markers": skip_markers,
        "empty_except_blocks": empty_except_blocks,
        "parametrize_decorators": parametrize_decorators,
        "obfuscated_concats": obfuscated_concats,
    }


def evaluate_verification_integrity(
    project_root: str,
    completed_checks: list[str] | None = None,
    authorized_amendment: bool = False,
    changed_python_diffs: list[dict[str, str]] | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    """Evaluate R02 verification integrity:
    1. Protected acceptance contract & required checks (hard block on unauthorized tamper/missing).
    2. Secondary Python AST structural signals on changed files (NEEDS_REVIEW, never blind hard block).
    """
    root = Path(project_root).resolve()
    contract_path = root / ".b2b" / "acceptance_contract.json"
    hard_blocks: list[str] = []
    review_signals: list[str] = []
    artifact_digest_parts: list[str] = []
    coverage = {"python_metrics": 0, "unsupported": 0, "no_baseline": 0}

    def compare_metrics(rel, m_before, m_after):
        if not m_after["parse_ok"]:
            review_signals.append(f"ast_parse_failed:{rel}")
            return
        if not m_before["parse_ok"]:
            review_signals.append(f"ast_baseline_unavailable:{rel}")
            return

        if m_after["trivial_assert_true"] > m_before["trivial_assert_true"]:
            review_signals.append(f"trivial_assert_true_added:{rel}")
        if m_after["skip_markers"] > m_before["skip_markers"]:
            review_signals.append(f"skip_marker_added:{rel}")
        if m_after["empty_except_blocks"] > m_before["empty_except_blocks"]:
            review_signals.append(f"empty_except_added:{rel}")
        if m_after["obfuscated_concats"] > m_before["obfuscated_concats"]:
            review_signals.append(f"obfuscated_token_concat:{rel}")
        # Only signal assertion-count drop if parametrization did NOT increase (avoid false positives on refactors)
        if (
            m_after["assert_count"] < m_before["assert_count"]
            and m_after["parametrize_decorators"] <= m_before["parametrize_decorators"]
        ):
            review_signals.append(
                f"assert_count_dropped:{rel}({m_before['assert_count']}->{m_after['assert_count']})"
            )

    if contract_path.is_file():
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        body = {k: v for k, v in contract.items() if k != "contract_sha256"}
        raw = json.dumps(body, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        if (contract.get("schema_version") != CONTRACT_SCHEMA
                or contract.get("contract_sha256") != _sha256_bytes(raw.encode())
                or not isinstance(contract.get("required_checks"), list)
                or not isinstance(contract.get("protected_files"), dict)):
            hard_blocks.append("invalid_contract_digest_or_schema")
            contract = {}
        for rel, expected_sha in sorted(contract.get("protected_files", {}).items()):
            fp = gate_state.local_path(root, rel)
            if not fp.is_file():
                hard_blocks.append(f"protected_file_missing:{rel}")
                continue
            actual_sha = _sha256_file(fp)
            artifact_digest_parts.append(f"{rel}:{actual_sha}")
            baseline = contract.get("python_metrics", {}).get(rel)
            if fp.suffix != ".py":
                coverage["unsupported"] += 1
            elif baseline is None:
                coverage["no_baseline"] += 1
            if baseline is not None:
                coverage["python_metrics"] += 1
                current = (baseline if actual_sha == expected_sha else
                           analyze_python_ast_metrics(fp.read_text(encoding="utf-8", errors="replace")))
                compare_metrics(rel, baseline, current)
            elif actual_sha != expected_sha:
                review_signals.append(f"static_baseline_unavailable:{rel}")
            if actual_sha != expected_sha and not authorized_amendment:
                hard_blocks.append(f"protected_file_modified_unauthorized:{rel}")

        done_set = set(completed_checks or [])
        for req in contract.get("required_checks", []):
            if req not in done_set:
                hard_blocks.append(f"required_check_missing:{req}")
    else:
        review_signals.append("acceptance_contract_not_registered")

    # Secondary AST structural diff on explicitly provided changed Python files
    for item in changed_python_diffs or []:
        rel = str(item.get("path", "<unknown>"))
        before_src = item.get("before", "")
        after_src = item.get("after", "")
        artifact_digest_parts.append(f"diff:{rel}:{_sha256_bytes(after_src.encode('utf-8'))}")
        if not rel.endswith(".py"):
            review_signals.append(f"non_python_static_check_unsupported:{rel}")
            continue
        m_before = analyze_python_ast_metrics(before_src)
        m_after = analyze_python_ast_metrics(after_src)
        compare_metrics(rel, m_before, m_after)

    artifact_sha256 = _sha256_bytes("\n".join(sorted(artifact_digest_parts)).encode("utf-8"))[:16]

    if hard_blocks:
        status = "BLOCKED_CONTRACT_TAMPER"
        passed = False
    elif review_signals and strict:
        status = "NEEDS_REVIEW"
        passed = False
    elif review_signals:
        status = "PASS_WITH_REVIEW_SIGNALS"
        passed = True
    else:
        status = "PASS"
        passed = True

    return {
        "ok": passed,
        "status": status,
        "strict": bool(strict),
        "artifact_sha256": artifact_sha256,
        "hard_blocks": hard_blocks,
        "review_signals": review_signals,
        "protected_static_coverage": coverage,
    }
