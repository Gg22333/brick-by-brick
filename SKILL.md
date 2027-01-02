---
name: brick-by-brick
description: "[v5.3.0] Universal long-task and large-I/O execution kernel (brake, compass & limit-switch) that prevents context overflow, output truncation, dirty-state corruption, silent post-compaction drift, and progress loss across multi-file builds, codebases, data/OCR pipelines, documentation, archive upgrades, or long chat-only deliverables. Physically separates read-only B2B_ORIGIN.md (ORIGIN_SHA256 + [B2B:ORIGIN:AMEND]) from rolling B2B_STATE.md, enforces Mandatory Visible Outputs, 3-tier Active Origin Recall, GATE_POLICY human gates, Mode C bi-temporal memory, Goal-Horizon self-extension, optional Heavy plugins with Lite fallback, Swarm/PID/MAP-Elites, Git Merge Driver/Antibodies/SFT/OTel, and v5.0 EVOI hypotheses, causal bisect, meta-harness, macro compiler, and orthogonal core facades. Use whenever a task spans multiple files, heavy inputs/outputs, or multi-turn generation at risk of crashing or drifting. Do not use for tiny edits, quick Q&A, or single-pass short outputs."
---

# brick-by-brick (v5.3.0 — Long-Horizon & Large-I/O Execution Scheduler + Pure-Markdown Skill)

## MANDATORY VISIBLE OUTPUTS (HARD CONTRACT — NEVER SKIP)

Before doing anything else, enforce these 4 non-negotiable visible outputs. Skipping any of them is a protocol failure:

1. **Phase 0 Permission Report**: State `Mode (A/B)`, `guard_tier (heavy/light)`, script path status, and whether host commit/save permissions exist. If a required commit tool is missing, halt upfront and ask the user (Permission Request Gate). On Mode A initialization (Phase 0 / `/b2b-init`) only, append one minimal line: `Tip (Mode A): /b2b-panel (local control panel) · /b2b-update (check/download updates)`. Do not repeat it on later bricks, and never output it in Mode B.
2. **Phase 1 Origin Issuance (Blocks `T01`)**: You MUST actually create/export `B2B_ORIGIN.md` (including `INDEX_SUMMARY`, `KEYWORDS`, `IMMUTABLE_ANCHORS`, `STOP_CONDITIONS`, and optional `GATE_POLICY`; Mode A: write to control dir, export once to CWD in volatile sandboxes, and package `<project>_origin_index.zip` when file/zip export is supported; Mode B: emit full copyable block) AND print `ORIGIN_SHA256=<12hex>` + `[B2B:ORIGIN:ISSUED]` in your reply. **Never announce `ACTIVE=T01` without issuing `B2B_ORIGIN.md` first.**
3. **Brick `END` Evidence Triple**: Every `[B2B:<ID>:END]` MUST cite fresh `target_path`, `check_cmd`, and `observed_result` (or verified `input_hash` cache hit when unchanged).
4. **Visible Recall Audit Receipt**: At every `[CKPT]` milestone AND immediately before Phase 4 final delivery (regardless of total brick count), you MUST visibly print:
   ```text
   [B2B:RECALL:AUDIT]
   ALIGNED: <N/N> IMMUTABLE_ANCHORS intact (ORIGIN_SHA256=<12hex>)
   DRIFT: NONE | <exact violation>
   ACTION: keep | rollback to COMMITTED
   ```

## Command Aliases (Shorthand Triggers)
- `/b2b-init <task>`: Start Phase 0 permission check, issue read-only `B2B_ORIGIN.md` + `ORIGIN_SHA256`, and pause for confirmation before `T01`.
- `/b2b-next`: Resume the next brick from existing `B2B_ORIGIN.md`, `B2B_STATE.md`, scoped `handoff`, and checkpoint (or ask for them in Mode B).
- `/b2b-audit`: Run a drift & integrity check and emit the 3-line `[B2B:RECALL:AUDIT]` receipt (`ALIGNED` / `DRIFT` / `ACTION`).
- Mode B report format for `/b2b-report` — set `evidence_level=protocol_self_report`. List planned and completed brick counts, recoveries, pauses and origin drift. Use `unknown` for unmeasured fields. Omit free text and identifiers. Never infer an independent review from the role name alone.
- `/b2b-report`: Export a redacted, allowlist-only field-test impact report (`B2B_FIELD_REPORT.md` via `b2b_export_report` / `b2b export-report` in Mode A; or a standardized self-reported Markdown summary with `unknown` for unmeasurable fields in Mode B — zero source code, paths, prompts, memory text, or secrets; never uploads automatically).
- `/b2b-panel [--port <port>] [--skills-dir <dir>] [--stop]`: Launch the localhost-only (`127.0.0.1`) Control Panel in the background via `python3 -B runtime/b2b_runtime.py panel .` (use `python` on Windows; never bind `0.0.0.0`), return the `http://127.0.0.1:<port>` URL to the user, and terminate the background process on `--stop` or user request. In Mode B (web chat without terminal), state clearly that local HTTP panels require Mode A and offer `/b2b-audit` or `/b2b-report`.
- `/b2b-update [--include-prerelease] [--disable | --enable] [--download <plugin|skill|runtime> <dest>]`: Check for updates via `b2b_check_update` (MCP) or `python3 -B runtime/b2b_runtime.py check-update --no-cache` in Mode A; toggle passive reminders with `--disable` / `--enable`; on `--download <tier> <dest>`, run `download-update --tier <tier> --dest <dest>` with mandatory HTTPS + SHA-256 verification and never auto-unpack or overwrite existing files. In Mode B (web chat without network/runtime), state that live checks require Mode A and point to `https://github.com/Gg22333/brick-by-brick/releases`.

## Execution Markers & Index Pack Rules
- **Index Summary & Keywords**: Every `B2B_ORIGIN.md` MUST include `INDEX_SUMMARY` (1–3 concise sentences) and `KEYWORDS` (comma-separated retrieval tags) so index packs stay searchable across sessions.
- **Origin Index Bundle**: When packaging/exporting in Mode A with archive tools, bundle `B2B_ORIGIN.md` (and `B2B_STATE.md` if present) into `<project>_origin_index.zip` without leaking `.b2b.lock`, `__pycache__`, or `release/` artifacts.
- **Execution Markers (Sentinels)**: Execution emits outer-edge markers: `[B2B:<ID>:START]`, `[B2B:<ID>:END]` (with Evidence Triple), `[B2B:RECALL:ORIGIN]`, `[B2B:RECALL:AUDIT]`, `[B2B:ORIGIN:AMEND]`, `[B2B:ORIGIN:ISSUED]`, and `[B2B:GATE:PAUSED]` (when hitting `GATE_POLICY` `interrupt_before`). Tag active execution keywords at the turn edge using `[B2B:KW:ACTIVE=<kw1,kw2>]` (e.g., `[B2B:KW:ACTIVE=Phase1,OriginIndex,DriftAudit]`) without polluting code, JSON, HTML, tables, or another skill's schema.

## When to Use / Do Not Use

- **Use**: Multi-file or large web apps, codebases, study hubs, documentation bundles, archive upgrades, heavy PDF/OCR/data pipelines, or long chat-only deliverables.
- **Do Not Use**: Quick Q&A, read-only summaries, minor edits, or short single-pass outputs (yield silently with zero `B2B` markers).

## Guard Tiers & Script Discovery (`guard_tier: heavy | light`)

- **`heavy` (Local / Full-Runtime environments with Python 3 + filesystem)**: Protocol + Track B runtime (`runtime/b2b_runtime.py`) + 5 stdlib Python 3 scripts (`lock_guard.py`, `pre_end_check.py`, `fingerprint_sign.py`, `drift_diff.py`, `snapshot_ckpt.py`) + `self_test.py`.
- **Mandatory Script Discovery (Phase 0)**: Never assume `scripts/` is in CWD. Locate the local release archive's `scripts/` / `runtime/` directory before running hooks. In hosted web chat environments where `.py` scripts are absent or disallowed, downgrade honestly to `light (pure-protocol)` and follow Track A rules without attempting to execute missing scripts.
- **`light` (Track A Pure-Protocol / Web Chat / Mode B)**: Full protocol (externalized `B2B_ORIGIN` + `B2B_STATE`, Mandatory Visible Outputs, Evidence Triple, Active Origin Recall, `GATE_POLICY`, scoped handoffs) with zero `.py` dependency.

## Multi-Skill Compatibility (Wrapper-Only)

- **Mount points**: (1) Domain skills execute inside Phase 2.5; (2) Verifier skills (e.g., `web-release-verify`) mount inside Phase 2.6 / Phase 4 gates; (3) Place `[B2B:...:START/END]`, `[B2B:RECALL:ORIGIN]`, `[B2B:RECALL:AUDIT]`, and `[B2B:GATE:PAUSED]` **only at outer turn edges**—never inside code, JSON, HTML, tables, or another skill's required schema.

## Physical Control Split & Cross-Platform Isolation

### 1. `B2B_ORIGIN.md` (Read-Only Origin Index Pack)

Issued once at Phase 1; NEVER silently mutated. Contains:
- `IMMUTABLE_ANCHORS` (max 5 lines): Non-negotiable invariants. Prefix machine-scannable code bans with `FORBID_REGEX:` (e.g., `- FORBID_REGEX: fetch\(|https://cdn\.`) so `drift_diff.py --scan-release` can audit actual code.
- `SENTINEL_REGISTRY`: Brick IDs, `[B2B:<ID>:START]`..`END`, `[B2B:RECALL:ORIGIN]`, `[B2B:ORIGIN:AMEND]`, `[B2B:GATE:PAUSED]`.
- `STOP_CONDITIONS` (max 4 lines): Hard-stop triggers.
- `GATE_POLICY` (optional): Explicit human-in-the-loop checkpoints via `interrupt_before: [COMMITTED, <brick_id>, ...]` or risk-tiered rules (`max_lines_changed`, `block_deletions`, `protected_prefixes`) where execution MUST persist state, emit `[B2B:GATE:PAUSED]`, and wait for explicit user approval before advancing.
- **Tamper Lock**: Compute `ORIGIN_SHA256` (`fingerprint_sign.py --file`) and record in `B2B_STATE.md`. Mark read-only where supported (`chmod 444` on POSIX / `attrib +R` on Windows).
- **Legitimate User Changes (`[B2B:ORIGIN:AMEND]`)**: If the *user* explicitly changes requirements mid-task, emit `[B2B:ORIGIN:AMEND]`, state `Old Anchor -> New Anchor`, re-issue `B2B_ORIGIN.md`, recompute `ORIGIN_SHA256`, and update `B2B_STATE.md` before continuing.

### 2. `B2B_STATE.md` (Rolling Execution State)

Updated after each verified brick: `ENV`, `POINTERS` (`COMMITTED | ACTIVE | STATE=ready|running|blocked|done`), `ORIGIN_SHA256`, `BASELINE_FINGERPRINT`, `PENDING_INPUTS`, `GLOBAL_ANCHORS` (max 8 lines), evidence-backed `DEAD_ENDS` (max 3 lines: `<trigger> -> <error> -> <avoid>`), `BLOCKER` (when blocked), and `QUEUE`.

### 3. Placement Matrix (Cross-Platform & Cloud-Safe)

- **Data Plane (4 isolated zones under `<work_root>`)**: `release/` (clean deliverables only), `cache/` (prior brick scratch, purged on next `START`), `snapshots/` (`baseline/` + atomic `committed/`), `tools/` (copied scripts/helpers).
- **Volatile Cloud Sandboxes** (OS temp resets between turns; CWD persists & auto-exports):
  - Set `<work_root>` under OS temp (`tempfile.gettempdir()/<project>_b2b/`) and build/package strictly from `<work_root>/release/` via `snapshot_ckpt.py` (NEVER scan CWD).
  - Export `B2B_ORIGIN.md` **once** to CWD at Phase 1. Keep rolling `B2B_STATE.md` in CWD (overwritten in place) so state survives temp resets without leaking into `release/` or `.zip` archives.
  - Use a **rolling single-slot checkpoint** (`<project>_ckpt_latest.zip`) via `snapshot_ckpt.py pack <release_dir> <project>_ckpt_latest.zip`—never accumulate `T01..TNN` zips in CWD (per-brick checkpoints live inside `.b2b/checkpoints/` in local Track B repos).
- **Local / Cloud IDE / Git Repos**:
  - Place `B2B_ORIGIN.md`, `B2B_STATE.md`, `.b2b.lock`, `events.jsonl`, `runtime.db`, and per-brick checkpoints inside gitignored `.b2b/` (or OS temp).
- **Mode B (Chat-Only / Hosted Web Chat)**:
  - Emit `B2B_ORIGIN` once at Phase 1 for external saving. Output ONLY the current clean brick. Append 1-line anchor at outer bottom edge: `COMMITTED=<ID|NONE> | ACTIVE=<ID|DONE> | STATE=<state> | ORIGIN=<sha12|SAVED> | NEXT=[B2B:<ID>:START]`.

## Active Origin Recall (5 Triggers + 3-Tier Auto-Read Chain)

Proactively recall `B2B_ORIGIN.md` and emit `[B2B:RECALL:AUDIT]` whenever any trigger fires:
1. Every 3–4 bricks (`[CKPT]`).
2. Suspected chat compaction or uncertainty on any anchor/keyword/ban.
3. Before high-risk refactors, interface changes, or **Phase 4 final delivery** (mandatory even on 2-brick tasks).
4. Before dirty-state rollback, Time-Travel brick rollback, re-splitting, or leaving `STATE=blocked`.
5. First turn after cross-session or model switch.

**3-Tier Auto-Read Chain**:
1. **Tier 1 (Local / Persistent)**: Read `<work_root>/control/B2B_ORIGIN.md` (or `.b2b/B2B_ORIGIN.md`) + run `drift_diff.py` (`--scan-release` in `heavy` tier).
2. **Tier 2 (Volatile Cloud)**: Read `B2B_ORIGIN.md` (and `B2B_STATE.md`) from CWD or mounted attachment dir + verify `ORIGIN_SHA256`.
3. **Tier 3 (Missing / Mode B)**: Halt immediately—never guess from chat summary. Emit `[B2B:RECALL:ORIGIN]` and ask the user to paste/upload `B2B_ORIGIN.md`.

## Discipline, Idempotency & Hard Numeric Split Budget

- **Hard Single-Brick Budget**: Proactively split BEFORE emitting `START` if a single brick exceeds **~300 lines of new/edited code**, **3 files**, or **~12KB of output** (depth cap: 2 levels `T03 -> T03a -> T03a1`).
- **4-Way Overflow Budget & Scoped Handoff**: Cap (1) *input* (no full-preload; feed only `B2B_ORIGIN` anchors + declared `deps` brick facts + `DEAD_ENDS` via scoped handoff), (2) *output* (current brick or compact 3-item reply), (3) *attachments* (rolling single-slot `<project>_ckpt_latest.zip`), and (4) *tool/error output* (redirect verbose logs to `cache/last_error.log`; never dump full tracebacks or whole files into chat—read only the last 20–30 log lines and ±15 lines around the failing line).
- **Idempotency & Content-Addressed Caching**: Assign deterministic idempotency keys (`<brick_id>:<action>:<step>`) to durable transitions to prevent duplicate side effects on retries; skip redundant verification runs when `input_hash` matches a previously `VERIFIED` receipt (use `--no-cache` to force re-verification).
- **Error-Loop Circuit Breaker**: Allow at most **1 focused fix attempt** per identical error in the current turn. If the same error repeats, stop printing logs immediately and jump to Phase 3 rollback or `STATE=blocked`.
- **Session Fatigue Early Warning**: If the current chat accumulates heavy load (>=6 heavy turns, >=3 attached archives, or detected history compaction), proactively warn the user at the **start** of your reply, finish/commit the current brick + checkpoint (`<project>_ckpt_latest.zip`), and advise starting a fresh session with `B2B_ORIGIN.md` + `B2B_STATE.md` + checkpoint so zero progress is lost.
- **Truth Priority**: `B2B_ORIGIN.md` > `B2B_STATE.md` > Chat Summary.
- **Downgrade Approval Gate**: Never weaken verification criteria without explicit user approval (`Original vs. Proposed + Risk`).
- **Probe Before Commit**: Run a 1-sample probe before high-risk batch transforms.

## Workflow

### Phase 0: Environment, Script & Permission Probe

1. Probe runtime tools (Python 3, Node.js, zip, etc.), OS temp writability, CWD export behavior, and locate/copy the 5 Heavy Armor scripts into `<work_root>/tools/scripts/` (if available locally).
2. Probe **host tool & persistence permissions** before writing anything. **Permission Request Gate**: never attempt unauthorized privilege escalation; if commit/save tools are missing, halt upfront and ask the user to grant access or approve an offline `.zip` fallback.
3. Select Mode A/B and `guard_tier`. On resume, diff against `ENV` in `B2B_STATE.md`.

### Phase 1: Initialize or Resume

- **Resume**: Run 3-Tier Auto-Read -> verify `ORIGIN_SHA256` -> restore `COMMITTED` archive & verify `BASELINE_FINGERPRINT` -> run `drift_diff.py` -> check `.b2b.lock` / `STATE=blocked` -> build scoped `handoff` for `ACTIVE` brick -> confirm `ACTIVE` and pause.
- **Fresh**:
  1. Decompose into dependency-ordered bricks (`deps:<ID|NONE>`, `[CKPT]`) respecting the Hard Single-Brick Budget. Do NOT preload raw files.
  2. Create & freeze `B2B_ORIGIN.md` (including optional `GATE_POLICY`), compute `ORIGIN_SHA256`, mark read-only, and **export/emit it to the user immediately** (Mandatory Visible Output #2).
  3. Initialize `B2B_STATE.md` (`ACTIVE=T01`, `STATE=ready`) and `<work_root>` zones, then pause for confirmation.

### Phase 2: Atomic Execution Loop

1. **Lock & dirty-state check**: Run `lock_guard.py check` (`heavy`) and check `STATE`. If `.b2b.lock` exists or `STATE=running`, jump to Phase 3 rollback.
2. **Recall & Gate check**: If any of the 5 recall triggers applies, run 3-Tier Auto-Read + print `[B2B:RECALL:AUDIT]`. If the upcoming brick/state matches `GATE_POLICY` `interrupt_before` without explicit approval, emit `[B2B:GATE:PAUSED]` and pause.
3. **Pre-flight split & scoped handoff**: Read only `B2B_ORIGIN.md` anchors + `DEAD_ENDS` + declared `deps` handoff + `ACTIVE` slice. If over Hard Single-Brick Budget and depth < 2, split before `START` (do NOT acquire lock or purge `cache/`), update `QUEUE`, and pause.
4. **Start & lock**: Echo `[B2B:<ID>:START]`, run `lock_guard.py acquire <lock> <ID>`, retain the returned owner/token, purge prior `cache/`.
5. **Execute**: Set `STATE=running`, probe if high-risk, apply edits in `release/` (or draft clean Mode B brick).
6. **Verify**: Run locked checks + `pre_end_check.py` + `drift_diff.py --scan-release` (`heavy`) + mounted verifier skills (reusing `input_hash` cache when unchanged, or `--no-cache` when forcing). Keep the lock and retain the owner and token from acquisition until step 7 completes.
7. **Staged snapshot & advance**: Run `snapshot_ckpt.py commit <release_dir> <snapshots_dir>` (or `b2b_runtime.py checkpoint <root> --brick <ID>` in Track B), update `BASELINE_FINGERPRINT` and `B2B_STATE.md`, run `snapshot_ckpt.py pack <release_dir> <project>_ckpt_latest.zip` at `[CKPT]` or per-turn temp resets, advance `COMMITTED`/`ACTIVE`, release the lock using the acquired owner and token, emit `[B2B:<ID>:END]` with full **Evidence Triple**, and pause with a compact 3-item reply.

### Phase 3: Recovery, Time-Travel & Unblock Gate

On lock collision, stop and preserve the other owner’s files. Never roll back or release a lock held by another worker. Use `lock_guard.py release <lock> --owner <ID> --token <TOKEN>` only for a lock you acquired. Keep tokens private.

On `ORIGIN_SHA256` mismatch, overflow, `STOP_CONDITIONS` hit, failed verify after 1 fix, or user-requested Time-Travel rollback:
1. Verify hash chain + `ORIGIN_SHA256` first (Fail-Closed on mismatch—never overwrite `release/`).
2. Restore `release/` from `snapshots/committed/` via `snapshot_ckpt.py rollback <snapshots_dir> <release_dir>` (or target a historical brick via `b2b_runtime.py recover <root> --target-brick <ID> --apply-rollback`), check the recovery outcome before clearing cache or releasing your own lock. Stop on a pending backup or partial recovery and preserve the workspace.
3. Run Active Origin Recall + log evidence-backed lesson in `DEAD_ENDS`.
4. Overflow (depth < 2) -> subdivide preserving `deps`; hard blocker / stop condition / depth-2 cap -> set `STATE=blocked` with Retry / Bypass (deps-safe) / Skip options.

### Phase 4: Delivery & Handoff

- **Normal (`STATE=done`)**: Run final Active Origin Recall (`drift_diff.py --scan-release`), **visibly print `[B2B:RECALL:AUDIT]`**, run `pre_end_check.py` + `fingerprint_sign.py` + mounted verifier skills, package via `snapshot_ckpt.py pack <release_dir> <out_zip>` (zero control/lock/cache leaks), and deliver only the clean artifact.
- **Interrupted/Handoff**: Deliver `B2B_ORIGIN.md` + `B2B_STATE.md` + scoped `handoff` + `COMMITTED` archive + `PENDING_INPUTS` reminder.

## v2.1 Dual-Track Architecture
- **Track A (Web Chat Pure-Protocol Skill)**: Zero `.py` dependency. Keeps `/b2b-init`, `/b2b-next`, `/b2b-audit`, `/b2b-report`, outer-edge markers (`[B2B:KW:ACTIVE=...]`, `[B2B:ORIGIN:ISSUED]`, `[B2B:RECALL:AUDIT]`, `[B2B:GATE:PAUSED]`), `GATE_POLICY`, scoped handoffs, and Mode B compatibility. In hosted web chat environments where executable `.py` scripts are disallowed, install ONLY this `SKILL.md`.
- **Track B (Local Runtime Sidecar)**: Zero-dependency Python 3 runtime under `runtime/` (`b2b_runtime.py`) providing append-only `.b2b/events.jsonl` hash-chained ledger with `idempotency_key` deduplication, SQLite `runtime.db` WAL projection, unified `lock_guard.py` concurrency lock, `GATE_POLICY` (`interrupt_before`) transition guard, `verify_gate.py` content-addressed (`input_hash`) verification cache, `context_gateway.py` scoped `handoff` generator, `recovery_engine.py` Fail-Closed + per-brick Time-Travel rollback, and `ModelAdapter` interface:
  - `python3 runtime/b2b_runtime.py event <root> --type <TYPE> [--brick T01] [--from-state S1] [--to-state S2] [--idempotency-key KEY]`
  - `python3 runtime/b2b_runtime.py transition <root> --brick T01 --from-state READY --to-state RUNNING [--idempotency-key KEY] [--interrupt-before COMMITTED ...] [--approved]`
  - `python3 runtime/b2b_runtime.py rebuild <root>`
  - `python3 runtime/b2b_runtime.py verify <root> --brick T01 --files <f1> [f2 ...] [--forbid-regex REGEX] [--check-cmd CMD] [--allow-shell] [--origin-sha256 SHA12] [--no-cache]`
  - `python3 runtime/b2b_runtime.py checkpoint <root> --brick T01`
  - `python3 runtime/b2b_runtime.py recover <root> [--origin-sha256 SHA12] [--target-brick T01] [--apply-rollback]`
  - `python3 runtime/b2b_runtime.py handoff <root> --next-brick T02 [--deps T01 ...] [--max-chars 4000]`
- **Single Authority Rule**: `.b2b/events.jsonl` + external verifier receipts are authoritative; `B2B_STATE.md` and `runtime.db` are projected from them.

## Progressive Disclosure References (`v3.0.0–v5.2.2` · `agentskills.io`)
Keep this core skill file compact; load bundled reference sheets only when needed:
- `references/SECURITY_AND_VERIFICATION.md` — Zero-dep secret redaction (`RedactionHook`), OWASP LLM01 untrusted-data fencing, anti-reward-hacking `test_baseline`, and non-code `doc_rules` gates.
- `references/MODULAR_PROFILES.md` — Modular `lite | standard | pro` profiles (`.b2b/config.json`) with pluggable heavy backends, `B2B_PROFILE=lite`, and automatic graceful fallback.
- `references/CONCURRENCY_AND_RECOVERY.md` — Mid-flight `b2b adopt`, selective `delta-replan` after `[B2B:ORIGIN:AMEND]`, and parallel wave leases/merges.
- `references/MODE_C_MEMORY.md` — Mode C long-horizon same-identity conversational memory (bi-temporal `facts.jsonl`, 3-tier epistemic write gate, zero-embedding BM25 + alias + A-MEM 1-hop retrieval, thread stack, `.b2b/lessons.md`, near-end re-anchoring).
- `references/OPTIMISTIC_ROUTING_AND_CONTRACTS.md` — Risk-tiered optimistic snapshots (Lite ZIP / Heavy Git-aware), cross-file semantic contract checks, brick model tier routing, and graceful partial delivery.
- `references/OPEN_ARCHIVE_AND_ECOSYSTEM.md` — Cross-Tool Open Archive (`b2b-open-archive-3.0`), Multi-Host Adapters, Offline Deterministic Replay, 5 Scenario Recipes & 60s Quickstart.
- `references/GOAL_HORIZON_LOOP.md` (`v3.1.0`) — Goal Sufficiency & Self-Extending Horizon Loop (`goal_horizon.py`), `scheduler.py` integration, 39 MCP tools, and `--no-adaptive` switch.
- `references/DISTRIBUTION_AND_CI.md` (`v3.2.0`) — Zero-dependency `pyproject.toml` (`uvx`/`pipx` `b2b` & `b2b-mcp`), MCP Registry `server.json`, `--print-config` client config generator, and GitHub Action `b2b-ci-gate`.
- `references/BENCHMARKS_AND_ABLATION.md` (`v3.3.0`) — Zero-dep 4D reproducible benchmark & ablation suite (`benchmarks/run_suite.py`) with Score-vs-Expenditure curves and Markdown/JSON reports.
- `references/HEAVY_PLUGINS_AND_COMPRESSION.md` (`v3.4.0`) — Optional Heavy `plugins/` (`verifier_cdp`, `memory_hybrid` 1-bit ISBC + MRL, `lease_redis`, `routing_telemetry` hysteresis with automatic Lite fallback), Sink + sliding-window elastic prefix `context_gateway.py`, and `BaseDeltaSnapshotBackend`.
- `references/SWARM_CONTROL_AND_EVOLUTION.md` (`v3.5.0`) — Swarm speculative execution (`swarm_speculator.py`), 6-channel pheromone/PID homeostasis (`pheromone_thermostat.py`), and MAP-Elites / `# EVOLVE-BLOCK` local evolution (`elites_archive.py`).
- `references/TEAM_IMMUNITY_SFT_OTEL.md` (`v4.0.0`) — `.b2b/events.jsonl` Git Merge Driver, adaptive immune antibody bank (`.b2b/antibodies.json`), MinHash deduplication & `export-sft` trajectory exporter, OTel GenAI/MCP spans, and local SSE `b2b watch`.
- `references/COGNITIVE_HORIZON_V5.md` (`v5.0.0`) — Epistemic hypothesis ledger & EVOI gating (`hypothesis_evoi.py`), O(log N) causal bisect & counterfactual replay (`causal_bisect.py`), offline meta-harness parameter tuning (`meta_harness.py`), macro Playbook compiler (`macro_compiler.py`), and three orthogonal consolidation facades (`HomeostasisController`, `ContextPipeline`, `DeterministicGate`).
- `references/MEMORY_TASK_SEPARATION.md` (`v5.2.2`) — Physical Memory-Task Separation Architecture (`GlobalMemoryStore`, isolated `TaskWorkspace`, `MemoryGateway` ACL & budget, and `Verified Memory Promotion Pipeline`), plus non-monotonic `causal_bisect.py` fallback.
  - Keep shared memory separate from every task workspace and its transient state. Read shared memory through the gateway; promote only independently verified, authorized facts. An approved revision must preserve previous facts and their audit trail. If recovery or namespace audit reports failure, pause memory promotion instead of rewriting historical records.
- `references/T00_BASELINE_LOCK.md` (`v5.3` T00) — Locked `v5.2.2` release hashes, historical test baseline (`181`), and strict non-overclaim evidence boundary.
- `references/V53_EVENT_DICTIONARY_AND_PRIVACY.md` (`v5.3` R01) — Local-only allowlist field report (`/b2b-report`, `b2b export-report`, `b2b_export_report`), dynamic `.b2b/mcp_usage.jsonl` cap, privacy threat model, and fixed redacted sample.
- `references/V53_INTEGRITY_AND_REVIEW_PROTOCOL.md` (`v5.3` R02–R06) — Protected acceptance contract & non-blocking AST integrity signals (`lock-contract` / `verify-integrity`), read-only independent review state machine (`review-record` / `review-gate`), non-blocking passive update checks with persistent opt-out (`check-update [--disable|--enable]` & `B2B_OFFLINE=1`), isolated SHA-256 verified release download (`download-update`, never unpacks/overwrites), and MCP `--toolset core|full` layering.
- `references/V53_MULTI_AGENT_CHARTER.md` (`v5.3` Multi-Agent) — Three-stage Master → Worker → Master plan-to-gate closed loop (`charter-project-plan`, `charter-exec-plan`, `charter-issue`, `charter-enforce`) producing a SHA-256 sealed anti-cheat Index Bundle (`.b2b/active_charter_index.json`) plus local web Control Panel (`b2b panel`) and read-only external skill audit (`b2b audit-env`).

