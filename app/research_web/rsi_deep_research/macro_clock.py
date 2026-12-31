"""Macro 4-cycle identification, localized Investment Clock, and policy transmission store (Q169-Q176)."""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DB_FILENAME = "rsi_deep_research.sqlite3"
FOUR_CYCLES = ("growth_cycle", "inventory_cycle", "credit_cycle", "liquidity_cycle")
POLICY_STAGES = ("expectation", "text", "funding", "real_effect")

_BUCKET_ALIAS: dict[str, str] = {
    "growth": "growth",
    "growth_cycle": "growth",
    "pmi": "growth",
    "gdp": "growth",
    "industrial_output": "growth",
    "retail_sales": "growth",
    "export": "growth",
    "nonfarm_payrolls": "growth",
    "ism_pmi": "growth",
    "inventory": "inventory",
    "inventory_cycle": "inventory",
    "finished_goods_inv": "inventory",
    "pmi_finished_goods": "inventory",
    "ppi_inventory": "inventory",
    "inventory_sales_ratio": "inventory",
    "credit": "credit",
    "credit_cycle": "credit",
    "tsf": "credit",
    "social_financing": "credit",
    "credit_impulse": "credit",
    "m1_m2_gap": "credit",
    "loan_growth": "credit",
    "hy_spread": "credit",
    "liquidity": "liquidity",
    "liquidity_cycle": "liquidity",
    "dr007": "liquidity",
    "shibor": "liquidity",
    "m2": "liquidity",
    "fed_funds": "liquidity",
    "sofr": "liquidity",
    "real_rate": "liquidity",
    "net_liquidity": "liquidity",
    "inflation": "inflation",
    "cpi": "inflation",
    "ppi": "inflation",
    "core_cpi": "inflation",
    "core_pce": "inflation",
}

_CYCLE_TO_BUCKET: dict[str, str] = {
    "growth_cycle": "growth",
    "inventory_cycle": "inventory",
    "credit_cycle": "credit",
    "liquidity_cycle": "liquidity",
}

# Indicators where a higher value or positive delta means TIGHTENING (negative for liquidity/credit)
_INVERSE_DIRECTION_CODES = {
    "dr007",
    "shibor",
    "fed_funds",
    "sofr",
    "real_rate",
    "hy_spread",
    "inventory_sales_ratio",
    "unemployment_rate",
}

_CLOCK_LABELS: dict[str, str] = {
    "recovery": "复苏",
    "overheat": "过热",
    "stagflation": "滞胀",
    "reflation": "衰退/再通胀",
    "unknown": "待确认",
}


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_iso_datetime(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _compute_lag_days(effective_at: str | None, published_at: str | None) -> float | None:
    eff = _parse_iso_datetime(effective_at)
    pub = _parse_iso_datetime(published_at)
    if eff is None or pub is None:
        return None
    delta_days = (pub - eff).total_seconds() / 86400.0
    return round(max(0.0, delta_days), 2)


def _resolve_bucket(indicator: dict[str, Any]) -> str:
    raw_bucket = str(indicator.get("cycle_bucket") or "").strip().lower()
    if raw_bucket in _BUCKET_ALIAS:
        return _BUCKET_ALIAS[raw_bucket]
    code = str(indicator.get("indicator_code") or "").strip().lower()
    if code in _BUCKET_ALIAS:
        return _BUCKET_ALIAS[code]
    for prefix, bucket in _BUCKET_ALIAS.items():
        if prefix and prefix in code:
            return bucket
    return "unknown"


def _indicator_signal(indicator: dict[str, Any]) -> tuple[float | None, str]:
    """Extract normalized directional signal in [-1.0, +1.0] without fabricating missing values."""
    code = str(indicator.get("indicator_code") or "").strip().lower()
    inverse = bool(indicator.get("inverse_direction")) or (code in _INVERSE_DIRECTION_CODES)

    raw_signal: float | None = None
    basis = "none"

    momentum = indicator.get("momentum")
    yoy_delta = indicator.get("yoy_delta")
    value = indicator.get("value")
    prior_value = indicator.get("prior_value")
    threshold = indicator.get("threshold")

    if isinstance(momentum, (int, float)) and not isinstance(momentum, bool):
        raw_signal = float(momentum)
        basis = "momentum"
    elif isinstance(yoy_delta, (int, float)) and not isinstance(yoy_delta, bool):
        raw_signal = float(yoy_delta)
        basis = "yoy_delta"
    elif (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isinstance(prior_value, (int, float))
        and not isinstance(prior_value, bool)
    ):
        raw_signal = float(value) - float(prior_value)
        basis = "value_minus_prior"
    elif (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isinstance(threshold, (int, float))
        and not isinstance(threshold, bool)
    ):
        raw_signal = float(value) - float(threshold)
        basis = "value_minus_threshold"
    elif isinstance(value, (int, float)) and not isinstance(value, bool) and "pmi" in code:
        raw_signal = float(value) - 50.0
        basis = "pmi_vs_50"

    if raw_signal is None:
        return None, basis

    if inverse:
        raw_signal = -raw_signal

    # Normalize softly into [-1, 1] while preserving sign and small-deadband distinction
    scaled = max(-1.0, min(1.0, raw_signal / (abs(raw_signal) + 1.0)))
    return round(scaled, 4), basis


def _classify_cycle_state(
    cycle_key: str,
    bucket_indicators: list[dict[str, Any]],
    growth_direction: str | None = None,
) -> dict[str, Any]:
    if not bucket_indicators:
        return {
            "cycle": cycle_key,
            "state": "unknown",
            "direction": "unknown",
            "score": None,
            "confidence": "low",
            "evidence_count": 0,
            "confirmation_lag_days": None,
            "signals": [],
            "reason": "缺少该周期有效 PIT 指标，保持 unknown，拒绝强行判别",
        }

    signals: list[dict[str, Any]] = []
    valid_scores: list[float] = []
    lags: list[float] = []
    pos_count = 0
    neg_count = 0
    neutral_count = 0

    for item in bucket_indicators:
        score, basis = _indicator_signal(item)
        lag = _compute_lag_days(item.get("effective_at"), item.get("published_at"))
        if lag is not None:
            lags.append(lag)
        if score is not None:
            valid_scores.append(score)
            if score > 0.08:
                pos_count += 1
            elif score < -0.08:
                neg_count += 1
            else:
                neutral_count += 1
        signals.append(
            {
                "indicator_code": str(item.get("indicator_code") or ""),
                "indicator_name": str(
                    item.get("indicator_name")
                    or item.get("name")
                    or item.get("indicator_code")
                    or ""
                ),
                "score": score,
                "basis": basis,
                "effective_at": item.get("effective_at"),
                "published_at": item.get("published_at"),
                "ingested_at": item.get("ingested_at"),
                "revision_tag": str(item.get("revision_tag") or "preliminary"),
                "lag_days": lag,
            }
        )

    if not valid_scores:
        return {
            "cycle": cycle_key,
            "state": "unknown",
            "direction": "unknown",
            "score": None,
            "confidence": "low",
            "evidence_count": len(bucket_indicators),
            "confirmation_lag_days": round(sum(lags) / len(lags), 2) if lags else None,
            "signals": signals,
            "reason": "指标缺少可比较的前值/同比变化/动量信号，保持 unknown",
        }

    avg_score = round(sum(valid_scores) / len(valid_scores), 4)
    avg_lag = round(sum(lags) / len(lags), 2) if lags else None

    # Explicit transition detection: conflicting signals or inside neutral deadband
    is_conflicting = pos_count > 0 and neg_count > 0 and abs(pos_count - neg_count) <= 1
    is_deadband = abs(avg_score) <= 0.10

    if is_conflicting or is_deadband:
        return {
            "cycle": cycle_key,
            "state": "transition",
            "direction": "transition",
            "score": avg_score,
            "confidence": "medium" if len(valid_scores) >= 2 else "low",
            "evidence_count": len(valid_scores),
            "confirmation_lag_days": avg_lag,
            "signals": signals,
            "reason": "周期内高频指标方向分化或处于拐点过渡区，显式标记为 transition",
        }

    direction = "up" if avg_score > 0 else "down"
    confidence = "high" if len(valid_scores) >= 2 and abs(avg_score) >= 0.35 else "medium"

    if cycle_key == "growth_cycle":
        state = "expansion" if direction == "up" else "contraction"
        if direction == "up" and avg_score < 0.28:
            state = "recovery"
        elif direction == "down" and avg_score > -0.28:
            state = "slowdown"
    elif cycle_key == "inventory_cycle":
        if direction == "up":
            state = "active_restocking" if growth_direction == "up" else "passive_restocking"
        else:
            state = "passive_destocking" if growth_direction == "up" else "active_destocking"
    elif cycle_key == "credit_cycle":
        state = "credit_expansion" if direction == "up" else "credit_tightening"
    else:  # liquidity_cycle
        state = "easing" if direction == "up" else "tightening"

    return {
        "cycle": cycle_key,
        "state": state,
        "direction": direction,
        "score": avg_score,
        "confidence": confidence,
        "evidence_count": len(valid_scores),
        "confirmation_lag_days": avg_lag,
        "signals": signals,
        "reason": f"基于 {len(valid_scores)} 项 PIT 指标综合得分 {avg_score:+.3f} 判定为 {state}",
    }


def _evaluate_policy_transmission(
    policy_events: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Track 4-stage policy transmission: expectation -> text -> funding -> real_effect (Q173)."""
    by_stage: dict[str, dict[str, Any]] = {
        stage: {
            "stage": stage,
            "status": "pending",
            "evidence": [],
            "counter_evidence": [],
        }
        for stage in POLICY_STAGES
    }

    for ev in policy_events or []:
        stage = str(ev.get("stage") or "").strip().lower()
        if stage not in by_stage:
            continue
        is_counter = bool(ev.get("is_counter_evidence")) or str(ev.get("stance") or "").lower() in {
            "counter",
            "blocked",
            "negative",
        }
        note = str(ev.get("summary") or ev.get("evidence") or ev.get("title") or "").strip()
        observed_at = ev.get("observed_at") or ev.get("published_at")
        entry = {
            "summary": note or "已记录政策观测项",
            "observed_at": observed_at,
            "source_ref": str(ev.get("source_ref") or ""),
        }
        if is_counter:
            by_stage[stage]["counter_evidence"].append(entry)
        else:
            by_stage[stage]["evidence"].append(entry)

    current_stage = "none"
    transmission_blocked = False
    ordered_stages: list[dict[str, Any]] = []
    upstream_broken = False

    for stage in POLICY_STAGES:
        bucket = by_stage[stage]
        ev_cnt = len(bucket["evidence"])
        ce_cnt = len(bucket["counter_evidence"])
        if ce_cnt > 0 and ce_cnt >= ev_cnt:
            bucket["status"] = "counter_evidenced"
            transmission_blocked = True
            upstream_broken = True
        elif ev_cnt > 0:
            bucket["status"] = "observed"
            if not upstream_broken:
                current_stage = stage
        else:
            bucket["status"] = "blocked" if upstream_broken else "pending"
        ordered_stages.append(bucket)

    return {
        "current_stage": current_stage,
        "transmission_blocked": transmission_blocked,
        "stages": ordered_stages,
    }


def identify_four_cycles(
    indicators: list[dict[str, Any]],
    *,
    policy_events: list[dict[str, Any]] | None = None,
    inflation_signal: float | None = None,
    region: str = "CN",
    as_of: str | None = None,
) -> dict[str, Any]:
    """Identify growth/inventory/credit/liquidity cycles, localized Investment Clock & policy transmission."""
    grouped: dict[str, list[dict[str, Any]]] = {
        "growth": [],
        "inventory": [],
        "credit": [],
        "liquidity": [],
        "inflation": [],
    }
    all_lags: list[float] = []

    for ind in indicators:
        bucket = _resolve_bucket(ind)
        if bucket in grouped:
            grouped[bucket].append(ind)
        lag = _compute_lag_days(ind.get("effective_at"), ind.get("published_at"))
        if lag is not None:
            all_lags.append(lag)

    growth_res = _classify_cycle_state("growth_cycle", grouped["growth"])
    growth_dir = growth_res["direction"]
    inventory_res = _classify_cycle_state(
        "inventory_cycle", grouped["inventory"], growth_direction=growth_dir
    )
    credit_res = _classify_cycle_state("credit_cycle", grouped["credit"])
    liquidity_res = _classify_cycle_state("liquidity_cycle", grouped["liquidity"])

    cycles = {
        "growth_cycle": growth_res,
        "inventory_cycle": inventory_res,
        "credit_cycle": credit_res,
        "liquidity_cycle": liquidity_res,
    }

    directions = [cycles[k]["direction"] for k in FOUR_CYCLES]
    up_count = sum(1 for d in directions if d == "up")
    down_count = sum(1 for d in directions if d == "down")
    transition_count = sum(1 for d in directions if d == "transition")
    unknown_count = sum(1 for d in directions if d == "unknown")

    if up_count == 0 and down_count == 0:
        resonance_count = 0
        divergence_count = transition_count
        resonance_direction = "unknown" if unknown_count == 4 else "transition"
    elif up_count >= down_count:
        resonance_count = up_count
        divergence_count = down_count + transition_count
        resonance_direction = "up" if up_count > down_count else "mixed"
    else:
        resonance_count = down_count
        divergence_count = up_count + transition_count
        resonance_direction = "down"

    confirmation_lag_days = round(sum(all_lags) / len(all_lags), 2) if all_lags else 0.0

    # Inflation axis for localized Investment Clock (Q172)
    inflation_scores: list[float] = []
    for ind in grouped["inflation"]:
        sig, _ = _indicator_signal(ind)
        if sig is not None:
            inflation_scores.append(sig)
    if inflation_signal is not None and not isinstance(inflation_signal, bool):
        inflation_scores.append(max(-1.0, min(1.0, float(inflation_signal))))

    if not inflation_scores:
        inflation_dir = "unknown"
        inflation_score: float | None = None
    else:
        inflation_score = round(sum(inflation_scores) / len(inflation_scores), 4)
        if abs(inflation_score) <= 0.08:
            inflation_dir = "transition"
        else:
            inflation_dir = "up" if inflation_score > 0 else "down"

    # Never force a fake clock quadrant when growth or inflation is unknown/transition
    if growth_dir in {"unknown", "transition"} or inflation_dir in {"unknown", "transition"}:
        clock_phase = "unknown"
        clock_confidence = "low"
        clock_reason = (
            f"增长轴({growth_dir})或通胀轴({inflation_dir})尚无明确单向信号，投资时钟保持 unknown"
        )
    elif growth_dir == "up" and inflation_dir == "down":
        clock_phase = "recovery"
        clock_confidence = "high" if resonance_count >= 3 else "medium"
        clock_reason = "增长回升且通胀温和下行，指向美林/本土化时钟「复苏」象限"
    elif growth_dir == "up" and inflation_dir == "up":
        clock_phase = "overheat"
        clock_confidence = "high" if resonance_count >= 3 else "medium"
        clock_reason = "增长扩张叠加通胀上行，指向「过热」象限"
    elif growth_dir == "down" and inflation_dir == "up":
        clock_phase = "stagflation"
        clock_confidence = "high" if resonance_count >= 2 else "medium"
        clock_reason = "增长走弱而通胀仍有黏性，指向「滞胀」象限"
    else:
        clock_phase = "reflation"
        clock_confidence = "high" if resonance_count >= 2 else "medium"
        clock_reason = "增长与通胀同步回落，指向「衰退/再通胀」象限"

    region_norm = str(region or "CN").upper()
    localized_clock_note = (
        "中国本土化时钟优先核验社融/信用脉冲与政策传导实效，不机械照搬美林时钟"
        if region_norm == "CN"
        else "海外宏观时钟重点追踪联储流动性净投放、实际利率与核心PCE黏性"
    )

    policy_transmission = _evaluate_policy_transmission(policy_events)

    return {
        "region": region_norm,
        "as_of": as_of or _utc_now_iso()[:10],
        "cycles": cycles,
        "resonance_count": resonance_count,
        "divergence_count": divergence_count,
        "unknown_count": unknown_count,
        "transition_count": transition_count,
        "resonance_direction": resonance_direction,
        "confirmation_lag_days": confirmation_lag_days,
        "inflation_direction": inflation_dir,
        "inflation_score": inflation_score,
        "investment_clock_phase": clock_phase,
        "investment_clock_label": _CLOCK_LABELS.get(clock_phase, "待确认"),
        "clock_confidence": clock_confidence,
        "clock_reason": clock_reason,
        "localized_clock_note": localized_clock_note,
        "policy_transmission": policy_transmission,
    }


def _connect_db(store_root: Path) -> sqlite3.Connection:
    db_path = Path(store_root) / DB_FILENAME
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS macro_indicator_snapshots (
            id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            region TEXT NOT NULL,
            indicator_code TEXT NOT NULL,
            indicator_name TEXT NOT NULL,
            cycle_bucket TEXT NOT NULL,
            value REAL,
            prior_value REAL,
            yoy_delta REAL,
            momentum REAL,
            effective_at TEXT NOT NULL,
            published_at TEXT NOT NULL,
            ingested_at TEXT NOT NULL,
            revision_tag TEXT NOT NULL,
            source_ref TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_macro_snap_owner_region
            ON macro_indicator_snapshots(owner, region, published_at DESC);

        CREATE TABLE IF NOT EXISTS macro_cycle_analyses (
            id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            region TEXT NOT NULL,
            as_of TEXT NOT NULL,
            investment_clock_phase TEXT NOT NULL,
            resonance_count INTEGER NOT NULL,
            divergence_count INTEGER NOT NULL,
            confirmation_lag_days REAL NOT NULL,
            policy_stage TEXT NOT NULL,
            result_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_macro_analysis_owner_created
            ON macro_cycle_analyses(owner, created_at DESC);
        """)
    return conn


class MacroClockStore:
    """Tenant-scoped SQLite store for PIT macro snapshots and 4-cycle clock analyses."""

    def __init__(self, store_root: Path) -> None:
        self.store_root = Path(store_root)

    def analyze_and_persist(
        self,
        owner: str,
        *,
        region: str = "CN",
        as_of: str | None = None,
        indicators: list[dict[str, Any]],
        policy_events: list[dict[str, Any]] | None = None,
        inflation_signal: float | None = None,
    ) -> dict[str, Any]:
        now = _utc_now_iso()
        analysis = identify_four_cycles(
            indicators,
            policy_events=policy_events,
            inflation_signal=inflation_signal,
            region=region,
            as_of=as_of,
        )
        analysis_id = f"mac_{uuid.uuid4().hex[:12]}"
        analysis["id"] = analysis_id
        analysis["owner"] = owner
        analysis["created_at"] = now

        conn = _connect_db(self.store_root)
        try:
            with conn:
                for ind in indicators:
                    snap_id = f"msnp_{uuid.uuid4().hex[:12]}"
                    effective_at = str(ind.get("effective_at") or analysis["as_of"])
                    published_at = str(ind.get("published_at") or effective_at)
                    ingested_at = str(ind.get("ingested_at") or now)
                    revision_tag = str(ind.get("revision_tag") or "preliminary")
                    conn.execute(
                        """
                        INSERT INTO macro_indicator_snapshots (
                            id, owner, region, indicator_code, indicator_name, cycle_bucket,
                            value, prior_value, yoy_delta, momentum,
                            effective_at, published_at, ingested_at, revision_tag,
                            source_ref, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            snap_id,
                            owner,
                            analysis["region"],
                            str(ind.get("indicator_code") or "unknown"),
                            str(
                                ind.get("indicator_name")
                                or ind.get("name")
                                or ind.get("indicator_code")
                                or "未命名指标"
                            ),
                            _resolve_bucket(ind),
                            ind.get("value"),
                            ind.get("prior_value"),
                            ind.get("yoy_delta"),
                            ind.get("momentum"),
                            effective_at,
                            published_at,
                            ingested_at,
                            revision_tag,
                            str(ind.get("source_ref") or ""),
                            now,
                        ),
                    )
                conn.execute(
                    """
                    INSERT INTO macro_cycle_analyses (
                        id, owner, region, as_of, investment_clock_phase,
                        resonance_count, divergence_count, confirmation_lag_days,
                        policy_stage, result_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        analysis_id,
                        owner,
                        analysis["region"],
                        analysis["as_of"],
                        analysis["investment_clock_phase"],
                        int(analysis["resonance_count"]),
                        int(analysis["divergence_count"]),
                        float(analysis["confirmation_lag_days"]),
                        str(analysis["policy_transmission"]["current_stage"]),
                        json.dumps(analysis, ensure_ascii=False),
                        now,
                    ),
                )
        finally:
            conn.close()

        log.info(
            "macro_cycle_analysis_persisted owner=%s id=%s region=%s phase=%s resonance=%s",
            owner,
            analysis_id,
            analysis["region"],
            analysis["investment_clock_phase"],
            analysis["resonance_count"],
        )
        return analysis

    def list_analyses(
        self, owner: str, *, region: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        conn = _connect_db(self.store_root)
        try:
            if region:
                rows = conn.execute(
                    """
                    SELECT result_json FROM macro_cycle_analyses
                    WHERE owner = ? AND region = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (owner, region.upper(), max(1, min(limit, 100))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT result_json FROM macro_cycle_analyses
                    WHERE owner = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (owner, max(1, min(limit, 100))),
                ).fetchall()
            return [json.loads(r["result_json"]) for r in rows]
        finally:
            conn.close()

    def list_snapshots(
        self, owner: str, *, region: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        conn = _connect_db(self.store_root)
        try:
            if region:
                rows = conn.execute(
                    """
                    SELECT * FROM macro_indicator_snapshots
                    WHERE owner = ? AND region = ?
                    ORDER BY published_at DESC, created_at DESC LIMIT ?
                    """,
                    (owner, region.upper(), max(1, min(limit, 200))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM macro_indicator_snapshots
                    WHERE owner = ?
                    ORDER BY published_at DESC, created_at DESC LIMIT ?
                    """,
                    (owner, max(1, min(limit, 200))),
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def overview(self, owner: str) -> dict[str, Any]:
        analyses = self.list_analyses(owner, limit=5)
        conn = _connect_db(self.store_root)
        try:
            analysis_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM macro_cycle_analyses WHERE owner = ?",
                (owner,),
            ).fetchone()["cnt"]
            snapshot_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM macro_indicator_snapshots WHERE owner = ?",
                (owner,),
            ).fetchone()["cnt"]
        finally:
            conn.close()
        return {
            "analysis_count": int(analysis_count),
            "snapshot_count": int(snapshot_count),
            "latest": analyses[0] if analyses else None,
            "recent": analyses,
        }
