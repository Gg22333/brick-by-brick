#!/usr/bin/env python3
"""Zero-dependency MCP (Model Context Protocol) stdio server for brick-by-brick Track B.

Implements JSON-RPC 2.0 over newline-delimited stdio using Python 3 stdlib only.
Exposes Track B ledger, state transitions, GATE_POLICY, verification with
content-addressed caching, brick-level checkpoints, Fail-Closed Time-Travel
recovery, and scoped downstream handoffs as native MCP tools.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from context_gateway import build_handoff_package  # noqa: E402
from ledger_runtime import LedgerRuntime  # noqa: E402
from recovery_engine import recover_project, save_brick_checkpoint  # noqa: E402
from verify_gate import verify_brick  # noqa: E402

SERVER_NAME = "brick-by-brick-mcp"
SERVER_VERSION = "2.2.0"
PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "b2b_status",
        "description": "Inspect read-only brick-by-brick ledger integrity, projection consistency, event count, and latest brick state.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string", "description": "Absolute or relative path to the project root."}
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_event",
        "description": "Append an audited event to the hash-chained .b2b/events.jsonl ledger with optional idempotency_key.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "event_type": {"type": "string"},
                "brick_id": {"type": "string", "default": "T01"},
                "state_from": {"type": "string", "default": ""},
                "state_to": {"type": "string", "default": ""},
                "idempotency_key": {"type": "string"},
                "payload": {"type": "object"},
            },
            "required": ["project_root", "event_type"],
        },
    },
    {
        "name": "b2b_transition",
        "description": "Transition a brick state with guard validation, optional idempotency_key, and GATE_POLICY human approval gate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "brick_id": {"type": "string"},
                "from_state": {"type": "string"},
                "to_state": {"type": "string"},
                "idempotency_key": {"type": "string"},
                "interrupt_before": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of target states or brick IDs requiring explicit human approval.",
                },
                "approved": {"type": "boolean", "default": False},
            },
            "required": ["project_root", "brick_id", "from_state", "to_state"],
        },
    },
    {
        "name": "b2b_verify",
        "description": "Verify brick files with path-boundary enforcement, optional forbid_regex/check_cmd, and content-addressed input_hash caching.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "brick_id": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
                "forbid_regex": {"type": "string"},
                "check_cmd": {"type": "string"},
                "allow_shell": {"type": "boolean", "default": False},
                "origin_sha256": {"type": "string"},
                "no_cache": {"type": "boolean", "default": False},
            },
            "required": ["project_root", "brick_id", "files"],
        },
    },
    {
        "name": "b2b_checkpoint",
        "description": "Save a named brick-level checkpoint snapshot of release/ for Time-Travel recovery.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "brick_id": {"type": "string"},
            },
            "required": ["project_root", "brick_id"],
        },
    },
    {
        "name": "b2b_recover",
        "description": "Run Fail-Closed ledger audit and optional atomic rollback (latest or target_brick Time-Travel).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "expected_origin_sha256": {"type": "string"},
                "apply_rollback": {"type": "boolean", "default": False},
                "target_brick": {"type": "string"},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_handoff",
        "description": "Build a scoped, budget-capped downstream handoff package (.b2b/contexts/handoff_<ID>.json).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "next_brick_id": {"type": "string"},
                "dep_bricks": {"type": "array", "items": {"type": "string"}},
                "max_chars": {"type": "integer", "default": 4000},
            },
            "required": ["project_root", "next_brick_id"],
        },
    },
]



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


def _tool_status(args: dict[str, Any]) -> dict[str, Any]:
    root = args["project_root"]
    events_path = os.path.join(root, ".b2b", "events.jsonl")
    if not os.path.exists(events_path):
        return {
            "initialized": False,
            "project_root": os.path.abspath(root),
            "event_count": 0,
            "chain_ok": True,
            "projection_consistent": True,
            "latest_event": None,
        }
    rt = LedgerRuntime(root, auto_reconcile=False)
    chain_ok, _verified_count, chain_err = rt.verify_chain()
    events = _read_events_jsonl(rt.events_path)
    proj_ok = rt.projection_consistent() if chain_ok else False
    latest = events[-1] if events else None
    return {
        "initialized": True,
        "project_root": os.path.abspath(root),
        "event_count": len(events),
        "chain_ok": chain_ok,
        "chain_error": chain_err,
        "projection_consistent": proj_ok,
        "latest_event": latest,
    }


def dispatch_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "b2b_status":
        return _tool_status(args)
    if name == "b2b_event":
        rt = LedgerRuntime(args["project_root"])
        return rt.append_event(
            args["event_type"],
            brick_id=args.get("brick_id", "T01"),
            state_from=args.get("state_from", ""),
            state_to=args.get("state_to", ""),
            payload=args.get("payload"),
            idempotency_key=args.get("idempotency_key"),
        )
    if name == "b2b_transition":
        rt = LedgerRuntime(args["project_root"])
        interrupt_before = args.get("interrupt_before")
        gate_policy = {"interrupt_before": interrupt_before} if interrupt_before else None
        return rt.transition(
            args["brick_id"],
            args["from_state"],
            args["to_state"],
            idempotency_key=args.get("idempotency_key"),
            gate_policy=gate_policy,
            approved=bool(args.get("approved", False)),
        )
    if name == "b2b_verify":
        no_cache = bool(args.get("no_cache", False))
        return verify_brick(
            args["project_root"],
            args["brick_id"],
            args["files"],
            forbid_regex=args.get("forbid_regex"),
            check_cmd=args.get("check_cmd"),
            allow_shell=bool(args.get("allow_shell", False)),
            origin_sha256=args.get("origin_sha256"),
            use_cache=not no_cache,
            force=no_cache,
        )
    if name == "b2b_checkpoint":
        return save_brick_checkpoint(args["project_root"], args["brick_id"])
    if name == "b2b_recover":
        return recover_project(
            args["project_root"],
            expected_origin_sha256=args.get("expected_origin_sha256"),
            apply_rollback=bool(args.get("apply_rollback", False)),
            target_brick=args.get("target_brick"),
        )
    if name == "b2b_handoff":
        return build_handoff_package(
            args["project_root"],
            args["next_brick_id"],
            dep_bricks=args.get("dep_bricks"),
            max_chars=int(args.get("max_chars", 4000)),
        )
    raise KeyError(f"Unknown tool: {name}")


def handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    req_id = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}

    if method.startswith("notifications/"):
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}
        try:
            data = dispatch_tool(tool_name, tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                    "isError": False,
                },
            }
        except KeyError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(exc)},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio(stdin=None, stdout=None) -> int:
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out_stream.flush()
            continue

        resp = handle_request(req)
        if resp is not None:
            out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out_stream.flush()
    return 0


if __name__ == "__main__":
    sys.exit(serve_stdio())
