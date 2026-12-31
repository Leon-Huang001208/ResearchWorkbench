"""Persistent cross-sectional Factor Factory & pure-Python IC/quantile evaluator.

Covers Q26, Q74, Q105-Q112:
- Persistent SQLite (WAL mode) factor catalog at ``Path(store.root) / "rsi_strategy_studio.sqlite3"``
  with strict ``owner`` tenant isolation, ``draft`` vs ``shared`` library scopes, R0-R6 lifecycle,
  market/purpose tags, and decay diagnostics.
- Pure-Python cross-sectional factor evaluator computing per-date Spearman RankIC,
  Pearson IC, IC_IR, top-minus-bottom quantile spread (gross & net of turnover fees),
  quantile monotonicity score, and honest ``insufficient_cross_section`` warnings.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from .schema import DB_FILENAME, LIFECYCLE_STAGE_LABELS, LIFECYCLE_STAGES

logger = logging.getLogger(__name__)

VALID_LIBRARY_SCOPES: tuple[str, ...] = ("draft", "shared")
_SCOPE_SET = frozenset(VALID_LIBRARY_SCOPES)
_STAGE_SET = frozenset(LIFECYCLE_STAGES)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _average_ranks(values: Sequence[float]) -> list[float]:
    """Compute 1-based average ranks with exact tie handling."""
    n = len(values)
    indexed = sorted(enumerate(values), key=lambda pair: pair[1])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    n = len(xs)
    if n < 2 or len(ys) != n:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = 0.0
    dx2 = 0.0
    dy2 = 0.0
    for x, y in zip(xs, ys, strict=True):
        dx = x - mx
        dy = y - my
        num += dx * dy
        dx2 += dx * dx
        dy2 += dy * dy
    denom = math.sqrt(dx2 * dy2)
    if denom <= 1e-15:
        return None
    return max(-1.0, min(1.0, num / denom))


def _spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) < 2 or len(ys) != len(xs):
        return None
    return _pearson(_average_ranks(xs), _average_ranks(ys))


def _sample_std(values: Sequence[float]) -> float | None:
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    return math.sqrt(max(0.0, var))


def evaluate_factor_panel(
    records: Sequence[dict[str, Any]],
    *,
    fee_bps: float = 15.0,
    n_quantiles: int = 5,
    min_cross_section: int = 4,
    min_periods: int = 3,
    mode: str = "custom",
) -> dict[str, Any]:
    """Evaluate a cross-sectional factor panel honestly with zero fabrication (Q105-Q112).

    Each record should contain ``date`` (or ``period``), ``asset`` (or ``symbol``),
    ``factor_value``, and ``forward_return``.
    """
    if (
        isinstance(fee_bps, bool)
        or not isinstance(fee_bps, (int, float))
        or fee_bps < 0
        or fee_bps > 500
    ):
        raise ValueError("fee_bps 必须在 [0, 500] 区间内")
    if (
        isinstance(n_quantiles, bool)
        or not isinstance(n_quantiles, int)
        or n_quantiles < 2
        or n_quantiles > 10
    ):
        raise ValueError("n_quantiles 必须为 [2, 10] 的整数")

    grouped: dict[str, dict[str, tuple[float, float]]] = defaultdict(dict)
    dropped_rows = 0
    for rec in records:
        if not isinstance(rec, dict):
            dropped_rows += 1
            continue
        dt = str(rec.get("date") or rec.get("period") or "").strip()
        asset = str(rec.get("asset") or rec.get("symbol") or "").strip()
        fv = rec.get("factor_value")
        fr = rec.get("forward_return")
        if not dt or not asset or not _is_finite_number(fv) or not _is_finite_number(fr):
            dropped_rows += 1
            continue
        grouped[dt][asset] = (float(fv), float(fr))

    warnings: list[str] = []
    if dropped_rows > 0:
        warnings.append(f"dropped_invalid_rows:{dropped_rows}")

    all_dates = sorted(grouped.keys())
    valid_series: list[dict[str, Any]] = []
    skipped_sparse_dates: list[str] = []
    quantile_acc: dict[int, list[float]] = defaultdict(list)

    prev_top_weights: dict[str, float] = {}
    prev_bot_weights: dict[str, float] = {}
    gross_nav = 1.0
    net_nav = 1.0
    effective_q = n_quantiles

    for dt in all_dates:
        cs = grouped[dt]
        n_assets = len(cs)
        if n_assets < min_cross_section:
            skipped_sparse_dates.append(dt)
            continue
        assets_sorted = sorted(cs.keys())
        f_vals = [cs[a][0] for a in assets_sorted]
        r_vals = [cs[a][1] for a in assets_sorted]

        rank_ic = _spearman(f_vals, r_vals)
        pearson_ic = _pearson(f_vals, r_vals)

        # Deterministic sort by (factor_value, asset) ascending -> Q1 lowest, Qk highest
        ordered = sorted(cs.items(), key=lambda kv: (kv[1][0], kv[0]))
        q_count = min(n_quantiles, n_assets)
        effective_q = min(effective_q, q_count)

        buckets: list[list[tuple[str, tuple[float, float]]]] = [[] for _ in range(q_count)]
        for idx, item in enumerate(ordered):
            bucket_idx = min(q_count - 1, (idx * q_count) // n_assets)
            buckets[bucket_idx].append(item)

        bucket_returns: list[float] = []
        for q_idx, bucket in enumerate(buckets):
            mean_ret = sum(item[1][1] for item in bucket) / len(bucket)
            bucket_returns.append(mean_ret)
            quantile_acc[q_idx + 1].append(mean_ret)

        bot_assets = [item[0] for item in buckets[0]]
        top_assets = [item[0] for item in buckets[-1]]
        top_weights = {a: 1.0 / len(top_assets) for a in top_assets}
        bot_weights = {a: 1.0 / len(bot_assets) for a in bot_assets}

        if prev_top_weights:
            top_traded = sum(
                abs(top_weights.get(a, 0.0) - prev_top_weights.get(a, 0.0))
                for a in set(top_weights) | set(prev_top_weights)
            )
            bot_traded = sum(
                abs(bot_weights.get(a, 0.0) - prev_bot_weights.get(a, 0.0))
                for a in set(bot_weights) | set(prev_bot_weights)
            )
            one_way_turnover = 0.5 * (top_traded + bot_traded)
            fee_cost = (top_traded + bot_traded) * (float(fee_bps) / 10000.0)
        else:
            # Initial entry into top & bottom legs
            one_way_turnover = 1.0
            fee_cost = 2.0 * (float(fee_bps) / 10000.0)

        prev_top_weights = top_weights
        prev_bot_weights = bot_weights

        gross_spread = bucket_returns[-1] - bucket_returns[0]
        net_spread = gross_spread - fee_cost
        gross_nav *= max(0.01, 1.0 + gross_spread)
        net_nav *= max(0.01, 1.0 + net_spread)

        valid_series.append(
            {
                "date": dt,
                "n_assets": n_assets,
                "rank_ic": round(rank_ic, 6) if rank_ic is not None else None,
                "pearson_ic": round(pearson_ic, 6) if pearson_ic is not None else None,
                "top_return": round(bucket_returns[-1], 6),
                "bottom_return": round(bucket_returns[0], 6),
                "gross_spread": round(gross_spread, 6),
                "net_spread": round(net_spread, 6),
                "turnover": round(one_way_turnover, 6),
                "fee_cost": round(fee_cost, 6),
            }
        )

    if skipped_sparse_dates:
        warnings.append(f"insufficient_cross_section:skipped_{len(skipped_sparse_dates)}_dates")
    if len(valid_series) < min_periods:
        warnings.append(
            f"insufficient_cross_section:only_{len(valid_series)}_valid_periods_below_{min_periods}"
        )

    if not valid_series:
        return {
            "status": "insufficient_cross_section",
            "mode": mode,
            "fee_bps": float(fee_bps),
            "n_quantiles": n_quantiles,
            "valid_periods": 0,
            "total_periods": len(all_dates),
            "avg_cross_section": 0.0,
            "warnings": warnings or ["insufficient_cross_section:empty_panel"],
            "summary": {
                "mean_rank_ic": None,
                "rank_ic_ir": None,
                "mean_pearson_ic": None,
                "pearson_ic_ir": None,
                "ic_positive_ratio": None,
                "gross_spread_mean": None,
                "net_spread_mean": None,
                "gross_spread_cum": None,
                "net_spread_cum": None,
                "avg_turnover": None,
                "quantile_monotonicity": None,
            },
            "quantiles": [],
            "decay_diagnostics": {
                "status": "insufficient_history",
                "first_half_rank_ic": None,
                "second_half_rank_ic": None,
                "decay_delta": None,
            },
            "series": [],
        }

    rank_ics = [row["rank_ic"] for row in valid_series if row["rank_ic"] is not None]
    pearson_ics = [row["pearson_ic"] for row in valid_series if row["pearson_ic"] is not None]

    mean_rank_ic = (sum(rank_ics) / len(rank_ics)) if rank_ics else None
    std_rank_ic = _sample_std(rank_ics) if len(rank_ics) >= 2 else None
    rank_ic_ir = (
        (mean_rank_ic / std_rank_ic)
        if mean_rank_ic is not None and std_rank_ic is not None and std_rank_ic > 1e-12
        else None
    )

    mean_pearson_ic = (sum(pearson_ics) / len(pearson_ics)) if pearson_ics else None
    std_pearson_ic = _sample_std(pearson_ics) if len(pearson_ics) >= 2 else None
    pearson_ic_ir = (
        (mean_pearson_ic / std_pearson_ic)
        if mean_pearson_ic is not None and std_pearson_ic is not None and std_pearson_ic > 1e-12
        else None
    )

    ic_pos_ratio = sum(1 for v in rank_ics if v > 0) / len(rank_ics) if rank_ics else None
    gross_spread_mean = sum(r["gross_spread"] for r in valid_series) / len(valid_series)
    net_spread_mean = sum(r["net_spread"] for r in valid_series) / len(valid_series)
    avg_turnover = sum(r["turnover"] for r in valid_series) / len(valid_series)
    avg_cs = sum(r["n_assets"] for r in valid_series) / len(valid_series)

    quantiles_out = []
    q_indices = sorted(quantile_acc.keys())
    q_means = []
    for q_idx in q_indices:
        vals = quantile_acc[q_idx]
        m = sum(vals) / len(vals)
        q_means.append(m)
        quantiles_out.append(
            {
                "quantile": f"Q{q_idx}",
                "index": q_idx,
                "mean_return": round(m, 6),
                "periods": len(vals),
            }
        )
    monotonicity = (
        _spearman([float(i) for i in q_indices], q_means) if len(q_indices) >= 2 else None
    )

    # Decay diagnostics: compare first half vs second half RankIC
    if len(rank_ics) >= 6:
        mid = len(rank_ics) // 2
        first_half = sum(rank_ics[:mid]) / mid
        second_half = sum(rank_ics[mid:]) / (len(rank_ics) - mid)
        delta = second_half - first_half
        decay_status = "decaying" if (first_half > 0.02 and delta < -0.04) else "stable"
        decay_diag = {
            "status": decay_status,
            "first_half_rank_ic": round(first_half, 6),
            "second_half_rank_ic": round(second_half, 6),
            "decay_delta": round(delta, 6),
        }
    else:
        decay_diag = {
            "status": "insufficient_history",
            "first_half_rank_ic": None,
            "second_half_rank_ic": None,
            "decay_delta": None,
        }

    status = "ok" if len(valid_series) >= min_periods else "insufficient_cross_section"
    return {
        "status": status,
        "mode": mode,
        "fee_bps": float(fee_bps),
        "n_quantiles": effective_q,
        "valid_periods": len(valid_series),
        "total_periods": len(all_dates),
        "avg_cross_section": round(avg_cs, 2),
        "warnings": warnings,
        "summary": {
            "mean_rank_ic": round(mean_rank_ic, 6) if mean_rank_ic is not None else None,
            "rank_ic_ir": round(rank_ic_ir, 4) if rank_ic_ir is not None else None,
            "mean_pearson_ic": round(mean_pearson_ic, 6) if mean_pearson_ic is not None else None,
            "pearson_ic_ir": round(pearson_ic_ir, 4) if pearson_ic_ir is not None else None,
            "ic_positive_ratio": round(ic_pos_ratio, 4) if ic_pos_ratio is not None else None,
            "gross_spread_mean": round(gross_spread_mean, 6),
            "net_spread_mean": round(net_spread_mean, 6),
            "gross_spread_cum": round(gross_nav - 1.0, 6),
            "net_spread_cum": round(net_nav - 1.0, 6),
            "avg_turnover": round(avg_turnover, 4),
            "quantile_monotonicity": round(monotonicity, 4) if monotonicity is not None else None,
        },
        "quantiles": quantiles_out,
        "decay_diagnostics": decay_diag,
        "series": valid_series,
    }


def build_reference_factor_panel(factor_code: str = "val_pb_pct_60m") -> list[dict[str, Any]]:
    """Deterministic multi-period cross-sectional reference demo panel (18 months x 10 assets)."""
    assets = [
        "SW_POWER",
        "SW_BANK",
        "SW_COAL",
        "SW_ELECTRONICS",
        "SW_PHARMA",
        "SW_FOOD",
        "SW_NONBANK",
        "SW_METALS",
        "SW_DEFENSE",
        "SW_TELECOM",
    ]
    seed_offset = sum(ord(ch) for ch in factor_code) % 7
    records: list[dict[str, Any]] = []
    for m in range(18):
        year = 2025 + (m // 12)
        month = (m % 12) + 1
        period = f"{year:04d}-{month:02d}"
        for idx, asset in enumerate(assets):
            phase = (m * 0.45) + (idx * 0.72) + seed_offset * 0.3
            factor_val = round(math.sin(phase) * 1.4 + (idx - 4.5) * 0.12, 5)
            # Modest realistic signal + deterministic noise
            noise = math.cos(m * 1.13 + idx * 2.07 + seed_offset) * 0.028
            fwd_ret = round(0.004 + 0.016 * factor_val + noise, 6)
            records.append(
                {
                    "date": period,
                    "asset": asset,
                    "factor_value": factor_val,
                    "forward_return": fwd_ret,
                }
            )
    return records


_SEED_FACTORS: tuple[dict[str, Any], ...] = (
    {
        "factor_id": "fac_val_pb_pct_60m",
        "code": "val_pb_pct_60m",
        "name": "60月滚动 PB 估值分位 (反转)",
        "library_scope": "shared",
        "lifecycle_stage": "R4",
        "market": "CN_A",
        "purpose": "valuation_timing",
        "formula": "1.0 - rolling_percentile(pb_lf, window=60)",
        "available_lag": 1,
        "tags": ["红利复用", "低估值", "月频"],
    },
    {
        "factor_id": "fac_prosperity_diff_1m",
        "code": "prosperity_diff_1m",
        "name": "行业景气度月度边际变化",
        "library_scope": "shared",
        "lifecycle_stage": "R3",
        "market": "CN_SECTOR",
        "purpose": "sector_rotation",
        "formula": "zscore(industry_prosperity_t_minus_1 - industry_prosperity_t_minus_2)",
        "available_lag": 1,
        "tags": ["行业轮动", "景气度", "T-1"],
    },
    {
        "factor_id": "fac_earn_rev_3m",
        "code": "earn_rev_3m",
        "name": "分析师3月一致预期上修率",
        "library_scope": "shared",
        "lifecycle_stage": "R3",
        "market": "CN_SECTOR",
        "purpose": "sector_rotation",
        "formula": "rank_pct(eps_fy1_revision_3m)",
        "available_lag": 1,
        "tags": ["行业轮动", "盈利上修", "PIT"],
    },
    {
        "factor_id": "fac_mom_6m_ex1m",
        "code": "mom_6m_ex1m",
        "name": "6个月剔除近1月动量",
        "library_scope": "draft",
        "lifecycle_stage": "R2",
        "market": "CN_A",
        "purpose": "trend_momentum",
        "formula": "close(t-1) / close(t-6) - 1.0",
        "available_lag": 1,
        "tags": ["动量", "草稿实验"],
    },
)


class FactorCatalogStore:
    """SQLite-backed factor factory catalog with strict owner tenant isolation."""

    def __init__(self, store: Any) -> None:
        self._store = store
        self._db_path = Path(store.root) / DB_FILENAME
        self._lock = getattr(store, "write_lock", nullcontext())
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript("""
                    CREATE TABLE IF NOT EXISTS studio_factors (
                        factor_id TEXT NOT NULL,
                        owner TEXT NOT NULL,
                        code TEXT NOT NULL,
                        name TEXT NOT NULL,
                        library_scope TEXT NOT NULL,
                        lifecycle_stage TEXT NOT NULL,
                        market TEXT NOT NULL,
                        purpose TEXT NOT NULL,
                        formula TEXT NOT NULL,
                        available_lag INTEGER NOT NULL,
                        tags_json TEXT NOT NULL,
                        latest_eval_json TEXT,
                        decay_status TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (factor_id, owner)
                    );

                    CREATE INDEX IF NOT EXISTS idx_studio_factors_owner
                        ON studio_factors (owner, library_scope, updated_at DESC);
                    """)

    def ensure_owner_seeds(self, owner: str) -> None:
        clean_owner = owner.strip()
        if not clean_owner:
            raise ValueError("owner 不能为空")
        with self._lock, self._connect() as conn:
            count = conn.execute(
                "SELECT COUNT(1) FROM studio_factors WHERE owner = ?",
                (clean_owner,),
            ).fetchone()[0]
            if count > 0:
                return
            now = _utc_now()
            for seed in _SEED_FACTORS:
                conn.execute(
                    """
                        INSERT OR IGNORE INTO studio_factors (
                            factor_id, owner, code, name, library_scope, lifecycle_stage,
                            market, purpose, formula, available_lag, tags_json,
                            latest_eval_json, decay_status, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                    (
                        seed["factor_id"],
                        clean_owner,
                        seed["code"],
                        seed["name"],
                        seed["library_scope"],
                        seed["lifecycle_stage"],
                        seed["market"],
                        seed["purpose"],
                        seed["formula"],
                        seed["available_lag"],
                        _canonical_json(seed["tags"]),
                        None,
                        "unverified",
                        now,
                        now,
                    ),
                )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        latest_eval = json.loads(row["latest_eval_json"]) if row["latest_eval_json"] else None
        return {
            "factor_id": row["factor_id"],
            "code": row["code"],
            "name": row["name"],
            "library_scope": row["library_scope"],
            "lifecycle_stage": row["lifecycle_stage"],
            "lifecycle_label": LIFECYCLE_STAGE_LABELS.get(
                row["lifecycle_stage"], row["lifecycle_stage"]
            ),
            "market": row["market"],
            "purpose": row["purpose"],
            "formula": row["formula"],
            "available_lag": row["available_lag"],
            "tags": json.loads(row["tags_json"]),
            "latest_eval": latest_eval,
            "decay_status": row["decay_status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_factors(
        self,
        owner: str,
        *,
        library_scope: str | None = None,
        lifecycle_stage: str | None = None,
    ) -> dict[str, Any]:
        self.ensure_owner_seeds(owner)
        clauses = ["owner = ?"]
        params: list[Any] = [owner]
        if library_scope:
            if library_scope not in _SCOPE_SET:
                raise ValueError(f"library_scope 不受支持: {library_scope!r}")
            clauses.append("library_scope = ?")
            params.append(library_scope)
        if lifecycle_stage:
            stage = lifecycle_stage.upper()
            if stage not in _STAGE_SET:
                raise ValueError(f"lifecycle_stage 不受支持: {lifecycle_stage!r}")
            clauses.append("lifecycle_stage = ?")
            params.append(stage)

        sql = f"SELECT * FROM studio_factors WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC"
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        items = [self._row_to_dict(r) for r in rows]
        return {
            "items": items,
            "total": len(items),
            "counts": {
                "draft": sum(1 for item in items if item["library_scope"] == "draft"),
                "shared": sum(1 for item in items if item["library_scope"] == "shared"),
            },
        }

    def create_factor(self, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.ensure_owner_seeds(owner)
        code = str(payload.get("code") or "").strip()
        name = str(payload.get("name") or "").strip()
        if not code or not name:
            raise ValueError("因子 code 与 name 不能为空")
        scope = str(payload.get("library_scope") or "draft").strip().lower()
        if scope not in _SCOPE_SET:
            raise ValueError(f"library_scope 必须为 {VALID_LIBRARY_SCOPES}")
        stage = str(payload.get("lifecycle_stage") or "R1").strip().upper()
        if stage not in _STAGE_SET:
            raise ValueError(f"lifecycle_stage 必须为 {LIFECYCLE_STAGES}")
        lag = payload.get("available_lag", 1)
        if isinstance(lag, bool) or not isinstance(lag, int) or lag < 0:
            raise ValueError("available_lag 必须为非负整数")
        market = str(payload.get("market") or "CN_A").strip()[:64]
        purpose = str(payload.get("purpose") or "alpha_selection").strip()[:64]
        formula = str(payload.get("formula") or "").strip()[:1000]
        tags = [str(t).strip()[:40] for t in (payload.get("tags") or []) if str(t).strip()][:12]

        factor_id = f"fac_{uuid4().hex[:10]}"
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                    INSERT INTO studio_factors (
                        factor_id, owner, code, name, library_scope, lifecycle_stage,
                        market, purpose, formula, available_lag, tags_json,
                        latest_eval_json, decay_status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                (
                    factor_id,
                    owner,
                    code[:80],
                    name[:160],
                    scope,
                    stage,
                    market,
                    purpose,
                    formula,
                    lag,
                    _canonical_json(tags),
                    None,
                    "unverified",
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM studio_factors WHERE factor_id = ? AND owner = ?",
                (factor_id, owner),
            ).fetchone()
        logger.info(
            "rsi_studio_factor_created owner=%s factor_id=%s scope=%s", owner, factor_id, scope
        )
        return self._row_to_dict(row)

    def save_evaluation(
        self, owner: str, factor_id: str, evaluation: dict[str, Any]
    ) -> dict[str, Any]:
        self.ensure_owner_seeds(owner)
        decay_status = str(
            (evaluation.get("decay_diagnostics") or {}).get("status") or "unverified"
        )
        summary_snapshot = {
            "status": evaluation.get("status"),
            "mode": evaluation.get("mode"),
            "valid_periods": evaluation.get("valid_periods"),
            "summary": evaluation.get("summary"),
            "decay_diagnostics": evaluation.get("decay_diagnostics"),
            "evaluated_at": _utc_now(),
        }
        now = _utc_now()
        with self._lock, self._connect() as conn:
            res = conn.execute(
                """
                    UPDATE studio_factors
                    SET latest_eval_json = ?, decay_status = ?, updated_at = ?
                    WHERE factor_id = ? AND owner = ?
                    """,
                (_canonical_json(summary_snapshot), decay_status, now, factor_id, owner),
            )
            if res.rowcount == 0:
                raise KeyError(factor_id)
            row = conn.execute(
                "SELECT * FROM studio_factors WHERE factor_id = ? AND owner = ?",
                (factor_id, owner),
            ).fetchone()
        return self._row_to_dict(row)
