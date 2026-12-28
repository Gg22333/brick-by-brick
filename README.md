# brick-by-brick (v2.4.0)

**A zero-dependency durable execution kernel and 5-layer scheduler for long-horizon LLM work and large-I/O pipelines: Track A is a pure-Markdown protocol in `SKILL.md`; Track B is a Python 3 stdlib runtime with a DAG scheduler, hash-chained ledger, TTL leases, Fail-Closed verification, Time-Travel, resumable I/O slicing, Map-Reduce, and budget admission.**

[简体中文](README.zh-CN.md) · [Project Site](https://gg22333.github.io/brick-by-brick/) · [Architecture Roadmap](ARCHITECTURE_ROADMAP.md) · [Download v2.4.0](https://github.com/Gg22333/brick-by-brick/releases/download/v2.4.0/brick-by-brick-v2.4.0-runtime.zip) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

[![CI](https://github.com/Gg22333/brick-by-brick/actions/workflows/ci.yml/badge.svg)](https://github.com/Gg22333/brick-by-brick/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](#requirements)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-2E7D32)](#requirements)
[![MCP Ready](https://img.shields.io/badge/MCP-15%20stdio%20tools-2155CD)](integrations/README.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Version v2.4.0](https://img.shields.io/badge/version-v2.4.0-D94F2B)](CHANGELOG.md)

> **Positioning**: it does not run the model for you, and it does not replace a heavy orchestration platform. It adds a deterministic, recoverable, auditable 5-layer scheduler and execution sidecar beside the model.

## Requirements

- **Track A**: any chat or agent host that can load a Markdown skill; only [`SKILL.md`](SKILL.md) is required.
- **Track B**: Python **3.10+** using the standard library only. No `pip install`, daemon, or database service is required.
- **Static site**: `docs/` is plain HTML/CSS/JS with light/dark themes, no npm build chain, external fonts, or runtime framework. It works offline and deploys directly to GitHub Pages.
- **Current baseline**: **38 unit tests** and **15 MCP stdio tools** (7 Core, 3 Scheduler, 5 Large-I/O).

## 1-Second Case Study: Unprotected Drift vs. brick-by-brick

Scenario: on turn 4, an AI agent forgets the offline-only invariant, writes a forbidden CDN script, and truncates the HTML. These results come from [`examples/CASE_STUDY_DRIFT_RECOVERY.md`](examples/CASE_STUDY_DRIFT_RECOVERY.md) and local execution:

| Dimension | Without `brick-by-brick` | With `brick-by-brick` v2.4.0 |
| --- | --- | --- |
| Original invariant | Lives only in chat history; lost after compaction | Frozen in `.b2b/B2B_ORIGIN.md` (`ORIGIN_SHA256=212801375df4`) |
| Forbidden CDN injection (`T02`) | Written silently to disk; undetected | Rejected by `verify_gate.py`: `REJECTED (forbid_regex matched)` |
| Recovery from dirty write | No snapshot; broken file overwrites the working version | Atomic Time-Travel rollback restores `ckpt_T01.zip` |
| Re-running verification on unchanged input | Full checks execute every time | `input_hash` cache hit: `cache_hit=True` |
| Downstream context (`T03`) | Whole chat and repository dumped into the prompt | Budget-capped `handoff_T03.json` |
| Risky next brick (`T03`) | Executes immediately | `GATE_POLICY` pauses automatically: `paused=True` |
| Auditability | None | Hash-chain check passes: `chain_ok=True` (9 events) |

Reproduce locally:

```bash
python3 examples/demo_crash_vs_b2b.py
```

```text
=== CASE STUDY: WITHOUT BRICK-BY-BRICK ===
  CDN leak undetected : True
  Rollback available  : False
  Corrupted file left : <html><body><script src="https://cdn.example.com/lib.js"></script><h1>Broken

=== CASE STUDY: WITH BRICK-BY-BRICK v2.4.0 ===
  ORIGIN_SHA256       : 212801375df4
  T01 checkpoint      : ckpt_T01.zip
  T02 drift blocked   : True (REJECTED (forbid_regex matched))
  Time-Travel rollback: TIME_TRAVEL_RECOVERY -> <!doctype html><html><body><h1>Offline App v1</h1></body></html>
  T02 rerun cache hit : True
  Scoped handoff      : handoff_T03.json
  T03 GATE_POLICY     : paused=True
  Ledger integrity    : chain_ok=True (events=9)
```

## Three Ways to Adopt It

### A. Track A: Web-only pure `SKILL.md`

Use this in hosted chat environments that disallow executable `.py` files:

1. Import or attach only [`SKILL.md`](SKILL.md).
2. Declare `mode=B` and `guard_tier=light` in Phase 0.
3. Follow `MANDATORY VISIBLE OUTPUTS`: issue `B2B_ORIGIN.md` and `ORIGIN_SHA256`, emit the Brick `END` Evidence Triple, and print `[B2B:RECALL:AUDIT]`.

When local execution is available, unpack the release archive and run Track B (`runtime/` + `scripts/`) beside the same protocol.

### B. Track B: Local CLI

`runtime/b2b_runtime.py` ships exactly **15 subcommands**, matching the MCP tool surface:

| Group | Subcommands |
| --- | --- |
| Core (7) | `event`, `transition`, `rebuild`, `verify`, `checkpoint`, `recover`, `handoff` |
| Scheduler (3) | `plan-next`, `claim`, `project-state` |
| Large-I/O (5) | `io-slice`, `io-next`, `io-commit`, `io-reduce`, `budget-check` |

The scheduler commands read `.b2b/plan.json` (see [`ARCHITECTURE_ROADMAP.md`](ARCHITECTURE_ROADMAP.md)). Run inside a project root with a `release/` artifact:

```bash
# Core
python3 runtime/b2b_runtime.py event . --type LEDGER_NOTE --brick GLOBAL --idempotency-key GLOBAL:note
python3 runtime/b2b_runtime.py transition . --brick T01 --from-state READY --to-state RUNNING --idempotency-key T01:start
python3 runtime/b2b_runtime.py verify . --brick T01 --files release/index.html --forbid-regex 'fetch\(|https://cdn\.'
python3 runtime/b2b_runtime.py checkpoint . --brick T01
python3 runtime/b2b_runtime.py handoff . --next-brick T02 --deps T01 --max-chars 2000
python3 runtime/b2b_runtime.py recover . --target-brick T01 --apply-rollback
python3 runtime/b2b_runtime.py rebuild .

# Scheduler
python3 runtime/b2b_runtime.py plan-next . --mode single
python3 runtime/b2b_runtime.py claim . --brick T01 --worker agent-1 --ttl-sec 1800
python3 runtime/b2b_runtime.py project-state .

# Large-I/O
python3 runtime/b2b_runtime.py io-slice . --source big-input.txt --manifest M01 --max-chars 8000 --overlap 200
python3 runtime/b2b_runtime.py io-next . --manifest M01
python3 runtime/b2b_runtime.py io-commit . --manifest M01 --chunk C0001 --output-file chunk1.txt
python3 runtime/b2b_runtime.py io-reduce . --manifest M01 --target final.txt
python3 runtime/b2b_runtime.py budget-check . --planned-bytes 50000 --planned-retries 1
```

For `verify`, pass `--protected-hashes-json '<json>'` to lock verifier/test hashes and `--owned-paths src/auth/**` to enforce path ownership.

### C. Zero-Dep Integrations: MCP + Hook Guard

- **MCP stdio server**: [`integrations/mcp_server.py`](integrations/mcp_server.py) speaks JSON-RPC 2.0 over stdio and exposes **15 tools**:
  - **Core (7)**: `b2b_status`, `b2b_event`, `b2b_transition`, `b2b_verify`, `b2b_checkpoint`, `b2b_recover`, `b2b_handoff`
  - **Scheduler (3)**: `b2b_plan_next`, `b2b_claim`, `b2b_project_state`
  - **Large-I/O (5)**: `b2b_io_slice`, `b2b_io_next`, `b2b_io_commit`, `b2b_io_reduce`, `b2b_budget_check`
- **Fail-Closed Hook Guard**: [`integrations/hooks/b2b_hook_guard.py`](integrations/hooks/b2b_hook_guard.py).
  - Exit `0`: allow. A project without `.b2b/` is allowed immediately at zero overhead.
  - Exit `2`: block. `pre-tool` blocks a corrupted hash chain, unreadable lock, or active live foreign lock; `stop` checks the hash chain.
- Full client configs and templates: [`integrations/README.md`](integrations/README.md).

```json
{
  "mcpServers": {
    "brick-by-brick": {
      "command": "python3",
      "args": ["/absolute/path/to/brick-by-brick/integrations/mcp_server.py"]
    }
  }
}
```

## 5-Layer Architecture (v2.3.0 + v2.4.0)

The complete blueprint lives in [`ARCHITECTURE_ROADMAP.md`](ARCHITECTURE_ROADMAP.md):

1. **L1 · Contract & Asset Manifest** — `B2B_ORIGIN.md`, `ORIGIN_SHA256`, `protected_hashes`, `io_manifest.json` pointers, and resumable cursors instead of raw context dumps.
2. **L2 · DAG Scheduler & Admission** — `runtime/scheduler.py`: Critical Path + Unblock scoring (`plan-next`), non-blocking `CASCADE_BLOCKED`, `fallback_of` rerouting, optional `mode=wave` for conflict-free sub-agent swarms, plus `budget-check` admission.
3. **L3 · Deterministic Ledger & Leases** — hash-chained `events.jsonl`, SQLite WAL projection, `idempotency_key`, TTL file leases (`claim` / `BRICK_CLAIMED`), and mechanical `project-state` (`B2B_STATE.projected.md`).
4. **L4 · Independent Verification & Recovery** — `runtime/verify_gate.py` with `protected_hashes` (anti-test-tamper), `owned_paths` (path ownership), `input_hash` cache, Fail-Closed `recovery_engine.py` Time-Travel, and Heavy Armor scripts.
5. **L5 · Host & Protocol Adapters** — pure-Markdown `SKILL.md`, `runtime/b2b_runtime.py` CLI, `integrations/mcp_server.py` (15 tools), and `integrations/hooks/b2b_hook_guard.py`.

### New in v2.3.0 + v2.4.0

- **DAG scheduler (`runtime/scheduler.py`)**: deterministic cycle detection, Critical Path + Unblock Fan-Out + Priority scoring, `plan-next` in `single` or optional `wave` mode, `CASCADE_BLOCKED` that keeps unrelated bricks moving, `fallback_of` rerouting, TTL `claim`, and mechanical `project-state` projection.
- **Anti-tamper verification (`runtime/verify_gate.py`)**: `protected_hashes` locks test/verifier files against weakening; `owned_paths` rejects out-of-scope edits; both are included in the hermetic `input_hash` cache key.
- **Large-I/O engine (`runtime/io_chunker.py`)**: logical paragraph/line `io-slice`, `io_manifest.json` pointer layer, resumable `io-next`, idempotent `io-commit`, Fail-Closed `io-reduce` with SHA-256 completeness checks, and `budget-check` admission (`ADMIT` / `BACKPRESSURE_WARN` at 80% / `REJECT_OVER_BUDGET` at 100%).
- **Retained v2.1/v2.2 primitives**: idempotent hash-chained ledger, `GATE_POLICY`, per-brick Time-Travel, `input_hash` cache, and scoped handoff.

## How It Differs from Heavier Orchestration Frameworks

| Dimension | brick-by-brick v2.4.0 | Typical heavy orchestration framework |
| --- | --- | --- |
| Install footprint | One repository, Python standard library, no `pip` dependencies | Usually requires an SDK, runtime, or service dependencies |
| Protocol layer | Pure Markdown `SKILL.md` usable alone in web chat | Usually tied to an SDK or platform API |
| Scheduling | Local DAG critical-path scheduler; optional conflict-free waves; single-agent default | Distributed graph runtime or managed service |
| Local durable state | JSONL hash chain plus SQLite WAL projection; directly auditable | Often depends on a database, queue, or external service |
| Human gates | Declarative `GATE_POLICY` with durable pause events | Supported, but usually tied to a graph/node runtime |
| Recovery | Per-brick snapshots, atomic rollback, Fail-Closed checks | Depends on checkpoint adapters and runtime support |
| Large-I/O control | Resumable chunk manifests, Map-Reduce, byte/retry admission | Often delegated to external queues or storage |

They compose well: a heavy framework can schedule the work while `brick-by-brick` constrains state, verification, and recoverability inside a long task.

## Repository Layout

```text
brick-by-brick/
├── ARCHITECTURE_ROADMAP.md   # 5-layer Long-Horizon & Large-I/O Scheduler blueprint
├── SKILL.md                  # Track A pure-Markdown protocol
├── runtime/                  # Track B runtime (CLI, scheduler, io_chunker, ledger, verify, recovery)
├── scripts/                  # Heavy Armor gates, lock, fingerprint, snapshots, release packer
├── integrations/             # MCP stdio server (15 tools) + PreToolUse/Stop hook guard
├── tests/                    # 38 unit tests
├── examples/                 # Case-study script and state examples
├── docs/                     # GitHub Pages plain site (light/dark themes)
└── .github/workflows/        # CI, Pages, and Release workflows
```

## Local Verification

Three hard gates plus the runnable case study (on Windows use `python` instead of `python3` and set `PYTHONDONTWRITEBYTECODE=1`):

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning -m unittest discover -s tests -v
PYTHONDONTWRITEBYTECODE=1 python3 scripts/self_test.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/pre_end_check.py .
PYTHONDONTWRITEBYTECODE=1 python3 examples/demo_crash_vs_b2b.py
```

## Contributing, Security, and License

- Contribution guide: [`CONTRIBUTING.md`](CONTRIBUTING.md) · Issues: [GitHub Issues](https://github.com/Gg22333/brick-by-brick/issues)
- Vulnerability reporting: [`SECURITY.md`](SECURITY.md) — use GitHub private vulnerability reporting; do not post exploit details publicly.
- Code of Conduct: [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)
- Release history: [`CHANGELOG.md`](CHANGELOG.md)
- License: [MIT License](LICENSE) © 2026 Gg22333 and brick-by-brick contributors

