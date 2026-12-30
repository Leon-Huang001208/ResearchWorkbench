# RSI Wave 2+3 研究员工作台与 M5 自动 ETF 回测结构复核（2026-12-30）

2026-12-30，macOS 在 Wave 1（PR #670）基线上集成 Wave 2+3 三轨实现（Track A 本地研报库目录/导入与 M5 PIT 湖一键 ETF 回测后端；Track B M1–M4 原文分屏、60 月覆盖矩阵与三版本复现分歧 UI；Track C M5–M7 一键自动回测、模拟驾驶舱与单因子改进 UI），并在 `ResearchRsi.tsx`/`rsi-model.ts` 完成全六阶段接线与离线文档中心同步。

## 结构决策

- **WorkDisk 本地研报只读目录与账号隔离导入**：`research_rsi/local_catalog.py` 校验固定 APFS VolumeUUID（`2BC466D2-FD62-4395-86AC-45CFF653BC51`），拒绝符号链接、目录穿越、非 PDF/`%PDF-` 与超 30 MiB 文件，通过既有 `sources.save_upload` 写入当前登录独立账号空间（保持 A10 跨账号隔离，拒绝 `local_primary`）。
- **只读 PIT 湖 M5 自动回测与 M6 边界隔离**：`research_rsi/etf_backtest_builder.py` 仅经 `WorkDiskAccountVerifier` → `app.research_web.datahub.pit_facade` 只读读取 PIT 湖 ETF 日线、净值与交易日历，按拆分安全口径识别分红并如实保留未上市/停牌/涨跌停与缺指数收益缺口；可选绑定的 `pit_lake_replay` 凭据由 `account_verifier.py` 严格限定仅用于 M5 `backtest`，M6 `event`/`reconcile` 仍强制要求 `broker_statement`。
- **React 壳层单栈六阶段工作台接线**：在 `ResearchRsi.tsx` 按阶段挂载 M2-A/M2-B/M3/M5/M6/M7 组件并保留下方 `RsiResults.tsx` 审计日志与手工表单回退，样式严格消费 `UI_STANDARDS.md` Token（0 新增裸像素/色值违规）。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 React ui_frontend 研究草稿与 RSI 工作区内新增 src/rsi/ 六阶段组件、本地研报导入弹窗与两份全 Token 合规样式表，并在 ResearchRsi.tsx/rsi-model.ts 接线；未新增顶级导航、独立状态库或第三方前端依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 research_draft_routes 下新增 4 条按账号鉴权的只读目录/导入与 M5 ETF 回测规划接口，research_rsi 内部新增 local_catalog.py 与 etf_backtest_builder.py 并复用 pit_facade 只读接口，同步 api_parameter_docs 与离线 API 手册；无新增进程、数据库或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有四路加权分片清单、权重表与 ci_scope 中登记 test_rsi_local_catalog_and_etf_backtest.py（369→370）及 research_rsi 定向范围，同步配额治理断言与文档，不改变工作流拓扑、执行器或超时。","diagrams":[]} -->
