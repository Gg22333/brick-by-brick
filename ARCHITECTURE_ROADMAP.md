# Architecture & Roadmap: Long-Horizon & Large-I/O Execution Scheduler

`brick-by-brick` is a **zero-dependency, local-first deterministic execution scheduler** designed for long-running projects and large-I/O workloads across both single-agent sessions and optional parallel sub-agent swarms.

## 5-Layer Architecture

| Layer | Responsibility | Shipped Modules (`v2.4.0`) | Future (`v2.5+`) |
|---|---|---|---|
| **L1. Contract & Asset Manifest** | Freeze immutable rules & verifier hashes; pass large I/O via pointers/cursors instead of raw text dumps | `B2B_ORIGIN.md`, `ORIGIN_SHA256`, `VERIFIER_SHA256` (`protected_hashes`), `runtime/io_chunker.py` (`io_manifest.json` + resumable cursors + Map-Reduce), `scripts/fingerprint_sign.py` | Binary/PDF streaming adapters & cross-repo asset lineage |
| **L2. DAG Scheduler & Admission** | Pick the highest-leverage next brick, keep unrelated bricks moving when one parks/blocks, reroute failures, and optionally pack conflict-free waves | `runtime/scheduler.py` (`plan_next`, Critical Path + Unblock scoring, `CASCADE_BLOCKED`, `fallback_of`, optional `mode=wave`), `check_budget_admission` (in-flight byte/retry backpressure) | In-flight byte/retry budget backpressure & incremental DAG cache pruning (`SKIPPED_CACHED`) |
| **L3. Deterministic Ledger & Leases** | Persist state outside chat context; prevent concurrent corruption, duplicate side effects, and LLM summary drift | `runtime/ledger_runtime.py` (hash-chained `events.jsonl` + SQLite WAL + `idempotency_key`), `scripts/lock_guard.py`, `claim_brick` (TTL leases), `project_state_markdown` | Multi-wave integration checkpointing (`ckpt_W<N>.zip`) |
| **L4. Independent Verification & Recovery** | Catch drift, reward-hacking/test-tampering, and out-of-scope edits; cache unchanged passes; Fail-Closed atomic rollback | `runtime/verify_gate.py` (`input_hash` cache, `protected_hashes`, `owned_paths`), `runtime/recovery_engine.py` (Time-Travel), `scripts/pre_end_check.py`, `scripts/drift_diff.py` | Wave-level integration merge gate & standardized external verifier hooks (e.g. headless browser verification) |
| **L5. Host & Protocol Adapters** | Run cleanly in web chats (pure Markdown), local CLIs, IDE agents (MCP + Hooks), or optional sub-agent swarms | `SKILL.md` (Track A pure Markdown), `runtime/b2b_runtime.py`, `integrations/mcp_server.py` (15 MCP tools), `integrations/hooks/b2b_hook_guard.py` | `b2b_io_slice` & `b2b_merge_wave` MCP tools |

## Design Invariants
1. **Pure Python 3 stdlib + Markdown**: Zero `pip install`, zero background daemons, zero container requirements.
2. **Single-Agent First, Swarm Opt-In**: `EXECUTION_MODE: single` is the zero-overhead default; switching to `mode="wave"` reuses the exact same DAG scheduler with `owned_paths` conflict filtering and TTL leases.
3. **Fail-Closed by Construction**: Broken hash chains, `ORIGIN_SHA256` mismatches, tampered `protected_hashes` tests, or out-of-scope `owned_paths` edits are rejected deterministically.
