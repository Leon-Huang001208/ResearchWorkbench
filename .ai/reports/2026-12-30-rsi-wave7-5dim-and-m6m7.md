# RSI Wave 7 全五维度 WorkDisk 入湖、权重精度修复与 M6/M7 极简视觉升级复核（2026-12-30）

2026-12-30，macOS 集成 RSI Wave 7 双轨交付：Track A 修复 N 维策略模板目标仓位小数精度并新增全 5/5 维度广发红利 9 字段只读 WorkDisk 入湖 CLI（`strategy_templates.py`、`etf_backtest_builder.py`、`scripts/rsi_monthly_ingest.py`、`tests/research_web/test_rsi_gf_full_5dim_ingest.py`）；Track B 将 M6「模拟运行」驾驶舱与 M7「持续复盘改进」卡升级至 V3 无胶囊极简机构级视觉（`RsiSimulationCockpit.tsx`、`RsiImprovementCard.tsx`、`rsi-m6m7-editorial.css`、`tests/javascript/research_web_rsi_wave7_m6m7_ui.test.mjs`），并完成真实广发 2026-11-06 研报全 5/5 维度 + `510880.SH` ETF 端到端实跑与 4 屏视觉核验。

## 结构决策

- **不削弱账本护栏的 6 位小数权重确定性量化**：保持 `ledger.py` 8 位小数护栏零改动，在 `strategy_templates.py`（`_quantize_weight`）与 `etf_backtest_builder.py`（`_quantize_signal_target`）对 `[0, 1]` 合法目标仓位执行 6 位小数确定性量化（精确保留 `0.0/0.1/0.2/0.4/0.5/0.6/0.8/1.0`），彻底解决 3 维等权（`1/3`、`2/3`）触发账本 8 位小数拒绝的问题，同时保持越界/非法值的 fail-closed 拒绝。
- **全 5/5 维度 9 字段 WorkDisk 只读入湖与零前瞻血缘**：`scripts/rsi_monthly_ingest.py` 新增 `ingest-workdisk-gf-full` 子命令，严格校验 WorkDisk APFS UUID（`2BC466D2-FD62-4395-86AC-45CFF653BC51`）、按日频 OHLCV 严格计算月末 14 日 MFI（跳过未收盘月）、支持可选 `fund_history.csv` 早期回填并落盘诚实 `historical_vintage` / `official_vintage_archive` 血缘，不伪造 `ingested_at` 或事后前瞻。
- **M6/M7 V3 极简视觉收口与 CI 分片对齐**：新增独立样式表 `rsi-m6m7-editorial.css`，零新增裸 `px`/色值、零装饰圆点、零内联 `<svg>`，保留全部 `data-rsi-m6-*` / `data-rsi-m7-*` 测试契约；同步登记 `test_rsi_gf_full_5dim_ingest.py`（`374 → 375`）与 `scripts/rsi_monthly_ingest.py` 精确 CI 范围。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"沿用既有 RSI M6/M7 前端组件挂载点与壳层路由，新增纯 Token 样式表 rsi-m6m7-editorial.css，未新增顶层路由、第三方依赖或外部状态库。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 strategy_templates.py、etf_backtest_builder.py 与 scripts/rsi_monthly_ingest.py 内补齐 6 位小数权重确定性量化与全五维度 9 字段只读 WorkDisk 入湖子命令，保持 ledger.py 8 位小数护栏与全部 HTTP 路由不变。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有四路加权分片清单、权重表与 ci_scope.py 中登记 test_rsi_gf_full_5dim_ingest.py（374→375）及 scripts/rsi_monthly_ingest.py 精确范围，同步单测与配额治理断言，不改变工作流拓扑、执行器或超时。","diagrams":[]} -->
