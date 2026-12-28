import hashlib
import json
import os
import re
import subprocess
import time

VERIFIER_VERSION = "b2b-verify-gate-2.2.0"


def _safe_resolve(root, rel):
    real_root = os.path.realpath(root)
    target = os.path.realpath(os.path.join(real_root, rel))
    if os.path.commonpath([real_root, target]) != real_root:
        raise ValueError(f"Path escapes project root: {rel}")
    return target


def _compute_input_hash(origin_sha256, file_hashes, forbid_regex, check_cmd, allow_shell):
    payload = {
        "verifier_version": VERIFIER_VERSION,
        "origin_sha256": origin_sha256 or "",
        "file_hashes": file_hashes,
        "forbid_regex": forbid_regex or "",
        "check_cmd": list(check_cmd) if isinstance(check_cmd, (list, tuple)) else (check_cmd or ""),
        "allow_shell": bool(allow_shell),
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

    for rel in target_files:
        try:
            p = _safe_resolve(root, rel)
        except ValueError as e:
            checks[f"path_boundary:{rel}"] = {"error": str(e), "ok": False}
            all_ok = False
            continue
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

    input_hash = _compute_input_hash(origin_sha256, file_hashes, forbid_regex, check_cmd, allow_shell)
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
            proc = subprocess.run(argv, shell=use_shell, cwd=root, capture_output=True, text=True, timeout=60)
            out = (proc.stdout + proc.stderr).strip()[-1000:]
            cmd_info = {
                "skipped": False,
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "output": out,
            }
            if proc.returncode != 0:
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
    }
    ev_path = os.path.join(ev_dir, f"{ev_id}.json")
    with open(ev_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(record, f, indent=2, ensure_ascii=False)

    if all_ok:
        tmp_cache = f"{cache_path}.tmp.{os.getpid()}"
        with open(tmp_cache, "w", encoding="utf-8", newline="\n") as f:
            json.dump(record, f, indent=2, ensure_ascii=False)
        os.replace(tmp_cache, cache_path)

    return record
