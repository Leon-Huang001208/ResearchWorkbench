# 2026-12-14 V3-A 商业数仓全市场回补、债券日线链与离线量化环境升级验收报告

**状态**：Final（已完成 Gate 2 复核缺陷修复、全部 9 个变更 Python 文件格式/静态检查与全套离线门禁验证）
Product-Progress: not-required — Track V3-A 仅涉及 `research_engine/ingest/`、`scripts/pit_lake_schedule.py`、`scripts/{select_ci_pytest_shard,ci_scope}.py`、WorkDisk 离线 `.venv`、数据湖表更新及配套离线单测/文档，未修改 `app/research_web/` 任何 Web 路由或前端 UI。

## 1. 宿主平台、任务类型与验收范围声明

- **宿主平台**：macOS（24GB Mac mini，WorkDisk APFS UUID `2BC466D2-FD62-4395-86AC-45CFF653BC51`）
- **任务类型**：功能开发（Wave 1 · Track V3-A）
- **Git 分支与基线**：`feat/v3-track-a-commercial-lake`（基于 `origin/master` `5c58f83d74b2004fc5d69f7db9175bb193c18429`）
- **本平台验收范围**：macOS 原生环境开发、WorkDisk `.venv`（`lightgbm` / `scikit-learn` / `polars`）多核安装与冒烟训练、本机 `http://127.0.0.1:8088` 受管 HTTP DataHub 实盘商业数仓与中债收益率/ETF 债券全量入湖、ZSTD Parquet & DuckDB 原子导出校验、离线代码格式与既有回归验证。未触碰或重启 `8088`/`3081`/`8089` 常驻服务，未改动 `requirements/web.lock`，未写入 `~/Library/LaunchAgents/`，未绕过 OS Keychain 或打印任何凭据。
- **跨平台边界**：
  - **Windows 原生验收**：`NOT_RUN`（需独立 Windows 真机设备交接验收）
  - **Linux 原生验收**：`NOT_RUN`（通用 CI 离线单测在 `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk` 下验证，不冒充 Linux 产品交付）

## 2. 架构复核结论（Architecture Review Decisions）

<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"Registered Track V3-A offline commercial/bond lake tests in select_ci_pytest_shard.py (319->320) and ci_scope.py without changing CI workflow topology.","diagrams":[]} -->

## 3. 各子任务实盘交付与核验证据

### 3.1 `V3-A.1` WorkDisk `.venv` 量化依赖升级与离线优雅降级

- **执行命令**：`/Volumes/WorkDisk/Data/RWB/a_share_research_lake/.venv/bin/python -m pip install lightgbm scikit-learn polars`
- **安装版本**：`lightgbm==4.7.0`、`scikit-learn==1.10.0`、`polars==2.2.0`（仅安装至 WorkDisk 外置 `.venv`，`requirements/web.lock` 与 RWB 运行时环境零改动）。
- **多线程导入与训练冒烟**：`n_jobs=4` LGBMRegressor + Ridge + Polars DataFrame（2,000×12 样本）实测通过，耗时 `0.08s`（`r2_ridge=0.9774`, `r2_gbm=0.9705`）。
- **CI 离线隔离保障**：全部 `research_engine/ingest/` 模块与 `scripts/pit_lake_schedule.py` 均不依赖 `lightgbm`、`scikit-learn` 或 `polars`，在 RWB Shared Test Python 及 `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk` 下均可正常导入运行。

### 3.2 `V3-A.2` 商业数据源全市场断点续传引擎与安全契约

- **实现与修改文件**：
  - [`research_engine/ingest/backfill_commercial_full_market.py`](../../research_engine/ingest/backfill_commercial_full_market.py)（新增）
  - [`research_engine/ingest/rwb_commercial_adapter.py`](../../research_engine/ingest/rwb_commercial_adapter.py)（修复 HTTP 退避重试、`gsdatabase` `style`/`industry` 字段解析、`tinysoft` 窗口由 90 天收严至 55 天 `<60` 合同上限）
  - [`research_engine/ingest/lake_store.py`](../../research_engine/ingest/lake_store.py)（在 `knowledge.sqlite3` 新增 `quant_paper_catalog` 表结构）
- **Fail-Closed 安全实测**：
  - 未设置 `RWB_DATAHUB_HTTP_URL` 与 `RWB_HARNESS_PAT` 执行 `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk $PY -m research_engine.ingest.backfill_commercial_full_market --domains mysql`：严格返回退出码 `2`、`status="MANUAL_REQUIRED"`、`keychain_bypass_forbidden=True`、`reason="RWB_HARNESS_PAT_NOT_SET"`，不探测 OS Keychain。
- **实盘接入结果（`RWB_DATAHUB_HTTP_URL=http://127.0.0.1:8088`，`2026-12-14 02:02~02:30 CST`）**：
  - **华源 MySQL（`mysql`）**：
    - `quant_paper_catalog`（`knowledge.sqlite3`）与 `doc_metadata_index`（`research.sqlite3`）：落库 **`4,894` 篇**金工论文元数据（超过 4,190 篇目标基准，覆盖 `2007-01-01 ~ 2026-05-19`，含 `concepts` 关联）；
    - `cne6_risk_daily`（Barra CNE6 日频因子收益）：`50 -> 144,704` 行（覆盖 **`2015-01-05 ~ 2026-12-10`** 全部年份、`51` 个因子、`359` 个已完成断点）；
    - `quant_factor_catalog`：`12 -> 500` 项（含全部 `488` 个华源因子 + 保留 Track D 原 `12` 项已审因子）；
    - `quant_factor_values`：`121,261 -> 151,261` 行，覆盖 `5,428 / 5,584` 股（`97.21%`）。
  - **国盛金工（`gsdatabase`）**：
    - `rotation_signals_daily`：`45 -> 1,154` 行（覆盖 `123` 个风格/中信一级/ETF 实体，`2026-06-18 ~ 2026-12-11`）；受国盛 OpenAPI 上游单次 18 秒超时限制，部分更早 30 天分段返回 `504 data_query_deadline`，已保存已完成断点，支持后续续传补齐。
  - **知丘（`zhiqiu_reports`）**：
    - 实测期间为北京时间 `02:24 CST`，处于知丘拟人作息静默窗口（`22:30–07:30 Asia/Shanghai`），`8088` 服务端返回 `ProviderError: quiet_hours`（HTTP 500）。引擎按设计识别为 **`QUIET_HOURS_DEFERRED`** 并在 `sync_gaps` / `sync_watermarks` 登记待日间/17:30 续传，未覆盖或伪报数据（当前 `consensus_pit` 保持 `72` 行 / `9` 股）。
  - **天软（`tinysoft`）**：
    - 严格按 `<=55` 天分段（`<60` 天契约）向全市场 5,584 股广度优先回补 `margin_trading`，240 秒窗口内完成 `120` 只标的最新边界窗口（`w_end == cutoff`）无错落库，`flow_margin_pit` 两融子集由 `373 -> 4,256` 行（全表含龙虎榜总计 `208,391` 行）。因该次 240 秒广度优先采样仅触及当前活跃边界窗口（`w_end == cutoff`），`sync_tinysoft_margin_full_market` 按设计不将活跃边界写入 `sync_checkpoints`（仅 `w_end < cutoff` 的已封闭历史窗口才写入 `status='completed'`，故实盘库中 `tinysoft:flow_margin_pit` 当前已完成断点为 `0`），以确保下次增量/续传可继续刷新活跃边界并向历史窗口断点推进。
- **结构化覆盖率与历史起点审计**：
  - 产出 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/runs/v3_commercial_coverage_audit.json` 与 `.md`，对早于各商业源真实起点年份统一诚实标注 **`证据缺失`**。

### 3.3 `V3-A.3` 债券与中债收益率曲线全量回补

- **实现文件**：[`research_engine/ingest/backfill_macro_industry_pit.py`](../../research_engine/ingest/backfill_macro_industry_pit.py)（新增 `sync_bond_and_yield_curve_pit()` 与 `--bond-only` CLI）
- **实测结果（耗时 `149.70s`，`errors=[]`）**：
  - 绕过上游报错的 `ext_gjresearch` `get_bond_market_data`，接入 AKShare 中债国债收益率曲线（`1Y/2Y/5Y/10Y/30Y`）、国债 ETF（`511010.SH`、`511090.SH`、`511260.SH`）、黄金 ETF（`518880.SH`）及可转债 ETF/等权指数（`511380.SH`、`JSL_CB_EQ.IDX`）；
  - `bond_daily_raw`：**`0 -> 31,475` 行**（远超 `>5,000` 行硬门槛，覆盖 `2010-01-04 ~ 2026-12-11`，其中 `gov` `26,351` 行均合法填充 `close` 与 `ytm`、`gold_etf` `3,252` 行、`convertible` `1,872` 行）；
  - `macro_series_pit`：`194,378 -> 214,237` 行（含 `CN_BOND_1Y/2Y/5Y/10Y/30Y`、`CN_BOND_10Y_2Y` 与 `CN_US_10Y_SPREAD`）。

### 3.4 `V3-A.4` Parquet/DuckDB 刷新与 `17:30 daily_post_close` 接线

- **ZSTD Parquet & DuckDB 导出**：执行 `export_lake_to_parquet_and_duckdb()` 耗时 `105.40s`，原子刷新 `41` 张表，DuckDB 校验行数与 SQLite 100% 一致（`bond_daily_raw=31,475`、`cne6_risk_daily=144,704`、`rotation_signals_daily=1,154`、`flow_margin_pit=208,391`、`quant_factor_catalog=500`、`quant_factor_values=151,261`、`doc_metadata_index=4,894`、`macro_series_pit=214,237`）。
- **每日 `17:30` 自动增量入口**：[`scripts/pit_lake_schedule.py`](../../scripts/pit_lake_schedule.py) 的 `run_daily_post_close()` 已接入 `run_daily_commercial_and_bond_incremental()`（每源独立 `try/except` 隔离与超时预算，任一商业源失败或 `quiet_hours` 不阻塞其余源及 Parquet/DuckDB 导出），并预留对 `research_engine.knowledge.p0_l2_queue.schedule_daily_p0_l2_batch` 的 `try/except ImportError` 安全钩子。

## 4. 变更文件清单、Gate 2 缺陷修复与验证结果

### 4.1 变更文件与规划文档同步

- **9 个变更 / 新增 `.py` 文件**：
  1. `research_engine/ingest/backfill_commercial_full_market.py`（新增）
  2. `research_engine/ingest/backfill_macro_industry_pit.py`（新增 `sync_bond_and_yield_curve_pit` 与 `--bond-only` / `--include-bond`）
  3. `research_engine/ingest/lake_store.py`（`knowledge.sqlite3` 新增 `quant_paper_catalog`）
  4. `research_engine/ingest/rwb_commercial_adapter.py`（HTTP 退避、字段解析、`<=55d` 窗口与容错契约）
  5. `scripts/pit_lake_schedule.py`（`run_daily_post_close` 接入源级隔离同步与 `p0_l2_queue` 安全钩子）
  6. `scripts/ci_scope.py`（注册 V3-A 测试范围映射）
  7. `scripts/select_ci_pytest_shard.py`（离线测试分片注册 `319 -> 320`）
  8. `tests/research_web/test_v3_commercial_and_bond_lake.py`（新增 13 项离线验收与回归测试）
  9. `tests/unit/test_select_ci_pytest_shard.py`（更新分片总数断言 `319 -> 320`）
- **文档与计划同步**：
  - 已随分支同步总计划文档 [`docs/plans/2026-12-14-v3-alpha-cockpit-feishu-and-commercial-lake-master-plan.md`](../plans/2026-12-14-v3-alpha-cockpit-feishu-and-commercial-lake-master-plan.md)（与主仓库字节级一致）；
  - 已更新 [`docs/DEVELOPMENT_MAP.md`](../DEVELOPMENT_MAP.md) 顶部条目与 [`docs/generated/py_file_index.md`](../generated/py_file_index.md)；
  - 已更新 [`tests/javascript/actions_quota_governance.test.mjs`](../../tests/javascript/actions_quota_governance.test.mjs) 对应分片登记期望。

### 4.2 Gate 2 复核缺陷修复记录

- **Defect 1（`akshare==1.18.94` 缺属性与异常收益率防护）**：`backfill_macro_industry_pit.py` 在 4 个 `_default_*` 抓数函数中统一改用 `getattr(ak, ..., None)`，并在 `sync_bond_and_yield_curve_pit` 四段抓取逻辑全部捕获 `AttributeError`，确保缺失 `bond_zh_us_yield_em` 时仍可继续完成中债收益率、ETF 与可转债指数入湖；同时在 `_add_gov_yield` 与各提取点校验 `math.isfinite` 及 `> 0`，杜绝 `bond_daily_raw.close` 写入 `NULL`/`NaN`/`Inf`/`<=0`。
- **Defect 2（畸形/非字典载荷防护）**：在 `rwb_commercial_adapter.py`（`probe_rwb_commercial_readiness`、全部 6 个 `_normalize_*` 函数、`sync_*`）及 `backfill_commercial_full_market.py`（全部 `_unwrap_tool_rows` 与 `sync_huayuan_quant_factors`）统一过滤非字典行、防御 `None`/`[]`/`str` 载荷，并新增 `_parse_forecast_year` 安全解析 `"2026E"` / `NaN` 等预测年份。
- **Defect 3（错误字典载荷禁止写入 `completed` 断点）**：在 `_extract_payload_error` 统一识别 `error` / `ok=False` / `data_success=False` / `status in ("error", "failed")` 错误载荷；`probe_rwb_commercial_readiness` 返回 `MANUAL_REQUIRED` 且 `authorized=False`；各商业 `sync_*` 管道将其计入 `errors` 并跳过 `sync_checkpoints` 写入，确保 `resume=True` 会重试失败窗口。
- **Defect 4 & Reviewer SHOULD-FIX（PIT 未来日期截断泄漏与研报失败标记）**：修复 `sync_huayuan_quant_papers` 与 `sync_zhiqiu_consensus_and_reports`，直接丢弃 `published_at > today` 未来日期行（不再向下钳制 `available_at` 造成 `available_at < business_date`）；同时在 `sync_zhiqiu_consensus_and_reports` 将 `search_research_reports` 的非静默窗口错误计入 `sym_ok = False`，避免研报失败的标的仍被标为完成。

### 4.3 实测验证命令清单与结果

- `ruff check` / `black --check` / `isort --check-only`（全部 9 个变更/新增 `.py` 文件）：`All checks passed` / `9 files would be left unchanged`
- `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk $PY -m pytest --confcutdir=tests/research_web tests/research_web/test_v3_commercial_and_bond_lake.py -v`：**`13 passed in 4.94s`**
- `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk $PY -m pytest --confcutdir=tests/research_web tests/research_web/test_v3_commercial_and_bond_lake.py tests/research_web/test_v2_m3_pit_backfill_and_veto.py tests/research_web/test_v2_track_d_skills_mcp_and_ops.py -v`：**`22 passed in 9.68s`**
- `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk $PY -m pytest --confcutdir=tests/unit tests/unit/test_select_ci_pytest_shard.py tests/unit/test_ci_scope.py`：**`36 passed in 1.37s`**
- `node --test tests/javascript/actions_quota_governance.test.mjs tests/javascript/documentation_governance.test.mjs`：**`38 passed`**（`fail 0`）
- `$PY scripts/generate_py_file_index.py --check`：`Verified docs/generated/py_file_index.md`（exit `0`）
- `node scripts/check_ui_tokens.mjs`：`PASS`（`sheets: 23`, `headroom: 365`）
- `node scripts/check_documentation_governance.mjs --project .`：`violations: []`（exit `0`）
- `node .agents/project-constraints.mjs --project . --base origin/master`：`violations: []`（exit `0`）
- `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk $PY scripts/pit_lake_schedule.py --tier daily_post_close --dry-run`：`exit 0`
- `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk env -u RWB_DATAHUB_HTTP_URL -u RWB_HARNESS_PAT -u RWB_HARNESS_URL $PY -m research_engine.ingest.backfill_commercial_full_market --domains mysql`：`exit 2`（`status="MANUAL_REQUIRED"`, `keychain_bypass_forbidden=True`）

### 4.4 门禁签字与未运行边界说明

- **Gate 1 / Gate 2 复核结论**：Gate 1 静态/治理门禁与 Gate 2 对抗性审查所暴露的 4 项缺陷及 2 项 SHOULD-FIX 均已完成修复并全部通过新增与既有回归测试。
- **跨平台未运行边界**：Windows 原生验收及 GitHub `windows-2022` CI 为 `NOT_RUN`（交由 Windows 真机独立验证）；Linux 原生产品验收为 `NOT_RUN`（通用 Linux 仓库门禁不冒充 Linux 产品交付）。
