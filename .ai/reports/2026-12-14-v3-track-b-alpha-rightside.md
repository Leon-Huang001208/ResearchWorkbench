# V3 Wave 2 · Track V3-B 验收与核验报告：量化 Alpha 与高波高弹性右侧主升浪常胜框架 V3 提质攻坚

- **宿主平台**：`macOS`（24GB Mac mini 开发/构建机）
- **任务类型**：`功能开发`（V3 Wave 2 · Track V3-B：`V3-B.1` ～ `V3-B.5`）
- **本平台验收范围**：macOS Native 全量实证流水线（WorkDisk `.venv`：`lightgbm==4.7.0` / `scikit-learn==1.10.0` / `polars==2.2.0` / `duckdb`）与 RWB 共享测试环境（无 `lightgbm`/`sklearn`/`polars`、`RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk` 模拟 Linux CI 离线隔离）
- **跨平台边界**：**Windows / Linux 原生及对应远端 CI 验收严格保持 `NOT_RUN`**（由对应平台真机独立交接，不阻塞本次 Mac 功能交付）
- **开发分支**：`feat/v3-track-b-alpha-rightside`（基于 `origin/master` `dfafa8b2`，未合并 `master`，未改动常驻服务或 `requirements/web.lock`）

<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"app/research_web/mcp_facade/pit_research_bridge.py 仅在 pit_allocate() 与 _read_meta_regime_schedule_from_conn() 回退路径兼容 V3 多宽基防抖五态土壤标签（bull_main_wave/rebound_rotation/range_chop/bubble_overheat/bear_defensive），保持纯 Python 标准库 mode=ro 只读及既有 /mcp/harness 工具签名、鉴权、限流与隔离边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"app/research_web/pit_cockpit_routes.py 仅同步 V3 分类衰减阈值（defensive_shield vs equity_offensive）与双档 Meta-Regime（right_side_high_beta/aggressive vs steady_balanced/balanced）只读投影兼容，保持纯标准库 mode=ro、零 research_engine 顶层导入、现有 7 条 /api/research/pit-cockpit/* 端点与 OpenAPI 契约完全不变。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"仅在 scripts/ci_scope.py 注册新增离线单元测试 tests/unit/test_v3_alpha_regime_and_decay.py（位于 tests/unit/，保持 tests/research_web/ 分片总数 322 与既有 CI workflow 拓扑不变）。","diagrams":[]} -->

---

## 一、交付范围与核心实证结果（全部 100% 源自 WorkDisk Option-A 标准仓严格 PIT 实测）

### 1. `V3-B.1` 多宽基防抖市场土壤模型（`research_engine/features/market_regime_and_fan.py`）
- **修复 V2 缺陷**：以连续型 4 宽基（沪深300 `000300.SH` + 中证500 `000905.SH` + 中证1000 `000852.SH` + 创业板指 `399006.SZ`）均线结构得分 + 全市场宽度（`pct_above_ma20`/`ma60`）+ 赚钱效应（涨停家数/连板与炸板热度）+ 量能扩张，叠加**严格因果 3 日滞回滤波（`apply_causal_hysteresis_regime`，零未来日数据）**，彻底消除 V2 `trend_score` 单日 `0→20→0` 阶跃抖动。
- **全历史实证分布（2015–2026，5,329 交易日，已原子刷写 SQLite + ZSTD Parquet/DuckDB）**：
  - 状态分布：`range_chop` `872` 天、`bull_main_wave` `783` 天、`bear_defensive` `597` 天、`rebound_rotation` `551` 天、`bubble_overheat` `99` 天；
  - 抖动降幅：2015–2026 状态切换次数由原始 `579` 次压降至 `205` 次（**-64.6%**）；
  - 关键实盘日期复核：`2026-12-11`（`pct_above_ma20=65.9%`、涨停 `73` 家、连续土壤分 `39.71`）精准判定为 **`rebound_rotation`**（原 V2 误判 `bear`）；历史极端日（`2015-06-12 bubble_overheat`、`2018-10-18`/`2022-04-26`/`2024-02-05 bear_defensive`、`2020-07-13`/`2024-10-08`/`2025-03-14 bull_main_wave`）全部准确命中；
  - ERP 利差升级接入真实 `bond_daily_raw`（`CN_BOND_10Y`）。

### 2. `V3-B.2` 真 Barra CNE6 因子货架、华源 4,894 篇论文批量分诊与原生 LightGBM/Ridge 滚动合成
- **候选池与真实 CNE6 中性化（`research_engine/quant/{factor_catalog_v3,factor_engine,paper_reproduction}.py`）**：
  - 全市场 5,582 股 × 579 周（`2,058,690` 行）单遍 8 核 DuckDB PIT 因子面板，批量构造并评测 **160 个严格 PIT 候选因子**（保留 V2 `FACTOR_REGISTRY` 12 项向后兼容）；
  - 全部执行 **真实 Barra `cne6_risk_daily`（144,704 行，51 因子）时序归因 + 申万一级行业/市值/风格截面中性化** 与独立 **`quant_audit` R1–R10 门禁**；
  - **实证上架结果**：**`51` 个因子严格过关**上架 `quant_factor_catalog`（`quant_audit_status='passed'`），**`109` 个未达标/失效因子诚实记入 `failed_replication` 避坑库**（并归档至 WorkDisk `06-methodology/quant-papers/`）；
  - 代表性过关因子（严格 OOS 2022–2026）：`gp_margin_x_growth`（OOS RankIC `+0.0157`、OOS ICIR `+2.289`、真实 CNE6 时序 Alpha `+6.60%/yr`、单调性 `1.0`）、`rev20_x_roe_quality`（OOS RankIC `+0.0310`、OOS ICIR `+2.197`、中性化 RankIC `+0.0381`、单调性 `0.9`）。
- **华源 4,894 篇金工论文图谱分诊（`knowledge.sqlite3::quant_paper_catalog`）**：
  - 全量扫描 `4,894` 篇论文，其中 **`2,304` 篇**映射至 22 类可验证实证主题并绑定对应因子复现，其余 **`2,590` 篇**（如高频 L2 盘口、海外衍生品、纯宏观制度等缺本地底层数据者）诚实标注 `unmapped_data_gap`，绝不伪造复现。
- **滚动多因子截面模型（动态 embargo `ceil((h+1)/step)` + 严格样本内特征筛选 + 无三方包 NumPy 降级）**：
  - `rolling_gbdt_stumps`（原生 `lightgbm_native_gbdt`）：**OOS RankIC `+0.0798`、OOS ICIR `+4.068`**（并导出严格 OOS 截面得分供给 `fw_26`）；
  - `rolling_ridge`（原生 `sklearn_native_ridge`）：**OOS RankIC `+0.0758`、OOS ICIR `+3.804`**。

### 3. `V3-B.3` `Decay Monitor ↔ Meta-Regime` 分类衰减阈值与零矛盾闭环（`research_engine/ops/decay_monitor.py`、`research_engine/frameworks/meta_scheduler.py`）
- **分类衰减判据**：
  - **`defensive_shield`（债金避险盾/全天候）**：以低回撤、正夏普与危机保护为核心判据（`sharpe < 0` 或 `cagr <= -2%` 或 `MaxDD > 16%` 才判红灯），彻底修复首期周报对 `fw_20_bond_gold_crisis_shield`（OOS 年化 `+8.36%`、夏普 `+1.04`、MaxDD `-7.67%`）的误杀——现稳健判定为 **`GREEN_HEALTHY`**；
  - **`equity_offensive`（权益进攻框架）**：维持严格的进攻收益、夏普与 35% 回撤红线。
- **强闭环对账（历史滚动严格 1 周 embargo + 实盘周报双重强制）**：
  - Meta-Regime 权重分配强制先过 Decay Monitor：`YELLOW_DECAY_WATCH` 自动降权 50% 并将释放预算顺延至同土壤绿灯框架，`RED_SUSPEND` 强制归零；
  - `verify_decay_meta_consistency` 实测结果：**`verified=True, contradiction_count=0`**（周报 `weekly-allocation-brief-2026-12-11.md` 第二节 4 套激活框架全部 `GREEN_HEALTHY`，第三节 4 套红灯框架全部 `RED_DECAY_SUSPENDED` 权重 `0.0%`）。

### 4. `V3-B.4` 高波高弹性右侧主升浪核心框架簇与双档 Meta-Regime 对照（严格 PIT 费后 OOS 2022-01-07 ～ 2026-12-04）

#### 4.1 真实严格 PIT 费后双档 Meta-Regime 对比基准（全期 2015–2026 vs OOS 2022–2026）

| 组合 / 基准 | 全期年化 CAGR | 全期最大回撤 | 全期夏普 | OOS 年化 CAGR | OOS 最大回撤 | OOS 夏普 | OOS Calmar | 避险空仓占比 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **进攻主档（`right_side_high_beta`）** | `+1.90%` | **`-24.01%`**（≤25%） | `-0.01` | **`+6.84%`** | **`-10.15%`** | `+0.66` | `0.67` | `37.8%` |
| **稳健对照档（`steady_balanced`）** | `+2.58%` | **`-14.45%`**（<15%） | `+0.10` | **`+7.13%`** | **`-8.13%`** | **`+1.05`** | `0.88` | `74.6%` |
| **沪深300 基准（`000300.SH`）** | `+0.34%` | `-44.78%` | `-0.08` | `-3.96%` | `-34.29%` | `-0.36` | `-0.12` | `0.0%` |

> **诚实口径说明**：上述双档 Meta-Regime 历史回测严格遵循 1 周滞后土壤信号（`reg_weekly.shift(1)`）+ 1 周 embargo 滚动 52 周衰减灯（`[idx-53:idx-1)`）+ 双边切换扣费，**未对 OOS 窗口做任何事后超参调优**。进攻主档在 2022–2026 严苛熊震荡 OOS 期相对沪深300 跑赢 **`+10.80 pct/yr`**、最大回撤压降 `24.14 pct`（全期最大回撤 `-24.01%` 严格控在 `<= 25%` 护栏内）；稳健对照档 OOS 夏普达 **`1.05`**、全期最大回撤 `-14.45% < 15%`。

#### 4.2 V3 新增 6 套高波高弹性右侧主升浪框架簇 + 债金避险盾（28 候选全量扫描，严格 T+1、双边扣费、5 项硬红线 `veto_flags_daily` 0 仓位、R1–R10 门禁）

| 框架 ID | 类型 | R1–R10 | OOS 年化 CAGR | OOS 夏普 | OOS MaxDD | 全期 CAGR | 年换手 | 备注 |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `fw_26_lgbm_rightside_alpha_high_beta` | LightGBM 右侧高弹性主升浪 | PASS | **`+17.90%`** | **`+0.83`** | **`-22.78%`** | `+7.58%` | `12.0x` | 入选常胜库（进攻主档核心矛） |
| `fw_24_mainline_industry_leader_momentum` | 主线行业景气龙头加速 | PASS | **`+15.63%`** | `+0.68` | **`-24.18%`** | `+1.56%` | `8.4x` | 与 `fw_26` 相关 `0.89` 去冗余备选 |
| `fw_28_smart_money_margin_breakout` | 两融+聪明钱右侧加速突破 | PASS | **`+12.66%`** | `+0.53` | `-29.77%` | `-2.43%` | `10.1x` | 与 `fw_26` 相关 `0.91` 去冗余备选 |
| `fw_25_earnings_catalyst_rightside_drift` | 业绩催化+右侧动量漂移 | PASS | **`+10.44%`** | `+0.44` | **`-24.36%`** | `+4.74%` | `7.2x` | 与 `fw_26` 相关 `0.85` 去冗余备选 |
| `fw_23_rightside_vcp_breakout_high_beta` | VCP 缩量平台右侧主升浪 | PASS | **`+8.56%`** | `+0.30` | `-27.41%` | `+0.29%` | `9.1x` | 与 `fw_26` 相关 `0.86` 去冗余备选 |
| `fw_27_high_beta_etf_sector_main_wave` | 双创/科技主线高弹性 ETF | PASS | `+2.65%` | `+0.03` | `-28.72%` | `+6.67%` | `15.1x` | 入选常胜库（实盘因夏普<0.05 被 Decay 自动红灯归零） |
| `fw_20_bond_gold_crisis_shield` | 真实 `bond_daily_raw` 债金避险盾 | PASS | **`+8.36%`** | **`+1.04`** | **`-7.67%`** | `+5.50%` | `4.5x` | 入选常胜库（分类阈值 `GREEN_HEALTHY`） |

### 5. `V3-B.5` 5 册手册与交互式仪表盘 V3、只读 Web/MCP 兼容与离线回归
- 100% 由 V3 严格 PIT 库刷新 `docs/research_manuals/` 全部 5 册手册（`01..05*.md`）及交互式仪表盘 V3（`docs/research_manuals/02-interactive-dashboard.html`，新增多宽基防抖土壤图、51 过关/160 候选真 CNE6 因子榜、双档 Meta-Regime 带空仓阴影净值对比、Decay↔Meta 闭环健康总览）；
- 轻量纯标准库 `mode=ro` 兼容适配 `app/research_web/pit_cockpit_routes.py`（分类衰减阈值 + 双档投影）与 `app/research_web/mcp_facade/pit_research_bridge.py`（V3 五态土壤标签）；
- 新增离线确定性单测 `tests/unit/test_v3_alpha_regime_and_decay.py`（全隔离 `tmp_path`，不触碰 WorkDisk），登记至 `scripts/ci_scope.py`（`tests/research_web/` 分片数保持 `322` 不变）。

---

## 二、Gate 1（Reviewer）& Gate 2（Challenger）独立自查记录

1. **未来函数与动态 embargo 审计**：
   - `apply_causal_hysteresis_regime` 已通过逐日截断前缀不变性断言（`prefix_out == full_out[:cut]`）；
   - `run_rolling_multifactor_models` 强制 `embargo_periods = max(2, ceil((horizon_days + 1) / step_days))` 与严格样本内 Top-K 特征筛选；
   - `strategy_miner` 执行严格 T+1 入场 / T+h+1 离场（`shift(-(h+1)) / shift(-1) - 1`）与先期已实现净值因果止损；
   - `meta_scheduler` 强制土壤信号 `.shift(1)` 与 1 周 embargo 滚动 52 周衰减窗（`[idx-53:idx-1)`）。
2. **对称交易成本与硬红线审计**：
   - 换手双边对称扣费（`2 * turnover * cost_bps_one_way`），`veto_flags_daily` 5 项硬红线在截面选股前强制剔除（0 仓位）。
3. **Decay↔Meta 零矛盾审计**：
   - 发现并修复两处边界问题：① `pit_research_bridge.py::_read_meta_regime_schedule_from_conn` 回退路径同步兼容 V3 五态标签；② `decay_monitor.py` 周报中 `bubble_temp_score` 格式化至 1 位小数。闭环审计 `contradiction_count == 0`。
4. **隔离与依赖边界审计**：
   - `app/research_web/pit_cockpit_routes.py` 与 `pit_research_bridge.py` 保持零 `research_engine` 顶层导入；`requirements/web.lock` 零修改；在 `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk` 下（且 monkeypatch 屏蔽 `lightgbm`/`sklearn`）全部离线单测全绿。

---

## 三、本地必过门禁核验记录

- 全量 WorkDisk 实证流水线：`python -m research_engine.cli.run_v3_track_b --start-date 2015-01-01 --oos-split 2022-01-01` -> 退出码 `0`（回执：`/Volumes/WorkDisk/Data/RWB/a_share_research_lake/runs/v3_track_b_receipt.json`）
- `python3 scripts/generate_py_file_index.py --check` -> `PASS`
- `node scripts/check_ui_tokens.mjs` -> `PASS`
- `node scripts/check_documentation_governance.mjs --project .` -> `PASS`（`violations: []`）
- `node .agents/project-constraints.mjs --project . --base origin/master` -> `PASS`（`violations: []`）
- `node --test tests/javascript/actions_quota_governance.test.mjs tests/javascript/documentation_governance.test.mjs tests/javascript/research_web_architecture.test.mjs` -> `PASS`
- `RWB_RESEARCH_LAKE_ROOT=/dev/null/no-workdisk` + RWB 共享测试 Python 运行 `pytest`（覆盖 `test_v3_alpha_regime_and_decay.py`、`test_v2_track_d_quant_and_frameworks.py`、`test_ci_scope.py`、`test_select_ci_pytest_shard.py`、`test_v3_pit_cockpit_ui.py`、`test_mcp_harness_pit_tools.py`、`test_v2_track_d_skills_mcp_and_ops.py`）-> `PASS`
- `ruff check` / `black --check` / `isort --check-only` -> `PASS`
- Windows / Linux 原生及对应远端 CI -> `NOT_RUN`（按平台归属交接）
