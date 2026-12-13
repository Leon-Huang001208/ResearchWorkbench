# A 股全历史严格 PIT 实证投研与动态决策系统 V2 完整蓝图（终极对齐版）

> **文档状态**：V2 完整需求对齐与渐进式可执行总纲（已做全系统查缺补漏；当前**尚未开工**，待用户审阅确认后按里程碑逐步推进）  
> **创建 / 修订日期**：2026-12-13  
> **已上线 V1 基线**：`master` `8df34336acb5299498761e4dd7dc11f7fcb1e696`（PR #443 已合并并部署至 Mac mini 常驻槽位 `8df34336-20261213T032630Z`）  
> **前置基线文档**：[V1 总纲](./2026-12-13-a-share-full-history-attribution-and-allocation-master-plan.md) · [Phase 0 盘点报告](./2026-12-13-phase0-data-audit-report.md) · [国金 Phase 1–4 评审](../../.ai/reports/2026-12-03-gjresearch-phase1-4.md)  
> **宿主平台与范围**：Mac mini（macOS 主开发、外置盘数据湖与常驻服务）；Windows / Linux 原生平台验收按项目规则独立交接，不阻断本机任务。  
> **执行哲学**：绝不追求“一次性憋个大招全做完”。全工程拆分为 **6 个独立可交付里程碑（M1 → M6 · 共 32 个原子工作包）**，**每完成一个里程碑就立刻产生真实可用价值、通过全门禁、合并上线并可随时暂停或续跑**。

---

## 一、V1 已交付基线、既有缺口与本次查缺补漏全景

### 1.1 V1 已完成并在线运行的真实资产（100% 实测基线）

| 模块 | 当前已达成实测基线 | 线上 / 盘面位置 |
| :--- | :--- | :--- |
| **全市场日线与龙虎榜底盘** | 全部 **5,584 / 5,584** 只在市 A 股（沪 2,320 + 深 2,906 + 北交 `920xxx` 358，含 ST/*ST 与次新），**17,715,373** 行日线 + 31 申万一级 + 20 跨资产 ETF + 6 大基准指数 + 12 宏观/期货序列 + **204,135** 行龙虎榜（2015–2026） | `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.duckdb` + ZSTD Parquet |
| **全市场 10 核严格 PIT 量化层** | **5,377,347** 次形态触发（5,539 股）→ 42 张概率卡；**511,788** 段双级波段（5,511 股）；**101,211** 次深跌三分化事件；F5 15 项指标 + 滚动 PIT 筹码峰 `<1e-8` / `<1e-12` 对拍通过；L1–L3 跨资产配置 + 三档回测 | `research_engine/` |
| **线上 Web & MCP 入口** | 个股 F9 新增第 8 个「PIT实证」标签页与 `GET /api/research/assets/pit-insights`；`/mcp/harness` 挂载 6 项只读 `rwb_pit_*` 工具；5 册研究手册 + 交互看板 + 17 项 `empirical-institute` Skill 文件 + 33 位大师实证附录 | Mac mini 常驻 `8088` / `8089`（`8df34336`） |
| **仓库既有可复用资产（前序窗口沉淀）** | RWB 自带 `local_store/`（治理 6 表与 5 级 PIT 口径）、DataHub 10 大域 47 工具及 `_local_store_read` 读穿钩子、[StockResonancePanel.tsx](../../app/research_web/ui_frontend/src/StockResonancePanel.tsx)（7 维共振）、国金移植骨架（`llm_wiki/vault.py`、`kb_classify.py`、`announcements_lhb.py`、`wyckoff.py`、`finboard/`、`model_updater/`、`framework_evolution/`、`quant_audit/`） | `app/research_web/` |

### 1.2 V1 遗留的 6 大主缺口（已确认纳入 V2）
1. **底层双仓割裂与增量闭环未真通**：`local_store`（`market-data`）与 `a_share_research_lake` 两套并行；日线写死 `close_qfq` 存在分红除权断层风险；缺 `sync_gaps` / `data_catalog`；尚未实测「收盘增量 → 重算 → 原子替换 → F9/MCP 实时可读」闭环。
2. **全市场 5,584 股基本面/股东/商业数据未补全**：`financials_pit` 仅 46 股、`holder_count_pit` 仅 42 股、`macro_series_pit` 仅 12 条；缺国家队/十大股东、历史分析师一致预期、CNE6、两融、解禁回购、产业现货高频与历史重大事件时间轴。
3. **17 项实证 Skill 未接入能力中心 UI & 线上未真机验收**：尚未注册进 [institute.py](../../app/research_web/capabilities/institute.py) / `CapabilityCatalog` 与 Specialist 多 Agent 路由；F9 视觉与 `/mcp/harness` 真 PAT 尚未真机实测。
4. **研报/快讯知识库尚未落地防雪崩增量图谱**：1,896 份 PDF、31 申万行业周期库、小红书 157 博主（3,228 帖 / 3,323 claims）与经典书籍仍为 V1 摘要级，缺「逻辑随时间演变（Era 链）」与「统一收件 → 1-Hop 单跳更新」机制。
5. **国金金工路演全套资产尚未全量审查改写**：`skills-20261120.zip` 中尚有 7 个分包未评测、PPTX 中 4 大高频分析报告 Skill（ETF/基金/个股7章复盘/业绩点评）未用你的底层仓重写、微信/文件自动摄入 Bot 未建。
6. **单形态胜率天花板与「动态常胜框架库」尚未成型**：单技术形态裸跑全市场胜率仅 40%–59% 且样本外易漂移，缺「自下而上跨流派揉杂实证 → 带强制空仓开关的精品框架库 → 顶层动态框架调度器」及 `quant_audit` R1–R10 门禁联动。

### 1.3 本次全面查缺补漏新增的 7 个实战关键拼图（防翻车硬组件）
1. **【数据防毒门禁 DQ Firewall】**：自动增量同步前强制拦截 6 类脏数据（0/负价、复权因子突跳、涨跌幅越界、财报元/万元量级错乱、时间戳未来穿越、缺失主键），异常记录进隔离表 `dq_quarantine` 并阻断覆盖现役仓。
2. **【排雷一票否决门 Hard Veto Gate】**：针对 A 股永久本金损失雷区（面值退市风险、财务造假/立案调查、高比例质押爆仓、审计非标、商誉/现金流断裂、可转债强赎/违约预警）设立独立硬否决层——**无论 7 维技术与预期差多漂亮，触雷直接一票否决（建议仓位 0%）**。
3. **【流动性、冲击成本与容量约束】**：为每套框架与单股诊断内嵌成交额门槛（如 20 日均成交额）、单日冲击成本估算、涨跌停锁死风险评估，杜绝“回测买进卖出很美、实盘小微盘/北交/ST 根本出不去”的纸面富贵。
4. **【组合级相关性与风险预算器（Portfolio Risk Budget）】**：在单股 7 维之上增加组合层面风控——实时约束**单行业暴露上限、单主题集中度上限（防 5 只股全押同一算力因子）、风格暴露与月度组合回撤熔断（如触及 -8% 自动降总仓半档）**。
5. **【实盘 / 模拟交易复盘账本（Trade & Decision Journal）】**：记录你每次真实或模拟买卖的「下单时 7 维快照 + 当时激活的框架 ID + 当时知识库 Era 逻辑 + 预设止损底线」，成交后自动比对实盘滑点、是否违背纪律（如红灯期手痒交易/未执行止损），反哺迭代你的个人常胜框架。
6. **【三档算力与 LLM Token 成本治理】**：把 90% 确定性计算交给 L0 零成本 Python/DuckDB/FTS5，日度去噪/拆条走 L1 低成本批处理并设每日预算上限，仅在复杂研报深度解构、逻辑范式切换（`Regime_Shift`）与 7 维深度投委会裁决时调用 L2 旗舰推理。
7. **【数据与知识双版本可回滚快照】**：每次大规模增量更新或框架重算采用「临时构建 → 校验通过 → 原子切换」，保留至少 1 个上一健康版本，任何一步报错 1 秒回滚，绝不破坏线上 8088 / 8089 服务。

---

## 二、全系统 7 条不可妥协的工程与投研铁律

1. **第零号 PIT 时间因果铁律**：所有非行情事实（财报、预期、股东、宏观、公告、研报、社媒）必须严格具备 `business_date + available_at + pit_basis`；月度宏观强制按统计局/央行实际发布滞后日偏移；波段切分仅做结果标签，任何信号、归因与回测严禁 `available_at > T`。
2. **凭据与权限零绕过**：严禁读取或绕过 OS Keychain；访问 RWB 内置商业数据（Wind / 天软 / 国盛 / 华源 / 国金）只允许经用户显式提供的可吊销只读个人 PAT（`rwb_pat_*`）通过 `/mcp/harness` 或本机既有授权只读接口，绝不把秘密写入代码、日志或 Git。
3. **底层物理实体与上层工具契约解耦**：底层存储按金融实体本质建表（日线不复权 OHLCV + 独立 `adjustment_factors`；EDB/因子/产业链用窄长表），DataHub 工具只作为上层薄适配器，确保未来工具改名、合并、拆分或改 JSON 结构时**底层几千万行数据一行不用重拉**。
4. **知识库防雪崩与可重构铁律**：物理 1 大图谱 + 最多 2 层浅目录 + 全局稳定短 ID（`node_id`）+ YAML 多维分类 + **严格 1-Hop 单跳写入** + 周度 **单向 DAG 汇总** + `atom_id` 幂等锁 + `wiki_index.sqlite` 双轨秒查；杜绝链式更新爆炸、死循环与目录重分类断链。
5. **数据防毒与策略防过拟合铁律**：入库必过 **DQ Firewall**；任何候选投资框架必须通过 **T+1 / 涨跌停 / 真实成本回测 + `quant_audit` R1–R10 独立样本外单次门禁**，不合格直接淘汰，绝不展示过拟合假胜率。
6. **依赖隔离与仓位纪律**：离线分析/PDF 解析依赖统一隔离在 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/.venv`，新增 Python 包必先征得用户同意；不污染 RWB 生产 `requirements/web.lock`。
7. **RWB 代码合规与受管交付**：改动 `app/research_web/` 必须在独立 Git worktree 完成，严守 `UI_STANDARDS.md`（零新增裸色/裸像素债）、同步 `architecture-map.json` / `04-api.md` / `api-reference.json` / `ci_scope.py` / `select_ci_pytest_shard.py`，经 GitHub Actions 全绿后合入 `master` 并通过 `./rwb resident deploy` 上线。

---

## 三、全系统双脑全景架构（数值仓 × 知识图谱 × 动态决策大脑）

```mermaid
flowchart TD
    subgraph IN["多源输入层"]
      S1["公开与授权行情/基本面/宏观<br/>BaoStock · AKShare · PAT受管商业源(Wind/天软/国盛/华源/国金)"]
      S2["非结构化情报与外部智慧<br/>1896 PDF研报 · 微信/飞书Bot · 热文件夹 · 公告纪要 · 小红书 · 经典书籍"]
    end

    subgraph LEFT["左脑：选项 A 统一结构化数值仓（单一事实源 · DuckDB + Parquet）"]
      DQ["DQ Firewall 数据防毒门<br/>6类硬校验 · 异常进 dq_quarantine"]
      B1["19 张标准实体表 + 6 张治理元表<br/>bars_daily_raw + adjustment_factors 分表<br/>bars_minute_raw 按需热缓存"]
      DH["DataHub LocalDataReader 读穿引擎<br/>历史毫秒读本地 · 当日/缺口按日历回源 · 实时直连"]
      G1["Gold 实证衍生层<br/>F5 15指标/筹码峰 · 42形态 · 51万波段四维归因 · 31行业周期"]
      DQ --> B1 --> DH
      B1 --> G1
    end

    subgraph RIGHT["右脑：多域分治 research-wiki 知识图谱（复用 vault.py + kb_classify.py）"]
      INT["00-intake/ 统一收件与分拣台<br/>日度去噪 · 原子化拆条(atom_id幂等锁) · 轻量溯源卡"]
      WIKI["2层浅目录 + 稳定 node_id + YAML 多维分类<br/>宏观 · 策略 · 31行业/二级 · 主题 · 重点公司 · 方法论打假<br/>双区结构：当前活逻辑 + 历史 Era 逻辑演变链 + Snapshot"]
      IDX["wiki_index.sqlite 双轨秒查<br/>元数据关系边 + FTS5 全文索引 · 周度单向 DAG 汇总与 Lint"]
      INT -- "严格 1-Hop 单跳写入" --> WIKI --> IDX
    end

    subgraph BRAIN["决策与实战大脑（服务真实买卖、仓位与复盘）"]
      VETO["排雷一票否决门 Hard Veto<br/>退市/造假/质押/流动性锁死红线"]
      RES["RWB 7 维共振引擎<br/>基本面 · 景气 · 资金筹码 · 政策事件 · 情绪题材 · 量价技术 · 系统风险"]
      LIB["自下而上实证常胜框架库（8–15 套精品）<br/>过 quant_audit R1-R10 · 含顺风土壤 + 强制空仓开关 + 性格画像"]
      META["顶层动态框架调度器 Meta-Regime Router<br/>识别当下市场阶段 → 激活顺风框架 / 关停逆风框架"]
      PORT["组合级风险预算与实盘复盘账本<br/>行业/主题相关性上限 · 回撤熔断 · 交易纪律复盘"]
      VETO --> RES
      LIB --> META --> PORT
      RES --> PORT
    end

    subgraph OUT["多端交付表面"]
      UI["RWB Web：能力中心(百级原子Skill) · F9七维共振&PIT实证 · 专题看板"]
      MCP["/mcp/harness 只读 MCP（供 Codex / Antigravity / Claude Code 共用）"]
      AUTO["Mac mini 日/周增量刷新 + 策略衰减告警 + 周度配置简报"]
    end

    S1 --> DQ
    S2 --> INT
    G1 --> RES
    G1 --> LIB
    DH --> UI
    DH --> MCP
    IDX --> RES
    IDX --> UI
    IDX --> MCP
    PORT --> UI
    PORT --> MCP
    PORT --> AUTO
```

---

## 四、左脑详细设计：选项 A 统一标准仓、DataHub 读穿与 DQ 防毒门

### 4.1 一次锁死的 4 条防返工底线（`Stage M1` 建立）
1. **统一规范证券代码**：`000001.SZ` / `600519.SH` / `920000.BJ` / `00700.HK` / `AAPL.US` / `801010.SI` / `AU0.FUT`。
2. **行情不复权与复权因子彻底分表**：`bars_daily_raw` 只存原始不复权 OHLCV，独立建 `adjustment_factors(symbol, trade_date, adj_factor, ex_div_date, source)`；查询或回测时按需动态算前复权/后复权，彻底根除分红除权破坏增量的问题。
3. **K 线粒度分层**：`bars_daily_raw` 全市场 5,584 股 + ETF + 指数 + 期货 **全历史落库**；`bars_minute_raw`（5m/15m/30m/60m）采用**「F5 现查近窗口热缓存 + 核心宽基/自选重点池按需增量」**，绝不盲目全市场搬运 30 亿行 1 分钟线。
4. **双时态与 5 级 PIT 口径**：所有非行情事实表强制 `business_date + available_at + pit_basis`（复用 `local_store/models.py` 5 级定义：`official_release` / `official_archived_release` / `vendor_native` / `first_observed` / `derived_reference`）。

### 4.2 对齐 DataHub 10 大域 47 工具的 19 张核心表 + 7 张治理/防毒表

| DataHub 业务域（工具数） | 对应 DataHub 规范工具 | 物理标准表（Bronze / Silver，按金融实体建表） | 读穿策略与增量方式 |
| :--- | :--- | :--- | :--- |
| **`stock_data`（11）** | `search_assets`, `get_trading_calendar`, `get_stock_quote`, `get_stock_kline`, `get_stock_profile`, `get_stock_financials`, `get_stock_holders_events`, `get_stock_flow_margin`, `get_stock_board`, `get_stock_consensus`, `get_stock_risk_metrics` | `dim_assets`、`trading_calendar`、`bars_daily_raw`、`bars_minute_raw`、`adjustment_factors`、`financial_records_pit`、`holders_events_pit`、`flow_margin_pit`、`consensus_pit`、`risk_metrics_daily` | 历史日线/财务/股东/龙虎榜/预期毫秒直读本地；当日/缺口按交易日历仅回源补拉；`get_stock_quote` 与 `refresh=True` 强制直连上游 |
| **`fund_data`（3）** | `get_fund_quote`, `get_fund_kline`, `get_fund_detail` | 复用 `dim_assets`、`bars_daily_raw`、`adjustment_factors` + `fund_records_pit` | ETF 与公募净值/份额增量落库，实时净值直连上游 |
| **`index_data`（4）** | `get_index_quote`, `get_index_kline`, `get_index_profile`, `get_industry_classification` | 复用 `dim_assets`、`bars_daily_raw` + `industry_membership_pit` | 申万/中信历史成分带生效起止区间，严防行业穿越 |
| **`bond_data`（3）** | `get_bond_market_data`, `get_bond_basicinfo`, `get_bond_issuer_financials` | `bond_daily_raw` + 复用 `dim_assets`、`financial_records_pit` | 国债/可转债/信用债行情、强赎与发行人财报 |
| **`financial_docs`（7）** | `search_announcements`, `get_financial_news`, `get_intel_feed`, `search_research_reports`, `read_research_report`, `get_earnings_transcript`, `search_wechat_articles` | **轻量元数据与重大事件表**：`doc_metadata_index`、`event_timeline_pit`（**不囤海量 PDF/快讯原文**，逻辑与观点蒸馏沉淀进右脑 `research-wiki`） | 历史重大事件与溯源索引读本地；日常全文检索走 DataHub 上游 |
| **`economic_data`（3）** | `get_economic_series`, `get_economic_calendar`, `get_macro_allocation_signals` | `macro_series_pit`、`economic_calendar_pit`、`macro_allocation_signals` | 窄长表 `(series_id, business_date, available_at, value, pit_basis)`；月度数据强制加官方披露滞后日偏移 |
| **`derivatives_data`（5）** | `get_futures_kline`, `get_futures_positions`, `get_option_chain`, `get_commodity_spot`, `get_commodity_fundamentals` | `derivatives_daily_raw`、`commodity_spot_fundamentals_pit` | 期货主连/持仓 + 猪/能繁母猪/蛋/煤/铜/锂/油现货与库存 |
| **`industry_alt_data`（3）** | `get_industry_chain_metrics`, `get_prediction_market_odds`, `get_global_fund_flows` | `industry_alt_series_pit` | 窄长表承载 DRAM/NAND、光模块 CapEx、南向与全球资金流、IPO 抽血账本 |
| **`quant_factor_data`（5）** | `search_quant_factors`, `get_quant_factor_values`, `get_risk_model`, `get_quant_portfolios_signals`, `search_quant_papers` | `quant_factor_catalog`、`quant_factor_values`、`cne6_risk_daily`、`rotation_signals_daily` | 按需落盘高频核心因子、CNE6 风格收益与国盛风格/行业「赔率×趋势×拥挤度」轮动表（绝不搬运华源 73.9 亿行全表） |
| **`analytics_data`（3）** + 治理防毒 | `get_database_schema`, `query_database_table`, `query_external_dataset` | **治理 6 表 + 防毒表**：`data_catalog`、`sync_runs`、`sync_watermarks`、`sync_checkpoints`、`sync_gaps`、`raw_originals`、`dq_quarantine` | 参考国金 MCP 元协议自省与 RWB `local_store` 治理契约 |
| **Gold 实证衍生层** | `/mcp/harness` 6 项 `rwb_pit_*` 工具 & F9 `pit-insights` | `market_regime_daily`、`pattern_events_pit`、`pattern_probability_cards`、`waves_dual_level`、`sector_divergence_events`、`veto_flags_daily`、`wisdom_verification_cards`、`framework_backtest_ledgers`、`trade_decision_journal` | 由标准底层物化，原子发布至 DuckDB / ZSTD Parquet |

### 4.3 DQ Firewall（数据防毒 6 项硬校验）
每次增量写入前自动执行，任一硬错误将脏批次隔离到 `dq_quarantine` 并保留上一健康快照：
1. **价格合法性**：`open/high/low/close > 0`，`low <= min(open, close) <= max(open, close) <= high`，成交量/成交额非负；
2. **复权因子连续性**：非除权日 `adj_factor` 不得发生无公告突跳（> 0.5% 变化必须匹配分红送转记录）；
3. **涨跌幅与板块制度一致**：按主板 10% / ST 5% / 双创 20% / 北交 30% / 新股无限制核验极端异常跳变；
4. **财报量级与 PIT 日期守恒**：`available_at >= stat_date` 且不得晚于当前真实日期；同公司相邻季报营收/净资产量级突变超 100 倍（典型“元 vs 万元”错位）自动拦截人工复核；
5. **宏观月度滞后守卫**：月度 CPI/PPI/M1/M2/社融/PMI 的 `available_at` 必须满足统计局/央行次月披露偏移；
6. **主键与缺口账本对账**：写入后自动扫描 `trading_calendar` 核验停牌 vs 真漏数，真漏数写入 `sync_gaps` 等待自动回补。

---

## 五、右脑详细设计：防雪崩、可重构的 `research-wiki` 多域知识图谱

直接复用并升级仓库已有骨架 [app/research_web/llm_wiki/vault.py](../../app/research_web/llm_wiki/vault.py) 与 [app/research_web/research_skills/kb_classify.py](../../app/research_web/research_skills/kb_classify.py)，存放在 `/Volumes/WorkDisk/Data/RWB/research-wiki/`（Obsidian 原生可视化打开，同时通过索引给 RWB 多 Agent 与 `/mcp/harness` 毫秒检索）。

### 5.1 浅目录 + 稳定 ID + YAML 多维分类（解决「拆细不碎 + 改分类零断链」）
- **物理上 1 个统一图谱大库，最多 2 层浅目录**：
  - `00-intake/`（统一收件与分拣中转台：`daily-briefs/`、`sources/`、`dispatch-log.md`）
  - `01-macro/`（按细专题独立页面：美联储利率、中国信用流动性、央行购金与黄金、大宗周期、地缘政策、美港A机制差异…）
  - `02-strategy/`（牛熊与泡沫五阶段、赔率×趋势×拥挤度轮动、跨行业定价锚、国家队/机构/游资/玄学/踩踏博弈…）
  - `03-industries/`（全部 **31 个申万一级行业** + 按研究深度自然生长的二级细分如 `半导体-存储`、`光通信-光模块`、`生猪养殖`…）
  - `04-themes/`（横切概念/主题页：AI 海外算力链、国产替代、红利低波、机器人…只存主线催化逻辑 + `[[node_id]]` 指向行业/公司，绝不复制数据）
  - `05-companies/`（重点公司 `代码-简称/` 三页制：沿用国金 `深度一页纸` / `最新变化与核心分歧` / `立场与观点`）
  - `06-methodology/`（42 形态与 F5 指标法则、33 大师 A 股验真、20+ 经典书籍蒸馏、小红书 157 博主与卖方打假红黑榜）
- **稳定 ID 寻址（绝不写死文件路径）**：每页 YAML frontmatter 含全局不变短 ID（如 `id: ind_optical_module`、`id: co_300308`、`id: macro_us_fed`），所有链接统一写 `[[ind_optical_module|光通信-光模块]]`；行业/二级/主题多维归属全写在 YAML 字段（`sw1` / `sw2` / `themes` / `entities`）里——**以后换分类、拆二级、跨主题挂靠只改 1 行 YAML + 1 秒重建索引，全库零断链！**

### 5.2 逻辑随时间演变机制：双区结构 + 范式演变链（Thesis Era Chain）
每个行业页、主题页、公司页强制分上下两区：
- **上半区 `Current Active Thesis（当下活逻辑）`**：此刻市场真正在交易的核心驱动、关键跟踪指标、当前估值锚、核心多空分歧、失效底线。
- **下半区 `Thesis Evolution Ledger（历史逻辑演变账本，只追加不删改）`**：按时间段切分为独立 **Era 卡片**（记录某阶段的增长驱动、估值锚、主导催化、结束/切换触发信号与历史复盘链接）。
- **4 选 1 增量变更路由**：
  1. `Reinforce`（强化当前 Era）→ 增加证据计数与最新数据；
  2. `Marginal_Delta`（边际变化 / 新分歧）→ 追加至带日期的分歧时间线；
  3. `Regime_Shift`（逻辑范式切换）→ 冻结旧 Era、开启新 Era、强制自动落一张带日期的 **`Snapshot` 历史快照**；
  4. `Falsified`（逻辑证伪）→ 标记 `FALSIFIED` 并回填数值仓真实 PIT 涨跌结果。

### 5.3 每日增量四步防雪崩闭环 & 双轨秒查索引
1. **Step 1：统一收件（`00-intake/`，先不预分类）**——多入口汇聚：每日新增研报摘要/深度 PDF、重大快讯/公告、电话会纪要、小红书新增帖、微信/飞书 Bot 转发文件、本机热文件夹、数值仓当日异动信号。
2. **Step 2：L0/L1 去噪与原子化拆条**——过滤 80%+ 重复噪声，拆成带唯一哈希 **`atom_id`**（幂等防重复锁）与严格信源分级（`official_filing / datahub_snapshot / broker_report` 可引精确数字；`meeting_note / news / social` 只取机制与观点）的原子情报卡，生成当日 `00-intake/daily-briefs/YYYY-MM-DD.md`。
3. **Step 3：严格 1-Hop 单跳扇出写入 + 周度单向 DAG 汇总**——由增强版 `kb_classify.py` 路由器将每条原子情报**仅写入 1～2 个直接归属叶子页**（绝不沿 `[[wikilink]]` 递归改第二跳，彻底消灭雪崩与循环）；上层汇总页（一级行业总览/主题总览/策略总览）仅在**每周一次的单向 DAG 任务**中由下向上归纳（`公司 → 二级行业 → 一级行业 → 主题/策略`）。
4. **Step 4：1 秒同步 `wiki_index.sqlite`（元数据关系边 + FTS5 倒排索引）**——Agent 与 RWB 查知识库时 5 毫秒精确定位最相关的 3～5 页再读正文，万页不卡、上下文极度干净；每周跑 `audit_vault` 检查断链/孤页/90天未复核 Era/T+60 预测验真对账。

### 5.4 L0 / L1 / L2 三档算力漏斗与盘中/盘后/周频调度规则
为避免「5,584 股 + 海量快讯/研报/盘中盯盘」烧穿大模型 Token 预算或拖垮本机，全系统强制执行三层漏斗：

| 层级 | 执行算力 | 负责内容（工作量占比） | Token 预算 |
| :--- | :--- | :--- | :--- |
| **L0 确定性计算层** | 纯本机 Mac mini Python / DuckDB / SQL / 正则 / FTS5（**零大模型调用**） | **承接 90% 重体力活**：① 全市场 5,584 股秒级扫描（排雷一票否决 + F5 15 指标 + 筹码峰 + 42 形态 + 因子与常胜框架筛选）→ 漏斗筛出当日 **Top 20～50 只候选池**；② 快讯/公告/新闻去重滤噪（过滤 80%+ 重复口水快讯）；③ `mineru`/`pdfplumber` 本地提取 PDF 文本、表格 CSV 与图表切图；④ **盘中分钟/小时级盯盘**（仅盯持仓股、自选股、止损位、逃顶预警与重磅突发关键词） | **0 Token（免费）** |
| **L1 轻量批处理模型层** | 低成本快速模型（设每日 Token 硬上限封顶） | **仅消化 L0 滤净后的少量有效增量**（每日 ~50–100 条高价值事件/公告/研报摘要）：原子化拆条、实体抽取、变更分类（`Reinforce` / `Marginal_Delta` / 疑似 `Regime_Shift`）与 1-Hop 写入叶子页 | **极低（硬预算封顶）** |
| **L2 旗舰深度推理层** | 强推理大模型（高价值低频次按需触发） | **每日仅出手数次至十余次**：① 精拆高价值深度研报（逻辑链 + 图表含义解构）；② 审定疑似 `Regime_Shift`（逻辑范式切换）并生成 `Snapshot` 快照；③ 对 L0 筛出的 **Top 5–10 高共振标的** 或用户点名标的跑完整「7 维共振 + 多 Agent 投委会深研」 | **按需精准触发** |

- **三频分工**：① **盘中（分钟/小时级，可选）**：全程只用 **L0 纯代码** 盯持仓/自选/止损与重磅突发，绝不对 5,584 股高频调大模型；② **盘后（每日 1 次）**：L0 全市场增量同步与漏斗初筛 → L1 生成当日 `daily-brief` 并 1-Hop 更新叶子页 → L2 精选深研；③ **周末（每周 1 次）**：单向 DAG 上层汇总 + `wiki_index.sqlite` 巡检 + 策略衰减监控 + 下周动态框架调度简报。

### 5.5 研报 PDF 混合精读、图表活指标反哺「逻辑模块」与 `ExcelRelay` 底稿闭环
1. **PDF 怎么读（先结构化转档，再分级精读，不盲目全量直喂大模型）**：
   - **L0 批量转档**：用 `mineru-pdf-extractor` / `pdfplumber` 将 PDF 转为干净 Markdown + 抽取结构化表格 CSV + 单独切出每一张研报图表图片；
   - **语义去重与价值分级**：整合本地 1,896 份 PDF + 华源 `quant_paper`（4,190 篇金工论文与图谱）+ 国金/国盛研报 + 知丘（严守白天作息与防风控限流，绝不暴力扫库），先剔除重复观点与简评，只对**深度报告、行业框架、周期拐点、金工实证**做 L1/L2 精读；
   - **图表解构四要素**：对每张高价值图表提取「① 横纵轴与指标定义；② 底层数据源（对应 DataHub/EDB/Wind 哪个字段）；③ 因果逻辑与领先/滞后月数；④ 适用条件与失效情形」，写入对应 `research-wiki` 页面并沉淀为可复现图表规范 `chart_spec.json`。
2. **反哺升级 RWB 现有「逻辑模块（`frameworks/` + `finboard/`）」**：
   - RWB 现有 [app/research_web/frameworks/embeds/](../../app/research_web/frameworks/embeds) 目前仅含约 10 个静态 HTML 页面（`gold`、`dollar`、`bond-framework`、`memory-chips-60`、`inference-chips-42`、`model-hardware-chain` 等）；
   - V2 结合仓库既有动态看板引擎 [app/research_web/finboard/](../../app/research_web/finboard) 与统一本地 DataHub 仓，把从深度研报中提炼并验证有效的图表与指标**转化为自动更新的数据驱动活图表**，持续迭代扩充到宏观、策略与 31 行业逻辑模块中（旧图不好看或出现更强领先指标时直接增量升级版本，无需手工画死 HTML）。
3. **Wind 插件 + `ExcelRelayClient` 投研底稿闭环**：
   - 直接复用仓库已有 [app/research_web/model_updater/updater.py](../../app/research_web/model_updater/updater.py)（含 `audit_workbook_formulas` 与支持 `refresh_wind=True` 的 `ExcelRelayClient`）；
   - 建立标准化 **投研 Excel 模板库**（重点公司三表盈利预测底稿、行业供需平衡表底稿、宏观/大类配置指标底稿、研报核心图表复现底稿，支持内置 Wind 函数如 `WSD/WSS/EDB` 或本地仓导出区）；
   - 财报季或定期刷新时：`model_updater` 安全更新假设并检查公式/资产负债表配平 → 含 Wind 公式的底稿一键经 `ExcelRelayClient` 交由已装 Wind 插件的 Excel 真机刷新重算 → 校验通过后归档新版本并把关键指标反哺写入 `research-wiki` 与「逻辑模块」。

---

## 六、国金金工路演全套资产（19 个 zip + PPTX 4 大报告 + 微信 Bot）全量审查改写清单

全部 24 项逐一评审并把底层数据源 **100% 替换为你的选项 A 统一 DataHub 本地仓 + `research-wiki`**：

| 分类 | 项目清单 | 审查重点与改造策略 | 替换后底层依赖 |
| :--- | :--- | :--- | :--- |
| **A. 已落骨架深度升级（9 项）** | `llm-wiki`、`kb-classify`、`announcements_lhb`、`wyckoff`、`investment_masters`、`gj-framedistill`、`finboard`、`model_updater`、`quant_audit` | ① `llm-wiki` / `kb-classify` 升级为第五章的浅目录+稳定 ID+1-Hop+Era+双轨索引；② `wyckoff` / `announcements_lhb` / `finboard` 全部改读统一本地仓；③ **`quant_audit`（R1–R10）直接挂载为 `research_engine` 回测的强制准入门禁** | 选项 A 统一仓 + DataHub + `research-wiki` |
| **B. 未审查 zip 分包逐一评测（7 项）** | `mineru-pdf-extractor`、`tencent-meeting-minutes`、`active-quant`、`jinmen-finance-render-md`、`excalidraw-skill`、`alphapai-crawler`、`seekingalpha` | 输出《国金 7 分包质量与改写评审表》：① 重点改造 `mineru-pdf-extractor`（解决 1,896 PDF 表格/图表高精度提取）与 `tencent-meeting-minutes` 接入 `00-intake/`；② 评估吸收 `active-quant` 的 CoT/策略校验思路与 `jinmen-finance-render-md` / `excalidraw-skill` 输出美观度；③ `alphapai-crawler` / `seekingalpha` 绝不照搬违规爬虫，仅提炼其字段抽取规范 | 本地 `00-intake/` + DataHub 公开/授权源 |
| **C. PPTX 4 大高频报告 Skill 透明重写（4 项）** | **ETF / 指数投价报告**、**基金 6 模块深度分析**、**个股 7 章深度复盘（`stock-review`）**、**业绩点评（`earnings-comment`）** | 参照 PPTX S09–S12 展示的章节结构与指标体系，全部用你自己的底层数据重写为透明、可验真、免黑盒依赖的 RWB 原生 Skill，并接入能力中心与 F9 | 统一 DataHub + PIT 数值仓 + `research-wiki` |
| **D. 多入口自动摄入 Bot（微信 / 飞书 / 热文件夹）** | 参考 PPTX S29–S30 `weixin-chat`（WeFlow）及群文件自动导入理念 | 不强绑不稳定第三方破解，建立统一安全的 **`00-intake` 多入口摄入器**：① 本机监听热文件夹（拖入微信/企微保存的 PDF/纪要/长图秒级入 `00-intake/`）；② 飞书 Bot / 微信合法导出文件自动触发解析蒸馏入库；③ 全程执行信源分级与 `atom_id` 去重 | `00-intake/` → `research-wiki` |

---

## 七、决策大脑：7 维共振 × 自下而上动态常胜框架库 × 排雷与组合风控

### 7.1 知识库 + 数值仓 → 精准灌入 RWB 既有「7 维共振」
彻底告别空壳与手工填写，把左右脑直接映射到 [StockResonancePanel.tsx](../../app/research_web/ui_frontend/src/StockResonancePanel.tsx) 与 F9 的全部 7 个维度：

| 7 维共振维度 | 左脑（统一数值仓 / DataHub）自动灌入 | 右脑（`research-wiki` 知识库）自动灌入 | 输出决策角色 |
| :--- | :--- | :--- | :--- |
| **01 基本面与经营** | PIT 财报（ROE/增速/现金流）、PE/PB/PS/股息率分位、一致预期上修/下修 | `05-companies/` 当前 Era 主线逻辑、一页纸、核心分歧 | 安全边际与中长期锚 |
| **02 行业景气度** | 31 行业高频现货/期货/CapEx、股价领先现货月数、行业相对强弱 | `03-industries/` 周期阶段、产业链瓶颈、核心图表活指标 | 中周期行业顺风 Beta |
| **03 资金与筹码** | 滚动 PIT 筹码峰与套牢压力、国家队/公募/北向持仓、龙虎榜、两融 | `02-strategy/` 资金行为画像与赛道持仓拥挤度档案 | 识别主力推动 vs 套牢踩踏 |
| **04 政策与事件** | 财报/解禁/减持/回购日历、历史公告时间轴 | `01-macro/` 政策定调 + `04-themes/` + `00-intake/` 催化事件 | 点火催化与时间窗口排雷 |
| **05 情绪与题材** | 市场宽度、电风扇转速、连板高度、板块拥挤度分位 | `04-themes/` 主题演进阶段 + `06-methodology/` 博主/散户逆向过热温度 | 冰点错杀 vs 情绪接盘区 |
| **06 量价与技术** | F5 15 项指标 + 42 形态概率卡 + 威科夫结构 + 逃顶预警 | `06-methodology/` 形态适用前提与失效条件 | 精准买卖点与止损位 |
| **07 系统性风险** | 大盘牛熊状态、ERP 股债性价比、中美利差、泡沫温度计 | `01-macro/` 当前宏观 Era（加息/降息/流动性抽血/危机阶段） | L1 总仓位上限与大类配比 |

### 7.2 自下而上（Bottom-Up）实证挖掘「动态常胜框架库」
- **核心认知共识**：
  1. **绝不预设“只有 5 套网上模板”**——牛散、私募、公募各有把多维度逻辑揉杂在一起的独门框架；
  2. **没有任何单一框架能全年满仓永远跑赢**——不同市场阶段逻辑不同，**空仓/休眠开关（Kill-Switch）与动态切换**才是常胜核心。
- **构建流程**：
  1. **广谱候选池生成（Bottom-Up Discovery）**：用全市场四维数据 + 33 大师 + 卖方研报 + 书籍/社媒有效规律，自由揉杂构建 **20+ 跨流派候选策略框架**（覆盖：产业周期提前埋伏、一致预期差与业绩加速、困境反转/戴维斯双击、深度价值+低波红利+极端恐慌左侧、7维共振右侧主升浪+5:1盈亏比、机构趋势抱团、情绪冰点龙头接力、宏观全天候+ERP 择时、商品/黄金通胀对冲、事件驱动/回购增持、小盘/北交流动性博弈等）。
  2. **三道残酷淘汰门禁**：
     - 跨多轮牛熊（2015 / 2018 / 2019–21 / 2022–24 / 2024–26）真实扣费 + T+1 + 涨跌停 + 成交额流动性约束回测；
     - 强制通过 **`quant_audit`（R1–R10 独立上下文合规与单次 OOS 样本外防过拟合门禁）**；
     - 彼此相关性去冗余，优胜劣汰留下 **8～15 套真正低相关、正期望、适配不同性格的精品框架**。
  3. **每套入库框架强制配齐「四维使用说明书」**：
     - **顺风土壤（Regime Fit）**：什么大盘/流动性/电风扇/风格下最猛；
     - **强制空仓 / 休眠开关（Kill-Switch）**：什么红灯一亮立刻空仓或切债/金/现金（对比展示“带开关 vs 傻满仓”真实回撤差）；
     - **性格与操作画像**：持股周期、换手率、盯盘强度、最大心理回撤承受度；
     - **实盘衰减监测**：在理论顺风土壤中仍持续跑输即亮黄/红灯预警，防刻舟求剑。
- **顶层「动态框架调度器（Meta-Regime Router）」**：每日/每周诊断当下市场土壤，自动给出 **「激活哪 2～3 套顺风框架 + 建议仓位权重 + 哪些框架当前亮红灯休眠空仓」**，再联动 7 维共振落到具体行业/商品/个股操作建议。

### 7.4 Mac mini 24GB 日频量化工程与「金工研报 / AI 前沿复现」流水线
结合全球与国内成熟量化研究工程最佳实践（Qlib / WorldQuant / Barra CNE6 / 国盛 / 华源 / 国金），明确本机算力边界与可持续迭代机制：

- **24GB Mac mini（Apple Silicon）量化算力实账**：
  - **完全跑得动且高效（主攻方向，目标稳健年化 10%–20%、低回撤、高卡玛比）**：日频/周频全市场 5,584 股 × 10–30 年截面多因子挖掘（~2,800 万行）、因子 **IC / RankIC / ICIR / 换手率 / 分层 5–10 组单调性检验**、Barra CNE6 行业/市值/风格中性化（直接复用已接入的华源/国盛 CNE6）、LightGBM / XGBoost / Ridge 滚动截面合成、指数增强、ETF 与行业轮动、以及**带空仓时段阴影标注的标准净值与回撤曲线**（用 DuckDB + NumPy/Polars 10 核，秒级至分钟级即可跑完 10 年全历史）。
  - **明确不碰的坑**：高频 Tick/L2 逐笔订单簿做市、端到端百亿参数深度大模型训练（需 GPU 集群与极低延迟机房，个人投资者无需内卷高频）。
- **金工研报 & AI/量化前沿复现流水线（Quant Paper Replication Pipeline）**：
  1. **文献与前沿跟踪源**：整合华源 `quant_paper`（4,190 篇金工论文与概念图谱）+ 国金/国盛金工研报 + 本地 PDF + 全球量化/AI 投研前沿文献（含新因子构造、非线性树/时序模型、波动率目标控制、组合优化进展）；
  2. **标准化复现六步法**：抽取因子/模型数学定义 → 映射到选项 A 统一本地仓字段（缺字段登记）→ 计算全历史 **IC / RankIC / ICIR / 5–10 组分层收益单调性 / 换手与费后净值曲线（标出空仓时段阴影）** → 执行 Barra CNE6 风格中性化检验（确认不是伪装成小盘/高波的假 Alpha）→ 通过 **`quant_audit`（R1–R10 独立样本外单次门禁）**；
  3. **优胜劣汰入库**：通过的因子正式上架 **`quant_factor_catalog`（因子货架）** 并参与多因子/常胜框架揉杂；复现失效或严重过拟合的标为 `FAILED_REPLICATION` 存入 `06-methodology/` 避坑档案。

### 7.5 排雷一票否决门、组合风控与实盘复盘闭环
- **排雷一票否决（Hard Veto）**：面值退市风险、立案调查/造假、极端质押风险、审计非标、流动性枯竭（日均成交过低）——命中即一票否决（0 仓位）。
- **组合级风险预算器**：监控持仓的申万行业暴露、主题集中度（防同质化假分散）、风格偏离、总仓位上限与月度回撤熔断降档。
- **个人交易与决策复盘账本（`trade_decision_journal`）**：每次模拟/实盘决策自动冻结「当时 7 维快照 + 激活框架 + 知识库 Era + 止损位」，事后自动复盘“是逻辑错、框架逆风硬扛、还是没守纪律”。

---

## 八、渐进式可执行路线图（6 大独立里程碑 M1 → M6 · 32 个原子工作包）

> **推进策略（已锁定方案 A）**：按 **`M1（统一底座与增量闭环）→ M2（能力中心接线与真机验收）→ M3（全市场 5,584 股四维补数与排雷）→ M4（防雪崩知识图谱、国金全套资产改写、研报图表反哺逻辑模块与 ExcelRelay 底稿）→ M5（日频量化因子货架、金工研报复现、动态常胜框架库、31 行业周期库与百级原子 Skill）→ M6（长期自动增量运维与监控）`** 顺序推进。  
> 每个里程碑结束都有 **清晰交付物 + 硬性验收门 + 独立 PR 合并上线**，做完一块立刻能用一块！

### 全工程 32 个原子工作包总表

| 里程碑 | 编号 | 任务名称 | 核心产出路径 / 表 | 前置 / 授权 | 硬性验收标准 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **M1<br/>统一底座与读穿闭环**<br/>*(对应 P0.5)* | `V2-0.1` | 对齐 DataHub 47 工具的统一实体 Schema + 治理 6 表 + DQ 防毒门 | `research_engine/ingest/lake_store.py`, `dq_firewall.py` | 已确认（选项 A） | `bars_daily_raw` 与 `adjustment_factors` 分表；建齐 19 实体表 + 6 治理表 + `dq_quarantine`；动态前/后复权 & 6 项 DQ 单测全绿 | ⬜ |
| | `V2-0.2` | 1,771 万行日线无损迁入单一事实源并统一 DuckDB/Parquet | `/Volumes/WorkDisk/Data/RWB/` 统一标准仓 | `V2-0.1` | 5,584 股日线与 20.4 万龙虎榜 0 丢失迁入；抽样动态复权与原值误差 `<1e-8`；消除双份重复同步 | ⬜ |
| | `V2-0.3` | DataHub `LocalDataReader` 读穿挂载（本地优先 → 缺口/当日回源） | `app/research_web/local_store/reader.py`, `datahub/__init__.py` | `V2-0.2`（独立 worktree） | 历史窗口毫秒直读本地；当日/缺口按交易日历仅向上游补拉拼接；`get_stock_quote`/`refresh=True` 直连上游；DataHub 回归全绿 | ⬜ |
| | `V2-0.4` | 10 股真增量闭环实测（含除权/新财报/缺口回补/DQ 拦截） | 增量闭环回归测试 + 验收报告 | `V2-0.3` | 端到端跑通「收盘增量 → DQ 校验 → `sync_gaps` 回补 → 复权更新 → 增量指标/形态刷新 → 原子发布 → F9 & MCP 读到最新日」 | ⬜ |
| **M2<br/>能力现用与真机验收**<br/>*(对应 P2)* | `V2-2.1` | 17 项 `empirical-institute` Skill 正式注册入能力中心 UI | `app/research_web/capabilities/{institute,seeds,catalog}.py` | `M1` | 17 项实证 Skill 映射进 13 研究所组，在 RWB 能力中心可见/可搜/可启用；文档中心与能力契约测试全绿 | ⬜ |
| | `V2-2.2` | Specialist 多 Agent 投委会路由 & 7 维共振数据打通 | `chief-orchestrator-*`, `asset_routes.py`, `StockResonancePanel.tsx` | `V2-2.1` | 单股/板块问询按需唤醒对应岗位 Agent（不塞爆上下文）；F9「7 维共振」与「PIT 实证」联动自动填充数值仓证据 | ⬜ |
| | `V2-2.3` | 线上 F9「PIT 实证」+ 7 维共振浏览器真机视觉巡检 | 浏览器验收截图与回归记录 | `V2-2.2` 部署后 | 真实 Chrome 检查浅/深色、宽/窄屏、主板/双创/北交/ST/缺数降级态，符合 `UI_STANDARDS.md` 0 回归 | ⬜ |
| | `V2-2.4` | 线上 `/mcp/harness` 6 项 `rwb_pit_*` 真 PAT 端到端联调 | 联调验收报告（脱敏） | **需用户提供测试用可吊销 PAT** | 外部 Codex / Antigravity 实测调用 `https://mac-mini.tail947973.ts.net/mcp/harness` 6 项工具、鉴权与只读边界 | ⬜ |
| **M3<br/>全市场四维数据补全与排雷**<br/>*(对应 P1)* | `V2-1.1` | 全市场 5,584 股 PIT 财报、业绩预告与分红全量落库 | `financial_records_pit`, `adjustment_factors` | `M1`（BaoStock 断点续传） | 沪深覆盖率 ≥ 98% + 北交补源；100% 强制 `pubDate` PIT 与 DQ 量级校验；幂等重跑 0 重复 | ⬜ |
| | `V2-1.2` | 全市场 5,584 股股东户数与十大流通股东（国家队/社保/公募/北向） | `holders_events_pit` | `M1`（AKShare 去代理限速） | 全在市股历史季度覆盖；自动标定汇金/证金/社保/养老/北向/公募持仓变化与筹码集中度 | ⬜ |
| | `V2-1.3` | 商业数据源受管入湖（一致预期/CNE6/两融/解禁回购/可转债/国盛轮动） | `consensus_pit`, `flow_margin_pit`, `cne6_risk_daily`, `rotation_signals_daily` | **需用户只读 PAT** | 严守零绕过 Keychain；按 `available_at` 落盘历史一致预期上修/下修、CNE6、两融解禁与赔率/拥挤度，早期缺口诚实标 `证据缺失` | ⬜ |
| | `V2-1.4` | 60+ 宏观流动性、抽血账本与产业现货高频周期库 | `macro_series_pit`, `commodity_spot_fundamentals_pit`, `industry_alt_series_pit` | `M1`（公开为主，PAT 补商业高频） | 12 → 60+ 序列；月度宏观全部加官方滞后偏移；覆盖社融/M1-M2/国债/存款/IPO 抽血/南向/购金/猪蛋/DRAM/光模块 CapEx | ⬜ |
| | `V2-1.5` | 全市场四维联合归因 2.0 + 历史重大事件库 + 排雷一票否决门 | `waves_dual_level`, `sector_divergence_events`, `event_timeline_pit`, `veto_flags_daily` | `V2-1.1`~`1.4` | 51.1 万段波段升级为四维归因；彻底解剖「同赛道预期上修却分化暴跌」判别树；上线退市/造假/质押/流动性 Hard Veto 门 | ⬜ |
| **M4<br/>防雪崩知识图谱与国金全套资产收编**<br/>*(对应 P3A)* | `V2-3.1` | 落地 `research-wiki` 防雪崩内核（浅目录/稳定 ID/Era 链/1-Hop/双轨索引） | `app/research_web/llm_wiki/`, `wiki_index.sqlite`, `/Volumes/WorkDisk/Data/RWB/research-wiki/` | `M1` | 复用升级 `vault.py` + `kb_classify.py`；通过 1-Hop 防循环单测、YAML 重分类零断链单测、万页级 FTS5 毫秒查询基准 | ⬜ |
| | `V2-3.2` | 国金 19 个 zip 分包全量审查评测 + 核心模块底层改写为统一仓 | 《国金 19 分包评审与改写报告》+ 改造后模块 | `M1`, `V2-3.1` | 9 个已移植模块全部接通统一仓；7 个未审 zip 全出评测结论；`mineru-pdf-extractor` 与 `tencent-meeting-minutes` 接入 `00-intake/` | ⬜ |
| | `V2-3.3` | PPTX 4 大高频分析报告 Skill 用自有底层重写并上线 | ETF 报告 / 基金 6 模块 / 个股 7 章复盘 / 业绩点评 Skill | `M2`, `M3`, `V2-3.1` | 4 大 Skill 100% 消费你的统一 DataHub + 本地 PIT 仓 + `research-wiki`，零黑盒外部依赖，接入能力中心与 `/mcp/harness` | ⬜ |
| | `V2-3.4` | 多入口自动摄入管道（本机热文件夹 + 微信/飞书 Bot 联动 `00-intake/`） | `intake_pipeline.py` + Bot 适配入口 | `V2-3.1`（微信/飞书接入方式届时确认） | 文件/纪要/截图投入即自动去噪、生成 `atom_id` 原子条、1-Hop 扇出更新叶子页并记 `dispatch-log.md` | ⬜ |
| | `V2-3.5` | 卖方 PDF 混合精读（转 MD+表格+切图）与图表活指标抽取流水线 | `research_engine/knowledge/pdf_report_parser.py`, `00-intake/sources/`, `chart_specs/` | `V2-3.1`, `V2-3.2`（LLM 粒度届时拍板） | L0 全量结构化提取 + 语义去重 + 分层深度逻辑链/图表四要素解构，按发布日 PIT 验真入图谱（兼容合规限流知丘/国金/本地 1,896 PDF） | ⬜ |
| | `V2-3.6` | 活图表反哺升级 RWB「逻辑模块（`frameworks/` + `finboard/`）」 | `app/research_web/frameworks/`, `app/research_web/finboard/` | `M1`, `V2-3.5` | 将研报验真有效的核心指标图表编入「逻辑模块」，由统一本地 DataHub 自动供数更新，替代静态死 HTML 并支持增量版本迭代 | ⬜ |
| | `V2-3.7` | Wind 插件 + `ExcelRelayClient` 标准化投研底稿模板库闭环 | `app/research_web/model_updater/`, `templates/excel_models/` | `M1`, `V2-3.2` | 建立公司三表/行业供需/宏观指标/图表复现标准 Excel 模板；经 `model_updater` 更新配平 + `ExcelRelayClient(refresh_wind=True)` 验算刷新并反哺知识库 | ⬜ |
| | `V2-3.8` | 小红书 157 博主 / 3,228 帖 / 3,323 claims 清洗与逐博主打假红黑榜 | `research_engine/knowledge/xhs_auditor.py`, `06-methodology/xhs-audit/` | `V2-3.1`, `M3` | 补解析 `published_raw`、严格隔离无日期帖与 20 个 `crawl_gap` 月，输出 157 博主真实 PIT 胜率红黑榜与战法打假卡 | ⬜ |
| **M5<br/>量化因子货架、常胜框架库与百级 Skill**<br/>*(对应 P3B)* | `V2-5.1` | Mac mini 日频多因子评测引擎（IC/RankIC/ICIR/分层/CNE6 中性化/空仓阴影净值图） | `research_engine/quant/factor_evaluator.py`, `quant_factor_catalog` | `M3`, `V2-3.2` | 单因子与多因子评估全自动输出 IC/RankIC/ICIR、5–10 组分层单调性、CNE6 中性化纯 Alpha 与**标注空仓阴影的净值/回撤曲线** | ⬜ |
| | `V2-5.2` | 金工研报 & AI/量化前沿论文复现流水线（对接华源 4,190 篇 + 国内外前沿） | `research_engine/quant/paper_replicator.py`, `06-methodology/quant-papers/` | `V2-5.1` | 批量跟踪并复现金工/AI 量化因子与模型（含 LightGBM/树模型滚动截面）；通过 `quant_audit` R1–R10 入因子货架，失败进避坑档案 | ⬜ |
| | `V2-5.3` | 自下而上跨流派常胜框架挖掘 + 强制空仓开关 + 顶层动态框架调度器 | `research_engine/frameworks/`, `meta_regime_router.py`, F9/MCP 暴露 | `V2-5.1`, `V2-5.2` | 跨 20+ 流派揉杂实证并过 `quant_audit` R1–R10 筛出 8–15 套精品框架（均配顺风土壤/空仓开关/性格画像/空仓阴影净值对比）+ 动态调度器上线 | ⬜ |
| | `V2-5.4` | 组合级风险预算器 + 个人实盘/模拟交易复盘账本 | `portfolio_risk_budget.py`, `trade_decision_journal` | `V2-5.3` | 行业/主题相关性上限校验、回撤熔断降档；记录下单时 7 维+框架+Era 快照并自动做纪律与滑点复盘 | ⬜ |
| | `V2-5.5` | 31 个申万一级行业周期说明书（含 Era 链）+ 31 个行业专属 Agent Skill | `03-industries/sw1-*`, `app/research_web/skills/empirical-institute/industry-sw-*` | `M3`, `V2-3.5`, `V2-3.6` | 全部 31 行业逐一成册（驱动、大小周期、领先现货月数、活图表联动、选股排序、证伪清单）并注册进 `institute.py` | ⬜ |
| | `V2-5.6` | 百级纯粹原子 Skill 矩阵扩编 + 20+ 经典投研书籍深度蒸馏 | `app/research_web/skills/empirical-institute/`, `06-methodology/books/` | `V2-5.5` | 补齐 F5 全部 15 单指标 Skill、细分高胜率形态与宏观/资金/量化专题，达 100+ 独立原子 Skill；20+ 经典书籍蒸馏 + A 股 PIT 验真 | ⬜ |
| | `V2-5.7` | 5 册中文研究手册 & 交互式仪表盘 V2 全面升级 | `docs/research_manuals/*.{md,html}` | `V2-5.1`~`5.6` | 全部数字 100% 由 V2 全量库自动生成，新增因子货架/金工复现榜、带空仓阴影的动态框架净值图、31 行业周期全景图与博主/研报红黑榜 | ⬜ |
| **M6<br/>自动运维与长期治理**<br/>*(对应 P4)* | `V2-6.1` | Mac mini 分频自动增量同步（盘中 L0 可选 / 盘后日频双闭环 / 周频 DAG 汇总） | `scripts/pit_lake_schedule.py` + `launchd` 受管配置 | **届时需用户明确授权 `launchd`** | 严格按 L0/L1/L2 算力漏斗与 Token 硬预算运行：收盘自动更新数值仓（DQ 防毒+原子发布）+ `00-intake` 1-Hop 更新 + 逻辑模块活图表自动刷新 | ⬜ |
| | `V2-6.2` | 策略衰减监控（Decay Monitor）与每周配置/框架切换简报推送 | `cli/main.py` (`decay-check --notify`) | **届时确认推送通道（RWB/飞书）** | 每周自动监测框架与形态滚动样本外健康度，转黄/红即推送告警，并输出下周大类配置与激活框架简报 | ⬜ |
| | `V2-6.3` | 全链路 PIT/DQ 回归门禁 + 主仓卫生收口 + 跨平台交接清点 | `tests/research_engine/test_v2_pit_gates.py`, 交付回执 | **届时确认主仓遗留目录去留** | 自动化 PIT 截断不变性/DQ/F5/MCP 全套回归；主仓 clean 可直接 `./rwb resident deploy`；明晰 Windows/Linux 独立交接边界 | ⬜ |

---

## 九、每个里程碑完成后你能立刻拿到什么？（价值兑现表）

- **做完 M1**：全市场数据底座彻底达标机构级（不复权+独立复权分表、DQ 防毒门、DataHub 读穿），RWB 前端和 MCP 查历史毫秒秒出、当日自动补拉、增量闭环真正跑通。
- **做完 M2**：你在 RWB 网页「研究所与能力」直接看到并用上 17 项实证 Skill 与 Specialist 投委会；F9「七维共振 + PIT 实证」真机过关；你的外部 Codex / Antigravity 持真 PAT 直接调通线上 6 项 `rwb_pit_*` 工具。
- **做完 M3**：全市场 5,584 股不再只有 K 线，而是彻底配齐 **PIT 财报估值 + 国家队/十大股东 + 历史一致预期 + 60+ 宏观与产业高频 + 排雷一票否决门**，彻底查清“预期上修却分化暴跌”的四维真相。
- **做完 M4**：你拥有一套**永不爆盘、不会雪崩、改分类零断链、能记录逻辑 Era 演变**的 `research-wiki` 知识图谱（Obsidian 可直接逛图），同时国金 19 个分包 + ETF/基金/个股复盘/业绩点评 4 大报告 Skill + 微信/热文件夹自动入库全部变成你自己的透明资产，1,896 份研报和小红书 157 博主红黑榜全跑出来。
- **做完 M5**：你拥有一套真正经得起 `quant_audit` R1–R10 样本外检验的 **8–15 套带空仓开关的常胜投资框架库 + 动态框架调度器 + 组合级风险预算与实盘复盘账本 + 31 行业周期库 + 百级原子 Skill**——市场怎么变，系统都知道该开哪套框架、该关哪套空仓。
- **做完 M6**：Mac mini 每天收盘自动更新数值仓与知识图谱，每周自动推配置周报和策略衰减告警，彻底进入省心复利运转。

---

## 十、当前对齐台账（随时准备按里程碑起步）

### 已锁定拍板项
- ✅ **底层架构**：选项 A（单一事实源）+ DataHub 读穿 + 实体表与工具适配层解耦 + 日频全量 / 分钟频按需 + DQ 防毒门。
- ✅ **知识库架构**：1 个统一图谱大库（2 层浅目录 + 稳定 `node_id` + YAML 多维分类 + 双区 Era 演变链 + `00-intake` 统一收件 → 1-Hop 单跳写入/周度单向 DAG + `wiki_index.sqlite` 双轨秒查），不囤海量 PDF/快讯原文。
- ✅ **决策框架哲学**：自下而上跨流派实证挖掘（不框死 5 套）+ `quant_audit` R1–R10 淘汰门禁 + 每套必配强制空仓开关 + 顶层动态框架调度器 + 7 维共振合体 + 排雷与组合风控 + 实盘复盘账本。
- ✅ **推进顺序**：方案 A（`M1 → M2 → M3 → M4 → M5 → M6` 逐碑交付上线）。
- ✅ **商业源授权意愿**：进入 M2.4 / M3.3 时由用户提供只读可吊销个人 PAT。

### 刻意留到对应里程碑前再拍板的 3 项（不阻塞 M1 / M2 开工）
- ⏸️ **M4（`V2-3.4` / `V2-3.5`）**：微信/飞书自动摄入具体选哪条通道；1,896 份 PDF 研报是走“全量 L0 结构化 + 高价值深度报告 L2 精拆”还是全量 L2。
- ⏸️ **M6（`V2-6.1` / `V2-6.2`）**：是否授权配置 Mac mini `launchd` 收盘自动定时任务，以及衰减告警/周报推送渠道（RWB 站内通知 / 飞书）。
- ⏸️ **M6（`V2-6.3`）**：主仓遗留未跟踪目录 `.agents/skills/source-command-verify-task/` 的最终去留。
