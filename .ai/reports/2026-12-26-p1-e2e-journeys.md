# Phase P1 Production E2E Journeys（R9 / R32 / R33 / R34）

本批完成 Phase P1 收官阶段全生产接线跨模块 E2E 旅程回归（基于最新 `origin/master` `37f525344`）：

1. **全链路生产接线 E2E 套件**：新增 `tests/research_web/test_p1_production_e2e_journeys.py`，零网络、固定确定性时钟覆盖 6 条核心旅程：
   - **R32 Journey 1**：Watchlist → `watchlist_pit` 历史快照冻结 → 报告草稿引用绑定 → 读/导出撤权阻断且原定稿不损；
   - **R32 Journey 2**：Discovery → Logic → Review (`chain32` 单调 `check_seq` 1→2→3) → DataHub 正式工具门面（零直连旁路）与不可变来源血缘；
   - **R32 Journey 3**：`strategy_experiment_access` 租户 RBAC + `analytics_routes` → 默认 `ProductionDailyReadinessHost` 调度 → 交付全生命周期只读端点（`presend-verify`/`tracking`/`correction-plan`/`notifications/summary` 全部 `dispatched=False`）→ 更正分析与另建修订版；
   - **R33 周五 17:55 团队交接**：`create_gateway` `/api/server/team-handoff/*` 盘点与私人笔记剔除 + `ProductionHandoffAuthority` + `delivery_plans` R33.3 团队审批延续（个人/遗留/任一条件变更/撤权强制重审）+ 三目标（成功只读 / 明确失败并发重试唯一 / 未知只读回执核实且进程重启零重复发送）；
   - **R34 08:29 / 09:15 更正窗**：默认 `ProductionCorrectionHost`（`CorrectionRegistry` + `analytics_impact.citation_lineage` + `KnowledgeCitationChecker` + `CorrectionWindows` + `ReportAuthority`）覆盖 08:25 毛利率 31%→13% 直接/衍生/缺链暂停与受控链接封存、08:29 排除影响自动恢复、排版轻微更正提示可读、09:15 超窗无宽限转人工、重复事件与重启零增发；
   - **R9 贵州茅台（`600519.SH`）5 年日线双入口一致**：隔离仓写入完整 5 年（2021-01-04 至 2025-12-31，1,303 交易日）日线，验证 HTTP 资产页观察 API 与正式 DataHub 工具 `get_stock_kline` 在行数、日期区间、逐日 OHLCV、复权口径与 `recorded_facts` 血缘上逐项一致，且指定未配置源时不静默替代。
2. **生产集成缺陷修复**：修复 `app/research_web/datahub/research_warehouse.py::ResearchWarehouse.prepare` 先以 `(end - start).days > 1464` 提前返回导致已完整入仓的多年交易日历（如 R9 5 年日线）无法命中本地仓的问题；改为先读取 `_stored_calendar`，仅对在线 `akshare` 交易日历回退保留 `<= 1464` 天限制。
3. **CI 分片与治理登记**：在 `scripts/select_ci_pytest_shard.py`、`scripts/ci_pytest_weights.json`、`scripts/ci_scope.py`、`tests/unit/test_select_ci_pytest_shard.py`、`tests/javascript/actions_quota_governance.test.mjs` 完成 359→360 同步登记。

<!-- architecture-review {"group": "datahub", "structure": "unchanged", "reason": "app/research_web/datahub/research_warehouse.py 仅调整 ResearchWarehouse.prepare 中已存日历读取与在线 akshare 1464 天上限校验的先后顺序，不新增存储表、外部连接或运行节点。", "diagrams": []} -->
<!-- architecture-review {"group": "verification-workflow", "structure": "unchanged", "reason": "scripts/select_ci_pytest_shard.py、scripts/ci_pytest_weights.json 与 scripts/ci_scope.py 仅按既有 LPT 四分片与 AST 覆盖治理规则登记 1 个新增 E2E 测试模块（359→360），未修改工作流结构或运行环境。", "diagrams": []} -->
