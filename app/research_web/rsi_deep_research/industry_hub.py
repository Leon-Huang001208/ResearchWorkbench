"""Industry 5-sector prosperity templates, inflection staging & competitive landscape hub (Q177-Q184)."""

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
PROSPERITY_DIMENSIONS = (
    "demand",
    "supply",
    "inventory",
    "price",
    "unit_economics",
    "earnings",
)
INFLECTION_STAGES = ("early_clue", "cross_verified", "confirmed", "invalidated")

INFLECTION_STAGE_LABELS: dict[str, str] = {
    "early_clue": "早期线索",
    "cross_verified": "交叉验证",
    "confirmed": "趋势确认",
    "invalidated": "证伪失效",
}

INDUSTRY_TEMPLATES: dict[str, dict[str, Any]] = {
    "consumer": {
        "template_key": "consumer",
        "label": "消费行业",
        "core_drivers": ["终端动销", "渠道库销比", "批价/折扣率", "单店UE与复购"],
        "dimension_guides": {
            "demand": "社零增速、商超/电商终端动销、同店增长(SSSG)",
            "supply": "头部品牌扩产节奏、尾部中小品牌出清度",
            "inventory": "经销商库销比、终端货龄结构",
            "price": "出厂价、一批价、终端促销折扣力度",
            "unit_economics": "单店盈利模型(UE)、毛销差、复购率",
            "earnings": "营收增速、合同负债变化、经营现金流净额",
        },
        "applicability_overrides": {},
    },
    "manufacturing": {
        "template_key": "manufacturing",
        "label": "高端制造",
        "core_drivers": ["在手订单/交付周期", "产能利用率", "单机/单GWh毛利", "资本开支周期"],
        "dimension_guides": {
            "demand": "新签订单、在手订单覆盖倍数、下游资本开支意愿",
            "supply": "有效产能利用率、扩产建设周期与设备交期",
            "inventory": "原材料/在产品/产成品周转天数",
            "price": "产品ASP、单位加工费与招投标中标价",
            "unit_economics": "单台/单GWh净利、折旧摊销占比、良率",
            "earnings": "归母净利润增速、ROE与自由现金流转正进度",
        },
        "applicability_overrides": {},
    },
    "tech": {
        "template_key": "tech",
        "label": "科技与硬核软件",
        "core_drivers": ["技术渗透率/S曲线", "AI/云Capex", "研发壁垒", "毛利率与ARR留存"],
        "dimension_guides": {
            "demand": "核心产品渗透率、大客户Capex指引、活跃装机/调用量",
            "supply": "先进制程/算力供给约束、核心研发人才壁垒",
            "inventory": "模组与渠道DOI(库存周转天数)",
            "price": "新品代际溢价与成熟产品降价曲线",
            "unit_economics": "毛利率、研发费用率、LTV/CAC与NDR",
            "earnings": "ARR增速、经营利润率拐点、FCF转化率",
        },
        "applicability_overrides": {},
    },
    "cyclical": {
        "template_key": "cyclical",
        "label": "大宗周期",
        "core_drivers": ["全球表观消费", "供给刚性与资本开支", "社会/港口库存分位", "边际成本曲线"],
        "dimension_guides": {
            "demand": "全球制造业PMI、基建/地产/新能源表观消费量",
            "supply": "矿山/装置开工率、环保与审批约束、新增产能投产节奏",
            "inventory": "交易所显性库存、港口与社会库存历史分位",
            "price": "现货价格、期现基差与加工费(TC/RC)",
            "unit_economics": "吨毛利、行业75%-90%边际成本曲线位置",
            "earnings": "资本开支收口后的自由现金流收益率与股息率",
        },
        "applicability_overrides": {},
    },
    "financial": {
        "template_key": "financial",
        "label": "金融行业",
        "core_drivers": ["净息差(NIM)", "信用成本与不良生成", "资本充足率", "ROE可持续性"],
        "dimension_guides": {
            "demand": "信贷/保费/交易量规模增速与资产端定价能力",
            "supply": "负债端存款/保单成本结构与核心一级资本充足率",
            "inventory": "不适用实物存货；改以净息差(NIM)与资产负债久期缺口替代",
            "price": "贷款LPR加点、净息差(NIM)与新业务价值率(NBV Margin)",
            "unit_economics": "信用成本(Credit Cost)、拨备覆盖率与成本收入比",
            "earnings": "ROE/ROA水平、内生资本补充能力与分红稳定性",
        },
        "applicability_overrides": {
            "inventory": {
                "applicable": False,
                "override_framework": "NIM / Credit Cost / ROE",
                "reason": "金融行业无实物库存周期，采用净息差(NIM)、信用成本与ROE专项指标替代",
            }
        },
    },
}


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def list_industry_templates() -> list[dict[str, Any]]:
    return [
        INDUSTRY_TEMPLATES[k]
        for k in ("consumer", "manufacturing", "tech", "cyclical", "financial")
    ]


def evaluate_industry_dossier(
    *,
    industry_code: str,
    industry_name: str,
    template_key: str,
    prosperity_dimensions: dict[str, dict[str, Any]],
    competitive_landscape: dict[str, Any] | None = None,
    evidence_sources: list[str] | None = None,
    counter_evidence: list[str] | None = None,
    financial_overrides: dict[str, Any] | None = None,
    requested_stage: str | None = None,
    as_of: str | None = None,
    summary: str = "",
) -> dict[str, Any]:
    """Normalize 6 prosperity dimensions, apply financial NIM/CreditCost/ROE override, stage inflection & landscape."""
    tpl_key = str(template_key or "").strip().lower()
    if tpl_key not in INDUSTRY_TEMPLATES:
        raise ValueError(
            f"不支持的行业模板: {template_key}，可选: {', '.join(INDUSTRY_TEMPLATES.keys())}"
        )

    template = INDUSTRY_TEMPLATES[tpl_key]
    overrides = template.get("applicability_overrides", {})
    normalized_dims: dict[str, dict[str, Any]] = {}
    scored_values: list[float] = []
    positive_dims: list[str] = []
    negative_dims: list[str] = []

    for dim in PROSPERITY_DIMENSIONS:
        raw = prosperity_dimensions.get(dim) or {}
        override_meta = overrides.get(dim)
        applicable = bool(raw.get("applicable", True))
        override_note = ""
        if override_meta is not None:
            applicable = False
            override_note = str(override_meta.get("reason") or "")

        score_raw = raw.get("score")
        score: float | None = None
        if applicable and isinstance(score_raw, (int, float)) and not isinstance(score_raw, bool):
            score = round(max(-2.0, min(2.0, float(score_raw))), 3)
            scored_values.append(score)

        trend = str(raw.get("trend") or "unknown").strip().lower()
        if trend not in {"up", "flat", "down", "unknown"}:
            trend = "unknown"
        if not applicable:
            trend = "not_applicable"
        elif trend == "unknown" and score is not None:
            if score > 0.25:
                trend = "up"
            elif score < -0.25:
                trend = "down"
            else:
                trend = "flat"

        if applicable and (trend == "up" or (score is not None and score >= 0.4)):
            positive_dims.append(dim)
        elif applicable and (trend == "down" or (score is not None and score <= -0.4)):
            negative_dims.append(dim)

        normalized_dims[dim] = {
            "dimension": dim,
            "applicable": applicable,
            "override_note": override_note,
            "guide": template["dimension_guides"][dim],
            "score": score,
            "trend": trend,
            "metric_value": raw.get("metric_value"),
            "unit": str(raw.get("unit") or ""),
            "evidence": str(raw.get("evidence") or ""),
        }

    # Financial applicability override evaluation (Q180)
    fin_eval: dict[str, Any] | None = None
    if tpl_key == "financial":
        fin_in = financial_overrides or {}
        nim_pct = fin_in.get("nim_pct")
        credit_cost_pct = fin_in.get("credit_cost_pct")
        roe_pct = fin_in.get("roe_pct")
        fin_score_parts: list[float] = []
        if isinstance(nim_pct, (int, float)) and not isinstance(nim_pct, bool):
            fin_score_parts.append(1.0 if nim_pct >= 1.8 else (0.0 if nim_pct >= 1.4 else -1.0))
        if isinstance(credit_cost_pct, (int, float)) and not isinstance(credit_cost_pct, bool):
            fin_score_parts.append(
                1.0 if credit_cost_pct <= 0.8 else (0.0 if credit_cost_pct <= 1.3 else -1.0)
            )
        if isinstance(roe_pct, (int, float)) and not isinstance(roe_pct, bool):
            fin_score_parts.append(1.0 if roe_pct >= 11.0 else (0.0 if roe_pct >= 8.0 else -1.0))
        if fin_score_parts:
            fin_composite = round(sum(fin_score_parts) / len(fin_score_parts), 3)
            scored_values.append(fin_composite)
        else:
            fin_composite = None
        fin_eval = {
            "framework": "NIM / Credit Cost / ROE",
            "nim_pct": nim_pct,
            "credit_cost_pct": credit_cost_pct,
            "roe_pct": roe_pct,
            "composite_score": fin_composite,
            "inventory_override_applied": True,
        }

    prosperity_score = round(sum(scored_values) / len(scored_values), 3) if scored_values else None

    clean_sources = [str(s).strip() for s in (evidence_sources or []) if str(s).strip()]
    clean_counter = [str(c).strip() for c in (counter_evidence or []) if str(c).strip()]

    # Inflection staging (Q181)
    if requested_stage and requested_stage in INFLECTION_STAGES:
        inferred_stage = requested_stage
        stage_rationale = f"采用显式指定拐点阶段 {requested_stage}，同时保留证据核验计数"
    elif len(clean_counter) >= 2 or (len(negative_dims) >= 3 and "earnings" in negative_dims):
        inferred_stage = "invalidated"
        stage_rationale = "关键景气维度与盈利转弱或反证充分，景气拐点证伪失效"
    elif (
        len(positive_dims) >= 3
        and (
            "earnings" in positive_dims or ("demand" in positive_dims and "price" in positive_dims)
        )
        and len(clean_sources) >= 2
    ):
        inferred_stage = "confirmed"
        stage_rationale = f"已有 {len(positive_dims)} 项核心维度向上且获 {len(clean_sources)} 类独立证据验证，拐点确认"
    elif len(positive_dims) >= 2 and len(clean_sources) >= 2:
        inferred_stage = "cross_verified"
        stage_rationale = f"{len(positive_dims)} 项景气指标共振且有 {len(clean_sources)} 类交叉证据，进入交叉验证期"
    else:
        inferred_stage = "early_clue"
        stage_rationale = "仅观测到初步线索或独立证据不足 2 类，停留在早期线索阶段"

    # Competitive landscape (Q182)
    land_in = competitive_landscape or {}
    cr3_pct = land_in.get("cr3_pct")
    cr5_pct = land_in.get("cr5_pct")
    leader_share_pct = land_in.get("leader_share_pct")
    barriers = [str(b).strip() for b in (land_in.get("barriers") or []) if str(b).strip()]
    raw_split = land_in.get("value_chain_profit_split") or {}
    upstream_pct = float(raw_split.get("upstream_pct", 0.0) or 0.0)
    midstream_pct = float(raw_split.get("midstream_pct", 0.0) or 0.0)
    downstream_pct = float(raw_split.get("downstream_pct", 0.0) or 0.0)
    split_sum = round(upstream_pct + midstream_pct + downstream_pct, 2)
    split_normalized_ok = abs(split_sum - 100.0) <= 1.0 if split_sum > 0 else False

    cr_ref = cr3_pct if isinstance(cr3_pct, (int, float)) else cr5_pct
    if isinstance(cr_ref, (int, float)) and cr_ref >= 60.0 and len(barriers) >= 2:
        landscape_rating = "concentrated_moat"
    elif isinstance(cr_ref, (int, float)) and cr_ref >= 40.0:
        landscape_rating = "oligopoly_stable"
    elif isinstance(cr_ref, (int, float)) and cr_ref < 25.0:
        landscape_rating = "fragmented_price_war"
    else:
        landscape_rating = "transitioning"

    landscape = {
        "cr3_pct": cr3_pct,
        "cr5_pct": cr5_pct,
        "leader_share_pct": leader_share_pct,
        "barriers": barriers,
        "value_chain_profit_split": {
            "upstream_pct": upstream_pct,
            "midstream_pct": midstream_pct,
            "downstream_pct": downstream_pct,
            "total_pct": split_sum,
            "sum_is_100": split_normalized_ok,
        },
        "landscape_rating": landscape_rating,
    }

    return {
        "industry_code": industry_code.strip(),
        "industry_name": industry_name.strip(),
        "template_key": tpl_key,
        "template_label": template["label"],
        "as_of": as_of or _utc_now_iso()[:10],
        "prosperity_score": prosperity_score,
        "prosperity_dimensions": normalized_dims,
        "financial_overrides": fin_eval,
        "inflection_stage": inferred_stage,
        "inflection_stage_label": INFLECTION_STAGE_LABELS[inferred_stage],
        "inflection_detail": {
            "positive_dimensions": positive_dims,
            "negative_dimensions": negative_dims,
            "verified_source_count": len(clean_sources),
            "counter_evidence_count": len(clean_counter),
            "rationale": stage_rationale,
        },
        "competitive_landscape": landscape,
        "evidence_sources": clean_sources,
        "counter_evidence": clean_counter,
        "summary": summary.strip(),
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
        CREATE TABLE IF NOT EXISTS industry_dossiers (
            id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            industry_code TEXT NOT NULL,
            industry_name TEXT NOT NULL,
            template_key TEXT NOT NULL,
            as_of TEXT NOT NULL,
            prosperity_score REAL,
            inflection_stage TEXT NOT NULL,
            result_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(owner, industry_code)
        );
        CREATE INDEX IF NOT EXISTS idx_industry_dossier_owner_updated
            ON industry_dossiers(owner, updated_at DESC);
        """)
    return conn


class IndustryHubStore:
    """Tenant-scoped SQLite store for industry prosperity templates and dossiers."""

    def __init__(self, store_root: Path) -> None:
        self.store_root = Path(store_root)

    def upsert_dossier(self, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        evaluated = evaluate_industry_dossier(
            industry_code=str(payload.get("industry_code") or ""),
            industry_name=str(payload.get("industry_name") or ""),
            template_key=str(payload.get("template_key") or ""),
            prosperity_dimensions=dict(payload.get("prosperity_dimensions") or {}),
            competitive_landscape=payload.get("competitive_landscape"),
            evidence_sources=payload.get("evidence_sources"),
            counter_evidence=payload.get("counter_evidence"),
            financial_overrides=payload.get("financial_overrides"),
            requested_stage=payload.get("inflection_stage"),
            as_of=payload.get("as_of"),
            summary=str(payload.get("summary") or ""),
        )
        now = _utc_now_iso()
        conn = _connect_db(self.store_root)
        try:
            with conn:
                existing = conn.execute(
                    "SELECT id, created_at FROM industry_dossiers WHERE owner = ? AND industry_code = ?",
                    (owner, evaluated["industry_code"]),
                ).fetchone()
                dossier_id = existing["id"] if existing else f"ind_{uuid.uuid4().hex[:12]}"
                created_at = existing["created_at"] if existing else now
                evaluated["id"] = dossier_id
                evaluated["owner"] = owner
                evaluated["created_at"] = created_at
                evaluated["updated_at"] = now
                result_text = json.dumps(evaluated, ensure_ascii=False)
                if existing:
                    conn.execute(
                        """
                        UPDATE industry_dossiers
                        SET industry_name = ?, template_key = ?, as_of = ?,
                            prosperity_score = ?, inflection_stage = ?,
                            result_json = ?, updated_at = ?
                        WHERE owner = ? AND industry_code = ?
                        """,
                        (
                            evaluated["industry_name"],
                            evaluated["template_key"],
                            evaluated["as_of"],
                            evaluated["prosperity_score"],
                            evaluated["inflection_stage"],
                            result_text,
                            now,
                            owner,
                            evaluated["industry_code"],
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO industry_dossiers (
                            id, owner, industry_code, industry_name, template_key,
                            as_of, prosperity_score, inflection_stage, result_json,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            dossier_id,
                            owner,
                            evaluated["industry_code"],
                            evaluated["industry_name"],
                            evaluated["template_key"],
                            evaluated["as_of"],
                            evaluated["prosperity_score"],
                            evaluated["inflection_stage"],
                            result_text,
                            created_at,
                            now,
                        ),
                    )
        finally:
            conn.close()

        log.info(
            "industry_dossier_upserted owner=%s code=%s template=%s stage=%s",
            owner,
            evaluated["industry_code"],
            evaluated["template_key"],
            evaluated["inflection_stage"],
        )
        return evaluated

    def list_dossiers(
        self,
        owner: str,
        *,
        template_key: str | None = None,
        inflection_stage: str | None = None,
    ) -> list[dict[str, Any]]:
        conn = _connect_db(self.store_root)
        try:
            clauses = ["owner = ?"]
            params: list[Any] = [owner]
            if template_key:
                clauses.append("template_key = ?")
                params.append(template_key.strip().lower())
            if inflection_stage:
                clauses.append("inflection_stage = ?")
                params.append(inflection_stage.strip().lower())
            sql = (
                f"SELECT result_json FROM industry_dossiers "
                f"WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC"
            )
            rows = conn.execute(sql, params).fetchall()
            return [json.loads(r["result_json"]) for r in rows]
        finally:
            conn.close()

    def overview(self, owner: str) -> dict[str, Any]:
        dossiers = self.list_dossiers(owner)
        stage_counts = {stage: 0 for stage in INFLECTION_STAGES}
        for d in dossiers:
            st = d.get("inflection_stage")
            if st in stage_counts:
                stage_counts[st] += 1
        return {
            "dossier_count": len(dossiers),
            "stage_counts": stage_counts,
            "template_count": len(INDUSTRY_TEMPLATES),
            "recent": dossiers[:5],
        }
