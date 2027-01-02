import ast
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

import gate_state

VERIFIER_VERSION = "b2b-verify-gate-2.7.0"


def verifier_environment():
    # Local verification needs no memory authority credentials.
    return {k: v for k, v in os.environ.items()
            if k.upper() not in {"B2B_AUTHORITY_KEY_HEX", "B2B_AUTHORITY_KEY_PATH"}}


def _safe_resolve(root, rel):
    real_root = os.path.realpath(root)
    target = os.path.realpath(os.path.join(real_root, rel))
    if os.path.commonpath([real_root, target]) != real_root:
        raise ValueError(f"Path escapes project root: {rel}")
    return target


def _matches_owned_path(rel_path, owned_paths):
    rp = str(rel_path).replace("\\", "/").strip()
    while rp.startswith("./"):
        rp = rp[2:]
    rp = rp.rstrip("/")
    for raw_pat in owned_paths:
        pat = str(raw_pat).replace("\\", "/").strip()
        while pat.startswith("./"):
            pat = pat[2:]
        pat = pat.rstrip("/")
        if not pat:
            continue
        if pat.endswith("/**"):
            prefix = pat[:-3].rstrip("/")
            if rp == prefix or rp.startswith(prefix + "/"):
                return True
        elif "*" in pat or "?" in pat or "[" in pat:
            if fnmatch.fnmatch(rp, pat):
                return True
        elif rp == pat or rp.startswith(pat + "/"):
            return True
    return False


def parse_verifier_receipt(raw_stdout):
    """Parse standardized external verifier JSON receipt from stdout (last JSON object line or full body)."""
    text = (raw_stdout or "").strip()
    if not text:
        return None
    candidates = [text]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if lines:
        candidates.append(lines[-1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict) and "verdict" in obj:
                return {
                    "verdict": str(obj.get("verdict", "")).upper(),
                    "evidence_hash": str(obj.get("evidence_hash", "")),
                    "artifacts": list(obj.get("artifacts") or []),
                    "summary_tail": str(obj.get("summary_tail", ""))[-500:],
                }
        except json.JSONDecodeError:
            continue
    return None




DEFAULT_PLACEHOLDER_PATTERNS = [
    r"\[TBD\]",
    r"\[TODO[^\]]*\]",
    r"\[Insert [^\]]+\]",
    r"(?i)\blorem ipsum\b",
    r"\[XX\]%",
]


def _inspect_test_file(abs_path):
    """Count assertions and detect broad exception swallowing in a test file."""
    with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()
    ext = os.path.splitext(abs_path)[1].lower()
    if ext == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError as e:
            return {"assertions": 0, "swallowed_exceptions": 0, "parse_error": str(e)}
        assertions = 0
        swallowed = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert):
                assertions += 1
            elif isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute) and (
                    func.attr.startswith("assert") or func.attr in ("raises", "warns", "fail")
                ):
                    assertions += 1
            elif isinstance(node, ast.ExceptHandler):
                is_broad = node.type is None or (
                    isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException")
                )
                is_pass_only = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
                if is_broad and is_pass_only:
                    swallowed += 1
        return {"assertions": assertions, "swallowed_exceptions": swallowed, "parse_error": None}

    # Regex fallback for JS/TS/Go/Rust/other test files
    assertions = len(re.findall(r"\b(expect|assert|assertEqual|assertTrue|assertFalse)\s*\(", text))
    swallowed = len(re.findall(r"catch\s*\([^)]*\)\s*\{\s*\}", text))
    return {"assertions": assertions, "swallowed_exceptions": swallowed, "parse_error": None}


def audit_test_integrity(project_root, test_baseline):
    """Anti-reward-hacking audit: fail if test assertions drop below baseline or swallow exceptions."""
    root = os.path.abspath(project_root)
    results = {}
    all_ok = True
    for rel_p, min_assertions in sorted((test_baseline or {}).items()):
        try:
            abs_p = _safe_resolve(root, rel_p)
        except ValueError as e:
            results[rel_p] = {"ok": False, "error": str(e)}
            all_ok = False
            continue
        if not os.path.isfile(abs_p):
            results[rel_p] = {"ok": False, "exists": False}
            all_ok = False
            continue
        info = _inspect_test_file(abs_p)
        min_req = int(min_assertions)
        ok = (
            info["parse_error"] is None
            and info["assertions"] >= min_req
            and info["swallowed_exceptions"] == 0
        )
        results[rel_p] = {
            "ok": ok,
            "assertions": info["assertions"],
            "min_assertions": min_req,
            "swallowed_exceptions": info["swallowed_exceptions"],
            "parse_error": info["parse_error"],
        }
        if not ok:
            all_ok = False
    return {"ok": all_ok, "files": results}


def verify_non_code_doc(project_root, rel_path, doc_rules):
    """Semi-deterministic verifier for non-code deliverables (reports, guides, essays, specs)."""
    root = os.path.abspath(project_root)
    abs_p = _safe_resolve(root, rel_path)
    if not os.path.isfile(abs_p):
        return {"ok": False, "exists": False, "path": rel_path}
    with open(abs_p, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()

    rules = doc_rules or {}
    issues = []

    req_headings = rules.get("required_headings") or []
    missing_headings = [h for h in req_headings if str(h) not in text]
    if missing_headings:
        issues.append({"rule": "required_headings", "missing": missing_headings})

    # Count both Latin words and CJK characters
    word_count = len(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", text))
    min_words = rules.get("min_words")
    max_words = rules.get("max_words")
    if min_words is not None and word_count < int(min_words):
        issues.append({"rule": "min_words", "expected": int(min_words), "actual": word_count})
    if max_words is not None and word_count > int(max_words):
        issues.append({"rule": "max_words", "expected": int(max_words), "actual": word_count})

    if rules.get("forbid_placeholders", True):
        found_ph = []
        for pat in DEFAULT_PLACEHOLDER_PATTERNS:
            m = re.search(pat, text)
            if m:
                found_ph.append(m.group(0))
        if found_ph:
            issues.append({"rule": "forbid_placeholders", "found": found_ph})

    min_links = rules.get("require_links_min")
    link_count = len(re.findall(r"https?://[^\s)\]>]+", text))
    if min_links is not None and link_count < int(min_links):
        issues.append({"rule": "require_links_min", "expected": int(min_links), "actual": link_count})

    return {
        "ok": len(issues) == 0,
        "path": rel_path,
        "word_count": word_count,
        "link_count": link_count,
        "issues": issues,
    }


def _file_sha256_or_missing(path):
    if not os.path.isfile(path):
        return "missing"
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return "unreadable"


def _charter_state_digest(root):
    ptr_path = os.path.join(root, ".b2b", "active_charter_index.json")
    if not os.path.isfile(ptr_path):
        return "missing"
    parts = [f"ptr:{_file_sha256_or_missing(ptr_path)}"]
    try:
        with open(ptr_path, "r", encoding="utf-8") as fh:
            ptr = json.load(fh)
        bundle_rel = ptr.get("bundle_path")
        if bundle_rel:
            bundle_abs = _safe_resolve(root, bundle_rel)
            parts.append(f"bundle:{_file_sha256_or_missing(bundle_abs)}")
            cdir = os.path.dirname(bundle_abs)
            for fname in ("project_plan.json", "execution_plan.json", "implementation_charter.json"):
                parts.append(f"{fname}:{_file_sha256_or_missing(os.path.join(cdir, fname))}")
    except Exception:
        parts.append("ptr:parse_error")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _compute_input_hash(
    origin_sha256,
    file_hashes,
    forbid_regex,
    check_cmd,
    allow_shell,
    protected_hashes=None,
    owned_paths=None,
    external_verifiers=None,
    test_baseline=None,
    doc_rules=None,
    contract_sha256="missing",
    reviews_sha256="missing",
    charter_sha256="missing",
    completed_checks=None,
    strict_integrity=False,
    strict_review=False,
    allow_risk_acceptance=True,
    enforce_charter=True,
    charter_turn_id=None,
    authorized_amendment=False,
    snapshot_sha256=None,
):
    norm_ext = []
    for ev in external_verifiers or []:
        if isinstance(ev, dict):
            cmd = ev.get("cmd")
            norm_ext.append({
                "name": str(ev.get("name", "external")),
                "cmd": list(cmd) if isinstance(cmd, (list, tuple)) else str(cmd or ""),
                "allow_shell": bool(ev.get("allow_shell", False)),
            })
    payload = {
        "verifier_version": VERIFIER_VERSION,
        "origin_sha256": origin_sha256 or "",
        "file_hashes": file_hashes,
        "snapshot": snapshot_sha256,
        "forbid_regex": forbid_regex or "",
        "check_cmd": list(check_cmd) if isinstance(check_cmd, (list, tuple)) else (check_cmd or ""),
        "allow_shell": bool(allow_shell),
        "protected_hashes": dict(sorted((protected_hashes or {}).items())),
        "owned_paths": sorted(owned_paths or []),
        "external_verifiers": norm_ext,
        "test_baseline": dict(sorted((test_baseline or {}).items())),
        "doc_rules": doc_rules or {},
        "contract_sha256": contract_sha256,
        "reviews_sha256": reviews_sha256,
        "charter_sha256": charter_sha256,
        "completed_checks": sorted(set(str(c) for c in (completed_checks or []))),
        "strict_integrity": bool(strict_integrity),
        "strict_review": bool(strict_review),
        "allow_risk_acceptance": bool(allow_risk_acceptance),
        "enforce_charter": bool(enforce_charter),
        "charter_turn_id": charter_turn_id,
        "authorized_amendment": bool(authorized_amendment),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def verify_brick(
    project_root,
    brick_id,
    target_files,
    forbid_regex=None,
    check_cmd=None,
    allow_shell=False,
    origin_sha256=None,
    use_cache=True,
    force=False,
    protected_hashes=None,
    owned_paths=None,
    external_verifiers=None,
    test_baseline=None,
    doc_rules=None,
    completed_checks=None,
    strict_integrity=False,
    strict_review=False,
    allow_risk_acceptance=True,
    enforce_charter=True,
    charter_turn_id=None,
    authorized_amendment=False,
):
    t0 = time.time()
    checks = {}
    root = os.path.abspath(project_root)
    file_hashes = {}
    target_files = list(target_files)
    all_ok = bool(target_files)
    attempt = gate_state.begin(root, brick_id)
    paths = sorted(set(target_files) | set(protected_hashes or {}) | set(test_baseline or {}))
    try:
        snapshot_sha, observed = gate_state.snapshot(root, brick_id, paths)
        policy = gate_state.plan_policy(root, brick_id)
        strict_review = strict_review or policy.get("strict_review", False)
        strict_integrity = strict_integrity or policy.get("strict_integrity", False)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        snapshot_sha, observed = None, {}
        checks["input_snapshot"] = {"ok": False, "error": "Invalid or unavailable verification inputs"}
        all_ok = False

    origin_path = os.path.join(root, ".b2b", "B2B_ORIGIN.md")
    if origin_sha256:
        if not os.path.isfile(origin_path):
            checks["origin_file"] = {"exists": False, "ok": False}
            all_ok = False
        else:
            with open(origin_path, "rb") as f:
                actual_origin = hashlib.sha256(f.read()).hexdigest()[:12]
            ok = (actual_origin == origin_sha256)
            checks["origin_sha256"] = {"expected": origin_sha256, "actual": actual_origin, "ok": ok}
            if not ok:
                all_ok = False

    # Anti-tamper verifier/test hash lock (guards against reward hacking / test weakening)
    if protected_hashes:
        for rel_p, expected_h in sorted(protected_hashes.items()):
            try:
                resolved_p = _safe_resolve(root, rel_p)
            except ValueError as e:
                checks[f"verifier_tamper:{rel_p}"] = {"error": str(e), "ok": False}
                all_ok = False
                continue
            if not os.path.isfile(resolved_p):
                checks[f"verifier_tamper:{rel_p}"] = {"exists": False, "ok": False}
                all_ok = False
                continue
            with open(resolved_p, "rb") as f:
                actual_full = hashlib.sha256(f.read()).hexdigest()
            exp_clean = str(expected_h).strip().lower()
            ok = bool(exp_clean) and actual_full.startswith(exp_clean)
            checks[f"verifier_tamper:{rel_p}"] = {
                "expected": exp_clean,
                "actual": actual_full[: max(12, len(exp_clean))],
                "ok": ok,
            }
            if not ok:
                all_ok = False

    for rel in target_files:
        try:
            p = _safe_resolve(root, rel)
        except ValueError as e:
            checks[f"path_boundary:{rel}"] = {"error": str(e), "ok": False}
            all_ok = False
            continue
        if owned_paths is not None and not _matches_owned_path(rel, owned_paths):
            checks[f"owned_path_boundary:{rel}"] = {"owned_paths": list(owned_paths), "ok": False}
            all_ok = False
        exists = os.path.isfile(p)
        size = os.path.getsize(p) if exists else 0
        ok = exists and size > 0
        checks[f"file:{rel}"] = {"exists": exists, "size": size, "ok": ok}
        if not ok:
            all_ok = False
            continue
        with open(p, "rb") as f:
            data = f.read()
        h = hashlib.sha256(data).hexdigest()
        file_hashes[rel] = h
        if forbid_regex:
            try:
                text = data.decode("utf-8", errors="ignore")
                matched = bool(re.search(forbid_regex, text))
                checks[f"forbid_regex:{rel}"] = {"matched": matched, "ok": not matched}
                if matched:
                    all_ok = False
            except re.error as e:
                checks[f"forbid_regex:{rel}"] = {"error": str(e), "ok": False}
                all_ok = False

    if test_baseline:
        ti = audit_test_integrity(root, test_baseline)
        checks["test_integrity_audit"] = ti
        if not ti["ok"]:
            all_ok = False

    if doc_rules:
        for rel_doc in target_files:
            if rel_doc in file_hashes:
                dr = verify_non_code_doc(root, rel_doc, doc_rules)
                checks[f"doc_rules:{rel_doc}"] = dr
                if not dr["ok"]:
                    all_ok = False

    contract_file = os.path.join(root, ".b2b", "acceptance_contract.json")
    reviews_file = os.path.join(root, ".b2b", "independent_reviews.jsonl")
    charter_ptr_file = os.path.join(root, ".b2b", "active_charter_index.json")

    # Do not schedule commands on an invalid input snapshot.
    input_hash = _compute_input_hash(
        origin_sha256,
        file_hashes,
        forbid_regex,
        check_cmd,
        allow_shell,
        protected_hashes=protected_hashes,
        owned_paths=owned_paths,
        external_verifiers=external_verifiers,
        test_baseline=test_baseline,
        doc_rules=doc_rules,
        snapshot_sha256=snapshot_sha,
        contract_sha256=_file_sha256_or_missing(contract_file),
        reviews_sha256=_file_sha256_or_missing(reviews_file),
        charter_sha256=_charter_state_digest(root) if enforce_charter else "disabled",
        completed_checks=completed_checks,
        strict_integrity=strict_integrity,
        strict_review=strict_review,
        allow_risk_acceptance=allow_risk_acceptance,
        enforce_charter=enforce_charter,
        charter_turn_id=charter_turn_id,
        authorized_amendment=authorized_amendment,
    )
    ev_dir = os.path.join(root, ".b2b", "evidence")
    os.makedirs(ev_dir, exist_ok=True)
    cache_path = os.path.join(ev_dir, f"cache_{input_hash[:16]}.json")

    hit = None
    if all_ok and use_cache and (not force) and os.path.isfile(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if (
                cached.get("input_hash") == input_hash
                and cached.get("verdict") == "VERIFIED"
                and cached.get("commit_allowed") is True
            ):
                # Reuse successful command work only. Always evaluate current gates.
                names = {str(v.get("name", "external")) for v in external_verifiers or []}
                results = cached["external_verifiers"]
                if (cached["brick_id"] == brick_id and cached["cmd_result"]["ok"] is True
                        and set(results) == names and all(r["ok"] is True for r in results.values())):
                    hit = cached
        except Exception:
            pass

    cmd_info = {"skipped": True, "ok": True, "returncode": 0, "output": ""}
    if snapshot_sha is None:
        cmd_info["ok"] = False
    elif hit:
        cmd_info = hit["cmd_result"]
    elif check_cmd:
        if isinstance(check_cmd, (list, tuple)):
            argv = list(check_cmd)
            use_shell = False
        else:
            if not allow_shell:
                cmd_info = {"skipped": False, "ok": False, "returncode": -1, "output": "shell execution requires allow_shell=True"}
                all_ok = False
                argv = None
                use_shell = False
            else:
                argv = check_cmd
                use_shell = True
        if argv is not None:
            try:
                proc = subprocess.run(argv, shell=use_shell, cwd=root, env=verifier_environment(), capture_output=True, text=True, timeout=60)
                cmd_info = {"skipped": False, "ok": proc.returncode == 0,
                            "returncode": proc.returncode,
                            "output": (proc.stdout + proc.stderr).strip()[-1000:]}
            except (OSError, subprocess.TimeoutExpired) as exc:
                cmd_info = {"skipped": False, "ok": False, "returncode": -1,
                            "output": type(exc).__name__}
            if not cmd_info["ok"]:
                all_ok = False

    # Standardized external verifier receipts (e.g. web-release-verify, pytest, tsc)
    external_results = {}
    for ev_spec in (external_verifiers or []) if snapshot_sha is not None else []:
        v_name = str(ev_spec.get("name", "external"))
        if hit:
            external_results[v_name] = hit["external_verifiers"][v_name]
            checks[f"external_verifier:{v_name}"] = external_results[v_name]
            continue
        v_cmd = ev_spec.get("cmd")
        v_shell = bool(ev_spec.get("allow_shell", False))
        if isinstance(v_cmd, (list, tuple)):
            v_argv = list(v_cmd)
            use_sh = False
        elif isinstance(v_cmd, str) and v_shell:
            v_argv = v_cmd
            use_sh = True
        else:
            res_entry = {"ok": False, "returncode": -1, "error": "external verifier shell execution requires allow_shell=True"}
            external_results[v_name] = res_entry
            checks[f"external_verifier:{v_name}"] = res_entry
            all_ok = False
            continue

        try:
            proc = subprocess.run(v_argv, shell=use_sh, cwd=root, env=verifier_environment(), capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            result = {"ok": False, "returncode": -1, "error": type(exc).__name__}
            external_results[v_name] = result
            checks[f"external_verifier:{v_name}"] = result
            all_ok = False
            continue
        receipt = parse_verifier_receipt(proc.stdout)
        if receipt is not None:
            v_ok = (proc.returncode == 0) and (receipt["verdict"] == "PASS")
            res_entry = {"ok": v_ok, "returncode": proc.returncode, "receipt": receipt}
        else:
            v_ok = proc.returncode == 0
            res_entry = {
                "ok": v_ok,
                "returncode": proc.returncode,
                "receipt": None,
                "output": (proc.stdout + proc.stderr).strip()[-500:],
            }
        external_results[v_name] = res_entry
        checks[f"external_verifier:{v_name}"] = res_entry
        if not v_ok:
            all_ok = False

    # Build effective completed checks from explicit callers + passing external verifiers + passing check_cmd
    # Ordinary mode accepts declared evidence for compatibility. Strict mode
    # requires a successful command or verifier in this verification context.
    effective_completed = []
    if check_cmd and cmd_info.get("ok") and not cmd_info.get("skipped"):
        effective_completed.append("check_cmd")
    for ev_name, ev_res in external_results.items():
        if ev_res.get("ok"):
            effective_completed.append(ev_name)
    effective_completed = sorted(set(str(c).strip() for c in effective_completed if str(c).strip()))

    checks["check_sources"] = {"observed": effective_completed, "declared": list(completed_checks or [])}
    if not strict_integrity:
        effective_completed = sorted(set(effective_completed).union(completed_checks or []))

    # R02 acceptance contract integrity hook (active when .b2b/acceptance_contract.json exists)
    if os.path.isfile(contract_file) or strict_integrity:
        try:
            from verify_integrity import evaluate_verification_integrity
            integrity_info = evaluate_verification_integrity(
                root,
                completed_checks=effective_completed,
                authorized_amendment=authorized_amendment,
                strict=strict_integrity,
            )
            checks["integrity_guard"] = integrity_info
            if not integrity_info.get("ok", True) or integrity_info.get("hard_blocks"):
                all_ok = False
        except Exception as exc:
            checks["integrity_guard"] = {"ok": False, "error": str(exc)[:120]}
            all_ok = False

    # Bind the review to all declared artifacts, including unlisted required
    # deliverables and protected tests. Plain file-only inputs keep their digest.
    art_sha = hashlib.sha256(json.dumps({**observed, **file_hashes}, sort_keys=True).encode()).hexdigest()

    # R03 independent review gate hook (active when .b2b/independent_reviews.jsonl exists or strict_review=True)
    if os.path.isfile(reviews_file) or strict_review:
        try:
            from independent_review import evaluate_review_gate
            review_info = evaluate_review_gate(
                root,
                brick_id,
                art_sha,
                strict=strict_review,
                allow_risk_acceptance=allow_risk_acceptance,
            )
            checks["review_gate"] = review_info
            if not review_info.get("ok", True):
                all_ok = False
        except Exception as exc:
            checks["review_gate"] = {"ok": False, "status": "ERROR", "error": str(exc)[:120]}
            all_ok = False

    # Three-stage Charter Index Bundle gate hook (active when .b2b/active_charter_index.json exists)
    if not enforce_charter and os.path.isfile(charter_ptr_file):
        checks["charter_gate"] = {"commit_allowed": False, "error": "ACTIVE_CHARTER_REQUIRED"}
        all_ok = False
    elif os.path.isfile(charter_ptr_file):
        try:
            from charter_bundle import enforce_charter_gates
            charter_info = enforce_charter_gates(
                root,
                changed_files=list(target_files),
                completed_checks=effective_completed,
                authorized_amendment=authorized_amendment,
                turn_id=charter_turn_id,
            )
            checks["charter_gate"] = charter_info
            if not charter_info.get("commit_allowed", False):
                all_ok = False
        except Exception as exc:
            checks["charter_gate"] = {"ok": False, "commit_allowed": False, "error": str(exc)[:120]}
            all_ok = False

    ev_id = "EV-" + attempt
    record = {
        "evidence_id": ev_id,
        "brick_id": brick_id,
        "verifier_version": VERIFIER_VERSION,
        "origin_sha256": origin_sha256 or "",
        "input_hash": input_hash,
        "cache_hit": bool(hit),
        "artifact_sha256": art_sha,
        "policy": {"strict_review": strict_review, "strict_integrity": strict_integrity},
        "elapsed_sec": round(time.time() - t0, 4),
        "verdict": "VERIFIED" if all_ok else "REJECTED",
        "commit_allowed": all_ok,
        "file_hashes": file_hashes,
        "checks": checks,
        "check_cmd": check_cmd or "",
        "cmd_result": cmd_info,
        "external_verifiers": external_results,
    }
    ev_path = os.path.join(ev_dir, f"{ev_id}.json")
    with gate_state.gate_lock(root):
        latest = gate_state.receipt_path(root, brick_id)
        current = json.loads(latest.read_text(encoding="utf-8"))["attempt"] == attempt
        if all_ok:
            try:
                stable = (current and gate_state.snapshot(root, brick_id, paths)[0] == snapshot_sha
                          and all(observed.get(k) == h for k, h in file_hashes.items()))
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
                stable = False
            if not stable:
                checks["input_snapshot"] = {"ok": False, "error": "INPUT_CHANGED_OR_SUPERSEDED"}
                record.update(verdict="REJECTED", commit_allowed=False)
        gate_state.atomic_json(ev_path, record)
        if current:
            if record["commit_allowed"]:
                gate_state.atomic_json(cache_path, record)
            else:
                # A failed forced rerun supersedes an older successful run.
                Path(cache_path).unlink(missing_ok=True)
            gate_state.atomic_json(latest, {
                "attempt": attempt, "brick_id": brick_id, "snapshot": snapshot_sha,
                "paths": paths, "commit_allowed": record["commit_allowed"],
                "evidence_id": ev_id, "evidence_digest": gate_state.digest(latest.parent / (ev_id + ".json")),
                "input_hash": input_hash,
            })
    return record
