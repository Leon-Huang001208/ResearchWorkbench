# WorkDisk PIT Research Lake Unification & Multi-Asset Sync (2026-12-19)

本记录说明 P0（A 股断档自动回补与复权因子、16 个国内期货主连/现货与商业源缺口自动关闭）、P1（全市场港美股/全量 ETF/场内净值/国际商品/活跃可转债定时落湖）与 P2（`LocalDataReader` 统一优先直读 `a_share_research_lake`）对既有 `datahub` 架构分组的结构影响评审结论。

## Architecture Review Decisions

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"LocalDataReader already prioritizes the read-only unified WorkDisk PIT Research Lake; extending _LAKE_SOURCE_TO_DATAHUB, bars_daily_raw asset types (hk_stock/us_stock/commodity), and non-bar lake queries (derivatives_data/bond_data/fund_data) stays strictly inside the existing LocalDataReader and DataHub read-through boundary without altering runtime topology or adding new services.","diagrams":[]} -->
