# Research Workbench V3 下一轮迭代总计划与双波次并行任务书

> **文档定位**：V2 全链路底座（Wave 1～3，PR `#444`～`#450`）合流上线后的下一代实战提质蓝图——把 V2 遗留的商业数仓全量回补、债券库、长尾 P0 研报精读、飞书双向交互、Windows 真机交接，与首期实盘周报暴露的「土壤抖动 / 衰减与调度器冲突 / 策略年化偏低 / 缺 Web 投研指挥舱」问题一次性收口解决。  
> **基线版本**：`master` `5c58f83d74b2004fc5d69f7db9175bb193c18429`（Mac mini 常驻 `8088`/`3081`/`8089` 已上线，`launchd` 三档定时任务 + 个人飞书私聊单向推送已跑通）  
> **创建日期**：2026-12-14  
> **已锁定用户核心口径**：
> 1. **模块范围**：`V3-A` + `V3-B` + `V3-C` + `V3-D`（含 Mac mini 本机 4 套 Excel 底稿与 `ExcelRelay` 核验；原 `V3-E` Windows 验收包已按用户指示砍掉，Windows/Linux 继续保持 `NOT_RUN` 跨平台交接边界）；
> 2. **商业数仓深度**：全市场 **5,584 股全历史铺开**（分段断点续传 + 限流退避 + DQ 防毒 + 早年诚实标 `证据缺失`）；
> 3. **主账户风险收益锚点**：主攻 **「高波高弹性右侧主升浪（可接受 20%–25% 回撤换更高收益）」**，叠加严格熊市/泡沫顶强制空仓开关（Kill-Switch）与 5 项硬红线排雷一票否决门，并保留「稳健均衡防御档（`<15%` 回撤）」作对照切换；
> 4. **离线量化环境包授权**：已获明确授权**仅在 WorkDisk 离线 `.venv`**（`/Volumes/WorkDisk/Data/RWB/a_share_research_lake/.venv`）安装 `lightgbm` + `scikit-learn` + `polars`（**严禁改动 `requirements/web.lock` 或 RWB Web 运行时依赖**）；
> 5. **个人飞书双向交互**：采用 **飞书官方长连接（WebSocket）模式**（免公网暴露、复用 RWB 既有 `websockets` 库，不建飞书群、直接个人私聊）。

---

## 一、V2 收口真实水位与 V3 必解硬缺口

| 维度 | V2 实盘现状（2026-12-14 核实） | V3 明确升级目标 |
| :--- | :--- | :--- |
| **商业源入湖深度** | `consensus_pit` 72 行、`cne6_risk_daily` 50 行、`rotation_signals_daily` 45 行、`flow_margin_pit` 373 实盘行、`bond_daily_raw` **0 行**（国金债券工具上游报错） | 全市场 **5,584 股全历史断点续传**接入华源 MySQL（488 因子 + 真 Barra CNE6 + 4,190 金工论文元数据）、国盛（115 L2 因子族 + 轮动权重）、知丘（一致预期 + 每日卖方研报）、天软（两融/龙虎榜/高频）；用公开/天软国债收益率曲线与债 ETF 补齐 `bond_daily_raw` 并接入每日 `17:30` 自动增量 |
| **土壤判定与周报一致性** | `2026-12-11` 已有 `pct_above_ma20=65.9%`、涨停 `73` 家，但 `market_regime_daily` `trend_score` 单日阶跃抖动（`0→20→0`）误判 `bear`；且首期周报出现「Meta-Regime 给 `fw_20` `14.3%` 权重，同时 Decay Monitor 报 `RED_SUSPEND`（降到 `0%`）」的自相矛盾 | 重做**多宽基（沪深300/中证500/1000/创业板）+ 赚钱效应 + 滞回防抖**的平滑土壤模型；建立「权益 vs 债金防御」分类衰减阈值，并让 Decay Monitor 闭环反哺 Meta-Regime 权重，消除自相矛盾 |
| **量化因子与动态框架 Alpha** | 仅 12 个基础因子（纯 NumPy Ridge/Stumps）；顶层 Meta-Regime 去未来函数后 MaxDD `-15.35%`，但全期年化仅 `+0.35%` | 用 WorkDisk `.venv` 的 `lightgbm + scikit-learn + polars` 批量筛选复现华源 488 因子 & 4,190 论文，扩至 **50–100+ 过真 CNE6 中性化与 R1–R10 门禁的因子货架**；重点打磨**高波高弹性右侧主升浪框架簇（20–25% 回撤预算）**与双档（进攻/稳健）Meta-Regime 调度器，目标 OOS 夏普 `>= 1.0`、右侧牛市/主升段显著跑赢基准、熊市强制空仓保命 |
| **Web 可视化交互** | 仅有 F9 单票「PIT实证」标签页；大类配置、动态框架、因子货架、衰减红绿灯、个人持仓与止损管理无 Web 指挥舱页面 | 新增严格遵循 `UI_STANDARDS.md` 的 **RWB「投研指挥舱」工作台**，打开浏览器即可一站看懂本周大类配置、双档风格切换、框架开关与衰减灯、因子货架、31 行业周期活图表，并直接点选增删改 `trade_decision_journal` 持仓与止损位 |
| **个人飞书 & 长尾研报** | 飞书仅支持周报与盘中告警单向推送；837 份 P0 研报已精读 20 篇、余 817 份待滚动消化；小红书存在 20 个断档月 | 落地**飞书长连接（WebSocket）个人双向投研助手**（私聊直接问票/查配置/发 PDF 或链接入库/一句话记买卖与止损）；落地 P0 研报每日 L2 队列自动深读与知丘每日新研报自动分诊入库 + 小红书增量红黑榜刷新 |
| **Mac mini Excel 底稿实机核验** | V2 产出 4 套投研 Excel 底稿模板与 `ExcelRelayClient`，尚未在本机 macOS Excel / 万得插件环境做实机兼容性核验（Windows 仍保持 `NOT_RUN`） | 在 Track V3-D 顺手完成 Mac mini 本机 4 套 Excel 底稿模板与 `ExcelRelay` 实机核验（未登录/未打开万得插件项诚实标 `MANUAL_REQUIRED`）；砍掉非必需的 Windows 打包脚本 |

---

## 二、四条无冲突并行轨道与双波次调度架构

```mermaid
flowchart LR
    subgraph W1["Wave 1 · 立即并行启动（3 个独立 worktree 窗口 · 零文件冲突）"]
      A["窗口 1 · Track V3-A<br/>商业数仓 5,584 股全历史深拉 + 债券库补齐<br/>+ WorkDisk .venv 装 lightgbm/sklearn/polars"]
      C["窗口 2 · Track V3-C<br/>RWB Web「投研指挥舱」前后端<br/>配置/框架/因子/31行业/持仓止损 CRUD"]
      D["窗口 3 · Track V3-D<br/>飞书官方长连接双向助手 + P0 L2 深读队列<br/>+ Mac mini ExcelRelay 底稿实机核验"]
    end

    subgraph W2["Wave 2 · V3-A 商业全量湖与 LightGBM 就绪后启动（核心攻坚窗口）"]
      B["窗口 4 · Track V3-B<br/>50-100+ 真 CNE6 因子货架 + 多宽基防抖土壤<br/>+ Decay↔Meta 闭环 + 高波右侧主升浪双档框架<br/>+ 5册手册/仪表盘 V3 + 全量部署复验"]
    end

    A --> B
    C --> B
    D --> B
```

### 文件所有权严格隔离表（防并行合并冲突）

| 轨道 | 独立分支 | 专属写入边界 | 共享治理文件策略 |
| :--- | :--- | :--- | :--- |
| **Track V3-A** | `feat/v3-track-a-commercial-lake` | `research_engine/ingest/`、`tests/research_web/test_v3_commercial_and_bond_lake.py`、WorkDisk `research.sqlite3` 商业/债券表与 `.venv` | 合流时串行 rebase 更新 `select_ci_pytest_shard.py`、`ci_scope.py`、`docs/` |
| **Track V3-C** | `feat/v3-track-c-web-cockpit` | `app/research_web/pit_cockpit_routes.py`（及 `main.py` 单点挂载）、`app/research_web/ui_frontend/src/`、`app/research_web/ui/`、`tests/research_web/test_v3_pit_cockpit_ui.py`、`tests/javascript/research_web_pit_cockpit.test.mjs` | 严守 `UI_STANDARDS.md`，零新增 bare px/color 债；构建验证 `shell.js/css` |
| **Track V3-D** | `feat/v3-track-d-feishu-p0-excel` | `scripts/feishu_personal_bot.py`、`research_engine/knowledge/p0_l2_queue.py`、`deploy/launchd/com.rwb.feishu-personal-bot.plist`、`tests/research_web/test_v3_feishu_ws_and_p0_queue.py` | 不触碰 `app/research_web/capabilities/`、`research_engine/ingest/`、`ui_frontend/` |
| **Track V3-B** | `feat/v3-track-b-alpha-rightside` | `research_engine/quant/`、`research_engine/frameworks/`、`research_engine/backtest/`、`research_engine/ops/decay_monitor.py`、`research_engine/reporting/build_manuals.py`、`docs/research_manuals/`、`tests/unit/test_v3_alpha_regime_and_decay.py` | Wave 2 基于已合入 V3-A/C/D 的 `origin/master` 切出，实现零冲突收口 |

---

## 三、各轨道详细任务清单与硬验收标准

### 轨道 1 · `Track V3-A`：商业数仓 5,584 股全历史深拉、债券库补齐与离线量化环境升级

- **`V3-A.1` WorkDisk 离线 `.venv` 量化依赖升级（仅外置盘，严禁动 `requirements/web.lock`）**
  - 在 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/.venv` 安装 `lightgbm`、`scikit-learn`、`polars`，核验 Apple Silicon 10 核多线程导入与矩阵/树训练正常，并保证 RWB Web 隔离环境与 CI 离线单测仍支持优雅降级（无三方包亦可全绿）。
- **`V3-A.2` 商业数据源全市场 5,584 股全历史断点续传引擎（`research_engine/ingest/backfill_commercial_full_market.py`）**
  - 通过本机受管 `8088` HTTP DataHub（或经用户授权的受管 `/mcp/harness` 通道，严禁绕过 OS Keychain、绝不打印密钥），面向全部 **5,584 股** 分批次、分年份、带 `sync_checkpoints` 断点续传与 429/慢查询自适应退避完成历史回补：
    1. **华源 MySQL**：全量拉取 `quant_paper`（4,190 篇金工论文元数据与因子概念图谱入 `knowledge.sqlite3` / `quant_paper_catalog`）、Barra `CNE6` 日频风格暴露与特质波动率（`cne6_risk_daily`）、核心高价值量化因子截面样本；
    2. **国盛 GSDatabase**：回补全历史行业/风格/ETF 轮动信号与持仓权重（`rotation_signals_daily`）；
    3. **知丘**：分批回补全市场一致预期（EPS/净利润/目标价/评级变动 `consensus_pit`，严格附 `available_at` 公告日防未来函数）及近窗口卖方研报元数据队列；
    4. **天软 Tinysoft**：按 90 天分段回补两融余额/融资净买入/龙虎榜与资金流（`flow_margin_pit`）；
  - 全部入湖记录强制过 DQ 防毒门，早于各商业源真实历史起点的年份诚实标记 `证据缺失` 并输出《商业源全市场覆盖率与真实历史起点审计表》（不伪报覆盖率）。
- **`V3-A.3` 债券与利率曲线补齐（`bond_daily_raw` 从 0 → 全量）**
  - 国金 `get_bond_market_data` 上游持续报错时不再卡死：接入 AKShare/东财中债国债收益率曲线（1Y/2Y/5Y/10Y/30Y）、国债 ETF（`511010.SH`、`511090.SH`、`511260.SH`）、黄金 ETF（`518880.SH`）及可转债等权指数全历史日频数据写入 `bond_daily_raw` 与 `macro_series_pit`，确保 `fw_20` 债金避险盾与 ERP 股债性价比 100% 由真实湖内债市数据驱动。
- **`V3-A.4` 接入每日 `17:30` 自动增量同步**
  - 将商业源当日增量与债券/国债收益率增量挂入 `scripts/pit_lake_schedule.py::daily_post_close` 的 L0 阶段（配单源超时与失败隔离，任一商业源波动不阻塞其余数据源与原子 Parquet/DuckDB 刷新）。
- **硬验收门禁**：
  - `bond_daily_raw > 5,000` 行；`cne6_risk_daily`、`consensus_pit`、`rotation_signals_daily`、`flow_margin_pit` 均完成全市场断点续传实盘写入并产出覆盖率审计回执；
  - 离线确定性单测 `tests/research_web/test_v3_commercial_and_bond_lake.py` 在 `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk` 下 100% 通过。

---

### 轨道 2 · `Track V3-C`：RWB Web「投研指挥舱」前后端整合（看得见、点得动）

- **`V3-C.1` 只读 + 受管持仓 CRUD API（`app/research_web/pit_cockpit_routes.py`）**
  - 严格复用纯标准库 `mode=ro` 读湖与 `TradeDecisionJournal`（WorkDisk APFS UUID + POSIX 文件锁保护写持仓），新增受鉴权路由：
    - `GET /api/research/pit-cockpit/overview`：返回最新市场土壤（多宽基 + 情绪 + 泡沫温度）、双档（高波右侧进攻 / 稳健均衡防御）大类资产与框架建议权重、策略衰减红黄绿灯、最新周报摘要；
    - `GET /api/research/pit-cockpit/factors`：支持按类别/中性化状态/R1–R10 门禁筛选与排序的因子货架列表；
    - `GET /api/research/pit-cockpit/industries`：31 个申万一级行业周期位置、近 20/60 日动量、活图表状态与领先现货指标；
    - `GET/POST/PATCH/DELETE /api/research/pit-cockpit/journal`：读取、录入、修改止损价与平仓复盘 `trade_decision_journal`（写入时自动附带当下 7 维共振快照与 Wiki Era，立即与盘中 `intraday_l0` 盯盘联动）。
- **`V3-C.2` RWB Web「投研指挥舱」前端工作台**
  - 严格遵循 `UI_STANDARDS.md`（使用既有设计 Token 与极简视觉语言，**`node scripts/check_ui_tokens.mjs` 裸值零增长**），在现有导航内无缝新增「投研指挥舱」视图，包含 4 个精炼子面板：
    1. **市场土壤 & 周度配置**：大类资产比例条（股票/国债/黄金/现金）、进攻档 vs 稳健档一键切换、排雷红线数提示；
    2. **动态常胜框架 & 衰减监控**：激活/休眠框架卡片、强制空仓开关对照（带开关 vs 满仓回撤）、红黄绿灯状态与衰减原因；
    3. **因子货架 & 31 行业周期**：可搜索/排序因子榜单 + 31 申万一级行业强弱与周期矩阵；
    4. **个人持仓与盘中止损账本**：可视表单直接新增/平仓/调整止损位，直观展示当前价距止损距离、是否触发排雷门及历史复盘滑点/胜率统计。
- **硬验收门禁**：
  - `node scripts/check_ui_tokens.mjs` 通过且 `barePx`/`bareColor` 不超过既有基线；
  - Vite 前端构建（`rwb-ui-shell`）零报错，新增 `tests/research_web/test_v3_pit_cockpit_ui.py` 与 `tests/javascript/research_web_pit_cockpit.test.mjs` 全绿，并更新 `docs/manual/api-reference.json` 与文档中心 HTML。

---

### 轨道 3 · `Track V3-D`：个人飞书长连接双向投研助手、P0 研报滚动深读与 Mac mini `ExcelRelay` 底稿核验

- **`V3-D.1` 飞书官方长连接（WebSocket）个人双向助手（`scripts/feishu_personal_bot.py`）**
  - 复用 RWB 既有 `websockets` + `~/.research-workbench/secrets/feishu_app.json`（`0600`），通过飞书官方长连接协议（`POST https://open.feishu.cn/callback/ws/endpoint` + 二进制/Protobuf 帧解析与心跳保活、断线指数退避重连，零公网端口暴露）常驻接收您个人私聊发给机器人的消息，并支持 4 类自然指令：
    1. **查个股 / 买卖节点**（如 `300308`、`中际旭创怎么样`、`查 600519`）：调用本机 `8088` `pit-insights` + 7 维共振 + 排雷门 + 知识库 Era，3 秒内回传短/中/长期三维度判断、关键支撑/止损与建议仓位；
    2. **查大类配置 / 框架状态**（如 `周报`、`现在仓位`、`框架`）：直出最新土壤判定、进攻/稳健双档建议仓位与当前激活框架清单；
    3. **一句话管持仓 & 止损**（如 `买 300308 120 止损 108`、`改止损 600519 1450`、`卖 600519 1580`、`持仓`）：直接调用 `TradeDecisionJournal` 写入/更新并在下一次盘中 L0 自动盯盘；
    4. **随手发研报 / 链接 / 纪要入库**（发 URL、长文或 PDF 文件附件）：自动投递至 WorkDisk `00-intake/hotfolder` 并触发 L0/1-Hop 知识库入库与回执确认。
  - 提供 `deploy/launchd/com.rwb.feishu-personal-bot.plist` 模板（合并部署并获您在飞书开放平台切换「长连接接收事件」+ 订阅 `im.message.receive_v1` 后加载启用）；严格鉴权只响应 `feishu_app.json` 中绑定的您本人 `open_id`，拒绝其他任何发件人。
- **`V3-D.2` P0 研报自动深读调度队列 & 小红书增量红黑榜（`research_engine/knowledge/p0_l2_queue.py`）**
  - 对剩余 817 份 `P0_deep_framework` 研报按「行业覆盖缺口优先 + 时效优先 + 券商核心深度优先」建立持久化优先级队列 `p0_l2_queue.sqlite` / JSON manifest，无缝接入每日 `17:30` `daily_post_close` 的 L2 预算闸门（默认每日 3 篇，支持手动批量冲刺），同步接入知丘每日新研报 L0 自动分诊与小红书新抓帖子的增量 PIT 红黑榜刷新。
- **`V3-D.3` Mac mini 本机 4 套 Excel 底稿模板与 `ExcelRelay` 核验（替代原 Windows 验收包）**
  - 检查本机 macOS Microsoft Excel / 万得 Excel 插件状态，验证 `templates/excel_models/*.xlsx` 4 套投研底稿的公式配平审计、`model_updater/templates.py` 与 `ExcelRelayClient` 本机兼容性（若未开启 Excel 或未登录万得插件，诚实记录 `MANUAL_REQUIRED`，绝不伪报通过）；Windows/Linux 原生验收保持既有 `NOT_RUN` 边界。
- **硬验收门禁**：
  - 离线模拟 WebSocket 帧与 4 类私聊指令解析、非本人 `open_id` 拒收、P0 队列去重/优先级/预算截断单测全绿（`tests/research_web/test_v3_feishu_ws_and_p0_queue.py`）。

---

### 轨道 4 · `Track V3-B`（Wave 2 核心攻坚）：量化 Alpha 与高波右侧主升浪常胜框架 V3 提质

> 待 Wave 1 的 `Track V3-A` 商业数仓 + 债券库 + `.venv` LightGBM 合入 `master` 后启动，确保所有回测基于真实商业底座与无未来函数 PIT 数据。

- **`V3-B.1` 多宽基防抖市场土壤模型（重构 `market_regime_daily`）**
  - 彻底修复单日阶跃抖动（`0→20→0`）：融合 **沪深300 + 中证500 + 中证1000 + 创业板指** 多宽基均线结构、全市场宽度（`pct_above_ma20`/`ma60`）、赚钱效应（涨停家数/连板晋级率/炸板率）与量能扩张，并加入 **3–5 日滞回滤波（Hysteresis）**，精准区分五态：`bull_main_wave`（右侧主升浪）/ `rebound_rotation`（结构反弹轮动）/ `range_chop`（箱体震荡）/ `bubble_overheat`（泡沫过热警戒）/ `bear_defensive`（熊市主跌防御），消除右侧反弹期误判熊市空仓问题。
- **`V3-B.2` 真 CNE6 中性化 50–100+ 因子货架 & 华源 4,190 论文批量筛选复现**
  - 用 `polars + duckdb + lightgbm + scikit-learn` 面向全市场 5,584 股 × 10+ 年截面批量计算并检验 100+ 候选因子（量价高阶、资金两融、一致预期上修/分歧度、机构筹码变动、基本面质量成长、华源金工高优论文因子、国盛轮动因子），全部经 **真实 Barra CNE6（覆盖期）+ 申万行业/市值（早年期）中性化** 与 **`quant_audit` R1–R10 门禁**，力争上架 **50–100+ 高质量实盘因子**（失效者诚实归入避坑库），升级 LightGBM + Ridge 滚动多因子截面合成模型（严格动态 embargo + 样本内选特征）。
- **`V3-B.3` Decay Monitor ↔ Meta-Regime 闭环联动 & 分类衰减阈值**
  - 修复 V2 周报自相矛盾：
    1. 区分 **权益进攻型** 与 **债金防御型** 两套衰减判据（如 `fw_20_bond_gold_crisis_shield` OOS 年化 `8.15%` / 夏普 `1.02` / MaxDD `-7.69%` 属于稳健绿灯，不再被权益高胜率门槛误杀）；
    2. Meta-Regime 计算最终配置权重前强制读取 `Decay Monitor` 状态：`YELLOW_DECAY_WATCH` 自动降权 50%，`RED_SUSPEND` 强制归零并自动顺延权重至同土壤绿灯框架或债金现金盾，**确保周报第二节权重与第三节健康灯 100% 一致**。
- **`V3-B.4` 高波高弹性右侧主升浪核心框架簇（主账户锚点）+ 双档对照**
  - 围绕您的主偏好——**「高波高弹性右侧主升浪（最大回撤预算 20%–25% 换更高收益）」**，整合 V3-A 的一致预期上修 + 机构/两融加速流入 + 行业主线景气 + 右侧量价突破（VCP/杯柄/趋势加速）+ 5:1 盈亏比移动止盈止损，重点打磨 4–6 套高弹性右侧进攻框架，并与既有稳健框架共同组成 **双档 Meta-Regime 组合**：
    - **进攻主档（Right-Side High-Beta）**：牛市/主升浪期最高 90%–100% 权益弹性仓位、单票/行业集中度适度放宽、严格移动止损与熊市 Kill-Switch 切债金盾（目标：严格 PIT 费后 OOS 显著高弹性超额、最大回撤控在 `<= 25%`、夏普 `>= 1.0`，诚实报告真实实测结果，绝不凑数或过拟合）；
    - **稳健对照档（Steady Balanced）**：最大回撤目标 `<15%`，供震荡/保守资金参考。
- **`V3-B.5` 5 册实战手册 & 交互式仪表盘 V3 全面刷新 + 线上部署验证**
  - 100% 由 V3 全量库重生成 5 册实战手册与仪表盘 V3，并在合入 `master` 后执行 Release-Slot 正式部署至 Mac mini，实盘复验 Web 投研指挥舱、8/8 `/mcp/harness` 工具与飞书双向机器人。

---

## 四、统一质量门禁（每条轨道提交前必过）

1. **双独立审计（Gate 1 Reviewer + Gate 2 Challenger）**：重点审查未来函数、动态 embargo、商业源凭据隔离（零明文日志/零绕过 Keychain）、非本人飞书 `open_id` 拒收、无 `/Volumes/WorkDisk` Linux CI 隔离。
2. **本地仓库门禁全绿**：`generate_py_file_index --check`、`check_ui_tokens.mjs`、`check_documentation_governance.mjs`、`project-constraints.mjs --base origin/master`、关联 JS 与 `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk` pytest、`ruff/black/isort`。
3. **GitHub Actions CI 全绿**：`check`、`checks`、`Clean Web install (macos-15)` 与全部 4 个 `contracts-*` 分片通过后串行合入 `master` 并原子部署。

---

## 五、确认后立即可执行的下一步

- 若您审阅本计划无异议，回复 **「开跑 V3 Wave 1」**（或 `/teamwork`），我将立即并行拉起 **3 个独立 worktree 主窗口** 同时推进 **Track V3-A（商业 5,584 股深拉 + 债券库 + `.venv` LightGBM）**、**Track V3-C（RWB Web 投研指挥舱）** 与 **Track V3-D（飞书长连接双向助手 + P0 队列 + Mac mini ExcelRelay 核验）**；Wave 1 合流后立即启动 **Wave 2 · Track V3-B（Alpha 与高波右侧框架攻坚）** 并部署 V3 正式版。
