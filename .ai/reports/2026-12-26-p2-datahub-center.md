# P2 DataHub Management Center（R8 八模块统一管理中心）

本批在独立工作树 `codex/p2-datahub-center` 完成 R8 DataHub 统一管理中心前端交付：

1. **八大结构化模块（`app/research_web/ui_frontend/src/datahub-center/`）**：
   - **概览（`OverviewModule.tsx`）**：下游影响优先汇总、就绪 KPI、异常模块直达，并在依赖图不完整时显式标注 `unknown`。
   - **数据源连接（`SourcesModule.tsx`）**：无损承接既有 `DataSourcesSettingsTab` / `UnifiedBridgeDataSourcesView`，补充凭据就绪（零密钥明文泄露）、连接状态、配额计费披露与支持研究域表。
   - **双视角数据目录（`CatalogModule.tsx`）** + **多源并排对比（`MultiSourceComparePanel.tsx`）**：默认「研究对象」视角（股票/基金/债券/宏观/公告/研报/资讯/另类与衍生品）展示四态可用性，一键切换「数据来源」视角与跨视角跳转，并支持 2+ 源字段/覆盖/延迟/存储许可/样本并排对照。
   - **本地仓库（`WarehouseModule.tsx`）**：对接 `/api/research/data/warehouse` 与 `/api/research/data/local-store/status`，展示已存数据集、快照 SHA-256、P1 `recorded_facts` 血缘元数据、存储占用与只读诊断。
   - **同步任务（`SyncJobsModule.tsx`）**：作业计划、最近状态、聚合重试统计、不中断在途运行的安全暂停披露与显式 `X-Research-User-Action: ?1` 预检触发。
   - **数据质量（`QualityModule.tsx`）**：区分真实错误与市场异动（停牌/非交易日）、新鲜度滞后与 `datahub/correction_registry` 更正登记事件（`unknown` 不视作排除）。
   - **选源与路由策略（`RoutingPolicyModule.tsx`）**：按研究域配置主备选源，保存共享变更前强制展示 Before/After 差异确认预览。
   - **审计日志（`AuditLogModule.tsx`）**：只读时间线展示来源变更、路由更新、访问拒绝与更正事件。
2. **权限边界与四级通知分诊（`DataHubTriageBanner.tsx`）**：明确披露 NL/FinGPT 与 UI 共用相同用户角色与审批门禁（无隐式提权），提供 `critical`/`actionable`/`informational`/`history` 四级筛选芯片。
3. **验证覆盖**：`tests/javascript/research_web_p2_datahub_center.test.mjs` 覆盖静态契约（零裸 `px > 3px`、零裸 `#hex`、零 `innerHTML`）与带 clean-checkout `shell-dist` 守卫的完整挂载交互验证。

<!-- architecture-review {"group": "ui", "structure": "unchanged", "reason": "DataHub 八模块统一管理中心完全构建在既有 React 壳层 ui_frontend/src/ 与 SettingsWorkbench 数据源视图内，仅消费现有 /api/research/data/* 与 /api/research/report-workflows 端点，不新增后端进程、数据库、路由或第三方依赖。", "diagrams": []} -->
