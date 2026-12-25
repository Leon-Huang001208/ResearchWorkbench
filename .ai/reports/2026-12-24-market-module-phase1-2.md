# 市场模块 Phase 1 & Phase 2 迭代架构复核

本轮迭代在既有市场工作台（`#/market`）内完成前端组件拆分与视图重构、只读湖锚点与盘后速报推送路由、DataHub 公开行情/情绪池/港美批量报价扩展，以及对应 CI 分片登记。

- **UI 与前端控制器**：将 `MarketWorkspace.tsx` 拆分为总览、综合排名、热点与题材、个股速览抽屉、速报推送弹窗五个子视图及辅助模块，沿用 `market-hub.mjs` 与既有 FinGPT / Logic OS 跳转协议。
- **接口与运行时**：新增只读 SQLite `GET /api/research/market/lake-anchors` 与 `POST /api/research/market/brief/push`（要求 `X-Research-User-Action: ?1`、复用现有 `DeliveryChannelStore` / `DeliveryTransport`），并同步 DataHub 工具 Schema / 文档快照。
- **DataHub 公开源**：扩展 `get_index_quote`（`global-extended-v1` / `macro-tape-v1`）、`get_stock_board`（炸板/跌停/昨涨停/龙虎榜）与 `get_stock_quote`（`tencent_overseas` 港美精选批量报价），沿用现有外部源清单与超时熔断机制。
- **验证与分片**：登记 `test_market_phase1_backend.py` 与 `test_market_phase2_backend.py`（全量分片模块 `330 → 332`），不改变工作流拓扑或时限。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 #/market 路由和 React 工作区内拆分模块与重构交互视图，复用既有壳层组件、FinGPT 与 Logic OS 跳转协议，不新增独立路由前缀、状态存储或外部服务边界。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 market_routes 前缀下新增只读 lake-anchors 与复用 DeliveryChannelStore 的 brief/push 路由，不引入新持久化库、认证机制或独立网关进程。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在既有 DataHub 外部源注册表与业务工具契约内扩展视图参数与公开行情字段，不改变 Broker 授权路径、存储架构或凭据边界。","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"仅同步既有 datahub-tools-schema.json 与 datahub-tools-docs.json 静态工具声明，不修改运行时进程模型、侧车生命周期或沙箱边界。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"仅向现有 CI 分片表与权重清单登记新增的两份离线后端回归模块并同步配额合同总数，不改变工作流作业数、runner 或超时配置。","diagrams":[]} -->
