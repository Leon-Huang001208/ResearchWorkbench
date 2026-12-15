# 第七阶段第四批 · 4B 统一金融计算与研究公共能力

本批为 macOS 架构与公共能力治理（原始第 7 问），基于 `1990d8e8` 在独立工作树实施。未新增第三方依赖、未变更 HTTP 公开接口、未变更常驻服务或数据库结构。

Product-Progress: not-required — 纯内部金融计算与代码/量纲/PIT 公共内核收敛，无用户可见界面或交互变更。

## 改造内容

在纯标准库 `core/` 下沉淀 4 个跨 Web（`app/research_web/`）与离线实证引擎（`research_engine/`）共用的无三方依赖公共模块：

1. `core/symbols.py`：统一 `normalize_a_share_symbol`、`normalize_canonical_symbol`、`normalize_pit_symbol`、`split_symbol`、`to_exchange_prefix`、`classify_a_share_board`，消除 `unified_store_adapter.py`、`pit_cockpit_routes.py`、`lake_store.py` 重复实现，并移除 `research_engine/knowledge/xhs_auditor.py` 对 `app.research_web` 的 `normalize_a_share_symbol` 跨层导入。
2. `core/performance.py`：统一 `max_drawdown`、`cagr`、`annualized_volatility`、`sharpe_ratio`、`calmar_ratio`、`summarize_price_series`、`summarize_nav_series`，收敛 `report_skills.py`、`backtest/engine.py`、`quant/factor_engine.py` 与 `ops/decay_monitor.py` 重复计算。
3. `core/units.py`：统一 `PERCENT_SCALES`、`RATIO_SCALES`、`AMOUNT_SCALES`、`disclosed_ratio`、`to_percent_by_unit_scale`、`scale_amount_decimal`，由 `core/roe_history.py` 与 `unified_store_adapter.py` 共用。
4. `core/pit_time.py`：统一 `SHANGHAI_TZ`、`shanghai_cutoff`、`validate_iso_date`、`filter_rows_as_of`，由 `core/financial_history.py`、`pit_cockpit_routes.py` 与 `unified_store_adapter.py` 共用。

## 结构复核

<!-- architecture-review {"group":"research-api","structure":"unchanged","diagrams":[],"reason":"pit_cockpit_routes 仅将代码归一化与日期校验委托至 core 纯标准库模块，路由、鉴权与数据库边界不变。"} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","diagrams":[],"reason":"unified_store_adapter 与 report_skills 仅复用 core 金融公共计算模块，不改变技能契约、存储位置或调用链。"} -->
