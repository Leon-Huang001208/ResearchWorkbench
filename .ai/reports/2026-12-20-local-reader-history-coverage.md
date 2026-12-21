# 修复统一研究湖 `LocalDataReader` 长区间 K 线被单日快照截断回归

macOS Web。线上 `8088`（`13256278d`）终验发现：仅落库单日收盘快照（`2026-12-18`）的全市场港美股（如 `00700.HK`、`NVDA.US`）在请求长区间（如 `2026-06-01..2026-12-18`）K 线时，`_lake_plan_bars_daily` 误将 `MIN(trade_date)` 当作上市日裁掉了前置交易日，导致以 `status=complete` 短路返回 1 根 K 线。

1. **真实上市日与窗口覆盖守卫（`app/research_web/local_store/reader.py`）**：
   - 新增 `_lake_asset_list_date` 从 `dim_assets.list_date` 读取真实上市日，禁止再以 `MIN(trade_date)` 推断上市日裁剪预期交易日；
   - 新增 `_lake_window_has_coverage_gap` 校验请求起止窗口（超过 10 天节假日宽限的前置/尾端缺口，或无界 K 线仅存不足 5 根历史）直接返回 `None` 穿透上游完整历史；若存在前置缺口且本地覆盖不足半数交易日亦穿透上游，避免短尾巴错误拼接；
   - 同步覆盖 `market_bars`（A 股/ETF/港股/美股/国际商品）、`derivatives_data`（国际商品与国内期货主连）、`bond_data`（可转债）与带区间 `fund_data`（基金净值）。
2. **回归测试（`tests/research_web/test_local_store_integration.py`）**：覆盖单日快照港美股、无界 K 线、可转债、商品与带区间基金净值在长窗口查询下正确 miss 穿透上游，同时保持单日查询与完整历史资产毫秒级命中。

Product-Progress: not-required — 属于 `LocalDataReader` 读路径窗口覆盖判定缺陷的最小修复，不新增外部接口、路由、依赖或存储结构。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"仅在 app/research_web/local_store/reader.py 增加基于 dim_assets.list_date 与请求起止窗口的本地覆盖守卫，防止单日新入湖标的截断长区间 K 线，不改变 DataHub 路由、表结构、缓存边界或权限模型。","diagrams":[]} -->
