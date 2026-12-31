# Research Web DataHub

`WarehouseBridge.read` 在行渲染和来源元数据回调完成后复核原主体的读取权与导出权。普通查询和历史时点查询均需通过复核才能返回原件及结果行。

> **2026-12-31 阶段 C · DataHub 模块化拆分与单一 Asset/Source 注册表（SSOT）**：新增纯标准库 L0 内核 `core/asset_registry.py` 统一收敛 12 大资产族（A 股/ETF/场外基金/中证/国证/申万/交易所宽基/港指/美指/港美股/债券/衍生品与大宗）及核心基准指数元数据，`DataHub`、`fingpt_harness/compare_prefetch.py` 与离线引擎共用同一真相源；将 `app/research_web/datahub/__init__.py`（3,360 行）按职责拆分为 `probe_mixin.py`、`local_readthrough_mixin.py`、`market_session_mixin.py` 与 `weekly_report_mixin.py`（`__init__.py` 降至 1,594 行，100% 保持公共导出与测试 monkeypatch 兼容）。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"阶段 C 仅做 DataHub 内部 4 个 Mixin 子模块拆分与纯标准库 L0 资产/基准单一注册表下沉（core/asset_registry.py），不改变外部 HTTP/MCP 路由、数据契约、权限边界或部署拓扑。","diagrams":[]} -->

> **2026-12-31 Track 1 统一数据湖调度状态、核心表优先排序与 Parquet Schema 加固**：`UnifiedLakeReaderMixin.unified_lake_status_summary()` 新增 `_DATASET_DISPLAY_PRIORITY`（核心行情/资产/财报/宏观表置顶，治理表殿后）与 `_detect_external_pit_scheduler()`（汇总 `sync_runs` 与 WorkDisk 宿主 `com.rwb.pit-lake.*.plist` / 日志心跳，消除「后台调度器未激活」误报），`local_store/routes.py` 保留统一湖真实调度状态；`daily_equity_sync.py` 盘后收尾自动刷新 `data_catalog` 统计并扩展 Parquet 增量导出表清单；`export_duckdb_parquet.py` 改由 SQLite `PRAGMA table_info` 显式构造 PyArrow Schema，彻底修复多千万行导出首片全空列 `cast_null` 漂移。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"复用既有 /api/research/data/local-store/status 契约透出统一湖调度心跳与优先级排序，并在离线同步/导出链路内部加固 data_catalog 刷新与 PyArrow Schema，无新增路由、依赖或部署拓扑。","diagrams":[]} -->

> **2026-12-31 DataHub 中心本地仓改接统一湖 & 退役第一代遗留连接器**：`UnifiedLakeReaderMixin` 新增 `unified_lake_status_summary()` 与 `unified_lake_list_open_gaps()`，`/api/research/data/local-store/{status,datasets/{id}/gaps}` 在未初始化旧 `market-data` 目录时直读真实 WorkDisk Option-A 统一数据湖（`data_catalog`/`sync_watermarks`/`sync_runs`/`sync_gaps`/`raw_originals` 与真实磁盘体积），`POST /sync` 增加 409 防护避免误建旧目录；同步物理删除已废弃的 `core/connectors/`、`services/market_data_scheduler.py` 及 13 个旧连接器单测，并将 `layer-boundaries.json` `core_legacy_ratchet` 白名单由 6 收紧至 5。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"复用既有 /api/research/data/local-store/* 接口与前端 LocalStoreStatusData 契约直读 Option-A 统一数据湖，并删除零生产使用的第一代遗留连接器模块，不新增路由、依赖或部署拓扑。","diagrams":[]} -->

> **2026-12-30 数据层阶段 B 读穿拆分与 L0 共享内核收口**：新增纯标准库 `core/lake_common.py`（零 `pydantic`/上层依赖）作为 `WORKDISK_APFS_UUID`、`LAKE_SOURCE_TO_DATAHUB`、`apply_sqlite_perf_pragmas`、`safe_float`、`strip_proxies` 单一真相源，同时被 `app/research_web/local_store/` 与 `research_engine/ingest/` 共用；将 `app/research_web/local_store/reader.py`（3,159 行）中的主力 Option-A Unified Lake 读穿引擎拆分为独立 `app/research_web/local_store/unified_lake_reader.py`（`reader.py` 降至 1,461 行，100% 兼容既有接口）。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"阶段 B 仅做纯标准库 L0 公共内核下沉与 LocalDataReader 内部拆分（reader.py + unified_lake_reader.py），不改变外部路由、数据契约、权限边界或部署拓扑。","diagrams":[]} -->

> **2026-12-30 数据层阶段 A 读穿与同步提速**：`LocalDataReader` 新增按 `(path, st_dev, st_ino)` 绑定的线程本地只读长连接池（自动感知原子替换与异常自愈、提供 `close()` 回收）并统一启用 `128 MiB cache + 2 GiB mmap + query_only=ON`，同时对不存在的旧 `market-data` 目录直接短路跳过冗余校验；离线侧 `lake_store.py` 同步启用高性能 SQLite PRAGMA，`index_universe_sync.py` 将全表扫描改为主键 `JOIN dim_assets` 查重，`export_duckdb_parquet.py` 补齐失败分支 staging 清理。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"阶段 A 仅在既有 LocalDataReader 与离线 lake_store 内部优化 SQLite PRAGMA、线程本地只读连接复用、主键 JOIN 查重与 DuckDB 临时文件清理，不改变路由、存储拓扑、依赖或权限边界。","diagrams":[]} -->

> **2026-12-24 市场模块公开行情扩展**：`get_index_quote` 新增 `global-extended-v1`（含 `STAR_ALL`/`HXC`）与 `macro-tape-v1`（含 `FTSE_A50`/`USDCNH`/`COMEXGC`/`DXY`）；`get_stock_board` 新增东财 4 个情绪复盘池（`broken_limit_pool`、`limit_down_pool`、`prev_limit_up_pool`、`daily_billboard`）；`get_stock_quote` 新增 `view="tencent_overseas"` 批量获取港股/美股精选行情，全部复用既有外部源注册表与超时熔断契约。

## 历史事实与当前证据权限

研究项目通过 `datahub.monthly_facts.read_monthly_fact` 核验月度事实。服务端为当前账号绑定 `BoundReadiness`，迁移时另核目标市场。读取器先查目标期在截止时点的就绪状态，再从 MarketStore 读取同一时点的数据集，按全组指标重算版本并核对采集与验证回执。只有发布、入仓和核验时间符合截止要求且当前仍有读权，才返回该字段的值、版本和证据引用。

未绑定目标市场、频率不符或证据版本不一致时，保留该期缺口和原因。撤权时停止返回事实。样例、日线事实或事后修订不能补作当时可见的月度输入。操作员可通过 `scripts/rsi_monthly_ingest.py` 维护 `<store.root>/rsi_monthly_facts.sqlite3`（`datahub/rsi_monthly_store.py`）与账号级原始/目标市场绑定；历史回溯支持显式选择 `historical_vintage` 合同（保留真实 `ingested_at`/`recorded_at`，强制 `available_at <= cutoff` 与当月交易日映射，未验证事后导出默认失败关闭），前向 M6 观察期继续强制 `realtime_captured`。按月重算与缺期处理见[研究项目操作指引](research-rsi.md)。

单期就绪查询可通过 `RecordedFacts` 同时按发布时间和入仓时间筛选。假设一项更正标注周一发布，周三才入仓，重放周二时仍选当时已入仓的版本。双源核验需要在同一只读快照中读取事实与原件。

Host 通过 `protect_evidence` 包装就绪读取器。历史截止时间决定可见版本，当前授权决定能否使用。即使采集与验证引用相同，也分别检查两个角色。读取器固定绑定时的权限代次，最终仓库访问复核后再次校验。权限代次变化后，Host 必须按新授权重新绑定。检查期间权限代次改变或任一角色失去授权时，拒绝读取，禁止退回较早的通过回执。接入方仍需提供真实授权策略、单调递增的权限代次和历史记录。本接口不启动生产调度。

## 按截止时点只读查询就绪状态

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在 DataHub 内复用 MarketStore 的授权读取和受信回执，不改变路由、存储结构或权限边界。","diagrams":[]} -->

Host 调用 `datahub.readiness.query_readiness(actor=..., scope=..., source_id=..., dataset=..., target_period=..., as_of=..., reader=...)`。主体来自认证上下文，`ReadinessReader` 由服务端绑定当前有权读取的 MarketStoreService 和按 EvidenceKey、UTC 截止时点查原件与验证回执的可信函数。禁止从请求体注入 reader 或回执。只查单个业务日期，每个声明指标恰有一个同频、无额外维度的非空标量。数组和对象在查回执之前即被拒绝，空值、空字符串及纯空白文本仍待补齐，零与布尔假值有效。查询开始、事实读取和回执查询返回时检查取消信号，取消后不生成可执行的就绪结果。预定时间和无数据日证明均不能代替事实。

`known_at` 取采集观测及各事实入库字段的最晚值，`ready_at` 来自对该完整版本的验证通过回执。仅消费 `status == "ready"` 且 `known_at <= ready_at <= as_of` 的结果。按主体、scope.key（含来源和配置）、dataset.key、日期及 `version` 去重。版本为按指标名排序的事实 identity 数组的规范 JSON SHA256，重复验证不换版。`evidence_refs` 依次引用采集和验证凭证并去重。`pending` 或 `blocked` 不返回版本、就绪时间或凭证。读取事实和查找凭证后分别复核当前权限。缺证、错版、拒权均禁止放行，撤权后不返回事实时间、版本或凭证。

历史读若选中截止后才入库的回填修订，保守返回 `pending`，不推断旧版。现有入库字段不证明独立的数据库提交时间。无受信验证回执的来源不能凭入库、日历或连接状态推算就绪。

## 单次指定来源与历史复用

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"现有业务工具执行接口增加可选的单次来源参数。会话和系统域继续经相同的查询、Broker、读取器与快照路径，逐源复核授权。","diagrams":[]} -->

`POST /api/research/data/tools/{tool_name}/execute` 的会话与系统域请求都支持顶层 `source_override`。例如查询日线时可提交 `{"scope":"cli","source_override":"wind","arguments":{"asset":"600519.SH","start_date":"2025-01-02","end_date":"2025-01-03"}}`。省略该字段沿用工具原有策略。指定时只允许本次访问该来源，不写默认配置。仓库仍可复用本地交易日历。严格指定其他来源时，日历缺失也不会联网调用 AKShare。工具已固定其他来源时返回 `data_source_conflict`。来源未授权或口径不匹配时保留 Broker 的拒绝原因。业务参数 `arguments.source` 保持原义。

响应的 `provider`、`retrieved_at` 和 `as_of` 分别标识执行来源、取数时间和数据时点。统一湖混合结果的全部来源（含实际用于复权的因子来源）见 `provider_metadata.local_store_sources`。缓存复用时逐一复核配置摘要和授权。`auto` 只表示请求时自动选源，不能充当历史来源。盘前上一个有效交易日的独立缓存和滚动快照均按原来源复核，缺失授权证据时跳过。缺少相关证据的旧统一湖及拼接快照不能复用，同一调用标识重放失败时应使用新标识重新查询。

回测回执分开记录原始请求指纹和首次选定的来源。相同调用标识重放时复核原来源授权，优先级变化不触发重新选源。缺少锁定来源的旧回测回执拒绝复用。回测查询保持指定的历史时点，不跨源补查。此约束不提供已经被覆盖的历史版本。缺少可验证时点的查询仍可能返回 `data_pit_unavailable`。

## 注册发现与按连接验证

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"复用现有业务工具、来源绑定和进程内取数证据，在目录与详情按实际连接区分能力状态。探测按配置摘要隔离，不新增存储、路由或授权入口。","diagrams":[]} -->

通过 `/api/research/data/catalog` 的 `business_domains` 和能力的 `canonical_tools` 发现已有工具。目录及来源、能力详情的 `bindings[].verification` 使用同一套定义。`registered` 表示存在绑定，`eligible` 要求已经实现、允许且来源可调用，`available` 还要求至少一条当前连接有该能力的有效成功记录。查询仍经原业务工具、授权和 Broker，未验证不阻止首次合法调用。`summary.callable_sources` 不能当作已验证来源数量。

`connections` 列出 `connection_ref`、`status` 和 `available`。单连接使用 `default`，多账号用来源和配置项 ID 的摘要作关联标识，不返回账号名。知丘按实际命中账号归属。缺少可信匹配的池级结果只留在 `execution_evidence`（引用为空），不推断首个账号成功。状态区分 `unconfigured`、`unverified`、`success`、`empty`、`partial`、`failed`。来源级探测、目录和缓存均不能验证具体能力。改配使整个来源旧证据失效，探测幂等键也按配置隔离。授权复核失败或最长 300 秒过期后须重新取数。

验证只表明该能力近期有成功样本，不保证全部数据集、市场、历史覆盖或时点真实性。历史日线多口径、北交所缺口及分段来源仍须分别核对。

> **2026-12-24 情报模块 27 路实时媒体源、美债拍卖日程与知丘公众号契约修复**：在 `app/research_web/datahub/external_sources.json` 新增 3 源 4 路公开只读媒体源（`ext_gelonghui/live-flash`、`ext_gov_cn/latest-policy`、`ext_gov_cn/news`、`ext_hkex/news-releases`）并补齐 `ext_wallstreetcn/global-articles` 端点，使 `EXTERNAL_SOURCES` 增至 76、连接中心清单行增至 86（同步下线资讯中心 5 路噪音/熔断/403 源）；财经日历复用既有 `ext_treasury/upcoming`（2026-12-24 macOS 本机实测 HTTP 200，失败优雅降级）；修复 `opinions.py` 与 `research_insights.py` 无关键词读取知丘公众号/晨报时的参数契约，统一经 `query_external_dataset("zhiqiu_wechat", ...)` 执行。

> **2026-12-22 资讯中心 25 路外部媒体源与专题看板 4 路外部接口全量登记**：在 `app/research_web/datahub/external_sources.json` 新增 12 个外部媒体源（`ext_cnbc`、`ext_marketwatch`、`ext_wsj`、`ext_ft`、`ext_investing`、`ext_bbc`、`ext_ecb`、`ext_bea`、`ext_eia`、`ext_boj`、`ext_nvidia`、`ext_sogou_weixin`）与 4 个专题看板公开数据源（`ext_gold_api`、`ext_noaa_enso`、`ext_sge`、`ext_naver_finance`），并在既有 `ext_cls`、`ext_jin10`、`ext_bls` 与 `ext_eastmoney`（`global-quotes` / `global-kline`）补齐端点，使 `EXTERNAL_SOURCES` 由 57 增至 73、连接中心总清单行由 67 增至 83；所有外部来源均统一经 DataHub 单一清单登记并在设置页「数据源 → 已整理外部来源」自动可见。

## FinGPT 工具与来源

已授权的单用户开发实例从自身运行目录的 `fingpt-wiki.json` 读取面对面知识库配置。该文件仅本机当前用户可读写，包含空间编号和已确认的人物节点映射。查询通过已登录用户的飞书 CLI 只读执行，不写回云文档。飞书同步的研究集合和术语仍经原服务读取。实例配置、令牌、文档内容与临时快照不纳入源码。

普通本机问答还可按业务问题补查空结果、未配置来源和缺失字段。个人 RWB 只调用授权的同名只读业务工具，禁用嵌套外部查询、任意 SQL 与写入工具。使用 Codex 的 rwb 连接地址和系统凭据库。远端返回的原始供应商与日期保存在独立会话快照。工具目录与实际取数分开验证。

本机问答可在已知临时执行故障后经已有外部数据工具[补查 AlphaDesk](DATA_SOURCES.md#fingpt-本机临时故障补查)。补查参数由宿主根据已校验的主查询生成，在调用、缓存回执和连接器入口核对本轮授权。宏观概览仅发出一次，按观察期过滤。旧资料仅限同会话近期可重授权的同指标，不能补全未覆盖年份。

普通研究与 DSH 工具共享 DataHub。新增的 `ext_alphadesk` 经 `query_external_dataset` 接收白名单数据集和具名参数，固定技能读取项目配方，额外策略从本机目录选择，原库独有数据由受限回环连接器提供。适配器不读取原始密钥，不接收自定义域名。`recorded_case` 仅保留用户可见材料，不保存原始隐藏过程。开发预览通过私网访问时无法发起本机研究库查询。非租户工作台的直接本机请求沿用独立的请求上下文，不把本机权限写入配置。通用工具文档不列出仅限本机的 AlphaDesk，传入运行时目录时按当前请求的权限展示该来源。实际来源按每份快照的供数方和时间确认。详见 [26 项来源对照](DATA_SOURCES.md)。

`get_financial_news` 显式指定 `source="cnstock"` 时，通过 `search_news` 只读查询 Market Pulse 的 `/Volumes/WorkDisk/Data/market-pulse/db/market_pulse.sqlite3`。原来只查新闻或快讯的调用改用 `content_type="news"` 或 `content_type="flash"`。默认 `all` 在同一次查询中合并排序后截取，逐行返回 `content_type` 和原频道。数据库缺失时目录显示依赖不可用。默认选源不包含归档。查询只匹配标题和正文，快讯覆盖快讯、快讯·公司、盯盘。采集状态见 `provider_metadata`，停更时保留历史快照并提示风险。非主租户需由本人运行的 RWB 模式桥接端提供归档，客户端校验快照的来源及各行来源。独立版桥接端未接入该归档。

`get_commodity_spot` 支持按品种自动选源：国际贵金属与大宗商品基准（`XAUUSD`/`XAGUSD`/`WTI`/`BRENT`/`LMECU`/`COMEXGC`/`COMEXSI`/`COMEXHG`）默认走免密钥 `ext_global_commodity`（新浪全球商品日 K + 最新报价合并，周末凌晨盘后镜像报价自动去重），其中 `XAUUSD` 允许回退至已授权华源 MySQL `goldtiming.gold` 或显式 `source=mysql`；国内上金所现货（`AU9999`/`AUTD`/`SHAU`/`PT9995`/`IAU9999`）走 `ext_gjresearch`（`gjresearch_derivatives.py` 显式字段与索引过滤）。`get_futures_kline` 与 `get_bond_market_data`/`get_bond_basicinfo` 同步改用国金显式字段与索引条件（股指期货使用 `INDEX_CODE`，期货主连映射 `shfAU`/`cfeIF`/`cfeTL` 等，可转债使用小写 `sh`/`sz` 前缀并在 `market_bars(asset_type=bond)` 优先 `ext_gjresearch`）。`get_commodity_fundamentals` 默认切至免密钥 FRED CSV（`dataset=fred_commodity`），保留显式 `worldbank_pink_sheet` 与 `cftc_disaggregated` 并如实透传上游错误码。

`search_assets` 沿用港美目录授权。恒生跨市场及海外目录在 HK、US、ALL 分别有 107、33、110 版，重合的 30 版只计一次。若系列缺版或身份变更，受影响的入口会在 `limitations` 返回 `HS.official:partial`。例如 `query=03101.00, asset_type=index, market=ALL` 返回恒生港美科技价格版，`asset=HSUST.HI`，保留 `HSI03101V00.HSID` 搜索别名。六项已核验价格版使用各自的 `.HI` 短码查询国金，另 104 版保留目录身份。用 `region_id` 读取原始地区，`search_markets` 仅标注检索入口。`.HSID` 仅供[目录检索](overseas-indices.md#恒生跨市场及海外目录)，指数行情、K 线、档案和成分工具拒绝该标识。

国金指数快照缺少开、高或低价时保留原始收盘，报告 `partial` 和 `index_incomplete_ohlc`。严格质量判定仍为未通过。资产页仅按来源、分页、标识、日期、价格及缺项逐项核验后展示收盘线，不能用于正式时点回测。

[十三项恒生价格指数](overseas-indices.md#恒生价格指数别名)的官方旧标识和短码可查询国金基本资料、日线、收盘报价及当前成分。实际返回依授权及源端覆盖而定，不扩大历史成分或权重权限。

当前公开的[业务工具目录](research-web-business-tools.md)覆盖 10 个业务域、48 项工具。实际可用范围取决于授权和数据源配置。

目录查询在清退过期记录后读取已完成探测的独立快照，再核对当前配置摘要。并发启动或结束的探测可在下一次查询中看到。幂等键、等待者和结果一起维护，等待者取消不会取消共享探测。配置读取、供应商调用和完成通知均在锁外执行。

国金 `search_assets` 对 `META.US`、`BRK.B.US` 等完整美股代码优先复用新鲜目录。目录缺失或过期时仅按 `SecuCode` 过滤，覆盖信息标为 `scope=exact`，不写入全量或优先目录。收齐所有匹配页后，按此时的纽约日期统一排除已退市证券。同码仍有多个不同在市身份时不选取，过滤失效时不回退全表。名称与无后缀查询沿用原目录检索。

国金美股资料、日线、收盘价和概念查询先核对[交易市场与证券类型](overseas-source-audit.md#国金美股同码证券)，再按纽约日期校验退市状态。只有唯一符合条件的证券可用于后续查询。市场缺失或未知的行不参与匹配，同代码的其他市场记录即使退市日期错误也不影响美股选择。

国金批量报价的并发异常全部属于同一种证券身份错误时，保留 `gjresearch_security_inactive_or_unsupported`、`gjresearch_security_ambiguous` 或 `gjresearch_identity_mismatch`。混合身份错误或未知异常统一返回 `gjresearch_request_failed`，不包含上游异常文本。以上四个错误都不会触发自动换源。

国金港美股票按香港或纽约当地退市生效日筛选。自动日线查询接受空结果和短期快照，不跨源补行。国金失败时优先记录具体错误码，保留历史时点和原生字段限制。详见[日线对照与日期口径](overseas-source-audit.md#港美日线自动选源与末日核对)。

北交所股票的标准报价、公司概况和历史日线接受显式 `920xxx.BJ`（例如 `920185.BJ`）。AKShare 股票目录按 `BJ` 标记，东财公司概况使用 `BJ920185`。不从裸码推断北交所，不把 `899xxx.BJ` 指数当股票，也不混查港美股。沪深原始日线的人民币及股数单位保证不延伸到北交所，实际覆盖以各来源返回为准。

AKShare 与东财行情按显式请求的标的核对覆盖。部分缺失标为 `partial`，全部缺失标为 `empty`，`result.missing` 列出缺失标的。东财在分页前核对全码或裸码，保留上游完整性限制和 `metadata.missing` 字段缺失统计。东财公司概况无记录时返回 `empty`，记录中的 `ORG_PROFILE` 必须为非空文本，如含 `SECURITY_CODE` 则须与请求代码一致。

已获授权的非主租户请求实际走本地数据桥但桥未配置时，执行返回 HTTP 503 `local_data_bridge_offline`，不会回退到宿主凭据。CLI JSON 透传 `pagination_complete`、`provider_total`、`pages_fetched`，未提供时为 `null`。

涨停池按日期查，不接受 `asset`。东财按股票分页查公告时不接受关键词或日期筛选。知丘公告的股票参数限沪深 A 股。公开纪要只支持 `meeting` 的 `asset` 和 `limit`，只返回页面摘录。需按关键词或起止日查询时请指定 `source=zhiqiu`，知丘日历 `conf_calendar` 仅按起始日和条数查询。详见[数据工具](manual/pages/reference-datahub-tools.md)。

`get_index_constituents` 的 `page` 范围为 1–9999，`page_size` 为 1–500。DSH 在本地检查边界，后端对所有入口再次校验。国金港股指数成分在原始数据通过完整性校验后分页。合法页码超过末页时返回 `empty`，保留总数并标记 `has_more=false`。原始记录达到 3000 条或分页不完整时仍报错。

国金港股公司资料和财报只接受有效普通股。`STATUS=101001000`、`SECURITYTYPE=ORD`、非临时代码三项条件必须同时满足，并且未提供退市日或退市日尚未到达，才可关联公司。无合格记录但存在同代码资料时返回 `gjresearch_security_inactive_or_unsupported`。

查询华源港股评分时，`get_quant_portfolios_signals` 接受 `view=ai_scores`、`model=score_hk` 和 `asset=00700.HK`。返回的 `S_INFO_WINDCODE` 为 `0700.HK`。评分查询遇到 MySQL 缺列或缺表时，检查 `data_success=false` 和 `limitations` 中的 `vendor_schema_invalid`，不能当作零分或无记录。未传日期时取表内最新交易日，详见[实测记录](overseas-source-audit.md#华源业绩会与财经日历)。

`get_earnings_transcript` 显式使用 `source=zhiqiu` 查询业绩会时，来源处于静默时段会返回 HTTP 503 和 `quiet_hours`。此时无法判断有无纪要，请在开放时段再查。

知丘 `get_stock_consensus` 的 `expect` 只接收单个六位证券代码，例如 `600519.SH` 或 `600519`。省略 `asset` 时可用 `query` 提供代码。明确传入的证券不会被关键词替换。港美股代码返回 HTTP 400 `invalid_data_query`。互动问答和调研支持关键词检索，命中时仍需核对发行人。

## 港美股票与指数（2026-12-17）

`get_stock_financials` 查询 `.US` 股票的利润表、资产负债表、现金流量表和财务指标时，默认使用 OpenBB Nasdaq。若显式指定 `ext_gjresearch`，国金适配器通过凭据检查后返回 `failed`，首项限制为 `gjresearch_us_financials_unsupported`，不会请求上游或改用其他来源。该限制表示适配器未支持美股财报，不能据此判断上游覆盖或账户权限。

适配器只看到编译后的请求，`query_external_dataset` 提交相同结构时也会得到上述结果。请求参数仅含 `dataset`（`equity_income`、`equity_balance`、`equity_cash` 或 `equity_ratios`）和 `arguments_json`。后者仅含 `params`，其中四个字段分别为美股裸代码 `symbol`（如 `AAPL`、`BRK.B`）、`provider=nasdaq`、`period=annual|quarter` 和整数 `limit`（1–20）。仅传同名数据集、使用港股或 A 股代码、指定其他提供方时，仍返回 `gjresearch_dataset_unknown`。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"目录和探测共享进程内状态，快照读取不改变服务边界、接口与授权。显式指定国金查询美股财报时，仅在现有适配器中识别业务工具生成的财报数据集并返回既有错误码。沿用查询授权、凭据检查及错误记录路径，无新增服务或数据流。","diagrams":[]} -->

`get_index_quote` 支持在 `arguments` 内或执行请求顶层传 `refresh=true`，任一处为真即请求刷新，仍须通过原有来源授权。`scope=market` 的指数集合及 `HSI`、`DJI`、`SP500` 等全球指数单查默认只读缓存，尚无快照时返回 `not_loaded`。

美股英文搜索将 `Apple Inc.` 的简称 `Apple` 排在 `Apple iSports Group Inc` 等较长前缀之前。精确证券代码仍优先。

当前 10 域共 48 个业务工具。31 个工具存在公开路径，17 个需要凭据或独立环境。工具的公开状态不保证其每个市场都能直接查询。

非主账号的独立桥接能探测国金连接，但 `mcp_standalone` 只返回工具目录或原始协议响应，无法提供规范化业务行。服务端返回 `local_data_bridge_invalid_response`，不将其计为搜索、日线或成分结果，也不借用宿主账号。

| 需求 | 入口与口径 |
| --- | --- |
| 证券身份和日历 | `search_assets` 以 `market` 区分 CN、HK、US 和 ALL，指数传 `asset_type=index`。`get_trading_calendar` 当前只提供境内日历，HK、US 返回 `overseas_calendar_unverified`（422）。 |
| 行情和档案 | `get_stock_profile` 境外仅用 `profile`。`get_stock_quote` 每批最多 20 只同市场股票，国金返回最近可得日收盘，逐行核对交易日。`get_stock_kline` 限不复权日线，自动候选依次为国金和腾讯。显式 `price_source` 不回退，Nasdaq/Cboe 仅供 OpenBB 美股路径。 |
| 报表 | `get_stock_financials` 每次一张表，`periods` 为 1 至 20 的整数。港股按国金公司代码读取，区分报告期与披露日。美股经 OpenBB 转 Nasdaq。 |
| 指数 | 腾讯固定九个指数的报价和日线与国金目录独立。`.HI`、`.GI` 是业务参数可接受的后缀，实际覆盖需核实身份和数据集。`get_index_constituents` 查询香港指数当前成分、调整记录或显式事后还原，也可单独查询美股 ETF 前十持仓参考，缺失权重、历史时点及未映射证券不得用于正式回测。 |

腾讯港股不复权日线允许在日期、开盘、收盘、最高、最低与成交量之后附带[已核验的第七列](overseas-source-audit.md#腾讯港股日线附注)。附注不参与复权，也不改变交易日和报价币种。未知结构仍会拒绝整段响应。

港美指数检索经账户授权后合并固定标识、国金香港指数和所选市场的公开目录。`market=ALL` 在此业务入口同查港美，Web 搜索默认还包含境内。行内 `provider` 标识实际来源，`directory_only` 仅证明身份。`metadata.directories` 分开报告目录状态，公开目录失败时查看 `limitations`，此时 `pagination_complete=false`。分页完整只针对所选目录与关键词。`pages_fetched` 只累计国金分页。

参见[港美股来源核验](DATA_SOURCES.md#港美股交叉核验2026-12-17macos)和[指数目录核对](overseas-indices.md)。

## 多用户个股估值的临时响应

[网关估值试点](architecture/research-web/04-api.md#多用户个股估值)直接读取服务端授权的已有记录，或经用户本人的在线助手取数。两条路径都不调用 DataHub 的候选源选择、重试、快照发布或入仓。普通账户不能借主账户来源补列，个人结果不能更新共享值。排查此类查询时不要以新建观察或遗留快照作为成功条件。其他数据桥能力仍沿用各自的持久化合同。

> **2026-12-13 Track A M1 统一选项 A 标准仓读穿与缺口拼接（V2-0.3）**：`LocalDataReader.plan_read_through()` 新增纯标准库只读 SQLite WAL 通道，支持直连 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3`（`bars_daily_raw` + `adjustment_factors` 动态前/后复权 + `trading_calendar` + `sync_gaps`）；`DataHub._local_store_read` / `_stitch_local_gaps` 对完整历史窗口直接毫秒返回本地命中，对当日或交易日历缺口仅向上游补拉缺失子区间并按日期确定性拼接，`get_stock_quote` 与 `refresh=True` 强制绕过本地直连上游。未新增运行进程、外部服务或生产依赖。

> **2026-12-11 非主租户全数据源本机桥接隔离**：非主多用户租户（`RWB_TENANT_MODE=1` 且 `RWB_TENANT_PRIMARY!=1`）通过 `local_data_bridge_required()` 在目录、探测、Provider 执行（含 Wind/天软/iFinD 及全部公开源）与资产目录入口强制走 `bridge_client.py` 转发至用户本人电脑（`scripts/rwb_data_bridge.py`）；未连接桥接时服务端所有数据源保持 `blocked_config`/`unavailable`，绝不共享或调用宿主凭据、本地终端或服务器网络出口。

> **2026-12-03 Phase 2 四通道收敛**：HTTP API（`/api/research/data/tools*`）、入站 MCP（`/mcp`）、内部 DSH Agent（`runtime/public-data.mjs` + `datahub-tools-schema.json`）与 `./rwb data` CLI（`app/cli/commands/data.py`）四条通道现已全部统一至 `app/research_web/datahub/task_contracts.py` 与 `domains.py` 定义的 **7 个 Wind 业务域共 52 个规范工具**；`DataHub.query_system` 与 `snapshots.py` 新增 `"cli"` 隔离作用域（`datahub_system/cli/`），`DataHub.execute_tool` 补齐 `"as_of"` 覆盖透传并保留 `EconomicData`/`FinancialData` 业务 `source` 字段不冲突。

股票、指数与 ETF 的日线请求分别记运行时来源健康。指数日线 SDK 主接口失败时，可从已登记的新浪公开端点读取最近 400 条日线，只有请求的两个日期都在该窗口内，且截止日早于今天时才使用，快照保留上游端点和响应原件。未找到健康出口时，查询返回明确失败并结束轮询。

沪深个股的共享概览请求在天软保留原生日线默认字段，收盘价、成交量与成交额继续沿已核验的字段字典。天软指数报价的截止日期取返回行中的行情日期，缺失时留空。

A 股行情样本、公司研究资料、行业分组和公告在业务目录中各有工具入口。东财 F10 经营分析经固定公开端点
读取 `hxtc`，核对上市公司代码、保留来源文本与原始响应。结果使用现有账号查询和快照合同。
可直接查阅[工具与覆盖](research-web-business-tools.md#工具目录)。


资产观察的 stock/daily/none 历史区块（截至昨日）与 MCP get_stock_kline 共用
`contracts.stock_kline_query`，携带同一规范原始日线语义进入原查询、Broker与冻结链。
页面来源/refresh保留，不新增MCP回环；原复权、分时和canonical历史继续独立路径。
详见[业务工具合同](research-web-business-tools.md#k-线与仓库规划)。

DataHub 业务工具复用原账号 Host 与查询/快照链；十域工具目录、岗底斯正式不复权行情绑定、
仓库交易日缺口合并及财务字段边界见[业务工具合同](research-web-business-tools.md)。
开启 `RWB_LOCAL_DATA_READ_ENABLED=1` 时，`LocalDataReader` 同步衔接 `market_intraday`（股票/ETF 分钟线及 `[begin, end]` 窗口过滤）与带交易所后缀的 `fund_data` 代码（如 `510300.SH` 回落命中 6 位 `fund_records`），未命中或传 `refresh=true` 仍沿原链回源实时上游；详见[本地数据存储设计](research-web-local-data-store.md)。
安装依赖与原固定 DSH 保持不变。

金融数据 MCP 作为 `ext_finance_mcp` 接入原 `external_data` 能力，使用当前账号的一份
客户端令牌，复用原查询、原件和快照。WeKnora 经新确认的 configured scope 查询当前
callable／allowed 来源，旧 FRED/BLS 授权不自动扩权。见[金融 MCP 合同](research-web-finance-mcp.md)。

知识工具的正式单轮分支仍只提交会话 query／hit_id，由 Host grant 派生资料范围并校验原生首轮，不允许模型把知识库、scope 或文档白名单写入工具参数。会话回执绑定资料原件与当前请求；这条资料链不绕过 DataHub 来源准入、供应商授权、金融快照或 PIT 门。见[单轮资料合同](research-web-weknora.md#host-批准范围的单轮研究)。

`research_search_knowledge`／`research_read_knowledge` 在既有可信Host回调提供独立的知识命中投影；`knowledge:`引用由会话回执和原件／分块指纹核对，不把模型文本登记为来源。金融取数、DataHub快照和供应商权限继续沿原链，未知资料时点不获得PIT资格。见[资料合同](research-web-weknora.md)。

首批资料将官方公告与原生日线原件和显示原值分开；趋势、风险原值不自动提升为合格六维证据。

综合总览新增独立 global-v1 九指数公开适配，复用已注册腾讯历史端点和 httpx，固定身份、
响应容量、日线及报价交叉核验；旧12/24指数和仓桥合同保持。GET 只读，刷新沿原显式
POST；源量单位未知、今日取得历史不具备 PIT 的限制见[九指数合同](research-web-global-indices.md)。

入站 MCP 使用同一路由的受信 frozen-read 协议，先校验存活后端确认响应，再读批准原件。探测 catalog 不读取业务数据，严格模式拒绝可能写回执的交接和 outputs；manifest 原字节与 rows 摘要独立验证，不使用通用文件列表或 Provider 查询。

研究场景及资产资料复用已取得快照，保留每份原件／manifest摘要、主体、实际期间、单位和来源。多跳与旧式交接继承当前权限校验；数据行、下载和冻结正文投影不能因复制进入新会话而绕祖先撤权。已知错主体／越截止拒绝，未知披露时点保持覆盖缺口；原数值、供应商字段映射及来源准入不由场景改写。对照材料角色明确，不将其他证券当主体或混算异期数据。

分钟K字段单位先过原固定字典，显式时间戳独立于日线。辅助累计或计算均价与OHLC数值矛盾时保留原始OHLCV并加quality_flags，仅相关计算均价为空；非法/缺失仍拒绝，不改原分时严格累计均价合同。OHLC/均价按经验证因子复权，量额不复权；派生用原asset_history隔离，普通原生查询不能误命中。

分时使用真实分钟时间，不复用daily日期去重。vol/amount为每分钟股/元，sectional_vol/amount为日内累计，sectional_yclose为前一交易日日收，yclose不是日昨收。现场字典与固定五字段定义逐项不符即拒绝。均价仅在当次样本累计字段和逐分钟量价尺度核验后算累计额/股，不扩充全市场价格币种/回测/PIT合同。空时段不补点，查询完整不代表全交易时段完整。

## 天软股票报价成交量单位（2026-10-25）

实际 CJPY 0.5.2 `list_market_fields`（服务方法 `markettable_columns`）返回53字段，原生 `vol` 的股票单位明确为股，`amount` 为元；未声明 OHLC 币种。隔离真实查询经 AssetWorkspace→DataHub→Broker→Provider→快照，2026-10-23 `SH603986` 返回 vol=46,027,129，新增字段元数据为 share，展示为460,271.29手／46.03万手。样本和合成测试分开记录，不将测试输入称为厂商返回。

原故障是报价走同一SDK日K读取，但单位证据仅在 `market_bars` 发布。现在 `market_snapshot` 在精确SDK版本、显式stock、实际day周期、单沪深股票请求及返回身份别名核验均满足时，标注原生vol/amount；volume等未证明别名、其他版本、非股票、BJ或冲突身份仍不推断。新增 `tinysoft-stock-daily-snapshot-fields-v1`，字典按UTF-8规范JSON（sort_keys=True，紧凑分隔）SHA-256=`458a5aaf5495d776d9391ac246daa360808fe2ce5c35be057e235451b28b8705`。原bars的v1合同和旧证据hash不改；价格单位/币种不补CNY，不恢复未通过价格单位门的研究仓桥。

只对新供应商响应发布单位元数据，raw/rows数值不除100，不回填旧快照。旧观察可通过既有overview区块刷新创建新快照，旧manifest/rows字节保留；未刷新且单位未知时仍保留明确缺口。报价沿用原SDK最后返回行行为，本次不新增排序或额外宣称最大日期已核验；实际样本日期和主图同日对账另验。

周报历史验收由Host冻结Run.execution_purpose显式传入现有Wind Excel采集与独立评估；不是可由模型、普通查询或snapshot选择的来源降级。实际采集时间和historical_recheck保留，原件/日历/字段/单位/端点/历史补点校验不减少，普通正式评估仍拒历史数据；验收通过不能证明实时或历史PIT。

## 今日发现事件归档（2026-10-23）

`Snapshots.publish_discovery`复用原会话隔离/NOFOLLOW/Hash/原子发布，来源与Provider明确golddata_intel，kind为discovery_evidence，coverage为explicit_frozen_selection。rows.json/csv含冻结时取得的事件与报道，私有raw保留已解析detail与选择包的规范化JSON字节（不是HTTP传输原字节）；上下文绑定dataset manifest及选材Hash。它不经伪造CLS Provider Query，不注册新供应商、不写研究仓、不冒充Host网页全文或PIT。GET selection的完整详情核对仅在当前用户有界内存缓存生成独立scope feed，freeze/save前再次核验；它本身不发布DataHub快照或改变首页。显式跨会话复制重验原件并保留origin映射，但不取得旧交接执行权；见[今日发现](research-web-discovery.md)。

## SPDR GLD 四项原生快照（2026-10-23）

既有 `external_data` 的 `source=ext_spdr`、`dataset=gld` 现在按
`spdr-gld-trust-snapshot-v1` 投影 `total_nav_usd`、`total_tonnes`、`total_ounces`、
`shares_outstanding` 四项。参数 `arguments_json` 省略或为 `{}`；非空对象（含空的 query/params/body 容器）拒绝。
四项各有数值、精确 `value_decimal`、原始格式文本、自己的参考日期、原日期文本和原单位标签。
`USD/tonnes/ounces/shares` 沿用源口径，不换算盎司标准、重量、币种或份额；参考日期不作为公布时刻。
完整响应体保留，四项投影完整不表示整源或全部历史完整。`limit<4` 返回 partial，不能入仓。

可选研究仓按独立来源、完整查询、版本和单位身份保存完整四项响应；写入时重新解析原件并核对行与字段。
display+allow_stale 可在既有有界 TTL 内读库；最新 strict 研究的仓库读取保持 miss，沿原 Provider 获取。
旧未解析会话缓存不复用，旧显式回执继续可读。原生捕获保留 first_observed，历史发布时间和修订链未认证；
供应商历史/as_of 与正式 backtest 取数拒绝，仓库已有捕获仅能按其实际观测时间回放。
SPDR 与其他黄金来源分别保存。本轮不增加来源 ID、配置或正式数据库连接，不更新常驻服务和外盘。

终端指数目录保留core-v1固定12并新增terminal-v2共24：含中证2000（逻辑932000.SH，东财secid2.932000）、国企红利、国证2000、中证红利及399370—399377风格系列。东财报价与分时沿原有界httpx；新浪CN_MarketData.getKLineData最多400日、独立8秒总预算，仅保留报价日前完整日，最后收盘价须与东财真实昨收一致。不通过则保留报价与历史缺口，不能混为可靠回测历史。无付费源或新依赖。

组合表单将同值的 `input`／失焦 `change` 视为同一次编辑，避免替换已聚焦 DOM 时同步渲染重入。仅值实际变化才使旧预览和确认凭据失效；重复事件不发送请求、不清除有效预览。该前端修复不改变持仓 API、缓存格式、风险约束或必须由用户显式确认保存的边界。

## 同版本筹码输入合同（2026-10-23）

固定 tinysoft 的 `market_activity` 新增 `dataset=chip_turnover`：只接受单一A股和1–32个唯一有序合法ISO日期。SDK限定预定义“换手率”因子，核对固定名称/公式/说明，响应精确覆盖证券和日期，单位为百分数。保留0，拒绝负值、错身份、重复/缺日期及非有限值。不开放任意因子/表表达式，不从旧全局环境取密。

历史任务 `include_chip_inputs=true` 时，在原始日线、因子和逐日换手全部冻结并重验授权后，生成独立规范版本。VWAP只在原量额单位为股/元已核实时计算，再乘相同复权倍率；平价OHLC的唯一价格单独处理。raw_rows不被改写，返回行附turnover_rate_pct/vwap，manifest附chip_inputs合同版本、单位、摘要、有效条数及导出依据。失败、取消或不完整输入保留旧 canonical 指针；真实SDK Future仍须排空。重试保留原include flag及范围。Wind60日门、因子预检与原来源限制保持。


2026-10-23 免费官方数值读取沿原 Host → DataHub → Provider → 原生研究仓链，新增的可入仓
清单仅为 NYFed rates 与 Treasury cash；WorldBank inflation 同步加严身份/年份/分页验证。
三者使用 official-numeric-v2 版本隔离新缓存，旧会话/冻结证据保留。分页 partial、缺值和
错误封包不能成为完整仓库命中；原始响应、原字段与百万/十亿美元或百分数的官方单位声明
均随原件保存，未核单位不猜测。详见[官方数值边界](research-web-vendor-snapshots.md)。

## 华安ETF周报私有同源取数

`DataHub.collect_report_weekly`仅供受信Report Run使用，不新增`datahub_*`公开工具或放宽通用Wind
参数。沿原连接准入、单调用容量、配置复查、原始响应/哈希、会话快照与幂等回执，按已发布
生产策略选择私有 Excel 主来源或原 Client API。历史版本默认 API；新准备版本显式声明
`wind_excel`，冻结当前 Run、来源合同及原生导出哈希。Excel 不依赖 WindPy/WSET/API等价门，
仍要求全部真实日历、精确单位、新鲜度和下周完整覆盖。工作表采集共用普通Wind执行器与容量，
周报只在既有可连接Excel中新建自有临时工作簿，不新建或退出用户实例；真实操作及自有资源close排空后
释放，关闭失败阻断，未知状态不重放。API原有同源校准保留，不能按品牌混称已验证。
经济导出范围须有绑定XLSX哈希的原生UI双页观察receipt；快照分别记录15:30市场截止与Host实际
采集开始／冻结时间。历史期在线新查仅属事后复核，Excel模式禁止启用定时。
完整来源、交易期、工作簿投影与未验证项见[数据合同](research-web-etf-weekly-data.md)和[生产合同](research-web-etf-weekly-production.md)。

默认Host已挂入可选ResearchWarehouse；数据设置与能力中心复用同一配置及有界免费验证面板，保存不会连接，Doctor只报告脱敏配置/驱动状态。实际调用健康按来源、能力和配置摘要独立记录，最长300秒、最多256条；改配、撤权或过期即失效。数据库/会话缓存不刷新上游健康，显式探测与实际取数证据分开。连接中心的“部分能力已验证”只覆盖列明的能力与时间，不代表整个供应商或正式回测合格。

`bea_archive` 在目录与能力中心均登记为公开来源；它不需要账号，也不提供配置凭据入口。
全目录分组与既有集成状态恢复必须共同验证，新增Provider不能只通过独立取数测试。

官方数值响应按封闭合同展开：世界银行分页头与观测分开，未取完分页返回partial；BLS逐series的year/period/value保留，不把M13年均值冒充月份；iFinD历史time数组与table指标逐项核对长度后展开。未知单位保持provider_defined。完整源字节仍冻结，账号/刷新令牌入口不入仓；详见[原生快照](research-web-vendor-snapshots.md)。官方说明：[世界银行](https://datahelpdesk.worldbank.org/knowledgebase/articles/898581-api-basic-call-structures)、[BLS](https://www.bls.gov/developers/api_signature_v2.htm)、[iFinD](https://quantapi.51ifind.com/gwstatic/static/ds_web/quantapi-web/example.html)。

## 上游能力暂停与恢复

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"沿用 DataHub 执行器、来源授权和进程内熔断器，按能力与配置隔离冷却状态。恢复试探和分段补缺共享查询截止时间，不新增路由、存储或后台服务。","diagrams":[]} -->

同一来源、能力和配置累计 3 次超时、上游不可达或限流后暂停 60 秒。完整有效的上游结果清零失败计数。冷却到期只允许一次真实请求试探，`runtime_health` 中 `probing=true` 表示试探在途，`available` 表示当前可接受调用。自动选源仍受授权与等价性限制，固定来源保持不变。

只有授权复核通过、配置未变、无已识别失败码、非空且无缺失的 `complete` 或 `snapshot` 才能恢复。发起请求前读取配置耗尽预算时，保留原失败次数和冷却期限。已发出的试探取消、超时或返回不完整会重新冷却。旧请求晚到、目录盘点、仓库及缓存命中均不能解除暂停。每个实际补缺请求独立计入，响应中已识别的瞬时失败码按原码计数，所有分段共用父查询的截止时间。恢复试探须核对实际来源和本段缺口日期，错源、缺日、出现额外日期或日期重复均不能解除暂停。取消时父查询等待所有已调用来源结束，在回执中保留已提交的仓库版本，并统一清理分段执行记录。即使上游捕获取消后返回完整数据，已取消或超期的结果也不能恢复来源。进程内最多记录 256 组，全部暂停或试探中时保留原状态，其他能力仍可调用，释放槽位前不记入新组。

## 研究仓及可靠性基座（2026-10-22，隔离实现）

本阶段新增可选的 `MarketStore` 与可信 `WarehouseBridge` 注入接口，原有会话快照继续读取；正式数据根/数据库配置与自动采集尚未启用。仓库按明确交易日历检查内部缺口，原始日线按缺失连续区间补数后重新检查整窗覆盖；未知空结果不会证明停牌或无交易。显式 refresh 重取请求区间以发现修订；源间自动切换仅开放经过审核的沪深股票原始日线口径，复权行情和财务/资金流不依据同名字段猜测等价性。内核及权限/恢复合同见[研究仓](research-web-market-store.md)。

Wind 日线的60自然日限制只约束实际供应商取数。完整仓库读取仍检查沪深股票身份、频率、复权及日期语义，但不以总窗口长度拒绝已有数据；来源授权、配置摘要与仓库owner仍逐次复验。仅在可信Host的仓库启用、refresh=false、无as_of、沪深股票原始日线长窗时，先有界规划Wind缺口，再对每个实际缺口执行正常60日准入。规划绑定请求指纹和来源配置；空库、失效或过大的缺口不会被盲拆或整段送SDK。auto可按真实原因跳过该Wind候选，固定Wind明确拒绝；预规划及执行共用原总预算，取消继续等待实际存储Future排空。显式refresh=true不进入此路径。

只有auto请求遇到明确的来源专属data_outside_declared_scope时才重新resolve并完整准入；固定来源、缓存来源和全局冻结/能力拒绝不借此切源。候选排除与真实skip原因保留，重复返回同一已拒来源立即停止，不重复调用admission。

`BusinessQuery` 新增 `purpose=display|research|backtest`、`quality=strict|allow_stale`、有时区的 `as_of`；默认请求指纹保持兼容，正式回测必须提供历史时点。未证明的历史视图返回 `data_pit_unavailable`，不以当日下载补造过去版本。实际尝试在 `provider_metadata.execution_attempts`，数据成功在 `data_success`；调用完成不代表数据可用。前台总预算18秒，超时返回504及稳定代码；原call_id保留，已启动SDK/数据库在后台排空、真实结束前仍占容量，迟到结果不能发布。断连不取消owned计时器；重复call_id不重发。

BaoStock 0.9.4支持公开沪深股票原始日线、股票目录和交易日历，现补明确单报告期盈利能力财务数据集，新闻仍未适配；无账号SDK不等于厂商数据再分发许可。BaoStock与AKShare由固定模块、最小环境和私有临时HOME的自有子进程执行，每次12秒上限；这仅是生命周期隔离，不是插件沙箱。AKShare新浪日线量为股、换手率比例转百分数且不当作成交额，东方财富手数转股；所有未知指数/ETF量单位仍明确标记。

真实免费验收：AKShare provider 新浪历史日线7行、2.04秒、结束后无活动Future；BaoStock首次provider请求12.01秒超时、零行、已回收。其他来源、认证页面及最终CI验收不能由这些样例推定通过。

## 资产目录与结构化区块

国金目录按账号、配置修订和上游表隔离。上游明确拒绝访问、凭据缺失或固定 MCP 端点明确返回 HTTP 401／403 后，所有读取方停止使用该表旧目录。美股优先批次与完整目录同时失效，各自成功刷新后才恢复。超时、限流、服务故障和分页异常仍可返回同授权的过期目录，不改变自动或显式选源。

2026-10-22新增账号内无会话目录读取：`GET /api/research/assets/search`触发一个合并的后台目录任务，显式通过Broker核验`search_assets/tinysoft`，在同一凭据namespace读取秘密前后及Provider返回后复核配置／授权指纹。它不创建研究会话或启动模型。完整目录按代码／名称／GB2312简拼排序，并兼容常用多音字首字母候选（如银行、重庆、西藏）；不改证券名称、代码或旧缓存格式，不引入拼音依赖。搜索只返回最多50个匹配项（默认20），完整记录不在5000条截断。固定SDK调用保持每次≤5000行、15秒及一个真实Future；名称按≤500证券一批取得，不放宽底层上限。

目录状态为loading／ready／stale／error／unavailable，当前账号`asset-directory/index.json`保留24小时同指纹缓存，最多20000条／8MiB。冷启动立即返回loading并轮询，旧缓存过期可读并后台刷新，失败有30秒重试间隔；配置或授权变化禁止复用旧目录。固定`.pending.json`只按本次创建的文件身份清理，未知遗留不删且明确刷新失败。后台任务跨SDK批次始终进入resident活动／关闭等待，真实Future未结束不放行空闲。目录实际读取持有既有resident共享准入租约；事务围栏期间不启动SDK，返回deployment_busy，取消时等待真实SDK退出后才释放租约。

`POST .../blocks/{block}/load`为旧观察补齐区块并按相同来源／区间复用15分钟缓存，显式refresh绕过普通缓存。新缺失activity／margin无显式区间时，按上海时区和保存截止日（缺省当日）持久近60个日历日；events按同一截止规则固定派生60日业务范围，不开放events的RangeBlock参数。旧create／refresh已保存日期语义保留，财务报告期不套此窗口。所有成功受理（包括缓存和合并）先保存幂等签名；来源／区间冲突或同键换条件返回409，保存失败不启动新查询，也不替换其他活动区块共享引用。初始观察、旧refresh、新load共用区块锁；失败保留旧快照，规范历史只能由history-job发布。接口和文件见[API](architecture/research-web/04-api.md#资产目录搜索与区块按需加载)与[存储](architecture/research-web/03-data-files.md#资产目录与按需区块缓存)。

天软结构化适配在`providers_cjpy_assets.py`封闭表、字段及预定义因子，读取前核验SDK metadata，不接受任意repo／表达式。market_snapshot提供PETTM、PBLF、独立PBMRQ、PSTTM、总股本和来源总市值；普通PB与PB-MRQ分开，源市值单位为万元。financials读取主要财务指标及同报告期的合并利润表，必要时使用金融利润表；以报告截止／公布日约束，不套用行情60日区间，不混不同报告版本。market_activity支持holder_data汇总、holder_details名单、industry分类、margin_trading和events公告标题／类型／日期；行业PE／PB没有提供，events不生成分析，fund_flow不选择未实现此dataset的天软。

财务及两融源单位为元，币种未单列时不猜CNY；原字段、来源字段、日期、报告期与单位metadata随快照保留。AKShare保留中文原列并增加已证明等价的财务／净额标准字段，不构造流出或资金构成。auto按capability及dataset的真实实现选源，显式来源不能静默替换；未取到的新估值字段保持partial，不填伪值。CJPY宏观、ETF和指数不因本轮沪深北A股目录与固定表接入而获得支持声明，原复权factor_macro白名单保持。

本机有限预检读取完整5577条目录及603986相关七类结构化区块，原始证据只留私有`logs/asset-data-preflight/`；这不是全证券、全历史、真实浏览器链路、同候选安装CI或部署验收。各级状态见[任务报告](../.ai/reports/test_report_asset_interaction_data_20261022.md)。

## 资产历史任务与固定复权

2026-10-23 来源合同：新页面观察使用auto，初次历史请求明确recent/daily/none/source:auto。未传source的旧客户端仍固定tinysoft；旧观察不批量改源，用户可显式切换历史来源。只有近期原始日线开放auto/Wind/AKShare/BaoStock；qfq/hfq、older/all保持原Tinysoft因子与固定锚点合同。Broker在执行前跳过超过Wind60自然日上限的auto候选，继续同证券、同daily/none口径的等价来源；显式Wind仍报参数错误。不会拆分换源，也不扩大transient集合。

非Tinysoft请求的原始输入必须核验证券身份、请求日期、OHLC与量额声明单位：价格为CNY/share、量为share、金额为CNY；turnover只有声明CNY金额时才映射amount。每个有值OHLC/量额别名均须声明相同单位且数值一致，不能默选首字段；可选量额全为空仍保持缺失，不填零。未知单位、错证券、区间外日期或同日冲突停止规范发布，旧图保持；这种失败不声称已经质量降级。规范版本`asset-history-raw-2`逐输入绑定真实provider/URL/manifest/hash/配置摘要。最终发布及缓存命中复验实际来源授权，取消和partial按所有涉及来源的真实Future排空。无上市证据保持listing_date:null、boundary_verified:false、full_history:false。

历史任务可选as_of为新一版冻结的截止／锚点输入，省略时保持旧行为。重新进入个股时，若来源实际报价交易日超过旧全历史的截止锚点，按新日期独立重建完整历史版本，原全历史／因子／研究冻结材料不改写；新证券首次recent默认不变。不能按HTTP读取日冒充报价交易日，也不能用一次recent替换已完成全历史。新版本仍受全部因子／覆盖／代次与原子发布门约束，失败继续保留旧版本。

2026-10-22 启动保全热修复限定Store持久化边界：旧磁盘缺失且仍为精确默认的历史jobs/keys和图表偏好只在内存提供；启动或Automation无关save不将其写入旧index，首次真实变化才落盘。原有键（含空值）及写入后恢复默认的键继续保留，原子替换失败不误记已持久化。DataHub Provider、raw/factors/canonical、业务API与严格保全门不变，不追加厂商调用或放宽来源权限；同候选Mac安装与真实恢复/部署另证，详见[文件合同](architecture/research-web/03-data-files.md#资产历史与图表偏好存储)。

最后核对：2026-10-22。历史工作区沿用当前账号的 Host → DataHub Broker → 天软 CJPY → 会话快照链路，不建立另一研究引擎或全局行情数据库。`asset_history_jobs.py` 负责持久任务、分块、取消与发布，`asset_history.py` 负责日线校验、合并及复权。任务范围为近期2自然年、向前续取4年、全部至上市日；没有上市日证明时仅声明1990-01-01扫描下界。每块最多4自然年且边界日重叠，按从近到远顺序处理；同日同值去重，冲突失败，不任选一条。每次 Provider 调用仍≤5000行、15秒、每来源一个真实 Future；规范合并结果可以超过5000行，不能因此截断客户端读取。

`factor_macro` 的天软绑定只开放封闭的 `series=adjustment_metadata|listing_date|adjustment_factors`；后两者只接受一个规范沪深A股证券，逐日因子每次1至500个唯一、非未来 ISO 日期。拒绝任意仓库、公式、宏观全集及额外参数；这不代表通用宏观或因子库已经接入。metadata版本为 `tinysoft-adjustment-v1`，定义 SHA-256 为 `76fb444109d027db7657b8baea96a4299b5d8ddb826aac7edc31dfb09df82fc5`。

产品规范前复权为 `P(t) × A(t) / A(as_of)`，后复权为 `P(t) × A(t) / A(listing_date)`；`as_of` 是当前已得到的最后交易日，续取更早区间保留原锚点。复权前校验真实上市日行情、上市日因子等于1、全部交易日期有精确正因子、定义及来源配置版本一致。只调整 OHLC，量额保留供应商原值。缺因子、上市日/锚点未证明、哈希不符、重叠冲突或版本变化一律失败关闭，不向前填因子、不回退原始价；旧规范快照继续可用。

已授权独立预检在两只股票、676个交易日及上市日上完成18次实际调用，审阅报告 SHA-256 为 `85fc23ae55255cdaec3e693753d4202c972a56ba29b9bd41b93750c273849cf3`；独立 gate 为 PASS。原始市场行、因子、授权与 wire 文件仅留私有 `logs/wind-adjustment-preflight/`，不提交仓库。此有限实测不证明全市场或全历史已验证；厂商原生前复权与本规范存在全局尺度差异，其精确全局锚点未知，不承诺 SDK 的按截止日复权保证。OHLC币种和单位未声明；成交量“股”、成交额“元”仅引用供应商目录声明，不升级为独立单位核验。

原始块、因子与来源 manifest 不可变，并按账号保存缓存、配置摘要与因子版本。每次发布把全部累计规范行和同版本 metadata 一起写成新快照，再比较观察代次与旧 dataset 指针并原子切换；不能拼接不同锚点下的已复权块。重试只有显式请求才发生，复用缓存仍复验授权、来源 hash 与因子；旧观察与旧研究冻结材料继续可读。研究交接复制规范行、原始响应、因子和 metadata，脱离原任务后仍可复核。

取消将子 DataHub `call_id` 联动取消，但同步SDK的真实 Future 结束前仍为 `cancelling/draining`，不释放来源容量、不发布迟到结果。Host关闭、会话取消/清理及恢复都覆盖历史任务；遗留无owner任务恢复为 `interrupted`，不自动重试。常驻空闲证明同时检查 Store 非终态任务和真实 CJPY Future，未知 witness 保持未知并阻止切换。API、持久化及UI合同分别见[接口](architecture/research-web/04-api.md#资产历史任务与图表偏好)、[文件](architecture/research-web/03-data-files.md#资产历史与图表偏好存储)与[工作台](research-web-ui.md#资产观察工作台)。

## 无会话财经日历

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"日历采集和解析时间及原文摘要沿用现有来源适配器和快照元数据保存，沿用原业务工具及权限边界，无新增路由、存储表或调度入口。","diagrams":[]} -->

官方日程元数据分别记录 `captured_at`（本机拿到完整响应的时间）、`parsed_at`（解析完成时间）与 `raw_sha256`。中国日历按 `schedule_captures[source_id]` 分开记录，失败来源没有成功凭证。聚合 `as_of` 取成功来源中最晚的采集时刻，统一显示为 UTC。旧记录缺少 `captured_at` 时兼容 `observed_at`，无效或无时区的时间按来源失败处理。任一来源失败或总行数超限均返回 `pagination_complete=false`，部分成功或截断标为 `partial`，截断单列 `row_limit`。全部失败时保留 `failed`，`as_of` 为空。分页、截断或空结果不能证明目标期完整。日程解析成功只证明本地读过该版本，不能据此填写实际发布时间、事实验证时间、上游修订时间或触发数据就绪。

全市场财经日历仅通过 RWB Host 读取固定 DataHub 来源。首批复用事件来源的 Fed FOMC、BLS CPI、
BLS Employment Situation 下载限制和纯解析器，不读可人工编辑的事件列表、不创建研究会话或采集任务。
账号 Host 内有界缓存合并并发读取，返回来源、观测时间与是否过期。官方 HTML 排期只证明该日程已在
该页面被观察，粒度为日；无实际值、预期、前值、重要性或历史时点保证。跨日会议按开始日期分组，
单条记录保留结束日期。

参考页面同源 `/api/finance-calendar` 与 `/api/finance-calendar/institutions` 仅用于确认界面契约。
东方财富 IPO 目录、交易所/巨潮公司日程、Forex Factory 本周排期是待验证候选，须先核实字段、
区间覆盖及展示授权。机构持仓披露不得当作真实成交日；未接入的类别返回缺覆盖。无定时、
Wind/Office、付费调用或参考站运行时依赖。

## 无会话全市场数据

2026-10-23：同批列表新增f350涨停价/f351跌停价和`limit_status=up/down/none/unknown/not_applicable`。仅同日有效现价在正数限价区间内才比较相等；缺失/非正/冲突/无现价记未知，停牌/未上市/退市不参与，不套固定涨跌幅或ST名称规则。总览与CSV明示确认值及覆盖缺口。

昨日基线优先保留较新日期/采集时间，并可从上一完整缓存恢复，持久化重启后继续使用。来源明确收盘的逐股时间不得早于15:00；昨日成交额按本次已上市股票池逐股重算上一交易日完整收盘快照；日历必须确认精确前一交易日。来源f292=5为已收盘；旧缓存只在逐股同日15:30后时间、完整分页/金额和收盘后采集均可核验时认证。旧未上市股票只有同日来源明确返回0，才可覆盖次日新上市证券的昨日金额；不补造零，不以指数成交额替代。内部`previous_close`保留逐股金额、原snapshot_id/采集时间，反复刷新仍保留昨日见证；公开`previous_amount`只投影重算金额、scope_count/missing_count或明确reason。缺证券、日期/金额或收盘见证时留空。

大盘资金在原同用户、同板块key内按Eastmoney/SH+SZ/daily定义逐日留存最近30条实际记录；`rows/row_count/provider_total`仍指本次供应商响应，`history_rows/history_count/history_requested/history_status`单独指已留存/目标/缺口，每日保留来源URL和原采集时间。重复日期由本次真实记录更新，不生成空白日或声称连续完整。首次仅1日时明确历史未补齐，失败保留旧值与stale/error；不混用其他资金分类。盘前来源rc=100/data=null保持缺口，不能当零资金。历史端点连接中断/访客仅1日/其他报表无等价合同均如实记录。

`datahub/providers_market.py` 在现有依赖内对东方财富固定端点进行有界异步读取，沪、深、北按独立范围完整分页；北交所身份不能仅由上游 `f13=0` 推为深圳。保留来源总数、页数、行情时间、日期分布与缺口，重复、漏页、总数变化和容量超界不能标为完整。市场采集使用独立容量边界，其他 Provider 的5000行限制保持。

公开报价、指数分时、沪深大盘日线资金固定使用 `82.push2.eastmoney.com/webguest/api/qt/`。旧 `push2his` 资金端点连接中断，访客端点已返回真实当日沪深合计；参数 `secid=1.000001&secid2=0.399001` 及15列日线定义与[AKShare原适配](https://github.com/akfamily/akshare/blob/main/akshare/stock/stock_fund_em.py)一致。每次保留实际返回的交易日数，不把请求30日解释为已取得30日；缺失、无效金额、重复/逆序及未来日期拒绝。大盘资金使用自身元数据并继承所属采集的陈旧/错误；本轮仅资金失败时保留同用户同key的上次完整日线及stale/error，成功后恢复。资金按东财订单分类，不等于Wind机构净买入，也不含北交所。没有改代理、证书或重定向边界。

股票池继续使用[东财当前官网脚本](https://quote.eastmoney.com/center/static/build/index.js)的沪、深、北独立范围；`f292` 状态定义来自[官网报价脚本](https://quote.eastmoney.com/newstatic/build/vendor.js)：6停牌、8暂停上市、14盘中停牌、9未上市。未上市不补造当日价格；停牌价格为来源参考价，`price_basis` 区分 quote / suspended_reference / last_traded_reference / previous_close_reference / unlisted，不当作当日成交。单股 `stock/get?fltt=2` 中 f43/f60 已按价格单位返回，而 f301 仍依 f59 缩放，不能直接当元。空成交额/量只用同身份、同日单股 f48（元）/f47（手→股）明确数值补回，零值不当缺失；最多100只、共享3并发及10秒明细预算，沿用单响应/总字节和外层期限。失败保留缺口，不覆盖已有可靠字段；`quote_detail` 保存来源、字段、原时间和采集时间。

广度增加 suspended/unlisted；unknown 仅代表其余证券的实际报价缺口，六类合计仍对账完整股票池。成交额从同批股票池中已上市范围计算，`amount_scope_count`、`amount_missing` 明示分母与缺口，停牌的真实零成交额参与合计，未上市单列。上市日期只在 f26 提供时显示，不从名称或价格猜测。CSV追加 `trade_status`/`price_basis`，旧缓存与原列仍兼容；源码不迁移业务 index。2026-10-22完整实采5581（沪2319/深2908/北354），停牌7、未上市4、真实交易样本5570；报价及已上市成交额缺口0，单位和时点另留证，不把来源目录完整性当独立交易所目录证明。

腾讯、与新浪访客报价已做只读对照：腾讯明确停牌标记及参考价格与东财吻合；新浪对部分停牌返回零价/旧日，北交所样本为空。不将不同源状态/单位默混进本批；本轮现有东财接口已补齐目标缺口，不新增依赖或登录。实测、合同与保全部署记录见[任务报告](../.ai/reports/2026-10-22-market-gaps.md)。

`MarketService`使用当前用户market-cache/保存当前及上一完整快照，GET消费缓存、POST显式刷新；不产生研究会话、研究receipt或DSH调用。indices的默认Host链路现通过`datahub/market_reader.py`接入个人ResearchWarehouse；完整固定12指数响应作为一个原生响应封包入仓，既有GET不读上游也不主动读仓。POST始终实际取上游；仅受信内部`refresh=False`读可使用同来源、同配置摘要、300秒内的仓库捕获。行业／概念按东方财富分类，沪深大盘资金不含北交所；其余分区仍走既有公开适配。本次不改变天软权限，也不注册未经等价性核实的第二来源。

公开eastmoney访客合同目前没有独立来源授权开关，不能声称已实现该来源grant撤销；真实可撤销边界为Host生命周期与个人仓库profile。读写前后复核Host未关闭、用户根/仓库根一致，以及profile的id、owner、enabled和脱敏配置摘要、来源配置/固定合同摘要。profile停用或换配置后不能再命中旧仓库，进行中变化拒绝交付；每次底层read/write/export仍走MarketStore授权。浏览器不能提交actor/scope。新增`warehouse`元数据准确区分hit/persisted/incomplete/disabled/not_configured及数据库不可用；仅数据库busy/unavailable/operation_failed允许继续上游，授权和合同错误不降级。partial/失败/缺指数/缺分时不替换旧完整捕获；不提升研究质量、PIT或正式回测资格。公开源可达、字段可用、分页完整和真实验收分别记录。

资产页估值与coverageRows仍是浏览器DTO，但本轮另增加上述目录／load HTTP和缓存合同。来源摘要按当前区块动态统计已取得／待加载／查询失败／未接入，成功空结果与未读取快照分开，新闻／公告不计入DataHub统计。数据日、as_of、retrieved_at、报告期、请求／实际／已载入区间保留，不能合并为一个“最新”。

AssetWorkspace保持旧create／refresh；新页面进入专题后按需调用load，旧观察可补缺块。section_sources覆盖原source，未指定时沿保存值；显式source变化必须保存并按该来源重新查询，显式专业来源失败不能隐式fallback。section_ranges仅允许history／activity／margin的完整ISO日期对；holders.end_date仍为报告期，不参与历史日期覆盖。

valuation沿market_snapshot请求close／pe_ttm／pb／pb_mrq／ps_ttm／total_shares；天软按上节的预定义因子取得新字段。普通PB不升级MRQ，PS-TTM不以市值／单期营收补造；Wind未提供的新字段保持partial，未核验股本数量级不派生市值。财务仍从业务financials进入，按所选Provider实际支持的报告期／报表合同读取，不能把本轮最新披露数据称为多年财务历史。

新观察默认概览auto、近期历史明确auto/none，旧观察固定源及其余缺块auto，Broker按dataset真实实现选源，fund_flow不选未实现该dataset的天软。Wind60日硬门保持，不截断或拆分、不泛化为天软财务与历史任务限制。真实全历史、首次自动加载和逐区刷新仍分别留厂商证据；有限预检或离线fixtures不替代完整验收。新闻／公告仍按证券读取既有Golddata接口，和旧DataHub news／announcements快照的来源身份分开。

正文读取通过原实例私有数据桥按本会话已登记来源 ID 执行，不增加 Provider 凭据或修改已有取数合同。取消使用受信原生 call_id，有限请求的实际输入字节与来源身份保全，搜索摘要继续未核验；正文范围及网络保护见架构 03–05。

FinGPT 数值验收读取本会话真实 DataHub 快照及上传文本，不复制候选分支的直接腾讯/东财/iFinD 调用路径。未经现有 Provider 合同和环境验收的来源继续未接入。检索摘要不作为全文证据，缺口不伪装成可调用或已核实。

原生日程动作复用的DataHub内部桥只补充Automation稳定拒绝码白名单；具体拒绝原因可被模型识别，错误message/detail与未知、超界响应仍不透传。全文会话搜索走DSH既有session.search，不通过DataHub注册新来源或复制聊天正文。

Broker在没有已适配的候选来源时返回`data_capability_not_integrated`，已适配但配置/依赖/授权/健康条件未满足时返回`data_capability_unavailable`，均为503；非法来源或参数保留原校验。模型工具说明要求说明缺口，不能通过改写同一查询重复尝试，也不授予其他工具或供应商权限。当前`search_web`的Tavily/Bing绑定仍未完成适配；本轮未接入新供应商，不把已注册称为可调用。

原生桥的 manifest 摘要保留 query/provider_query/coverage，便于核对标的、日期与统计范围；行数及哈希一致不能证明单一证券等于市场汇总。工具注册描述明确来源须逐次验证。Wind index_data 的 quotes 是当前快照，不接受历史 date；错误不静默改写，桥接仅返回受限业务代码。

Claw 日程研究在独立 DSH 会话锁定 approved_data_sources 与 approved_tools，仍由原 DataHub/原生准入校验。资料未就绪时保留缺口，定时定义不证明金融来源可调用；试跑文件也不能把合成数据作为真实市场数据。

Hot模型预算HTTP复用既有实例私有控制文件和key；只核对根研究归属及同一Hot账本。
公开Provider能力和查询合同保持，模型回执不能证明来源/厂商可调用。

Claw 项目只聚合成员会话的 DataHub 快照摘要与来源链接；文件引用独立复制已显式选择的附件，不扩大新会话 DataHub 准入或自动复制源会话快照。日程草稿沿既有私有控制认证，不触发数据查询。

DataHub 内部控制 reader 复用 `control_origin.py` 的纯 JSON/回环 URL parser，原错误与
额外有效字段保持兼容；macOS启动链现以静止证明接入显式 origin 事务，只重绑内部URL，
保留既有 token，不迁移供应商凭据。Docker临时准备guest仅用原creator补齐缺失控制文件。

Native 和 Docker 复用 16 项业务能力、64 个来源条目、Broker 动态选源和会话快照合同。
来源条目包含外部总目录及尚待授权/配置的登记，不表示64个厂商已验证可调用。连接秘密沿用
`ResearchWorkbench.DataHub.<canonical-data-home-sha256>` 实例服务命名空间：Native 默认存于宿主 keyring，Docker 仅存于
显式配置的受检私有凭据目录；模式切换不迁移秘密。容器内缺少宿主 Wind/Office 驱动、GUI 或
已登录会话时，不能把 Native 的旧探测结果当作 Docker 当前可调用证明。

`datahub/evidence_access.py`（`protect_evidence`）在 Host 侧按当前授权与单调 generation 包装 `BoundReadiness` 的 `capture`/`validation` 证据读取；`datahub/daily_host.py`（`DailyHost`、`DailyReader`、`daily_provider`）提供账号内双源日频显式签发（`issue`）与只读 `Automation` 绑定，进程内保存回执与参考记录并在重查时提供精确参考修订摘要。

DataHub是`app/research_web/datahub/`内的FastAPI进程模块，不是新守护进程、调度器或全局行情数据库。
DSH仍是唯一研究引擎；Web只读资料，原生插件通过受控回环桥接查询同一DataHub。已配置且可用的来源自动执行，不逐次确认。
不导入旧Connector.run、AKShare生命周期或旧报告编译链。通用 MySQL Provider 使用项目依赖 PyMySQL 与当前模式的凭据后端；它不是固定阿里云账号适配器。

## 当前定位与命名

Hot 的公开后台来源扩展目录为 `datahub/hot_public_sources.json`：OpenAI、Google DeepMind、
Federal Reserve 与 ECB 四个固定官方 RSS/Atom 来源。不保存凭据，不导入 ResearchService。
Hot Node 适配器读取这个目录并持久采集到独立 PG schema；原文和待解析条目先入库，
然后按单轮上限分批生成不可变材料版本。此目录尚未注册到既有 Broker 的业务工具目录
或来源设置页，不能把四个后台来源的实测提升为全部 DataHub 已连通。
`channelHint` 仅帮助后续频道配置，当前尚无事件或频道模型判断。

DataHub 是后台数据总机：统一描述“能查什么”、选择“从哪里查”、把供应商参数翻译成稳定业务参数、标准化结果，并把本次研究使用的数据保存为会话隔离快照。它不替代 DSH、Skill 或 Tool，也不是前端直接执行的能力类型。

```text
FinGPT / Claw / Skill
          ↓
十域规范业务工具
          ↓
DataHub：静态目录 → 白名单路由 → Provider → 快照与审计
          ↓
东方财富 / 财联社 / 用户 MySQL / 后续完成适配的来源
```

当前业务工具名以 `datahub/task_contracts.py` 为准。旧版 Tool 统一使用 `datahub_*` 子系统前缀，而不是 `rwb_*` 产品品牌前缀。这样未来产品改名不会破坏 Skill、会话历史或 DSH 工具协议。`datahub_get_fund_data` 是旧版基金数据能力的工具名。

## 全源静态目录

`catalog.py` 声明供页面展示的业务能力和来源；读取目录不会连接数据库、导入旧 Connector、访问外网、启动 Excel 或产生供应商费用。48 个规范业务工具在 Runtime 注册，目录和协调器状态只决定 Broker 调用时能否找到真实 Provider，不再要求连接变化后重启 Runtime。

业务能力在原有十三项基础上增加数据库目录和数据库单表查询。登记来源增加通用 `mysql`，显示名为“用户 MySQL 数据库”；连接名称可由本机用户命名为“阿里云因子库”等，不把品牌、主机、账号或口令固化到技术标识。

每个来源分别展示：

- `code_exists`：仓库存在相应请求或适配代码。
- `integration_state`：是否已经抽取为 DataHub Provider。
- `configured` / `dependency_ready`：当前配置与依赖是否具备。
- `allowed` / `callable`：是否允许进入业务路由、当前是否实际可调用。
- `health` / `last_checked_at`：最近一次显式探测结果，而不是页面加载时偷偷检测。

数据源设置页由 `GET /data/connections` 提供不含秘密的统一来源投影。MySQL、iFinD、知丘、天软、Tushare、Tavily 与 Bing 的非秘密配置写入 `<RESEARCH_DATA_HOME>/connections/`，秘密使用 `ResearchWorkbench.DataHub` 凭据服务命名空间；Wind 只记录接入偏好，不接收账号密码。Wind Client API 探测只读取当前会话连接状态且不会代为登录；配置保存、来源探测、Provider 适配和 Runtime 可调用是四个独立事实。`#/settings/local` 不再消费此响应或 `local_cache` 投影；它使用专用本机诊断接口，DataHub 的既有接口和研究查询保持兼容。

iFinD HTTP 探测在用户完成现有数据源配置后执行真实登录、健康检查、最小只读基础数据查询和登出；登录成功但空响应、权限或配额失败都不会标记健康。Token 只存在于客户端会话与当前模式的凭据后端，不返回本机集成页或写入日志。

东方财富基金和财联社无需专业配置即可调用。天软 CJPY 已完成证券目录、交易日历、历史行情、实时快照及上述三种封闭复权查询的 Provider 适配；只有 `cjpy` 依赖存在且 `CJ_KEY` 已配置时，对应绑定才可调用。AKShare 已实现 `search_assets`、`market_bars`、`market_snapshot`、`financials` 和 `market_activity`，但仅在 `akshare` 依赖就绪时 callable；其财务摘要把供应商布尔缺失哨兵规范化为 JSON `null`，不把 `false` 作为财务数值写入新快照，其他 capability 的真实布尔字段不受影响。Wind 新增受限 DataHub binding，只复用现有 xlwings/Excel `WindAdapter` 的封闭方法映射：股票日线行情、快照、指数实时行情 `quotes`、固定财务指标，以及资金流、融资融券和股东数据；现有 `fetch_block_trades` 实际返回龙虎榜，不能等价为大宗交易，因此不登记。Wind `market_bars` binding 的资产范围固定为股票，BusinessQuery 与 Runtime 工具接受显式 `asset_type` 上下文，但 Wind Provider 只允许 `stock`；缺失、指数或 ETF 均在 adapter 初始化前返回 `data_not_equivalent`，不会只凭六位代码推断。指数继续通过 `index_data` 的 points 口径查询。每个 capability/dataset 都投影到固定输出字段、类型、单位和日期语义，并拒绝 adapter 返回的任何未知列、其他证券或越界日期；指数身份也必须与请求一致。指数点位使用 points，融券余量使用 share，不能按 CNY/share 或 CNY 发布。业务请求只接受 `.SH`、`.SZ`、`.BJ` A 股代码及封闭字段、日期和复权枚举；不接受 Wind 公式、表达式、路径、凭据或任意字段。只有 xlwings/Excel 路径构成该 Provider 的依赖就绪条件，只有 WindPy 或配置 `preferred_adapter=client_api` 时不能进入 Runtime callable 计算。未登录返回 `wind_not_logged_in`，当前适配器缺方法返回 `wind_method_unavailable`，身份、单位、日期、复权或数据集不等价返回 `data_not_equivalent`。指数成分、宏观/利率及基金持仓没有已核实的现有适配器等价方法，因此不登记为 Wind 已实现绑定。天软的其他登记能力继续显示“能力仅登记”，不会由来源级“已适配”状态错误放行。真正尚未实现的其余来源只用于展示真实覆盖规划与缺口，不会因为“代码存在”被伪报为已连接。手动探测一次只检查一个来源，重复 Idempotency-Key 返回同一 probe；未适配来源直接返回安全化不可用结果且不联网。

Wind `market_bars` 与 `market_snapshot` 都要求显式 `asset_type=stock`；对应 binding 只显示股票，
缺失、指数或 ETF 在 adapter 初始化和可用性检查前失败关闭。通用能力仍允许其他 Provider 按真实
实现声明指数或 ETF 子集。

Wind 的日线、资金流与融资融券入口在 adapter 初始化前验证 ISO 日期、正向区间及含首尾日期最多
60 个日历日的硬跨度；超界不会触碰本机 Excel/Wind 会话。该上限保证现有 WSD 1,000 行边界和
回退路径不会把长区间截断后误报完整；返回记录未覆盖请求终点时标记 `partial`。

## 稳定业务 Tool

静态业务工具集合在原有十三项之外增加 `datahub_get_database_schema` 与 `datahub_query_table`。启动器把全部 15 个稳定工具 ID 写入 Runtime 的 `enabledTools`；保存 MySQL 或其他来源配置后可立即探测并由 Broker 在下一次调用时选用，不需要为工具注册重启 Runtime。

工具只接受对应能力的业务参数及可选 `source`/`allow_fallback`。`source` 必须是目录中的 ID；URL、请求头、凭据、模块名和磁盘路径在 Pydantic 边界被拒绝。已配置、已授权且可用的来源会自动查询，不再弹出逐次确认。15 个业务工具常驻 Runtime；没有可调用来源时 Broker 返回明确失败，Agent 不应盲目重试，也不能降级成网页猜测或演示结果。

天软 Provider 通过固定的 CJPY SDK 0.5.2 专用客户端访问 SDK 固定服务，Provider 边界限制 15 秒和 5000 行；授权值只在 Provider 内使用，不进入结果、普通日志或提示词。供应商成功响应若反射当前 Token，会以 `credential_reflection` 失败关闭且不生成 rows/raw；其余返回数据保留供应商原字段和 raw JSON，不猜测单位。项目在 `tinysoft` 可选依赖中精确声明 `cjpy==0.5.2`，避免未使用天软的基础安装被私有制品阻断；公开 Python 索引截至本批验证仅提供到 0.3.6。厂商环境须先安装普通项目依赖，再从批准的本地 wheelhouse 使用 `--no-index --no-deps --require-hashes` 和 `requirements/tinysoft.lock` 安装经 SHA-256 锁定的厂商 wheel；不能从混合索引解析未来同名版本。缺少可复现制品时继续显示 `blocked_dependency`。

自动执行只移除 DataHub 的逐次确认，不放宽其他边界：回环 token、`trustedDirectory` 父系验证、能力/来源白名单与固定参数 schema、会话隔离快照、取消联动、22 秒原生桥接超时均继续生效。Wind 使用容量为 1 的专用 worker 和 18 秒 Provider deadline；超时或调用方取消后，底层 Excel 调用完成并关闭前保持 `provider_busy`，不会启动重叠调用。

`broker.py` 根据能力绑定、覆盖范围、完成适配、配置、依赖和允许状态选源。`source=auto` 只选择一个最终 Provider，不拼接不同口径；显式来源默认不换源，只有请求明确 `allow_fallback=true` 才允许继续选择。结果记录实际 Provider 与尝试来源。

### 用户 MySQL 边界

- 非秘密字段 `label`、`host`、`port`、`user`、`charset`、`tls_mode` 原子写入 `<RESEARCH_DATA_HOME>/connections/mysql.json`。密码使用按规范化 data home 隔离的凭据服务 `ResearchWorkbench.DataHub.<canonical-data-home-sha256>`、稳定账户 `mysql:default:password`；API 只返回 `secret_configured`，不回填密码。
- 凭据库不可用、锁定或写入失败返回 `credential_store_unavailable`，不降级到环境变量或明文。保存与删除使用补偿流程；删除连接不级联删除既有会话快照。
- `required_no_verify` 使用显式 SSLContext 强制 TLS、关闭证书验证，不允许明文降级。来源详情和每份快照均含 `tls_certificate_unverified`。
- 每次探测与查询先执行 `SHOW GRANTS`；仅允许 `USAGE`、`SELECT`、`SHOW VIEW`，检测到写入、DDL、管理、`ALL PRIVILEGES` 或 `GRANT OPTION` 即以 `unsafe_privileges` 阻断。
- schema 工具按数据库→表/视图→列逐级枚举，排除 `information_schema`、`mysql`、`performance_schema`、`sys`。表查询只生成单表参数化 SELECT，标识符必须精确来自 information_schema；禁止原始 SQL、JOIN、子查询、表达式、聚合、存储过程与 DDL/DML。
- 表查询默认 500 行、最多 5000 行，offset 最大 100000；最多 20 个过滤、100 个 IN 值和 5 个排序项。同步驱动运行在独立容量为 1 的线程执行器内，deadline 15 秒，原始响应 16 MiB。事务只读，成功或失败均 rollback 并关闭连接。

## 查询与来源

### OpenBB 固定美股日线与基本面（2026-11-27）

`openbb` 是首类 SDK 来源，不是 `external_sources.json` 的固定端点。它登记六个封闭数据集：
`equity_daily`、`equity_income`、`equity_balance`、`equity_cash`、`equity_ratios`、`etf_top_holdings`。后者仅接受 `params` 中匹配的 `index` 与 `fund` 及 `page`、`page_size`。详见[指数核对](overseas-indices.md)。
日线参数为 `params.symbol`、`params.provider`（`nasdaq`／`cboe`／`tmx`）与
`query.start_date`／`end_date`；基本面参数为 `params.symbol`、`params.provider`、
`params.period`（`annual`／`quarter`）、`params.limit`（1–20），不接受日期。
其他 key、任意路由、表达式和字段直接拒绝。

OpenBB 及其依赖安装在 `RWB_OPENBB_PYTHON` 指向的独立解释器，Host 不导入该 SDK。
每次查询由 `public_worker.py` 启动固定 argv 的有界子进程，最小环境、临时 HOME、30 秒上限；
父进程只解析固定 schema，SDK 异常文本不越过边界。未配置解释器时来源为
`blocked_dependency`，binding 仍登记但 `callable=false`，固定来源请求得到明确不可用，
不会静默切到其他来源。子进程 Future 纳入 `worker_activity`，`DataHub.close()` 会等待真实结束。

数据经 OpenBB 第三方 provider 转发，**不是原始来源**；币种未声明，历史修订与 PIT 未认证，
`purpose=backtest`、`as_of` 和 `required_semantics` 均拒绝。标准普通查询会发布源限定会话快照，
但不进入 `research_snapshot_store` 的 `PUBLIC_NUMERIC` 研究仓白名单。

| source | 固定公开来源 | 范围 |
| --- | --- | --- |
| fund_nav | `https://api.fund.eastmoney.com/f10/lsjz` | 六位code；成对start_date/end_date按实际分页取得范围，最多十年且不含未来；旧limit只取最近一页、最多100条 |
| cls_telegraph | `https://www.cls.cn/api/cache?name=telegraphList` | 最新limit 1–100条公开快照 |
| fund_profile | `https://fundf10.eastmoney.com/jbgk_<code>.html` | 当前基金身份、规模、经理、费率、基准文字等已核实字段；不是历史时点资料 |
| fund_distributions | `https://fundf10.eastmoney.com/fhsp_<code>.html` | 权益登记/除息/发放日期、每10份分红原文；不构建复权总回报 |
| fund_holdings | `https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=jjcc` | code、topline=100、year可选1990..当前年；不填year请求最新可用期。仅解析content的JSON字符串，不执行JS |

source/code/limit/start_date/end_date/year/refresh是业务参数；工具不接受会话、目录、URL、头、cookie、代理或凭据。
日期以Asia/Shanghai校验。基金代码保留前后端份额原文，不合并证券身份。
持仓保留报告期、标题、股票代码/名称、占净值比例、万股/万元原文；报告期不等于披露日期，完整持仓覆盖未知。
HTML资料将换行表头仅用于匹配时去空白，原文字段名仍保留；缺闭合td在下一th/td前截断，避免字段串联。
`---（每年）`等缺失保留original_value而value=null，不解读成零费率。
分红每10份金额保留来源原文；币种未独立核实，currency统一null并标记verified_currency缺失，不由“元”或基金代码猜测币种。

## 限额与状态

内置直接 HTTP Provider 使用固定目的地、不跟重定向、`trust_env=False`，不继承认证或代理，也不自动重试；这些约束不表示 AKShare 或天软 SDK 的底层 HTTP 实现具备同一组限制。直接 HTTP 响应限制为每个1MiB、总原始响应16MiB和最多100页；DataHub Provider deadline 为15秒，原生桥接总超时为22秒，标准化结果最多5000行。
实际NAV响应的TotalCount/PageSize/PageIndex在顶层，记录在Data.LSJZList。请求100实际可能仅20；不能用“少于请求数量”当完成。
实际页码、页大小、总量和日期逐页验证，重复页/总量或页大小变化停止并保留已经得到的原始响应与解析记录。
无穷值、坏日期、超出请求范围、必填数值缺失均明确失败/不完整。

Wind Provider 同样保留 DataHub 单查询 5,000 行；超限返回 `row_limit` 且不截断后继续。专业来源
只在当前本机已登录会话和依赖就绪时调用，不访问网络测试，也不在 Windows 契约测试中启动 Excel。
每次调用创建隐藏的独立 Excel 应用和专用工作簿，公式不得选择用户现有工作簿；成功、失败均关闭且
不保存该工作簿并退出专用应用。若 workbook/app 清理无法确认，稳定返回 `wind_cleanup_failed` 并将
Provider 保持 poisoned busy；进程重启前不创建新 Excel 实例。每个 schema 均验证最低有效字段；关键字段全空失败，请求字段部分
缺失时返回 `partial` 与稳定限制说明。

Resident 的 `resident-activity-v1` 分项观察将 Wind 实际 Future 是否运行与清理未确认分开，并独立读取全部来源及 Host 活动；它不清除 poison，也不改变普通 `active=null` 和部署／恢复拒绝门。只读维护观察永远返回完整恢复尚未实现的阻断状态，旧 Host 缺见证明确拒绝；无恢复执行器或服务操作。合同见[Wind 清理故障边界](research-web-wind-cleanup-recovery.md)。
股票日线、资金流与融资融券历史入口另有取数前硬边界：起止日必须是合法字符串且正序，跨度最多
60 个日历日；超长区间返回 `workload_too_large`，不构造或探测 adapter，更不会先取数再截断。

- `complete`：日期范围请求的来源分页结束且没有已检测到的覆盖异常；不是市场全量的独立验证。
- `snapshot`：单次公开快照已取得，不能宣称完整历史。
- `empty`：来源成功返回零条，和取数失败区分。
- `partial`：已经取得部分可用行但后来失败/触限/冲突；不得自动命中完整缓存。
- `failed`：没有可用行且取数或解析失败；manifest明确标记失败，不伪装报告交付。

AKShare 业务查询和天软是同步 SDK/库 Provider，其底层线程在 Python 内不能被安全强杀。两者分别使用专用单线程执行器、并发容量 1 和15秒 Provider deadline：首次超时返回带 `deadline` 限制的 `failed` dataset；线程真正退出前，后续请求立即返回带 `provider_busy` 限制的 `failed` dataset，不排队、不另起线程。该 Provider 释放容量后才接受下一次查询，不影响其他 Provider 的独立容量。AKShare 自动探测改用可取消的异步 HTTP 流，直接访问固定新浪交易日历 URL，禁用环境代理和重定向，限制响应为 16 KiB；3 秒连接与 8 秒读超时受外层 10 秒总墙钟 deadline 约束，取消时关闭网络流并在 `finally` 立即释放与查询共享的容量。业务查询仍按能力使用真实 AKShare 接口，不把“可导入”当健康。

天软与 MySQL 的供应商异常只投影为有限错误码：配置/依赖、认证、权限、限流、网络/TLS、数据库不存在、供应商 schema 或通用 Provider 失败。SDK、驱动或服务器返回的原始错误正文不会进入 API、快照或日志。MySQL 使用项目声明的 `PyMySQL>=1.2.0`；探测和查询复用同一只读授权、TLS、事务与容量边界。

同值重复日期去重并记录；唯一日期数少于供应商总量时status=partial，即使来源页确已结束、pagination_complete=true。
冲突日期从可用解析记录移除、不任选其一，原始响应保留。直接 HTTP Provider 的取消会立即停止 HTTP；同步 SDK Provider 的取消只终止等待且不发布快照，底层线程按上一段约束隔离至自然退出。私有调用收据保留 cancelled。
BFF关闭及现有会话cancel均取消相关请求。原生abort通过独立短超时取消请求联动；取消先到的调用ID写入tombstone。

## 私有控制与会话存储

启动器/服务创建独立随机控制凭据`.control/datahub.json`，POSIX 为0600且父目录0700。
原生可信插件在trustedDirectory沿实际DSH父系验证后读取固定文件；DataHub 调用按当前可用工具自动执行。
拒绝symlink、hardlink、错误属主或过宽权限；token不进入脚本环境、prompt、普通API或日志，不读取/复用模型密钥。
地址默认`http://127.0.0.1:8088`，首次可信启动可用`--datahub-url http://127.0.0.1:<port>`指定隔离BFF端口；只接受无userinfo/query/fragment/path的回环HTTP origin。已有地址不符报错，不静默覆盖。

Windows 不使用 POSIX mode bit 作为 ACL 证明。控制文件、调用收据和快照通过产品根内的规范路径访问，拒绝链接、重解析点、非普通文件、硬链接、超限内容和打开前后身份变化；快照临时目录写完后才同目录原子改名。POSIX 继续使用 `dir_fd`、`O_DIRECTORY`、`O_NOFOLLOW` 和目录 `fsync`。

```text
.control/datahub.json                         # 新产品控制凭据，只给可信服务/原生插件
connections/mysql.json                        # MySQL非秘密配置；密码在当前模式的凭据后端
.control/calls/<sid>/<call-hash>.json          # 稳定调用ID + 参数指纹 + 受理/结果
.control/snapshots/<sid>/<dataset_id>/         # 原始响应 + 权威manifest
sessions/<sid>/inputs/datasets/<dataset_id>/   # 只读rows.json、rows.csv、manifest.json
```

每次新查询使用独立UUID，临时目录写完后先rename并fsync公共输入，最后rename私有目录作为目录提交标记，不覆盖旧快照。
若进程在两次rename之间退出，公共孤儿目录与私有.pending目录均不进入资料枚举，不阻塞健康资料或新查询，也不自动删除；原pending调用重启后仍不自动重发HTTP。
数据文件创建0600并拒绝链接逃逸；读路径用NOFOLLOW目录描述符逐级打开。
私有manifest作为校验基线，每次目录/详情/分页/下载复核public manifest及解析文件hash。原始文件没有普通Web下载路由，不进附件或报告产物清单。
manifest含schema_version、query、source/source_url、retrieved_at/as_of、字段单位/币种（未知null）、请求/实际日期、行数/总量/页数/分页、coverage、missing/limitations和原始/解析文件相对路径+SHA256。
manifest自身SHA256由详情返回，避免自引用。CSV把外部公式样式文本前置单引号，合法数字不转义；JSON和私有原始响应保留原值。

同会话、同参数、同schema_version的完整请求快照可复用：资讯60秒、NAV/补充资料15分钟，保持原retrieved_at，返回cache_hit=true。
refresh=true始终新建；同原生调用ID重放返回同一结果，同ID不同参数拒绝，重启后pending状态不自动重发。
自动缓存不跨会话。用户显式FinGPT→Claw升级会先校验原资料与原始hash，再复制为新ID、新owner、不用链接、不发HTTP，并保留origin_dataset_id/origin_manifest_sha256及原retrieved_at。
升级draft保留原消息正文，追加旧→新dataset_id映射、原/新manifest hash、原取数时间及当前会话manifest/rows相对路径与文件hash；明确旧路径不适用于新会话，不替换历史正文。

## API契约

- `GET /api/research/data/catalog`：15 项能力、22 个来源、绑定矩阵和诚实汇总；不连接来源。
- `GET /api/research/data/connections`：22 个来源的安全连接摘要、分组、当前平台能力、迁移状态和允许操作；不返回秘密。
- `GET|PUT|DELETE /api/research/data/sources/{source_id}/configuration`：对支持配置的来源读取安全状态、原子保存非秘密配置与可选新秘密，或删除本机配置；响应永不包含密码、Token 或 Key。MySQL 既有 URL 和响应字段保持兼容。
- `GET /api/research/data/connections/migration-preview`：只列旧环境变量是否存在、冲突与目标来源，不返回值。
- `POST /api/research/data/connections/migrations`：仅在请求含明确来源与二次确认时迁移；先写入并回读凭据库，再原子清理对应 `.env`，失败时补偿恢复。
- `GET /api/research/data/capabilities/{id}`：能力参数、字段、覆盖范围和全部候选来源。
- `GET /api/research/data/sources/{id}`：来源鉴权/依赖、状态、限制和支持的数据集。
- `POST /api/research/data/sources/{id}/probes`：以 `Idempotency-Key` 异步检测单一来源。
- `GET /api/research/data/probes/{id}`：读取安全化探测状态、耗时和失败代码。
- `GET /api/research/sessions/{sid}/datasets`：`{items:[summary]}`；老会话返回空数组。
- `GET /api/research/sessions/{sid}/datasets/{did}`：完整manifest、manifest_sha256及下载引用。
- `GET .../{did}/rows?offset=0&limit=100`：`{items,offset,limit,total}`，limit最大500。
- `GET .../{did}/files/{rows.json|rows.csv|manifest.json}`：已校验的当前会话数据文件下载。
- `POST /api/research/internal/data/business-query`：`{session_id,call_id,query:{capability,parameters,source,allow_fallback,refresh}}`；新 `datahub_*` 入口。
- `POST /api/research/internal/data/cancel`：`{session_id,call_id}`。
- `POST /api/research/data/queries`：研究台按业务能力发起幂等查询并创建源会话快照。
- `GET /api/research/data/queries` / `GET /api/research/data/queries/{id}`：读取查询历史、状态和安全化失败原因。
- `POST /api/research/handoffs`：复制并核验所选快照，把页面上下文交给新 FinGPT/Claw 会话。
- `GET /api/research/artifacts`：汇总已有会话的实际输出文件，不扫描任意目录。

所有internal入口在解析请求体之前检查`X-Research-Data-Key`；无认证浏览器不能绕过受控回环桥接直接取数。
公开GET不发起上游请求。浏览器API仍受现有同源边界限制，无CORS、多用户登录或远程部署支持。
`service.detail.datasets`供SSE/UI：id/dataset_id/name/source/source_url/status/row_count/requested_range/actual_range/pagination_complete/retrieved_at/cache_hit/limitations/missing/pages_fetched/provider_total/as_of/files；不推全部行、fields或raw_files。
files条目包含name/path/sha256/size/url/kind=dataset；url为上述专用下载路径。
原生工具返回字符串字段dataset_id/source/status/manifest_json/files_json/sample_json，最多三行样本；Python从只读路径读取全数据，不把历史全部塞进上下文。

## Skill与研究口径

五个专用研究 Skill 及 persona 要求：父 Agent 只调用当前 Runtime 已暴露的 `datahub_*` 工具；可用来源自动查询，不逐次确认。工具未暴露时不调用、不重试；读取 manifest 核对缺失后，复杂 Claw 任务再分两个子 Agent 复用父 Agent 已取得的同一数据集，不重复取数。
六个 CPU 资讯/事件 Skill 不直接连接 Provider，只消费上述工具已经形成的会话 JSON 与
`dataset_refs`。`daily-market-brief` 映射市场快照/日线、市场活动与新闻；`policy-sentinel` 映射新闻
证据并要求输入给定政策关键词、日期和影响对象；`event-review` 映射股票日线及输入给定的基准日线；
`etf-flow-monitor` 需要 ETF 份额、前值、NAV/价格和用户分类；两类业绩监控映射固定财务字段及用户
提供的披露/预告记录。包内 `field-mapping.json` 固定首选 Wind 字段、单位、日期与复权口径，并由
输入 `data_contract` 在运行时逐项核验；provider、mapping/version、单位、日期语义或复权不匹配时
固定返回 `data_not_equivalent`，记录及 dataset ref 晚于结果 `as_of` 时固定返回 `future_data`。当前
日期输入只接受 `YYYY-MM-DD`；每日简报和 ETF 资金流固定使用 CNY。可选 `source_hashes` 存在时逐项
校验规范非空 key 与 SHA-256 value，显式 null、带首尾空白或包含 CR/LF/Unicode 行段分隔符的 key 固定失败；字段缺失时保留空哈希
并以 partial/limitation 降级，不补造、静默改名或合并来源证据。
Wind Provider 没有等价 ETF 份额、宏观、基金/北向暴露或研究覆盖方法时明确
`data_not_equivalent`，必须经过其他可调用来源或用户数据 fallback gate，不声称 Wind callable。
真实 Wind/Excel 对照尚未执行，因此六项内置 Skill 当前可发现但初始 disabled；登记成功的 macOS
Wind/Excel evidence artifact 是启用前置条件。catalog 只接受 artifact 路径并重算输入来源、仓库
golden、实际结果与当前脚本摘要后派生 receipt，状态切换再次验证；synthetic golden 不能替代实测证据。
计算限定已获得数据；累计净值不是总回报指数。未取得期初前一估值日及分红复权口径时只称“首末观测区间净值变动”，不冒称完整日历年度收益。
业绩基准文字不是基准序列；目前未取得可靠基准序列、合同/报告下载服务。20行最近快照不能证明三年表现。
XLSX应包含原始解析记录和公式/计算说明、dataset_id/hash；DOCX/HTML使用同一ID/日期。输入快照不算报告产物。

## 验证与限制

离线：`python -m pytest tests/research_web --confcutdir=tests/research_web -q`及`DSH_SOURCE_ROOT=/Users/leon/Developer/deepseek-harness node --test tests/javascript/research_web*.test.mjs`。
还执行ruff/black/isort/mypy及项目任务完整性检查；2026-09-04 全源目录、真实公开探测、Web 五视口和 Archify 证据见`.ai/reports/2026-09-04-datahub-full-source-catalog.md`，早期 DataHub 实现记录见`.ai/reports/2026-09-02-datahub-implementation.md`。

2026-09-16 现有 Provider 闭环复验中，AKShare、财联社和东方财富基金均通过真实只读探测；三者分别完成 `market_bars`、`search_news`、`fund_data/nav` 查询、会话隔离快照和真实 `datahub_*` Runtime 调用。天软与 MySQL 只完成依赖、契约和安全错误映射验证；由于没有在产品配置中获得天软 Token、厂商许可和可达只读 MySQL 测试库，不能把它们写成真实成功。详细证据见 `.ai/reports/test_report_integration_providers_20260916_b2.md`。

Web 一键环境只接受随包且哈希匹配的 `cjpy==0.5.2`，并同时验证 `requests`、`urllib3`。缺包返回
`blocked_dependency`，CJPY 版本错误返回 `dependency_version_mismatch`。`CJ_KEY` 由当前模式的凭据后端在
每次探测/查询时动态读取，保存后 `restart_required=false`；无凭据的干净安装必须保持
`configured=false`、`callable=false`。安装与升级流程见
[Research Web 一键本地安装](research-web-installation.md)。
真实探测的 `vendor_auth_failed` 和 `vendor_permission_denied` 属于用户可处理的凭据/账号权限问题；
`blocked_dependency` 和 `dependency_version_mismatch` 属于本机环境问题；限流或不可达保留为供应商问题。

MySQL 的单元与界面验收使用模拟凭据后端、PyMySQL 连接和安全化 API 响应，不使用对话中出现过的旧口令。真实连接只有在用户轮换口令、重新保存并显式发起探测后才可验收；Native 系统 keyring 和 Docker 私有凭据目录须按各自平台单独验证，不能用模拟测试代替。桌面 sidecar、Tauri 安装包和安装级烟测不在本次范围内。
Windows 原生本机集成专项已覆盖 DataHub 私有回环控制文件的服务启动读取：路径回退拒绝符号链接/重解析点、目录越界、非普通文件、硬链接和超限内容，并核对打开前后文件身份。POSIX 的 descriptor-relative 路径保持不变；该专项不证明 Windows 上的会话快照发布、连接配置写入或系统凭据库已经完成全量验收。
连接配置原子替换在 POSIX 刷新父目录；Windows 明确跳过不支持的目录 `fsync`。这不降低临时文件刷新和关闭句柄后替换的要求，也不把跳过视为安装级持久化验收。
真实来源只读核对由父任务记录在`.ai/reports/2026-09-02-datahub-source-probes.md`，不把离线测试当真实模型闭环。
2026-09-02集成验收曾按当时机制从Web完成四次原生审批，并取得2025净值13页243条及三类补充资料、完成FinGPT升级复制、两个真实子Agent共享资料，以及DOCX/HTML/XLSX/PNG输出。该记录是旧逐次审批机制的历史证据，不代表当前 Runtime 仍逐次审批；当前行为以上文自动执行和启动时工具物化契约为准。
最终XLSX四张原始表逐值与CSV一致（243/16/25/220行），来源文件hash一致；首末观测区间变动和回撤已独立重算，数值与百分比格式均核对。
首次模型产物曾有回撤百分比放大和无效公式，经真实会话修订后才作为final文件交付；格式检查不是自动语义正确性保证，也不代表任意基金评价已验证。
详细会话、修订、下载和边界证据见[本批真实验收](../.ai/reports/2026-09-02-datahub-acceptance.md)。本批仅更新专属3081/8088；没有修改3080、固定DSH、模型、原生额度或Seatbelt权限。
单Web worker、本机macOS；未验证Linux/Windows、多租户、磁盘总配额或大规模快照目录性能。

## 实例凭据隔离与旧配置

凭据服务后缀只对公开的规范化 data home 路径取 SHA-256，不散列秘密；同一目录重启恢复同一服务，不同目录互不读取、覆盖或删除。所有已适配来源沿现有连接模块复用这一命名空间，不建立第二个 Vault。旧未分实例服务中的记录不会自动读取、迁移或删除；升级后旧非秘密配置保留但凭据显示缺失，用户须在所属实例设置页重新录入。重新录入失败沿现有补偿恢复该实例之前的配置，旧全局秘密不受影响；回滚旧版本仍保留其原记录。既有显式 `.env` 迁移仅针对用户确认的来源，写入当前实例服务，不成为运行时回退。

## 设置闭环阶段3：当前能力范围

ProviderBinding按dataset发布已审阅的语义；未知频率/单位/历史时点不等价于支持。来源健康使用既有healthy状态并绑定配置身份。每次business query在缓存和回执返回之前重检授权，配置/Key替换改变非秘密文件版本，旧缓存不因同样configured=true继承新账户权限。历史下载保留审计用途，不自动成为新的研究授权。


## 单一兼容模型连接

私有GET model-connection只供同一Native模型适配读取非秘密连接字段；鉴权、路径与大小限制复用现有DataHub通道。它不增加业务来源、取密接口、查询权限或缓存授权；模型工具未验证仍由能力准入拒绝，15项数据工具不因文本生成成功而获授权。

## 已整理外部数据源（2026-10-13）

新能力 `external_data`（工具 `datahub_get_external_data`）把用户 2026-10-08 核对的外部来源清单固化为
`app/research_web/datahub/external_sources.json` 登记 43 个来源，另列 10 个参考或未接通来源；
不复制业务项目代码，只保留来源、入口、方法与参数占位。调用先不传参数读取 `ext_registry` 总目录，再按返回的
`source` 与 `dataset` 取数。`arguments_json` 只接受 `params`（填充目录占位符）、`query`（业务筛选）、`body`（POST 业务体）
三个键；URL、凭据、路径、回调、SQL 等键在 Provider 边界直接拒绝。

东财与新浪的 A 股研究端点由同一入口读取。目录条目的 `business_domain` 指明业务归属。
新增端点只接受固定的 `params` 占位符，返回原生字段及当页覆盖，并保留原响应。
上线工具的输入和覆盖见[业务工具合同](research-web-business-tools.md#工具目录)，
逐端点及实取状态见[数据源清单](DATA_SOURCES.md#a-股形态扫描与股东数据2026-11-30)。

出口固定为目录内注册的 URL 与方法，拒绝重定向；单响应 1MiB、行数上限 5000，超限保留 `row_limit` 说明。
供应商 HTTP 200 但错误码非零、密钥反弹（凭据出现在响应正文）都失败关闭，不写入快照。四个凭据来源
`ext_ths`、`ext_daole`、`ext_tikhub`、`ext_cicc` 只经 DataHub 凭据后端读取秘密；其中 `ext_ths` 支持用
`refresh_token` 在 Provider 内换取 access token。已保存非空、有界 `access_token` 时优先使用，
只有 refresh-only 配置才交换；业务 401 不自动重试、轮换或回写凭据。换取与业务响应的密钥均不进入参数、结果或日志。

显式 QuantAPI 授权验证对已有 access token（包括旧式纯字符串）只向固定 HTTPS
`https://quantapi.51ifind.com/ds_service_basic/api/v1/get_limit_policy` 发一次 GET，
不跟随重定向、不读取代理环境，总预算12秒，单响应沿用1MiB上限。只接受原生顶层六字段政策形状：
`user_type`／`user_type_cn` 为非空字符串，`qps_limit`／`request_data_limit`／`data_volume_limit`／
`data_range_limit` 为对象；失败、未知形状或秘密反射拒绝认证，不返回用户类型、限额、厂商错误正文或凭据。
refresh-only 配置保持一次显式交换验证。两条路径始终返回 `data_queries=0`、
`data_permission_verified=false`、`token_rotated=false`；元数据认证成功不证明任何市场数据权限。

历史行情保留既有 `ext_ths/cmd_history_quotation` dataset ID 与原生快照白名单，实际固定出口修正为
`POST https://quantapi.51ifind.com/api/v1/history_data`。按已审官方 Skill 1.1.0 的 THS_HQ 合同，
`arguments_json.body` 可为旧式合法扁平对象或仅含 `reqBody` 的对象；Provider 只包装一次，
不接受两种格式混合或 URL query 替代参数。`codes`／`indicators` 为非空、无空白、至多4096字符的
逗号分隔字符串，`startdate`／`enddate` 为有序有效日期（`YYYYMMDD`、`YYYY-MM-DD`、`YYYY/MM/DD`）。
可选 `functionpara` 仅接受官方对象格式及 `Interval`／`SampleInterval`（互斥）、`CPS`、`PriceType`、
`Fill`、`BaseDate`、`Currency`；不猜测历史字符串语法、不丢弃未知字段或补币种／复权／填充默认值。
未知或歧义参数在读取凭据前返回 `quantapi_history_contract_invalid`。

证券列表仅接受显式字母数字、点、下划线、短横线代码；指标仅接受显式英文字母数字与下划线，
均以逗号分隔，拒绝通配符／括号／表达式。Host单次保守预算为5000 cells：
`证券项数 × 指标项数 × 首尾均计入的日历天数`，超限在取密前返回
`quantapi_history_workload_limit`。这是产品安全上限，不是供应商或账户额度，也不是返回行数limit；
周/月Interval及SampleInterval不放宽估算，不自动拆批、截断或添加默认值。

例如旧式 `body={"codes":"600000.SH","indicators":"close","startdate":"2026-10-21",
"enddate":"2026-10-21","functionpara":{"Interval":"D","Currency":"RMB","Fill":"Blank"}}`
转换为 `{"reqBody":body}`。仍按 `tables[].thscode/time/table` 对齐展开并保存完整源字节，
空数组返回 `empty`、坏结构和非零错误码失败；真实 null 不填零，全部指标无值时保留原件与行并返回
`partial/history_values_missing`，不进入原生研究仓的完整快照。请求 RMB 或复权选项不构成单位或
跨源等价的独立核验，未知单位仍为 `provider_defined`，正式回测／历史可得性边界不变。

状态语义：`code_exists` 表示来源在清单中已登记；`integration_completed` 表示已有按需取数适配；
`configured` 对公开来源为真、对凭据来源仅在秘密已保存时为真。外部来源的探测只报告配置与适配状态，不向上游发请求，
避免服务启动的批量探测对数十个外部站点产生周期性流量：登记但可读的来源返回 `degraded/not_live_verified`，
全部入口需要凭据且未配置时返回 `blocked_config`，Morningstar/TradingView 等连接器来源返回 `connector_required`，
总体目录返回 `not_live_verified`。实时可用性以每次显式取数调用的真实结果为准，单次响应是 `snapshot` 语义，
不等于完整历史；来源原字段按供应商口径保存并标记 `provider_native_fields`，不做跨来源换算。
本批没有把任何来源标为“实时可用”。

认证外部入口必须使用清单已登记的 HTTPS 地址。`ext_daole` 的五个入口仍保留原 HTTP
目录记录，未猜测或替换供应商地址；目录、连接状态与探测显示 `credential_transport_blocked`，
业务调用在读取凭据或发送请求之前返回同一稳定错误码。探测只读取非秘密配置状态，不取密。
HTTPS 与密钥反射回归均使用 MockTransport 和合成秘密，不证明真实供应商可用。
模型摘要最多三行，完整 UTF-8 JSON 总预算为 32 KiB；裁剪不改变快照完整 rows.json。
AKShare 日线按显式交易所后缀选源，指数先裁日期再应用行数上限，ETF 使用独立基金历史接口；
离线回归不等于实盘行情与跨来源单位已核实。
指数 OHLC 使用 points，ETF 使用 CNY；新增指数/ETF 成交量保留供应商数值与
`provider_defined` 单位并标记 `volume_unit_not_verified`，不在缺少已核实单位时猜测手/股换算。
ETF 参数边界参考 [AKShare 官方 ETF 历史接口说明](https://akshare.akfamily.xyz/data/fund/fund_public.html#etf)。

凭据反射检查同时覆盖原始响应字节与解析后所有行的字符串（字典键/值及嵌套列表），
在裁剪行数、发布快照或生成样例之前执行。迭代遍历拒绝 JSON Unicode 转义及 HTML 实体
解码后出现的秘密；错误仅记录 `credential_reflection`，不记录秘密或响应内容。

## AKShare 请求口径与旧缓存复用边界

2026-10-23 中国宏观 `factor_macro` 仅接受 `series=cpi|gdp|pmi|m2` 与必需的ISO
`start_date/end_date`，拒绝assets、dates及未知参数。复用owned public worker、原容量与总截止，
按已安装AKShare的macro_china_cpi/gdp/pmi/money_supply固定同上游reportName/columns，
直接请求Eastmoney datacenter-web单个pageSize=2000响应以保留SDK会丢弃的原envelope，
不自动翻页。success/code/pages/count、精确字段、非有限/错误数值、TIME/REPORT_DATE及
重复/顺序/未来参考期均核验；null原样保留且partial，不经SDK errors=coerce变成假成功。
每行保留原字段，月观察期派生月末date与YYYY-MM，GDP派生季末date、YYYY-Qn与
aggregation=year_to_date，`2026年第1-3季度`保持年内累计，绝不当单季。REPORT_DATE/TIME
是供应商参考标签，不制造精确发布日期或历史vintage。CPI当月指数/累计指数/同比与环比、
GDP累计金额与累计同比、PMI指数与变化分别标semantic；金额未知单位保持None，仅M2/M1/M0
数量沿已核(亿元)声明标CNY_100million。完整单次响应为snapshot，不承诺完整历史；分页、
数值缺失或查询窗无观测为partial且不入仓。原件/fields/schema_version=akshare-china-macro-v1
沿既有factor_macro原生仓冻结恢复，正式backtest/as_of供应商请求拒绝。
仅AK+factor_macro的Host schema_identity/units_identity加入独立schema版本；新session查询
必须匹配schema_version，旧call_id及显式冻结原件仍按原身份可读。native额外拒绝旧/错误schema、
分页不完整、partial、null及空行。source_configuration_digest与其他AK能力的v6缓存含义不变。

单股资金流的当前真实Host验收为FAILED：HTTP200但rc100/data=null，不视作数据成功；
以下guest后备只表示封闭实现及离线验收，早先rc0一条样本不能推广当前可用性。

2026-10-23 单股资金流的原 `stock_individual_fund_flow` SDK 实际抛错后，允许在同一个 owned
public worker 内请求已实测的固定 Eastmoney `82.push2.eastmoney.com/webguest` 日线资金端点。
这仍是同一 Eastmoney 上游，不计独立源，不请求大盘 `secid2`，不替代沪深市场整体流向。
固定公开访客 ut 与 fields1/fields2 原参数保留；4秒 HTTP 等待、响应字节上限、禁止重定向及
trust_env=False 沿原12秒子进程总截止与15秒Provider容量契约执行。SDK成功、空frame或本地
schema错误不会触发额外请求。guest核验 code/market、15列、有限数值、合法唯一递增日期，
原始HTTP字节保留；字段f57–f65仅保原字段名，不推断未审核语义。日期按请求裁剪后，上游
provider_total仍保实际返回数。任何有日期请求始终 partial/history_coverage_unverified，
缺日期为partial零行而非empty成功；无日期只提供snapshot/latest单次响应、first_observed。
资金单位保持未知，不补公布时点、完整历史或历史vintage；guest正式backtest/as_of拒绝。
v6语义版本沿既有配置摘要隔离旧缓存；新增回归复用已登记的test_datahub_akshare_semantics模块。

AKShare `market_activity` 当前只实现个股 `fund_flow`；`northbound`、`money_flow` 等未审阅
数据集返回 `data_not_equivalent`，不会用个股大中小单流量冒充北向资金。请求日期先在
完整供应商 frame 上切片，再应用 5,000 行硬门；缺少可验证日期、非法日期或超限分别失败
关闭，不静默发布范围外数据。输出保留原字段并增加标准 `date`，金额/流量单位不猜测。
`market_snapshot` 当前只支持股票；指数/ETF 在 SDK 调用前拒绝，股票身份保留显式交易所后缀。

同一纯支持规则由 Broker 的选择/缓存准入与 Provider 执行共同使用；AKShare 的固定非秘密
语义版本也进入已有配置授权摘要，旧收据返回 `data_cache_authorization_changed`，新调用跳过
旧缓存并按新口径取数。历史快照和 raw 保留供审计，不删除、不改写，也不恢复新查询授权。
无任何可用来源时保留 HTTP 400 与原中文说明，稳定代码为 `data_source_unavailable`。
这些修复只经离线 Mock 回归，不证明真实供应商、收费数据或其他平台已验证。


Hot原件导入属于frozen_evidence/hot_evidence会话快照，不宣称为新的可查询市场Provider，也不伪造业务查询。实际选定的规范清单、完整存储材料JSON和原始响应按哈希独立复制到已确认目标会话；现有私有manifest、dataset读取、copy_selected和升级路径核验并支持它。取得/发表/来源更新与本次快照准备时间区分，显式选材不是来源全量覆盖。


2026-10-13续跑：Hot研究脚本现在可读取本会话授权的冻结资料：创建回执、hot_research目的、run/instance/manifest匹配及所有原件hash必须通过。普通Provider选源/查询仍走原合同；本次仅修复快照只读权限。


资产观察按单查询容量顺序调度 auto、Wind、天软和 AKShare 的同观察区块，避免自身触发 provider_busy；其他会话的占用仍如实返回。CJPY 将业务 daily/weekly/monthly 等价映射到 SDK day/W/M，qfq/hfq 映射前/后复权，保留原始字段与未知单位。资产图表识别原字段“时间/简称/vol”，来源数据日与读取时刻分开，不用读取时间替代交易日。既有 SDK 凭据用于隔离验收并不自动建立其他实例或账号的 DataHub 连接。


2026-10-22 基金NAV入仓：基金NAV已接入原生研究仓：日期范围最多31日且分页完整时，保留adjusted_total_return、benchmark_timeseries、verified_currency三项已声明缺口；第二次展示查询可命中仓库，data_success与正式回测标记仍不提升。

2026-10-23 前台data_query_deadline或其他异常若DataHub仍拥有同一call_id任务，历史job保留child_call_id及draining活动状态，复用DataHub.cancel同调用等待真实SDK Future排空后才失败/开放retry；排空期间新任务history_busy。取消排空期间仍等待原调用，不重发、放宽超时或发布晚结果。

2026-10-23 本次独立CJPY 0.5.2专用CjClient只读markettable_columns一次，HTTP200、53字段，0行情/财务/模型、0配置写与凭据持久化；字典SHA-256为27df9e431be417c522e65151179dcc476822f38e792f8ea497bd19733ac4d829。股票vol明确为股，amount规则仅元，OHLC单位/币种仍未声明。Provider仅在实际SDK.__version__精确0.5.2、显式stock/daily及规范沪深股票身份时，新响应vol字段标share、amount标原生元/currency:null，原始rows/raw不变。证据合同tinysoft-stock-daily-fields-v1及字典hash随新provider_metadata.field_dictionary_evidence保存，不重复取字典。旧/未知SDK、缺类型/频率、ETF/index及未证明volume别名保持未知；不填CNY或OHLC单位，不恢复Tinysoft规范研究仓桥，原raw2价格门仍拒绝。旧快照不改写。

2026-10-23 规范raw历史显式使用Host查询合同`required_semantics=cn_stock_daily_cny_share_v1`，仅market_bars、规范沪深stock、daily/none合法；非法组合在Pydantic输入层拒绝，不读凭据。当前单位合同候选只有Wind/AKShare/BaoStock；Tinysoft即使SDK成功也因OHLC单位/currency未知在候选准入记skipped/price_units_unverified，不先调行情再把complete改failed。通用native及显式Tinysoft旧无合同查询不变，qfq/hfq仍原完整门。该选项由Host历史任务设置，不加入DSH通用工具参数schema，不从call_id推断。

合同进入BusinessQuery指纹、manifest query/provider_query、历史job和块缓存身份；默认None从fingerprint移除，旧receipt/缓存保持兼容。新任务冻结请求策略，显式retry保留原策略，旧job缺字段保None而不在重启或retry时悄悄升级。原生SnapshotSeries不满足该合同并拒绝其缓存读取；规范单位的历史后置证券/日期/OHLC/量额校验仍保留，坏响应不会因policy而变成可重试降级。共享deadline、Future容量与draining合同不变。

CJPY局部成交量声明还必须逐行校验所有已存在asset/code/stock_code/证券代码/代码与请求同身份；任意已返回身份列出现显式冲突、ETF/指数或空值均保持unknown，原rows/raw不改，不凭stock标签覆盖冲突。完全没有身份列时，封闭的单一精确code请求、stock/daily及SDK0.5.2合同可作identity_basis=single_security_request，response_identity_observed=false；全匹配身份列为row_aliases，不向rows/raw补asset。field_dictionary_evidence现进入原生SnapshotSeries受审metadata白名单，冻结/导出/恢复保持完整静态证据对象；仍quality_accepted=false、formal_backtest_eligible=false、historical_point_in_time=false，不恢复天软规范研究仓桥。

2026-10-23 单位策略还逐输入冻结到required_semantics证据字段、query及manifest/query/provider_query，_authorize_inputs复验与任务策略一致，_cache_chunk/_reuse检查块顶层策略；旧缺字段None按原合同处理。离线HTTP链覆盖AK执行失败再Bao可信raw成功，候选skip与实际execution_attempts分别保存，不以skip替代运行失败降级证明。

2026-10-23 本次交付缓存边界：Asset新历史job固定refresh=True，显式重读所请求整段，不是先读取研究仓再只补缺失部分。DataHub普通refresh=False仅按精确策略/来源复用完整匹配缓存；Wind超过60自然日时缓存来源仍受当前fetch准入guard限制。跨来源部分覆盖不在本任务中拼接，研究仓prepare交易日历仍可能联网。这些是实际未完成能力，不能用本轮候选降级、原生冻结或单源完整缓存测试宣称全部缓存/缺口补数已覆盖。

2026-10-23 最新逐源证据快照见[64源验证清单](../.ai/reports/2026-10-23-datahub-source-verification.json)：保留2026-10-22静态旧快照，区分CJPY Native SDK字段元数据、iFinD Windows SDK与ext_ths HTTP渠道、Market表面及逐源事实。真实AK此前API/页面两轮与最终组合真实Bao一次分别记录，57源未重查；局部元数据、单证券485行或页面图表不升级为全源可用、PIT、正式回测或部署。

指数编制来源与行情供应商分别标明：中证2000、国企红利、中证红利的definition_url指向已在线核对的中证指数官方单张，而非东财行情页；东财secid映射保持独立。中证2000按官方规模指数定义展示，不称为微盘。
## 2026-10-23：披露日期与官方发布版本

`financials / akshare / statements=["income_statement"]` 是独立的新浪利润表合同，仅单次固定 HTTPS 请求捕获至多8期；`periods` 支持1–8或至多8个明确季末日期。原始 item、报告期、日期精度的公告日、币种和供应商更新时间分别保留。公告日不是精确发布时间，当前下载也不能证明历史重述版本；仍不得用于正式 PIT。此 selector 只匹配明确登记的利润表适配，不以通用摘要或同名净利润替代。金额单位未核实，CNY 币种不自动证明元/万元。

新增独立来源 `bea_archive`（原64来源之外，不计作原57来源已修复）：`factor_macro` 仅接受 `series=us_real_gdp_qoq_saar,start_date=end_date=2024-06-30`。无截止请求读取已审核2024Q2初值/第二版档案中的末版，并保留两份HTML原件；它不是当前最新修订值。先由非历史请求入仓，再通过既有 `as_of` 读取官方发布版本：2024-07-25 12:30 UTC起2.8，2024-08-29 12:30 UTC起3.0，至2024-09-26 04:00 UTC前有效。下界包含、上界排除；上界采用下一次预告发布日期的纽约零点，未推定下一版实际发布时间。未首捕获、未知季度/序列/截止以及历史refresh均拒绝，历史miss不取网络。详细证据与限制见[研究仓](research-web-market-store.md)。

东财资金流SDK/游客路径均标明同一upstream及非独立来源，单位、分类阈值和净额定义未核实；它们不构成与iFinD的等价证明，运行失败不能切换到看似同名的财务或资金指标。新逻辑合同独立绑定仓库身份及会话缓存；旧显式证据仍可读取。无需账号的公开请求不代表商业复用权利已核实，BEA来源fee保留unknown。


## 2026-10-23：BaoStock盈利能力来源

既有盈利能力financials source=baostock使用statements=["profitability"]（新增cash_flow另见下节）、periods恰好一个2017年起且不晚于上海当日的季度末、明确沪深股票asset。auto配合相同selector只选此数据集；不降为摘要、完整利润表或其他同名指标。netProfit/MBRevenue按官方SDK文档声明CNY；比例/股数尺度及累计/单季度口径保持未核验。pubDate按自然日保存，as_of/backtest拒绝；无历史修订证明。


600000.SH/2026-06-30实际双源与发行人半年报核对仅确认两格金额对应集团半年累计，不能当作Q2单季或归母净利。两源公告日8月28日与issuer列表8月27日保留不同来源，不回填精确时刻。两个provider-native版本独立冻结和恢复；样本核对不升级通用跨源等价或财务PIT。详见任务报告。

## 2026-10-23：长期研究档案与机会预警

档案通过 dataset 身份引用现有 Snapshots，原文和私有 raw 不复制进个人 SQLite；归档、正文／文件读取、研究重放均验证 manifest、hash 与当前来源权限，pin 阻止仍被引用的源永久清理。扫描仅消费来源准入、时点、精确证券身份与完整覆盖合格的冻结行；未准入 MCP 结果保持 clue，普通文件和跨会话复制不能绕过其 grant。自动跟踪不拉取新数据，不提升 first_observed 或报告期为历史 PIT；详见[档案证据](research-web-dossiers.md#证据与成果)、[扫描](research-web-dossier-scans.md)与[候选快照](research-web-seek-alpha.md#原始结果与撤权)。


## WGC 月度吨数与研究时点（2026-10-23）

现有 ext_wgc/etf-holdings 与 etf-flows 只开放固定 Monthly/tonnes 四地区投影，分别保存持仓存量和吨数流量；不推导二者差分，不混入价格、美元或其他频率。完整切片与原件、字段、地区身份、月份连续性和单位绑定后才入既有可选研究仓；截断、错列、错日期、全无数值或合同不符拒绝入仓。来源 asOfDate 与参考月不当作公布日期，首次观察与历史 vintage 分开；旧合同缓存跳过，旧回执保留。WGC 聚合区域不同于单只 SPDR GLD，更不同于 A 股个股资金流；未经证明不归并，也不按包装库重复计独立上游。

AKShare 个股资金流 SDK/guest 同一上游，在执行 SDK 前统一拒绝 as_of 与正式 backtest，不以随后元数据的非 PIT 声明替代守卫。宏观、财务、资金流及 WGC 的首次观测修订可按捕获时点重现，不能据今天下载制造过去可得版本。实际验收使用隔离 Host/PG 与独立 Python 子进程重启读回、空库恢复；当前任务报告区分已执行和待执行，不启用正式库、服务、外盘或周报日程。


## KAPSARC / BGS 年度矿产实物量（2026-10-24）

既有 ext_kapsarc/production 在同一有界 deadline 内读取分号 CSV 与固定官方 metadata。只有 dataset/publisher/Public/四字段类型、kilograms 单位及本次记录数全部核实，才将完整导出投影写入原生研究仓；原 country/sub_commodity/year/production 字符串和两份原件均保留，另有 production_kg 数值列。部分、错数、错单位、错原件或未知合同拒绝入仓，不按国家补年、不做 ISO 映射或 kg/tonne 换算。

BGS 经 KAPSARC 转发不是两个独立上游。矿山年产量、WGC 地区月度 ETF 吨数流量、SPDR 单基金持仓属于不同指标/范围/频率，不能因物理单位可换算就合并；首次观察和修订链不等于历史公布 PIT。metadata 修改/处理日期不作为行级披露日，旧说明年份不覆盖实际导出年份；源注释/估算符号缺口保留。新增 projection_scope 元数据随 freeze/restore 保存，旧快照不补造该字段。

该扩展沿既有 Host/DataHub/Provider/可选研究仓拓扑，无新服务、路由、表、依赖或执行引擎，原图仍准确。只做独立进程和 owned socket-only PG 有界验收、原三CI与同候选Mac安装，不配置正式库、更新常驻服务或操作外盘。


## 2026-10-24：现金流财务比率

既有 BaoStock 公开 worker 增加 `financials` 的 `statements=["cash_flow"]`、单证券及单季度末请求，绑定 `quarterly_cash_flow_ratios` 与独立 `baostock-quarterly-cash-flow-v1`。七项原生比例保留空值，unit/currency=None、scale=unverified；累计/单季、集团/本行口径未知，不能当作现金金额或证券交易资金流。原件重解析结果、行、字段、固定字典哈希和声明完全一致才入原可选研究仓。

披露日保留自然日精度；first_observed、历史PIT和正式回测资格分开，as_of/backtest在公开worker前拒绝。来源隔离、当前授权、旧盈利能力合同及快照兼容不变；没有新依赖、HTTP路由、服务、正式库配置或外盘迁移。真实验证与最终候选证据见[任务报告](../.ai/reports/2026-10-24-finance-flows-warehouse.md)。


2026-10-24：今日发现原始news新增同一discovery_evidence内部联合行类型，保存完整来源返回归档及来源缓存/时点元数据；地址关联不算新独立来源，不借web_evidence身份或PIT资格。仅显式prepare冻结，读取/关联不写DataHub、不建立第二Provider或数据库。

## 2026-10-24：公开代理策略与原件绑定v2

匿名AK public worker在既有独立子进程中禁止requests继承系统/环境代理和netrc，清空该session及调用代理；保留4秒网络和12秒进程上限，不修改宿主或系统设置、账号SDK或TLS验证。系统最小环境并不能自动排除macOS系统代理。

中国宏观及新浪利润表的v2来源合同将原件重解析结果与完整行、字段、单位/语义、来源URL、总数、分页和参考时间逐项绑定。GDP保持年内累计/累计同比，单位仍未知，不按字段名猜亿元或百分数，也不与BEA单季QoQ SAAR归并。新浪有限snapshot和未知金额尺度、币种/累计口径、自然日披露精度保持；first_observed不等于历史PIT。旧缓存不冒充v2，旧call_id和冻结证据按原义保留。

实际取数、默认Host入仓、PG重启后的独立进程读回、第二空库恢复及最终候选验收分别见[本轮报告](../.ai/reports/2026-10-24-proxy-pit-warehouse.md)。不启用正式库，不部署现有服务或迁移外盘，无新增依赖。


## 2026-10-24：参考证据合同（宏观／新浪v3、资金流v2）

原SDK四案请求在接收响应头前关闭，仍未恢复；没有用改参数、换客户端或后备成功冒充原端点修好。自然失败现在保留有限error_code，资金流尝试链必须存在且精确验证，旧档按原义可读。

GDP v3依据已固定SHA的东财页面脚本字段映射和统计局方法，把四项累计金额标CNY_100million／现价、四项累计同比标percent／可比价；保持年内累计，不推导单季QoQ SAAR。此前v2“GDP单位未知”的段落为当时历史状态，未回写旧快照。

新浪v3只对600600.SH／2025-06-30／合并期末／CNY的营业收入与集团净利润两格，按原件页5（印刷页4）及精确十进制字符串／整数哈希附加参考匹配。float、bool、别股／别期／别项及值修订不获得认证；原data和全局单位不变，未匹配时单位及basis均未知。供应商日期和发行人发布声称分开，冲突不覆盖；PDF历史版本未知，PIT／正式回测始终false。冻结包保留供应商原件和引用元数据，外部参考原件随单独证据包迁移。

实现及逐阶段实际结果见[本轮报告](../.ai/reports/2026-10-24-origin-reference-evidence.md)。不改现有服务、正式库、系统代理、凭据或外盘，无新依赖／付费。


## 2026-10-25：月度宏观与限定财务参考扩围

宏观v4通过固定东财页面实际引用的CPI/PMI/货币供应量脚本绑定字段定义：仅明确变化率为percent，CPI当月／累计指数的基期仍未知，PMI水平不冒充百分点变化；M2/M1/M0数量亿元和月末存量分别声明。央行原件记录M1自2025-01调整并回溯2024年，供应商采用的修订版本未证明，不自动跨年拼接。统计局2025-09 CPI页声称次月公布，只作时点差异示例，不给当前API值回填历史可得时间。

Bao盈利能力v2以保存的SDK原始字符串重建行、字段、固定元数据与引用，伪造或错原件拒入仓。仅600000.SH／2026H1两格与已归档集团半年报的百万元换元值精确匹配，附集团累计／非归母说明；其他证券、期间、比例或修订值不外推。两源分别入仓，首次观察／历史PIT及正式回测限制保持。旧schema缓存跳过，旧显式冻结可读，无新服务、表、HTTP或依赖，原架构图仍准确。外部定义/PDF原件由独立证据包归档，数值冻结保留引用元数据。SDK原端点交叉路由仍失败，不能以后备成功冒充修复。


## 2026-10-25：NYFed SOFRAI 专用v3

NYFed rates单独使用nyfed-rates-native-v3，Treasury/WorldBank保留official-numeric-v2。官方API Schema原件将SOFRAI与四个数值字段绑定；三个30/90/180日历日均值为ACT/360年化复合百分率，营业日复利、非营业日按前营业日利率单利，发布五位小数。指数为无量纲累计因子，2018-04-02基准1、发布八位；不按百分率解释，也不从已舍入指数重建原均值。

官方首次正式发布2020-03-02与2018指数基准分开；SOFRAI在自身value date发布，普通隔夜SOFR在其value date下一营业日发布。约08:00ET后发布及约14:30ET同日修订只是规则，不证明任一历史API记录的真实可得瞬时或vintage；revisionIndicator保留供应商原字符串。当前捕获仍first_observed、非历史PIT/正式回测不可用。

生产和入仓共享严格JSON原件投影与固定字段/依据；拒绝重复键、错误类型/日期/字段scope、深层递归、超限、被篡改的行/字段/元数据/来源，拒绝时保留已有好版本。源数值不重算；只有NYFed旧v2缓存失效，旧显式证据保留。五份官方HTML/YAML原件随私有证据归档，引用元数据随原生冻结/恢复保存；未新增表、HTTP、服务、依赖或执行引擎，原拓扑仍准确。

## 2026-10-28：T3组合包集成边界

CLS固定wrapper复用BusinessQuery(search_news, source=cls, allow_fallback=False, quality=strict)和原权限/取消/snapshot链，仅过滤有界最新快照，供应商query_news别名仍拒调用。私有pack-completion接收执行结果而非新数据源；pack输入按真实manifest/query/原件映射，已取得不等于已适配，未知单位/累计/披露时刻/PIT保留缺口。

## 专业协作接入边界（2026-10-28）

私有协作回调复用DataHub控制密钥及原scope；public-data仅导出既有有界JSON读取器。数据来源、Broker、SDK取消、研究仓和原件冻结拓扑不变。

完整合同见 `docs/research-web-specialists.md`；源码、离线合同、真实模型与现场部署分别验收。

仅服务账户读取数据目录及已登记快照。快照 GET 使用只读场景校验，需验证历史出站 MCP 授权而现场无法核验时明确拒绝。
FinGPT 隔离验收通过既有 DataHub 接口读取已完成回执和冻结资料。未核价的新查询在仓库或供应商读取前拒绝，见 [FinGPT 验收预算](research-web-ai-qa.md#切换状态)。

## 华尔街见闻端点与信封（2026-11-26）

`ext_wallstreetcn` 原 `lives`、`articles` 主端点指向的 `api-one.wallstcn.com` 已无 DNS 解析，离线检查无法发现，因此登记状态长期停在 `code_integrated_not_live_verified`。四条端点现统一到仍可用的 `api-one-wscn.awtmt.com`，查询参数保持原样。

## 股票快照导出字段与共享契约（2026-11-27）

`get_stock_quote` 与 `get_stock_kline` 现在同构：都经 `datahub/contracts.py` 的构造函数固定
capability、规范证券身份与字段白名单，不再由 MCP 层各写一套校验。

同一次真实取数暴露了 akshare `market_snapshot` 分支的缺陷：`涨跌幅` 与 `总市值` 被硬编码为
`None`，而日线响应已带今收、前收与 `outstanding_share`。修复后只在两个输入都存在时计算，
缺任一则保持 `None`。实测 `600519.SH` 涨跌幅 −0.396%、`000001.SZ` +0.4032%，
`status=complete`。`名称`、`市盈率-动态` 仍为空且未用其他来源填补。

Provider、Broker 选源、仓库与快照拓扑未变；快照仍不参与 `plannable()` 的仓库规划。

## 规划判定收敛为单一来源（2026-11-27）

仓库规划的前置条件此前存在两份：`planning.plannable` 与
`warehouse.WarehouseBridge.missing_queries` 内联条件。真正执行的是后者，
前者只被同样无人调用的 `plan()` 使用，两份措辞与顺序都不同，漂移时不会被测试发现。

现在 `missing_queries` 直接调用 `plannable(query)`。可规划能力由
`PLANNABLE_CAPABILITIES` 显式声明，当前只有 `market_bars`（且要求日线、不复权）。
快照只有单时点行、身份检索没有日期、财务与个股活动尚未审计按日期存储行，
因此都不纳入；把名字加进常量而不做该审计，等于让规划器声称它无法证明的覆盖。

本次是结构收敛，可规划范围没有扩张。

## 可规划能力审计（2026-11-27）

上一轮收敛后遗留的问题是能否把 `financials`、`market_activity` 并入规划。审计结论是**不能只改常量**：

| 能力 | 存储路径 | 有 `find_gaps` | 可并入 |
| --- | --- | --- | --- |
| `market_bars` | `WarehouseBridge` + `Fact.business_date` | 是 | 已并入 |
| `financials` / `market_activity` | `SnapshotSeries` | 否 | 需先定义期间 gap 语义 |
| `market_snapshot` | 单时点行 | 不适用 | 区间 gap 无定义 |
| `search_assets` / `trading_calendar` | 无 dataset 行 | 不适用 | 无行可对比 |

`SnapshotSeries` 只在 `display` + `allow_stale` 且未超 TTL 时命中，严格研究请求一律回源，
从不调用 `find_gaps`，规划器因此拿不到缺口列表。

另有一处更窄的门：`DataHub._can_plan_wind_gaps` 要求 `source in {auto, wind}` 且
`asset_type == stock`，只有受信 wind 原始日线可推迟原 span 上限。即便放开前两处，这里仍会拒绝。

把 `financials` 纳入规划需要先定义"某报告期是否已入库"的判定（期间语义、可用时点、修订版本），
属于新设计，不是开关。本次只补注释与回归断言，未改行为。

该厂商用 `code: 20000` 表示成功，而通用 `response_rows` 只接受 `0/200`，改域后仍会被判为 `vendor_rejected`。修复只在 `providers_wscn.py` 内做封闭投影：校验私有成功码、`data.items` 列表、行 `id` 唯一与类型、必需字段及 `display_time`，异常统一收敛为 `external_wscn_schema_invalid`；不放宽其他来源的信封规则。`providers_external.fetch` 的业务分支按 `source_id` 分流到该投影，Broker、仓库、快照与调度拓扑不变。

真实公网实测 `lives` 取回 100 条、`articles` 取回 30 条，单次响应标记 `partial`；采集调度与常驻实例的定时任务未在本次重跑，登记状态继续保持 `code_integrated_not_live_verified`。完整证据见 [端点恢复报告](../.ai/reports/2026-11-26-wallstreetcn-endpoint-recovery.md)。

2026-11-27 九业务工具真实取数复核：天软中文名检索改走目录因子表一次批量解析（全市场5581只约1.8秒），`trading_calendar`展开为区间每日开休市判定，新增`index_data`仅取最新指数快照并复核代码身份。天软十大股东只取最新报告期前10名，历史期第11–13名不再使整表失败。`market_activity`未探测的Wind在`auto`下后移并在执行前短路，避免可用性检查启动Excel耗尽预算。akshare资金流SDK旁路失效系统代理、失败后回退同源guest端点；guest 15字段顺序按真实响应校正。均只证明所列参数的单次真实调用。

<!-- 2026-11-30 DataHub Phase 1 边界复核 -->
2026-11-30 DataHub Phase 1 仅在既有 Wind 七域业务目录中为 `financial_docs` 注册 `get_financial_news`（路由至既有 `search_news` → `cls` 财联社电报并补齐标准字段字典），并将 `broker.py` 既有路由白名单抽离为声明式常量；未改变既有存储、快照、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-canonical-phase1.md`。

<!-- 2026-11-30 DataHub Phase 4 & 5 边界复核 -->
2026-11-30 DataHub Phase 4 & 5 将 `ext_finance_mcp` 在 `market_bars` 优先级上调至免费源之前（priority=3），新增 `index_data` 的 `get_index_kline`（复用 `akshare` 指数日线），并在 `get_economic_series` 扩展接入 `us_sofr`/`us_tga`/`world_cpi`（复用 `ext_nyfed`/`ext_treasury`/`ext_worldbank`）；未改变既有存储、权限或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase4-5.md`。

## Phase 6 数据源

七域业务工具经 `external_data` 请求岗底斯 `gangtise_documents`、Golddata `stock-news` 和
Forex Factory `economic-calendar`。DataHub 留存上游响应、规范行及来源元数据。
单页公告与研报用供应商总数和下一页偏移量表示分页。日历记录源内首末事件日期，较宽日期窗的
快照标记为 `partial`。接口约束见[七域工具](research-web-business-tools.md#phase-6-文档与财经日历)。

## 2026-12-02 七域工具与统一路由收口

DataHub 业务目录已扩展至全 7 个 Wind 业务域共 52 个工具（20 项能力、72 个数据源），新增 `providers_intel.py`（`ext_golddata_intel` / `ext_wallstreetcn`）、`providers_event_sources.py`（`ext_official_schedule`）、`providers_fund.py`、`providers_bond.py` 与 `providers_analytics.py`，并将 `eastmoney_market` 与 `global_indices` 并入统一工具执行链。HTTP 接口新增 `GET /api/research/data/tools`、`GET /api/research/data/tools/{tool_name}`、`POST /api/research/data/tools/{tool_name}/execute` 及系统只读文件/导出入口 `GET /api/research/data/system/{scope_key}/*`；原 `app/research_web/intel_routes.py`（`/api/research/intel/*`）及旧 `/api/research/market/{refresh,quotes,quotes/export,indices/catalog,analysis,financial-calendar}` 取数路由已全部下线，仅保留 `GET /api/research/market` 作为只读采集器静默证人。前端统一经 `app/research_web/ui/datahub-client.mjs` 调用上述 `/api/research/data/*` 接口；无凭据或适配器未配置能力保持 fail-closed，不改变既有会话隔离、快照摘要校验与运行拓扑。

## WorkDisk 本地数据存储读取优先级（2026-12-02）

在 `DataHub._query`（仅 `BusinessQuery` 且 `refresh=False`）中，当实例注入或经 `RWB_LOCAL_DATA_READ_ENABLED=1` 开启 `LocalDataReader` 时，读取顺序为 `ResearchWarehouse` → `LocalDataReader` → 会话 Snapshot Cache → 上游 Live Provider。`DataHub` 默认不连接 WorkDisk，未开启或未挂载时保持 `None` 隔离。

`DataHub._local_store_read` 在采纳本地命中前强制执行 `_authorize_query(..., storage_read=True, system_scope=system_scope)` 与 `source_configuration_digest` 复验，并由 `LocalDataReader` 校验来源锁定、`cn_stock_daily_cny_share_v1` 语义（拒绝 `tinysoft` 与未核实单位）、`quality="strict"` 日期/缺口与新鲜度 TTL（行情 900s、资讯 60s），以及 `as_of` 的 PIT 条件（`historical_pit_verified == 1` 且 `available_at <= as_of`）。完整合同见 [WorkDisk 本地存储合同](research-web-local-data-store.md)。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：新增 `ext_gjresearch`（含实测可用的 `gjquant` 因子查询）与 10 个免密钥公开源适配器（`ext_sec_edgar`、`ext_earnings_transcripts`、`ext_fed_text`、`ext_global_commodity`、`ext_tech_industry`、`ext_polymarket`、`ext_ici_fund_flows`、`ext_trading_economics`、`ext_sw_crowding`、`ext_rss_feeds`），并接入 `finboard` 专题看板引擎的 `RwbDataHubProvider`。**

> **2026-12-04（ext_gjresearch 实盘校准）：providers_gjresearch.py 新增 capability_describe 动态 capability_version 缓存与重刷、data.table_detail 公开字段自动解析缓存、payload.result 解包及 321 表真实期货/宏观表名对齐，已于 macOS 本机实测验证。**

<!-- sync-note 2026-12-07: 连接器 63 工具文档与在线调试、69 个公开内置技能（含 6 产业 Agent 专属技能）、Inbound MCP 只读技能发现（list_skills/get_skill_guide）、工具路由优先级与进程内最近调用遥测、Harness 多视角组合、设置中心「历史归档」（#/settings/legacy）及自选分组管理接口已同步核对。 -->
<!-- sync-note 2026-12-08: 同步更新 DataHub Broker、Contracts、CJPY 资产适配器及 MCP 任务契约，支撑资产 F9/K 线偏好及情报中心多源只读聚合，既有凭据隔离与快照持久化契约保持不变。 -->


## 2026-12-11 市场盘前空行情最近有效交易日兜底

- `app/research_web/datahub/__init__.py` 新增盘前空行情识别（`_is_preopen_empty_market_quotes`）与最近有效交易日快照策略（`_apply_market_preopen_session_policy`），在盘前上游返回空价/零额时保留最近有效交易日数据并在开盘后自动切回实时行情，配套离线单测见 `tests/research_web/test_datahub_preopen_fallback.py`。
- **2026-12-11（知丘研报与图表增强 PR 2）**：`app/research_web/datahub/providers_zhiqiu.py` 扩展研报 PDF 预览、图表检索与机构观点详情字段映射，配套测试见 `tests/research_web/test_zhiqiu_provider.py` 与 `tests/research_web/test_opinions.py`。

<!-- sync-note 2026-12-11: 非主租户本机数据桥接离线导致所有已启用候选源不可调用时，`datahub/broker.py` 返回明确错误码 `local_data_bridge_offline`（503），不改变既有隔离与路由优先级契约。 -->

<!-- sync-note 2026-12-18-tushare-tavily-bocha: 新增纯 HTTP `providers_tushare.py`（`search_assets`、`trading_calendar`、`market_bars`、`financials` 及探活）与 `providers_web_search.py`（`bocha` 博查搜索与 `tavily` 接入 `search_web` 及探活），同步接入 `catalog.py`、`connections.py`、`connection_center.py`、`broker.py` 与 `providers.py`，零新增第三方依赖。 -->
<!-- sync-note 2026-12-19-mysql-spot-route: 修复 `providers.py` 中 `capability == "derivatives_data"` 路由截胡 `source == "mysql"` 的顺序缺陷（收窄为 `query.source != "mysql"`），确保 `XAUUSD` 显式指定 `mysql` 或由 `ext_global_commodity` 回退 `mysql` 时准确进入 `providers_quant_mysql.fetch`，不改变既有安全与目录契约。 -->
<!-- sync-note 2026-12-19-feishu-v6-datahub: 在既有 `global_indices` 与 `ext_official_schedule` 边界内扩展 `get_index_quote` 的 `global-extended-v1`（`STAR_ALL`/`HXC`）及 `FTSE_A50`/`USDCNH`（`fetch_sina_macro_quotes`）路由，并为 `get_economic_calendar` 增加 `scope="china_calendar"`（`cn_macro_lpr`/`cn_industry_summit`/`cn_ipo_schedule`）有界解析路由，保留冻结 `global-v1`/`OFFICIAL_SOURCES` 及 `providers.py:591` `XAUUSD`/`mysql` 路由不变。 -->

## 统一 PIT 研究湖多资产优先直读（2026-12-19）

`app/research_web/local_store/reader.py` 的 `LocalDataReader` 已扩展对 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3`（兼容 `RWB_PIT_LAKE_ROOT` 与 `RWB_RESEARCH_LAKE_ROOT`）的多资产只读直读：除 A 股/ETF/指数/交易日历/财报外，新增港股（`hk_stock`）、美股（`us_stock`）、国际商品（`XAUUSD`/`XAGUSD`/`BRENT`/`LMECU`/`WTI`/`COMEXGC`↔`GC.CMX`/`COMEXSI`/`COMEXHG`）、国内期货主连（`derivatives_data`）、可转债与债券（`bond_data`）以及场内 ETF 净值（`fund_data`），全部遵循既有 `_authorize_query` 与 `as_of` PIT 门禁；2026-12-20 补齐基于 `dim_assets.list_date` 与请求起止窗口的覆盖守卫（并对无独立 `trading_calendar` 的港美股避免将节假日误判为缺口），保障长区间 K 线直读命中且不截断。

## 单日数值的独立上游核验

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"核验在 DataHub 内复用授权单期读取、原件摘要和既有回执历史，不增加数据获取路径、表或对外工具。","diagrams":[]} -->

Host 使用 `datahub.corroboration.compare_daily(primary, reference, target_period=..., resolve=..., authorize=...)` 检查两份已授权的日频数据。两个读取器均由服务端绑定。`authorize(actor, scope, dataset)` 必须核实两边当前账号、共享和来源许可，包含比较所需的原件访问权。`resolve(actor, scope, dataset, period, version)` 必须从受信血缘记录返回该版本的 `Origin`，包含归一化的最终上游、可跨源比较的修订标识、实际采集时间和原件。上游别名、转载关系或修订依据不明时必须拒绝解析。请求参数、供应商品牌和默认来源不能代替血缘。

仅支持单份原件覆盖全组数值指标、同主体、相同数据集和目标日的精确比较。按两侧共同的当前截止时间读取，校验每项事实的原件摘要。缺证、同上游、相同原件、版本不同或复合行拒绝比较。`validate_daily(..., history=...)` 将比较结论登记到主数据版本的回执历史，独立一致时通过，冲突时写入拒绝并返回冲突指标。无法比较时不产生新结论，不撤销既有历史，调用方不得把本次失败当作通过。复验由 Host 发起，当前未接入生产血缘目录、调度或跨进程保存。

## 指定时点的企业与证券解析

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在 DataHub 域内对受信快照做只读时态解析，企业与证券按类型和稳定标识区分。未新增 HTTP 路由、持久层、外部数据源或跨域写入。","diagrams":[]} -->

内部 Python 入口 `app.research_web.datahub.subject_identity.resolve_subject` 接受 `Subject(kind, uid)` 或不分大小写的完整名称、别名、代码。企业与证券分别用 `company` 和 `security`，稳定 ID 不从代码或名称生成。传入的 `Identifier` 和 `Issuance` 各自携带 `Evidence`，记录来源、原始记录 ID、有效区间和可知时间。仅在 `valid_from <= at < valid_to` 且 `known_at <= at` 时可见，时间均需时区，结束时间可空。调用方提供按查询时点还原的可信版本，避免把事后修订覆盖到历史。

调用方必须按账号提供可信快照和逐条授权函数 `authorized(evidence)`，确认该时点身份目录覆盖后才传 `covered=True`。禁止从客户端接收这些参数。`matched` 仅表示唯一命中主体，`issuances` 仅列出两端有可见标识且关系证据也获准的发行事实，`related` 给出对端标识。空关系不证明没有发行关系。同名多主体或一券多发行人返回 `ambiguous`，不展开关系。`no_match` 仅表示授权可见范围内无命中。缺覆盖、无可见记录或权限读取失败时返回 `insufficient_evidence`。

合成示例见 `tests/research_web/test_datahub_catalog.py` 的 `TestSubjectIdentity`。本阶段仅提供解析函数，未接入生产主数据快照、自动供数或 Knowledge 路由。现有证券候选、名称相同、上市区间和研究假设均不能充当发行证据。

## 按事实版本读取验证回执

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"沿用 Host 认证上下文、MarketStore 授权读取和 DataHub 单期就绪查询。验证历史仅在进程内由服务端持有，未新增路由、持久化表或外部访问。","diagrams":[]} -->

在 `datahub.readiness_receipts` 中，Host 按认证上下文调用 `bind_readiness(actor=..., scope=..., dataset=..., service=..., authorize=..., receipts=history.read)`，通过返回对象的 `query(target_period=..., as_of=...)` 调用单期查询。Automation 可将此对象作为 `reader` 传给 `check_readiness`，同时注入 `datahub.readiness.query_readiness`。主体、配置、数据集、服务及回执都不得从任务参数绑定。`authorize(actor, scope, dataset)` 必须在每次调用时核对当前账号或共享权限、来源资格及配置，仅明确返回 `True` 才放行。绑定层在事实和回执读取前后核对授权。单期查询还在每次读取完成后调用 `reader.service.require_read_access(actor, scope)`，仅接受绑定主体与范围，再依次复核绑定授权、底层仓库读权限、绑定授权。任一层撤权即阻断，取消信号原样传递，无需重读事实。

`ReceiptHistory` 由 Host 可信验证器持有。验证器对实际核验的整组事实构造 `EvidenceKey` 并调用 `history.record(ReadinessEvidence(...))`。回执包含采集时间、原件引用、验证时间、验证引用、规则版本和明确的通过或拒绝结论。服务端在收到时记录 UTC 时间。其他受信读取器须按完整键返回 `tuple[RecordedValidation, ...]`，含截止时可见的完整历史。只接受采集时间不晚于验证时间、验证时间不晚于登记时间的记录。迟到回执不能补写过去的就绪状态。复验按登记时间选择，后续拒绝阻止放行，冲突或倒序验证拒绝使用。进程内登记发现时钟回退或历史冲突后，该键在本实例中停止提供回执，避免继续使用旧的通过结论。

历史按主体、来源与配置范围、数据集、目标日和事实版本隔离。进程重启后内存历史丢失，缺证保持阻断。当前没有生产验证器接入或跨进程存储。日历、入库、连接探测、复合行情行和模型提供的结论均不能充当验证凭证。

## 单条来源更正证据与可见性登记（R34）

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在 DataHub 域内新增只读更正核对与 Host 私有 SQLite 可见性登记模块，复用 MarketStoreService 授权读取与 UTC 时序比较，未新增路由、外部依赖或跨层写入。","diagrams":[]} -->

`app.research_web.datahub.correction_evidence` 提供 `SourceRecord`、`TrustedCorrection`、`CorrectionMatch` 与 `match_correction`，供 Host 按当前主体、受信更正台账和冻结引用记录核对单条来源更正影响（`matched`/`unrelated`/`unknown`），并以 UTC 统一比较记录时间、截止时间与版本时序，防止同本地时区 DST 回拨折叠造成提前可见。

`app.research_web.datahub.correction_registry` 提供 `CorrectionRegistry` 与 `VerifiedCorrection`，在 Host 传入的账号私有 SQLite 路径上登记更正事件摘要、首次可见 UTC 时间（取观测时刻与 `recorded_at` 较晚者）及永久撤回/冲突阻断状态；每次决策重读并复核权限与最新台账，`None` 一律视为未知，不替代报告整篇批准或外发授权。离线回归见 `tests/research_web/test_datahub_correction_evidence.py` 与 `tests/research_web/test_datahub_correction_registry.py`。

## 执行治理、存储分级、版本兼容与 12 资源调度（P3：R5 / R7 / R11 / R16 / R17）

`app.research_web.datahub.execution` 以严格懒初始化 SQLite（`__init__` 零文件系统 I/O）与 `app/research_web/datahub/execution_routes.py`（挂载 `/api/research/datahub/execution/*`，写操作统一接入 `X-Research-User-Action: ?1` + 64 KiB 限制）补齐五项执行治理能力：

- **R5 分级更新与限额内 AI 自动纳入（`tier_policy.py`）**：定义 S/A/B/C 四级策略与存储/调用配额上限；`propose_auto_enrollment` 仅在剩余存储、日调用与费用预算全部满足且具备存储许可时自动纳入，超额或需新授权时转入显式用户审批队列。
- **R7 声明式规格、L4+ 动态路由、退役门禁与防轮换成本优化（`routing_lifecycle.py`）**：校验声明式数据源/插件清单并拒绝明文凭据；仅 L4+ 健康能力自动入池，临时选源不改默认源；退役前强制核对下游依赖并要求用户确认；多连接成本优化严禁账号/凭据轮换规避限流（返回 403 `rotation_bypass_forbidden`）。
- **R11 工具双主版本与影响分析（`tool_versioning.py`）**：支持 `v1`/`v2` 主版本并行路由、弃用/日落元数据与下游报告/策略/工作流破坏性变更迁移清单生成。
- **R16 统一逻辑清单与 30/90/365 天存储预测（`version_manifest.py`）**：对账 SQLite、Catalog 与 DuckDB/Parquet 快照生成 SHA-256 逻辑清单并检出跨库漂移；线性/EWMA 预测触发阈值时自动发出 `auto_pause_low_tier` 暂停 B/C 而保护 S/A。
- **R17 跨域 DAG 规划、干跑预估、Singleflight 与 12 资源调度（`query_scheduler.py`）**：跨域拓扑 DAG 分波、零副作用干跑成本预估、按租户/权限隔离的并发单飞合并，以及 12 资源 `interactive > scheduled > backfill` 抗饥饿年龄提权与合同配额硬上限。回归见 `tests/research_web/test_p3_storage_sched_compat.py`。

## AI 自主数据源接入与维护引擎（R1 / R2 / R19）

`app/research_web/datahub/onboarding/` 提供自包含的 AI 自主数据源接入引擎（零新增依赖、零 `core.contracts.*` 顶层导入、严格惰性 SQLite 初始化）：

- `discovery_triage.py`：候选来源发现、能力查重增益与许可/费用/存储/再分发权利自动分诊（`auto_proceed` / `partial_pause_decision_queue` / `blocked`，严禁自动接纳付费、受限或未知许可源，合并重复待决事项）。
- `doc_mapping.py`：带精确出处（`doc_url`/`section`/`extracted_at`/`excerpt_hash`）的文档解析、外部文档提示注入中和、候选语义映射与金标样本等价性核验（含 100x/10000x 单位量级错配检测）。
- `admission.py` & `drift_monitor.py`：按 `reuse -> declarative_config -> adapter -> hot_pluggable_plugin` 规划最小实现层级，执行 L1–L4 分层准入门（通过 L4 立即参与适用场景自动选源且不设强制观察期，不改长期默认源），并持续监测结构破坏、缺失字段、空值/延迟/量级漂移。
- `workspace.py` & `onboarding_routes.py`：挂载于 `/api/research/datahub/onboarding/*` 的可断点恢复工作区，所有写操作强制 `X-Research-User-Action: ?1` 与 `<= 64 KiB` 限制；晋升长期默认源须显式用户批准（含审批人与理由），未经批准或自动晋升一律返回 `403`/`409`。回归见 `tests/research_web/test_p3_ai_onboarding.py`。

## 数据字典、语义主数据、许可与质量治理引擎（R4.2 / R6.2 / R14 / R15 / R18）

`app.research_web.datahub.governance` 子包提供四组纯标准库、严格惰性 SQLite 初始化（`__init__` 零文件系统 I/O）的数据治理能力，并通过 `app/research_web/datahub/governance_routes.py` 挂载至 `/api/research/datahub/governance/*`（全部写接口强制校验 `X-Research-User-Action: ?1` 与 `<= 64 KiB` 请求体上限）：

1. **存储许可策略表与自动写回分类（R4.2，`storage_license.py`）**：按供应商/接口粒度维护 `storage_class`（`persist_allowed` / `cache_ttl_only` / `pass_through_only` / `prohibited`）、`redistribution_scope`、`max_retention_days` 与 `license_basis`；`evaluate_write_back` 对未知许可或禁止存储严格 fail-closed 拒绝写盘。
2. **全局标准数据字典与 L0–L5 来源成熟度状态机（R14，`data_dictionary.py`）**：覆盖 `equities`、`financials`、`macro`、`bonds`、`funds`、`announcements`、`events` 七大域标准字段定义及非等价警示；`SourceMaturityStateMachine` 强制 `L0 (candidate) -> L1 (parsed) -> L2 (contract_tested) -> L3 (shadow_verified) -> L4 (admitted) -> L5 (production_default)` 逐级门禁，禁止跳级，L4 即开放适用场景自动选源，L5 须已达 L4 且具备明确用户批准。
3. **研究对象主数据、跨源可逆语义映射、多市场日历核验与 NL 歧义披露（R15，`semantic_master.py`）**：`SubjectIdentityRegistry` 维护 `subject_identity` 惰性 SQLite 表，跨 Wind/Tushare/AKShare/Tinysoft/OpenBB 别名与更名/退市历史解析规范 ID；`SemanticMappingRegistry` 提供带可逆血缘公式的单位/量纲/币种换算并拒绝相似不等价替换；`TradingCalendarVerifier` 支持 A 股/北交所、港股半日市与台风停市、美股夏令时及中国商品期货夜盘 `T+1` 交易日归属；`NLAmbiguityResolver` 对复权、净利润口径、合并/母公司与周期歧义输出强制显式披露并隔离单用户长期偏好。
4. **10 维场景质量评分、异常与错误分离及全市场缺口分级修复（R6.2 / R18，`quality_engine.py`）**：`ScenarioQualityScorer` 支持 `intraday_monitor`、`backtest_pit`、`weekly_report`、`fundamental_model` 四类加权场景预设与硬门槛拦截（区分 `verified`/`unverified`/`gate_failed`/`low_quality`）；`AnomalyErrorClassifier` 将 20%/30% 涨跌停与停牌归类为 `market_anomaly` 并保护原值，将负成交量与 `high < low` 等归类为 `data_error`；`GapReconciliationEngine` 按理论/授权/实际三层覆盖与原始分区对账识别目录漏登与北交所 4 日缺口，按 `tier1_idempotent_retry -> tier2_fallback_source -> tier3_manual_escalation` 分级闭环且严禁伪造合成价格。

离线与 HTTP 回归见 `tests/research_web/test_p3_dict_semantic_quality.py`。

## 声明式工具契约策略与 RSI 自进化闭环（2026-12-27）

- **声明式契约真相源（`app/research_web/datahub/contract_policy.py`）**：将 48 个 DataHub 业务工具的参数归一化、视图/数据源切换规则、结构化 `ContractViolationError` 纠偏错误、精简 Schema、0.35× 阈值目录压缩（`build_compact_catalog`）与 MCP `initialize` 指令统一收敛至 DataHub 内单一模块，同时保持 `task_contracts.py` 内部严格契约不变；`fingpt_harness/mcp_bridge.py` 与 `mcp_facade/harness.py` 共享同一套契约逻辑。矩阵回归见 `tests/research_web/test_datahub_contract_policy_matrix.py`。
- **工具契约 RSI 自进化引擎（`app/research_web/datahub/rsi/` + `rsi_routes.py`）**：严格惰性 SQLite（`__init__` 零文件系统 I/O、WAL 模式、遥测滚动留存上限 5,000 条、密钥脱敏）实现「观测遥测 → 确定性摩擦聚类提案 → 沙箱回放验证门禁 → 运行态 Overlay 热更新与一键回滚」四段闭环。低风险提案（安全别名、MCP 指令增补、降级提示）经沙箱零冲突/零回归验证后可自动生效；中/高风险提案（忽略冗余字段、跨市场/源路由建议）强制经 `/api/research/datahub/rsi/*`（`X-Research-User-Action: ?1` + `<= 64 KiB`）人工确认生效，全部生效规则支持一键回滚。回归见 `tests/research_web/test_datahub_rsi.py` 与 `tests/research_web/test_datahub_rsi_routes.py`。

## Broker 自动路由与 WorkDisk 本地湖优先命中修正（2026-12-30）

- **国内指数 K 线与 A 股财务指标自动选源（`app/research_web/datahub/broker.py`）**：`source="auto"` 下，(1) `market_bars` 在 `asset_type == "index"` 时跳过 `tinysoft`（记 `data_not_equivalent` 并启用 `reviewed_cn_index_bars` 故障切换），确保 `000300.SH` 等国内指数在已配置天软时仍优先走 `akshare` 正常返回行情（显式 `source="tinysoft"` 不受影响）；(2) `financials` 在 `statements` 非严格 `submissions`/`companyfacts` 时跳过 `ext_sec_edgar`（记 `data_not_equivalent`），避免 A 股 `get_stock_financials(dataset="indicators")` 误路由至美股 SEC EDGAR 触发 `sec_cik_invalid`（显式 `source="ext_sec_edgar"` 不受影响）。
- **WorkDisk 本地湖长区间/多源拼接放行（`providers_baostock.py`、`broker.py`、`datahub/__init__.py`）**：`providers_baostock.validate_supported_query(query, storage_read=...)` 在纯本地磁盘只读（`storage_read=True`）时豁免实时拉取的 `>1464` 天跨度上限并放行国内指数血缘（`000/93/399/899`），同时保持联网查询（`storage_read=False`）100% 严格不变；`DataHub._local_store_read` 允许来自多源血缘（如 `['akshare', 'baostock']`）的本地命中执行增量缺口拼接（`_stitch_local_gaps`），并完整保留与复核所有贡献源的 `local_store_sources`/`local_source_digests`。回归见 `tests/research_web/test_datahub_broker.py`、`tests/research_web/test_datahub_baostock.py` 与 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`。
- **中证全收益/价格指数（`.CSI`）、申万一级行业指数（`801xxx.SI`）与北证指数（`899xxx.BJ`）打通及 WorkDisk 落库同步（`task_contracts.py`、`providers_akshare.py`、`local_store/reader.py`、`daily_equity_sync.py`，2026-12-30）**：(1) 扩展 `_CN_INDEX_PATTERN` 与 `_CN_INDEX_QUOTE_PATTERN` 支持 `(?:000xxx|93xxxx|[HN]xxxxx).CSI`（如 `H00922.CSI` 中证红利全收益、`H00300.CSI` 沪深 300 全收益、`932000.CSI` 中证 2000）、`801xxx.SI`（31 个申万一级行业指数）及 `899xxx.BJ`（北证 50 快照）；(2) `providers_akshare.py` 对 `.CSI` 指数直连中证官方接口 `ak.stock_zh_index_hist_csindex`（并将 `成交金额` 亿元规范换算为 CNY 元、保留 `pe_ttm` 滚动市盈率与 `NaN`→`None` 严格空值，同时作为 `000/93xxxx.SH` 故障兜底），并对 `801xxx.SI` 仅在 `storage_read=True` 放行 WorkDisk 本地湖读穿；(3) `daily_equity_sync.py` 新增 `sync_csi_official_indices_incremental` 覆盖 12 只核心中证全收益与宽基指数（`source="akshare_csindex"`，接入每日盘后自动增量并完成 WorkDisk 全历史回补），`LocalDataReader` 登记 `akshare_csindex -> akshare` 血统映射并对同口径价格指数支持 `.SH`↔`.CSI` 湖内检索（严禁将 `H/N` 全收益指数与价格指数交叉别名）。回归见 `tests/research_web/test_datahub_akshare_semantics.py` 与 `tests/research_web/test_local_store_integration.py`。
- **全市场指数体系（中证/国证/恒生简体中文/华证/全球大盘/中债收益率曲线）全量落库与每日增量（`task_contracts.py`、`providers_akshare.py`、`local_store/reader.py`、`research_engine/ingest/index_universe_sync.py`，2026-12-30）**：(1) 扩展 `.CSI`（增补 `95xxxx`/`Lxxxxx`）、`.CNI`（接入免密钥 `ak.index_hist_cni`）与 `.SSI`（`storage_read=True` 本地湖读穿）指数契约；(2) `LocalDataReader` 补齐 `akshare_cni`、`csindex_daily_snapshot`、`cnindex_daily_snapshot`、`huazheng_daily_snapshot`、`sina_global_index_daily`、`akshare_bond_china_yield` 血缘映射；(3) 新增 `research_engine/ingest/index_universe_sync.py` 接入中证（~3,035）+ 国证（~1,483）+ 华证（~714）+ 恒生简体中文（~776）全量名录与每日盘后快照、31 只扩展中证全收益、中债收益率曲线（3M–30Y）及盘前全球 17 指数同步，并提供中证/国证全历史断点续传回补入口。回归见 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`、`tests/research_web/test_datahub_akshare_semantics.py` 与 `tests/research_web/test_local_store_integration.py`。
- **Wave 1 批量湖读穿、状态 TTL 缓存与共享辅助抽取（`local_store/unified_lake_reader.py`、`datahub/{local_readthrough_mixin,probe_mixin,market_session_mixin,weekly_report_mixin,provider_http,host_protocol}.py`，2026-12-31）**：(1) `UnifiedLakeReader` 新增批量 K 线/覆盖摘要与缓存读写路径，`local_readthrough_mixin.py` 接入批量湖读穿以降低多标的查询延迟；(2) `probe_mixin.py`、`market_session_mixin.py` 与 `weekly_report_mixin.py` 引入有界状态 TTL 缓存与覆盖摘要复用；(3) 抽离共享 HTTP 传输辅助 `provider_http.py` 与宿主协议类型 `host_protocol.py`，不改变对外 DataHub 路由或提供方契约。回归见 `tests/research_web/test_datahub.py` 与 `tests/research_web/test_v2_lake_dq_and_readthrough.py`。
- **Wave 2 契约域拆分、统一 HTTP/协议桥、iFinD 归位与只读预览/注册表（`datahub/{contract_domains/,bridge_protocol.py,ifind_client/,routes.py}`、`local_store/{routes.py,unified_lake_reader.py}`，2026-12-31）**：(1) 将 `task_contracts.py` 按领域拆入 `datahub/contract_domains/{common,equities,funds_indices_bonds,docs_and_macro,analytics_alt_quant}.py`，并保留原模块重导出；(2) 统一 `providers_global_indices.py`/`providers_public_phase2.py` HTTP 调用封装，抽离 `bridge_protocol.py`，并将 iFinD HTTP 客户端迁入 `datahub/ifind_client/`；(3) 新增只读 `GET /api/research/data/registry`（资产注册表 SSOT 摘要）与 `GET /api/research/data/local-store/datasets/{dataset_id}/preview`（`1..20` 行受限白名单预览）以及 `dim_assets` 搜索缓存。回归见 `tests/research_web/test_datahub.py`、`tests/research_web/test_mcp_task_contracts.py`、`tests/research_web/test_connection_center.py` 与 `tests/research_web/test_v2_lake_dq_and_readthrough.py`。
- **Wave 3 湖读与入湖拆分、Top-5 Provider 统一 HTTP 池与 Wind/知丘归位（`local_store/{lake_reader/,ingest_parts/}`、`datahub/{provider_http,wind_client/,zhiqiu_client/}`，2026-12-31）**：(1) 拆分 `lake_reader/` 与 `ingest_parts/`，接入 DuckDB 查询加速、元数据 single-flight 缓存与增量 Parquet 导出（含 WAL checkpoint 内容签名校验）；(2) Top-5 HTTP DataHub Provider 迁移至统一 `provider_http`、`bridge_protocol` 接线与事件循环安全 `AsyncClient` 复用池；(3) Wind 与知丘客户端正式迁入 `datahub/{wind_client,zhiqiu_client}/`，清零 `web_data_layer_ratchet`（`0/0`）。
- **全资产本地湖盘中/尾部缺口保全、多别名按日去重与 `.SH/.SZ` 官方指数兜底（`local_store/{unified_lake_reader.py,lake_reader/}`、`datahub/{local_readthrough_mixin.py,__init__.py,providers_akshare.py}`，2026-12-31）**：(1) `DataHub._local_store_read` 与 `DataHub._query` 在 `query.as_of is None` 且非 `refresh=True` 场景下，当日未收盘单日尾部缺口补数未返回行时立即保全并返回已有本地湖历史行（附中文时效说明），多日尾部缺口或仅本地湖标的（如 `801010.SI`）在上游不可用/返回空时亦以本地湖授权行兜底，不再丢弃历史记录返回空图；(2) `UnifiedLakeReader` / `lake_reader` 在 `_lake_plan_bars_daily`、`read_bars_batch` 及 `bond_data`/`fund_data` 多候选别名查询中按 `trade_date` 严格去重并优先采用精确匹配 `symbol == asset`，补齐 `399xxx.SZ ↔ 399xxx.CNI` 与 `GC.CMX ↔ COMEXGC` 等价映射（严禁与 `H`/`N` 全收益交叉），同时将 `global_index` 正确路由至 US/HK 日历口径避免将海外节假日误判为 A 股缺口；(3) `providers_akshare.py` 对指数先按 `[start_date, end_date]` 切片再判断是否为空，并在新浪/东财返回空或陈旧切片时对全部 `000xxx.SH`/`93xxxx.SH` 兜底中证官网接口、对全部 `399xxx.SZ` 兜底国证官网接口且保留请求 `asset` 标签。回归见 `tests/research_web/test_v2_lake_dq_and_readthrough.py` 与 `tests/research_web/test_datahub.py`。
- **Wave 4 余下 Provider 迁移、滑动熔断器、FinOps 统计与湖缓存防雪崩（`datahub/{reliability,providers_*}.py`、`local_store/lake_reader/{cache,helpers}.py`，2026-12-31）**：(1) 余下直接 HTTP Provider 统一迁入 `provider_http`，引入滑动窗口熔断器与 FinOps 命中率追踪，并清零 `datahub`/`research_engine/ops` mypy 错误；(2) `lake_reader` 接入 TTL 抖动、负缓存与慢查询日志，防止并发穿透与热点抖动。
- **本地湖 `dim_assets` 内存索引接入全量拼音首字母检索（`local_store/lake_reader/status_and_preview.py`，2026-12-31）**：`load_dim_assets_search_index` 加载时一次性预计算全量 GB2312 二级字/GBK 拼音首字母与多音字变体前缀索引，`search_lake_assets_cached` 支持 `tftx`/`lzlj`/`szny`/`zzhlqsy` 等 `<1ms` 拼音首字母命中；回归见 `tests/research_web/test_asset_directory.py` 与 `tests/research_web/test_v2_lake_dq_and_readthrough.py`。

> **2026-12-31 Swarm Wave 5 数据湖存储拆解、DuckDB 加速、可靠性观测与在线热备**：(1) 将 `local_store/storage.py` 拆入 `storage_parts/`（主入口降至 345L），`lake_store.py` 拆入 `lake_store_parts/`（保持零 pydantic）；(2) 扩展 6 表零 `SCAN` 复合索引与 DuckDB 2.0.1 Parquet F9/筛选查询等价加速，新增 `GET /api/research/data/reliability`、`?format=columnar` 预览与 `scripts/lake_hot_backup.py` 在线热备 CLI。

> **2026-12-31 Swarm Wave 6 Provider 拆解、Singleflight 防雪崩缓存、湖质量/慢查询与预压缩交付**：(1) 将 `providers_akshare.py`（471L）与 `providers_zhiqiu.py`（248L）分别拆入 `akshare_parts/` 与 `zhiqiu_parts/`（0 反向导入）；(2) 新增 `datahub/cache_guard.py` 单飞防缓存雪崩守卫、`local_store/quality_and_slowlog.py`（纯 stdlib/零 pydantic 质量审计与慢查询日志）及 `static_delivery.py` 预压缩静态交付，保持既有 DataHub 拓扑与凭据隔离边界不变。
