#!/usr/bin/env python3
"""Zero-dependency MCP (Model Context Protocol) stdio server for brick-by-brick Track B.

Implements JSON-RPC 2.0 over newline-delimited stdio using Python 3 stdlib only.
Exposes 55 tools across the 5-layer Long-Horizon & Large-I/O Execution Scheduler:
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
import re
import sys
import time
from typing import Any

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from context_gateway import build_handoff_package  # noqa: E402
from dashboard_export import export_dashboard  # noqa: E402
from field_report import export_field_report, record_mcp_usage  # noqa: E402
from verify_integrity import register_acceptance_contract, evaluate_verification_integrity  # noqa: E402
from independent_review import build_review_packet, record_independent_review, record_risk_acceptance, evaluate_review_gate  # noqa: E402
from update_check import check_for_updates, get_passive_update_notice, set_auto_update_enabled  # noqa: E402
from skill_audit import audit_environment_and_skills  # noqa: E402
from charter_bundle import (  # noqa: E402
    enforce_charter_gates,
    issue_implementation_charter,
    submit_execution_plan,
    submit_project_plan,
)
from io_chunker import (  # noqa: E402
    check_budget_admission,
    commit_chunk_output,
    next_chunk,
    reduce_outputs,
    slice_input,
)
from ledger_runtime import LedgerRuntime  # noqa: E402
from memory_engine import StdlibMemoryBackend
from memory_separation import (
    GlobalMemoryStore,
    MemoryGateway,
    MemoryVerificationAuthority,
    TaskWorkspace,
)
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
SERVER_VERSION = "5.3.0"
PROTOCOL_VERSION = "2024-11-05"
TOOLSET_VERSION = "b2b-toolset-1.0"
ALLOWED_TOOLSETS = ("core", "full")
CORE_TOOL_NAMES: frozenset[str] = frozenset({
    "b2b_init",
    "b2b_status",
    "b2b_event",
    "b2b_transition",
    "b2b_verify",
    "b2b_verify_integrity",
    "b2b_checkpoint",
    "b2b_recover",
    "b2b_handoff",
    "b2b_memory_gateway_read",
    "b2b_export_report",
    "b2b_check_update",
    "b2b_review_gate",
})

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
                "verifier_id": {"type": "string", "description": "Server-registered check ID"},
                "origin_sha256": {"type": "string"},
                "no_cache": {"type": "boolean", "default": False},
                "owned_paths": {"type": "array", "items": {"type": "string"}},
                "protected_hashes": {"type": "object"},
                "external_verifiers": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
                "completed_checks": {"type": "array", "items": {"type": "string"}},
                "strict_integrity": {"type": "boolean", "default": False},
                "strict_review": {"type": "boolean", "default": False},
                "allow_risk_acceptance": {"type": "boolean", "default": True},
                "enforce_charter": {"type": "boolean", "default": True},
                "charter_turn_id": {"type": "integer"},
                "authorized_amendment": {"type": "boolean", "default": False},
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
                "memory_root": {"type": "string"},
                "task_id": {"type": "string"},
                "task_token": {"type": "string"},
                "memory_namespace": {"type": "string", "default": "global"},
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
                "memory_root": {"type": "string"},
                "task_id": {"type": "string"},
                "task_token": {"type": "string"},
                "memory_namespace": {"type": "string", "default": "global"},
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
                "integration_id": {"type": "string", "description": "Server-registered check ID"},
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
        "name": "b2b_export_report",
        "description": "Export a redacted, allowlist-only field-test report (.b2b/B2B_FIELD_REPORT.md) with zero source code, paths, prompts, memory text, or secrets.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "output_path": {"type": "string"},
                "task_category": {"type": "string"},
                "extended": {"type": "boolean", "default": False},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_lock_contract",
        "description": "R02: Lock SHA-256 hashes of protected test/verification files into .b2b/acceptance_contract.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "protected_files": {"type": "array", "items": {"type": "string"}},
                "required_checks": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["project_root", "protected_files"],
        },
    },
    {
        "name": "b2b_verify_integrity",
        "description": "R02: Evaluate acceptance contract integrity and secondary Python AST structural review signals.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "completed_checks": {"type": "array", "items": {"type": "string"}},
                "authorized_amendment": {"type": "boolean"},
                "strict": {"type": "boolean"},
            },
            "required": ["project_root"],
        },
    },
    {
        "name": "b2b_review_record",
        "description": "R03: Record an independent review verdict bound to artifact_sha256.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "brick_id": {"type": "string"},
                "artifact_sha256": {"type": "string"},
                "reviewer_source": {"type": "string"},
                "verdict": {"type": "string"},
                "independence_verified": {"type": "boolean"},
                "open_issues": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["project_root", "brick_id", "artifact_sha256", "reviewer_source", "verdict"],
        },
    },
    {
        "name": "b2b_review_gate",
        "description": "R03: Evaluate independent review gate status (APPROVED / MISSING_REVIEW / STALE_REVIEW / REJECTED / CONFLICT / RISK_ACCEPTED_NOT_APPROVED).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "brick_id": {"type": "string"},
                "current_artifact_sha256": {"type": "string"},
                "strict": {"type": "boolean"},
            },
            "required": ["project_root", "brick_id", "current_artifact_sha256"],
        },
    },
    {
        "name": "b2b_charter_project_plan",
        "description": "Stage 1 (Master Agent): Submit top-level Project Plan for a multi-agent charter.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "turn_id": {"type": "integer", "minimum": 1},
                "project_root": {"type": "string"},
                "charter_id": {"type": "string"},
                "master_id": {"type": "string"},
                "title": {"type": "string"},
                "objectives": {"type": "array", "items": {"type": "string"}},
                "orchestration_mode": {"type": "string", "enum": ["multi_agent", "single_agent_multi_turn"]},
                "non_negotiables": {"type": "array", "items": {"type": "string"}},
                "risk_tier": {"type": "string", "enum": ["LOW", "MEDIUM", "HIGH"], "default": "MEDIUM"},
            },
            "required": ["project_root", "charter_id", "master_id", "title", "objectives"],
        },
    },
    {
        "name": "b2b_charter_exec_plan",
        "description": "Stage 2 (Worker Sub-Agent): Submit Execution Plan back to Master Agent before coding.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "turn_id": {"type": "integer", "minimum": 1},
                "project_root": {"type": "string"},
                "charter_id": {"type": "string"},
                "worker_id": {"type": "string"},
                "steps": {"type": "array", "items": {"type": "string"}},
                "planned_files": {"type": "array", "items": {"type": "string"}},
                "proposed_checks": {"type": "array", "items": {"type": "string"}},
                "assumptions": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["project_root", "charter_id", "worker_id", "steps"],
        },
    },
    {
        "name": "b2b_charter_issue",
        "description": "Stage 3 (Master Agent): Review Project + Execution plans, seal Implementation Charter with hard anti-cheat gates into an immutable Index Bundle.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "turn_id": {"type": "integer", "minimum": 1},
                "project_root": {"type": "string"},
                "charter_id": {"type": "string"},
                "master_id": {"type": "string"},
                "approved_steps": {"type": "array", "items": {"type": "string"}},
                "gates": {"type": "object"},
                "lock_protected_files": {"type": "boolean", "default": True},
            },
            "required": ["project_root", "charter_id", "master_id", "approved_steps", "gates"],
        },
    },
    {
        "name": "b2b_charter_enforce",
        "description": "Stage 4: Mechanically enforce sealed Charter Anti-Cheat Gates (tamper check, scope, deliverables, forbidden patterns, checks, and R02 contract).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "turn_id": {"type": "integer", "minimum": 1},
                "project_root": {"type": "string"},
                "changed_files": {"type": "array", "items": {"type": "string"}},
                "completed_checks": {"type": "array", "items": {"type": "string"}},
                "charter_id": {"type": "string"},
                "authorized_amendment": {"type": "boolean", "default": False},
            },
            "required": ["project_root", "changed_files"],
        },
    },
    {
        "name": "b2b_audit_env",
        "description": "Read-only environment health check and external skill compatibility/security audit (never executes external code).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_root": {"type": "string"},
                "skills_dirs": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "b2b_check_update",
        "description": "R04: Offline-safe read-only version discovery and cumulative release diff checker (never downloads or overwrites).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_prerelease": {"type": "boolean"},
                "use_cache": {"type": "boolean"},
                "offline": {"type": "boolean", "default": False},
                "allow_network": {"type": "boolean"},
            },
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
    {
        "name": "b2b_memory_stage",
        "description": "Stage an UNVERIFIED candidate fact into an isolated TaskWorkspace (requires server-issued task_token).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "memory_root": {"type": "string"},
                "tasks_root": {"type": "string"},
                "task_id": {"type": "string"},
                "task_token": {"type": "string"},
                "subject": {"type": "string"},
                "predicate": {"type": "string"},
                "value": {"type": "string"},
                "target_namespace": {"type": "string", "default": "global"},
                "tier": {"type": "string", "enum": ["CONFIRMED", "INFERRED", "HYPOTHETICAL"], "default": "INFERRED"},
                "keywords": {"type": "array", "items": {"type": "string"}},
                "tags": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["memory_root", "tasks_root", "task_id", "task_token", "subject", "predicate", "value"],
        },
    },
    {
        "name": "b2b_memory_verify_candidate",
        "description": "Run independent claim-bound Verify Gate on evidence_files (no shell execution) and sign an authority HMAC-SHA256 receipt.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "memory_root": {"type": "string"},
                "tasks_root": {"type": "string"},
                "task_id": {"type": "string"},
                "task_token": {"type": "string"},
                "candidate_id": {"type": "string"},
                "evidence_files": {"type": "array", "items": {"type": "string"}},
                "brick_id": {"type": "string", "default": "T01"},
                "forbid_regex": {"type": "string"},
            },
            "required": ["memory_root", "tasks_root", "task_id", "task_token", "candidate_id", "evidence_files"],
        },
    },
    {
        "name": "b2b_memory_promote",
        "description": "Promote authority-verified candidates using server-side Fail-Closed ACL & task_token verification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "memory_root": {"type": "string"},
                "tasks_root": {"type": "string"},
                "task_id": {"type": "string"},
                "task_token": {"type": "string"},
            },
            "required": ["memory_root", "tasks_root", "task_id", "task_token"],
        },
    },
    {
        "name": "b2b_memory_gateway_read",
        "description": "Read tamper-verified shared GlobalMemoryStore facts strictly within server-side ACL & task_token verification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "memory_root": {"type": "string"},
                "task_id": {"type": "string"},
                "task_token": {"type": "string"},
                "namespace": {"type": "string", "default": "global"},
                "recent_messages": {"type": "array", "items": {"type": "string"}},
                "max_items": {"type": "integer"},
                "max_chars": {"type": "integer"},
            },
            "required": ["memory_root", "task_id", "task_token", "recent_messages"],
        },
    },
    {
        "name": "b2b_memory_audit",
        "description": "Run crash-proof WAL recovery, verify 256-bit SHA-256 promotion audit chain, and list isolated namespaces.",
        "inputSchema": {
            "type": "object",
            "properties": {"memory_root": {"type": "string"}},
            "required": ["memory_root"],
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
        db_exists = os.path.isfile(os.path.join(root, ".b2b", "runtime.db"))
        parity = LedgerRuntime(root, read_only=True).projection_consistent() if db_exists else True
        return {
            "initialized": False,
            "project_root": os.path.abspath(root),
            "event_count": 0,
            "chain_ok": True,
            "projection_consistent": parity,
            "latest_event": None,
        }
    rt = LedgerRuntime(root, read_only=True)
    chain_ok, _verified_count, chain_err = rt.verify_chain()
    events = _read_events_jsonl(rt.events_path) if chain_ok else []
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


def _resolve_verifiers(args, primary):
    """Only operator-defined, project-pinned argument vectors may reach subprocesses."""
    if args.get("allow_shell"):
        raise ValueError("ACCESS_DENIED_SHELL_DISABLED_IN_MCP")
    if args.get("check_cmd") is not None or args.get("integration_cmd") is not None:
        raise ValueError("ACCESS_DENIED_CMD_NOT_ALLOWLISTED")
    name = args.get(primary)
    external = args.get("external_verifiers", [])
    if not isinstance(external, list) or (primary == "integration_id" and external):
        raise ValueError("ACCESS_DENIED_INVALID_VERIFIER_LIST")
    if name is None and not external:
        return None, []
    root = os.environ.get("B2B_PROJECT_ROOT")
    if not root or os.path.realpath(root) != os.path.realpath(args["project_root"]):
        raise ValueError("ACCESS_DENIED_VERIFIER_ROOT")
    try:
        registry = json.loads(os.environ.get("B2B_MCP_VERIFIERS_JSON", "{}"))
    except ValueError:
        raise ValueError("ACCESS_DENIED_INVALID_REGISTRY") from None

    def resolve(key):
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", key):
            raise ValueError("ACCESS_DENIED_INVALID_VERIFIER_ID")
        argv = registry.get(key) if isinstance(registry, dict) else None
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and
                "\x00" not in a for a in argv) or not os.path.isabs(argv[0]):
            raise ValueError("ACCESS_DENIED_UNREGISTERED_VERIFIER")
        return list(argv)

    main = resolve(name) if name is not None else None
    specs = []
    for key in external:
        argv = resolve(key)
        if any(v["name"] == key for v in specs):
            raise ValueError("ACCESS_DENIED_DUPLICATE_VERIFIER")
        specs.append({"name": key, "cmd": argv, "allow_shell": False})
    return main, specs


def _resolve_mcp_root(env_var: str, arg_val: str | None) -> tuple[str | None, str | None]:
    """[v5.1.4 P2] Resolve server-pinned root; if B2B_MCP_STRICT_ROOTS=1, reject unpinned or mismatched roots."""
    env_val = os.environ.get(env_var)
    strict = os.environ.get("B2B_MCP_STRICT_ROOTS") == "1"
    if strict:
        if not env_val:
            return None, f"ACCESS_DENIED_STRICT_ROOT_NOT_CONFIGURED: {env_var} must be set"
        if arg_val and os.path.realpath(arg_val) != os.path.realpath(env_val):
            return None, f"ACCESS_DENIED_STRICT_ROOT_MISMATCH: caller path does not match {env_var}"
        return env_val, None
    return (env_val or arg_val), None



def _resolve_bounded_path(root: str, raw_path: str | None, label: str) -> str | None:
    """[v5.2.2 P1] Resolve an optional path strictly inside `root` (cross-platform drive & symlink safe)."""
    if not raw_path:
        return None
    root_real = os.path.realpath(os.path.abspath(root))
    cand = raw_path if os.path.isabs(raw_path) else os.path.join(root_real, raw_path)
    cand_real = os.path.realpath(os.path.abspath(cand))
    if os.path.splitdrive(root_real)[0].lower() != os.path.splitdrive(cand_real)[0].lower():
        raise ValueError(f"Path escapes project root ({label}): {raw_path}")
    if os.path.commonpath((root_real, cand_real)) != root_real:
        raise ValueError(f"Path escapes project root ({label}): {raw_path}")
    return cand_real


def dispatch_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name in ("b2b_verify", "b2b_merge_wave") and os.getenv("B2B_MCP_STRICT_ROOTS") == "1":
        _, err = _resolve_mcp_root("B2B_PROJECT_ROOT", args.get("project_root"))
        if err:
            return {"merged": False, "commit_allowed": False, "verdict": "REJECTED", "reason": err}
    if name == "b2b_init":
        res = init_project(
            args["project_root"],
            project_name=args.get("project_name"),
            execution_mode=args.get("execution_mode", "single"),
            install_hooks=bool(args.get("install_hooks", False)),
            force=bool(args.get("force", False)),
            profile=args.get("profile", "lite"),
            module_overrides=args.get("module_overrides"),
            emit_agents_md_flag=bool(args.get("emit_agents_md", False)),
        )
        if isinstance(res, dict):
            res["quick_commands"] = ["/b2b-panel", "/b2b-update"]
            res["onboarding_tip"] = "Tip (Mode A): /b2b-panel (local control panel) · /b2b-update (check/download updates)"
        return res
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
        safe_zip_out = _resolve_bounded_path(args["project_root"], args.get("output_zip_path"), "output_zip_path")
        return export_open_archive(
            args["project_root"],
            safe_zip_out,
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
        if args.get("compare_live") and (args.get("write_report") or args.get("up_to_seq") is not None):
            raise ValueError("compare_live requires full replay without write_report")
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
        res = _tool_status(args)
        if isinstance(res, dict):
            res["update_notice"] = get_passive_update_notice()
        return res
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
        try:
            req_cmd, external = _resolve_verifiers(args, "verifier_id")
        except ValueError as exc:
            cmd_err = str(exc)
            return {
                "brick_id": args["brick_id"],
                "verdict": "REJECTED",
                "commit_allowed": False,
                "reason": cmd_err,
            }
        return verify_brick(
            args["project_root"],
            args["brick_id"],
            args["files"],
            forbid_regex=args.get("forbid_regex"),
            check_cmd=req_cmd,
            allow_shell=False,
            origin_sha256=args.get("origin_sha256"),
            use_cache=not no_cache,
            force=no_cache,
            protected_hashes=args.get("protected_hashes"),
            owned_paths=args.get("owned_paths"),
            external_verifiers=external,
            test_baseline=args.get("test_baseline"),
            doc_rules=args.get("doc_rules"),
            completed_checks=args.get("completed_checks"),
            strict_integrity=bool(args.get("strict_integrity", False)),
            strict_review=bool(args.get("strict_review", False)),
            allow_risk_acceptance=bool(args.get("allow_risk_acceptance", True)),
            enforce_charter=bool(args.get("enforce_charter", True)),
            charter_turn_id=args.get("charter_turn_id"),
            authorized_amendment=bool(args.get("authorized_amendment", False)),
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
        eff_mem_root, err = _resolve_mcp_root("B2B_MEMORY_ROOT", args.get("memory_root"))
        if err:
            return {"allowed": False, "reason": err}
        return build_handoff_package(
            args["project_root"],
            args["next_brick_id"],
            dep_bricks=args.get("dep_bricks"),
            max_chars=int(args.get("max_chars", 4000)),
            memory_root=eff_mem_root,
            task_id=args.get("task_id"),
            memory_namespace=args.get("memory_namespace", "global"),
            task_token=args.get("task_token"),
            require_task_token=bool(eff_mem_root and args.get("task_id")),
        )
    if name == "b2b_plan_next":
        eff_mem_root, err = _resolve_mcp_root("B2B_MEMORY_ROOT", args.get("memory_root"))
        if err:
            return {"allowed": False, "reason": err}
        return plan_next(
            args["project_root"],
            mode=args.get("mode"),
            max_parallel=args.get("max_parallel"),
            auto_handoff=bool(args.get("auto_handoff", False)),
            prune_cached=bool(args.get("prune_cached", True)),
            memory_root=eff_mem_root,
            task_id=args.get("task_id"),
            task_token=args.get("task_token"),
            memory_namespace=args.get("memory_namespace", "global"),
            require_task_token=bool(eff_mem_root and args.get("task_id")),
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
        try:
            req_cmd, external = _resolve_verifiers(args, "integration_id")
        except ValueError as exc:
            cmd_err = str(exc)
            return {
                "wave_id": args["wave_id"],
                "merged": False,
                "reason": cmd_err,
            }
        return merge_wave(
            args["project_root"],
            args["wave_id"],
            args["brick_ids"],
            integration_cmd=req_cmd,
            allow_shell=False,
            origin_sha256=args.get("origin_sha256"),
            rollback_to_brick=args.get("rollback_to_brick"),
            run_pre_end_check=bool(args.get("run_pre_end_check", False)),
        )
    if name == "b2b_project_state":
        return project_state_markdown(args["project_root"])
    if name == "b2b_export_dashboard":
        safe_dash_out = _resolve_bounded_path(args["project_root"], args.get("output_path"), "output_path")
        return export_dashboard(
            args["project_root"],
            output_path=safe_dash_out,
            title=args.get("title"),
        )
    if name == "b2b_export_report":
        safe_rep_out = _resolve_bounded_path(args["project_root"], args.get("output_path"), "output_path")
        return export_field_report(
            args["project_root"],
            output_path=safe_rep_out,
            task_category=args.get("task_category"),
            extended=bool(args.get("extended", False)),
        )
    if name == "b2b_lock_contract":
        return register_acceptance_contract(
            args["project_root"],
            args["protected_files"],
            required_checks=args.get("required_checks"),
        )
    if name == "b2b_verify_integrity":
        return evaluate_verification_integrity(
            args["project_root"],
            completed_checks=args.get("completed_checks"),
            authorized_amendment=bool(args.get("authorized_amendment", False)),
            strict=bool(args.get("strict", False)),
        )
    if name == "b2b_review_record":
        return record_independent_review(
            args["project_root"],
            args["brick_id"],
            args["artifact_sha256"],
            args["reviewer_source"],
            args["verdict"],
            independence_verified=bool(args.get("independence_verified", False)),
            open_issues=args.get("open_issues"),
        )
    if name == "b2b_review_gate":
        return evaluate_review_gate(
            args["project_root"],
            args["brick_id"],
            args["current_artifact_sha256"],
            strict=bool(args.get("strict", False)),
        )
    if name == "b2b_charter_project_plan":
        return submit_project_plan(
            args["project_root"], args["charter_id"], args["master_id"], args["title"],
            args.get("objectives") or [], args.get("non_negotiables") or [],
            risk_tier=args.get("risk_tier", "MEDIUM"),
            orchestration_mode=args.get("orchestration_mode", "multi_agent"), turn_id=args.get("turn_id"),
        )
    if name == "b2b_charter_exec_plan":
        return submit_execution_plan(
            args["project_root"], args["charter_id"], args["worker_id"],
            args.get("steps") or [], args.get("planned_files") or [],
            args.get("proposed_checks") or [], assumptions=args.get("assumptions"), turn_id=args.get("turn_id"),
        )
    if name == "b2b_charter_issue":
        return issue_implementation_charter(
            args["project_root"], args["charter_id"], args["master_id"],
            args.get("approved_steps") or [], args.get("gates") or {},
            lock_protected_files=bool(args.get("lock_protected_files", True)), turn_id=args.get("turn_id"),
        )
    if name == "b2b_charter_enforce":
        return enforce_charter_gates(
            args["project_root"], args.get("changed_files") or [],
            completed_checks=args.get("completed_checks"),
            charter_id=args.get("charter_id"), turn_id=args.get("turn_id"),
            authorized_amendment=bool(args.get("authorized_amendment", False)),
        )
    if name == "b2b_audit_env":
        return audit_environment_and_skills(
            args.get("project_root"),
            skills_dirs=args.get("skills_dirs"),
        )
    if name == "b2b_check_update":
        if "set_auto_check" in args and args["set_auto_check"] is not None:
            return set_auto_update_enabled(bool(args["set_auto_check"]))
        return check_for_updates(
            include_prerelease=bool(args.get("include_prerelease", False)),
            use_cache=bool(args.get("use_cache", True)),
            allow_network=not args.get("offline", False) and bool(args.get("allow_network", True)),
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
    if name == "b2b_memory_stage":
        mem_root, err = _resolve_mcp_root("B2B_MEMORY_ROOT", args.get("memory_root"))
        if err or not mem_root:
            return {"staged": False, "allowed": False, "reason": err or "MISSING_MEMORY_ROOT"}
        tasks_root, err = _resolve_mcp_root("B2B_TASKS_ROOT", args.get("tasks_root"))
        if err or not tasks_root:
            return {"staged": False, "allowed": False, "reason": err or "MISSING_TASKS_ROOT"}
        store = GlobalMemoryStore(mem_root)
        if not store.verify_task_token(args["task_id"], args.get("task_token")):
            return {"staged": False, "allowed": False, "reason": "ACCESS_DENIED_INVALID_TASK_TOKEN", "task_id": args["task_id"]}
        tw = TaskWorkspace(tasks_root, args["task_id"])
        return tw.stage_candidate(
            subject=args["subject"],
            predicate=args["predicate"],
            value=args["value"],
            target_namespace=args.get("target_namespace", "global"),
            tier=args.get("tier", "INFERRED"),
            keywords=args.get("keywords"),
            tags=args.get("tags"),
        )
    if name == "b2b_memory_verify_candidate":
        mem_root, err = _resolve_mcp_root("B2B_MEMORY_ROOT", args.get("memory_root"))
        if err or not mem_root:
            return {"attested": False, "reason": err or "MISSING_MEMORY_ROOT"}
        tasks_root, err = _resolve_mcp_root("B2B_TASKS_ROOT", args.get("tasks_root"))
        if err or not tasks_root:
            return {"attested": False, "reason": err or "MISSING_TASKS_ROOT"}
        store = GlobalMemoryStore(mem_root)
        auth = MemoryVerificationAuthority(store)
        tw = TaskWorkspace(tasks_root, args["task_id"])
        return auth.verify_and_attest(
            tw,
            args["candidate_id"],
            evidence_files=list(args["evidence_files"]),
            brick_id=args.get("brick_id", "T01"),
            forbid_regex=args.get("forbid_regex"),
            require_claim_evidence_match=True,
            task_token=args.get("task_token"),
            require_task_token=True,
        )
    if name == "b2b_memory_promote":
        mem_root, err = _resolve_mcp_root("B2B_MEMORY_ROOT", args.get("memory_root"))
        if err or not mem_root:
            return {"allowed": False, "promoted": [], "rejected": [], "reason": err or "MISSING_MEMORY_ROOT"}
        tasks_root, err = _resolve_mcp_root("B2B_TASKS_ROOT", args.get("tasks_root"))
        if err or not tasks_root:
            return {"allowed": False, "promoted": [], "rejected": [], "reason": err or "MISSING_TASKS_ROOT"}
        store = GlobalMemoryStore(mem_root)
        gw = MemoryGateway(store)
        tw = TaskWorkspace(tasks_root, args["task_id"])
        return gw.promote_verified_candidates(tw, task_token=args.get("task_token"), require_task_token=True)
    if name == "b2b_memory_gateway_read":
        mem_root, err = _resolve_mcp_root("B2B_MEMORY_ROOT", args.get("memory_root"))
        if err or not mem_root:
            return {"allowed": False, "items": [], "reason": err or "MISSING_MEMORY_ROOT"}
        store = GlobalMemoryStore(mem_root, read_only=True)
        gw = MemoryGateway(store)
        return gw.read_for_task(
            args["task_id"],
            namespace=args.get("namespace", "global"),
            recent_messages=list(args["recent_messages"]),
            max_items=args.get("max_items"),
            max_chars=args.get("max_chars"),
            task_token=args.get("task_token"),
            require_task_token=True,
        )
    if name == "b2b_memory_audit":
        mem_root, err = _resolve_mcp_root("B2B_MEMORY_ROOT", args.get("memory_root"))
        if err or not mem_root:
            return {"ok": False, "reason": err or "MISSING_MEMORY_ROOT"}
        apply_rec = bool(args.get("apply_recovery", False))
        store = GlobalMemoryStore(mem_root, read_only=not apply_rec)
        return store.audit_status(apply_recovery=apply_rec)
    raise KeyError(f"Unknown tool: {name}")


def resolve_toolset(toolset: str | None = None, project_root: str | None = None) -> str:
    """Resolve active MCP toolset with strict priority:
    1. Explicit CLI/arg toolset
    2. B2B_MCP_TOOLSET environment variable
    3. .b2b/config.json mcp_default_toolset (when project_root provided)
    4. Default 'full'
    """
    if toolset is not None:
        raw = str(toolset).strip().lower()
    else:
        env_ts = os.environ.get("B2B_MCP_TOOLSET", "").strip().lower()
        if env_ts:
            raw = env_ts
        else:
            raw = "full"
            if project_root:
                cfg_path = os.path.join(project_root, ".b2b", "config.json")
                if os.path.isfile(cfg_path):
                    try:
                        with open(cfg_path, "r", encoding="utf-8") as fh:
                            cfg = json.load(fh)
                        if isinstance(cfg, dict) and cfg.get("mcp_default_toolset"):
                            raw = str(cfg["mcp_default_toolset"]).strip().lower()
                    except Exception:
                        pass
    if raw not in ALLOWED_TOOLSETS:
        raise ValueError(f"Unsupported toolset {raw!r}; expected one of {ALLOWED_TOOLSETS}")
    return raw


def get_active_tools(toolset: str = "full") -> list[dict[str, Any]]:
    active = resolve_toolset(toolset)
    if active == "core":
        return [t for t in TOOLS if t["name"] in CORE_TOOL_NAMES]
    return list(TOOLS)


def measure_toolset_schema_bytes(toolset: str = "full") -> int:
    return len(json.dumps(get_active_tools(toolset), ensure_ascii=False).encode("utf-8"))


_ALL_TOOL_NAMES: frozenset[str] = frozenset(t["name"] for t in TOOLS)


def handle_request(req: dict[str, Any], *, toolset: str | None = None) -> dict[str, Any] | None:
    req_id = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}
    active_toolset = resolve_toolset(toolset, os.environ.get("B2B_PROJECT_ROOT") or os.getcwd())

    if method.startswith("notifications/"):
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": SERVER_NAME,
                    "version": SERVER_VERSION,
                    "active_toolset": active_toolset,
                    "toolset_version": TOOLSET_VERSION,
                },
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": get_active_tools(active_toolset)}}
    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}
        start = time.monotonic()
        usage_root = tool_args.get("project_root") if isinstance(tool_args, dict) else None
        if not usage_root:
            usage_root = os.getenv("B2B_PROJECT_ROOT")
        if usage_root and os.getenv("B2B_MCP_STRICT_ROOTS") == "1":
            _, error = _resolve_mcp_root("B2B_PROJECT_ROOT", usage_root)
            if error:
                usage_root = None

        def log_usage(success):
            record_mcp_usage(usage_root, tool_name, success, (time.monotonic() - start) * 1000)

        if active_toolset == "core" and tool_name in _ALL_TOOL_NAMES and tool_name not in CORE_TOOL_NAMES:
            log_usage(False)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{
                        "type": "text",
                        "text": json.dumps({
                            "error": "TOOL_NOT_IN_ACTIVE_TOOLSET",
                            "tool": tool_name,
                            "active_toolset": active_toolset,
                            "hint": "Switch to --toolset full (or set B2B_MCP_TOOLSET=full) to invoke this tool.",
                        }, ensure_ascii=False),
                    }],
                    "isError": True,
                },
            }
        try:
            data = dispatch_tool(tool_name, tool_args)
            failed = isinstance(data, dict) and (bool(data.get("error")) or
                any(data.get(k) is False for k in ("ok", "commit_allowed", "allowed", "merged")))
            log_usage(not failed)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                    "isError": False,
                },
            }
        except KeyError as exc:
            log_usage(False)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(exc)},
            }
        except Exception as exc:
            log_usage(False)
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


def serve_stdio(stdin=None, stdout=None, *, toolset: str | None = None) -> int:
    active_toolset = resolve_toolset(toolset, os.environ.get("B2B_PROJECT_ROOT") or os.getcwd())
    if os.environ.get("B2B_MCP_STRICT_ROOTS") == "1":
        from memory_separation import check_authority_config
        root = os.environ.get("B2B_MEMORY_ROOT")
        if not root:
            raise ValueError("Strict mode requires B2B_MEMORY_ROOT")
        check_authority_config(root)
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

        resp = handle_request(req, toolset=active_toolset)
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
    toolset: str | None = None,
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

    if toolset is not None:
        ts = resolve_toolset(toolset)
        entry["args"] = list(entry["args"]) + ["--toolset", ts]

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
        "--toolset",
        choices=list(ALLOWED_TOOLSETS),
        default=None,
        help="MCP toolset profile: 'core' (13 lifecycle tools, lower UTF-8 schema bytes) or 'full' (all tools, default).",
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
        cfg = render_mcp_client_config(args.print_config, use_uvx=not args.local, toolset=args.toolset)
        print(json.dumps(cfg["config"], indent=2, ensure_ascii=False))
        return 0
    return serve_stdio(toolset=args.toolset)


if __name__ == "__main__":
    sys.exit(cli_main())
