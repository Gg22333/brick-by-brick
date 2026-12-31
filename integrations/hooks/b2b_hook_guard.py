#!/usr/bin/env python3
"""Zero-dependency Agent Hook Guard for Claude Code, Cursor, and CLI harnesses.

Checks .b2b/ ledger integrity, active lock health, and real-time owned_paths / TTL lease
boundaries before tool execution or stop:
  - Exits 0 (allow) if the project does not use .b2b/ or passes all integrity & scope checks.
  - Exits 2 (block, Fail-Closed) if .b2b/events.jsonl hash chain is corrupted, an active
    foreign lock is held, or a pre-tool file edit violates active owned_paths / TTL leases.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
_SCRIPTS_DIR = os.path.join(_REPO_ROOT, "scripts")
for _p in (_RUNTIME_DIR, _SCRIPTS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from ledger_runtime import LedgerRuntime  # noqa: E402
from lock_guard import _pid_alive  # noqa: E402
from scheduler import _extract_ledger_brick_states, path_matches_pattern  # noqa: E402


def _read_stdin_payload() -> dict:
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _extract_target_file(payload: dict) -> str | None:
    if not isinstance(payload, dict):
        return None
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        for key in ("file_path", "path", "target_file", "TargetFile", "filename"):
            val = tool_input.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    for key in ("file_path", "path", "target_file"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _normalize_target_rel(project_root: str, target_file: str) -> str:
    real_root = os.path.realpath(os.path.abspath(project_root))
    if os.path.isabs(target_file):
        real_target = os.path.realpath(os.path.abspath(target_file))
        if os.path.splitdrive(real_root)[0].lower() != os.path.splitdrive(real_target)[0].lower():
            return "../__CROSS_DRIVE_ESCAPE__"
        rel = os.path.relpath(real_target, real_root)
    else:
        rel = target_file
    rel = rel.replace("\\", "/").strip()
    while rel.startswith("./"):
        rel = rel[2:]
    return rel


def _read_events_jsonl(events_path: str) -> list[dict]:
    if not os.path.exists(events_path):
        return []
    out = []
    with open(events_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def evaluate_guard(
    project_root: str,
    mode: str = "pre-tool",
    target_file: str | None = None,
    worker_id: str | None = None,
    brick_id: str | None = None,
    now_ts: float | None = None,
) -> tuple[int, dict]:
    b2b_dir = os.path.join(project_root, ".b2b")
    events_path = os.path.join(b2b_dir, "events.jsonl")
    if not os.path.isdir(b2b_dir) and not os.path.exists(events_path):
        return 0, {"decision": "allow", "reason": "no .b2b runtime active in project"}

    if os.path.exists(events_path):
        rt = LedgerRuntime(project_root, auto_reconcile=False)
        chain_ok, _verified_count, chain_err = rt.verify_chain()
        if not chain_ok:
            return 2, {
                "decision": "block",
                "reason": f"FAIL_CLOSED: .b2b/events.jsonl hash chain corrupted ({chain_err}). Run b2b_runtime.py recover before modifying files.",
            }
        events = _read_events_jsonl(rt.events_path)
        latest = events[-1] if events else None
    else:
        events = []
        latest = None

    if mode == "pre-tool":
        for lock_candidate in (
            os.path.join(project_root, ".b2b.lock"),
            os.path.join(b2b_dir, ".b2b.lock"),
        ):
            if os.path.exists(lock_candidate):
                try:
                    with open(lock_candidate, "r", encoding="utf-8") as f:
                        meta = json.loads(f.read())
                    pid = int(meta.get("pid", 0))
                    if pid and pid != os.getpid() and _pid_alive(pid):
                        return 2, {
                            "decision": "block",
                            "reason": f"ACTIVE_LOCK: {os.path.relpath(lock_candidate, project_root)} is held by live PID {pid}. Wait or resolve before editing.",
                        }
                except Exception:
                    return 2, {
                        "decision": "block",
                        "reason": f"DIRTY_LOCK: Unreadable lock file at {os.path.relpath(lock_candidate, project_root)}. Inspect and recover first.",
                    }

        # Real-time owned_paths & TTL lease enforcement
        if target_file and events:
            _states, _retries, active_leases = _extract_ledger_brick_states(events, now_ts=now_ts)
            if active_leases:
                rel_target = _normalize_target_rel(project_root, target_file)
                if rel_target.startswith("../") or rel_target == "..":
                    return 2, {
                        "decision": "block",
                        "reason": f"OWNED_PATH_VIOLATION: target '{target_file}' escapes project root while active brick leases exist.",
                    }

                if worker_id or brick_id:
                    own_leases = []
                    foreign_leases = []
                    for l_bid, lease in active_leases.items():
                        is_own = (brick_id and l_bid == brick_id) or (
                            worker_id and lease.get("worker_id") == worker_id
                        )
                        if is_own:
                            own_leases.append((l_bid, lease))
                        else:
                            foreign_leases.append((l_bid, lease))

                    # Block if target matches any foreign rw lease
                    for f_bid, f_lease in foreign_leases:
                        if f_lease.get("access", "rw") == "ro":
                            continue
                        f_paths = f_lease.get("owned_paths") or []
                        if any(path_matches_pattern(rel_target, p) for p in f_paths):
                            return 2, {
                                "decision": "block",
                                "reason": f"LEASE_CONFLICT: target '{rel_target}' is locked by brick {f_bid} (worker={f_lease.get('worker_id')}, owned_paths={f_paths}).",
                            }

                    # Block if caller has an active lease and target is outside its owned_paths
                    scoped_own = [
                        (o_bid, o_lease)
                        for o_bid, o_lease in own_leases
                        if (o_lease.get("owned_paths") or [])
                    ]
                    if scoped_own:
                        allowed_own = any(
                            path_matches_pattern(rel_target, p)
                            for _o_bid, o_lease in scoped_own
                            for p in (o_lease.get("owned_paths") or [])
                        )
                        if not allowed_own:
                            allowed_patterns = [p for _b, l in scoped_own for p in (l.get("owned_paths") or [])]
                            return 2, {
                                "decision": "block",
                                "reason": f"OWNED_PATH_VIOLATION: target '{rel_target}' is outside active owned_paths {allowed_patterns}.",
                            }
                else:
                    # Standard hook mode (only tool_input.file_path provided): target must fall inside an active rw lease
                    scoped_rw = [
                        (l_bid, lease)
                        for l_bid, lease in active_leases.items()
                        if lease.get("access", "rw") != "ro" and (lease.get("owned_paths") or [])
                    ]
                    if scoped_rw:
                        matched_any = any(
                            path_matches_pattern(rel_target, p)
                            for _l_bid, lease in scoped_rw
                            for p in (lease.get("owned_paths") or [])
                        )
                        if not matched_any:
                            all_patterns = [p for _b, l in scoped_rw for p in (l.get("owned_paths") or [])]
                            return 2, {
                                "decision": "block",
                                "reason": f"OWNED_PATH_VIOLATION: target '{rel_target}' is outside active brick owned_paths {all_patterns}.",
                            }

    summary = (
        f"b2b ledger verified ({len(events)} events; latest={latest['brick_id']}:{latest['event_type']})"
        if latest
        else "b2b directory verified (0 events)"
    )
    return 0, {"decision": "allow", "systemMessage": summary}


def main() -> int:
    parser = argparse.ArgumentParser(description="brick-by-brick Fail-Closed Agent Hook Guard")
    parser.add_argument("--project-root", default=None, help="Project root path (defaults to stdin cwd or OS cwd)")
    parser.add_argument("--mode", choices=["pre-tool", "stop"], default="pre-tool")
    parser.add_argument("--target-file", default=None, help="Target file path being edited (overrides stdin tool_input)")
    parser.add_argument("--worker-id", default=None, help="Optional caller worker_id for multi-agent lease checks")
    parser.add_argument("--brick-id", default=None, help="Optional caller brick_id for multi-agent lease checks")
    args = parser.parse_args()

    payload = _read_stdin_payload()
    root = args.project_root or payload.get("cwd") or os.getcwd()
    target_file = args.target_file or _extract_target_file(payload)
    worker_id = args.worker_id or payload.get("worker_id")
    brick_id = args.brick_id or payload.get("brick_id")
    code, result = evaluate_guard(
        root,
        mode=args.mode,
        target_file=target_file,
        worker_id=worker_id,
        brick_id=brick_id,
    )
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
