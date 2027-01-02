## [5.3.0] - 2027-01-02

### Added
- **Verification-to-Commit Gate Binding (`runtime/gate_state.py`, `runtime/ledger_runtime.py`, `runtime/verify_gate.py`)**: Binds latest verification decisions directly to `COMMIT_ALLOWED` and `COMMITTED` ledger transitions; prevents committing stale, pending, rejected, or tampered brick results while preserving backward compatibility for legacy projects without enabled gates.
- **R01 Redacted Field Report & Isolated MCP Usage Telemetry (`runtime/field_report.py`)**: Strict allowlist + fixed-enum `task_category` + double-pass redaction, 6-state event outcomes, EV receipt vs ledger source separation, Mode B `protocol_self_report` template, and dynamic adaptive usage log cap (`env > .b2b/config.json > dynamic`).
- **R02 Verification Integrity Guard (`runtime/verify_integrity.py`)**: Protected `.b2b/acceptance_contract.json` hash lock, distinction between observed runtime checks vs caller-declared checks in strict mode, and non-blocking Python AST structural review signals.
- **R03 Independent Review Protocol (`runtime/independent_review.py`)**: Read-only review packets excluding executor self-evaluation, `.b2b/independent_reviews.jsonl` verdict binding (`APPROVED` / `REJECTED` / `NEEDS_CHANGES` / `CONFLICT` / `STALE_REVIEW` / `RISK_ACCEPTED_NOT_APPROVED`).
- **R04 Offline-Safe Version Discovery & Cumulative Diff (`runtime/update_check.py`)**: Passive non-blocking 24h cached update notice with persistent opt-out (`--disable` / `B2B_OFFLINE=1` / `B2B_NO_UPDATE_CHECK=1`), numeric prerelease ordering, and zero auto-download/auto-overwrite.
- **R05 Explicit Verified Release Downloader (`runtime/safe_download.py`)**: HTTPS + host allowlist + redirect/size caps + SHA-256 verification + atomic exclusive publish (`os.link` / `O_CREAT|O_EXCL`), never unpacks or overwrites existing installations.
- **R06 Layered MCP Toolset (`integrations/mcp_server.py`)**: `full` (default, 55 tools, 27,532 UTF-8 schema bytes) and `core` (13 lifecycle tools including `b2b_init`, 6,763 UTF-8 schema bytes, -75.4% UTF-8 schema bytes) with explicit switch hints and unified `CLI > env > .b2b/config.json > full` priority.
- **Three-Stage Multi-Agent & Single-Agent Four-Turn Charter Bundle (`runtime/charter_bundle.py`)**: Master Project Plan -> Worker Execution Plan -> Master Sealed Implementation Charter & hard anti-cheat gates with canonical SHA-256 sealing and path-traversal protection.
- **Local Web Control Panel (`runtime/control_panel.py`) & Read-Only External Skill Auditor (`runtime/skill_audit.py`)**: Strictly `127.0.0.1`-only session-token-protected panel with cross-process atomic `.b2b/config.json` locking, plus non-executing static skill compatibility/security scan with resource caps.

### Verification
- Full regression suite: **275 / 275 PASS** under `-W error::ResourceWarning` (Python 3.10+ stdlib only, zero third-party runtime dependencies).
- Heavy Armor self-test: **5 / 5 PASS**; `scripts/pre_end_check.py`: **PASS**.
- Note: R07 3-arm live model evaluation harness is included as scaffolding; live cross-model empirical trials remain scheduled for the post-release evaluation phase.

## [5.2.2] - 2026-12-31
### MCP Path Boundary, Read-Only Global Memory & Cross-Platform Hardening
- **[P1] MCP Export Path Boundaries** (`integrations/mcp_server.py`): Enforced `_resolve_bounded_path()` (`realpath` + cross-platform drive + `commonpath`) on `b2b_export_dashboard(output_path)` and `b2b_archive_export(output_zip_path)`, closing arbitrary host file writes outside `project_root`.
- **[P1] True Read-Only Global Memory Audit & Retrieval** (`runtime/memory_separation.py`, `integrations/mcp_server.py`): Added `GlobalMemoryStore(..., read_only=True)` auto-detecting read-only `memory_root` mounts, lock-free `_inspect_pending_unlocked()`, and read-only `audit_status(apply_recovery=False)` / `retrieve_namespace()`. Both `b2b_memory_audit` and `b2b_memory_gateway_read` now run cleanly under `chmod 555` with zero writes and zero `.global_memory.lock` creation, while Failing Closed on pending uncommitted WAL.
- **[P2] Cross-Platform Windows/macOS Hardening** (`scripts/lock_guard.py`, `scripts/snapshot_ckpt.py`, `pyproject.toml`): Fixed Windows `msvcrt.locking` in `_metadata_guard()` (ensuring 1-byte file size, `os.lseek(0)`, `EACCES`/`EAGAIN`/`EDEADLK` contention handling, and explicit `LK_UNLCK` on exit), switched `snapshot_ckpt.py` to retry-protected `win_safe_replace`, and added `MacOS` + `Microsoft :: Windows` classifiers alongside `Linux` (with `.github/workflows/ci.yml` testing `ubuntu`/`macos`/`windows` × Python `3.10`–`3.13`).

## [5.2.1] - 2026-12-31

Local stable scope covers trusted Linux x86_64 workspaces, CPython 3.12 and 3.13.
Stop if the source ledger is missing, empty or shorter than the existing projection.
Preserve previous data on recovery conflicts. Align Skill collision handling with
the runtime. Add a repeatable standard-I/O acceptance harness and four tests.
See AUDIT_V5.2.1.md for migration and remaining limitations.

## [5.2.0] - internal validation milestone

Use one verified pass per ordinary state append to find the previous hash,
current state and matching idempotency key. Check replay against the same head.
Repair a missing projection before finishing a subsequent distinct write.
Stage ZIP and delta restores with backups and compensation on replacement errors.
Eight new tests cover torn records, projection gaps, batch rollback and process exit.

## [5.1.8] - internal validation milestone

Serialize competing file metadata operations and check scheduler claims under
the ledger lock. Honor the original lease expiry and require a release token.
Coordinate checkpoint saves and recovery. Record archive digests and preserve
interrupted directory swaps. Eight additional local concurrency and recovery tests.

## [5.1.7] - 2026-12-31

### Release candidate for trusted local workspaces

- Require server-defined verifier IDs for MCP verification and wave integration.
  Local CLI commands are unchanged. See README for client migration.
- Validate actual brick state under the ledger lock after idempotency resolution.
  Preserve explicit project adoption, recipe setup and replan paths.
- Inspect ledger, database and WAL through a temporary copy for read-only comparison.
- Reject links in snapshot inputs and preflight delta integrity before restoration.
- Distinguish local evidence from independent verifier callbacks and require an
  external key for strict operation. Prior memory revisions remain readable.
- Add 20 regression tests. Correct YAML front matter and package metadata.
  See AUDIT_V5.1.7.md for the test matrix and remaining validation work.

## [5.1.6] - 2026-12-31
### Stabilization and release review
- Check every projected event and brick against the verified ledger; rebuild the
  existing SQLite database in one transaction, without replacing WAL files.
- Reconcile after a failed projection when an identical idempotent retry occurs;
  refuse appends to an invalid ledger.
- Distinguish process-bound runtime locks from expiring CLI/brick leases.
- Stage Track A rollback copies before moving the prior release; recover a
  previous committed directory after an interrupted directory swap.
- Count truncation markers inside textual context budgets and remove the minimum
  shared-memory allowance that exceeded small handoff budgets.
- Return rejected verifier receipts on process launch failure or timeout.
- Implement the documented `replay --compare-live` CLI check and nonzero failure
  exit, including when the existing SQLite projection differs.
- Include the runtime's required scripts in wheels and verify installed CLI,
  MCP and ledger smoke paths. Add nine regression tests, retaining all earlier
  test assertions; adapt one old SFT fixture to generate a valid unredacted
  ledger record. Total: 136 unit tests. Remains Beta; see audit report.

## [5.1.5] - 2026-12-31
### Memory–Task Lifecycle Reliability
- **Audited temporal revisions:** Verified facts may replace earlier values across independent tasks. The signed promotion record includes the before/after digests of affected facts; old audit entries and task ledgers remain unchanged. Integrity is checked before each promotion and after reopening.
- **Read-only shared memory:** Global retrieval no longer changes shared access counters or rewrites the fact projection. Task-local Mode C retains its existing access tracking. The fact-text character budget includes the record separator and reports the actual consumed characters.
- **Recovery commit boundary:** Preserve the committed projection when recording the post-commit WAL marker fails. Roll back only before a valid signed audit commit; keep the backup until the terminal WAL marker. If a committed projection or necessary backup is missing, stop and require operator recovery instead of generating a substitute fact.
- **Complete status reporting:** Existing CLI and MCP memory-audit operations now report recovery state and namespace integrity in addition to the audit chain.
- **Regression evidence:** Seven lifecycle tests (cross-task update, v5.1.4 history compatibility, read independence, both commit windows, task archive independence, audit coverage and text budget). Total: 127 project unit tests, five script self-tests. Existing CLI and MCP names retained; no added dependencies.

## [5.1.4] - 2026-12-28
### Security & Trust Boundary Closure (`Memory Integrity & MCP Hardening`)
- **[P0] Full-Field Memory Integrity + Keyed HMAC Audit Chain + Security Event Logging** (`runtime/memory_separation.py`): `compute_fact_integrity_sha256()` now covers all 15 semantic and retrieval-affecting fields (`fact_id`, `namespace`, `subject`, `predicate`, `value`, `tier`, `keywords`, `tags`, `links`, `priority`, `status`, `valid_to`, `needs_review`, `inclusion_group`, `source_turn`). Every entry in `promotion_audit.jsonl` is signed with keyed HMAC-SHA256 (`audit_hmac_sha256`) supporting external key boundary injection via `B2B_AUTHORITY_KEY_HEX` or `authority_key_path`, and every integrity violation logs a structured incident to `security_events.jsonl`.
- **[P0] Structured Evidence Verification + Anti-Fiction/Negation Guard** (`runtime/memory_separation.py`): `_evidence_substantiates_claim()` now requires structured JSON/JSONL records or explicit structured assertion lines (`subject.predicate = value` / `subject predicate: value`) and rejects files containing fiction/negation markers (`fictional`, `no observational support`, `just words`, `not verified`, `unverified`, `false claim`, etc.).
- **[P0] Fail-Closed Shell Blocking & Command Allowlist in General MCP Tools** (`integrations/mcp_server.py`): `b2b_verify` and `b2b_merge_wave` now Fail-Closed reject `allow_shell=True` unless the server operator explicitly sets `B2B_MCP_ALLOW_SHELL=1`, block shell metacharacters, and enforce a verifier command allowlist (`B2B_MCP_ALLOWED_VERIFIERS` extensible).
- **[P1] Complete CLI & MCP Lifecycle Wiring** (`runtime/b2b_runtime.py`): Fixed `handoff` CLI dispatch to forward `memory_root`, `task_id`, `memory_namespace`, `task_token`, and `require_task_token`; enforced `require_task_token` on `plan-next`; added end-to-end CLI & MCP acceptance tests.
- **[P2] Cryptographic & Concurrency Hardening**: Bound `task_token` to `(task_id, workspace_scope, token_version)` via canonical JSON HMAC, switched `_receipt_path()` to collision-free canonical JSON hashing, added `B2B_MCP_STRICT_ROOTS=1` server-side root pinning, and held `GlobalMemoryStore._lock()` atomically across WAL recovery + integrity check + retrieval (`120/120` strict tests passing).

## [5.1.3] - 2026-12-28
### Tamper-Proof Memory Reads, Capability Tokens, Claim-Evidence Binding & Crash-Proof 2PC
- **[P0] Read-Time Tamper Detection (`GlobalMemoryStore.verify_namespace_integrity`)**: Every `PROMOTED` record in `promotion_audit.jsonl` now persists `content_sha256` and promoted fields. `retrieve_namespace()` and `MemoryGateway.read_for_task()` verify the 256-bit audit chain AND every fact's recomputed `content_sha256` before returning any memory — Fail-Closed (`TAMPERED_MEMORY_FACT_DETECTED`) if `facts.jsonl` is modified on disk.
- **[P0] Claim-to-Evidence Binding (`MemoryVerificationAuthority`)**: `verify_and_attest()` now verifies that `evidence_files` actually substantiate the candidate claim (blocking unrelated plain-text files with `EVIDENCE_DOES_NOT_SUBSTANTIATE_CLAIM`).
- **[P0] Anti-Task-Impersonation via HMAC-SHA256 Capability Tokens**: `GlobalMemoryStore.save_acl_policy()` / `issue_task_token()` issue server-side 256-bit `task_token` bound to `(task_id, authority_key)`. MCP memory tools (`b2b_memory_stage`, `b2b_memory_verify_candidate`, `b2b_memory_promote`, `b2b_memory_gateway_read`) enforce `require_task_token=True` and support server-pinned `B2B_MEMORY_ROOT` / `B2B_TASKS_ROOT` environment variables.
- **[P0] Removed Arbitrary Shell Execution from MCP Verify**: Completely removed `check_cmd` and `allow_shell` from `b2b_memory_verify_candidate` and `MemoryVerificationAuthority.verify_and_attest()`.
- **[P1] Crash-Proof 2PC WAL Recovery Across Post-Audit Crash Window**: `recover_pending_promotions()` now checks `promotion_audit.jsonl` for `tx_id` FIRST — rolling forward and finalizing if the audit commit already landed before a crash, and rolling back `facts.jsonl` only when audit did not commit.
- **[P1] Full Core Lifecycle Wiring**: Wired `memory_root`, `task_id`, `task_token`, and `memory_namespace` across `scheduler.plan_next()`, `b2b_runtime.py handoff`/`plan-next`, and MCP `b2b_handoff`/`b2b_plan_next`.
- **[P2] Unified Documentation Metrics**: Synchronized all `README.md`, `CHANGELOG.md`, and `mcp_server.py` counts (`119/119` tests, `44` MCP tools, `v5.1.3`).

## [5.1.2] - 2026-12-28
### True Security Closure, Atomic 2PC WAL & Core Lifecycle Integration
- **[P0] Anti-Self-Certification & Independent HMAC Verification Authority (`runtime/memory_separation.py`)**: Disabled `TaskWorkspace.stage_and_verify_candidate()` (`PermissionError: SELF_CERTIFICATION_FORBIDDEN`). Introduced `MemoryVerificationAuthority` backed by an authority-only 256-bit HMAC key (`<memory_root>/.authority_key`, `0o600`), executing real `verify_gate.verify_brick()` mechanical checks (or trusted server-side verifier callables) and issuing unforgeable HMAC-SHA256 receipts verified by `MemoryGateway`.
- **[P0] Server-Side Fail-Closed ACL (`<memory_root>/acl_policies.json`)**: Removed caller-supplied `can_promote`, `write_namespaces`, and `read_namespaces` parameters from MCP (`b2b_memory_promote`, `b2b_memory_gateway_read`) and CLI (`memory-promote`, `memory-read`). Callers pass only `task_id`; policies are managed strictly on the server side (`GlobalMemoryStore.save_acl_policy` / admin `memory-acl-set`). Replaced `b2b_memory_stage_verify` with `b2b_memory_stage` + `b2b_memory_verify_candidate` (44 MCP tools, `SERVER_VERSION = "5.1.2"`).
- **[P1] Crash-Recoverable Atomic 2-Phase Commit WAL (`promotion_wal.jsonl`)**: `write_verified_fact()` now executes `PROMOTION_PREPARED -> FACT_PERSISTED -> AUDIT_COMMITTED -> PROMOTION_FINALIZED` with pre-write `facts.jsonl` snapshot rollback on any exception (e.g., `OSError`) and automatic startup/read recovery (`recover_pending_promotions()`), guaranteeing zero un-audited facts after crashes.
- **[P1] Fix `causal_bisect.py` Early Return on Healthy Final State**: `full_linear_verify=True` no longer early-returns when the final state is healthy, guaranteeing detection of transient/recovered failures (e.g., fails at idx 5, recovers by idx 19).
- **[P1] Collision-Free Hex Encoding for Task IDs**: Added `encode_task_dirname()` (`task_<utf8_hex>`) and `decode_task_dirname()`, preventing case-insensitive collisions (`TaskA` vs `taska`) and path traversal.
- **[P1] Core Runtime Lifecycle Integration**: Wired `MemoryGateway` directly into `context_gateway.build_handoff_package()` and `b2b_runtime.py handoff --memory-root ...` so core brick handoffs automatically pull ACL-gated `SHARED_MEMORY`.

## [5.1.1] - 2026-12-28
### Security & Architecture Closure Patch
- **[P0] Collision-Free Reversible Namespace Encoding (`runtime/memory_separation.py`)**: Replaced `.replace(":", "__")` with `encode_namespace_dirname()` (`ns_<utf8_hex>`) and `decode_namespace_dirname()`, eliminating cross-namespace directory collision (`team:alpha` vs `team__alpha`) on both case-sensitive and case-insensitive filesystems.
- **[P0] Fail-Closed Default ACL (`TaskMemoryPolicy`)**: Changed default policy for unregistered tasks to `read_namespaces=()`, `write_namespaces=()`, `can_promote=False`. Every read, write, and promotion now requires explicit least-privilege authorization.
- **[P0] Cryptographic Ledger-Bound Promotion Receipts**: `TaskWorkspace.stage_and_verify_candidate()` writes a `MEMORY_CANDIDATE_VERIFIED` event to the task's hash-chained `.b2b/events.jsonl` ledger and binds a full 64-hex (256-bit) SHA-256 receipt (`task_id | candidate_id | event_seq | ledger_hash | content_sha256`). `MemoryGateway.promote_verified_candidates()` verifies the task ledger chain, event sequence, event type, `ledger_hash`, recomputed `content_sha256`, and receipt hash — blocking forged or post-staging tampered candidates.
- **[P1] Full 256-Bit Audit Chain & Fail-Closed Pre-Write Verification**: Upgraded `promotion_audit.jsonl` from 16-hex (64-bit) to full 64-hex (256-bit) SHA-256 and enforced `verify_audit_chain()` inside the cross-process lock before every write (`REJECTED_CORRUPTED_AUDIT_CHAIN`).
- **[P1] Runtime CLI & MCP Server Integration**: Wired `memory-stage`, `memory-promote`, `memory-read`, and `memory-audit` into `runtime/b2b_runtime.py` and exposed `b2b_memory_stage_verify`, `b2b_memory_promote`, `b2b_memory_gateway_read`, and `b2b_memory_audit` in `integrations/mcp_server.py` (43 MCP tools, `SERVER_VERSION = "5.1.1"`). Added `LedgerRuntime.read_events()`.
- **[P1] Honest Monotonicity Semantics (`runtime/causal_bisect.py`)**: Added explicit `monotonicity_status` (`assumed_monotonic`, `sampled_no_anomaly`, `non_monotonic_detected`, `verified_linear`) and `full_linear_verify=True` mode; sampled runs now return `monotonic=None` rather than falsely claiming `True`.
- **[P2] Benchmark Version Consistency**: Synced `benchmarks/run_suite.py` `SUITE_VERSION` to `5.1.1`.

## [5.1.0] - 2026-12-28

### Added — Memory-Task Separation Architecture & Engineering Hardening
- **`runtime/memory_separation.py`**: Physically separates long-term shared memory from isolated per-task execution via `GlobalMemoryStore` (independent storage root, namespaces, independent `FileLock`, SHA-256 hash-chained `promotion_audit.jsonl`, auto-redaction), `TaskWorkspace` (isolated per-task ledger & `.b2b/candidate_memory.jsonl` staging), and `MemoryGateway` (namespace read/write ACL, hard retrieval budget, and `Verified Memory Promotion Pipeline` requiring `verified=True`, `tier=="CONFIRMED"`, and non-empty `evidence_hash`).
- **`references/MEMORY_TASK_SEPARATION.md`**: Progressive-disclosure reference sheet for `v5.1.0`.
- **`tests/test_v510_features.py`**: Strict unit tests covering physical separation, ACL enforcement, anti-poisoning promotion gates, multi-task concurrent promotion safety, non-monotonic causal bisect fallback, and Beta metadata.

### Hardened
- **`runtime/causal_bisect.py`**: Added non-monotonicity detection (`monotonic=False`) and automatic linear scan fallback (`fallback_used="linear_scan"`, reporting `failure_transitions`) for flaky/oscillating traces.
- **`pyproject.toml` & `README.md`**: Adjusted PyPI classifier to `Development Status :: 4 - Beta`; explicitly documented offline deterministic micro-benchmark scope and deterministic rule-based `meta_harness.py` tuning.

# Changelog

## [5.0.0] - 2026-12-28
- Added `runtime/hypothesis_evoi.py`: append-safe `.b2b/hypotheses.jsonl` ledger with EVOI gating (`ASK_USER_CLARIFY` vs `PROCEED_WITH_DEFAULT` + rollback boundary) and falsification probe tracking.
- Added `runtime/causal_bisect.py`: O(log N) binary-search Trace Causal Bisect, Counterfactual Replay, and causality-gated antibody promotion into `.b2b/antibodies.json`.
- Added `runtime/meta_harness.py`: offline cross-project trace distillation generating `.b2b/profile_tuned.json` drafts requiring explicit human approval (`approve_tuned_profile`).
- Added `runtime/macro_compiler.py`: cross-project procedural memory compiling verified DAG subgraphs into parameterized Playbooks under `recipes/compiled/`.
- Added `runtime/orthogonal_core.py`: three unified Anti-Bloat Consolidation Facades (`HomeostasisController`, `ContextPipeline`, `DeterministicGate`) verified through the `benchmarks/run_suite.py` v5.0 ablation admission gate (`KEEP_IN_CORE`).
- Added `references/COGNITIVE_HORIZON_V5.md` and `tests/test_v500_features.py` (112/112 strict tests).

## [4.0.0] - 2026-12-28
- Added `runtime/git_merge_driver.py`: dedicated 3-way Git Merge Driver for `.b2b/events.jsonl` preserving single-source-of-truth semantics, deduplicating `idempotency_key`, sorting causally, re-numbering `seq`, and re-sealing the SHA-256 hash chain.
- Added `runtime/antibodies.py`: adaptive immune library (`.b2b/antibodies.json`) compiling `DEAD_ENDS` patterns into O(1) regex & Python AST-call rules with TTL time-decay pruning.
- Added `runtime/sleep_consolidate.py` & `runtime/sft_exporter.py`: pure-stdlib 64-hash N-gram MinHash deduplication, offline `lessons.md` sleep consolidation, `b2b export-sft` (verified-only + `RedactionEngine` + MinHash JSONL), and `--format toon` ultra-compact output.
- Added `runtime/watch_otel.py`: OpenTelemetry GenAI/MCP semantic JSONL span exporter (`b2b export-otel`) and local read-only `127.0.0.1` SSE observability server (`b2b watch`).
- Added `references/TEAM_IMMUNITY_SFT_OTEL.md` and `tests/test_v400_features.py` (106/106 strict tests).

## [3.5.0] - 2026-12-28
- Added `runtime/swarm_speculator.py`: pure-stdlib rolling-horizon Draft-Verify swarm speculator with isolated staging, adaptive lookahead `k`, Spatial Branch-List rescue, suffix-only rollback, and Appendix B kill-switch (`max_spec_waste_ratio` / consecutive rollbacks -> `k=0`).
- Added `runtime/pheromone_thermostat.py`: six-channel MAX-MIN PheromoneField (`.b2b/pheromone_field.json`), incentive-compatible `GOAL_WEIGHTS` Deficit Bounty ranking, bounded PID closed-loop thermostat with Anti-windup + Hysteresis + annealing, auditable `SYNTHETIC_STIMULUS_APPLIED` ledger events, and `--no-adaptive` lock.
- Added `runtime/elites_archive.py`: pure-JSON MAP-Elites 2D Quality-Diversity Archive (`.b2b/elites_grid.json`), `# EVOLVE-BLOCK-START` / `# EVOLVE-BLOCK-END` zero-outside-byte-modification enforcer, and Red-Team reproducible-only scoring.
- Added `references/SWARM_CONTROL_AND_EVOLUTION.md` and `tests/test_v350_features.py` (100/100 strict tests).

## [3.4.0] - 2026-12-28
### Added
- **Four Optional Heavy Reference Plugins (`plugins/`, 100% automatic Lite fallback)**:
  - `plugins/verifier_cdp.py`: Headless Chromium CDP console/overflow verifier emitting standard `external_verifiers` receipts, auto-degrading to zero-dep static HTML audit when Playwright/Chromium is unavailable.
  - `plugins/memory_hybrid.py`: `HybridMemoryBackend` with pure-stdlib **1-bit ISBC binary fingerprints** (`int` bitmask + `.bit_count()` Hamming distance, zero NumPy) and **Matryoshka (MRL) 64/128/256-bit prefix truncation** (32x smaller than float32).
  - `plugins/lease_redis.py`: Multi-host Redis NX+EX `LeaseBackend` with automatic `LocalFileLeaseBackend` fallback.
  - `plugins/routing_telemetry.py`: `.b2b/events.jsonl` failure-rate telemetry routing with **minimum dwell-time Hysteresis** anti-chatter protection.
- **Elastic Prefix Context Compression (`runtime/context_gateway.py`)**: Added `build_elastic_prefix_package()` preserving `B2B_ORIGIN.md` as an immutable Attention Sink, prioritizing Heavy Hitters + active sliding window, compressing older bricks to 1-line hash digests, and supporting `raw_context=True` bypass.
- **LoRA-Style Base+Delta Snapshots (`runtime/snapshot_backend.py`)**: Added `BaseDeltaSnapshotBackend` with content-addressed frozen base blobs + compact JSON delta snapshots (`get_snapshot_backend(..., mode="base_delta")`).
- **Docs**: Added `references/HEAVY_PLUGINS_AND_COMPRESSION.md`.

## [3.3.0] - 2026-12-28
### Added
- **Public Reproducible 4D Benchmark & Ablation Suite (`benchmarks/run_suite.py`)**: Zero-dependency offline deterministic benchmark measuring (1) DAG prerequisite ordering, cross-file semantic regression & premature-victory guard, (2) 50-turn bi-temporal memory updates, anti-poisoning, alias/1-hop recall & abstention, (3) anti-test-tampering, OWASP LLM01 fencing & secret redaction, and (4) Score-vs-Expenditure cost curve + per-component Ablation Matrix.
- **Automated Report Export & CLI**: Exports raw `benchmark_results.json` and README/site-ready `BENCHMARK_REPORT.md` via `benchmarks/run_suite.py --out-dir` or `b2b benchmark`.
- **Docs**: Added `references/BENCHMARKS_AND_ABLATION.md`.

## [3.2.0] - 2026-12-28
### Added
- **Zero-Dependency Packaging (`pyproject.toml`)**: Standard PEP 517 package with `dependencies = []`, exposing global `b2b` and `b2b-mcp` console scripts for `uvx`, `pipx`, and offline `pip install --no-deps .`.
- **Official MCP Registry Metadata (`server.json`) & `--print-config`**: Added reverse-DNS `io.github.Gg22333/brick-by-brick` registry manifest and `b2b-mcp --print-config cursor|claude-desktop|claude-code|gemini-cli|antigravity` (`--local` supported, `SERVER_VERSION = "3.2.0"`).
- **GitHub Action CI Gate Template (`.github/workflows/b2b-ci-gate.yml`)**: Zero-dependency PR quality gate running ledger `replay --compare-live`, `goal-audit`, `pre_end_check.py`, and strict `-W error::ResourceWarning` unit tests.
- **Docs**: Added `references/DISTRIBUTION_AND_CI.md`.

## [3.1.0] - 2026-12-28
### Added
- **Goal-Weighted Horizon Engine (`runtime/goal_horizon.py`)**: Parses and normalizes `GOAL_WEIGHTS` from `plan.json` or `B2B_ORIGIN.md`, runs `evaluate_goal_coverage()` to block premature victory (`HORIZON_INSUFFICIENT`), and proposes deficit-ranked extensions under `EXTEND_HORIZON_GATE` (`max_extensions` anti-scope-creep brake).
- **Loop Engineering & Referee Gates (`runtime/scheduler.py`)**: Integrated `audit_goal_horizon()`, `extend_horizon()`, `verify_with_referee()` (Evaluator Split, Zero-Trust Fast Loop mechanical receipt, Blue-Red-Mechanical Referee scoring, Slow Loop promotion gate), `detect_no_progress()` (`NO_PROGRESS_HALT`), and global `--no-adaptive` kill-switch on `plan_next()`.
- **CLI, 39 MCP Tools & Docs**: Added `goal-audit` / `extend-horizon` CLI commands, `b2b_goal_audit` / `b2b_extend_horizon` MCP tools (**39 tools**, `SERVER_VERSION = "3.1.0"`), and `references/GOAL_HORIZON_LOOP.md`.

## [3.0.0] - 2026-12-28
### Added
- **Cross-Tool Open Archive Protocol (`runtime/open_archive.py`)**: Portable `.b2b-archive.zip` (`b2b-open-archive-3.0`) with file SHA-256 manifest, redaction-on-export, Zip-Slip defense, and Host A -> Host B deterministic resume.
- **Multi-Host Adapter Generator (`runtime/host_adapters.py`)**: Idempotent marker-based generators for `AGENTS.md`, Claude Code (`CLAUDE.md` + `.claude/settings.json`), Cursor (`.cursor/rules/brick-by-brick.mdc`), Gemini CLI (`GEMINI.md`), Codex CLI (`CODEX.md`), and Copilot.
- **Offline Deterministic Replay (`runtime/replay_engine.py`)**: Zero-LLM replay of `.b2b/events.jsonl` up to any `seq`, live SQLite parity verification, and `.b2b/REPLAY_REPORT.md` export.
- **Scenario Recipes Library (`runtime/recipes.py`)**: 5 ready-to-use workflows (`large_refactor`, `batch_io_etl`, `long_research_report`, `fullstack_webapp_release`, `course_study_pack`) plus `examples/quickstart_60s.py`.
- **CLI & MCP Expansion**: Added `archive-export`, `archive-import`, `emit-hosts`, `replay`, `recipe-list`, `recipe-apply` CLI subcommands and expanded MCP server to **37 tools** (`SERVER_VERSION = "3.0.0"`).

## [v2.9.0] — 2026-12-28 (Optimistic Rollback Capsules, Cross-File Semantic Conflict Detection, Model Routing & Graceful Partial Delivery)
- **Risk-Tiered Optimistic Execution & Pluggable Snapshots (`runtime/snapshot_backend.py`)**: Added `evaluate_optimistic_policy()` (eliminating approval fatigue on reversible local edits while keeping hard gates for irreversible/external actions) plus `SnapshotBackend` ABC, Lite `ZipSnapshotBackend` (Zip-Slip-safe atomic restore), and Heavy `GitWorktreeSnapshotBackend` (with automatic fallback).
- **Cross-File Semantic Conflict Gate (`runtime/semantic_contract.py` + `merge_wave`)**: Extracts exported symbol/signature digests via Python `ast` and JS/TS/JSON parsers (`capture_contract_baseline`, `detect_semantic_conflicts`) and integrates directly into `merge_wave(..., contract_baseline=...)` to Fail-Closed and roll back on breaking cross-file API drift.
- **Brick-Level Model Tier Routing (`runtime/routing_advisor.py` + `plan_next`)**: Added pluggable `RoutingAdvisor` ABC and `StaticRoutingAdvisor` recommending `fast` / `standard` / `reasoning` per brick based on complexity, retries, merge wave, and budget pressure, automatically attached to `plan_next()` results.
- **Graceful Degradation & Partial Delivery (`build_partial_delivery_report`)**: Seals `.b2b/PARTIAL_DELIVERY.md` and `PARTIAL_DELIVERY_SEALED` ledger event separating verified shippable bricks from isolated blocked bricks with exact resume instructions.
- **32 MCP Tools & CLI Subcommands**: Added `b2b_snapshot`, `b2b_semantic_check`, `b2b_route_brick`, `b2b_partial_delivery` (`SERVER_VERSION = "2.9.0"`), CLI commands (`snapshot-create`, `snapshot-restore`, `partial-delivery`), and `references/OPTIMISTIC_ROUTING_AND_CONTRACTS.md`.

## [v2.8.0] — 2026-12-28 (Mode C: Long-Horizon Same-Identity Conversational Memory & Anti-Drift Protocol)
- **Mode C Memory Engine (`runtime/memory_engine.py`, `MemoryBackend` ABC + `StdlibMemoryBackend` Lite default)**:
  - **Bi-Temporal Fact Ledger (`.b2b/facts.jsonl`)**: Tracks `valid_from` / `valid_to` / `superseded_by` so preference updates close old facts cleanly without contradictions, and flags downstream `derived_from` facts with `needs_review=True` (Cascade Invalidation).
  - **3-Tier Epistemic Write Gate**: `CONFIRMED` persists as active; `INFERRED` quarantines as `PENDING_CONFIRMATION` until `confirm_fact()`; `HYPOTHETICAL` is rejected from persistence (zero joke/what-if poisoning). All fields are auto-redacted via `runtime/redaction.py`.
  - **Zero-Embedding Associative Retrieval**: Pure Python stdlib BM25 (CJK + Latin tokenizer) + Entity Alias Map (`.b2b/aliases.json`) + ACT-R recency/frequency boost + SillyTavern-style `scan_depth`, `inclusion_group` mutual exclusion, and strict `max_chars` budget + A-MEM Zettelkasten bidirectional 1-hop link expansion + abstention on unknown topics.
  - **Dynamic Session Blackboard & Thread Stack (`.b2b/session_state.json`)**: Tracks communication mode/tone and supports `push_thread()` / `pop_thread()` so off-topic tangents never pollute the main thread.
  - **Deterministic Near-End Re-Anchoring & Cross-Task Lessons**: `render_near_end_anchor()` fires on turn interval / user correction / post-compaction; `record_lesson()` persists deduplicated, redacted rules to human-editable `.b2b/lessons.md`.
- **30-Turn Mode C Benchmark (`examples/demo_memory_benchmark.py`)**: Zero-LLM deterministic regression benchmark verifying anti-poisoning, knowledge update, cascade invalidation, thread stack restoration, alias + A-MEM 1-hop recall, near-end OOC anchoring, and abstention.
- **28 MCP Tools & CLI Subcommands**: Added `b2b_mem_write_fact`, `b2b_mem_retrieve`, `b2b_mem_thread`, `b2b_mem_record_lesson`, `b2b_mem_reanchor` (`SERVER_VERSION = "2.8.0"`), matching CLI commands (`mem-write`, `mem-confirm`, `mem-retrieve`, `mem-thread`, `mem-lesson`, `mem-anchor`), and `references/MODE_C_MEMORY.md`.

## [v2.7.0] — 2026-12-28 (Security Hardening, Anti-Cheat Gates, Modular Lite/Heavy Profiles & Mid-Flight Adoption)
- **Zero-Dependency Secret Redaction (`runtime/redaction.py`)**: Added pluggable `RedactionHook` ABC and built-in `RegexRedactionHook` (Lite default) masking API keys, GitHub tokens, Bearer tokens, private key blocks, DB URIs, and secret assignments. Wired automatically into `LedgerRuntime.append_event()` and `dashboard_export.py`, with automatic fallback if a Heavy redaction hook fails.
- **OWASP LLM01 Untrusted-Data Fencing (`runtime/io_chunker.py`)**: Added `fence_untrusted_chunk()` and `read_chunk_fenced()` to wrap external input chunks in explicit `<<<B2B_UNTRUSTED_DATA ...>>>` delimiters and escape embedded closing tags.
- **Anti-Reward-Hacking & Non-Code Gates (`runtime/verify_gate.py`, `b2b-verify-gate-2.7.0`)**: Added `audit_test_integrity()` (AST/regex detection of dropped test assertions and broad `except Exception: pass` swallowing) and `verify_non_code_doc()` (required headings, CJK+Latin word bounds, placeholder zero-residue, minimum link checks), both folded into deterministic `input_hash` caching.
- **Modular Lite / Standard / Pro Profiles (`runtime/profile_config.py`)**: Persists per-module backend selections in `.b2b/config.json` (`--profile lite|standard|pro` + per-module overrides) with automatic graceful fallback to Lite defaults when optional Heavy dependencies are unavailable.
- **Mid-Flight Adoption, Delta Replan, `.gitignore` Guard & `AGENTS.md` (`runtime/project_init.py`, `runtime/scheduler.py`)**: Added `adopt_project()` (`b2b adopt`), `delta_replan_on_amend()` (`b2b delta-replan` selective DAG invalidation), idempotent `ensure_gitignore()`, and cross-host `emit_agents_md()` (`agents.md` open standard).
- **Progressive Disclosure (`SKILL.md` + `references/`) & 23 MCP Tools (`integrations/mcp_server.py`)**: Added bundled `references/` sheets per `agentskills.io` while keeping `SKILL.md` compact (<500 lines), and expanded MCP server to **23 tools** (`b2b_adopt`, `b2b_delta_replan`, `b2b_emit_agents_md`, `b2b_get_profile_config`).

## v2.6.0 - 2026-12-28
- **One-Command Project Initializer (`runtime/project_init.py`, CLI `init`, MCP `b2b_init`)**: Auto-detects stack (`python` / `node` / `static-web` / `generic`), freezes `.b2b/B2B_ORIGIN.md` + `ORIGIN_SHA256`, scaffolds `.b2b/plan.json`, initializes ledger, and optionally installs `.claude/settings.local.json` PreToolUse hooks.
- **Offline Single-File HTML Status Dashboard (`runtime/dashboard_export.py`, CLI `export-dashboard`, MCP `b2b_export_dashboard`)**: Generates zero-CDN self-contained HTML dashboard with `prefers-color-scheme: dark` + manual theme toggle, XSS escaping, DAG brick cards, active TTL leases, cost/token KPIs, and event audit timeline.
- **Standardized External Verifier JSON Receipts (`runtime/verify_gate.py`)**: Added `parse_verifier_receipt()` and `external_verifiers` support (`verdict`, `evidence_hash`, `artifacts`, `summary_tail`) folded into hermetic `input_hash` caching (`VERIFIER_VERSION = b2b-verify-gate-2.6.0`).
- **Multi-Format Large-I/O Slicer & Token/Cost Backpressure (`runtime/io_chunker.py`)**: Extended `slice_input(..., mode="auto|text|jsonl|csv|log")` (CSV preserves header row on every chunk; JSONL/log split on record/line boundaries) and extended `check_budget_admission()` to enforce `max_tokens` and `max_cost_usd` from event `cost_meta`.
- **Dynamic Replan, Cross-Repo Lineage & Pluggable Lease Backend (`runtime/scheduler.py`, `runtime/lease_backend.py`)**: Added `replan_split_brick()` (CLI `replan-split`, MCP `b2b_replan_split`), `evaluate_meta_lineage()` (CLI `meta-lineage`), and `LeaseBackend` ABC with `LocalFileLeaseBackend` default.
- **Cross-Platform CI & Reusable PR Gate (`.github/workflows/ci.yml`, `.github/workflows/b2b_pr_gate.yml`)**: Upgraded 3-OS CI matrix (`ubuntu`/`macos`/`windows`) and added reusable PR ledger & cleanliness gate workflow.
- **MCP & Tests**: Expanded `integrations/mcp_server.py` to **19 stdio tools** (`SERVER_VERSION = 2.6.0`) and expanded test suite to **52 strict `-W error::ResourceWarning` tests** (`tests/test_v260_features.py`).

## v2.5.0 - 2026-12-28
- **Wave-Level Integration Merge Gate (`runtime/scheduler.py`, `b2b_runtime.py merge-wave`, MCP `b2b_merge_wave`)**: Verifies ledger chain integrity, wave brick completion, cross-brick `integration_cmd` (`allow_shell=False` default), and optional `pre_end_check` on `release/`; saves wave checkpoint `ckpt_<wave_id>.zip` + `WAVE_MERGED` on PASS, or logs `WAVE_MERGE_FAILED` with optional automatic Fail-Closed Time-Travel rollback on FAIL.
- **Real-Time `owned_paths` & Lease PreToolUse Guard (`integrations/hooks/b2b_hook_guard.py`)**: Inspects active unexpired `BRICK_CLAIMED` leases in `.b2b/events.jsonl` against `--target-file` or stdin hook JSON (`tool_input.file_path` / `path`), blocking out-of-scope edits (`OWNED_PATH_VIOLATION`) or foreign lease conflicts (`LEASE_CONFLICT`) with exit code `2`.
- **Risk-Tiered Automatic `GATE_POLICY` (`runtime/ledger_runtime.py`)**: Extends `LedgerRuntime.transition(..., change_stats=...)` to automatically pause (`HUMAN_GATE_PAUSED`) on `max_lines_changed` (`RISK_LINES_EXCEEDED`), `block_deletions` (`RISK_FILE_DELETION`), and `protected_prefixes` (`RISK_PROTECTED_PATH`), alongside explicit `interrupt_before`.
- **Scheduler Auto-Linkage (`runtime/scheduler.py`)**: Added Retry Circuit Breaker → Auto-Fallback (`CIRCUIT_OPEN_BLOCKED` when `retries >= max_retries`, promoting `fallback_of` to `READY`) and Incremental DAG Cache Pruning (`prune_cached=True` checking `.b2b/evidence/cache_<hash16>.json` → auto-marking `SKIPPED_CACHED` and unlocking dependents).
- **Windows Concurrency & CRLF Hardening (`scripts/lock_guard.py`, `runtime/ledger_runtime.py`, `examples/demo_crash_vs_b2b.py`, `scripts/self_test.py`)**: Added Windows Kernel32 `OpenProcess`/`GetExitCodeProcess` PID liveness check, retry-protected `win_safe_replace`/`win_safe_unlink` for transient Windows sharing locks, and explicit `newline="\n"` across all text writes.
- **MCP & Tests**: Expanded `integrations/mcp_server.py` to **16 stdio tools** (`SERVER_VERSION = 2.5.0`) and expanded test suite to **46 strict `-W error::ResourceWarning` tests** (`tests/test_v250_features.py`).

## v2.4.0 - 2026-12-28
- **Large-I/O Resumable Chunker & Map-Reduce (`runtime/io_chunker.py`)**: Added zero-dependency logical paragraph/line input slicing (`io-slice`), `io_manifest.json` pointer store, resumable cursor fetching (`io-next`), idempotent per-chunk output materialization (`io-commit`), and Fail-Closed Map-Reduce assembly (`io-reduce`) verifying completeness and SHA-256 integrity of every chunk output.
- **In-Flight Budget-as-Control Admission (`budget-check`)**: Evaluates used + planned output bytes and retry counts against hard budgets (`ADMIT`, `BACKPRESSURE_WARN` at 80%, `REJECT_OVER_BUDGET` at 100%).
- **CLI, MCP & Tests**: Expanded `integrations/mcp_server.py` to 15 stdio tools (`b2b_io_slice`, `b2b_io_next`, `b2b_io_commit`, `b2b_io_reduce`, `b2b_budget_check`), updated `ARCHITECTURE_ROADMAP.md` & `SKILL.md` to `v2.4.0`, and expanded test suite to 38 strict `-W error::ResourceWarning` tests (`tests/test_io_chunker.py`).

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
