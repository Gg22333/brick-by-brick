# Changelog

## v2.4.0 - 2026-12-28
- **Large-I/O Resumable Chunker & Map-Reduce (`runtime/io_chunker.py`)**: Added zero-dependency logical paragraph/line input slicing (`io-slice`), `io_manifest.json` pointer store, resumable cursor fetching (`io-next`), idempotent per-chunk output materialization (`io-commit`), and Fail-Closed Map-Reduce assembly (`io-reduce`) verifying completeness and SHA-256 integrity of every chunk output.
- **In-Flight Budget-as-Control Admission (`budget-check`)**: Evaluates used + planned output bytes and retry counts against hard budgets (`ADMIT`, `BACKPRESSURE_WARN` at 80%, `REJECT_OVER_BUDGET` at 100%).
- **CLI, MCP & Tests**: Expanded `integrations/mcp_server.py` to 15 stdio tools (`b2b_io_slice`, `b2b_io_next`, `b2b_io_commit`, `b2b_io_reduce`, `b2b_budget_check`), updated `ARCHITECTURE_ROADMAP.md` & `SKILL.md` to `v2.4.0`, and expanded test suite to 38 strict `-W error::ResourceWarning` tests (`tests/test_io_chunker.py`).
- **Open-Source Docs & Pages Sync**: Updated README, Chinese README, docs site, and CI/release docs for the 5-layer scheduler, 15 MCP tools, 38-test baseline, light/dark themes, and v2.4.0 download links.

## v2.3.0 - 2026-12-28
- **DAG Scheduler & Optional Swarm-Wave (`runtime/scheduler.py`)**: Added zero-dependency cycle detection, Critical Path + Unblock Fan-Out + Priority scoring (`plan-next`), non-blocking `CASCADE_BLOCKED` propagation, `fallback_of` rerouting, optional conflict-free parallel `mode="wave"` packing, and advisory TTL file leases (`claim` / `BRICK_CLAIMED`).
- **Mechanical State Projection (`project-state`)**: Generates `.b2b/B2B_STATE.projected.md` deterministically from ledger + DAG plan, preventing LLM compaction summary drift.
- **Anti-Tamper Verifier Lock & Owned-Path Boundary (`runtime/verify_gate.py`)**: Added `protected_hashes` (blocks agent tampering/weakening of test or verifier files) and `owned_paths` (blocks out-of-scope edits), both folded into hermetic `input_hash` cache keys (`VERIFIER_VERSION = b2b-verify-gate-2.3.0`).
- **MCP & Architecture Docs**: Expanded `integrations/mcp_server.py` to 10 stdio tools (`b2b_plan_next`, `b2b_claim`, `b2b_project_state`), added `ARCHITECTURE_ROADMAP.md` (5-layer Long-Horizon & Large-I/O Scheduler blueprint), and expanded test suite to 33 strict `-W error::ResourceWarning` tests (`tests/test_scheduler.py`).

## v2.2.0 - 2026-12-27
- **Zero-Dependency MCP Stdio Server (`integrations/mcp_server.py`)**: Added a pure Python 3 stdlib JSON-RPC 2.0 MCP server exposing 7 Track B tools (`b2b_status`, `b2b_event`, `b2b_transition`, `b2b_verify`, `b2b_checkpoint`, `b2b_recover`, `b2b_handoff`) with ready-to-paste client configs in `integrations/README.md`.
- **Fail-Closed Agent Hook Guard (`integrations/hooks/b2b_hook_guard.py`)**: Added a zero-dependency `PreToolUse`/`Stop` hook script plus Claude Code (`claude_code_settings.example.json`) and Cursor (`cursor_rules.example.mdc`) config templates that automatically block edits on corrupted `.b2b/events.jsonl` chains or active foreign locks.
- **Runnable Before/After Case Study**: Added `examples/demo_crash_vs_b2b.py` and `examples/CASE_STUDY_DRIFT_RECOVERY.md` demonstrating unprotected multi-turn drift vs. `brick-by-brick` `ORIGIN_SHA256` verification, Time-Travel rollback, `input_hash` caching, scoped handoff, and `GATE_POLICY` pause.
- **Docs & Tests**: Expanded test suite to 25 strict `-W error::ResourceWarning` tests (`tests/test_integrations.py`) and synced versions to `v2.2.0`.
- **Open-Source Launch Assets**: Refactored the English README, added the Chinese README, `SECURITY.md`, `CODE_OF_CONDUCT.md`, PR template, upgraded cross-OS/3-Python CI, and added Pages/Release workflows plus the offline `docs/` project site. Fixed the demo's Windows CRLF origin-hash mismatch without changing the 25-test baseline.
- **Concurrency Hardening**: Serialized fresh SQLite WAL/schema initialization under `.ledger.lock`, retried transient Windows lock-file release sharing violations, and replaced the unsafe Windows `os.kill(pid, 0)` probe with `OpenProcess + GetExitCodeProcess`, eliminating intermittent 30-second lock timeouts, `database is locked`, and console Ctrl+C interruption under multi-process stress.

## v2.1.0 - 2026-12-27

- **Idempotent Event Ledger (Temporal-inspired)**: Added optional `idempotency_key` to `events.jsonl` and SQLite `events` (with sparse unique index and automatic `ALTER TABLE` migration for v2.0.x databases). Duplicate retries with identical payloads return the recorded event (`deduplicated=True`), while mismatched payloads raise a conflict error; legacy v2.0.x hash chains remain 100% compatible.
- **Explicit Human Gates (`GATE_POLICY` / `interrupt_before`, LangGraph-inspired)**: Added `gate_policy` and `approved` support to `LedgerRuntime.transition()` and `b2b_runtime.py transition`, pausing with a durable `HUMAN_GATE_PAUSED` event (`gate_paused=True`, exit code 3) before sensitive states/bricks until explicitly approved.
- **Per-Brick Time-Travel Checkpoints (LangGraph-inspired)**: Added `save_brick_checkpoint()` (`b2b_runtime.py checkpoint`) and `recover_project(..., target_brick=...)` (`b2b_runtime.py recover --target-brick`) for staged CRC + Zip-Slip rollback to any historical brick while preserving Fail-Closed chain/origin guards.
- **Content-Addressed Verification Cache (Dagger-inspired)**: Added deterministic `input_hash` caching in `verify_gate.py` (`.b2b/evidence/cache_<hash16>.json`) to skip redundant `VERIFIED` checks when inputs are unchanged, with `force=True` / `--no-cache` override.
- **Scoped Downstream Handoffs (CrewAI-inspired)**: Added `build_handoff_package()` (`b2b_runtime.py handoff`) in `context_gateway.py` to generate budget-clipped minimal handoff packages containing only `ORIGIN_ANCHORS`, declared `deps` brick facts/files, and `DEAD_ENDS`.
- **Docs & Tests**: Expanded test suite to 21 strict `-W error::ResourceWarning` tests and synced Track A pure-Markdown `SKILL.md`, `README.md`, `scripts/README.md`, `scripts/self_test.py`, and issue templates to `v2.1.0`.

## v2.0.5 - 2026-12-27

- **Projection Consistency Fix**: Replaced lexicographical `MAX(event_hash)` in `LedgerRuntime.projection_consistent()` with `ORDER BY seq DESC LIMIT 1` comparing both `seq` and `event_hash`, preventing spurious DB rebuilds on multi-event ledgers.
- **Fail-Closed Reconciliation**: `LedgerRuntime.reconcile_projection()` and `rebuild_projection()` now verify the hash chain first and raise `RuntimeError` on corruption instead of silently masking or overwriting projection state; `recovery_engine.py` checks chain and `ORIGIN_SHA256` before reconciling.
- **Unified Hardened Lock**: Consolidated `scripts/lock_guard.py` and `LedgerRuntime` onto a single `FileLock` implementation (`O_CREAT | O_EXCL`, PID liveness + stale takeover, and owner/token/inode-verified atomic rename-then-unlink release).
- **SQLite WAL & Multi-Process Concurrency**: Enabled SQLite WAL mode + `busy_timeout` with clean `-wal`/`-shm` handling on projection rebuild; expanded `tests/test_concurrency.py` to multi-process multi-event writes with separate timeout budgets.
- **Web Chat Pure-Protocol Split**: Documented Track A pure-Markdown installation (`SKILL.md` only) for hosted web chat environments where `.py` scripts are disallowed, paired with local Track B execution.
- **CLI & ResourceWarning Cleanup**: Fixed positional `origin_sha256`/`allow_shell` argument bug in `runtime/b2b_runtime.py`, eliminated all `ResourceWarning` / escape warnings in tests and `self_test.py`, aligned `SKILL.md` (`snapshot_ckpt.py pack` & Track B CLI) and `README.md`, and synced all version strings to `v2.0.5`.

## v2.0.4 - 2026-12-27

- **Unified PID-Aware Ledger Lock**: Upgraded `_LedgerLock` with PID liveness check, token-verified release, and atomic stale-lock takeover.
- **Projection Reconciliation**: Added `projection_consistent()` and `reconcile_projection()` on startup/recovery to detect and rebuild SQLite drift from `events.jsonl`.
- **Docs & Version Sync**: Synced `README.md`, `SKILL.md`, `scripts/README.md`, and `scripts/self_test.py` to `v2.0.4`.


## v2.0.3 - 2026-12-27

- **Recovery Fail-Closed on Origin Mismatch**: Halts rollback and enters `FAIL_CLOSED_MANUAL_RECOVERY` when `expected_origin_sha256` does not match `.b2b/B2B_ORIGIN.md`.
- **PID-Aware Stale Lock Recovery**: `lock_guard.py` checks process liveness (`os.kill(pid, 0)`) in addition to mtime before atomic stale-lock takeover.
- **Durable Ledger Append**: Added `flush()` + `os.fsync()` on `events.jsonl` writes and bumped SQLite busy timeout to 30s.
- **Docs & Version Sync**: Synced `README.md`, `SKILL.md`, `scripts/README.md`, and `scripts/self_test.py` to `v2.0.3`.

## v2.0.2 - 2026-12-27

- Added lock ownership/token checks, ledger concurrency lock, fail-closed chain recovery, and staged atomic checkpoint rollback.

## v2.0.1 - 2026-12-27

- Added SHA-256 hash chain, path boundary checks, shell opt-in in `verify_gate.py`, and atomic lock creation.

## v2.0.0 - 2026-12-27

- **Active Keyword Tagging Marker**:
  - Added `[B2B:KW:ACTIVE=<kw1,kw2>]` outer-edge marker specification to tag currently executing keywords without polluting code, JSON, HTML, tables, or other skill schemas.
- **Version Metadata Sync**:
  - Synced version strings across `SKILL.md`, `README.md`, `CHANGELOG.md`, `scripts/README.md`, and `scripts/self_test.py` to `v2.0.0`.

## v1.3.5 - 2026-12-27

- **Origin Index Summary, Keywords & Bundle Rule**:
  - Added `INDEX_SUMMARY` and `KEYWORDS` requirements to Phase 1 Origin Issuance and `<project>_origin_index.zip` bundling guidance when archive export is available.
- **Execution Markers Clarification**:
  - Documented outer-edge execution sentinel markers (`[B2B:ORIGIN:ISSUED]`, `[B2B:<ID>:START/END]`, `[B2B:RECALL:ORIGIN/AUDIT]`, `[B2B:ORIGIN:AMEND]`).
- **Version Metadata Sync**:
  - Synced version strings across `SKILL.md`, `README.md`, `CHANGELOG.md`, `scripts/README.md`, and `scripts/self_test.py` to `v1.3.5`.

## v1.3.4 - 2026-12-27

- **Command Aliases in `SKILL.md`**:
  - Added `/b2b-init`, `/b2b-next`, and `/b2b-audit` shorthand trigger alias definitions.
- **Version Metadata Sync**:
  - Synced version strings across `SKILL.md`, `README.md`, `CHANGELOG.md`, `scripts/README.md`, and `scripts/self_test.py` to `v1.3.4`.

## v1.3.3 - 2026-12-27

- **Single-Turn Input & Payload Reminder**:
  - Strengthened the 4-Way Overflow Budget input rule to remind against oversized single-turn inputs/payloads (pasting multiple full files/archives or bloated inline tool calls) and prompt splitting/trimming.
- **Version Metadata Sync**:
  - Synced version strings across `SKILL.md`, `README.md`, `CHANGELOG.md`, `scripts/README.md`, and `scripts/self_test.py` to `v1.3.3`.

## v1.3.2 - 2026-12-27

- **Session Fatigue Early Warning**:
  - Added proactive early-warning rule: when a chat accumulates heavy load (>=6 heavy turns, >=3 attached archives, or history compaction), warn the user at the start of the reply, commit a clean checkpoint, and recommend switching to a fresh session so zero progress is lost.
- **Version Metadata Sync**:
  - Synced version strings across `SKILL.md`, `README.md`, `scripts/README.md`, and `scripts/self_test.py` to `v1.3.2`.

## v1.3.1 - 2026-12-27

- **4-Way Overflow Budget (Tool/Error Log Truncation)**:
  - Added 4th overflow guard: redirect verbose logs/tracebacks to `cache/last_error.log` and inspect only the last 20–30 lines plus ±15 lines around the failing line (never dump whole files or raw stacks into chat).
- **Error-Loop Circuit Breaker**:
  - Hard-capped identical error retries to 1 focused fix per turn; repeating errors immediately trigger Phase 3 rollback or `STATE=blocked`.

## v1.3.0 - 2026-12-27

- **Top-Level Hard Output Contract (`MANDATORY VISIBLE OUTPUTS`)**:
  - Pinned 4 non-negotiable visible outputs to the top of `SKILL.md` to eliminate instruction dilution: Phase 0 Permission Report, Phase 1 `B2B_ORIGIN.md` issuance + `ORIGIN_SHA256` (blocks `T01`), Brick `END` Evidence Triple, and visible `[B2B:RECALL:AUDIT]` receipt at `[CKPT]` and before Phase 4 delivery.
- **Full Heavy Armor Expansion (5 Scripts + `self_test.py`)**:
  - Added `scripts/snapshot_ckpt.py` for atomic `snapshots/committed/` swap (`commit` / `rollback`) and clean single-slot `.zip` packaging (`pack`).
  - Added `scripts/self_test.py` for one-command cross-platform verification of all 5 scripts.
  - Upgraded `scripts/drift_diff.py` with `--scan-release` to scan actual `release/` code against `FORBID_REGEX:` bans in `B2B_ORIGIN.md`.
  - Upgraded `scripts/pre_end_check.py` with optional `node --check` for `.js` files and broken relative Markdown link detection.
- **Protocol & Cloud/Cross-Platform Hardening**:
  - Added Phase 0 **Mandatory Script Discovery** (locate/copy `scripts/` into `<work_root>/tools/scripts/`).
  - Fixed volatile sandbox `B2B_STATE.md` survival (rolling CWD copy, excluded from `release/` and `.zip`).
  - Added `[B2B:ORIGIN:AMEND]` formal amendment flow for legitimate user requirement changes.
  - Added concrete **Hard Single-Brick Budget** (~300 lines / 3 files / ~12KB).
  - Replaced legacy v1.0 `B2B_INDEX` examples with `B2B_STATE.example.md` and `B2B_STATE.completed.md`.

## v1.2.1 - 2026-12-27

- **Phase 0 Host Tool & Persistence Permission Pre-Flight**:
  - Added mandatory host capability & commit-permission check before staging any work, preventing wasted runs when a session only has temp/staging writes.
  - Added **Permission Request Gate**: forbids unauthorized privilege escalation; halts upfront to request user authorization or confirm an offline export fallback.

## v1.2.0 - 2026-12-27

- **Physical Control-Plane Split (`B2B_ORIGIN.md` vs `B2B_STATE.md`)**:
  - Separated immutable origin truth (`B2B_ORIGIN.md`: `IMMUTABLE_ANCHORS`, `SENTINEL_REGISTRY`, `STOP_CONDITIONS`, protected by `ORIGIN_SHA256` and `chmod 444`) from rolling execution state (`B2B_STATE.md`).
- **Active Origin Recall (5 Triggers + 3-Tier Auto-Read Chain)**:
  - Model now proactively recalls `B2B_ORIGIN.md` at 5 mandatory checkpoints (periodic `[CKPT]`, uncertainty/compaction, before high-risk actions, before recovery, cross-session switch).
  - Added 3-tier auto-read chain: local control dir -> volatile cloud CWD/mount -> `[B2B:RECALL:ORIGIN]` prompt in chat-only Mode B.
- **Cloud Isolation Matrix**:
  - Formalized isolation rules across volatile cloud sandboxes (`/tmp/` build + single Phase 1 `B2B_ORIGIN.md` export + rolling single-slot `<project>_ckpt_latest.zip`), cloud containers/Git repos (`.b2b/`), and chat-only Mode B.
- **Full Heavy Armor Scripts (`scripts/`, 4 stdlib Python 3 hooks)**:
  - Added `lock_guard.py` for hard `.b2b.lock` dirty-state locking (`check` / `acquire` / `release`).
  - Upgraded `pre_end_check.py` to block `B2B_ORIGIN.md` / `B2B_STATE.md` / `.b2b.lock` leaks and validate UTF-8 encoding plus critical HTML tag balance.
  - Upgraded `fingerprint_sign.py` with `--file` mode for `ORIGIN_SHA256` signing/verification.
  - Upgraded `drift_diff.py` to verify `B2B_ORIGIN.md` against `ORIGIN_SHA256` in `B2B_STATE.md` and emit 3-line `ALIGNED / DRIFT / ACTION` audits.
- **Docs & Examples**:
  - Added `examples/B2B_ORIGIN.example.md`; updated `examples/MODE_B_CHAT.example.md`, `examples/DRIFT_AUDIT.example.md`, `scripts/README.md`, and bilingual `README.md`.

## v1.1.0 - 2026-12-27

- Added mandatory **Evidence Triple** (`target_path`, `check_cmd`, `observed_result`), `STOP_CONDITIONS`, **Downgrade Approval Gate**, **No Full-Preload & 3-Way Overflow Budget**, and **Probe Before Commit**.
- Added `guard_tier: light | heavy` with initial 3 Python 3 scripts (`pre_end_check.py`, `fingerprint_sign.py`, `drift_diff.py`) and honest degradation to `light (unverified-hook)`.
- Generalized `Companion Boundary` into a wrapper-only multi-skill compatibility contract.

## v1.0.0 - 2026-12-27

- Initial public release of the `brick-by-brick` execution kernel (`SKILL.md`), Mode A / Mode B architecture, atomic snapshot swap, `GLOBAL_ANCHORS`, `DEAD_ENDS`, `deps`, and `[CKPT]` checkpoints.
