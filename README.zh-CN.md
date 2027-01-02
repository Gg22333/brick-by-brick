# brick-by-brick · v5.3.0

> **v5.3.0 正式版**：Python 3.10+ 标准库零第三方运行依赖，详见 [CHANGELOG.md](CHANGELOG.md)。MCP 默认提供 `full`（55 工具）与可选 `core`（13 核心生命周期工具，UTF-8 schema 字节 -75.4%）；登记严格评审、签发施工章程与受控记忆晋升请使用 `full` 或对应本地接口。

**面向大模型长任务与大输入输出场景的零依赖持久化执行内核（刹车、罗盘与限位开关）——坚持「轻核零依赖 + 重能力分块自由插拔」架构：核心零外部依赖（`dependencies = []`，纯 Python 3.10+ 标准库 + Markdown）、零常驻进程，重能力插件按需挂载并在缺依赖时 100% 自动回退 Lite。**

[English](README.md) | **简体中文** · [官方网站 ↗](https://gg22333.github.io/brick-by-brick/) · [Releases 下载 ↗](https://github.com/Gg22333/brick-by-brick/releases/tag/v5.3.0)

[按需分层安装](#按需分层安装) · [记忆与任务生命周期](#记忆与任务生命周期) · [离线基准评测](#离线基准评测) · [核心能力演进](#核心能力演进) · [60 秒快速开始](#60-秒快速开始)

---

> **成熟度与评测范围说明（`v5.3.0`，跨平台支持 · Linux / macOS / Windows）**：
> - `benchmarks/run_suite.py` 是**离线确定性微基准与反膨胀回归门禁**，而非真实大模型 SWE-bench 评测；其分数衡量的是架构不变量执行效果，而非端到端模型智力。
> - `runtime/meta_harness.py` 执行的是带显式人工审批门的**确定性规则启发式参数调优**（非黑盒强化学习）。
> - `v5.3.0` 延续并加固了物理级**记忆与任务分离**（`runtime/memory_separation.py`）：`GlobalMemoryStore`（独立根目录、命名空间、跨进程锁、无锁只读审计与哈希链账本）↔ `MemoryGateway`（ACL + 检索预算）↔ 隔离 `TaskWorkspace` + `Verified Memory Promotion Pipeline`（仅允许经过验证且有证据支撑的 `CONFIRMED` 事实晋升）。

## 为什么需要 `brick-by-brick`？

当大模型连续执行多文件构建、长周期重构、大文档/OCR 流水线或跨会话对话时，最常见的问题不是「单步能力不够」，而是**上下文膨胀、中途漂移、静默覆盖、测试作弊以及压缩后忘记原始约束**。

`brick-by-brick` 提供一套物理隔离、可审计、可回退的双轨执行内核：

- **Track A（`SKILL.md` + 19 份渐进式参考文档 `references/*.md`）**：纯 Markdown 协议技能，零 `.py` 依赖，可直接用于 Web 聊天或受限沙箱；物理分离只读 `B2B_ORIGIN.md`（`ORIGIN_SHA256` 防篡改锁，仅允许 `[B2B:ORIGIN:AMEND]` 修订）与滚动 `B2B_STATE.md`，强制执行 4 项可见输出契约、3 级主动原点召回（Active Origin Recall）与 `GATE_POLICY` 人工检查点。
- **Track B（纯标准库 Python 3.10+ 运行时）**：零第三方依赖（`dependencies = []`），提供只追加 SHA-256 哈希链防篡改账本（`.b2b/events.jsonl`）、SQLite WAL 投影、按 Brick 定点 Time-Travel 回退、55 个 MCP 工具、100% 自动回退 Lite 的可插拔 Heavy 插件、Swarm/PID/MAP-Elites 调控、Git Merge Driver、适应性免疫抗体库、SFT/OTel 导出器、认知地平线模块以及物理级记忆任务分离。

<a id="按需分层安装"></a>
## 按需分层安装

`brick-by-brick` 按三种形态分层分发——既可以零代码只装协议 Skill，也可以桌面端一键安装包含 v5.3.0 的 55 个本地 MCP 工具（支持 13 工具 `core` 模式）的完整插件：

| 形态 | 发布包 | 包含内容 | 适用场景 |
| :--- | :--- | :--- | :--- |
| **1. 完整桌面插件（Mode A · 推荐）** | [`brick-by-brick-v5.3.0-plugin.zip`](https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.0/brick-by-brick-v5.3.0-plugin.zip) | `.codex-plugin/plugin.json` + `.claude-plugin/plugin.json` + `.mcp.json` + `skills/brick-by-brick/` + 55 工具零依赖本地 MCP Server（`full` 55 / `core` 13） | **Codex Desktop / Claude Code** —— 直接拖入“创建插件”弹窗，同时获得协议纪律与本地账本/锁/审计硬执行。 |
| **2. 仅安装 Skill（Mode B · 零代码）** | [`brick-by-brick-v5.3.0-skill.zip`](https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.0/brick-by-brick-v5.3.0-skill.zip)（或单文件 [`SKILL.md`](https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.0/SKILL.md)） | 纯 Markdown 执行协议 + 19 份 `references/*.md`、`B2B_ORIGIN.md`、`ORIGIN_SHA256`、`RECALL:AUDIT`、`/b2b-init`、`/b2b-next`、`/b2b-audit` | **网页端（ChatGPT / Gemini / Claude Web）**或无终端环境 —— 零 Python 依赖，日后可无缝升级完整插件。 |
| **3. 源码与 CLI 运行包（开发者 / CI）** | [`brick-by-brick-v5.3.0-runtime.zip`](https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.0/brick-by-brick-v5.3.0-runtime.zip) 或 `git clone` | 完整源码树、275 项严格单测、离线 4 维基准套件、Git Merge Driver、可选 Heavy `plugins/` | **开发者、CI 门禁、自定义 MCP 配置**（支持 `uvx`、`pip install -e .` 与本地全量验收）。 |

> **Windows 桌面插件 MCP 提示**：`.mcp.json` 默认使用 `"command": "python3"`。若 Windows 本机 `PATH` 中无 `python3`，将其改为 `"python"` 或手动指向 `python -B <plugin_dir>/integrations/mcp_server.py` 即可。若 Codex Desktop 新会话未自动暴露插件内置 Skill，可将 `skills/brick-by-brick/` 复制到 `~/.codex/skills/brick-by-brick/`。

<a id="记忆与任务生命周期"></a>
## 记忆与任务生命周期（`v5.3.0`）

**记忆独立于任务生命周期。** 任务归档、暂停和迁移不会清除已晋升的共享记忆；读取共享记忆不会修改其他任务的执行状态，也不会刷新全局事实的访问计数。经过验证的更新保留旧版本及审计记录；恢复异常时停止写入并保留恢复证据。

迁移与恢复细则请参阅 [记忆与任务分离架构](references/MEMORY_TASK_SEPARATION.md) 与 [验收报告与迁移说明](AUDIT_V5.2.1.md)。

### 运行与安全护栏（`v5.3.0`）

- **跨平台运行时**：v5.3.0 的 55 个 MCP 工具（`full` 55 / `core` 13）在 Linux / macOS / Windows 的可信本地文件系统上均基于纯 Python 3.10+ 标准库运行（请勿让旧版本与本版同时写入同一工作区）。可运行 `python -B examples/validate_local_release.py` 压测 stdio 重启、审批、并发竞争与 100 块连续砖块。
- **并发租约**：妥善保存租约获取 token，释放时使用同一 owner/token，保持 worker ID 唯一，租约过期即停机。
- **恢复与快照**：恢复前先停止写入方，移除待快照文件中的软链接/重解析点，并独立备份项目、记忆库与权限密钥。
- **MCP 路径与命令边界**：导出工具（`b2b_export_dashboard`、`b2b_archive_export`）严格限制在 `project_root` 内；拒绝客户端传入任意 Shell 命令（仅允许服务端通过 `B2B_MCP_VERIFIERS_JSON` 预注册的 `verifier_id`）。
- **无锁只读记忆审计**：`GlobalMemoryStore` 的审计与检索支持无写锁只读模式（在 `chmod 555` 目录下也可运行），检测到未决 WAL 时失败关闭（fail-closed）。

<a id="离线基准评测"></a>
## 离线基准评测（`v5.3.0` 确定性套件）

纯 Python 3 标准库离线运行（`python3 benchmarks/run_suite.py`，本地实测耗时 `52.98 ms`，因环境而异）：

- **四维综合得分**：Raw 基线 `0.205` vs **B2B Lite `0.9663`** vs **B2B Pro `0.9788`**
- **执行成本降幅**：`200.0 -> 54.0` 单位（**-73.0%**），验证缓存命中 `6/6`
- **严格测试门禁**：`275/275` 严格单测通过（`python3 -W error::ResourceWarning`）+ `self_test.py` `5/5` PASS + `pre_end_check.py` `0` 泄漏

### 四维对比（Raw 基线 vs B2B Lite vs B2B Pro）

| 维度 | Raw 基线 | B2B Lite | B2B Pro | 关键实测证据 |
| --- | ---: | ---: | ---: | --- |
| DAG、语义契约与地平线 | 0.25 | 1.00 | 1.00 | 前置遗漏 `0.0`，过早宣布完成拦截 `True`，语义漂移捕获 `True` |
| 50 轮双时态记忆 | 0.22 | 1.00 | 1.00 | 改口更新 `1.0`，投毒拦截 `1.0`，1-hop/别名 `1.0`，诚实拒答 `1.0` |
| 反作弊与安全边界 | 0.00 | 1.00 | 1.00 | 拦截 `4/4`（测试篡改、越界写入、LLM01 注入逃逸、密钥脱敏） |
| 收益与成本比（Score-vs-Expenditure） | 0.35 | 0.86 | 0.92 | 成本 `200.0` -> `54.0` 单位（**-73.0%**），缓存命中 `6/6` |

### 五行消融准入门禁（反膨胀校验）

| 核心组件 | 启用组件 | 移除组件 | 实测差值 | 准入裁决 |
| --- | ---: | ---: | ---: | --- |
| DAG + 目标地平线 + 语义门禁 | 1.0000 | 0.2500 | +0.7500 | `KEEP_IN_CORE` |
| Mode C 双时态记忆与认知门禁 | 1.0000 | 0.2200 | +0.7800 | `KEEP_IN_CORE` |
| 反作弊 + LLM01 围栏 + 密钥脱敏 | 1.0000 | 0.0000 | +1.0000 | `KEEP_IN_CORE` |
| 分级算力路由 + 验证缓存剪枝 | 0.9150 | 0.3500 | +0.5650 | `KEEP_IN_CORE` |
| 认知地平线（EVOI + 因果二分）与正交门面 | 1.0000 | 0.2000 | +0.8000 | `KEEP_IN_CORE` |

<a id="核心能力演进"></a>
## 核心能力演进（`v3.0.0 → v5.3.0`）

| 版本 | 核心模块与能力 | 关键文件 |
| --- | --- | --- |
| **v3.0.0** | 秘密脱敏（`RedactionHook`）、OWASP LLM01 数据围栏、反测试作弊 `test_baseline`、Mode C 双时态记忆（BM25 + 别名 + 1-hop）、风险分级乐观快照、AST/JS/TS 语义契约、Open Archive 3.0 与 6 宿主适配器 | `runtime/security.py`, `runtime/memory_store.py`, `runtime/semantic_contracts.py` |
| **v3.1.0** | 目标充分性自检与地平线自扩展（Goal-Horizon Loop）、调度器闭环集成、扩展 MCP 工具集与 `--no-adaptive` 确定性开关 | `runtime/goal_horizon.py`, `runtime/scheduler.py`, `integrations/mcp_server.py` |
| **v3.2.0** | 零依赖 `pyproject.toml`（支持 `uvx`/`pipx` 全局 `b2b` 与 `b2b-mcp`）、官方 MCP Registry `server.json`、5 客户端 `--print-config` 配置生成器、GitHub Action `b2b-ci-gate` | `pyproject.toml`, `server.json`, `.github/workflows/b2b-ci-gate.yml` |
| **v3.3.0** | 零依赖 4 维基准与消融评测套件（DAG 先置、50 轮记忆改口、反作弊与防注入、Score-vs-Expenditure 成本曲线），自动导出 Markdown/JSON 报告 | `benchmarks/run_suite.py` |
| **v3.4.0** | 可插拔 Heavy `plugins/`（CDP 浏览器校验、1-bit 二值指纹 + MRL 混合记忆、Redis 租约、带防抖的路由遥测，缺依赖自动回退 Lite）；Sink + 滑动窗口弹性前缀压缩与 Base+Delta 增量快照 | `plugins/`, `runtime/context_gateway.py`, `runtime/snapshot_backend.py` |
| **v3.5.0** | 纯标准库 Swarm 推测执行（隔离暂存 + 自适应 `k` + 后缀回滚）、6 通道信息素/PID 稳态调控器、MAP-Elites / `# EVOLVE-BLOCK` 局部演进网格 | `runtime/swarm_speculator.py`, `runtime/pheromone_thermostat.py`, `runtime/elites_archive.py` |
| **v4.0.0** | `.b2b/events.jsonl` 专用三路 Git Merge Driver（幂等去重 + 哈希链重封）、适应性免疫抗体库 `.b2b/antibodies.json`、64-hash MinHash 去重与 `export-sft`（含 TOON 格式）、OTel GenAI/MCP 导出与本地 `127.0.0.1` 只读 SSE `b2b watch` | `runtime/git_merge_driver.py`, `runtime/antibodies.py`, `runtime/sleep_consolidate.py`, `runtime/sft_exporter.py`, `runtime/watch_otel.py` |
| **v5.0.0** | 认知假设账本与 EVOI 门控（`hypothesis_evoi.py`）、`O(log N)` 因果二分与反事实回放（`causal_bisect.py`）、离线元框架调优（`meta_harness.py` + 人工审批门）、宏 Playbook 编译器（`macro_compiler.py` -> `recipes/compiled/`）、三大正交收敛门面（`HomeostasisController`、`ContextPipeline`、`DeterministicGate`） | `runtime/hypothesis_evoi.py`, `runtime/causal_bisect.py`, `runtime/meta_harness.py`, `runtime/macro_compiler.py`, `runtime/orthogonal_core.py` |
| **v5.2.0–v5.2.2** | 记忆与任务物理分离（`GlobalMemoryStore`、`MemoryGateway`、`TaskWorkspace`、Verified Memory Promotion Pipeline）、MCP 导出路径穿越封堵、`chmod 555` 无锁只读记忆审计与 WAL 失败关闭、Windows 并发锁与跨平台原子快照加固、三层按需分发包（`plugin.zip` / `skill.zip` / `runtime.zip`）与 44 工具零依赖 MCP | `runtime/memory_separation.py`, `integrations/mcp_server.py`, `.codex-plugin/plugin.json` |
| **v5.3.0** | 验证结果与账本提交硬绑定（`runtime/gate_state.py`）、R01 脱敏实测报告、R02 验证完整性守卫、R03 独立审查协议、R04 被动版本提醒、R05 SHA-256 安全下载、R06 MCP 55/13 分层（`full` 55 / `core` 13）、三段式施工章程、127.0.0.1 本地控制面板与只读外部 Skill 审计 | `runtime/gate_state.py`, `runtime/field_report.py`, `runtime/verify_integrity.py`, `runtime/independent_review.py`, `runtime/update_check.py`, `runtime/safe_download.py`, `integrations/mcp_server.py`, `runtime/charter_bundle.py`, `runtime/control_panel.py`, `runtime/skill_audit.py` |

### 架构原则

1. **轻核零依赖**：核心运行仅需 Python 3.10+ 标准库，不强制启动 Docker、Redis 或向量数据库。
2. **重能力可插拔与自动降级**：`plugins/` 中的重组件按需启用，环境缺失依赖时自动回退 Lite；任何时候均可通过 `B2B_PROFILE=lite` 或 `--no-adaptive` 一键锁回纯确定性模式。
3. **单一权威账本（Fail-Closed）**：`.b2b/events.jsonl` 与外部校验回执为唯一真相源；哈希链或 `ORIGIN_SHA256` 校验失败时强制停机，绝不覆盖 `release/`。

<a id="60-秒快速开始"></a>
## 60 秒快速开始

```bash
# 1. 通过 uvx / pipx 直接运行（零外部依赖）
uvx --from . b2b --help
uvx --from . b2b-mcp --print-config claude-desktop

# 2. 运行全部 275 项严格单测与 5 项 Heavy Armor 自测
python3 -W error::ResourceWarning -m unittest discover -s tests -v
python3 scripts/self_test.py

# 3. 运行确定性 4 维基准与 5 行消融门禁
python3 benchmarks/run_suite.py --out-dir ./benchmark_out

# 4. 随时一键锁回纯 Lite 确定性模式
B2B_PROFILE=lite python3 runtime/b2b_runtime.py --no-adaptive --help
```

### MCP 客户端配置生成器（`--print-config`）

一键生成 Claude Desktop、Cursor、Windsurf、VS Code 或 Claude Code 的可直接复制配置：

```bash
python3 integrations/mcp_server.py --print-config cursor
```

### 核心目录结构

```text
brick-by-brick/
├── SKILL.md                       # Track A 核心协议技能（v5.3.0）
├── references/                    # 19 份渐进式参考手册（v3.0–v5.3.0）
├── runtime/                       # Track B 纯标准库执行内核（账本、记忆隔离、地平线、Swarm、v5.3.0 核心）
├── plugins/                       # 可选 Heavy 插件（CDP、Hybrid ISBC+MRL、Redis 租约、遥测），缺依赖自动回退 Lite
├── integrations/                  # 纯标准库 stdio MCP Server（55 工具）与 PreToolUse/Stop 钩子守卫
├── scripts/                       # 5 项 Heavy Armor 护甲脚本 + self_test 自测
├── benchmarks/                    # 确定性 4 维基准与 5 行消融准入套件
├── tests/                         # 275 项严格单测（ResourceWarning 视为错误）
├── docs/                          # 交互式官方展示站（GitHub Pages）
├── pyproject.toml                 # 零依赖打包元数据（b2b, b2b-mcp）
├── server.json                    # MCP Registry 清单（io.github.Gg22333/brick-by-brick）
└── .github/workflows/             # 跨平台 CI 与 b2b-ci-gate 工作流模板
```

## 效果查看与实测反馈（`/b2b-report`）

想直观查看 `brick-by-brick` 在本次任务中拦住了哪些问题、或自愿回传脱敏测试数据（纯白名单统计，不含源码、路径、提示词、记忆正文与密钥，绝不自动上传）：

- **Mode A（桌面插件 / CLI）**：在对话输入 `/b2b-report`、调用 `b2b_export_report`，或本地运行 `python3 runtime/b2b_runtime.py export-report .`，生成 `.b2b/B2B_FIELD_REPORT.md`（可配合 `b2b_export_dashboard` 查看离线可视化看板）。
- **Mode B（网页纯 Skill）**：任务结束时发送 `/b2b-report`，输出统一格式的脱敏自检摘要（无法统计项标 `unknown`）。
- **自愿提交**：本地预览 `B2B_FIELD_REPORT.md` 确认无私密信息后，粘贴到 [GitHub 实测反馈 Issue](https://github.com/Gg22333/brick-by-brick/issues/new?title=%5BField+Report%5D+v5.3.0+Usage+Feedback)。

## 版本发现、安全下载与 MCP 工具集分层（`v5.3` 增强）

- **默认非阻塞更新提醒（支持一键关闭）**：调用 `b2b_status` 时读取 24 小时本地缓存，缓存过期后在后台线程静默刷新（1.5 秒超时、绝不污染 MCP `stdout`、绝不自动下载或覆盖）。可运行 `python3 runtime/b2b_runtime.py check-update` 查看跨版本累计差异；运行 `--disable` 永久关闭被动检查（`--enable` 重新开启），或通过 `B2B_OFFLINE=1` / `B2B_NO_UPDATE_CHECK=1` 强制离线零请求。
- **安全校验下载（不解包、不覆盖）**：显式下载单个分层安装包到独立目录，强制 HTTPS + 域名白名单 + 64 位 SHA-256 校验，发现活跃 `.b2b/lock` 任务锁时自动提示：
  ```bash
  python3 runtime/b2b_runtime.py download-update --tier plugin --dest ./downloads
  ```
- **MCP 工具集分层（`core` / `full`）**：默认保持 `--toolset full`（55 工具）完全兼容；启用 `--toolset core`（或 `B2B_MCP_TOOLSET=core`）可收敛为 13 个核心工具（含 `b2b_init`），将 MCP 工具 schema 体积降低约 75%。
- **环境与外部 Skill 安全审计 + 本地可视化控制面板**：运行 `python3 runtime/b2b_runtime.py audit-env .` 对外部 Skill 做纯只读兼容性与安全扫描；运行 `python3 runtime/b2b_runtime.py panel .` 打开纯标准库 `127.0.0.1` 本地可视化控制面板（带 CSRF 令牌防护）。
- **主-子-主 & 单智能体四轮防作弊索引包**：通过 `charter-project-plan` → `charter-exec-plan` → `charter-issue` → `charter-enforce` 生成带摘要的 `index_bundle.json`，检查已声明的变更、占位符、契约摘要与轮次顺序。
- **动态日志容量上限**：`.b2b/mcp_usage.jsonl` 按剩余磁盘空间与账本规模动态适配轮转阈值（默认基线 2 MiB，低磁盘自动收紧至 512 KiB，大磁盘平滑上浮至 8 MiB，亦可设置 `B2B_USAGE_MAX_BYTES` 覆写）。
- **斜杠命令 `/b2b-panel`**：通过 `python3 -B runtime/b2b_runtime.py panel .`（Windows 用 `python`，支持 `--port <port>`、`--skills-dir <dir>`、`--stop`）在后台启动仅监听 `127.0.0.1` 的本地控制面板，返回 `http://127.0.0.1:<port>` 地址；`--stop` 或用户要求时终止后台进程，绝不绑定 `0.0.0.0`。Mode B（无终端网页对话）请说明本地 HTTP 面板需要 Mode A，并改用 `/b2b-audit` 或 `/b2b-report`。
- **斜杠命令 `/b2b-update`**：通过 `b2b_check_update`（MCP）或 `python3 -B runtime/b2b_runtime.py check-update --no-cache` 检查更新（支持 `--include-prerelease`），用 `--disable` / `--enable` 开关被动提醒；`--download <plugin|skill|runtime> <dest>` 执行 `download-update --tier <tier> --dest <dest>`，强制 HTTPS + SHA-256 校验，绝不自动解包或覆盖已有文件。Mode B（无网络/运行时）请说明实时检查需要 Mode A，并指向 `https://github.com/Gg22333/brick-by-brick/releases`。

## 开源协议

MIT License — 由 [@Gg22333](https://github.com/Gg22333) 维护。
