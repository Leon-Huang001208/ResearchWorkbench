# DataHub 业务工具与供应商契约

源码实现，不代表常驻部署或 WeKnora 已刷新。业务工具现已实现 **HTTP API**（`/api/research/data/tools*`）、**入站 MCP**（`/mcp`）、**内部 DSH Agent**（`runtime/public-data.mjs` + `datahub-tools-schema.json`）与 **`./rwb data` CLI**（`domains|tools|describe|run|catalog`）四通道全量统一，共用同一套 10 域 48 工具契约、账号 Host、BusinessQuery、查询 id、status 分页、原件与冻结快照，不创建第二套取数任务。

> **DSH Schema 投影与字段非冲突**：`task_contracts.dsh_schema_document()` 递归内联 `$defs`/`$ref` 并裁剪不被 DSH `assertSupportedJsonSchema` 接受的关键字（将 `anyOf` 转为 `oneOf`），服务端 `business_query()` 仍执行完整 Pydantic 校验；对声明了业务 `source` 字段的 `get_economic_data` / `get_financial_data`，DataHub 路由覆盖字段隔离为 `datahub_source`，对声明了 `refresh` 字段的 `get_stock_price_indicators` / `get_index_price_indicators` 同时保留在 `arguments` 与 `InternalToolQuery.refresh` 中。

资产观察的沪深个股概览与 `get_stock_quote` 使用同一 DataHub 请求构造，显式来源及刷新仍由资产观察请求控制。指数页使用 `get_index_quote` 和 `get_index_kline` 对应的能力和参数，结果保存为原有查询快照。

## 工具目录

`datahub/domains.py` 定义业务域和工具归属，`datahub/task_contracts.py` 负责参数校验和选源。当前 48 个工具中 31 个为 `available`，17 个为 `credential_required`。完整清单见[数据工具](manual/pages/reference-datahub-tools.md)。目录状态不保证账号有权读取每个市场。

### 港美股票与指数

| 工具 | 输入与覆盖限制 |
| --- | --- |
| `search_assets` | `market` 默认 `CN`，可选 `HK`、`US`、`ALL`。查股票或指数指定 `asset_type=stock`、`index` 或 `all`。交易所与板块股票池限境内。 |
| `get_trading_calendar` | HK、US 暂返回 422 `overseas_calendar_unverified`，不套用境内日历。 |
| `get_stock_profile`、`get_stock_quote` | 国金档案和最近收盘快照。快照一次最多 20 只同市场股票，交易日以返回记录为准。 |
| `get_stock_kline` | `00700.HK`、`AAPL.US` 等使用不复权历史日线。`price_source=auto` 按国金、腾讯顺序选择可用来源。可指定 `ext_gjresearch`、`global_indices`，美股另可指定 `nasdaq`、`cboe`。指定来源时不回退。 |
| `get_stock_financials` | 港股经国金，美股经 OpenBB Nasdaq。每次指定一张表，如 `dataset=income_statement`，`periods` 为 1–20 的整数。报表金额和币种按来源核对。 |
| `get_index_profile`、`get_index_quote`、`get_index_kline` | 固定指数集 `global-v1` 保留。目录中的 `.HI`、`.GI` 代码可作为单个身份请求，实际数据受来源映射限制。 |
| `get_index_constituents` | 国金 `members` 与 `changes` 分别返回当前成分和进出区间。`{"index":"HSI","view":"retrospective","as_of":"2024-12-09"}` 按生效日事后还原。`{"index":"NDX.GI","view":"etf_reference","fund":"QQQ"}` 仅请求 OpenBB 基金持仓参考。每页最多 500 行。无正式权重、历史可得时点和美股指数成分。详见[指数核对](overseas-indices.md)。 |

MCP `rwb.read` 用于读取已授权材料，`rwb.data.configured` 用于已配置的数据查询。10 个 `rwb_*` 协议工具与 48 个业务工具分别计数。实际可见入口以 `tools/list` 为准。提交后用 `rwb_datahub_status(query_id=id)` 读取结果，实际来源看 `result.manifest.provider`。

## 七域工具缺口

下表保留早期 Wind 七域职责对照，旧工具名及数量仅用于追溯。现行调用使用上方目录和当前账号返回的 schema。

| 域 | Wind 目标工具 | RWB 对应入口及缺口 / 凭据边界 |
| --- | --- | --- |
| 股票 | `search_stocks` | 已注册 `search_stocks`（条件选股与行情筛选，接入 `eastmoney_market`）与 `search_assets`（证券身份检索）；均不支持任意未声明指标脚本。 |
| 股票 | `get_stock_price_indicators` | 已注册 `get_stock_price_indicators`，同时 `get_stock_quote` 覆盖 1–20 只限定字段快照，以供应商实际覆盖为准。 |
| 股票 | `get_stock_kline` | 同名工具已注册。沪深不复权/前复权视图及显式 `.US` 美股（`openbb`）均已登记，未配置外部源时按显式缺口返回。 |
| 股票 | `get_stock_quote`、`market_intraday` | `get_stock_quote` 提供实时/延迟快照；盘中分时能力已通过 `market_intraday`（`eastmoney_market`）并入股票与指数数据源。 |
| 股票 | `get_stock_basicinfo` | 已注册 `get_stock_basicinfo`，并保留 `search_assets` 身份查询与 `get_stock_company_profile`（东财 F10）。 |
| 股票 | `get_stock_fundamentals` | 已注册 `get_stock_fundamentals`，并与 `get_stock_financials` 共用财务字段字典。 |
| 股票 | `get_stock_equity_holders` | `get_stock_equity_holders` 提供最新和历史户数、最新前十名股东与历史前十大流通股东。 |
| 股票 | `get_stock_events` | 已注册 `get_stock_events`，公告另可用 `search_announcements`，东财涨停池使用 `get_stock_limit_up_pool`。 |
| 股票 | `get_stock_technicals` | 已注册 `get_stock_technicals`，两融由 `get_stock_margin_trading` 覆盖，龙虎榜由 `get_stock_billboard` 覆盖。 |
| 股票 | `get_risk_metrics` | 已注册 `get_risk_metrics`；涉及高级风险归因或商业因子的分支需配置 `ext_finance_mcp` / `wind` 等商业源或明确行情输入，缺失时 fail-closed 报错。 |
| 基金 | `search_funds`、`get_fund_*` 等 11 项基金工具 | 已通过 `providers_fund.py` 注册全部 11 项基金工具（`search_funds`、`get_fund_price_indicators`、`get_fund_kline`、`get_fund_quote`、`get_fund_info`、`get_fund_financials`、`get_fund_holdings`、`get_fund_performance`、`get_fund_holders`、`get_fund_company_info`、`get_fund_detail`）；其中净值/档案/持仓等已对接公开数据源，指标/业绩/持有人/管理人等需已配置对应基金源，缺失时显式报错。 |
| 指数与板块 | `get_index_price_indicators`、`get_index_kline`、`get_index_quote`、`get_index_basicinfo`、`get_index_fundamentals`、`get_index_technicals`、`get_industry_classification_snapshot` | 已通过 `providers_market.py`、`providers_global_indices.py` 与既有 `index_data` 提供器补齐全部 7 项指数与板块工具（含 `global_indices` 与东财板块排行）；部分指数估值派生字段（如 `get_index_fundamentals`）需已配置指数估值源，未配置时 fail-closed 或保留缺失声明。 |
| 债券 | `get_bond_basicinfo`、`get_bond_issuer_info`、`get_bond_market_data`、`get_bond_financial_data` | 已通过 `providers_bond.py` 注册 4 项债券适配器；无 `wind` / 外部商业债券凭据时严格 fail-closed 报错，不伪造实盘可用性。 |
| 公告、新闻与研究文档 | `get_company_announcements`、`get_financial_news`、`get_stock_disclosure`、`search_announcements`、`get_stock_news`、`search_research_reports`、`get_intel_feed` | 7 项文档与情报工具均已注册；其中 `get_financial_news`（`cls`）、`get_stock_disclosure`（东财）、`get_stock_news` / `get_intel_feed`（Golddata）使用公开/已接上游，`get_company_announcements`、`search_announcements` 与 `search_research_reports` 依赖 `ext_finance_mcp` / 岗底斯凭据，未配置时 fail-closed。 |
| 宏观与行业 | `get_economic_series`、`get_economic_calendar`、`get_economic_data` | `get_economic_series` 提供限定中美与全球序列，`get_economic_calendar` 接入 `ext_official_schedule` 与 Forex Factory；`get_economic_data` 针对宏观 EDB 序列需商业/外部源配置，缺失时 fail-closed。 |
| 通用结构化取数 | `get_financial_data` | 已在 `analytics_data` 域注册只读参数化适配器；无 `wind` / `ext_finance_mcp` 等商业源或本地结构化数据库配置时严格 fail-closed 报错，不开放自然语言兜底。 |

A 股交易日历和证券身份检索属于公共扩展能力。外部来源目录对本轮统一纳入的接口标注
`business_domain`，来源按数据集归域，一个供应商可以覆盖多个域（如 `providers_intel.py`、
`providers_event_sources.py`、`providers_fund.py`、`providers_bond.py` 与 `providers_analytics.py`）。
未配置商业 `wind` / `ext_finance_mcp` 凭据或本地持仓/数据库上下文的能力均保持显式 fail-closed；
股票形态筛选和算分仍由研究技能消费有来源的快照。

### 股东户数历史

`get_stock_equity_holders` 接受 `dataset=count_history`，使用沪深规范代码，`page` 默认 1，
每页最多 20 行。每页使用自己的请求 ID。当前按报告期倒序，不接受日期窗口。
`END_DATE` 表示报告期，`HOLD_NOTICE_DATE` 表示披露日；
`HOLDER_NUM` 为户数，`HOLDER_NUM_RATIO` 为与上期相比的变化百分比。
用 `provider_metadata.next_page` 和 `provider_total` 继续分页。当页通过时返回 `snapshot`，
整段来源历史是否已取完由分页信息判断。无需 Wind 或天软凭据；上游响应及账号取数权限仍决定结果。

## Phase 6 文档与财经日历

公告和研报按北京时间发布时间过滤，窗口含首尾且最多 31 天。岗底斯返回单页，使用
`provider_total`、`pagination_complete` 和 `provider_metadata.next_offset` 判断是否取完。
下一页使用新的 `request_id`。`document_date` 保留公告日或研报日期，与 `published_at` 分开。
岗底斯列表未提供原件链接时 `url` 为 null，原文须凭公告或研报 ID 另取。

个股资讯为证券代码关联快照，可能包含只提及该股票的市场报道。财经日历按源时间戳的当地日期
过滤，`scheduled_at` 保留源偏移。超出所观察到的首末事件日期标记 `partial`，当周事件
覆盖以源为准。日历不提供公布实际值、历史日历或下周排期；数值序列与交易日历使用各自工具。
四类结果都经过 DataHub 留存源响应与快照。

## K 线与仓库规划

资产入口保留既有裸代码及 SH600519/SZ000001 厂商格式解析；MCP仍要求规范后缀代码。
北交所显式前缀/后缀请求不进入本次沪深共享合同，继续原原生历史路径。

资产观察的沪深股票普通 history 区块在明确 stock/daily/none 且截止日早于上海今日时，
与 MCP get_stock_kline 共用 `datahub/contracts.py::stock_kline_query`。
该函数固定规范证券身份、历史日期与 CNY/股原始日线语义，再交原 DataHub.query，
Broker、仓库规划、Provider 和冻结结果保持同一执行路径；页面不调用 MCP HTTP。
页面指定的 source 和 refresh 由原受信资产 API 传入；MCP 不开放这些参数。
懒加载新增 raw 历史区块继承观察的来源，不把 auto 改成显式 tinysoft。

本次只接首条已覆盖合同：截至昨日的日频不复权区块。
复权、周/月线、非股票、含当日的原历史请求，以及 canonical 历史任务/分时仍用原路径。
新合同不会让单位尚未满足规范 raw 的来源自动通过；显式来源不支持时按原质量门失败。
本地测试使用合成数据、真实 DataHub/Broker/快照，未证明真实供应商或生产部署。

主图的 history-jobs 继续原任务/分段/缓存/复权及取消链；其中已固定
cn_stock_daily_cny_share_v1 的历史 raw 行情分段也共用 stock_kline_query，
保留任务冻结的来源与 refresh=True。天软原生/复权输入、交易日历/因子请求、
含当日的既有任务分段仍沿原合同，不被截至昨日的业务工具限制覆盖。

```json
{"request_id":"kline-example-1","asset":"600519.SH","start_date":"2026-11-10","end_date":"2026-11-13"}
```

工具补 `asset_type=stock/frequency=daily/adjustment=none`。规划按来源与配置摘要检查覆盖，
周五和周一连续缺失合成一段；中间有已覆盖交易日则拆开。Wind 缺口再按 60 自然日切段。
原 `_can_plan_wind_gaps` 的延后校验条件保留，未把布尔准入机械替换成 Plan。
实际补齐范围写入 manifest.provider_metadata.plan，有界保存最多 16 个范围及总段数；
不伪造当前实现未计算的事实/证明日数。

## Finance MCP 正式行情绑定

`ext_finance_mcp / market_bars / gangtise_raw_daily` 固定调用岗底斯“查询A股日K线”，
保持原外部 envelope 查询可用。新绑定位于既有候选之后，不改变旧来源优先级。
单次最多 367 自然日、单个沪深 A 股、日频不复权、拒绝 PIT/backtest。
源 total 与实际行数不符、错证券、重复/越界日期、非法数值、OHLC 矛盾均失败。
`securityCode/tradeDate/amount` 映射到 `asset/date/turnover`；不解释 adjustFactor。

2026-11-25：600519.SH、11 月 10–13 日四行，与 BaoStock 不复权原始日线对照；
OHLC、成交量一致，成交额差异不超过 1 元。对应股/元口径是有限跨源样本核验，
不是取得了厂商完整单位说明，更不证明长期稳定性、复权或历史可知时点。
元数据保留此限制。total=4 与返回 4 行一致，新的归一化入口另一次真实调用通过。
仓库作用域以来源配置区分；此 binding 的 upstream_id 固定 gangtise，不混入 DM/iFinD。

## 财务字段字典与不能归一化的部分

财务摘要、比率、利润表保留不同的数据形状；业务工具不声称它们都是完整三大报表。
manifest.fields 为实际字段字典；provider_metadata 保留 schema、原生报告期与可得性证据。

| dataset | 来源/字段 | 单位与限制 |
| --- | --- | --- |
| summary | 天软或 Wind：revenue/net_profit/eps/roe 等，以该源固定 schema 为准 | 源字段不可跨源猜等价；Wind schema 区分 CNY、CNY/股、percent |
| profitability | BaoStock：roeAvg/npMargin/gpMargin/netProfit/epsTTM/MBRevenue/totalShare/liqaShare | netProfit、MBRevenue 已有 CNY 字典与有限原件核对；其余原生字段单位保持 null，不猜倍数或百分数 |
| cash_flow | BaoStock：CAToAsset/NCAToAsset/tangibleAssetToAsset/ebitToInterest/CFOToOR/CFOToNP/CFOToGr | 全部为原生比率，scale 未验证；禁止当作元或完整现金流量表 |
| income_statement | AKShare 新浪披露：report_period/publication_date/publication_precision/data[]；明细含 item_title/item_value | 保留来源币种与原文，单位/累计口径未知不得换算；最多 8 期 |

profitability/cash_flow 必须传一个明确季度末列表（2017 年起）；income_statement 最多 8 期。
单季、累计、归母与非归母不可合并。原生比率和未核单位可以作为带限制的原始资料展示，
不能声称满足标准单位财务数值合同或用作正式历史回测。

源证据继续使用 `providers_baostock_reference.py`、`providers_baostock_cashflow.py`、
`providers_akshare.py:sina_income_metadata()` 的固定字典及证据身份；
本批未制造新的 ratio 单位结论或将 source schema 声明冒充本轮厂商实测。

## 跨层契约复核后的固定映射

- 对外宏观 `cn_cpi/cn_gdp/cn_pmi/cn_m2` 分别转换为原provider的 `cpi/gdp/pmi/m2`，
  start_date/end_date必填；原生主要列分别为NATIONAL_SAME/SUM_SAME/MAKE_INDEX/BASIC_CURRENCY_SAME，
  字段说明传入实际MCP schema，不假设输出统一成单一value列。
- 公共行情price在Wind请求中转换成close；公共turnover表示成交额，不能拿Wind原生turnover换手率替代。
  请求Wind不提供的量额/涨跌字段时先跳过该候选；多股快照跳过只支持单股的天软。
- holder_count固定Wind的股东户数；holder_data/holder_details固定天软的前十名股东合计/明细，
  不跨语义替代。资金流/两融必须日期窗口且起止相差少于60天，股东仅最新报告期，不带日期。
- 指数当前仅最新快照，日期字段不暴露；证券检索当前仅A股，不把股票结果当作基金或指数。
