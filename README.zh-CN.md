# brick-by-brick（v2.2.0）

**面向长链路 LLM 任务与大输入输出工作流的零依赖持久化执行内核：Track A 是纯 Markdown 协议 `SKILL.md`，Track B 是纯 Python 3 标准库运行时，提供哈希链账本、幂等键、`GATE_POLICY` 人工门禁、Brick 级 Time-Travel、`input_hash` 校验缓存与精简 Handoff。**

[English](README.md) · [项目主页](https://gg22333.github.io/brick-by-brick/) · [安全模型](SECURITY.md) · [贡献指南](CONTRIBUTING.md) · [更新日志](CHANGELOG.md)

[![CI](https://github.com/Gg22333/brick-by-brick/actions/workflows/ci.yml/badge.svg)](https://github.com/Gg22333/brick-by-brick/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](#环境要求)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-2E7D32)](#环境要求)
[![MCP Ready](https://img.shields.io/badge/MCP-7%20stdio%20tools-2155CD)](integrations/README.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Version v2.2.0](https://img.shields.io/badge/version-v2.2.0-D94F2B)](CHANGELOG.md)

> **定位**：它不替你运行模型，也不替代重型编排平台；它在模型旁边加一套可验证、可恢复、可审计的“刹车、罗盘与限位开关”。

## 环境要求

- Track A：任何能加载 Markdown Skill 的聊天/Agent 环境即可，只需要 `SKILL.md`。
- Track B：Python **3.10+**，全部使用标准库；不需要 `pip install`、守护进程或数据库服务。
- 静态主页：`docs/` 使用原生 HTML/CSS/JS，无 npm 构建链、无外部字体或运行时框架，可离线打开或直接部署到 GitHub Pages。
- 当前测试基线：**25 个单元测试**，覆盖并发、恢复、缓存、MCP 与 Hook。

## 1 秒案例：多轮改坏 vs. brick-by-brick

场景：AI 在第 4 轮忘记离线约束，写入违禁 CDN 脚本并截断 HTML。以下结果来自 [`examples/CASE_STUDY_DRIFT_RECOVERY.md`](examples/CASE_STUDY_DRIFT_RECOVERY.md) 与本地实测：

| 维度 | Without `brick-by-brick` | With `brick-by-brick` v2.2.0 |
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

## 三种接入方式

### A. Track A：网页端纯 `SKILL.md`

适用于不能上传或执行 `.py` 的托管聊天环境：

1. 只导入或附加 [`SKILL.md`](SKILL.md)。
2. 在 Phase 0 声明 `mode=B`、`guard_tier=light`。
3. 按 `MANDATORY VISIBLE OUTPUTS` 输出 `B2B_ORIGIN.md`、`ORIGIN_SHA256`、Evidence Triple 与 `[B2B:RECALL:AUDIT]`。

本地需要执行脚本时，再使用完整发行包运行 Track B（`runtime/` + `scripts/`）。

### B. Track B：本地 CLI

`runtime/b2b_runtime.py` 提供 7 个真实子命令：

| 子命令 | 作用 |
| --- | --- |
| `event` | 向哈希链账本追加事件，可带 `--idempotency-key` |
| `transition` | 校验状态机并执行转换，支持 `--interrupt-before` 与 `--approved` |
| `rebuild` | 从 `events.jsonl` 重建 SQLite 投影 |
| `verify` | 执行路径边界、`forbid-regex`、命令校验与 `input_hash` 缓存 |
| `checkpoint` | 保存 `release/` 的 Brick 级快照 |
| `recover` | Fail-Closed 审计，支持 `--target-brick` 定点回退 |
| `handoff` | 生成预算受限的下游上下文包 |

在一个已有 `release/` 产物的项目根目录中：

```bash
python3 runtime/b2b_runtime.py event . --type LEDGER_NOTE --brick GLOBAL --idempotency-key GLOBAL:note
python3 runtime/b2b_runtime.py transition . --brick T01 --from-state READY --to-state RUNNING --idempotency-key T01:start
python3 runtime/b2b_runtime.py verify . --brick T01 --files release/index.html --forbid-regex 'fetch\(|https://cdn\.'
python3 runtime/b2b_runtime.py checkpoint . --brick T01
python3 runtime/b2b_runtime.py handoff . --next-brick T02 --deps T01 --max-chars 2000
python3 runtime/b2b_runtime.py recover . --target-brick T01 --apply-rollback
python3 runtime/b2b_runtime.py rebuild .
```

### C. Zero-Dep Integrations：MCP + Hook

- **MCP stdio Server**：[`integrations/mcp_server.py`](integrations/mcp_server.py) 以 JSON-RPC 2.0 over stdio 暴露 7 个工具：`b2b_status`、`b2b_event`、`b2b_transition`、`b2b_verify`、`b2b_checkpoint`、`b2b_recover`、`b2b_handoff`。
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

## 核心原语

1. **哈希链账本**：`.b2b/events.jsonl` 追加写，每个事件含 `seq`、`prev_hash`、`event_hash`；写入执行 `flush()` + `os.fsync()`，SQLite 投影使用 WAL；链损坏时 Fail-Closed。
2. **幂等键**：`idempotency_key` 相同且载荷完全相同时，直接返回已记录事件（`deduplicated=True`）；同键不同载荷报冲突。
3. **`GATE_POLICY`**：`interrupt_before` 命中目标状态或 Brick ID 时写入 `HUMAN_GATE_PAUSED` 并返回 `gate_paused=True`（CLI 退出码 `3`），显式 `--approved` 后才继续。
4. **Brick 级 Time-Travel**：`checkpoint` 保存 `.b2b/checkpoints/ckpt_<ID>.zip`；`recover --target-brick <ID> --apply-rollback` 经 CRC 与 Zip-Slip 校验后暂存式原子回退。
5. **`input_hash` 缓存**：`verify_gate.py` 对输入文件哈希、规则与选项计算内容寻址键；输入未变且上次为 `VERIFIED` 时命中缓存，`--no-cache` 可强制重跑。
6. **精简 Handoff**：`handoff` 只带 `ORIGIN_ANCHORS`、声明的 `DEP_FACTS` 与 `DEAD_ENDS`，按 `max_chars` 预算裁剪。

## 与重型编排框架的定位差异

| 维度 | brick-by-brick v2.2.0 | 典型重型编排框架 |
| --- | --- | --- |
| 安装形态 | 单仓库、Python 标准库，无 `pip` 依赖 | 通常需要 SDK、运行时或服务依赖 |
| 协议层 | 纯 Markdown `SKILL.md` 可独立用于网页端 | 一般绑定代码 SDK 或平台 API |
| 本地持久化 | JSONL 哈希链 + SQLite WAL 投影，文件可审计 | 常依赖数据库、队列或外部服务 |
| 人工门禁 | 声明式 `GATE_POLICY` 与持久化暂停事件 | 支持但通常绑定图/节点模型 |
| 恢复 | Brick 级快照 + 原子回退 + Fail-Closed | 依赖检查点适配器与运行环境 |
| 适用场景 | 长 LLM 编码/写作任务、大 I/O 工作流、需要零依赖的本地可携带场景 | 大型分布式服务、复杂调度与多租户平台 |

两者可以组合：用重型框架调度，用 `brick-by-brick` 约束单个长任务的状态、校验和可恢复性。

## 仓库结构

```text
brick-by-brick/
├── SKILL.md                  # Track A 纯 Markdown 协议
├── runtime/                  # Track B 零依赖运行时（CLI + 账本/校验/恢复/交接）
├── scripts/                  # Heavy Armor 门禁、锁、指纹、快照与打包脚本
├── integrations/             # MCP stdio Server + PreToolUse/Stop Hook
├── tests/                    # 25 个单测
├── examples/                 # 案例脚本与示例状态文件
├── docs/                     # GitHub Pages 纯静态主页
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

