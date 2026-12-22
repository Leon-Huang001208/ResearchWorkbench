# DataHub 就绪查询的历史选版与证据授权

治理日程仅提示检查时机。日程采集成功或部分成功都不能代替事实和验证回执。就绪查询依赖就绪批次的 `MarketStoreService.require_read_access` 及连续性批次的 `BoundReadiness`。

Host 在原仓库读权限内将 `RecordedFacts(backend)` 交给 `MarketStoreService`。单期查询先排除未知发布时间、截止后才发布或才入仓的记录，再按发布时间、入仓时间排列修订。双源取证须在同一只读可重复读事务中调用 `recorded_postgres_facts` 和原件查询。内存仓由调用者保持同一把锁。不要把两个独立 `read_range` 当成共用快照。

将 `protect_evidence(reader, authorize=policy, generation=epoch)` 的结果交给 R26。策略按当前主体、范围、数据集、目标期、事实版本及采集和验证两种角色逐项批准。`epoch()` 返回随撤权、重新授权和配置变化单调增长的非负整数。历史时点只确定事实和回执可见性，访问权限取当前值。回执加载回调只在可信 Host 内部使用，保留原始历史供绑定层检查冲突，业务端仅消费就绪结果。拒绝时不回退旧回执。

本机离线联验复现单项撤权后仍就绪，以及晚入仓修订遮蔽早期事实。补齐策略和双时点筛选后，撤权阻断、历史重放、同版重新验证去重及修订后重新验证通过。真实数据库、生产授权目录与 Host 挂载留待集成。没有新增存储、迁移、路由或自动触发。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"复用原仓库只读服务和 Host 回执绑定，按入仓时点及当前证据权限约束就绪结果。","diagrams":[]} -->
