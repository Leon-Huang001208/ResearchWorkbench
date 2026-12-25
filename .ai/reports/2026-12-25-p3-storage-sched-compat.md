# Phase P3 DataHub 执行治理（R5 / R7 / R11 / R16 / R17）架构复核记录

- 分支：`codex/p3-storage-sched-compat`
- 新增模块：`app/research_web/datahub/execution/{tier_policy,routing_lifecycle,tool_versioning,version_manifest,query_scheduler}.py` 与 `app/research_web/datahub/execution_routes.py`
- 新增测试：`tests/research_web/test_p3_storage_sched_compat.py`（已登记至 4 路 CI 分片清单 `358 -> 359` 与权重表）
- 约束核对：零新增 Python/Node 依赖；全部 SQLite 状态严格懒初始化（`__init__` 零文件系统 I/O）；`/api/research/datahub/execution/*` 全部写操作沿用 `main.py` 的 `X-Research-User-Action: ?1` + 显式 `Content-Length` + 64 KiB 写保护；不导入 `core.contracts.*` 或 `data_layer`。

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在 app/research_web/main.py 挂载 DataHub 执行治理子路由 /api/research/datahub/execution/* 并复用既有写保护中间件（X-Research-User-Action: ?1 与 64 KiB 上限），未改变 Research Web 进程模型、鉴权模型或服务间拓扑。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"新增 app/research_web/datahub/execution/ 子包封装 R5/R7/R11/R16/R17 确定性治理与调度逻辑，严格保持 DataHub 层内聚与懒初始化 SQLite，不引入新外部服务、凭据存储变更或跨层逆向依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"仅将 /api/research/datahub/* 路径归入既有 datahub（DataHub 与交接）API 域并同步刷新 OpenAPI 参数说明、api-reference.json 与静态文档产物，文档中心架构与页面清单不变。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"仅在既有 4 路 CI 分片清单追加 tests/research_web/test_p3_storage_sched_compat.py（358 -> 359）及权重条目，不改变 workflow、runner、平台归属或分支保护拓扑。","diagrams":[]} -->
