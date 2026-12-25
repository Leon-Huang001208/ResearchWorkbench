# P1 Public Routes：分析、交付生命周期、团队交接、策略权限与仓库血缘接线

本批完成 Phase P1 公开路由与服务端权限/血缘生产接线（基于最新 `origin/master` `f2d35cdc0`）：

1. **统一 Analytics HTTP 路由（R22 / R22.5）**：新增 `app/research_web/analytics_routes.py` 并挂载至 `main.py`，暴露 11 条 `/api/research/analytics/*` 端点（精确版本指标查询、样本切分、跨源对照、序列口径变化检测、截面因子检验、修订影响 DAG 规划、评分追踪与验签重放、历史净值回撤追踪、试验族审计、滚动归母 TTM ROE 追踪），全部写操作沿用 `main.py` 的 `X-Research-User-Action: ?1` 与 `<= 64 KiB` 边界。
2. **交付生命周期非外发接线（R27 / R34）**：将 `delivery_{presend,corrections,tracking,notifications}.py` 接至 `delivery_center.py` 与 `report_workflow_routes.py`，新增 6 条只读核验/追踪/更正计划/通知聚合接口，保持 `dispatched=false` 严守既有外发策略。
3. **团队项目交接 RBAC 路由（R33.1）**：新增 `app/research_web/multiuser/team_handoff_routes.py` 并挂载至 `multiuser/gateway.py`（`/api/server/team-handoff/*` 7 条端点），封装 `TeamHandoff` SQLite 决策账本、团队分组 RBAC、指定接收人逐项确认/拒接与私人笔记强制剔除隔离。
4. **策略实验与验证访问控制（R29 / R32）**：将 `strategy_experiment_access.py` 的 `resolve_trusted_tenant_principal` 与 `verify_project_experiment_reference` 接至 `strategy_experiments.py`、`strategy_validation/routes.py` 与 `project_plans.py`，统一强制租户密钥/主体绑定与撤权复核。
5. **DataHub 权威修订血缘接线（R4 / R14 / R16）**：将 `datahub/recorded_facts.py` 接至 `datahub/warehouse.py` 与 `datahub/research_warehouse.py`，在仓库读命中结果 `metadata["recorded_facts"]` 附带权威修订版本与血缘并开放单期 `read_recorded_facts`。

<!-- architecture-review {"group": "research-api", "structure": "unchanged", "reason": "analytics_routes.py 与 delivery_center.py 新路由均挂载于既有 FastAPI Research Web 应用并复用原中间件与无状态领域计算模块，不新增服务进程或数据库。", "diagrams": []} -->
<!-- architecture-review {"group": "datahub", "structure": "unchanged", "reason": "datahub/warehouse.py 与 research_warehouse.py 仅在既有 MarketStoreService 边界内调用同包 recorded_facts.py 生成只读修订血缘元数据，不新增存储表或外部连接。", "diagrams": []} -->
<!-- architecture-review {"group": "report-workflows", "structure": "unchanged", "reason": "report_workflow_routes.py 仅调用既有 report_workflows 子模块执行非外发 PDF 发前校验、回执评估、更正计划与通知聚合，保持原有目录锁与外部传输隔离。", "diagrams": []} -->
<!-- architecture-review {"group": "private-multiuser", "structure": "unchanged", "reason": "multiuser/team_handoff_routes.py 在既有网关与 accounts/shared 目录下复用 TeamHandoff SQLite 账本与登录会话校验，不新增运行节点或反向依赖研究宿主。", "diagrams": []} -->
<!-- architecture-review {"group": "strategy-validation", "structure": "unchanged", "reason": "strategy_validation/routes.py、strategy_experiments.py 与 project_plans.py 统一委托同包 strategy_experiment_access.py 做可信主体与撤权校验，未改变存储布局或执行引擎拓扑。", "diagrams": []} -->
