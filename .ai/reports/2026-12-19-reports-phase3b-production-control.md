# 报告模块第三阶段 3B：条件调度防重入、断点诊断恢复与费用/时间预算账本

2026-12-19，Mac mini，RWB Web 功能开发。依据《报告模块产品设计与改造方案》第 19–21、36 项，交付第三阶段第二批（3B）：组合条件触发与同周期幂等去重、自动诊断与备选执行者/模型接力续做（保留已完成步骤、人工改稿与累计消耗），以及区分实际/估算/未知口径的模型策略与费用/时间预算硬熔断账本。

## 变更范围

- **后端**（`app/research_web/report_workflows/production_control.py`、`external_harness.py`、`report_workflow_routes.py`）：
  - 新增 `GET/PUT /api/research/report-workflows/{workflow_id}/production-control`：持久化组合条件触发（定时/交易日历/数据就绪/文件到达/事件/上游完成）、中断恢复模式（默认 `auto_diagnose_switch`）与备选执行者队列、模型策略预设（质量/成本/速度/自定义）及报告与章节级费用/时间预算上限。
  - 新增 `POST /api/research/report-workflows/{workflow_id}/signals`：同一周期自动复用期次运行；底稿晚到先挂起依赖步骤并允许非底稿准备，重复就绪通知按幂等键/窗口去重只更新一次，底稿数据更正仅排队受影响目标做局部重算。
  - 新增 `POST /api/research/report-runs/{run_id}/recovery/diagnose`：自动诊断错误、保留人工已保存版本与累计费用、按序切换备选执行者从断点续做；涉及变更口径或替换必用工具时转交人工确认而不阻塞其他独立步骤。
  - 新增 `GET /api/research/report-runs/{run_id}/budget` 与 `POST /api/research/report-runs/{run_id}/usage`：记录每步与重试消耗（区分 `actual`/`estimated`/`unknown` 口径）；预算余量低于 15% 时优先暂停可选研究，触达费用或时间上限时硬停止新增付费调用并保留现有草稿与缺口清单。
  - `external_harness.py::build_brief` 自动将恢复策略、预算进度与最近接力交接上下文渲染进任务单。无新增第三方依赖。
- **前端**（`ReportProductionControlPanel.tsx`、`ReportsWorkspace.tsx`、`report-editor-api.ts`）：在固定报告配置页与生产页挂载条件触发/恢复/预算策略配置与实时账本面板，严格遵循 `UI_STANDARDS.md` 零新增裸值。

## 验证与未验证项

- 本机 macOS 验证：Python 3B 集成测试（完整模拟周五 17:00 底稿晚到、17:20 重复就绪只更新一次、17:35 策略分析中断切换备选接力并保留累计费用、17:45 更正局部重算与预算超限硬熔断）、API 参数文档与文档中心快照回归、Node 24.19 架构与 3B 契约测试、Design Token 零新增裸值审计、`dev_preview.py build-ui` 与 `18088` 实时挂载探测、Ruff/Black/isort/mypy 与仓库约束门禁。
- 未验证项：3C 八维自动质检、六项独立状态机与审阅三视图将在下一批交付；Windows / Linux 原生验收保持 `NOT_RUN`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在现有固定报告配置页与生产页挂载 ReportProductionControlPanel.tsx（条件触发、断点恢复与预算账本面板），完全沿用既有壳层组件与样式 Token。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"production_control.py 复用既有 ReportWorkflowCatalog 锁、runs 存储与 external_harness.py 派单与任务单链，仅在账号存储根下新增 report-production-control/policies.json，不引入外部服务或新依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 /api/research 前缀下新增 6 个生产控制策略、信号防重入、断点诊断与预算账本端点，沿用同一报告工作流账号权限、OpenAPI 参数文档与 CSRF 边界。","diagrams":[]} -->
