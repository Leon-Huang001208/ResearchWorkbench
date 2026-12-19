# 修复 DataHub `providers.py` 中 `derivatives_data` 截胡 `mysql` 路由顺序缺陷

macOS Web。本次最小修复解决 [app/research_web/datahub/providers.py](file:///Users/leon/Developer/ResearchWorkbench-main/app/research_web/datahub/providers.py) 中 `if query.capability == "derivatives_data":` 位于 `if query.source == "mysql":` 之前导致的路由截胡缺陷：
- 将 `providers.py:591` 收窄为 `if query.capability == "derivatives_data" and query.source != "mysql":`，使 `XAUUSD` 显式 `source="mysql"` 或 `ext_global_commodity -> mysql` 备源回退准确到达 `providers_quant_mysql.fetch`（`goldtiming.gold`），同时保留 `source="auto"` / `ext_gjresearch` 既有路由行为。
- 在 `tests/research_web/test_commodity_and_derivatives.py` 补齐 `test_providers_fetch_routes_mysql_commodity_spot_to_quant_mysql` 回归测试。

Product-Progress: not-required — 本次属于既有 DataHub Provider 分发顺序的 1 行缺陷修复与回归补测，不新增产品模块、接口、服务或第三方依赖。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"仅收窄 app/research_web/datahub/providers.py 中 derivatives_data 默认分发守卫以排除 mysql，使其落入同文件既有 query.source == mysql 分支，不改变模块边界、凭据隔离或运行拓扑。","diagrams":[]} -->
