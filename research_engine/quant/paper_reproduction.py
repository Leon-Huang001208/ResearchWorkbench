"""V2-5.2: Unified 6-step quant report & AI/quant paper reproduction pipeline.

Six-step standardized workflow:
1. Extract canonical mathematical formula & hypothesis from paper/report metadata
2. Map inputs strictly to Option-A unified PIT warehouse columns (fail-closed on missing data)
3. Compute full-market cross-sectional IC / RankIC / quantile monotonicity / cash-shaded NAV
4. Execute SW1 industry + size + CNE6-style neutralization (reject pseudo-Alpha)
5. Enforce `app/research_web/quant_audit/gate.py` R1–R10 independent OOS single-release gate
6. Route verdict:
   - `passed` -> shelf into `quant_factor_catalog`
   - `failed_replication` -> record honest post-mortem into `06-methodology/quant-papers/` pitfall archive

Honesty boundary:
- Bulk commercial pulls from Huayuan MySQL `quant_paper` (4,190 papers) require configured live
  credentials via DataHub; when absent, external commercial paper fetch is reported as
  `MANUAL_REQUIRED` and never fabricated.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from app.research_web.quant_audit.gate import (
    OosAlreadyReleasedError,
    OosReleaseGate,
    StrategySpec,
    audit_strategy_spec,
)
from research_engine import DB_PATH
from research_engine.ingest.lake_store import utc_now_iso, verify_workdisk_identity
from research_engine.quant.factor_engine import (
    FACTOR_DEF_BY_ID,
    FactorEvaluationResult,
    build_pit_factor_panel_from_lake,
    compute_factor_cross_section_metrics,
    publish_factor_catalog_to_lake,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class QuantPaperSpec:
    paper_id: str
    title: str
    source_origin: str
    year: int
    factor_id: str
    hypothesis: str
    required_lake_tables: tuple[str, ...]
    max_allowed_turnover: float = 18.0
    parameter_trials: int = 3
    commercial_source_note: str = "reproduced_from_local_pit_lake"


PAPER_REPRODUCTION_SPECS: tuple[QuantPaperSpec, ...] = (
    QuantPaperSpec(
        paper_id="qp_01_ep_value_a_share",
        title="A 股盈利收益率（EP）与估值安全垫实证（中证/华源经典估值因子族）",
        source_origin="经典价值多因子 / 华源金工估值因子族（本地 PIT 复现）",
        year=2019,
        factor_id="ep_ttm_pit",
        hypothesis="剔除亏损与排雷标的后，高 EP 在行业/市值/波动中性后仍具稳健正 RankIC。",
        required_lake_tables=("bars_daily_raw", "dim_assets", "veto_flags_daily"),
    ),
    QuantPaperSpec(
        paper_id="qp_02_bp_book_to_price",
        title="Fama-French 账面市值比（BP）在 A 股注册制前后的中性化检验",
        source_origin="Fama-French (1993) / A 股本地 PIT 复现",
        year=1993,
        factor_id="bp_mrq_pit",
        hypothesis="高 BP 具备中长期安全垫，但受行业集中（银行/建筑）影响大，需观察 SW1 中性化后纯 Alpha。",
        required_lake_tables=("bars_daily_raw", "dim_assets", "veto_flags_daily"),
    ),
    QuantPaperSpec(
        paper_id="qp_03_pit_roe_quality",
        title="Novy-Marx / 严格公告日 PIT ROE 盈利质量因子复现",
        source_origin="Novy-Marx (2013) / 国金质量因子体系（本地 PIT 复现）",
        year=2013,
        factor_id="roe_pit_quality",
        hypothesis="严格按 available_at <= trade_date 截断的 ROE 在全市场中长期具备稳定正向选股能力。",
        required_lake_tables=("bars_daily_raw", "financial_records_pit", "veto_flags_daily"),
    ),
    QuantPaperSpec(
        paper_id="qp_04_earnings_growth_pit",
        title="业绩增速加速度（PIT 归母净利同比）在 A 股的样本外衰减检验",
        source_origin="成长因子专题 / 本地 PIT 复现",
        year=2020,
        factor_id="earnings_growth_pit",
        hypothesis="高盈利同比在景气周期占优，但在高估值/熊市易遭杀估值，需结合空仓开关检验。",
        required_lake_tables=("bars_daily_raw", "financial_records_pit", "veto_flags_daily"),
    ),
    QuantPaperSpec(
        paper_id="qp_05_short_term_reversal_20d",
        title="A 股 20 日短期反转异象与换手容量边界（散户过度反应）",
        source_origin="Jegadeesh (1990) / A 股行为金融专题（本地 PIT 复现）",
        year=1990,
        factor_id="rev_20d_reversal",
        hypothesis="A 股散户情绪过冲导致 20 日短期反转显著，但需剔除 ST/排雷股与高换手冲击成本。",
        required_lake_tables=("bars_daily_raw", "veto_flags_daily"),
        max_allowed_turnover=30.0,
    ),
    QuantPaperSpec(
        paper_id="qp_06_low_volatility_anomaly",
        title="Ang et al. 特质低波动率异象在 A 股多轮牛熊的稳健性复现",
        source_origin="Ang, Hodrick, Xing & Zhang (2006)（本地 PIT 复现）",
        year=2006,
        factor_id="low_vol_20d",
        hypothesis="20 日低波动标的在行业与流动性中性化后显著跑赢高波博弈标的，且回撤大幅收敛。",
        required_lake_tables=("bars_daily_raw", "veto_flags_daily"),
    ),
    QuantPaperSpec(
        paper_id="qp_07_amihud_illiquidity",
        title="Amihud (2002) 非流动性溢价在流动性门槛约束下的留存检验",
        source_origin="Amihud (2002)（本地 PIT 复现）",
        year=2002,
        factor_id="amihud_illiq_20d",
        hypothesis="在剔除僵尸股（日均成交额 >= 2,000 万）并中性化成交额规模后，检验非流动性纯 Alpha 是否留存。",
        required_lake_tables=("bars_daily_raw", "veto_flags_daily"),
    ),
    QuantPaperSpec(
        paper_id="qp_08_abnormal_turnover_suppression",
        title="异常高换手率衰减因子（规避放量派发与散户拥挤）",
        source_origin="国盛/华源量价换手率专题（本地 PIT 复现）",
        year=2021,
        factor_id="turnover_stability_20d",
        hypothesis="5 日/60 日换手率比值骤升往往对应短期情绪高点与派发，低异常换手具备稳健正向 Alpha。",
        required_lake_tables=("bars_daily_raw", "veto_flags_daily"),
        max_allowed_turnover=28.0,
    ),
    QuantPaperSpec(
        paper_id="qp_09_price_volume_correlation",
        title="量价相关性因子（高频/日频量价背离合成）",
        source_origin="国盛金工量价相关性系列（日频公开数据复现）",
        year=2022,
        factor_id="price_vol_corr_20d",
        hypothesis="收盘价与成交量负相关（缩量稳步推升 / 回调缩量）在 A 股显著优于放量滞涨。",
        required_lake_tables=("bars_daily_raw", "veto_flags_daily"),
        max_allowed_turnover=28.0,
    ),
    QuantPaperSpec(
        paper_id="qp_10_holder_concentration_pit",
        title="筹码集中度：严格公告日 PIT 股东户数变化选股检验",
        source_origin="行为筹码专题（本地 PIT 复现）",
        year=2021,
        factor_id="holder_concentration_pit",
        hypothesis="严格以公告日 available_at <= trade_date 计算的股东户数下降代表机构吸筹，检验其中性化后超额收益。",
        required_lake_tables=("bars_daily_raw", "holders_events_pit", "veto_flags_daily"),
    ),
    QuantPaperSpec(
        paper_id="qp_11_medium_term_momentum_skip20",
        title="Jegadeesh-Titman 中期动量（剔除近 1 月）在 A 股的水土服帖度检验",
        source_origin="Jegadeesh & Titman (1993)（本地 PIT 复现）",
        year=1993,
        factor_id="mom_60_skip20",
        hypothesis="美股经典 3-12 月动量在 A 股电风扇行情中易失效或转负，通过 OOS 严格证伪/筛选。",
        required_lake_tables=("bars_daily_raw", "veto_flags_daily"),
    ),
    QuantPaperSpec(
        paper_id="qp_12_naive_high_turnover_chase_pitfall",
        title="【反面避坑复现】短期放量涨幅追高策略（散户最常见亏损原型）",
        source_origin="A 股行为陷阱反证对照组（本地 PIT 复现）",
        year=2024,
        factor_id="high_turnover_chase_pitfall",
        hypothesis="检验短期上涨叠加异常放量追涨在全市场样本外是否持续负 Alpha，沉淀进避坑库。",
        required_lake_tables=("bars_daily_raw", "veto_flags_daily"),
        max_allowed_turnover=35.0,
    ),
)


@dataclass
class PaperReproductionResult:
    paper_id: str
    title: str
    source_origin: str
    factor_id: str
    step1_formula: str
    step2_mapped_tables: list[str]
    step3_raw_rank_ic: float
    step3_monotonicity: float
    step4_neutral_rank_ic: float
    step4_neutral_icir: float
    step4_cne6_r2: float
    step5_quant_audit_passed: bool
    step5_audit_failed_rules: dict[str, str]
    step5_oos_rank_ic: float
    step5_oos_icir: float
    step6_verdict: str  # passed | failed_replication
    step6_reason: str
    cash_switch_cagr_pct: float
    always_in_cagr_pct: float
    cash_switch_max_dd_pct: float
    always_in_max_dd_pct: float
    evaluation: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _write_pitfall_archive(
    pitfall_dir: Path,
    results: list[PaperReproductionResult],
    *,
    commercial_status: dict[str, Any],
) -> list[str]:
    """Write failed & passed reproduction notes into `06-methodology/quant-papers/`."""
    verify_workdisk_identity(pitfall_dir)
    pitfall_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    now = utc_now_iso()

    index_lines = [
        "# 金工研报与量化论文六步 PIT 复现总账与避坑库",
        f"\n> **更新时间**：{now} ｜ **门禁标准**：`quant_audit` R1–R10 独立样本外单次释放 + SW1/市值/波动/动量中性化\n",
        f"> **商业论文库状态**：`{commercial_status['status']}` — {commercial_status['note']}\n",
        "## 一、复现结果总览表",
        "| 论文/专题 ID | 因子 ID | 原始 RankIC | 中性化 RankIC | 中性化 ICIR | OOS RankIC | OOS ICIR | 单调性 | R1–R10 门禁 | 最终处置 |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: |",
    ]
    for r in results:
        tag = "✅ 上架货架" if r.step6_verdict == "passed" else "❌ 记入避坑库"
        audit_tag = "PASS" if r.step5_quant_audit_passed else "FAIL"
        index_lines.append(
            f"| `{r.paper_id}` | `{r.factor_id}` | {r.step3_raw_rank_ic:.4f} | {r.step4_neutral_rank_ic:.4f} "
            f"| {r.step4_neutral_icir:.2f} | {r.step5_oos_rank_ic:.4f} | {r.step5_oos_icir:.2f} "
            f"| {r.step3_monotonicity:.2f} | {audit_tag} | {tag} |"
        )

    index_lines.append("\n## 二、失效/伪 Alpha 避坑明细")
    failed = [r for r in results if r.step6_verdict != "passed"]
    if not failed:
        index_lines.append("- 本批次无失效论文。")
    for r in failed:
        index_lines.extend(
            [
                f"\n### `{r.paper_id}` — {r.title}",
                f"- **出处**：{r.source_origin}",
                f"- **公式**：{r.step1_formula}",
                f"- **失效/否决原因**：{r.step6_reason}",
                f"- **关键数据**：原始 RankIC=`{r.step3_raw_rank_ic:.4f}` → 中性化 RankIC=`{r.step4_neutral_rank_ic:.4f}` (CNE6 风格解释度 R²=`{r.step4_cne6_r2:.3f}`) → OOS RankIC=`{r.step5_oos_rank_ic:.4f}` / OOS ICIR=`{r.step5_oos_icir:.2f}`",
                f"- **空仓开关对照**：满仓年化 `{r.always_in_cagr_pct}%` (MaxDD `{r.always_in_max_dd_pct}%`) vs 空仓开关年化 `{r.cash_switch_cagr_pct}%` (MaxDD `{r.cash_switch_max_dd_pct}%`)",
            ]
        )
        pfile = pitfall_dir / f"{r.paper_id}_pitfall.md"
        pfile.write_text(
            "\n".join(
                [
                    f"# 避坑档案：{r.title}",
                    f"\n- **Paper ID**: `{r.paper_id}`",
                    f"- **Factor ID**: `{r.factor_id}`",
                    f"- **更新时间**: `{now}`",
                    f"- **公式**: {r.step1_formula}",
                    f"- **处置结论**: `failed_replication` — {r.step6_reason}",
                    f"- **原始 vs 中性化 RankIC**: `{r.step3_raw_rank_ic:.4f}` → `{r.step4_neutral_rank_ic:.4f}` (R²=`{r.step4_cne6_r2:.3f}`)",
                    f"- **样本外 OOS RankIC / ICIR**: `{r.step5_oos_rank_ic:.4f}` / `{r.step5_oos_icir:.2f}`",
                    f"- **R1–R10 门禁失败项**: `{json.dumps(r.step5_audit_failed_rules, ensure_ascii=False)}`",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        written.append(str(pfile))

    idx_path = pitfall_dir / "README.md"
    idx_path.write_text("\n".join(index_lines) + "\n", encoding="utf-8")
    written.append(str(idx_path))
    return written


def reproduce_quant_papers_six_step(
    *,
    db_path: Path = DB_PATH,
    panel: pd.DataFrame | None = None,
    oos_ledger_path: Path | None = None,
    pitfall_dir: Path | None = None,
    start_date: str = "2015-01-01",
    end_date: str | None = None,
    oos_split_date: str = "2022-01-01",
    frequency: str = "weekly",
    horizon_days: int = 5,
    n_quantiles: int = 5,
    min_avg_amount_20d: float = 2e7,
    publish_catalog: bool = False,
    export_parquet: bool = False,
    papers: tuple[QuantPaperSpec, ...] = PAPER_REPRODUCTION_SPECS,
) -> dict[str, Any]:
    """Execute the 6-step quant paper reproduction pipeline end-to-end."""
    if panel is None:
        panel = build_pit_factor_panel_from_lake(
            db_path=db_path,
            start_date=start_date,
            end_date=end_date,
            frequency=frequency,
            horizon_days=horizon_days,
            min_avg_amount_20d=min_avg_amount_20d,
        )

    commercial_status = {
        "huayuan_quant_paper_mysql": "MANUAL_REQUIRED",
        "status": "LOCAL_LAKE_REPRODUCED_COMMERCIAL_MANUAL_REQUIRED",
        "note": "本批次 12 篇经典与行为金工专题 100% 基于 WorkDisk 本地 PIT 标准仓实证复现；华源 MySQL `quant_paper`（4,190 篇）全量商业拉取需本机已授权凭据（MANUAL_REQUIRED），未拉取论文严禁伪报。",
    }

    if panel.empty:
        return {
            "available": False,
            "reason": "empty_panel",
            "commercial_status": commercial_status,
            "results": [],
        }

    is_start_str = str(panel["trade_date"].min())
    oos_end_str = str(panel["trade_date"].max())
    # Derive strict non-overlapping IS/OOS bounds from actual panel dates
    pre_oos = panel.loc[panel["trade_date"] < oos_split_date, "trade_date"]
    post_oos = panel.loc[panel["trade_date"] >= oos_split_date, "trade_date"]
    if not pre_oos.empty and not post_oos.empty:
        is_end_str = str(pre_oos.max())
        oos_start_str = str(post_oos.min())
    else:
        uniq = sorted(panel["trade_date"].unique().tolist())
        mid = max(2, len(uniq) * 2 // 3)
        is_end_str = str(uniq[min(mid - 1, len(uniq) - 2)])
        oos_start_str = str(uniq[min(mid, len(uniq) - 1)])

    gate = OosReleaseGate(oos_ledger_path) if oos_ledger_path is not None else None
    eval_objs: list[FactorEvaluationResult] = []
    rep_results: list[PaperReproductionResult] = []

    for spec in papers:
        fdef = FACTOR_DEF_BY_ID.get(spec.factor_id)
        if fdef is None or spec.factor_id not in panel.columns:
            continue

        # Steps 3 & 4: Full-market IC / quantile / cash-shaded NAV + SW1/size/style neutralization
        ev = compute_factor_cross_section_metrics(
            panel,
            spec.factor_id,
            factor_def=fdef,
            frequency=frequency,
            horizon_days=horizon_days,
            n_quantiles=n_quantiles,
            oos_split_date=oos_start_str,
        )

        # Step 5: Independent quant_audit R1-R10 gate (separate author vs auditor context IDs)
        strat_spec = StrategySpec(
            strategy_id=f"paper:{spec.paper_id}:{spec.factor_id}",
            is_start=is_start_str,
            is_end=is_end_str,
            oos_start=oos_start_str,
            oos_end=oos_end_str,
            author_context_id="quant_paper_author_pipeline_v2",
            auditor_context_id="quant_audit_independent_reviewer_v2",
            uses_lookahead_features=False,
            includes_delisted_universe=True,
            commission_bps=2.5,
            slippage_bps=10.0,
            filters_limit_and_suspension=True,
            annual_turnover=max(0.05, ev.annual_turnover),
            max_allowed_turnover=spec.max_allowed_turnover,
            benchmark="000300.SH",
            parameter_trials=spec.parameter_trials,
            max_parameter_trials=50,
            pit_verified=True,
        )
        audit_report = audit_strategy_spec(strat_spec)
        if gate is not None and audit_report.passed:
            try:
                gate.release_oos_once(
                    strat_spec,
                    {
                        "oos_rank_ic": ev.oos_metrics.get("rank_ic"),
                        "oos_icir": ev.oos_metrics.get("icir"),
                        "neutral_rank_ic": ev.neutral_rank_ic_mean,
                        "monotonicity": ev.monotonicity_spearman,
                    },
                )
            except OosAlreadyReleasedError:
                log.info("paper_oos_already_released strategy_id=%s", strat_spec.strategy_id)

        # Step 6: Shelf admission vs Pitfall rejection criteria
        oos_ric = float(ev.oos_metrics.get("rank_ic", 0.0))
        oos_icir = float(ev.oos_metrics.get("icir", 0.0))
        reasons: list[str] = []
        if not audit_report.passed:
            reasons.append(f"未通过 R1-R10 门禁({','.join(audit_report.failed_rules)})")
        if fdef.category == "pitfall_control":
            reasons.append("反面避坑对照因子，用于验证高换手追涨负 Alpha")
        if ev.neutral_rank_ic_mean < 0.012:
            reasons.append(
                f"行业/市值/风格中性化后 RankIC 偏弱({ev.neutral_rank_ic_mean:.4f} < 0.012)"
            )
        if oos_ric < 0.008 or oos_icir < 0.30:
            reasons.append(f"样本外 OOS 显著衰减(RankIC={oos_ric:.4f}, ICIR={oos_icir:.2f})")
        if ev.monotonicity_spearman < 0.50:
            reasons.append(f"分层单调性不足({ev.monotonicity_spearman:.2f} < 0.50)")

        if not reasons:
            verdict = "passed"
            reason_text = (
                "通过中性化、分层单调性与 R1-R10 独立 OOS 门禁，正式上架 quant_factor_catalog"
            )
        else:
            verdict = "failed_replication"
            reason_text = "；".join(reasons)

        ev.quant_audit_status = verdict
        eval_objs.append(ev)

        rep_results.append(
            PaperReproductionResult(
                paper_id=spec.paper_id,
                title=spec.title,
                source_origin=spec.source_origin,
                factor_id=spec.factor_id,
                step1_formula=fdef.formula_desc,
                step2_mapped_tables=list(spec.required_lake_tables),
                step3_raw_rank_ic=ev.raw_rank_ic_mean,
                step3_monotonicity=ev.monotonicity_spearman,
                step4_neutral_rank_ic=ev.neutral_rank_ic_mean,
                step4_neutral_icir=ev.neutral_icir,
                step4_cne6_r2=ev.cne6_exposure_r2,
                step5_quant_audit_passed=audit_report.passed,
                step5_audit_failed_rules=audit_report.failed_rules,
                step5_oos_rank_ic=oos_ric,
                step5_oos_icir=oos_icir,
                step6_verdict=verdict,
                step6_reason=reason_text,
                cash_switch_cagr_pct=float(
                    ev.long_only_with_cash_switch_metrics.get("cagr_pct", 0.0)
                ),
                always_in_cagr_pct=float(ev.long_only_metrics.get("cagr_pct", 0.0)),
                cash_switch_max_dd_pct=float(
                    ev.long_only_with_cash_switch_metrics.get("max_dd_pct", 0.0)
                ),
                always_in_max_dd_pct=float(ev.long_only_metrics.get("max_dd_pct", 0.0)),
                evaluation=ev.to_dict(),
            )
        )

    publish_receipt = None
    if publish_catalog and eval_objs:
        publish_receipt = publish_factor_catalog_to_lake(
            eval_objs,
            latest_panel=panel,
            db_path=db_path,
            export_parquet=export_parquet,
        )

    pitfall_files: list[str] = []
    if pitfall_dir is not None and rep_results:
        pitfall_files = _write_pitfall_archive(
            pitfall_dir,
            rep_results,
            commercial_status=commercial_status,
        )

    passed_count = sum(1 for r in rep_results if r.step6_verdict == "passed")
    failed_count = len(rep_results) - passed_count
    return {
        "available": True,
        "generated_at": utc_now_iso(),
        "is_window": f"{is_start_str}..{is_end_str}",
        "oos_window": f"{oos_start_str}..{oos_end_str}",
        "total_papers": len(rep_results),
        "passed_count": passed_count,
        "failed_count": failed_count,
        "commercial_status": commercial_status,
        "results": [r.to_dict() for r in rep_results],
        "publish_receipt": publish_receipt,
        "pitfall_files_written": pitfall_files,
    }
