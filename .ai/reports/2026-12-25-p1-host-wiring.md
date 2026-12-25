# P1 宿主生产装配（R27 / R28 / R28.5 / R31 / R33 / R34）

macOS 功能集成（分支 `codex/p1-host-wiring`），将既有已验证但默认空置的生产宿主装配点在 `ResearchService`、`delivery_plans`、`system_observation` 与多用户网关 `system_routes` / `gateway` 默认启动链中真实接通，不新增外部进程、数据库或第三方依赖。

## 改动要点

- **生产宿主装配模块（`app/research_web/host_wiring.py`）与 `ResearchService` 默认接线**：
  - `ProductionDailyReadinessHost`：以账户仓库身份世代（`warehouse.capture_identity()`）与 `DailyHost` 驱动默认 `daily_provider(...)` 并注入 `AutomationService`，未登记计划保持 fail-closed。
  - `ProductionHandoffAuthority`：基于 `multiuser/team_handoff.py` SQLite 日志（`<store>/team-handoff/handoff.sqlite3`）装配实时 `handoff_authority` 到 `AutomationService` 与 `ReportWorkflowManager`，并在 `report_workflows/delivery_plans.py` 落地 R33.3 团队审批延续校验（`verify_team_approval_continuity`：校验执行范围 `team` vs `personal`/旧缺字段、收件人/内容/许可/渠道/版本/有效期不变、新执行人获权与审批人撤权复核，跨人续跑保留原批准清单主体与已送达只读事实）。
  - `ProductionCorrectionHost`：串联 `datahub/correction_registry.py`、`correction_evidence.py`、`analytics_impact.py::citation_lineage`（及只读 `analytics_lineage.py`）、`knowledge_backend/report_citations.py`、`report_workflows/correction_impact.py`、`delivery_window.py`（`CorrectionWindows` 链接封存）与 `automation/correction_window.py`（`ReportAuthority` / `production_window`），在启动时默认挂载真实 R34 更正解析与宽限期控制链。
- **实时 `ServiceProbe` 与网关系统业务/清单挂载**：
  - `system_observation.py` 新增 `collect_service_probes`，在 `gateway_snapshot_reader` 默认输出 `web`/`runtime`/`connector`/`warehouse`/`scheduler`/`knowledge` 只读探针（不打开租户私有文件或拉起空闲后端）。
  - `multiuser/system_routes.py` 与 `gateway.py` 默认通过 `configure(...)` 挂载 `business_snapshot_reader` 与 `inventory_reader`（`ProductionInventoryStore`），开放受管理员会话前后双检保护的只读 `GET /api/server/system/business` 与 `GET /api/server/system/inventory`，并兼容既有 `/api/server/system/retention` 缓存估计回退。
- **测试覆盖**：全部新增生产默认装配集成测试均追加至既有测试文件（`test_datahub_daily_host.py`、`test_automation_handoff.py`、`test_report_phase3_automation_delivery.py`、`test_automation_service.py`、`test_multiuser_gateway.py`），保持 CI 分片总数 `359` 不变。

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"新增 app/research_web/host_wiring.py 并在 ResearchService.__init__ 默认装配既有 DailyHost、TeamHandoff 与 CorrectionResolver/ReportAuthority，未新增研究服务公共路由、进程或研究引擎。","diagrams":[]} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"通过既有 AutomationService 构造参数默认注入真实 readiness_provider、handoff_authority 与 production_window，未改动调度器架构或新增发送渠道。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"在既有 report_workflows/delivery_plans.py 中扩展 R33.3 团队审批延续核验并与 ResearchService 注入的 handoff_authority 协作，复用原目录锁与持久化存储，拓扑不变。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"在既有 multiuser/system_routes.py、system_retention_routes.py、system_impact_routes.py 与 gateway.py 中挂载已有的 business_snapshot_reader、inventory_reader 与默认只读 ServiceProbe，新增两条受原管理员会话前后双检保护的只读端点 /api/server/system/business 与 /api/server/system/inventory，部署拓扑与隔离边界不变。","diagrams":[]} -->
