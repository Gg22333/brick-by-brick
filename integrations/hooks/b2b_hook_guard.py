#!/usr/bin/env python3
"""Zero-dependency Agent Hook Guard for Claude Code, Cursor, and CLI harnesses.

Checks .b2b/ ledger integrity and active lock health before tool execution or stop.
- Exits 0 (allow) if the project does not use .b2b/ or passes all integrity checks.
- Exits 2 (block, Fail-Closed) if .b2b/events.jsonl hash chain is corrupted or
  an active foreign lock is held during a pre-tool write guard.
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


def evaluate_guard(project_root: str, mode: str = "pre-tool") -> tuple[int, dict]:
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
    args = parser.parse_args()

    payload = _read_stdin_payload()
    root = args.project_root or payload.get("cwd") or os.getcwd()
    code, result = evaluate_guard(root, mode=args.mode)
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
