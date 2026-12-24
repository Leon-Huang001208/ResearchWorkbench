**数据工具（DataHub Tools）**是 Research Workbench 的统一金融数据契约底座：**HTTP API**（`GET /api/research/data/tools`、`POST /api/research/data/tools/{tool_name}/execute`）、**入站 MCP**（`/mcp`）、**内部 DSH Agent**（`runtime/public-data.mjs` + `datahub-tools-schema.json`）与 **`./rwb data` CLI**（`app/cli/commands/data.py`）四条通道共用同一套 **10 个业务域共 48 个业务工具**契约（`rwb.business_directory.v1`）；另有 **10 个 `rwb_*` MCP 协议配套工具**用于入站 MCP 的只读材料发现、目录浏览、按需 Schema 查询、工具执行、快照读取、状态查询与取消。

来源表的“优先级”沿用 `priority` 字段，仅表示按来源 ID 排列的序号。实际选择取决于工具绑定、市场、参数和授权。

CLI 的 JSON 输出保留 `pagination_complete`、`provider_total` 和 `pages_fetched`。`false` 表示未确认取全，`null` 表示结果未提供该字段。`--limit` 只截取已有行，不会自动请求下一页。

按任务选择入口：

- **读取已授权冻结材料（MCP `rwb.read`）**。持有基础只读权限时，使用 `rwb_capabilities_list`、`rwb_datasets_list`、`rwb_dataset_read`、`rwb_source_read` 读取批准共享的数据行、清单或原文（不触发外部数据源调用）。操作见[连接 MCP 客户端并读取已授权资料](../../../outputs/research-web-architecture/guide-mcp.html)。
- **发起新的数据查询（四通道统一 48 工具）**。按 10 个业务域（Wind 核心 7 域 + 3 个扩展域）选择对应工具：
  - **HTTP API**：调用 `POST /api/research/data/tools/{tool_name}/execute` 提交查询，成功时读取 `query_id`、`dataset_id` 和 `rows`。
  - **MCP `/mcp`**：提交业务工具后保存返回的查询 `id`，再调用 `rwb_datahub_status(query_id=id)` 读取状态、分页与冻结快照，或用 `rwb_datahub_catalog` / `rwb_datahub_browse_domains` 查看来源目录和声明的可用状态，用 `rwb_datahub_cancel(query_id=id)` 取消在途查询。
  - **内部 DSH Agent（研究会话 / QA）**：研究运行时直接通过 `app/research_web/runtime/datahub-tools-schema.json`（由 `task_contracts.py::dsh_schema_document` 导出且不含 `$defs`/`anyOf`）读取 48 个工具的定义，仅注册本次会话 `enabledTools` 允许的子集。请求经 `POST /api/research/internal/data/business-query` 执行；带业务 `source` 字段的工具自动通过 `datahub_source` 区分目录路由覆盖。
  - **`./rwb data` CLI**：无需启动 Web 服务，在终端通过 `./rwb data domains|tools|describe|run|catalog` 进程内直接执行（快照写入隔离 `datahub_system/cli/` 作用域）。

所有历史重复壳工具、`qa_only`/`planned` 空壳工具及厂商前缀工具均已统一收口。每个业务工具的静态可用性（`available` 31 项、`credential_required` 17 项、`qa_only` 0 项、`planned` 0 项）由源码 `app/research_web/datahub/task_contracts.py` 与 `catalog.py` 自动派生。

`GET /api/research/data/tools` 返回静态业务目录。`./rwb data catalog --json` 不探测上游服务。MCP `tools/list` 只显示当前令牌可见的工具。仅已登记的 `rwb-weknora` 可同时申请 `rwb.read` 和 `rwb.data.configured`。实际取数还需要当前账号拥有相应来源权限，且上游服务可用。

## `stock_data` · 股票数据

状态：`available` · 按市场检索股票，查询港美股不复权日线和授权财报。分钟、复权、两融和龙虎榜等能力按具体工具与市场区分。（9 项 `available`，2 项 `credential_required`）。

| 工具 | 一句话用途 |
| --- | --- |
| `search_assets` | 按名称或代码检索沪深京、港美股票及指数，交易所与板块筛选仅限境内股票池，或按 asset_type='futures'/'options' 搜索期货与期权合约。 |
| `get_trading_calendar` | 查询境内已发布的交易日历。港美交易日历尚未核验。 |
| `get_stock_quote` | 获取北交所普通股标准报价（显式 `920xxx.BJ`）、港美股最近可得的收盘快照或沪深 A 股单只/批量截面快照与估值指标、按交易所/板块分页快照、分时分钟线（begin/end），或新浪原生报价与全市场分页快照。 |
| `get_stock_kline` | 获取沪深 A 股（支持 none/qfq/hfq）、北交所股票（显式 `920xxx.BJ`）、港股或美股历史日 K 线，及新浪/腾讯近端日线样本。 |
| `get_stock_profile` | 获取境内及港美上市公司档案。北交所仅支持显式 `920xxx.BJ` 的公司概况，经营要点限沪深。 |
| `get_stock_financials` | 获取 A 股、港股或美股财务报表、多期指标及东财沪深 A 股主要财务指标分页。 |
| `get_stock_holders_events` | 获取股东户数及历史变化、最新/历史前十大股东，以及停复牌、分红送转等公司事件。 |
| `get_stock_flow_margin` | 获取沪深个股资金流向（fund_flow）与融资融券（margin_trading），窗口少于 60 天。 |
| `get_stock_board` | 获取东财沪深 A 股指定交易日涨停池（limit_up_pool，必传 date，不能传 asset）或个股龙虎榜（billboard）。 |
| `get_stock_consensus` | 通过知丘获取卖方一致预期/盈利预测、券商评级变动、分析师档案、互动易问答与公司调研纪要。 |
| `get_stock_risk_metrics` | 获取股票波动率、回撤、Beta 等风险度量（需已配置供应商）。 |

### search_assets

```python
search_assets(
    request_id: str,
    query: str | None = None,
    asset_type: Literal['stock', 'index', 'futures', 'options', 'all'] = 'stock',
    market: Literal['CN', 'HK', 'US', 'ALL'] = 'CN',
    exchange: str | None = None,
    board: Optional[Literal['all', 'main', 'chinext', 'star', 'bse']] = None,
    underlying: str | None = None,
    limit: int | None = None,
) -> dict
```

按名称或代码检索沪深京、港美股票及指数，交易所与板块筛选仅限境内股票池，或按 asset_type='futures'/'options' 搜索期货与期权合约。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（search_assets）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | 证券代码或名称关键字。 |
| `asset_type` | `string` | 可选，默认 `'stock'` | `Literal['stock', 'index', 'futures', 'options', 'all']` | 资产类别：stock（股票）、index（指数）、futures（期货合约）、options（期权合约）或 all。 |
| `market` | `string` | 可选，默认 `'CN'` | `Literal['CN', 'HK', 'US', 'ALL']` | 默认 CN，港股 HK、美股 US，跨市场搜索传 ALL。 |
| `exchange` | `string \| null` | 可选，默认 `None` | `str \| None` | 交易所筛选：股票支持 ALL/SH/SZ/BJ，衍生品支持 CFFEX/SHFE/DCE/CZCE/INE/GFEX。 |
| `board` | `string \| null` | 可选，默认 `None` | `Optional[Literal['all', 'main', 'chinext', 'star', 'bse']]` | 股票板块筛选（all/main/chinext/star/bse）。 |
| `underlying` | `string \| null` | 可选，默认 `None` | `str \| None` | 衍生品标的品种代码。 |
| `limit` | `integer \| null` | 可选，默认 `None` | `int \| None` | `limit` 查询参数。 |

#### 返回字段（search_assets）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（search_assets）

```json
{
  "name": "search_assets",
  "arguments": {
    "request_id": "search-assets-001",
    "query": "贵州茅台",
    "asset_type": "stock"
  }
}
```

#### 底层已接入数据源（search_assets）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `akshare` | 免凭据（`available`） | 公开聚合库；上游口径与可用性可能变化。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `baostock` | 免凭据（`available`） | 原始日线、目录/日历及季度末盈利能力快照；不推定单季流量、归母口径或历史修订完整。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `eastmoney_market` | 免凭据（`available`） | 沪深北 A 股全市场报价、行业/概念板块、成分股、板块资金流与交易日历公开适配器。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 4 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 港美证券与指数目录，按市场和资产类型筛选 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 5 | `ext_global_commodity` | 免凭据（`available`） | 免密钥读取世界银行大宗商品价格、EIA/OPEC/USDA/CFTC 公开库存与供需指标。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 6 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 7 | `tushare` | 需配置凭据（`credential_required`，`api_key`） | 纯 HTTP 接入 Tushare Pro（`stock_basic` 境内在市 A 股目录）。 | 见冻结快照 `manifest.fields` | 未配置 Token 或积分不足时保持 fail-closed。 |

---

### get_trading_calendar

```python
get_trading_calendar(
    request_id: str,
    market: Literal['CN', 'HK', 'US'] = 'CN',
    start_date: str,
    end_date: str,
) -> dict
```

查询境内已发布的交易日历。港美交易日历尚未核验。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_trading_calendar）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `market` | `string` | 可选，默认 `'CN'` | `Literal['CN', 'HK', 'US']` | HK、US 目前返回 `overseas_calendar_unverified`（422）。 |
| `start_date` | `string` | 必填 | `str` | `start_date` 查询参数。 |
| `end_date` | `string` | 必填 | `str` | `end_date` 查询参数。 |

#### 返回字段（get_trading_calendar）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_trading_calendar）

```json
{
  "name": "get_trading_calendar",
  "arguments": {
    "request_id": "trading-cal-001",
    "market": "CN",
    "start_date": "2026-01-01",
    "end_date": "2026-01-31"
  }
}
```

#### 底层已接入数据源（get_trading_calendar）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `akshare` | 免凭据（`available`） | 公开聚合库；上游口径与可用性可能变化。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `baostock` | 免凭据（`available`） | 原始日线、目录/日历及季度末盈利能力快照；不推定单季流量、归母口径或历史修订完整。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `eastmoney_market` | 免凭据（`available`） | 沪深北 A 股全市场报价、行业/概念板块、成分股、板块资金流与交易日历公开适配器。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 4 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 5 | `tushare` | 需配置凭据（`credential_required`，`api_key`） | 纯 HTTP 接入 Tushare Pro（`trade_cal` 仅限 CN，固定 SSE 交易日历）。 | 见冻结快照 `manifest.fields` | 未配置 Token 或积分不足时保持 fail-closed。 |

---

### get_stock_quote

```python
get_stock_quote(
    request_id: str,
    assets: list[str] | None = None,
    windcode: str | None = None,
    indexes: str | list[str] | None = None,
    begin: str | None = None,
    end: str | None = None,
    exchange: Optional[Literal['ALL', 'SH', 'SZ', 'BJ']] = None,
    board: Optional[Literal['all', 'main', 'chinext', 'star', 'bse']] = None,
    page: int | None = None,
    fields: list[Literal['price', 'change_pct', 'volume', 'turnover', 'pe_ttm', 'pb', 'total_shares']] = ['price'],
    view: Literal['snapshot', 'sina_source', 'sina_market_page', 'tencent_overseas'] = 'snapshot',
    refresh: bool = False,
) -> dict
```

获取北交所普通股标准报价（显式 `920xxx.BJ`）、港美股最近可得的收盘快照或腾讯港美股批量行情（`view="tencent_overseas"`，1–50 只同市场 `.HK`/`.US`）、沪深 A 股单只/批量截面快照与估值指标、按交易所/板块分页快照、分时分钟线（begin/end），或新浪原生报价与全市场分页快照。 具体数据源与凭据约束见下方「底层已接入数据源」。

北交所股票请传完整代码，例如 `920185.BJ`。不从裸码推断市场，`899xxx.BJ` 指数不属于股票。

#### 输入参数（get_stock_quote）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `assets` | `array \| null` | 可选，默认 `None` | `list[str] \| None` | `snapshot` 最多 20 只同市场股票；`tencent_overseas` 支持 1–50 只同市场 `.HK`/`.US` 股票。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `indexes` | `string \| array \| null` | 可选，默认 `None` | `str \| list[str] \| None` | 截面指标列表（与 fields 等效）。 |
| `begin` | `string \| null` | 可选，默认 `None` | `str \| None` | 分时起始时间（传 begin/end 取分钟线）。 |
| `end` | `string \| null` | 可选，默认 `None` | `str \| None` | 分时结束时间。 |
| `exchange` | `string \| null` | 可选，默认 `None` | `Optional[Literal['ALL', 'SH', 'SZ', 'BJ']]` | `exchange` 查询参数。 |
| `board` | `string \| null` | 可选，默认 `None` | `Optional[Literal['all', 'main', 'chinext', 'star', 'bse']]` | `board` 查询参数。 |
| `page` | `integer \| null` | 可选，默认 `None` | `int \| None` | `page` 查询参数。 |
| `fields` | `array` | 可选，默认 `['price']` | `list[Literal['price', 'change_pct', 'volume', 'turnover', 'pe_ttm', 'pb', 'total_shares']]` | 仅 snapshot 可传，默认仅 price。 |
| `view` | `string` | 可选，默认 `'snapshot'` | `Literal['snapshot', 'sina_source', 'sina_market_page', 'tencent_overseas']` | snapshot=标准快照/交易所池；sina_source=单股新浪原生报价；sina_market_page=新浪沪深全市场分页快照；tencent_overseas=腾讯港美股批量行情快照（1–50 只 `.HK`/`.US`）。 |
| `refresh` | `boolean` | 可选，默认 `False` | `bool` | `refresh` 查询参数。 |

#### 返回字段（get_stock_quote）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_stock_quote）

```json
{
  "name": "get_stock_quote",
  "arguments": {
    "request_id": "stock-quote-001",
    "assets": [
      "600519.SH"
    ],
    "fields": [
      "price",
      "change_pct"
    ]
  }
}
```

#### 底层已接入数据源（get_stock_quote）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `akshare` | 免凭据（`available`） | 公开聚合库；上游口径与可用性可能变化。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `eastmoney_market` | 免凭据（`available`） | 沪深北 A 股全市场报价、行业/概念板块、成分股、板块资金流与交易日历公开适配器。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 港美个股最近可得收盘，非实时行情 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 4 | `ext_sina` | 免凭据（`available`） | 股票期货现货行情、黄金K线、基金估值、热点新闻 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 5 | `ext_tencent` | 免凭据（`available`） | 股票、指数快照、港美股批量行情快照、分时、复权K线 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 6 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 7 | `wind` | 需配置凭据（`credential_required`，`terminal`） | 专业终端；当前 DataHub 仅通过本机授权的 Wind Excel 会话读取 A 股数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_stock_kline

```python
get_stock_kline(
    request_id: str,
    asset: str | None = None,
    windcode: str | None = None,
    view: Literal['history', 'sina_recent', 'tencent_qfq_recent'] = 'history',
    start_date: str | None = None,
    begin_date: str | None = None,
    end_date: str | None = None,
    frequency: Literal['daily'] = 'daily',
    period: str | None = None,
    adjustment: Literal['none', 'qfq', 'hfq'] = 'none',
    price_source: Literal['auto', 'ext_gjresearch', 'global_indices', 'nasdaq', 'cboe'] = 'auto',
    aftime: Optional[Literal['0', '1']] = None,
    issusp: Optional[Literal['0', '1']] = None,
    afdate: str | None = None,
    count: int | None = None,
) -> dict
```

获取沪深 A 股（支持 none/qfq/hfq）、北交所股票（显式 `920xxx.BJ`）、港股或美股历史日 K 线，及新浪/腾讯近端日线样本。 具体数据源与凭据约束见下方「底层已接入数据源」。

北交所股票请传完整代码，例如 `920185.BJ`。不从裸码推断市场，`899xxx.BJ` 指数不属于股票。北交所复权方式、币种和成交量单位以来源声明为准，不能套用沪深日线口径。

#### 输入参数（get_stock_kline）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `asset` 查询参数。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `view` | `string` | 可选，默认 `'history'` | `Literal['history', 'sina_recent', 'tencent_qfq_recent']` | history=标准日期区间日线；sina_recent=新浪近端原生样本；tencent_qfq_recent=腾讯近端前复权原生样本。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | history 必填，YYYY-MM-DD。 |
| `begin_date` | `string \| null` | 可选，默认 `None` | `str \| None` | 兼容起始日，yyyyMMdd 或 YYYY-MM-DD。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | history 必填，YYYY-MM-DD。 |
| `frequency` | `string` | 可选，默认 `'daily'` | `Literal['daily']` | `frequency` 查询参数。 |
| `period` | `string \| null` | 可选，默认 `None` | `str \| None` | 周期代码，如 1/3/5/6/7/10/11/12。 |
| `adjustment` | `string` | 可选，默认 `'none'` | `Literal['none', 'qfq', 'hfq']` | 仅 history 使用：none 不复权 / qfq 前复权 / hfq 后复权。 |
| `price_source` | `string` | 可选，默认 `'auto'` | `Literal['auto', 'ext_gjresearch', 'global_indices', 'nasdaq', 'cboe']` | 港美股仅支持 history 不复权日线。自动按国金、腾讯顺序选源。指定来源不回退，nasdaq 和 cboe 仅限美股，经 OpenBB。 |
| `aftime` | `string \| null` | 可选，默认 `None` | `Optional[Literal['0', '1']]` | `aftime` 查询参数。 |
| `issusp` | `string \| null` | 可选，默认 `None` | `Optional[Literal['0', '1']]` | `issusp` 查询参数。 |
| `afdate` | `string \| null` | 可选，默认 `None` | `str \| None` | `afdate` 查询参数。 |
| `count` | `integer \| null` | 可选，默认 `None` | `int \| None` | 近端样本或条数限制。 |

#### 返回字段（get_stock_kline）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_stock_kline）

```json
{
  "name": "get_stock_kline",
  "arguments": {
    "request_id": "stock-kline-001",
    "asset": "600519.SH",
    "start_date": "2026-01-01",
    "end_date": "2026-01-31",
    "adjustment": "qfq"
  }
}
```

#### 底层已接入数据源（get_stock_kline）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `akshare` | 免凭据（`available`） | 公开聚合库；上游口径与可用性可能变化。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `baostock` | 免凭据（`available`） | 原始日线、目录/日历及季度末盈利能力快照；不推定单季流量、归母口径或历史修订完整。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `ext_finance_mcp` | 需配置凭据（`credential_required`，`api_key`） | 复用一份客户端令牌访问 Alpha派、岗底斯、DM、iFinD、财汇、携宁知丘、进门财经和通联；先查来源和原生工具参数，再查询数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 4 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 港美股不复权日线 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 5 | `ext_sina` | 免凭据（`available`） | 股票期货现货行情、黄金K线、基金估值、热点新闻 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 6 | `ext_tencent` | 免凭据（`available`） | 股票、指数快照、分时、复权K线 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 7 | `global_indices` | 免凭据 | 腾讯港美个股不复权日线 | 开高低收及成交量 | 报价延迟，成交量单位待核。 |
| 8 | `openbb` | 需配置独立解释器 | 可选 SDK，独立解释器子进程执行；提供美股日线、三表及财务比率。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 9 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 10 | `tushare` | 需配置凭据（`credential_required`，`api_key`） | 纯 HTTP 接入 Tushare Pro（`daily` 仅限沪深北 A 股不复权日线，adjust=none，成交量/成交额统一换算为股与人民币元）。 | 见冻结快照 `manifest.fields` | 仅提供不复权日线；未配置 Token 或积分不足时保持 fail-closed。 |
| 11 | `wind` | 需配置凭据（`credential_required`，`terminal`） | 专业终端；当前 DataHub 仅通过本机授权的 Wind Excel 会话读取 A 股数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_stock_profile

```python
get_stock_profile(
    request_id: str,
    asset: str | None = None,
    windcode: str | None = None,
    dataset: Literal['profile', 'operations'] = 'profile',
) -> dict
```

获取境内及港美上市公司档案。北交所仅支持显式 `920xxx.BJ` 的公司概况，经营要点限沪深。 具体数据源与凭据约束见下方「底层已接入数据源」。

北交所股票请传完整代码，例如 `920185.BJ`。不从裸码推断市场，`899xxx.BJ` 指数不属于股票。

#### 输入参数（get_stock_profile）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `asset` 查询参数。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `dataset` | `string` | 可选，默认 `'profile'` | `Literal['profile', 'operations']` | 港美股仅支持 profile，走国金。沪深可选东财 F10 概况与经营要点，北交所仅支持概况。 |

#### 返回字段（get_stock_profile）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_stock_profile）

```json
{
  "name": "get_stock_profile",
  "arguments": {
    "request_id": "stock-profile-001",
    "asset": "600519.SH",
    "dataset": "profile"
  }
}
```

#### 底层已接入数据源（get_stock_profile）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_eastmoney` | 免凭据（`available`） | 基金估值净值持仓、行情、财报、宏观发布、快讯、研报 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 港美上市公司基本资料 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_stock_financials

```python
get_stock_financials(
    request_id: str,
    asset: str | None = None,
    windcode: str | None = None,
    dataset: Literal['summary', 'income_statement', 'balance_sheet', 'profitability', 'cash_flow', 'ratios', 'financial_highlights', 'indicators'] = 'summary',
    periods: list[str] | int | None = None,
    period: Literal['annual', 'quarter'] = 'annual',
    statements: list[str] | None = None,
    page: int | None = None,
) -> dict
```

获取 A 股、港股或美股财务报表、多期指标及东财沪深 A 股主要财务指标分页。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_stock_financials）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `asset` 查询参数。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `dataset` | `string` | 可选，默认 `'summary'` | `Literal['summary', 'income_statement', 'balance_sheet', 'profitability', 'cash_flow', 'ratios', 'financial_highlights', 'indicators']` | financial_highlights 为东财沪深 A 股主要指标原生分页；indicators 为多期财务指标。 |
| `periods` | `array \| integer \| null` | 可选，默认 `None` | `list[str] \| int \| None` | 港美股传 1 至 20 的整数，financial_highlights 禁传。 |
| `period` | `string` | 可选，默认 `'annual'` | `Literal['annual', 'quarter']` | financial_highlights 禁传；美股默认 annual。 |
| `statements` | `array \| null` | 可选，默认 `None` | `list[str] \| None` | 港美股每次限一张表，仅 dataset=summary 时可显式传入。港股走国金，美股经 OpenBB 的 Nasdaq，建议明确指定 income_statement、balance_sheet、cash_flow 或 ratios。 |
| `page` | `integer \| null` | 可选，默认 `None` | `int \| None` | 仅 financial_highlights 可传，默认 1。 |

#### 返回字段（get_stock_financials）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_stock_financials）

```json
{
  "name": "get_stock_financials",
  "arguments": {
    "request_id": "stock-fin-001",
    "asset": "600519.SH",
    "dataset": "financial_highlights",
    "page": 1
  }
}
```

#### 底层已接入数据源（get_stock_financials）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `akshare` | 免凭据（`available`） | 公开聚合库；上游口径与可用性可能变化。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `baostock` | 免凭据（`available`） | 原始日线、目录/日历及季度末盈利能力快照；不推定单季流量、归母口径或历史修订完整。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `ext_eastmoney` | 免凭据（`available`） | 基金估值净值持仓、行情、财报、宏观发布、快讯、研报 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 4 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 港股三表和财务指标 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 5 | `ext_sec_edgar` | 免凭据（`available`） | 免密钥读取美国上市公司 10-K/10-Q/8-K 申报列表、XBRL 公司财务事实及 13F 机构持仓。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 6 | `openbb` | 需配置独立解释器 | 可选 SDK，独立解释器子进程执行；提供美股日线、三表及财务比率。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 7 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 8 | `tushare` | 需配置凭据（`credential_required`，`api_key`） | 纯 HTTP 接入 Tushare Pro（`fina_indicator` 沪深北 A 股财务摘要中的盈利指标）。 | 见冻结快照 `manifest.fields` | 仅提供财务指标摘要；未配置 Token 或积分不足时保持 fail-closed。 |
| 9 | `wind` | 需配置凭据（`credential_required`，`terminal`） | 专业终端；当前 DataHub 仅通过本机授权的 Wind Excel 会话读取 A 股数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_stock_holders_events

```python
get_stock_holders_events(
    request_id: str,
    asset: str | None = None,
    windcode: str | None = None,
    code: str | None = None,
    dataset: Literal['latest_count', 'count_history', 'latest_top10_summary', 'latest_top10_details', 'historical_top10_free_float', 'events'] = 'latest_top10_summary',
    page: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict
```

获取股东户数及历史变化、最新/历史前十大股东，以及停复牌、分红送转等公司事件。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_stock_holders_events）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `asset` 查询参数。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `code` | `string \| null` | 可选，默认 `None` | `str \| None` | `code` 查询参数。 |
| `dataset` | `string` | 可选，默认 `'latest_top10_summary'` | `Literal['latest_count', 'count_history', 'latest_top10_summary', 'latest_top10_details', 'historical_top10_free_float', 'events']` | 股东户数/前十大股东/历史前十大流通股东，或 events（停复牌与分红送转事件）。 |
| `page` | `integer \| null` | 可选，默认 `None` | `int \| None` | `page` 查询参数。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |

#### 返回字段（get_stock_holders_events）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_stock_holders_events）

```json
{
  "name": "get_stock_holders_events",
  "arguments": {
    "request_id": "stock-holders-001",
    "asset": "600519.SH",
    "dataset": "latest_top10_summary"
  }
}
```

#### 底层已接入数据源（get_stock_holders_events）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_eastmoney` | 免凭据（`available`） | 基金估值净值持仓、行情、财报、宏观发布、快讯、研报 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 3 | `wind` | 需配置凭据（`credential_required`，`terminal`） | 专业终端；当前 DataHub 仅通过本机授权的 Wind Excel 会话读取 A 股数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_stock_flow_margin

```python
get_stock_flow_margin(
    request_id: str,
    asset: str,
    dataset: Literal['fund_flow', 'margin_trading'] = 'fund_flow',
    start_date: str,
    end_date: str,
) -> dict
```

获取沪深个股资金流向（fund_flow）与融资融券（margin_trading），窗口少于 60 天。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_stock_flow_margin）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `asset` | `string` | 必填 | `str` | 带 .SH/.SZ/.BJ 后缀的沪深京股票代码。 |
| `dataset` | `string` | 可选，默认 `'fund_flow'` | `Literal['fund_flow', 'margin_trading']` | fund_flow=个股资金流向；margin_trading=融资融券。 |
| `start_date` | `string` | 必填 | `str` | `start_date` 查询参数。 |
| `end_date` | `string` | 必填 | `str` | `end_date` 查询参数。 |

#### 返回字段（get_stock_flow_margin）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_stock_flow_margin）

```json
{
  "name": "get_stock_flow_margin",
  "arguments": {
    "request_id": "stock-flow-001",
    "asset": "600519.SH",
    "dataset": "fund_flow",
    "start_date": "2026-01-01",
    "end_date": "2026-01-20"
  }
}
```

#### 底层已接入数据源（get_stock_flow_margin）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `akshare` | 免凭据（`available`） | 公开聚合库；上游口径与可用性可能变化。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 3 | `wind` | 需配置凭据（`credential_required`，`terminal`） | 专业终端；当前 DataHub 仅通过本机授权的 Wind Excel 会话读取 A 股数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_stock_board

```python
get_stock_board(
    request_id: str,
    dataset: Literal['limit_up_pool', 'broken_limit_pool', 'limit_down_pool', 'prev_limit_up_pool', 'daily_billboard', 'billboard'],
    date: str | None = None,
    asset: str | None = None,
    page: int = 1,
    page_size: int | None = None,
) -> dict
```

获取东财沪深 A 股指定交易日情绪池（`limit_up_pool` 涨停池、`broken_limit_pool` 炸板池、`limit_down_pool` 跌停池、`prev_limit_up_pool` 昨日涨停池、`daily_billboard` 当日全市场龙虎榜；必传 `date`，不能传 `asset`）或个股龙虎榜（`billboard`）。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_stock_board）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `dataset` | `string` | 必填 | `Literal['limit_up_pool', 'broken_limit_pool', 'limit_down_pool', 'prev_limit_up_pool', 'daily_billboard', 'billboard']` | 情绪池（涨停/炸板/跌停/昨涨停）、当日全市场龙虎榜（`daily_billboard`）或个股龙虎榜（`billboard`）。 |
| `date` | `string \| null` | 可选，默认 `None` | `str \| None` | 情绪池与 `daily_billboard` 必填，格式 YYYY-MM-DD。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `billboard` 必填，如 600519.SH。其余情绪池与 `daily_billboard` 不接受 `asset`。 |
| `page` | `integer` | 可选，默认 `1` | `int` | `billboard` 与 `daily_billboard` 分页页码。 |
| `page_size` | `integer \| null` | 可选，默认 `None` | `int \| None` | `daily_billboard` 分页大小（1–200，默认 100）。 |

#### 返回字段（get_stock_board）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_stock_board）

```json
{
  "name": "get_stock_board",
  "arguments": {
    "request_id": "stock-board-001",
    "dataset": "billboard",
    "asset": "600519.SH",
    "page": 1
  }
}
```

#### 底层已接入数据源（get_stock_board）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_eastmoney` | 免凭据（`available`） | 基金估值净值持仓、行情、财报、宏观发布、快讯、研报 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |

---

### get_stock_consensus

```python
get_stock_consensus(
    request_id: str,
    view: Literal['expect', 'rating', 'analyst', 'interaction', 'investor'] = 'expect',
    asset: str | None = None,
    query: str | None = None,
    brokers: str | None = None,
    analyst_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 20,
) -> dict
```

通过知丘获取卖方一致预期/盈利预测、券商评级变动、分析师档案、互动易问答与公司调研纪要。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_stock_consensus）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `view` | `string` | 可选，默认 `'expect'` | `Literal['expect', 'rating', 'analyst', 'interaction', 'investor']` | expect=卖方一致预期/盈利预测（asset 或未传 asset 时的 query 须为单个六位代码，可带 .SH、.SZ 或 .BJ，不支持港美股）；rating=评级与目标价变动；analyst=分析师档案；interaction=互动易问答；investor=调研纪要。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | 股票代码（如 600519.SH 或 600519）。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | 搜索关键字或分析师姓名。 |
| `brokers` | `string \| null` | 可选，默认 `None` | `str \| None` | 券商名称筛选。 |
| `analyst_id` | `string \| null` | 可选，默认 `None` | `str \| None` | 知丘分析师 ID。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `limit` | `integer` | 可选，默认 `20` | `int` | `limit` 查询参数。 |

#### 返回字段（get_stock_consensus）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_stock_consensus）

```json
{
  "name": "get_stock_consensus",
  "arguments": {
    "request_id": "stock-consensus-001",
    "view": "expect",
    "asset": "600519.SH"
  }
}
```

#### 底层已接入数据源（get_stock_consensus）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `zhiqiu_reports` | 需配置凭据（`credential_required`，`account`） | 已接入内外资卖方研报检索/详情/原版PDF/AI问答、一致盈利预测、企业知识图谱、产业链产品股、图表检索、晨会、概念日报、分析师覆盖及A/H公告与信用评级；多账号池轮动，不向模型暴露凭据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `zhiqiu_transcript` | 需配置凭据（`credential_required`，`account`） | 已接入智能会议纪要检索与结构化全文、投资者关系活动记录表（含PDF线索）、券商路演邀请及会议日历；共享知丘多账号池轮动。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 3 | `zhiqiu_wechat` | 需配置凭据（`credential_required`，`account`） | 已接入投研公众号检索与全文、财经快讯、财经新闻、重要舆情/负面排雷、事件预警、交易所互动易问答、焦点资讯及全站热搜；共享知丘多账号池轮动。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_stock_risk_metrics

```python
get_stock_risk_metrics(
    request_id: str,
    asset: str | None = None,
    windcode: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    question: str | None = None,
    lang: Literal['中文', 'English'] = '中文',
) -> dict
```

获取股票波动率、回撤、Beta 等风险度量（需已配置供应商）。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_stock_risk_metrics）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `asset` 查询参数。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `question` | `string \| null` | 可选，默认 `None` | `str \| None` | `question` 查询参数。 |
| `lang` | `string` | 可选，默认 `'中文'` | `Literal['中文', 'English']` | `lang` 查询参数。 |

#### 返回字段（get_stock_risk_metrics）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_stock_risk_metrics）

```json
{
  "name": "get_stock_risk_metrics",
  "arguments": {
    "request_id": "stock-risk-001",
    "asset": "600519.SH",
    "start_date": "2026-01-01",
    "end_date": "2026-03-01"
  }
}
```

#### 底层已接入数据源（get_stock_risk_metrics）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_finance_mcp` | 需配置凭据（`credential_required`，`api_key`） | 复用一份客户端令牌访问 Alpha派、岗底斯、DM、iFinD、财汇、携宁知丘、进门财经和通联；先查来源和原生工具参数，再查询数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

## `fund_data` · 基金数据

状态：`available` · 公募基金与场内 ETF 实时/分钟报价、历史净值与日 K 线，以及基金档案、分红拆分与定期持仓明细。（3 项 `available`，0 项 `credential_required`）。

| 工具 | 一句话用途 |
| --- | --- |
| `get_fund_quote` | 获取公募基金最新净值/估值快照或场内 ETF 分钟行情。 |
| `get_fund_kline` | 获取公募基金历史净值走势或场内 ETF 日/分钟 K 线。 |
| `get_fund_detail` | 获取公募基金基本档案/管理人/费率（profile）、历史净值（nav）、分红拆分（distributions）及定期重仓持仓（holdings）。 |

### get_fund_quote

```python
get_fund_quote(
    request_id: str,
    windcode: str | None = None,
    code: str | None = None,
    begin: str | None = None,
    end: str | None = None,
) -> dict
```

获取公募基金最新净值/估值快照或场内 ETF 分钟行情。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_fund_quote）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `code` | `string \| null` | 可选，默认 `None` | `str \| None` | `code` 查询参数。 |
| `begin` | `string \| null` | 可选，默认 `None` | `str \| None` | `begin` 查询参数。 |
| `end` | `string \| null` | 可选，默认 `None` | `str \| None` | `end` 查询参数。 |

#### 返回字段（get_fund_quote）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_fund_quote）

```json
{
  "name": "get_fund_quote",
  "arguments": {
    "request_id": "fund-quote-001",
    "code": "510300"
  }
}
```

#### 底层已接入数据源（get_fund_quote）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `eastmoney_fund` | 免凭据（`available`） | 净值、基本资料、分红与已披露持仓已完成按需适配。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_fund_kline

```python
get_fund_kline(
    request_id: str,
    windcode: str | None = None,
    code: str | None = None,
    begin_date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    period: str | None = None,
    count: int | None = None,
    aftime: Optional[Literal['0', '1']] = None,
    issusp: Optional[Literal['0', '1']] = None,
    afdate: str | None = None,
) -> dict
```

获取公募基金历史净值走势或场内 ETF 日/分钟 K 线。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_fund_kline）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `code` | `string \| null` | 可选，默认 `None` | `str \| None` | `code` 查询参数。 |
| `begin_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `begin_date` 查询参数。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `period` | `string \| null` | 可选，默认 `None` | `str \| None` | `period` 查询参数。 |
| `count` | `integer \| null` | 可选，默认 `None` | `int \| None` | `count` 查询参数。 |
| `aftime` | `string \| null` | 可选，默认 `None` | `Optional[Literal['0', '1']]` | `aftime` 查询参数。 |
| `issusp` | `string \| null` | 可选，默认 `None` | `Optional[Literal['0', '1']]` | `issusp` 查询参数。 |
| `afdate` | `string \| null` | 可选，默认 `None` | `str \| None` | `afdate` 查询参数。 |

#### 返回字段（get_fund_kline）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_fund_kline）

```json
{
  "name": "get_fund_kline",
  "arguments": {
    "request_id": "fund-kline-001",
    "code": "510300",
    "start_date": "2026-01-01",
    "end_date": "2026-01-31"
  }
}
```

#### 底层已接入数据源（get_fund_kline）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `akshare` | 免凭据（`available`） | 公开聚合库；上游口径与可用性可能变化。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `baostock` | 免凭据（`available`） | 原始日线、目录/日历及季度末盈利能力快照；不推定单季流量、归母口径或历史修订完整。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `eastmoney_fund` | 免凭据（`available`） | 净值、基本资料、分红与已披露持仓已完成按需适配。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 4 | `ext_finance_mcp` | 需配置凭据（`credential_required`，`api_key`） | 复用一份客户端令牌访问 Alpha派、岗底斯、DM、iFinD、财汇、携宁知丘、进门财经和通联；先查来源和原生工具参数，再查询数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 5 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 6 | `tushare` | 需配置凭据（`credential_required`，`api_key`） | 本工具不可用。共享的 `market_bars` 仅支持沪深北 A 股不复权日线。 | 见冻结快照 `manifest.fields` | 非 A 股股票或未配置 Token 时保持 fail-closed。 |
| 7 | `wind` | 需配置凭据（`credential_required`，`terminal`） | 专业终端；当前 DataHub 仅通过本机授权的 Wind Excel 会话读取 A 股数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_fund_detail

```python
get_fund_detail(
    request_id: str,
    code: str | None = None,
    asset: str | None = None,
    windcode: str | None = None,
    dataset: Literal['profile', 'nav', 'distributions', 'holdings'] = 'profile',
    start_date: str | None = None,
    end_date: str | None = None,
    year: int | None = None,
    limit: int = 30,
) -> dict
```

获取公募基金基本档案/管理人/费率（profile）、历史净值（nav）、分红拆分（distributions）及定期重仓持仓（holdings）。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_fund_detail）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `code` | `string \| null` | 可选，默认 `None` | `str \| None` | `code` 查询参数。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | 支持 510300.SH/000001.OF。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `dataset` | `string` | 可选，默认 `'profile'` | `Literal['profile', 'nav', 'distributions', 'holdings']` | profile=基金档案/管理人/费率；nav=历史净值；distributions=分红拆分；holdings=定期重仓持仓。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `year` | `integer \| null` | 可选，默认 `None` | `int \| None` | `year` 查询参数。 |
| `limit` | `integer` | 可选，默认 `30` | `int` | `limit` 查询参数。 |

#### 返回字段（get_fund_detail）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_fund_detail）

```json
{
  "name": "get_fund_detail",
  "arguments": {
    "request_id": "fund-detail-001",
    "code": "510300",
    "dataset": "holdings"
  }
}
```

#### 底层已接入数据源（get_fund_detail）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `eastmoney_fund` | 免凭据（`available`） | 净值、基本资料、分红与已披露持仓已完成按需适配。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |

---

## `index_data` · 指数与板块数据

状态：`available` · 境内指数、板块、行业分类及部分境外指数行情。可映射港指支持国金成分和调整区间，暂无权重。仅有目录身份的指数不保证提供行情。（4 项 `available`，1 项 `credential_required`）。

| 工具 | 一句话用途 |
| --- | --- |
| `get_index_quote` | 获取沪深/全球单个指数最新快照、沪深指数分时（begin/end），或 core-v1/terminal-v2/global-v1 指数看板集合。 |
| `get_index_kline` | 获取单个沪深指数或全球指数不复权历史日 K 线。 |
| `get_index_profile` | 获取指数档案、东财行业/概念板块列表（boards）、板块成分股（members）及板块资金流向（flows）。 |
| `get_index_constituents` | 分页查询指数成分、事后还原或单独的 ETF 持仓参考。 |
| `get_industry_classification` | 获取采用新浪分类的沪深行业分组原生列表。 |

### get_index_quote

```python
get_index_quote(
    request_id: str,
    index: str | None = None,
    windcode: str | None = None,
    assets: list[str] | None = None,
    index_set: Optional[Literal['core-v1', 'terminal-v2', 'global-v1']] = None,
    begin: str | None = None,
    end: str | None = None,
    fields: list[str] | None = None,
    indexes: str | list[str] | None = None,
    refresh: bool = False,
) -> dict
```

获取沪深/全球单个指数最新快照、沪深指数分时（begin/end），或 core-v1/terminal-v2/global-v1 指数看板集合。 具体数据源与凭据约束见下方「底层已接入数据源」。

在 HTTP 请求的 `scope=market` 下，指数看板集合和 `HSI`、`DJI`、`SP500` 等 `global-v1` 单指数普通报价默认只读缓存。缺少快照时返回 `not_loaded`。要重新取数，请设置 `refresh=true`。HTTP 重试时省略或更换顶层 `call_id`，MCP 重试时更换 `request_id`，避免复用上次结果。指定 `fields` 或 `indexes` 的指标查询不适用上述单指数报价缓存规则。

#### 输入参数（get_index_quote）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `index` | `string \| null` | 可选，默认 `None` | `str \| None` | 沪深指数或全球代码（如 HSI、SP500）。目录代码 .HI/.GI 按单个指数提交，受来源实际映射及授权限制。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `assets` | `array \| null` | 可选，默认 `None` | `list[str] \| None` | `assets` 查询参数。 |
| `index_set` | `string \| null` | 可选，默认 `None` | `Optional[Literal['core-v1', 'terminal-v2', 'global-v1']]` | 批量指数看板集合（core-v1/terminal-v2/global-v1）。 |
| `begin` | `string \| null` | 可选，默认 `None` | `str \| None` | 传 begin/end 时取沪深指数分时。 |
| `end` | `string \| null` | 可选，默认 `None` | `str \| None` | `end` 查询参数。 |
| `fields` | `array \| null` | 可选，默认 `None` | `list[str] \| None` | `fields` 查询参数。 |
| `indexes` | `string \| array \| null` | 可选，默认 `None` | `str \| list[str] \| None` | `indexes` 查询参数。 |
| `refresh` | `boolean` | 可选，默认 `False` | `bool` | 工具参数或 HTTP 执行请求顶层任一处为 `true` 即请求刷新，仍需来源授权。 |

#### 返回字段（get_index_quote）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_index_quote）

```json
{
  "name": "get_index_quote",
  "arguments": {
    "request_id": "index-quote-001",
    "index": "000300.SH"
  }
}
```

#### 底层已接入数据源（get_index_quote）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `eastmoney_market` | 免凭据（`available`） | 沪深北 A 股全市场报价、行业/概念板块、成分股、板块资金流与交易日历公开适配器。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 香港指数报价，按映射核实日期 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 3 | `global_indices` | 免凭据（`available`） | 腾讯财经公开九大全球市场价格指数报价与不复权日线适配器。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 4 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 5 | `wind` | 需配置凭据（`credential_required`，`terminal`） | 专业终端；当前 DataHub 仅通过本机授权的 Wind Excel 会话读取 A 股数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_index_kline

```python
get_index_kline(
    request_id: str,
    index: str | None = None,
    windcode: str | None = None,
    start_date: str | None = None,
    begin_date: str | None = None,
    end_date: str | None = None,
    period: str | None = None,
    count: int | None = None,
    aftime: Optional[Literal['0', '1']] = None,
    issusp: Optional[Literal['0', '1']] = None,
    afdate: str | None = None,
    frequency: Literal['daily'] = 'daily',
    adjustment: Literal['none'] = 'none',
) -> dict
```

获取单个沪深指数或全球指数不复权历史日 K 线。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_index_kline）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `index` | `string \| null` | 可选，默认 `None` | `str \| None` | 沪深指数或全球代码（如 HSI、SP500）。目录代码 .HI/.GI 按单个指数提交，受来源实际映射及授权限制。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `begin_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `begin_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `period` | `string \| null` | 可选，默认 `None` | `str \| None` | `period` 查询参数。 |
| `count` | `integer \| null` | 可选，默认 `None` | `int \| None` | `count` 查询参数。 |
| `aftime` | `string \| null` | 可选，默认 `None` | `Optional[Literal['0', '1']]` | `aftime` 查询参数。 |
| `issusp` | `string \| null` | 可选，默认 `None` | `Optional[Literal['0', '1']]` | `issusp` 查询参数。 |
| `afdate` | `string \| null` | 可选，默认 `None` | `str \| None` | `afdate` 查询参数。 |
| `frequency` | `string` | 可选，默认 `'daily'` | `Literal['daily']` | `frequency` 查询参数。 |
| `adjustment` | `string` | 可选，默认 `'none'` | `Literal['none']` | `adjustment` 查询参数。 |

#### 返回字段（get_index_kline）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_index_kline）

```json
{
  "name": "get_index_kline",
  "arguments": {
    "request_id": "index-kline-001",
    "index": "000300.SH",
    "start_date": "2026-01-01",
    "end_date": "2026-01-31"
  }
}
```

#### 底层已接入数据源（get_index_kline）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `akshare` | 免凭据（`available`） | 公开聚合库；上游口径与可用性可能变化。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `baostock` | 免凭据（`available`） | 原始日线、目录/日历及季度末盈利能力快照；不推定单季流量、归母口径或历史修订完整。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `ext_finance_mcp` | 需配置凭据（`credential_required`，`api_key`） | 复用一份客户端令牌访问 Alpha派、岗底斯、DM、iFinD、财汇、携宁知丘、进门财经和通联；先查来源和原生工具参数，再查询数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 4 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 香港指数日线，受代码映射限制 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 5 | `global_indices` | 免凭据（`available`） | 腾讯财经公开九大全球市场价格指数报价与不复权日线适配器。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 6 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 7 | `tushare` | 需配置凭据（`credential_required`，`api_key`） | 本工具不可用。共享的 `market_bars` 仅支持沪深北 A 股不复权日线。 | 见冻结快照 `manifest.fields` | 非 A 股股票或未配置 Token 时保持 fail-closed。 |
| 8 | `wind` | 需配置凭据（`credential_required`，`terminal`） | 专业终端；当前 DataHub 仅通过本机授权的 Wind Excel 会话读取 A 股数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_index_profile

```python
get_index_profile(
    request_id: str,
    dataset: Optional[Literal['boards', 'members', 'flows', 'basicinfo', 'technicals']] = None,
    index: str | None = None,
    windcode: str | None = None,
    kind: Optional[Literal['industry', 'concept']] = None,
    period: Optional[Literal['today', '5d', '10d']] = None,
    board_id: str | None = None,
) -> dict
```

获取指数档案、东财行业/概念板块列表（boards）、板块成分股（members）及板块资金流向（flows）。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_index_profile）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `dataset` | `string \| null` | 可选，默认 `None` | `Optional[Literal['boards', 'members', 'flows', 'basicinfo', 'technicals']]` | boards=行业/概念板块列表；members=板块成分股；flows=板块资金流；basicinfo=指数档案；technicals=指数技术指标。 |
| `index` | `string \| null` | 可选，默认 `None` | `str \| None` | 沪深指数或全球代码（如 HSI、SP500）。目录代码 .HI/.GI 按单个指数提交，受来源实际映射及授权限制。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `kind` | `string \| null` | 可选，默认 `None` | `Optional[Literal['industry', 'concept']]` | `kind` 查询参数。 |
| `period` | `string \| null` | 可选，默认 `None` | `Optional[Literal['today', '5d', '10d']]` | `period` 查询参数。 |
| `board_id` | `string \| null` | 可选，默认 `None` | `str \| None` | `board_id` 查询参数。 |

#### 返回字段（get_index_profile）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_index_profile）

```json
{
  "name": "get_index_profile",
  "arguments": {
    "request_id": "index-profile-001",
    "dataset": "boards",
    "kind": "industry"
  }
}
```

#### 底层已接入数据源（get_index_profile）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `eastmoney_market` | 免凭据（`available`） | 沪深北 A 股全市场报价、行业/概念板块、成分股、板块资金流与交易日历公开适配器。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 香港指数档案，受目录覆盖限制 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_index_constituents

```python
get_index_constituents(request_id: str, index: str, as_of: str | None = None, view: Literal['members', 'weights', 'changes', 'retrospective', 'etf_reference'] = 'members', fund: Literal['SPY', 'IVV', 'VOO', 'QQQ', 'DIA', 'IWM'] | None = None, page: int = 1, page_size: int = 100) -> dict
```

按指数身份分页查成分。东财板块继续使用 `get_index_profile(dataset="members", board_id=...)`。国金仅对恒生指数、国企指数、恒生科技指数和恒生综合指数提供 `retrospective` 事后还原。成分生效日不能证明当时已经公开。

#### 输入参数（get_index_constituents）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 同键同参 | 请求标识 |
| `index` | `string` | 必填 | 指数代码 | 例如 HSI |
| `as_of` | `string \| null` | 可选 | YYYY-MM-DD | 仅 `retrospective` 接受且必填，范围为 2024-12-06 至香港昨日。其他视图请省略。禁止将事后还原用于时点回测 |
| `page` | `integer` | 1 | 1–9999 | 国金港股成分超过末页返回 `empty`，保留总数且 `has_more=false`。原始记录达到 3000 条或分页不完整时报错。 |
| `page_size` | `integer` | 100 | 1–500 | 每页行数 |
| `view` | `string` | 默认 `'members'` | `members`、`changes`、`weights`、`retrospective`、`etf_reference` | 当前成分、调整区间、事后还原或基金参考。国金拒绝 weights |
| `fund` | `string \| null` | 可选 | SPY、IVV、VOO、QQQ、DIA、IWM | 仅 etf_reference 必填。SP500 或 SPX.GI 配前三只之一，NDX.GI 配 QQQ，DJI 或 DJI.GI 配 DIA，RUT.GI 配 IWM |

#### 返回字段（get_index_constituents）

| 字段 | 类型 | 单位 | 说明 |
| --- | --- | --- | --- |
| `rows` | `array` | 来源单位 | 成分标识、纳入与退出日期、当前状态。weight 为空，禁止推算。基金参考仅列前十项，fund_weight 为小数比例，持仓日未知。 |
| `pagination_complete` | `boolean` | 无 | 核对剩余分页后再计算覆盖率。 |
| `limitations` | `array` | 无 | 数据范围、历史时点及权限限制。 |

#### 调用示例（get_index_constituents）

```json
{"name":"get_index_constituents","arguments":{"request_id":"hsi-members-1","index":"HSI","page":1,"page_size":20}}
```

#### 底层已接入数据源（get_index_constituents）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_gjresearch` | 国金授权 | 香港指数 | `hk_eq_idx_index_constituent` | 不保证历史权重及 PIT，未覆盖指数保留缺口。 |
| 1 | `openbb` | 独立 SDK | 美股 ETF 参考 | `holding_symbol`、`holding_name`、`fund_weight` | Nasdaq 前十持仓，无指数权重或自动替代。 |

---

### get_industry_classification

```python
get_industry_classification(
    request_id: str,
) -> dict
```

获取采用新浪分类的沪深行业分组原生列表。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_industry_classification）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |

#### 返回字段（get_industry_classification）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_industry_classification）

```json
{
  "name": "get_industry_classification",
  "arguments": {
    "request_id": "industry-cls-001"
  }
}
```

#### 底层已接入数据源（get_industry_classification）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_sina` | 免凭据（`available`） | 股票期货现货行情、黄金K线、基金估值、热点新闻 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |

---

## `bond_data` · 债券数据

状态：`available` · 债券行情日线与估值、债券基本档案，以及发债主体资料与主体财务数据。（1 项 `available`，2 项 `credential_required`）。

| 工具 | 一句话用途 |
| --- | --- |
| `get_bond_market_data` | 获取可转债/国债行情日线（公开可用）及债券行情与估值数据。 |
| `get_bond_basicinfo` | 获取债券基本档案、票面利率与到期条款（需已配置债券供应商）。 |
| `get_bond_issuer_financials` | 获取发债主体基本资料（bond_issuer_info）与主体财务数据（bond_financial_data）。 |

### get_bond_market_data

```python
get_bond_market_data(
    request_id: str,
    question: str | None = None,
    lang: Literal['中文', 'English'] = '中文',
    windcode: str | None = None,
    asset: str | None = None,
    code: str | None = None,
    dataset: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    periods: list[str] | None = None,
    statements: list[str] | None = None,
) -> dict
```

获取可转债/国债行情日线（公开可用）及债券行情与估值数据。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_bond_market_data）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `question` | `string \| null` | 可选，默认 `None` | `str \| None` | `question` 查询参数。 |
| `lang` | `string` | 可选，默认 `'中文'` | `Literal['中文', 'English']` | `lang` 查询参数。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `asset` 查询参数。 |
| `code` | `string \| null` | 可选，默认 `None` | `str \| None` | `code` 查询参数。 |
| `dataset` | `string \| null` | 可选，默认 `None` | `str \| None` | `dataset` 查询参数。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `periods` | `array \| null` | 可选，默认 `None` | `list[str] \| None` | `periods` 查询参数。 |
| `statements` | `array \| null` | 可选，默认 `None` | `list[str] \| None` | `statements` 查询参数。 |

#### 返回字段（get_bond_market_data）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_bond_market_data）

```json
{
  "name": "get_bond_market_data",
  "arguments": {
    "request_id": "bond-mkt-001",
    "asset": "113050.SH",
    "start_date": "2026-01-01",
    "end_date": "2026-01-31"
  }
}
```

#### 底层已接入数据源（get_bond_market_data）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `akshare` | 免凭据（`available`） | 公开聚合库；上游口径与可用性可能变化。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `baostock` | 免凭据（`available`） | 原始日线、目录/日历及季度末盈利能力快照；不推定单季流量、归母口径或历史修订完整。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `ext_finance_mcp` | 需配置凭据（`credential_required`，`api_key`） | 复用一份客户端令牌访问 Alpha派、岗底斯、DM、iFinD、财汇、携宁知丘、进门财经和通联；先查来源和原生工具参数，再查询数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 4 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 通过 Streamable HTTP MCP 访问港股、中债与可转债、期货与期权衍生品、财联社历史新闻、国内研报全文及外资研报摘要。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 5 | `global_indices` | 免凭据（`available`） | 腾讯财经公开九大全球市场价格指数报价与不复权日线适配器。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 6 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 7 | `tushare` | 需配置凭据（`credential_required`，`api_key`） | 本工具不可用。共享的 `market_bars` 仅支持沪深北 A 股不复权日线。 | 见冻结快照 `manifest.fields` | 非 A 股股票或未配置 Token 时保持 fail-closed。 |
| 8 | `wind` | 需配置凭据（`credential_required`，`terminal`） | 专业终端；当前 DataHub 仅通过本机授权的 Wind Excel 会话读取 A 股数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_bond_basicinfo

```python
get_bond_basicinfo(
    request_id: str,
    question: str | None = None,
    lang: Literal['中文', 'English'] = '中文',
    windcode: str | None = None,
    asset: str | None = None,
    code: str | None = None,
    dataset: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    periods: list[str] | None = None,
    statements: list[str] | None = None,
) -> dict
```

获取债券基本档案、票面利率与到期条款（需已配置债券供应商）。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_bond_basicinfo）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `question` | `string \| null` | 可选，默认 `None` | `str \| None` | `question` 查询参数。 |
| `lang` | `string` | 可选，默认 `'中文'` | `Literal['中文', 'English']` | `lang` 查询参数。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `asset` 查询参数。 |
| `code` | `string \| null` | 可选，默认 `None` | `str \| None` | `code` 查询参数。 |
| `dataset` | `string \| null` | 可选，默认 `None` | `str \| None` | `dataset` 查询参数。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `periods` | `array \| null` | 可选，默认 `None` | `list[str] \| None` | `periods` 查询参数。 |
| `statements` | `array \| null` | 可选，默认 `None` | `list[str] \| None` | `statements` 查询参数。 |

#### 返回字段（get_bond_basicinfo）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_bond_basicinfo）

```json
{
  "name": "get_bond_basicinfo",
  "arguments": {
    "request_id": "bond-info-001",
    "asset": "113050.SH"
  }
}
```

#### 底层已接入数据源（get_bond_basicinfo）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_finance_mcp` | 需配置凭据（`credential_required`，`api_key`） | 复用一份客户端令牌访问 Alpha派、岗底斯、DM、iFinD、财汇、携宁知丘、进门财经和通联；先查来源和原生工具参数，再查询数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 通过 Streamable HTTP MCP 访问港股、中债与可转债、期货与期权衍生品、财联社历史新闻、国内研报全文及外资研报摘要。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_bond_issuer_financials

```python
get_bond_issuer_financials(
    request_id: str,
    asset: str | None = None,
    windcode: str | None = None,
    code: str | None = None,
    dataset: Literal['bond_issuer_info', 'bond_financial_data'] = 'bond_issuer_info',
    start_date: str | None = None,
    end_date: str | None = None,
    question: str | None = None,
    lang: Literal['中文', 'English'] = '中文',
) -> dict
```

获取发债主体基本资料（bond_issuer_info）与主体财务数据（bond_financial_data）。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_bond_issuer_financials）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `asset` 查询参数。 |
| `windcode` | `string \| null` | 可选，默认 `None` | `str \| None` | `windcode` 查询参数。 |
| `code` | `string \| null` | 可选，默认 `None` | `str \| None` | `code` 查询参数。 |
| `dataset` | `string` | 可选，默认 `'bond_issuer_info'` | `Literal['bond_issuer_info', 'bond_financial_data']` | bond_issuer_info=发债主体基本资料；bond_financial_data=发债主体财务数据。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `question` | `string \| null` | 可选，默认 `None` | `str \| None` | `question` 查询参数。 |
| `lang` | `string` | 可选，默认 `'中文'` | `Literal['中文', 'English']` | `lang` 查询参数。 |

#### 返回字段（get_bond_issuer_financials）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_bond_issuer_financials）

```json
{
  "name": "get_bond_issuer_financials",
  "arguments": {
    "request_id": "bond-issuer-001",
    "asset": "113050.SH",
    "dataset": "bond_issuer_info"
  }
}
```

#### 底层已接入数据源（get_bond_issuer_financials）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_finance_mcp` | 需配置凭据（`credential_required`，`api_key`） | 复用一份客户端令牌访问 Alpha派、岗底斯、DM、iFinD、财汇、携宁知丘、进门财经和通联；先查来源和原生工具参数，再查询数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 通过 Streamable HTTP MCP 访问港股、中债与可转债、期货与期权衍生品、财联社历史新闻、国内研报全文及外资研报摘要。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

## `financial_docs` · 公告、资讯与研报

状态：`available` · 上市公司公告与披露正文、财经电报与个股关联资讯、情报雷达与事件日报、卖方研报检索与原版 PDF/DocQA 精读、业绩会/路演纪要及投研公众号文章。（4 项 `available`，3 项 `credential_required`）。

| 工具 | 一句话用途 |
| --- | --- |
| `search_announcements` | 统一检索上市公司公告与披露正文：东财 disclosure_list 按 asset 和 page 查询，不可同时传 query、start_date 或 end_date。仅传关键词走知丘。知丘公告仅支持沪深 A 股代码，也可切换岗底斯公告。 |
| `get_financial_news` | 获取实时财经电报与快讯、传 asset 读取个股关联资讯（Golddata），或切换知丘重要新闻与负面舆情筛选。显式选择中国证券网可查本地历史新闻或快讯。 |
| `get_intel_feed` | 读取 Golddata 情报雷达/事件/快讯流，以及知丘重要事件、早报、题材日报与市场热搜。 |
| `search_research_reports` | 检索卖方研究报告：默认走知丘 184 家券商研报库（返回原版 PDF 编号），也支持岗底斯内资研报。 |
| `read_research_report` | 精读研报：支持知丘正文详情、原版 PDF 下载、DocQA 智能问答与图表抽取，以及国金研报全文/外资摘要。 |
| `get_earnings_transcript` | 获取上市公司业绩会/路演调研纪要与会议日历：A 股与关键词走知丘。港美股 meeting 未传 report_id 时默认尝试公开页面摘录。公开路径只接受 asset 和 limit，不能传关键词、起止日或 report_id。关键词与起止日检索请用 source=zhiqiu。conf_calendar 仅支持 start_date 和 limit 作为查询条件。 |
| `search_wechat_articles` | 通过知丘检索并读取投研公众号文章正文、每日精选、财经自动快讯及重要新闻。 |

### search_announcements

```python
search_announcements(
    request_id: str,
    view: Literal['disclosure_list', 'disclosure_body', 'zhiqiu', 'gangtise'] = 'disclosure_list',
    asset: str | None = None,
    query: str | None = None,
    page: int | None = None,
    article_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    offset: int = 0,
    limit: int = 20,
) -> dict
```

统一检索上市公司公告与披露正文：东财 disclosure_list 按 asset 和 page 查询，不可同时传 query、start_date 或 end_date。仅传关键词走知丘。知丘公告仅支持沪深 A 股代码，也可切换岗底斯公告。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（search_announcements）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `view` | `string` | 可选，默认 `'disclosure_list'` | `Literal['disclosure_list', 'disclosure_body', 'zhiqiu', 'gangtise']` | disclosure_list 按股票分页时不支持关键词或日期，仅传关键词走知丘。disclosure_body=东财正文。zhiqiu=知丘公告，代码限沪深 A 股。gangtise=岗底斯公告。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | 沪深 A 股代码，如 600519.SH。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | 公告标题或关键词。 |
| `page` | `integer \| null` | 可选，默认 `None` | `int \| None` | `page` 查询参数。 |
| `article_id` | `string \| null` | 可选，默认 `None` | `str \| None` | 东财公告编号（传此项自动读取正文）。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `offset` | `integer` | 可选，默认 `0` | `int` | `offset` 查询参数。 |
| `limit` | `integer` | 可选，默认 `20` | `int` | `limit` 查询参数。 |

#### 返回字段（search_announcements）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（search_announcements）

```json
{
  "name": "search_announcements",
  "arguments": {
    "request_id": "search-ann-001",
    "asset": "600519.SH",
    "view": "disclosure_list",
    "page": 1
  }
}
```

#### 底层已接入数据源（search_announcements）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_eastmoney` | 免凭据（`available`） | 基金估值净值持仓、行情、财报、宏观发布、快讯、研报 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `ext_finance_mcp` | 需配置凭据（`credential_required`，`api_key`） | 复用一份客户端令牌访问 Alpha派、岗底斯、DM、iFinD、财汇、携宁知丘、进门财经和通联；先查来源和原生工具参数，再查询数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 3 | `zhiqiu_reports` | 需配置凭据（`credential_required`，`account`） | 已接入内外资卖方研报检索/详情/原版PDF/AI问答、一致盈利预测、企业知识图谱、产业链产品股、图表检索、晨会、概念日报、分析师覆盖及A/H公告与信用评级；多账号池轮动，不向模型暴露凭据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_financial_news

```python
get_financial_news(
    request_id: str,
    query: str | None = None,
    asset: str | None = None,
    channel: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    content_type: Literal['all', 'news', 'flash'] = 'all',
    source: Literal['auto', 'zhiqiu', 'golddata', 'cnstock'] = 'auto',
    negative_only: bool = False,
    top_k: int | None = None,
    limit: int = 30,
) -> dict
```

获取实时财经电报与快讯、传 asset 读取个股关联资讯（Golddata），或切换知丘重要新闻与负面舆情筛选。显式选择中国证券网可查本地历史新闻或快讯。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_financial_news）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | `query` 查询参数。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | 中国证券网按沪深 A 股六位代码匹配标题和正文，其他来源走 Golddata。 |
| `channel` | `string \| null` | 可选 | 1 至 64 字 | 中国证券网归档频道全名，例如公司。 |
| `start_date` | `string \| null` | 可选 | YYYY-MM-DD 或 YYYYMMDD | 中国证券网归档起始日，含当日。 |
| `end_date` | `string \| null` | 可选 | YYYY-MM-DD 或 YYYYMMDD | 中国证券网归档截止日，含当日。 |
| `content_type` | `string` | 可选，默认 `'all'` | `Literal['all', 'news', 'flash']` | 中国证券网默认合并新闻和快讯，按时间倒序取前 N 条。news 仅新闻，flash 仅快讯。可叠加频道筛选。 |
| `source` | `string` | 可选，默认 `'auto'` | `Literal['auto', 'zhiqiu', 'golddata', 'cnstock']` | auto=公开快讯/个股资讯自动路由；zhiqiu=知丘重要新闻/舆情；golddata=个股资讯。中国证券网仅显式选源，无法与负面筛选组合。 |
| `negative_only` | `boolean` | 可选，默认 `False` | `bool` | 仅筛选负面舆情（路由至知丘）。 |
| `top_k` | `integer \| null` | 可选，默认 `None` | `int \| None` | `top_k` 查询参数。 |
| `limit` | `integer` | 可选，默认 `30` | `int` | 返回条数（1–100）。 |

#### 返回字段（get_financial_news）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |
| `content_type` | `string` | 中国证券网 | 每条为 `news` 或 `flash`，快讯包含快讯、快讯·公司和盯盘频道。 |
| `channel` / `title` / `content` / `source_url` / `body_coverage` | `string` | 中国证券网 | 频道、标题、内容、原文链接和全文或预览标记。 |
| `published_at` / `publication_label` / `ingested_at` / `date_basis` | `string 或 null` | 上海日期 | 缺少绝对发布时间时保留原标签，使用入库时间筛选。 |
| `provider_metadata` | `object` | 中国证券网 | 采集状态、最近成功和尝试时间。结果为空只表示本地无匹配。 |

#### 调用示例（get_financial_news）

```json
{
  "name": "get_financial_news",
  "arguments": {
    "request_id": "fin-news-001",
    "source": "cnstock",
    "content_type": "news",
    "channel": "公司",
    "limit": 20
  }
}
```

#### 底层已接入数据源（get_financial_news）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `cls` | 免凭据（`available`） | 财联社公开电报。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `ext_fed_text` | 免凭据（`available`） | 免密钥读取美联储 FOMC 声明、会议纪要、官员演讲及欧央行新闻稿 RSS/HTML。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 通过 Streamable HTTP MCP 访问港股、中债与可转债、期货与期权衍生品、财联社历史新闻、国内研报全文及外资研报摘要。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 4 | `ext_golddata` | 免凭据（`available`） | 按沪深 A 股代码查询当前关联资讯 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 5 | `ext_rss_feeds` | 免凭据（`available`） | 收编受白名单 HTTPS 主机约束的公开财经/央行 RSS 订阅流至 DataHub。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 6 | `zhiqiu_wechat` | 需配置凭据（`credential_required`，`account`） | 已接入投研公众号检索与全文、财经快讯、财经新闻、重要舆情/负面排雷、事件预警、交易所互动易问答、焦点资讯及全站热搜；共享知丘多账号池轮动。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 7 | `cnstock` | 免凭据，需本机归档 | 中国证券网历史新闻与快讯 | 类型、频道、标题、正文或摘要、时间及链接 | 仅显式选源，非实时，允许空结果。 |

---

### get_intel_feed

```python
get_intel_feed(
    request_id: str,
    feed: Literal['overview', 'story_focus', 'breakfast_focus', 'event_detail', 'reports', 'report_detail', 'radar', 'wsc', 'social', 'news', 'announcements', 'zhiqiu_event', 'zhiqiu_morning', 'zhiqiu_concept_daily', 'zhiqiu_hot_search'],
    impact: Literal['all', 'medium_high', 'high'] = 'medium_high',
    query: str | None = None,
    days: int | None = None,
    limit: int = 20,
    offset: int = 0,
    cursor: str | None = None,
    code: str | None = None,
    event_id: str | None = None,
    report_id: str | None = None,
) -> dict
```

读取 Golddata 情报雷达/事件/快讯流，以及知丘重要事件、早报、题材日报与市场热搜。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_intel_feed）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `feed` | `string` | 必填 | `Literal['overview', 'story_focus', 'breakfast_focus', 'event_detail', 'reports', 'report_detail', 'radar', 'wsc', 'social', 'news', 'announcements', 'zhiqiu_event', 'zhiqiu_morning', 'zhiqiu_concept_daily', 'zhiqiu_hot_search']` | `feed` 查询参数。 |
| `impact` | `string` | 可选，默认 `'medium_high'` | `Literal['all', 'medium_high', 'high']` | `impact` 查询参数。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | 知丘情报流可选关键词。 |
| `days` | `integer \| null` | 可选，默认 `None` | `int \| None` | 知丘热搜/事件回溯天数。 |
| `limit` | `integer` | 可选，默认 `20` | `int` | `limit` 查询参数。 |
| `offset` | `integer` | 可选，默认 `0` | `int` | `offset` 查询参数。 |
| `cursor` | `string \| null` | 可选，默认 `None` | `str \| None` | `cursor` 查询参数。 |
| `code` | `string \| null` | 可选，默认 `None` | `str \| None` | `code` 查询参数。 |
| `event_id` | `string \| null` | 可选，默认 `None` | `str \| None` | `event_id` 查询参数。 |
| `report_id` | `string \| null` | 可选，默认 `None` | `str \| None` | `report_id` 查询参数。 |

#### 返回字段（get_intel_feed）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_intel_feed）

```json
{
  "name": "get_intel_feed",
  "arguments": {
    "request_id": "intel-feed-001",
    "feed": "overview",
    "limit": 10
  }
}
```

#### 底层已接入数据源（get_intel_feed）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_golddata_intel` | 免凭据（`available`） | 宏观与市场情报概览、焦点、事件详情、研报记录、雷达快讯、WSC 与社交账号快照 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `zhiqiu_reports` | 需配置凭据（`credential_required`，`account`） | 已接入内外资卖方研报检索/详情/原版PDF/AI问答、一致盈利预测、企业知识图谱、产业链产品股、图表检索、晨会、概念日报、分析师覆盖及A/H公告与信用评级；多账号池轮动，不向模型暴露凭据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 3 | `zhiqiu_wechat` | 需配置凭据（`credential_required`，`account`） | 已接入投研公众号检索与全文、财经快讯、财经新闻、重要舆情/负面排雷、事件预警、交易所互动易问答、焦点资讯及全站热搜；共享知丘多账号池轮动。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### search_research_reports

```python
search_research_reports(
    request_id: str,
    source: Literal['zhiqiu', 'gangtise'] = 'zhiqiu',
    query: str | None = None,
    asset: str | None = None,
    brokers: str | None = None,
    negative_only: bool = False,
    start_date: str | None = None,
    end_date: str | None = None,
    offset: int = 0,
    limit: int = 20,
) -> dict
```

检索卖方研究报告：默认走知丘 184 家券商研报库（返回原版 PDF 编号），也支持岗底斯内资研报。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（search_research_reports）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `source` | `string` | 可选，默认 `'zhiqiu'` | `Literal['zhiqiu', 'gangtise']` | zhiqiu=知丘 184 家券商卖方研报（默认，支持原版 PDF 编号）；gangtise=岗底斯内资研报。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | 研报关键词/主题。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | 股票代码（如 600519.SH）。 |
| `brokers` | `string \| null` | 可选，默认 `None` | `str \| None` | 券商名称过滤（知丘）。 |
| `negative_only` | `boolean` | 可选，默认 `False` | `bool` | 仅看偏负面观点（知丘）。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `offset` | `integer` | 可选，默认 `0` | `int` | `offset` 查询参数。 |
| `limit` | `integer` | 可选，默认 `20` | `int` | `limit` 查询参数。 |

#### 返回字段（search_research_reports）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（search_research_reports）

```json
{
  "name": "search_research_reports",
  "arguments": {
    "request_id": "search-rep-001",
    "source": "zhiqiu",
    "query": "光模块",
    "limit": 10
  }
}
```

#### 底层已接入数据源（search_research_reports）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_finance_mcp` | 需配置凭据（`credential_required`，`api_key`） | 复用一份客户端令牌访问 Alpha派、岗底斯、DM、iFinD、财汇、携宁知丘、进门财经和通联；先查来源和原生工具参数，再查询数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `zhiqiu_reports` | 需配置凭据（`credential_required`，`account`） | 已接入内外资卖方研报检索/详情/原版PDF/AI问答、一致盈利预测、企业知识图谱、产业链产品股、图表检索、晨会、概念日报、分析师覆盖及A/H公告与信用评级；多账号池轮动，不向模型暴露凭据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### read_research_report

```python
read_research_report(
    request_id: str,
    report_id: str,
    source: Literal['zhiqiu', 'gjresearch'] = 'zhiqiu',
    view: Literal['detail', 'pdf', 'docqa', 'chart', 'comment'] = 'detail',
    question: str | None = None,
    report_source: Literal['domestic', 'foreign'] = 'domestic',
) -> dict
```

精读研报：支持知丘正文详情、原版 PDF 下载、DocQA 智能问答与图表抽取，以及国金研报全文/外资摘要。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（read_research_report）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `report_id` | `string` | 必填 | `str` | 研报编号或知丘 attach_obj_id。 |
| `source` | `string` | 可选，默认 `'zhiqiu'` | `Literal['zhiqiu', 'gjresearch']` | zhiqiu=知丘研报详情/原版 PDF/DocQA 智能问答/图表；gjresearch=国金研报全文。 |
| `view` | `string` | 可选，默认 `'detail'` | `Literal['detail', 'pdf', 'docqa', 'chart', 'comment']` | 仅 source='zhiqiu' 使用：detail=正文详情；pdf=下载原版 PDF；docqa=研报 AI 问答；chart=研报图表；comment=点评。 |
| `question` | `string \| null` | 可选，默认 `None` | `str \| None` | view='docqa' 时向知丘 AI 提问。 |
| `report_source` | `string` | 可选，默认 `'domestic'` | `Literal['domestic', 'foreign']` | 仅 source='gjresearch' 使用：domestic 全文或 foreign 摘要。 |

#### 返回字段（read_research_report）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（read_research_report）

```json
{
  "name": "read_research_report",
  "arguments": {
    "request_id": "read-rep-001",
    "source": "zhiqiu",
    "view": "docqa",
    "report_id": "sample_attach_id",
    "question": "核心盈利预测是什么？"
  }
}
```

#### 底层已接入数据源（read_research_report）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 通过 Streamable HTTP MCP 访问港股、中债与可转债、期货与期权衍生品、财联社历史新闻、国内研报全文及外资研报摘要。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `zhiqiu_reports` | 需配置凭据（`credential_required`，`account`） | 已接入内外资卖方研报检索/详情/原版PDF/AI问答、一致盈利预测、企业知识图谱、产业链产品股、图表检索、晨会、概念日报、分析师覆盖及A/H公告与信用评级；多账号池轮动，不向模型暴露凭据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_earnings_transcript

```python
get_earnings_transcript(
    request_id: str,
    source: Literal['auto', 'zhiqiu', 'public'] = 'auto',
    view: Literal['meeting', 'meeting_detail', 'conf', 'conf_calendar', 'cast'] = 'meeting',
    asset: str | None = None,
    query: str | None = None,
    report_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 10,
) -> dict
```

获取上市公司业绩会/路演调研纪要与会议日历：A 股与关键词走知丘。港美股 meeting 未传 report_id 时默认尝试公开页面摘录。公开路径只接受 asset 和 limit，不能传关键词、起止日或 report_id。关键词与起止日检索请用 source=zhiqiu。conf_calendar 仅支持 start_date 和 limit 作为查询条件。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_earnings_transcript）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `source` | `string` | 可选，默认 `'auto'` | `Literal['auto', 'zhiqiu', 'public']` | auto=港美股 meeting 未传 report_id 时尝试公开页面摘录，其他走知丘。public 仅支持 meeting 的 asset 和 limit。知丘可按关键词检索。 |
| `view` | `string` | 可选，默认 `'meeting'` | `Literal['meeting', 'meeting_detail', 'conf', 'conf_calendar', 'cast']` | meeting=业绩会/路演纪要检索；meeting_detail=纪要全文；conf=会议列表；conf_calendar=会议日历，仅按 start_date 和 limit 查询。cast=播客。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | 证券代码（如 600519.SH / AAPL.US / 00700.HK）。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | 会议/纪要搜索关键词。 |
| `report_id` | `string \| null` | 可选，默认 `None` | `str \| None` | view='meeting_detail' 时的纪要编号。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `limit` | `integer` | 可选，默认 `10` | `int` | `limit` 查询参数。 |

#### 返回字段（get_earnings_transcript）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_earnings_transcript）

```json
{
  "name": "get_earnings_transcript",
  "arguments": {
    "request_id": "transcript-001",
    "source": "zhiqiu",
    "view": "meeting",
    "query": "贵州茅台",
    "limit": 10
  }
}
```

#### 底层已接入数据源（get_earnings_transcript）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_earnings_transcripts` | 免凭据（`available`） | 尝试读取美股或港股代码对应的公开纪要页面。 | `source`、`url`、`excerpt`（前 4000 个字符） | 受上游限频与覆盖约束，需另核主体和全文。 |
| 2 | `zhiqiu_transcript` | 需配置凭据（`credential_required`，`account`） | 已接入智能会议纪要检索与结构化全文、投资者关系活动记录表（含PDF线索）、券商路演邀请及会议日历；共享知丘多账号池轮动。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 3 | `zhiqiu_wechat` | 需配置凭据（`credential_required`，`account`） | 已接入投研公众号检索与全文、财经快讯、财经新闻、重要舆情/负面排雷、事件预警、交易所互动易问答、焦点资讯及全站热搜；共享知丘多账号池轮动。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### search_wechat_articles

```python
search_wechat_articles(
    request_id: str,
    view: Literal['news', 'news_detail', 'auto_news', 'imp_news', 'focus'] = 'news',
    query: str | None = None,
    report_id: str | None = None,
    negative_only: bool = False,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 20,
) -> dict
```

通过知丘检索并读取投研公众号文章正文、每日精选、财经自动快讯及重要新闻。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（search_wechat_articles）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `view` | `string` | 可选，默认 `'news'` | `Literal['news', 'news_detail', 'auto_news', 'imp_news', 'focus']` | news=投研公众号文章检索；news_detail=正文全文；auto_news=财经快讯；imp_news=重要新闻；focus=每日精选。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | `query` 查询参数。 |
| `report_id` | `string \| null` | 可选，默认 `None` | `str \| None` | view='news_detail' 时的文章编号。 |
| `negative_only` | `boolean` | 可选，默认 `False` | `bool` | `negative_only` 查询参数。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `limit` | `integer` | 可选，默认 `20` | `int` | `limit` 查询参数。 |

#### 返回字段（search_wechat_articles）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（search_wechat_articles）

```json
{
  "name": "search_wechat_articles",
  "arguments": {
    "request_id": "wechat-001",
    "view": "news",
    "query": "算力",
    "limit": 10
  }
}
```

#### 底层已接入数据源（search_wechat_articles）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `zhiqiu_wechat` | 需配置凭据（`credential_required`，`account`） | 已接入投研公众号检索与全文、财经快讯、财经新闻、重要舆情/负面排雷、事件预警、交易所互动易问答、焦点资讯及全站热搜；共享知丘多账号池轮动。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

## `economic_data` · 宏观与配置数据

状态：`available` · 中美与全球官方宏观序列、Wind EDB 指标、跨市场财经日历，以及六周期/流动性/多资产配置与黄金择时信号。（2 项 `available`，1 项 `credential_required`）。

| 工具 | 一句话用途 |
| --- | --- |
| `get_economic_series` | 获取中国 CPI/GDP/PMI/M2、美国 FRED/NYFed SOFR/财政部 TGA、世界银行全球 CPI，以及 Wind EDB 或官方外部宏观数据集。 |
| `get_economic_calendar` | 筛选 Forex Factory 跨市场经济事件、美联储 FOMC / 美国 BLS 官方发布日程或 Trading Economics 日历。 |
| `get_macro_allocation_signals` | 获取国盛六周期、隐含周期、美元流动性、外资情绪、多资产配置择时信号，以及华源黄金七因子日度择时与伦敦金日 K。 |

### get_economic_series

```python
get_economic_series(
    request_id: str,
    series: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    metricIdsStr: str | None = None,
    beginDate: str | None = None,
    endDate: str | None = None,
    freq: str | None = None,
    magnitude: str | None = None,
    currency: str | None = None,
    source: str | None = None,
    dataset: str | None = None,
    arguments_json: str | dict | None = None,
) -> dict
```

获取中国 CPI/GDP/PMI/M2、美国 FRED/NYFed SOFR/财政部 TGA、世界银行全球 CPI，以及 Wind EDB 或官方外部宏观数据集。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_economic_series）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `series` | `string \| null` | 可选，默认 `None` | `str \| None` | 标准宏观念序列：cn_cpi/cn_gdp/cn_pmi/cn_m2/us_dff/us_dgs10/us_cpi/us_unrate/us_sofr/us_tga/world_cpi。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `metricIdsStr` | `string \| null` | 可选，默认 `None` | `str \| None` | Wind EDB 指标 ID。 |
| `beginDate` | `string \| null` | 可选，默认 `None` | `str \| None` | `beginDate` 查询参数。 |
| `endDate` | `string \| null` | 可选，默认 `None` | `str \| None` | `endDate` 查询参数。 |
| `freq` | `string \| null` | 可选，默认 `None` | `str \| None` | `freq` 查询参数。 |
| `magnitude` | `string \| null` | 可选，默认 `None` | `str \| None` | `magnitude` 查询参数。 |
| `currency` | `string \| null` | 可选，默认 `None` | `str \| None` | `currency` 查询参数。 |
| `source` | `string \| null` | 可选，默认 `None` | `str \| None` | 官方外部宏观数据源 ID。 |
| `dataset` | `string \| null` | 可选，默认 `None` | `str \| None` | `dataset` 查询参数。 |
| `arguments_json` | `string \| object \| null` | 可选，默认 `None` | `str \| dict \| None` | `arguments_json` 查询参数。 |

#### 返回字段（get_economic_series）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_economic_series）

```json
{
  "name": "get_economic_series",
  "arguments": {
    "request_id": "econ-series-001",
    "series": "cn_cpi",
    "start_date": "2025-01-01",
    "end_date": "2026-01-01"
  }
}
```

#### 底层已接入数据源（get_economic_series）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `akshare` | 免凭据（`available`） | 公开聚合库；上游口径与可用性可能变化。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `bea_archive` | 免凭据（`available`） | 无需账号读取已审核的2024Q2 GDP初值与第二次发布；仅限定历史截止区间，不代表当前终值或完整历史。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `ext_fred` | 免凭据（`available`） | 利率、通胀、流动性、信用利差等序列 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 4 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 通过 Streamable HTTP MCP 访问港股、中债与可转债、期货与期权衍生品、财联社历史新闻、国内研报全文及外资研报摘要。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 5 | `ext_nyfed` | 免凭据（`available`） | SOFR等参考利率、repo、reverse repo、一级交易商 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 6 | `ext_treasury` | 免凭据（`available`） | TGA现金收支、国债拍卖与结算 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 7 | `ext_worldbank` | 免凭据（`available`） | 全球通胀等指标 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 8 | `tinysoft` | 需配置凭据（`credential_required`，`terminal`） | 已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_economic_calendar

```python
get_economic_calendar(
    request_id: str,
    start_date: str | None = None,
    end_date: str | None = None,
    scope: Literal['forexfactory', 'official_schedule', 'trading_economics'] = 'forexfactory',
    source_id: Optional[Literal['fed_fomc', 'bls_cpi', 'bls_jobs']] = None,
) -> dict
```

筛选 Forex Factory 跨市场经济事件、美联储 FOMC / 美国 BLS 官方发布日程或 Trading Economics 日历。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_economic_calendar）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `scope` | `string` | 可选，默认 `'forexfactory'` | `Literal['forexfactory', 'official_schedule', 'trading_economics']` | `scope` 查询参数。 |
| `source_id` | `string \| null` | 可选，默认 `None` | `Optional[Literal['fed_fomc', 'bls_cpi', 'bls_jobs']]` | `source_id` 查询参数。 |

#### 返回字段（get_economic_calendar）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_economic_calendar）

```json
{
  "name": "get_economic_calendar",
  "arguments": {
    "request_id": "econ-cal-001",
    "scope": "official_schedule",
    "source_id": "fed_fomc"
  }
}
```

#### 底层已接入数据源（get_economic_calendar）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_forexfactory` | 免凭据（`available`） | 本周经济日历 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `ext_official_schedule` | 免凭据（`available`） | 美联储 FOMC 会议日程、BLS CPI 与非农发布日程及交易所休市日程 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `ext_trading_economics` | 免凭据（`available`） | 收编原看板工具外部财经日历来源至 DataHub 统一管理。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |

---

### get_macro_allocation_signals

```python
get_macro_allocation_signals(
    request_id: str,
    view: Literal['six_cycle', 'usd_liquidity', 'foreign_sentiment', 'multi_asset', 'implied_cycle', 'timing', 'modules', 'gold_daily', 'gold_events', 'gold_kline'] = 'six_cycle',
    cycle_type: str | None = None,
    entity: str | None = None,
    metrics: str | None = None,
    trade_date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    cursor: str | None = None,
    limit: int | None = None,
) -> dict
```

获取国盛六周期、隐含周期、美元流动性、外资情绪、多资产配置择时信号，以及华源黄金七因子日度择时与伦敦金日 K。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_macro_allocation_signals）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `view` | `string` | 可选，默认 `'six_cycle'` | `Literal['six_cycle', 'usd_liquidity', 'foreign_sentiment', 'multi_asset', 'implied_cycle', 'timing', 'modules', 'gold_daily', 'gold_events', 'gold_kline']` | 国盛六周期/美元流动性/外资情绪/多资产配置/隐含周期/择时，或华源黄金择时（gold_daily/gold_events/gold_kline）。 |
| `cycle_type` | `string \| null` | 可选，默认 `None` | `str \| None` | `cycle_type` 查询参数。 |
| `entity` | `string \| null` | 可选，默认 `None` | `str \| None` | `entity` 查询参数。 |
| `metrics` | `string \| null` | 可选，默认 `None` | `str \| None` | `metrics` 查询参数。 |
| `trade_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `trade_date` 查询参数。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `cursor` | `string \| null` | 可选，默认 `None` | `str \| None` | `cursor` 查询参数。 |
| `limit` | `integer \| null` | 可选，默认 `None` | `int \| None` | `limit` 查询参数。 |

#### 返回字段（get_macro_allocation_signals）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_macro_allocation_signals）

```json
{
  "name": "get_macro_allocation_signals",
  "arguments": {
    "request_id": "macro-alloc-001",
    "view": "six_cycle",
    "limit": 10
  }
}
```

#### 底层已接入数据源（get_macro_allocation_signals）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `gsdatabase` | 需配置凭据（`credential_required`，`account`） | 已接入国盛证券金工官方 OpenAPI v1 与宏观模块：7 大高频 L2/逐笔因子簇（115 因子）、7 合成信号、275 传统因子、14 个 A 股指增与 ETF 资金流轮动组合持仓权重、16 风格与中信/ETF 行业赔率趋势拥挤度、六周期/美元流动性/外资情绪/多资产 ETF 配置与资产择时；凭据保存在本机凭据库。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `mysql` | 需配置凭据（`credential_required`，`account`） | 用户在本机配置；仅支持受控单表只读查询，required_no_verify 不验证 TLS 证书。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

## `analytics_data` · 通用结构化取数

状态：`credential_required` · 受严格白名单与权限约束的只读数仓库表结构探测、安全单表查询及已配置外部数据集通用调用底座。（0 项 `available`，3 项 `credential_required`）。

| 工具 | 一句话用途 |
| --- | --- |
| `get_database_schema` | 探测受管只读 MySQL 数仓的数据库、数据表与列结构定义。 |
| `query_database_table` | 受严格白名单与参数校验约束的只读 MySQL 单表查询。 |
| `query_external_dataset` | 受控调用已配置外部数据源（道乐、国金金工、金融数据 MCP、知丘原生 31 项数据集）的通用逃生舱。 |

### get_database_schema

```python
get_database_schema(
    request_id: str,
    database: str | None = None,
    table: str | None = None,
) -> dict
```

探测受管只读 MySQL 数仓的数据库、数据表与列结构定义。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_database_schema）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `database` | `string \| null` | 可选，默认 `None` | `str \| None` | `database` 查询参数。 |
| `table` | `string \| null` | 可选，默认 `None` | `str \| None` | `table` 查询参数。 |

#### 返回字段（get_database_schema）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_database_schema）

```json
{
  "name": "get_database_schema",
  "arguments": {
    "request_id": "db-schema-001",
    "database": "astock"
  }
}
```

#### 底层已接入数据源（get_database_schema）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `mysql` | 需配置凭据（`credential_required`，`account`） | 用户在本机配置；仅支持受控单表只读查询，required_no_verify 不验证 TLS 证书。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### query_database_table

```python
query_database_table(
    request_id: str,
    database: str,
    table: str,
    columns: list[str],
    filters: list[app.research_web.datahub.contracts.TableFilter] | None = None,
    order_by: list[app.research_web.datahub.contracts.TableOrder] | None = None,
    offset: int = 0,
    limit: int = 100,
) -> dict
```

受严格白名单与参数校验约束的只读 MySQL 单表查询。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（query_database_table）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `database` | `string` | 必填 | `str` | `database` 查询参数。 |
| `table` | `string` | 必填 | `str` | `table` 查询参数。 |
| `columns` | `array` | 必填 | `list[str]` | `columns` 查询参数。 |
| `filters` | `array \| null` | 可选，默认 `None` | `list[app.research_web.datahub.contracts.TableFilter] \| None` | `filters` 查询参数。 |
| `order_by` | `array \| null` | 可选，默认 `None` | `list[app.research_web.datahub.contracts.TableOrder] \| None` | `order_by` 查询参数。 |
| `offset` | `integer` | 可选，默认 `0` | `int` | `offset` 查询参数。 |
| `limit` | `integer` | 可选，默认 `100` | `int` | `limit` 查询参数。 |

#### 返回字段（query_database_table）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（query_database_table）

```json
{
  "name": "query_database_table",
  "arguments": {
    "request_id": "db-table-001",
    "database": "astock",
    "table": "factor_info",
    "columns": [
      "factor_id",
      "factor_name"
    ],
    "limit": 20
  }
}
```

#### 底层已接入数据源（query_database_table）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `mysql` | 需配置凭据（`credential_required`，`account`） | 用户在本机配置；仅支持受控单表只读查询，required_no_verify 不验证 TLS 证书。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### query_external_dataset

```python
query_external_dataset(
    request_id: str,
    source: Literal['ext_daole', 'ext_gjresearch', 'ext_finance_mcp', 'zhiqiu_reports', 'zhiqiu_wechat', 'zhiqiu_transcript'],
    dataset: str,
    arguments_json: str | dict | None = None,
) -> dict
```

受控调用已配置外部数据源（道乐、国金金工、金融数据 MCP、知丘原生 31 项数据集）的通用逃生舱。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（query_external_dataset）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `source` | `string` | 必填 | `Literal['ext_daole', 'ext_gjresearch', 'ext_finance_mcp', 'zhiqiu_reports', 'zhiqiu_wechat', 'zhiqiu_transcript']` | 已配置的受管外部数据源 ID。 |
| `dataset` | `string` | 必填 | `str` | 目标数据源内的原生数据集名称。 |
| `arguments_json` | `string \| object \| null` | 可选，默认 `None` | `str \| dict \| None` | 数据集原生参数字典或 JSON 字符串。 |

#### 返回字段（query_external_dataset）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（query_external_dataset）

```json
{
  "name": "query_external_dataset",
  "arguments": {
    "request_id": "ext-ds-001",
    "source": "zhiqiu_reports",
    "dataset": "dictionaries"
  }
}
```

#### 底层已接入数据源（query_external_dataset）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_daole` | 需配置凭据（`credential_required`，`api_key`） | SQL 快照、支付宝/蚂蚁榜单与达人数据 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `ext_finance_mcp` | 需配置凭据（`credential_required`，`api_key`） | 复用一份客户端令牌访问 Alpha派、岗底斯、DM、iFinD、财汇、携宁知丘、进门财经和通联；先查来源和原生工具参数，再查询数据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 3 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 通过 Streamable HTTP MCP 访问港股、中债与可转债、期货与期权衍生品、财联社历史新闻、国内研报全文及外资研报摘要。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 4 | `zhiqiu_reports` | 需配置凭据（`credential_required`，`account`） | 已接入内外资卖方研报检索/详情/原版PDF/AI问答、一致盈利预测、企业知识图谱、产业链产品股、图表检索、晨会、概念日报、分析师覆盖及A/H公告与信用评级；多账号池轮动，不向模型暴露凭据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 5 | `zhiqiu_transcript` | 需配置凭据（`credential_required`，`account`） | 已接入智能会议纪要检索与结构化全文、投资者关系活动记录表（含PDF线索）、券商路演邀请及会议日历；共享知丘多账号池轮动。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 6 | `zhiqiu_wechat` | 需配置凭据（`credential_required`，`account`） | 已接入投研公众号检索与全文、财经快讯、财经新闻、重要舆情/负面排雷、事件预警、交易所互动易问答、焦点资讯及全站热搜；共享知丘多账号池轮动。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

## `derivatives_data` · 衍生品与大宗商品

状态：`available` · 期货日线行情与结算价、期货持仓/仓单/基差、期权链与隐含波动率，以及大宗商品现货与官方供需库存。（5 项 `available`，0 项 `credential_required`）。

| 工具 | 一句话用途 |
| --- | --- |
| `get_futures_kline` | 获取股指、国债或商品期货日线行情与结算价。 |
| `get_futures_positions` | 获取期货持仓、会员龙虎榜、仓单及基差数据。 |
| `get_option_chain` | 获取期权日行情、隐含波动率（IV）、希腊字母与 PCR 数据。 |
| `get_commodity_spot` | 获取大宗商品与黄金现货价格行情数据。 |
| `get_commodity_fundamentals` | 免密钥获取全球大宗商品官方价格指标、CFTC 持仓与供需库存数据。 |

### get_futures_kline

```python
get_futures_kline(
    request_id: str,
    asset: str,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 200,
) -> dict
```

获取股指、国债或商品期货日线行情与结算价。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_futures_kline）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `asset` | `string` | 必填 | `str` | 期货合约代码或主力代码。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `limit` | `integer` | 可选，默认 `200` | `int` | `limit` 查询参数。 |

#### 返回字段（get_futures_kline）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_futures_kline）

```json
{
  "name": "get_futures_kline",
  "arguments": {
    "request_id": "fut-kline-001",
    "asset": "IF2606",
    "start_date": "2026-01-01",
    "end_date": "2026-01-31"
  }
}
```

#### 底层已接入数据源（get_futures_kline）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 通过 Streamable HTTP MCP 访问港股、中债与可转债、期货与期权衍生品、财联社历史新闻、国内研报全文及外资研报摘要。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `ext_global_commodity` | 免凭据（`available`） | 免密钥读取世界银行大宗商品价格、EIA/OPEC/USDA/CFTC 公开库存与供需指标。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |

---

### get_futures_positions

```python
get_futures_positions(
    request_id: str,
    asset: str,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 200,
) -> dict
```

获取期货持仓、会员龙虎榜、仓单及基差数据。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_futures_positions）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `asset` | `string` | 必填 | `str` | 期货合约代码。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `limit` | `integer` | 可选，默认 `200` | `int` | `limit` 查询参数。 |

#### 返回字段（get_futures_positions）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_futures_positions）

```json
{
  "name": "get_futures_positions",
  "arguments": {
    "request_id": "fut-pos-001",
    "asset": "IF2606",
    "limit": 50
  }
}
```

#### 底层已接入数据源（get_futures_positions）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 通过 Streamable HTTP MCP 访问港股、中债与可转债、期货与期权衍生品、财联社历史新闻、国内研报全文及外资研报摘要。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `ext_global_commodity` | 免凭据（`available`） | 免密钥读取世界银行大宗商品价格、EIA/OPEC/USDA/CFTC 公开库存与供需指标。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |

---

### get_option_chain

```python
get_option_chain(
    request_id: str,
    underlying: str | None = None,
    trade_date: str | None = None,
    dataset: Literal['option_chain', 'option_iv'] = 'option_chain',
    limit: int = 200,
) -> dict
```

获取期权日行情、隐含波动率（IV）、希腊字母与 PCR 数据。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_option_chain）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `underlying` | `string \| null` | 可选，默认 `None` | `str \| None` | 期权标的或合约代码。 |
| `trade_date` | `string \| null` | 可选，默认 `None` | `str \| None` | 交易日 YYYY-MM-DD。 |
| `dataset` | `string` | 可选，默认 `'option_chain'` | `Literal['option_chain', 'option_iv']` | `dataset` 查询参数。 |
| `limit` | `integer` | 可选，默认 `200` | `int` | `limit` 查询参数。 |

#### 返回字段（get_option_chain）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_option_chain）

```json
{
  "name": "get_option_chain",
  "arguments": {
    "request_id": "opt-chain-001",
    "underlying": "510050.SH",
    "dataset": "option_chain"
  }
}
```

#### 底层已接入数据源（get_option_chain）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 通过 Streamable HTTP MCP 访问港股、中债与可转债、期货与期权衍生品、财联社历史新闻、国内研报全文及外资研报摘要。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `ext_global_commodity` | 免凭据（`available`） | 免密钥读取世界银行大宗商品价格、EIA/OPEC/USDA/CFTC 公开库存与供需指标。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |

---

### get_commodity_spot

```python
get_commodity_spot(
    request_id: str,
    asset: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 200,
) -> dict
```

获取大宗商品与黄金现货价格行情数据。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_commodity_spot）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | 大宗商品或黄金现货代码。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `limit` | `integer` | 可选，默认 `200` | `int` | `limit` 查询参数。 |

#### 返回字段（get_commodity_spot）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_commodity_spot）

```json
{
  "name": "get_commodity_spot",
  "arguments": {
    "request_id": "comm-spot-001",
    "asset": "AU9999",
    "limit": 50
  }
}
```

#### 底层已接入数据源（get_commodity_spot）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_gjresearch` | 需配置凭据（`credential_required`，`api_key`） | 通过 Streamable HTTP MCP 访问港股、中债与可转债、期货与期权衍生品、财联社历史新闻、国内研报全文及外资研报摘要。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `ext_global_commodity` | 免凭据（`available`） | 免密钥读取伦敦金/伦敦银现货、WTI/布伦特原油、LME 伦铜与 COMEX 实时报价及历史日线，以及 FRED/官方商品基准序列。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 3 | `mysql` | 需配置凭据（`credential_required`，`mysql_password`） | 华源金工只读 MySQL `goldtiming.gold` 伦敦金现（`XAUUSD`）日线备用源与显式查询入口。 | 见冻结快照 `manifest.fields` | 仅支持 `XAUUSD`，非 PIT 回测拒绝。 |

---

### get_commodity_fundamentals

```python
get_commodity_fundamentals(
    request_id: str,
    dataset: Literal['worldbank_pink_sheet', 'cftc_disaggregated'] = 'worldbank_pink_sheet',
    commodity: str | None = None,
    indicator: str | None = None,
    limit: int = 100,
) -> dict
```

免密钥获取全球大宗商品官方价格指标、CFTC 持仓与供需库存数据。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_commodity_fundamentals）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `dataset` | `string` | 可选，默认 `'worldbank_pink_sheet'` | `Literal['worldbank_pink_sheet', 'cftc_disaggregated']` | `dataset` 查询参数。 |
| `commodity` | `string \| null` | 可选，默认 `None` | `str \| None` | 商品名称或代码。 |
| `indicator` | `string \| null` | 可选，默认 `None` | `str \| None` | 官方指标编号。 |
| `limit` | `integer` | 可选，默认 `100` | `int` | `limit` 查询参数。 |

#### 返回字段（get_commodity_fundamentals）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_commodity_fundamentals）

```json
{
  "name": "get_commodity_fundamentals",
  "arguments": {
    "request_id": "comm-fund-001",
    "dataset": "worldbank_pink_sheet",
    "limit": 20
  }
}
```

#### 底层已接入数据源（get_commodity_fundamentals）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_global_commodity` | 免凭据（`available`） | 免密钥读取世界银行大宗商品价格、EIA/OPEC/USDA/CFTC 公开库存与供需指标。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |

---

## `industry_alt_data` · 产业链与另类数据

状态：`available` · AI 与半导体七层供应链及知丘产业链图谱/概念股、预测市场事件概率（Polymarket）及海外基金资金流（ICI）。（3 项 `available`，0 项 `credential_required`）。

| 工具 | 一句话用途 |
| --- | --- |
| `get_industry_chain_metrics` | 获取 AI 与半导体七层供应链景气度中观指标（免密钥），或切换知丘产业链图谱、细分产品概念股与热门产品。 |
| `get_prediction_market_odds` | 免密钥获取 Polymarket 预测市场事件概率与隐含预期。 |
| `get_global_fund_flows` | 免密钥获取美国 ICI 共同基金与 ETF 资金流公开统计。 |

### get_industry_chain_metrics

```python
get_industry_chain_metrics(
    request_id: str,
    source: Literal['tech_industry', 'zhiqiu'] = 'tech_industry',
    view: Literal['graph', 'product_stocks', 'hot_products'] = 'graph',
    metric: str = 'semi_ip',
    query: str | None = None,
    product: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 200,
) -> dict
```

获取 AI 与半导体七层供应链景气度中观指标（免密钥），或切换知丘产业链图谱、细分产品概念股与热门产品。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_industry_chain_metrics）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `source` | `string` | 可选，默认 `'tech_industry'` | `Literal['tech_industry', 'zhiqiu']` | tech_industry=AI/半导体七层供应链景气度；zhiqiu=知丘产业链图谱与概念股。 |
| `view` | `string` | 可选，默认 `'graph'` | `Literal['graph', 'product_stocks', 'hot_products']` | 仅 source='zhiqiu' 使用：graph=产业链图谱；product_stocks=细分产品概念股；hot_products=热门产业链产品。 |
| `metric` | `string` | 可选，默认 `'semi_ip'` | `str` | 仅 source='tech_industry' 使用（如 semi_ip/computer_ip/elec_orders/semi_ppi/data_center_const）。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | 知丘产业链实体或产品名。 |
| `product` | `string \| null` | 可选，默认 `None` | `str \| None` | 细分产品名称。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `limit` | `integer` | 可选，默认 `200` | `int` | `limit` 查询参数。 |

#### 返回字段（get_industry_chain_metrics）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_industry_chain_metrics）

```json
{
  "name": "get_industry_chain_metrics",
  "arguments": {
    "request_id": "ind-chain-001",
    "source": "tech_industry",
    "metric": "semi_ip"
  }
}
```

#### 底层已接入数据源（get_industry_chain_metrics）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_tech_industry` | 免凭据（`available`） | 免密钥汇总半导体设备、晶圆代工、存储、服务器算力与云厂资本开支等公开中观指标。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |
| 2 | `zhiqiu_reports` | 需配置凭据（`credential_required`，`account`） | 已接入内外资卖方研报检索/详情/原版PDF/AI问答、一致盈利预测、企业知识图谱、产业链产品股、图表检索、晨会、概念日报、分析师覆盖及A/H公告与信用评级；多账号池轮动，不向模型暴露凭据。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_prediction_market_odds

```python
get_prediction_market_odds(
    request_id: str,
    dataset: Literal['markets', 'events'] = 'markets',
    category: str | None = None,
    query: str | None = None,
    limit: int = 50,
) -> dict
```

免密钥获取 Polymarket 预测市场事件概率与隐含预期。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_prediction_market_odds）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `dataset` | `string` | 可选，默认 `'markets'` | `Literal['markets', 'events']` | `dataset` 查询参数。 |
| `category` | `string \| null` | 可选，默认 `None` | `str \| None` | 主题或标签（如 macro/fed/earnings）。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | `query` 查询参数。 |
| `limit` | `integer` | 可选，默认 `50` | `int` | `limit` 查询参数。 |

#### 返回字段（get_prediction_market_odds）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_prediction_market_odds）

```json
{
  "name": "get_prediction_market_odds",
  "arguments": {
    "request_id": "pred-odds-001",
    "dataset": "markets",
    "category": "fed",
    "limit": 20
  }
}
```

#### 底层已接入数据源（get_prediction_market_odds）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_polymarket` | 免凭据（`available`） | 免密钥读取 Polymarket Gamma API 公开事件与市场隐含概率（降息、宏观、地缘与财报预期）。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |

---

### get_global_fund_flows

```python
get_global_fund_flows(
    request_id: str,
    dataset: Literal['weekly_flows'] = 'weekly_flows',
    limit: int = 50,
) -> dict
```

免密钥获取美国 ICI 共同基金与 ETF 资金流公开统计。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_global_fund_flows）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `dataset` | `string` | 可选，默认 `'weekly_flows'` | `Literal['weekly_flows']` | `dataset` 查询参数。 |
| `limit` | `integer` | 可选，默认 `50` | `int` | `limit` 查询参数。 |

#### 返回字段（get_global_fund_flows）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_global_fund_flows）

```json
{
  "name": "get_global_fund_flows",
  "arguments": {
    "request_id": "global-flows-001",
    "dataset": "weekly_flows",
    "limit": 20
  }
}
```

#### 底层已接入数据源（get_global_fund_flows）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `ext_ici_fund_flows` | 免凭据（`available`） | 免密钥读取美国投资公司协会（ICI）公开周度/月度长期共同基金与 ETF 净申赎数据。 | 见冻结快照 `manifest.fields` | 受上游公开源限频与口径约束。 |

---

## `quant_factor_data` · 量化因子与风险模型

状态：`credential_required` · 统一路由华源金工只读量化数仓与国盛金工 GSDatabase，覆盖多源因子目录检索、日度/高频 L2 因子值与回测、Barra CNE6 风险模型、指增/ETF 轮动与 AI 打分信号及金工论文研报。（0 项 `available`，5 项 `credential_required`）。

| 工具 | 一句话用途 |
| --- | --- |
| `search_quant_factors` | 统一检索华源金工 488 个 A 股因子目录（mysql）与国盛金工 L2 高频因子簇/合成信号/ETF 资金流因子目录（gsdatabase）。 |
| `get_quant_factor_values` | 统一查询华源 A 股因子取值与 MFE 组合（mysql），以及国盛高频 L2/传统/ETF 因子日度值、IC 与分组回测净值（gsdatabase）。 |
| `get_risk_model` | 查询华源 Barra CNE6 51 个风格与行业风险因子（暴露/收益/协方差/特质风险）及国盛 Barra 因子收益。 |
| `get_quant_portfolios_signals` | 统一查询华源深度学习 AI 选股打分与指数择时，以及国盛 A 股指增/ETF 轮动组合持仓绩效与风格/行业轮动图谱。 |
| `search_quant_papers` | 检索华源 4,190 篇金工论文、概念标签与知识图谱，或国盛高频因子簇 PDF 研报清单。 |

### search_quant_factors

```python
search_quant_factors(
    request_id: str,
    source: Literal['mysql', 'gsdatabase'] = 'mysql',
    view: Optional[Literal['factor_list', 'fc_list', 'factor_meta', 'fund_factor_list']] = None,
    query: str | None = None,
    creator: str | None = None,
    direction: int | None = None,
    schema_name: str | None = None,
    fc_name: str | None = None,
    factor_type: Optional[Literal['financial', 'trading', 'barra']] = None,
    factor_name: str | None = None,
    limit: int | None = None,
) -> dict
```

统一检索华源金工 488 个 A 股因子目录（mysql）与国盛金工 L2 高频因子簇/合成信号/ETF 资金流因子目录（gsdatabase）。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（search_quant_factors）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `source` | `string` | 可选，默认 `'mysql'` | `Literal['mysql', 'gsdatabase']` | mysql=华源金工 488 个 A 股因子目录；gsdatabase=国盛金工 L2 高频因子簇/合成信号/ETF 资金流因子目录。 |
| `view` | `string \| null` | 可选，默认 `None` | `Optional[Literal['factor_list', 'fc_list', 'factor_meta', 'fund_factor_list']]` | 国盛因子目录视图（传入时自动路由至 gsdatabase）。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | `query` 查询参数。 |
| `creator` | `string \| null` | 可选，默认 `None` | `str \| None` | `creator` 查询参数。 |
| `direction` | `integer \| null` | 可选，默认 `None` | `int \| None` | `direction` 查询参数。 |
| `schema_name` | `string \| null` | 可选，默认 `None` | `str \| None` | `schema_name` 查询参数。 |
| `fc_name` | `string \| null` | 可选，默认 `None` | `str \| None` | `fc_name` 查询参数。 |
| `factor_type` | `string \| null` | 可选，默认 `None` | `Optional[Literal['financial', 'trading', 'barra']]` | `factor_type` 查询参数。 |
| `factor_name` | `string \| null` | 可选，默认 `None` | `str \| None` | `factor_name` 查询参数。 |
| `limit` | `integer \| null` | 可选，默认 `None` | `int \| None` | `limit` 查询参数。 |

#### 返回字段（search_quant_factors）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（search_quant_factors）

```json
{
  "name": "search_quant_factors",
  "arguments": {
    "request_id": "quant-search-001",
    "source": "mysql",
    "query": "反转",
    "limit": 10
  }
}
```

#### 底层已接入数据源（search_quant_factors）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `gsdatabase` | 需配置凭据（`credential_required`，`account`） | 已接入国盛证券金工官方 OpenAPI v1 与宏观模块：7 大高频 L2/逐笔因子簇（115 因子）、7 合成信号、275 传统因子、14 个 A 股指增与 ETF 资金流轮动组合持仓权重、16 风格与中信/ETF 行业赔率趋势拥挤度、六周期/美元流动性/外资情绪/多资产 ETF 配置与资产择时；凭据保存在本机凭据库。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `mysql` | 需配置凭据（`credential_required`，`account`） | 用户在本机配置；仅支持受控单表只读查询，required_no_verify 不验证 TLS 证书。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_quant_factor_values

```python
get_quant_factor_values(
    request_id: str,
    source: Literal['auto', 'mysql', 'gsdatabase'] = 'auto',
    view: Literal['values', 'mfe_portfolio', 'mfe_profit', 'mfe_turnover', 'alpha_factor', 'fc_factor', 'legacy_factor', 'fund_factor', 'factor_performance', 'factor_ic_daily', 'factor_backtest_daily'] = 'values',
    factor_name: str | None = None,
    factor_id: int | None = None,
    index_name: str | None = None,
    schema_name: str | None = None,
    fc_name: str | None = None,
    factor_type: Optional[Literal['financial', 'trading', 'barra']] = None,
    factor_table: str | None = None,
    universe: str | None = None,
    group_id: str | None = None,
    asset: str | None = None,
    symbols: str | None = None,
    trade_date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    sort_order: Literal['desc', 'asc'] = 'desc',
    cursor: str | None = None,
    limit: int | None = None,
) -> dict
```

统一查询华源 A 股因子取值与 MFE 组合（mysql），以及国盛高频 L2/传统/ETF 因子日度值、IC 与分组回测净值（gsdatabase）。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_quant_factor_values）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `source` | `string` | 可选，默认 `'auto'` | `Literal['auto', 'mysql', 'gsdatabase']` | auto=按 view 自动路由；mysql=华源因子值与 MFE 组合；gsdatabase=国盛高频因子与回测。 |
| `view` | `string` | 可选，默认 `'values'` | `Literal['values', 'mfe_portfolio', 'mfe_profit', 'mfe_turnover', 'alpha_factor', 'fc_factor', 'legacy_factor', 'fund_factor', 'factor_performance', 'factor_ic_daily', 'factor_backtest_daily']` | 华源视图：values/mfe_portfolio/mfe_profit/mfe_turnover；国盛视图：alpha_factor/fc_factor/legacy_factor/fund_factor/factor_performance/factor_ic_daily/factor_backtest_daily。 |
| `factor_name` | `string \| null` | 可选，默认 `None` | `str \| None` | `factor_name` 查询参数。 |
| `factor_id` | `integer \| null` | 可选，默认 `None` | `int \| None` | `factor_id` 查询参数。 |
| `index_name` | `string \| null` | 可选，默认 `None` | `str \| None` | `index_name` 查询参数。 |
| `schema_name` | `string \| null` | 可选，默认 `None` | `str \| None` | `schema_name` 查询参数。 |
| `fc_name` | `string \| null` | 可选，默认 `None` | `str \| None` | `fc_name` 查询参数。 |
| `factor_type` | `string \| null` | 可选，默认 `None` | `Optional[Literal['financial', 'trading', 'barra']]` | `factor_type` 查询参数。 |
| `factor_table` | `string \| null` | 可选，默认 `None` | `str \| None` | `factor_table` 查询参数。 |
| `universe` | `string \| null` | 可选，默认 `None` | `str \| None` | `universe` 查询参数。 |
| `group_id` | `string \| null` | 可选，默认 `None` | `str \| None` | `group_id` 查询参数。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `asset` 查询参数。 |
| `symbols` | `string \| null` | 可选，默认 `None` | `str \| None` | `symbols` 查询参数。 |
| `trade_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `trade_date` 查询参数。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `sort_order` | `string` | 可选，默认 `'desc'` | `Literal['desc', 'asc']` | `sort_order` 查询参数。 |
| `cursor` | `string \| null` | 可选，默认 `None` | `str \| None` | `cursor` 查询参数。 |
| `limit` | `integer \| null` | 可选，默认 `None` | `int \| None` | `limit` 查询参数。 |

#### 返回字段（get_quant_factor_values）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_quant_factor_values）

```json
{
  "name": "get_quant_factor_values",
  "arguments": {
    "request_id": "quant-val-001",
    "view": "alpha_factor",
    "schema_name": "orderbook_env_rolling",
    "limit": 20
  }
}
```

#### 底层已接入数据源（get_quant_factor_values）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `gsdatabase` | 需配置凭据（`credential_required`，`account`） | 已接入国盛证券金工官方 OpenAPI v1 与宏观模块：7 大高频 L2/逐笔因子簇（115 因子）、7 合成信号、275 传统因子、14 个 A 股指增与 ETF 资金流轮动组合持仓权重、16 风格与中信/ETF 行业赔率趋势拥挤度、六周期/美元流动性/外资情绪/多资产 ETF 配置与资产择时；凭据保存在本机凭据库。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `mysql` | 需配置凭据（`credential_required`，`account`） | 用户在本机配置；仅支持受控单表只读查询，required_no_verify 不验证 TLS 证书。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_risk_model

```python
get_risk_model(
    request_id: str,
    view: Literal['info', 'exposure', 'return', 'cov', 'specific_return', 'specific_risk', 'barra_factor_return'] = 'exposure',
    asset: str | None = None,
    factor_name: str | None = None,
    category: str | None = None,
    trade_date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    cursor: str | None = None,
    limit: int | None = None,
) -> dict
```

查询华源 Barra CNE6 51 个风格与行业风险因子（暴露/收益/协方差/特质风险）及国盛 Barra 因子收益。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_risk_model）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `view` | `string` | 可选，默认 `'exposure'` | `Literal['info', 'exposure', 'return', 'cov', 'specific_return', 'specific_risk', 'barra_factor_return']` | 华源 Barra CNE6（info/exposure/return/cov/specific_return/specific_risk）或国盛 Barra 因子收益（barra_factor_return）。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `asset` 查询参数。 |
| `factor_name` | `string \| null` | 可选，默认 `None` | `str \| None` | `factor_name` 查询参数。 |
| `category` | `string \| null` | 可选，默认 `None` | `str \| None` | `category` 查询参数。 |
| `trade_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `trade_date` 查询参数。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `cursor` | `string \| null` | 可选，默认 `None` | `str \| None` | `cursor` 查询参数。 |
| `limit` | `integer \| null` | 可选，默认 `None` | `int \| None` | `limit` 查询参数。 |

#### 返回字段（get_risk_model）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_risk_model）

```json
{
  "name": "get_risk_model",
  "arguments": {
    "request_id": "risk-model-001",
    "view": "info",
    "limit": 20
  }
}
```

#### 底层已接入数据源（get_risk_model）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `gsdatabase` | 需配置凭据（`credential_required`，`account`） | 已接入国盛证券金工官方 OpenAPI v1 与宏观模块：7 大高频 L2/逐笔因子簇（115 因子）、7 合成信号、275 传统因子、14 个 A 股指增与 ETF 资金流轮动组合持仓权重、16 风格与中信/ETF 行业赔率趋势拥挤度、六周期/美元流动性/外资情绪/多资产 ETF 配置与资产择时；凭据保存在本机凭据库。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `mysql` | 需配置凭据（`credential_required`，`account`） | 用户在本机配置；仅支持受控单表只读查询，required_no_verify 不验证 TLS 证书。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### get_quant_portfolios_signals

```python
get_quant_portfolios_signals(
    request_id: str,
    view: Literal['ai_scores', 'overview', 'portfolio_list', 'portfolio_performance', 'portfolio_backtest_daily', 'portfolio_holdings', 'fund_portfolio_list', 'fund_portfolio_performance', 'fund_portfolio_backtest_daily', 'fund_portfolio_holdings', 'style', 'industry', 'style_latest', 'industry_citic_latest', 'industry_etf_latest'] = 'overview',
    model: Literal['pred_alpha', 'score_v4_new', 'score_version5', 'score_1d', 'score_hk', 'scores', 'score_v4', 'indextiming'] = 'pred_alpha',
    portfolio_name: str | None = None,
    universe: str | None = None,
    style: str | None = None,
    industry_type: Literal['citic', 'etf'] = 'citic',
    industry: str | None = None,
    asset: str | None = None,
    symbols: str | None = None,
    trade_date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    sort_order: Literal['desc', 'asc'] = 'desc',
    cursor: str | None = None,
    limit: int | None = None,
) -> dict
```

统一查询华源深度学习 AI 选股打分与指数择时，以及国盛 A 股指增/ETF 轮动组合持仓绩效与风格/行业轮动图谱。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（get_quant_portfolios_signals）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `view` | `string` | 可选，默认 `'overview'` | `Literal['ai_scores', 'overview', 'portfolio_list', 'portfolio_performance', 'portfolio_backtest_daily', 'portfolio_holdings', 'fund_portfolio_list', 'fund_portfolio_performance', 'fund_portfolio_backtest_daily', 'fund_portfolio_holdings', 'style', 'industry', 'style_latest', 'industry_citic_latest', 'industry_etf_latest']` | ai_scores=华源深度学习 AI 打分；portfolio_*/fund_portfolio_*/overview=国盛指增与 ETF 轮动组合；style*/industry*=国盛风格与行业轮动图谱。 |
| `model` | `string` | 可选，默认 `'pred_alpha'` | `Literal['pred_alpha', 'score_v4_new', 'score_version5', 'score_1d', 'score_hk', 'scores', 'score_v4', 'indextiming']` | `model` 查询参数。 |
| `portfolio_name` | `string \| null` | 可选，默认 `None` | `str \| None` | `portfolio_name` 查询参数。 |
| `universe` | `string \| null` | 可选，默认 `None` | `str \| None` | `universe` 查询参数。 |
| `style` | `string \| null` | 可选，默认 `None` | `str \| None` | `style` 查询参数。 |
| `industry_type` | `string` | 可选，默认 `'citic'` | `Literal['citic', 'etf']` | `industry_type` 查询参数。 |
| `industry` | `string \| null` | 可选，默认 `None` | `str \| None` | `industry` 查询参数。 |
| `asset` | `string \| null` | 可选，默认 `None` | `str \| None` | `asset` 查询参数。 |
| `symbols` | `string \| null` | 可选，默认 `None` | `str \| None` | `symbols` 查询参数。 |
| `trade_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `trade_date` 查询参数。 |
| `start_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `start_date` 查询参数。 |
| `end_date` | `string \| null` | 可选，默认 `None` | `str \| None` | `end_date` 查询参数。 |
| `sort_order` | `string` | 可选，默认 `'desc'` | `Literal['desc', 'asc']` | `sort_order` 查询参数。 |
| `cursor` | `string \| null` | 可选，默认 `None` | `str \| None` | `cursor` 查询参数。 |
| `limit` | `integer \| null` | 可选，默认 `None` | `int \| None` | `limit` 查询参数。 |

#### 返回字段（get_quant_portfolios_signals）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（get_quant_portfolios_signals）

```json
{
  "name": "get_quant_portfolios_signals",
  "arguments": {
    "request_id": "quant-port-001",
    "view": "overview",
    "limit": 20
  }
}
```

#### 底层已接入数据源（get_quant_portfolios_signals）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `gsdatabase` | 需配置凭据（`credential_required`，`account`） | 已接入国盛证券金工官方 OpenAPI v1 与宏观模块：7 大高频 L2/逐笔因子簇（115 因子）、7 合成信号、275 传统因子、14 个 A 股指增与 ETF 资金流轮动组合持仓权重、16 风格与中信/ETF 行业赔率趋势拥挤度、六周期/美元流动性/外资情绪/多资产 ETF 配置与资产择时；凭据保存在本机凭据库。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `mysql` | 需配置凭据（`credential_required`，`account`） | 用户在本机配置；仅支持受控单表只读查询，required_no_verify 不验证 TLS 证书。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

### search_quant_papers

```python
search_quant_papers(
    request_id: str,
    view: Literal['papers', 'concepts', 'graph', 'gs_reports'] = 'papers',
    query: str | None = None,
    domain: str | None = None,
    market: str | None = None,
    methodology: str | None = None,
    paper_id: str | None = None,
    node_type: str | None = None,
    schema_name: str | None = None,
    factor_name: str | None = None,
    sort_by: Literal['date', 'citations'] = 'date',
    limit: int | None = None,
) -> dict
```

检索华源 4,190 篇金工论文、概念标签与知识图谱，或国盛高频因子簇 PDF 研报清单。 具体数据源与凭据约束见下方「底层已接入数据源」。

#### 输入参数（search_quant_papers）

| 参数名 | 类型 | 必填 / 默认值 | 输入格式与约束 | 说明 |
| --- | --- | --- | --- | --- |
| `request_id` | `string` | 必填 | 正则 `^[A-Za-z0-9_.:-]{1,64}$` | 幂等请求标识；同键同参复用原查询，改参拒绝。 |
| `view` | `string` | 可选，默认 `'papers'` | `Literal['papers', 'concepts', 'graph', 'gs_reports']` | papers/concepts/graph=华源 4,190 篇金工论文与知识图谱；gs_reports=国盛因子簇 PDF 研报清单。 |
| `query` | `string \| null` | 可选，默认 `None` | `str \| None` | `query` 查询参数。 |
| `domain` | `string \| null` | 可选，默认 `None` | `str \| None` | `domain` 查询参数。 |
| `market` | `string \| null` | 可选，默认 `None` | `str \| None` | `market` 查询参数。 |
| `methodology` | `string \| null` | 可选，默认 `None` | `str \| None` | `methodology` 查询参数。 |
| `paper_id` | `string \| null` | 可选，默认 `None` | `str \| None` | `paper_id` 查询参数。 |
| `node_type` | `string \| null` | 可选，默认 `None` | `str \| None` | `node_type` 查询参数。 |
| `schema_name` | `string \| null` | 可选，默认 `None` | `str \| None` | 国盛因子簇库名（view=gs_reports 时必填，如 corr_alpha_set1）。 |
| `factor_name` | `string \| null` | 可选，默认 `None` | `str \| None` | `factor_name` 查询参数。 |
| `sort_by` | `string` | 可选，默认 `'date'` | `Literal['date', 'citations']` | `sort_by` 查询参数。 |
| `limit` | `integer \| null` | 可选，默认 `None` | `int \| None` | `limit` 查询参数。 |

#### 返回字段（search_quant_papers）

| 字段名 | 类型 | 单位 / 口径 | 说明 |
| --- | --- | --- | --- |
| `id` | `string` | 查询 ID | MCP 返回 `id`，用 `rwb_datahub_status(query_id=id)` 读取快照。HTTP 成功响应直接提供 `query_id`、`dataset_id` 和 `rows`。 |
| `manifest.fields` | `object` | 依源声明 | 返回字段单位、币种与口径字典，未知项保持 `null`。 |
| `as_of` / `retrieved_at` | `string \| null` | ISO 8601 | 源观测截止时间与实际采集时间（不自动代表 PIT）。 |
| `limitations` / `missing` | `list[str]` | 状态清单 | 如实记录采样限制、缺口或凭据约束。 |

#### 调用示例（search_quant_papers）

```json
{
  "name": "search_quant_papers",
  "arguments": {
    "request_id": "quant-papers-001",
    "view": "papers",
    "query": "订单簿",
    "limit": 10
  }
}
```

#### 底层已接入数据源（search_quant_papers）

| 优先级 | 来源 ID | 凭据 / 依赖 | 覆盖范围 | 实际提供的字段 | 已知限制 |
| --- | --- | --- | --- | --- | --- |
| 1 | `gsdatabase` | 需配置凭据（`credential_required`，`account`） | 已接入国盛证券金工官方 OpenAPI v1 与宏观模块：7 大高频 L2/逐笔因子簇（115 因子）、7 合成信号、275 传统因子、14 个 A 股指增与 ETF 资金流轮动组合持仓权重、16 风格与中信/ETF 行业赔率趋势拥挤度、六周期/美元流动性/外资情绪/多资产 ETF 配置与资产择时；凭据保存在本机凭据库。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |
| 2 | `mysql` | 需配置凭据（`credential_required`，`account`） | 用户在本机配置；仅支持受控单表只读查询，required_no_verify 不验证 TLS 证书。 | 见冻结快照 `manifest.fields` | 未配置凭据时保持 fail-closed。 |

---

## CLI 调用入口（./rwb data）

终端无需启动 Web 服务，即可直接复用同一套 10 域 48 工具 DataHub 契约（快照隔离写入 `datahub_system/cli/`）：

```bash
./rwb data domains                              # 查看 10 个业务域概览
./rwb data tools --domain stock_data            # 按域列出规范工具与可用性
./rwb data describe get_stock_quote             # 查看单个工具 JSON Schema 与数据源
./rwb data run get_stock_quote --arg assets='["600519.SH"]'  # 进程内直接执行并输出冻结行
./rwb data catalog --json                       # 查看当前实例来源就绪度与能力目录
```

## 入站 MCP 协议配套工具与 OAuth 权限分级

入站 MCP（`/mcp`）对外暴露两级主 OAuth scope（不再在发现元数据中主动广告已废弃的 `rwb.data.query`；为保持已有授权兼容，服务端继续识别旧 `rwb.data.query` 别名用于 `rwb_datahub_status` / `rwb_datahub_cancel`，但旧 `rwb.data.query` 令牌不会静默升级为 `rwb.data.configured`）。除 48 个十域业务工具外，协议层固定提供以下 **10 个 `rwb_*` 配套工具**：

| 工具 | 所需 Scope | 参数概要 | 返回与效果 |
| --- | --- | --- | --- |
| `rwb_capabilities_list` | `rwb.read` | 无参数 | 返回 `tools`、`scope`、`execution=false`、`contexts` 与已批准资料能力元数据（不触发外部取数）。 |
| `rwb_datasets_list` | `rwb.read` | `context_id` | 列出指定授权上下文内已获准分享的冻结数据集 `object_id` 列表。 |
| `rwb_dataset_read` | `rwb.read` | `context_id`、`dataset_id`、`offset=0`、`limit=100`、`view="rows"` | 读取已冻结行或 `manifest`（`limit` 最多 500），读取前校验原件与行文件 SHA-256。 |
| `rwb_source_read` | `rwb.read` | `context_id`、`file_id`（可选）、`offset=0`、`limit=12000` | 省略 `file_id` 列批准原文；传入时读取已校验冻结 UTF-8 原文片段。 |
| `rwb_datahub_catalog` | `rwb.read` + `rwb.data.configured` | 无参数 | 列出当前账号 `callable` 且 `allowed` 的来源、已实现绑定与 `business_domains` 十域目录（超预算时自动折叠 Schema 并指引 `rwb_datahub_describe_tool`）。 |
| `rwb_datahub_status` | `rwb.read` + `rwb.data.configured`（兼容旧别名 `rwb.data.query`） | `query_id`、`offset=0`、`limit=100` | 读取当前授权查询状态与冻结结果分页；`status=completed` 仅代表执行结束，须单独核对 `data_success`、单位与缺失。 |
| `rwb_datahub_cancel` | `rwb.read` + `rwb.data.configured`（兼容旧别名 `rwb.data.query`） | `query_id` | 取消当前授权的准确在途查询，保留已完成数据且不自动重取。 |
| `rwb_datahub_browse_domains` | `rwb.read` + `rwb.data.configured` | `domain_id`（可选） | 按十域浏览精简业务目录与核心直出标记（混合发现模式）。 |
| `rwb_datahub_describe_tool` | `rwb.read` + `rwb.data.configured` | `tool_name` | 按需获取单个业务工具的完整 JSON Schema 与所属域元数据。 |
| `rwb_datahub_execute_tool` | `rwb.read` + `rwb.data.configured` | `tool_name`、`arguments` | 在相同 OAuth 与冻结快照门禁下按名称执行任意已注册业务工具。 |

同一个 `request_id` 仅用于完全相同的输入参数；超时先查 `rwb_datahub_status`，不盲目重复提交。旧版 raw 查询入口已彻底移除。以下以 `rwb_dataset_read` 作为只读冻结档案读取契约样本：

### rwb_dataset_read

```python
rwb_dataset_read(
    context_id: str,
    dataset_id: str,
    offset: int = 0,
    limit: int = 100,
    view: Literal["rows", "manifest"] = "rows",
) -> dict
```

读取一个已获准数据集的冻结行或 manifest（所需 Scope：`rwb.read`）；返回 `items`、`offset`、`limit`、`total`、`partial`（只要 `offset > 0` 即可能为 `true`，不等同于 `has_more`）、`manifest`、`manifest_sha256`、`rows_sha256`、`fragment_sha256`、`fragment_encoding`（`utf8_json_compact`）。原件损坏或变更时返回 `frozen_rows_changed` / `frozen_rows_invalid`，不降级。

```json
{
  "name": "rwb_dataset_read",
  "arguments": {
    "context_id": "<context_id>",
    "dataset_id": "<object_id>",
    "offset": 0,
    "limit": 10,
    "view": "rows"
  }
}
```

## 后续工具与数据源接入规划（Roadmap）

当前 DataHub 业务工具体系已完成 **方案 A + 1A** 统一收敛（10 个业务域、48 个规范工具；`available: 31`、`credential_required: 17`、`qa_only: 0`、`planned: 0`），并实现厂商无关多源聚合（华源金工 MySQL 量化数仓、国盛金工 GSDatabase、知丘 31 项卖方研报/纪要/公众号/盈利预测/产业链数据集全面接线）。

| 阶段 | 状态 | 范围与里程碑 |
| --- | --- | --- |
| Phase 1 · 10 域 47 工具收敛与零死桩 | 已完成 | 保持 Wind 七大核心域 + 3 个扩展域（`derivatives_data` / `industry_alt_data` / `quant_factor_data`），彻底清理 `qa_only` / `planned` 死桩与厂商前缀工具名，拆清 `analytics_data` 3 工具（`get_database_schema` / `query_database_table` / `query_external_dataset`）。 |
| Phase 2 · 机构数据源与知丘全量能力接入 | 已完成 | 完成知丘多账号防封池（6 账号 + 白天工作时间窗口）与 31 项数据集接线、华源金工 488 因子/Barra CNE6/论文库接入、国盛金工 GSDatabase L2 高频因子簇/指增/宏观择时接入。 |
| Phase 3 · 债券/衍生品公开源与回测 PIT 增强 | 规划中 | 持续扩充 `bond_data`、`derivatives_data` 与 `industry_alt_data` 的可核验公开及受管机构数据源覆盖，并在本地 WorkDisk 分区仓中完善多源 PIT 与版本追溯。 |

## 相关指南

- [连接 MCP 客户端并读取已授权资料](../../../outputs/research-web-architecture/guide-mcp.html)
- [数据字段与口径](../../../outputs/research-web-architecture/reference-data.html)
- [HTTP API · DataHub 与交接](../../../outputs/research-web-architecture/reference-api-datahub.html)
- [HTTP API · MCP Registry](../../../outputs/research-web-architecture/reference-api-mcp.html)
