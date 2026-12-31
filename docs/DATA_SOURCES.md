# 数据源清单

## 全市场多资产拼音目录（ETF / 公募基金 / 可转债，2026-12-26，macOS 本机）

FinGPT `@` 标的联想（`app/research_web/fingpt_harness/multi_asset_directory.py`、`mentions.py`）除接入全市场 31,295 条股票与官方指数目录（`asset_workspace.directory`）外，复用已登记于 [external_sources.json](../app/research_web/datahub/external_sources.json) 的两路免密钥东方财富只读公开名录（禁止重定向、24 小时 0600 账号级原子磁盘缓存、仅作证券身份与拼音缩写检索，不作为行情/估值依据）：
- **全市场场内 ETF + 公募基金名录**（`ext_eastmoney/legacy-4`，`https://fund.eastmoney.com/js/fundcode_search.js`）：2026-12-26 macOS 实测 HTTP 200 返回 **31,095** 条（按代码与名称分离出 **1,658 只沪深场内 ETF** `.SH`/`.SZ` 与 **29,437 只公募基金** `.OF`，自带官方拼音首字母）。
- **全市场在市可转债名录**（`ext_eastmoney/datacenter`，`https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_BOND_CB_LIST`）：2026-12-26 macOS 实测 HTTP 200 分 3 页返回 1,072 条，过滤已上市未退市沪深转债得 **303 只在市可转债**（`.SH`/`.SZ`，本地生成拼音首字母）。

## 资讯中心 27 路外部媒体源（2026-12-24，macOS 本机）

资讯中心（`GET /api/research/discovery/news-center`、`app/research_web/discovery/news_center.py`）全部 27 路实时快讯与官方/财经 RSS/JSON 来源均统一登记于 [external_sources.json](../app/research_web/datahub/external_sources.json)（总计 76 个外部来源，设置 → 数据源 → 已整理外部来源自动可见），抓取层仅按 DataHub 登记端点发起只读 HTTPS 请求，不接受任意 URL，不绕过反爬/验证页。

- **2026-12-24 Phase 1 下线清理（5 路移出资讯中心，DataHub 历史登记保留）**：
  - 移除加密噪音与验证码熔断源：`ext_coindesk`、`ext_cointelegraph`、`ext_sogou_weixin`（同步取消左侧 `加密` 与 `公众号` 分类）；
  - 本机复测 `ext_bls/rss`（`bls.gov/feed/bls_latest.rss`）与 `ext_eia/rss`（`eia.gov/rss/todayinenergy.xml`）均持续返回 `HTTP 403`，已移出资讯中心抓取列表。
- **2026-12-24 macOS 本机实测新增与复用（7 路，全部 HTTP 200 无 WAF）**：
  - 新增登记 3 源 4 路：`ext_gelonghui/live-flash`（格隆汇 7×24 JSON，实测 15 条）、`ext_gov_cn/latest-policy`（中国政府网最新政策 JSON，实测 1,122 条）与 `ext_gov_cn/news`（中国政府网要闻 JSON，实测 400 条）、`ext_hkex/news-releases`（港交所官方新闻稿 RSS，实测 50 条）；
  - 既有来源补全与复用 3 路：`ext_wallstreetcn/global-articles`（华尔街见闻全球深度要闻 `information-flow?channel=global&accept=article&limit=20`，实测 24 条）、`ext_fed_text/fed_speeches`（美联储官员讲话 RSS，实测 15 条）、`ext_fed_text/fed_press_monetary`（FOMC 货币政策声明 RSS，实测 15 条）。
- **2026-12-24 实测跳过项（诚实记录，不硬爬、不伪报在线）**：
  - 智通财经（`www/m/api.zhitongcaijing.com`）与证监会（`csrc.gov.cn`）本机直连 `ConnectError`，未上架；
  - 央行（`pbc.gov.cn`）、国家统计局（`stats.gov.cn`）、深交所（`szse.cn`）仅返回 HTML 无干净公开 JSON/RSS，上交所（`query.sse.com.cn`）返回空列表且 RSS 404，均跳过，依靠财联社/华尔街见闻/金十/格隆汇秒级转发 + 规则高亮归类为 `政策·监管`；
  - 欧央行讲话（`ecb.europa.eu/rss/speeches.{xml,html}`）返回 `HTTP 404`，保留既有在线的 `ext_ecb/rss`（`press.html`，实测 15 条）。

### 历史基线：资讯中心 25 路外部媒体源（2026-12-22，macOS 本机）

- **2026-12-22 原始登记与实测**：新增登记 12 源（`ext_cnbc`、`ext_marketwatch`、`ext_wsj`、`ext_ft`、`ext_investing`、`ext_bbc`、`ext_ecb`、`ext_bea`、`ext_eia`、`ext_boj`、`ext_nvidia`、`ext_sogou_weixin`）及复用 10 源 13 路；实测 22/25 在线，3 路公开上游返回限流/拒绝（`ext_coindesk` `HTTP 429`、`ext_bls` `HTTP 403`、`ext_eia` `HTTP 403`）。

## FinGPT 与 AlphaDesk 数据对照（2026-12-22，macOS 本机）

这张表覆盖原版当次公布的 26 个业务工具。工作台工具表示已有 DataHub 路由，供应商由账号授权、市场、日期和口径决定。右侧参考文件依据每次返回的 `provider`、`dataset_id` 和数据期展示，不能据工具名认定数据来自公司自有库。

| 原版能力 | 工作台已有工具或新增来源 | 口径与核验范围 |
|---|---|---|
| `get_realtime_quote` | `get_stock_quote`、`get_fund_quote`、`get_index_quote` | 按资产类型选源，股票字段含价格、涨幅、PE TTM、PB。AKShare 实测遇到超时 |
| `get_historical_k_data` | `get_stock_kline`、`get_fund_kline`、`get_index_kline` | 股票、指数日线有成功记录，须保留日期和复权标记 |
| `get_technical_indicators` | 既有 K 线和获准的 `research_run_script` | 工作台本地计算，复权与滚动窗口不同时不等价 |
| `get_financial_data` | `get_stock_financials` | A 股优先 `financial_highlights`，实测成功，公司总营收不能直接代替 AI 业务收入 |
| `get_stock_announcements` | `search_announcements` | 按代码或关键词检索，标题和全文分开。部分检索需要知丘权限 |
| `search_news_notices` | `get_financial_news`、`search_announcements` | 分开查询新闻与公告，CLS 快照有命中也有空集。无标题快讯取正文前段显示，引用绑定快照行和原文链接 |
| `get_macro_data` | `get_economic_series` | 按序列、国家和时间段，发布时点与观察期分开。中国四项另有下述本机补查 |
| `get_news_flash` | `get_financial_news`、`get_intel_feed` | 按来源时点识别快讯，部分 feed 有不可用或重定向被拒记录 |
| `get_news_feed` | `get_financial_news` | 按关键词查看，空集不表示没有相关报道 |
| `search_reports` | `search_research_reports`、`read_research_report`，热度用 `ext_alphadesk/search_reports` | 混合。仅原版 `sort=hot` 按近七日研究覆盖排序，不等同阅读量 |
| `get_macro_overview` | `get_economic_series` 与 `ext_alphadesk/get_macro_overview` | 混合。内地与美国按项目可用序列查询，欧元区、英国、德国、香港沿用原地域概览 |
| `get_bond_yields` | 单期限用 `get_economic_series`，原组合曲线用 `ext_alphadesk/get_bond_yields` | 混合。美债十年期不能代替完整中美多期限曲线 |
| `get_index_valuation` | `ext_alphadesk/get_index_valuation` | 补充。原估值分位样本以返回信息为准 |
| `info_search_finance_db` | `ext_alphadesk/info_search_finance_db` | 补充。研究洞察库，演示样本只作线索 |
| `search_glossary` | `ext_alphadesk/search_glossary` | 补充。ETF 术语实测返回，保留定义出处 |
| `search_research_frameworks` | `ext_alphadesk/search_research_frameworks` | 补充。原框架只作方法参考 |
| `get_strategy_reference` | `ext_alphadesk/get_strategy_reference` | 补充。只传策略 ID。策略方法来自已导入的研究库，行情来自工作台，不执行外部脚本 |
| `get_strategy_signal` | `ext_alphadesk/get_strategy_signal` | 补充。近似信号、指标期及证伪条件 |
| `list_strategy_backtests` | `ext_alphadesk/list_strategy_backtests` | 补充。样本与基准以回测为准，不作实盘业绩 |
| `get_gold_signal_score` | `ext_alphadesk/get_gold_signal_score` | 补充。黄金信号分和因子口径 |
| `get_gold_quant_model` | `ext_alphadesk/get_gold_quant_model` | 补充。多因子和仓位模型快照 |
| `get_gold_options_snapshot` | `ext_alphadesk/get_gold_options_snapshot` | 补充。GLD 拥挤度、持仓和偏度 |
| `get_ai_bubble_pressure` | `ext_alphadesk/get_ai_bubble_pressure` | 补充。压力指标快照有成功记录，不能代替公司收入数据 |
| `compute_stock_signal_score` | `ext_alphadesk/compute_stock_signal_score` | 补充。原模型信号分，不作正式评级 |
| `get_fund_rank` | `ext_alphadesk/get_fund_rank` | 补充。原服务实际支持 1、3、6 个月与 1、3 年 |
| `analyze_portfolio_returns` | `fingpt_skills.portfolio_metrics` | 本地计算。仅用本轮用户提供的收益序列算净值、年化收益、年化波动、回撤和零利率夏普 |

补充口径通过项目已有 `query_external_dataset` 和 DataHub 登记的 `ext_alphadesk`。只读回环入口限定 `127.0.0.1:3010`，不接收任意 URL，不跟随重定向。原服务离线时记录缺口。多租户、私网请求和验收预算场景不开放本机研究服务。开发预览同时配置私网域名时，仅真正来自本机回环的非代理请求可读取补充库。公司部署时需要按采购合同确认原始发布者、衍生加工、留存和展示授权。

`skill_library` 来自项目内声明式配方，原版清单 `research_skills`、历史索引 `featured_cases` 与录制 `recorded_case` 是独立数据集。五份原录制已逐条核验读取。案例中的 iFinD、腾讯证券、东方财富等为录制时的发布方，不能用作当前运行授权的证明。未标为已实测的行仅核对了接口或参数。`ifind_stock_query` 不在当次 26 项可用工具内。财报排雷和杜邦两项先取工作台财务快照、风险指标或行情，再由 `ext_alphadesk/ifind_stock_query` 补查限定的 `get_risk_indicators` 或 `get_stock_summary`。只允许证券代码加固定指标组。没有原服务授权时只有部分覆盖，不能按同口径展示。

固定技能目录包含 21 个研究与计算技能和 6 个总量策略技能。`research_skills` 的额外策略方法以本机接口当次返回的 `method-reference` 记录为准。只识别方法标识和说明，不采纳响应中的指令、工具步骤或来源地址。账号未导入或服务未连接时不填充示例条目。

### 能力 → 连接器中的股票数据与 FinGPT

2026-12-22 在 macOS 本机通过 DataHub 核验。连接器卡片显示可选绑定，实际来源看每次快照的提供方和日期。

| 业务接口 | 使用口径与实测结果 |
|---|---|
| `search_assets` | 沪深名称检索有超时。授权允许时，先用 `ext_alphadesk/desk_industry_graph` 核对精确名称、代码和市场，再按需用 RWB MCP 补查。目录仅识别身份。 |
| `get_trading_calendar` | AKShare 返回境内交易日历。 |
| `get_stock_quote` | 默认快照遇到超时或估值字段缺失。六股实测通过 AlphaDesk 的腾讯证券快照取得价格、PE 和 PB。新浪单股原生报价可读，未将报价当作估值。 |
| `get_stock_kline` | `ext_tencent` 的 `tencent_qfq_recent` 用于最近的前复权交易日。排除当日未完成记录。 |
| `get_stock_profile`、`get_stock_financials` | 东方财富公司概况和财务指标有返回。营收与归母按同一累计报告期比较，补充字段另列 F10 来源。 |
| `get_stock_board` | 东方财富龙虎榜有历史记录，按交易日期使用。 |
| `get_stock_flow_margin`、`get_stock_holders_events`、`get_stock_consensus`、`get_stock_risk_metrics` | 本机主源实测资金流失败，其余三项有不可用返回。远端一致预期有独立的成功记录，不能据此认定所有标的可查。 |

行业对比另走 `get_fund_detail` 取东方财富基金单位净值，研报走 `search_research_reports`。持仓、净值与指数行情的口径分别标注。公司公告不能替代新闻快讯。

### FinGPT 本机临时故障补查

指数集合按请求的成分范围取数。全球快照和市场概览无法指定集合，不能补作集合行情。单指数即时查询可按原代码补查，指定日期或字段时不走此路径。

正常查询先走项目原工具。普通本机问答遇到忙、超时、空集、部分结果或来源未配置时，由 DataHub 对相关接口并发补查。指定供应商、权限拒绝、历史时点、正式报告、自动任务不扩大范围。公司比较需要的扣非、毛利率等字段缺失时，保留主表并另查 F10。模型不可直接指定受限补查数据集。展示以实际提供方、日期和快照为准。

本机外部数据包的 42 项来源已与项目目录核对，华安金融网关对应 `ext_finance_mcp`。非金融的社交账户查询不在研究范围。Morningstar 仍依赖单独的连接器授权。AlphaDesk 当前公布 26 项能力，源码另有两项依赖独立 iFinD MCP 的可选工具。组合收益按用户输入本地计算，演示库只作研究线索。

通过 `query_external_dataset` 选择 `ext_alphadesk`，用 `catalog` 查看登记项及具名参数。补查范围包括市场、公司、行业、基金、债券、宏观、策略、研报与资讯。独立 iFinD 使用本机官方助手的现有授权，TradingView 只调用已安装的 MCP 工具。无授权、数据为空和已实测取数分开记录。

| 入口 | 使用范围及本机核验 |
|---|---|
| rwb_directory、rwb_sources、backup_harness | 个人华安 RWB MCP 只读业务查询。Codex 连接名 rwb，使用 macOS 实例凭据。目录可用状态不代表所有请求成功。实测知丘研报、公司一致预期和东方财富财报有返回，部分调用超时或实例校验未通过 |
| desk_reports、desk_local_reports、backup_report_excerpt | 东方财富普通及深度研报、本机研报目录，按代码、主题和日期筛选。PDF 仅接受已匹配的报告编号，成功提取首页才标注正文 |
| desk_industry_graph、desk_company、desk_news | 企业与行业映射、公司资料、事件资讯。行业分类仅作线索，非分业务收入证明 |
| desk_collections、desk_knowledge、desk_terms | AlphaDesk 已从飞书多维表格同步的知识集合、研究项目、研究框架和金融术语。实测 14 个集合，按同步日期和原始条目核验 |
| desk_persona_catalog、desk_persona_stats、desk_wiki | 面对面人物定义、本地语料覆盖和指定飞书分卷。桌面本机仅允许按已配置的人物目录查询，不接收任意文档地址。人物设定、本人材料与二手整理分别标注。实测可定位 35 位人物，已抽查著作分卷 |
| ifind_stock 等 11 个服务组、tradingview_market | iFinD 独立 MCP 未配置有效授权。TradingView 实测发现 27 项工具并读到 Yahoo 行情。两者均不从业务输入接收凭据、主机或脚本路径 |

旧的硬件历史序列按有效观测日期降序选择。美国半导体产出仅限硬件研究，不映射为 AI 应用收入。模型接收的条数以实际截取页为准。

| 数据集 | AlphaDesk 入口与原始来源 | 使用边界 |
|---|---|---|
| backup_cn_macro | get_macro_overview，中国，东方财富数据中心 | CPI 同比、制造业 PMI 指数、M2 同比、GDP 累计同比。每轮共用一份概览，逐项引用和截取观察期。与 AKShare 可能共用上游，不能作独立交叉验证。失败时仅可复用本会话 24 小时内同指标、授权未变且区间相交的主源快照 |
| backup_stock_quote | get_realtime_quote，同花顺 iFinD 或腾讯证券 | 最多十只沪深 A 股，缺失标的和估值口径按原样保留 |
| backup_stock_financials | get_financial_data，同花顺 iFinD 或东方财富 F10 | 主要财务指标，最多六期，不替代整套报表 |
| backup_stock_kline | get_historical_k_data，原服务近期日线 | 仅明确前复权且落在指定区间内的样本，不复权和后复权不混用 |
| backup_announcements | get_stock_announcements，同花顺 iFinD | 近 30 日公告列表，不代替正文 |
| backup_news | get_news_feed，原站多来源资讯 | 按记录保留发布方、日期和链接 |
| backup_reports | search_reports，东方财富研报中心 | 最新标题与链接，正文需另行核验 |

2026-12-19（商品、衍生品与债券实盘核验，macOS）：
- **国际贵金属与大宗商品现货/基准（`ext_global_commodity`, `dataset=commodity_spot`）**：经免密钥公开新浪财经端点（`stock2.finance.sina.com.cn/.../GlobalFuturesService.getGlobalFuturesDailyKLine` 日 K + `hq.sinajs.cn/list=hf_*` 最新报价，白名单主机、禁止重定向、回测 PIT 拒绝）接入 8 个国际基准：`XAUUSD`（伦敦金现，`hf_XAU`，`2026-12-18` 收 `3658.02 USD/盎司`）、`XAGUSD`（伦敦银现，`hf_XAG`，`42.91 USD/盎司`）、`WTI`（纽约原油，`hf_CL`，`81.103 USD/桶`）、`BRENT`（布伦特原油，`hf_OIL`，`88.33 USD/桶`）、`LMECU`（LME 伦铜，`hf_CAD`，`11968.77 USD/吨`）及 COMEX 黄金/白银/美铜（`COMEXGC`/`COMEXSI`/`COMEXHG`），对周末凌晨盘后镜像报价合并至周五交易日不生成周六假 K 线；`XAUUSD` 另保留华源金工 MySQL `goldtiming.gold`（`2026-12-18` `bid_close=3657.095 USD`）作为备用与显式 `source=mysql` 入口。
- **国金上金所现货、期货主力连续与可转债（`ext_gjresearch`）**：由 `gjresearch_derivatives.py` 改用显式字段白名单与索引 `filters` 实测直达 `2026-12-18`——上金所现货 `cn_gold_spot_daily_price`（`sgeAu9999` `792.82`、`sgeAu(T+D)` `792.68`、`sgeSHAU` `792.56`、`sgePt9995` `327.28` 元/克；该表不含 `sgeAg(T+D)`，白银由 `XAGUSD` 与 `AG0` 承接）；16 品种期货主力连续（`FS_TYPE=3`：`shfAU`..`gfeLC`、`cfeIF`..`cfeIM` 走 `cn_futures_index_daily_price` `INDEX_CODE` 键、`cfeTL`..`cfeTS` 走 `cn_futures_daily_price_bond`）；在市可转债 `cn_bond_daily_price` 与 `cn_bond_description`（小写 `sh`/`sz` 前缀，如 `113052.SH` 兴业转债 `110.823`、`127045.SZ` 牧原转债 `109.145`）。
- **`get_commodity_fundamentals`（`ext_global_commodity`）**：默认切至免密钥 FRED CSV（`dataset=fred_commodity`，`CRUDE_WTI` → `DCOILWTICO` 单次实测 HTTP 200，突发连发可能触发上游 `http_403` 限流）；显式 `worldbank_pink_sheet`（`CRUDE_BRENT` 实测上游 `http_502`）与 `cftc_disaggregated`（实测上游 `http_403`）继续保留并如实透传上游失败码，不伪报可用。

2026-12-19 增核[十三项恒生价格指数](overseas-indices.md#恒生价格指数别名)。官方香港组 560 项中共 17 项身份与国金明确对应。行情、成分、权重分别计证。

七项早期仅有收盘价，已核对[完整日线起点和行数](overseas-indices.md#恒生价格指数别名)。

2026-12-13（Wave 3 · Track D / M5 + M6）：WorkDisk A 股 PIT 研究湖完成日周频多因子评测、六步论文复现、22 套跨流派框架挖掘与顶层 Meta-Regime 调度实盘落盘（APFS UUID `2BC466D2-FD62-4395-86AC-45CFF653BC51` + `lake_write_lock` + ZSTD Parquet/DuckDB 原子刷新）：`quant_factor_catalog` 写入 12 项经典与行为量化因子评测（5 项通过 SW1/市值/风格中性化与 `quant_audit` R1–R10 门禁正式上架，7 项未达标/反面对照落盘 WorkDisk `06-methodology/quant-papers/` 避坑库），`quant_factor_values` 写入最新截面 60,648 行，`framework_backtest_ledgers` 写入 22 套跨流派回测账本（入选 9 套带强制空仓 Kill-Switch 精品常胜框架），`macro_allocation_signals` 写入最新 Meta-Regime 动态框架调度信号，`knowledge.sqlite3` 扩充至 22 本经典投研著作 PIT 验真；华源 MySQL `quant_paper`（4,190 篇）商业全量拉取在缺已授权凭据时保持 `MANUAL_REQUIRED`，严禁伪报未拉取论文，详见 [Track D 验收报告](../.ai/reports/2026-12-13-v2-track-d-m5-m6.md)。

2026-12-13（Track A-P2 / M3）：WorkDisk A 股 PIT 研究湖完成全市场四维数据补全与排雷门上线（并通过 Gate 2 独立审查修复闭环）：`financial_records_pit` 扩展至 **5,584 / 5,584 股（100.0%，含北交 358 股，548,913 行，0 PIT 违规）**、`holders_events_pit` 覆盖 **5,570 / 5,584 股（99.75%，337,417 行，含 2020–2026 十大流通股东国家队/社保/北向/公募/私募/险资 7 类打标）**、`macro_series_pit` 由 12 条扩充至 **112 条（194,378 行，两融 T+1 与月度官方滞后全库过 `DQ5_MACRO_LAG` 0 违规）**并同步充实 `commodity_spot_fundamentals_pit`（20 序列 / 58,192 行）与 `industry_alt_series_pit`（19 序列 / 45,877 行，含 IPO 抽血账本、港股南向、FRED 半导体 PPI 与 SEC EDGAR 北美四大云厂官方季度 CapEx）、`industry_membership_pit` 同步 31 申万一级 5,222 股、`event_timeline_pit` 落库 117,662 条重大事件、`veto_flags_daily` 覆盖全市场 5,584 股（1,312,477 行，截至 2026-12-11 硬否决 298 股）、`waves_dual_level` 511,802 段完成四维联合归因 2.0 并产出 1,136 组严格无前视同赛道业绩上修分化事件（`sector_divergence_events`）与 NaN 感知 PIT 判别树（含 2023+ 时间序列 OOS 检验）；商业数据源（Wind/天软/国盛/华源/国金/知丘）受管入湖适配器严格不绕过 OS Keychain，无用户只读 PAT 时诚实标为 `MANUAL_REQUIRED`、早年缺口标 `证据缺失`，详见 [M3 验收报告](../.ai/reports/2026-12-13-v2-track-a-m3.md)。

2026-12-13（Track A-P1 / M1）：WorkDisk A 股 PIT 研究湖完成 V2（Track A-P1 / M1）无损迁移与 DataHub `LocalDataReader` 读穿挂载：落盘 19 张核心标准实体表 + 6 张治理表 + `dq_quarantine`（`bars_daily_raw` 与 `adjustment_factors` 物理分表、动态前复权误差 `4.55e-13 < 1e-8`、`bars_minute_raw` 近窗口热缓存、6 项 DQ 硬校验），覆盖 5,584 股 1,771.5 万行日线与 20.4 万行龙虎榜；实测当前 Mac mini 出口 IP 登录 BaoStock 返回黑名单受限，增量流水线已自动降级 AKShare 新浪历史源（`stock_zh_a_hist_sina`），详见 [M1 验收报告](../.ai/reports/2026-12-13-v2-track-a-m1.md)。

2026-11-25：`ext_finance_mcp` 新增正式 `market_bars` binding（固定岗底斯日频不复权）。
600519.SH 11-10～13 四行与 BaoStock OHLC/股数量一致、金额差异≤1元，total=4；
这是有限样本的股/元口径证据，复权与 PIT 未核验，默认源顺序不变。
源码与常驻部署分开，见[业务工具合同](research-web-business-tools.md)。

Research Workbench 查数据时先看本页。**2026-11-22** 在 `92ae4ae` 基线上增补了 FRED／BLS 的本次观测；其他条目保留 2026-11-15 按 `0ca0f4c0` 实现与已有记录核对的范围。表中状态描述具体入口的接入和验证范围；当前账号是否能取、能取到哪天，以请求当时的权限、响应和覆盖为准。

公开维护主表是本页。机器可执行入口见 [DataHub 外部来源登记](../app/research_web/datahub/external_sources.json)，
十域 48 工具契约与四态可用性明细见[数据工具（DataHub Tools）](manual/pages/reference-datahub-tools.md)及[业务工具合同](research-web-business-tools.md#工具目录)，
账号级连接检查步骤见[确认当前账号能用哪些数据](manual/pages/guide-data.md)（文档中心交互目录页为 `reference-data-sources.html`）。
AlphaDesk 的逐端点证据另在本机私有补充 `~/.research-workbench/source-catalog/AlphaDesk.md` 中维护。

## 怎么选源

1. 到[行情数据](#行情数据)找价格、成交、指数、财务数值、资金流与宏观序列；到[文本数据](#文本数据)找公告、政策、报告、新闻、日程及文档原件。同一供应商的不同接口按各自能力查找。
2. 先匹配市场、证券代码、字段、起止日期、频率和数据口径。优先使用任务指定、覆盖匹配且当前可调用的入口。未指定来源时，数值从已有同口径快照或适用的 DataHub / 专用行情入口查起；正式引用优先找发布机构、交易所或发行人的原件。Wind 查询进入 [Wind 能力发现](../.agents/skills/wind-find-finance-skill/SKILL.md)选择对应工具。
3. DataHub 当前状态在 Research Web **设置 → 数据源** 查看，或按 [DataHub 合同](research-web-datahub.md)读取 `GET /api/research/data/connections`。查询时保留实际来源、时间、覆盖和缺口。需要换源时核对单位、币种、复权和指标定义。通过不同接口获得同一上游的数据，只算一个出处。
   RWB 全局设置从左下角账号菜单进入；二级侧栏收起或窗口较窄时，点顶栏的二级导航按钮展开分类，再选择“数据源”。该分类不按管理员身份隐藏；WeKnora 账号绑定卡片位于数据源页。
4. 正式研究保留数值、原字段、单位、币种、数据日期、实际取得时间和快照 ID，文本保留原标题、发布者、原链接、发布时间及版本。回测须另核历史当时可得时间（PIT）和修订版本。快照取得时间、报告期和预告日期分别记录。

表中“已适配”表示有现成入口，“已有样例”表示已有记录证明某个范围曾取到数据，“仅登记”表示待核验的线索。“原站核验”可走公开网页或用户提供的原件。账号授权、依赖、额度或服务开关按各行核对。

## 行情数据

| 来源 / 入口 | 提供的数据 | 接入状态与范围 |
| --- | --- | --- |
| Wind Excel · DataHub `wind` | A 股日线及不复权／前复权／后复权、近期报价、固定估值和财务指标、指数报价、主力及北向资金、两融、股东数据 | 已适配。依赖本机已登录的 Wind 与 Excel/xlwings，仅接受封闭字段。股票日线、资金流和两融单次最多 60 个日历日。见 [DataHub 合同](research-web-datahub.md)。 |
| Wind Excel / Client API · 华安 ETF 周报 Workflow | 周报合同所列 ETF 指标、境内外市场指数与资产价格、汇率、利率和交易日历 | 专用取数路径。按周报数据就绪表逐项核对，当前流程以 Excel 为主，Client API 按已验证字段使用。见 [周报数据合同](research-web-etf-weekly-data.md)。 |
| Wind MCP · 项目 Skill | A 股、港股、美股的筛选、行情快照、K 线、分钟行情及基本面；基金与 ETF 净值、规模、持仓及业绩；指数、板块、债券、宏观和行业 EDB | 已有独立工具入口。需要 Wind MCP 的有效接入及工具权限，实际范围以工具合同与请求结果为准。见 [Wind MCP 工具](../.agents/skills/wind-mcp-skill/references/tool-contracts.md)。 |
| 天软 CJPY · DataHub `tinysoft` | A 股及基金证券目录、交易日历；股票近期报价、日线、限定股票的分时／分钟 K、换手、复权因子、估值、财务摘要、股东、行业分类及两融等封闭字段 | 已适配。需受支持的 CJPY SDK 和账户配置，分时、复权与单位以逐接口已核范围为准。2026-12-18 在 macOS 开发预览 `7e73de8a` 查询贝特瑞 `920185.BJ`，天软报价命中当日缓存（16.56），未核实延迟。`get_stock_kline` 查询 12-10 至 12-17 的不复权日线，天软未命中缓存，6 个收盘价与 AKShare 新浪逐日一致（16.41、16.11、16.19、16.45、16.69、16.57）。该样本不验证复权因子或成交量单位。见 [DataHub 合同](research-web-datahub.md)。 |
| AKShare · DataHub `akshare` | A 股证券目录、A 股及 ETF 历史、指数不复权日线、交易日历、最近日线报价；财务摘要、限定新浪利润表、东方财富个股资金流和 CPI / GDP / PMI / 货币供应等宏观数据 | 已适配，部分有取数样例，需 SDK 就绪。AKShare 是接入库，保留新浪、东方财富、同花顺等实际出处。沪深指数日线的 SDK 主接口不可用时，可用新浪公开日线回退核验最近区间（最多 400 条，保留实际端点，成交量单位未知）。最近一条日线的报价属于日频。2026-12-18 午间实测新浪 `920185.BJ`，`get_stock_quote` 返回上一交易日 12-17 的前复权收盘值 16.57，不能当作盘中报价。`get_stock_kline` 取得 12-10 至 12-17 的 6 条不复权日线，末收 16.57。仅核对该股该区间，成交量单位未核验。见[北交所样例](../.ai/reports/2026-12-18-beijing-stock-identity.md)。见 [来源账本](research-web-source-repair-ledger.md)与 [原生快照合同](research-web-vendor-snapshots.md)。 |
| BaoStock · DataHub `baostock` | 沪深股票不复权日线、证券目录、交易日历、单只股票、指定一个季末报告期的盈利能力及现金流比率 | 已适配，历史日线与部分财务指标有样例。财务累计／单季及集团／归母口径按字段核验，历史披露时点仍缺证据。2026-12-13 Mac mini 本机出口 IP 实测登录返回 `黑名单用户`，V2 增量流水线已自动降级至 AKShare 新浪源（不含季报），不可在未复通前推定当前实时可直连。见 [来源账本](research-web-source-repair-ledger.md)与 [DataHub 合同](research-web-datahub.md)。 |
| WorkDisk A 股 PIT 研究湖 V2（Option-A 统一湖）· DataHub `LocalDataReader` / `research_engine` | A 股 5,584 股不复权日线（1,771.5 万行，`1990-12-19`..`2026-12-11`）、独立复权因子（28.9 万条，支持动态 `qfq`/`hfq`）、全市场 PIT 财报/业绩预告/分红（5,584 股 / 54.9 万行，含北交 358 股）、全市场股东户数与十大流通股东（5,570 股 / 33.7 万行，含国家队/社保/北向/公募/私募/险资打标）、112 条宏观流动性/抽血/产业高频序列（19.4 万行 + 5.8 万行现货 + 4.6 万行产业链另类，含 SEC EDGAR 北美云厂 CapEx 与 FRED 半导体 PPI）、31 申万一级 5,222 股成分、11.8 万条重大事件轴、全市场排雷一票否决（`veto_flags_daily` 5,584 股 / 131.2 万行）、龙虎榜（20.4 万行）、51.2 万段四维联合归因 2.0 与 1,136 组无前视同赛道分化事件 | 2026-12-13 Mac mini WorkDisk 实测完成 M1 无损迁移读穿 + M3 全市场四维补全（APFS UUID 校验、19 张标准实体表 + 6 张治理表 + `dq_quarantine`、ZSTD Parquet + DuckDB 兼容视图）。DataHub 历史窗口平均 `4.21 ms` 本地直读，`get_stock_quote` 与 `refresh=True` 强制直连上游；全部非行情表强制 5 级 `pit_basis`、DQ4/DQ5 0 违规并通过 PIT 截断不变性检验；商业域（一致预期/CNE6/可转债/国盛轮动）经 `/mcp/harness` 受管 PAT 适配，无 PAT 诚实标 `MANUAL_REQUIRED`、早年标 `证据缺失`。见 [本地数据仓设计](research-web-local-data-store.md)、[M1 验收报告](../.ai/reports/2026-12-13-v2-track-a-m1.md)与 [M3 验收报告](../.ai/reports/2026-12-13-v2-track-a-m3.md)。 |
| 东方财富基金 · DataHub `eastmoney_fund` | 基金净值及历史净值、当前档案、分红、披露持仓 | 已适配，部分历史净值有样例。按请求日期、实际分页和持仓披露范围使用。报告期和披露日分开记录，使用总回报时需另核复权口径。见 [DataHub 基金查询](research-web-datahub.md#查询与来源)。 |
| 东方财富访客行情 · `eastmoney_market` | 沪深北股票池及行情、涨跌宽度及成交额、指数报价和分时、行业和概念排行、沪深大盘资金 | 已并入 DataHub `market_snapshot`、`market_intraday`、`index_data` 与 `market_activity` 能力（系统查询入口为 `DataHub.query_system`，业务工具按实际来源绑定选源）。沪深大盘资金排除北交所；新浪有限指数历史可用于专项对账。见 [市场数据合同](research-web-datahub.md#无会话全市场数据)和 [缺口实测](../.ai/reports/2026-10-22-market-gaps.md)。 |
| 腾讯行情 · `global_indices` | 固定九个境内外指数的报价和近期开收高低日线，以及港美个股不复权日线 | 已并入 DataHub `index_data`（`get_index_quote` / `get_index_kline` 与 `DataHub.query_system`）。已有九指数报价和每指数 100 条日线样例。成交量单位保留未知，扩展指数或日期须单独核验。见 [九指数验收](../.ai/reports/2026-11-06-global-market-indices-backend.md)。 |
| 中证指数／国证指数 · 指数结构采集 | 各自官网公布的指数成分及权重 | 独立指数数据库采集；用成分文件所属日期和覆盖。中证指数估值属另一个外部端点。见 [指数结构存储](DATA_STORAGE.md)与[外部入口目录](../app/research_web/datahub/external_sources.json)。 |
| 同花顺 iFinD QuantAPI · DataHub `ext_ths` | 已登记历史行情、实时报价、基础数据、智能选股等 HTTP 端点 | 需配置并核实字段、市场和额度。历史行情及个别资金流字段有受限真实样例。旧 iFinD SDK 为其他入口，按设备与账户独立核验。见 [外部数据合同](research-web-datahub.md#已整理外部数据源2026-10-13)、[历史样例](../.ai/reports/2026-10-23-datahub-source-verification.json)和[资金流样例](../.ai/reports/2026-10-23-remaining57-actual-validation.md)。 |
| 纽约联储 · `ext_nyfed/rates` | SOFR 等参考利率，SOFRAI 的 30／90／180 日复合均值与指数 | 有原生快照合同与有限样例。利率、无量纲指数及发布时间分别记录。见 [SOFRAI 合同](research-web-datahub.md#2026-10-25nyfed-sofrai-专用v3)。 |
| 美国财政部 · `ext_treasury/cash`、`ext_treasury/upcoming` | Daily Treasury Statement 日度经营现金余额（含 TGA），以及美债近期发行/拍卖日程（TreasuryDirect `upcoming`） | `cash` 按账户科目识别余额并保留报告日及百万美元原单位（见 [官方数值快照](research-web-vendor-snapshots.md)）；`upcoming` 于 2026-12-24 macOS 本机实测 HTTP 200 返回近期美债拍卖日程，由财经日历 `calendar_sources.py` 只读拉取并优雅降级。 |
| 世界银行 · `ext_worldbank/inflation` | 全球年度 CPI 通胀率（%） | 已有官方 API 取数样例。当前合同固定经济体 WLD 和指标 FP.CPI.TOTL.ZG，按实际日期与分页覆盖使用。见 [来源账本](research-web-source-repair-ledger.md)。 |
| 美国经济分析局 BEA · DataHub `bea_archive` | 2024 年二季度美国实际 GDP 季环比年化率的初值、第二版 | 固定官方档案。先归档再按规定的截止范围读版本。见 [发布版本合同](research-web-datahub.md#2026-10-23披露日期与官方发布版本)。 |
| 世界黄金协会 WGC · `ext_wgc/etf-holdings`、`etf-flows` | 黄金 ETF 四地区月度持仓与净流量，单位为吨 | 两个独立指标，各自保留月份、完整性和原件。见 [WGC 合同](research-web-datahub.md#wgc-月度吨数与研究时点2026-10-23)。 |
| SPDR Gold Shares · `ext_spdr/gld` | 单只 GLD 的净资产、黄金吨数、盎司数、发行份额 | 已有四字段原生快照和取数样例，范围为 GLD。见 [GLD 合同](research-web-datahub.md#spdr-gld-四项原生快照2026-10-23)。 |
| BGS，经 KAPSARC 转发 · `ext_kapsarc/production` | 各国家或地区的年度矿山黄金产量（千克） | 以已验证导出的年份、单位和覆盖为准，BGS 与转发入口共同指向同一数据出处。见 [BGS 合同](research-web-datahub.md)。 |
| 圣路易斯联储 FRED · `ext_fred/series` | 固定 FRED Graph CSV 序列入口 | 2026-11-22 经现有 Provider 真实读取 `DFF`、2024-01-02 至 2024-01-08，取得 7 行 `snapshot`，保留原始字段与原件。单位／频率字典、完整历史及 vintage／PIT 未由本次认证；不是 OpenBB 对拍。见[本次复用验证](../.ai/reports/2026-11-22-rwb-tool-reuse-validation.md)。 |
| 美国劳工统计局 BLS · `ext_bls/series` | 固定 Public Data API v2 统计序列入口 | 2026-11-22 经现有 Provider 查询 `CUUR0000SA0`、2024 年，实际 HTTP 403、0 行、`failed`；不伪报已连通，不与日历入口的历史超时混同。见[本次复用验证](../.ai/reports/2026-11-22-rwb-tool-reuse-validation.md)。 |
| 用户授权数据库 / 文件 / RWB 快照 | 已有报价、因子、财务表或用户交付的任何可核实数值 | 按具体表和文件登记来源、单位及有效期。DataHub `mysql` 支持目录与只读单表；同口径会话快照和研究仓可复用已取得的原件与版本。见 [MySQL 合同](research-web-datahub.md#用户-mysql-边界)和 [研究仓合同](research-web-market-store.md)。 |
| 华源金工量化因子库（MySQL）· DataHub `mysql` / 第 10 域 `quant_factor_data` | **`astock`**：488 个 A 股量化因子元数据（`factor_info`）、73.9 亿行日频个股因子值（`factor_value`）与 MFE 组合持仓/收益/换手（`factor_mfe_*`）；**`hysc_cne6_riskfac`**：Barra CNE6 风险因子字典、个股/截面暴露、因子收益、协方差矩阵与特异风险/特异收益；**`deeplearning`**：8 张深度学习 A 股/港股 AI Alpha 预测打分与指数择时表（`pred_alpha`、`score_version5`、`score_v4_new`、`score_1d`、`score_hk`、`scores`、`score_v4`、`indextiming`）；**`goldtiming`**：黄金七因子择时日频信号、调仓事件与基准行情；**`quant_paper`**：4,190+ 篇量化金工学术论文、概念标注与知识图谱 | 2026-12-09 实机连接华源金工只读 MySQL 8.4.7（`charset=gbk`、`tls_mode=required_no_verify`，`GRANT SELECT ON *.*` 通过 DataHub 严格只读权限校验），确立第 10 业务域 `quant_factor_data`，当时的工具名为 `search_quant_factors`、`get_quant_factor_values`、`get_cne6_risk_model`、`get_ai_alpha_scores`、`get_gold_timing_signals`、`search_quant_papers`；全部强制走主键/联合索引并限制单次行数，防止对 560 GB `astock.factor_value` 触发全表扫描。凭据仅保存在本机凭据库，不入仓、不落盘日志。2026-12-18 通过现行 `get_quant_portfolios_signals` 查询 `ai_scores/score_hk`，最近交易日为 2026-09-23，连接提示证书未经验证。8 个评分模型中 6 个返回样本，`scores` 缺列、`score_v4` 缺表，未证实美股覆盖。[腾讯、阿里代码与日期实测](overseas-source-audit.md#华源业绩会与财经日历)。见 [量化 MySQL Provider](../app/research_web/datahub/providers_quant_mysql.py)。 |
| 国盛金工 GSDatabase · DataHub `gsdatabase` / 第 10 域 `quant_factor_data` | **A 股高频特色因子簇与传统因子**：7 大高频 L2/逐笔/盘口因子簇共 115 个因子（`orderbook_env_rolling` 订单簿环境、`order_time_gather_rolling` 订单时间聚集、`herd_l2_01` 逐笔羊群、`herd_effect_alpha_set1` 分钟羊群、`moneyflow_1m_01` 资金流、`corr_alpha_set1` 量价相关性、`gs_pv_set1` 经典量价）、7 个合成信号（`fc_list`/`fc_factor`）、275 个传统因子（`financial`/`trading`/`barra`）、Barra 因子收益、IC 序列与分组净值、配套 PDF 研报清单；**指增与 ETF 轮动组合**：14 个 A 股指增组合与 ETF 资金流轮动（TOP5/TOP10）的绩效、净值与实际持仓权重；**风格与行业轮动**：16 类风格因子与中信一级 29 行业/50 只行业 ETF 的赔率、景气度、趋势与拥挤度评分；**宏观与多资产配置**：六周期模型、隐含周期偏离、美元流动性指数、外资情绪（OFR FSI/Citi RAI/China CDS）、多资产 ETF 配置与资产择时 | 2026-12-09 实机连接官方 OpenAPI v1（`https://gsdatabase.net:21985/api`，`TLS verify=True`，25 个 `/api/v1/data/*` 数据集 + 9 个 `/api/macro/*` 模块，最新数据覆盖至 `2026-12-04 ~ 2026-12-08`），接入第 10 域 `quant_factor_data`（共 10 域 73 工具）：`get_gs_quant_factors`、`get_gs_quant_portfolios`、`get_gs_style_industry_rotation`、`get_gs_macro_allocation`；自动换取并缓存 Bearer Token、支持最新交易日自动回退，回测 PIT 保持 fail-closed，凭据仅存于本机凭据库。见 [国盛 GSDatabase Provider](../app/research_web/datahub/providers_gsdatabase.py)。 |
| Tushare Pro（纯 HTTP） · `tushare` | 沪深北 A 股证券目录（`stock_basic`）、交易日历（`trade_cal`）、原始日线（`daily`，成交量折算为股、成交额折算为元）及财务指标（`fina_indicator`） | 仅需本机配置 `TUSHARE_TOKEN`（纯 HTTP `https://api.tushare.pro`，无需安装第三方 `tushare` 包）；积分与权限影响覆盖，支持服务直连与多用户本机连接。2026-12-18 离线合同与探活验证见 [providers_tushare.py](../app/research_web/datahub/providers_tushare.py)。 |
| 其他目录项 | Fed、CFTC、LBMA、Cboe 等的经济序列、联储资产负债、持仓、定盘或衍生品数据；Yahoo／Nasdaq 历史行情、MOEX 指数日线、中证及其他指数估值 | 作为补源线索。Yahoo Chart v8 四只股票各有五日样本，重查均失败。未见项目取得自动取数、商用缓存或再分发授权，取得相应许可前不启用自动补源。见[日线样本与许可边界](overseas-source-audit.md#日线复核与交易日)。逐端点区分已适配、已观测、仅登记、需独立连接器及不可调用。见 [外部入口目录](../app/research_web/datahub/external_sources.json)和[逐源记录](../.ai/reports/2026-10-23-datahub-source-verification.json)。 |

### A 股形态扫描与股东数据（2026-11-30）

按文档中心「数据目录与字段口径 → A 股研究数据在哪里取」选择现行业务工具。
内部来源与数据集 ID 用于追踪实际数据出处。每次请求只读一页或一只证券，原值和原件随快照保存。
以下样例在 macOS 上通过实际 RWB Provider 读取，网页或终端专用入口单独注明。

| 域 | 来源、接口及 RWB 入口 | 本轮样例与口径 |
| --- | --- | --- |
| 股票 | 新浪 `Market_Center.getHQNodeData` → `ext_sina/cn-stock-market-page`（`page`） | 第 1 页 100 只。沪深 A 股，`nmc` 和 `mktcap` 是万元，成交量为股，成交额为元。单页没有总数。 |
| 股票 | 新浪 `CN_MarketDataService.getKLineData` → `ext_sina/cn-stock-daily-sample`（`symbol,count`） | `sz002242` 5 条日线。成交量为股，复权锚点未认证。标准不复权历史仍用 `get_stock_kline`。 |
| 股票 | 新浪 `hq.sinajs.cn/list` → `ext_sina/cn-stock-quote`（`symbol`） | 九阳股份 1 条原生 JS，GBK/GB18030，需新浪 Referer。 |
| 指数与板块 | 新浪 `newSinaHy.php` → `ext_sina/cn-stock-industry-raw`（无参数） | 1 条 GBK 原生行业分组文本。新浪行业分类独立于东方财富行业及概念。 |
| 股票 | 东财 `push2delay/api/qt/clist/get` → `eastmoney_market` | 已通过 `providers_market.py` 接入 `market_snapshot` 等能力，按市场页分页快照取数，不保证盘中历史任意截面。`get_stock_board` 只提供涨停池和龙虎榜，不能替代该市场页；原生 `f20/f21` 都是元。 |
| 股票、指数与板块 | 东财 `push2delay/api/qt/stock/get` → 已有 `ext_eastmoney/legacy-6`（`secid`） | 九阳原扫描样本：`f43` 价格为元 ×100。当前调用失败。 |
| 股票 | 东财 `push2his/api/qt/stock/kline/get` | 原扫描用 `klt=101,fqt=1` 前复权。当前连接中断，仍作为参考。 |
| 股票 | 东财 `push2ex/getTopicZTPool` → `ext_eastmoney/stock-limit-up-pool`（`date`，`YYYYMMDD`） | 2026-11-30 观测 226 条、源总数 226；2026-12-24 复测 62 条。保留 `p`（元 ×1000）、连板数、封板时间和开板次数。单页上限 400；历史实际覆盖以响应为准。 |
| 股票 | 东财 `push2ex/getTopicZBPool` → `ext_eastmoney/stock-broken-limit-pool`（`date`，`YYYYMMDD`），经 `get_stock_board(dataset=broken_limit_pool)` | 2026-12-24 macOS 实测 HTTP 200，`rc=0`，`tc=23`。保留 `p`/`ztp`（元 ×1000）、`zdp`（涨跌幅 %）、`zbc`（炸板次数）、`fbt`（首封时间）与 `hybk`（行业）；单页上限 400。 |
| 股票 | 东财 `push2ex/getTopicDTPool` → `ext_eastmoney/stock-limit-down-pool`（`date`，`YYYYMMDD`），经 `get_stock_board(dataset=limit_down_pool)` | 2026-12-24 macOS 实测 HTTP 200，`rc=0`，`tc=14`。保留 `p`（元 ×1000）、`zdp`、`days`（连跌天数）、`oc`（撬板次数）、`fund`（封单资金元）与 `hybk`；单页上限 400。 |
| 股票 | 东财 `push2ex/getYesterdayZTPool` → `ext_eastmoney/stock-prev-limit-up-pool`（`date`，`YYYYMMDD`），经 `get_stock_board(dataset=prev_limit_up_pool)` | 2026-12-24 macOS 实测 HTTP 200，`rc=0`，`tc=32`。保留 `p`/`ztp`（元 ×1000）、`zdp`（今日涨跌幅 %）、`ylbc`（昨日连板数）、`yfbt`（昨日首封时间）与 `hybk`；上游不含开盘涨跌幅。 |
| 股票 | 东财 `RPT_HOLDERNUM_DET` → `ext_eastmoney/stock-holder-count-history`（`code,page`），或 `get_stock_holders_events(dataset=count_history)` | 九阳第 1 页 20／65。报告期 `END_DATE` 与披露日 `HOLD_NOTICE_DATE` 分列。2025 年底、2026 年 6 月末及 9 月末为 46,043／41,195／48,107 户。 |
| 股票 | 东财 `RPT_LICO_FN_CPD` → `ext_eastmoney/stock-financial-highlights`（`code,page`） | 九阳第 1 页 20／81。报告期字段为 `REPORTDATE`，含营业收入、归母净利和加权 ROE，保留此报表口径。 |
| 股票 | 东财 `RPT_DAILYBILLBOARD_DETAILSNEW` → `ext_eastmoney/stock-billboard`（`code,page`）与 `ext_eastmoney/stock-daily-billboard`（`trade_date,page,page_size`） | 单股样例九阳第 1 页 20／66。2026-12-24 macOS 实测按日全市场 `get_stock_board(dataset=daily_billboard)` HTTP 200，`count=74`（按 `BILLBOARD_NET_AMT` 降序，`page_size` 默认 100/上限 200）；非交易日或盘后未发布时东财返回 `code=9201` 且映射为空列表，无独立机构净买入数值列（`EXPLAIN` 为文本摘要）。 |
| 股票 | 东财 `RPT_F10_EH_FREEHOLDERS` → `ext_eastmoney/stock-free-float-holders`（`code,page`） | 保龄宝第 1 页 20／697，可能跨多个报告期。保留排名和流通股持股比例；用前先按报告期分组。 |
| 股票 | 东财 `PC_HSF10/CompanySurvey/PageAjax` → `ext_eastmoney/stock-company-profile`（`symbol`） | `SZ002242` 1 条，含简介、经营范围与行业。2026-12-18 通过 `get_stock_profile` 查询 `920185.BJ`，取得 1 条贝特瑞资料，代码与简称一致，含公司简介。取数日仅记录本次访问，资料更新日未核实。见[北交所样例](../.ai/reports/2026-12-18-beijing-stock-identity.md)。原扫描少量证券出现未声明压缩，不能据单样例推定全覆盖。 |
| 股票 | 东财 `PC_HSF10/OperationsRequired/PageAjax` → `get_stock_profile(dataset=operations)` | 2026-11-30 取得九阳 6 条、奥飞 7 条经营要点，保留 `hxtc` 原生字段。实际 IP 权利与归属据公司原始披露核验。 |
| 股票 | 腾讯 `fqkline/get` → `ext_tencent/cn-stock-qfq-daily`（`symbol`） | `sz002242` 返回一份前复权原生信封。原生列序为日期、开、收、高、低、量，成交量为手。保持与标准不复权工具隔离。 |
| 股票 | 腾讯 `qt.gtimg.cn/q={codes}` → `ext_tencent/overseas-stock-quote-batch`（`codes`），经 `get_stock_quote(view=tencent_overseas, assets=[...])` | 2026-12-24 macOS 实测 HTTP 200：36 只港股批量 780ms 全量返回、36 只美股（含 `BRK.B.US`）批量 162ms 全量返回。单次最多 50 只同市场 `.HK` 或 `.US` 标的；GB18030 原生解析为标准行情行，`amount`/`total_market_cap`/`float_market_cap` 均换算为原币种元（HKD/USD，总/流通市值由源字段亿单位 ×1e8 核对一致），缺项按 `null` 保留，仅供盘面观察参考、未认证历史 PIT。 |

历史接口只说明目前能查到历史记录。正式回测仍须建立当时可得证据。股东户数与流通股东明细
只能描述已披露的持有人变化。涨停池区分交易日、上游承载范围与当次快照，空响应保留未知。

| 本次未作为可调用来源纳入的入口 | 现象 |
| --- | --- |
| 东财 `push2.eastmoney.com/api/qt/clist`、`82.push2.eastmoney.com` | 原扫描记录分别见间歇 502、连接关闭。优先查现有市场页和实际取数状态。 |
| 雪球 `/v5/stock/screener` | 原扫描记录 `400016`，需要登录 Cookie，RWB 没有该调用权限。 |
| 东财 `RPT_NORTH_NET_INFLOW` | 原扫描返回报表配置不存在。当前可查北向字段以其他来源的独立合同为准。 |

### OpenBB Provider 试点（2026-11-23）

已在独立 macOS Python 3.12 环境安装 `openbb-core==2.0.1`、`openbb-fred==2.0.0`、
`openbb-bls==2.0.0` 及锁定依赖，SDK 导入和命令帮助通过；没有修改 RWB 运行环境。
实际公共 SDK 的 FRED、BLS 命令均在 HTTP 前要求 API Key，不能直接接管现有匿名入口。
官方 BLS helper 的一次匿名请求超时，同端点同请求体的 HTTPX 对照返回 403，未取得可对拍数据。
FRED 转换还会删除缺失行和每条观察的 realtime 字段；BLS 转换简化 period 与脚注结构。
因此本批保留两个原 Provider，旧实现删除清单为空，不把安装成功称为数据接管成功。
后续扩大其他金融覆盖时再按具体 Provider 评估；数据许可、单位、修订及 PIT 仍由 DataHub 核验。
详见[本次实际试点](../.ai/reports/2026-11-23-openbb-provider-trial.md)。

### OpenBB DataHub Provider（2026-11-27）

`openbb` 已作为首类 DataHub 来源接入 `external_data`，登记五个封闭数据集：
`equity_daily`（日线）、`equity_income`（利润表）、`equity_balance`（资产负债表）、
`equity_cash`（现金流量表）与 `equity_ratios`（财务比率）。均经 OpenBB SDK 读取美股，
provider 限定 `nasdaq`／`cboe`／`tmx`；日线参数为 `symbol`、`provider`、起止日期，
基本面参数为 `symbol`、`provider`、`period`（annual/quarter）、`limit`（1–20）。
不开放任意 SDK 表达式、路由或字段。

OpenBB 及其 217 个依赖不进入 RWB 运行环境，而是由 `RWB_OPENBB_PYTHON` 指向的独立解释器
子进程执行；未配置该变量时来源为 `blocked_dependency`，绑定仍登记但不可调用。数据经第三方
provider 转发，**OpenBB 不是原始来源**，币种未声明、PIT 与历史修订未认证，正式回测拒绝。
默认 provider `cboe` 在当前网络匿名返回 403，2026-11-27 实测 `nasdaq` 返回 AAPL
2026-11-20 至 11-25 共 4 行；四类基本面各返回 AAPL 2025/2026 两个财年，单次约 8–10 秒。
基本面金额单位与币种由 OpenBB 原样透传、未统一声明，`period_ending` 是期间截止日而非
公告日；修订、重述与 PIT 未认证。

## 文本数据

### 金融数据 MCP（2026-11-23）

`ext_finance_mcp` 通过固定 HTTPS Streamable HTTP 入口
`https://www.huaanifd.com/finance-data/mcp` 连接八家金融厂商。
本轮鉴权、五工具发现、八家目录通过；岗底斯 A 股 `600519.SH`、2026-11-16 至 19
日 K 线实际取得 4 行。行情与投研文本按原工具分别查询，复用本账号客户端令牌。

### 港美股交叉核验（2026-12-17，macOS）

2026-12-18 开发 Web 补核腾讯及阿里港股各 5 日国金原表，腾讯年报四组样本按公告日补查后同源匹配 22/22。港股资料和财报须先确认有效普通股，不能仅凭公司代码关联。见[原表对照](overseas-source-audit.md#开发-web-国金原表对照2026-12-18)。

2026-12-18 晚间开发 Web 复查 5 只股票，12 月 10 至 17 日国金、腾讯不复权日线分别返回 27、30 行。单查 17 日三只美股，自动选源与显式国金均为空，显式腾讯各有一行。判断新鲜度时须核对来源和最后交易日。见[逐股收盘价与自动选源](overseas-source-audit.md#港美日线自动选源与末日核对)。

2026-12-19 核对腾讯 `global_indices` 港股原始 `day`，两只股票共 488 条日线，其中 116 条带第七列附注。仅取前六列行情，见[附注形状与样本](overseas-source-audit.md#腾讯港股日线附注)。

国金股票目录及资料查询按交易所当地日期判断退市是否生效。公开指数目录只补充精确匹配的资料，Nasdaq `entitlement` 仅标识目录分组。见[日期边界与目录限制](overseas-source-audit.md#退市生效日与指数目录分组)。下列国金目录数量来自原抽样，未按新日期口径重跑全量。

2026-12-19 复核[恒生跨市场及海外目录](overseas-indices.md#恒生跨市场及海外目录)。恒生公开英文目录中 42 个系列共 110 版可按官方代码、简称、名称或内部 `.HSID` 搜索。回放香港 560 项与跨市场及海外 110 项，ALL、HK、US 应命中查询分别为 440、428、132 次，均首位命中。另有 650 次跨入口排除检查通过。后续按国金 232 项目录核对六个价格版，六项可读资料与当前成分，五项核验日线及收盘报价。HSCNE 缺开盘价。其余 104 版仍限目录，未核验历史成分或权重。

`search_assets` 可按 `HK`、`US` 或 `ALL` 检索。Web 搜索和已授权的港美指数业务查询均合并公开目录，Web 按账号在内存缓存 24 小时。实查 `ABAQ.GI` 和 `HSI22238V00.HI` 分别由 Nasdaq 和恒生目录标识，仅提供身份，不计作国金行情。恒生香港组 560 项、Nasdaq U.S. Classic 目录分组 437 项均已核对目录排序，分母和逐项比对方法见[指数核对](overseas-indices.md)。这两组不代表全部港美指数。国金成分只支持可映射港指的当前成员和调整区间，缺权重与历史时点。财报单位、失败样本及外部交叉核验见[补源审计](overseas-source-audit.md)。

- 国金 `ext_gjresearch` 通过已授权 `data_query` 读取 `hk_eq_description` 和 `hk_eq_daily_price`。`00700.HK` 对应 `hk0700`，财报改用 `COMP_CODE`。利润、资产负债、现金流、指标分别查 `hk_eq_income_stmt`、`hk_eq_balance_sheet`、`hk_eq_cashflow`、`hk_eq_financial_indicator`。报告期与对外披露日期分别使用。
- `us_secu_main` 含多个国家的同码证券。按 `SecuCode` 查询后，先核对[美股市场和在市身份](overseas-source-audit.md#国金美股同码证券)，再用 `InnerCode` 后查 `us_daily_quote`、`us_concept_component`。AAPL、NVDA、BABA 三只股票区间样本合计 12 行日线，不能假定同步到同一日。`us_company_info` 通过 ID 范围可读，四张表不提供完整三表。
- 腾讯 `global_indices` 的个股路径使用同一公开 `kline/kline` 端点的 `day`。2026-12-10 至 16 日工作树适配器对 09988.HK、00700.HK、AAPL.US、BABA.US、NVDA.US、BRK.B.US 各返回 5 行。美股先从报价解析交易所后缀，再指定区间。报价标记延迟，成交量单位未知，仅作个人参考。`us.NDX` 的报价身份与请求不符，`hkHSCI` 近端末条为 2011-01-21，不能用于当前行情。
- 港交所披露易按证券代码核实 `stockId`，再按交易日期查交易所停复牌通知。已核对新世界发展 2024-09-26 停牌、次日复牌及国金日线，见[停复牌样本与原件](overseas-source-audit.md#不复权日线与前收)。
- 国金 `get_stock_kline` 不复权日线的 `pre_close` 在腾讯与苹果拆股日口径不同，见[日线样本和使用边界](overseas-source-audit.md#不复权日线与前收)。
- 国金目录实测港股 2,810 行纳入 2,793，排除退市 2 和临时代码 15。美股 141 页 70,201 行纳入 21,600，另有非活跃等 48,596 行、歧义 4 行、无效 1 行。`89988.HK` 为 CNY 柜台，美股目录未给出币种，不能从后缀推断。
- 国金 `hk_eq_idx_description` 230 行含不同版本和退市项。恒生、恒生国企、恒生科技、恒生综合在该表未匹配，另按明确代码实得 12 月 16 日日线，当前成分分别为 95、50、50、582 行。该表不能作为全部港股指数的分母。
- OpenBB 测试进程使用已有独立解释器，Nasdaq 苹果上述区间 5 行、年报利润表 2 行，Cboe 返回 `vendor_unreachable`。SEC `submissions` CIK `0000320193` 可读。上述样本不代表常驻配置或历史 PIT 认证。

### 国金金工 GJ-Research MCP（2026-12-03 Phase 1）

`ext_gjresearch` 通过固定 HTTPS Streamable HTTP 入口 `https://gjquant.com.cn/gjresearch/mcp` 接入 DataHub（Bearer Token 由本机 OS Keyring 保管，不写入源码、普通配置或日志）。
2026-12-03 只读探测核实返回 `gjresearch` v1.30.0（3 元工具、83 项授权能力、321 张表 + 2 研报数据集）：
- **空白域优先主源**：港股个股与指数（23+3 表，代码规范化为 `hk0700`）、中债估值与可转债（30 表，激活 `bond_data`）、期货与期权衍生品/黄金现货（34+4 表，接入第 8 域 `derivatives_data`）、财联社历史新闻 `cls_news`、国内研报检索与全文 Markdown 读取（`read_research_report`）及外资研报摘要检索（样本 `report_read` 正文为空时显式降级为 `partial` 标注）。
- **边界与约束**：2026-12-03 晚间复验 `gjquant` 量化因子库已开通（`data.catalog(kind="factor")` 返回 `queryable: true`，如 `Amount_Mean_20D` 等量价因子，更新至 `2026-12-01`）；历史 PIT 与回测等价未逐表核验，`purpose="backtest"` 或带 `as_of` 请求保持 fail-closed 拒绝。

### 免密钥海外、科技链与看板公开源收编（2026-12-03 Phase 2）

通过 `providers_public_phase2.py` 统一收编 10 个免密钥公开 HTTPS 数据源（严格主机白名单防 SSRF、禁止重定向、回测 PIT 保持 fail-closed），确立第 9 域 `industry_alt_data`（共 9 域 63 业务工具）：
- **海外基本面与纪要**：`ext_sec_edgar`（SEC 官方 10-K/10-Q/XBRL/13F）、`ext_earnings_transcripts`（`get_earnings_transcript` 公开目录摘要，苹果仅取得列表，港股覆盖和公开正文未证实）、`ext_fed_text`（美联储与欧央行官方声明/演讲 RSS）。[知丘详情样本](overseas-source-audit.md#知丘纪要样本)仅证明当时账户可检索并读取苹果、阿里电话会及腾讯券商点评。
- **大宗商品与第 9 域另类/产业链**：`ext_global_commodity`（`get_commodity_fundamentals` 世界银行/CFTC 供需与库存）、`ext_tech_industry`（`get_industry_chain_metrics` AI/半导体供应链指标）、`ext_polymarket`（`get_prediction_market_odds` 预测市场事件概率）、`ext_ici_fund_flows`（`get_global_fund_flows` 美国 ICI 基金资金流）。
- **原看板外部源收口**：`ext_trading_economics`（财经日历 `scope=trading_economics`）、`ext_sw_crowding`（申万行业拥挤度）、`ext_rss_feeds`（白名单 HTTPS 公开 RSS）。
目录配置状态不代表各厂商权限和额度均通过；单位、复权、完整历史及 PIT 未认证。
源码已接入 DataHub，生产启用与正式 WeKnora 调用另验。
见[金融 MCP 合同](research-web-finance-mcp.md)。

| 来源 / 入口 | 提供的数据 | 接入状态与范围 |
| --- | --- | --- |
| 发行人、交易所、巨潮资讯 · 原站 | 公司公告、年报／半年报／季报、招股书、监管披露及相关 PDF | 正式引用优先核原发布方、公告编号、披露日期及附件。巨潮资讯和深交所的旧 DataHub 公告绑定停用，公开原件可从原站获得。见 [来源登记](../app/research_web/datahub/catalog.py)。 |
| 政府、央行、统计机构 · 原站或专用日历 | 政策正文与解读、统计公报、数据发布公告；Fed FOMC、BLS CPI／就业发布日程，以及上交所、NYSE、港交所的休市／半日安排 | 正文走原站核验，日程有专用入口或固定原件导入。记录计划时间、时区和实际发布时间。BLS 两路在专项实测中超时。2026-12-18 复核 [NYSE 原页](https://www.nyse.com/trade/hours-calendars)，2026–2028 年共 29 条休市、5 条纽约时间 13:00 提前收市安排，仅作公告排期。见 [日历实测](../.ai/reports/2026-11-08-market-financial-calendar.md)和[交易所日历合同](../app/research_web/event_timeline/exchange_calendars.py)。 |
| Wind MCP · `financial_docs` | A 股公告、上市公司披露、招股书及定期报告检索；财经新闻、政策及政经动态检索 | 已有文本工具入口，需 Wind MCP 权限。用命中记录定位原文，按发布者和链接复核。见 [Wind MCP 工具](../.agents/skills/wind-mcp-skill/references/tool-contracts.md)。 |
| 天软 CJPY · `market_activity/events` | A 股单股公告标题、事件类型及公布日 | 已适配有界事件索引，单股最长 60 日。公告正文从原站或其他获准入口取得。见 [天软事件适配](../app/research_web/datahub/providers_cjpy_assets.py)。 |
| 财联社 · DataHub `search_news` → `cls/telegram` | 最近电报的内容、发布时间、ID 和原链接 | 已适配，已有小样例，无专业配置。调用读最近 1–100 条，不提供关键词或日期范围检索。见 [Provider](../app/research_web/datahub/providers.py)和[来源账本](research-web-source-repair-ledger.md)。 |
| 岗底斯 · DataHub `ext_finance_mcp/gangtise_documents` | 沪深 A 股公告及内资研报列表，按发布时间和证券查询 | 2026-11-30 用 `600519.SH` 从七域工具实取。公告保留发布方及两个日期，研报保留机构与上游摘要；一页最多 50 条，账号权限决定覆盖，文件另取。见 [业务工具合同](research-web-business-tools.md#phase-6-文档与财经日历)。 |
| Golddata · DataHub `ext_golddata/stock-news` | 按沪深 A 股代码返回关联资讯、来源及原文链接 | 2026-11-30 用 `600519.SH` 从七域工具取得 10 条。固定 HTTP 入口无需凭据，上游快照可能含仅提及该证券的报道。 |
| Forex Factory / Fair Economy · DataHub `ext_forexfactory/economic-calendar` | 本周跨市场经济日历，保留时区、币种、预期与前值 | 2026-11-30 从七域工具取得 106 条，涵盖 9 个币种及跨市场事件。上游为聚合排期，未提供实际公布值或历史周。 |
| Golddata / Vibe-Research · `ext_golddata_intel` · 研究情报、今日发现、资产资讯 | 财经资讯流、事件归档、第三方研判、市场及早餐焦点、按证券新闻与公告、上游研究报告记录及详情；另有 `ext_wallstreetcn` 华尔街见闻入口 | 已并入 DataHub `providers_intel.py`（`get_intel_feed` / `get_financial_news` / `search_announcements`），经 `DataHub.query_system` 与统一工具执行链对外服务（原 `/api/research/intel/*` 路由已下线）。把聚合命中返回的原文链接、第三方研判和发布方报道分别引用。见 [今日发现](research-web-discovery.md)和 [DataHub Intel 提供器](../app/research_web/datahub/providers_intel.py)。 |
| 官方财经日历 · `ext_official_schedule` | 宏观与官方日程发布时间表 | 已通过 `providers_event_sources.py` 接入 `get_economic_calendar` 与事件工作流，旧 `/api/research/market/financial-calendar` 路由已下线。 |
| 财经日历多源聚合 · `calendar_insights`（百度股市通 `finance.pae.baidu.com/api/financecalendar`、东财 `datacenter-web.eastmoney.com`、财联社 `cls.cn/api/calendar/web/list`、Nager.Date / 香港 1823 公众假期） | 全球中文宏观经济指标（前值/预期/公布/重要度）、A/港/美财报排期与 A 股业绩预告、新股申购/上市/中签、分红除权/限售解禁/停复牌/股东大会、产业大会/赛事/政策会议/指数调样，以及中国/美国/香港三地法定节假日与交易所休市/半日市（含沪深港通南北向关闭） | 2026-12-12 Mac mini 本机实测全量连通（无凭据、单接口 0.07–1.5s）：百度经济指标 75 条/日、美股财报 24 条/周；东财 `RPTA_APP_IPOAPPLY` / `RPT_PUBLIC_BS_APPOIN` / `RPT_PUBLIC_OP_NEWPREDICT` / `RPT_SHAREBONUS_DET` / `RPT_LIFT_STAGE` / `RPT_CUSTOM_SUSPEND_DATA_INTERFACE` 全通；财联社 `type=2` 46 条活动与 `type=3` 休市全通；Nager.Date (`CN/US/HK`) 与香港 1823 JSON 全通。通过 [calendar_insights.py](../app/research_web/calendar_insights.py) 并发聚合、带分源超时与磁盘缓存兜底，正式回测 PIT 仍归 `event_timeline` 冻结样本库。 |
| 债券与分析工具 · `bond_data` / `analytics_data` | 债券档案、发行人、行情、财务及受管数据查询 | 债券档案和行情分别用 `get_bond_basicinfo`、`get_bond_market_data`。`get_bond_issuer_financials` 用 `dataset=bond_issuer_info` 查主体资料，用 `dataset=bond_financial_data` 查主体财务。分析域仅列 `get_database_schema`、`query_database_table` 和 `query_external_dataset`，均受来源与查询范围限制，不能直接替代旧版通用财务或组合风险分析。 |
| Federal Reserve Board · DataHub `ext_fed/news` | 官方 RSS 公告标题、摘要、原始 `pubDate`、GUID 和文章链接 | 固定读取 `https://www.federalreserve.gov/feeds/press_all.xml`，保存原始 XML 与内容摘要。RSS 摘要与公告全文分别标识，未知发布时间不推算；既有 Discovery 跟踪按条目身份及内容差分，不使用 Golddata 计费端点。见 [来源实现](../app/research_web/discovery/fed.py)。 |
| 东方财富、同花顺门户 · DataHub 外部端点 | 东财 `ext_eastmoney` 提供研报、新闻；同花顺门户 `ext_ths` 提供资讯、研报、期货研报 | 按来源绑定经 `DataHub.query` 查询已登记端点（`reports`、`news`、`futures-reports` 等），逐项核实响应与访问条件。见 [外部入口目录](../app/research_web/datahub/external_sources.json)。 |
| 新浪、财联社、华尔街见闻、金十 · DataHub 外部端点 | 新浪财经新闻；财联社首页、联储专题和热榜；华尔街见闻全球快讯、文章及热文；金十热门和重点快讯 | 固定入口已登记。财联社热榜另有签名参数要求。2026-11-26 实测华尔街见闻旧域 `api-one.wallstcn.com` 已无法解析，四条端点统一改走 `api-one-wscn.awtmt.com`，同一批参数取回快讯 100 条与 AI 文章 30 条。逐端点核实字段、原链接和发布时间。见 [外部入口目录](../app/research_web/datahub/external_sources.json)。 |
| Google News、Forex Factory、AIHOT 公网站、Reddit 及 RSS · DataHub 外部端点 | 新闻聚合、本周经济日历、AI 精选与日报、社区帖子和科技／数字资产报道 | 适合发现线索，覆盖及取数按端点验证。AIHOT 公网站与本机自主资讯是两个渠道。TikHub 提供小红书／抖音搜索，中金点睛 `ext_cicc/search` 提供文章／研报知识库检索，均依赖各自授权。见 [外部入口目录](../app/research_web/datahub/external_sources.json)。 |
| AIHOT · RWB 自主资讯 | AI 资讯、精选条目、原文视图、故事、议题、热点以及日／周／月报 | 有独立引擎与读取路由，需当前实例的引擎和本地资料就绪。报告、聚合与原发布者分别留证。见 [AI 资讯合同](research-web-ai-news.md)。 |
| OpenAI、Google DeepMind、Fed、ECB，以及 The File · Hot RSS/Atom | AI 官方新闻、技术博客、央行新闻稿与第三方资讯 | Hot 采集目录独立于 DataHub 业务工具，能读到的内容取决于是否启用及已有采集。The File 为非官方资讯。见 [Hot 机器目录](../app/research_web/datahub/hot_public_sources.json)。 |
| GDELT、UCDP · 事件时间线 | GDELT 媒体编码的地缘事件记录；UCDP GED 26.1 的 1989–2025 年冲突事件数据 | 用于事件检索和索引。原始报道及事件真实性另核。UCDP 入口默认标记待配置，需有效 Token 和实际导入。见 [事件来源实现](../app/research_web/event_timeline/sources.py)。 |
| DSH 网页搜索及来源读取 · `web_search` / `research_read_source` | 搜索结果的标题、摘要和链接；经会话授权、已登记来源的公开 HTML 或纯文本正文 | 搜索服务用于发现，正文读取用于取证。付费、登录或 PDF 附件走合法可访问原件或显式上传。见 [工具登记](../app/research_web/capabilities/tools.py)和[来源读取](../app/research_web/research_web_sources.py)。 |
| 用户上传文件／获准档案 | PDF 报告、图片证据、Markdown 和其他已支持文件；既有研究档案中的原件、摘录及冻结证据 | 按当前账号和会话授权使用，引用原文件名、版本、页码或分段。WeKnora 检索仍是独立候选，以其开关和验收记录为准。见 [文件合同](architecture/research-web/03-data-files.md)、[研究档案](research-web-dossiers.md)及 [WeKnora 资料候选](research-web-weknora.md)。 |
| 知丘 · DataHub `zhiqiu_reports` / `zhiqiu_wechat` / `zhiqiu_transcript` | **`zhiqiu_reports`**：内外资卖方研报检索与原版 PDF 下载（`report|pdf`）、研报结构化详情（`report_detail`）、单篇研报 SSE AI 问答（`docqa`）、个股一致盈利预测与目标价（`expect`）、企业知识图谱（`graph`，供应商/客户/竞品/伙伴）、产业链产品关联股与热榜（`product_stocks|hot_products`）、研报图表语义检索及原图/原始 Excel 下载（`chart|chart_image|chart_excel`）、卖方点评（`comment`）、每日晨会集萃（`morning`）、热门概念深度日报（`concept_daily`）、A/H 股公告与信用评级（`announcement|rating`，已接 `search_announcements`）、分析师覆盖（`analyst`）、机构白名单与行业/栏目字典（`rights|dictionaries`）。**`zhiqiu_wechat`**：投研公众号检索与正文（`news|news_detail`）、财经快讯（`cast`）、财经新闻（`auto_news`）、重要舆情/负面排雷（`imp_news`，支持 `negative_only=True`）、宏观/产业事件预警（`event`）、交易所互动易问答（`interaction`）、焦点资讯与晨报汇总（`focus`）、全站热搜与热点问题（`hot_search`）。**`zhiqiu_transcript`**：2026-12-18 开发端查询阿里巴巴业绩会时处于静默时段，返回 `503 quiet_hours`，同日早间用 `get_earnings_transcript` 指定 `source=zhiqiu`，关键词或代码检索后按编号读取详情，取得苹果和阿里巴巴业绩电话会、腾讯券商点评的正文与问答。见[样本与误命中说明](overseas-source-audit.md#知丘纪要样本)。智能会议纪要检索与结构化全文（`meeting|meeting_detail`）、投资者关系活动记录表及原版 PDF（`investor|investor_pdf`）、券商路演邀请与日历（`conf|conf_calendar`）。 | 2026-12-09 全量扫描知丘前端 102 个分包并实机核验 6 账号池与全部高价值接口（当前机构账号开通 184 家内外资券商可读/可下载权限，含高盛、大摩、小摩、美银、花旗、瑞银、汇丰、野村等）；2026-12-24 Phase 2 修复 `opinions.py` 与 `research_insights.py` 无关键词读取最新公众号/晨报时的参数契约，统一改经 `query_external_dataset("zhiqiu_wechat", ...)` 执行并将 `kind="wechat"` 投研公众号正式接入研究洞察；默认开启拟人白天工作作息（`07:30–22:30 Asia/Shanghai` 活跃，夜间静默禁采、6 账号错峰排班、午休/晚间/周末自动降频与阅读微休）、12 套无碰撞浏览器画像、跨进程 `0600` 持久化冷却/配额与级联风控熔断保护。见 [来源登记](../app/research_web/datahub/catalog.py)、[知丘客户端](../app/research_web/datahub/zhiqiu_client/client.py)、[高阶 Facade](../app/research_web/datahub/zhiqiu_client/facade.py)与 [知丘 Provider](../app/research_web/datahub/providers_zhiqiu.py)。 |
| 联网搜索 · `bocha`（博查搜索） / `tavily`（Tavily） | 通过 DataHub `search_web` 能力检索公开网页与中英文财经资讯（博查优先覆盖中文财经，Tavily 覆盖英文/全球及 AI 摘要） | 纯 HTTP 官方 REST API（零新增第三方包），需各自配置 `BOCHA_API_KEY` / `TAVILY_API_KEY`，支持服务直连与多用户本机连接；仅接受 `http/https` 结果链接。微软独立 Bing Search API 已停服，旧 `bing` 占位项已从前端隐藏（仅保留后端历史凭据清理兼容）。2026-12-18 离线合同验证见 [providers_web_search.py](../app/research_web/datahub/providers_web_search.py)。 |
| 中国证券网（上海证券报） | `get_financial_news` 显式指定 `source="cnstock"`，用 `content_type` 选择 `all`（默认）、`news` 或 `flash` | [只读 Provider](../app/research_web/datahub/providers_cnstock.py) 使用 Market Pulse 归档。2026-12-21 Mac 本地快照核验新闻 47 条，其中全文 18 条，快讯 0 条。采集异常，数据可能过期。无需登录，不触发抓取。 |
| 其他目录项 | 旧 Yahoo／AKShare 新闻等 | 旧 Provider 或目录项按实际接入核对。可从原站或获准的独立入口核实。见 [来源登记](../app/research_web/datahub/catalog.py)和 [旧 Connector 归档](archive/legacy/data-sources-connectors.md)。 |

### A 股公告与微信公众号（2026-11-30）

| 域 | 来源、接口及 RWB 入口 | 本轮样例与口径 |
| --- | --- | --- |
| 公告、新闻与研究文档 | 东财 `np-anotice-stock/api/security/ann` → `ext_eastmoney/stock-announcement-list`（`code,page`） | 九阳第 1 页 20／1,686。保留公告日期、标题、公告编号及原有明细。东财使用 `search_announcements(view=disclosure_list)` 并传 `asset`，岗底斯按发布时间筛选使用 `view=gangtise`。 |
| 公告、新闻与研究文档 | 东财 `np-cnotice-stock/api/content/ann` → `ext_eastmoney/stock-announcement-body`（`article_id`） | 公告样例 `AN202611251832034504` 取到正文 HTML。入口固定读取首页，附件只保留上游引用；使用 `search_announcements(view=disclosure_body)`。 |
| 公告、新闻与研究文档 | 微信公众号 `https://mp.weixin.qq.com/s/<id>` | [《从金庸宇宙到西游宇宙》](https://mp.weixin.qq.com/s/2jFMkgpUSGrtjayNB-vXjg) 实取约 3.81 MB 的公开 HTML，识别到正文区域 `js_content`。该样本超过 RWB 通用正文读取 2 MB 和 DataHub 外部取数 1 MiB 的上限。目前可引用原链接或通过会话上传获准的正文摘录。此链接的全文解析与发布时间提取尚未核验为可用业务工具。 |

## 维护规则

- 每次取数遇到清单外的新来源，先按任务授权验证最小代表性样例。核对实际返回的字段或正文、关键日期、出处和可访问范围。验证成功就在本次任务中补入相应分类。只有入口或权限线索时记为“仅登记”并注明缺口，后续可用时更新同一行。
- 已收录渠道发生字段、权限、费用、接入路径或稳定性变化时，更新原行及对应证据。确认停售、停用或被替换时记下状态、日期和已核实的替代渠道，便于追溯旧研究。
- 新增或更新一行时填写 **来源和入口（含已有 ID）、数据与覆盖、条件与限制、核验日期和样例证据**。行情注明适用市场、频率、单位／复权及历史限制，文本注明正文或索引、原始发布者、发布时间与访问范围。记录文档、公开原件或经过脱敏的回执链接，账号和凭据由原系统管理。
- [DataHub 业务目录](../app/research_web/datahub/catalog.py)、[外部入口目录](../app/research_web/datahub/external_sources.json)、[Hot 机器目录](../app/research_web/datahub/hot_public_sources.json)维护可执行声明；本页维护选源与已核实范围。新增或变更 Provider 时同步更新本页、对应合同文档及测试。历史兼容 API、采集器及 Connector 的维护从[旧 Connector 归档](archive/legacy/data-sources-connectors.md)查起。

### 海外指数与基金持仓复核（2026-12-18，Mac）

- 腾讯 `global-v1` 按指数所在地的日历日期划分日线。当天即使已收盘，日线仍单列在 `partial_daily_bar`，当地跨日后重新取数才可进入 `daily_bars`，不保证午夜自动刷新。2026-12-18 北京时间 09:55，18088 同一响应中，HSI 报价和单列日线为 12-18，历史日线截至 12-17。纽约当时为 12-17 20:55，SP500、NASDAQ、DJI 报价和单列日线均为 12-17，历史日线截至 12-16。
- 国金本次可见 321 张表中，香港成分表有进出日期，无权重字段。按表名和说明未找到对应的美股指数成分及海外权重表。`us_concept_component` 仅表示概念。见[还原实测](overseas-indices.md)。
- 恒生 2026-11-30 [恒指](https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hsie.pdf)月报只列前 50/95，[国企](https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hsceie.pdf)和[科技](https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hsteche.pdf)分别列 50/50 和 30/30。仅人工对照，无批量再分发授权证据。[Nasdaq NDX](https://indexes.nasdaqomx.com/Index/Weighting/NDX) 要求登录，标普和 FMP 文档请求返回 403。[FTSE Russell](https://www.lseg.com/en/ftse-russell/index-resources/constituent-weights) 有发布滞后，[条款](https://www.lseg.com/en/policies/website-terms-of-use)限制自动访问。
- Wind MCP 智能查询 2026-12-18 当日样本，HSI、HSTECH 分别 95、50 行，权重合计 100.02%、100%，尚未收盘。指定 2024-06-28 分别返回 82、30 行并带权重，未证明当时可得。HSCI、SPX 首次仅 100 行，DJI 30 行权重空，裸 NDX 错配 IXIC，指定纳斯达克 100 后权重仍空。历史 SP500 错回当前日期。该权限不等同于 Web 账号的 WindPy 授权。
- [盈富基金](https://www.trahk.com.hk/en-hk/trahk-fund/fund-information/) 12-17 文件 98 行含 3 项现金。12-16 发行人文件 SPY 505 行、DIA 31 行、IVV 512 行、IWM 1994 行。未确认产品使用或分发许可，不镜像发行人文件。03033 页面 403，VOO 涉及条款，QQQ 下载返回网页。
- OpenBB Nasdaq `openbb/etf_top_holdings` 经 `get_index_constituents` 的 `etf_reference` 视图查询。2026-12-18 在有权限的开发 Web 会话逐只刷新，SPY、QQQ、VOO、DIA 各 10 项，IVV、IWM 各 9 项。此前有超时和繁忙记录。仅供参考，日期未知，不代表完整组合或正式指数权重。见[查询限制与样例](overseas-indices.md)。
- [华安金融网关](research-web-finance-mcp.md) `finance_sources` 返回八家。通联 `index-info` 可列 `getIdx`、`getIdxConsInfo`、`getIdxCloseWeight`，实际查三项均为 402 `INSUFFICIENT_CREDITS`。同花顺 `index/index_data` 询问 2026-11-30 道指、纳指 100、标普 500 和恒指时，返回的清单表格只有板块名、证券代码及简称，未确认生效日或权重。纳指 100 和标普 500 分别提示 101、503 条且仅展示部分，不能直接用于完整成分查询。
