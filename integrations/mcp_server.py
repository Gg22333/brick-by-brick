#!/usr/bin/env python3
"""Zero-dependency MCP (Model Context Protocol) stdio server for brick-by-brick Track B.

Implements JSON-RPC 2.0 over newline-delimited stdio using Python 3 stdlib only.
Exposes 39 tools across the 5-layer Long-Horizon & Large-I/O Execution Scheduler:
project initializer, ledger, DAG scheduler (single/wave, circuit-breaker fallback,
cache pruning, dynamic brick splitting), TTL leases, wave merge gate, mechanical state
projection, offline HTML dashboard exporter, risk-tiered GATE_POLICY, anti-tamper &
external-verifier receipt verification, Time-Travel recovery, scoped handoffs,
multi-format Large-I/O chunking/Map-Reduce, and byte/retry/token/cost budget control.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from context_gateway import build_handoff_package  # noqa: E402
from dashboard_export import export_dashboard  # noqa: E402
from io_chunker import (  # noqa: E402
    check_budget_admission,
    commit_chunk_output,
    next_chunk,
    reduce_outputs,
    slice_input,
)
from ledger_runtime import LedgerRuntime  # noqa: E402
from memory_engine import StdlibMemoryBackend
from routing_advisor import recommend_brick_model_tier
from semantic_contract import capture_contract_baseline, detect_semantic_conflicts
from snapshot_backend import evaluate_optimistic_policy, get_snapshot_backend
from open_archive import export_open_archive, import_open_archive, inspect_open_archive
from host_adapters import generate_host_adapters, list_supported_hosts
from replay_engine import compare_replay_with_state, export_replay_report, replay_ledger
from recipes import apply_recipe, get_recipe, list_recipes
from profile_config import load_profile_config
from project_init import adopt_project, emit_agents_md, init_project  # noqa: E402
from recovery_engine import recover_project, save_brick_checkpoint  # noqa: E402
from scheduler import (  # noqa: E402
    audit_goal_horizon,
    build_partial_delivery_report,
    claim_brick,
    delta_replan_on_amend,
    extend_horizon,
    merge_wave,
    plan_next,
    project_state_markdown,
    replan_split_brick,
)
from verify_gate import verify_brick  # noqa: E402

SERVER_NAME = "brick-by-brick-mcp"
SERVER_VERSION = "5.0.0"
PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "b2b_init",
        "description": "Auto-detect project stack and initialize .b2b/B2B_ORIGIN.md, .b2b/plan.json, ledger, and optional IDE hook templates.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "project_name": {"type": "string"},
                "execution_mode": {"type": "string", "enum": ["single", "wave"], "default": "single"},
                "install_hooks": {"type": "boolean", "default": False},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["project_root"],
        },
    },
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
        "description": "Transition a brick state with guard validation, optional idempotency_key, and risk-tiered GATE_POLICY human approval gate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "brick_id": {"type": "string"},
                "from_state": {"type": "string"},
                "to_state": {"type": "string"},
                "idempotency_key": {"type": "string"},
                "interrupt_before": {"type": "array", "items": {"type": "string"}},
                "gate_policy": {"type": "object"},
                "change_stats": {"type": "object"},
                "approved": {"type": "boolean", "default": False},
            },
            "required": ["project_root", "brick_id", "from_state", "to_state"],
        },
    },
    {
        "name": "b2b_verify",
        "description": "Verify brick files with path-boundary enforcement, anti-tamper protected_hashes lock, external verifier JSON receipts, owned_paths check, and input_hash caching.",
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
                "external_verifiers": {"type": "array", "items": {"type": "object"}},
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
        "description": "Compute next brick (mode='single') or conflict-free parallel wave (mode='wave') with circuit-breaker fallback & incremental cache pruning.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "mode": {"type": "string", "enum": ["single", "wave"]},
                "max_parallel": {"type": "integer"},
                "auto_handoff": {"type": "boolean", "default": False},
                "prune_cached": {"type": "boolean", "default": True},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_replan_split",
        "description": "Dynamically split an oversized/over-budget brick in .b2b/plan.json into sub-bricks while preserving deps and owned_paths.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "brick_id": {"type": "string"},
                "sub_bricks": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["project_root", "brick_id", "sub_bricks"],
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
        "name": "b2b_merge_wave",
        "description": "Run Wave-Level Integration Merge Gate: verify wave bricks + integration checks -> save ckpt_<wave_id>.zip or Fail-Closed Time-Travel rollback.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "wave_id": {"type": "string"},
                "brick_ids": {"type": "array", "items": {"type": "string"}},
                "integration_cmd": {"type": ["string", "array"]},
                "allow_shell": {"type": "boolean", "default": False},
                "origin_sha256": {"type": "string"},
                "rollback_to_brick": {"type": "string"},
                "run_pre_end_check": {"type": "boolean", "default": False},
            },
            "required": ["project_root", "wave_id", "brick_ids"],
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
        "name": "b2b_export_dashboard",
        "description": "Export a zero-dependency offline single-file HTML status dashboard (.b2b/dashboard.html) with dark/light theme toggle.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "output_path": {"type": "string"},
                "title": {"type": "string"},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_io_slice",
        "description": "Slice a large input file (auto/text/jsonl/csv/log) along logical/record boundaries into resumable chunks backed by io_manifest.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "source_path": {"type": "string"},
                "manifest_id": {"type": "string"},
                "max_chars": {"type": "integer", "default": 8000},
                "overlap_chars": {"type": "integer", "default": 200},
                "mode": {"type": "string", "enum": ["auto", "text", "jsonl", "csv", "log"], "default": "auto"},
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
        "description": "In-flight Budget-as-Control admission & backpressure check across bytes, retries, tokens, and cost_usd.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "planned_bytes": {"type": "integer", "default": 0},
                "planned_retries": {"type": "integer", "default": 0},
                "max_bytes": {"type": "integer", "default": 200000},
                "max_retries": {"type": "integer", "default": 5},
                "planned_tokens": {"type": "integer", "default": 0},
                "max_tokens": {"type": "integer"},
                "planned_cost_usd": {"type": "number", "default": 0.0},
                "max_cost_usd": {"type": "number"},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_adopt",
        "description": "Mid-flight takeover: adopt an existing in-progress workspace into brick-by-brick without losing progress.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "project_name": {"type": "string"},
                "goal_summary": {"type": "string"},
                "execution_mode": {"type": "string", "enum": ["single", "wave"]},
                "profile": {"type": "string", "enum": ["lite", "standard", "pro"]},
                "module_overrides": {"type": "object"},
                "emit_agents_md": {"type": "boolean"},
                "force": {"type": "boolean"},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_delta_replan",
        "description": "Selective DAG invalidation after [B2B:ORIGIN:AMEND]: invalidates only changed bricks and downstream dependents while preserving unaffected commits.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "changed_brick_ids": {"type": "array", "items": {"type": "string"}},
                "reason": {"type": "string"},
                "new_origin_sha256": {"type": "string"},
            },
            "required": ["project_root", "changed_brick_ids"],
        },
    },
    {
        "name": "b2b_emit_agents_md",
        "description": "Generate a cross-host AGENTS.md file (Claude Code, Cursor, Codex CLI, Gemini CLI).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "project_name": {"type": "string"},
                "profile": {"type": "string", "enum": ["lite", "standard", "pro"]},
                "force": {"type": "boolean"},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_get_profile_config",
        "description": "Read active Lite/Standard/Pro modular profile configuration and resolved fallbacks from .b2b/config.json.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_root": {"type": "string"}},
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_mem_write_fact",
        "description": "Mode C: write a bi-temporal fact with 3-tier epistemic gate (CONFIRMED/INFERRED/HYPOTHETICAL) and automatic anti-contradiction & cascade invalidation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "subject": {"type": "string"},
                "predicate": {"type": "string"},
                "value": {"type": "string"},
                "tier": {"type": "string", "enum": ["CONFIRMED", "INFERRED", "HYPOTHETICAL"]},
                "source_turn": {"type": "integer"},
                "keywords": {"type": "array", "items": {"type": "string"}},
                "tags": {"type": "array", "items": {"type": "string"}},
                "links": {"type": "array", "items": {"type": "string"}},
                "inclusion_group": {"type": "string"},
                "priority": {"type": "integer"},
                "derived_from": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["project_root", "subject", "predicate", "value"],
        },
    },
    {
        "name": "b2b_mem_retrieve",
        "description": "Mode C: zero-embedding BM25 + entity alias + ACT-R recency + A-MEM 1-hop associative retrieval with scan_depth, inclusion_group mutual exclusion, and char budget.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "recent_messages": {"type": "array", "items": {"type": "string"}},
                "scan_depth": {"type": "integer"},
                "max_items": {"type": "integer"},
                "max_chars": {"type": "integer"},
                "expand_1hop": {"type": "boolean"},
                "current_turn": {"type": "integer"},
            },
            "required": ["project_root", "recent_messages"],
        },
    },
    {
        "name": "b2b_mem_thread",
        "description": "Mode C: manage dynamic session blackboard and push/pop topic thread stack.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "action": {"type": "string", "enum": ["push", "pop", "show"]},
                "topic": {"type": "string"},
                "anchor_summary": {"type": "string"},
                "turn_num": {"type": "integer"},
            },
            "required": ["project_root", "action"],
        },
    },
    {
        "name": "b2b_mem_record_lesson",
        "description": "Mode C: record a verified cross-task lesson to .b2b/lessons.md (auto-redacted and deduplicated).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "rule": {"type": "string"},
                "context": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["project_root", "rule"],
        },
    },
    {
        "name": "b2b_mem_reanchor",
        "description": "Mode C: evaluate deterministic re-anchor triggers (interval/correction/post-compaction) and render bounded Author's Note anchor block.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "recent_messages": {"type": "array", "items": {"type": "string"}},
                "turn_num": {"type": "integer"},
                "reanchor_interval": {"type": "integer"},
                "correction_detected": {"type": "boolean"},
                "post_compaction": {"type": "boolean"},
                "max_chars": {"type": "integer"},
            },
            "required": ["project_root", "recent_messages", "turn_num"],
        },
    },
    {
        "name": "b2b_snapshot",
        "description": "Evaluate optimistic execution policy and create/restore/list rollback snapshot capsules (Lite ZIP or Heavy Git-aware).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "action": {"type": "string", "enum": ["policy", "create", "restore", "list"]},
                "label": {"type": "string"},
                "snapshot_id": {"type": "string"},
                "prefer_heavy": {"type": "boolean"},
                "action_kind": {"type": "string"},
                "changed_lines": {"type": "integer"},
                "irreversible": {"type": "boolean"},
            },
            "required": ["project_root", "action"],
        },
    },
    {
        "name": "b2b_semantic_check",
        "description": "Capture exported symbol contract baseline or detect breaking cross-file semantic conflicts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "action": {"type": "string", "enum": ["baseline", "detect"]},
                "files": {"type": "array", "items": {"type": "string"}},
                "baseline": {"type": "object"},
            },
            "required": ["project_root", "action"],
        },
    },
    {
        "name": "b2b_route_brick",
        "description": "Recommend model tier (fast/standard/reasoning) for a brick based on complexity, retries, merge wave, and budget ratio.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "brick": {"type": "object"},
                "retry_count": {"type": "integer"},
                "is_merge_wave": {"type": "boolean"},
                "budget_ratio": {"type": "number"},
            },
            "required": ["brick"],
        },
    },
    {
        "name": "b2b_archive_export",
        "description": "Export a portable, verifiable v3.0 Open Archive (.b2b-archive.zip) for cross-host handoff.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "output_zip_path": {"type": "string"},
                "source_host": {"type": "string"},
                "redact": {"type": "boolean"},
                "include_release": {"type": "boolean"},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_archive_import",
        "description": "Import or inspect a v3.0 Open Archive (.b2b-archive.zip) with SHA-256 and ledger verification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "archive_zip_path": {"type": "string"},
                "target_root": {"type": "string"},
                "target_host": {"type": "string"},
                "inspect_only": {"type": "boolean"},
            },
            "required": ["archive_zip_path"],
        },
    },
    {
        "name": "b2b_emit_hosts",
        "description": "Generate idempotent multi-host adapter configs (AGENTS.md, Claude Code, Cursor, Gemini CLI, Codex CLI, Copilot).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "hosts": {"type": "array", "items": {"type": "string"}},
                "project_name": {"type": "string"},
                "profile": {"type": "string"},
                "dry_run": {"type": "boolean"},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_replay",
        "description": "Deterministically replay .b2b/events.jsonl offline, check live-projection parity, or export REPLAY_REPORT.md.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "up_to_seq": {"type": "integer"},
                "compare_live": {"type": "boolean"},
                "write_report": {"type": "boolean"},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_recipe",
        "description": "List, inspect, or apply built-in v3.0 scenario recipes (large_refactor, batch_io_etl, long_research_report, fullstack_webapp_release, course_study_pack).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "get", "apply"]},
                "recipe_name": {"type": "string"},
                "project_root": {"type": "string"},
                "project_name": {"type": "string"},
                "overwrite": {"type": "boolean"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "b2b_partial_delivery",
        "description": "Graceful degradation: seal .b2b/PARTIAL_DELIVERY.md separating verified deliverable bricks from isolated incomplete bricks.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_goal_audit",
        "description": "Audit GOAL_WEIGHTS coverage, detect premature victory (HORIZON_INSUFFICIENT) and no-progress stalls, and propose deficit-ranked horizon extensions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "threshold": {"type": "number", "default": 0.8},
                "core_dim_min_weight": {"type": "number", "default": 0.2},
                "count_planned": {"type": "boolean", "default": False},
                "max_extensions": {"type": "integer", "default": 2},
                "no_progress_window": {"type": "integer", "default": 3},
                "record_event": {"type": "boolean", "default": True},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_extend_horizon",
        "description": "Extend plan.json horizon under EXTEND_HORIZON_GATE human approval and anti-scope-creep GOAL_WEIGHTS validation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "new_bricks": {"type": "array", "items": {"type": "object"}},
                "approved": {"type": "boolean", "default": False},
                "max_extensions": {"type": "integer", "default": 2},
                "threshold": {"type": "number", "default": 0.8},
                "core_dim_min_weight": {"type": "number", "default": 0.2},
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
    if name == "b2b_init":
        return init_project(
            args["project_root"],
            project_name=args.get("project_name"),
            execution_mode=args.get("execution_mode", "single"),
            install_hooks=bool(args.get("install_hooks", False)),
            force=bool(args.get("force", False)),
            profile=args.get("profile", "lite"),
            module_overrides=args.get("module_overrides"),
            emit_agents_md_flag=bool(args.get("emit_agents_md", False)),
        )
    if name == "b2b_adopt":
        return adopt_project(
            args["project_root"],
            project_name=args.get("project_name"),
            goal_summary=args.get("goal_summary", ""),
            execution_mode=args.get("execution_mode", "single"),
            profile=args.get("profile", "lite"),
            module_overrides=args.get("module_overrides"),
            emit_agents_md_flag=bool(args.get("emit_agents_md", False)),
            force=bool(args.get("force", False)),
        )
    if name == "b2b_delta_replan":
        return delta_replan_on_amend(
            args["project_root"],
            args["changed_brick_ids"],
            reason=args.get("reason", ""),
            new_origin_sha256=args.get("new_origin_sha256"),
        )
    if name == "b2b_emit_agents_md":
        return emit_agents_md(
            args["project_root"],
            project_name=args.get("project_name"),
            profile=args.get("profile", "lite"),
            force=bool(args.get("force", False)),
        )
    if name == "b2b_get_profile_config":
        return load_profile_config(args["project_root"])
    if name == "b2b_mem_write_fact":
        mem = StdlibMemoryBackend(args["project_root"])
        return mem.write_fact(
            args["subject"],
            args["predicate"],
            args["value"],
            tier=args.get("tier", "CONFIRMED"),
            source_turn=int(args.get("source_turn", 0)),
            keywords=args.get("keywords"),
            tags=args.get("tags"),
            links=args.get("links"),
            inclusion_group=args.get("inclusion_group"),
            priority=int(args.get("priority", 1)),
            derived_from=args.get("derived_from"),
        )
    if name == "b2b_mem_retrieve":
        mem = StdlibMemoryBackend(args["project_root"])
        return mem.retrieve(
            args["recent_messages"],
            scan_depth=int(args.get("scan_depth", 3)),
            max_items=int(args.get("max_items", 5)),
            max_chars=int(args.get("max_chars", 1500)),
            expand_1hop=bool(args.get("expand_1hop", True)),
            current_turn=args.get("current_turn"),
        )
    if name == "b2b_mem_thread":
        mem = StdlibMemoryBackend(args["project_root"])
        act = args.get("action", "show")
        if act == "push":
            return mem.push_thread(args.get("topic", ""), anchor_summary=args.get("anchor_summary", ""), turn_num=int(args.get("turn_num", 0)))
        if act == "pop":
            return mem.pop_thread()
        return mem.load_session_state()
    if name == "b2b_mem_record_lesson":
        mem = StdlibMemoryBackend(args["project_root"])
        return mem.record_lesson(args["rule"], context=args.get("context", ""), tags=args.get("tags"))
    if name == "b2b_mem_reanchor":
        mem = StdlibMemoryBackend(args["project_root"])
        return mem.render_near_end_anchor(
            args["recent_messages"],
            turn_num=int(args.get("turn_num", 0)),
            reanchor_interval=int(args.get("reanchor_interval", 8)),
            correction_detected=bool(args.get("correction_detected", False)),
            post_compaction=bool(args.get("post_compaction", False)),
            max_chars=int(args.get("max_chars", 1800)),
        )
    if name == "b2b_snapshot":
        act = args["action"]
        if act == "policy":
            return evaluate_optimistic_policy(
                args.get("action_kind", "local_edit"),
                changed_lines=int(args.get("changed_lines", 0)),
                irreversible=bool(args.get("irreversible", False)),
            )
        sb = get_snapshot_backend(args["project_root"], prefer_heavy=bool(args.get("prefer_heavy", False)))
        if act == "create":
            return sb.create_snapshot(args.get("label", "mcp"))
        if act == "restore":
            return sb.restore_snapshot(args["snapshot_id"])
        return {"snapshots": sb.list_snapshots()}
    if name == "b2b_semantic_check":
        if args["action"] == "baseline":
            return {"baseline": capture_contract_baseline(args["project_root"], args.get("files") or [])}
        return detect_semantic_conflicts(args["project_root"], args.get("baseline") or {}, rel_files=args.get("files"))
    if name == "b2b_route_brick":
        return recommend_brick_model_tier(
            args["brick"],
            retry_count=int(args.get("retry_count", 0)),
            is_merge_wave=bool(args.get("is_merge_wave", False)),
            budget_ratio=float(args.get("budget_ratio", 0.0)),
        )
    if name == "b2b_archive_export":
        return export_open_archive(
            args["project_root"],
            args.get("output_zip_path"),
            source_host=args.get("source_host", "generic"),
            redact=bool(args.get("redact", True)),
            include_release=bool(args.get("include_release", False)),
        )
    if name == "b2b_archive_import":
        if bool(args.get("inspect_only", False)):
            return inspect_open_archive(args["archive_zip_path"])
        return import_open_archive(
            args["archive_zip_path"],
            args["target_root"],
            target_host=args.get("target_host", "generic"),
        )
    if name == "b2b_emit_hosts":
        return generate_host_adapters(
            args["project_root"],
            hosts=args.get("hosts") or ("all",),
            project_name=args.get("project_name"),
            profile=args.get("profile", "standard"),
            dry_run=bool(args.get("dry_run", False)),
        )
    if name == "b2b_replay":
        if bool(args.get("write_report", False)):
            return export_replay_report(args["project_root"], up_to_seq=args.get("up_to_seq"))
        if bool(args.get("compare_live", False)):
            return compare_replay_with_state(args["project_root"])
        return replay_ledger(args["project_root"], up_to_seq=args.get("up_to_seq"))
    if name == "b2b_recipe":
        act = args["action"]
        if act == "list":
            return {"recipes": list_recipes()}
        if act == "get":
            return get_recipe(args["recipe_name"])
        return apply_recipe(
            args["project_root"],
            args["recipe_name"],
            project_name=args.get("project_name"),
            overwrite=bool(args.get("overwrite", False)),
        )
    if name == "b2b_partial_delivery":
        return build_partial_delivery_report(args["project_root"], reason=args.get("reason", "BUDGET_EXHAUSTED"))
    if name == "b2b_goal_audit":
        return audit_goal_horizon(
            args["project_root"],
            threshold=float(args.get("threshold", 0.80)),
            core_dim_min_weight=float(args.get("core_dim_min_weight", 0.20)),
            count_planned=bool(args.get("count_planned", False)),
            max_extensions=int(args.get("max_extensions", 2)),
            no_progress_window=int(args.get("no_progress_window", 3)),
            record_event=bool(args.get("record_event", True)),
        )
    if name == "b2b_extend_horizon":
        return extend_horizon(
            args["project_root"],
            new_bricks=args.get("new_bricks"),
            approved=bool(args.get("approved", False)),
            max_extensions=int(args.get("max_extensions", 2)),
            threshold=float(args.get("threshold", 0.80)),
            core_dim_min_weight=float(args.get("core_dim_min_weight", 0.20)),
        )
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
        gate_policy = dict(args.get("gate_policy") or {})
        if args.get("interrupt_before"):
            gate_policy["interrupt_before"] = args["interrupt_before"]
        return rt.transition(
            args["brick_id"],
            args["from_state"],
            args["to_state"],
            idempotency_key=args.get("idempotency_key"),
            gate_policy=gate_policy or None,
            approved=bool(args.get("approved", False)),
            change_stats=args.get("change_stats"),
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
            external_verifiers=args.get("external_verifiers"),
            test_baseline=args.get("test_baseline"),
            doc_rules=args.get("doc_rules"),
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
            prune_cached=bool(args.get("prune_cached", True)),
        )
    if name == "b2b_replan_split":
        return replan_split_brick(
            args["project_root"],
            args["brick_id"],
            args["sub_bricks"],
        )
    if name == "b2b_claim":
        return claim_brick(
            args["project_root"],
            args["brick_id"],
            args["worker_id"],
            ttl_sec=int(args.get("ttl_sec", 1800)),
        )
    if name == "b2b_merge_wave":
        return merge_wave(
            args["project_root"],
            args["wave_id"],
            args["brick_ids"],
            integration_cmd=args.get("integration_cmd"),
            allow_shell=bool(args.get("allow_shell", False)),
            origin_sha256=args.get("origin_sha256"),
            rollback_to_brick=args.get("rollback_to_brick"),
            run_pre_end_check=bool(args.get("run_pre_end_check", False)),
        )
    if name == "b2b_project_state":
        return project_state_markdown(args["project_root"])
    if name == "b2b_export_dashboard":
        return export_dashboard(
            args["project_root"],
            output_path=args.get("output_path"),
            title=args.get("title"),
        )
    if name == "b2b_io_slice":
        return slice_input(
            args["project_root"],
            args["source_path"],
            args["manifest_id"],
            max_chars=int(args.get("max_chars", 8000)),
            overlap_chars=int(args.get("overlap_chars", 200)),
            mode=args.get("mode", "auto"),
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
            planned_tokens=int(args.get("planned_tokens", 0)),
            max_tokens=args.get("max_tokens"),
            planned_cost_usd=float(args.get("planned_cost_usd", 0.0)),
            max_cost_usd=args.get("max_cost_usd"),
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


SUPPORTED_CONFIG_CLIENTS = (
    "cursor",
    "claude-desktop",
    "claude-code",
    "gemini-cli",
    "antigravity",
)


def render_mcp_client_config(
    client: str,
    *,
    use_uvx: bool = True,
    repo_root: str | None = None,
) -> dict[str, Any]:
    """Generate ready-to-paste MCP client configuration JSON for major AI hosts."""
    c = str(client or "").strip().lower()
    if c not in SUPPORTED_CONFIG_CLIENTS:
        raise ValueError(f"Unsupported client '{client}'. Choose one of: {', '.join(SUPPORTED_CONFIG_CLIENTS)}")

    if use_uvx:
        entry: dict[str, Any] = {
            "command": "uvx",
            "args": ["--from", "brick-by-brick", "b2b-mcp"],
        }
    else:
        root = os.path.abspath(repo_root or _REPO_ROOT)
        entry = {
            "command": "python3",
            "args": [os.path.join(root, "integrations", "mcp_server.py")],
        }

    if c in ("cursor", "claude-desktop", "claude-code", "gemini-cli", "antigravity"):
        return {
            "client": c,
            "server_name": "brick-by-brick",
            "version": SERVER_VERSION,
            "config": {
                "mcpServers": {
                    "brick-by-brick": entry,
                }
            },
        }
    return {"mcpServers": {"brick-by-brick": entry}}


def cli_main(argv: list[str] | None = None) -> int:
    """Entry point for `b2b-mcp` console script and direct CLI invocation."""
    parser = argparse.ArgumentParser(prog="b2b-mcp", description="brick-by-brick zero-dependency MCP stdio server")
    parser.add_argument(
        "--print-config",
        choices=list(SUPPORTED_CONFIG_CLIENTS),
        default=None,
        help="Print ready-to-paste MCP client config JSON and exit.",
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="With --print-config, emit direct local python3 path instead of uvx.",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print MCP server version and exit.",
    )
    args = parser.parse_args(argv)
    if args.version:
        print(f"{SERVER_NAME} {SERVER_VERSION}")
        return 0
    if args.print_config:
        cfg = render_mcp_client_config(args.print_config, use_uvx=not args.local)
        print(json.dumps(cfg["config"], indent=2, ensure_ascii=False))
        return 0
    return serve_stdio()


if __name__ == "__main__":
    sys.exit(cli_main())
