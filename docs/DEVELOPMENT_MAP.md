# Research Workbench Development Map

治理见[管理中心](research-web-system-impact.md)、[情报转主张](../app/research_web/logic/discovery-claims.md)、[日程采集](research-web-datahub.md)与[中断恢复](research-web-storage-retention.md)；主线刷新由 `ci_scope.py` / `contract_reuse.mjs` 复用分片，见[交付预检](delivery-preflight.md)。

## FinGPT 新版问答

页面从 `ui_frontend/src/FinGPTTerminal.tsx` 和 `ui/fingpt-terminal.mjs` 进入。AlphaDesk 逻辑在 `qa_worker/` 与 `qa_execution.py`，原生 DSH 会话的准入和公开事件在 `fingpt_terminal.py`、`fingpt_live.py`。配方由 `fingpt_skills.py` 映射到 DataHub，见 [问答说明](research-web-ai-qa.md)。验证包含 `test_fingpt_terminal.py`、QA worker 协议和 shell 组件测试。

### FinGPT M1 外置 Harness 底座与共享注册表（2026-12-24）

- 共享注册表：`app/research_web/harness_registry/{models,access,discovery,store,routes}.py` 上提原报告工作流外部 Agent 注册能力（`/api/research/harnesses*`），首批支持 `builtin-codex`、`builtin-claude`、`builtin-agy`、`builtin-external-dsh`（及可扩展 CLI），排除 WorkBuddy / T3 Code，并按非主租户 fail-closed 403 隔离；`report_workflows/agent_executors.py` 委托至共享注册表。
- 外置运行与统一事件投影：`app/research_web/fingpt_harness/{events,workspace,mcp_bridge,orchestrator,routes}.py` 与 `adapters/{base,codex,claude_code,antigravity,external_dsh,generic_cli}.py`（`/api/research/fingpt-harness/*`）落地 5 类中间产物与真实 `turn_meta` 投影、会话隔离工作区、`/mcp/harness` 注入与 DataHub/网页来源分标、同 Harness 原生续接与跨 Harness Host 账本交接、外置/过渡内置 409 隔离及进程组停止清理。
- 前端与设置：`ui/fingpt-harness-client.mjs`、`ui/{core,fingpt-terminal,shell-bridge,app}.mjs`、`ui_frontend/src/{FinGPTTerminal,ExternalHarnessesSettings,SettingsWorkbench}.tsx` 落地模式 + 分组秒切选择器、5 类产物与耗时/Token 展示、设置页外置 Harness 管理；回归登记为 `tests/research_web/test_harness_registry.py`、`tests/research_web/test_fingpt_harness_m1.py` 与 `tests/javascript/research_web_fingpt_harness_m1.test.mjs`。

### FinGPT M2 右侧 4 Tab、材料选材/预览、双层笔记与历史专题搜索（2026-12-24）

- 后端域包扩展：`app/research_web/fingpt_harness/{history_store,library_picker,notes,file_preview}.py` 与 `workspace.py`/`events.py`/`orchestrator.py`/`routes.py` 落地专题文件夹 CRUD、置顶/归档与全文/标的/来源/附件检索、知识库与研报库只读选材及版本/sha256 冻结到 `workspace/references/`、多文件上传与轮次带入勾选、图片/CSV/Excel/文本/PDF 结构化预览、双层工作笔记（我的可编辑 Markdown + 上下文反哺开关 + `.md`/`.docx` 独立导出 + 一键摘录 + 只读 AI 过程笔记）。
- 前端工作台重构：右侧研究面板收口为「来源与证据 / 活动 / 文件 / 笔记」4 Tab（拖拽调宽、全屏 `<GlassModal size="xl">` 预览、智能显隐），新增 3 Tab 材料选材弹窗与拖拽/`Cmd+V` 粘贴上传、全文检索与专题文件夹/归档侧边栏及一键摘录；回归登记为 `tests/research_web/test_fingpt_m2_history_and_library.py`、`tests/research_web/test_fingpt_m2_workspace_and_notes.py` 与 `tests/javascript/research_web_fingpt_m2.test.mjs`。

### FinGPT M3 专业后端导出与全站跨模块联动（2026-12-24）

- 后端专业导出：`app/research_web/fingpt_harness/{exporters,export_routes}.py`（`POST /api/research/fingpt-harness/sessions/{sid}/export`，零新增依赖）基于既有 `python-docx` + `Pillow` 生成含研报封面、结论/风险高亮块、三线斑马表、上标编号引用、参考文献及真实嵌入工作区图表的 `.docx`，基于既有 `reportlab`（含 `STSong-Light` 兜底）直出标准 A4 `.pdf`，并支持一键 `.zip` 成果包（终稿多格式 + 图表 + DataHub CSV + `sources-manifest.json`）及个人研究笔记导出；严格落实工作区路径/符号链接拒绝与防 SSRF/zip-slip 校验。
- 后端跨模块沉淀：`app/research_web/fingpt_harness/{linkages,linkage_routes}.py`（`GET /linkages/targets` 及 `save-knowledge`、`send-delivery`、`handoff-report-project`、`automation-prefill`）打通知识库（报告与个人笔记入库）、Delivery 交付渠道发送、报告项目资源附挂/草稿交接（`rwb.reports.logic_draft_handoff.v1`）与严格只读的 Automation 预填（`rwb.automation.fingpt_prefill.v1`，绝不静默建计划），并保持主租户 403 隔离与 `X-Research-User-Action: ?1` 门禁。
- 前端统一导出与双向跳转：`ui/fingpt-harness-client.mjs`、`ui_frontend/src/{FinGPTExportModal,fingpt-ticker-links,FinGPTTerminal,FinGPTResearchPanel,ReportsWorkspace,SkillsWorkspace}.tsx` 落地统一导出与沉淀弹窗、笔记入库入口、正文标的自动链接（`#/assets?asset=...&view=overview`）及资产/策略入站预填；回归登记为 `tests/research_web/test_fingpt_m3_exports.py`、`tests/research_web/test_fingpt_m3_linkages.py` 与 `tests/javascript/research_web_fingpt_m3.test.mjs`。
- 长程韧性与审计收尾：`fingpt_harness/{mcp_bridge,events,workspace,orchestrator,routes}.py`、`adapters/{codex,external_dsh,acp}.py` 与 `harness_registry/{models,routes}.py` 落地单用户短时效 per-turn Bearer Token 受控本地 `/mcp/harness`（fail-closed 401/403）、SSE `seq` 环形缓冲与 `GET /sessions/{sid}/stream?after_seq=` 断线续传、`POST /sessions/{sid}/steer` 运行中纠偏、URL 规范化来源去重与 `[S<n>]` 自动对齐、图表-脚本/CSV 血缘（`lineage`）及 `RWB_FINGPT_LEGACY_ENGINES_ENABLED` 过渡引擎退场开关；前端同步补齐断线续传、运行中「纠偏」按钮、正文内嵌图表审计条（放大原图/查看数据/查看脚本）与多轮活动切换器，回归登记为 `tests/research_web/test_fingpt_100_resilience_and_audit.py`。

## 本地验收选路与 Node 合批

`.agents/verification-policy.json` 按完整路径登记文档生成页、DataHub 和相关测试。`scripts/local_node_checks.mjs` 可在提交后自动选取计划中的 Node 文件。执行与原门回执绑定见[验收流程](AGENT_WORKFLOW.md)，回归见 `tests/javascript/research_web_local_node_checks.test.mjs` 和 `tests/javascript/verification_policy.test.mjs`。

## 策略模块四席位重构 Phase 1A/2/3（2026-12-22）

- 后端与回填：`app/research_web/pit_cockpit_routes.py` Phase 1A 扩展 `/overview`/`/industries`/`/journal` 并新增 `/patterns`/`/vetoes`/`/veto-check`；Phase 2 新增 `GET /etf-universe` 与 `POST /etf-backtest`；Phase 3 扩展 `POST /etf-backtest` 支持 `mode="regime_dynamic"` 严格 T-1 零前视动态择时与 `/etf-universe` `adj_qfq` 检测，新增 `GET /alerts`、`POST /alerts/push`（`X-Research-User-Action: ?1` + 既有交付渠道传输）及 `POST /handoff/report-draft`（HTTP 201）；新增纯标准库 `scripts/backfill_qdii_etf_adjustments.py` 与 `tests/unit/test_backfill_qdii_etf_adjustments.py` 完成 WorkDisk PIT 湖 QDII ETF（`513100.SH`/`513500.SH`/`159941.SZ`）2022 拆股复权因子回填；核心回归位于 `tests/research_web/test_strategy_workspace_v2.py` 与 `test_v3_pit_cockpit_ui.py`。
- 前端四席位与闭环：`app/research_web/ui/strategy-hub.mjs` 独立承载四席位与 Phase 3 `alerts`/`pushAlerts`/`createReportDraft` 状态，`core.mjs`/`shell-bridge.mjs`/`simulation-bridge.mjs`/`app.mjs`/`workbench.tsx`/`entry.tsx` 完成路由与壳层接线；`StrategyEtfSimWorkspace.tsx` 升级支持静态/动态择时双模式、5×4 矩阵编辑器、动态 vs 静态对比与周报草稿，`StrategyMacroWorkspace.tsx` 接入预警横幅与周报草稿，`StrategyJournalWorkspace.tsx` 新增风控预警与渠道推送弹窗，`ReportsWorkspace.tsx` 双存承接 `strategy_workbench` 与 Logic OS 草稿；`styles/strategy-workspace.css` 保持 0 新增 Token 违规。
- 文档与回归：同步 `docs/manual/api-reference.json`、`outputs/research-web-architecture/*.html`、`docs/generated/py_file_index.md`、`progress-data.json`/`docs/CHANGELOG.md`、`architecture-map.json`、`readme-review.json` 及 `tests/javascript/research_web_pit_cockpit.test.mjs` 等导航/Token/契约测试。

## Logic OS Phase 1/2 与全站边界归位（2026-12-21）

- 后端域包：`app/research_web/logic/{models,storage,pit_bridge,intake_parser,intake_engine,radar_engine,attribution_engine,service,routes}.py`（八表 SQLite、Stage A/B 投料与 L0 撞库、四源共识迁移雷达 `/radar` & `/radar/refresh`、持仓链路与 Beta/Alpha 归因 `/cockpit-links` & `/attribution/recompute`、报告草稿流转 `/handoff/report-draft` 与反向 `linked_reports`），单点挂接于 `service.py`、`main.py`、`asset_routes.py`（`enrich_pit_insights`）与 `pit_cockpit_routes.py`（`enrich_cockpit_journal`）。
- 前端工作区与跨模块闭环：`app/research_web/ui_frontend/src/{logic-types.ts,logic-api.ts,LogicWorkspace.tsx,LogicPulseView.tsx,LogicRadarPanel.tsx,LogicThemesView.tsx,LogicEntitiesView.tsx,LogicIntakeDrawer.tsx,styles/logic-os.css}`、`StockResonancePanel.tsx`、`HarnessBridgeWidget.tsx`、`IntelWorkspace.tsx`（`送入逻辑拆解` -> `rwb.logic.intake_handoff.v1`）、`PitCockpitWorkspace.tsx`/`styles/pit-cockpit.css`（逻辑档案绑定、BG-3 告警徽章、Beta/Alpha 拆解与重算归因）与 `ReportsWorkspace.tsx`（`rwb.reports.logic_draft_handoff.v1` 草稿横幅与预览），以及全站导航 3/3/6 归位与旧链重定向。
- 配套回归与 CI 登记：`tests/research_web/test_logic_os_backend.py`、`tests/research_web/test_logic_os_phase2.py`（均登记于 `select_ci_pytest_shard.py` 327 项、`ci_scope.py`、`ci_pytest_weights.json`）、`tests/javascript/research_web_logic_os.test.mjs`、`tests/javascript/research_web_logic_os_phase2.test.mjs` 与导航/指挥舱合同测试。

## 商品现货、期货主力、可转债与资产页分类收口（2026-12-19）

- 后端取数与路由：`app/research_web/datahub/gjresearch_derivatives.py`（国金上金所现货 `cn_gold_spot_daily_price`、商品/股指/国债期货主连与可转债 `cn_bond_daily_price`/`cn_bond_description` 显式字段与索引查询）、`providers_public_phase2.py`（`ext_global_commodity` 新浪国际贵金属/原油/LME 铜实时+日 K 与 FRED 商品基准默认源）、`providers_quant_mysql.py`（`goldtiming.gold` 伦敦金现备用链路）、`task_contracts.py`、`broker.py`、`catalog.py` 及 `asset_routes.py`（`WatchlistItem` 支持 `bond`/`futures`/`commodity`）。
- 前端目录与板块：`app/research_web/ui/watchlist-boards.mjs`（移除商品/债券页签 ETF 占位，默认首屏展示国际贵金属/大宗商品与在市可转债，期货改用 `AU0`..`TS0` 主连）、`app/research_web/ui/asset-datahub.mjs`（多资产目录、类型识别与自选行情水合）与 `app/research_web/ui_frontend/src/asset-candidates.ts`（检索市场标签）。
- 配套回归：`tests/research_web/test_commodity_and_derivatives.py`（已登记至 `select_ci_pytest_shard.py`、`ci_scope.py`、`ci_pytest_weights.json`）、`tests/javascript/research_web_watchlist_boards.test.mjs` 与 `tests/javascript/research_web_asset_f9.test.mjs`。

> **2026-12-16 授权项 1（CI 架构/文档/依赖门禁与分片权重回填）**：`.github/workflows/project-constraints.yml` 接入 `scripts/check_layer_boundaries.py`、`scripts/check_doc_health.py --enforce-ratchet`、`scripts/check_dependency_hygiene.py`，并用实测 JUnit 耗时补齐 `scripts/ci_pytest_weights.json` 全部 322 个全量选择器权重。

## 历史研究回放

从 `app/research_web/pit_cockpit_routes.py` 和 `app/research_web/mcp_facade/harness.py` 核查访问身份。后者经 `mcp_facade/pit_routes.py` 由本人后端执行，两入口共用 `pit_lake.py` 选库。报告另沿 `research_skills/unified_store_adapter.py` 到 `core/financial_history.py` 核对截止时刻。`core/roe_history.py` 供报告和 `research_engine/quant/factor_engine.py` 共用。S12 生成与重开见 `app/research_web/research_skills/report_skills.py`。排查时先查[存量缺口](research-web-history-replay.md#识别无法复原的历史)，再比较版本与单位。

## 多用户个股估值

网页从 `app/research_web/ui/app.mjs` 进入 `asset-valuation.mjs`，经 `shell-bridge.mjs` 接到 `ui_frontend/src/AssetWorkspace.tsx` 中的 `StockValuation.tsx`。普通账户首开和刷新隔离回归见 `tests/javascript/research_web_asset_valuation.test.mjs`。

服务端从 `app/research_web/multiuser/gateway.py` 的 `/api/server/me/valuation/` 路由开始。`valuation.py` 定义共享授权、证券和字段校验，`multiuser/data_bridge.py` 负责设备任务，`scripts/rwb_data_bridge.py` 在用户电脑执行。排查误写快照时对比 `asset_workspace.py` 的旧观察入口与[临时响应时序](architecture/research-web/04-api.md#多用户个股估值)。共享授权和字段合同样例见 `tests/research_web/test_asset_workspace.py`，本人助手、会话与撤销样例见 `tests/research_web/test_local_data_bridge.py`。修改合同时同时核对网关和独立助手，独立助手不能依赖完整 Web 安装。

隔离试点的授权入口是 `ValuationPilot`。跨账户验证同时检查共享读权限、个人授权实例与助手执行前确认。`scripts/benchmark_valuation_gateway.py` 提供合成并发对照，运行条件与指标边界见[撤权与容量验证](architecture/research-web/05-security-validation.md#估值试点的撤权与容量)。

> **2026-12-14 V3 Wave 2 · Track V3-B（量化 Alpha 与高波高弹性右侧主升浪常胜框架 V3 提质攻坚）**：重构多宽基防抖市场土壤模型 `research_engine/features/market_regime_and_fan.py`（融合沪深300/中证500/中证1000/创业板指均线结构 + 全市场宽度 + 赚钱效应 + 量能扩张 + 严格因果 3 日滞回滤波，精准输出五态 `bull_main_wave`/`rebound_rotation`/`range_chop`/`bubble_overheat`/`bear_defensive`，状态跳变降幅 `64.6%` 并修复 `2026-12-11` 误判 `bear` 缺陷）；新增 `research_engine/quant/factor_catalog_v3.py`（160 项 PIT 候选因子）并升级 `factor_engine.py` 与 `paper_reproduction.py`（接入真实 Barra `cne6_risk_daily` 时序归因 + SW1/风格中性化、`quant_audit` R1–R10 门禁、华源 4,894 篇论文批量分诊筛选 `2,304` 篇映射主题、`51` 项实证过关真 CNE6 因子上架 `quant_factor_catalog`、`109` 项诚实归档避坑库；原生 LightGBM 滚动多因子 OOS RankIC `+0.0798`/ICIR `+4.068`、sklearn Ridge OOS RankIC `+0.0758`/ICIR `+3.804`，保留纯 NumPy 优雅降级）；重构 `research_engine/ops/decay_monitor.py` 与 `research_engine/frameworks/meta_scheduler.py` 落地权益进攻 vs 债金防御两套分类衰减阈值与 Decay↔Meta 强闭环（`RED_SUSPEND` 强制归零、`YELLOW_DECAY_WATCH` 降权 50%，周报与实盘调度 0 矛盾）；扩编 `research_engine/frameworks/strategy_miner.py` 新增 6 套高波高弹性右侧主升浪进攻框架（`fw_23..fw_28`，合计 28 候选，接入真实 `bond_daily_raw` 债金避险盾与 `right_side_only` Kill-Switch，其中 `fw_26` OOS 年化 `+17.90%`/夏普 `+0.83`/MaxDD `-22.78%`）并建成进攻主档 `right_side_high_beta` 与稳健对照档 `steady_balanced` 双档调度；轻量只读兼容更新 `app/research_web/pit_cockpit_routes.py` 与 `app/research_web/mcp_facade/pit_research_bridge.py`（纯标准库 `mode=ro`，零 `research_engine` 导入）；新增 `research_engine/cli/run_v3_track_b.py` 并由 V3 全量库刷新 `docs/research_manuals/` 5 册手册与交互式仪表盘 V3；配套离线确定性单测 `tests/unit/test_v3_alpha_regime_and_decay.py` 已登记至 `scripts/ci_scope.py`（保持 `tests/research_web/` 分片总数 `322` 不变），验收报告归档至 `.ai/reports/2026-12-14-v3-track-b-alpha-rightside.md`。

> **2026-12-14 V3 Wave 1 · Track V3-D（飞书个人长连接助手、P0 L2 深读队列与 Mac mini ExcelRelay 核验）**：新增零新增依赖的飞书官方 WebSocket (`pbbp2.Frame`) 个人双向助手 `scripts/feishu_personal_bot.py`（`0600` 常规文件凭据加载、严格 `open_id` 单主人门禁、个股 PIT 诊断 `8088` + `pit_diagnose_stock` 回退、周报/配置与框架、持仓买卖与加锁改止损 `trade_decision_journal`、热文件夹研报链接/长文/PDF 入库）与 macOS `launchd` 模板 `deploy/launchd/com.rwb.feishu-personal-bot.plist`（不安装至 `~/Library/LaunchAgents/`）；新增 P0 研报持久化优先级队列与每日知丘 L0 分诊/小红书增量刷新模块 `research_engine/knowledge/p0_l2_queue.py`（`p0_l2_queue.sqlite` + `p0-l2-queue-manifest.json`，按 SW1 行业覆盖缺口 + 时效 + 券商深度排序与 `schedule_daily_p0_l2_batch` 预算截断）；完成 Mac mini 本机 4 套 `templates/excel_models/*.xlsx` 底稿离线公式审计/配平复算与 `ExcelRelayClient` 兼容性实测（Excel GUI/万得插件登录与 `launchctl` 保持 `MANUAL_REQUIRED`，Windows/Linux 保持 `NOT_RUN`）；配套离线单测 `tests/research_web/test_v3_feishu_ws_and_p0_queue.py` 已登记至 `scripts/select_ci_pytest_shard.py`（`321 → 322`）与 `scripts/ci_scope.py`，验收报告归档至 `.ai/reports/2026-12-14-v3-track-d-feishu-p0-excel.md`。

> **2026-12-14 V3 Wave 1 · Track V3-C（RWB Web「投研指挥舱」前后端与文档中心同步）**：新增纯标准库只读/加锁读写路由 `app/research_web/pit_cockpit_routes.py`（零 `research_engine` 导入、POSIX `fcntl.flock` 与 WorkDisk APFS UUID 校验、7 条 `/api/research/pit-cockpit/*` 端点）并单点挂载至 `main.py`；新增 React 工作区 `app/research_web/ui_frontend/src/PitCockpitWorkspace.tsx` 与 `styles/pit-cockpit.css`（0 新增 bare `px>3` / `#hex`），打通 `#/market?view=cockpit`、`PrimaryRail.tsx` 与 `ui/{core,market-hub,module-navigation,navigation-catalog,shell-bridge}.mjs` 并重建 `shell-dist/`；同步更新 `scripts/documentation_center.py`、`scripts/build_research_web_api_atlas.mjs`、`docs/manual/api-reference.json`、`outputs/research-web-architecture/*.html`、`app/research_web/ui/progress-data.json`、`docs/CHANGELOG.md` 与 `docs/generated/py_file_index.md`；配套测试 `tests/research_web/test_v3_pit_cockpit_ui.py`（76/76）与 `tests/javascript/research_web_pit_cockpit.test.mjs`（267/267）已登记至 `scripts/select_ci_pytest_shard.py`（`320 → 321`）与 `scripts/ci_scope.py`，验收报告归档至 `.ai/reports/2026-12-14-v3-track-c-web-cockpit.md`。

> **2026-12-14 V3 Wave 1 · Track V3-A（商业数据湖 5,584 股全历史回补、债券日线链路与 WorkDisk `.venv` 量化依赖）**：在 WorkDisk 离线 `.venv` 安装 `lightgbm==4.7.0`、`scikit-learn==1.10.0`、`polars==2.2.0` 并保持 `research_engine/ingest/` 与 `scripts/pit_lake_schedule.py` 对其零硬依赖；新增 `research_engine/ingest/backfill_commercial_full_market.py` 并扩展 `rwb_commercial_adapter.py` 与 `lake_store.py`（`knowledge.sqlite3` 新增 `quant_paper_catalog`、`tinysoft` 窗口收严至 `<=55` 天 `<60` 契约上限、`gsdatabase` 解析与 HTTP 退避），经 `/api/research/data/*` 与 `/mcp/harness` 断点续传回补华源/国盛/知丘/天软商业数据并输出 `runs/v3_commercial_coverage_audit.{json,md}`（未配置通道严格 fail-closed 返回 `MANUAL_REQUIRED` 且 `keychain_bypass_forbidden=True`）；扩展 `research_engine/ingest/backfill_macro_industry_pit.py::sync_bond_and_yield_curve_pit` 入湖中债国债收益率曲线、国债/黄金 ETF 与可转债行情至 `bond_daily_raw`（`31,475` 行）与 `macro_series_pit`，刷新 ZSTD Parquet 与 DuckDB；扩展 `scripts/pit_lake_schedule.py::run_daily_post_close` 接入源级故障隔离的每日增量商业/债券同步与 `research_engine.knowledge.p0_l2_queue.schedule_daily_p0_l2_batch` 可选安全钩子；配套离线测试 `tests/research_web/test_v3_commercial_and_bond_lake.py` 登记至 `scripts/select_ci_pytest_shard.py`（`319 → 320`）与 `scripts/ci_scope.py`，验收报告见 `.ai/reports/2026-12-14-v3-track-a-commercial-lake.md`。

> **2026-12-13 Wave 3 · Track D（M5 + M6 · `V2-5.1`～`V2-6.3`）多因子货架、动态常胜框架、31 行业百级原子 Skill 与分频运维治理**：新增 `research_engine/quant/{factor_engine,paper_reproduction}.py`、`research_engine/frameworks/{strategy_miner,meta_scheduler}.py`、`research_engine/backtest/{risk_budget,trade_journal}.py`、`research_engine/knowledge/sw31_cycles.py`、`research_engine/ops/decay_monitor.py`、`research_engine/cli/run_track_d_m5.py`、`scripts/pit_lake_schedule.py` 与 `deploy/launchd/*.plist` 模板；扩编 `research_engine/knowledge/book_distill.py` 至 22 本经典著作并升级 `research_engine/reporting/build_manuals.py` 与 5 册手册/仪表盘 V2（含 31 申万一级独立说明书 `docs/research_manuals/industry_cycles/`）；在 `app/research_web/skills/atomic-institute/`、`capabilities/{institute,seeds}.py` 正式注册 57 项原子 Skill（31 SW1 + 国金 S09–S12 四大报告 + 12 F5 单指标补齐 15 单指标 + 10 专题，内置包 `122 → 179`，公开原子 Skill `143` 项，`resolve_specialist_committee` 全覆盖 31 行业且单 Agent `<= 3` 项 Skill）；在 `mcp_facade/{pit_research_bridge,harness}.py` 接入 `rwb_pit_dynamic_frameworks` / `rwb_pit_quant_factors` 与 `meta_regime_schedule` / `veto_gate` 投影，并同步刷新 `docs/manual/{skill-reference.md,api-reference.json}` 与文档中心 HTML；配套离线确定性测试 `tests/unit/test_v2_track_d_quant_and_frameworks.py` 与 `tests/research_web/test_v2_track_d_skills_mcp_and_ops.py` 已登记至 `scripts/select_ci_pytest_shard.py`（`318 → 319`）与 `scripts/ci_scope.py`，验收报告归档至 `.ai/reports/2026-12-13-v2-track-d-m5-m6.md`。

> **2026-12-13 Track C Phase C2（`V2-3.2b`～`V2-3.8`）统一仓改接、四大报告 Skill、多入口摄入、活图表、Excel 底稿模板与小红书打假红黑榜**：新增 `app/research_web/research_skills/{unified_store_adapter,report_skills,intake_pipeline}.py`、`app/research_web/frameworks/live_charts.py`、`app/research_web/model_updater/templates.py`（及 4 套 `templates/excel_models/*.xlsx`）、`research_engine/knowledge/{chart_spec_extractor,xhs_auditor}.py`；同步升级 `announcements_lhb.py`、`wyckoff.py`、`investment_masters.py`、`framework_evolution/registry.py`、`finboard/{providers,engine}.py` 与 `quant_audit/gate.py` 直读 Option-A 统一仓与 `research-wiki` V2；配套离线测试 `tests/research_web/test_track_c_p2_skills_frameworks_models.py` 与 `tests/unit/test_track_c_p2_chart_specs_and_xhs_audit.py` 已登记至 `scripts/select_ci_pytest_shard.py`（317 → 318）与 `scripts/ci_scope.py`，手册见 [国金四大报告规范](research-web-gj-report-skills.md) 与 [多入口摄入管道](research-web-intake-pipeline.md)。

> **2026-12-13 Track A-P2 / M3（V2-1.1～V2-1.5）全市场四维 PIT 补全、商业受管适配器与排雷归因 2.0**：新增 `research_engine/ingest/backfill_financials_pit.py`（5,584 股含北交 PIT 财报/预告/分红断点续传与 `DQ4_FIN_SCALE_PIT`）、`research_engine/ingest/backfill_holders_pit.py`（5,570 股股东户数与十大流通股东 6 类机构打标）、`research_engine/ingest/backfill_macro_industry_pit.py`（112 条宏观流动性/IPO 抽血/南向/央行购金/现货/航运/FRED/SEC EDGAR 云厂 CapEx，`DQ5_MACRO_LAG` 全库 0 违规）、升级 `research_engine/ingest/rwb_commercial_adapter.py`（6 大商业域 `/mcp/harness` 受管 PAT 适配与 `MANUAL_REQUIRED`/`证据缺失` 缺口清单）、新增 `research_engine/features/veto_gate.py`（5 项硬红线 `veto_flags_daily` 一票否决门与 PIT 截断不变性门禁）及 `research_engine/attribution/attribution_v2.py`（31 申万一级 5,222 股成分同步、11.8 万条 `event_timeline_pit`、51.2 万段四维联合归因 2.0 与同赛道业绩上修分化暴跌 vs 新高 CART 判别树）；配套离线测试 `tests/research_web/test_v2_m3_pit_backfill_and_veto.py` 已登记至 `scripts/select_ci_pytest_shard.py`（316 → 317）与 `scripts/ci_scope.py`（`research_engine/{ingest,attribution,features}/`）。

> **2026-12-13 Track B / M2（V2-2.1～V2-2.4）能力中心 17 项实证 Skill 接线、Specialist 路由与 F9 7 维共振联动**：在 `app/research_web/capabilities/institute.py` 与 `seeds.py` 正式注册 `skills/empirical-institute/` 全部 17 项实证 Skill（内置能力包 `105 → 122`，全员 `public`、`enabled`），落地 `SPECIALIST_INDUSTRY_ROUTES` / `resolve_specialist_committee` 与 `chief-orchestrator-three-horizon-verdict/references/specialist-routing-matrix.json` 最小完备多 Agent 路由；在 `mcp_facade/pit_research_bridge.py` 与 `asset_routes.py`（`GET /api/research/assets/pit-insights`）补齐 `seven_dim_resonance`、`wiki_era_slot` 与 `specialist_committee`，并与 `ui_frontend/src/StockResonancePanel.tsx`、`ui/asset-f9-view.mjs` 打通自动灌数联动；新增外部只读 PAT 脱敏联调入口 `scripts/verify_mcp_harness_pit_e2e.py`（登记至 `scripts/ci_scope.py`）并扩展 `test_institute_taxonomy.py`、`test_capabilities.py`、`test_documentation_center.py`、`test_mcp_harness_pit_tools.py` 与 `tests/javascript/research_web_asset_f9.test.mjs`，验收报告归档至 `.ai/reports/2026-12-13-v2-track-b-m2.md`。

> **2026-12-13 Track A-P1 / M1（V2-0.1～V2-0.4）统一标准仓、DQ 防毒门与 DataHub 读穿闭环**：升级 `research_engine/ingest/lake_store.py` 落地对齐 DataHub 10 域 47 工具的 19 张核心标准实体表（`bars_daily_raw` 与独立 `adjustment_factors` 物理分表、`bars_minute_raw` 热缓存及 5 级 PIT 双时态）+ 6 张扩展领域表 + 6 张治理表 + `dq_quarantine`；新增 `research_engine/ingest/dq_firewall.py`（6 项硬校验与日历缺口对账）、`migrate_v2_lake.py`（无损原子迁移与回滚快照）、`incremental_pipeline.py`（10 股真增量闭环）及 `quant_three_stage.py::refresh_symbols_incremental`；扩展 `app/research_web/local_store/reader.py` 与 `app/research_web/datahub/__init__.py` 挂载选项 A 统一仓读穿与缺口补拉拼接；配套合同测试 `tests/research_web/test_v2_lake_dq_and_readthrough.py` 已登记至 `scripts/select_ci_pytest_shard.py`（314 → 315）与 `scripts/ci_scope.py`。

> **2026-12-13 全 A 股严格 PIT 实证引擎、`/mcp/harness` 6 项只读 PIT 工具与 F9「PIT实证」标签页**：新增离线全历史严格 PIT 实证包 `research_engine/`（数据同步、10 核单遍技术形态/主升浪/大跌三分化/跨资产配置流水线、5 册中文研究手册与交互式仪表盘）、`app/research_web/skills/empirical-institute/`（17 项实证技能）及 33 位大师实证附录；新增纯标准库只读桥接 `app/research_web/mcp_facade/pit_research_bridge.py` 并在 `/mcp/harness` 挂载 6 项 `rwb_pit_*` 工具，新增 `GET /api/research/assets/pit-insights` 与 F9 第 8 个「PIT实证」标签页，配套合同测试 `tests/research_web/test_mcp_harness_pit_tools.py` 已登记至 `scripts/select_ci_pytest_shard.py`（313 → 314）。

> **2026-12-13 个人金融与量化百科手册（Track E，`current`）**：新增独立个人学习参考文档库 `docs/finance-encyclopedia/`（入口 [金融、经济、量化与 AI 投研个人百科](finance-encyclopedia/README.md)），包含 6 大板块 26 篇 6 段体词条与零依赖离线检索阅读站 `docs/finance-encyclopedia/build_reader.mjs` / `reader.html`，并在 `docs/README.md` 与 `docs/REFERENCE.md` 登记主门户导航；与动态 `research-wiki` 及运行时源码零耦合，维护变动仅需同步词条索引并通过文档治理检查。

> **2026-12-11 非主租户全数据源本机桥接隔离（Local Data Bridge）**：新增 `app/research_web/multiuser/data_bridge.py`、`app/research_web/datahub/bridge_client.py`、`scripts/rwb_data_bridge.py` 及 `tests/research_web/test_local_data_bridge.py`（已登记至 `scripts/select_ci_pytest_shard.py`），并在 `tenant_policy.py`、`datahub/{catalog,providers,providers_wind,providers_wind_api,probes,__init__}.py` 与 `multiuser/{gateway,runtime,resident_binding,resident,__main__}.py` 接线，实现非主租户全数据源服务端禁发并统一路由至用户本人电脑执行。

> **2026-12-11 通用 Harness MCP（`/mcp/harness`）与 10 租户容量上限**：新增 `app/research_web/mcp_facade/harness.py` 及 `tests/research_web/test_mcp_facade_harness.py`（已登记至 `scripts/select_ci_pytest_shard.py`），在多用户网关挂载基于个人可吊销 Bearer PAT 的无状态 Streamable HTTP `/mcp/harness` 端点（仅暴露 DataHub 与 Skills，严格按用户隔离），并将 `RuntimePool` / CLI 活跃租户上限放宽至 10。

> **2026-12-04 Batch 2 研究所分组与内置 Skill 收敛**：新增 `app/research_web/capabilities/institute.py` 定义「5 总量 + 6 产业 + 公共底座 + 33 大师视角」13 组目录与 `public`/`internal` 可见性映射，并在 `CapabilityCatalog.summary`/`list()` 投影输出；同步补齐 `industry-research` 的 `get_stock_financials` 与 33 位大师视角第三人称口径及只读 DataHub 指引，新增 `tests/research_web/test_institute_taxonomy.py` 并登记至 `scripts/select_ci_pytest_shard.py`。

> **2026-12-03 DataHub 四通道收敛（Phase 2）**：`datahub/task_contracts.py` 新增 `dsh_schema_document` / `dsh_tool_definitions` 并导出 `app/research_web/runtime/datahub-tools-schema.json`，将内部 DSH 运行时（`runtime/public-data.mjs`、`guard.mjs`、`research-tools.mjs`、`launch_runtime.py`、`projection.py`、`fingpt_compare_node.mjs`）、能力中心（`capabilities/{models,tools,seeds,catalog}.py`、`qa_tools.py`、`scenarios/contracts.json`、`ui/{data-catalog,capability-actions,capability-workspace}.mjs`）与 `./rwb data` CLI（`app/cli/commands/data.py`）统一至 7 域 52 个规范 Wind 工具，保留历史会话/Automation 只读兼容并保持 `research-web-bootstrap.yml`（62 skills / 78 tools / 8 scenarios）与 `documentation_center.py` 标准库构建不变。

Mac mini 不可变 Release-Slot 本地交付与服务解耦由 `research_workbench_entrypoint/resident/deploy.py`（接通 `controller.py` 子命令与 `bootstrap.py` `RESEARCH_HOME`）、`research_workbench_entrypoint/resident/admission.py`、`app/research_web/service_manager.py`、`app/research_web/main.py`、`/api/research/resident`、`app/research_web/automation/service.py` 以及 `app/research_web/multiuser/{resident.py,resident_binding.py,gateway.py}` 共同实现：以 `<home>/releases/<sha8>-<ts>/` + `<home>/current`/`previous` 符号链接取代就地检出覆写，以 `<home>/resident/service.json` 作为单源配置并同步 `manifest.json`/`resident.json`，通过 `deploy-journal.json` 与 `transaction.json` 共同提供维护围栏，对应离线回归位于 `tests/research_web/test_resident_deploy.py`。

`git_safety.mjs`正式CLI通过`--backup-root`把外盘恢复点目录传给原执行器，
写WorkDisk前核对UUID/APFS/挂载点；跨设备跳过APFS克隆，仍由原容量准入和hash复制。
原Constraints执行完整GitSafety/快照容量测试，Checks维护分支接受这些确切配套文件，
未知或其他业务变动仍使用全量路径。安装及业务服务链不变。

`datahub/contracts.py::stock_kline_query` 为 assets 普通 history 和
`datahub/task_contracts.py` 共用的 completed raw daily 请求构造与校验。
`asset_workspace.py::_run_block` 仅在新合同覆盖的股票历史窗口接入，保留原来源与刷新；
其他形态继续原路径。定点回归见 test_asset_loading、test_asset_workspace 与 test_mcp_task_contracts。

主图 `asset_history_jobs.py::_query` 的规范 raw 历史分段也接该构造函数，
其余任务输入沿原 BusinessQuery；回归在 test_asset_history。

CI 的原 mcp_datahub_only 还接受 contracts/task_contracts/asset_workspace 三项同时变化的
确切桥接集合，原脚本保留所有DataHub/MCP回归并加入完整三资产模块；未知或混入前端/main
继续全量，规则与真实shell分支由actions_quota_governance测试核验。

DataHub 业务工具复用原账号 Host 与查询/快照链；Wind 七域目录、岗底斯正式不复权行情绑定、
仓库交易日缺口合并及财务字段边界见[业务工具合同](research-web-business-tools.md)。
源码变化尚未更新常驻服务；安装依赖与原固定 DSH 保持不变。

`mcp_facade/models.py`／`oauth_views.py` 管理新 `rwb.data.configured` 同意范围，
`tools.py`／`backend.py` 将来源发现与业务查询接回原 DataHub。
`datahub/providers_finance_mcp.py` 使用已锁定 MCP SDK 访问固定金融网关；连接字段由
原 `connections.py`／外部来源目录登记。回归在 `test_mcp_facade_datahub.py` 和
`test_datahub_finance_mcp.py`，合同见[金融 MCP](research-web-finance-mcp.md)。

上述金融来源文件及两个回归模块沿原 `research-web-inbound-mcp` 精确匹配路由到
L4/full-delivery；保留必要 CI，不把已知来源归入 unknown fallback，也不放宽其他来源匹配。

CI 的精确 MCP／DataHub 差异选择仍在原 Checks 步骤；测试清单位于
`scripts/run_mcp_datahub_ci.sh`，复用原分片和证据工具，不执行无关产品全矩阵。
范围正反例及真正 shell 分支在 `actions_quota_governance.test.mjs`；未知混入仍走完整路径。

私网网关架构文档导航修复复用同一选择步骤新增 `gateway_documentation_only`：真实差异必须
命中 `app/research_web/multiuser/gateway.py`，其余文件仅限
`test_multiuser_gateway.py`、`test_documentation.py`、04／05 架构说明、README 复核回执、
生成的 Python 文件索引、本 workflow 与范围测试。命中后 Python 只跑这两个模块，JS 只跑账号
会话与额度治理，跳过不相关的编辑引擎安装；混入其他产品源码、测试或未知文件仍走完整路径。
收窄原因是全量合同按既有记录超过 45 分钟作业上限被取消，不是用例失败。
Python 命令放在 `scripts/run_gateway_documentation_ci.sh`；GitHub 的 `run: |` 解码上限是
21000 字符，内联会越界，因此沿既有 `run_fingpt_source_ci.sh` 的脚本化做法，分支只保留一行调用。
该脚本本身也在允许清单里；新增或改名的配套脚本必须一并登记，否则选择器会回退全量。

接口响应 schema 与参数说明复用同一选择步骤使用 `api_doc_only`：真实差异命中
`schemas_responses.py` 或 `api_parameter_docs.py`，其余文件仅限 workbench／asset 路由、
`main.py` 单点接线、对应 Python 合同（含 `test_api.py`）、04 架构说明、架构映射、README
复核回执、生成的 Python 文件索引、架构首页及 Atlas、本 workflow、范围测试和
`scripts/run_api_documentation_ci.sh`。`main.py` 只有同时命中 `api_parameter_docs.py`
才进入该范围。命中后运行参数/响应文档合同、`test_api.py` 中的 schema/字段校验与同源用例、workbench 操作、
asset loading／directory、文档路由及对应 JS 合同，跳过编辑引擎安装；混合或未知文件仍走
完整路径。收窄原因是全量合同超过 45 分钟作业上限被取消，不是用例失败。

Fed RSS 跟踪在 `discovery/fed.py` 复用 DataHub `ext_fed/news` 的原始快照，`discovery/service.py` 冻结来源，`discovery/tracking.py` 沿原 Automation 调度与历史处理变化、质量及通知；专用入口在 `discovery/routes.py`，没有新增调度服务。

冻结 RSS 归档的来源元数据由 `research_quality_service.py` 在输入原件上下文中提取；报告 SDK 的 `research_report_plan.py` 经章节 `source_ids` 呈现绑定的元数据，`research_report.py::source_metadata_text` 与 Host 质量检查共用同一呈现规则，作者正文及财务观测继续沿原检查核对。

G2B 发布沿原管理员管理面提供 `docker/release.py`、冻结 Dockerfile/schema 与 `rwb-docker release`；账号 Host 的 `maintenance.py` 只在受管发布镜像启用维护排空。相关回归为 `test_docker_release.py`、`test_release_maintenance.py` 及原管理/API合同；晋级沿已验收的同一镜像身份，不启动第二研究执行器。

普通源码退出位于 `scripts/git_safety.mjs` 的 `runDelivery` cleanup，复用原共享控制器和任务/合并/clean/无占用检查；不默认备份、恢复重演或等待部署。回归在 `tests/javascript/git_safety.test.mjs`，`cleanupScope=source` 将源码状态与业务资源分开。

`resident/model_provider_upgrade.py` 的 `operate` 在当前五个
`ATTACHED_MCP_PRESERVATION_MODES` 的 forward apply 及非 `post_deploy_rollback(state)`
preparing 恢复中，取得原 BirthFence／安装作用域后执行 `validate_configuration`
和 `ops.verify(previous=True)`。对应回归留在 `tests/research_web/test_model_provider_upgrade.py`，
覆盖锁内顺序、配置与前版复核失败后 journal 保留、零切换，以及 Trial／完成后回滚排除；
不恢复旧财经日历常量或部署入口。当前合同见[围栏内复核](research-web-gateway-upgrade.md#附接-mcp-保全的围栏内复核)。

`.agents/verification-policy.json` 以两个确切文件将上述 Native 操作员及测试映射到
`research-web-native-upgrade` L4/full-delivery，并登记完整测试模块，保留通用完整检查、
原三项 CI 与 Windows 真机交接。`verification_policy.test.mjs` 验证两个入口的闭包及
相邻未知路径仍走 fallback；不以 resident 目录前缀扩张匹配，也不由规划结果认证实际升级。
Bootstrap 原 PR／push 路径清单分别显式覆盖对应测试，沿 Actions 治理回归核验实际触发闭包。

`test_artifact_retention.py` 的普通失败默认在结束、根身份及无占用核对后清理再生根，
保留真实失败结果；只有 `--keep-failed REASON` 明确保留复现用途。Checks 从真实事件base/head取变更，
纯此工具及文档修补只运行对应31项分片回归；产品改动仍走原完整路径，作业与依赖不变。

原PR续接的发布候选冻结位于 `scripts/git_safety.mjs`，复用原 `publishDelivery`；回归在 `tests/javascript/git_safety.test.mjs` 使用真实共享控制器与独立磁盘回执，防止同一对象替身掩盖旧快照。原prepared-amend合同与所有任务历史保持，参见[发布合同](AGENT_WORKFLOW.md#原-pr-发布候选快照)。

Docker 管理器的 `register --subnet` 与 `--resume-registration` 接续显式网段及未写账本的空 stage 资源；回归沿 `test_docker_manager.py`。

FinGPT 完成切换后的双入口回滚位于 `resident/model_provider_upgrade.py`。它根据已接受版本绑定旧配置和工件，重新冻结当前保全资料，并使用原联合事务的恢复步骤。回归位于 `tests/research_web/test_model_provider_upgrade.py`。

备份锁恢复和工作树身份复核由 `scripts/git_safety.mjs` 的显式维护入口发起，复用 v2 真实恢复。
锁恢复保留原锁和中断快照，工作树复核只更新已核实的设备号并另存原账本和回执。
执行、容量及证据边界见 [开发流程](AGENT_WORKFLOW.md#中断备份锁与历史工作树身份)。

Radar 修复的 Native 升级入口为 `apply-research-bot-freshness`。产品检查点及其后续操作员由 `model_provider_upgrade.py` 分别校验，回归使用真实 Git 合并树。

Research Bot 的 Radar 批次证据来自 `discovery/news.py`，由 `research_bots.py` 在冻结资料前检查。Radar 解包会保留上游明确报告的缓存标志，测试覆盖原始响应到 Bot 准入。

Research Bot 常驻部署由 `resident/model_provider_upgrade.py` 的 `apply-research-bot` 分派，配套验证位于 `tests/research_web/test_model_provider_upgrade.py`。操作员同时约束旧版本、产品树、受审源码及既有账号保全。

Research Bot 的请求模型和专用 HTTP 路由位于 `research_bot_models.py` 和 `research_bots.py`，运行沿 `automation/service.py` 与 `ResearchService.native_admission`。前端位于 `ui/research-bots.mjs`，回归覆盖专用路由、定时去重、原生技能回执和历史分页。

`resident/volume_identity.py` 核验 APFS 的卷标识及项目和数据目录的物理身份，并在原锁顺序内
修复设备号；`resident/volume_launch.py` 安装独立、固定的登录恢复工件。`resident/gateway_source.py`
准备非云盘的精确 Git 工作树，记录既有网关配置与 launchd 路径的成对迁移。回归在
`tests/research_web/test_resident_volume_identity.py`、`test_gateway_source.py` 和
`test_resident.py`，实机阶段另取启动和认证证据。

全市场逐日交互在 `ui/market-dashboard*`，首批操作在 `ui/market-daily-bootstrap.mjs`；事件与日历由原
`event_timeline` 保存事实及原件，`market_scoring` 提供真实原值与原资格缺口。显示证据不替代评分准入。

市场联合V2的双仓库切换在`resident/model_provider_upgrade.py`的`Operations.install`，
独立120秒上限并记录角色和耗时；既有真实事务夹具覆盖45秒成功及121秒回滚保全，未改通用命令读取器。

市场旧页可发现性：`ui/module-navigation.mjs`保留五个市场子页，原`market.mjs`业务不改；
`research_web_module_navigation.test.mjs`与真实壳层e2e共同覆盖内部tabs隐藏时的可见链接和选中。

私网事件明确动作修补：`multiuser/gateway.py` 的请求头允许集保留客户端已有意图；
`test_multiuser_gateway.py` 通过真实账号网关及Host中间件验证合法、缺失、非法与跨源情况。
不改变事件/评分Host的准入校验或采集计划，实页403复现和版本证据见同日任务报告。

三地综合总览：`ui/market-dashboard*.mjs` 负责只读投影和用户显式操作；原 `market.mjs` 完整保留
行情分析、沪深北行情和板块资金。`market_indices.py`／`providers_global_indices.py` 定义 global-v1
九指数真实报价与原生 OHLCV，MarketService 保留独立缓存；评分和事件仍由原领域核验。
模块边界与验收见[综合总览合同](research-web-market-dashboard.md)。

## 港美资产检索、F5 与 F9（2026-12-17）

以下路径相对 `app/research_web/`。

- 搜索从 `asset_routes.py`、`asset_global_directory.py` 查市场分区和排序。国金证券分页见 `asset_gj_directory.py`，官方指数版本见 `asset_official_indices.py`。
- 选源查 `datahub/task_contracts.py` 与 `datahub/broker.py`。个股档案、收盘、财报及腾讯日线查 `datahub/gjresearch_equities.py`、`datahub/providers_tencent_stock.py`。港指行情与成员分别查 `datahub/gjresearch_index_data.py`、`datahub/overseas_indices.py`。
- 搜索候选、图表加载、财务投影分别查 `ui_frontend/src/asset-candidates.ts`、`ui/asset-datahub.mjs`、`ui_frontend/src/asset-f9-model.ts`。验证入口见 `tests/research_web/` 下的 `test_asset_directory.py`、`test_gjresearch_phase1.py`、`test_market_indices.py`、`test_global_market_indices.py` 及 `tests/javascript/research_web_asset_overseas_charts.test.mjs`（相对仓库根）。

## WeKnora 资料适配（2026-11-06）

Host批准知识scope、原生query/read运行合同及0004可选源码资产分别显式路由L4；离线formal/current/API/store、runtime Node与补丁文本catalog分开，保留Constraints/Checks/MacBootstrap及Windows/Linux交接，未认证真实KB/模型或上游应用。

`scripts/check_research_architecture.mjs` 与其JS测试单独精确映射L4，保留四视口、hash、字体和原完整检查。Checks原分区清单加入 `test_weknora_formal_scope.py`、`test_store.py`、`test_capabilities_native.py`；Actions合同验证它们确实是分区命令参数，未增加job／runner／依赖。

单轮范围接线位于 `main.py` 的 Prompt／明确动作、`service.py` 的新会话提交、`store.py` 的同回执原子 reserve，以及 `knowledge_backend/routes.py`／`current.py` 的持久 grant 与原生首 turn 复核。正式检索和读取复用 CurrentQuery／CurrentRead 和不透明 hit_id，不另注册同名工具；`runtime/public-data.mjs` 仅从原生执行上下文传可信 caller，guard 保留正式拒绝且不回退 current。离线回归在 `test_weknora_formal_scope.py`、原 current/API/store 测试与知识工具 Node 合同；这组检查不认证真实模型／服务。0004仅为未应用上游可选资产，其manifest与文本合同在原 `test_weknora_kb_settings_patch.py` 验证。见[资料合同](research-web-weknora.md#host-批准范围的单轮研究)。

`deploy/weknora/docreader/plain_text_entrypoint.py` 在原DocReader启动检查后补严格UTF-8 TXT解析，保留原解析器和原件；离线回归为 `test_weknora_plain_text.py`，随原Checks步骤执行。现场只读挂载与真实入库另验，不由兼容层测试推定服务通过。

`app/research_web/knowledge_backend/` 分离固定上游客户端、原生用户认证、严格请求模型、内容寻址保全、服务与路由；`sync.py` 管固定目录观察／上传／current切换，`sync_storage.py` 管逐账号有界 SQLite 与内容快照，`current.py` 管会话命中、读取与用户冻结。`service.py`／Host 沿原生命周期管理60秒同步，`runtime/public-data.mjs`、`research-tools.mjs`／guard 将只读知识工具绑定可信会话，来源及质量链核对 Host 回执。`ui/knowledge-settings.mjs` 提供绑定、库选择和同步状态／明确动作；`scripts/weknora_candidate.py` 继续只读核对盘点、容量及20题对照。旧九份 `test_weknora_client/service/api/integrity/candidate/upstream_patch/retrieval_profile/cli/kb_settings_patch.py` 全保留，新增 `test_weknora_sync/sync_client/current/current_api.py`，JS 沿 `research_web_knowledge.test.mjs` 与质量工具合同执行。原上传、DataHub、档案及报告链不自动迁移；本轮仅检索的本机服务与实际模型、权限撤销、浏览器和正式报告分别验收。见[资料合同](research-web-weknora.md)。

统一导航封闭部署位于resident/model_provider_upgrade.py，使用UNIFIED_NAVIGATION_*独立常量，不覆盖旧PR168 NAVIGATION_PAYLOAD；原test_model_provider_upgrade覆盖真实Git范围、实际operate及v4恢复矩阵。产品5ff→b192、执行器及三CI、实际服务切换分别核验；不改controller/evidence/自动名单。

统一导航：ui/navigation-catalog.mjs 共享一级入口与原设置／情报／资产子项，module-navigation.mjs/css 处理选中、独立折叠、账号命名空间与窄屏焦点；app/shell/conversation-navigation 接原会话链。回归为 research_web_module_navigation.test.mjs 和 tests/e2e/research_web_module_navigation.mjs；只读夹具页面不认证实际服务或业务数据。

2026-11-05：`resident/model_provider_upgrade.py` 的EVENT固定组合为a398→604→58ad→546→e9→32b（保留65a关闭安全及受审交付恢复修复），原union/blob/mode及全账号采集关闭／保全／恢复不变。`gateway_configuration`／`start_gateway`仅目标持久MCP False，`verify`经真实fenced local/private health与原PID/启动/源码身份窗口接受严格False，规范JSON配置防0漂移；旧db2回滚原字段原样。原`test_model_provider_upgrade.py`新增真实HTTP读取协议、PID/birth/config漂移、完整组合祖先与事务回滚反例。最终资格及部署另证，见[部署合同](research-web-gateway-upgrade.md)。

研发进展由 `ui/progress.mjs`／`progress.css` 渲染，`ui/progress-data.json` 提供版本内内容，
原 `core.mjs`、`shell.mjs`、`app.mjs` 接入路由、底部入口及生命周期。
`scripts/check_product_progress.mjs` 校验内容、交付字段与 Changelog 生成区，
`tests/javascript/research_web_progress.test.mjs` 覆盖路由、证据缺项、过滤定位、安全与加载失败。
无新 Python、业务 API 或依赖；合同见[前端](research-web-ui.md#研发进展与更新日志)。

能力中心界面仅保留技能、连接器、插件；方法与通用步骤模板并入技能，工具进入关联详情，旧类型/版本/权限合同继续兼容。方法复制只产生普通 Skill 草稿，不改写历史采用记录。详见[能力合同](architecture/research-web/07-capabilities.md)。本地测试通过 `scripts/research_web_test_env.py --check --json` 查找项目共享环境，准备与复用边界见[开发流程](AGENT_WORKFLOW.md#复用研究-web-测试环境)。

事件研究：`event_timeline/` 管理个人事件、原件、修订、确认、冻结及来源采集；
`event_studies/` 管理固定窗口、对照、代理账本、试验与一次性验证；`market_scoring/` 管理
六维配置、证据时点、研究总分和当期事件适用性。`event_datahub_bridge.py` 只登记当前账号
DataHub 日线／日历引用，`event_preservation.py`／`event_diagnostics.py` 纳入保全与Doctor，
`ui/event-lab.mjs` 复用研究情报及策略模拟入口。回归为 `test_event_timeline*`、
`test_event_studies*`、`test_market_scoring*` 及 `research_web_event_lab.test.mjs`。
详见[集成合同](research-web-event-research.md)，缺少测试环境、真实来源或PIT证据不得报已验收。

入站私网只读 MCP 位于 `app/research_web/mcp_facade/`，与出站 `mcp_runtime/` 分开。`authorization_store.py` 复用账户库，`multiuser/accounts.py` 负责改密/禁用的同事务撤权，OAuth 与固定后端读取由 facade 分层适配并接原网关。四项工具只读操作员批准的冻结材料；不得调用来源抓取、会话创建或通用代理。接口和失败合同见[入站 MCP](research-web-mcp-facade.md)，定点回归为 `test_mcp_facade_*.py`；Doctor、安装与真机状态不能从静态目录或有令牌推断。

2026-10-31 存储留存：本机 `scripts/test_artifact_retention.py run` 亲自执行一批最多20个固定用例，记录真实退出码、JUnit/stdout/stderr与批次nonce，再做同inode隔离回收和中断重入；低级create/admit/retire供受审执行器使用。`research_workbench_entrypoint/iteration_resources.py` 的 `selected_evidence` 仅允许同批退休回执列出的成功输出不归档，`record_task/closeout` 对新任务固定完整选择清单和128MiB保留门，旧ledger仍走legacy-full。回归分别在 `tests/research_web/test_test_artifact_retention.py` 和 `test_iteration_resources.py`，工作流显式登记前者。完整格式、证据与失败边界见[留存规则](research-web-storage-retention.md)。

同日 `scripts/git_safety.mjs` prepared-amend 字段兼容只允许受管控制器新增的 `mergeSourceCommit` 等于旧feature身份，收养时原子推进为新feature身份；正反例和旧回执恢复仍在既有 `tests/javascript/git_safety_amend_prepared.test.mjs`。远端主线在首次发布前推进时，原 `prepared` 回执可经 `refreshPublishedBase` 精确收养已提交的祖先候选，刷新后的merge source绑定见 `tests/javascript/git_safety.test.mjs`；两路径均不改变分支保护、备份或发布门。

开发产物生命周期：`scripts/resource_lifecycle.mjs`验证项目固定runtime及原Git/资源最终认证，登记任务证据并向宿主预算报告BuildKit观测；`git_safety.mjs`在成功收尾事件接入，登记恢复点、按原保护门轮转并保留cleanup_pending欠账。`project_delivery_runtime.mjs`核对`scripts/vendor/leon-engineering/`的0.19.4来源、完整依赖清单与文件SHA-256，脱离全局安装运行；历史回执和宿主资源账本继续接续。桥合同为`tests/javascript/resource_lifecycle.test.mjs`，固定版本及无全局运行合同为`project_delivery_runtime.test.mjs`，详见[协议](resource-lifecycle.md)。
保留 pending 的恢复证书由 `git_safety.mjs::validateCloseoutRecovery` 只读复用完整恢复校验及引用保全；真实 Git/v2 证书桥的正反例复用 `tests/javascript/git_safety.test.mjs` 现有恢复夹具，不调用交付入口形成递归。
桥使用静态 ESM live binding，`git_safety.test.mjs` 的真实 Node 子进程以生产 `git_safety.mjs` 作为 CLI 入口，验证 pending 证书能越过恢复门抵达运行时门、坏证书仍拒绝且没有 unsettled top-level await。
桥以共用内核现有 `protection` 保存上游已选择并验证的必要原件归档；已登记保护身份用项目只读指纹复核，旧未保护/隔离中登记拒绝继续事件。`tests/javascript/fixtures/resource_lifecycle_kernel_contract.mjs` 为显式宿主真实内核临时 store 合同，不修改共享源码或真实宿主 ledger。
同桥读取私有 `cache-report-delegation.json`，只委托 `rwb-buildkit` 的冻结统计报告；默认路径不变。双 Git、私有 FD、授权观察链与报告前漂移反例在 `resource_lifecycle.test.mjs`，真实单 adapter/owner 保持在原显式 kernel 合同。

上线验收后的工作树退出由 `resident/controller.py` 触发现有健康和实际 revision 门之后的管理命令。Git 管理入口 `scripts/git_safety.mjs worktree-retirement` 绑定部署和任务身份，`scripts/native_retirement_acceptance.mjs` 复核当前 Native 进程、验收和回滚包，`scripts/git_deployed_worktree_proof.mjs` 从独立临时 Git 对象库验证内容、索引、权限和该树的 Git 恢复引用。近处合同见 `deployed_worktree_retirement.test.mjs`、`git_deployed_worktree_proof.test.mjs` 和 `tests/research_web/test_resident.py`，均沿用现有验证入口。

2026-10-31：`resident/trial_retirement.py` 的固定 `rename-only-v2` 容量策略仅由新 successor 执行模式选择，原授权 digest 和 v1 保持；退役记录 v2 在复制前检查完整 journal 与 rename-only 总量，恢复时复核策略及硬链接。`resident/trial_successor.py` 为原 `model_provider_upgrade.py` 提供固定90e交接、小恢复包、精确job暂停/恢复及逐代单PID排空；原操作员提供 `handoff-trial-retirement` 和完成回执约束的 `apply-trial-retirement-v2`，不另建执行循环。回归在 `test_trial_retirement.py`、`test_trial_retirement_upgrade.py` 与 `test_trial_successor.py`，保全 helper 测试保持；现有 Native 维护拓扑不变，不从容量测试或合成CLI推断现场部署成功。

试验退役入口 `resident/model_provider_upgrade.py` 的 `apply-trial-retirement` 在既有
Native 维护事务内固定 b800e503 前版与 db2ae9a4 产品，执行器评审身份另行绑定。
`resident/trial_discard_backup.py` 负责账号数据库／绑定／索引／报告目录的有界保全和恢复核验；
`resident/trial_retirement.py` 负责归属复核、会话目录归档、关联生产者退役及恢复日志。
既有 `recover`、三锁与 BirthFence 继续生效；源码测试不代表现场已停写或切换。
完整授权与异常恢复边界见[操作说明](research-web-trial-discard.md)。

专业协作入口沿 `specialists/routes.py` → `specialists/service.py` → 私有 `SpecialistLedger`，模型执行仍由 `runtime/specialists.mjs` 调用原生 continuable subagent；guard保留原子Agent配额。`main.py`／`service.py`复用原发送、截止、取消和详情，`research_quality_service.py`追加协作未完成门。UI入口与状态复用原会话，见[合同](research-web-specialists.md)。

备份快照链：`scripts/backup_fd_clone.mjs/.py` 实现可选 Darwin FD 原语，
`backup_capacity.mjs` 仅测量实际目标 FS 的已知单文件流预算，`git_safety.mjs`
保留原快照身份与恢复校验并在必要 resourcePhase 后限定复用既有工具链选择。
直接回归为 `backup_fd_clone.test.mjs`、`backup_snapshot_capacity.test.mjs` 与
`test_backup_fd_clone.py`；CI 沿原 Git safety / Mac 环境检查步骤登记，无新服务。
整体 Git 阶段峰值仍独立未闭，见[计划](plans/2026-10-30-backup-cow-admission.md)。
快照审计日志独立为恢复点metadata，不进入共享载荷池；`delivery --status --defer-cleanup`
只显式延期自动收尾，原评审／CI／合并与显式cleanup检查不变，也不签发阶段准入。

quality收尾：watchlist-import.mjs按owner+draft保留/清空原生File控件并拒绝retired scope响应；watchlist_import.py核心函数与TypedDict注解补齐，asset_workspace仅作DTO边界cast/返回类型对齐，无新业务字段。research_web_watchlist_proxy.mjs以inert本地sink和合成proxy/凭据home挑战运行inbound-only夹具及native拒绝。

SPEC P2目标metadata修复位于ui/core.createWatchlist成功事件、asset-controller列表metadata重读、asset-workspace局部props同步与watchlist-import.updateWatchlistTargets；app.mjs不变。research_web_watchlist_import_lists.mjs用真实current observation的原按钮验证零列表首建、A后新建B和真实partial同节点/File链。

自选导入：watchlist_import.py负责严格CSV、精确目录决定、预览/回执预算与一次保存；asset_directory.offline_snapshot只读完整本地缓存；asset_workspace的原create/add及新preview/confirm共享Store.write_lock，store.save全段重入同锁。ui/watchlist-import.mjs接入既有自选抽屉，原controller只重读列表，不增app.mjs；原disclosure机制保留More状态。测试为test_watchlist_import.py、research_web_watchlist_import.test.mjs与同名真实Host浏览器旅程，边界见[合同](research-web-watchlist-import.md)。

报告操作HTTP接线提取为ui/report-operations.mjs，捕获页面代次、项目和单请求忙态，复用原端点；它不执行研究或替代DSH。app.mjs缩至260079字节，保持原256KiB健康正文上限。

报告生产 UI：ui/report-workspace.mjs 负责目录、所选 Run 状态和交付投影，report-workspace.css 沿原主题；core.mjs 解析 #/reports/:id?tab=&run=，app.mjs 接原 API 和带代次读取，shell.mjs 控制主导航权限。report-workflows.mjs 共享配置/历史区块和证据，weekly-production.mjs 保留原日程及来源合同；tests/javascript/research_web_reports_workspace.test.mjs 覆盖深链接、拒绝、历史未知和失效文件。

2026-10-28 alias修复：reader.source_file_identifier作纯metadata分类，source_file_record/verify_source_file_bytes由Store.files/file_path/open_file、Dossier file alias和Claw.reference共用；_publish_source覆盖postproof所有写/sync/readback/index异常，_write_capture_body/_rollback_capture_body保存并核exclusive inode。近测试test_capture_file_alias含真实失败注入/crash orphan/HTTP/Dossier/copy拒绝及真实上传/source正例。

2026-10-28 capture SPEC修复：research_web_sources.fetch_document/worker_document_bytes/fetch_owned_document保留并校验framing producer，capture_proof由Host私有文件绑定source记录/正文；Dossier._resolve窄接点复验。snapshot_capture_proofs由原snapshot_dossiers消费，Store.purge增固定sid目录；近测试test_source_capture_proof、source_capture_fixture与原source/保全邻近。全部响应夹具离线真HTTPResponse，Native两例独立Darwin，旧证据不回填。

2026-10-27 C1/C2：`scenarios/execution_bindings.py`及版本化JSON保存140/284闭合静态执行绑定，原参数未有alias全部拒绝；`scenario_source_versions.py`由`scenario_pack_inputs.py`在真实原件重读后投影已保存Host web capture，未知语义保留缺口。相同原sid/source ID引用复验后去重，不将同hash不同登记合成独立上游。近测试`test_execution_bindings.py`、`test_pack_owned_sources.py`含真实Native两包成功/撤权及原source资格反例；生产JS/旧八合同不改。

2026-10-27 C0：`scenarios/packs/contracts.py:method_version`仅提升deduplicate_source_versions及其两消费包；`pack_resources.py`冻结v2合同路径/hash，`pack_result_contracts.py:frozen_definitions`从私有封印资源读回固定v1/v2合同并核原输入schema，`scenario_pack_execution.py`沿原产物读回使用它。`pack-*-contracts-v1.json`保留633原字节，近测试`test_pack_source_versions.py`含真实633旧冻结writer产物与新unknown角色；其他七包版本、历史relocation及非pack档案保持原门。

B1 验证依赖复核：`pack_dependencies.py`/`pack_import_policy.py` 负责 v3 实际导入身份与 Native 精确导入门；`scenarios/packs/format_profile.py` 为 Host 和冻结核心提供同一私有 date/date-time 校验。`contracts.py` 只改验证接线，`sandbox.py` 仅 pack literal 分支省去普通 report SDK 预载。测试增加 import/format 正反例，旧执行/输出/历史证书门保持。

2026-10-27 B1 SPEC修波：`capabilities/pack_equivalence.py` 重验每用户直接old→current证书／完整endpoint事实，`scenario_pack_reads.py` 只服务Dossier现有snapshot读取；`service._validate_data_query_scope` 为无写声明检查，原三参callback／严格records保持。`capabilities/pack_result_contracts.py` 独立定义并冻结receipt/full/root/component全部审计必需结构，不从结果反推required。新增 `test_pack_history_read.py`／`test_pack_output_schema.py` 以及多hop直接证／事务磁盘故障／旧门回归。

2026-10-27 九包 B1：`capabilities/pack_resources.py` 冻结唯一纯核与资源闭包，`pack_dependencies.py` 和包内 `pack-runtime-lock.json` 绑定已安装锁定依赖，`pack_native.py` 只写单次 bundle；`scenario_pack_inputs.py` 负责真实原件映射与输入封印，`scenario_pack_execution.py` 负责原私有桥上的一次准入／完成及独立文件读回。`scenarios/pack_catalog.py` 补九包合同，原八合同／140 静态基线字节不变；`workbench.py`、`service.py`、Native JS 和 `sandbox.py` 接原交接／质量链。近测试为 `test_pack_*` 及无 LLM 的 `tests/javascript/helpers/pack-native-driver.mjs`。UI、140 完整执行映射、真实模型／供应商和跨平台仍是后续独立验收，不因文件保存通过。

2026-10-27 研究场景首批：`app/research_web/scenarios/`维护固定 62／78 对照与八场景合同，`scenario_handoffs.py`与原`workbench.py`负责本人原件／身份／截止、完整请求幂等、来源链与未知创建；实际发送和质量绑定仍在`service.py`、`research_quality.py`及`research_quality_service.py`。`asset_research.py`与`ui/asset-research.mjs/css`投影已取得资料摘要、2–5 对象比较和资料声明；`ui/scenarios.mjs/css`串接原资产／资讯／FinGPT／Claw。新回归为`test_research_scenarios_catalog.py`、`test_scenario_handoffs.py`、`test_scenario_review_regressions.py`、`test_asset_research_workspace.py`及对应 Node／真实临时 Host 浏览器旅程。原禁用方法、质量门、资料／账号根和唯一 DSH 保持；[实施计划](plans/2026-10-26-seek-alpha-core-parity.md)保留后续组合包、深研、角色与资料跟踪范围。

分钟K入口asset_routes.MinuteKRequest / observations/{id}/minute-bars，asset_workspace.MinuteK负责账号生命周期，asset_minute_k负责有界查询/规范化/复权/底稿桥接，ui/asset-minute-k独立画布。test_asset_minute_k、test_datahub_cjpy实际Broker链和research_web_asset_minute_k覆盖新合同；原intraday、日周月及安全排空保持。

分时：asset_intraday.py负责固定最近市场数据日/分钟时间校验/缓存合并；datahub/intraday_contract.py固定已核厂商字段定义，providers_cjpy.py只为1m股票请求封闭字段；asset_routes.py声明认证内POST，workspace.close排空；ui/asset-intraday(-option).mjs负责独立canvas/取消/迟到响应，app.mjs按原生命周期挂载；不写入日线、筹码或原观察块。

天软报价单位修复只在 CJPY 0.5.2、显式沪深股票身份和实际 day 周期均核实时，为新 market_snapshot 原生 vol/amount 带出 share/元及独立字段字典证据。与原日线相同的100股/手仅在展示层执行；原始 rows/raw、旧冻结、其他SDK/资产/别名保持不变，无新节点、HTTP、依赖或研究引擎。

全市场广度组合后继位于resident/model_provider_upgrade.py及原test_model_provider_upgrade矩阵：MARKET_BREADTH固定b800→4c72，reader193f4fcc/lock7c631d4f不变，接入原源码并集、manifest、全部账号后台/市场/Native空闲及恢复。真实operate和真实Primary/LegacyBinding反例覆盖Host true/null提前拒绝；不进入周报桥或Wind恢复。

`capabilities/catalog.py:save` 的序列化写入优化保留原临时文件、flush/fsync、replace 和错误清理。`test_capabilities.py` 覆盖 UTF-8 字节一致、单次 write、序列化/fsync/replace 失败保全；真实 API 冷构造和原依赖清单新鲜性测试继续执行。

冷启动来源见证修复仅在 `service.py` 提前初始化原 `research_web_sources.request_state` 使用的两张内存表。`test_resident.py` 使用真实服务构造和 HTTP 投影验证首次来源操作前的空闲，以及实际登记/取消/tombstone；来源读取安全回归保持。`main.py` 的缺失见证拒绝不改。

Wind 清理故障的分项活动见证位于既有 DataHub worker/Host resident 状态；严格只读恢复准备位于 `research_workbench_entrypoint/resident/wind_cleanup_recovery.py`，私有无强杀停止构件位于 `service_manager.py`。目标测试分别覆盖活动归约、旧 Host/混合未知拒绝和单 PID 信号边界。此阶段不开放 apply，不改普通部署/profile/controller 信任链；完整恢复事务与旧现场恢复仍未完成。

admission-v2顺序修复位于原model_provider_upgrade.py和原操作员测试。真实gateway_upgrade.verify_primary不修改：新v2先身份预检，桥/GET后完整g验证、fresh strict Host=False/Native=[]再原idle；测试从真实operate调用原g与LegacyBinding，覆盖此前mock漏掉的桥前拒绝。

周报准入修复位于report_workflows/weekly_execution.py、runtime.py和service.py：Host冻结13工具/逐文件输入，普通capability data gate保持。research-tools.mjs与sandbox.py传递Host input_policy并支持literal冻结文件，只读审批与原目录scope兼容。新提交协议为weekly-admission-v2，旧未知只recheck，正确首提/显式未RPC恢复均有持久claim及真实Sender/Seatbelt回归。

资产行情条固定为“收／幅／开／高／低／均／量／换／振／额”，金额只写万／亿，两位小数；币种和原单位保留title。已识别沪深北股票且来源明确为股时，量、成交量副图/VOL/MA与右侧已确认单位报价统一按100股/手展示；未知单位和非A股不猜倍率。原始OHLCV、复权、周月聚合、指标、筹码及冻结快照不改，股本和财务金额保留原单位；只改展示投影，无新依赖、服务、路由、节点或研究引擎。

全市场预览封闭部署继续由 `research_workbench_entrypoint/resident/model_provider_upgrade.py` 及原 `test_model_provider_upgrade.py` 矩阵维护。`reviewed-market-preview-v1` / `apply-market-preview` 绑定36fd990c→e56d9718，背景/工作流/市场空闲及全账号保全恢复沿旧合同；最终资格与实切换分别记录。

资产V9只修复已复现的CI证据容量阻断：压缩下载仍限8MB，ZIP总展开仍限64MB/2000项，单job展开明确限16MB，保留完整流、UTF-8、CRC、唯一路径、checkout/tree与时限校验；超过新上限仍拒绝。固定产品b500fcbe、实际前版b4384470和新reader哈希，V1–V8旧身份保持；无新服务、HTTP、依赖、秘密、数据根或执行引擎，原图拓扑保持。完整候选须重新Router/独评/原三CI/Mac安装；实际空闲、全账号保全和认证页面另证。

资产V8位于resident/model_provider_upgrade.py：ASSET_V8常量、previous_for/review_assets/target_manifest及CLI闭合分派；加入原64MiB reader、市场inflight和后台空闲检查。test_model_provider_upgrade复用全部旧恢复/真实Git矩阵并补V8固定pin和后台拒绝反例。最终产品固定为包含PR216/217/219的真实merge组合，部署/认证页面另验。

历史验收产品冻结于bb4d2e65，随后原Native联合操作员新增reviewed-etf-historical-v1/apply-etf-historical，前版仅b4384470；原v4全账号/档案保全、严格reader、空闲/恢复及产品union/blob/mode门不改。最终同一PR普通merge保留产品祖先，再完整独评和原三CI；源码准备不授予常驻切换，合同见research-web-gateway-upgrade.md历史验收章节。

华安历史验收：report_workflow_routes/runtime固定专用创建及Run.execution_purpose；DataHub/providers_wind_excel_weekly、weekly_data/workbooks/quality沿可信运行上下文区分正式和事后采集。report_rendering/report_render_script在bind计算文件哈希前加历史标签，weekly_quality读回核对并拒绝历史正式定稿；UI周报入口与manualAccepted同样分离。test_report_weekly_historical_acceptance覆盖新分支，原正式/原件/质量回归保留。设计与实现计划见docs/superpowers/内2026-10-24-etf-historical-acceptance文件。

2026-10-23 ETF Native封闭后继：`resident/model_provider_upgrade.py` 新增
`ETF_WEEKLY_V2_MODE/PREVIOUS/PAYLOAD` 和 `apply-etf-weekly-v2`，旧版固定5343e18d、
产品固定PR209 `56709a8dbb6e01d2ab17b64533319e199ebef86f`。只纳入原分派、严格reader、
市场空闲与全账号保全/恢复矩阵，复用PR209的`dossier_preservation.snapshot_dossiers`，
旧v1、controller/evidence与安装锁保持。近处`test_model_provider_upgrade.py`扩充固定pin、
真实Git union/blob/mode、wrong previous、活动及主/私账号档案保全与恢复反例；
合同见[ETF v2](research-web-gateway-upgrade.md#华安etf周报固定部署v2新目标待授权)。
新组合目标尚未获得独立部署确认；本机/旧PR209 CI、v2最终CI、实际切换与正式报告质量分开。
沿原Native/Host/网关拓扑，无新增服务、HTTP、权限、依赖或执行器，日程继续关闭。

今日发现定位：`app/research_web/discovery/models.py/sources.py/handoff.py/service.py/tracking.py/routes.py`分别负责严格选择、真实来源、原生身份/上下文、单次研究、独立跟踪与HTTP；`ui/discovery.mjs/css`由原app/core/intel/index接线。Store预留身份、Snapshots归档/复制、Automation伴随原子保存及gateway/runtime容量恢复沿现有模块。测试为test_discovery、test_discovery_tracking、test_discovery_routes、research_web_discovery及既有多用户回归；权威合同见[今日发现](research-web-discovery.md)，机器索引与API Atlas同步。

2026-12-22 资讯中心（AlphaDesk 模式）：`app/research_web/discovery/news_center.py` 实现 25 路 DataHub 外部媒体源并发抓取、48h 按账号 SWR 缓存、二元组 Jaccard 聚合与 24H 半衰期独立信源热度，经 `discovery/routes.py` 暴露 `GET /api/research/discovery/news-center`；25 路媒体源统一登记于 `app/research_web/datahub/external_sources.json`（69 源）；前端 `AlphaDeskNewsCenter.tsx` 与 `styles/news-center.css` 在 `IntelWorkspace.tsx` 替换默认「实时资讯」视图并保留「机构观点」，通过 `FinGPTTerminal.tsx` 预填闭环打通「AI 解读」至 FinGPT，并在 `shell.css` / `workspace-polish.css` 为左侧图标 Dock 增加 `1px` 分隔线。单元测试为 `tests/research_web/test_news_center.py` 与 `tests/research_web/test_external_sources.py`（已同步登记 CI 分片与 `ci_scope.py`）。

华安经济底稿字段由 Excel Provider 保留，`weekly_sources.verify_weekly_economic_export` 从同版本原件独立重放，`weekly_data` 在数据门接入。时间原文及有限数值不推测单位或时区；八列底稿完整保全，Word 原三列不扩。仍沿既有 Host／DataHub／DSH／确定性排版链，无新执行节点。

SPDR `providers_external.py` 的 `spdr_projection/spdr_fields` 是四项原生数值和字段定义的共同入口；
`research_snapshot_store.py` 写入前重新解析原件，`research_warehouse.py` 绑定专用版本/单位身份，
DataHub `__init__.py` 拒绝新查询复用旧未解析缓存。近处回归为 `test_datahub_spdr.py` 和
`test_spdr_warehouse_integration.py`，覆盖源格式、提前拒绝、原件绑定、授权、冻结恢复及旧回执可读；
真实 HTTP/Host/PostgreSQL 和同候选 CI 证据由任务报告分别记录，不能以合成样例代替。

2026-10-23：终端Native部署入口仍为`research_workbench_entrypoint/resident/model_provider_upgrade.py`，新增封闭terminal profile并复用原version4事务／严格保全，不开放任意PAYLOAD。完整操作员回归覆盖旧profiles与terminal，产品后端130例单独记录；PR201产品合并后由主任务固定最终PAYLOAD，再完成组合候选独评、完整Router及原三CI。对应身份与未执行部署状态见[部署合同](research-web-gateway-upgrade.md#全市场终端固定部署2026-10-23)。

全市场终端由`market_indices.py`定义core-v1固定12与terminal-v2共24指数及分组；`market_analysis.py`计算三周期证据与官方六风格矩阵，`market_portfolio.py`管理账号持仓预览/确认及有界文件。market_routes/service复用原维护准入、缓存生命周期；ui/market-terminal.mjs组织原生终端交互，market.mjs保留行情表/成员/导出。近处回归test_market_indices/test_market_terminal和research_web_market_terminal覆盖真实契约、上海跨日、陈旧估值拒绝、账号及迟到响应；真实来源和浏览器独立验收。
构建器失效登记恢复由`rwb-docker builder-reconcile`早分发到`research_workbench_entrypoint/builder_reconcile.py`，复用`iteration_cache.operation_lock`。近处`test_builder_reconcile.py`覆盖指纹、错引擎、部分资源、恢复前零mutation拒绝、带全局选项的活动build/bake和停止终态；真实Docker恢复及旧任务清理另留证。

2026-10-23 ETF Native操作员准备：`resident/model_provider_upgrade.py`增加封闭
`ETF_WEEKLY_MODE/PREVIOUS/PAYLOAD`、`previous_for/review_assets`与`apply-etf-weekly`分支，
复用v4保全/恢复、大索引读取、v6固定完整CI日志读取器及市场inflight门。PREVIOUS固定当前登记
`5343e18d9f203a87f2d958218e4288afa527711f`，PAYLOAD固定PR198真实merge
`988046d23f9951f889a3b9d02e355ed59fd6aa65`；操作员独立验证、评审及CI另证，本轮不部署、不安装依赖。
`test_model_provider_upgrade.py`将新mode加入原真实Git/历史profile/全账号保全/阶段恢复矩阵，
补固定身份、Host/Native/私有池活动未知和原manifest锁保持回归；原API活动见证保留。
部署合同见[ETF离线准备](research-web-gateway-upgrade.md#华安etf周报固定部署profile仅离线准备)。
无新增服务、HTTP、schema、数据库、依赖或第二执行器，原架构节点/边不变；正式切换仍需单独授权。

2026-10-23宏观闭环：providers_external.py校验官方NYFed/Treasury/WorldBank封包；providers_akshare.py在既有public_worker内执行cpi/gdp/pmi/m2固定请求；catalog/broker只声明实际支持的序列。DataHub新查询缓存、ResearchWarehouse身份与SnapshotSeries准入分别核对合同版本，旧call_id和冻结证据保留。国内观察期及累计GDP语义不借用披露时点。公开错误封包/空参考线/分号CSV在同一external Provider修复，不扩数值仓白名单；真实失败与临时库证据见本轮来源台账和任务报告。

公开数值合同 `official-numeric-v2` 定位于 `datahub/providers_external.py` 的
`official_numeric_request/_official_rows`：仅 NYFed rates、Treasury cash、WorldBank inflation。
`__init__.py` 跳过旧版本 session cache，`research_warehouse.py._snapshot_series` 只增加这三项
schema/units 身份，授权摘要不变；`research_snapshot_store.py` 保留 strict complete 准入并开放
NYFed/Treasury 固定入口。定点离线回归 `test_datahub_official_numeric.py` 使用公共原响应及
对抗变异验证过滤、身份、分页、null、freeze恢复和旧receipt。没有新增引擎、HTTP入口或依赖，
仍沿既有 Host → DataHub → Provider/ResearchWarehouse 拓扑，现有图的节点/边不变；真实
厂商/PG/CI证据与离线回放分别验收。

2026-10-23市场限价/昨日/历史：`datahub/providers_market.py`负责同批f350/f351、有效限价状态/覆盖与收盘见证；`market_service.py`负责精确日历/逐股昨日金额重算、同用户同key真实资金日线留存及原子恢复；`ui/market.mjs`展示确认涨跌停/未知、昨日来源或缺口和五类日线资金历史表。定点回归沿原test_market_provider/service与research_web_market清单，无新依赖、HTTP路径或第二研究引擎；[口径](research-web-datahub.md#无会话全市场数据)与缓存/API文档同步，真实源/认证部署另留证。
华安 Excel 主源为 datahub/providers_wind_excel_weekly.py，weekly_sources.py 校验锁定合同，weekly_data.py 独立复算日历、端点及采集时间，evidence.py 输出冻结事实。runtime.py/weekly-production.mjs 禁止本轮 Excel 日程并区分历史验收。近测试 test_datahub_wind_excel_weekly.py、test_report_weekly_acceptance.py 和 JS weekly production；连接兼容修复自身无新拓扑，完整来源分支已更新09/10图。
schema4 的黄金单点资源重放在 weekly_sources.py；weekly_data.py、DataHub、weekly_quality.py 与
weekly_workbooks.py 传原 Run 资源上下文，补查快照不得脱离原证据取得通过。定点回归为
test_report_weekly_gold_supplement.py；schema1–3 与 API 合同保持。原始 EDB、原生补查、封包、质量及
文件各保留自己的哈希，不以预检布尔值代替正式生产。

2026-10-23 华安周报 Excel 预检发现 macOS `lsappinfo` PID 输出与 xlwings 解析不兼容。
`data_layer/adapters/wind/excel_instances.py` 只在已复现的 Mac 整数解析失败后规范化该私有模块的
PID 读取；无法确认实例身份时不另开 Excel。`client.py` 同时识别 Mac 溢出区域的空字符串，保留零值。
未新增 HTTP、数据源、执行引擎、持久格式或依赖，既有架构图拓扑保持；详见
[Wind Excel 模块](modules/data_layer_adapters_wind.md)。实采覆盖、生产源切换与成稿验收分别记录，
不能由这项连接修复替代。

## 资产筹码与行情精炼（2026-10-23）

`asset_chip_inputs.py` 校验逐日换手身份/覆盖/单位，并连接同复权价格与原始量额；`asset_history_jobs.py` 按32个日期串行查询现有 Broker/Provider，带筹码任务只在全部验证后发布。`providers_cjpy_assets.py` 校验固定厂商因子定义；不使用旧全局凭据。`asset-chips.mjs` 为概率守恒的换手衰减/三角或平均分布模型；`asset-chip-panel.mjs` 提供统计、龄分层、历史叠加和设置。`asset-layout.css` 实现已批准的连续工作区，`asset-format.mjs` 只做万/亿显示。测试分别为 `test_asset_chip_inputs.py`、原历史/CJPY合同及 `research_web_chip_distribution`、资产 chart/loading/tabs/format 回归。三项独立评审问题（原子桶重复、重试丢旗标、设置签名遗漏）均有定点回归。


iFinD历史行情仍由 `datahub/providers_external.py` 的原 `fetch/numeric_envelope` 链处理；
`_quantapi_history_body` 在取密前验证旧flat或官方reqBody参数并精确包装一次，目录保留
`cmd_history_quotation` 身份、固定出口改为官方 `history_data`。近处
`test_datahub_numeric_sources.py` 覆盖官方形状、失败、空值、长度和字节保真；全null结果为
`partial/history_values_missing`，不提升原生快照/正式回测或单位核验状态。无新Provider、凭据后端或依赖。

公开indices个人仓库闭环定位在`datahub/market_reader.py`，默认注入点为`service.py`的MarketService构造，POST采集点在`market_service.py._collect`；`research_snapshot_store.py`只额外接受固定12指数原生封包，`research_warehouse.py.capture_identity`提供无秘密profile epoch。定点回归为`test_market_reader.py`与opt-in `test_market_reader_live_postgres.py`，后者复用已有socket-only临时PG helper，结束停止并删除自有实例；不会触及5432或部署服务。取消/close真实draining、跨用户根和profile/source变更、部分响应保护是该桥验收边界；公开源无独立grant、多源等价及正式PIT仍未实现。

组合v5的 `target_manifest` 只为本次已授权的新锁固定目标哈希；`Operations.install` 启用目标清单、恢复原清单，`validate_configuration` 保留精确二选一。旧profile不改，新增八profile清单回归并继续原完整恢复矩阵；安装三包与pip check是实际部署前的独立证据，不由清单字段代替。

PR188合流后当前v5的PAYLOAD由root固定完整组合产品88ef3817，PREVIOUS仍51f09；初始9bc4身份是历史检查点。一行verify_primary业务读取修复源码为8f2cb39a，DataHub仓库与新04数据流按PR188来源保留，不将两者混成同一已提交源码。用户允许组合验收后部署锁定baostock0.9.4／psycopg3.3.6，不启用／迁移DB或改外盘；源码／兼容回归由root负责，旧a114三CI与新候选重验分开。

资产v5部署大索引修复只在 `model_provider_upgrade.verify_primary` 的v5分支复用既有64 MiB业务读取器；原元数据1 MB上限和旧profile不变。回归位于 `test_model_provider_upgrade.py`，覆盖大索引绑定及五种旧profile无变化；原完整事务、恢复和安全读取矩阵继续执行。无新节点、API、格式或依赖，现有图准确，部署合同见[网关升级](research-web-gateway-upgrade.md)。

2026-10-22资产交互v5部署定位在`resident/model_provider_upgrade.py`的ASSET_V5_MODE／PREVIOUS／PAYLOAD、原ASSET_MODES、previous_for、review_assets和CLI分派；近处回归为`test_model_provider_upgrade.py`。固定旧51f09、产品PR185真实merge9bc4，禁止运行时任意版本；原controller／evidence、恢复、保全、产品源码、依赖及CI配置不改。无新架构节点或数据流，原图仍准确；完整验证及未部署状态见[任务报告](../.ai/reports/test_report_asset_interaction_v5_deploy_20261022.md)和[部署合同](research-web-gateway-upgrade.md#资产交互与数据-v5-2026-10-22)。

行情缺口部署使用封闭 `reviewed-market-gaps-v1` / `apply-market-gaps`：旧版固定 `99d3ee34977c47189a5638207c109a555f52a687`，产品源码检查点固定 `9faeeca3003a912ca75799fb27b635ba1bb87a1a`。检查点为本轮产品修复的不可变祖先，最终操作员/产品组合目标仍必须最新已合并 master、独立评审和原三项 exact-tree CI（含 Mac 干净安装）合格；不把检查点冒充合并版本。复用原 version4 保全/恢复，并在原维护锁内额外核对 MarketService 的 inflight 明确为空；未知或正在采集时不切换。旧 profile、controller/evidence/网关模块字节及模型/账号权限保持，无新部署节点、HTTP或依赖，原图准确。

全市场缺口修复（2026-10-22）：股票列表增加东财官网 f292 交易状态；同身份、同日单股接口有界补取空成交额与停牌参考价。停牌、未上市单列，不计平盘；已上市股票成交额全部覆盖后才合计。沪深大盘日线资金改用已实测访客端点，使用自己的来源、日期、采集时间与返回行数，不沿用板块元数据。无新依赖、来源权限或研究会话；原 Host/MarketService/DataHub/东财拓扑不变，现有图及 API Atlas 不重画。

市场部署的 read_business_index 复用原64MiB业务上限；retention、idle及市场profile的verify_primary统一使用该读取器，gateway_upgrade.py仅增加默认仍为原元数据读取器的显式参数。市场profile单独固定该模块SHA-256，旧profiles不接受新增例外；大索引及网关额外字节/模式/删除拒绝由同一操作员测试覆盖。

2026-10-22 全市场常驻部署使用封闭 `reviewed-market-overview-v1` / `apply-market`：旧版固定 `4d2e3c408663b64be9e58b03213f4ca8f1152733`，产品固定已合并 PR179 `5de7e5f2db95b8b501905af9cfdc30e8fe84db0b`。复用原 version4 事务、空闲准入、BirthFence、全部账号索引冻结和内容寻址恢复；旧 profile、控制器、证据读取器及自动兼容白名单保持。操作员候选须独立评审及原三项 CI／同候选 Mac 安装通过，再按用户授权切换并在真实认证页面验收。 该封闭部署事务本身不新增服务、HTTP、持久格式或依赖；它沿用当时已审的图与 API Atlas，不要求重画 HTML/PNG。Windows/Linux 原生与 Docker 产品层保持各自未执行状态。

2026-10-22 资产交互与数据定位：`asset_directory.py`负责账号目录索引、代码／名称／GB2312简拼排序、24小时缓存、授权指纹与有界原子文件；DataHub `directory_fingerprint/asset_directory`负责显式天软授权和同namespace凭据读取前后的复核，`providers_cjpy.fetch_directory`沿原SDK容量分批取得完整目录。`asset_routes.py`新增搜索与区块load端点，`asset_workspace.py`负责旧观察缺块补建、15分钟缓存、成功受理签名、来源／区间409、统一区块锁、失败原位回滚和旧快照保留；活动目录／区块任务进入原resident活动投影及关闭边界。

`datahub/providers_cjpy_assets.py`保存固定表／字段／因子合同；`providers_cjpy.py`继续拥有真实SDK Future、容量与关闭，Broker按dataset选择实际支持的来源。AKShare标准字段与原中文列并存，不派生流出或资金构成。前端 `asset-search.mjs`提供单A股搜索与账号／代次取消，`asset-controller.mjs`按专题激活和初次overview→recent qfq加载，`asset-workspace.mjs/css`保留图表／指标并局部替换专题；`asset-projection.mjs`按真实估值、报告期、股东和行业字段投影，独立新闻／公告控制器保留60秒缓存。新回归为 `test_asset_directory.py`、`test_asset_loading.py`、`test_cjpy_asset_data.py`、`test_asset_provider_normalization.py`及资产搜索／专题JS和E2E；原资产、历史、Provider、安装门均保留。合同见[UI](research-web-ui.md#资产观察工作台)、[DataHub](research-web-datahub.md#资产目录与结构化区块)、架构03／04／05章；源码与本机夹具通过不代替同候选CI、真实浏览器或部署。

研究仓代码定位 `app/research_web/market_store/{models,store,postgres,operation}.py`；DataHub 的 warehouse/storage_activity/reliability/worker_activity 分别负责可信绑定、数据库真实占用、多源执行与SDK排空。公开SDK固定子进程在 public_worker.py，BaoStock适配在 providers_baostock.py；对应 test_market_store* 和 test_datahub_* 定点离线回归。


2026-10-22 MCP 离线本地执行：`mcp_runtime/managed_sandbox.py`维护固定 Python入口、runtime/政策摘要、Seatbelt和scratch生命周期；`package_installer.managed_target`不读取凭据，`service._managed_guard`重验审批与缓存目标，`sdk_host`使用官方SDK transport。`plugins/mcp_policy.py`绑定native摘要，`packages.py`新增精确offline-sandbox权限，旧审批须显式重导入/重审。真实SDK/Runtime canary回归位于`test_mcp_managed_sandbox.py`，UI三态位于`research_web_plugins_ui.test.mjs`；Host/DSH/浏览器最终验收仍由主任务另行取证。

2026-10-22 插件入口：`plugins/packages.py` 管惰性 ZIP 规范化，`plugins/service.py` 管不可变版本与原 CapabilityCatalog，`mcp_policy.py` 管 native artifact/schema 审批绑定，`proof.py` 管固定动作凭证，`sandbox_runner.py` 管 macOS Hook，`runtime_restart.py`/`multiuser/runtime.py` 管受控冻结。`plugin_routes.py`/`multiuser/plugin_routes.py`、`ui/plugins-workspace.mjs`、`runtime/plugins.mjs`/guard 贯通能力中心与唯一 DSH；定点测试 `test_plugins*.py`、`research_web_plugins*.test.mjs` 及隔离浏览器夹具。详见[插件合同](research-web-plugins.md)。

2026-10-22 v4 profile在`resident/model_provider_upgrade.py`的ASSET_V4_MODE/PREVIOUS/PAYLOAD、封闭previous_for/review_assets和CLI分派中维护，近处回归为test_model_provider_upgrade.py；操作员/测试由独立实现者负责。旧5495固定，产品固定PR180真实merge `9b436613aad9136f4959c992c89dd72fc7354ed5`；654fa6只保留在历史候选证据中。旧v1/v2/v3/controller/evidence/保全门及依赖/CI不变，既有图准确，不改HTML/PNG。产品三CI不替代v4最终本机/评审/CI/部署证据，见[部署合同](research-web-gateway-upgrade.md#资产观察固定版本联合部署)。

华安ETF周报新合同由`report_workflows/weekly_data.py`、`weekly_sources.py`和`weekly_workbooks.py`
负责封闭来源、期间复算及运行副本，`datahub/providers_wind_api.py`提供惰性SDK适配；`evidence.py`、
`owner.py`和`weekly_quality.py`接既有研究质量、主管理员与同版本定稿。`ui/weekly-production.mjs`只投影
四类状态和显式版本操作。近处测试为`test_report_weekly_*.py`、`test_datahub_wind_api.py`及
`research_web_weekly_production.test.mjs`，仍须全量Router选择的闭包。合同见[周报生产](research-web-etf-weekly-production.md)；
SDK可导入、离线合成通过与真实连续运行分别取证。

2026-10-22 启动保全修复位于`app/research_web/store.py`：记录磁盘原有的三项可选资产键，save时只省略“原来缺失且仍精确默认”的键，成功原子替换后更新持久键集合；失败沿原日志/异常处理，不误记已持久化。相关回归在`tests/research_web/test_store.py`，覆盖旧索引启动/重复save、首次修改、原有空值及写失败。Automation仍可按原合同save，修复不绕过调用方、不修改保全比对、控制器、依赖或安装流程。存储真源见[文件合同](architecture/research-web/03-data-files.md#资产历史与图表偏好存储)；部署恢复、本机结果和同候选Mac安装CI由主任务分别取证。

2026-10-22 Wind工作区部署工具独立于PR177产品：`resident/model_provider_upgrade.py`新增ASSET_V3_MODE/PREVIOUS/PAYLOAD、previous_for/review_assets及CLI封闭分支，固定旧5495与产品a0ff3ae2，`test_model_provider_upgrade.py`覆盖精确范围、拒绝额外变化、索引保全及v1/v2/v3恢复。controller/evidence、产品、依赖和workflow字节不变；原v4部署拓扑不变，无需改现有图或生成HTML/PNG。真源见[部署合同](research-web-gateway-upgrade.md#资产观察固定版本联合部署)，v3候选CI、真实切换/认证页面与保全另取证，产品通过不能复用成profile通过。

最后核对：2026-10-22。Wind工作区：`asset_history.py` 负责日线规范化/重叠校验/固定锚点复权；`asset_history_jobs.py` 负责持久任务/分块缓存/显式重试/取消排空/规范快照CAS发布；`asset_routes.py` 声明6个历史任务与账号偏好API；`asset_workspace.py`、`store.py`、`service.py` 负责观察投影、旧索引缺省、任务清理和服务关闭。DataHub `adjustment_contract.py`、`contracts.py`、`catalog.py`、`providers_cjpy.py`、`broker.py`、`__init__.py`、`snapshots.py` 负责封闭三种复权查询、真实Future占用、metadata和自包含交接；`main.py`与`resident/model_provider_upgrade.py`合并任务/真实Future空闲证明。UI仍在`app.mjs`、`core.mjs`及`asset-controller/chart/workspace`模块，动态副图偏好、历史任务轮询及日线前缀筹码互相独立。权威文档为[UI](research-web-ui.md#资产观察工作台)、[DataHub](research-web-datahub.md#资产历史任务与固定复权)、架构03/04章和[批准计划](plans/2026-10-22-wind-asset-workspace.md)。定点回归新增`test_asset_history.py`，扩展原DataHub/catalog/CJPY/broker模块，保留原资产/Provider/空闲/JS/E2E测试；真实厂商、几何浏览器与同候选Mac安装CI分别取证，不能用预检替代最终验收。

全市场概览由 `market_service.py` 管无会话缓存、合并刷新、取消和关闭，`market_routes.py` 管固定 HTTP 参数；`datahub/providers_market.py` 管沪深北分页、来源字段与完整性。前端 `ui/market.mjs`／`market.css` 负责三页签和可见页刷新。定点回归为 `test_market_provider.py`、`test_market_service.py` 和 `research_web_market*.test.mjs`；数据流见[市场概览](../outputs/research-web-architecture/13-market-overview.html)。

财经日历以独立 `ui/market-calendar.mjs` 和样式接到市场页，Host 固定枚举路由读取
账号内短快照，DataHub 复用官方排期解析。原交易日历仍用于判断是否开市。定点合同见
`test_market_financial_calendar.py` 与 `research_web_market_calendar.test.mjs`，与真实来源和登录态参考视觉分别验收。

真实源及正式登录验收入口为 `tests/e2e/market_authenticated.py` 与 `research_web_market_authenticated.mjs`：临时私有根、合成测试账号、正式网关与候选用户实例，不注入cookie或替换Provider。连接路径、官网范围及未来上市排除由provider回归固定；独立源调查在[任务报告](../.ai/reports/2026-10-22-market-data-sources.md)中分开记录可达、覆盖与授权状态。

`resident/model_provider_upgrade.py` 的 `ASSET_V2_MODE/ASSET_V2_PREVIOUS/ASSET_V2_PAYLOAD` 与 `previous_for/review_assets` 增加封闭 v2 身份：`apply-assets-v2` 固定旧版 `9bc12355` 与 PR175 产品 `93d62be6`；v1 和模型常量保持。两资产 mode 共享原索引冻结、空闲、状态校验及 v4 恢复，动态读取所选固定常量而不接受运行时任意版本。近处 `test_model_provider_upgrade.py` 覆盖真实 Git 范围、完整恢复与错误 previous 拒绝；执行合同见[部署说明](research-web-gateway-upgrade.md#资产观察固定版本联合部署)。无新服务、HTTP 字段、数据迁移或依赖。

资产摘要重排由 `ui/asset-workspace.mjs/css` 形成紧凑页头、交易／估值分组、嵌套查询和图后默认收起的来源表；`asset-projection.mjs` 输出仅用于前端的 `valuation`／`coverageRows`，保留真实零值、来源、已载入行和缺口，Wind 未核验股本不派生市值。`app.mjs` 在同资产重绘中恢复原生 details，跨证券／类型重置。`asset-chart.mjs/css` 从主题变量同步透明画布、文字、网格与 tooltip，原比例、公式和联动保持；资金图沿原 Chart.js 实例读取主题。相关纯投影回归为 `tests/javascript/research_web_asset_projection.test.mjs`，页面、主题与联动沿 `research_web_asset_workspace.test.mjs`／`research_web_asset_chart.test.mjs` 及资产 E2E 分别验证。本轮不改 HTTP、观察存储、Provider 或安装依赖，浏览器／厂商读回／同候选 Mac CI／常驻部署仍须各自真实证据。

`resident/evidence.py:GitHubEvidence.qualify` 仅对CI日志下载传120秒时限，普通命令仍30秒；`model_provider_upgrade.py:ASSET_EVIDENCE_SHA256` 将读取器绑定为受审工具内容。邻近 `test_resident.py` 与 `test_model_provider_upgrade.py` 覆盖超时、实际树不符及文件内容/模式/缺失拒绝。

资产观察显式部署仍在 `resident/model_provider_upgrade.py`：`ASSET_MODE/previous_for/review_assets` 绑定固定旧版与已审产品，`asset_queries_idle` 补齐异步行情任务空闲证明。近处 `test_model_provider_upgrade.py` 以真实临时Git、真实操作方法与固定旧控制器夹具覆盖原始/资产两种profile的准入及恢复；没有第二部署执行器或自动白名单扩展。

联合升级中的 `repository_identity/verify_release_repository` 分别验证主实例和网关的既有 GitHub origin、common directory 与 inode；独立 clone、来源变更及目录替换由 `test_model_provider_upgrade.py` 的真实临时 Git 仓库回归覆盖。

`resident/model_provider_upgrade.py:review` 对 PR168 五个导航文件使用独立固定 Git 身份，其余产品保持原模型基线；近处测试 `test_navigation_payload_is_exact_and_does_not_expand_backend_scope` 覆盖接受精确导航、拒绝未知 UI/后端/依赖/模式及非祖先。修改该范围须正式交付，不修改现场自动白名单。

业务模块导航重分组由 `ui/core.mjs` 规范化新旧 Hash 路由、`ui/shell.mjs` 组织主导航、`ui/workbench.mjs` 复用资产双视图/主题检索/ETF 模拟、`ui/intel.mjs` 增加主题检索栏目、`ui/app.mjs` 绑定页面归属与查询/交接异步结果。规范入口为 `#/assets`、`#/assets/funds`、`#/intel/search?kind=news|research|announcements`、`#/simulation/etf`；旧 `workbench` 地址保留映射，历史 section/API/持久化/DSH 均不变。近处回归为 `research_web_workbench.test.mjs`、`research_web_intel.test.mjs` 与 `tests/e2e/research_web_business_navigation.mjs`；行为归属见[UI 合同](research-web-ui.md#业务模块与导航-2026-10-21)。

资产观察的原 AF 五图终端与实例生命周期位于 `ui/asset-chart.mjs/css`，纯计算在 `asset-indicators.mjs`，真实字段／空态投影在 `asset-projection.mjs`，连续页面在 `asset-workspace.mjs/css`；观察控制、兼容导航、证券资讯和外层生命周期继续由 `asset-controller.mjs`、`asset-navigation.mjs`、`asset-news.mjs` 与 `app.mjs` 负责。保留 `renderMarketTerminal(rows,state,metadata)`、`enrichMarketBars`、`createAssetChartController` 导出；controller 提供 configure／getState／mount／dispose／cancel／handle，内部更新图表与读数。后端 `asset_routes.py` / `asset_workspace.py` 新增 section_sources／section_ranges 和 valuation，仍由 Broker 取数、原 Store 恢复并保存会话快照。相关回归为 `test_asset_workspace.py`、`test_datahub_wind.py`、`research_web_asset_chart.test.mjs`、`research_web_asset_workspace.test.mjs`、原 workbench/intel 测试及 `tests/e2e/research_web_asset_workspace.mjs`。公式黄金值、分区范围、真实厂商和离线安装分别验收；页面／数据／刷新合同见 UI、DataHub 和架构03–05章。

`research_workbench_entrypoint/resident/model_provider_upgrade.py` 是模型服务商专项联合部署入口，复用 supervisor/admission 锁、BirthFence、服务管理器、保全摘要和独立恢复包；测试为 `test_model_provider_upgrade.py`，合同见 `research-web-gateway-upgrade.md`。不改变自动部署白名单或 DSH 协议。

恢复环境回归使用真实Git LFS post-checkout钩子、受限launchd PATH和冻结恢复包，在临时Git仓库重现失败并验证恢复；部署前工具缺失须先失败，优雅排空预算为90秒。

网关升级器 `resident/gateway_upgrade.py` 的 `--preserve-primary` 走 v3 静态事务；相邻 `test_gateway_upgrade.py` 与冻结恢复 runner 覆盖受限差异、双资格、空闲排空和离线六阶段回滚。旧菜单适配继续由 `ui/server/account-menu.mjs` 维护，隔离浏览器使用真实旧版模块验证身份入口。

账号UI位于 `ui/server/account-menu.mjs`、`account-workspace.mjs` 与共用 `account-api.mjs`：身份顶部进资料、admin设置管理、保留DOM表单与旧primary适配。`accounts.mjs`只负责登录及旧/account跳转；相邻account_workspace/menu/session/settings JS测试与隔离浏览器证据分别验证行为。

网关`apply-ui`与version 2恢复合同在`gateway_upgrade.py`；`test_gateway_upgrade.py`及两个冻结恢复fixture覆盖新旧helper、工具/产品隔离、资格失败和六阶段恢复。操作合同见[网关升级](research-web-gateway-upgrade.md)。

供应商参数根object回归位于test_sandbox.py::test_native_tool_schemas_match_pinned_dsh_converter：固定DSH转换、真实pi-ai序列化及fake fetch一并验证；research-tools.mjs保留执行时code/report_plan互斥和全部预算。

自由分析绑定位于resources/research_report_plan.py（fact/formula模板、中文长度、审计core）与research_evidence.py（Host重建及真实产物核对）；resources/research_report.py生成去重中文表、独立审计附件和确定性PDF；research_quality_service.py冻结新轮次policy。test_bound_analysis.py回放真实两篇公报及错误平减指数，覆盖完整绑定、绕过拒绝、附件损坏与恢复；UI报告正文用presentation，原笔记保留底稿。

Claw 统一添加/斜杠菜单定位 `ui/composer-menu.mjs`（目录行、键盘与格式纯函数）、`composer.mjs`（渲染）及 `app.mjs`（原控制器接线）；回归 `tests/javascript/research_web_composer_menu.test.mjs`。FinGPT 保持原布局，无后端/依赖/DSH协议变更。

系统报告流程：resources/research_report_calculations.py 只接收原始观测引用/操作/展示位数，SDK 与 research_evidence.py 的 Host 输入重建分别执行；research_report_plan.py 串起派生选择、claims/notes/coverage、暂存与归档。report.py 从冻结要求确定格式并以已评分声明生成真实HTML/Word表。test_report_calculations/formats/system_flow 覆盖成功、拒绝、写入回滚及原 macOS 沙箱；service/source/tool 保持统一 plan 指导。

网关退休与大保全摘要合同定位 `gateway_upgrade.py:wait_retired/read_upgrade_journal/journal_preflight`；近处回归覆盖真实延迟reap、正式recover、不可变artifact读取及读取替换/短读/边界。Mac安装CI在原step跑临时夹具，业务数据与全局reader不改。

Mac网关Python映像定位在 `resident/gateway_upgrade.py:native_image`，由原网关回归和Mac Bootstrap原生只读探针验证；配置venv、内核映像、完整argv与listener是共同条件，不能按进程名或路径子串放宽。

`resident/gateway_fence.py` 与 `gateway_upgrade.py` 是显式 Mac 空池网关更新器；`multiuser/resident.py` 绑定持久冻结路径，`gateway.py` 在认证及实例创建前阻断全请求。近处回归为 `test_gateway_upgrade.py`、`test_multiuser_resident.py`；合同见 `research-web-gateway-upgrade.md`。不得以改 baseline 或清理未知 owner 解锁部署。

网页日期在 research_web_sources 的出版 meta/header 合并；数值闭合布局在 research_web_numeric，quality_service 刷新同一 SDK 快照并独立重读字节。test_fingpt_evidence_contract 覆盖错期、否定、冲突、20上传加网页及声明篡改；UI/fusion 与 report_delivery_links 覆盖误拼 URL 和当前/历史投影。

service.py 按当前合法业务观测选择一致的报告提示；runtime/research-tools.mjs 在既有一次补查内提示同一 report_plan 路径。test_fingpt_dsh_fusion.py 覆盖真实 CPI 上传后的提示及一般研究兼容；test_report_revision.py 固定真实 FOMC 错字段/错误基点负例，quality_tool JS 覆盖补查不续授权。

FinGPT 显式算式审计位于 research_arithmetic.py，接入 research_quality.py；报告链接投影位于 research_quality_service.report_delivery，detail 与 check_quality 共享。近处回归 test_research_arithmetic.py、test_report_delivery_links.py 和 research_web_ui.test.mjs 覆盖真实GDP错算、别名偏离、直接API绕过、附件保留及归档损坏。

sandbox._report_sdk_scope 精确列出当前包的四个只读 SDK/字体文件，并在 bootstrap 注入 session root；resources/research_report.render_pdf 保持原输出定位。test_sandbox 覆盖只读、未列文件和链接拒绝，test_report_revision 的 new/legacy-session 两参数覆盖原资源不改的生成及修订。

research_web_sources.upload_evidence_files 依据 _stored_records 的会话登记分类 Host 网页，service.detail 和 quality_service 的来源上下文/观测/评分均复用；fusion_api 端到端及 source_reading 跨会话/损坏登记回归防止来源别名丢失 scope/日期。正文与原文件不迁移。

本轮数据配方位于 resources/research_report_plan.py，经 runtime/research-tools.mjs 原 script 工具执行；service/quality_service 提供冻结绑定及有界实际观测索引。test_report_revision 覆盖旧 CPI 声明、NIST 真父来源、独立算术及双重恢复失败。research_quality.py 仅调整已核验原句与期间的删除顺序，判据保持。

fingpt_compare.py/worker.py/node.mjs/html属于有限的隔离验收控制面：一次预约、受管凭据seam、48工具/6检索/900秒、逐组原始产物审计。测试test_fingpt_comparison.py及research_web_fingpt_comparison.test.mjs；不接入生产入口。iteration_resources只对有原回收证明、匹配tracked源码的真实pyc或空目录补登记新身份，保存旧新绑定及已验证manifest，未知内容阻止删除。

公开正文入口为 research_web_sources.py、datahub/routes.py 的私有 research-source/list/read/cancel 与 runtime/research-tools.mjs；Markdown 检索身份解析在 research_evidence.py，真实输入字节观测和逐版本回执在 research_quality_service.py。定点回归 test_research_source_reading.py、test_research_report_binding.py 及 research_web_quality_tool.test.mjs 覆盖来源、取消、沙箱修订和旧版质量错绑；完整合同见 02–05 章。

脚本故障回归：report_revision覆盖重复父来源、观测ID误用、完整斜杠来源与原子Summary写入；select_business_evidence将选择与映射合并且拒绝歧义。business_evidence覆盖CPI真实月列/百分点及完整肯定同比段落，NIST原文走原source_quote；service按冻结要求限定治理提示。research_quality.py规则未改。

Git安全备份：`scripts/git_safety.mjs`保持原Git交付、完整恢复及v1读取边界，`scripts/git_backup_store.mjs`提供独立v2共享pack/文件载荷、元数据seal、备份锁及原子迁移。普通恢复点按7天和最新2个有效点轮转，未归并/未提交/活动/隔离及独有锚点保留；不维护活动Git对象。恢复、复用、损坏拒绝、迁移中断与轮转回归位于`tests/javascript/git_safety.test.mjs`，仍由原Project Constraints步骤执行。入口与保留合同见[Agent任务指南](AGENT_WORKFLOW.md#去重备份迁移与自动轮转2026-10-19)。

未发布 prepared 修订沿上述 Git 入口和备份库收养原工作树中的有界 raw mergeChain，
v2 proof 绑定每步候选／feature 的恢复锚点、同 endpoint 的 base200与精确缺SHA证明及最终CAS。
近处合同为 `tests/javascript/git_safety_amend_prepared.test.mjs`，在既有 Project Constraints
同一 Git safety step 与原 `git_safety.test.mjs`、`iteration_closeout.test.mjs` 一同执行。
发布后的同base修复继续走原 publish／repair，不复用仅首次发布前适用的 amend。
模块文档和结构决策还须用真实 `.agents/project-constraints.mjs` 对完整 changed set 校验；
文档治理、Router 本地门或单一测试step成功不替代该门及整次CI。原08迭代图仍准确，未增加
job、runner、依赖、产品运行节点或DSH执行链，源验收与真实候选收养／CI分别取证。

报告恢复：quality_service在冻结要求时由实际允许上传字节生成resources/research_evidence.json，SDK load_business_evidence按task/contract读取；它不参与Host评分。source_references核对规范ID、准确Host标题及明确定位；Decimal算术和claim操作数保持精确JSON字符串。近处原两个测试模块覆盖伪造副本仍拒绝。

research_business_evidence.py是原Host观测路径内的受限业务摘录规范化与复算；quality_service读取实际输入/重验SHA与缓存身份，research_evidence校验所有父来源，resources/research_report.py只序列化实际返回观测。近处test_research_business_evidence.py覆盖肯定句、表头结构、精确解析、真Store链与隔离负例；质量算法仍在原research_quality.py，不以规范句自动认证中文推断。

实际业务报告的来源解析、claim算术预检查、同节笔记/coverage、对账和利率单位工具仍在 resources/research_report.py；numeric_summary只修独立验收器的展示舍入及尾部空列误报，不参与Host判定。test_report_revision.py覆盖原四用户故障类别与伪造观测仍被Host拒绝；service.py只引导唯一DSH循环使用这些工具。

报告二次写入由 resources/research_report.py 在原输出能力内创建排他临时目录并归档；research_evidence.py 从 Store 的规范 outputs/research-report.json 映射核验当前报告。test_report_revision.py 覆盖真实 macOS 沙箱二次写入、getcwd 拒绝、同名备份及非规范/重复身份拒绝。

多用户常驻入口在 app/research_web/multiuser/resident.py；resident_binding 保留 primary 原实例，preservation 生成内容摘要，resident_boot 只恢复已证明跨 boot 的控制元数据。测试 test_multiuser_resident.py 沿现有 Python 合同检查。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](research-web-ai-news.md)。

AI资讯采用固定原版AIHOT API与worker、独立PostgreSQL和Host私有桥；默认关闭采集、推理和付费源，从自主库重新起刊。隔离验收不导入线上历史，不更新常驻内容；DSH继续是唯一研究执行引擎，Hot宏观及研究证据保留，重叠AI信源在未来真实闭环验收后的显式切换事务中交接。详见[自主资讯合同](research-web-ai-news.md)。

私网邀请制入口为 `research_workbench_entrypoint/server.py` → `app/research_web/multiuser/__main__.py`；accounts 管 SQLite 账号/登录态，gateway 管固定 origin、鉴权及逐用户代理，runtime 管独立 Web/DSH pair 和两实例上限。`tenant_policy.py` 在后端执行入口拒绝宿主能力；`ui/server/` 管登录、账号和页面身份，浏览器草稿/导航偏好按账号 UUID 命名空间恢复。近处测试为 `test_multiuser_accounts/gateway/runtime/cli.py`、`research_web_multiuser_storage/policy.test.mjs`。安装、安全/API和部署图映射至架构清单的 private-multiuser 组；不改变原单用户数据或依赖锁。

Git基线恢复由git_safety.mjs的remote_moved原位prepare认证，保留原PR/工作树和旧回执，重置CI/验证并推进已发布tip绑定。近处git_safety.test.mjs覆盖所有权、祖先、并发变化、重复准备、发布后回退及锁保护；共享框架不修改。
已发布PR等待/失败状态也通过同一原位prepare恢复真实前进的主线，保留修补计数；新回归覆盖计数耗尽、主线未变、脏目录与外来PR head，不修改全局控制器或发布配额。

AI资讯：aihot_routes.py管理v1兼容和完整site报刊/热点合同、LRU/ETag/限流；aihot_media.py
只读取上游已签发图片。ui/aihot.mjs负责代次/取消/归档状态，aihot-report/hot/common.mjs
负责原页面完整阅读结构、趋势几何与安全渲染。aihot_content.py将上游HTML转为惰性阅读树；aihot-reading.mjs渲染文章、事件和主题。
独立路由#/aihot/{daily,weekly,monthly,archive,hot}及item/{id}、story/{uuid}、topic/{slug}。
近处测试test_aihot.py和research_web_aihot.test.mjs覆盖完整字段、图片边界及交互竞态。

FinGPT 单引擎融合由 research_quality.py 完成确定性验收，research_quality_service.py 绑定既有任务回执、附件/快照和一次补查，resources/research_report.py 保存报告版本。原生质量工具仍走 runtime/research-tools.mjs 私有桥。近处测试为 test_research_quality.py、test_fingpt_dsh_fusion.py、research_web_fingpt_dsh_fusion.test.mjs。未独立验证的陈述保持缺口，不能以模型自评认证。

Host元数据专项升级通过显式 `resident upgrade-host-metadata` 入口执行；自动兼容清单与固定登录控制器artifact保持。专项只接受预期旧版02c086b16、PR122四个已审Host Git blob及同一受管Git源中的精确最新master。控制源必须干净且通过merged PR/独立评审/三CI实际tree核验；未知模块、依赖、Store或Host内容变化仍拒绝。既有bridge完成空闲栅栏、lifecycle lease、journal-before-stop、健康和回滚；成功后才记录baseline审核并刷新安装基线，不搬迁数据或凭据。

Codex式导航为ui/conversation-navigation.mjs/css，逐题问答为ui/questionnaire.mjs/css；app/core/shell/views只做既有协议接线。Host navigation.py与claw_projects/claw_routes管理模式隔离的导航revision/项目，旧Claw API兼容；近处回归为test_navigation.py、research_web_navigation/questionnaire.test.mjs与research_web_codex_navigation.mjs。

固定 DSH 搜索覆盖字段由 session-controller 显式 report 返回，Web service 求产品 scope 并校验计数，session-search/shell 显示受限状态；macOS Bootstrap 原空搜索步骤核对 unavailable_count，仍使用既有 workflow。

`research_workbench_entrypoint/resident/` 为 macOS 登录监督器：controller 管 LaunchAgent、
暂存/回滚；evidence 绑定本地交付与 GitHub 实际 checkout tree；admission 为 HTTP、send/approve/answer
及 Automation 共享栅栏。`test_resident.py` 覆盖跨进程锁、排队延后、故障恢复、CI 与来源绑定。
`main.py` 的只读 resident 投影核对实际进程 revision；Doctor 只读本地状态，不发起网络或更新。

Claw执行流定位为`ui/claw-flow.mjs`、`disclosures.mjs`、`uploads.mjs`及原`core/app/views/shell`；正文搜索为`service.search_sessions`、`main`的严格JSON POST和`client`固定`session.search`映射，UI由`session-search.mjs`串行消费。近处测试为`research_web_claw_flow/send_races/disclosures/uploads/session_search.test.mjs`、`test_session_search.py`与`test_automation_research_task.py`。不新增正文库、调度器或依赖；搜索与长试跑句的权限/失败契约同步UI、API、安全及原生文档，安装CI仍须绑定新候选。

`main.py:local_boundary` 的 `entry_navigation` 仅允许用户触发的根路径 GET 顶层文档导航。
`test_api.py` 的 `clicked_entry` 覆盖本机/私网链接、哈希路由、API/资源/iframe/Origin
拒绝及 Host/HTTPS 保留；权威合同见接口清单、安全清单与安装文档。

Native Tailscale 私网 opt-in 在 `main.py:create_app/local_boundary` 校验精确 HTTPS
origin/Host，`service_manager.py` Doctor 读取运行中 `web_access` 投影。
近处回归为 `test_api.py` 的 tailscale/invalid_private_origin 与 `test_service_manager.py`
的 doctor_web_access。配置步骤、默认回环与多用户边界见安装文档、04-api 和安全清单。

Hot关注位于follows.ts/migration0019；周期计划位于periodic-briefs.ts/migration0020和brief-control的内部租约准入。Host hot_routes/hot_manager与Automation routes管理适配；UI为hot-follows/hot-brief-plans。近处测试覆盖PG最小角色、回放、截止、慢写回滚及Host真实白名单。

schema21的periodic_report_executions保存周期一次性报告原件和回执；periodic-report.ts通过
私有bootstrap的产品Python执行hot_periodic_report.py，复用hot_documents/report_documents，
不启动DSH。periodic handler先保存可复用产物，再在hot.brief的controller队列事务完成。
periodic.report签名读取32KiB块，Manager复验全部hash；GET和UI只下载既存字节。
测试为periodic-report.test.ts、periodic-briefs.integration.ts及test_hot_documents/manager/web。

Hot零重试准备位于launch_runtime.hot_zero_retry，私有同项目启用配置只影响本实例官方route。
正式执行为hot_handoff.execute_hot_handoff/hot_routes execute，复用send及原生marker恢复；
test_hot_execution覆盖丢失/重启/失败真值，test_hot_retry_policy/runtime_launch覆盖配置与overlay。
model-control.ts取消明确未发送reserved，hot_model_controls.py复验knownUnsent回执，真实PG测试
精确清理本次资源，未知或历史资源保留。

`app/research_web/live_acceptance_budget.py` 是实例私有验收账本；入口为 launcher/guard，近处测试为 `test_live_acceptance_budget.py`、`test_runtime_launch.py`、`research_web_guard.test.mjs`。费用、期限、持久扣票或绑定变化须同步预算设计与安全合同。

## FinGPT 深入研究定位

原生计划由 projection.py、runtime/research.cordis.yml 和 guard.mjs 处理；research_evidence.py 管理会话来源与底稿质量投影；resources/research_report.py 管理确定性中文报告。UI 的 research-report.mjs 复用当前研究空间与草稿控制器。近处用例为 test_fingpt_research.py、test_research_report.py 与 research_web_fingpt.test.mjs；改变引用/格式合同须同步 API、文件、UI、安装文档和架构清单。

CSV证据的显式格式辅助函数 `resources/research_report.py:calculation_evidence` 只组装章节/claim/notes/coverage；service.py 提示模型使用实际Host观测及冻结要求映射。真伪仍由 research_quality.py 独立判断，缺口与409门不变。回归复用 test_research_calculations.py，涵盖行数章节、逐字引用、真实缺口与外来观测拒绝。


本文件只回答四个问题：改哪片源码、先读哪份权威文档、跑哪些测试、什么变化需要同步文档。文件和公开符号的机械清单由 [生成索引](generated/py_file_index.md) 负责。

每轮资源收尾由`iteration_resources.py`/`iteration_cache.py`复用`docker_resources.py`及`git_safety.mjs`：任务归属/证据保存、全项目20GiB受管缓存预算、合并后自动清理与修补feature身份认证。权威规则见AGENTS、AGENT_WORKFLOW和Docker手册；近处测试为`test_iteration_resources.py`、`test_docker_resources.py`、`iteration_closeout.test.mjs`及`git_safety.test.mjs`。不新增产品API或调度器，风险为管理平面与安全清理。

策略验证位于 `app/research_web/strategy_validation/`，页面为 `ui/strategy-validation.mjs`。导入、配置、回放和分页合同见[策略验证](research-web-strategy-validation.md)。

## 当前 Research Web

AlphaDesk 问答的 React 源码在 `qa_frontend/`，编排在 `qa_worker/`，`qa_execution.py` 保存任务和事件，`qa_tools.py` 绑定 Host 工具与证据。验证入口为 `test_alphadesk_qa.py`、`research_web_qa_worker.test.mjs` 及独立浏览器旅程。详见[AI 问答合同](research-web-ai-qa.md)。

Hot 的阶段一入口位于 `research_workbench_entrypoint/hot.py`（配置、诊断与 Native 生命周期），
`hot_manager.py`（签名进程管理）、`hot_postgres.py`（实例归属与受管 PG）和
`services/hot/`（PostgreSQL、私有签名回环协议与独立 Node 服务）。对应文档为
`services/hot/README.md` 与安装指南 Hot 小节；测试为 `test_hot_entrypoint.py`、`test_hot_manager.py` 及
`services/hot/tests/`。Web 生命周期、Settings、研究交接与结果页已装配；实现入口和
真实链路验收仍分别取证。新增入口属于 dual-runtime 清单；它不创建第二个研究引擎。

归档核心为 `services/hot/src/archive.ts`，受控命令为 `scripts/archive.ts`；对应真实测试
`archive.integration.ts`、`managed-archive.integration.ts`。Native CLI 经 HotManager 管理
私有归档、恢复目标和未知结果日志。hot_joint_archive.py 追加选定会话快照的签名联合恢复，
不恢复 Native 执行历史。新 inventory 直接哈希 PostgreSQL JSONB 文本，旧未标记编码要求
从原库重备份；研究 ZIP 的 payload（含 metadata）及实际 ZIP 各受 64 MiB 上限约束。
Hot 持久采集位于 `services/hot/src/collection.ts`，共享源目录为
`app/research_web/datahub/hot_public_sources.json`。migration 5 的原文/inbox/水位提交、
分批解析、限定来源调度、重领与取消由 `collection.integration.ts` 验证；
`scripts/collection-proof.ts` 对四个官方来源做真实双轮后台验证。
来源控制在 `src/source-control.ts`、migration 6、`rwb hot source-configure`；配置版本、
不可变审计、签名权限、重复请求、取消窗口与暂停 inbox 恢复由 source-control/source-cancel
及真实 service integration 测试负责。
模型累计预算核心为 `services/hot/src/model-budget.ts` 与 migration 7，测试为
`model-budget.integration.ts`。migration17 / `research-model.ts` 在相同 owner 事务中预留
研究预算和不可变 call/attempt 映射，已存结果终态/跨日复用。实际 DSH 流经
runtime/hot-model.mjs 的私有预算桥发送；内核测试和真实研究回执分别认证。
模型接入契约为 `services/hot/src/dsh-text.ts`，使用固定 DSH prepared-call API，
对应 `dsh-text.test.ts` / `dsh-receipt.test.ts`；正常 worker 经 native-model.ts 装配。
固定 Native 验收入口为 `scripts/model-live-proof.ts`，其 `src/native-dsh.mjs` 复用固定
DSH 服务与现有 Keychain bridge；版本来自共用 runtime 合同，新官方路由为
`llm-deepseek-api-key`，真实目录/零重试prepared-call见 `native-dsh.integration.ts`。
migration 9 做每日准入/跨日重验，credential-safety
测试覆盖转义后的秘密反射。Hot 处理与正式研究共用授权 scope，装配入口见后文。
事件与频道持久层为 `services/hot/src/events.ts` 与 migration 10，测试为
`events.integration.ts`。共享身份、不可变材料关联、直接后续图、第三频道配置、
合并/拆分/重新归属/标题/频道人工纠错、历史投影和人工判断继承在此验证。
模型评分须绑定已有回执；正向测试为 synthetic，不等于真实归组/规则质量验收。
普通 worker、签名产品 RPC、Web 页面和正式研究使用此持久层。
材料归组工作流为 `services/hot/src/processing.ts` / `dsh-grouping.ts` 与 migration 11；
采集 parse 事务注册不可变版本的处理项，可选模型能力接入同一 worker 的 `hot.process`。
`processing.integration.ts` / `dsh-grouping.test.ts` 验证冻结输入、跨语言候选、回执复用、
迟到/拒绝/预算终态和精确版本投影。`model-live-proof.ts group` 沿用固定验收 scope，
不增加新额度。Native bootstrap、领域规则和产品读取入口见以下各项。
领域规则为 `services/hot/src/channel-rules.ts`、migration 12 与 `channels.example.json`；
同一 worker heartbeat 有界轮询并持久保存评分依据、覆盖状态、独立运营主体和时点。
`channel-rules.test.ts` / `.integration.ts` 覆盖旧文/未知时间不增热、官方低热度重要政策、
来源变更/旧历史及人工评分优先。真实样本入口 `scripts/channel-live-proof.ts` 不调用模型；
公开频道配置、读写 RPC/CLI/UI 和研究交接均复用此领域合同。
内部签名事件/频道 RPC 在 `services/hot/src/projections.ts`、`channel-control.ts` 与
`service.ts`，migration 13 保存频道条件配置审计。`event-rpc.integration.ts` 通过真实
service/PG/scoped roles 验证历史投影、固定 cutoff 分页、字面筛选、继承评分、权限和UUID重放。
这些读取不调度或调用模型；Python CLI/Host/UI、关注与研究交接使用此签名接口。
Native CLI projections/control 在 `hot.py` / `hot_manager.py`，新命令为 channels/events/event/
channel-configure/event-correct；Python stdlib 测试验证参数映射、读写key分离、回执/输入门
与outcome_unknown UUID保留。event-rpc integration 中真实 Python dispatch/owned Node/PG
往返隔离凭据backend和解释器选择，并验证父进程消失后的独立回收；不是系统Keychain证明。
Web Host/UI、正式模型激活与研究快照交接由下列模块连接。
Hot Host为 `app/research_web/hot_service.py` / `hot_routes.py`，前端为 `ui/hot-workspace.mjs`；
main挂载惰性有界桥，core/app/shell/settings保留既有路由并新增工作区/设置。对应std测试
`test_hot_web.py`与`research_web_hot.test.mjs`验证关闭竞态、超时容量、明确动作、UUID重试、
安全文本/链接及跨页材料选择/cutoff。实际浏览器未配置旅程使用离线研究runtime fixture，
不等于真实事件/研究或干净安装。Hot图与API清单为同一文档事实源。

原生计划：`runtime/research.cordis.yml` / `runtime/guard.mjs` 仅装配固定 Todo 与精确授权；
`projection.py` 恢复同会话回合/写入版本，`ui/views.mjs` / `shell.mjs` 在研究空间呈现。
合同见 `architecture/research-web/02-research-runtime.md`、`04-api.md` 和 `research-web-ui.md`；
验证为 `test_protocol.py`、`test_event_recovery.py`、`test_runtime_launch.py`、
`research_web_guard.test.mjs`、`research_web_ui.test.mjs`。原生插件集成证据独立于模型 live、
浏览器、干净安装和 macOS CI；文件交付与 Todo 完成分别判定。

`app/research_web/portfolio_decisions/` 与 `ui/etf-paper.mjs` 提供工程ETF模拟。
权威合同为 `architecture/research-web/03-data-files.md`，API为 `04-api.md`；
测试为 `test_etf_decisions.py`、`test_etf_decision_routes.py`、`research_web_etf_paper.test.mjs`。
时间因果、资金事务、恢复、数据准入或执行假设变化须同步合同与测试，不认证真实收益。


`research_workbench_entrypoint/docker_build_queue.py` 为 `rwb-docker capacity --json`、
`build --wait --task-id` 和 `resume` 提供标准库管理队列。任务/提交/选项去重、归档和完成对账由
该模块负责；Docker 变更仍由原入口在原锁内执行。`docker/manage.py` 的 stage 预留、
owner-handoff 与镜像用途合同保持；近处回归为 `test_docker_build_queue.py`，实际构建/健康另验。

`rwb-docker`、`docker/manage.py`、`docker/Dockerfile.control`、`docker/Dockerfile.dev`
及 `docker/buildkitd.toml` 是 Mac mini 管理平面与开发基座，权威说明为
`docs/research-web-docker.md`，近处测试为 `tests/research_web/test_docker_manager.py`。
生命周期/配额/镜像/挂载变化须同步该手册；真实镜像、实例健康与开发重建另保留本次证据。
`owner-handoff` 在同一操作锁内预览或退休精确 stage 预留，逐字归档原账本，
另存业主交接及未完成业务状态。入口和拒绝回归仍由上述管理器与测试负责。

异根 Native 私有 pair 认证共享 `web_bootstrap.py` 的现有 bounded reader；OS 用户标准根
发现、调用内根/父/record FD 与真实 lease 复查由 Docker 和 Native manager 同路径消费。
`test_docker_runtime.py` 覆盖重复 start、restart 预拒绝、stop/start、正常 Native bridge、
安装 preflight 拒绝及 root/record/process/lease/scope/controller 变化；其他近处 catalog
以临时 locator 隔离真实用户记录。fixture 不证明物理 Docker 或安装后 Native 切换。

| 双运行时源码区域 | 职责 | 权威文档 | 主要测试 | 文档更新触发 |
| --- | --- | --- | --- | --- |
| `runtimes/research_web.json`、`app/research_web/runtime_contract.py` | Native/Docker 共用 Python、Node、CJPY、DSH、pnpm 事实 | `research-web-installation.md`、`architecture/research-web/01-system.md` | `test_runtime_contract.py`、`docker_runtime_contract.test.mjs` | 固定版本、闭包或镜像事实变化 |
| `research_workbench_entrypoint/runtime_mode.py`、`bootstrap.py`、`docker_runtime.py` | 无 `.venv` 的模式路由、安全切换、Compose 归属 | `research-web-installation.md`、`architecture/research-web/02-research-runtime.md` | `test_runtime_mode.py`、`test_docker_runtime.py` | mode schema、CLI、归属或错误码变化 |
| `research_workbench_entrypoint/docker_resources.py` | 精确资源预览/清理、卷归档恢复、测试任务收尾 | `research-web-installation.md`、`architecture/research-web/02-research-runtime.md` | `test_docker_resources.py`；Mac Docker Desktop 真实资源验证 | 命名、保留、删除授权、引用或备份合同变化 |
| `app/research_web/process_spec.py`、`runtime_state.py`、`staged_runtime.py`、`launch_runtime.py`、`service_manager.py` | 共用进程规范，分离认证状态和镜像内已验证 DSH 资产 | `architecture/research-web/01-system.md`、`02-research-runtime.md` | `test_service_manager.py`、`test_runtime_launch.py`、`test_staged_runtime.py` | 生命周期、挂载或 DSH 资产合同变化 |
| `app/research_web/credential_backend.py`、连接/MCP/Automation 调用点 | Native 系统 keyring 与 Docker 私有文件凭据后端的明确选择 | `architecture/research-web/03-data-files.md`、`05-security-validation.md` | `test_credential_backend.py`、相关连接/MCP/Automation 测试 | 凭据存储、ACL 或跨模式边界变化 |
| `Dockerfile`、`compose.yaml`、`.dockerignore`、`docker/` | 非 root 单容器镜像、DSH/Web 监督、认证健康检查 | `research-web-installation.md`、`architecture/research-web/01-system.md` | `test_docker_packaging.py`、`test_container_supervisor.py`、`docker_runtime_contract.test.mjs` | 基础镜像、构建、挂载、端口或健康变化 |

以下原有表继续映射产品模块；上表只添加部署与运行边界，不创建第二套 Web/DSH 引擎。

端点基础 helper 为 `research_workbench_entrypoint/runtime_endpoints.py`，成对内部 origin
事务为 `app/research_web/control_origin.py`；对应 `test_runtime_endpoints.py` 与
`test_control_origin.py`。前者保存私有端点 CAS 快照并生成回环候选，后者保留控制 token、只重绑
既有 URL；二者由公开启动器消费，只有真实健康后发布端点。`EndpointStore.restore` 用本次发布
快照 CAS 恢复旧端口并生成新 revision，避免恢复旧 CAS 代际。复用 `runtime_mode.py` 的私有读写/锁，修改该边界须保留
`test_runtime_mode.py`、`test_runtime_auth.py`、`test_datahub.py`、`test_mcp_authorization.py`
负面测试；接口合同见运行时与安全模块文档。

Docker fresh-root 事务只在 `docker_runtime.py` 与 `setup_web.py` 内借外层真实 lease 保留父/根 FD 和调用内观察。`test_setup_web.py` 覆盖 owned-classification fixture 的真实 Native 子进程桥、真实临时监听身份、no-start 无产品根、后续真实 mkdir、晚期发布/恢复拒绝与 controller/lease 替换；既有 container/bind-race 测试明确使用已存在的受管数据根。Native/auth、通用 guard、依赖与验证策略不变。

生命周期集成由 service_manager、bootstrap、docker_runtime、setup_web、web_bootstrap
共同覆盖；`lifecycle_lock.py` 改用 stdlib logging，`assert_held` 验证本进程实际持有的锁对象，
用于安装候选内部调用而不增加 skip-lock 开关。`docker/supervisor.py` 的 prepare-only 入口
只用原 creator 补齐缺失控制文件；controller 通过无发布端口/无凭据挂载的固定镜像临时 guest
执行，精确核对一次性归属并确认清理。新增用例在原有 service_manager/runtime_endpoints/
runtime_mode/docker_runtime/setup_web/cli_lazy/web_bootstrap/container_supervisor 测试模块内。

Docker bind 根与私有叶布局由 Dockerfile/Compose 配置、entrypoint 父目录检查、supervisor
严格创建与 healthcheck 只读消费共同维护；测试闭包为 `test_container_supervisor.py`、
`test_credential_backend.py`、`test_runtime_launch.py`、`test_docker_packaging.py` 与
`docker_runtime_contract.test.mjs`。不得通过放宽 owner、mode 或 no-follow 来适配 bind 映射。
固定凭据与产品日志 bind 缺失叶的两阶段首建在supervisor内实现；其确定性测试模拟root→当前UID/GID并覆盖
foreign owner/group、mode/inode变化、alias/替换与自定义路径不豁免，原validator不修改。
Docker `/state` 为私有 tmpfs，状态叶不采用 bind 映射例外或写初始化；宿主 state/logs 在受管
生命周期私有创建后单独绑定。controller 测试覆盖必需 tmpfs、实际 RW、严格选项语义及
旧 host runtime 原样保留；CI 直接 Compose fixture 同步准备 logs，平台门范围不扩展。
同一 Engine HostConfig.Tmpfs 投影由正常与临时 control-preparer inspect 共用；后者仍只挂载
唯一产品 data bind 与原四个私有 tmpfs，测试同时覆盖省略重复 Mounts、严格选项与未知替换不清理。

`test_docker_runtime.py` 还覆盖Compose创建后返回非零/超时的恢复：本次launch标签识别、
精确容器清理、未知实例保留、既有停止容器保护，以及离线repair失败后旧接受image重建。

| 源码区域 | 职责 | 权威文档 | 主要测试 | 文档更新触发 |
| --- | --- | --- | --- | --- |
| `app/research_web/main.py`、`service.py`、`client.py` | HTTP/SSE、会话和 DSH 投影；按运行模式注入凭据后端 | `architecture/research-web/01-system.md`、`02-research-runtime.md`、`04-api.md` | `tests/research_web/test_api.py`、`test_protocol.py` | 路由、状态、恢复或认证变化 |

| `model_credentials.py`、`runtime/model-credentials.mjs`、`launch_runtime.py` | Native Keychain 与显式 Docker 加密模型文件的私有桥接、owned overlay；Host record 保留原实现 | `architecture/research-web/05-security-validation.md`、`02-research-runtime.md`、`research-web-installation.md` | `test_model_credentials.py`、`test_runtime_launch.py`、`research_web_model_credentials.test.mjs`；真实 Keychain/固定 DSH 仅显式 opt-in 合成验收，真实模型另验 | 后端、命名空间、凭据回退、记录委托或受管解释器变化 |
| `rwb`、`rwb.cmd`、`research_workbench_entrypoint/web_*.py`、`app/research_web/service_manager.py`、`service_diagnostics.py`、`lifecycle_lock.py` | 环境后备诊断、服务事实、排他锁、启动恢复与 Web ready | `research-web-installation.md`、`architecture/research-web/01-system.md`、`02-research-runtime.md`、`05-security-validation.md` | `test_web_contract.py`、`test_web_bootstrap.py`、`test_service_manager.py`、`test_cli_lazy.py` | 公开 CLI、PID/端口归属、健康、错误码、恢复或浏览器时机变化 |
| `app/research_web/ui/`、`app/research_web/asset_workspace.py`、`app/research_web/asset_routes.py` | 当前产品原生 UI 与 Asset Workbench backend | `research-web-ui.md`、`research-web-appearance.md` | 验证策略 focused closure：`ui/asset-workspace.mjs` → `tests/javascript/research_web_workbench.test.mjs`；`asset_workspace.py` / `asset_routes.py` → `tests/javascript/research_web_workbench.test.mjs` + `tests/research_web/test_asset_workspace.py`，并累积架构与 Project Constraints 检查；其他 UI 运行相关测试和 E2E | 导航、DOM、可访问性、交互或 Asset Workbench API 合同变化 |
| `app/research_web/datahub/` | 目录、Provider、Broker、快照 | `research-web-datahub.md`、`architecture/research-web/03-data-files.md` | `providers_akshare.py` → `tests/research_web/test_datahub_catalog.py` + `tests/research_web/test_datahub.py`；其他已登记 DataHub 测试 | 能力、来源、字段、路由或快照合同变化 |
| `app/research_web/integrations/` | 五阶段集成状态和探测编排 | `architecture/research-web/09-integration-coordinator.md` | `tests/research_web/test_integration*.py` | 状态、归因、授权或探测变化 |
| `app/research_web/frameworks/`、`ui/frameworks*` | Gold／Dollar 专用框架 | `architecture/research-web/08-research-frameworks.md` | `test_frameworks*.py`、`research_web_frameworks*.test.mjs` | 方法版本、快照、评分、renderer 或会话绑定变化 |
| `app/research_web/capabilities/`、`skills/` | Skill、Method、Tool、Workflow | `research-web-capabilities.md`、`architecture/research-web/07-capabilities.md` | `test_capabilities*.py`、能力 UI 测试 | 目录、包版本、资源、权限或发现变化 |
| `mcp_registry/`、`mcp_runtime/` | MCP 目录、安装、Host 和授权 | `research-web-capabilities.md`、Research Web 架构模块文档 | `test_mcp_*.py`、marketplace 测试 | Registry、安装、OAuth、策略或调用边界变化 |
| `automation/` | 定时任务、Run 和投递 | Research Web 架构模块文档 | `test_automation*.py`、计划 UI 测试 | 调度、重叠、恢复、投递或秘密边界变化 |
| `report_workflows/` | 报告模板、底稿、运行和交付 | `architecture/research-web/03-data-files.md`、`04-api.md` | `test_report_workflow*.py` | 模板、资源、运行、Excel 或交付变化 |
| `documentation.py`、`build_research_web_api_atlas.mjs`、文档检查脚本 | 安全只读文档入口和离线门禁 | `research-web-documentation.md`、`architecture/research-web/06-documentation-contract.md` | 文档治理、架构和路由测试 | 文档 schema、索引、图文或检查策略变化 |

`architecture/research-web/architecture-map.json` 是 Research Web 架构 source/document/test/diagram inventory 的机器真源；`.agents/verification-policy.json` 是 changed-file → impact → validation route 的唯一机器真源。图册首页与 API Atlas 同时从该清单生成；`--check` 只读检查集合和完整内容，不写工作区。`reading.modules` 复用 `groups`，只为研究框架与集成协调器补充集中阅读定位。两者互补且不互相推导：新增 Research Web 源文件仍须进入架构清单，而本表的测试闭包说明不能替代 verification policy。

Docker CI 由 Linux 真机在指定提交完成本机验收后，通过 `.github/workflows/research-web-docker.yml` 的 `workflow_dispatch` 和必填 `expected_sha` 发起；Mac PR/push 不自动触发，checkout 与 dispatch SHA 不一致时失败关闭。本机 Docker 构建、Native/macOS 安装门及真实 Windows 回执必须分别记录，源码测试不替代平台生命周期。仅 docs 变化按 changed set 的规划器结果验收，不能因旧任务已验收而虚写回执。

Docker 启动/安装修复的目标闭包还覆盖 `test_setup_web.py` 的候选失败与摘要恢复、
`test_cli_lazy.py` 的 Native `status --json` 安全投影。`test_docker_runtime.py` 检查延迟健康、
失败回滚归属、不可变镜像选择及 Doctor 的 `dsh` 公共字段；`test_runtime_contract.py` 成对检查
无关祖先目录活动和合同父目录瞬时 alias。API 与本机集成测试使用每例独立的内存 keyring，
不读取宿主凭据；生产凭据错误仍失败关闭。

本地集成回归另覆盖 `test_web_bootstrap.py` 的工作树环境归属、`test_runtime_mode.py` 的
坏 Native 环境与 PID 重用拒绝，以及 `test_container_supervisor.py` 的完整页面探测总时限。
容器 supervisor 的 Web 预算回归在原测试模块使用真实 loopback HTTP/认证和确定性耗时钟，
覆盖三项 GET 完整就绪、剩余期限裁剪、各页面错误与精确子进程清理；不替代镜像真机验收。
Docker 控制测试使用临时端口，真实端口冲突断言继续执行，不要求停止开发者正在运行的服务。

上述 DataHub 专项映射仅登记策略中明确允许的路径。未登记 DataHub 路径继续 fallback / fail closed，不能仅凭目录位置推断为低风险。`asset_workspace.py` / `asset_routes.py` → `research_web_workbench.test.mjs` + `test_asset_workspace.py` 只说明验证策略的 focused closure，不表示本次修改了 `architecture-map.json` 或从架构 inventory 推导了验收路由。

## 兼容平台

下列代码仍受维护，但不是当前 Research Web 的默认依赖：

| 源码区域 | 权威参考 | 更新触发 |
| --- | --- | --- |
| `app/api/`、`app/cli/commands/` | `docs/modules/app_*.md`、`REFERENCE.md` | 兼容后端路由或命令合同变化（`app/web/` 已于 2026-12-03 整体退役） |
| `core/`、`services/` | `docs/modules/core_*.md`、`docs/modules/services.md` | 领域契约、服务边界或模型网关变化 |
| `connectors/`、`data_layer/`、`ingestion/`、`cron_jobs/` | `DATA_SOURCES.md`、对应 `docs/modules/` | Connector 生命周期、来源或持久化变化 |
| `storage/`、`data_layer/repositories/` | `DATA_STORAGE.md`、仓储模块文档 | schema、迁移、Repository 或事务变化 |
| `knowledge_layer/`、`reasoning/`、`cognitive_agents/` | 对应 `docs/modules/` | 提取、证据、推理或旧 Agent 合同变化 |
| `signal_lab/`、`timing_engine/`、`memory_learning/`、`reporting/` | 对应 `docs/modules/` | 计算、回测、记忆或报告投影变化 |
| （已退役）`app/web/`、`src-tauri/`、`desktop/`、`scripts/desktop/` | `docs/modules/app_web.md`、`docs/desktop_packaging.md` | 已于 2026-12-03 Phase 4 整体退役移除，仅保留退役说明文档 |

兼容模块文档不应把自身描述成 Research Web 现役入口。文件增删或公开符号变化时更新生成索引；纯内部行为变化不需要制造索引 diff。

## 规则与交付

- `AGENTS.md`：共享工程规则真身；`CLAUDE.md` 只保留 Claude 专属差异。
- `docs/AGENT_WORKFLOW.md`：选择本地快环、worktree 或后台／远程执行。
- `.agents/project-constraints.json`：架构、平台和文档治理门禁配置。
- `.agents/verification-policy.json`：改动路径到 Component × Risk(L0-L4) × Platform、local/CI/real-machine lane 和 merge/release gate 的唯一机器真源。
- `scripts/plan_verification.mjs`：受管共享内核的只读薄入口，保留 changed-files 模式；显式 `--base --task-context` 输出 Git 绑定 plan v4，保留完整 changed set 和总门，按实际宿主落实 RWB 功能开发/macOS 与平台适配职责，不执行计划中的命令。
- `scripts/validate_verification_receipt.mjs`：受管共享内核的只读薄入口，receipt v3 分别推导 `hostAcceptance`、完整 `platformHandoffs` 与 `aggregateAcceptance`，同时保留总 `mergeReady`/`releaseReady`。CI 的实际 runner/checkout 和真机平台独立核对，不能用单宿主证据证明所有原生平台；继续只读兼容历史 plan v2/receipt v1、plan v3/receipt v2。
- `scripts/summarize_verification_delivery.mjs`：只读复核 plan v4 / receipt v3 后输出任务/平台验收及交付 metadata。候选必须一致，未知 metadata 拒绝；metadata 不能改写机械结果，PR/合并/实例及图形身份只是记录，不由摘要认证实际交付。
- `tests/javascript/verification_policy.test.mjs`、`verification_receipt.test.mjs`、`verification_platform_task_entry.test.mjs`：规划、升级、平台、状态、安全与证据合同；新薄入口 fixture 只证明参数/职责路由，受管内核集成和真实平台证据分别验收。
- `scripts/git_safety.mjs`、`tests/javascript/git_safety.test.mjs`：RWB macOS 受管 Git 入口、共用目录锁、仓库本地维护配置、可恢复备份与清理保留合同；临时仓库恢复测试不代表其他宿主启用。操作和限制见 `docs/AGENT_WORKFLOW.md`，不修改共享框架安装副本或产品运行时。
- `tests/javascript/verification_delivery_summary.test.mjs`：正式受管 validator 的交付摘要合同，使用临时 Git 与明确 synthetic 证据；覆盖候选、未知 metadata、路径及旧/未绑定回执拒绝，不证明原生或远端验收。
- `tests/javascript/repository_cross_platform_contract.test.mjs`：Git 换行、vendor 字节稳定和本机状态忽略合同。
- `.agents/runtime/leon-engineering/manifest.json`：共享验收内核固定版本、source commit、协议和受管文件哈希；不拥有项目策略。
- `.agents/skills/incremental-validation/`：Codex/Claude 共用的项目增量验收流程；只引用策略和脚本，不复制路由表。
- `docs/actions-budget.md`：GitHub Actions 免费额度、冻结状态、平台路由与保留策略。
- `.github/workflows/research-web-checks.yml` 通过 `scripts/ci_scope.py` 从事件 base/head 与实际 checkout 识别登记的 PR 专项范围。`master` push、手动运行及高风险、混合或未知 PR 使用四路全量。`scripts/select_ci_pytest_shard.py` 按 `scripts/ci_pytest_weights.json` 的实测权重分片，使用既有 pytest 分区与安全暂存入口；主作业另跑 unit、JS 与固定编辑引擎。`checks` 汇总范围及所选作业状态，Project Constraints 负责架构 Node 合同。
- `resident/maintenance_evidence.py` 为 `resident/model_provider_upgrade.py` 的 `apply-reviewed` 与显式 FinGPT 升级核对受管交付回执、独评、实际合入 SHA 的 `master` push 四路全量，以及合入树的 macOS 安装证据。旧 controller capsule 继续按历史合同运行。补取 macOS 证据使用 Bootstrap 的 `expected_sha` 输入，见[常驻联合升级](research-web-gateway-upgrade.md#候选交付与-ci-证据)。
- 同一 worker 在 startup、collection、首次执行阶段及其后最多每5秒，以私有同目录原子写 schema v1
  `progress.json`；每个hook只更新内存中的唯一assigned node状态、最坏outcome与单次teardown完成。
  字段仅含固定phase/outcome、worker index、plan SHA、已分配nodeID和有限整数lower-bound计数；
  `elapsedSeconds`只标记last persisted快照相对worker启动的时间。5秒仅限制事件驱动写入频率；无新hook
  事件或单次调用较长时可任意更旧，绝不作为当前或最终结果。普通诊断异常只置固定disabled/error code，
  不含正文且不改变pytest
  verdict；BaseException不被诊断层吞掉。stager仅在final缺失时解析并严格核schema/owner/plan/node/
  bounds；合法final存在时完全忽略progress。真实pytest9 subtest、逐阶段OSError、SIGTERM与恶意字段
  回归位于上述unit模块。
- `.ai/reports/`：每个实现任务的真实证据及 `architecture-review` 标记。
- 源码结构或导入发生变化时运行 `python scripts/generate_py_file_index.py --check`；需要更新时先生成再复核。
- `Research Web Tabbit Verify` 当前仅手动触发；Tabbit 契约变化或平台支持声明必须显式运行双平台工作流，自动 Project Constraints 继续检查其触发器契约。
- 普通 Research Web 改动由 Ubuntu `Research Web Checks` 承担；Bootstrap 和 Desktop Verify 必须依路径命中，不能由 docs-only 提交触发。Windows Verify 由 policy changed-set 条件选择，但只能从 Windows 真机以 exact SHA `workflow_dispatch`，不能由 Mac PR/push 自动触发。

## 最小验证

双运行时 Python 质量检查限定于当前 changed set。格式化先核对非导入 AST 与导入集合；
内部端口 TypedDict、已验证记录的类型说明和显式 `check=False` 不改变参数省略、拒绝或返回码合同。
Ruff/Black/isort 与 mypy 使用的实际版本、参数和同版本基线必须记录，历史 PASS 不替代当前诊断。

```bash
node scripts/plan_verification.mjs --project . --changed-file <path>
node scripts/plan_verification.mjs --project . --base <base-sha> --task-context <project-relative-json>
node scripts/validate_verification_receipt.mjs --project . --plan <plan-json> --receipt <receipt-json>
node scripts/summarize_verification_delivery.mjs --project . --plan <project-relative-plan-json> --receipt <project-relative-receipt-json> --delivery <project-relative-delivery-json>
node scripts/check_documentation_governance.mjs --project .
python scripts/generate_py_file_index.py --check
node scripts/check_research_architecture.mjs --project . --base <base>
python scripts/check_doc_sync.py --project . --base <base>
node .agents/project-constraints.mjs --project . --changed-file <path>
```

先对完整 changed set 重复传入 `--changed-file`，再按 `validationsByLevel` 从 L0 执行到 `requiredLevel`；多文件取最高风险并合并去重。局部失败或非预期行为必须带 signal 重新规划。receipt 保存摘要、组件、平台、local/CI/real-machine 实际状态、`mergeReady`、`releaseReady`、未覆盖风险和升级判断，并通过 validator 才能交接。选中 gate 未运行时记录 `NOT_RUN` 或 `MANUAL_REQUIRED`，绝不写成 `PASS`。Project Constraints 保持独立的架构/平台/文档门，不复制策略内容。

平台任务由 Git 绑定模式自动发现完整变更；task 固定候选/base、目标与本宿主范围，并只能补选已登记的 `supplementalGateIds`。本宿主 PASS 不提升其他平台状态，也不推导总体验收 READY；说明源码、图源/生成物、候选、CI 实际 checkout 与报告所属提交分开记录。受管内核只由正式 source→preview/apply/verify 更新，不手工维护副本或 manifest。

已知组件可以在策略中映射不同等级的候选验证：低等级只选择局部项，耦合或 signal 升级后才纳入依赖/smoke/full 项。未登记测试仍按 `unknown_path` 升级 L4/`full-delivery`，不得仅凭位于 `tests/` 目录推断低风险。

Docker staging 的包发布载荷与过滤合同归 docker/stage_dsh.py、test_staged_runtime.py；改目录筛选须同时验证真实 Node 导入及容器 DSH 健康，不能仅靠镜像构建或资产哈希。

Hot 正常 Native 模型装配：services/hot/src/native-model.ts 由 service.ts owner 建立后加载，读取已有预算和当日定价并复用 native-dsh.mjs。默认停用、缺凭据/权限、跨日 guard 及跨价格缓存兼容分别在 native-model.test.ts、dsh-cache-compat.test.ts 与 model-budget.integration.ts 验证；实际 readiness/cache 脚本为 native-model-readiness-proof.ts。

研究共享预算私有接口为 `services/hot/src/research-model-rpc.ts`，service注册五项签名控制操作；
DSH流消费者为 `app/research_web/runtime/hot-model.mjs` / `hot-model-stream.mjs`，由launch_runtime
overlay装配；private hot-model HTTP路由经HotWebService/HotManager转入签名RPC。完整请求
冻结/预算、一次prepared发送、回执先存后输出和取消反例见research_web_hot_model_stream.test.mjs，
签名大帧/归属见test_hot_model_bridge.py；真实SDK离线SSE见native-research-stream.integration.mjs。
`model-budget.ts` 的事务内dispatch helper与run/价目校验共享owner fence。标准流usage由服务计算
费用并保存完整回放；transport只为回执/缓存开放有界大帧。测试为research-model-rpc/transport
单元及research-evidence真实PG/RPC。正式研究执行复用hot_handoff与已有DSH send。

Hot 模型管理由 hot_model_controls.py / scripts/model-control.ts 连接 model-control.ts；0014-model-controls.sql 添加不可变审计和状态保护。model-control.integration.ts 覆盖普通角色拒绝、活动归属拒绝迁移、迟到回执和真实三条 CLI；test_hot_model_controls.py 覆盖 pre-key、UUID、记录失败与冷库恢复。

Hot 用户定价：hot_pricing.py 经 check-pricing.ts/ pricing.ts 校验并保存私有日期记录；native-model.ts 在 run/reserve/dispatch 验证日期与指纹。pricing.test.ts/test_hot_pricing.py 覆盖新模拟日期、变化阻断、私有文件、真实CLI及fsync故障。

browser-dataset-proof.ts 是有界真实事件读取验收准备/恢复脚本：固定原授权schema/ledger、验证probe与identity、临时暂停来源并新建隔离控制角色；不调用模型，恢复时保留原quota。Web浏览器读取截图和失败/独立清理证据在任务报告。

Hot简报冻结核心为 `services/hot/src/briefs.ts`，验收为 `briefs.test.ts` 和
`briefs.integration.ts`；同一只读事务冻结全部关联版本、频道配置、原判断与覆盖依据，
校验规范JSON哈希并导出安全Markdown。该内核只负责冻结；持久记录、公开入口、
DOCX、原文副本和调度映射由下列适配负责。合同见 `services/hot/README.md` 简报小节。

持久简报为 `services/hot/src/brief-control.ts` / migration15，service签名接口brief.create/get/list；controller条件版本发布与UUID重放，读取复验冻结哈希。`event-rpc.integration.ts`真实Node/PG验证旧版保持、重启重放、权限与不可变性。公开Host/UI/CLI、DOCX及调度研究映射复用固定版本。

Hot简报Host为hot_routes/hot_service与HotManager，网页core/hot-workspace新增briefs视图和详情显式生成；brief.export按32KiB UTF8分块，Host固定版本并校验完整哈希。相关test_hot_manager/test_hot_web、research_web_hot与event-rpc integration覆盖只读权限、未知UUID、晚到预览和真实HTTP→Node/PG。浏览器/MD-DOCX真实验收另存任务报告。

早期浏览器简报验收使用原hot_acceptance_model schema15，保存真实AI/宏观两份version1简报并从浏览器下载；browser-dataset-proof.ts使用独立proofId写一次基线，恢复失败也独立禁用已绑定临时角色，失败/权限清理状态分开记录。当前schema20，真实Keychain/DSH报告及联合恢复的后续证据不由该旧证明替代。

Hot token限额修订为migration18/model-control.ts `amend-tokens`及Native
`model-amend-tokens`，仅停机migration-owner增加已有scope的两个token列并保留原费用审计。
冻结Hot快照的脚本准入在Snapshots.admit_hot_script与ResearchService.native_admission；
既有capability准入后验证本会话Hot归属和所有原件哈希，仅返回该dataset只读目录。
初期研究曾因预留上限无报告；后续已生成并核验真实报告，执行最终因预算终止。
hot_results分别显示执行failed与交付completed；读资料的Seatbelt验收不等于报告完成。

Hot研究结果读取/原回合核对为hot_results.py与hot_routes，测试test_hot_results/test_delivery及research_web_hot；Delivery.refresh新增可选不可变key，旧调用默认保持。结果按Delivery原合同完整流式SHA核验，100文件/每文件16MiB，超限明确不可核验，不以展示截断写入failed。

报告质量的全量 CSV 复算由 research_calculations.py 提供，研究质量服务绑定来源、文件 SHA 与当前回合；test_research_calculations.py、test_delivery_cache.py、test_research_quality_scope.py 复用现有 Research Web Checks Python 步骤，新增测试预算 15 秒，不新增 job/runner。Mac 干净安装及真实模型并发交付单独验收。

模型服务多连接：`model_profile_registry.py` 校验公开身份及固定 ref→物理账号映射，`model_profiles.py` 复用服务锁、活动/受理/交付保护与原配置提交，`ui/model-settings.mjs/css` 管独立 DOM 表单与服务商目录。`automation/service.py` 保存连接身份，`service.create` 在同一锁内核对日程期望绑定。近处回归 `test_model_profiles.py`、`research_web_model_profiles.test.mjs`，原 Keychain、Docker 密文、兼容适配与设置回归保留。


资产 CJPY 实际回读补充：providers_cjpy.py 映射业务周期/复权到已安装 SDK；asset-chart.mjs 与 asset-workspace.mjs 读取供应商原字段“时间/简称/vol”。test_asset_workspace.py 对单通道来源调度和 SDK 参数做离线回归；真实取数只在显式授权的隔离目录中验收，不修改已有实例凭据。

2026-10-23 资产历史来源修复：HistoryJobRequest/source、HistoryJobs冻结来源配置映射及真实输入授权，recent/none经现Broker等价候选降级；Wind纯参数校验前移候选准入。asset_history.normalize_raw_rows核验CNY/share/amount声明与证券/日期后生成asset-history-raw-2；旧版与Tinysoft固定复权门不变。UI历史来源选择、初次auto/none及冻结重试沿既有Host/DataHub/快照图，无新引擎、数据库、依赖或HTTP端点。离线HTTP/执行器/快照与JS证据分别保留；真实供应商、认证浏览器及同候选Mac安装CI另验。

2026-10-23 CJPY最小单位证据在providers_cjpy._sync_query_with_client返回Result处投影：nativevol在SDK0.5.2/明确stockdaily/沪深股票身份门后声明share，nativeamount仅元/currencyNone；field_dictionary_evidence绑定字典hash/版本，不新增调用。test_datahub_cjpy覆盖旧/未知SDK、缺类型/频率、ETF/index和价格仍未知；ResearchWarehouse规范tinysoft排除不变。

2026-10-23 规范raw单位策略落在datahub/contracts.py的typed required_semantics与broker候选准入，HistoryJobs冻结到查询/任务/块缓存/canonical；默认null沿旧合同。当前CJPY缺OHLC单位而在该策略下跳过，通用native不变。providers_cjpy逐行身份限定局部vol证据，research_snapshot_store保留静态field_dictionary_evidence及其冻结/恢复、拒绝native满足新规范合同；无新引擎、HTTP、依赖或SQLschema，原结构图仍准确。

2026-10-23 资产v6封闭部署配置绑定常驻c1a260fa与已合并PR197产品eac68068；仅此配置使用固定ZIP日志读取器，旧恢复合同和严格全账号保全不变。详见[部署合同](research-web-gateway-upgrade.md#资产筹码与精炼布局固定部署v6)。

2026-10-23：资产行情数值采用A股红涨绿跌，开高低收各自对真实前收比较；涨跌额/幅按正负着色，零、无效及缺失基准保持中性。沿原主题红/绿变量，只给数值上色；历史十字线、日周月与局部报价刷新同步，计算和冻结数据不变。


2026-10-23：资产副图：ui/asset-indicator-library.mjs拥有15类纯计算及封闭schema；asset-panel-manager.mjs渲染目录/常用/参数；asset-chart.mjs管理原ECharts实例与模态生命周期；asset_indicator_preferences.py与asset_routes/asset_workspace验证、账号存储和回滚。正式回归为test_asset_indicator_preferences.py与research_web_asset_indicator_library.test.mjs，原指标与交互门保持。

## 2026-10-23：披露及历史发布定位

`datahub/providers_akshare.py`的income_statement封闭新浪请求、日期精度和资金流同源标记，`providers_bea_archive.py`解析已审核BEA档案，`bea_archive_store.py`绑定公开发布修订。`broker.py`按明确selector和截止范围准入，`research_warehouse.py`按当前profile鉴权并分派原桥；股票日历仅用于bars。`test_datahub_financial_time_contract.py`与`test_datahub_bea_archive.py`覆盖未知单位/日期、旧版冲突、截止边界、并发幂等和恢复。现有三安装入口/依赖锁不变，最终Mac干净安装与实际Host/PG分别验收。

`connection_center.py`的公开分组必须与Catalog同步；`test_datahub_catalog.py`遍历真实全目录投影，
`test_integration_coordinator.py`用真实DataHub恢复已持久集成状态，防止新增源漏登记造成启动KeyError。


2026-10-23资产副图固定v7部署：封闭apply-assets-v7 / reviewed-asset-observation-v7，PREVIOUS=c4e953c4386c615cde89ad2d014d60c6e2959303，PAYLOAD=3a62ca1a3bff0927db681322a1ff028f08cf03cd（含PR204资产及PR203财务补齐的组合产品）。沿原version4事务、维护锁、BirthFence、64MiB严格业务索引/全账号保全及恢复；额外复用现有市场inflight空闲检查。旧v1–v6、market、模型身份和controller/evidence字节保持。锁文件7c631d4f、严格reader5c3077固定，无新依赖、HTTP、schema或权限；仍须新操作员同候选独评/完整Router/三CI/Mac安装及实际部署证明。

## 2026-10-23：BaoStock盈利能力来源

providers_baostock.py的profitability分支调用固定query_profit_data，Broker只把明确statements=[profitability]映射quarterly_profitability。research_warehouse/research_snapshot_store按独立财务schema保存首次观测，DataHub会话缓存拒旧财务schema。test_datahub_baostock与test_baostock_financial_integration覆盖日期/单位/路由/冻结/恢复；原bars身份不变。

## 2026-10-23：长期研究档案与机会预警

新增 `app/research_web/dossiers/` 负责个人 SQLite、不可变修订、原件解析／pin、冻结交接与确定性扫描；`dossier_preservation.py` 将元数据和引用摘要纳入既有保全。UI 的 dossiers 模块挂入资产观察／情报二级视图，实际 Prompt 才携带 `dossier_handoff_id`；MCP 继续走原受管插件并自动冻结到既有 Snapshots。定位、字段与回归分别见[档案](research-web-dossiers.md)、[扫描](research-web-dossier-scans.md)、[UI](research-web-dossiers-ui.md)及[候选接入](research-web-seek-alpha.md)；原 Checks／Bootstrap 追加测试与静态资源，由主任务将独评、离线、CI及精确候选统一绑定。


档案固定部署使用 `apply-dossiers`／`reviewed-research-dossiers-v1`：前版固定已核验 `5343e18d9f203a87f2d958218e4288afa527711f`，产品固定包含 PR209／PR212／PR213 的已合并主线 `1780064b712afb61ff18f2f1811650fc31fd3038`。复用原 version4 维护锁、BirthFence、Native／RuntimePool／市场及 DataHub 空闲检查、全账号64MiB业务索引与档案保全和恢复；依赖锁、DSH、自动兼容清单、凭据及付费调用保持原合同。源码、CI、实际服务切换和登录后跨会话验收分别留证，未执行的层级不标通过。

今日发现组合部署定位：resident/model_provider_upgrade.py中的DISCOVERY_MODE/PREVIOUS/PAYLOAD、discovery_background_idle、review_assets及CLI分支；test_model_provider_upgrade.py沿原真实Git/全阶段恢复矩阵追加新mode和零后台任务反例。旧mode不调用新门。

2026-10-23 资产周期读数在 ui/asset-chart.mjs 的 renderMarketTerminal／syncLabels 统一消费 displayBars 的当前及上一聚合记录；原日线 selectedDate 只服务日期选择与筹码截止。asset-panel-manager.mjs 的底栏只留单一＋，同图副图标题替换／×关闭；asset-chip-panel.mjs 关闭横轴网格。无新API、存储、Provider或依赖，既有架构图拓扑准确。回归在 research_web_asset_chart.test.mjs 与 research_web_asset_indicator_library.test.mjs。

副图底栏仅列出当前已显示的面板，选中标签确定当前面板；未显示指标、常用列表与参数统一收进＋目录，不把所有常用项铺在底栏。关闭全部副图后仍保留＋入口。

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


2026-10-24：今日发现原生改版定位：discovery/news.py处理原始来源身份/指纹，reading.py处理独立读取lane；service.py复核selection/association/显式freeze，tracking.py绑定原始批准范围并复用原日程，ui/discovery.mjs/css按原生令牌双栏显示。新GET association与raw context v2见research-web-discovery.md，旧事件/恢复保持。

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

# 区间统计实现定位（2026-10-25）

`app/research_web/ui/asset-range-statistics.mjs`负责同版本日线区间的纯计算、单位与覆盖诊断；`asset-range-controller.mjs`负责单选区和可拖动浮窗。`asset-chart.mjs`仅提供主图坐标和生命周期，不借用筹码selectedDate或可见窗口作为统计区间。回归分别位于`research_web_asset_range.test.mjs`和`research_web_asset_range_controller.test.mjs`；完整方案见[设计](superpowers/specs/2026-10-25-wind-range-statistics-design.md)。统计缺口和真实部署状态需按本任务报告复核，不由此定位说明宣称上线。

## 2026-10-28：T3组合包集成边界

六个Host新模块：scenario_source_selection负责安全列表/preview/freeze；scenario_method_dedup运行Host C2并冻结完整制品；scenario_method_sources与scenario_pack_execution分别准备/完成/复验原件台账及计算制品；scenario_pack_reads负责显式历史等价读回；scenario_pack_ui在原鉴权后投影。纯核在scenarios/packs，Native冻结/闭包/重定位在capabilities/pack_*，原件动作在skills/_shared/source_actions.py。见[组合包](research-web-research-packs.md)、[自有方法](research-web-owned-methods.md)、[来源选择](research-web-source-selection.md)。完整Router/评审/原CI/同候选Mac安装待最终候选，T4/T5未实施。


2026-10-28：PR245 的 pack runtime 版本漂移修复位于原 research-web-checks Install declared test dependencies heredoc；原 actions_quota_governance 执行真实提取／核验代码的成功和拒绝样例，test_datahub_execution_health 绑定真实 Host validator。web.lock、runtime lock、app 源码及运行身份门不变；准备／核验错误写 logs/ci-pack-dependencies.log，原三 CI／同候选 Mac 安装继续取证。

## 共享恢复及源路径维护（2026-10-29）

原Checks同一Python步骤追加三个stdlib维护合同，无runner/job/超时/依赖变化；实际原始CI日志有界完整读取，不用CI绿替代现场或业务验收。

具体维护合同见 `docs/research-web-source-migration.md`。诊断、资格、迁移及现场恢复分别记录，旧库及活跃工作树在恢复校验前保留。

### 精确维护作业身份

`research_workbench_entrypoint/resident/maintenance_job_identity_v3.py` 定义只读精确目标、
严格登记与 artifact/目录重验；`tests/research_web/test_maintenance_job_identity_v3.py`
覆盖固定生产目标、私有演练绑定、变更与文件系统反例。没有注册／停止／恢复效果入口。
Schema、工厂和消费者边界见 `docs/research-web-maintenance-job-identity-v3.md`。

非秘密origin校验位于全stdlib `research_workbench_entrypoint/knowledge_configuration.py`，公开server dispatcher与冷Doctor共同调用；冷诊断不反向导入server或启动链。对应真实回归仍在 `test_weknora_cli.py`／既有 `test_multiuser_cli.py`，不增加依赖或运行角色。

仅服务入口由 `multiuser/__main__.py` 解析，经 `RuntimePool` 只创建 Web spec。`ExternalExecutionClient` 拒绝原生操作，账户 Host 仅准入现有明确资料操作及读取。近处验证为 `test_multiuser_runtime.py` 的真实 Web 子进程与冻结读取。

常驻仅服务模式通过 `LegacyBinding.service_only_storage` 和 RuntimePool 共享生命周期保证主账号数据原位；MCP 配置校验覆盖 HTTPS 回调与跨站登录入口。

## 研究包与原件方法接续

`scenarios/packs/` 是九包纯计算内核；`scenario_pack_inputs.py`、`scenario_pack_execution.py`、`scenario_method_sources.py` 沿现有 Host／DataHub／唯一 DSH 完成冻结、执行、质量复核与存档。入口继续由 `service.py`／`main.py` 调用，不新增运行服务。相关合同为 `test_pack_source_inputs.py`、`test_pack_execution_host.py`、`test_owned_method_execution.py` 与确定性内核测试；前移候选只复核受影响接口，复用未变的有效结果。

## FinGPT 完整工作台

身份桥在 `multiuser/fingpt.py`，壳接线在 `ui/fingpt-workspace.mjs`；WeKnora 原生事件和页面直接使用，Claw 不切内核。代理配置适配沿既有 `integrations/weknora/`，历史精确删除沿 `fingpt_retirement.py` 和原 `apply-reviewed` 停止阶段。新增三个 focused Python 模块、原账号/知识库/MCP及相关升级入口回归，未知混入变更仍走完整 CI；同候选 Mac 安装检查两项新静态资源，真实部署另验。详见[登录、Cookie与清理](research-web-fingpt-workspace.md)。

## DataHub 十域目录

业务工具的域归属与四态可用性权威由 `app/research_web/datahub/domains.py` 与 `app/research_web/datahub/task_contracts.py` 持有（`mcp_facade/{domains,task_contracts}.py` 仅作兼容重导出）：十域共 48 个工具（含 `index_data` 5 项，`credential_required` 域状态由代码派生核验）。`task_contracts.py` 从该目录派生合同的域身份并校验工具归属唯一，`tools.py` 与 `server.py` 的 discovery 输出按域分组；`public_data.py` 持有公开宏观查询构建 helper。CI 选择器
`scripts/mcp_datahub_ci.py` 只承载精确路径判断，分片入口与证据暂存保持原样。

## 壳层前端构建与第一阶段磨砂工作台（2026-11-30 至 2026-12-02，M1–M5）

- **M1 / M1-Sync（构建管线与安全基线）**：`app/research_web/ui_frontend/`（React 19.2.0 + TypeScript 5.9.3 + Vite 7.2.4）与 `app/research_web/shell_assets.py` 建立壳层构建与 SHA-256 清单校验管线；`main.py` 与 `multiuser/gateway.py` 注册白名单路由 `GET /static/shell-dist/{name:path}` 并阻塞大小写与路径规范化绕过（`tests/research_web/test_shell_assets.py` 含 `Shell-Dist` HTTP 绕过回归），`service_manager.py` 与 `multiuser/__main__.py` 报告 `shell_frontend` Doctor 状态，`scripts/setup_web.py::build_shell_assets()`、`pyproject.toml`、`Dockerfile` 与 `docker/Dockerfile.release` 同步产出与打包验证。CI 入口同步登记于 `.github/workflows/research-web-bootstrap.yml`、`scripts/research_web_full_ci_selectors.sh` 与 `.github/workflows/research-web-checks.yml`，对应 Node 合约在 `tests/javascript/research_web_shell_frontend.test.mjs` 与 `tests/javascript/docker_runtime_contract.test.mjs`。
- **M2（磨砂视觉系统与 13 个基础原语）**：`tokens.css` 新增 `--glass-*` 磨砂/动效/密度/对比度/字号/导航模式令牌，`appearance.css` 切换为 T3 Code 冷色板磨砂层级与高对比度不透明 `#main`；`ui_frontend/src/components.tsx` 提供 13 个共享原语（`GlassSurface`、`GlassCard`、`GlassModal`、`Button`、`Badge`、`Field`、`SecretInput`、`Select`、`ToggleSwitch`、`SegmentedControl`、`Tabs`、`StatusBanner`、`StateView`）。回归：`tests/javascript/research_web_tokens.test.mjs`、`tests/javascript/research_web_shell_components.test.mjs`、`tests/javascript/research_web_shell_layout.test.mjs`、`tests/e2e/research_web_shell_components.mjs`、`tests/e2e/research_web_appearance.mjs`。
- **M3（核心壳层组件化与 `app.mjs` 控制器抽离）**：`PrimaryRail.tsx`、`SecondarySidebar.tsx`、`Topbar.tsx`、`ContextPanel.tsx`、`icons.tsx` 与 `workbench.tsx` 替换字符串拼接壳层，兼容多用户 `server/session.mjs` 与既有业务模块插槽；同时抽离 `shell-bridge.mjs`、`session-actions.mjs`、`capability-actions.mjs`、`claw-actions.mjs`、`asset-page-bridge.mjs` 与 `mcp-controller.mjs`，保持 `app.mjs <= 256 KiB`。回归：`tests/e2e/research_web_shell_m3.mjs`、`tests/e2e/research_web_module_navigation.mjs`。
- **M4（设置工作台与零后端流程闭环）**：`SettingsWorkbench.tsx` 重构 8 个设置页签（`general`、`users`、`model`、`data`、`local`、`channels`、`hot`、`docs`）并保留原生 `replaceWith` 插槽宿主；`theme.js` 扩展 6 维 `APPEARANCE_OPTIONS` 与跨组件同步；补齐 `ext_finance_mcp` 凭据与探测（`connections.mjs`）、Tabbit CLI、Runtime 诊断、外发交付渠道、图表默认偏好与 `/api/server/discovery-tracking-status` 诊断，待确认项归档于 `docs/research-web-ui-phase1-pending.md`。回归：`tests/javascript/research_web_settings_m4.test.mjs`、`tests/e2e/research_web_settings_m4.mjs`。
- **M5（`app/web/` 死文件清理与文档/治理同步）**：完成原 `app/web/` 34 文件全量盘点并删除 Class A 零引用文件 `app/web/static/js/closed-loop.js`（连同 M1 已删除的 `static/script.js`），保留 32 个 Class B/C 文件并在 `tests/unit/test_api.py` 增加 `/static` 200 与 Class A 404/零悬空引用测试；同步 `docs/modules/app_web.md`（含三阶段退场路线）、UI/安装/外观/架构文档、产品进展快照及 `architecture-map.json` / `outputs/research-web-architecture/`。

## Research Web UI 第二阶段：核心业务页组件化、设置后端闭环与 `app/web/` 退场（2026-12-03，M1–M5）

- **M1（R1 核心业务页 React 迁移）**：在 `app/research_web/ui_frontend/src/` 新增 `workspace-types.ts`、`FinGPTWorkspace.tsx`、`MarketWorkspace.tsx`、`AssetWorkspace.tsx`，并在 `workbench.tsx` / `entry.tsx` / `styles/shell.css` 与 `ui/{shell-bridge.mjs,market-dashboard-view.mjs,asset-page-bridge.mjs,app.mjs}` 接线（`<main id="main">` 渲染优先级：`settings` → `reactFinGPT` → `market` → `assets` → `LegacyMarkup`），保留 `isNativeFinGPTEntry` / `.fingpt-native-frame`、IME 组合安全、6 个 `marketView` 视图与 ECharts、Chart.js 资金流、`rwb-watchlist-import` 双绑定、`app.mjs <= 256 KiB`（`206,581` B）与全部既有 `.mjs` 导出。回归：`tests/javascript/research_web_phase2_pages.test.mjs`、`tests/e2e/research_web_phase2_pages.mjs`。
- **M2（R2 后端接口与安全门控）**：
  - `automation/{routes.py,channels.py,transport.py}`：新增 `DELETE /api/research/delivery-channels/{channel_id}`（自动化引用 `409` 拦截、缺/坏 keyring 容错、可选 `Idempotency-Key`）与 `POST /api/research/delivery-channels/{channel_id}/test`（`X-Research-User-Action: ?1` 门控、5 次/60s 滑窗限流 `429`、`PinnedHTTPSTransport`/`_PinnedSMTP` DNS-rebinding-safe SSRF 防护、脱敏 `502` 错误）。
  - `main.py` + `store.py` + `schemas_responses.py`：新增 `GET/PUT /api/research/appearance`（`AppearancePreferencesDoc`/`AppearanceStateDoc`，严格 `extra="forbid"` + `reset` 重置，按账号 `Store` 原子持久化）。
  - `datahub/{routes.py,providers_finance_mcp.py}`：扩展 `POST /api/research/data/sources/{source_id}/configuration/verify` 支持 `ext_finance_mcp`（`verify_finance_mcp_authorization` 有界 MCP 握手与工具列表探活，不下载业务数据、不轮换 `api_key`）。
  - `main.py` + `tenant_policy.py` + `multiuser/gateway.py` + `api_parameter_docs.py`：新增 `POST /api/research/runtime/refresh`（加入 `tenant_policy._BLOCKED`，仅进程内诊断刷新，不触碰 `3081/8088` 常驻）与 `POST /api/server/discovery-tracking/control`（置于网关通配代理尾块之前，限 `admin(request)` + `X-Research-User-Action: ?1`，保护 `primary_user_id` 返回 `409 resident_discovery_protected`）。回归：`tests/research_web/{test_automation_routes,test_connection_center,test_multiuser_gateway,test_runtime_endpoints,test_api_parameter_docs}.py`。
- **M3（R2 设置前端闭环与 `shell-dist` 重建）**：`ui/{core.mjs,theme.js,connections.mjs,navigation-catalog.mjs,app.mjs}` 与 `ui_frontend/src/{SettingsWorkbench.tsx,styles/shell.css}` 统一经 `api.request` 接入外观同步（`applyPreferences` + 离线降级 + 移动端 `railMode` 隔离）、渠道测试/删除确认、`ext_finance_mcp` 校验按钮、`runtime/refresh` 与受控发现追踪控制，并重建 `ui/shell-dist/`（含 `build.json`）。回归：`tests/javascript/research_web_settings_m4.test.mjs`、`tests/e2e/research_web_settings_closure.mjs`。
- **M4（R3 `app/web/` Phase 2 退场）**：删除 10 个已归档/过渡模块（`scenario.js`、`review.js`、`ingest.js`、`industry.js`、`navigation-curation.js`、`signals.js`、`signal-detail.js`、`search.js`、`event-signal.js`、`memory.js`），`app/web/` 从 32 文件缩减至 22 文件（17 JS + 5 模板/静态资源），同步清理 `app/web/templates/index.html`、`app/web/static/js/app.js`、`docs/modules/app_web.md` 与 `tests/unit/{test_api,test_navigation_curation_static,test_merged_platform_frontend_contract}.py`。
- **M5（R4 工作树清理、文档与治理同步）**：安全清理 Phase 1 已合并工作树（`ui-phase1-frosted-20261130`、`-integration` 与 `feat-ui-phase1-frosted-workbench`），同步 UI/外观/架构/API 文档、`architecture-map.json`、API Atlas、`progress-data.json` 与 `docs/CHANGELOG.md`。

## Research Web UI 第三阶段：全量业务工作台、全局浮层组件化与文档治理（2026-12-03，M1–M6）

- **M1（共享类型、安全工具与 EventLabSection）**：在 `app/research_web/ui_frontend/src/` 新增 `workspace-utils.tsx`（`sanitizeHref`、`SafeMarkdown`、`DataTable`）与 `EventLabSection.tsx`（由 `#/intel/timeline` 与 `#/simulation/events|scores` 共享），扩展 `workspace-types.ts` 覆盖全量 Phase 3 工作台与浮层契约，并扩展 `tests/javascript/research_web_shell_frontend.test.mjs` 强制核验 `ui_frontend/src/styles/*.css` 的零 `>3px` 裸 `px` 与零裸 hex 颜色。
- **M2（Domain 1 情报与资讯工作台）**：`ui/intel-bridge.mjs`（`intelWorkspaceModel`）+ `ui_frontend/src/IntelWorkspace.tsx` + `styles/phase3-intel.css` 承接 `#/intel*`、`#/intel/discovery`（`.d-drawer`/`.inert`/`Escape` 回焦）、`#/intel/hot`、`#/intel/signals` + `#/assets?view=dossiers`、`#/intel/timeline`、`#/intel/search` 与 `#/aihot*`。回归：`tests/javascript/research_web_phase3_intel.test.mjs`。
- **M3（Domain 2 研究框架与策略模拟工作台）**：`ui/simulation-bridge.mjs`（`simulationWorkspaceModel`）+ `ui_frontend/src/SimulationWorkspace.tsx` + `styles/phase3-simulation.css` 承接 `#/frameworks`、`#/frameworks/:slug`（稳定 `iframe[data-native-framework]` 与 React `[data-framework-bot-slot]`）、`#/simulation` / `#/simulation/etf`（严格 `etf-paper`）、`#/simulation/strategies`、`#/simulation/events` 与 `#/simulation/scores`。回归：`tests/javascript/research_web_phase3_simulation.test.mjs`。
- **M4a（Domain 3 能力中心与报告生产工作台）**：`ui/skills-reports-bridge.mjs`（`skillsWorkspaceModel`、`reportsWorkspaceModel`）+ `ui_frontend/src/{SkillsWorkspace,ReportsWorkspace}.tsx` + `styles/phase3-skills-reports.css` 承接 `#/skills`（含空叶零子节点 `[data-plugin-workspace]` 原生插件挂点、MCP 市场与 `.mcp-server-dialog`、`#cap-editor-form`、`.capability-preview-dialog`）、`#/automations` 与 `#/reports*`。回归：`tests/javascript/research_web_phase3_skills_reports.test.mjs`。
- **M4b（Domain 4 运行/Bot/Claw 视图/进展/历史账号与全局浮层）**：`ui/ops-bridge.mjs`（`operationsWorkspaceModel`、`progressWorkspaceModel`、`accountHistoryWorkspaceModel`、`overlaysHostModel`）+ `ui_frontend/src/{OperationsWorkspace,ProgressWorkspace,AccountHistoryWorkspace,OverlaysHost}.tsx` + `styles/phase3-ops-overlays.css` 承接 `#/research-bots`、`#/fingpt?view=projects` & `#/claw?view=*`（`data-rwb-react-claw-views="true"`）、`#/operations`、`#/progress`、`#/history`、`#/account` 与全部全局浮层（重命名/删除/清理、文档新建/编辑、项目对话框、会话行菜单、场景抽屉）。回归：`tests/javascript/research_web_phase3_ops.test.mjs`。
- **M5（壳层集成、`app.mjs` 瘦身接线与 `shell-dist/` 构建）**：`workbench.tsx`、`entry.tsx`、`styles/shell.css`、`ui/shell-bridge.mjs`、`ui/app.mjs`（`222,782` B `<= 256 KiB`）与 `ui/progress.mjs` 完成全量路由分发、`[data-rwb-react-*]` 根监听守卫、命令式 DOM 变更跳过、`frameworkEmbedBridge` 身份/revision 门控、`LegacyMarkup` 单测兼容回退与 `ui/shell-dist/` 编译校验（`tests/research_web/test_shell_assets.py`、`tests/research_web/test_static_delivery.py`）。
- **M6（孤立 E2E、文档同步与治理门禁）**：`tests/e2e/research_web_phase3_pages.mjs` 与 `tests/javascript/research_web_phase3_pages.test.mjs` 覆盖 4 视口 × 浅深主题 × 3 玻璃质感与无障碍/焦点回归；同步 `progress-data.json`、`docs/CHANGELOG.md`、UI/外观/阶段清单/架构/开发映射文档、`architecture-map.json`、`readme-review.json`、API Atlas 与 `.ai/reports/2026-12-03-research-web-ui-phase3.md`；保持 `app/web/` 剩余 22 文件及桌面路径原样不变。

## Research Web UI 第四阶段收官：表格键盘可达性与桌面端/`app/web/` 整体退场（2026-12-03，M1–M4）

- **M1（R1 高密度表格窄屏键盘可达性）**：为 `workspace-utils.tsx`（`SafeMarkdown`）、`MarketWorkspace.tsx`（`DataTable` 及 6 处调用）、`AssetWorkspace.tsx`（`AssetTable` 及 2 处调用）与 `OperationsWorkspace.tsx`（`已确认日程`）补齐 `tabIndex={0}`、`role="region"`、语义化 `aria-label` 与 `<th scope="col">`；`styles/shell.css` 新增 `.market-table-scroll:focus-visible`（`var(--focus)`）及 390px 网格 `min-width: 0; max-width: 100%` 约束；`tests/javascript/research_web_{shell_frontend,phase2_pages,phase3_pages,phase3_ops}.test.mjs` 与 `tests/e2e/research_web_phase{2,3}_pages.mjs` 增加 `390x844` 键盘 `Tab` → `:focus-visible` → `ArrowRight` 横向滚动断言，重建并校验 `app/research_web/ui/shell-dist/`。
- **M2（R2a 桌面端与 `app/web/` 退场）**：移除 `src-tauri/`、`desktop/`、`scripts/desktop/`、`scripts/run_asset_search_e2e.sh`、`app/web/`（22 -> 0 文件）、`.github/workflows/desktop-{verify,release}.yml`、`pnpm-lock.yaml`；`app/api/main.py` 移除 `NoCacheStaticFiles`、`/static` 与 `GET /`（保留 `/health`、`/_version` 与 `/api/*`）；同步更新 `package.json`、`package-lock.json`、`.gitignore`、`.github/workflows/research-web-checks.yml`、`scripts/ci_scope.py`（移除 `skip` 模式）、`scripts/check_doc_sync.py`（移除 `app/web/` 规则）、`.agents/project-constraints.json` 与 `.agents/verification-policy.json`。
- **M3（R2b 测试与治理门禁同步）**：移除 23 个已失效的静态/桌面测试文件；更新 `tests/unit/test_api.py`、`tests/unit/test_ci_scope.py`、`tests/e2e/test_node_esm_scripts.py`、`tests/e2e/test_sse_realtime.py`、`tests/e2e/research_web_phase1_tier{1,2,4}.mjs` 与 `tests/javascript/{verification_policy,actions_quota_governance,verification_receipt}.test.mjs`。
- **M4（R3 文档、索引与门禁收官）**：同步 `docs/desktop_packaging.md`、`docs/modules/app_web.md`、`docs/research-web-ui-phase1-pending.md`、`docs/research-web-ui.md`、`docs/ARCHITECTURE.md`、`docs/DEVELOPMENT_MAP.md`、`docs/REFERENCE.md`、`docs/AGENT_WORKFLOW.md`、`docs/README.md`、`README.md`、`docs/architecture/research-web/{01-system.md,readme-review.json}`、`docs/modules/{app_api,scripts,services,signal_lab}.md`、`.agents/skills/ui-iterate/`、`progress-data.json`、`docs/CHANGELOG.md`、`docs/generated/py_file_index.md` 与 `.ai/reports/2026-12-03-research-web-phase4-retirement.md`。

OpenBB 首类 SDK 来源复用既有 DataHub 子进程边界：`providers_openbb.py` 只发起固定 `equity_daily` 查询，`public_worker.py` 以 `RWB_OPENBB_PYTHON` 独立解释器执行，子进程 Future 纳入 `worker_activity`。CI 仍走原 `mcp_datahub_only` 路径。

2026-12-02：`scripts/documentation_ci_scope.py`、`scripts/build_documentation_center.mjs` 与 `app/research_web/documentation.py` 同步登记 MCP 全量 7 域 + 52 单工具三级文档子页（共 59 项 `MCP_SUBPAGES`），`app/research_web/ui/datahub-client.mjs` 与 `providers_*.py` 统一收口 `/api/research/data/*` 数据链路，保持 `gateway_documentation_only` 及既有 CI 拓扑不变。

- `app/research_web/local_store/`、`app/cli/commands/local_data.py` 与 `tests/research_web/test_local_store_*.py`：WorkDisk 本地数据存储、增量同步引擎与读取优先层，文档入口见 `docs/research-web-local-data-store.md` 与 `docs/research-web-storage-estimation.md`（2026-12-03 已纳入 `scripts/select_ci_pytest_shard.py` 与 `scripts/ci_scope.py`）。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：在 `app/research_web/` 新增 `finboard`、`llm_wiki`、`model_updater`、`research_skills`、`framework_evolution` 与 `quant_audit` 六个子模块并登记于 `architecture-map.json`。**
> **2026-12-07（连接器/技能库/MCP/自选股升级）：登记 `test_mcp_skills_and_telemetry.py` 与 `test_watchlist_delete.py` 至 `scripts/select_ci_pytest_shard.py` 与 `scripts/ci_scope.py`，同步补齐 `app/research_web/api_parameter_docs.py` 的 `path:asset` 参数文档。**
<!-- sync-note 2026-12-10: DataHub 业务工具体系收敛为 10 域 47 规范工具（移除全部 qa_only/planned 占位），接入华源金工 MySQL、国盛金工 GSDatabase 与知丘 31 数据集多账号池，同步更新运行时 schema、Skills、文档中心 `reference-datahub-tools` 及客户端工具名引用，架构拓扑保持不变。 -->
<!-- sync-note 2026-12-13: 将新增 9 份多用户/共享测试登记至 `scripts/select_ci_pytest_shard.py`（304 → 313）并补齐 `scripts/ci_scope.py` 映射；同步定义 `tokens.css` 的 `--font-sans` 令牌与 `calendar_sources.py` 架构归属。 -->
<!-- sync-note 2026-12-13-track-c-p1: Track C Phase C1 升级 `app/research_web/llm_wiki/`（新增 `graph_schema.py`、`graph_vault.py`、`wiki_index.py`，保留 `vault.py` V1 兼容）为 2 层浅目录/稳定 `node_id`/双区 Era+Snapshot/1-Hop+周度单向 DAG/`wiki_index.sqlite` 双轨索引内核；升级 `app/research_web/research_skills/`（扩展 `kb_classify.py` 至 31 申万一级与 1-Hop 路由，新增本地零云端 `mineru_pdf_intake.py` 与跨平台 `meeting_minutes_intake.py`）；新增 `research_engine/knowledge/pdf_batch_intake.py` 离线 L0 批量转档与去重索引流水线；配套单测为 `tests/research_web/test_research_wiki_v2.py` 与 `tests/unit/test_pdf_batch_intake.py`。 -->

<!-- sync-note 2026-12-21-reports-studio: 新增 `agent_executors.py`、`document_preview.py`、`ReportNavShell.tsx`、`ReportExternalAgentsModal.tsx` 及对应回归 `test_report_external_agents_and_preview.py`（已登记分片 324 -> 325）。 -->
