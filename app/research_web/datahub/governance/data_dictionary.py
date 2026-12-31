"""Global Standard Data Dictionary and L0-L5 Source Maturity State Machine (R14)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from core.observability import get_logger

log = get_logger(__name__)

DictionaryDomain = Literal[
    "equities",
    "financials",
    "macro",
    "bonds",
    "funds",
    "announcements",
    "events",
]
MaturityStage = Literal["L0", "L1", "L2", "L3", "L4", "L5"]

STAGE_ORDER: tuple[MaturityStage, ...] = ("L0", "L1", "L2", "L3", "L4", "L5")
STAGE_LABELS: dict[MaturityStage, str] = {
    "L0": "candidate",
    "L1": "parsed",
    "L2": "contract_tested",
    "L3": "shadow_verified",
    "L4": "admitted",
    "L5": "production_default",
}
STAGE_INDEX: dict[MaturityStage, int] = {stage: idx for idx, stage in enumerate(STAGE_ORDER)}
VALID_DOMAINS = frozenset(
    {"equities", "financials", "macro", "bonds", "funds", "announcements", "events"}
)


class DataDictionaryError(ValueError):
    """Raised when a dictionary lookup or registration violates contract rules."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class MaturityTransitionError(ValueError):
    """Raised when an L0-L5 maturity transition fails gate or ordering checks."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        missing_gates: Sequence[str] = (),
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.missing_gates = tuple(missing_gates)


@dataclass(frozen=True)
class DictionaryField:
    """Canonical field specification in the global Standard Data Dictionary."""

    field_code: str
    domain: DictionaryDomain
    name_zh: str
    name_en: str
    data_type: str
    unit: str
    currency_rule: str
    adjustment_semantics: str
    pit_semantics: str
    aliases: tuple[str, ...] = ()
    non_equivalent_with: tuple[str, ...] = ()
    version: str = "1.0.0"
    domain_extensions: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.field_code or "." not in self.field_code:
            raise DataDictionaryError(
                "invalid_field_code", "field_code 必须采用 <domain>.<name> 格式"
            )
        if self.domain not in VALID_DOMAINS:
            raise DataDictionaryError("invalid_domain", f"不支持的数据字典域: {self.domain}")

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["aliases"] = list(self.aliases)
        payload["non_equivalent_with"] = list(self.non_equivalent_with)
        return payload


# Canonical cross-domain Standard Data Dictionary covering all 7 required domains.
CANONICAL_DICTIONARY_FIELDS: tuple[DictionaryField, ...] = (
    # --- Equities ---
    DictionaryField(
        field_code="equities.open",
        domain="equities",
        name_zh="开盘价",
        name_en="Open Price",
        data_type="decimal",
        unit="currency_per_share",
        currency_rule="instrument_trading_currency",
        adjustment_semantics="raw_unadjusted_default_explicit_qfq_hfq",
        pit_semantics="trade_date_session_open_immutable",
        aliases=("open", "开盘", "OPEN", "S_DQ_OPEN"),
        domain_extensions={"supports_adjustment": ("none", "qfq", "hfq")},
    ),
    DictionaryField(
        field_code="equities.close",
        domain="equities",
        name_zh="收盘价",
        name_en="Close Price",
        data_type="decimal",
        unit="currency_per_share",
        currency_rule="instrument_trading_currency",
        adjustment_semantics="raw_unadjusted_default_explicit_qfq_hfq",
        pit_semantics="trade_date_session_close_immutable",
        aliases=("close", "收盘", "CLOSE", "S_DQ_CLOSE"),
        domain_extensions={"supports_adjustment": ("none", "qfq", "hfq")},
    ),
    DictionaryField(
        field_code="equities.volume",
        domain="equities",
        name_zh="成交量",
        name_en="Trading Volume",
        data_type="decimal",
        unit="shares",
        currency_rule="not_applicable",
        adjustment_semantics="unadjusted_actual_shares",
        pit_semantics="trade_date_session_close_immutable",
        aliases=("volume", "vol", "成交量", "S_DQ_VOLUME"),
        domain_extensions={"lot_conversion_note": "CN A-share 1 lot = 100 shares"},
    ),
    DictionaryField(
        field_code="equities.amount",
        domain="equities",
        name_zh="成交额",
        name_en="Turnover Amount",
        data_type="decimal",
        unit="CNY",
        currency_rule="instrument_trading_currency",
        adjustment_semantics="unadjusted_actual_cash_turnover",
        pit_semantics="trade_date_session_close_immutable",
        aliases=("amount", "turnover", "成交额", "S_DQ_AMOUNT"),
    ),
    DictionaryField(
        field_code="equities.adj_factor",
        domain="equities",
        name_zh="复权因子",
        name_en="Adjustment Factor",
        data_type="decimal",
        unit="ratio",
        currency_rule="not_applicable",
        adjustment_semantics="cumulative_corporate_action_multiplier",
        pit_semantics="effective_ex_dividend_date_with_version",
        aliases=("adj_factor", "复权因子", "S_DQ_ADJFACTOR"),
        domain_extensions={"qfq_formula": "P(t)*A(t)/A(as_of)", "hfq_formula": "P(t)*A(t)/A(ipo)"},
    ),
    DictionaryField(
        field_code="equities.turnover_rate",
        domain="equities",
        name_zh="换手率",
        name_en="Turnover Rate",
        data_type="decimal",
        unit="ratio",
        currency_rule="not_applicable",
        adjustment_semantics="not_applicable",
        pit_semantics="trade_date_float_shares_pit",
        aliases=("turnover_rate", "换手率", "TURN"),
    ),
    # --- Financials ---
    DictionaryField(
        field_code="financials.revenue",
        domain="financials",
        name_zh="营业收入",
        name_en="Operating Revenue",
        data_type="decimal",
        unit="CNY",
        currency_rule="reporting_currency_with_explicit_iso",
        adjustment_semantics="statement_consolidation_and_period_explicit",
        pit_semantics="bitemporal_report_period_and_disclosure_ts",
        aliases=("revenue", "oper_rev", "营业收入", "营收"),
        non_equivalent_with=("financials.total_operating_revenue",),
        domain_extensions={
            "scopes": ("consolidated", "parent"),
            "periods": ("ytd", "single_q", "ttm"),
        },
    ),
    DictionaryField(
        field_code="financials.total_operating_revenue",
        domain="financials",
        name_zh="营业总收入",
        name_en="Total Operating Revenue",
        data_type="decimal",
        unit="CNY",
        currency_rule="reporting_currency_with_explicit_iso",
        adjustment_semantics="statement_consolidation_and_period_explicit",
        pit_semantics="bitemporal_report_period_and_disclosure_ts",
        aliases=("total_revenue", "tot_oper_rev", "营业总收入"),
        non_equivalent_with=("financials.revenue",),
    ),
    DictionaryField(
        field_code="financials.net_profit",
        domain="financials",
        name_zh="净利润（含少数股东损益）",
        name_en="Net Profit (Total incl. Minority Interest)",
        data_type="decimal",
        unit="CNY",
        currency_rule="reporting_currency_with_explicit_iso",
        adjustment_semantics="statement_consolidation_and_period_explicit",
        pit_semantics="bitemporal_report_period_and_disclosure_ts",
        aliases=("net_profit", "net_income_total", "净利润"),
        non_equivalent_with=(
            "financials.net_profit_parent",
            "financials.net_profit_deducted",
        ),
    ),
    DictionaryField(
        field_code="financials.net_profit_parent",
        domain="financials",
        name_zh="归母净利润",
        name_en="Net Profit Attributable to Parent",
        data_type="decimal",
        unit="CNY",
        currency_rule="reporting_currency_with_explicit_iso",
        adjustment_semantics="statement_consolidation_and_period_explicit",
        pit_semantics="bitemporal_report_period_and_disclosure_ts",
        aliases=(
            "net_profit_parent",
            "n_income_attr_p",
            "归母净利润",
            "归属于母公司所有者的净利润",
        ),
        non_equivalent_with=("financials.net_profit", "financials.net_profit_deducted"),
    ),
    DictionaryField(
        field_code="financials.net_profit_deducted",
        domain="financials",
        name_zh="扣非归母净利润",
        name_en="Net Profit Attributable to Parent ex. Non-Recurring Items",
        data_type="decimal",
        unit="CNY",
        currency_rule="reporting_currency_with_explicit_iso",
        adjustment_semantics="statement_consolidation_and_period_explicit",
        pit_semantics="bitemporal_report_period_and_disclosure_ts",
        aliases=("net_profit_deducted", "profit_dedt", "扣非净利润", "扣非归母净利润"),
        non_equivalent_with=("financials.net_profit", "financials.net_profit_parent"),
    ),
    DictionaryField(
        field_code="financials.roe_ttm",
        domain="financials",
        name_zh="净资产收益率（TTM）",
        name_en="Return on Equity (TTM)",
        data_type="decimal",
        unit="ratio",
        currency_rule="not_applicable",
        adjustment_semantics="parent_equity_average_ttm_formula",
        pit_semantics="bitemporal_report_period_and_disclosure_ts",
        aliases=("roe_ttm", "ROE", "净资产收益率"),
    ),
    DictionaryField(
        field_code="financials.total_assets",
        domain="financials",
        name_zh="资产总计",
        name_en="Total Assets",
        data_type="decimal",
        unit="CNY",
        currency_rule="reporting_currency_with_explicit_iso",
        adjustment_semantics="statement_consolidation_explicit",
        pit_semantics="bitemporal_report_period_and_disclosure_ts",
        aliases=("total_assets", "tot_assets", "总资产", "资产总计"),
    ),
    # --- Macro ---
    DictionaryField(
        field_code="macro.gdp_yoy",
        domain="macro",
        name_zh="GDP 同比增速",
        name_en="GDP YoY Growth",
        data_type="decimal",
        unit="percent",
        currency_rule="not_applicable",
        adjustment_semantics="constant_price_real_yoy",
        pit_semantics="official_release_timestamp_with_vintage",
        aliases=("gdp_yoy", "GDP同比", "国内生产总值同比"),
    ),
    DictionaryField(
        field_code="macro.cpi_yoy",
        domain="macro",
        name_zh="CPI 同比",
        name_en="CPI YoY Inflation",
        data_type="decimal",
        unit="percent",
        currency_rule="not_applicable",
        adjustment_semantics="headline_non_seasonally_adjusted_default",
        pit_semantics="official_release_timestamp_with_vintage",
        aliases=("cpi_yoy", "CPI同比", "居民消费价格指数同比"),
    ),
    DictionaryField(
        field_code="macro.lpr_1y",
        domain="macro",
        name_zh="1 年期贷款市场报价利率（LPR）",
        name_en="1Y Loan Prime Rate (LPR)",
        data_type="decimal",
        unit="percent",
        currency_rule="CNY",
        adjustment_semantics="not_applicable",
        pit_semantics="official_pboc_release_0915_cst",
        aliases=("lpr_1y", "1年期LPR", "LPR1Y"),
    ),
    # --- Bonds ---
    DictionaryField(
        field_code="bonds.ytm",
        domain="bonds",
        name_zh="到期收益率",
        name_en="Yield to Maturity",
        data_type="decimal",
        unit="percent",
        currency_rule="bond_denomination_currency",
        adjustment_semantics="day_count_convention_explicit",
        pit_semantics="trade_date_valuation_close_pit",
        aliases=("ytm", "到期收益率", "YIELD_CNBD"),
    ),
    DictionaryField(
        field_code="bonds.clean_price",
        domain="bonds",
        name_zh="债券净价",
        name_en="Clean Price",
        data_type="decimal",
        unit="currency_per_100_par",
        currency_rule="bond_denomination_currency",
        adjustment_semantics="excluding_accrued_interest",
        pit_semantics="trade_date_valuation_close_pit",
        aliases=("clean_price", "净价", "CLEANPRICE"),
    ),
    DictionaryField(
        field_code="bonds.duration_modified",
        domain="bonds",
        name_zh="修正久期",
        name_en="Modified Duration",
        data_type="decimal",
        unit="years",
        currency_rule="not_applicable",
        adjustment_semantics="option_free_modified_duration",
        pit_semantics="trade_date_valuation_close_pit",
        aliases=("mod_duration", "修正久期", "MODIDURA"),
    ),
    # --- Funds ---
    DictionaryField(
        field_code="funds.nav_unit",
        domain="funds",
        name_zh="基金单位净值",
        name_en="Fund Unit NAV",
        data_type="decimal",
        unit="currency_per_unit",
        currency_rule="fund_share_class_currency",
        adjustment_semantics="unadjusted_unit_nav",
        pit_semantics="nav_date_and_disclosure_timestamp",
        aliases=("nav", "unit_nav", "单位净值", "NAV"),
        non_equivalent_with=("funds.nav_accumulated",),
    ),
    DictionaryField(
        field_code="funds.nav_accumulated",
        domain="funds",
        name_zh="基金累计净值",
        name_en="Fund Accumulated NAV",
        data_type="decimal",
        unit="currency_per_unit",
        currency_rule="fund_share_class_currency",
        adjustment_semantics="cumulative_dividend_added_nav",
        pit_semantics="nav_date_and_disclosure_timestamp",
        aliases=("acc_nav", "accumulated_nav", "累计净值", "NAV_ACC"),
        non_equivalent_with=("funds.nav_unit",),
    ),
    DictionaryField(
        field_code="funds.aum",
        domain="funds",
        name_zh="基金资产净值规模",
        name_en="Fund Assets Under Management",
        data_type="decimal",
        unit="CNY",
        currency_rule="fund_reporting_currency",
        adjustment_semantics="not_applicable",
        pit_semantics="bitemporal_report_period_and_disclosure_ts",
        aliases=("aum", "fund_size", "基金规模"),
    ),
    # --- Announcements ---
    DictionaryField(
        field_code="announcements.filing_published_at",
        domain="announcements",
        name_zh="公告正式发布时间",
        name_en="Announcement Official Published Timestamp",
        data_type="timestamp_utc",
        unit="iso8601_utc",
        currency_rule="not_applicable",
        adjustment_semantics="not_applicable",
        pit_semantics="authoritative_exchange_disclosure_instant",
        aliases=("published_at", "ann_date", "公告时间", "披露时间"),
    ),
    DictionaryField(
        field_code="announcements.title",
        domain="announcements",
        name_zh="公告标题",
        name_en="Announcement Title",
        data_type="string",
        unit="text",
        currency_rule="not_applicable",
        adjustment_semantics="not_applicable",
        pit_semantics="immutable_filing_metadata",
        aliases=("ann_title", "公告标题"),
    ),
    # --- Events ---
    DictionaryField(
        field_code="events.ex_dividend_date",
        domain="events",
        name_zh="除权除息日",
        name_en="Ex-Dividend Date",
        data_type="date",
        unit="iso_date",
        currency_rule="not_applicable",
        adjustment_semantics="exchange_market_calendar_date",
        pit_semantics="known_at_implementation_announcement_ts",
        aliases=("ex_date", "除权除息日", "EX_DIV_DATE"),
    ),
    DictionaryField(
        field_code="events.earnings_release_at",
        domain="events",
        name_zh="业绩发布时点",
        name_en="Earnings Release Timestamp",
        data_type="timestamp_utc",
        unit="iso8601_utc",
        currency_rule="not_applicable",
        adjustment_semantics="not_applicable",
        pit_semantics="scheduled_vs_actual_release_separated",
        aliases=("earnings_at", "业绩发布时间", "财报披露时点"),
    ),
)


class StandardDataDictionary:
    """Global Standard Data Dictionary supporting domain-specific extensions."""

    def __init__(
        self,
        seed_fields: Sequence[DictionaryField] = CANONICAL_DICTIONARY_FIELDS,
    ) -> None:
        self._fields: dict[str, DictionaryField] = {item.field_code: item for item in seed_fields}

    def get(self, field_code: str) -> DictionaryField | None:
        return self._fields.get(str(field_code or "").strip())

    def require(self, field_code: str) -> DictionaryField:
        item = self.get(field_code)
        if item is None:
            raise DataDictionaryError("dictionary_field_not_found", f"未找到标准字段: {field_code}")
        return item

    def list_fields(
        self,
        *,
        domain: DictionaryDomain | None = None,
        query: str | None = None,
    ) -> list[DictionaryField]:
        items = list(self._fields.values())
        if domain is not None:
            if domain not in VALID_DOMAINS:
                raise DataDictionaryError("invalid_domain", f"不支持的数据字典域: {domain}")
            items = [item for item in items if item.domain == domain]
        if query:
            needle = query.strip().casefold()
            items = [
                item
                for item in items
                if needle in item.field_code.casefold()
                or needle in item.name_zh.casefold()
                or needle in item.name_en.casefold()
                or any(needle in alias.casefold() for alias in item.aliases)
            ]
        return sorted(items, key=lambda item: item.field_code)

    def register_extension(self, definition: DictionaryField) -> DictionaryField:
        """Register a new domain-extended canonical field without clobbering existing definitions."""
        if definition.field_code in self._fields:
            raise DataDictionaryError(
                "dictionary_field_exists",
                f"标准字段已存在，不能静默覆盖: {definition.field_code}",
            )
        self._fields[definition.field_code] = definition
        log.info(
            "data_dictionary_extension_registered",
            field_code=definition.field_code,
            domain=definition.domain,
        )
        return definition

    def lookup_alias(self, alias_or_code: str) -> dict[str, Any]:
        """Resolve an alias or field code and explicitly disclose non-equivalent near matches."""
        token = str(alias_or_code or "").strip()
        if not token:
            raise DataDictionaryError("empty_alias", "查询词不能为空")
        exact = self._fields.get(token)
        if exact is not None:
            return {
                "query": token,
                "status": "exact_code",
                "matches": [exact.to_dict()],
                "non_equivalent_warnings": list(exact.non_equivalent_with),
            }
        lowered = token.casefold()
        matches = [
            item
            for item in self._fields.values()
            if item.name_zh.casefold() == lowered
            or item.name_en.casefold() == lowered
            or any(alias.casefold() == lowered for alias in item.aliases)
        ]
        if not matches:
            return {
                "query": token,
                "status": "not_found",
                "matches": [],
                "non_equivalent_warnings": [],
            }
        warnings: list[str] = []
        for match in matches:
            for other in match.non_equivalent_with:
                if other not in warnings:
                    warnings.append(other)
        status = "matched" if len(matches) == 1 else "ambiguous_candidates"
        return {
            "query": token,
            "status": status,
            "matches": [item.to_dict() for item in sorted(matches, key=lambda x: x.field_code)],
            "non_equivalent_warnings": warnings,
        }


@dataclass(frozen=True)
class MaturityRecord:
    """Persisted maturity state for a single (source_id, capability_id) pair."""

    source_id: str
    capability_id: str
    stage: MaturityStage
    stage_label: str
    auto_selection_eligible: bool
    is_production_default: bool
    suspended: bool
    approved_by: str | None
    approval_reason: str | None
    gate_evidence: dict[str, Any]
    updated_at: str
    history: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["history"] = list(self.history)
        return payload


class SourceMaturityStateMachine:
    """L0 -> L1 -> L2 -> L3 -> L4 -> L5 source capability maturity state machine (lazy SQLite)."""

    def __init__(self, db_path: Path | None = None) -> None:
        # Strict lazy SQLite initialization: ZERO filesystem I/O in __init__.
        self._db_path = Path(db_path) if db_path is not None else None
        self._memory: dict[tuple[str, str], MaturityRecord] = {}

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS source_maturity_states (
                source_id TEXT NOT NULL,
                capability_id TEXT NOT NULL,
                stage TEXT NOT NULL,
                suspended INTEGER NOT NULL,
                approved_by TEXT,
                approval_reason TEXT,
                gate_evidence_json TEXT NOT NULL,
                history_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (source_id, capability_id)
            )
            """)

    def _row_to_record(self, row: tuple[Any, ...]) -> MaturityRecord:
        stage: MaturityStage = row[2]
        suspended = bool(row[3])
        return MaturityRecord(
            source_id=row[0],
            capability_id=row[1],
            stage=stage,
            stage_label=STAGE_LABELS[stage],
            auto_selection_eligible=(STAGE_INDEX[stage] >= STAGE_INDEX["L4"] and not suspended),
            is_production_default=(stage == "L5" and not suspended),
            suspended=suspended,
            approved_by=row[4],
            approval_reason=row[5],
            gate_evidence=json.loads(row[6]),
            history=tuple(json.loads(row[7])),
            updated_at=row[8],
        )

    def get_state(self, source_id: str, capability_id: str) -> MaturityRecord | None:
        src = str(source_id or "").strip()
        cap = str(capability_id or "").strip()
        if not src or not cap:
            raise MaturityTransitionError(
                "invalid_capability_key", "source_id 与 capability_id 不能为空"
            )
        if self._db_path is not None and self._db_path.is_file():
            try:
                with closing(sqlite3.connect(self._db_path)) as conn:
                    exists = conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name='source_maturity_states'"
                    ).fetchone()
                    if exists is not None:
                        row = conn.execute(
                            """
                            SELECT source_id, capability_id, stage, suspended, approved_by,
                                   approval_reason, gate_evidence_json, history_json, updated_at
                            FROM source_maturity_states
                            WHERE source_id = ? AND capability_id = ?
                            """,
                            (src, cap),
                        ).fetchone()
                        if row is not None:
                            return self._row_to_record(row)
            except sqlite3.Error as exc:
                log.error("maturity_db_read_failed", error_type=type(exc).__name__)
                raise MaturityTransitionError(
                    "maturity_store_error", "无法读取来源成熟度状态"
                ) from exc
        return self._memory.get((src, cap))

    def list_states(
        self,
        *,
        source_id: str | None = None,
        stage: MaturityStage | None = None,
    ) -> list[MaturityRecord]:
        if stage is not None and stage not in STAGE_INDEX:
            raise MaturityTransitionError("invalid_stage", f"未知成熟度阶段: {stage}")
        records: dict[tuple[str, str], MaturityRecord] = dict(self._memory)
        if self._db_path is not None and self._db_path.is_file():
            try:
                with closing(sqlite3.connect(self._db_path)) as conn:
                    exists = conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name='source_maturity_states'"
                    ).fetchone()
                    if exists is not None:
                        rows = conn.execute("""
                            SELECT source_id, capability_id, stage, suspended, approved_by,
                                   approval_reason, gate_evidence_json, history_json, updated_at
                            FROM source_maturity_states
                            """).fetchall()
                        for row in rows:
                            rec = self._row_to_record(row)
                            records[(rec.source_id, rec.capability_id)] = rec
            except sqlite3.Error as exc:
                log.error("maturity_db_list_failed", error_type=type(exc).__name__)
                raise MaturityTransitionError(
                    "maturity_store_error", "无法读取来源成熟度列表"
                ) from exc
        items = list(records.values())
        if source_id:
            target = source_id.strip()
            items = [item for item in items if item.source_id == target]
        if stage is not None:
            items = [item for item in items if item.stage == stage]
        return sorted(items, key=lambda item: (item.source_id, item.capability_id))

    def _save(self, record: MaturityRecord) -> None:
        self._memory[(record.source_id, record.capability_id)] = record
        if self._db_path is None:
            return
        try:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self._db_path)) as conn, conn:
                self._ensure_schema(conn)
                conn.execute(
                    """
                    INSERT INTO source_maturity_states (
                        source_id, capability_id, stage, suspended, approved_by,
                        approval_reason, gate_evidence_json, history_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source_id, capability_id) DO UPDATE SET
                        stage=excluded.stage,
                        suspended=excluded.suspended,
                        approved_by=excluded.approved_by,
                        approval_reason=excluded.approval_reason,
                        gate_evidence_json=excluded.gate_evidence_json,
                        history_json=excluded.history_json,
                        updated_at=excluded.updated_at
                    """,
                    (
                        record.source_id,
                        record.capability_id,
                        record.stage,
                        int(record.suspended),
                        record.approved_by,
                        record.approval_reason,
                        json.dumps(record.gate_evidence, ensure_ascii=False, sort_keys=True),
                        json.dumps(list(record.history), ensure_ascii=False),
                        record.updated_at,
                    ),
                )
        except sqlite3.Error as exc:
            log.error("maturity_db_write_failed", error_type=type(exc).__name__)
            raise MaturityTransitionError("maturity_store_error", "无法保存来源成熟度状态") from exc

    def _validate_gate_prerequisites(
        self,
        target_stage: MaturityStage,
        evidence: Mapping[str, Any],
        *,
        user_approved: bool,
        approved_by: str | None,
        approval_reason: str | None,
    ) -> list[str]:
        missing: list[str] = []
        if target_stage == "L1":
            if evidence.get("doc_parsed") is not True:
                missing.append("doc_parsed")
            schema_fields = evidence.get("schema_fields")
            if not isinstance(schema_fields, list) or not schema_fields:
                missing.append("schema_fields")
        elif target_stage == "L2":
            if evidence.get("contract_tests_passed") is not True:
                missing.append("contract_tests_passed")
            if evidence.get("field_mappings_verified") is not True:
                missing.append("field_mappings_verified")
        elif target_stage == "L3":
            sample_count = evidence.get("shadow_sample_count")
            if type(sample_count) is not int or sample_count < 1:
                missing.append("shadow_sample_count>=1")
            if evidence.get("pit_check_passed") is not True:
                missing.append("pit_check_passed")
            discrepancy = evidence.get("shadow_discrepancy_rate")
            if (
                isinstance(discrepancy, bool)
                or not isinstance(discrepancy, (int, float))
                or discrepancy < 0
                or discrepancy > 0.01
            ):
                missing.append("shadow_discrepancy_rate<=0.01")
        elif target_stage == "L4":
            if evidence.get("storage_license_checked") is not True:
                missing.append("storage_license_checked")
            if evidence.get("sample_verification_passed") is not True:
                missing.append("sample_verification_passed")
            if evidence.get("auth_scope_verified") is not True:
                missing.append("auth_scope_verified")
        elif target_stage == "L5":
            if user_approved is not True:
                missing.append("user_approved")
            if not str(approved_by or "").strip():
                missing.append("approved_by")
            if not str(approval_reason or "").strip():
                missing.append("approval_reason")
        return missing

    def transition(
        self,
        *,
        source_id: str,
        capability_id: str,
        target_stage: MaturityStage,
        evidence: Mapping[str, Any] | None = None,
        user_approved: bool = False,
        approved_by: str | None = None,
        approval_reason: str | None = None,
        reason: str = "",
        suspend: bool = False,
    ) -> MaturityRecord:
        """Advance or demote a (source_id, capability_id) maturity stage with strict gates."""
        src = str(source_id or "").strip()
        cap = str(capability_id or "").strip()
        if not src or not cap:
            raise MaturityTransitionError(
                "invalid_capability_key", "source_id 与 capability_id 不能为空"
            )
        if target_stage not in STAGE_INDEX:
            raise MaturityTransitionError("invalid_stage", f"未知成熟度阶段: {target_stage}")

        current = self.get_state(src, cap)
        now = datetime.now(UTC).isoformat()
        ev = dict(evidence or {})

        if current is None:
            if target_stage != "L0":
                raise MaturityTransitionError(
                    "illegal_stage_jump",
                    f"新能力必须先登记为 L0 (candidate)，禁止直接跳转至 {target_stage}",
                    missing_gates=("must_register_L0_first",),
                )
            record = MaturityRecord(
                source_id=src,
                capability_id=cap,
                stage="L0",
                stage_label=STAGE_LABELS["L0"],
                auto_selection_eligible=False,
                is_production_default=False,
                suspended=bool(suspend),
                approved_by=None,
                approval_reason=None,
                gate_evidence=ev,
                updated_at=now,
                history=(
                    {
                        "from_stage": None,
                        "to_stage": "L0",
                        "at": now,
                        "reason": reason or "candidate_discovered",
                    },
                ),
            )
            self._save(record)
            log.info("source_maturity_registered", source_id=src, capability_id=cap, stage="L0")
            return record

        curr_idx = STAGE_INDEX[current.stage]
        next_idx = STAGE_INDEX[target_stage]

        # Enforce strictly sequential promotion — no skipping stages!
        if next_idx > curr_idx + 1:
            raise MaturityTransitionError(
                "illegal_stage_jump",
                f"禁止跨级跃迁：{current.stage} ({STAGE_LABELS[current.stage]}) -> "
                f"{target_stage} ({STAGE_LABELS[target_stage]})，必须逐级通过门禁",
                missing_gates=(f"must_pass_{STAGE_ORDER[curr_idx + 1]}_first",),
            )

        # Forward promotion requires all target stage gate prerequisites.
        if next_idx == curr_idx + 1:
            if current.suspended:
                raise MaturityTransitionError(
                    "capability_suspended",
                    "已暂停的能力在恢复前不能晋级",
                    missing_gates=("resume_suspended_capability",),
                )
            missing = self._validate_gate_prerequisites(
                target_stage,
                ev,
                user_approved=user_approved,
                approved_by=approved_by,
                approval_reason=approval_reason,
            )
            if missing:
                code = (
                    "user_approval_required_for_l5"
                    if target_stage == "L5"
                    else "maturity_gate_prerequisites_missing"
                )
                raise MaturityTransitionError(
                    code,
                    f"晋级至 {target_stage} ({STAGE_LABELS[target_stage]}) 缺少必需门禁条件: "
                    + ", ".join(missing),
                    missing_gates=missing,
                )

        # Demotion or same-stage suspension update requires an explicit reason.
        if next_idx < curr_idx and not str(reason or "").strip():
            raise MaturityTransitionError(
                "demotion_reason_required",
                "降级来源成熟度必须提供明确原因",
                missing_gates=("reason",),
            )

        merged_evidence = {**current.gate_evidence, **ev}
        new_approved_by = (
            str(approved_by).strip()
            if target_stage == "L5"
            else (current.approved_by if next_idx >= STAGE_INDEX["L5"] else None)
        )
        new_approval_reason = (
            str(approval_reason).strip()
            if target_stage == "L5"
            else (current.approval_reason if next_idx >= STAGE_INDEX["L5"] else None)
        )
        event = {
            "from_stage": current.stage,
            "to_stage": target_stage,
            "at": now,
            "reason": reason or f"transition_{current.stage}_to_{target_stage}",
            "suspended": bool(suspend),
            "approved_by": new_approved_by,
        }
        updated = MaturityRecord(
            source_id=src,
            capability_id=cap,
            stage=target_stage,
            stage_label=STAGE_LABELS[target_stage],
            auto_selection_eligible=(next_idx >= STAGE_INDEX["L4"] and not suspend),
            is_production_default=(target_stage == "L5" and not suspend),
            suspended=bool(suspend),
            approved_by=new_approved_by,
            approval_reason=new_approval_reason,
            gate_evidence=merged_evidence,
            updated_at=now,
            history=(*current.history, event),
        )
        self._save(updated)
        log.info(
            "source_maturity_transitioned",
            source_id=src,
            capability_id=cap,
            from_stage=current.stage,
            to_stage=target_stage,
            suspended=bool(suspend),
        )
        return updated
