import ast
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import time

from ledger_runtime import win_safe_replace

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
        "forbid_regex": forbid_regex or "",
        "check_cmd": list(check_cmd) if isinstance(check_cmd, (list, tuple)) else (check_cmd or ""),
        "allow_shell": bool(allow_shell),
        "protected_hashes": dict(sorted((protected_hashes or {}).items())),
        "owned_paths": sorted(owned_paths or []),
        "external_verifiers": norm_ext,
        "test_baseline": dict(sorted((test_baseline or {}).items())),
        "doc_rules": doc_rules or {},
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
):
    t0 = time.time()
    checks = {}
    root = os.path.abspath(project_root)
    file_hashes = {}
    all_ok = True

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
    )
    ev_dir = os.path.join(root, ".b2b", "evidence")
    os.makedirs(ev_dir, exist_ok=True)
    cache_path = os.path.join(ev_dir, f"cache_{input_hash[:16]}.json")

    if all_ok and use_cache and (not force) and os.path.isfile(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if (
                cached.get("input_hash") == input_hash
                and cached.get("verdict") == "VERIFIED"
                and cached.get("commit_allowed") is True
            ):
                hit = dict(cached)
                hit["brick_id"] = brick_id
                hit["cache_hit"] = True
                hit["elapsed_sec"] = round(time.time() - t0, 4)
                return hit
        except Exception:
            pass

    cmd_info = {"skipped": True, "ok": True, "returncode": 0, "output": ""}
    if check_cmd:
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
    for ev_spec in external_verifiers or []:
        v_name = str(ev_spec.get("name", "external"))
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

    ev_id = "EV-" + hashlib.sha256(f"{brick_id}:{time.time()}:{json.dumps(file_hashes, sort_keys=True)}".encode()).hexdigest()[:12]
    record = {
        "evidence_id": ev_id,
        "brick_id": brick_id,
        "verifier_version": VERIFIER_VERSION,
        "origin_sha256": origin_sha256 or "",
        "input_hash": input_hash,
        "cache_hit": False,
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
    with open(ev_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(record, f, indent=2, ensure_ascii=False)

    if all_ok:
        tmp_cache = f"{cache_path}.tmp.{os.getpid()}"
        with open(tmp_cache, "w", encoding="utf-8", newline="\n") as f:
            json.dump(record, f, indent=2, ensure_ascii=False)
        win_safe_replace(tmp_cache, cache_path)

    return record
