# Research Workbench 架构总览

## 研究实验与报告交接

Analytics 管理内置指标版本和单位，策略按主体与空间锁定实验。报告在读取和写入时核验实验及冻结样本，草稿继续走既有审核。主租户通过网关的回环接口复核原会话和既有观察池执行，网关在返回交接正文前再次检查主管理员权限。账号观测沿用只读授权。详见[接口清单](architecture/research-web/04-api.md)。

## 跟踪异常、情报主张与日程证据

[管理中心](research-web-system-impact.md)由网关读取已运行的个人租户。租户在当前跟踪定义及授权范围内筛选快照，网关复核会话和角色后仅投影获准字段。管理员的技术诊断独立加载。

[主张写入](../app/research_web/logic/discovery-claims.md)沿用当前账号写锁，先提交 Logic SQLite，再关联 Discovery 待办。两步之间中断时，原请求通过权限和版本复核后可补写关联。[日程](research-web-datahub.md)按来源区分采集与解析时间，两者均不能证明事实已发布。

## 策略模块四席位重构 Phase 1A/2/3（2026-12-22）

策略模块重构为「宏观与配置（`#/simulation/macro`）/ 框架与轮动（`#/simulation/cockpit`）/ 持仓与风控（`#/simulation/journal`）/ ETF 组合模拟（`#/simulation/etf`）」四席位并由独立控制器 `strategy-hub.mjs` 驱动，彻底与 `MarketWorkspace` / `market-hub.mjs` 解耦；旧版工程 JSON 纸面回测迁至 `#/simulation/etf-legacy` 并与 `strategies`/`events`/`scores` 共同归档至「设置 → 旧版存档」保持深链直达兼容。后端 `app/research_web/pit_cockpit_routes.py` 严守纯标准库只读 `sqlite3 (mode=ro)` 与零 `research_engine` 导入边界：Phase 1A 新增 `/patterns`、`/vetoes`、`/veto-check` 并无损增强 `/overview`、`/industries` 与 `/journal`；Phase 2 新增 `/etf-universe` 与 `POST /etf-backtest`；Phase 3 无损扩展 `POST /etf-backtest` 支持严格 T-1 零前视五态土壤动态择时（`regime_dynamic`）与 `/etf-universe` `adj_qfq` 识别，新增 `GET /alerts`、`POST /alerts/push`（强制 `X-Research-User-Action: ?1`，复用既有 `DeliveryChannelStore`/`DeliveryTransport` 且零密钥泄露）与 `POST /handoff/report-draft`（HTTP 201，打通策略→研报周报草稿流转），并配套纯标准库 `scripts/backfill_qdii_etf_adjustments.py`（APFS UUID + `.lake.lock`）完成 `513100.SH`/`513500.SH`/`159941.SZ` 2022 拆股复权因子回填，零新增进程、数据库表或第三方依赖。

## Logic OS 逻辑底座与全站导航归位（2026-12-21）

新增独立域包 `app/research_web/logic/`，按账号落盘 `<account_store_root>/logic/logic.sqlite3`（WAL、`RLock` + `fcntl.flock`、`revision` 乐观锁），维护 `logic_themes`/`logic_entities`/`logic_claims`/`logic_intake_batches`/`logic_source_credits`/`logic_event_windows` 及 Phase 2 新增的 `logic_radar_snapshots`/`logic_journal_links` 共八表；零 `research_engine` 导入、零新增第三方依赖（`.pptx`/`.zip` 由标准库解析并设路径穿越与 zip-bomb 防护），通过只读 `sqlite3 (mode=ro)` + APFS UUID 校验读穿 WorkDisk PIT 湖并在缺盘时优雅降级 DataHub 或 `L0_UNVERIFIED`。全部 `/api/research/logic/*` 写接口强制核验 `X-Research-User-Action: ?1`。无损承接原 11 框架与 `dossiers` 幂等迁移；资产页 `GET /api/research/assets/pit-insights` 经 `enrich_pit_insights` 填满 `wiki_era_slot` 并与 `StockResonancePanel` 双向同步七维主观修订。Phase 2 新增 `radar_engine.py`（盘面异动/词频突变/海外锚/观察池双触发四源共识迁移雷达）与 `attribution_engine.py`（单点丰富 `GET /api/research/pit-cockpit/journal` 逻辑告警与 Beta/Alpha 归因并反哺 `logic_source_credits`），并打通情报→逻辑投料、逻辑→研报草稿（`POST /api/research/logic/handoff/report-draft`）与反向关联研报闭环。前端全站导航归位为市场 3 项、逻辑 3 项（今日裁决/四源雷达/主线图谱/标的库 + 投料拆解抽屉）、策略 6 项（`#/simulation/cockpit` 与 `#/simulation/macro` 无损迁入，旧链经 `replaceState` 无感重定向），并向后兼容扩展 `rwb:harness-open` 买方投委会预设。

## 资产页严格分类与商品/期货/可转债取数协议（2026-12-19）

资产页五大类目按机构投研口径严格收口：全部 ETF（含商品 ETF、债券 ETF）统一留在「基金」页签，「商品」与「债券」移除 ETF 占位，过期 2025 期货合约全面改为不退市主力连续标识（`AU0`..`TS0`）。DataHub 在既有 `ext_global_commodity`、`ext_gjresearch` 与 `mysql` 边界内新增 `gjresearch_derivatives.py` 索引化协议（覆盖上金所现货、商品/股指/国债期货主连及在市可转债日线/档案），并由 `providers_public_phase2.py` 免密钥接入 8 项国际贵金属/大宗商品现货实时报价与日 K（`XAUUSD` 支持回退 `goldtiming.gold`），不新增进程、数据库或第三方依赖。详见[数据源清单](DATA_SOURCES.md)。

## 港美资产目录与数据边界（2026-12-17）

`asset_global_directory.py` 合并境内目录、按账号隔离的国金证券资料、固定指数与恒生及 Nasdaq 公开目录。官方目录只提供身份。DataHub 分别校验行情、财报与成分的权限、代码映射和日期，目录命中不授予数据权限。港美股票日线自动选源限国金与腾讯，美股显式 Nasdaq 或 Cboe 请求经 OpenBB。指数成分复用国金只读查询，缺少权重或时点数据时拒绝替代。详见[数据源清单](DATA_SOURCES.md)与[指数核对](overseas-indices.md)。

## 历史研究回放

指挥舱和入站 MCP 从本人获准的研究库取数。报告与离线因子在 `core` 共享财报时点筛选和归母 ROE 计算，Web 安装包无需加载离线引擎。选取修订、区分披露和接收、重新核对观点的边界见[历史研究回放](research-web-history-replay.md)。

## 多用户个股估值试点

普通账户在登录网关读取获准存量，或主动请求本人的在线助手。共享与个人估值分别由服务端限时授权，默认均关闭。个人估值要求当前账户、令牌记录与原授权实例一致，助手调用厂商前需向网关确认一次。个人估值通过既有长轮询桥返回发起请求，绕开租户 DataHub 的观察、入仓与冻结快照链路。主账户和单机仍用原资产研究入口。此例外仅限[两条估值接口](architecture/research-web/04-api.md#多用户个股估值)，不改变其他数据桥查询的保存规则。

> **2026-12-14 V3 Wave 2 · Track V3-B（多宽基防抖土壤、真 CNE6 百级因子货架、Decay↔Meta 闭环与高弹性右侧主升浪双档常胜框架 V3）**：在既有 `research_engine/` 离线实证引擎与纯标准库只读桥接边界内完成 5 项量化与框架升级：① `features/market_regime_and_fan.py` 落地 4 宽基（沪深300/中证500/中证1000/创业板指）+ 广度 + 赚钱效应 + 严格因果 3 日滞回五态土壤模型与真实 `bond_daily_raw` ERP；② `quant/{factor_catalog_v3,factor_engine,paper_reproduction}.py` 扩展至 160 候选因子、真实 Barra `cne6_risk_daily` 时序归因、华源 4,894 篇论文批量主题分诊（实证过关 51 项上架 `quant_factor_catalog`，109 项诚实入避坑库）及原生 LightGBM/sklearn Ridge 滚动多因子模型（动态 embargo `ceil((h+1)/step)` + 无三方包 NumPy 降级）；③ `ops/decay_monitor.py` 与 `frameworks/meta_scheduler.py` 落地权益进攻/债金防御分类衰减阈值与强制 0 矛盾闭环调度；④ `frameworks/strategy_miner.py` 扩充 6 套高弹性右侧主升浪框架（`fw_23..fw_28`，接入真实 `bond_daily_raw` 债金盾）并落地进攻主档 `right_side_high_beta` 与稳健对照档 `steady_balanced` 双档调度，仅对 `app/research_web/pit_cockpit_routes.py` 与 `app/research_web/mcp_facade/pit_research_bridge.py` 做纯标准库只读字段/五态标签向后兼容适配；⑤ `reporting/build_manuals.py` 刷新 5 册手册与交互式仪表盘 V3。本轮未新增 Web 服务端进程、HTTP 路由、常驻服务变更或 `requirements/web.lock` 依赖，详见 [V3 Track B 验收报告](../.ai/reports/2026-12-14-v3-track-b-alpha-rightside.md)。

> **2026-12-13 Wave 3 · Track D（M5 日频多因子货架/动态常胜框架/31 行业百级原子 Skill/手册 V2 + M6 分频自动运维与衰减治理）**：在既有 `research_engine/` 与 `app/research_web/` 边界内新增日周频多因子评测与纯 NumPy/SciPy 滚动截面合成引擎（`research_engine/quant/factor_engine.py`，含 DuckDB 10 核全市场 5,582 股 × 579 周 205.9 万行截面评测、SW1/市值/风格中性化、带空仓阴影净值与可选包优雅降级）、六步金工论文复现流水线（`research_engine/quant/paper_reproduction.py`，衔接 `app/research_web/quant_audit/gate.py` R1–R10 独立 OOS 单次释放门禁，通过 5 项上架 `quant_factor_catalog`，失效 7 项入 WorkDisk `06-methodology/quant-papers/` 避坑库，华源 MySQL `quant_paper` 商业全量诚实标 `MANUAL_REQUIRED`）；落地 22 套跨流派框架挖掘器与强制空仓 Kill-Switch 消融（`research_engine/frameworks/strategy_miner.py`，优胜劣汰入选 9 套精品常胜框架配齐四维说明书）及顶层 Meta-Regime 动态框架调度器（`research_engine/frameworks/meta_scheduler.py`，通过纯标准库 `pit_research_bridge.py` 接入 `/api/research/assets/pit-insights` 与 `/mcp/harness` 新增只读 `rwb_pit_dynamic_frameworks`/`rwb_pit_quant_factors`）；落地组合级风险预算器（`research_engine/backtest/risk_budget.py`）与个人交易复盘账本（`research_engine/backtest/trade_journal.py`）；交付 31 个申万一级行业周期说明书与 57 项原子 Skill（含 31 行业 + 国金 PPTX S09–S12 四大报告 + 补齐 F5 全部 15 单指标 + 10 项形态/量化/宏观专题，内置能力包 `122 → 179` 含 `143` 项公开原子 Skill，严守单 Agent `<= 3` 项 Skill 路由覆盖全 31 行业）、22 本经典投研著作 PIT 蒸馏与 5 册手册/交互式仪表盘 V2；并实现 Mac mini L0/L1/L2 分频运维调度器（`scripts/pit_lake_schedule.py` + `deploy/launchd/` 模板，严禁未二次授权安装至 `~/Library/LaunchAgents/`）与策略衰减监控/每周配置简报（`research_engine/ops/decay_monitor.py`，外部推送保持 `MANUAL_REQUIRED`）。本轮未新增 Web 服务端进程、HTTP 写路由、常驻服务变更或 `requirements/web.lock` 依赖，详见 [Track D 验收报告](../.ai/reports/2026-12-13-v2-track-d-m5-m6.md)。

> **2026-12-13 Track C Phase C2（统一仓全面改接、国金四大报告透明重写、活图表升级、Excel 底稿模板库与小红书 PIT 打假红黑榜）**：在既有 `app/research_web/{research_skills,finboard,frameworks,framework_evolution,model_updater,quant_audit}/` 与 `research_engine/knowledge/` 边界内新增只读统一仓适配层 `unified_store_adapter.py`，将 9 个既有骨架模块全面改读 Option-A 本地标准仓（动态复权与严格 PIT 截断）及 `research-wiki` V2；透明重写国金 PPTX S09–S12 四大高频分析报告引擎（`report_skills.py`，保留 `CAPABILITY_REGISTRATION_MANIFEST` 供合流后统一挂接）；落地本机热文件夹 + 微信/飞书 Bot 只读摄入管道（`intake_pipeline.py`，外部 Bot 凭据诚实标 `MANUAL_REQUIRED`）；实现面向 837 份 `P0_deep_framework` 研报的 L0 零 Token 图表四要素解构器（`chart_spec_extractor.py`，默认锁控 L2 预算上限）与驱动 `frameworks/` + `finboard/` 自动刷新数据的活图表引擎（`frameworks/live_charts.py`，遵循 `UI_STANDARDS.md` Token 并保持既有 11 项静态资产 SHA-256 契约不变）；沉淀 4 套标准投研 Excel 底稿模板（`templates/excel_models/`，`model_updater/templates.py`）支持公式配平审计、`ExcelRelayClient(refresh_wind=True)` 与 1-Hop 回写知识库；完成小红书 157 博主 / 3,238 帖 / 3,535 claims 的 `published_raw` 补解析、无日期隔离、20 个 `crawl_gap` 月标定与 PIT 打假红黑榜（`xhs_auditor.py`，落盘 WorkDisk `06-methodology/xhs-audit/`）。本轮未新增 Web 服务端进程、HTTP 路由、宿主机数据库或第三方依赖。

> **2026-12-13 A 股 PIT 研究湖 V2（Track A-P2 / M3）全市场四维数据补全、商业源受管适配器与排雷门**：在既有 WorkDisk Option-A 统一湖与 `research_engine/` 离线引擎内新增全市场 PIT 财报/业绩预告/分红断点续传（`backfill_financials_pit.py`，BaoStock 限流自动降级东财批量 PIT，覆盖 5,584/5,584 股含北交 358 股）、全市场股东户数与十大流通股东机构打标（`backfill_holders_pit.py`，覆盖 5,570 股，自动识别国家队/社保养老/北向/公募/险资 QFII）、受管商业源适配器（`rwb_commercial_adapter.py`，仅经 `/mcp/harness` 与用户只读 PAT 接入，严禁绕过 OS Keychain，无 PAT 严格 fail-closed 标 `MANUAL_REQUIRED` 与早年 `证据缺失`）、112 条带官方发布滞后的宏观流动性/抽血/产业高频现货入湖（`backfill_macro_industry_pit.py`，全库过 `DQ5_MACRO_LAG`）、全市场排雷一票否决门（`veto_gate.py`，`veto_flags_daily` 五大硬红线强制 0 仓位）及四维联合归因 2.0 + 重大事件轴 + 同赛道业绩上修分化定量判别树（`attribution_v2.py`）。全部写入受 WorkDisk APFS UUID 与 POSIX 文件锁保护并原子刷新 Parquet/DuckDB，保持线上 `8088` 只读兼容视图零中断，未新增 Web 服务端进程、HTTP 路由或 `requirements/web.lock` 依赖，详见 [M3 验收报告](../.ai/reports/2026-12-13-v2-track-a-m3.md)。

> **2026-12-13 Track B（M2 · 17 项实证 Skill 能力中心接线、Specialist 多 Agent 路由与 F9 7 维共振联动）**：将 `app/research_web/skills/empirical-institute/` 全部 17 项严格 PIT 实证 Skill 正式注册至 `capabilities/institute.py`（映射至既有 13 组 `macro/strategy/quant/tech/energy_materials/consumer/common`）与 `capabilities/seeds.py`（内置能力总数 `105 → 122`，含 `108` 项 Skill），同步更新 `docs/manual/skill-reference.md`、`docs/manual/api-reference.json` 及文档中心 `outputs/research-web-architecture/reference-skills-*.html`；在 `chief-orchestrator-three-horizon-verdict` 及 `institute.py::resolve_specialist_committee` 落地「问题 → 领域路由矩阵」（仅唤醒 1 个行业专员 + 4 个微观专员 + 宏观/策略/总控风控席，单 Agent `<= 3` 项 Skill，严禁全量塞入单 AI）；在 `mcp_facade/pit_research_bridge.py` 与 `GET /api/research/assets/pit-insights` 增加透明 PIT 7 维量化分值（`seven_dim_resonance`）、右脑 `research-wiki` Era 逻辑预留插槽（`wiki_era_slot`）与投委会路由建议，并与 `StockResonancePanel.tsx` / `asset-f9-view.mjs` 打通自动灌数联动（零新增 UI Token 裸值债）；新增只读脱敏联调工具 `scripts/verify_mcp_harness_pit_e2e.py`（缺 PAT 严格 `MANUAL_REQUIRED`，不绕过 OS Keychain）。本轮未新增常驻服务、运行节点、HTTP 写路由或依赖锁条目。

> **2026-12-13 Track C Phase C1（`research-wiki` 防雪崩图谱内核与本地 L0 研报摄入）**：在既有 `app/research_web/llm_wiki/` 与 `app/research_web/research_skills/` 边界内升级 V2 知识图谱内核（2 层浅目录 `00-intake/`–`06-methodology/`、稳定 `node_id` + YAML 多维分类、双区 Era 链与 `Regime_Shift` 自动快照、严格 1-Hop 单跳写入 + 周度单向 DAG 汇总及 `wiki_index.sqlite` 关系边 + FTS5 双轨检索），并新增本地零云端 `mineru_pdf_intake.py`（含高密度矢量跳过与单页超时降级）、跨平台 `meeting_minutes_intake.py` 及离线 `research_engine/knowledge/pdf_batch_intake.py` 批处理流水线；实体库落盘于 WorkDisk `/Volumes/WorkDisk/Data/RWB/research-wiki/`（校验 APFS UUID `2BC466D2-FD62-4395-86AC-45CFF653BC51`，只读引用源 PDF 零原件拷贝），未新增 Web 服务端进程、HTTP 路由、宿主机数据库或云端外部依赖。

> **2026-12-13 A 股 PIT 研究湖 V2（Track A-P1 / M1）与 DataHub LocalDataReader 读穿**：WorkDisk 研究湖升级为对齐 DataHub 10 域 47 工具的 Option-A 统一标准 Schema（`research_engine/ingest/lake_store.py` + `dq_firewall.py`），包含 **19 张核心标准实体表**（+6 张扩展领域表）、**6 张治理表**（`data_catalog`/`sync_runs`/`sync_watermarks`/`sync_checkpoints`/`sync_gaps`/`raw_originals`）与 **`dq_quarantine`**；强制 `bars_daily_raw`（不复权）与独立 `adjustment_factors` 物理分表（动态前/后复权误差 `<1e-8`）、`bars_minute_raw` 仅作近窗口热缓存，非行情表强制 `business_date + available_at + pit_basis` 5 级 PIT 语义并经 DQ Firewall 6 项硬校验准入。`LocalDataReader`（`app/research_web/local_store/reader.py`）与 `DataHub`（`app/research_web/datahub/__init__.py`）建立读穿挂载：历史窗口毫秒直读、当日或缺失区间按 `trading_calendar` 仅向上游补拉拼接、`market_snapshot`（`get_stock_quote`）与 `refresh=True` 强制直连上游；并通过 `LEGACY_COMPAT_VIEWS_SQL` 维持现役 F9 API 与 `/mcp/harness` 零中断读取。本轮未新增常驻服务、运行节点或 `requirements/web.lock` 依赖，尚未执行 `rwb resident deploy`，详见 [DataHub 合同](research-web-datahub.md)与 [本地数据仓设计](research-web-local-data-store.md)。

> **2026-12-11 非主租户全数据源本机桥接隔离（Local Data Bridge）**：多用户模式下非主租户（`RWB_TENANT_MODE=1` 且 `RWB_TENANT_PRIMARY!=1`）严禁在服务端发出任何 DataHub 外部查询或访问宿主终端（Wind/天软/iFinD/公开源全部隔离）；所有数据请求经网关内每用户长轮询中枢（`multiuser/data_bridge.py`）与个人 Bearer PAT 转发至用户本人电脑（`scripts/rwb_data_bridge.py`）执行并返回冻结快照，空闲不占用租户后端槽位，未新增服务端进程、数据库或依赖。

> **2026-12-03 DataHub 四通道收敛（Phase 2）**：HTTP API（`/api/research/data/tools*`）、入站 MCP（`/mcp`）、内部 DSH Agent（`runtime/public-data.mjs` + `datahub-tools-schema.json`）与 `./rwb data` CLI（`app/cli/commands/data.py`）四条通道共用同一套 7 域 52 工具契约；未新增进程、数据库或执行引擎，未配置商业凭据与 `planned` 工具保持 fail-closed。

资产观察普通不复权历史日 K 与入站 MCP 共用 DataHub 的 stock_kline_query 请求合同，
仍沿资产 API/原账号 Host → DataHub → Broker/仓库/Provider → 冻结快照；不新增服务或 MCP 回环。
适用范围、原复权/分时兼容和验收边界见[业务工具合同](research-web-business-tools.md#k-线与仓库规划)。

DataHub 业务工具复用原账号 Host 与查询/快照链；Wind 七域目录、岗底斯正式不复权行情绑定、
仓库交易日缺口合并及财务字段边界见[业务工具合同](research-web-business-tools.md)。
源码变化尚未更新常驻服务；安装依赖与原固定 DSH 保持不变。

已配置来源的入站 MCP 在原账号 OAuth／Host／DataHub 链新增显式 scope，按当前账号目录的
callable、allowed 和已实现绑定执行原 BusinessQuery。金融 MCP 为 DataHub 的固定上游
Provider，复用 OS 凭据库、原查询记录及冻结快照；不将厂商密钥交给 WeKnora，不创建第二
研究引擎或数据存储。来源与金融语义见[金融 MCP](research-web-finance-mcp.md)。

Fed RSS 跟踪复用 DataHub 的 `ext_fed/news`、Discovery 冻结和原 Automation 调度，来源摘要经绑定附件进入 Host 已选的 FinGPT 执行链。RSS、原始发布时间和公告全文分别标识，未变化不调用模型；没有新增采集服务、调度器或数据库。

附接 MCP 保全的 forward 切换与限定 preparing 恢复在原 BirthFence SQLite EX／安装作用域内，
复用配置校验及 `Operations.verify(previous=True)` 重验前版。它只调整原操作员的校验顺序，
不增加运行节点、数据库、依赖、权限或业务 API。五模式与回滚排除范围见
[围栏内复核](research-web-gateway-upgrade.md#附接-mcp-保全的围栏内复核)，源码前移不代表已部署。

Git交付仍由原 `git_safety.mjs` 与固定共享控制器执行；publish 使用同一实际候选快照核对原PR及正文，避免共享控制器推进HEAD后由旧回执误拒。原Git、恢复备份、分支保护与验收链保持，运行服务和研究拓扑不变。合同见[原PR候选快照](AGENT_WORKFLOW.md#原-pr-发布候选快照)。

管理员持久构建队列位于既有 `rwb-docker` 管理平面，复用原操作锁、builder及资源账本，
不新增业务 API、数据库或常驻调度器。请求绑定任务、工作树、完整提交和固定选项；
等待释放操作锁，完成结果先对账，实际构建继续受当前 stage 归属、预留和镜像用途约束。
容量观察不改变 Docker 设置；管理命令与恢复边界见[Docker手册](research-web-docker.md#持久构建队列)。

Radar 时效修复使用原 Native 联合事务的固定升级配置，部署和回滚继续核对主实例、网关及账户资料。

Research Bot 沿既有 Golddata Radar 读取批次资讯。Radar 缺少缓存标志时，Bot 可校验来源给出的批次生成时点及有效期。判据随运行保存，资料仍按原 Host、Automation 与 DSH 链使用。

Research Bot 常驻升级在既有 Native 联合事务内绑定已接受前版和 PR #302 的合并产品树，同时验证主实例、网关和回滚版本。部署入口和验收见[联合升级](research-web-gateway-upgrade.md#research-bot-常驻升级)。

Research Bot 在现有 Web 壳和账号 Host 内复用 Automation 调度、Store 和唯一 DSH，定时与手动运行使用同一冻结定义及证据路径。该入口限原有本机内置研究，详情见[执行与恢复](architecture/research-web/02-research-runtime.md)。

macOS 常驻安装增加 APFS 物理身份登记和独立登录修复作业。原 Native supervisor 和网关仍按
现有身份字段验证；修复作业在身份连续、无未完成事务时同步短期设备号，不修改数据平面、原
凭据或发布准入。网关工作树迁移将本地源码依赖与原账号和运行配置分离，见[安装流程](research-web-installation.md#macos-重启后的目录身份与网关源码)。

财经日历在原浏览器→Host→DataHub 路径增加独立的无会话 GET 和固定 Fed/BLS 公共日程读取。
每账号保留有界内存快照；未接入类别不会访问上游，不引入进程、数据库、定时或第二研究引擎。
见[市场数据流](../outputs/research-web-architecture/13-market-overview.html)及[接口合同](architecture/research-web/04-api.md#财经日历接口)。

全市场逐日时间线与收盘图复用现有 Web 壳和缓存投影；首批资料由账号内 Host 的明确操作沿原事件仓与证据归档写入。
现有账户、归档、评分资格和部署节点不变；不在浏览时取源，也不启用采集日程、入站 MCP 或生产评分。

市场联合V2仍使用原Native三锁与BirthFence；源切换使用独立有界等待及切后身份/干净复核，
失败继续走原保全回滚。无新运行节点、依赖或服务，所有事件采集与入站MCP关闭门不变。

私网事件写操作继续沿浏览器→账号网关→原Host路径；网关转发浏览器已提供的
`X-Research-User-Action`，不生成该标识、不授予可信来源资格。认证、同源、账号绑定与
Host严格 `?1` 检查保持；本修补不新增运行节点、接口、数据库或研究引擎。

2026-11-06 综合总览将三地九指数、六维资格和个人事件时间线投影到同一市场首页；旧行情分析、
沪深北行情与板块资金同页保留。浏览只读，明确刷新沿原 MarketService／DataHub，独立 global-v1
不覆盖既有中国指数目录；研究工作台复用 Timeline／Study／Score 与唯一 DSH，不新建研究引擎。
来源、时间、缺项与未启用状态分别呈现，详见[综合总览合同](research-web-market-dashboard.md)。

## WeKnora 资料边界（2026-11-06）

Host 批准范围的单轮研究沿原消息提交、账号 Store、唯一 DSH 与知识 query/read 回调接入。首条消息的明确动作将 scope 和请求摘要原子绑定到既有回执；正式工具保留 query／hit_id 协议，复核运行中的原生根会话、首 turn、requestId 与当前 grant，异步读取后重验，失败不降级普通 current。普通单库同步、登录／tenant、回执冻结与报告资格保持；[图04](../outputs/research-web-architecture/04-data-file-flow.html)区分这条显式授权分支，完整合同见[单轮研究](research-web-weknora.md#host-批准范围的单轮研究)。不新增服务、数据库或研究执行器，源码、图文及真实验收分别记录。

可选 `knowledge_backend/` 在既有账号 Host 中提供原生身份绑定、固定本机目录同步、当前原文检索、会话命中回执和独立证据冻结；[图04](../outputs/research-web-architecture/04-data-file-flow.html)展示目录／账号 SQLite、WeKnora 与本机 Ollama 的数据边。Host 只为明确启用的同步每60秒巡检，新版本解析并核验后切为 current，失败沿用旧版，删除撤回入口且保留历史。云端研究模型只接收获准命中片段；未知来源时点不获得 PIT 或正式报告资格，固定报告继续使用已批准 scope。RWB 继续拥有金融快照、模板底稿、正式稿及冻结证据；既有报告运行状态机与其他 Automation 启停保持。默认 `RESEARCH_WEKNORA_ORIGIN` 为空，原实例恢复、模型与真实链路、最终候选 CI 和部署逐项取证，配置或源码通过不等于验收完成。完整身份、限额与失败边界见[资料合同](research-web-weknora.md)。

2026-11-06统一导航部署采用既有v4联合事务的 reviewed-unified-navigation-v1／apply-navigation-ui，固定5ffecb52旧版及b192dd1a产品。完整union/blob/mode冻结，仅操作员及其专用测试／文档可随后变化；全账号64MiB索引、事件／档案保全、空闲、BirthFence和恢复源码绑定不变，NAV前进及回滚均验证MCP实际严格False。旧static-ui分步流程不用于本次联合保全。

统一导航由 UI 中 navigation-catalog.mjs／module-navigation.mjs/css 管理入口、独立图标、模块侧栏及浏览器偏好；app／shell 保留原研究与数据生命周期，不新增后端、数据库或运行节点。详见 [前端导航合同](research-web-ui.md#统一模块导航2026-11-06)。

2026-11-05 事件封闭Native部署沿原v4三锁／BirthFence／全账号@events保全与恢复，固定db2前版及a398→604→58ad→546→e9→32b（保留65a关闭安全及受审交付恢复修复）安全组合链；仅a398→604要求app树相同。MCP源码随用户授权主线纳入，EVENT目标配置持久False，并以原fenced双入口health实际Facade布尔、原PID/启动/源码身份前后复核接受；回滚保留旧字段缺席。全账号采集关闭／严格Native与既有后台门保持，不进入TRIAL、不开MCP/OAuth或研究引擎，实际切换另证，见[部署合同](research-web-gateway-upgrade.md)。

研发进展沿原生 UI 与现有静态资源服务读取版本内 JSON，展示功能最新状态及交付时间线，
不新增 API、数据库、任务执行器、外部同步或研究引擎。同源内容生成 Changelog 受管区块；
交付、版本包含、平台及启用分别说明，旧主实例固定 UI 和常驻边界不变。
详见[前端合同](research-web-ui.md#研发进展与更新日志)，既有部署及研究拓扑仍适用。

能力中心界面仅保留技能、连接器、插件；方法与通用步骤模板并入技能，工具进入关联详情，旧类型/版本/权限合同继续兼容。方法复制只产生普通 Skill 草稿，不改写历史采用记录。详见[能力合同](architecture/research-web/07-capabilities.md)。本地测试通过 `scripts/research_web_test_env.py --check --json` 查找项目共享环境，准备与复用边界见[开发流程](AGENT_WORKFLOW.md#复用研究-web-测试环境)。

事件研究新增账号内 Timeline／Study／Score 领域：事件版本与原件进入个人 SQLite／私有归档；
已有 DataHub 日线须显式登记为研究输入，发生、公开和取得时间分别保存。确定性计算不创建AI
研究引擎，解释仍使用唯一 DSH。来源采集复用 Automation 心跳且默认关闭，历史评分验证不
启用生产总分。实现与真实验收限制见[事件研究集成](research-web-event-research.md)。

可选入站 MCP 在原私网多用户网关中分开授权服务与资源服务，复用账户 SQLite 增量授权表、原 RuntimePool 和固定冻结 GET；不增加研究执行循环。首版默认关闭，仅四项批准公开/合成材料读取；浏览器登录不等于外部应用授权。入站 MCP 本轮不扩建 FinGPT/Claw 通用 Agent，既有入口兼容维护；已授权的 FinGPT 与 Fed RSS 交付沿各自候选和验收继续执行。访问边界见[入站 MCP 合同](research-web-mcp-facade.md)和[只读授权图](../outputs/research-web-architecture/15-inbound-mcp.html)；源码、隔离 HTTP、私网部署和原生宿主验收分别留证。

普通源码清理在原GitSafety的 `delivery --cleanup` 执行，仅退出本任务已合并、clean、无占用的可重建工作树与分支，记为 `cleanupScope=source`，不新增备份或恢复节点，不代表业务资源或部署验收。完整恢复和资源归档仅用于有实际需要的独立操作。

2026-10-31 本机测试产物与交付证据分层：`scripts/test_artifact_retention.py` 在测试开始登记临时根的任务、候选及 inode，通过的外部 JUnit/stdout/stderr 冻结后可提前清理根目录；`iteration_resources.py` 对新任务要求完整的 `logs/evidence-retention.json`，仅把显式保留且不超过 128 MiB 的证据归档。未分类、失败/未知或来源变更均拒绝清理；旧任务沿原合同，生产恢复与 Git 备份由各自保全链管理。没有新增线上研究、模型或部署节点，见[存储留存规则](research-web-storage-retention.md)。

开发产物在原Git/Docker安全收尾后经`resource_lifecycle.mjs`桥接共用事件内核，独立记录交付与清理欠账；普通备份按登记的交付事件退休。测试输出先按已核验选择清单处置，必要证据归档原件由桥显式保护，摘要不能替代原件。不新增业务服务或部署节点，见[生命周期](resource-lifecycle.md)。
恢复后的桥接复用项目只读 `validateCloseoutRecovery`，同时核对完整恢复证书链、实际交付、资源复核和引用/路径保全；原 pending 证明保持原字节，不新增恢复执行器或研究节点。
桥以静态 ESM live binding 复用校验器，模块求值时不调用；真实 Git 安全 CLI 入口与普通模块调用分别验证，避免顶层 await 内动态自导入等待环。
单一缓存 adapter 可经私有本机委托仅改变统计报告归属；精确根/common/origin、冻结回执和获准观察链均复核，任务事件仍归 reporter。没有新测量、缓存管理、服务或用户授权自证流程，见生命周期合同。

2026-10-31 试验清理容量后继仍位于原 Native 操作员事务：版本化执行模式将历史会话的同父目录 rename 预算与配置复制预算分开，保持原三锁、BirthFence、账号保全和恢复归档。未新增研究引擎或业务权限；新执行器对旧事务的接管、源码交付和真实部署各自留证，不能以历史 UNKNOWN 或源码测试结果代替现场状态。容量合同见[试验退役](research-web-trial-discard.md)。

专业协作 MVP 复用现有能力中心的不可变版本与账号存储。Host 只保存并校验业务 DAG、计划版本、节点尝试、预算准入和验收；原生 DSH 主 Agent 负责规划调度及可继续子会话，运行时原生 settlement 唤醒父 Agent。无第二执行循环、聊天库或 PostgreSQL；私有控制回调沿既有 DataHub 认证，详见[专业协作合同](research-web-specialists.md)。

自选 CSV 导入复用浏览器 → 原 Host/AssetWorkspace → 既有 AssetDirectory/Store；新增两个封闭 HTTP 端点与同 index 的 watchlist_imports namespace。Store 实例共享 RLock 覆盖批次读取/CAS/stage/save/rollback及后台files保存，防止失败批次被线程偷发布；无跨 Host/跨进程或断电事务保证，不新增服务、DB、Provider或研究引擎。原聚合节点/连线拓扑保持，新增字段和API见[合同](research-web-watchlist-import.md)。

报告生产的前端请求协调提取为report-operations.mjs，只连接既有Host API；唯一DSH、控制器和数据拓扑不变，未提高健康检查读取上限。

独立报告生产工作区位于既有 Web UI，复用原 ReportWorkflowManager/Run、Host 质量门和唯一 DSH；新增前端 #/reports 深链接，不新增 HTTP、数据库、研究引擎或桌面打包。项目目录与每期生产分开，配置及历史分栏，能力中心不再拼接报告专属区域；租户权限与普通未知拒绝保持。

2026-10-28 孤儿capture修复只在原Host发布事务与共用文件授权边界：异常回滚覆盖全部postproof阶段，metadata受管命名/来源标记独立于发布与proof健康，禁止孤儿从uploads/file-copy降级。合法source按原权限读，普通UUID上传保持；无新API、源身份系统、服务、数据库或引擎，原图拓扑保持。

2026-10-28 C1/C2 SPEC修复在原web reader内增加真实HTTP framing与Host私有capture证明；Dossier在现鉴权后核正文/证明，既有保全消费者只收proof/固定原文SHA元数据，Store永久删除覆盖该SID证明。无新服务/数据库/密钥/公开API或执行引擎，固定operator字节不改，原图拓扑保持。

2026-10-27 C1/C2仅在现Host资料边界增加原source capture→source-version v2投影，并沿原封印/唯一DSH/Native sandbox/独立产物读回运行两个包；140静态路由合同不注册工具或授予执行。来源完整性、模型预览、计算与报告质量仍分开，无新引擎、服务、数据库或HTTP；原UI选择器扩展另属C6。

2026-10-27 C0 在原Host冻结资源内区分旧v1与新v2来源/输出合同；仅来源去重及调研/舆情两包方法升为1.1.0，未知原创角色显式unknown。Host按封印manifest引用的原合同验证旧/新产物，不扩大历史版本执行或只读等价政策；没有新增引擎、服务、HTTP、数据库或依赖，原拓扑保持。

2026-10-27 B1 验证依赖复核：runtime v3 绑定实际 optional 导入图与 idna 闭包，Host 只读验证 origin，Native 固定 launcher 用冻结 MetaPath 拒绝未绑定依赖；同一冻结 date/date-time profile 补齐原缺失 checker。仅验证层更正，不增引擎/服务/依赖，普通及 weekly sandbox 入口保持。

2026-10-27 B1 SPEC修波仍沿原Host／唯一DSH拓扑：Catalog原pending发布事务提交仅九builtin pack的直接历史只读等价事实；Dossier专用内部adapter在当前来源授权与原件hash链上读取等价当前策略，不执行旧runtime、不向普通storage_read或执行门传递权限。版本化输出审计schema独立于返回receipt并进入Native资源闭包。无新服务、DB、秘密或引擎；旧send/load仍version_conflict，原八合同／基线字节不动。

2026-10-27 九包 B1 沿同一 Host／唯一 DSH 的 Skill、guard、research_run_script 与 macOS sandbox 完成受控后端链。纯核逐文件冻结为版本资源，Host 从已授权原件投影并封印输入，受管 Native 层登记真实进程与文件读回；原报告 schema2 继续分别核验加载、计算、来源与研究质量。仅 BaoStock daily/none 具有当前无损 daily-price 子集，缺时段／披露／覆盖的九包仍 partial/blocked；不新增引擎、数据库、队列或供应商调用，原拓扑保持。详见[组合包](research-web-research-packs.md#b1hostnative后端闭环)。

2026-10-27 首批研究场景沿既有 Host／工作台交接／DataHub／唯一 DSH 和原报告链运行。静态 62 Skill／78 Tool 对照不是执行权限；场景准备冻结本人对象、截止、原件引用与已发布方法，发送再过原生发现及资料准入。新场景质量合同 schema2 绑定全部必需能力，旧 schema1 保持；要求、发现与实际加载分开记录。资产研究工作区只投影本人已取得材料、不同口径可比观察和带原件定位的资料声明，不新建事实库或研究引擎；来源链的读取、导出、再交接及永久清理沿原权限和保全边界。源码、隔离浏览器、真实模型与常驻上线分别验收，参见[场景交接](research-web-scenario-handoffs.md)。

资产分钟K由asset_minute_k.py与ui/asset-minute-k.mjs沿原账号Workspace/DataHub/Provider链实现，无新服务、引擎、依赖或凭据通道。因子统一OHLC/VWAP复权，量额原值冻结；派生用原asset_history种类隔离缓存。分钟筹码桥接已授权日线底稿，前日截止，旧证据不重写。

分时沿现有账号 Host/AssetWorkspace → DataHub → Broker → 天软 Provider → 不可变快照链读取；新增封闭 POST observations/{id}/intraday，不新增服务/数据库/凭据通道。独立分钟时间合同与日周月历史、筹码和副图隔离，CJPY厂商字典核验每次执行，60秒账号内缓存仍重过动态授权和维护准入，任务计入原空闲见证。图层只隐藏原K实例，切回不重建。

天软报价单位修复只在 CJPY 0.5.2、显式沪深股票身份和实际 day 周期均核实时，为新 market_snapshot 原生 vol/amount 带出 share/元及独立字段字典证据。与原日线相同的100股/手仅在展示层执行；原始 rows/raw、旧冻结、其他SDK/资产/别名保持不变，无新节点、HTTP、依赖或研究引擎。

全市场广度组合部署仅在原Native操作员新增封闭apply-market-breadth：前版b800e503、获批完整产品4c72ed43（PR233/235/237）。复用原三锁、BirthFence、全账号保全与回滚，无新增部署节点、业务API或引擎。当前旧Host的active=null仍拒绝停机；PR237诊断不是Wind恢复执行器，原图准确。

能力目录仍在原事务时点保存、同步并原子替换索引；序列化从逐片段写改为生成相同 UTF-8 JSON 后一次写入。没有跨 Host 缓存或合并保存事务，异常清理和旧索引保留按原合同验证。

来源请求及取消登记表在真实 Host 构造时初始化，resident 在首次来源操作前即可观察已知空表；请求执行、取消与清理仍归原来源生命周期。严格未知拒绝、唯一 DSH、租户数据根和现有拓扑不变，旧 b800 不因此取得新见证。

Wind 清理未确认的恢复准备沿原 Host/Native/resident 边界增加分项活动见证和严格只读 preflight；普通 `active=None` 仍被部署拒绝。无新服务、引擎或执行型 API，无 apply；无强杀的私有停止构件不能代替三锁、BirthFence 与恢复事务。旧不可变控制器兼容迁移和旧 Host 缺证仍是未完成门，不因新源码而认证恢复；现有拓扑图不变。

华安admission-v2仅调整既有Mac Native事务内部的准入顺序：维护前真实实例身份/Native空列表/索引前提，封印桥接和旧GET后再完整真实Primary及Host活动门。v1和通用verify_primary保持，唯一DSH、原主实例/网关/三锁、保全恢复节点不变；不把旧Host active=true解释为空闲。

可信华安周报在原Host内投影Run/SID/版本/owner/purpose及冻结字节对应的执行scope，复用唯一DSH的现有Native guard/visible_tools与脚本runner；不再误选通用公司研究能力。提交claim在原Run目录内持久化，preflight与实际RPC未知分开；没有新服务、引擎、DB或HTTP路径，原分层拓扑仍准确。

资产行情条固定为“收／幅／开／高／低／均／量／换／振／额”，金额只写万／亿，两位小数；币种和原单位保留title。已识别沪深北股票且来源明确为股时，量、成交量副图/VOL/MA与右侧已确认单位报价统一按100股/手展示；未知单位和非A股不猜倍率。原始OHLCV、复权、周月聚合、指标、筹码及冻结快照不改，股本和财务金额保留原单位；只改展示投影，无新依赖、服务、路由、节点或研究引擎。

全市场预览的 `apply-market-preview` 仅在既有Native操作员固定36fd990c前版及获批e56d9718组合产品，复用原version4事务、主实例/网关、全账号保全、后台/市场空闲与回滚。没有新节点、API、依赖或引擎，现有01／12／13图仍准确。

资产V9只修复已复现的CI证据容量阻断：压缩下载仍限8MB，ZIP总展开仍限64MB/2000项，单job展开明确限16MB，保留完整流、UTF-8、CRC、唯一路径、checkout/tree与时限校验；超过新上限仍拒绝。固定产品b500fcbe、实际前版b4384470和新reader哈希，V1–V8旧身份保持；无新服务、HTTP、依赖、秘密、数据根或执行引擎，原图拓扑保持。完整候选须重新Router/独评/原三CI/Mac安装；实际空闲、全账号保全和认证页面另证。

资产V8只在原Native操作员注册固定身份与apply-assets-v8，前版b4384470、产品为包含PR216/217/219的真实合并组合检查点。原主实例/私网网关/唯一DSH、version4事务和全账号/档案保全保持；继承已上线今日发现的后台空闲复核，无新HTTP、数据格式、服务或依赖，原部署图准确。

历史验收固定Native模式只在既有联合升级器绑定前版b4384470及产品bb4d2e65，沿原锁、BirthFence、全账号/档案保全与恢复；没有新部署节点或任意目标参数。产品与操作员随同一普通merge进入主线，最终候选独评/CI和实际更新授权分别认证，不改变09/10历史永不正式定稿分支。

华安历史验收在原Report Workflow内增加Host冻结的execution_purpose分支，经原DataHub、唯一DSH和可信模板渲染/哈希质量链交付。用途不能来自模型自声明；历史文件可交付但永不正式定稿、覆盖正式稿或解锁日程。没有新节点、服务、引擎、数据库或依赖，既有图的Host内部抽象仍准确；专用HTTP和恢复细则见周报合同。

华安固定升级 v2 仅将组合产品锁定为 PR209 merge `56709a8d`，前版仍为 `5343e18d`；复用原事务及该产品已有 dossier 保全，不新增节点、执行器或部署权限。v1 与既有图保持；v2 最终候选另行验证、评审及授权。

华安周报的封闭 `apply-etf-weekly` 只固定已审产品988046d与当前前版5343e18d，复用原version4维护锁、BirthFence、全账号64MiB业务索引保全及恢复。没有新服务、HTTP、依赖或执行引擎；原图仍准确。代码/CI资格与实际常驻切换、正式报告验收分开，最终执行仍须独立明确授权并锁内复查当前身份与空闲状态。

今日发现新增现有Host内的固定Intel读取→显式选材校验→原DataHub归档→一次DSH提交分支；独立开启跟踪复用原Automation与账号RuntimePool恢复，不增加研究引擎、数据库或后台服务。资料流与研究序列有真实新边，01/02/03/04图同步；受理、规范报告质量和实际部署分开，合同见[今日发现](research-web-discovery.md)。

华安经济日历的时间、前值、预测值和今值沿原 Excel 快照保留，Host 从锁定原件独立重建全部事件字段，类型、顺序、来源不符即阻断。此为原资源重放与底稿投影边界的补齐，不新增引擎、HTTP、依赖或持久格式，原架构图仍准确；Word 经济表维持原三列。

2026-10-23 SPDR 四项快照扩展现有外部 Provider 和原生研究仓白名单；单次原件、四项行/字段及单位通过同一解析器绑定。
仅增加现有 gld 的数据合同版本，Host → DataHub → Provider/可选 MarketStore 的节点与边保持，现有图准确。
无新 HTTP 路由、数据库表、服务或引擎；首次观测快照、每次授权和正式 PIT 限制见[原生快照](research-web-vendor-snapshots.md)。

2026-10-23：市场终端固定部署仅在原Native操作员增加`reviewed-market-terminal-v1`／`apply-market-terminal`身份，复用version4维护锁、BirthFence、主实例与网关升级、全账号保全及恢复；不新增运行节点、协议、依赖或第二研究引擎。产品13图已有终端数据边界，操作员沿原01／12图，无须重复重画。固定候选、尚待PR201合并后冻结的产品身份及分层验收见[部署合同](research-web-gateway-upgrade.md#全市场终端固定部署2026-10-23)；本机回归不代表常驻已切换。

2026-10-23全市场终端v2沿现有浏览器→Host MarketService→公开来源及账号文件增加版本化24指数目录、三周期六维证据、风格矩阵与组合预览确认。东财行情与新浪前日价格指数日线分别保留来源；旧12指数研究仓合同不扩写。持仓与首次观察日线保存在原用户market-cache，GET不采集、不创建目录，不新增守护进程、依赖、研究会话或交易接口。13市场图按Host模块抽象同步这些数据边界。
2026-10-23构建器对账沿现有管理员rwb-docker／Docker Desktop节点增加显式preview→指纹绑定apply／recover工具，复用原operation.lock、固定BuildKit和资源限额。仅恢复当前已核验本地引擎中容器与卷同时缺失的登记；无新Web服务、业务数据流或常驻切换。详见[Docker对账](research-web-docker.md)。

2026-10-23官方与中国宏观接入继续走Host/DataHub/Broker/既有公开worker/ResearchWarehouse。NYFed与Treasury采用已登记端点；AK的四个factor_macro序列复用现有业务查询接口，原始响应与参考期字段进入provider-native捕获。04数据图的normalize节点已包含可选研究仓、修订与冻结，本轮增加其封闭合同及版本检查，没有新服务、HTTP路由、数据库表或第二研究引擎。观察期不等于披露时间；这些捕获不获得正式PIT资格。错误封包修复在原Provider和会话缓存边界，不能通过HTTP200获得数据成功状态。

2026-10-23市场补齐沿既有浏览器→Host MarketService→DataHub公开东财→当前用户缓存拓扑，新增同批限价状态、同池昨日逐股金额重算及最多30日真实资金留存；不增服务、HTTP路径、业务index、依赖、模型调用或跨账号流。原13市场图拓扑不变，缓存可选字段和公开投影分别见[缓存](architecture/research-web/03-data-files.md#全市场概览缓存)、[API](architecture/research-web/04-api.md#全市场概览接口)与[口径](research-web-datahub.md#无会话全市场数据)。
华安周报新增既有 DataHub 私有 wind_excel 来源分支，复用 Report Workflow、唯一 DSH、Host 独立复算与原版式投影。EDB/日历绑定同版本原生导出证据；市场截止15:30与实际冻结分别记录，历史重查不认证当时快照。09/10图同步来源分支，无新服务、HTTP或依赖；本轮定时关闭。
本期 schema4 只为已证实的伦敦金历史单点缺口附加同版本原生 WSD／TDAYS 资源；Host 重读原 EDB
并重算重叠、覆盖及补点，不覆盖原始导出。它仍是09/10图中的来源证据与 Host 核验节点，未新增执行路径；
封包审查、实采预检、正式 Run 与交付认证分别记录。

## 2026-10-23 资产筹码与精炼行情布局

本轮保留 Host → AssetWorkspace → DataHub/Broker → 账号绑定 CJPY 的既有拓扑。`market_activity/chip_turnover` 是现有适配器内的封闭数据集，不新增服务、任意公式或第二研究引擎。历史任务可冻结逐日换手与同复权 VWAP，全部输入验证后原子更新快照；前端 `asset-chips.mjs` 只从该版本计算自有估算。新增布局与数值格式模块不改变原始数值或冻结证据。既有运行时与数据流图仍准确，模块及持久/API合同见 03/04 章和 DataHub 文档。


2026-10-23公开指数研究仓桥沿现有Host/MarketService/DataHub/ResearchWarehouse拓扑：默认Host注入无会话MarketReader，POST indices显式取公开eastmoney后将完整固定12指数响应归档；GET仍只消费market-cache。内部允许缓存请求可读同来源/同个人profile摘要的短时捕获，读写前后重验Host根、关闭状态与profile epoch。没有新增服务、HTTP接口、依赖、研究引擎、共享scope或第二来源；13市场图新增indices-only的可选写仓/内部缓存读取分支，不沿用此前无仓库边的旧图结论，精确边界见[DataHub](research-web-datahub.md)。

PR188合流后的当前v5组合产品固定88ef3817680ac822e2d7c819db845de4b7275173，包含资产9bc4及DataHub研究仓；PREVIOUS仍51f09，8f2cb39a的一行业务读取修复另保留源码身份。用户已批准组合验收后部署锁定baostock0.9.4／psycopg3.3.6，但不启用／迁移数据库、不改外盘。PR188已审新04数据流保持，以下“v5本身无新结构／依赖”只描述原封闭profile及一行修复，不覆盖组合产品的研究仓变化；旧a114三CI全PASS不认证新组合，最终仍须重验。

2026-10-22资产v5大业务索引修复仅让原verify_primary的v5分支复用既有64 MiB安全业务读取器，元数据仍为1 MB；修复8.67 MB业务index在停机前被误拒绝的绑定错误。既有Host、账号数据根、部署节点、锁、version4事务、全账号保全与恢复不变，旧profile／controller／evidence／固定产品均不修改。无新HTTP、数据流、格式或依赖，现有图准确；PR187原Constraints失败及修补后的候选验收分别留证，不以本机通过冒充CI或部署成功。

2026-10-22资产交互v5固定部署只在原操作员增加封闭`reviewed-asset-observation-v5`／`apply-assets-v5`身份：PREVIOUS固定当前常驻`51f09fa783694aae5234905933948394ca167dcc`，PAYLOAD固定PR185真实merge `9bc4e4cab91130647a5bc0dfa519e97f4773416a`。沿原version4事务、维护锁、BirthFence、全账号索引保全及内容寻址恢复；旧资产v1–v4、两个market profile和模型恢复保持。没有新增节点、HTTP、持久格式或数据流，现有图源准确，不重画图；阅读源码链接指向已审产品，v5操作员最终候选仍需独立评审、原三CI／同候选Mac安装及实际部署证据。

行情缺口部署使用封闭 `reviewed-market-gaps-v1` / `apply-market-gaps`：旧版固定 `99d3ee34977c47189a5638207c109a555f52a687`，产品源码检查点固定 `9faeeca3003a912ca75799fb27b635ba1bb87a1a`。检查点为本轮产品修复的不可变祖先，最终操作员/产品组合目标仍必须最新已合并 master、独立评审和原三项 exact-tree CI（含 Mac 干净安装）合格；不把检查点冒充合并版本。复用原 version4 保全/恢复，并在原维护锁内额外核对 MarketService 的 inflight 明确为空；未知或正在采集时不切换。旧 profile、controller/evidence/网关模块字节及模型/账号权限保持，无新部署节点、HTTP或依赖，原图准确。

全市场缺口修复（2026-10-22）：股票列表增加东财官网 f292 交易状态；同身份、同日单股接口有界补取空成交额与停牌参考价。停牌、未上市单列，不计平盘；已上市股票成交额全部覆盖后才合计。沪深大盘日线资金改用已实测访客端点，使用自己的来源、日期、采集时间与返回行数，不沿用板块元数据。无新依赖、来源权限或研究会话；原 Host/MarketService/DataHub/东财拓扑不变，现有图及 API Atlas 不重画。

2026-10-22 全市场常驻部署使用封闭 `reviewed-market-overview-v1` / `apply-market`：旧版固定 `4d2e3c408663b64be9e58b03213f4ca8f1152733`，产品固定已合并 PR179 `5de7e5f2db95b8b501905af9cfdc30e8fe84db0b`。复用原 version4 事务、空闲准入、BirthFence、全部账号索引冻结和内容寻址恢复；旧 profile、控制器、证据读取器及自动兼容白名单保持。操作员候选须独立评审及原三项 CI／同候选 Mac 安装通过，再按用户授权切换并在真实认证页面验收。 该封闭部署事务本身不新增服务、HTTP、持久格式或依赖；它沿用当时已审的图与 API Atlas，不要求重画 HTML/PNG。Windows/Linux 原生与 Docker 产品层保持各自未执行状态。

2026-10-22 资产交互与数据迭代增加两条现有 Host 内的数据路径：单搜索框 → 账号 `AssetDirectory` → 显式授权的 DataHub 天软目录读取 → 24小时账号缓存；专题页 → `AssetWorkspace.load_block` → Broker → 数据集感知的 Provider → 原会话不可变快照。目录读取不创建研究会话或启动模型；新证券的概览与近期前复权历史仍沿原观察／历史任务链路。DSH继续是唯一研究引擎，没有新服务、数据库、依赖或部署节点。新增HTTP与缓存分支分别见[接口](architecture/research-web/04-api.md#资产目录搜索与区块按需加载)和[文件](architecture/research-web/03-data-files.md#资产目录与按需区块缓存)，不沿用此前纯静态迭代的“无新HTTP／持久化”结论。

天软结构化资产适配使用固定表字段和预定义因子，提供估值、财务、股东明细／汇总、行业分类、两融及公告事件；财务按报告期／公布日读取，不套用行情60天区间，缺字段、单位和币种不补造。日线蜡烛实体与所选日期／视区独立保持，专题内容局部更新；真实来源预检、完整浏览器链路、同候选Mac安装CI与常驻切换分别取证。宏观、ETF和指数不因本次A股接入而获得支持声明，详见[DataHub合同](research-web-datahub.md#资产目录与结构化区块)。

研究仓作为现有 Host/DataHub 的可选存储边界，MarketStoreService 逐次检查来源与租户授权，WarehouseBridge 只接受可信宿主数据合同与交易日历。原件/事实修订/PIT/冻结位于独立 PostgreSQL 适配，不引入第二执行引擎；正式连接与迁移尚未启用。资料流图04同步可选仓、真实工作占用和冻结边界。


2026-10-22 受管本地 MCP 沿原 Host → 官方 SDK → stdio 链增加 `mcp_runtime/managed_sandbox.py`：仅 macOS 固定 Python 的离线 Seatbelt，安装包/runtime只读、每连接scratch可写，禁网络/子进程/凭据环境。新权限与实际政策/runtime/包/schema审核逐次重验；远程HTTP与非受管Native保留，无新引擎/服务/依赖。节点拓扑不变，详细边界与验收分层见[插件合同](research-web-plugins.md)。

2026-10-22 插件包由 Host `plugins/` 管理不可变版本、审核与投影，`plugin_routes.py` 和 `multiuser/plugin_routes.py` 连接原能力中心、真实网关角色与原 MCP 生命周期；`runtime/plugins.mjs`/guard 接唯一 DSH，不增加研究引擎。双阶段受控重启复用请求出生冻结，仅停止 Pool 自有空闲 DSH，未知保持冻结。文件、权限、接口和支持差异见[插件合同](research-web-plugins.md)。

2026-10-22 部署profile v4复用原Native/网关version4事务，旧版固定5495、产品固定PR180真实merge `9b436613aad9136f4959c992c89dd72fc7354ed5`。旧v1/v2/v3、controller/evidence及严格保全门不变，无新服务、API、持久格式或产品数据流，不改图/架构HTML/PNG或CI。旧v3失败已正式恢复5495/preserved=true/fenced=false；产品三CI与v4工具最终验收/部署分开，详见[固定部署合同](research-web-gateway-upgrade.md#资产观察固定版本联合部署)。

华安 ETF 周报新生产合同沿既有 Report Workflow、私有 DataHub、唯一 DSH 和 Host 质量门运行。
主管理员周五15:30冻结本期数据，DSH写规范正文，Host将同版本中文presentation投影到原模板并核验
本期图表及文件后才能定稿；旧版payload合同不补认证。SDK、日历、同源等价及真实周周期未核实时保持阻断，
不新增部署节点或研究引擎。详见[周报生产合同](research-web-etf-weekly-production.md)。

2026-10-22 启动保全热修复只调整Store序列化：旧磁盘缺失且仍为精确默认值的`asset_history_jobs`、`asset_history_keys`及`chart_preferences`仅在内存兼容提供，启动/无关服务save不把它们写入旧索引；首次真实变化后才持久化，原来已存在的键（包括空值）和已持久化后恢复默认的键均保留。严格索引保全门、不可变控制器、部署事务与产品API/数据流不变，因此不改图或CI结构。真实v3切换因增加默认键被保全门拒绝、回滚/恢复状态由本次报告如实记录，不把门禁阻断说成部署成功。

2026-10-22 Wind工作区独立部署profile v3复用既有Native主实例/私网网关的v4事务，仅增加封闭旧版5495与产品a0ff3ae2身份及apply-assets-v3入口；不修改已合并产品、HTTP、数据流、控制器或证据读取器。旧v1/v2恢复保持。新增部署节点、研究引擎或持久格式均不存在，因此本轮不重画现有图、不改架构HTML/PNG；准确身份、授权/空闲与保全条件见[部署合同](research-web-gateway-upgrade.md#资产观察固定版本联合部署)。

2026-10-22 Wind资产工作区沿现有Host增加持久历史任务和账号指标偏好：浏览器 → `asset_routes.py` → `AssetWorkspace/HistoryJobs` → DataHub Broker → CJPY → 不可变原始块/因子 → 同版本规范快照 → 研究交接。近期2年、续取4年和全部扫描共享固定复权锚点；取消仍等待真实Future，常驻空闲证明覆盖历史非终态与CJPY调用。`index.json`新增键，无新数据库、依赖或第二研究引擎。新增6项API及真实数据流已同步[接口](architecture/research-web/04-api.md#资产历史任务与图表偏好)、[文件](architecture/research-web/03-data-files.md#资产历史与图表偏好存储)和既有模块/数据流图，不沿用此前“无新HTTP/持久化”的旧迭代结论。批准计划、有限预检与未完成验收见[Wind计划](plans/2026-10-22-wind-asset-workspace.md)。

全市场概览新增 Host 内无会话 `MarketService`：市场页面 → 固定参数刷新入口 → DataHub 目录中的公开行情适配 → 覆盖核验与用户有界缓存 → GET 筛选／导出。它不经过会话物化或研究循环，DSH仍为唯一研究引擎；新数据流见[市场概览图](../outputs/research-web-architecture/13-market-overview.html)，界面和接口分别见[前端](research-web-ui.md#全市场概览)与[API](architecture/research-web/04-api.md#全市场概览接口)。

该适配的报价访客路径、官网沪深北范围及待上市处理属于现有固定来源合同，见[全市场数据](research-web-datahub.md#无会话全市场数据)。真实验收使用隔离账号的正式 AccountStore／Gateway／RuntimePool 启动候选 Web 与固定 DSH，再经 `/auth` 页面读取上游；浏览器假数据回归不替代这层证明。

资产观察 v2 部署 profile 只为既有显式联合升级器增加固定的旧版 `9bc12355`／PR175 产品 `93d62be6` 身份，复用原 v4 主实例与网关事务、不可变控制器、锁及冻结恢复包；旧 v1 与模型 profile 保留。没有新增部署节点、研究引擎、HTTP 或持久化格式，现有部署与数据流图仍准确；资产／DataHub 空闲与全索引保全适用于两种资产 profile，详细固定合同见[部署说明](research-web-gateway-upgrade.md#资产观察固定版本联合部署)。

资产摘要与主题迭代仍沿浏览器 AssetWorkspace → Host → DataHub Broker → Provider／会话快照链路：估值与八区来源表只投影当前载入行和既有元数据；原生折叠状态由当前资产身份管理。透明图表及主题同步继续由既有 ECharts／Chart.js 实例负责，不增加服务、数据库、Provider、HTTP字段或第二研究引擎，现有部署与数据流图拓扑仍准确。缺失口径不派生，Wind 未核验股本不用于市值；详细契约见[资产页面](research-web-ui.md#资产观察工作台)与[DataHub](research-web-datahub.md)。常驻应用需产品版本冻结后独立正式 profile，不由静态改动或原封闭部署 profile 自动覆盖。

显式资产部署对 CI 大日志采用120秒有界读取，原API命令30秒与完整资格检查保留；证据读取器由操作员固定完整SHA256并进入同一恢复包，无新增节点、引擎或自动兼容范围，详见[部署合同](research-web-gateway-upgrade.md)。

资产观察的显式联合部署沿既有 v4 主实例/网关事务，以封闭 profile 固定 c688 旧版与 PR171 产品；原不可变控制器、DSH、节点及恢复拓扑不变。部署空闲证明同时覆盖未完成的资产观察/DataHub 查询，部署合同见[固定版本部署](research-web-gateway-upgrade.md#资产观察固定版本联合部署)。

资产观察沿用 Host 内的 AssetWorkspace → DataHub Broker → 会话快照链路，A 股指标区迁入原 AlphaFoundry 连续工作区：基本行情、五图终端、估算筹码、资金流及五张基本面卡片。浏览器内 `asset-indicators.mjs` 确定性计算，`asset-projection.mjs` 保留真实字段和缺口；ECharts 5.5.0 / Chart.js 4.4.7 以已批准的固定本地资源随包交付。请求只增加分区来源、日期与 valuation 区块，HTTP路径、单区块刷新和会话快照边界保持；不迁 Agent 委员会、数据库或协调器，DSH仍为唯一研究执行引擎。合同见[资产页面](research-web-ui.md#资产观察工作台)与[API](architecture/research-web/04-api.md#资产观察区块刷新)。

联合升级分别锁定源码权威仓库及两个发布角色的 Git common directory/inode；发布主实例可为同 GitHub 仓库的独立 clone，不能强制搬入开发 worktree。构建源码继续来自受审 source，恢复逐角色复验身份。

显式联合升级的导航范围固定为 PR168 的五个 UI blob；其他产品仍绑定原模型服务商基线，旧控制器、v4 journal、研究执行与会话/模型数据根不变。此范围由已审操作员源码和冻结恢复包共同校验，不新增部署机制。

模型服务商后端的显式联合部署通过 `resident/model_provider_upgrade.py` 同步主实例 wheel、源码和网关绑定；version 4 全局意图先于出生占槽及主实例 journal，保留原控制器和自动兼容清单。活动/未知等待，失败恢复两端且保全原数据；详见[联合升级合同](research-web-gateway-upgrade.md#模型服务商联合升级)。

冻结恢复任务显式保留系统与既有Homebrew工具PATH，部署前验证Git LFS可用，保持原Git钩子和身份检查；不安装依赖或改变研究服务拓扑。

保留主实例版本的显式静态网关更新使用 version 3 `static-gateway`，同时核对主实例/旧网关到目标的受限差异与冻结工具身份；不改变原研究进程、自动兼容清单或恢复保护。旧主实例菜单适配保持唯一控制器，详见[网关升级](research-web-gateway-upgrade.md)。

账号资料与管理复用现有网关：菜单顶部身份进入应用内 `#/account`，管理员用户管理归入设置；登录入口保持独立。只改变浏览器路由和共用账号控制器，不新增执行服务、权限接口、数据格式或依赖。

模型服务在既有 Host/Store/凭据桥内增加命名 profile 索引与独立账号映射；旧逻辑 ref、Keychain 命名空间和 DSH 协议保持。会话与 research_task 日程保存 profile 身份，换连接不静默改旧绑定；细则见[模型服务](research-web-ui.md#模型服务商与连接)。

网关界面更新允许已审工具版本与已验收产品版本分离，复用原空池/排空/保全事务。新version 2恢复包从工具Git对象冻结，离线核对两段受限差异和实际primary；旧恢复合同、主研究进程与自动兼容白名单不变，详见[网关升级](research-web-gateway-upgrade.md)。

研究工具向供应商发送根级object参数；code/report_plan互斥仍在执行边界强制。固定DSH的SDK转换成功不等于供应商接受schema，离线检查同时经过实际pi-ai上下文和HTTP请求序列化，不调用真实模型。

系统报告进一步绑定自由分析：数值事实与公式用受控引用插入，Host从实际正文独立重建plan、声明、中文呈现及附件。新网页研究在原receipt冻结bound-analysis-v1，不能回退手工payload；旧receipt/旧报告不迁移。重复英文底稿保存于同版本审计JSON，正文与HTML/Word/PDF实际内容另核对，DSH及原research_quality判据不变。

附接网关的显式安全升级复用既有管理平面：空私有池出生栅栏、优雅 HTTP 排空和持久全请求冻结共同保护切换。主实例持续运行；恢复只处理网关源码和匹配绑定，不写业务数据，不扩大自动兼容白名单。合同见[网关升级](research-web-gateway-upgrade.md)。

Host 复用已有来源读取和证据快照，从完整网页字节提取闭合年度 GDP 布局，并保存全文 SHA、原文 span、期间和初步/最终版本。它只扩展确定性证据，不新增模型循环；不支持的布局、日期冲突和未绑定版本继续保留未核验。

允许网页取证的研究从空索引起统一使用原 research_run_script(report_plan)；后取得数值不切回手写 payload。系统从原始观测执行有界 calculations 配方，生成声明、父来源及同节笔记；Host 从实际输入重建观测并独立重算，原 research_quality 判据不变。自由分析与跨版本可比性不因此通过。仅上传的一般研究和旧 SDK 调用保持兼容，无第二执行循环。

数字与链接修复不新增执行循环：research_arithmetic 只复算有限字面算式，不能替代来源核验；report_delivery 由 Host 将当前规范内容哈希、检查回执和不可变归档绑定。UI 禁用不匹配别名并展示该检查版本，原生历史不改写。

三组FinGPT对照是默认关闭的本机验收控制器，源码快照、Host、凭据namespace及研究数据均隔离；仅测试侧适配模型接入和预算，不合并或部署原Node引擎。详见[实验合同](research-web-fingpt-comparison.md)。

正文读取复用原生研究工具与私有 Host 回调：仅接受本会话登记来源 ID，固定公共 DNS 地址并验证 TLS，有限读取进程在取消或总时限到达时回收。它不执行研究计划；DSH 仍是唯一研究引擎。Host 对规范报告实际字节建立版本与检查结果的精确关联，不能把另一版本的 passed 沿用给当前或历史报告。

AI资讯采用固定原版AIHOT API与worker、独立PostgreSQL和Host私有桥；默认关闭采集、推理和付费源，从自主库重新起刊。隔离验收不导入线上历史，不更新常驻内容；DSH继续是唯一研究执行引擎，Hot宏观及研究证据保留，重叠AI信源在未来真实闭环验收后的显式切换事务中交接。详见[自主资讯合同](research-web-ai-news.md)。

可选私网多用户模式由独立认证网关和 SQLite 账号库组成，管理员邀请用户通过固定 Tailscale HTTPS origin 登录。网关按已认证 UUID 惰性启动独立 Web/DSH pair，各自持有数据根、状态、端口、内部密钥及凭据命名空间；DSH 仍是唯一研究引擎。首版仅 macOS Native，默认最多两个驻留实例且不自动驱逐；同 UID 的受信后端不是 OS 租户安全边界。账号与部署合同见[安装指南](research-web-installation.md#私网邀请制多用户macos-native)及[安全边界](architecture/research-web/05-security-validation.md#私网邀请制账号与执行边界)。

FinGPT 三策略复用唯一 DSH loop、原生历史及现有模型凭据。Host 仅冻结每轮要求、检查实际证据与文件并保存质量回执；补查沿当前原生回合，报告版本保留在会话 outputs，不增加研究引擎或正文库。

Host元数据专项升级通过显式 `resident upgrade-host-metadata` 入口执行；自动兼容清单与固定登录控制器artifact保持。专项只接受预期旧版02c086b16、PR122四个已审Host Git blob及同一受管Git源中的精确最新master。控制源必须干净且通过merged PR/独立评审/三CI实际tree核验；未知模块、依赖、Store或Host内容变化仍拒绝。既有bridge完成空闲栅栏、lifecycle lease、journal-before-stop、健康和回滚；成功后才记录baseline审核并刷新安装基线，不搬迁数据或凭据。

macOS 可选 resident 管理平面在用户登录后监督既有 Native Web/DSH，不增加研究引擎。
控制器使用固定 artifact、GitHub exact-tree 验证、同根 wheel 切换和原生命周期 lease；
研究准入共享锁先于生命周期锁，事务 journal 保证恢复优先。依赖/持久化/未知路径不自动升级。
配置与操作见[安装指南](research-web-installation.md#macos-登录后常驻与自动部署)。


AlphaDesk AI 问答候选在 Research Web Host 下使用独立 Node 进程执行问答，沿用账号模型、DataHub、证据和报告服务。DSH 执行 Claw 与独立专业协作。入口、持久回执和切换限制见[AI 问答合同](research-web-ai-qa.md)。

本页只维护系统级边界。Research Web 的模块、协议、数据文件、安全和接口细节统一从 [Research Web 当前架构](architecture/research-web/README.md) 进入；旧平台的完整历史说明已归档。

## 当前产品边界

Mac mini 的 Docker 基座使用管理员 `rwb-docker`，dev/stage/prod 各自有身份账本、
数据/凭据/日志/cache卷和网络。dev挂载worktree，stage/prod固定不可变image ID；
唯一研究引擎与容器内 Web/DSH 回环不变。独立限额 BuildKit 和瞬时管理容器属于管理员平面，
业务与开发容器无 Docker socket。旧 Native/Docker 单实例管理合同保留，不能混用数据和账本。
资源、最短命令及 G2-G6 缺口见 [Docker 手册](research-web-docker.md)。

macOS 已存在的目标产品根可复用标准 OS 用户根中完整且已认证的不同根 Native 私有 pair。
共享 reader 的观察在真实目标 lifecycle lease 内保留目录/记录 FD 并复查，scope 退出失效；
未知与同根 writer 保留拒绝。部署节点、研究引擎、认证交换与持久 schema 不因此改变。

Docker 首装的无启动接受与首次启动分别使用同一现有生命周期入口内的 RAM 证明：前者只确认产品根缺失，后者必须实际私有 mkdir 并 pin 父目录/根 FD。证明不持久化或跨调用转移；已有根、已知容器、Native 记录或未知变化不获得 fresh 权限，部署节点与认证实现不变。

Research Workbench 当前交付的是本地优先的 Research Web，Native 与 Docker 只是同一产品的两种互斥部署：

```text
浏览器原生 UI
    ↓ 同源 HTTP / SSE
Research Web FastAPI Host（8088）
    ├─ 会话、文件、能力、DataHub、框架、集成与运维投影
    ├─ 按需签名桥 → 可选 Hot Node / PostgreSQL（原文、事件、唯一队列）
    └─ 私有 RPC / WebSocket
         ↓
项目专属 DSH Runtime（3081）
    └─ 唯一研究执行循环、历史、Skill、Tool 与子 Agent
```

- 入口：`app.research_web.main:app`。
- DSH 是唯一研究引擎；Research Web 不创建第二套 Agent 编排、聊天正文库或研究事实库。
- Native 以两个宿主进程运行 Web 与 DSH；Docker 以一个非 root 容器运行两者，仅向宿主回环发布 Web 8088，DSH 3081 留在容器内。`rwb runtime` 先按私有模式记录选择，再由 `rwb web` 按进程或容器归属管理；同一数据目录只允许顺序使用。
- Host 与 Runtime 保持回环访问边界；两种模式都不接管未知进程、容器或端口。
- macOS 启动链用私有 `install/endpoints.json` 记录健康后接受的实际回环端口。
  Native/Docker/最终模式选择共用 `run/lifecycle.lock`；元数据写锁在生命周期锁内短时获取。
  Docker 内部端口固定，只有宿主 Web 端口参与分配；可信控制 origin 的成对变更保留原 token。
- Docker 安装摘要绑定不可变 image ID、依赖锁、DSH/CJPY 与 Compose；公开启动和 Doctor 必须验证该已接受构建。构建候选使用独立 tag，启动等待真实健康后才发布选择；失败只回滚本次创建且再次确认归属的容器。
- Docker `/state` 使用私有 tmpfs，`/state/runtime` 在每次启动/重启由原认证链重建；日志单独持久绑定到 `/state/logs`，凭据仍为 `/run/rwb-secrets/private`。旧宿主状态保留，不迁移或自动清理；共享数据与 Native 路径不变。
- 基础研究不要求 PostgreSQL；启用 Hot 时，独立 PostgreSQL schema 承载原文、事件、预算和唯一持久队列。Host 桥是惰性、有界的，Hot 故障不接管基础设置或研究启动。pgvector 与旧 `app/api` 生命周期不进入 Research Web 交付；Tauri 桌面壳与桌面 sidecar 已于 2026-12-03 在第四阶段整体退场。
- 当前产品为纯 **Web-only Research Web**；桌面端资产（`src-tauri/`、`desktop/`、`scripts/desktop/`）及桌面 CI（`desktop-{verify,release}.yml`）已正式退役。

## 主要子系统

[策略验证](research-web-strategy-validation.md)在 Web Host 对账号上传的冻结日线计算描述性退出研究，保存配置、覆盖和逐笔对照。此入口仅供人工研究。

ETF工程模拟由Host内 `portfolio_decisions/` 完成确定性信号、组合裁决和事务账本，真实准入保持BLOCKED。
合同见[数据与文件](architecture/research-web/03-data-files.md#etf-工程模拟与真实准入边界)。


[产品总图与分层图册](../outputs/research-web-architecture/index.html)先展示使用者、Web / DSH 及外部系统边界；各模块卡片继续连接说明、API、源码和测试。

| 子系统 | 源码 | 职责 | 权威文档 |
| --- | --- | --- | --- |
| Web Host 与协议 | `app/research_web/*.py` | API、SSE、会话投影、文件和安全边界 | [系统与运行时](architecture/research-web/README.md) |
| 双运行时入口 | `research_workbench_entrypoint/`、`runtimes/research_web.json`、`scripts/setup_web.py` | stdlib 模式选择、统一依赖合同和两条安装链 | [安装指南](research-web-installation.md) |
| Docker 部署 | `Dockerfile`、`compose.yaml`、`docker/` | 固定镜像、单容器监督、健康和隔离挂载 | [部署与职责](architecture/research-web/01-system.md) |
| Web UI | `app/research_web/ui_frontend/`、`app/research_web/ui/` | React 19 磨砂通透工作台（壳层、8 页签设置、全量核心及辅助业务工作台与全局浮层）、共享原语/安全工具/令牌与受控原生/iframe 挂点 | [UI 合同](research-web-ui.md) |
| DataHub | `app/research_web/datahub/`、`integrations/` | 静态目录、Provider、动态选源、探测和会话快照 | [DataHub](research-web-datahub.md) |
| 研究框架 | `app/research_web/frameworks/` | Gold／Dollar 专用定义、采集、快照、评分与 Bot 绑定 | [研究框架](architecture/research-web/08-research-frameworks.md) |
| 能力与方法 | `app/research_web/capabilities/`、`skills/` | Skill、Method、Tool、Workflow 的版本与发现 | [能力管理](architecture/research-web/07-capabilities.md) |
| MCP 与自动化 | `mcp_registry/`、`mcp_runtime/`、`automation/` | 目录、受控安装/调用和定时执行 | [Research Web 架构](architecture/research-web/README.md) |
| 报告 Workflow | `report_workflows/` | 模板、底稿、运行、Excel 刷新和独立交付 | [文件与交付](architecture/research-web/03-data-files.md) |

- 第一阶段 UI（M1–M5）将壳层、导航、设计系统（`tokens.css` + T3 Code 冷色磨砂 `appearance.css` + 13 个基础组件）与 8 页签 `SettingsWorkbench.tsx` 迁入 `ui_frontend/`（编译至 `ui/shell-dist/` 并由 `shell_assets.py` 校验），通过空 DOM 插槽宿主与抽离后的 `.mjs` 控制器（`shell-bridge.mjs` 等 6 个模块）兼容既有 `.mjs` 业务模块与 `qa-dist/`，未新增后端服务、数据库或研究执行循环。历史 `app/web/` 已完成 34 文件盘点并清理 2 个零引用 Class A 死文件（`static/script.js`、`static/js/closed-loop.js`），详见 [app_web 模块文档](modules/app_web.md)。
- 第二阶段 UI（2026-12-03，R1–R4）将三大核心交互业务工作台（`FinGPTWorkspace.tsx`、`MarketWorkspace.tsx`、`AssetWorkspace.tsx`）迁入 `ui_frontend/` 并保留 `preserveFinGPT` WeKnora iframe 与全部现有 `.mjs` 导出及 `data-*` 契约；补齐设置工作台后端闭环（投递渠道删除与 SSRF-safe/限流/幂等测试发送、账号级外观偏好 `GET/PUT /api/research/appearance`、`ext_finance_mcp` 在线握手验证、进程内安全 `POST /api/research/runtime/refresh` 与管理员受控 `POST /api/server/discovery-tracking/control`）；并完成 `app/web/` Phase 2 退场（32 -> 22 个文件：删除 10 个归档/过渡模块），未新增运行节点、数据库表或第二研究引擎。
- 第三阶段 UI（2026-12-03，M1–M6，Web-only 全量组件化里程碑）将全部剩余辅助业务工作台（`IntelWorkspace.tsx`、`SimulationWorkspace.tsx`、`SkillsWorkspace.tsx`、`ReportsWorkspace.tsx`、`OperationsWorkspace.tsx`、`ProgressWorkspace.tsx`、`AccountHistoryWorkspace.tsx`、`EventLabSection.tsx`、`workspace-utils.tsx`）与全局浮层（`OverlaysHost.tsx`）迁入 `ui_frontend/src/`，配套四个纯投影桥接模块（`intel-bridge.mjs`、`simulation-bridge.mjs`、`skills-reports-bridge.mjs`、`ops-bridge.mjs`，经 `shell-bridge.mjs` 统一重导出）及 `styles/phase3-*.css` 严格令牌样式，并在 `app.mjs`（`222,782` B `<= 256 KiB`）与 `progress.mjs` 启用 `[data-rwb-react-*]` 监听守卫；主工作台消除业务 `LegacyMarkup` 运行时依赖（仅保留 `workbench.tsx` 单测回退与 `preserveFinGPT`/`[data-plugin-workspace]`/`iframe[data-native-framework]` 等受控挂点）。
- 第四阶段收官（2026-12-03，R1–R3）补齐全部手写高密度 `.market-table-scroll` 滚动容器与表头键盘可达性（`tabIndex={0}`、`role="region"`、语义化 `aria-label`、`<th scope="col">`、`:focus-visible` 焦点环及 390px 窄屏 `min-width: 0` 约束）；同时经用户明确授权完成桌面端资产（`src-tauri/`、`desktop/`、`scripts/desktop/`、`.github/workflows/desktop-{verify,release}.yml`、`pnpm-lock.yaml`）与历史 `app/web/`（`22 -> 0` 文件）整体退役，并移除 `app/api/main.py` 中指向 `app/web/` 的 `GET /` 与 `/static` 挂载（保留 `/health`、`/_version` 与 `/api/*` 后端接口及 `core/settings/` 兼容配置）。

## 数据与信任边界

- DSH 原生日志持有研究正文和执行事件；产品索引只保存归属、状态、版本、文件和审计指针。
- 用户上传、DataHub 快照、能力资源和产物使用产品数据根内的受控相对路径；普通 API 不接受任意本机路径。
- Native 密钥只进入产品设置和宿主凭据库；Docker 使用独立私有容器凭据目录，不自动跨模式迁移。迁移、日志、快照和浏览器响应均不得回填秘密。
- DataHub 的登记、配置、授权、探测、适配和当前可调用是不同事实；目录存在不等于真实连接已验证。
- 框架快照绑定方法版本和 revision；旧会话不得混用新快照。

## 兼容平台

仓库仍保留 `app/api/`（无旧 Web UI 静态/模板挂载，仅提供 `/health`、`/_version` 与 `/api/*`）、`core/`、`services/`、`data_layer/`、`storage/`、`signal_lab/` 等旧模块化单体后端代码，用于历史兼容与既有数据流程；`app/web/` 与桌面端打包（`src-tauri/`、`desktop/`、`scripts/desktop/`）已于 2026-12-03 整体退役移除。在役兼容后端代码不是当前 Research Web 的启动链或新增能力默认依赖。

兼容平台的文件级历史说明位于 [归档](archive/README.md)；仍需维护的模块合同位于 `docs/modules/`、`DATA_STORAGE.md` 和各专项文档。任何把兼容代码重新接入当前产品的工作都必须先更新本边界和 Research Web 架构清单。

## 文档与验证

- 双运行时 Python 质量整理只涉及现有文件的格式、导入顺序、显式默认值与内部类型说明。
  进程、目录、认证、控制事务和回滚的原有边界不因此改变；类型检查债务与实际生命周期证据分开记录。
- [Development Map](DEVELOPMENT_MAP.md) 映射源码区域、权威文档和测试。
- [文档门禁](research-web-documentation.md) 校验文档分类、权威唯一性、链接、退役命令、生成索引和 Research Web 架构清单。
- `.ai/reports/` 保存每次任务的真实命令、结果和架构影响；`CHANGELOG.md` 只保留用户可见变化。

2026-10-23 资产历史来源修复：HistoryJobRequest/source、HistoryJobs冻结来源配置映射及真实输入授权，recent/none经现Broker等价候选降级；Wind纯参数校验前移候选准入。asset_history.normalize_raw_rows核验CNY/share/amount声明与证券/日期后生成asset-history-raw-2；旧版与Tinysoft固定复权门不变。UI历史来源选择、初次auto/none及冻结重试沿既有Host/DataHub/快照图，无新引擎、数据库、依赖或HTTP端点。离线HTTP/执行器/快照与JS证据分别保留；真实供应商、认证浏览器及同候选Mac安装CI另验。

2026-10-23 CJPY字段字典元数据补齐仍沿原单Future/快照链，仅为已证明股票日线成交量提供share和金额原生元声明，OHLC/CNY仍未知。证据版本/hash随新Provider Result保留，旧快照、Host/DSH、规范仓bridge和部署拓扑不变，不增加请求或服务节点。

2026-10-23 规范raw单位策略落在datahub/contracts.py的typed required_semantics与broker候选准入，HistoryJobs冻结到查询/任务/块缓存/canonical；默认null沿旧合同。当前CJPY缺OHLC单位而在该策略下跳过，通用native不变。providers_cjpy逐行身份限定局部vol证据，research_snapshot_store保留静态field_dictionary_evidence及其冻结/恢复、拒绝native满足新规范合同；无新引擎、HTTP、依赖或SQLschema，原结构图仍准确。

2026-10-23 资产v6封闭部署配置绑定常驻c1a260fa与已合并PR197产品eac68068；仅此配置使用固定ZIP日志读取器，旧恢复合同和严格全账号保全不变。详见[部署合同](research-web-gateway-upgrade.md#资产筹码与精炼布局固定部署v6)。

2026-10-23：资产行情数值采用A股红涨绿跌，开高低收各自对真实前收比较；涨跌额/幅按正负着色，零、无效及缺失基准保持中性。沿原主题红/绿变量，只给数值上色；历史十字线、日周月与局部报价刷新同步，计算和冻结数据不变。


2026-10-23：资产副图扩展沿现有浏览器→Host偏好→账号Store链路：封闭15类OHLCV计算与有限数值参数，无厂商公式、模型、新服务或依赖。持久化仅显式用户保存，旧偏好不物化新默认键；原系统拓扑/数据流图准确。

## 2026-10-23：发布版本研究仓

BEA 2024Q2官方档案的有限PIT绑定与新浪利润表日期字段沿用原Host→DataHub→MarketStore，复用既有available_at/ingested_at修订、原件与冻结表；只新增Provider内部解析与受信WarehouseBinding，未新增服务、HTTP、数据根或数据库schema。通用native仍是首次观测；东财SDK/游客资金流同源且单位未知，不授予跨源等价。模块与时点范围见[研究仓](research-web-market-store.md)。


2026-10-23资产副图固定v7部署：封闭apply-assets-v7 / reviewed-asset-observation-v7，PREVIOUS=c4e953c4386c615cde89ad2d014d60c6e2959303，PAYLOAD=3a62ca1a3bff0927db681322a1ff028f08cf03cd（含PR204资产及PR203财务补齐的组合产品）。沿原version4事务、维护锁、BirthFence、64MiB严格业务索引/全账号保全及恢复；额外复用现有市场inflight空闲检查。旧v1–v6、market、模型身份和controller/evidence字节保持。锁文件7c631d4f、严格reader5c3077固定，无新依赖、HTTP、schema或权限；仍须新操作员同候选独评/完整Router/三CI/Mac安装及实际部署证明。

## 2026-10-23：BaoStock盈利能力来源

BaoStock单报告期盈利能力沿Host/DataHub/Broker/既有公开worker进入现有SnapshotSeries和可选MarketStore；不增加服务、HTTP、表或引擎。该来源原生财务数据不是新浪利润表的自动替代，公布日为日期精度，历史修订和报告期间累计口径未核验。原02/04图包含这些节点和可选仓路径，无新增拓扑。

## 2026-10-23：长期研究档案与机会预警

长期研究档案新增 Host 内的 DossierService 与个人 `dossiers/metadata.sqlite3`，仅保存不可变修订、原件引用、成果关联和保全 pin；原文仍在现有会话／DataHub Snapshots。手动扫描确定性读取冻结材料，A股持续跟踪复用 Automation 且默认关闭，当前不自动采集。研究交接为 Prompt-only，只有用户发送时绑定 receipt，继续由唯一 DSH 执行并保留原报告质量门。小创候选缺少已核验 Registry 身份，保持 unsupported；54 子弹仅为估算，真实报价、凭据、付费与部署未执行。模块及资料边界由主任务更新 02／04 图，详见[档案合同](research-web-dossiers.md)、[扫描合同](research-web-dossier-scans.md)与[小创候选](research-web-seek-alpha.md)。

今日发现组合固定部署仅在原Native操作员新增封闭profile和同一idle入口的离线零后台工作检查，复用原v4冻结/恢复与保全拓扑，无新运行节点、HTTP、数据库或第二引擎。部署合同见research-web-gateway-upgrade.md。

档案固定部署使用 `apply-dossiers`／`reviewed-research-dossiers-v1`：前版固定已核验 `5343e18d9f203a87f2d958218e4288afa527711f`，产品固定包含 PR209／PR212／PR213 的已合并主线 `1780064b712afb61ff18f2f1811650fc31fd3038`。复用原 version4 维护锁、BirthFence、Native／RuntimePool／市场及 DataHub 空闲检查、全账号64MiB业务索引与档案保全和恢复；依赖锁、DSH、自动兼容清单、凭据及付费调用保持原合同。源码、CI、实际服务切换和登录后跨会话验收分别留证，未执行的层级不标通过。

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


2026-10-24：今日发现原始资讯在原Host/Intel固定GET reader增加/radar读取，与已有事件分别时钟/失败并在账号有限缓存中投影；新news证据类型进入同一DataHub冻结与唯一DSH，不伪造event_id。只读精确地址关联是同用户预览内部核对，不新增进程、数据库、依赖或第二引擎；旧上下文字节与原质量判据保留。

## 2026-10-24：公开代理策略与原件绑定v2

匿名AK public worker在既有独立子进程中禁止requests继承系统/环境代理和netrc，清空该session及调用代理；保留4秒网络和12秒进程上限，不修改宿主或系统设置、账号SDK或TLS验证。系统最小环境并不能自动排除macOS系统代理。

中国宏观及新浪利润表的v2来源合同将原件重解析结果与完整行、字段、单位/语义、来源URL、总数、分页和参考时间逐项绑定。GDP保持年内累计/累计同比，单位仍未知，不按字段名猜亿元或百分数，也不与BEA单季QoQ SAAR归并。新浪有限snapshot和未知金额尺度、币种/累计口径、自然日披露精度保持；first_observed不等于历史PIT。旧缓存不冒充v2，旧call_id和冻结证据按原义保留。

实际取数、默认Host入仓、PG重启后的独立进程读回、第二空库恢复及最终候选验收分别见[本轮报告](../.ai/reports/2026-10-24-proxy-pit-warehouse.md)。不启用正式库，不部署现有服务或迁移外盘，无新增依赖。


## 2026-10-24：Git pending 收尾恢复

Git管理面新增 closeout-recover：默认预览不fetch；执行绑定预览、v2备份实际恢复、原引用审计/完整性及资源预算，追加epoch而保留原pending证明。只处理原证明/备份覆盖的特定Codex树快照消失，未知删除仍拒绝。不新增产品服务、HTTP、依赖、研究引擎或租户权限，常驻活动任务门不变。 Python revalidate只观察退休目录/剩余任务对象，并经原ManagedCaches检查20GiB合计预算，不重放目录或卷删除；实际恢复、CI和Mac安装另证，Windows/Linux原生仍交接对应设备。步骤见AGENT_WORKFLOW的pending finalization重新核验。

已正式完成的其他任务分支/worktree退休仅作为另一种独立证据接纳：唯一精确managed归属、同仓库/remote、CI与独评、最终证明和资源回执均complete、旧提交至声明tip/最终候选/主线祖先链成立；四原件字节与哈希固定到epoch。pending/未知owner、目录重现、归属不唯一仍拒绝，不递归调用他任务status或操作其资源。preview同时禁止Git隐式lazy fetch及replace映射；fsck失败输出退出码/信号与输出摘要哈希，不输出对象内容。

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

本轮最终仅交付已核实CJPY股票报价单位传播及对应回归；不新增Native部署模式。未合入、未上线的V10草稿从最终diff撤下，旧提交和CI按原身份留存，统一恢复与新组合部署由独立受审流程负责。

## 2026-10-28：T3九包与自有方法的执行闭环

九包纯核、三owned原件动作和C2源版本预处理在现Host/能力目录内冻结，继续由唯一DSH与固定sandbox执行。新增私有完成桥将真实supervisor结果送回Host，独立读回原件/完整制品后才登记saved，原报告质量另验；C2由Host执行、Native消费。C6来源选择的preview为纯只读，freeze沿原intent/lineage，未知不重跑。05能力流图已补实际完成与验证关系；无新进程、队列、数据库或供应商alias，原八场景及18 gated保持。实现入口见[开发地图](DEVELOPMENT_MAP.md)及[组合包](research-web-research-packs.md)。T4/T5仍待实施，静态140映射不认证运行、真实来源、模型质量或最终CI。
## 精确维护作业身份（2026-10-29）

现有 resident 层新增只读 `ExactJobBinding`，固定原生产目标，或由已登记私有根及独立已审
artifact 摘要绑定演练 label／plist／domain／端口。它不创建服务、分配端口或授予效果权限，
生命周期仍由原维护上下文与 intent 执行；没有新 HTTP、数据库、研究引擎或编排循环。
拓扑不变，旧实例的加载策略与 Wind 历史 UNKNOWN 不因此提高资格。
合同与验收边界见 [维护作业身份 v3](research-web-maintenance-job-identity-v3.md)。

### 外部宿主与 RWB 仅服务模式

macOS 私网网关可显式选择每账户 Web 单进程。WeKnora Runtime 是首个外部研究执行候选，RWB 保留账户、数据、证据和看板。仅服务 Host 无 DSH transport、回调或运行恢复。见[安装合同](research-web-installation.md#macos-私网仅服务模式)。

### 私网仅服务主账号

常驻网关可以复用原主账号目录和 Web 端口，由旧生命周期锁保护唯一写入方。预登记 WeKnora HTTPS 回调使用独立主机。

## FinGPT 原生工作台替换

FinGPT 沿原多用户网关接入固定 WeKnora 完整前端，保留 RWB 导航和逐账号身份；固定单 client 的原生 OIDC/userinfo 桥不授予数据权限，DataHub 仍走原 MCP OAuth。既有 nginx 仅允许原生 nonce Cookie 并限制嵌入来源，不新增运行服务。旧聊天在原联合升级停止阶段按显式参数删除，数据和正式报告保留；见[工作台合同](research-web-fingpt-workspace.md)。
