# brick-by-brick (`v5.2.2`)

**A zero-dependency durable execution kernel (brake, compass & limit-switch) for long-horizon LLM tasks and large-I/O workflows — built on a Modular Lite/Heavy architecture (`dependencies = []`, pure Python 3.10+ stdlib + Markdown core, with pluggable Heavy plugins that auto-fallback to Lite).**

**面向大模型长任务与大输入输出场景的零依赖持久化执行内核（刹车、罗盘与限位开关）——坚持「轻核零依赖 + 重能力分块自由插拔」架构：核心零外部依赖、零常驻进程，重能力插件按需挂载并在缺依赖时 100% 自动回退 Lite。**

[Install Modes](#install-modes) · [English](#english) · [简体中文](#简体中文) · [Benchmarks](#benchmarks) · [Quickstart](#60-second-quickstart)

---

> **Maturity & Benchmark Scope Note (`v5.2.2`, `Cross-platform · Linux / macOS / Windows`)**:
> - `benchmarks/run_suite.py` is an **offline deterministic micro-benchmark and anti-bloat regression gate**, not a live-LLM SWE-bench evaluation; its scores measure architectural invariant enforcement rather than end-to-end model intelligence.
> - `runtime/meta_harness.py` performs **deterministic rule-based heuristic parameter tuning** with explicit human approval (not black-box RL).
> - `v5.2.2` continues physical **Memory-Task Separation** (`runtime/memory_separation.py`): `GlobalMemoryStore` (independent root, namespaces, cross-process lock & hash-chained audit) ↔ `MemoryGateway` (ACL + retrieval budget) ↔ isolated `TaskWorkspace` + `Verified Memory Promotion Pipeline` (only verified, evidence-backed `CONFIRMED` facts may promote).

<a id="install-modes"></a>
## Modular Installation (按需分层安装)

`brick-by-brick` is a **durable execution kernel** distributed in three modular tiers — install only the protocol skill, or install the complete desktop plugin with the 44-tool local MCP server:

| Tier / 形态 | Package / 文件 | Included / 包含内容 | Best For / 适用场景 |
| :--- | :--- | :--- | :--- |
| **1. Complete Plugin (Mode A · Recommended)** | `brick-by-brick-v5.2.2-plugin.zip` | `.codex-plugin/plugin.json` + `.claude-plugin/plugin.json` + `.mcp.json` + `skills/brick-by-brick/` + 44-tool zero-dep local MCP server | **Codex Desktop / Claude Code** — drag-and-drop into "Create Plugin" for both protocol rules and mechanical ledger/lock/audit enforcement. |
| **2. Skill Only (Mode B · Zero-Code)** | `brick-by-brick-v5.2.2-skill.zip` (or single `SKILL.md`) | Pure-Markdown execution protocol, `B2B_ORIGIN.md`, `ORIGIN_SHA256`, `RECALL:AUDIT`, `/b2b-init`, `/b2b-next`, `/b2b-audit` | **Web chats (ChatGPT / Gemini / Claude Web)** or no-terminal environments — zero Python required, upgrade seamlessly to the full plugin later. |
| **3. Source & CLI Runtime (Dev / CI)** | `brick-by-brick-v5.2.2-runtime.zip` or `git clone` | Full source tree, 181 strict unit tests, offline 4D benchmark suite, Git Merge Driver, optional Heavy `plugins/` | **Developers, CI gates, custom MCP setups** (`uvx`, `pip install -e .`, self-hosted verification). |

> **Windows tip for Plugin MCP**: `.mcp.json` defaults to `"command": "python3"`. On Windows machines without `python3` on `PATH`, change it to `"python"` or add a custom MCP server pointing to `python -B <plugin_dir>/integrations/mcp_server.py`.

> **Install troubleshooting / 安装排障提示**:
> - **Skill upload dialog**: the pure skill package `brick-by-brick-v5.2.2-skill.zip` has `SKILL.md` + `references/` directly at its archive root, so it can be uploaded as-is to the ChatGPT / Claude "Upload Skill" (上传技能) dialog. 纯 Skill 包根目录即为 `SKILL.md` + `references/`，可直接上传至 ChatGPT / Claude「上传技能」弹窗。
> - **Plugin skill not listed in session**: the complete desktop plugin package `brick-by-brick-v5.2.2-plugin.zip` is meant for Codex Desktop / Claude Code "Create Plugin". If the desktop plugin's skill does not automatically show up in the session list (see openai/codex#22078), unzip `brick-by-brick-v5.2.2-skill.zip` into `~/.codex/skills/brick-by-brick/` (on Windows: `%USERPROFILE%\.codex\skills\brick-by-brick\`). 完整桌面插件包用于 Codex Desktop / Claude Code「创建插件」；若桌面端插件技能未自动出现在会话列表（openai/codex#22078），可将 skill.zip 解压到 `~/.codex/skills/brick-by-brick/`（Windows 为 `%USERPROFILE%\.codex\skills\brick-by-brick\`）。

## Memory and task lifecycle (v5.2.2)

Long-term memory and execution are independent. A task can read permitted shared facts
without rewriting them; only an explicit, policy-checked promotion changes
long-term memory. A later task can supersede a fact without destroying its prior
revision or changing the earlier task's ledger.

**记忆独立于任务生命周期。** 任务归档、暂停和迁移不清除已晋升的共享记忆；
读取共享记忆不会修改其他任务的执行状态，也不会刷新全局事实的访问计数。
经过验证的更新保留旧版本及审计记录。恢复异常时停止写入并保留恢复证据。

See [Memory–Task Separation](references/MEMORY_TASK_SEPARATION.md) for migration
and recovery notes.

## v5.2.2 local stable release

**单机稳定版的验证范围为 Linux x86_64、CPython 3.12.16 / 3.13.5、可信本地文件系统。**
Windows、macOS、其他 Python 版本和多机部署尚未完成验收。升级前请阅读
[验收报告与迁移说明](AUDIT_V5.2.1.md)。旧版本不要与本版同时写入同一工作区。

This release covers trusted Linux workspaces. The 44 MCP tools use the Python
standard library at runtime. Run `python -B examples/validate_local_release.py`
to exercise stdio restarts, approval, contention and 100 sequential bricks in
isolated temporary projects. The cross-platform workflow is provided for further validation.

- **Leases** — Persist the acquisition token privately. Release with the same
  owner and token. Keep worker IDs distinct. Stop work when a lease expires.
  A lock conflict requires waiting or stopping, never rolling back another worker's files.
- **Recovery** — Stop writers before restoring. A shortened ledger, retained
  backup or pending multi-file restoration requires operator review. Keep a
  separate backup of the project, memory and original key.

- **MCP migration** — Select a server-owned `verifier_id`, `integration_id` or list of
  external verifier IDs. Set `B2B_PROJECT_ROOT` and `B2B_MCP_VERIFIERS_JSON` on the
  server for optional command checks. Client-supplied commands are rejected.
  Local trusted CLI verification remains available.
- **Memory** — Standalone local assertions have limited evidentiary value.
  Strict deployments require a provisioned external key and an independent
  trusted callback for new shared facts. See [memory policy](references/MEMORY_TASK_SEPARATION.md).
- **State** — Use legal transitions from the stored state. Replay comparison
  uses a temporary database copy outside the source tree under normal system
  temporary-directory settings. Stop concurrent writers for an authoritative audit.
- **Snapshots** — Remove links and reparse points from the files being captured.
  For Python 3.10 tests only, install `tomli`. Building a wheel uses setuptools 61.0+.

<a id="benchmarks"></a>

## Benchmarks (`v5.2.2` — Offline Deterministic Suite)

Executed offline via pure Python 3 stdlib (`python3 benchmarks/run_suite.py`, observed local runtime `52.98 ms` (timing varies)):

- **Overall Composite Score**: Raw Baseline `0.205` vs **B2B Lite `0.9663`** vs **B2B Pro `0.9788`**
- **Cost Reduction**: `200.0 -> 54.0` units (**-73.0%**), verification cache hits `6/6`
- **Strict Test Suite**: `181/181` tests passing under `python3 -W error::ResourceWarning` + `self_test.py` `5/5` PASS + `pre_end_check.py` `0` leaks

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

---

<a id="简体中文"></a>
## 简体中文

### 为什么需要 `brick-by-brick`？

当大模型连续执行多文件构建、长周期重构、大文档/OCR 流水线或跨会话对话时，最常见的问题不是「单步能力不够」，而是**上下文膨胀、中途漂移、静默覆盖、测试作弊以及压缩后忘记原始约束**。

`brick-by-brick` 提供一套物理隔离、可审计、可回退的双轨执行内核：
- **Track A（纯 Markdown 协议技能 `SKILL.md`）**：零 `.py` 依赖，可直接用于 Web 聊天或受限沙箱；物理分离只读 `B2B_ORIGIN.md`（`ORIGIN_SHA256` 防篡改锁，仅允许 `[B2B:ORIGIN:AMEND]` 修订）与滚动 `B2B_STATE.md`，强制执行 4 项可见输出契约、3 级主动原点召回（Active Origin Recall）与硬数值切片预算。
- **Track B（纯标准库 Python 3 运行时）**：零第三方依赖（`pyproject.toml` `dependencies = []`），提供哈希链防篡改账本 `.b2b/events.jsonl`、SQLite WAL 投影、按 Brick 定点 Time-Travel 回退、44 个 MCP 工具、CI 门禁以及一键降级开关（`B2B_PROFILE=lite`、`--no-adaptive`）。

### 核心能力演进（`v3.0.0 → v5.2.2`）

| 版本 | 核心模块与能力 | 关键文件 |
| --- | --- | --- |
| **v3.0.0** | 秘密脱敏（`RedactionHook`）、OWASP LLM01 数据围栏、反测试作弊 `test_baseline`、Mode C 双时态记忆（BM25 + 别名 + 1-hop）、风险分级乐观快照、AST/JS/TS 语义契约、Open Archive 3.0 与 6 宿主适配器 | `runtime/security.py`, `runtime/memory_store.py`, `runtime/semantic_contracts.py` |
| **v3.1.0** | 目标充分性自检与地平线自扩展（Goal-Horizon Loop）、调度器闭环集成、39 个 MCP 工具、`--no-adaptive` 确定性开关 | `runtime/goal_horizon.py`, `runtime/scheduler.py`, `integrations/mcp_server.py` |
| **v3.2.0** | 零依赖 `pyproject.toml`（支持 `uvx`/`pipx` 全局 `b2b` 与 `b2b-mcp`）、官方 MCP Registry `server.json`、5 客户端 `--print-config` 配置生成器、GitHub Action `b2b-ci-gate` | `pyproject.toml`, `server.json`, `.github/workflows/b2b-ci-gate.yml` |
| **v3.3.0** | 零依赖 4 维基准与消融评测套件（DAG 先置、50 轮记忆改口、反作弊与防注入、Score-vs-Expenditure 成本曲线），自动导出 Markdown/JSON 报告 | `benchmarks/run_suite.py` |
| **v3.4.0** | 可插拔 Heavy `plugins/`（CDP 浏览器校验、1-bit 二值指纹 + MRL 混合记忆、Redis 租约、带防抖的路由遥测，缺依赖自动回退 Lite）；Sink + 滑动窗口弹性前缀压缩与 Base+Delta 增量快照 | `plugins/`, `runtime/context_gateway.py`, `runtime/snapshot_backend.py` |
| **v3.5.0** | 纯标准库 Swarm 推测执行（隔离暂存 + 自适应 `k` + 后缀回滚）、6 通道信息素/PID 稳态调控器、MAP-Elites / `# EVOLVE-BLOCK` 局部演进网格 | `runtime/swarm_speculator.py`, `runtime/pheromone_thermostat.py`, `runtime/elites_archive.py` |
| **v4.0.0** | `.b2b/events.jsonl` 专用三路 Git Merge Driver（幂等去重 + 哈希链重封）、适应性免疫抗体库 `.b2b/antibodies.json`、64-hash MinHash 去重与 `export-sft`（含 TOON 格式）、OTel GenAI/MCP 导出与本地 `127.0.0.1` 只读 SSE `b2b watch` | `runtime/git_merge_driver.py`, `runtime/antibodies.py`, `runtime/sleep_consolidate.py`, `runtime/sft_exporter.py`, `runtime/watch_otel.py` |
| **v5.0.0** | 认知假设账本与 EVOI 门控（`hypothesis_evoi.py`）、$O(\log N)$ 因果二分与反事实回放（`causal_bisect.py`）、离线元框架调优（`meta_harness.py` + 人工审批门）、宏 Playbook 编译器（`macro_compiler.py` -> `recipes/compiled/`）、三大正交收敛门面（`HomeostasisController`、`ContextPipeline`、`DeterministicGate`） | `runtime/hypothesis_evoi.py`, `runtime/causal_bisect.py`, `runtime/meta_harness.py`, `runtime/macro_compiler.py`, `runtime/orthogonal_core.py` |
| **v5.2.0–v5.2.2** | 记忆与任务物理分离（GlobalMemoryStore / MemoryGateway / TaskWorkspace / Verified Memory Promotion Pipeline）、MCP 导出路径穿越封堵、chmod 555 无锁只读记忆审计与 WAL 失败关闭、Windows 并发锁与跨平台快照原子替换加固、三层按需分发包（plugin.zip / skill.zip / runtime.zip）与 44 工具零依赖 MCP | `runtime/memory_separation.py`, `integrations/mcp_server.py`, `.codex-plugin/plugin.json` |

### 架构原则

1. **轻核零依赖**：核心运行仅需 Python 3.10+ 标准库，不强制启动 Docker、Redis 或向量数据库。
2. **重能力可插拔与自动降级**：`plugins/` 中的重组件按需启用，环境缺失依赖时自动回退 Lite；任何时候均可通过 `B2B_PROFILE=lite` 或 `--no-adaptive` 一键锁回纯确定性模式。
3. **单一权威账本（Fail-Closed）**：`.b2b/events.jsonl` 与外部校验回执为唯一真相源；哈希链或 `ORIGIN_SHA256` 校验失败时强制停机，绝不覆盖 `release/`。

---

<a id="english"></a>
## English

### What is `brick-by-brick`?

`brick-by-brick` is a dual-track durable execution kernel designed to stop context overflow, post-compaction goal drift, dirty-state overwrites, and reward-hacking in long-horizon LLM coding, research, and data workflows:

- **Track A (`SKILL.md` + 13 progressive-disclosure `references/*.md`)**: Pure-Markdown protocol with zero `.py` dependency for hosted web chat or sandboxed agents. Enforces read-only `B2B_ORIGIN.md` (`ORIGIN_SHA256` tamper lock), rolling `B2B_STATE.md`, 4 Mandatory Visible Outputs, 3-tier Active Origin Recall, and `GATE_POLICY` human checkpoints.
- **Track B (Pure-Stdlib Python 3.10+ Runtime)**: Zero external dependencies (`dependencies = []`), providing an append-only SHA-256 hash-chained ledger (`.b2b/events.jsonl`), SQLite WAL projection, per-brick Time-Travel checkpoints, 44 MCP tools, optional Heavy plugins with 100% automatic Lite fallback, Swarm/PID/MAP-Elites control, Git Merge Driver, adaptive immune antibodies, SFT/OTel exporters, and v5.0 cognitive horizon modules (`hypothesis_evoi`, `causal_bisect`, `meta_harness`, `macro_compiler`, `orthogonal_core`).

---

<a id="60-second-quickstart"></a>
## 60-Second Quickstart

```bash
# 1. Run directly via uvx / pipx (zero external dependencies)
uvx --from . b2b --help
uvx --from . b2b-mcp --print-config claude-desktop

# 2. Verify all 181 strict unit tests & 5 Heavy Armor self-tests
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
├── SKILL.md                       # Track A core skill (v5.2.2)
├── references/                    # 14 progressive-disclosure reference sheets (v3.0–v5.2.2)
├── runtime/                       # Track B pure-stdlib execution kernel (ledger, memory, horizon, swarm, v5.2.2 cognitive & memory-separation core)
├── plugins/                       # Optional Heavy plugins (CDP, Hybrid ISBC+MRL, Redis lease, telemetry) with Lite fallback
├── integrations/                  # Stdlib MCP stdio server (44 tools) & PreToolUse/Stop hook guard
├── scripts/                       # 5 Heavy Armor scripts (lock_guard, pre_end_check, fingerprint_sign, drift_diff, snapshot_ckpt) + self_test
├── benchmarks/                    # Deterministic 4D benchmark & 5-row ablation admission suite
├── tests/                         # 181 strict tests (ResourceWarning as error)
├── pyproject.toml                 # Zero-dependency package metadata (b2b, b2b-mcp)
├── server.json                    # MCP Registry manifest (io.github.Gg22333/brick-by-brick)
└── .github/workflows/             # Cross-OS CI & b2b-ci-gate workflow template
```

## License

MIT License — maintained by [@Gg22333](https://github.com/Gg22333).
