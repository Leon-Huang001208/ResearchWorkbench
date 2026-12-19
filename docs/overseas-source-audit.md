# 港美股补源审计

2026-12-17 约 17:42–17:48（北京时间）在 macOS、RWB `77516053` 抽样。核对范围为独立 Wind MCP、已有 OpenBB SDK、公开 HTTP 响应和项目查询合同。未验收常驻实例、DataHub 标准路由、页面、全市场覆盖或再分发权。查询入口见[数据源清单](DATA_SOURCES.md)和[数据中心说明](research-web-datahub.md)。

**接入建议**　行情按市场、证券和交易所当地日期核对。Wind 财务曾命中错误发行人，Yahoo 重查失败，OpenBB 与 SEC 的金额量级不同。返回非空、代码相似或末价一致均不足以判断数据可直接替换。显式指定来源时保留该源错误，自动选择时记录实际来源、截止日、复权口径和切换原因。

## 工作树 DataHub 补测（2026-12-17）

以下复核经过 `business_query`、`broker.resolve` 和 `providers.fetch`，与前述独立工具抽样分开记录。未覆盖常驻账号、HTTP 或浏览器全流程。

- 12 月 10 至 16 日不复权日线，国金 `00700.HK`、`09988.HK`、`89988.HK` 各 5 行，`AAPL.US`、`NVDA.US`、`BABA.US` 各 4 行。国金非空结果仍可能落后，需检查最后交易日。同期腾讯六只样本见[数据源清单](DATA_SOURCES.md#港美股交叉核验2026-12-17macos)。
- 腾讯控股 `00700.HK` 在国金取最近两期年度利润表、资产负债表、现金流量表、指标，分别返回 5、10、5、2 行，币种 CNY。`periods` 限报告期数，同期可有多个记录，不能将行数当作年度数。
- 苹果年、季利润表首次调用均出现 `ProviderError`。随后使用 OpenBB Nasdaq 分别取年度、季度的 `income_statement`、`balance_sheet`、`cash_flow`、`indicators` 各两期，苹果 8 组均返回 2 行。`BABA.US` 有 5 组返回 2 行，年度利润表、年度指标与季度现金流量表出现 `deadline`。缺项保留，不能用零补齐。金额与比率仍按下文原值限制解释。

## 开发预览补测

在 18088 同时展开年、季各四组明细，腾讯控股均返回国金记录。苹果最初七组因并发失败，改成串行后两组资产负债表仍触发字段校验。Nasdaq 五期请求实际返回四期，年度表的 `intangible_assets` 有两期为空。仅将财务可选字段的 NaN 保留为空，仍拒绝无穷值、关键列非有限值及行情非有限值。再次展开苹果八组，各有四条 OpenBB 记录。速览显示年报截止日 2026-09-26，营收原值 478,834,000，净利润原值 132,175,000，币种和单位待核。未对缺失记录插值。

同次美股阿里 `BABA.US` 四组年报均返回四条，最近为 2026-03-31。季度利润表、资产负债表、指标各三条，最新仅 2014-06-30，不能用作近期季度数据。季度现金流量表超时，紧接的指标请求提示繁忙，稍后重新展开指标可读，现金流量表再试仍超时。

## Wind MCP

使用 `stock_data` 专项工具。港股输入 `00700.HK`，美股输入 `AAPL.O`。结果仅证明当次工具权限，不能推断 Wind Excel、实时等级或其他账号可用。

| 查询 | 港股 | 美股 |
| --- | --- | --- |
| `search_stocks` 各市场市值排名第一 | `1398.HK` 工商银行，市值币种 HKD | `AAPL.O` 苹果，USD |
| `get_stock_price_indicators` 最新成交价 | `0700.HK` 342.000 港币 | `AAPL.O` 326.570 美元 |
| `get_stock_kline` 20261216，`period=1,count=2` | 2 行，09:30、09:31（+08:00），MATCH 均为 340.600 | 2 行，09:30、09:31（−05:00），MATCH 为 325.085、324.660 |
| 同工具 20261210 至 20261216，`period=10` | 5 行，首末 MATCH 为 349.400、342.400 | 5 行，首末 MATCH 为 341.430、326.570 |
| `get_stock_fundamentals` 2025 财年净利润 | `港股腾讯控股（0700.HK）2025财年净利润` 返回腾讯控股 2248.42 亿元 | `AAPL.O 2025财年净利润` 返回苹果 1120.1 亿元 |

- **反例**　`00700.HK 2025财年净利润` 返回 `H00700.HK` 富元控股、值为 null，工具未报错。不得去除字母前缀后强行匹配。应校验市场、返回代码和发行人，错配拒收。两份财务响应只标“亿元”，未凭上市地推断币种。
- 快照未附成交时间。K 线提供 TIME、OPEN、MATCH、HIGH、LOW、TURNOVER、VOLUME、CHANGEHANDRATE、AVPRICE，价格等为字符串。合约默认前复权，未验证除权日、全日分钟覆盖或盘前盘后。筛选仅验证返回结构与单条样本。

## 日线复核与交易日

[Yahoo Chart](https://query1.finance.yahoo.com/v8/finance/chart/AAPL?range=1mo&interval=1d) 使用 `range=1mo&interval=1d`，按 `meta.exchangeTimezoneName` 换算时间戳，抽取 `indicators.quote.close` 并四舍五入。2026-12-10 至 16 日两地对拍日期为 10、11、14、15、16 日，12、13 日为周末。

| Yahoo 代码 | 时区与币种 | 按上述日期排列的收盘值 | 本次近端末日 |
| --- | --- | --- | --- |
| 0700.HK | Asia/Hong_Kong，HKD | 349.4、347.2、351.2、345.4、342.4 | 12-17，342.0 |
| 9988.HK | Asia/Hong_Kong，HKD | 85.3、84.4、85.2、83.75、82.1 | 12-17，82.0 |
| AAPL | America/New_York，USD | 341.43、338.65、332.67、327.68、326.57 | 12-16，326.57 |
| BABA | America/New_York，USD | 85.29、87.22、85.35、82.9、82.92 | 12-16，82.92 |

首轮四只均有五日数据，重查四只均遇 HTTPError，另测 NVDA 遇 URLError，未取得可核对序列。[11 月 6 日两域请求](../.ai/reports/2026-11-06-market-overview-live.md)均返回 HTTP 403。未验证 Yahoo 基本面、长期稳定性和复权算法。港股五位内部代码与上表四位代码需逐源映射。

**Yahoo 使用许可**　2026-12-18 核对 [Yahoo 美国服务条款](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html)（2026-12-11 版）。任何目的的自动访问或采集均须事先取得明确许可，包括本机自动验证。商业访问或复用须明确允许，复制与分发须有明确书面许可。[开发者 API 条款](https://legal.yahoo.com/us/en/yahoo/terms/product-atos/apiforydn/index.html)中 24 小时的规定针对 Yahoo 用户数据，不能据此推定可缓存行情。未见本项目取得 Chart v8 自动取数、商用缓存或再分发授权，取得相应许可前不启用自动补源。

- [香港交易所日历](https://www.hkex.com.hk/news/hkex-calendar?sc_lang=en) 明列 2026-12-24 半日市、下午休市。日历中另有互联互通、衍生品事件，不能仅按日期合并。全天事件的 23:59 不能用作交易收市时间。
- [NYSE 交易安排](https://www.nyse.com/trade/hours-calendars) 明列 2026-11-26 感恩节休市，11-27 股票 13:00 提前收市，北京时间 11-28 02:00，交易日仍为 11-27。期权另有时间。
- 用 Python `zoneinfo` 将纽约常规 16:00 转为上海时间。2026-03-06、03-09、10-30、11-02 分别落在次日 05:00、04:00、04:00、05:00。此为夏令时换算样本，未验证临时停市或证券停牌。抽样时香港已收市，纽约常规时段尚未开市。

## 发行人、披露与 ADS

[港交所证券搜索](https://www1.hkexnews.hk/search/prefix.do?callback=callback&lang=EN&type=A&name=09988&market=SEHK) 返回 `09988`、`BABA-W`、stockId `1000015694`。以此 ID 查标题得到 2019-11-15 GLOBAL OFFERING 和 [2026-05-20 海外监管公告](https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0520/2026052001340.pdf)（后者仅核目录）。[招股书](https://www1.hkexnews.hk/listedco/listconews/sehk/2019/1115/2019111500039.pdf) 封面及检索词 `Effective on July 30, 2019` 对应附注明确 NYSE 代码 BABA，2019-07-30 普通股一拆八，同时调整为 **1 ADS 对应 8 股普通股**。不向此前回填该比例。`BABA.US` 和 `09988.HK` 关联同一发行人，分别保留证券、报价币种、交易日和每股分母。同期间同币种下由每普通股收益换算每 ADS 收益乘 8，已按 ADS 披露的数值不得再次换算。未核验此后完整公司行动链。

SEC `submissions` 首轮两家 HTTP 403，按项目公开请求合同复核后两家均返回申报索引。以下按 accession 与 `companyfacts` 的 `us-gaap.Assets.units.USD` 核对。三份 Archives 主文档请求均为 HTTP 403，仅确认索引及结构化事实。

| 发行人及事实入口 | 表单及 accession | 期末 | 申报日 | 资产 USD |
| --- | --- | --- | --- | ---: |
| [Apple](https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json) | 10-K `0000320193-26-000026` | 2026-09-26 | 2026-11-03 | 404548000000 |
| Apple | 10-Q `0000320193-26-000020` | 2026-06-27 | 2026-07-31 | 383266000000 |
| [Alibaba](https://data.sec.gov/api/xbrl/companyfacts/CIK0001577552.json) | 20-F `0001193125-26-231755` | 2026-03-31 | 2026-05-20 | 276830000000 |

Apple 10-Q 单季收入 `RevenueFromContractWithCustomerExcludingAssessedTax` 为 109417000000 USD（03-29 至 06-27）。Alibaba 同标签的 20-F USD 过滤为空，不能填零。财务去重需保留 CIK、表单、accession、期间、单位和申报时点。历史查询只纳入当时已公开版本，不能按期末预见申报或重述。

## OpenBB 与 SEC 对拍

使用已有独立解释器，按[项目固定调用](../app/research_web/datahub/providers_openbb.py)直接调用 SDK。当前 shell 未设置 `RWB_OPENBB_PYTHON`，未检查常驻服务环境。AAPL `equity.price.historical` 指定 2026-12-10 至 16 日，Nasdaq 五行日期与上表一致，首日 OHLC 为 348.20、351.78、340.87、341.43，量 40289250，末收 326.57。Cboe 同参抛 `OpenBBError`，本次未定位 HTTP 状态。未做隐式切源。

首轮串行调用在返回年度利润表后长时间未完成，已停止。其余七组分别以独立进程复测成功。Nasdaq `equity.fundamental` 指定 AAPL、`limit=2`，四项 `annual` 均返回 2026-09-26 和 2025-09-27，`quarter` 均返回 2026-09-26 和 2026-06-27。以下为最新一期 SDK 原值。

| 方法 | 字段 | 年度 | 季度 |
| --- | --- | ---: | ---: |
| income | revenue | 478834000 | 114477000 |
| balance | cash_and_cash_equivalents | 36305000 | 36305000 |
| cash | net_income | 132175000 | 30711000 |
| ratios | current_ratio | 102.31998 | 102.31998 |

苹果同年度 SEC 收入 478834000000 USD、净利润 132175000000 USD，均为表中对应原值的 1000 倍。此倍数只核对了两个字段。不能统一乘 1000 或将比率直接标百分比。SDK 未明确声明币种、金额单位与公告时点。季度末 09-26 对应财年末，不能据此生成独立 10-Q。未核实衍生季度算法及重述历史，暂不用于时点回测。

## 华源、业绩会与财经日历

- **华源港股因子**　2026-12-18，登录开发 Web 调用 `get_quant_portfolios_signals`，传 `{"view":"ai_scores","model":"score_hk","limit":3}`，固定只读 MySQL。未指定日期时 `MAX(TRADE_DT)` 为 2026-09-23，样本为 8239.HK、2586.HK、2314.HK。指定当天的 0700.HK 和 9988.HK 各有一行，12-17 的 0700.HK 返回空。修复前同日 00700.HK 也返回空。[查询实现](../app/research_web/datahub/providers_quant_mysql.py) 仅在 `score_hk` 将 00700.HK、09988.HK 转为 0700.HK、9988.HK，保留 89988.HK 和原始返回字段 `S_INFO_WINDCODE`。修复后在开发端强制刷新，9 月 23 日腾讯、阿里的五位与四位查询分别同分且各一行，12 月 17 日 00700.HK 仍为空。连接提示 `tls_certificate_unverified`。未验证入库时点、全市场覆盖或美股模型，不可把预测分值当行情或当日已知信号。
- **华源美股因子**　2026-12-18 通过同一开发 Web 的 `ai_scores` 强制刷新。`score_version5` 最新日 2026-12-16，AAPL.US 和 BABA.US 各返回 0 行。`pred_alpha`、`score_version5`、`score_v4_new` 各取首行，均为沪市代码，`score_1d` 首行无交易所后缀。当前模型白名单没有专用美股模型。这些样本不足以证明库中不存在美股。`scores` 读取 `FACTOR_VALUE` 时发生 MySQL 1054，不能推测其他列代表同一评分。`score_v4` 报 1146 缺表。`indextiming` 首行为沪市代码，最新日 12 月 17 日。8 个模型中 6 个返回样本，缺列或缺表按 `vendor_schema_invalid` 处理。
- **纪要**　按[公开纪要路由](../app/research_web/datahub/providers_public_phase2.py) 去掉市场后缀并转小写。[AAPL 列表](https://stockanalysis.com/stocks/aapl/transcripts/) 返回 Apple 标题与 `702819-q4-2026` 链接，详情 HTTP 403。BABA 列表 HTTP 404，09988 列表 HTTP 403。仅证明苹果有目录，未取得正文，不能从美股路径推断港股覆盖。12 月 18 日 02:37 在开发 Web 用 `source=zhiqiu`、`view=meeting` 查询「阿里巴巴 业绩」，静默时段原返回 500，修复后返回 `503 quiet_hours`。该次未取得会议编号。
- **财报排期**　按[财经日历](../app/research_web/calendar_sources.py) 的 [百度接口](https://finance.pae.baidu.com/api/financecalendar?start_date=2026-12-10&end_date=2026-12-16&market=us&cate=report_time) 传 `cate=report_time`、`market=us` 或 `hk`，2026-12-10 至 16 日均返回 7 个日期块，含空列表。美股 12-10 有 COST 开市客“美东时间发布2027年一季报”，港股 12-11 有 02245 力勤资源。日期块数不能作公司数，排期不能作实际发布时间。Nasdaq 12-16 earnings 日历请求 15 秒超时。[Trading Economics](https://tradingeconomics.com/calendar) 返回 Economic Calendar 标题，仅验证页面可达。宏观日历、财报预计日、交易日及正式申报日应分开保存。
- 同日 18:22 单独复测 BABA 年度利润表、年度指标和季度现金流，均返回 `openbb snapshot` 两期。保留首轮三次超时记录，单次复测不证明持续可用。

### 知丘纪要样本

2026-12-18 08:06–08:07（北京时间），在开发 Web 候选 `50ea4441` 以 `scope=market` 调用 `get_earnings_transcript`。指定 `source=zhiqiu`，用 `view=meeting` 和下表的 `query` 检索，核对标题后将 `doc_id` 作为 `report_id` 传给 `view=meeting_detail`。三条详情的标准化编号均与请求编号一致。上游缺少 `id` 时，[知丘适配器](../app/research_web/datahub/providers_zhiqiu.py) 会回填请求编号。本次未保存上游原始编号，无法仅凭编号确认文档身份。

| query | 标题所指内容 | published_at（UTC+8） | 正文字符数 | 问答字符数 |
|---|---|---|---:|---:|
| `AAPL` | 苹果公司 2026 财年第四季度业绩电话会 | 2026-11-03 06:00 | 7928 | 3680 |
| `阿里巴巴` | BABA.US、09988.HK 同一场 2026 年 9 月季度业绩电话会 | 2026-11-19 20:00 | 7259 | 2840 |
| `00700.HK` | 腾讯控股 26Q3 券商点评 | 2026-11-19 08:00 | 10863 | 4412 |

检索「苹果公司」也命中过苹果交割与郑糖期货的纪要。应结合详情标题、主体和会议类型判断归属。腾讯这条不计入公司业绩电话会。三条 `org` 均为空，`published_at` 可能取自会议时间，无法据此认定发行人原文或官方披露时点。样本只证明当前知丘权限下可按关键词读取详情，港美股 `asset` 自动路由及公开来源的正文仍待验证。

## 不复权日线与前收

2026-12-18 在 macOS 开发 Web 以已登录用户刷新 `get_stock_kline`，`history / daily / none` 自动选中 `ext_gjresearch`。日期为当地交易日。

- 00700.HK 在 2014-05-14 收 514，15 日前收 102.8、收 108.8。按当日前收涨 5.84%，历史 514 保留。AAPL.US 在 2020-08-28 收 499.23，31 日前收仍为 499.23、收 129.04。两个样本说明前收处理有差异。不可据跳价推导复权因子，未复权差值不能代表投资收益。
- 2026-12-18 核对[港交所日历](https://www.hkex.com.hk/news/hkex-calendar?sc_lang=en)的证券市场记录，2025-12-24 为半日市，下午休市，25、26 日香港市场全天休市。与下列三只证券的日线日期相符。
- 2025-12-23 至 29 日，00700.HK、09988.HK、89988.HK 仅返回 23、24、29 日。24 日阿里两个柜台分别收 146 HKD 和 132 CNY，成交 28,967,695 股与 13,300 股。2026-11-25 至 30 日 AAPL.US 返回 25、27、30 日，收 355.58、358.54、354，币种和成交量单位未核。日线不能证明具体收市时刻。
- 新世界发展 `00017.HK` 的[港交所证券搜索](https://www1.hkexnews.hk/search/prefix.do?callback=callback&lang=EN&type=A&name=00017&market=SEHK)返回 `stockId=27`。2026-12-18 核对交易所[停牌通知](https://www1.hkexnews.hk/listedco/listconews/sehk/2024/0926/2024092600169.htm)及[复牌通知](https://www1.hkexnews.hk/listedco/listconews/sehk/2024/0927/2024092700215.htm)，股份于香港时间 2024-09-26 09:00 停牌，次日 09:00 复牌。国金 25、26、27 日成交量依次为 31,986,901、0、95,653,987 股。26 日开高低收均为 8.19 HKD，成交额为零，同日腾讯成交 50,254,878 股。停牌日仍有日线，单凭零量或平价不能判断其他证券停牌。

## 港美日线自动选源与末日核对

2026-12-18 北京时间 19:49–19:54，macOS 开发 Web 通过 `get_stock_kline` 对照 5 只股票 12 月 10 至 17 日的不复权日线。国金 `ext_gjresearch` 返回 27 行，腾讯 `global_indices` 返回 30 行。按证券和交易日匹配的 27 行收盘价与成交量数值均一致。腾讯成交量单位仍未核实。

单查 2026-12-17，以下请求均为 `refresh=true`、`cache_hit=false`，HTTP 状态均为 200。自动选源实际返回国金。显式腾讯每股返回一行，币种来自该源。

| 证券 | 显式国金 | 自动选源 | 显式腾讯 | 腾讯收盘价（USD） |
| --- | --- | --- | --- | ---: |
| `BABA.US` | `empty` | `empty` | `complete` | 83.58 |
| `AAPL.US` | `empty` | `empty` | `complete` | 328.73 |
| `NVDA.US` | `empty` | `empty` | `complete` | 137.77 |

港美股票历史日线的 `auto` 在符合条件的来源中先选国金，再选腾讯。执行器接受 `empty`、`snapshot` 和 `complete` 后即结束，不会拼接另一来源补齐末日。可重试失败时，自动选源可转向另一已授权候选。通用执行器对未被接受的 `partial` 也可继续尝试。`attempted_sources` 记录候选解析，实际执行顺序和各次结果见 `provider_metadata.execution_attempts`。显式选源不回退。刷新也遵循同一规则。空结果不足以判断休市或停牌，有行也不能证明已更新至请求截止日。详见[选源顺序](../app/research_web/datahub/broker.py)和[执行结果判断](../app/research_web/datahub/reliability.py)。

## 国金美股同码证券

2026-12-19 在 macOS 用已安装的 `rwb data run` 复核。`search_assets` 查 `FB.US` 为空，修复前 `get_stock_profile` 却返回 SAN MIGUEL FOOD（`InnerCode=7122940`）。`us_secu_main` 表说明将 `SecuMarket=280` 标为菲律宾。`META.US` 命中 `SecuMarket=77`、`InnerCode=7004348`。当前记录不能证明历史代码的生效区间，不将 `FB.US` 自动替换为 `META.US`。

国金美股目录和直接查询共用市场代码 76、77、78、360、370、460、480、500。交易市场不代表发行人注册地。按 `SecuCategory` 分别抽取 101（GDR）与 201（其他存托凭证）各 100 行，均发现 460 在市记录，201 另有 76 在市记录。直接查询保留这两类，搜索仍限 74（普通股）和 75（ADR）。抽样不能证明全市场覆盖。

## 退市生效日与指数目录分组

国金股票目录和资料查询先核对证券状态和类型。对仍符合上市条件的证券，将港股 `DELIST_DATE`、美股 `DelistingDate` 按香港、纽约当地退市生效日处理。生效日前保留，从当地当日零点起排除。目录读取内存或磁盘快照时也检查该边界。空值、空串、`00000000` 和 `0000-00-00` 表示未提供日期，其他无效日期拒绝使用。`20990101` 按普通日期处理。该边界是产品约定，尚未从供应商确认字段与最后交易日的关系，不能据此认定实际可交易时段。

[官方指数目录](overseas-indices.md)合并到已有映射时，须同时匹配市场分区、来源、市场、完整官方代码与资产标识，只补缺失字段。离线样本中，`HSI`、`HSCEI`、`HSTECH`、`HSCI.HI` 补充 `index_type=PI`（价格指数），不据此推断币种。`NASDAQ`、`NDX.GI`、`NDXT.GI`、`XCMP.GI`、`XNDX.GI` 补充 `entitlement=U.S. Classic (NASDAQ / PHLX)`，后四项另补 `currency=USD`。该分组仅描述 Nasdaq 发布的目录范围，不能证明账户已获授权，也不能证明行情、成分或权重可用。

## 开发 Web 国金原表对照（2026-12-18）

`query_external_dataset` 查询 `hk_eq_daily_price`，按 `STOCK_CODE` 和 `TRADE_DATE` 对照 `get_stock_kline` 显式国金不复权日线。2026-12-10 至 16 日，腾讯 `hk0700`、阿里 `hk9988` 各 5 日。开高低收、前收、股数、币种、成交额（原值乘 1000）十行均一致。两条路径共用国金，仅验证转换。

腾讯 `COMP_CODE=08R9CCC31E` 单条件读取，按公司、期末、公告日、报告类型、报表类型、币种和所列字段对照最近两个年度。资产负债表原表 144 行，`TOT_ASSETS` 覆盖 10/10 行。指标原表 114 行，`CURRENT_RATIO` 覆盖 2/2 行。利润表和现金流原表各截至 200 行且提示 `remaining_provider_pages`，`TOT_OPER_REV` 和 `NET_CASH_FLOWS_OPER_ACT` 各匹配 3/5 行。其余未核，金额单位未独立验证。追加报告类型条件或利润表期末条件返回 `gjresearch_tool_failed`，工具顶层 `limit` 返回 HTTP 400。不能由此推断记录缺失或权限被撤销。

后续保留公司代码条件，加 `ANNOUNCE_DATE >= 20250101`，批量 100。利润表 32 行、现金流量表 24 行，均无剩余分页提示，按上述键分别匹配 5/5。四组合计 22/22，仅证明同源转换一致，未独立核实金额单位及历史可见性。

开发页直达 `99999.HK` 曾误显示财务摘要。国金 `hk99999` 名称为非现金分派，`STATUS` 为空，虽有 `COMP_CODE` 也应排除。`hk0700`、`hk9988` 均为 `ORD`、状态 `101001000`、临时标志 `0`，无退市日期。

## 腾讯港股日线附注

2026-12-19 核对腾讯公开 `day` 原始响应，区间为 2025-12-20 至 2026-12-17。`00700.HK` 和 `09988.HK` 各 244 条，分别有 103 条（102 条回购、1 条分红）和 13 条（12 条回购、1 条分红）带第七列。`00700.HK` 的 2025-12-23 回购附注曾导致整段查询返回 `invalid_series_shape`。

116 个附注都只有 `cqr`、`FHcontent`、`HGcontent`、`paixiri`、`hgcgContent`、`ggContent` 六个字符串字段。`cqr` 与所在行交易日一致。`paixiri` 可以为空或为单独的 ISO 日历日期。分红说明中的美元金额不能用来推断报价币种。仅校验附注结构，不生成公司行动记录，也不据此认定成交量单位或其他证券的覆盖范围。
