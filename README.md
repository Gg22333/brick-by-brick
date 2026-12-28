# brick-by-brick (v2.2.0)

**A zero-dependency durable execution kernel for long LLM tasks and large-I/O workflows: Track A is a pure-Markdown protocol in `SKILL.md`; Track B is a Python 3 stdlib runtime with a hash-chained ledger, idempotency keys, `GATE_POLICY` human gates, per-brick Time-Travel, `input_hash` verification caching, and scoped handoffs.**

[简体中文](README.zh-CN.md) · [Project Site](https://gg22333.github.io/brick-by-brick/) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

[![CI](https://github.com/Gg22333/brick-by-brick/actions/workflows/ci.yml/badge.svg)](https://github.com/Gg22333/brick-by-brick/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](#requirements)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-2E7D32)](#requirements)
[![MCP Ready](https://img.shields.io/badge/MCP-7%20stdio%20tools-2155CD)](integrations/README.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Version v2.2.0](https://img.shields.io/badge/version-v2.2.0-D94F2B)](CHANGELOG.md)

> **Positioning**: it does not run the model for you, and it does not replace a heavy orchestration platform. It adds a verifiable, recoverable, auditable brake, compass, and limit-switch beside the model.

## Requirements

- **Track A**: any chat or agent host that can load a Markdown skill; only [`SKILL.md`](SKILL.md) is required.
- **Track B**: Python **3.10+** using the standard library only. No `pip install`, daemon, or database service is required.
- **Static site**: `docs/` is plain HTML/CSS/JS with no npm build chain, external fonts, or runtime framework. It works offline and deploys directly to GitHub Pages.
- **Current test baseline**: **25 unit tests** covering concurrency, recovery, caching, MCP, and hooks.

## 1-Second Case Study: Unprotected Drift vs. brick-by-brick

Scenario: on turn 4, an AI agent forgets the offline-only invariant, writes a forbidden CDN script, and truncates the HTML. These results come from [`examples/CASE_STUDY_DRIFT_RECOVERY.md`](examples/CASE_STUDY_DRIFT_RECOVERY.md) and local execution:

| Dimension | Without `brick-by-brick` | With `brick-by-brick` v2.2.0 |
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

=== CASE STUDY: WITH BRICK-BY-BRICK v2.2.0 ===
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

`runtime/b2b_runtime.py` ships exactly 7 subcommands:

| Subcommand | Purpose |
| --- | --- |
| `event` | Append an event to the hash-chained ledger, optionally with `--idempotency-key` |
| `transition` | Validate and apply a state transition, with `--interrupt-before` and `--approved` gate support |
| `rebuild` | Rebuild the SQLite projection from `events.jsonl` |
| `verify` | Run path-boundary, `forbid-regex`, and command checks with `input_hash` caching |
| `checkpoint` | Save a per-brick snapshot of `release/` |
| `recover` | Run Fail-Closed audit, optionally rolling back to a specific brick |
| `handoff` | Generate a budget-capped downstream context package |

Run inside a project root that already has a `release/` artifact:

```bash
python3 runtime/b2b_runtime.py event . --type LEDGER_NOTE --brick GLOBAL --idempotency-key GLOBAL:note
python3 runtime/b2b_runtime.py transition . --brick T01 --from-state READY --to-state RUNNING --idempotency-key T01:start
python3 runtime/b2b_runtime.py verify . --brick T01 --files release/index.html --forbid-regex 'fetch\(|https://cdn\.'
python3 runtime/b2b_runtime.py checkpoint . --brick T01
python3 runtime/b2b_runtime.py handoff . --next-brick T02 --deps T01 --max-chars 2000
python3 runtime/b2b_runtime.py recover . --target-brick T01 --apply-rollback
python3 runtime/b2b_runtime.py rebuild .
```

### C. Zero-Dep Integrations: MCP + Hook Guard

- **MCP stdio server**: [`integrations/mcp_server.py`](integrations/mcp_server.py) speaks JSON-RPC 2.0 over stdio and exposes 7 tools: `b2b_status`, `b2b_event`, `b2b_transition`, `b2b_verify`, `b2b_checkpoint`, `b2b_recover`, and `b2b_handoff`.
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

## Core Primitives

1. **Hash-chained ledger**: `.b2b/events.jsonl` is append-only; each event carries `seq`, `prev_hash`, and `event_hash`. Writes call `flush()` and `os.fsync()`; the SQLite projection uses WAL. A corrupted chain fails closed.
2. **Idempotency keys**: a repeated `idempotency_key` with the same payload returns the recorded event with `deduplicated=True`; the same key with a different payload raises a conflict.
3. **`GATE_POLICY`**: when `interrupt_before` matches a target state or brick ID, the runtime appends `HUMAN_GATE_PAUSED` and returns `gate_paused=True` (CLI exit code `3`). Work resumes only with explicit `--approved`.
4. **Per-brick Time-Travel**: `checkpoint` saves `.b2b/checkpoints/ckpt_<ID>.zip`; `recover --target-brick <ID> --apply-rollback` verifies CRC and Zip-Slip constraints, then performs a staged atomic rollback.
5. **`input_hash` cache**: `verify_gate.py` computes a content-addressed key over file hashes, regex, command, origin hash, and shell setting. Unchanged inputs reuse a `VERIFIED` receipt; `--no-cache` forces re-verification.
6. **Scoped handoff**: `handoff` includes only `ORIGIN_ANCHORS`, declared `DEP_FACTS`, and `DEAD_ENDS`, clipped to the `max_chars` budget.

## How It Differs from Heavier Orchestration Frameworks

| Dimension | brick-by-brick v2.2.0 | Typical heavy orchestration framework |
| --- | --- | --- |
| Install footprint | One repository, Python standard library, no `pip` dependencies | Usually requires an SDK, runtime, or service dependencies |
| Protocol layer | Pure Markdown `SKILL.md` usable alone in web chat | Usually tied to an SDK or platform API |
| Local durable state | JSONL hash chain plus SQLite WAL projection; directly auditable | Often depends on a database, queue, or external service |
| Human gates | Declarative `GATE_POLICY` with durable pause events | Supported, but usually tied to a graph/node runtime |
| Recovery | Per-brick snapshots, atomic rollback, Fail-Closed checks | Depends on checkpoint adapters and runtime support |
| Best fit | Long LLM coding/writing runs, large-I/O workflows, portable zero-dependency local use | Large distributed services, complex scheduling, and multi-tenant platforms |

They compose well: a heavy framework can schedule the work while `brick-by-brick` constrains state, verification, and recoverability inside a long task.

## Repository Layout

```text
brick-by-brick/
├── SKILL.md                  # Track A pure-Markdown protocol
├── runtime/                  # Track B zero-dependency runtime (CLI + ledger/verify/recovery/handoff)
├── scripts/                  # Heavy Armor gates, lock, fingerprint, snapshots, release packer
├── integrations/             # MCP stdio server + PreToolUse/Stop hook guard
├── tests/                    # 25 unit tests
├── examples/                 # Case-study script and state examples
├── docs/                     # GitHub Pages plain static site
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

