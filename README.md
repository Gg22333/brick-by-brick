# brick-by-brick (v3.0.0)

**A zero-dependency durable execution kernel (brake, compass & limit-switch) for long LLM tasks and large-I/O workflows — combining a pure-Markdown Track A protocol (`SKILL.md`) with a stdlib Python 3 Track B runtime featuring idempotent hash-chained ledgers, `GATE_POLICY` human gates, per-brick Time-Travel checkpoints, content-addressed verification caching, and scoped downstream handoffs.**  
**面向大模型长任务与大输入输出场景的零依赖持久化刹车与罗盘内核——结合纯 Markdown 的 Track A 协议（`SKILL.md`）与纯 Python 3 标准库 Track B 运行时，提供幂等哈希链账本、`GATE_POLICY` 显式人工门禁、按 Brick 定点回退（Time-Travel）、内容寻址校验缓存与最小依赖交接包。**

[English](#english) · [简体中文](#简体中文)

---

## Repository Structure / 仓库结构

```text
brick-by-brick/
├── .github/
│   ├── ISSUE_TEMPLATE/
│   │   ├── bug_report.md          # Bug report template / Bug 反馈模板
│   │   └── feature_request.md     # Feature request template / 功能建议模板
│   └── workflows/
│       └── ci.yml                 # Cross-OS GitHub Actions CI (Linux/macOS/Windows)
├── .gitignore                     # Ignores .b2b/, .b2b.lock, __pycache__, *_ckpt_latest.zip
├── CHANGELOG.md                   # Release history / 版本变更记录
├── CONTRIBUTING.md                # Contribution guidelines / 贡献指南
├── LICENSE                        # MIT License
├── README.md                      # Bilingual documentation (EN / ZH-CN)
├── SKILL.md                       # Track A pure-Markdown Agent Skill kernel (v3.0.0)
├── integrations/                  # Zero-dep stdlib MCP stdio server + Agent Hook guard
│   ├── mcp_server.py              # JSON-RPC 2.0 MCP server exposing 15 Track B tools
│   ├── hooks/b2b_hook_guard.py    # Fail-Closed PreToolUse/Stop guard (Claude Code / Cursor)
│   └── README.md                  # Copy-paste MCP & hook config snippets
├── runtime/                       # Track B zero-dependency runtime sidecar (stdlib Python 3)
│   ├── b2b_runtime.py             # CLI entry (event/transition/rebuild/verify/checkpoint/recover/handoff)
│   ├── ledger_runtime.py          # Idempotent hash-chained events.jsonl + SQLite WAL + GATE_POLICY
│   ├── verify_gate.py             # Content-addressed (input_hash) file/regex/cmd/origin verifier
│   ├── recovery_engine.py         # Fail-Closed replay + per-brick Time-Travel atomic rollback
│   ├── context_gateway.py         # 4-bucket clipper + scoped dependency handoff generator
│   └── model_adapter.py           # ModelAdapter / MockAdapter interface
├── scripts/                       # Track A/B Heavy Armor hooks (stdlib Python 3)
│   ├── README.md                  # Hook usage & quick self-test guide
│   ├── lock_guard.py              # Unified atomic file lock (CLI check/acquire/release + FileLock)
│   ├── pre_end_check.py           # Pre-END leak, 0-byte, UTF-8, JSON/PY/HTML/JS & MD link gate
│   ├── fingerprint_sign.py        # Deterministic SHA-256 signer (dir & --file ORIGIN_SHA256)
│   ├── drift_diff.py              # Active Origin Recall, tamper check & FORBID_REGEX code audit
│   ├── snapshot_ckpt.py           # Atomic snapshots/committed/ swap (commit/rollback) & zip (pack)
│   └── self_test.py               # One-command cross-platform self-test for all 5 scripts
├── tests/                         # Unit, concurrency, recovery, cache & handoff test suite
│   ├── test_concurrency.py        # Multi-process ledger writes, lock & reconciliation tests
│   ├── test_context.py            # Context clipping & scoped handoff tests
│   ├── test_portability.py        # ModelAdapter tests
│   ├── test_recovery.py           # Fail-Closed chain/origin & Time-Travel rollback tests
│   ├── test_runtime.py            # Idempotency, GATE_POLICY & projection consistency tests
│   └── test_verification.py       # Verify gate, input_hash cache & CLI tests
└── examples/
    ├── B2B_ORIGIN.example.md      # Read-only Origin Index Pack example
    ├── B2B_STATE.example.md       # Mode A mid-flight state & blocker example
    ├── B2B_STATE.completed.md     # Mode A completed run state example
    ├── MODE_B_CHAT.example.md     # Mode B chat-only & [B2B:RECALL:ORIGIN] example
    └── DRIFT_AUDIT.example.md     # Active Origin Recall 3-line drift audit example
```

---

<a id="english"></a>

## English

### Why `brick-by-brick`?

Long LLM sessions fail when immutable rules get rewritten every turn, retries duplicate side effects, chat compaction silently erodes constraints, or verbose error tracebacks overflow the context window. `brick-by-brick` v3.0.0 locks down five core pillars:

1. **Top-Level Hard Output Contract (`MANDATORY VISIBLE OUTPUTS`)**:
   - Pinned to the top 20 lines of [`SKILL.md`](SKILL.md): Phase 0 Permission Report, Phase 1 `B2B_ORIGIN.md` + `ORIGIN_SHA256` (blocks `T01`), Brick `END` Evidence Triple, and visible `[B2B:RECALL:AUDIT]` receipt.
2. **Durable Idempotent Ledger & `GATE_POLICY` Human Gates**:
   - Append-only `.b2b/events.jsonl` hash chain + SQLite WAL projection with `idempotency_key` deduplication (same key + same payload returns cached event; same key + different payload raises conflict) and declarative `interrupt_before` gates pausing for explicit `--approved` confirmation.
3. **Per-Brick Time-Travel Checkpoints & Fail-Closed Recovery**:
   - `b2b_runtime.py checkpoint` saves per-brick `.b2b/checkpoints/ckpt_<ID>.zip` snapshots; `recover --target-brick <ID> --apply-rollback` rolls back safely via staged CRC + Zip-Slip verification while enforcing Fail-Closed halts on chain corruption or `ORIGIN_SHA256` mismatch.
4. **Content-Addressed Verification Cache & Scoped Downstream Handoffs**:
   - `verify_gate.py` hashes inputs into `input_hash` to skip redundant `VERIFIED` checks (override with `--no-cache`); `context_gateway.py` builds minimal, budget-clipped `handoff` packages containing only `ORIGIN_ANCHORS`, declared `deps` facts, and `DEAD_ENDS`.
5. **Zero-Dependency Verification Suite**:
   - Verify all unit tests, Heavy Armor scripts, and release hygiene on Linux, macOS, or Windows:
     ```bash
     python3 -W error::ResourceWarning -m unittest discover -s tests -v
     python3 scripts/self_test.py
     python3 scripts/pre_end_check.py .
     ```

### Installation & Platform Setup

- **Hosted Web Chat (Track A, Pure-Protocol)**: Where executable `.py` scripts are disallowed, install or attach ONLY `SKILL.md` (`mode=B; guard_tier=light`), and run Track B (`runtime/` + `scripts/`) locally from the release archive.
- **Claude Code / Cursor / Windsurf / Local IDE**: Clone or unpack this release into your agent's skills directory keeping `SKILL.md`, `scripts/`, and `runtime/` side-by-side.

### Shorthand Aliases

- `/b2b-init <task>`: Phase 0 check + `B2B_ORIGIN.md` + pause before `T01`.
- `/b2b-next`: Resume next brick with scoped handoff.
- `/b2b-audit`: Emit `[B2B:RECALL:AUDIT]`.

### Contributing & License

Contributions are welcome! See [`CONTRIBUTING.md`](CONTRIBUTING.md). Licensed under the [MIT License](LICENSE).

---

<a id="简体中文"></a>

## 简体中文

### 核心价值：零依赖、双轨隔离、持久化防崩防漂移

`brick-by-brick` v3.0.0 在纯 Python 3 标准库 + 纯 Markdown 双轨架构下，吸收主流工作流工程原语，形成五道硬防线：

1. **顶部硬性可见输出契约（`MANDATORY VISIBLE OUTPUTS`）**：锁定在 [`SKILL.md`](SKILL.md) 顶部，强制输出 Phase 0 权限报告、Phase 1 `B2B_ORIGIN.md` + `ORIGIN_SHA256`、每砖 `END` 证据三元组与 `[B2B:RECALL:AUDIT]` 对账回执。
2. **幂等哈希链账本与 `GATE_POLICY` 显式人工门禁**：`.b2b/events.jsonl` + SQLite WAL 投影支持 `idempotency_key` 防重跑（同键同载荷幂等复用、同键异载荷报冲突），支持 `interrupt_before` 声明式人工门禁，未显式 `--approved` 前自动停机落盘。
3. **按 Brick 定点回退（Time-Travel）与 Fail-Closed 安全底线**：`b2b_runtime.py checkpoint` 留存单砖历史快照，`recover --target-brick <ID> --apply-rollback` 支持暂存区 CRC + Zip-Slip 安全定点回退；账本链损坏或 `ORIGIN_SHA256` 失配时强制 `FAIL_CLOSED_MANUAL_RECOVERY`。
4. **内容寻址校验缓存与最小依赖交接包**：`verify_gate.py` 基于 `input_hash` 跳过输入未变的重复校验（支持 `--no-cache` 强制重跑）；`context_gateway.py` 的 `handoff` 子命令仅向下游投喂不可变锚点、声明的 `deps` 事实与 `DEAD_ENDS`，严格按字符预算截断。
5. **三道硬门禁一键验收（零第三方依赖）**：
   ```bash
   python3 -W error::ResourceWarning -m unittest discover -s tests -v
   python3 scripts/self_test.py
   python3 scripts/pre_end_check.py .
   ```

### 安装与接入方式

- **网页端托管平台（Track A 纯协议模式）**：在禁止上传 `.py` 脚本的网页端环境中，仅安装或导入 `SKILL.md`（零脚本依赖）；本地环境使用完整发行包运行 Track B（`runtime/` + `scripts/`）。
- **Claude Code / Cursor / Windsurf / 本地 IDE**：解压本发行包至技能目录，保持 `SKILL.md`、`scripts/` 与 `runtime/` 同级存放。

### 参与贡献与开源协议

欢迎提交 Issue 或 PR，提交前请阅读 [`CONTRIBUTING.md`](CONTRIBUTING.md) 并确保三道门禁全部通过。本项目基于 [MIT 协议](LICENSE) 开源。

## Integrations & Runnable Case Study (v2.2.0)

- **Zero-Dependency MCP Server & Hooks**: Connect Track B directly into Claude Code, Claude Desktop, Cursor, or Codex without manual CLI calls — see [integrations/README.md](integrations/README.md).
- **1-Second Before/After Case Study**: Read [examples/CASE_STUDY_DRIFT_RECOVERY.md](examples/CASE_STUDY_DRIFT_RECOVERY.md) or run `python3 examples/demo_crash_vs_b2b.py` locally to reproduce unprotected drift vs. `brick-by-brick` rollback, caching, and `GATE_POLICY` pause.

## v2.3.0 DAG Scheduler, Anti-Tamper Lock & Architecture Roadmap

- **5-Layer Scheduler Blueprint**: See [ARCHITECTURE_ROADMAP.md](ARCHITECTURE_ROADMAP.md) for the complete Long-Horizon & Large-I/O Execution Scheduler architecture (`v2.3.0` shipped + `v2.4` Large-I/O chunker roadmap).
- **DAG Scheduling & Mechanical Projection (`runtime/scheduler.py`)**: Run `plan-next` (Critical Path + Unblock scoring, non-blocking `CASCADE_BLOCKED`, `fallback_of` rerouting, optional `mode=wave` for conflict-free parallel subagents), `claim` (advisory TTL file leases), and `project-state` (mechanical `B2B_STATE.projected.md` eliminating LLM summary drift).
- **Anti-Tamper Verifier Lock**: Pass `--protected-hashes-json` and `--owned-paths` to `verify` (or `b2b_verify` via MCP) to block reward-hacking/test weakening and out-of-scope edits.

## v3.0.0 Large-I/O Resumable Chunker, Map-Reduce & Budget Admission

- **Large-I/O Pointer Engine (`runtime/io_chunker.py`)**: Slice large files along logical paragraph/line boundaries into `.b2b/io/<manifest>/io_manifest.json` (`io-slice`), consume one slice at a time via resumable cursor (`io-next`), commit verified chunk outputs (`io-commit`), and run Fail-Closed Map-Reduce assembly (`io-reduce`).
- **In-Flight Budget-as-Control (`budget-check`)**: Evaluates used + planned bytes and retries against hard limits (`ADMIT` / `BACKPRESSURE_WARN` at 80% / `REJECT_OVER_BUDGET` at 100%).
