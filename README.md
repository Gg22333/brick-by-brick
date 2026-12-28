# brick-by-brick (`v5.0.0`)

**A zero-dependency durable execution kernel (brake, compass & limit-switch) for long-horizon LLM tasks and large-I/O workflows — built on a Modular Lite/Heavy architecture (`dependencies = []`, pure Python 3.10+ stdlib + Markdown core, with pluggable Heavy plugins that auto-fallback to Lite).**

**面向大模型长任务与大输入输出场景的零依赖持久化执行内核（刹车、罗盘与限位开关）——坚持「轻核零依赖 + 重能力分块自由插拔」架构：核心零外部依赖、零常驻进程，重能力插件按需挂载并在缺依赖时 100% 自动回退 Lite。**

[English](#english) · [简体中文](#简体中文) · [Benchmarks](#benchmarks-v500) · [Quickstart](#60-second-quickstart)

---

## Benchmarks (`v5.0.0`)

Executed offline via pure Python 3 stdlib (`python3 benchmarks/run_suite.py`):

- **Overall Composite Score**: Raw Baseline `0.205` vs **B2B Lite `0.9663`** vs **B2B Pro `0.9788`**
- **Cost Reduction**: `200.0 -> 54.0` units (**-73.0%**), verification cache hits `6/6`
- **Strict Test Suite**: `112/112` tests passing under `python3 -W error::ResourceWarning` + `self_test.py` `5/5` PASS + `pre_end_check.py` `0` leaks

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
- **Track B（纯标准库 Python 3 运行时）**：零第三方依赖（`pyproject.toml` `dependencies = []`），提供哈希链防篡改账本 `.b2b/events.jsonl`、SQLite WAL 投影、按 Brick 定点 Time-Travel 回退、39 个 MCP 工具、CI 门禁以及一键降级开关（`B2B_PROFILE=lite`、`--no-adaptive`）。

### 核心能力演进（`v3.0.0 → v5.0.0`）

| 版本 | 核心模块与能力 | 关键文件 |
| --- | --- | --- |
| **v3.0.0** | 秘密脱敏（`RedactionHook`）、OWASP LLM01 数据围栏、反测试作弊 `test_baseline`、Mode C 双时态记忆（BM25 + 别名 + 1-hop）、风险分级乐观快照、AST/JS/TS 语义契约、Open Archive 3.0 与 6 宿主适配器 | `runtime/redaction.py`, `runtime/memory_engine.py`, `runtime/semantic_contract.py` |
| **v3.1.0** | 目标充分性自检与地平线自扩展（Goal-Horizon Loop）、调度器闭环集成、39 个 MCP 工具、`--no-adaptive` 确定性开关 | `runtime/goal_horizon.py`, `runtime/scheduler.py`, `integrations/mcp_server.py` |
| **v3.2.0** | 零依赖 `pyproject.toml`（支持 `uvx`/`pipx` 全局 `b2b` 与 `b2b-mcp`）、官方 MCP Registry `server.json`、5 客户端 `--print-config` 配置生成器、GitHub Action `b2b-ci-gate` | `pyproject.toml`, `server.json`, `.github/workflows/b2b-ci-gate.yml` |
| **v3.3.0** | 零依赖 4 维基准与消融评测套件（DAG 先置、50 轮记忆改口、反作弊与防注入、Score-vs-Expenditure 成本曲线），自动导出 Markdown/JSON 报告 | `benchmarks/run_suite.py` |
| **v3.4.0** | 可插拔 Heavy `plugins/`（CDP 浏览器校验、1-bit 二值指纹 + MRL 混合记忆、Redis 租约、带防抖的路由遥测，缺依赖自动回退 Lite）；Sink + 滑动窗口弹性前缀压缩与 Base+Delta 增量快照 | `plugins/`, `runtime/context_gateway.py`, `runtime/snapshot_backend.py` |
| **v3.5.0** | 纯标准库 Swarm 推测执行（隔离暂存 + 自适应 `k` + 后缀回滚）、6 通道信息素/PID 稳态调控器、MAP-Elites / `# EVOLVE-BLOCK` 局部演进网格 | `runtime/swarm_speculator.py`, `runtime/pheromone_thermostat.py`, `runtime/elites_archive.py` |
| **v4.0.0** | `.b2b/events.jsonl` 专用三路 Git Merge Driver（幂等去重 + 哈希链重封）、适应性免疫抗体库 `.b2b/antibodies.json`、64-hash MinHash 去重与 `export-sft`（含 TOON 格式）、OTel GenAI/MCP 导出与本地 `127.0.0.1` 只读 SSE `b2b watch` | `runtime/git_merge_driver.py`, `runtime/antibodies.py`, `runtime/sleep_consolidate.py`, `runtime/sft_exporter.py`, `runtime/watch_otel.py` |
| **v5.0.0** | 认知假设账本与 EVOI 门控（`hypothesis_evoi.py`）、$O(\log N)$ 因果二分与反事实回放（`causal_bisect.py`）、离线元框架调优（`meta_harness.py` + 人工审批门）、宏 Playbook 编译器（`macro_compiler.py` -> `recipes/compiled/`）、三大正交收敛门面（`HomeostasisController`、`ContextPipeline`、`DeterministicGate`） | `runtime/hypothesis_evoi.py`, `runtime/causal_bisect.py`, `runtime/meta_harness.py`, `runtime/macro_compiler.py`, `runtime/orthogonal_core.py` |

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
- **Track B (Pure-Stdlib Python 3.10+ Runtime)**: Zero external dependencies (`dependencies = []`), providing an append-only SHA-256 hash-chained ledger (`.b2b/events.jsonl`), SQLite WAL projection, per-brick Time-Travel checkpoints, 39 MCP tools, optional Heavy plugins with 100% automatic Lite fallback, Swarm/PID/MAP-Elites control, Git Merge Driver, adaptive immune antibodies, SFT/OTel exporters, and v5.0 cognitive horizon modules (`hypothesis_evoi`, `causal_bisect`, `meta_harness`, `macro_compiler`, `orthogonal_core`).

---

<a id="60-second-quickstart"></a>
## 60-Second Quickstart

```bash
# 1. Run directly via uvx / pipx (zero external dependencies)
uvx --from . b2b --help
uvx --from . b2b-mcp --print-config claude-desktop

# 2. Verify all 112 strict unit tests & 5 Heavy Armor self-tests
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
├── SKILL.md                       # Track A core skill (v5.0.0)
├── references/                    # 13 progressive-disclosure reference sheets (v3.0–v5.0)
├── runtime/                       # Track B pure-stdlib execution kernel (ledger, memory, horizon, swarm, v5.0 cognitive core)
├── plugins/                       # Optional Heavy plugins (CDP, Hybrid ISBC+MRL, Redis lease, telemetry) with Lite fallback
├── integrations/                  # Stdlib MCP stdio server (39 tools) & PreToolUse/Stop hook guard
├── scripts/                       # 5 Heavy Armor scripts (lock_guard, pre_end_check, fingerprint_sign, drift_diff, snapshot_ckpt) + self_test
├── benchmarks/                    # Deterministic 4D benchmark & 5-row ablation admission suite
├── tests/                         # 112 strict tests (ResourceWarning as error)
├── pyproject.toml                 # Zero-dependency package metadata (b2b, b2b-mcp)
├── server.json                    # MCP Registry manifest (io.github.Gg22333/brick-by-brick)
└── .github/workflows/             # Cross-OS CI & b2b-ci-gate workflow template
```

## License

MIT License — maintained by [@Gg22333](https://github.com/Gg22333).
