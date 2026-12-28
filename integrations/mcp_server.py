#!/usr/bin/env python3
"""Zero-dependency MCP (Model Context Protocol) stdio server for brick-by-brick Track B.

Implements JSON-RPC 2.0 over newline-delimited stdio using Python 3 stdlib only.
Exposes 15 tools across the 5-layer Long-Horizon & Large-I/O Execution Scheduler:
ledger, DAG scheduler (single & optional swarm-wave), TTL leases, mechanical state
projection, GATE_POLICY, anti-tamper verification with caching, Time-Travel recovery,
scoped handoffs, resumable Large-I/O chunking/Map-Reduce, and budget admission control.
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
from io_chunker import (  # noqa: E402
    check_budget_admission,
    commit_chunk_output,
    next_chunk,
    reduce_outputs,
    slice_input,
)
from ledger_runtime import LedgerRuntime  # noqa: E402
from recovery_engine import recover_project, save_brick_checkpoint  # noqa: E402
from scheduler import claim_brick, plan_next, project_state_markdown  # noqa: E402
from verify_gate import verify_brick  # noqa: E402

SERVER_NAME = "brick-by-brick-mcp"
SERVER_VERSION = "2.4.0"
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
                "interrupt_before": {"type": "array", "items": {"type": "string"}},
                "approved": {"type": "boolean", "default": False},
            },
            "required": ["project_root", "brick_id", "from_state", "to_state"],
        },
    },
    {
        "name": "b2b_verify",
        "description": "Verify brick files with path-boundary enforcement, anti-tamper protected_hashes lock, owned_paths check, and input_hash caching.",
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
                "owned_paths": {"type": "array", "items": {"type": "string"}},
                "protected_hashes": {"type": "object"},
            },
            "required": ["project_root", "brick_id", "files"],
        },
    },
    {
        "name": "b2b_checkpoint",
        "description": "Save a named brick-level checkpoint snapshot of release/ for Time-Travel recovery.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_root": {"type": "string"}, "brick_id": {"type": "string"}},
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
    {
        "name": "b2b_plan_next",
        "description": "Compute next brick (mode='single') or conflict-free parallel wave (mode='wave') using DAG critical-path + unblock scoring.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "mode": {"type": "string", "enum": ["single", "wave"]},
                "max_parallel": {"type": "integer"},
                "auto_handoff": {"type": "boolean", "default": False},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_claim",
        "description": "Claim an advisory TTL lease on a brick's owned_paths in the ledger to prevent concurrent write collisions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "brick_id": {"type": "string"},
                "worker_id": {"type": "string"},
                "ttl_sec": {"type": "integer", "default": 1800},
            },
            "required": ["project_root", "brick_id", "worker_id"],
        },
    },
    {
        "name": "b2b_project_state",
        "description": "Mechanically project .b2b/B2B_STATE.projected.md from ledger and DAG plan without LLM summarization drift.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_root": {"type": "string"}},
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_io_slice",
        "description": "Slice a large input file along logical boundaries into resumable chunks backed by io_manifest.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "source_path": {"type": "string"},
                "manifest_id": {"type": "string"},
                "max_chars": {"type": "integer", "default": 8000},
                "overlap_chars": {"type": "integer", "default": 200},
            },
            "required": ["project_root", "source_path", "manifest_id"],
        },
    },
    {
        "name": "b2b_io_next",
        "description": "Fetch pointer metadata for the next PENDING chunk in an io_manifest.json resumable cursor.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_root": {"type": "string"}, "manifest_id": {"type": "string"}},
            "required": ["project_root", "manifest_id"],
        },
    },
    {
        "name": "b2b_io_commit",
        "description": "Commit processed output for one chunk, verify SHA-256, advance cursor watermark, and log to ledger.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "manifest_id": {"type": "string"},
                "chunk_id": {"type": "string"},
                "output_content": {"type": "string"},
                "output_file": {"type": "string"},
                "idempotency_key": {"type": "string"},
            },
            "required": ["project_root", "manifest_id", "chunk_id"],
        },
    },
    {
        "name": "b2b_io_reduce",
        "description": "Fail-Closed Map-Reduce assembly of verified chunk outputs into a single target artifact.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "manifest_id": {"type": "string"},
                "target_output_path": {"type": "string"},
                "separator": {"type": "string", "default": "\n\n"},
            },
            "required": ["project_root", "manifest_id", "target_output_path"],
        },
    },
    {
        "name": "b2b_budget_check",
        "description": "In-flight Budget-as-Control admission & backpressure check (ADMIT / BACKPRESSURE_WARN / REJECT_OVER_BUDGET).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "planned_bytes": {"type": "integer", "default": 0},
                "planned_retries": {"type": "integer", "default": 0},
                "max_bytes": {"type": "integer", "default": 200000},
                "max_retries": {"type": "integer", "default": 5},
            },
            "required": ["project_root"],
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
            protected_hashes=args.get("protected_hashes"),
            owned_paths=args.get("owned_paths"),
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
    if name == "b2b_plan_next":
        return plan_next(
            args["project_root"],
            mode=args.get("mode"),
            max_parallel=args.get("max_parallel"),
            auto_handoff=bool(args.get("auto_handoff", False)),
        )
    if name == "b2b_claim":
        return claim_brick(
            args["project_root"],
            args["brick_id"],
            args["worker_id"],
            ttl_sec=int(args.get("ttl_sec", 1800)),
        )
    if name == "b2b_project_state":
        return project_state_markdown(args["project_root"])
    if name == "b2b_io_slice":
        return slice_input(
            args["project_root"],
            args["source_path"],
            args["manifest_id"],
            max_chars=int(args.get("max_chars", 8000)),
            overlap_chars=int(args.get("overlap_chars", 200)),
        )
    if name == "b2b_io_next":
        return next_chunk(args["project_root"], args["manifest_id"])
    if name == "b2b_io_commit":
        return commit_chunk_output(
            args["project_root"],
            args["manifest_id"],
            args["chunk_id"],
            output_content=args.get("output_content"),
            output_file=args.get("output_file"),
            idempotency_key=args.get("idempotency_key"),
        )
    if name == "b2b_io_reduce":
        return reduce_outputs(
            args["project_root"],
            args["manifest_id"],
            args["target_output_path"],
            separator=args.get("separator", "\n\n"),
        )
    if name == "b2b_budget_check":
        return check_budget_admission(
            args["project_root"],
            planned_bytes=int(args.get("planned_bytes", 0)),
            planned_retries=int(args.get("planned_retries", 0)),
            max_bytes=int(args.get("max_bytes", 200000)),
            max_retries=int(args.get("max_retries", 5)),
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
