# RSI Wave 9 结构复核与验收报告：M5 多标的横向对比、日频技术指标入湖与 M2 高速分诊（2026-12-31）

## 交付范围与平台声明

- **宿主平台**：macOS（Mac mini 24GB），任务类型：功能开发与 macOS 本平台验收（不冒充 Windows/Linux 实机或跨平台 CI）。
- **分支与合并基线**：`feat/rsi-wave9-m5-tech-m2`（基线 `origin/master` `426124069`）。
- **三路无重叠合流 + 集成联调修复**：
  1. **Track 1（M5 多标的横向对比 + 四视图净值图表）**：
     - `app/research_web/research_rsi/etf_backtest_builder.py` + `app/research_web/research_draft_routes.py`：新增严格只读 `compare_etf_vehicles` 与 `POST /api/research/research-drafts/{draft_id}/rsi/backtest/compare`（`bind_pit_replay_receipt=False`，不写账本/草稿/回执；严格校验 1–5 只去重标的，单标缺失或未上市时诚实返回 `eligible=false` 与错误原因，输出累计收益、年化 CAGR（跨度≥30天）、最大回撤、夏普 `rf=0`、跟踪偏差、税费、分红、交易/受限次数与 `best_symbol`）。
     - `app/research_web/ui_frontend/src/rsi/RsiBacktestPanel.tsx` + `styles/rsi-workbench-m5m7.css`：`buildBacktestEquityChartSpec` 升级为 4 项纯文字底线视图（`归一化净值` / `相对超额` / `回撤水下图` / `账户净值 (CNY)`，无基准时诚实回退 `个人账户 / ETF载体`，水下回撤严格 `<=0%` 并带 `0%` 水位线）；新增无框「多标的横向对比」区支持 1–5 只 ETF 切换、横向对比与一键「切换该标的」回填。
  2. **Track 2（纯标准库日频技术指标引擎 + 全量 12 字段 WorkDisk 入湖）**：
     - `app/research_web/research_rsi/tech_indicators.py`（新增）：纯标准库（`datetime`/`math` + `core.observability.get_logger`，零 `pit_lake`/`market_store`/`research_engine` 导入），实现严格零前视因果计算 `compute_mfi14_by_day`（与旧实现逐位一致）、Wilder 平滑 `compute_rsi14_by_day`、SMA 起步 EMA12/26/9 `compute_macd_hist_by_day` 与 `(SMA20/SMA60)-1.0` `compute_ma_spread_by_day`，非法周期或非有限值严格失败关闭。
     - `scripts/rsi_monthly_ingest.py`：`ingest-workdisk-gf-full` 从 9 字段扩展至全量 12 字段（`+rsi_14`/`+macd_hist`/`+ma_spread`，严格月末采样）；新增 `ingest-workdisk-hsscsoy-full`（`HSSCSOY` 全量 12 字段、APFS VolumeUUID `2BC466D2-FD62-4395-86AC-45CFF653BC51` 只读校验、诚实 `historical_vintage` 血缘与 TRI 收益/波动率）。
  3. **Track 3（M2-A 高速键盘分诊与本页批确认 + M2-B 12 字段中文标签与模板适配条）**：
     - `app/research_web/ui_frontend/src/rsi/RsiEvidenceWorkbench.tsx` + `styles/rsi-evidence-polish.css`：导出 `filterEvidenceItems` 与 `resolveEvidenceShortcutAction`（自动屏蔽输入框、`contentEditable`、IME 与修饰键，运行时并屏蔽 `dialog[open]`）；新增细线关键词检索、纯文字 `仅看本页 (N)`、顺序批量确认本页待核验（卸载/401/403 立即停止并诚实报告部分失败）与 `J/K`/`C`/`[/]`/`Esc` 键盘分诊。
     - `app/research_web/ui_frontend/src/rsi/RsiCoverageMatrix.tsx`：补全 `rsi_14`/`macd_hist`/`ma_spread` 中文覆盖标签，导出 `summarizeTemplateReadiness`，并在 `.rsi-coverage-readiness` 内渲染无框语义色「模板适配：广发五维度 · 技术指标 · 基准收益」状态条。
  4. **集成期联调修复与旧测试对齐**：
     - `app/research_web/ui_frontend/src/ResearchRsi.tsx`：实屏 E2E 发现 `dispatchCommand` 在顺序批量确认同一页多条证据时使用旧闭包 `snapshot.revision` 触发 `409 revision_conflict`；引入 `revisionRef` 随每次请求成功立即推进版本号，实测本页多条顺序批确认 100% 零冲突通过。
     - `tests/javascript/research_web_rsi_wave6_backtest_ui.test.mjs`：将 2 处旧版双视图净值图断言对齐至 Wave 9 四视图图表契约。

## 元数据与治理同步

- CI 分片与范围登记：`scripts/select_ci_pytest_shard.py`、`scripts/ci_pytest_weights.json`、`scripts/ci_scope.py`（`rsi_monthly_ingest.py` 补入 `test_rsi_tech_indicators_ingest.py`）、`tests/unit/test_select_ci_pytest_shard.py`、`tests/javascript/actions_quota_governance.test.mjs` 与 `docs/actions-budget.md`（全量模块 `378 → 380`，不改工作流拓扑或时限）。
- API 文档与索引：`docs/architecture/research-web/architecture-map.json`、`docs/architecture/research-web/04-api.md`、`docs/manual/*`（`868 → 869` 接口、`956 → 957` 参数）、`docs/generated/py_file_index.md`、`docs/research-rsi.md`、`docs/research-web-ui.md`、`docs/DEVELOPMENT_MAP.md`、`docs/architecture/research-web/readme-review.json`。

## 实跑验证证据（隔离端口 `127.0.0.1:18188`，已关停并清理 `/private/tmp/rwb-wave9-e2e-home`）

- **真实 WorkDisk 全量 12 字段入湖（APFS UUID `2BC466D2-FD62-4395-86AC-45CFF653BC51` 只读核验）**：
  - `H00922.CSI`（`ingest-workdisk-gf-full`，`2014-01 ~ 2026-11`）：`cpi_yoy`=154、`cgb_1y_ytm`=155、`pb`=155、`dividend_fund_aum`=155、`dividend_fund_share`=155、`volatility`=152、`market_return`=154、`mfi_14`=155、`rsi_14`=155、`macd_hist`=154、`ma_spread`=152、`index_return`=154。
- **M2-A 实屏键盘分诊与顺序批量确认**：关键词筛选 `MFI-14`（`3 → 1`）、`仅看本页`（`2` 项）、`J` 聚焦并点击「批量确认本页待核验 (2)」，两条证据无冲突顺序确认完成。
- **M2-B 覆盖矩阵与模板适配条（`H00922.CSI` 8 字段 × 60 期 = `480/480` 100.0%）**：实屏呈现 `MFI(14) 资金流量`、`RSI(14) 相对强弱`、`MACD 柱状线`、`均线偏离 MA20/60`、`指数月收益` 等中文标签与无框模板适配条 `模板适配：广发五维度 4/8 · 技术指标 4/4 · 基准收益 已入库`。
- **M5 真实 WorkDisk PIT 湖多标的横向对比（`gf_five_dim_dividend` 60 月原版批准策略，初始本金 `100,000 CNY`，`fee=1bps / slippage=2bps` API 实测，`benchmark=+35.16%`，`theory=+26.42%`，`best_symbol=512890.SH`）**：
  - `510880.SH`（红利ETF华泰柏瑞）：累计 `+20.47%` · CAGR `+3.80%` · 最大回撤 `-9.22%` · 夏普 `0.49` · 跟踪偏差 `-5.95%` · 交易 `37 / 0` 受限。
  - `515080.SH`（中证红利ETF招商）：累计 `+27.40%` · CAGR `+4.97%` · 最大回撤 `-9.02%` · 夏普 `0.56` · 跟踪偏差 `+0.97%` · 分红 `18,192.50` · 交易 `50 / 0` 受限。
  - `512890.SH`（红利低波ETF华泰柏瑞，最优）：累计 `+51.77%` · CAGR `+8.72%` · 最大回撤 `-8.96%` · 夏普 `0.82` · 跟踪偏差 `+25.34%` · 交易 `46 / 0` 受限。
  - 页面默认执行口径（`3bps / 5bps`）下 `1440×960@2x` 实屏渲染「相对超额」图表与三标的对比表（`+20.19%` / `+26.97%` / `+51.26% 最优`），`pageErrors=0`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"沿用既有 ResearchRsi 壳层与 M2–M7 路由，在 RsiBacktestPanel/rsi-workbench-m5m7.css 新增四视图净值图表与无框多标的横向对比区，在 RsiEvidenceWorkbench/RsiCoverageMatrix/rsi-evidence-polish.css 新增高速分诊工具栏、键盘快捷键、技术指标中文标签与模板适配条，在 ResearchRsi.tsx 使用 revisionRef 保证顺序批确认版本号单调推进，未新增顶层路由、第三方依赖或外部状态库。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 research_draft_routes.py 挂接 1 条严格只读的 POST /{draft_id}/rsi/backtest/compare 接口并同步 architecture-map.json、04-api.md 与文档中心（868→869 接口）；新增纯标准库 research_rsi/tech_indicators.py 与 scripts/rsi_monthly_ingest.py 12 字段只读 WorkDisk 入湖支持，保持端口、安装流程与 ledger.py 8 位小数护栏不变。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有四路加权分片清单、权重表与精确范围中登记 Wave 9 两项离线测试（test_rsi_m5_multi_etf.py、test_rsi_tech_indicators_ingest.py，全量模块 378→380），同步 actions_quota_governance.test.mjs、test_select_ci_pytest_shard.py 与 docs/actions-budget.md，不改变工作流拓扑、执行器或超时。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"documentation_center.py --sync 仅同步了只读文档中心元数据，未变更 DataHub 数据源、提供方契约、月度存储 Schema 或工具集（保持 10 域 48 工具）。","diagrams":[]} -->
