# Research Web WorkDisk 本地数据存储与增量同步合同

状态：`current`
最后更新：2026-12-22

> **2026-12-13 Track A M1 统一选项 A 数据仓衔接**：`LocalDataReader` 扩展可选 `lake_root`（支持 `RWB_PIT_LAKE_ROOT` 或默认 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake`）与 `plan_read_through()`，在保留既有 `LocalDataStore` 分区读取的同时，纯标准库只读接入统一 `bars_daily_raw` + `adjustment_factors` 动态复权与 `trading_calendar` / `sync_gaps` 缺口规划；`get_stock_quote` 实时报价与 `refresh=True` 强制直连上游。

本文定义 Research Web 的 WorkDisk 本地行情/研究数据底座（`app/research_web/local_store/`）的物理布局、分区与去重策略、读取优先级、Point-in-Time（PIT）语义门禁、增量同步调度、HTTP/CLI 接口及安全/回滚边界。容量预算量化模型见[WorkDisk 存储容量估算](research-web-storage-estimation.md)。

## 来源核验与补缺

统一湖按记录的 `source` 归一化别名。空来源拒绝命中。交易日历要求整段对应同一来源。日线等允许混合的窗口保留全部来源，DataHub 对每个来源检查当前权限和配置摘要。临时指定时每一行必须来自指定来源。

仅在单来源、无历史时点限制且已知缺失日期时尝试同源补查。返回空集、重复日期、少日、额外日期或来源冲突时，放弃该次拼接，继续原查询流程。不会把失败的补缺记为完整命中。

## 目录边界与 WorkDisk 安全门禁

- **默认根目录**：`/Volumes/WorkDisk/Data/RWB/market-data`（可通过 `RWB_LOCAL_DATA_ROOT` 或显式 `root` 参数覆盖）。
- **物理设备身份验证**：写入和初始化前通过 `/usr/sbin/diskutil info -plist` 校验固定 APFS 卷 UUID `2BC466D2-FD62-4395-86AC-45CFF653BC51`（仅针对 `/Volumes/WorkDisk` 路径强制执行；测试可在显式传入 `require_workdisk=False` 的临时目录运行，但生产默认失败关闭并返回 `aborted_workdisk` / HTTP 503）。
- **符号链接与并发控制**：逐级 `lstat` 拒绝根路径及祖先目录中的符号链接，所有写操作通过根级 `.rwb-market-data.lock`（POSIX `flock`）串行协调；只读热路径采用 `?mode=ro` + `PRAGMA busy_timeout=5000` 并复用短 TTL 卷身份缓存（`use_cache=True`）。
- **目录布局**：
  - `.rwb-market-data-manifest.json`：存储实例 `store_id` 与版本清单。
  - `catalog.sqlite3`：`datasets`、`sync_runs`、`sync_watermarks`、`sync_gaps`、`sync_checkpoints`、`raw_originals` 元数据索引。
  - `originals/<aa>/<sha256>.zlib`：按内容 SHA-256 寻址的 zlib 压缩原始载荷归档。
  - `partitions/market_bars/`（`daily/stock_<YYYY>.sqlite3`、`daily/etf_<YYYY>.sqlite3`、`daily/index_<YYYY>.sqlite3`、`minute/minute_<YYYY_MM>.sqlite3`、`snapshots_<YYYY>.sqlite3`、`adjustment_factors_<YYYY>.sqlite3`、`trading_calendar.sqlite3`）。
  - `partitions/financials/`（`financials_<YYYY>.sqlite3`）、`partitions/macro_edb/`（`macro_edb.sqlite3`）、`partitions/text_kb/`（`text_kb_<YYYY>.sqlite3`）。
  - `staging/`：受控临时导入/暂存区。

## 数据集分类与 PIT / 语义合约

1. **行情与指数（`market_quotes_indices`）**：`bars_daily`、`bars_minute`、`adjustment_factors`、`market_snapshots`、`trading_calendar`。当 `BusinessQuery.required_semantics == "cn_stock_daily_cny_share_v1"` 时，强制拒绝 `tinysoft` 以及任何缺少 `CNY` / `currency_per_share` 单位声明的记录。
2. **财务与基金（`financials_fundamentals`）**：`financial_records`、`fund_records`。
3. **宏观与外部序列（`macro_edb`）**：`macro_series`（含 `release_version` 多版本历史）。
4. **新闻、公告与研报文本（`news_text_kb`）**：`text_items`（`body_zlib` 压缩正文 + `content_hash`）。

所有入库记录保留双哈希（`raw_hash` 绑定不可变原始载荷，`record_hash` 绑定规范化字段与语义元数据）且严格区分 `ingested_at` 与 `available_at`：禁止用 `ingested_at` 冒充 `available_at`。当查询指定 `as_of` 时，仅允许 `historical_pit_verified == 1` 且 `available_at IS NOT NULL AND available_at <= as_of` 的记录命中。

## DataHub 与 MarketService 读取优先级

在 `DataHub._query`（仅针对 `BusinessQuery` 且 `refresh=False`）中，读取优先级为：

1. `ResearchWarehouse`（`_warehouse_read`）；
2. **`LocalDataReader`（`LocalDataStore`，仅在注入或显式开启时启用）**；
3. 会话级 Snapshot Cache；
4. 上游 Live Provider。

`LocalDataReader` 在返回命中前依次校验：

- **来源锁定**：当 `query.source != "auto"` 且 `not query.allow_fallback` 时仅匹配 `source == query.source`。
- **质量与新鲜度门禁**：`quality == "strict"` 时检查期望日期覆盖、无对应 `sync_gaps(state='open')` 缺口，并对当前/无界行情快照（默认 900s）与新闻/电报（默认 60s）强制 TTL；缺失或不完整即安全返回 `None` 交由上游回退。
- **授权与配置摘要复验**：`DataHub._local_store_read` 在采纳本地命中前调用 `_authorize_query(..., storage_read=True)` 并核对 `source_configuration_digest`，禁用或配置已变更的来源不得从本地缓存泄漏。

`MarketService` 在冷启动（`market-cache` 为空）且启用 `local_reader` 时，通过 `LocalDataReader.read_market_overview(...)` 提供只读初始快照投影，不触发额外网络请求。

## 增量同步、调度与环境变量

- **默认安全隔离**：`ResearchService` 默认不自动触碰 `/Volumes/WorkDisk`（确保隔离测试与未挂载环境安全）。仅在显式注入 `local_reader`/`local_sync` 或设置以下环境变量时启用：
  - `RWB_LOCAL_DATA_READ_ENABLED=1`：启用 `LocalDataReader`。
  - `RWB_LOCAL_DATA_SYNC_ENABLED=1`：启用 `LocalSyncEngine` 与 `LocalSyncScheduler`（通过现有 `APScheduler` 注册 `local-data-sync` 周期任务，并在 `ResearchService.close()` 中取消任务并排空关闭）。
  - `RWB_LOCAL_DATA_ROOT`：可选覆盖默认 WorkDisk 根目录。
- **既有缓存只读导入**：`LocalSyncEngine.import_existing_caches(...)` 支持从 `market-cache`、`assets`、ZQ 归档、BEA/CFTC 缓存及只读 PostgreSQL `ResearchWarehouse` 导入既有数据并保留幂等去重。
- **缺口发现与断点回补**：`detect_gaps` 基于真实分区表记录覆盖核对期望交易日并登记 `sync_gaps`；`backfill` 与断点续传（`sync_checkpoints` / `sync_watermarks`）在命中后关闭对应缺口。

## HTTP API 与 CLI 入口

- **HTTP API（`/api/research` 前缀挂载，`service_only` 模式下显式拒绝）**：
  - `GET /api/research/data/local-store/status`：返回脱敏后的 WorkDisk 就绪状态、数据集统计、水位线、最近同步记录与磁盘占用。
  - `GET /api/research/data/local-store/datasets/{dataset_id}/gaps`：查询指定数据集的开放缺口列表（支持 `symbol` 与 `limit`）。
  - `POST /api/research/data/local-store/sync`：强制校验 `X-Research-User-Action: ?1` 请求头与 `<= 16 KiB` 严格 JSON 请求体，执行受限增量同步或 `dry_run` 预览。
  - `GET /api/research/resident`：`observations.local_data_sync` 报告周期同步活动状态。
- **CLI 命令组（`rwb local-data`）**：
  - `estimate` / `init` / `sync` / `import-cache` / `backfill` / `gaps` / `status` / `read`（全部支持 `--json` 输出与 `--root` / `--no-require-workdisk` 参数）。

## 2026-12-19 统一收口至 WorkDisk PIT 研究湖

- 闲置的早期 `/Volumes/WorkDisk/Data/RWB/market-data` 目录已移除，不再双库并行；
- `LocalDataReader` 默认优先只读 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3`（同时支持 `RWB_PIT_LAKE_ROOT` / `RWB_RESEARCH_LAKE_ROOT`），覆盖 A 股、港美股、ETF/净值、国际商品、16 个国内期货主连、可转债、交易日历与财报；
- 历史窗口覆盖守卫（2026-12-20）：`LocalDataReader` 仅依据 `dim_assets.list_date`（不再误把 `MIN(trade_date)` 当上市日）核验请求起止窗口；对新入湖单日快照（港美股、新 ETF、可转债、商品与带区间基金净值）在长区间查询下自动 miss 穿透上游完整历史，避免 K 线被截断。
- 每日增量由 `scripts/pit_lake_schedule.py` 统一驱动（17:15 `daily_post_close` + 08:30 `pre_market`），`pit-lake-schedule-runner.sh` 通过 `RWB_DATAHUB_HTTP_URL=http://127.0.0.1:8088` 接通商业源。
- **A 股 PIT 财务指标与摘要直读（2026-12-30，`local_store/reader.py`）**：`LocalDataReader` 新增对 WorkDisk `financial_records_pit`（`eastmoney_pit_cpd`，按索引 `symbol IN` 查询）的直读穿透，覆盖 A 股 `get_stock_financials(dataset="indicators")` 与 `dataset="financial_highlights"`；严格执行 `available_at <= as_of` 与 `business_date <= as_of` PIT 过滤，湖中缺失字段（如 `debt_to_assets`）严格返回 `None` 绝不编造；同步配合 `DataHub._local_store_read` 多源血缘缺口拼接与 `providers_baostock` `storage_read=True` 长窗/指数血缘放行，实现 5 年 A 股/指数 K 线与财报毫秒级本地优先命中。回归见 `tests/research_web/test_local_store_integration.py` 与 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`。
