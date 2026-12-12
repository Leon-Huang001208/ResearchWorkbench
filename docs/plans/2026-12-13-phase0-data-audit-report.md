# Phase 0 盘点报告：本机全数据源历史深度、PIT 覆盖、外部智慧存量与环境底账

> **盘点日期**：2026-12-13  
> **宿主平台**：macOS（Mac mini 主开发）  
> **对应总纲**：[2026-12-13-a-share-full-history-attribution-and-allocation-master-plan.md](/Users/leon/Developer/ResearchWorkbench-main/docs/plans/2026-12-13-a-share-full-history-attribution-and-allocation-master-plan.md)  
> **盘点性质**：100% 只读实测（未修改业务源码、未安装新包、未写入外置盘数据仓、未触碰凭据明文）

---

## 一、W0.3 环境、外置盘空间与 Git 工作区现状

### 1. 磁盘空间（极度充裕）
- **系统盘 `/`**: 总计 `460 GiB`，可用 **`150 GiB`**（已用 8%）。
- **外置大数据盘 `/Volumes/WorkDisk`**: 总计 `3.7 TiB`，可用 **`3.5 TiB`**（已用 226 GiB / 6%）。
- **外置盘已有相关目录**：
  - `/Volumes/WorkDisk/Data/RWB/market-data`（RWB 本地市场仓：`catalog.sqlite3` + 44 MB `partitions` + 15 MB `originals`）
  - `/Volumes/WorkDisk/Data/RWB/crawlers-zq-archive-20261127`（2.9 GiB 原版券商 PDF 与 JSON 归档）
  - `/Volumes/WorkDisk/Data/RWB/knowledge-inbox`（3.3 MB 基础 PDF）
  - `/Volumes/WorkDisk/Data/财经博主资料库`（约 125 MB，含 `资料索引.sqlite` 51 MB，2026-12-13 00:36 仍在更新）
- **建议数据仓落位**：`/Volumes/WorkDisk/Data/RWB/a_share_research_lake/`（完全独立于 RWB 现有 `market-data`）。

### 2. Python 环境与依赖现状
- **当前 RWB 活跃运行 venv**：`/Users/leon/.research-workbench/current/.venv/bin/python`（Python `3.12.13`）
  - **已预装（直接可用）**：`numpy 2.5.3`、`pandas 3.0.5`、`baostock 00.9.40`、`akshare 1.18.94`、`pymysql 2.2.8`、`psycopg 3.3.6`、`httpx 0.28.1`、`requests 2.34.2`、`PyYAML 6.0.3`、`pdfplumber 0.11.10`、`matplotlib 3.11.2` + Python 标准库 `sqlite3`。
  - **缺失的关键分析/存储包**：`duckdb`、`pyarrow`、`scipy`、`polars`、`numba`、`plotly`。
  - **网络代理实测坑点（关键发现）**：当前终端带有系统代理，会导致东财/新浪直连接口报 `ProxyError`；**清除代理环境变量（`env -u http_proxy -u https_proxy ...`）直连后，AKShare 全部新浪/东财目标接口顺畅连通！**
- **依赖隔离建议**：严禁污染 RWB 生产 venv 与 `requirements/web.lock`；建议经你批准后，在外置盘 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/.venv` 新建独立分析 venv，仅安装必需的 `duckdb + pyarrow + scipy`（外加复用的 `numpy / pandas / baostock / akshare / httpx / pdfplumber / pyyaml`）。

### 3. Git 工作区保护提醒
- 当前主工作区 `/Users/leon/Developer/ResearchWorkbench-main` 处于分支 **`feat/ui-polish-full-site-20261213`**，且存在 **70+ 个在途未提交的 UI/文档中心修改**。
- 严格遵循 `AGENTS.md` 安全边界：进入 Phase 1 编写 `research_engine/` 源码与测试时，应**从最新 `master` 创建独立 Git worktree**（如 `feat/a-share-pit-research-engine`），完全隔离且不触碰你当前的 UI 分支。

---

## 二、W0.1 全数据源历史深度与 PIT 能力实测地图

### A. 本机实测已直接连通、可支撑 Phase 1–2 高吞吐全历史落盘的主力源

| 数据维度 | 实测主力来源 | 实测覆盖与历史深度 | PIT 时间因果能力 | 实测证据备注 |
| :--- | :--- | :--- | :--- | :--- |
| **全在市 A 股目录** | RWB 本地 `asset-directory/index.json` + AKShare `stock_info_a_code_name` | **5,582–5,583 只**（SH `2,319` + SZ `2,905` + BJ `358`） | 实时全覆盖（含 ST 与次新） | 截至 `2026-12-07` / 实时 |
| **沪深 A 股日线 + 历史估值 + 历史 ST** | **BaoStock** (`query_history_k_data_plus`) | **SH 2,318 + SZ 3,192 = 5,510 只（含 192 ST）**；最早至 **`1991-04-03` ~ `2026-12-11`** | **原生自带逐日 `isST`（防 ST 穿越）**、`peTTM / pbMRQ / psTTM / turn`、支持不复权/前复权/后复权 | 实测 `sz.000001` 8,711 条、`sh.600519` 6,136 条、`sz.002242` 4,507 条 |
| **北交所 A 股日线** | **AKShare 新浪** (`stock_zh_a_daily`, `bj920xxx`) | **358 只 BJ 股**；实测 `bj920000` **`2017-03-29` ~ `2026-12-11`**（1,447 条，含精选层阶段） | 自带 `outstanding_share` 与 `turnover` | 需去代理直连 + 使用 `920xxx` 现行代码 |
| **复权因子与分红除权** | **BaoStock** (`query_adjust_factor`, `query_dividend_data`) + **AKShare** (`stock_fhps_detail_em`) | `2001` ~ `2026-12` 全覆盖 | **原生带 `dividPlanAnnounceDate`（方案公告日）** 与 `dividOperateDate`（除权日） | 600519 2024 分红两期完整命中 |
| **全历史财报与业绩预告** | **BaoStock** (`profit / growth / balance / cash_flow / forecast / express`) | 多轮牛熊全历史覆盖 | **全部原生带真实公告日 `pubDate` / `profitForcastExpPubDate`**，严格满足第零号 PIT 铁律 | 600519 2024Q3：`statDate=2024-09-30`, `pubDate=2024-10-26` |
| **申万 31 个一级行业日线** | **AKShare** (`sw_index_first_info` + `index_hist_sw`) | **全部 31 个申万一级 (`801010.SI .. 801980.SI`)**；最早 **`1999-12-30` ~ `2026-12-11`**（6,507 日） | 27 年完整覆盖多轮牛熊 | 银行 `801780` 2014-02-21 起；电子/农林牧渔/食饮 1999 起 |
| **场内核心 ETF 全历史** | **AKShare 新浪** (`fund_etf_hist_sina`) | `510300` **`2012-05-28`~`2026-12-11`**；黄金 `518880` **`2013-07-29`~**；国债 `511010` **`2013-04-09`~** | 上市首日起全覆盖 | 去代理直连秒通 |
| **龙虎榜与股东户数/十大股东** | **AKShare 东财** (`stock_lhb_detail_em`, `stock_zh_a_gdhs_detail_em`, `stock_gdfx_free_top_10_em`) | 龙虎榜 **`2010-01` ~ `2026-12`**；股东户数 **`2013-03` ~ `2026-09`**（65 期）；前十大流通股东全通 | 龙虎榜日频自带次日可见性；股东户数带报告期与披露日 | 去代理直连全通；2010/2015/2026 样本均实测通过 |
| **可转债与海外映射指数** | **AKShare** (`bond_zh_cov`, `index_us_stock_sina`, `stock_hk_index_daily_sina`) | 可转债 **1,068 只**；纳斯达克 `.IXIC` **`2004-01-02`~`2026-12-11`**；恒生 `HSI` **`2013-08-20`~`2026-12-11`** | 全历史日频 | 去代理直连全通 |
| **中美宏观利率与信用网** | **AKShare** (`bond_zh_us_rate`, `macro_china_*`) | 中美国债收益率 **`2005-01`~`2026-12`**；LPR **`1991-04`~**；PPI **`2006-01`~**；M1/M2/CPI/PMI **`2008-01`~**；社融 **`2015-01`~** | 月度宏观需按统计局/央行实际公布滞后日（次月 9–15 日）做 PIT 偏移保护 | 全项实测通过 |
| **大宗商品与农业周期主连** | **AKShare 新浪期货** (`futures_main_sina`) | 铜 `CU0` **`2005`~**；黄金 `AU0` **`2008`~**；螺纹钢 `RB0` **`2009`~**；焦煤 `JM0` & 鸡蛋 `JD0` **`2013`~**；原油 `SC0` **`2018`~**；生猪 `LH0` **`2021`~**；碳酸锂 `LC0` **`2023`~** | 期货价格当日收盘 PIT 无滞后 | 生猪 2021 前及能繁母猪存栏、DRAM 报价需在 Phase 3/4 补源或标注区间分层 |

### B. 本机 RWB 已配置商业/专业源状态（受 OS Keychain 保护，Phase 3–4 按需受管接入）
- **生产配置目录** (`/Users/leon/.research-workbench/research-web`): `ext_gjresearch`（国金金工）、`ext_finance_mcp`（金融数据 MCP / 岗底斯）、`tinysoft`（天软）、`wind` 均显示 `configured=True, credential_store_available=True`。
- **开发配置目录** (`/Users/leon/.research-workbench-dev/research-web`): `mysql`（**华源金工量化因子库**，488 因子 + Barra CNE6 + 黄金择时 + 4,190 篇金工论文）、`wind`、`zhiqiu`（6 账号池，1 号已配凭据）、`gsdatabase.json` 均已登记。
- **访问边界实测**：当前非交互终端直接调用 `MySQLConnectionStore.credentials()` 时受 macOS Keychain 隔离返回 `credential_missing`（安全机制正常，未尝试任何绕过）。
- **应对方案**：
  - **Phase 1–2（零阻塞）**：完全由上表已实通的 **BaoStock + AKShare（直连去代理）** 支撑，可 100% 跑通全在市 5,582 只 A 股全历史日线/财报 PIT/估值/ST/分红/龙虎榜/股东户数、31 申万行业、核心 ETF、宏观与大宗期货，并完成 F5 15 项指标、180 档筹码峰与 40+ 形态历史概率库！
  - **Phase 3–4（增强层）**：如需接入华源 CNE6 风格收益、历史截面分析师一致预期、国盛拥挤度与国金全文研报，将通过 RWB 受管运行通道或经你授权的只读配置接入；无历史截面的早期一致预期与高频因子区间严格按总纲标注 `证据缺失`。
  - **发现的小缺口**：AKShare `stock_margin_sse` 两融单次查询超时（>6s），Phase 1 需改用东财/天软/国金分页接口或单日接口替代。

---

## 三、W0.2 外部智慧存量体检（研报、33 位大师、小红书博主库）

1. **本地原版券商研报归档（惊喜存量，即刻可用！）**
   - 路径：`/Volumes/WorkDisk/Data/RWB/crawlers-zq-archive-20261127`（总计 **2.9 GiB**，3,902 文件）
   - 构成：**1,896 份原版券商 PDF**（国泰海通 192、申银万国 126、国金证券 121、天风证券 114、国信 100、光大 64、广发 45、招商 36 等，涵盖大量公司深度、行业周报与金工专题）+ **16 份 `report_*.json` 元数据**（含 `brokerName / author / docTypeName / title / coreViewpoint / pdfPath / pdfHash`）+ **28 份会议纪要 JSON** + **30 份新闻 JSON**（主要覆盖 `2026-07 ~ 2026-08` 窗口）。
   - 另有 `/Volumes/WorkDisk/Data/RWB/knowledge-inbox`（3 份基础 PDF）。
2. **仓库内现有 33 位国内外投资大师 Skill（即刻可用！）**
   - 路径：`app/research_web/skills/investor-perspectives/`（33 位完整目录，含巴菲特、芒格、格雷厄姆、索罗斯、达利欧、霍华德·马克斯、邓普顿、塔勒布、欧奈尔、利弗莫尔、都铎·琼斯、西蒙斯、周金涛、邓晓峰、冯柳、邱国鹭、段永平、李录、张磊等），外加 `app/research_web/capabilities/institute.py` 既有的 ~35 个研究所框架 Skill。
3. **小红书 `财经博主资料库` 只读质量体检结果**
   - 路径：`/Volumes/WorkDisk/Data/财经博主资料库/资料索引.sqlite`（51 MB，另附 `专题/` 44 MB、`作者/` 18 MB、`帖子阅读范围/` 12 MB）
   - **体量**：**157 位作者**（宏观商业 46 / 炒股实盘交易 43 / 个股行业 30 / 基金 ETF 配置 19 / 量化策略 11 / 财务商业 8）、**3,227 篇帖子**、**3,323 条已抽取 `claims`**、15,861 条评论。
   - **质量体检与风险实锤**：
     - 正文完整度：`full` 2,680 条（78.6%）、`partial` 727 条（21.3%）；
     - 抓取完结度：**仅 14 位作者抓完历史到底（`history_end_reached=1`），143 位仍在断续抓取中**；
     - **PIT 时间戳关键缺陷**：虽然 `published_precision='day'` 标了 2,642 条，但真正写入规范 `published_value` 的仅 **850 条（`2021-10-16` ~ `2025-12-31`）**，另有 `unknown` 599 条、`relative` 170 条；
     - 已有初评 `claim_outcomes` 273 条（`mixed` 176 / `inconclusive` 33 / `confirmed` 32 / `contradicted` 32）。
   - **体检结论**：数据本身结构化程度极高（非常有用！），但进入 Phase 4 前必须先过清洗闸门——补解析 `published_raw` 规范日期、剔除无时间帖出 PIT 情绪回测（仅留作方法论打假）、并显式标记 `crawl_gap`。

---

## 四、Phase 0 → Phase 1 验收门（需用户确认的 2 项授权）

1. **【装包授权请求】**：是否同意在外置盘独立虚拟环境 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/.venv` 中安装 **`duckdb`、`pyarrow`、`scipy`**（用途：本地列式 Parquet 存储、1,500 万行全历史毫秒级扫描、统计显著性与 PB-ROE 回归；完全隔离，不改动 RWB 生产 venv 与 `requirements/web.lock`）？
2. **【Git Worktree 隔离确认】**：是否同意从最新 `master` 开辟独立 Git worktree（`feat/a-share-pit-research-engine`）推进 Phase 1–6，保护你当前 `feat/ui-polish-full-site-20261213` 主工作区上的 70+ 个在途 UI 修改不被干扰？
