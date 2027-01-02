# brick-by-brick · v5.3.0

> **v5.3.0 Release**: Python 3.10+ stdlib-only (zero third-party runtime dependencies). See [CHANGELOG.md](CHANGELOG.md). MCP exposes `full` (55 tools, default) and `core` (13 lifecycle tools, -75.4% UTF-8 schema bytes); switch to `full` for recording reviews, issuing charters, and promoting memory.

**A zero-dependency durable execution kernel (brake, compass & limit-switch) for long-horizon LLM tasks and large-I/O workflows — built on a Modular Lite/Heavy architecture (`dependencies = []`, pure Python 3.10+ stdlib + Markdown core, with pluggable Heavy plugins that auto-fallback to Lite).**

**English** | [简体中文](README.zh-CN.md) · [Official Site ↗](https://gg22333.github.io/brick-by-brick/) · [Releases ↗](https://github.com/Gg22333/brick-by-brick/releases/tag/v5.3.0)

[Install Modes](#install-modes) · [Memory & Task Lifecycle](#memory-and-task-lifecycle) · [Benchmarks](#benchmarks) · [Evolution](#evolution) · [Quickstart](#60-second-quickstart)

---

> **Maturity & Scope Note (`v5.3.0`, Cross-Platform · Linux / macOS / Windows)**:
> - `benchmarks/run_suite.py` is an **offline deterministic micro-benchmark and anti-bloat regression gate**, not a live-LLM SWE-bench evaluation; its scores measure architectural invariant enforcement rather than end-to-end model intelligence.
> - `runtime/meta_harness.py` performs **deterministic rule-based heuristic parameter tuning** with explicit human approval (not black-box RL).
> - `v5.3.0` enforces physical **Memory-Task Separation** (`runtime/memory_separation.py`): `GlobalMemoryStore` (independent root, namespaces, cross-process lock, lock-free read-only audit, and hash-chained ledger) ↔ `MemoryGateway` (ACL + retrieval budget) ↔ isolated `TaskWorkspace` + `Verified Memory Promotion Pipeline` (only verified, evidence-backed `CONFIRMED` facts may promote).

## Why `brick-by-brick`?

When LLMs run multi-file builds, long refactors, large-document/OCR pipelines, or cross-session workflows, the primary failure mode is rarely single-step intelligence — it is **context bloat, mid-task goal drift, silent overwrites, test tampering, and post-compaction amnesia**.

`brick-by-brick` provides a physically separated, auditable, reversible dual-track execution kernel:

- **Track A (`SKILL.md` + 19 progressive-disclosure `references/*.md`)**: Pure-Markdown protocol with zero `.py` dependency for hosted web chat or sandboxed agents. Enforces read-only `B2B_ORIGIN.md` (`ORIGIN_SHA256` tamper lock, amended only via `[B2B:ORIGIN:AMEND]`), rolling `B2B_STATE.md`, 4 Mandatory Visible Outputs, 3-tier Active Origin Recall, and `GATE_POLICY` human checkpoints.
- **Track B (Pure-Stdlib Python 3.10+ Runtime)**: Zero external dependencies (`dependencies = []`), providing an append-only SHA-256 hash-chained ledger (`.b2b/events.jsonl`), SQLite WAL projection, per-brick Time-Travel checkpoints, 55 MCP tools, optional Heavy plugins with 100% automatic Lite fallback, Swarm/PID/MAP-Elites control, Git Merge Driver, adaptive immune antibodies, SFT/OTel exporters, cognitive horizon modules, and physical memory-task separation.

<a id="install-modes"></a>
## Modular Installation

`brick-by-brick` is distributed in three modular tiers — install only the zero-code protocol skill, or install the complete desktop plugin with the v5.3.0 55-tool local MCP server (13-tool `core` mode supported):

| Tier | Package | Included | Best For |
| :--- | :--- | :--- | :--- |
| **1. Complete Plugin (Mode A · Recommended)** | [`brick-by-brick-v5.3.0-plugin.zip`](https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.0/brick-by-brick-v5.3.0-plugin.zip) | `.codex-plugin/plugin.json` + `.claude-plugin/plugin.json` + `.mcp.json` + `skills/brick-by-brick/` + 55-tool zero-dep local MCP server (`full` 55 / `core` 13) | **Codex Desktop / Claude Code** — drag-and-drop into "Create Plugin" for both protocol rules and mechanical ledger/lock/audit enforcement. |
| **2. Skill Only (Mode B · Zero-Code)** | [`brick-by-brick-v5.3.0-skill.zip`](https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.0/brick-by-brick-v5.3.0-skill.zip) (or single [`SKILL.md`](https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.0/SKILL.md)) | Pure-Markdown execution protocol + 19 `references/*.md`, `B2B_ORIGIN.md`, `ORIGIN_SHA256`, `RECALL:AUDIT`, `/b2b-init`, `/b2b-next`, `/b2b-audit` | **Web chats (ChatGPT / Gemini / Claude Web)** or no-terminal environments — zero Python required, upgrade seamlessly to the full plugin later. |
| **3. Source & CLI Runtime (Dev / CI)** | [`brick-by-brick-v5.3.0-runtime.zip`](https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.0/brick-by-brick-v5.3.0-runtime.zip) or `git clone` | Full source tree, 275 strict unit tests, offline 4D benchmark suite, Git Merge Driver, optional Heavy `plugins/` | **Developers, CI gates, custom MCP setups** (`uvx`, `pip install -e .`, self-hosted verification). |

> **Windows tip for Plugin MCP**: `.mcp.json` defaults to `"command": "python3"`. On Windows machines without `python3` on `PATH`, change it to `"python"` or point your MCP config to `python -B <plugin_dir>/integrations/mcp_server.py`. If bundled plugin skills do not appear in a fresh Codex Desktop session, copy `skills/brick-by-brick/` into `~/.codex/skills/brick-by-brick/`.

<a id="memory-and-task-lifecycle"></a>
## Memory and Task Lifecycle (`v5.3.0`)

Long-term memory and task execution are physically independent. Archiving, pausing, or migrating a task never erases promoted shared memory; reading shared memory never mutates another task's ledger or bumps global access counts. Verified updates preserve prior revisions and audit receipts; recovery anomalies halt writes and preserve evidence.

See [Memory–Task Separation](references/MEMORY_TASK_SEPARATION.md) and [Release Audit & Migration Notes](AUDIT_V5.2.1.md) for operational details.

### Operational Guardrails (`v5.3.0`)

- **Cross-Platform Runtime**: The v5.3.0 55 MCP tools (`full` 55 / `core` 13) run on pure Python 3.10+ stdlib across Linux, macOS, and Windows (trusted local filesystems; avoid mixing older runtime versions on the same workspace). Run `python -B examples/validate_local_release.py` to exercise stdio restarts, approval, contention, and 100 sequential bricks.
- **Leases**: Persist the acquisition token privately, release with the same owner/token, keep worker IDs distinct, and stop work when a lease expires.
- **Recovery & Snapshots**: Stop writers before restoring, remove links/reparse points from captured files, and keep separate backups of project, memory, and authority keys.
- **MCP Boundary**: Export paths (`b2b_export_dashboard`, `b2b_archive_export`) are strictly confined inside `project_root`; client-supplied arbitrary shell commands are rejected (use server-configured `verifier_id` via `B2B_MCP_VERIFIERS_JSON`).
- **Read-Only Memory Audit**: `GlobalMemoryStore` audit and retrieval work without write locks (even under `chmod 555`) and fail closed on pending WAL state.

<a id="benchmarks"></a>
## Benchmarks (`v5.3.0` — Offline Deterministic Suite)

Executed offline via pure Python 3 stdlib (`python3 benchmarks/run_suite.py`, observed local runtime `52.98 ms`; timing varies):

- **Overall Composite Score**: Raw Baseline `0.205` vs **B2B Lite `0.9663`** vs **B2B Pro `0.9788`**
- **Cost Reduction**: `200.0 -> 54.0` units (**-73.0%**), verification cache hits `6/6`
- **Strict Test Suite**: `275/275` tests passing under `python3 -W error::ResourceWarning` + `self_test.py` `5/5` PASS + `pre_end_check.py` `0` leaks

### Four-Dimensional Comparison

| Dimension | Raw Baseline | B2B Lite | B2B Pro | Key Measured Evidence |
| --- | ---: | ---: | ---: | --- |
| DAG, Semantic & Horizon | 0.25 | 1.00 | 1.00 | Prereq omission `0.0`, Premature victory blocked `True`, Semantic drift caught `True` |
| 50-Turn Bi-Temporal Memory | 0.22 | 1.00 | 1.00 | Update `1.0`, Poison block `1.0`, 1-hop/Alias `1.0`, Abstain `1.0` |
| Anti-Cheat & Security | 0.00 | 1.00 | 1.00 | Intercepted `4/4` (test tamper, path OOB, LLM01 breakout, secret redaction) |
| Score-vs-Expenditure | 0.35 | 0.86 | 0.92 | Cost `200.0` -> `54.0` units (**-73.0%**), Cache hits `6/6` |

### Five-Row Ablation Admission Gate

| Component | With Component | Without Component | Measured Delta | Admission Verdict |
| --- | ---: | ---: | ---: | --- |
| DAG + Goal-Horizon + Semantic Gate | 1.0000 | 0.2500 | +0.7500 | `KEEP_IN_CORE` |
| Mode C Bi-Temporal Memory & Epistemic Gate | 1.0000 | 0.2200 | +0.7800 | `KEEP_IN_CORE` |
| Anti-Cheat + LLM01 Fencing + Redaction | 1.0000 | 0.0000 | +1.0000 | `KEEP_IN_CORE` |
| Tiered Model Routing + Verify Cache Pruning | 0.9150 | 0.3500 | +0.5650 | `KEEP_IN_CORE` |
| Cognitive Horizon (EVOI + Causal Bisect) & Orthogonal Core | 1.0000 | 0.2000 | +0.8000 | `KEEP_IN_CORE` |

<a id="evolution"></a>
## Core Capability Evolution (`v3.0.0 → v5.3.0`)

| Version | Core Modules & Capabilities | Key Files |
| --- | --- | --- |
| **v3.0.0** | Secret redaction (`RedactionHook`), OWASP LLM01 data fencing, anti-cheat `test_baseline`, Mode C bi-temporal memory (BM25 + alias + 1-hop), risk-tiered optimistic snapshots, AST/JS/TS semantic contracts, Open Archive 3.0, and 6 host adapters | `runtime/security.py`, `runtime/memory_store.py`, `runtime/semantic_contracts.py` |
| **v3.1.0** | Goal Sufficiency & Self-Extending Horizon Loop, closed-loop scheduler integration, expanded MCP toolset, and `--no-adaptive` deterministic switch | `runtime/goal_horizon.py`, `runtime/scheduler.py`, `integrations/mcp_server.py` |
| **v3.2.0** | Zero-dependency `pyproject.toml` (`uvx`/`pipx` `b2b` & `b2b-mcp`), official MCP Registry `server.json`, 5-client `--print-config` generator, GitHub Action `b2b-ci-gate` | `pyproject.toml`, `server.json`, `.github/workflows/b2b-ci-gate.yml` |
| **v3.3.0** | Zero-dependency 4D benchmark & ablation admission suite (DAG, 50-turn memory, anti-cheat, Score-vs-Expenditure) with Markdown/JSON export | `benchmarks/run_suite.py` |
| **v3.4.0** | Pluggable Heavy `plugins/` (CDP verifier, 1-bit ISBC + MRL hybrid memory, Redis lease, hysteresis routing telemetry, automatic Lite fallback), Sink + sliding-window context compression, Base+Delta snapshots | `plugins/`, `runtime/context_gateway.py`, `runtime/snapshot_backend.py` |
| **v3.5.0** | Pure-stdlib Swarm speculative execution (isolated staging, adaptive `k`, suffix rollback), 6-channel Pheromone/PID homeostasis controller, MAP-Elites / `# EVOLVE-BLOCK` grid | `runtime/swarm_speculator.py`, `runtime/pheromone_thermostat.py`, `runtime/elites_archive.py` |
| **v4.0.0** | 3-way Git Merge Driver for `.b2b/events.jsonl`, adaptive immune antibody store (`.b2b/antibodies.json`), 64-hash MinHash deduplication + `export-sft` (TOON), OTel GenAI/MCP export, and read-only `127.0.0.1` SSE `b2b watch` | `runtime/git_merge_driver.py`, `runtime/antibodies.py`, `runtime/sleep_consolidate.py`, `runtime/sft_exporter.py`, `runtime/watch_otel.py` |
| **v5.0.0** | Epistemic hypothesis ledger & EVOI gating (`hypothesis_evoi.py`), `O(log N)` causal bisect & counterfactual replay (`causal_bisect.py`), offline meta-harness tuning with human approval (`meta_harness.py`), macro playbook compiler (`macro_compiler.py`), and 3 orthogonal core facades (`HomeostasisController`, `ContextPipeline`, `DeterministicGate`) | `runtime/hypothesis_evoi.py`, `runtime/causal_bisect.py`, `runtime/meta_harness.py`, `runtime/macro_compiler.py`, `runtime/orthogonal_core.py` |
| **v5.2.0–v5.2.2** | Physical Memory-Task Separation (`GlobalMemoryStore`, `MemoryGateway`, `TaskWorkspace`, Verified Memory Promotion Pipeline), MCP export path-boundary enforcement, lock-free read-only memory audit (`chmod 555` safe, WAL fail-closed), Windows `msvcrt` locking & cross-platform atomic snapshot hardening, and 3-tier distribution packages (`plugin.zip` / `skill.zip` / `runtime.zip`) with 44 zero-dep MCP tools | `runtime/memory_separation.py`, `integrations/mcp_server.py`, `.codex-plugin/plugin.json` |
| **v5.3.0** | Verification-to-Commit Gate Binding (`runtime/gate_state.py`), R01 Redacted Field Report, R02 Verification Integrity Guard, R03 Independent Review Protocol, R04 Passive Update Notice, R05 SHA-256 Safe Download, R06 MCP 55/13 Layering (`full` 55 / `core` 13), Three-Stage Charter Bundle, 127.0.0.1-only Local Control Panel & Read-Only External Skill Audit | `runtime/gate_state.py`, `runtime/field_report.py`, `runtime/verify_integrity.py`, `runtime/independent_review.py`, `runtime/update_check.py`, `runtime/safe_download.py`, `integrations/mcp_server.py`, `runtime/charter_bundle.py`, `runtime/control_panel.py`, `runtime/skill_audit.py` |

### Architecture Principles

1. **Zero-Dependency Core**: Requires only Python 3.10+ standard library — no Docker, Redis, or vector database required.
2. **Pluggable Heavy Extensions with Automatic Fallback**: Heavy modules in `plugins/` load on demand and fall back cleanly to Lite whenever optional dependencies are absent; lock pure deterministic mode anytime via `B2B_PROFILE=lite` or `--no-adaptive`.
3. **Single Authoritative Ledger (Fail-Closed)**: `.b2b/events.jsonl` and verified external receipts are the sole source of truth; any hash-chain or `ORIGIN_SHA256` mismatch halts immediately without overwriting `release/`.

<a id="60-second-quickstart"></a>
## 60-Second Quickstart

```bash
# 1. Run directly via uvx / pipx (zero external dependencies)
uvx --from . b2b --help
uvx --from . b2b-mcp --print-config claude-desktop

# 2. Verify all 275 strict unit tests & 5 Heavy Armor self-tests
python3 -W error::ResourceWarning -m unittest discover -s tests -v
python3 scripts/self_test.py

# 3. Run the deterministic 4D benchmark & 5-row ablation suite
python3 benchmarks/run_suite.py --out-dir ./benchmark_out

# 4. Force deterministic Lite mode anytime
B2B_PROFILE=lite python3 runtime/b2b_runtime.py --no-adaptive --help
```

### MCP Client Configuration (`--print-config`)

Generate copy-paste configs for Claude Desktop, Cursor, Windsurf, VS Code, or Claude Code:

```bash
python3 integrations/mcp_server.py --print-config cursor
```

### Key Directories

```text
brick-by-brick/
├── SKILL.md                       # Track A core skill (v5.3.0)
├── references/                    # 19 progressive-disclosure reference sheets (v3.0–v5.3.0)
├── runtime/                       # Track B pure-stdlib execution kernel (ledger, memory separation, horizon, swarm, v5.3.0 core)
├── plugins/                       # Optional Heavy plugins (CDP, Hybrid ISBC+MRL, Redis lease, telemetry) with Lite fallback
├── integrations/                  # Stdlib MCP stdio server (55 tools) & PreToolUse/Stop hook guard
├── scripts/                       # 5 Heavy Armor scripts (lock_guard, pre_end_check, fingerprint_sign, drift_diff, snapshot_ckpt) + self_test
├── benchmarks/                    # Deterministic 4D benchmark & 5-row ablation admission suite
├── tests/                         # 275 strict tests (ResourceWarning as error)
├── docs/                          # Interactive official showcase site (GitHub Pages)
├── pyproject.toml                 # Zero-dependency package metadata (b2b, b2b-mcp)
├── server.json                    # MCP Registry manifest (io.github.Gg22333/brick-by-brick)
└── .github/workflows/             # Cross-OS CI & b2b-ci-gate workflow template
```

## Field Reports & Impact (`/b2b-report`)

Inspect what `brick-by-brick` caught or prevented and optionally share a redacted field report (zero source code, file paths, prompts, memory text, or secrets; never uploads automatically):

- **Mode A (Desktop Plugin / CLI)**: Run `/b2b-report` in chat, call `b2b_export_report`, or run `python3 runtime/b2b_runtime.py export-report .` to write `.b2b/B2B_FIELD_REPORT.md` (and `b2b_export_dashboard` for a visual HTML summary).
- **Mode B (Web Chat Skill Only)**: Send `/b2b-report` at the end of a session to generate a standardized self-reported summary (`unknown` for unmeasurable fields).
- **Voluntary Submission**: Preview `B2B_FIELD_REPORT.md` locally, then paste it into a [GitHub Field Report Issue](https://github.com/Gg22333/brick-by-brick/issues/new?title=%5BField+Report%5D+v5.3.0+Usage+Feedback).

## Update Discovery, Safe Download & MCP Toolsets (`v5.3` Additions)

- **Passive Non-Blocking Update Check (Opt-Out Anytime)**: `b2b_status` reads a 24-hour local cache and refreshes silently in the background when stale (1.5s timeout, zero MCP `stdout` output, never downloads or overwrites). Inspect cumulative diffs with `python3 runtime/b2b_runtime.py check-update`, disable persistently with `--disable` (or `--enable` to re-enable), or force strict offline mode via `B2B_OFFLINE=1` / `B2B_NO_UPDATE_CHECK=1`.
- **Safe Verified Artifact Download**: Explicitly download a single release archive into an isolated folder with HTTPS + host allowlist + mandatory SHA-256 verification (never unpacks, executes, or overwrites):
  ```bash
  python3 runtime/b2b_runtime.py download-update --tier plugin --dest ./downloads
  ```
- **MCP Toolset Layering (`core` vs `full`)**: Defaults to `--toolset full` (55 tools) for full backward compatibility. Use `--toolset core` (or `B2B_MCP_TOOLSET=core`) to expose 13 core tools (including `b2b_init`) and reduce MCP tool schema payload by ~75%.
- **Environment & External Skill Audit + Local Control Panel**: Run `python3 runtime/b2b_runtime.py audit-env .` (read-only static compatibility/security scan of external skills) or launch `python3 runtime/b2b_runtime.py panel .` (zero-dep `127.0.0.1` CSRF-protected web control panel).
- **Multi-Agent & Single-Agent 4-Turn Anti-Cheat Charter**: Use `charter-project-plan` -> `charter-exec-plan` -> `charter-issue` -> `charter-enforce` to seal a SHA-256 `index_bundle.json` blocking out-of-scope edits, laziness placeholders, contract tampering, and single-turn collapse.
- **Dynamic Usage Log Cap**: `.b2b/mcp_usage.jsonl` dynamically adapts its pruning ceiling based on free disk space and ledger size (2 MiB baseline, 512 KiB on low disk, up to 8 MiB on roomy disks, or custom via `B2B_USAGE_MAX_BYTES`).
- **Slash Command `/b2b-panel`**: Launch the `127.0.0.1`-only local Control Panel in the background (`python3 -B runtime/b2b_runtime.py panel .`, with `--port <port>`, `--skills-dir <dir>` and `--stop`; use `python` on Windows, never bind `0.0.0.0`), returning the `http://127.0.0.1:<port>` URL. In Mode B web chat, local HTTP panels require Mode A — use `/b2b-audit` or `/b2b-report` instead.
- **Slash Command `/b2b-update`**: Check for updates with `b2b_check_update` (MCP) or `python3 -B runtime/b2b_runtime.py check-update --no-cache` (`--include-prerelease` supported); toggle passive reminders with `--disable` / `--enable`; `--download <plugin|skill|runtime> <dest>` runs `download-update --tier <tier> --dest <dest>` with mandatory HTTPS + SHA-256 verification and never auto-unpacks or overwrites existing files. Mode B (no network/runtime) points to the GitHub Releases page.

## License

MIT License — maintained by [@Gg22333](https://github.com/Gg22333).
