# 修复无海外交易日历时港美股长区间直读误判节假日缺口

macOS Web。全市场港股（2,812 只 / 859 万行）与美股（11,611 只 / 2,281 万行）上市以来全量历史入湖后，实测 `8088` 查询 `00700.HK` / `AAPL.US` / `NVDA.US` 10–20 年区间 K 线仍穿透上游。根因：`trading_calendar` 仅维护 `CN` 日历，无 `HK`/`US` 日历，`_lake_calendar_dates` 回退为全部工作日，将数十年间上百个港美节假日误判为超过 8 段缺口而放弃本地命中。

1. **无日历市场节假日容忍（`app/research_web/local_store/reader.py`）**：
   - 新增 `_lake_has_market_calendar` 判断 `trading_calendar` 是否存在对应市场日历；
   - 对 `CN` 继续保持逐交易日精确缺口与拼接校验；对暂无 `trading_calendar` 的 `HK`/`US` 等市场，沿用 `_lake_window_has_coverage_gap`（起止 10 天宽限 + 无界 5 根守卫）及工作日半数密度守卫，不再把海外法定节假日误判为缺失交易日。
2. **回归测试与文档（`tests/research_web/test_local_store_integration.py`、`docs/research-web-datahub.md`）**：新增跨美国感恩节假期多周 `NVDA.US` 直读回归用例，确认返回 `status="complete"` 与 `global_indices`。

Product-Progress: not-required — 属于 `LocalDataReader` 海外市场无日历回退判定缺陷的最小修复，不新增路由、表结构或依赖。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"仅在 app/research_web/local_store/reader.py 对无 trading_calendar 的海外市场（HK/US）避免将节假日误判为缺失交易日，不改变 DataHub 路由、存储结构、授权或缓存边界。","diagrams":[]} -->
