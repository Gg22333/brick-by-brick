# brick-by-brick（v2.4.0）

**面向长链路 LLM 任务与大输入输出管线的零依赖持久化执行内核 + 5 层调度器：Track A 是纯 Markdown 协议 `SKILL.md`，Track B 是 Python 3 标准库运行时，提供 DAG 调度、哈希链账本、TTL 租约、Fail-Closed 校验、Time-Travel、可恢复大 I/O 切片、Map-Reduce 与预算准入。**

[English](README.md) · [项目主页](https://gg22333.github.io/brick-by-brick/) · [架构路线图](ARCHITECTURE_ROADMAP.md) · [下载 v2.4.0](https://github.com/Gg22333/brick-by-brick/releases/download/v2.4.0/brick-by-brick-v2.4.0-runtime.zip) · [安全模型](SECURITY.md) · [贡献指南](CONTRIBUTING.md) · [更新日志](CHANGELOG.md)

[![CI](https://github.com/Gg22333/brick-by-brick/actions/workflows/ci.yml/badge.svg)](https://github.com/Gg22333/brick-by-brick/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](#环境要求)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-2E7D32)](#环境要求)
[![MCP Ready](https://img.shields.io/badge/MCP-15%20stdio%20tools-2155CD)](integrations/README.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Version v2.4.0](https://img.shields.io/badge/version-v2.4.0-D94F2B)](CHANGELOG.md)

> **定位**：它不替你运行模型，也不替代重型编排平台；它在模型旁边加一套确定、可恢复、可审计的 5 层调度与执行内核。

## 环境要求

- Track A：任何能加载 Markdown Skill 的聊天/Agent 环境即可，只需要 `SKILL.md`。
- Track B：Python **3.10+**，全部使用标准库；不需要 `pip install`、守护进程或数据库服务。
- 静态主页：`docs/` 使用原生 HTML/CSS/JS，支持浅色/深色主题，无 npm 构建链、无外部字体或运行时框架，可离线打开或直接部署到 GitHub Pages。
- 当前基线：**38 个严格单测**，**15 个 MCP stdio 工具**（Core 7、Scheduler 3、Large-I/O 5）。

## 1 秒案例：多轮改坏 vs. brick-by-brick

场景：AI 在第 4 轮忘记离线约束，写入违禁 CDN 脚本并截断 HTML。以下结果来自 [`examples/CASE_STUDY_DRIFT_RECOVERY.md`](examples/CASE_STUDY_DRIFT_RECOVERY.md) 与本地实测：

| 维度 | Without `brick-by-brick` | With `brick-by-brick` v2.4.0 |
| --- | --- | --- |
| 原始规则 | 只存在聊天历史里，压缩后遗忘 | 冻结在 `.b2b/B2B_ORIGIN.md`（`ORIGIN_SHA256=212801375df4`） |
| 违禁 CDN 注入（`T02`） | 静默落盘，无法发现 | `verify_gate.py` 拒绝：`REJECTED (forbid_regex matched)` |
| 脏写入恢复 | 没有快照，坏文件覆盖可用版本 | 原子 Time-Travel 回退，恢复 `ckpt_T01.zip` |
| 输入未变时重跑校验 | 每次完整重跑 | `input_hash` 缓存命中：`cache_hit=True` |
| 下游上下文（`T03`） | 把整段聊天和仓库塞进提示词 | 预算受限的 `handoff_T03.json` |
| 高风险下一步（`T03`） | 直接执行 | `GATE_POLICY` 自动暂停：`paused=True` |
| 可审计性 | 无 | 哈希链校验通过：`chain_ok=True`（9 个事件） |

本地复现：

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

## 三种接入方式

### A. Track A：网页端纯 `SKILL.md`

适用于不能上传或执行 `.py` 的托管聊天环境：

1. 只导入或附加 [`SKILL.md`](SKILL.md)。
2. 在 Phase 0 声明 `mode=B`、`guard_tier=light`。
3. 按 `MANDATORY VISIBLE OUTPUTS` 产出 `B2B_ORIGIN.md`、`ORIGIN_SHA256`、Brick `END` Evidence Triple 与 `[B2B:RECALL:AUDIT]`。

本地需要执行脚本时，再使用完整发行包运行 Track B（`runtime/` + `scripts/`）。

### B. Track B：本地 CLI

`runtime/b2b_runtime.py` 提供 **15 个真实子命令**，与 MCP 工具面一致：

| 分组 | 子命令 |
| --- | --- |
| Core（7） | `event`、`transition`、`rebuild`、`verify`、`checkpoint`、`recover`、`handoff` |
| Scheduler（3） | `plan-next`、`claim`、`project-state` |
| Large-I/O（5） | `io-slice`、`io-next`、`io-commit`、`io-reduce`、`budget-check` |

调度命令读取 `.b2b/plan.json`（详见 [`ARCHITECTURE_ROADMAP.md`](ARCHITECTURE_ROADMAP.md)）。在带 `release/` 产物的项目根目录运行：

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

`verify` 可加 `--protected-hashes-json '<json>'` 锁定测试/校验器哈希，加 `--owned-paths src/auth/**` 限制路径所有权。

### C. Zero-Dep Integrations：MCP + Hook

- **MCP stdio Server**：[`integrations/mcp_server.py`](integrations/mcp_server.py) 以 JSON-RPC 2.0 over stdio 暴露 **15 个工具**：
  - **Core（7）**：`b2b_status`、`b2b_event`、`b2b_transition`、`b2b_verify`、`b2b_checkpoint`、`b2b_recover`、`b2b_handoff`
  - **Scheduler（3）**：`b2b_plan_next`、`b2b_claim`、`b2b_project_state`
  - **Large-I/O（5）**：`b2b_io_slice`、`b2b_io_next`、`b2b_io_commit`、`b2b_io_reduce`、`b2b_budget_check`
- **Fail-Closed Hook 守卫**：[`integrations/hooks/b2b_hook_guard.py`](integrations/hooks/b2b_hook_guard.py)。
  - 退出码 `0`：放行；没有 `.b2b/` 时零开销直接放行。
  - 退出码 `2`：拦截。`pre-tool` 检查坏哈希链、不可读锁、活的外部锁；`stop` 检查坏哈希链。
- 完整客户端配置与模板见 [`integrations/README.md`](integrations/README.md)。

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

## 5 层架构（v2.3.0 + v2.4.0）

完整蓝图见 [`ARCHITECTURE_ROADMAP.md`](ARCHITECTURE_ROADMAP.md)：

1. **L1 · 契约与资产清单**：`B2B_ORIGIN.md`、`ORIGIN_SHA256`、`protected_hashes`、`io_manifest.json` 指针层与可恢复游标，避免把原始大输入直接灌进上下文。
2. **L2 · DAG 调度与准入**：`runtime/scheduler.py` 的 Critical Path + Unblock 评分（`plan-next`）、非阻塞 `CASCADE_BLOCKED`、`fallback_of` 失败改道、可选 `mode=wave` 无冲突子智能体蜂群，以及 `budget-check` 预算准入。
3. **L3 · 确定性账本与租约**：哈希链 `events.jsonl`、SQLite WAL 投影、`idempotency_key`、TTL 文件租约（`claim` / `BRICK_CLAIMED`）与机械式 `project-state`（`B2B_STATE.projected.md`）。
4. **L4 · 独立校验与恢复**：`runtime/verify_gate.py` 的 `protected_hashes`（防测试篡改锁）、`owned_paths`（路径所有权边界）、`input_hash` 缓存，Fail-Closed `recovery_engine.py` Time-Travel 与 Heavy Armor 门禁脚本。
5. **L5 · 宿主与协议适配层**：纯 Markdown `SKILL.md`、`runtime/b2b_runtime.py` CLI、`integrations/mcp_server.py`（15 工具）与 `integrations/hooks/b2b_hook_guard.py`。

### v2.3.0 + v2.4.0 核心能力

- **DAG 调度器（`runtime/scheduler.py`）**：确定性环检测、Critical Path + Unblock Fan-Out + Priority 评分、`single` / 可选 `wave` 模式 `plan-next`、`CASCADE_BLOCKED` 不卡全盘、`fallback_of` 失败改道、TTL `claim` 租约与机械式 `project-state` 投影。
- **防篡改校验（`runtime/verify_gate.py`）**：`protected_hashes` 防止测试/校验器被削弱，`owned_paths` 拒绝越界修改，两者都进入 `input_hash` 缓存键。
- **大 I/O 引擎（`runtime/io_chunker.py`）**：按逻辑段落/行 `io-slice`、`io_manifest.json` 指针层、可恢复 `io-next`、幂等 `io-commit`、带 SHA-256 完整性校验的 Fail-Closed `io-reduce`，以及 `budget-check` 预算准入（`ADMIT` / 80% `BACKPRESSURE_WARN` / 100% `REJECT_OVER_BUDGET`）。
- **保留 v2.1/v2.2 原语**：幂等哈希链账本、`GATE_POLICY`、Brick 级 Time-Travel、`input_hash` 缓存与精简 Handoff。

## 与重型编排框架的定位差异

| 维度 | brick-by-brick v2.4.0 | 典型重型编排框架 |
| --- | --- | --- |
| 安装形态 | 单仓库、Python 标准库，无 `pip` 依赖 | 通常需要 SDK、运行时或服务依赖 |
| 协议层 | 纯 Markdown `SKILL.md` 可独立用于网页端 | 一般绑定代码 SDK 或平台 API |
| 调度 | 本地 DAG 关键路径调度；可选无冲突 wave；默认单 Agent | 分布式图运行时或托管服务 |
| 本地持久化 | JSONL 哈希链 + SQLite WAL 投影，文件可审计 | 常依赖数据库、队列或外部服务 |
| 人工门禁 | 声明式 `GATE_POLICY` 与持久化暂停事件 | 支持但通常绑定图/节点模型 |
| 恢复 | Brick 级快照 + 原子回退 + Fail-Closed | 依赖检查点适配器与运行环境 |
| 大 I/O 控制 | 可恢复切片清单、Map-Reduce、字节/重试准入 | 往往交给外部队列或存储 |

两者可以组合：用重型框架调度，用 `brick-by-brick` 约束单个长任务的状态、校验和可恢复性。

## 仓库结构

```text
brick-by-brick/
├── ARCHITECTURE_ROADMAP.md   # 5 层 Long-Horizon & Large-I/O Scheduler 蓝图
├── SKILL.md                  # Track A 纯 Markdown 协议
├── runtime/                  # Track B 运行时（CLI、scheduler、io_chunker、账本/校验/恢复）
├── scripts/                  # Heavy Armor 门禁、锁、指纹、快照与打包脚本
├── integrations/             # MCP stdio Server（15 工具）+ PreToolUse/Stop Hook
├── tests/                    # 38 个单测
├── examples/                 # 案例脚本与示例状态文件
├── docs/                     # GitHub Pages 纯静态主页（浅色/深色主题）
└── .github/workflows/        # CI、Pages、Release 流水线
```

## 本地验收

三道硬门禁加案例演示（Windows 下将 `python3` 换成 `python`，并设置 `PYTHONDONTWRITEBYTECODE=1`）：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning -m unittest discover -s tests -v
PYTHONDONTWRITEBYTECODE=1 python3 scripts/self_test.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/pre_end_check.py .
PYTHONDONTWRITEBYTECODE=1 python3 examples/demo_crash_vs_b2b.py
```

## 贡献、安全与许可

- 贡献入口：[`CONTRIBUTING.md`](CONTRIBUTING.md) · Issue：[GitHub Issues](https://github.com/Gg22333/brick-by-brick/issues)
- 漏洞报告：[`SECURITY.md`](SECURITY.md)（使用 GitHub 私密漏洞报告，不要公开提交利用细节）
- 行为准则：[`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)
- 版本记录：[`CHANGELOG.md`](CHANGELOG.md)
- 许可证：[MIT License](LICENSE) © 2026 Gg22333 and brick-by-brick contributors

