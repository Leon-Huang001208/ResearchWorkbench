查来源状态时，看「来源状态字段」。比较两次结果或写研究结论时，先核对单位、币种、时点、实际范围和缺失。第一次选来源，可先按[确认当前账号能用哪些数据](../../../outputs/research-web-architecture/guide-data.html)打开实例目录。

## 数据源清单与十域工具

[数据源清单](../../../outputs/research-web-architecture/reference-data-sources.html)
是持续维护的选源入口，按行情数据和文本数据列出来源、覆盖、单位、访问条件和核验样例。
[十域工具对照表](https://github.com/Leon-Huang001208/ResearchWorkbench/blob/master/docs/research-web-business-tools.md)
列出当前工具、可复用的原生取数和缺口。
当前账号开放的工具请查 [数据工具（DataHub Tools）](../../../outputs/research-web-architecture/reference-datahub-tools.html)及实际工具发现。

## A 股研究数据在哪里取

DataHub 十域规范工具是用户和 Agent 的统一取数入口。表中工具链接直达参数页，每次调用须传 `request_id`。

| 来源 | DataHub 工具 | 数据集与参数 |
| --- | --- | --- |
| 新浪全市场分页快照 | [`get_stock_quote`](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-quote.html) | `view=sina_market_page`，传 `page` |
| 新浪日 K 线 | [`get_stock_kline`](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-kline.html) | `view=sina_recent`，传 `asset`、`count` |
| 腾讯前复权日 K 线 | [`get_stock_kline`](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-kline.html) | `view=tencent_qfq_recent`，传 `asset` |
| 东财 push2his 前复权日 K 线 | 尚未开放 | 连接中断，暂无工具绑定。 |
| 东财 push2delay / `eastmoney_market` | 已并入市场与指数工具 | 已通过 `providers_market.py` 并入 `market_snapshot`、`market_intraday`、`index_data`、`market_activity` 能力与对应规范工具。`get_stock_board` 仅支持涨停池与龙虎榜，不能替代全市场快照。 |
| 东财 push2delay 单股快照 | 尚未开放 | 样本返回 HTTP 502，暂无工具绑定。当前可用新浪 `get_stock_quote(view=sina_source)`。 |
| 东财涨停池及连板 | [`get_stock_board`](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-board.html) | `dataset=limit_up_pool`，传交易日 `date` |
| 东财公告列表 | [`search_announcements`](../../../outputs/research-web-architecture/reference-datahub-tools-search-announcements.html) | `view=disclosure_list`，传 `asset` 与 `page` |
| 东财公告正文 | [`search_announcements`](../../../outputs/research-web-architecture/reference-datahub-tools-search-announcements.html) | `view=disclosure_body`，传列表中的 `art_code` 作为 `article_id` |
| 东财股东户数 | [`get_stock_holders_events`](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-holders-events.html) | `dataset=count_history`，传 `asset`、`page` |
| 东财主要财务指标 | [`get_stock_financials`](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-financials.html) | `dataset=financial_highlights`，传 `asset`、`page` |
| 东财龙虎榜 | [`get_stock_board`](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-board.html) | `dataset=billboard`，传 `asset`、`page` |
| 东财十大流通股东 | [`get_stock_holders_events`](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-holders-events.html) | `dataset=historical_top10_free_float`，传 `asset`、`page` |
| 东财 F10 公司概况 | [`get_stock_profile`](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-profile.html) | `dataset=profile`，传 `asset` |
| 东财 F10 经营分析 | [`get_stock_profile`](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-profile.html) | `dataset=operations`，传 `asset` |
| 新浪实时行情 | [`get_stock_quote`](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-quote.html) | `view=sina_source`，`assets` 中传一只股票 |
| 投研公众号文章（知丘） | [`search_wechat_articles`](../../../outputs/research-web-architecture/reference-datahub-tools-search-wechat-articles.html) | 传 `query` / `account_name`，需配置知丘账号池。 |
| 新浪行业分组 | [`get_industry_classification`](../../../outputs/research-web-architecture/reference-datahub-tools-get-industry-classification.html) | 只传 `request_id`，返回新浪口径。 |

## 数据能力、来源与绑定

数据能力说明能查什么；来源描述由谁提供；绑定声明某个来源已实现哪些能力和数据集。账户可调用性还受配置、依赖和授权影响。

GET /api/research/data/catalog 是当前实例的目录入口。先按[确认当前账号能用哪些数据](../../../outputs/research-web-architecture/guide-data.html)读取，再解释以下元信息。

## 来源状态字段

| 字段 | 含义 |
| --- | --- |
| id / name | 来源标识与名称。 |
| markets | 声明覆盖的市场，不等于每个标的都已有结果。 |
| fee | free、account、possibly_metered 或 unknown；没有已确认信息时不推定免费。 |
| limitations | 当前来源的已知限制。 |
| readiness.code_exists | 来源代码是否存在。 |
| readiness.integration_completed | 适配接线是否完成。 |
| readiness.configured / dependency_ready | 当前配置与依赖是否就绪。 |
| readiness.allowed / callable | 当前账号是否允许、当前条件下是否具备调用条件。 |
| readiness.integration_state | ready、blocked_config、blocked_dependency、disabled 或 error。 |
| readiness.health | 最近健康检查状态；untested 不是成功证据。 |

## 数据集语义

ProviderBinding 的 capability_id、source_id、datasets、implemented 和 semantics 用于描述实现范围。
具体数据集的频率、调整方式、查询默认值及单位，优先使用该绑定的声明和本次 manifest。

| 必须核对的口径 | 阅读方式 |
| --- | --- |
| 类型与字段 | 使用对应数据集字段定义；额外字段不能只按名称猜含义。 |
| 单位与币种 | 检查 units、currency 及来源说明；未知保持未知，不自行把手/股、元/万元互换。 |
| 频率与日期范围 | 检查请求范围和 actual_range；日期覆盖不足不能标成全量完成。 |
| 复权与调整 | 只使用该来源已声明支持的组合；不混用前复权、后复权和不复权。 |
| 数据时点与获取时间 | 区分 as_of 与 retrieved_at；拿到文件的时间不等于经济事件发生时间。 |
| 时区与交易日历 | 以来源和数据集的明确声明为准；未声明时保持未确认，不默认 UTC，也不把自然日当作交易日。 |
| 历史修订与 PIT | 查限制、版本与历史可得性证据；当前值不能直接当作历史时点已知值。 |
| 缺失与空值 | 保留 missing、limitations 与空结果；null、0 和未覆盖不是同一种状态。 |

## 查询完成与数据成功

研究台查询的 completed 只表示执行流程结束。数据结果自身可能为 complete、partial 或其他状态。
经 MCP 查询时还要检查 data_success。冻结快照记录一次查询的真实结果，不自动修正缺口或授予回测资格。

## 数据工具四态可用性模型

10 域 48 个 DataHub 规范业务工具的静态可用性状态由 `app/research_web/datahub/task_contracts.py`（`tool_availability`）与 `domains.py`（`domain_availability`）从 `IMPLEMENTED_BINDINGS`、`SOURCE_SPECS`（离线默认配置）与 `broker.DIRECT_CAPABILITY_ROUTES` 自动派生，在 HTTP `GET /api/research/data/tools`、MCP `tools/list` / `rwb_datahub_catalog`、内部 DSH 运行时工具目录及 `./rwb data domains|tools|describe|catalog` 中保持同一套 `availability` 状态：

| 状态 | 派生判定规则（离线默认环境） | 工具数 | 典型说明 |
| --- | --- | --- | --- |
| `available` | 至少有一个免费/公开免配置数据源（如 `akshare`、`baostock`、`eastmoney_market`、`eastmoney_fund`、`global_indices`、`cls`、`bea_archive`、公开 `ext_*`）支持该工具的主结构化路径。 | 31 | 可直接调用结构化取数；具体日期/字段覆盖仍受来源语义与限流约束。 |
| `credential_required` | 结构化执行仅由需账号/凭据或可选安装的受控源（`wind`、`tinysoft`、`ext_finance_mcp`、`mysql`、`gsdatabase`、`zhiqiu_*`、`openbb`、`ext_gjresearch`、`ext_daole`）实现。 | 17 | 未配置对应凭据时 fail-closed 返回 `data_capability_unavailable`；`bond_data` 的 3 项中有 2 项需配置。`analytics_data`（3 项）与 `quant_factor_data`（5 项）整域为 `credential_required`。 |
| `qa_only` | 默认结构化数据集尚未接入，仅支持 `question` 问答路由。 | 0 | 方案 A 已清理全部 `qa_only` 死桩工具。 |
| `planned` | 结构化数据绑定与问答路由均尚未实现。 | 0 | 方案 A 已清理全部 `planned` 死桩工具。 |

## 声明式路由与跨源等价边界

DataHub 路由层（`app/research_web/datahub/broker.py`）通过声明式规则约束候选过滤与容灾边界，避免不同公共源因字段、单位或复权口径不一致导致静默错配：

| 声明式规则 | 作用与边界 |
| --- | --- |
| `FINANCIAL_DATASET_FILTERS` | 将 `income_statement`、`profitability`、`cash_flow` 精确限定到已实现对应 dataset 的绑定，防止在失败时回退到字段形状不同的摘要表。 |
| `RAW_DAILY_BAR_EQUIVALENT_SOURCES` | 仅对已核验股/元口径的沪深 A 股日频不复权 K 线源（`wind`、`akshare`、`baostock`、`ext_finance_mcp`）开放运行时 failover；复权与历史回测口径不静默切源。 |
| `DIRECT_CAPABILITY_ROUTES` | 集中声明每个来源支持按需直连的 capability 集合，未声明组合明确拒绝。 |

## 近期已接入的可选与外部来源边界

- **金融数据 MCP（`ext_finance_mcp`）**：除原始外部信封外，已提供 `market_bars / gangtise_raw_daily` 正式绑定（单只沪深 A 股、单次最多 367 自然日、日频不复权、拒绝 PIT/backtest）。
- **OpenBB 可选适配器（`openbb`）**：通过 `RWB_OPENBB_PYTHON` 指向独立解释器执行，默认未配置；当前在 `external_data` 下提供 `equity_daily`、`equity_income`、`equity_balance`、`equity_cash`、`equity_ratios` 五个美股封闭数据集（`provider` 限 `nasdaq`/`cboe`/`tmx`），币种、金额尺度与历史 PIT 保持未认证。
- **中国证券网（`cnstock`）** 通过 `get_financial_news` 显式读取本地归档。`content_type` 可选 `all`（默认）、`news` 或 `flash`。每行保留原频道 `channel`，新闻对应 `doc_type="news"`，快讯对应 `doc_type="news_flash"`。缺少绝对发布时间时，使用入库时间按上海时区筛选和排序，`date_basis` 标明时间依据。快照不能证明实时采集正常。
- **财联社电报（`cls`）与外部资讯源（`ext_golddata_intel`、`ext_golddata`、`ext_wallstreetcn`、`ext_official_schedule`）**：`cls`（`providers.py::cls_telegraph`）是 `search_news` 唯一默认数据源，服务 `get_financial_news`（提供 `id`、`content`、`published_at`、`source_url`、`doc_type="news_flash"`，并支持对本次最多 100 条快照做本地不区分大小写 `query` 过滤）；`ext_golddata_intel` 与 `ext_golddata` 分别通过 `get_intel_feed` 和 `get_stock_news` 直接调用，`ext_wallstreetcn` 仅作为显式 `external_data` 数据源按 `source="ext_wallstreetcn"` 传入（例如 `get_economic_data` / `DataHub.query`），两者均**不**作为 `get_financial_news` 的自动 failover 或 `search_announcements`（固定路由至 `ext_finance_mcp` / `gangtise_documents`）的数据源；`ext_official_schedule` 经 `providers_event_sources.py` 接入 `get_economic_calendar`。前端与内部模块统一经 `POST /api/research/data/tools/{tool_name}/execute` 或 `/api/research/data/system/{scope_key}/*` 访问，不再使用已下线的 `/api/research/intel/*` 或旧 `/api/research/market/*` 取数接口。
- **国金与腾讯港美股**：`00700.HK`、`AAPL.US` 等股票按市场单独查询。国金提供授权档案、收盘快照和港股财报。两源均可查询部分个股不复权日线。美股财报经 OpenBB。`get_index_constituents` 可查国金映射的香港指数当前成分和调整记录，缺少权重和历史时点认证。
- **腾讯全球指数（`global_indices`）**：经 `providers_global_indices.py` 并入 `index_data`（`get_index_quote` / `get_index_kline` 与 `DataHub.query_system`，固定九个境内外指数与近期日线，成交量单位保留未知）。
- **圣路易斯联储 FRED（`ext_fred`）**：已接入 `economic_data` 域 `get_economic_series`，提供 `us_dff`（`DFF`）、`us_dgs10`（`DGS10`）、`us_cpi`（`CPIAUCSL`）、`us_unrate`（`UNRATE`）四项美国官方宏观序列（单次最多 366 天，复用原件冻结快照，不声明历史 PIT）。
- **十域规范工具与四态边界**：10 个业务域、48 项规范工具已全部登记；其中 31 项为 `available`，17 项为 `credential_required`（含 `bond_data` 2 项、`analytics_data` 3 项、`quant_factor_data` 5 项及知丘研报/纪要/公众号/盈利预测等受控机构数据源），0 项 `qa_only`、0 项 `planned`，均保持 fail-closed 缺失声明。

## WorkDisk 本地化行情仓（local_store）与优先读链路

### V2 Option-A 统一研究湖与 LocalDataReader 读穿

`research_engine/ingest/` 与 `app/research_web/local_store/` 共同构成面向 Mac mini 外置 WorkDisk 的本地化研究仓体系（A 股 PIT 研究湖默认路径 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake`，旧分片行情仓默认路径 `/Volumes/WorkDisk/Data/RWB/market-data`，均强制校验 APFS 与卷 UUID，与 `~/.research-workbench/research-web` 状态目录完全隔离）：

- **V2 统一标准 Schema（按入仓表定义核对覆盖）**：`lake_store.py` 落地 **19 张核心标准实体表**（+6 张扩展领域表）、**6 张治理表**（`data_catalog`、`sync_runs`、`sync_watermarks`、`sync_checkpoints`、`sync_gaps`、`raw_originals`）与 **`dq_quarantine`**，并同步导出分层 ZSTD Parquet 与 DuckDB 只读视图，同时以 `LEGACY_COMPAT_VIEWS_SQL` 兼容既有 F9 API 与 `/mcp/harness` 查询。
- **强制物理分表与热缓存边界**：`bars_daily_raw` 仅保存不复权 OHLCV，复权因子独立落盘至 `adjustment_factors`（读侧动态计算 `qfq` / `hfq`，与落盘前复权误差 `<1e-8`）；`bars_minute_raw` 仅作为近窗口按需热缓存；非行情实体表强制保留 `business_date + available_at + pit_basis` 5 级 PIT 语义（`official_release` / `official_archived_release` / `vendor_native` / `first_observed` / `derived_reference`）。
- **DQ Firewall 6 项硬校验**：`dq_firewall.py` 在写库前强制拦截 ① OHLCV 合法性（`DQ1_PRICE_VOLUME`）、② 非除权日复权因子突跳（`DQ2_ADJ_JUMP`）、③ 分板块涨跌幅越界（`DQ3_LIMIT_BREACH`，主板/双创/北交 `920xxx`/ST）、④ 财报元/万元量级突变（`>100x`）与 `available_at < business_date` 未来函数（`DQ4_FIN_SCALE_PIT`）、⑤ 月度宏观零滞后披露（`DQ5_MACRO_LAG`）以及 ⑥ 主键重复与 `trading_calendar` 缺口对账入 `sync_gaps`（`DQ6_PK_CALENDAR`）；不合格记录统一隔离写入 `dq_quarantine`。
- **DataHub `LocalDataReader` 读穿合同**：配置 `RWB_LOCAL_DATA_READ_ENABLED=1` 或指定 `RWB_PIT_LAKE_ROOT` 后，`DataHub.query` 按 `_warehouse_read → LocalDataReader → Session Cache → Live` 读穿；历史完整窗口毫秒直读（`status="complete"`），当日或缺失区间经 `plan_read_through` 与 `_stitch_local_gaps` 按 `trading_calendar` 仅向上游补拉缺失范围并确定性拼接（`status="partial_gaps"`）；`get_stock_quote`（`market_snapshot`）实时快照与 `refresh=true` 强制绕过本地湖直连上游。
- **强门禁与管理入口**：每次本地命中均强制执行 `_authorize_query(..., storage_read=True)`、`source_configuration_digest` 凭据失效校验、复权枚举 `none | qfq | hfq | na`、`required_semantics="cn_stock_daily_cny_share_v1"`、`as_of` PIT 门禁及 `quality="strict"` 新鲜度校验。HTTP 管理端点提供 `GET /api/research/data/local-store/status`、`GET /api/research/data/local-store/datasets/{dataset_id}/gaps`、`POST /api/research/data/local-store/sync`；CLI 提供 `rwb local-data {estimate,init,sync,import-cache,backfill,gaps,status,read}`。完整设计与容量建模见[本地数据存储设计](https://github.com/Leon-Huang001208/ResearchWorkbench/blob/master/docs/research-web-local-data-store.md)与[存储容量估算](https://github.com/Leon-Huang001208/ResearchWorkbench/blob/master/docs/research-web-storage-estimation.md)。

## 数据字段字典的范围

本页先定义当前目录与快照的阅读口径。各业务域字段表在 [API 参考](../../../outputs/research-web-architecture/reference-api.html) 中；未登记的响应结构明确缺失。
正在改造的数据接口和新来源只在确认其发布版本、字段尺度和验证样例后进入正式字典。

## 相关参考

- [DataHub API](../../../outputs/research-web-architecture/reference-api-datahub.html)
- [资产观察 API](../../../outputs/research-web-architecture/reference-api-assets.html)
- [MCP 取数与冻结读取的区别](../../../outputs/research-web-architecture/reference-datahub-tools.html)
