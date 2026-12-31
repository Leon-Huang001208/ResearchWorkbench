# 全量 CJK 拼音首字母修复与本地湖 / FinGPT `@mentions` 检索接线（2026-12-31）

## 交付范围与平台声明

- **宿主平台**：macOS（Mac mini 24GB），任务类型：缺陷修复（快速热修复）及 macOS 本平台验证（不冒充 Windows/Linux 实机或跨平台 CI）。
- **分支与基线**：`fix/pinyin-abbr-full-cjk-and-mentions`（基于 `origin/master` `1389164db70cf0b9e5a5a018bfe1d2c7972fc731`）。
- **核心修复**：
  1. **纯 stdlib 全量 GB2312 二级字 + 金融 GBK 汉字拼音首字母覆盖（`app/research_web/asset_directory.py`）**：保留既有 O(1) GB2312 一级字区间查表，新增 23 组纯 stdlib 扩展首字母桶（共 3,028 字，完整覆盖全部 3,008 个 GB2312 二级字及实盘 WorkDisk `dim_assets` 51,326 标的中的 19 个 GBK/扩展汉字），将 WorkDisk `dim_assets` 丢字数由 `185 字（468 标的）` 降至 `0 字（0 标的）`，并补齐 `莞`/`晟`/`鹄`/`禅`/`伽`/`茜` 多音字匹配。
  2. **本地统一湖 `dim_assets` 内存搜索接入拼音首字母索引（`app/research_web/local_store/lake_reader/status_and_preview.py`）**：在 `load_dim_assets_search_index` 构建索引时一次性预计算 `pinyin_abbr` 及多音字变体的精确/前缀桶，使 `search_lake_assets_cached` 支持 `tftx`/`lzlj`/`szny`/`zzhlqsy` 等 `<1ms` 拼音检索。
  3. **FinGPT `@mentions` 接入多音字评分与本地湖兜底检索（`app/research_web/fingpt_harness/mentions.py`）**：`_score_ticker_row` 接入 `_pinyin_alias_score`，`search_tickers_for_mentions` 接入 `research_service.local_reader.search_lake_assets_cached`（查询参数沿用 `GET /api/research/fingpt-harness/mentions?q=...`），确保无论依赖在线 `MarketDirectory` 或本地 WorkDisk 湖均能首位命中 `300394.SZ 天孚通信` 等标的。

<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"仅在 asset_directory.py 补齐纯 stdlib GB2312 二级字与金融 GBK 汉字拼音首字母表及多音字映射，沿用既有 AssetDirectory 缓存与 /api/research/assets/search 契约，未新增模块、依赖或接口。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"仅在 fingpt_harness/mentions.py 补充多音字拼音评分与 local_reader.search_lake_assets_cached 检索来源，沿用既有 GET /api/research/fingpt-harness/mentions?q=... 路由、鉴权与返回结构。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"仅在 local_store/lake_reader/status_and_preview.py 的 dim_assets 内存索引构建时预计算拼音首字母与多音字前缀桶，不改变 SQLite 表结构、缓存失效键或读穿边界。","diagrams":[]} -->
