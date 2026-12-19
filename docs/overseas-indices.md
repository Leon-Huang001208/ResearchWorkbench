# 港美股指数目录与国金接口核对

2026-12-17，macOS，基线 `77516053`。以下按读取日记录，官方在线目录没有固定发布日期或不可变版本号。公开网页仅核对身份和口径，未确认行情许可、批量分发权或生产可用性。国金使用现有账户授权，经 DataHub `ext_gjresearch` 只读查询。全市场覆盖仍为未知。

## 官方分母和差集

[恒生 All Indexes](https://www.hsi.com.hk/eng/indexes/all-indexes) 的[公开目录 v2](https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/product-data/pub/indexes/metadata/v2?data=allIndexes&language=eng) 返回 `code=0`，`data` 中有 776 个唯一 `indexCode`。英文参数为 `eng`，用 `en` 和省略语言均返回 400。`regionId=hongkong` 有 560 个，价格 234、全收益 163、净收益 163。跨市场组 107 个（41、33、33）需另核实港股敞口，其余为内地 106、海外 3。保留官方代码的前导零及小数位。

| 香港上市组 | 官方数 | 国金英文全名唯一相等候选 | 未命中全名 |
| --- | ---: | ---: | ---: |
| 市场 | 135 | 3 | 132 |
| 行业 | 207 | 11 | 196 |
| 因子 | 105 | 7 | 98 |
| 策略 | 71 | 5 | 66 |
| 可持续 | 42 | 3 | 39 |
| 合计 | 560 | 29 | 531 |

`hsi_catalog_comparison(官方 data, 国金基本资料行, 当日日线 INDEX_CODE 集合)` 现场复跑。`exact_name_candidates` 限恒生指数有限公司、无 `EXPIRE_DATE`，按 `INDEX_NAME_EN == indexName` 比对。29 个候选中 25 个有 12 月 16 日日线，缺 `22238.00/hiHSSEHDEN`、`22223.00/hiHSITIN`、`22288.00/hiHSCEISCN`、`22289.00/hiHSTECHSCN`。名称相同的记录仍需核对币种、收益口径和版本。12 月 17 日基线 `verified` 只纳入下表四个明确对应的恒生价格指数，日线命中 4，尚未核实 556。两组证据独立，均可从返回值 `missing.mapped`、`missing.daily` 取逐项官方代码。不能将 531 解释为国金无行情。

[Nasdaq GIW](https://indexes.nasdaqomx.com/Index/Directory) 的[官方导出](https://indexes.nasdaqomx.com/Index/ExportDirectory) 当日 `Index Directory` 工作表共 10,602 个唯一 Symbol，含 10,270 个 EQ。`nasdaq_classic_rows` 筛选 `Asset Type=EQ` 且 `Entitlement=U.S. Classic (NASDAQ / PHLX)` 得 437 个，Series 分为 NDQ 313、CLE 6、`-` 118。该授权组有跨市场指数，无法作为全部美股分母。以基线腾讯固定映射比较，唯一对应 `COMP → NASDAQ → us.IXIC`，该组其余 436 个未对应。`NDX` 为 Nasdaq-100，`NDXT` 为其科技行业指数，`XCMP` 和 `XNDX` 分别为综合与 100 的全收益版本。四者缺已核实的国金行情和成分。复算用 `index_coverage((r['Symbol'] for r in nasdaq_classic_rows(rows)), {'COMP': 'NASDAQ'})`，其中 `rows` 是按表头读入的字典行。

按机构和系列分别传入 `index_coverage(official, mapped, search=..., daily=..., f5=..., f9=...)`。能力集合只传已验本地标识，未验项省略，未知分母传 `None`，重复代码或多个版本映到同一身份会列入 `conflicts`。此次源端核对未覆盖页面。未将供应商整表复制入库。

| 其他官方入口 | 读取结果及下一步 |
| --- | --- |
| [港交所](https://www.hkex.com.hk/Products/Indices?sc_lang=en) | 此路径 404，需核对新版指数目录与币种版本 |
| [S&P DJI](https://www.spglobal.com/spdji/en/index-finder/) | 403，需获准的目录导出 |
| [MSCI](https://www.msci.com/indexes/index-resources/index-finder) | Challenge Validation，已停止访问，需人工取得授权目录 |
| [FTSE Russell](https://www.lseg.com/en/ftse-russell/indices/russell-us)、[NYSE](https://www.nyse.com/market-data/indices)、[Cboe](https://www.cboe.com/us/indices/) | 介绍页 200，未取得可界定版本的全表。Cboe 旧 `market_statistics/index_directory/` 路径 404。需逐家核实授权导出与停编记录 |

## 恒生跨市场及海外目录

2026-12-19 复核恒生指数公司[英文目录](https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/product-data/pub/indexes/metadata/v2?data=allIndexes&language=eng) 776 条。按 `indexCode`、`indexShortName`、`indexName`、`indexType`、`indexSeriesCode`、`regionId` 逐项校验 42 个系列的 110 个版本。重复、缺版或身份变化会隐藏对应系列，受影响的入口返回 `complete=false` 和 `HS.official:partial`。香港组独立校验。表中链接指向发行方编制细则，HSSSHID 使用月报。破折号表示目录未列该版。

| 系列及编制细则 | 原始地区 | 检索入口 | 价格 PI | 全收益 TRI_Grs | 净全收益 TRI_Net |
| --- | --- | --- | --- | --- | --- |
| [AHXAH](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/chinaah/IM_chinaah.pdf) | cross | HK | 01041.00 | 11041.00 | 21041.00 |
| [HSAHP](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/ahpremium/IM_ahpremium.pdf) | cross | HK | 01044.00 | — | — |
| [HSC50](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/china50/IM_china50.pdf) | cross | HK | 01045.00 | 11045.00 | 21045.00 |
| [HSMHSUS](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/corporatesustainability/IM_corporatesustainability.pdf) | cross | HK | 01047.00 | 11047.00 | 21047.00 |
| [HSCAHSI](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hscahsi/IM_hscahsi.pdf) | cross | HK | 02000.00 | 12000.00 | 22000.00 |
| [SHHKSI](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/shhksi/IM_shhksi.pdf) | cross | HK | 02005.00 | 12005.00 | 22005.00 |
| [HSCESI](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hscesi/IM_hscesi.pdf) | cross | HK | 02013.00 | 12013.00 | 22013.00 |
| [HSBBAC](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsbbac/IM_hsbbac.pdf) | cross | HK | 02024.00 | 12024.00 | 22024.00 |
| [HSSCB50](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsscb50/IM_hsscb50.pdf) | cross | HK | 02073.00 | 12073.00 | 22073.00 |
| [HSSSHID](https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/content/gcs/download?resource=%2Fpublic-website%2Fwebapp%2Ffactsheets%2Fen-hk%2Fhssshid.pdf) | cross | HK | 02081.00 | 12081.00 | 22081.00 |
| [HSC500](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsc500/IM_hsc500.pdf) | cross | HK | 02086.00 | 12086.00 | 22086.00 |
| [HSSSHSC](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hssshsc/IM_hssshsc.pdf) | cross | HK | 02089.00 | 12089.00 | 22089.00 |
| [HSSSHTS](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hssshts/IM_hssshts.pdf) | cross | HK | 02094.00 | 12094.00 | 22094.00 |
| [HSSSHCE](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hssshce/IM_hssshce.pdf) | cross | HK | 02113.00 | 12113.00 | 22113.00 |
| [HSSSHAE](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hssshae/IM_hssshae.pdf) | cross | HK | 02114.00 | 12114.00 | 22114.00 |
| [HSC80](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsc80/IM_hsc80.pdf) | cross | HK | 02121.00 | 12121.00 | 22121.00 |
| [HSSSCHD](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hssschd/IM_hssschd.pdf) | cross | HK | 02136.00 | 12136.00 | 22136.00 |
| [HSSSHGZ](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hssshgz/IM_hssshgz.pdf) | cross | HK | 02137.00 | 12137.00 | 22137.00 |
| [SCCEA](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/sccea/IM_sccea.pdf) | cross | HK | 02162.00 | 12162.00 | 22162.00 |
| [HSHE](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hshe/IM_hshe.pdf) | cross | HK | 02165.00 | 12165.00 | 22165.00 |
| [HSCATI](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hscati/IM_hscati.pdf) | cross | HK | 02168.00 | — | — |
| [HSCAAI](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hscaai/IM_hscaai.pdf) | cross | HK | 02169.00 | — | — |
| [HSCASEMI](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hscasemi/IM_hscasemi.pdf) | cross | HK | 02192.00 | — | — |
| [HSCTT10](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsctt10/IM_hsctt10.pdf) | cross | HK | 02272.00 | 12272.00 | 22272.00 |
| [SZHKDE](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/szhkde/IM_szhkde.pdf) | cross | HK | 02273.00 | 12273.00 | 22273.00 |
| [SZHKCON](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/szhkcon/IM_szhkcon.pdf) | cross | HK | 02274.00 | 12274.00 | 22274.00 |
| [HSSSHGI](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hssshgi/IM_hssshgi.pdf) | cross | HK | 02282.00 | 12282.00 | 22282.00 |
| [HSCNE](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hscne/IM_hscne.pdf) | cross | HK、US | 03100.00 | 13100.00 | 23100.00 |
| [HSUST](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsust/IM_hsust.pdf) | cross | HK、US | 03101.00 | 13101.00 | 23101.00 |
| [HSUSB](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsusb/IM_hsusb.pdf) | cross | HK、US | 03102.00 | 13102.00 | 23102.00 |
| [HSTUSS](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hstuss/IM_hstuss.pdf) | cross | HK、US | 03103.00 | 13103.00 | 23103.00 |
| [HSUSRT](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsusrt/IM_hsusrt.pdf) | cross | HK、US | 03104.00 | 13104.00 | 23104.00 |
| [HSUSMC](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsusmc/IM_hsusmc.pdf) | cross | HK、US | 03105.00 | 13105.00 | 23105.00 |
| [HSUSLC](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsuslc/IM_hsuslc.pdf) | cross | HK、US | 03106.00 | 13106.00 | 23106.00 |
| [HSTUSAI](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hstusai/IM_hstusai.pdf) | cross | HK、US | 03107.00 | 13107.00 | 23107.00 |
| [HSTUSA](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hstusa/IM_hstusa.pdf) | cross | HK、US | 03108.00 | 13108.00 | 23108.00 |
| [HSASNE](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsasne/IM_hsasne.pdf) | cross | HK、US | 03109.00 | 13109.00 | 23109.00 |
| [HSUSH](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsush/IM_hsush.pdf) | overseas | US | 03110.00 | 13110.00 | 23110.00 |
| [HKKRLC](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hkkrlc/IM_hkkrlc.pdf) | cross | HK | 03400.00 | — | — |
| [HKKRTS](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hkkrts/IM_hkkrts.pdf) | cross | HK | 03401.00 | — | — |
| [HKKRT](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hkkrt/IM_hkkrt.pdf) | cross | HK | 03402.00 | — | — |
| [HKKRBH](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hkkrbh/IM_hkkrbh.pdf) | cross | HK | 03403.00 | — | — |

`cross` 有 107 项，`overseas` 有 3 项。按版本分为价格 42、全收益 34、净全收益 34。HSCNE 两个收益版的系列字段为 `dummy`，其余收益版为 `totalreturn`，均不作为通用别名。`03105.00` 依[现行月报](https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/content/gcs/download?resource=%2Fpublic-website%2Fwebapp%2Ffactsheets%2Fen-hk%2Fhsusmc.pdf)保留 MegaCap，2026-12-29 生效的更名及范围调整须届时复核。四个港韩系列只在 HK 入口列出。

`HK` 有 107 项，`US` 有 33 项，重合 30 项，`ALL` 排序和分页前只计 110 项，`CN` 不收录。入口依据成分上市范围，不能推断指数交易所、币种或时区。单独保留 `region_id` 和 `index_type`，不并入恒生香港 560 或 Nasdaq U.S. Classic 437。`.HSID` 是本项目内部目录后缀，例如 `HSI03101V00.HSID` 对应 `03101.00`。下列六项 PI 使用国金短码，保留原 `.HSID` 搜索、深链和自选。另 104 版仍限目录与自选，收益版本不可借用价格版。`03101.00` 价格版与 `13101.00` 全收益、`23101.00` 净全收益分别计数。`hiHSUSTN` 仅返回资料，不能据此合并净收益版。

2026-12-19 复核国金 232 个唯一代码，188 个无到期日。按恒生英文名、月报 Bloomberg 代码、发布日期、基日、基点、币种及 2026-11-30 同日点位确认。每次请求须核对国金目录中唯一符号、原始代码、发行人恒生指数有限公司、收益方式 `651001001` 和未到期状态。币种来自日线。下表为 2026-12-19 核验记录，当前成分数按来源返回，未证明成分的市场覆盖、权重、历史有效性或实时能力。

| 官方代码 | 业务键 | 国金代码 | 币种 | 12 月 18 日收盘 | 当前成分 |
| --- | --- | --- | --- | ---: | ---: |
| 03101.00 | HSUST.HI | hiHSUST | HKD | 6506.12 | 53 |
| 03102.00 | HSUSB.HI | hiHSUSB | HKD | 11095.35 | 40 |
| 02162.00 | SCCEA.HI | hiSCCEA | CNY | 3275.66 | 80 |
| 02094.00 | HSSSHTS.HI | hiHSSSHTS | CNY | 10235.02 | 52 |
| 03100.00 | HSCNE.HI | hiHSCNE | CNY | 缺行 | 125 |
| 01041.00 | AHXAH.HI | hiAHXAH | USD | 2715.61 | 326 |

六项资料均返回。五项有 11 月 30 日至 12 月 18 日的 15 条日线。核验时 `HSCNE.HI` 日线缺开盘价，收盘报价与日线工具均拒绝，12 月 17 日源表收盘 4247.85 不应标为 18 日。

2023-12-20 至 2026-12-19 的 1095 天首屏另行核对。HSUST、HSUSB 各 766 行，各缺 333 个开盘价和 322 组高低价。HSCNE 共 778 行，缺 752 个开盘价和 331 组高低价。SCCEA、HSSSHTS、AHXAH 分别有 759、759、733 条完整日线。短窗口通过不能证明长历史有四价，缺项不可补造。

## 工作树目录与行情复核

`OfficialIndices` 读取上述两组公开目录，分别与固定标识合并。对每项以业务标识、名称、官方代码逐一调用 `ranked_hits`，检查前八项是否含目标业务标识。香港组三种查询各命中 560/560，Nasdaq 组各命中 437/437。合并后美国分区有 439 项，额外两项不计入 Nasdaq 分母。此检查只覆盖内存目录排序，未逐项验证浏览器、行情或成分。

指数详情与 F9 的「今年来」使用上年 12 月 25 至 31 日最后一条可用收盘记录，缺失则不显示。52 周高低取行情日往前 364 天的区间，并计入当日报价高低。近一年最大回撤取上一年同日之后的日线。两项各自要求有覆盖起点的历史、区间内至少 220 个不同日期的有效收盘、相邻记录与区间边界无超过 14 天的空档。这是前端识别稀疏历史的近似条件，不能证明交易日逐日齐全。

`COMP` 沿用 `NASDAQ`，`NDX.GI` 单列。搜索结果、资产链接、缓存和新自选均使用 `NDX.GI`。旧链接和旧自选指数记录中的 `NDX`、`US.NDX` 指向同一指数，按组去重，删除时匹配旧代码。`NDX.US` 股票与 `XNDX.GI` 全收益指数独立。未映射的恒生香港组版本用 `HSI` 加将小数点换为 `V` 的官方代码，再加 `.HI`。2026-12-10 至 16 日经 `get_index_kline` 构造、Broker 选源和 Provider 读取，`HSI`、`HSCEI`、`HSTECH`、`NASDAQ`、`SP500`、`DJI` 在 `global_indices` 各返回 5 行。裸 `NDX` 参数校验失败，不能套用综合指数行情。

## 国金实测

`data.catalog(kind=table,limit=500)` 返回 321 表，命中下述三张港指表，未发现 `us_eq_idx` 对应表。经 `data.table_detail` 查字段和索引。`data.query` 用 `query_type=table`、显式 `fields`、`filters`（field/operator/value）、`batch_size` 和 `limit`。通用 Provider 对星号仅展开前 15 列，会遗漏退市日与机构。日线无筛选读取失败，改用索引条件成功。

- `hk_eq_idx_description` 由 `gj_index_catalog_args()` 指定 `INDEX_CODE SYMBOL_CODE SYMBOL_NAME COMP_NAME INDEX_NAME_EN LIST_DATE EXPIRE_DATE PUBLISHER INDEX_BASEPER INDEX_BASEPT WEIGHT_TYPE INCOME_PROCESSING_METHOD UPDATE_TIME`。早期快照有 230 个不同源代码，44 个有到期日且名称含退市，186 个无到期日。`UPDATE_STATUS` 不能代替退市判断。`h20437` 对应 `csih20437`，禁止统一拼 `hi`。保留退市历史和收益方式原值。
- `hk_eq_idx_daily_price` 按 `INDEX_CODE` 和 `TRADE_DATE`（YYYYMMDD，gte/lte）取 `CURRENCY_CODE PRE_CLOSE OPEN HIGH LOW CLOSE PRICE_CHANGE PRICE_PCTCHANGE VOLUME AMOUNT UPDATE_TIME`。金额、成交量单位未验证。单独过滤 `TRADE_DATE eq 20261216`，上限 3000，实得 558 个不同代码。基本资料交集 55（恒生 37，港交所 18），日线独有 503。无到期日却缺当日日线 131（万得 67、中证 51、恒生 9、国金 2、工银国际和中信各 1）。港交所独有日线含 `hkHKEXT100` 及相关版本，暂不据此推断名称。仅用 `INDEX_CODE` 做集合差，单日缺行不等于停编。
- `hk_eq_idx_index_constituent` 按 `INDEX_CODE` 取 `CON_STOCK_CODE CON_IN_DATE CON_OUT_DATE CSIGN UPDATE_TIME`。另有 `UID UPDATE_STATUS`，没有权重或证券名称列。当前成分加 `CSIGN eq "1"`，保留已公告的未来退出日，如 `hiHSCI` 中 `hk1788` 的 `20270106`。调整视图返回原始进出区间，未验证历史时点可见性。

| 官方标识 | 业务标识 | 国金代码 | 12 月 16 日收盘 | 当前成分行数 |
| --- | --- | --- | ---: | ---: |
| 00001.00 | HSI | hiHSI | 21956.81 | 95 |
| 00014.00 | HSCEI | hiHSCEI | 7487.92 | 50 |
| 02083.00 | HSTECH | hiHSTECH | 3556.93 | 50 |
| 00011.00 | HSCI.HI | hiHSCI | 3159.35 | 582 |
| 待核 | HKEXAI.HI | hkHKEXAI | 5068.87 | 空 |
| 待核 | HKEXSEMI.HI | hkHKEXSEMI | 10097.43 | 空 |

前四个代码在基本资料定向查询也缺失，12 月 10 至 16 日各有五条日线。`hiHSTECHT` 和 `hiHSTECHSC` 同期各有五条，分别为股息累计和港股通版本。后两项国金成分空，无法据此断定没有成分。

## 指数成分接口

`get_index_constituents` 的香港成分查询由 `business_query` 路由到 `ext_gjresearch`。在 `providers_gjresearch.fetch` 的 `external_data` 分支仅对 `dataset=index_constituents` 调用 `await fetch_index_constituents(query, transport=transport, connections=connections)`。其余由原 Provider 处理。内部复用 `data_query`，不新增凭据路径或跨账户缓存。`arguments_json` 示例为 `{"index":"HSCI.HI","page":1,"page_size":100,"view":"members"}`，外层 `limit=100`。`changes` 按入选日期降序返回区间。国金拒绝 `weights`、非还原视图的 `as_of`、正式回测和 `.GI`。`gj_index_daily_args` 可传 `catalog=` 解析非固定代码。目录与行情、成分的可用性独立判定。

成分查询一次最多读取 3000 行，达到上限或收到不完整页即拒绝。每次请求独立读取、稳定排序再分页，跨请求数据可能更新。`data_date` 是行更新时间，`effective_from/to` 是生效区间。名称和权重缺失返回空值，无法确认的成分保留 `source_asset` 并标明限制。现场调用新入口验证 HSCI 第 6 页返回 82/582、HSI 调整记录第 1 页 100/200、动态解析 HSHYLV.HI 返回 50、HKEXAI.HI 空结果有缺口标记。上述为模块级授权抽样，未执行 pytest 或页面验收。

## 按生效日事后还原与基金参考（2026-12-18）

`view=retrospective` 要求 `as_of`。范围从已抽查的 2024-12-06 到香港昨日，仅支持 HSI、HSCEI、HSTECH、HSCI.HI 对应的国金代码。按纳入日含、退出日不含筛选，再按原证券代码稳定排序分页。已纳入且标记退出却缺失退出日、重叠命中、选中未映射证券、空集合或读取不全均拒绝。范围内未逐日认证，交易日以外也按日历日计算。`effective_to` 和 `current` 隐去，`data_date` 仍为修订日。`revision_after_effective_date` 与 `missing_revision_dates` 统计全体命中行。正式回测和要求当时可得信息的请求继续拒绝。

国金实测恒指 2024-12-06 为 82 项，12-09 为 83 项。2024-12-31 国企 50 项、恒生综合 519 项，分别有 12、114 行后来修订。恒生科技 2026-11-30 的 30 项与当月官方月报数量相同，不能拿该月报证明 12 月的权重。

`view=etf_reference` 必须显式指定基金。SP500 或 SPX.GI 对应 SPY、IVV、VOO，NDX.GI 对应 QQQ，DJI 或 DJI.GI 对应 DIA，RUT.GI 对应 IWM。OpenBB 的 Nasdaq 模型仅提供最多十项，`fund_weight` 为小数比例，`holdings_date` 未知。`pagination_complete` 仅表示这一小组记录已经读完，`complete_portfolio=false`。不填指数权重，不承诺全量或时效。

2026-12-18，Mac 开发预览 `94302a6b` 登录会话通过 HTTP `get_index_constituents` 复核。恒指 2024-12-06 分页 50+32，12-09 分页 50+33，去重后数量不变。12-09 有 2 行后修订。早于范围的 12-05 和正式权重查询均返回 `data_success=false`。

首次 QQQ、SPY 产品子进程均超时。后续逐只强制刷新，SPY、QQQ、VOO、DIA 各返回 10 项，IVV、IWM 各 9 项。批量验证曾遇到 `datahub_busy` 和浏览器操作超时，单次成功不能保证持续可用。

## 恒生价格指数别名

资产工作区、官方目录与行情适配器共享[指数身份规则](../app/research_web/datahub/overseas_index_identity.py)。启动工作区及解析官方目录时只读取映射和筛选规则，无需加载国金 MCP 客户端。

2026-12-19 补核。官方香港组的 `indexCode`、`indexShortName` 和 `PI` 同时匹配后，采用下表短码加 `.HI`。首批八项逐项核对 2026 年 11 月官方月报和国金基本资料的英文名、发布日、基日、基点，发行方为恒生指数有限公司，无到期日，收益处理为 `651001001`，日线为 HKD。香港组 560 项中，连同原有四项，`verified` 可对应 17 项，543 项待核。英文名候选仍独立计数。

| 官方代码 | 短码及官方月报 | 国金原码 |
|---|---|---|
| 02033.00 | [HSHYLV](https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hshylve.pdf) | `hiHSHYLV` |
| 02053.00 | [HSMCHYI](https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hsmchyie.pdf) | `hiHSMCHYI` |
| 02055.00 | [HSSCHKY](https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hsschkye.pdf) | `hiHSSCHKY` |
| 02222.00 | [HSIT](https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hsite.pdf) | `hiHSIT` |
| 02223.00 | [HSITI](https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hsitie.pdf) | `hiHSITI` |
| 02238.00 | [HSSEHDE](https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hssehdee.pdf) | `hiHSSEHDE` |
| 02288.00 | [HSCEISC](https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hsceisce.pdf) | `hiHSCEISC` |
| 02289.00 | [HSTECHSC](https://www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hstechsce.pdf) | `hiHSTECHSC` |

`HSHYLV.HI` 与原 `HSI02033V00.HI` 共享身份。通过原有短码实查基本资料 1 行、日线 4 行（12 月 14 日收盘 4206.02）、当前成分 50 项。其余七项分别查到基本资料及 12 月 16 日日线，未据此推定成分可用。旧代码经同一映射查询基本资料、日线、收盘报价及当前成分。报价仍取最近可用收盘，历史成分仍限原四项，权重未开放。

另五项按[恒生杠杆及反向指数编制细则 v1.9 第 5 至 7 页](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsbiosnl/IM_hsbiosnl.pdf)核对名称、更名记录、发布日、基日、基点及币种。国金基本资料均为恒生指数有限公司发布、未到期、`651001001`，各核到一行 HKD 日线。五项策略自身的官方版本均为 PI。HSBIOS、HSB2SI 和 HSB2LT 使用标的总收益计算，不能将策略与标的收益指数合并。

| 官方代码 | 短码 | 国金原码 | 发布日 | 基日 | 基点 |
|---|---|---|---|---|---:|
| 02096.00 | HSTECH2L | `hiHSTECH2L` | 2020-11-23 | 2014-12-31 | 3000 |
| 02284.00 | HSBIO2L | `hiHSBIO2L` | 2026-04-30 | 2022-12-31 | 30000 |
| 02285.00 | HSBIOS | `hiHSBIOS` | 2026-04-30 | 2022-12-31 | 30000 |
| 02286.00 | HSB2SI | `hiHSB2SI` | 2026-04-30 | 2022-12-31 | 30000 |
| 02287.00 | HSB2LT | `hiHSB2LT` | 2026-04-30 | 2022-12-31 | 30000 |

`12033.00` 全收益与 `22033.00` 净收益保持独立，不替补价格指数。`02290.00` 的[官方细则](https://www.hsi.com.hk/content/dam/wpb/hsil/index/methodologies/en_hk/hsscnmi/IM_hsscnmi.pdf)列明基日为 2022-12-30，国金 `hiHSSCNMI` 为 2022-12-02，保持隔离。搜索按官方代码、旧标识与短码去重，公开目录只证明身份，行情和成分仍受数据源授权限制。

这十三项在个人自选中新增时统一保存短码加 `.HI`。同组已有任一写法时返回冲突，旧记录不迁移。删除及重排优先使用精确键，仅在缺少精确键时匹配另一写法。 前端旧链接与自选行情按短码查询。两种写法同时存在时，星标菜单不代选删除目标，请在「板块管理」按原码移除。

2026-12-19 在开发端对首批八项按国金交易日复核 2023-12-20 至 2026-12-19 的日线，每项 737 行，最后交易日为 12 月 18 日。其余五项均可直接读取，表中前三项早期仅有收盘价，旧版完整窗口的严格请求返回 `missing_required_number`。

同一窗口分四段查询国金原表，五项策略各有 737 个唯一交易日。HSTECH2L 的开高低收齐全，保持整窗。四项生物科技策略各有 576 行截至 2026-04-29 仅有收盘价，随后 161 行完整。五项按原码查询 `hk_eq_idx_index_constituent` 均返回空集，不能由此断言没有成分。该表无权重列。

| 价格指数 | 首个完整开高低收交易日 | 从该日起完整行数 |
| --- | --- | ---: |
| HSSEHDE.HI | 2024-01-30 | 711 |
| HSCEISC.HI | 2026-05-18 | 150 |
| HSTECHSC.HI | 2026-05-15 | 151 |
| HSBIO2L.HI | 2026-04-30 | 161 |
| HSBIOS.HI | 2026-04-30 | 161 |
| HSB2SI.HI | 2026-04-30 | 161 |
| HSB2LT.HI | 2026-04-30 | 161 |

国金日线保留每个有效收盘及当日实际返回的开、高、低价。表中起点只表示完整蜡烛的起点。缺少开、高、低价时返回 `partial` 和 `index_incomplete_ohlc`，F5 按日、周、月显示收盘线，F9 标明缺价。只有旧版或缺收盘导致的 `missing_required_number` 且跨越表中起点时，才重查完整后段并标明起点。缺收盘、非法数字、错码或重复日期的原请求仍失败。

2026-12-19 复核上述窗口，四项生物科技策略各 576 个发布前收盘均为正值，日期在基日后、发布日前，按回溯序列展示。数据源当前可查到这些值，无法证明当日已发布或可用于时点回测。`HSHYLVDV.HI` 737 行均只有收盘，保持原收益版本。`HSUST.HI`、`HSUSB.HI` 各 766 行缺开盘 333 行、缺高低 322 行。`HSCNE.HI` 778 行缺开盘 752 行、缺高低 331 行，最后交易日 12 月 17 日收于 4247.85 CNY。`HSUSTN.HI` 无数据，保持空结果。
