# Brick by Brick v5.1.6 源码审计与回归报告

日期：2026-12-31 · 发布级别：Beta（稳定化候选）

## 1. 结论与范围

基线为用户提供的 `brick-by-brick-v5.1.5-runtime.zip`，SHA-256：
`76c1622ef23f13b18f1e9f39a8c5d881ba2acbf16cab886ae29cf431f639cb6c`。
独立解压并修改，不覆盖基线，不接触远端仓库，不发布 GitHub。
本版本不引入新架构、新依赖、新 MCP 工具或新业务能力；仅修复缺陷、补齐原有文档承诺及加强交付验证。

范围包括全包 Python 语法检查、历史回归测试，以及对账本、锁、恢复、上下文、验证器、记忆网关、CLI/MCP、发布配置的重点人工源码复核。历史证据依可得 CHANGELOG、基线代码和现有测试核对；历史版本并未逐个重新运行，不应等同于对每行源码、每个输入、每一个外部插件的形式化证明。

判定口径：
- **已修复并验证**：本版改动具有实际回归或安装测试证据。
- **回归通过**：保留既有实现并运行历史测试；仅覆盖其断言范围。
- **部分验证**：有源码证据或模拟测试，但真实运行环境、硬件、部署条件未验证。
- **开放风险**：已识别但没有足够证据将其关闭。

## 2. 本版确认的问题与修复

| 编号 / 优先级 | 原问题 | 修复与证据 |
|---|---|---|
| R01 / P1 | JSONL 与 SQLite 对账未检查完整投影；事件及任务状态可能已有偏差，首尾仍一致 | ledger_runtime：对比全部投影事件字段、brick 状态、证据及时间字段；同一锁保护初始化与对账；用原库事务重建，避免切换 DB/WAL 文件。test_projection_checks_every_event_and_brick |
| R02 / P1 | JSONL 已落地、投影写入失败时，同一幂等重试未补齐投影 | 幂等命中时先校验链并修复投影；新写入也拒绝无效链。test_idempotent_retry_repairs_projection_after_write_failure |
| R03 / P1 | 长运行进程锁与短命令签发的逻辑租约混用 TTL/PID 语义 | lock_guard：运行进程拥有的锁不因 TTL 单独失效，CLI/brick lease 明确采用逻辑 TTL；保留 owner/token 校验。test_runtime_lock_does_not_expire_for_live_owner、test_cli_lease_survives_issuing_process_exit |
| R04 / P1 | Track A 提交目录切换及回滚复制失败可能丢失原可用目录 | snapshot_ckpt：恢复中断提交保留的旧目录；先复制、后切换；失败保留现有 release，发现异常备份时不覆盖。test_snapshot_failed_copy_keeps_current_release、test_snapshot_recovers_interrupted_commit |
| R05 / P2 | 文本截断标识及共享记忆最低预算不计入小预算 | context_gateway：截断标识计入长度，删除强制最低分配。test_context_clipping_includes_marker。不是严格全局 token 限制 |
| R06 / P1 | 验证命令无法启动或超时可能抛出异常而不是明确拒绝 | verify_gate：转换为 REJECTED receipt，包括外部 verifier。test_verifier_timeout_is_rejected_even_without_process_output；启动失败路径经源码复核 |
| R07 / P1 | 文档/CI 已引用 replay --compare-live，CLI 未实现 | b2b_runtime：实现完整 replay 的只检查模式，偏差退出码 2，不自动修复。test_replay_ci_option_checks_without_repair |
| R08 / P1 | Wheel 没有打包被 runtime 动态加载的 scripts | pyproject：加入 scripts 包发现；独立安装后检查 CLI、MCP 版本、账本写入读取及投影一致。无需新增运行依赖 |

附带修复：SKILL 中锁释放/END 顺序改为验证、快照、状态更新完成后再释放；CI 增加安装入口检查与最小权限，避免工作流输入直接拼接到 shell；版本与计数同步；新增 SECURITY.md 和 PR 模板。未变更产品许可。

## 3. 架构与历史问题复核矩阵

| 范围 | 结果 | 证据与边界 |
|---|---|---|
| Track A / Track B、调度/执行门控 | 部分验证 | 既有各层接口保留；运行时、调度、上下文、集成用例通过。不重写独立状态存储。真实长周期 Agent 行为未测 |
| 原始目标、偏移检查、锚点 | 回归通过 | drift/Rollback 相关测试、脚本自测、示例通过。Origin hash 被提供时可检查；必须由可信外部保存，短摘要不是身份签名 |
| 历史并发、原子锁、owner/token | 部分验证 | O_EXCL 创建、owner/token/文件身份检查保留；现有多进程并发用例与新增两种锁生命周期测试通过。无跨主机 fencing 保证 |
| 账本链、原子投影、幂等 | 已修复并验证 | R01–R02；JSONL 为事实来源，SQLite 为可重建视图。采用事务重建。双存储不能声称一个跨文件原子事务；恢复依赖完整 ledger |
| 状态转移、并发调度 | 部分验证 | 原状态转换和 scheduler 测试通过；声明式 from/to 检查不等同于对所有持久状态执行 CAS。未验证多个不受协调写者的状态严格线性化 |
| 验证、外部 verifier、风险门、缓存 | 回归通过 / R06 修复 | 原测试和新超时测试；允许列表、shell 默认关闭、路径检查存在。验证器是受信任程序，不能代表沙箱或证据真实性认证 |
| 分块、大 I/O、上下文与恢复入口 | 回归通过 / R05 修复 | 历史 IO/context 测试通过；分配给文本片段的字符预算修复。DEP_FACTS、JSON 封装、附加记忆仍须消费方独立控制；不是模型 token 总上限 |
| Track A 快照、Track B ZIP 恢复 | 部分验证 / R04 修复 | ZIP CRC、恢复路径限制、staging、Origin/ledger 不一致拒绝的既有测试；新增复制失败及目录切换中断测试。不证明物理掉电持久性 |
| v2.8 Mode C 任务内记忆 | 回归通过 | 任务内记忆继续独立工作，不将任务中间状态直接当成全局事实 |
| v5.0–5.1.1 独立全局记忆、namespace/任务 ID 编码、默认 ACL、账本收据 | 回归通过 | test_v500_features、test_v510_features；默认拒绝、编码可逆、候选与任务账本绑定的既有断言。物理分目录不等于 OS 级别租户隔离 |
| v5.1.2 禁止自证、HMAC authority、服务端 ACL、两阶段 WAL、CLI/MCP 生命周期 | 回归通过 | 现有记忆测试覆盖候选、验证、提升和故障恢复；受信任 authority 和实际部署密钥是前置条件 |
| v5.1.3 读取篡改检测、候选证据关联、任务令牌、提交后恢复 | 回归通过 | 既有 HMAC、ACL、读取及审计测试；结构化证据检查不等同于外部事实核验 |
| v5.1.4 全字段记忆完整性、HMAC 审计、事件记录、MCP root/allowlist | 回归通过 | 历史测试与重点源码复核；严格根约束及密钥配置由部署者启用和保护。不能声称不可信多租户安全 |
| v5.1.5 跨任务修订、读取不改写共享事实、WAL 提交边界、归档独立性 | 回归通过 | test_v515_memory_lifecycle 的七项用例全部保留通过；包括 v5.1.4 格式兼容性测试，不代表生产旧库迁移已实际演练 |
| v2.7–4.0 其他功能（分阶段门控、因果定位、路由、推测执行、合并、归档、SFT、遥测） | 回归通过 | 保留历史功能测试；采样单调性仍不作全量证明；未测外部模型、浏览器或 Redis 真实服务 |
| v5.1.x CLI/MCP 工具及发布元数据 | 已验证 / 部分验证 | 44 工具接口保留，版本 5.1.6；已有 CLI/MCP 用例及安装 Wheel smoke；未实测所有 MCP 客户端 |
| Windows / macOS / Python 3.10–3.12 | 部分验证 | 保留 Windows 分支、路径及编码测试，Python 3.10 AST 兼容性检查，CI 配置矩阵；仅 Linux/Python 3.12 实际运行 |
| 发布规范 | 已验证 / 部分验证 | 保留 LICENSE、CHANGELOG、CONTRIBUTING，补 SECURITY、PR 模板，版本/README 对齐；ZIP CRC 与清洁检查；GitHub Actions 未在线执行 |

## 4. 记忆与任务隔离专项结论

设计没有被改成“一个任务文件夹等于所有记忆”。
全局记忆存在独立根和命名空间；任务目录承载本任务的执行状态、候选和任务内记忆。MemoryGateway 按任务授权过滤访问；候选事实必须走验证 authority/收据及显式 promotion，才进入全局事实库。任务结束、归档及其他任务更新不应把独立记忆重置为当前任务内容。修订通过签名审计保留历史，而不是覆写旧任务账本。本版保留这些规则及历史生命周期测试。

已验证范围：已授权任务读取、未授权任务默认拒绝、候选证据及收据、签名/事实完整性、修订、只读共享检索、模拟提交窗口及任务归档。未验证范围：不可信任意本地进程的存储访问隔离、外部身份系统、多机并行权限撤销、真实长期模型记忆准确率、旧生产库全部版本升级。

## 5. 尚未关闭的风险与使用边界

1. **P1 并发/租约：** 文件锁的过期接管及释放采用检查与文件操作，存在竞争窗口；本地 TTL lease 不提供跨主机 fencing。保守限定单机可信文件系统、受协调写者；分布式使用前需独立验证后端与 fencing。
2. **P1 持久性：** JSONL 链与 SQLite 投影可重建，但不等同于跨文件原子提交。真实断电、磁盘满、文件系统故障和所有 checkpoint 恢复分支尚未验证。保持独立备份，恢复前停止其他写入；异常时保留现场，不强制清理。
3. **P1 信任边界：** 本地进程、存储根、authority key、服务端配置、验证器和项目输入必须受信任。完整性校验和 HMAC 不是 OS sandbox、外部身份系统、事实真实性或完整抗删除保证。
4. **P1 状态调度：** 尚无系统级全状态 CAS、跨任务调度线性化或压力测试保证。完整投影对账代价随事件总量增加；没有大规模吞吐/尾延迟基准。
5. **P2 资源限制：** 上下文字符预算不是 token 预算；完整依赖事实、封装/附加数据另计。验证子进程输出在截断前可能占用内存；隔离与配额需部署层负责。
6. **P2 跨平台/外部集成：** 未实机执行 Windows、macOS、Python 3.10/3.11、Redis、Playwright/CDP、远程多租户及外部 Agent/LLM 长周期压力。CI 矩阵只是待运行的配置。
7. **P2 迁移：** 没有新持久化架构，但没有真实用户工作区迁移样本；原始备份和独立 staging 验证后再升级。

建议处置优先级：先补足多写者锁/状态模型、恢复故障矩阵与部署信任边界，再考虑跨平台实机与压力测试。不要以增加新功能数量代替关闭上述问题。

## 6. 测试证据及复现

环境：Linux x86_64，Python 3.12.16，Node v24.24.0；无远端服务参与。历史基线 127 项，新增 9 项后共 136 项。旧 SFT fixture 原先直接造未签名账本行；改为通过账本生成合法未脱敏测试记录，保留原脱敏和去重断言。

| 命令或检查 | 结果 |
|---|---|
| python -B -W error::ResourceWarning -m unittest discover -s tests -q | 136/136 PASS |
| python -B scripts/self_test.py | 5/5 PASS |
| python -B scripts/pre_end_check.py . | PASS；无泄漏或语法问题 |
| python -B examples/demo_crash_vs_b2b.py | PASS |
| Python AST feature_version=(3,10) | 语法检查 PASS，不代表 3.10 运行验证 |
| pip wheel --no-deps --no-build-isolation + 全新 target 安装 | PASS |
| 安装后的 CLI help、MCP version、账本写入/读取/投影 | PASS |
| python -B benchmarks/run_suite.py | 离线合成对比：raw 0.205、lite 0.9663、pro 0.9788；一次观测 50.25 ms |
| ZIP CRC、解压目录布局 | PASS |

注意：基准结果不是实际模型能力、正确率、收益或跨平台性能证明；测试通过不等于没有缺陷。

## 7. 发布及升级决策

交付 ZIP 保留 brick-by-brick/ 根目录结构，内含报告、源码、测试、历史文档及发布配置。版本统一为 5.1.6，保留原有入口与 Beta 分类。建议用户保留 v5.1.5 包和实际工作区备份，在独立工作区解压运行上述测试再升级。没有直接发布 GitHub，没有生成版本标签或推送提交。

**审计结论：本轮已确认的 R01–R08 得到修复并有相应验证；适合作为 5.1.6 Beta 稳定化候选，不宣称生产级安全、所有历史风险已关闭或跨平台认证。**
