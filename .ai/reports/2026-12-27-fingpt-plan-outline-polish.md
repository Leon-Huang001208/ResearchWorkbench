# FinGPT Plan 提纲重构、多子 Agent 并行引擎、DataHub 声明式契约真相源与 RSI 自进化闭环

macOS 功能开发与全栈验收（分支 `codex/fingpt-plan-outline-polish`，基线同步最新 `origin/master` `b0de7f084`）。详情见 [前端文档](../../docs/research-web-ui.md)、[AI 问答与 Harness 文档](../../docs/research-web-ai-qa.md)、[DataHub 文档](../../docs/research-web-datahub.md) 与 [API 架构说明](../../docs/architecture/research-web/04-api.md)。

## 改动要点

- **FinGPT Plan 提纲确认卡与界面打磨（`FinGPTPlanOutlineCard.tsx`、`FinGPTTerminal.tsx`、`FinGPTResearchPanel.tsx`、`FinGPTInteractiveChart.tsx`、`workspace-utils.tsx`、`fingpt-terminal.css`）**：
  - 完整移除旧版冗余报告头（`<section className="fg-report"><header>`），全屏阅读归入底栏 `···` 菜单；修复 `SafeMarkdown` 有序列表 `start` 透传；
  - 重构 `parsePlanOutline` 与确认卡视觉（对齐 `UI_STANDARDS.md`，支持 `主专题|二级小问|拟拆解|研究专题`，过滤只读预检与数据源段落）；
  - 接通子 Agent 进度轨自动折叠、实时中文动作摘要、T3 风格右侧钻取与 `summary.md` 完整查看，修复图表参考线标注与高柱遮挡、会话直链守卫（`fingpt-terminal.mjs`）及 8 项中文工具名称映射。
- **统一单层多子 Agent 并行引擎（`app/research_web/fingpt_harness/{subagents,orchestrator,routes,events}.py`）**：
  - 支持开启「深度研究」后确认提纲默认走确定性分章并行 + 总 Agent 汇总（并发上限 5、单层 `depth=1`），并在普通提问与 `/plan` 阶段开放 `spawn_research_subagent` / `wait_research_subagents`；
  - 解决多进程 Codex `item_0`/`item_1` 步骤 ID 冲突、动态子 Agent 账本竞态覆盖、空输出误标完成与 `.chart.json` v2 契约对齐。
- **DataHub 声明式工具契约真相源（`app/research_web/datahub/contract_policy.py`、`fingpt_harness/mcp_bridge.py`、`mcp_facade/harness.py`）**：
  - 建立 DataHub 内部唯一声明式契约层（`DeclarativeToolPolicy`、`ViewPolicy`、`SourceSwitchRule`、`ContractViolationError`、`prepare_business_tool_arguments`、`validate_business_tool_arguments`、`build_compact_catalog`、`build_mcp_instructions`），将 `mcp_bridge.py` 净删 616 行收口为薄转发层，消除跨市场参数摩擦与 `rwb_datahub_catalog` 413 风险。
- **DataHub 工具契约 RSI 自进化闭环（`app/research_web/datahub/rsi/*`、`rsi_routes.py`、`main.py`、`RsiEvolutionPanel.tsx`、`DataHubCenterWorkspace.tsx`、`datahub-center.css`）**：
  - 新增严格惰性 SQLite 自进化引擎（遥测脱敏留存、5 类摩擦聚类提案、沙箱回放验证门禁、低风险可自动生效 + 中/高风险强制人工审批 + 一键回滚），挂载 `/api/research/datahub/rsi/*`（7 个端点，纳入 `X-Research-User-Action: ?1` + 64 KiB + `local_boundary`），接通双通道 MCP 遥测并在 DataHub Center 增设极简「契约自进化（RSI）」面板。
- **配套契约、CI 分片与文档中心同步**：
  - 新增 `test_datahub_contract_policy_matrix.py`、`test_datahub_rsi.py`、`test_datahub_rsi_routes.py`、`research_web_datahub_rsi.test.mjs`，同步 `select_ci_pytest_shard.py`（364→367）、`ci_pytest_weights.json`、`ci_scope.py`、`api_parameter_docs.py`、`architecture-map.json`、`docs/manual/*` 与 `py_file_index.md`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 FinGPT React 终端、研究空间组件与 DataHub Center 页面内增补提纲确认卡、子 Agent 进度轨与契约自进化（RSI）面板，复用既有组件库与 CSS token，不改变前端壳层拓扑或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"在既有 fingpt_harness 包内新增单层子 Agent 编排引擎并将 mcp_bridge 收口为调用 DataHub contract_policy 的薄转发层，保持既有外置 Harness 边界与会话存储结构不变。","diagrams":[]} -->
<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"mcp_facade/harness.py 复用 DataHub contract_policy 的目录压缩与参数归一化，并增加最佳努力只读遥测回报，不改变既有 PAT/OAuth scope、只读权限边界或协议端点。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 main.py 单进程应用内按 onboarding_routes 相同契约挂载 /api/research/datahub/rsi/*（7 个端点，全部写操作纳入 X-Research-User-Action 与 local_boundary 守卫），同步登记 api_parameter_docs、architecture-map 与文档中心，不改变单进程运行时边界或持久化架构。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在既有 app/research_web/datahub/ 包内新增声明式 contract_policy.py 与严格惰性 SQLite 的 rsi/ 子包（与 execution/、governance/、onboarding/ 同级），保持 task_contracts.py 内部严格契约与 L1 分层边界零违约。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"仅向既有 CI 分片清单、权重表与精确范围登记 3 个新增离线 DataHub/RSI 测试模块（364→367）并补齐 mcp_facade 直接导入覆盖，不改动工作流拓扑、runner、依赖或作业时限。","diagrams":[]} -->
