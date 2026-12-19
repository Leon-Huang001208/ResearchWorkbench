# 资产页分类收口、国际贵金属/大宗商品现货接入与国金现货/期货/可转债协议修复

macOS Web。本次交付解决三项已对齐问题：
1. **资产页类目严格收口（A1–A3）**：全部 ETF（含商品 ETF、债券 ETF）统一归属「基金」页签；从「商品」「债券」移除 ETF 跟踪池占位；「商品」「衍生品」中 2025 过期死合约全面替换为不退市主力连续标识（`AU0`..`LC0`、`IF0`..`IM0`、`TL0`..`TS0`），「债券」替换已退市/强赎转债为在市活跃可转债。
2. **国际贵金属与大宗商品接入及 `ext_global_commodity` 排查（B1/B3）**：在 `ext_global_commodity`（`providers_public_phase2.py`）免密钥接入伦敦金现 `XAUUSD`、伦敦银现 `XAGUSD`、WTI/布伦特原油、LME 伦铜与 COMEX 基准的历史日 K 与最新报价（含周末盘后镜像去重）；为 `XAUUSD` 挂载华源 MySQL `goldtiming.gold` 备用与显式 `source=mysql` 入口；`get_commodity_fundamentals` 默认切至免密钥 FRED CSV（`fred_commodity`），保留显式 `worldbank_pink_sheet`/`cftc_disaggregated` 并如实透传上游 502/403 边界。
3. **国金现货/期货/可转债索引查询修复（B2/B4）**：新增 `gjresearch_derivatives.py` 为上金所现货（`cn_gold_spot_daily_price`）、商品/股指/国债期货主连（`cn_futures_daily_price_commodity` / `cn_futures_index_daily_price` `INDEX_CODE` / `cn_futures_daily_price_bond`）及在市可转债（`cn_bond_daily_price` / `cn_bond_description` / `cn_convert_bond_valuation`）使用显式字段白名单与索引 `filters`；放开 `WatchlistItem` 对 `bond`/`futures`/`commodity` 的类型校验并补齐自选行情水合。

Product-Progress: not-required — 本次属于既有资产页类目治理与 DataHub 现货/衍生品/债券取数契约修复，复用既有十域 48 工具与资产工作区入口，不新增产品模块、独立服务或第三方依赖。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 watchlist-boards.mjs、asset-datahub.mjs 与 asset-candidates.ts 内收口五大类目池并接入国际商品/期货主连/可转债目录与自选水合，复用全部既有组件与 CSS Token，不新增组件、路由或依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"沿既有 DataHub/Broker/Provider 分层新增 gjresearch_derivatives.py 并在 ext_global_commodity 与 mysql 既有边界内补齐商品现货与 FRED 基准查询，不新增进程、数据库或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"同步导出 datahub-tools-schema.json 中 CommoditySpot 与 CommodityFundamentals 参数投影，不改变 DSH 运行时工具集合、权限守卫或执行拓扑。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"仅在 asset_routes.py 为 WatchlistItem 放开 bond/futures/commodity 类型校验，保持 ObservationRequest 严格类型与既有工作区 API 边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"将新增单元测试 test_commodity_and_derivatives.py 登记至既有分片、作用域与权重表，不改变 CI 工作流或门禁策略。","diagrams":[]} -->
