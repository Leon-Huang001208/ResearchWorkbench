# DSH 实际职责、保留价值与退出成本评估（Phase 7 · 4D）

本评估基于当前仓库实测代码统计（`app/research_web/`、`runtimes/research_web.json`、`scripts/setup_web.py`），支撑原始第 9 问决策，并配套落地 `ResearchRuntimeClient` 协议边界（`app/research_web/runtime_protocol.py`）。

## 1. DSH 耦合面实测数据

- **Python → DSH 客户端调用面**：7 个活跃文件共 68 处 `client.*` 调用（`service.py` 50、`model_profiles.py` 5、`tabbit.py` 5、`specialists/service.py` 5、`hot_handoff.py` 1、`hot_results.py` 1、`main.py` 1），覆盖 17 个 RPC 方法（`client.py::METHODS` 白名单 21 个）与 4 条 Tabbit 插件路由。
- **DSH 侧 Cordis 插件层（`app/research_web/runtime/`）**：13 个 `.mjs` 插件（约 2,700 行）+ 5 份 `.cordis.yml` 编排清单（199 行）+ 2 份生成的 DataHub schema/docs JSON（12,155 行）。
- **构建与运维闭包**：`runtimes/research_web.json` 固定外部 `deepseek-harness.git@7ecf564f` + `pnpm 11.7.0`，构建闭包 **`16,098` 个文件**；涉及 `launch_runtime.py`（1,189 行）、`service_manager.py`（3,818 行）双进程生命周期、`scripts/setup_web.py`（161 处引用）与 `research-web-bootstrap.yml`（`macos-15` 干净安装约 15–18 分钟）。
- **遗留隔离**：顶层 `runtimes/dsh/`（AlphaFoundry 旧桥）与 `app/research_web/` **零导入耦合**。

## 2. 实际职责矩阵（DSH 独有 vs RWB Host 已拥有）

| 能力 | 当前实际归属 | 备注 |
| --- | --- | --- |
| Agent 回合循环与工具调用流式编排 | **DSH**（研究/协作/报告/Bot） / **RWB `qa_worker/`**（AlphaDesk QA） | `qa_execution.py` + `qa_model.py` + `qa_worker/agent.mjs`（331 行）已证明 RWB 具备自研回合循环能力 |
| 可继续子会话（Continuable Subagent）与父节点结算 | **DSH 独有**（`ctx.subagents.startContinuable`） | 供 `specialists/` 与多 Agent 协作使用；DAG 账本与预算仍由 Host `specialists/ledger.py` 掌控 |
| 上下文压缩与工具输出裁剪 | **DSH 独有**（`dsh-compaction-basic`、`tool-result-pruner`） | 配置于 `research.cordis.yml` |
| 审批与追问瀑布流（`$events` / `ask-user`） | **DSH** 传输 + **Host** 投影与授权校验 | 由 `service.py` 路由 |
| 浏览器自动化插件（Tabbit） | **DSH**（`vendor/dsh-tabbit/0.3.4`） | Host 仅提供配置与 HTTP 门面 |
| DataHub 取数、PIT/DQ、凭据、质量门、沙箱、多租户隔离 | **RWB Host 100%** | `public-data.mjs`/`guard.mjs`/`specialists.mjs` 仅回调 Host HTTP `/api/research/internal/data/*` |

## 3. 保留价值 vs 退出成本与分阶段结论

- **保留价值（中等且持续收窄）**：DSH 当前真正不可替代的价值集中在 4 项运行时原语——可继续子 Agent 结算、上下文压缩、审批/追问瀑布流与 Tabbit 插件宿主；而所有金融业务治理、数据安全、质量校验与多用户隔离已完全归属 RWB Host。
- **退出成本（一次性替换高，分阶段替换可控）**：一次性剥离需重写约 2,700 行 Cordis `.mjs` 插件、子 Agent 结算、压缩器、Tabbit 宿主及 60+ 份绑定测试；但**持续保留的工程税同样显著**（Python + Node 24 + pnpm 双语言栈、16,098 文件外部闭包、`macos-15` 15–18 分钟安装成本）。
- **结论与行动路线**：
  1. **当前阶段（4D 已落地）**：**短期保留 DSH**，但通过 `app/research_web/runtime_protocol.py::ResearchRuntimeClient` 将 `ResearchService` 与 `DSHClient` 具体类型和协议细节解耦，禁止继续向业务域扩散 DSH 强耦合。
  2. **中期可选渐进退出（Phase 8+）**：沿 `qa_execution.py` + `qa_model.py` 的 Host 原生执行链，先迁移单轮/Bot/Discovery/Report 执行；仅当需要彻底消除 Node/pnpm 16,098 文件闭包时，再按需补齐子 Agent 结算与压缩器并替换 DSH。
