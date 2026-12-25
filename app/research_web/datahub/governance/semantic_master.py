"""Production Subject Master-Data, Cross-Provider Semantic Mapping, Multi-Market Calendar Verifier & NL Ambiguity Resolver (R15)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from core.observability import get_logger

log = get_logger(__name__)

SubjectKind = Literal["company", "security", "fund", "index", "bond", "futures"]
SubjectStatus = Literal["active", "renamed", "delisted"]
EquivalenceKind = Literal[
    "exact",
    "convertible",
    "conditional",
    "derived",
    "similar_not_equivalent",
    "unverified",
]
MarketCode = Literal["CN_A", "CN_BSE", "HKEX", "US_NYSE", "US_NASDAQ", "CN_FUTURES"]


class SemanticGovernanceError(ValueError):
    """Raised on invalid master-data, mapping, calendar, or NL resolution requests."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _to_decimal(value: str | float | Decimal) -> Decimal:
    if type(value) is bool:
        raise SemanticGovernanceError("invalid_numeric_value", "布尔值不能作为数值")
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise SemanticGovernanceError("invalid_numeric_value", f"非法数值: {value}") from exc
    if not dec.is_finite():
        raise SemanticGovernanceError("invalid_numeric_value", "数值必须有限")
    return dec


# ===========================================================================
# 1. Production Subject Identity Registry (Lazy SQLite)
# ===========================================================================


@dataclass(frozen=True)
class SubjectRecord:
    """Canonical entity/security master record with cross-provider aliases & history."""

    canonical_id: str
    kind: SubjectKind
    primary_name: str
    market: str
    issuer_id: str | None = None
    status: SubjectStatus = "active"
    list_date: str | None = None
    delist_date: str | None = None
    provider_aliases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    history: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "canonical_id": self.canonical_id,
            "kind": self.kind,
            "primary_name": self.primary_name,
            "market": self.market,
            "issuer_id": self.issuer_id,
            "status": self.status,
            "list_date": self.list_date,
            "delist_date": self.delist_date,
            "provider_aliases": {
                prov: list(vals) for prov, vals in sorted(self.provider_aliases.items())
            },
            "history": list(self.history),
        }


DEFAULT_SUBJECT_SEEDS: tuple[SubjectRecord, ...] = (
    SubjectRecord(
        canonical_id="sec:cn:600519.SH",
        kind="security",
        primary_name="贵州茅台",
        market="CN_A",
        issuer_id="ent:cn:600519",
        status="active",
        list_date="2001-08-27",
        provider_aliases={
            "wind": ("600519.SH",),
            "tushare": ("600519.SH",),
            "akshare": ("sh600519", "600519"),
            "tinysoft": ("SH600519",),
            "openbb": ("600519.SS",),
        },
        history=(
            {
                "event": "listed",
                "name": "贵州茅台",
                "code": "600519.SH",
                "valid_from": "2001-08-27",
                "valid_to": None,
            },
        ),
    ),
    SubjectRecord(
        canonical_id="sec:cn:300750.SZ",
        kind="security",
        primary_name="宁德时代",
        market="CN_A",
        issuer_id="ent:cn:300750",
        status="active",
        list_date="2018-06-11",
        provider_aliases={
            "wind": ("300750.SZ",),
            "tushare": ("300750.SZ",),
            "akshare": ("sz300750", "300750"),
            "tinysoft": ("SZ300750",),
            "openbb": ("300750.SZ",),
        },
        history=(
            {
                "event": "listed",
                "name": "宁德时代",
                "code": "300750.SZ",
                "valid_from": "2018-06-11",
                "valid_to": None,
            },
        ),
    ),
    SubjectRecord(
        canonical_id="sec:cn:430047.BJ",
        kind="security",
        primary_name="诺思兰德",
        market="CN_BSE",
        issuer_id="ent:cn:430047",
        status="active",
        list_date="2020-11-24",
        provider_aliases={
            "wind": ("430047.BJ",),
            "tushare": ("430047.BJ",),
            "akshare": ("bj430047", "430047"),
            "tinysoft": ("BJ430047",),
            "openbb": ("430047.BJ",),
        },
        history=(
            {
                "event": "listed",
                "name": "诺思兰德",
                "code": "430047.BJ",
                "valid_from": "2020-11-24",
                "valid_to": None,
            },
        ),
    ),
    SubjectRecord(
        canonical_id="sec:hk:00700.HK",
        kind="security",
        primary_name="腾讯控股",
        market="HKEX",
        issuer_id="ent:hk:00700",
        status="active",
        list_date="2004-06-16",
        provider_aliases={
            "wind": ("0700.HK",),
            "tushare": ("00700.HK",),
            "akshare": ("00700", "hk00700"),
            "tinysoft": ("HK00700",),
            "openbb": ("0700.HK",),
        },
        history=(
            {
                "event": "listed",
                "name": "腾讯控股",
                "code": "00700.HK",
                "valid_from": "2004-06-16",
                "valid_to": None,
            },
        ),
    ),
    SubjectRecord(
        canonical_id="sec:us:AAPL.US",
        kind="security",
        primary_name="Apple Inc.",
        market="US_NASDAQ",
        issuer_id="ent:us:AAPL",
        status="active",
        list_date="1980-12-12",
        provider_aliases={
            "wind": ("AAPL.O",),
            "tushare": ("AAPL",),
            "akshare": ("105.AAPL", "AAPL"),
            "tinysoft": ("USAAPL",),
            "openbb": ("AAPL",),
        },
        history=(
            {
                "event": "listed",
                "name": "Apple Inc.",
                "code": "AAPL",
                "valid_from": "1980-12-12",
                "valid_to": None,
            },
        ),
    ),
    SubjectRecord(
        canonical_id="sec:cn:000001.SZ",
        kind="security",
        primary_name="平安银行",
        market="CN_A",
        issuer_id="ent:cn:000001",
        status="renamed",
        list_date="1991-04-03",
        provider_aliases={
            "wind": ("000001.SZ",),
            "tushare": ("000001.SZ",),
            "akshare": ("sz000001", "000001"),
            "tinysoft": ("SZ000001",),
            "openbb": ("000001.SZ",),
        },
        history=(
            {
                "event": "listed",
                "name": "深发展A",
                "code": "000001.SZ",
                "valid_from": "1991-04-03",
                "valid_to": "2012-08-01",
            },
            {
                "event": "renamed",
                "name": "平安银行",
                "code": "000001.SZ",
                "valid_from": "2012-08-02",
                "valid_to": None,
            },
        ),
    ),
    SubjectRecord(
        canonical_id="sec:cn:600656.SH",
        kind="security",
        primary_name="退市博元",
        market="CN_A",
        issuer_id="ent:cn:600656",
        status="delisted",
        list_date="1990-12-19",
        delist_date="2016-05-12",
        provider_aliases={
            "wind": ("600656.SH",),
            "tushare": ("600656.SH",),
            "akshare": ("sh600656",),
            "tinysoft": ("SH600656",),
            "openbb": ("600656.SS",),
        },
        history=(
            {
                "event": "listed",
                "name": "*ST博元",
                "code": "600656.SH",
                "valid_from": "1990-12-19",
                "valid_to": "2016-03-28",
            },
            {
                "event": "delisted",
                "name": "退市博元",
                "code": "600656.SH",
                "valid_from": "2016-03-29",
                "valid_to": "2016-05-12",
            },
        ),
    ),
)


class SubjectIdentityRegistry:
    """Production subject_identity registry with lazy SQLite persistence (ZERO I/O in __init__)."""

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        seeds: Sequence[SubjectRecord] = DEFAULT_SUBJECT_SEEDS,
    ) -> None:
        self._db_path = Path(db_path) if db_path is not None else None
        self._seeds: dict[str, SubjectRecord] = {item.canonical_id: item for item in seeds}
        self._memory: dict[str, SubjectRecord] = {}

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS subject_identity (
                canonical_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                primary_name TEXT NOT NULL,
                market TEXT NOT NULL,
                issuer_id TEXT,
                status TEXT NOT NULL,
                list_date TEXT,
                delist_date TEXT,
                provider_aliases_json TEXT NOT NULL,
                history_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """)

    def _load_db_records(self) -> dict[str, SubjectRecord]:
        if self._db_path is None or not self._db_path.is_file():
            return {}
        try:
            with closing(sqlite3.connect(self._db_path)) as conn:
                exists = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='subject_identity'"
                ).fetchone()
                if exists is None:
                    return {}
                rows = conn.execute("""
                    SELECT canonical_id, kind, primary_name, market, issuer_id, status,
                           list_date, delist_date, provider_aliases_json, history_json
                    FROM subject_identity
                    """).fetchall()
        except sqlite3.Error as exc:
            log.error("subject_identity_db_read_failed", error_type=type(exc).__name__)
            raise SemanticGovernanceError(
                "subject_store_error", "无法读取研究对象主数据表"
            ) from exc
        records: dict[str, SubjectRecord] = {}
        for row in rows:
            raw_aliases = json.loads(row[8])
            aliases = {str(prov): tuple(str(v) for v in vals) for prov, vals in raw_aliases.items()}
            records[row[0]] = SubjectRecord(
                canonical_id=row[0],
                kind=row[1],
                primary_name=row[2],
                market=row[3],
                issuer_id=row[4],
                status=row[5],
                list_date=row[6],
                delist_date=row[7],
                provider_aliases=aliases,
                history=tuple(json.loads(row[9])),
            )
        return records

    def _all_records(self) -> dict[str, SubjectRecord]:
        merged = dict(self._seeds)
        merged.update(self._load_db_records())
        merged.update(self._memory)
        return merged

    def register_subject(self, record: SubjectRecord) -> SubjectRecord:
        """Upsert a subject master record into lazy SQLite."""
        self._memory[record.canonical_id] = record
        if self._db_path is not None:
            try:
                self._db_path.parent.mkdir(parents=True, exist_ok=True)
                with closing(sqlite3.connect(self._db_path)) as conn, conn:
                    self._ensure_schema(conn)
                    conn.execute(
                        """
                        INSERT INTO subject_identity (
                            canonical_id, kind, primary_name, market, issuer_id, status,
                            list_date, delist_date, provider_aliases_json, history_json, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(canonical_id) DO UPDATE SET
                            kind=excluded.kind,
                            primary_name=excluded.primary_name,
                            market=excluded.market,
                            issuer_id=excluded.issuer_id,
                            status=excluded.status,
                            list_date=excluded.list_date,
                            delist_date=excluded.delist_date,
                            provider_aliases_json=excluded.provider_aliases_json,
                            history_json=excluded.history_json,
                            updated_at=excluded.updated_at
                        """,
                        (
                            record.canonical_id,
                            record.kind,
                            record.primary_name,
                            record.market,
                            record.issuer_id,
                            record.status,
                            record.list_date,
                            record.delist_date,
                            json.dumps(
                                {k: list(v) for k, v in record.provider_aliases.items()},
                                ensure_ascii=False,
                                sort_keys=True,
                            ),
                            json.dumps(list(record.history), ensure_ascii=False),
                            datetime.now(UTC).isoformat(),
                        ),
                    )
            except sqlite3.Error as exc:
                log.error("subject_identity_db_write_failed", error_type=type(exc).__name__)
                raise SemanticGovernanceError(
                    "subject_store_error", "无法写入研究对象主数据表"
                ) from exc
        log.info(
            "subject_identity_registered",
            canonical_id=record.canonical_id,
            status=record.status,
        )
        return record

    def record_rename(
        self,
        canonical_id: str,
        *,
        new_name: str,
        effective_date: str,
        code: str | None = None,
    ) -> SubjectRecord:
        """Record a historical rename while preserving entity continuity."""
        records = self._all_records()
        existing = records.get(canonical_id)
        if existing is None:
            raise SemanticGovernanceError("subject_not_found", f"未找到研究对象: {canonical_id}")
        history = list(existing.history)
        if history and history[-1].get("valid_to") is None:
            prev = dict(history[-1])
            prev["valid_to"] = effective_date
            history[-1] = prev
        history.append(
            {
                "event": "renamed",
                "name": new_name,
                "code": code or (history[-1].get("code") if history else canonical_id),
                "valid_from": effective_date,
                "valid_to": None,
            }
        )
        updated = SubjectRecord(
            canonical_id=existing.canonical_id,
            kind=existing.kind,
            primary_name=new_name,
            market=existing.market,
            issuer_id=existing.issuer_id,
            status="renamed" if existing.status != "delisted" else "delisted",
            list_date=existing.list_date,
            delist_date=existing.delist_date,
            provider_aliases=existing.provider_aliases,
            history=tuple(history),
        )
        return self.register_subject(updated)

    def mark_delisted(self, canonical_id: str, *, delist_date: str) -> SubjectRecord:
        """Mark a security delisted while preserving all historical aliases and lookups."""
        records = self._all_records()
        existing = records.get(canonical_id)
        if existing is None:
            raise SemanticGovernanceError("subject_not_found", f"未找到研究对象: {canonical_id}")
        history = list(existing.history)
        history.append(
            {
                "event": "delisted",
                "name": existing.primary_name,
                "code": existing.canonical_id,
                "valid_from": delist_date,
                "valid_to": delist_date,
            }
        )
        updated = SubjectRecord(
            canonical_id=existing.canonical_id,
            kind=existing.kind,
            primary_name=existing.primary_name,
            market=existing.market,
            issuer_id=existing.issuer_id,
            status="delisted",
            list_date=existing.list_date,
            delist_date=delist_date,
            provider_aliases=existing.provider_aliases,
            history=tuple(history),
        )
        return self.register_subject(updated)

    def resolve(
        self,
        query: str,
        *,
        provider_id: str | None = None,
        as_of: str | None = None,
    ) -> dict[str, Any]:
        """Resolve canonical subject ID across provider aliases, current names, and historical names."""
        token = str(query or "").strip()
        if not token:
            raise SemanticGovernanceError("empty_subject_query", "对象查询词不能为空")
        lowered = token.casefold()
        prov_filter = provider_id.strip().casefold() if provider_id else None
        records = self._all_records()

        matches: list[tuple[SubjectRecord, str]] = []
        for rec in records.values():
            matched_via: str | None = None
            if rec.canonical_id.casefold() == lowered:
                matched_via = "canonical_id"
            elif rec.primary_name.casefold() == lowered:
                matched_via = "primary_name"
            else:
                for prov, aliases in rec.provider_aliases.items():
                    if prov_filter and prov.casefold() != prov_filter:
                        continue
                    if any(alias.casefold() == lowered for alias in aliases):
                        matched_via = f"provider_alias:{prov}"
                        break
            if matched_via is None:
                for entry in rec.history:
                    if (
                        str(entry.get("name", "")).casefold() == lowered
                        or str(entry.get("code", "")).casefold() == lowered
                    ):
                        matched_via = f"historical:{entry.get('event', 'record')}"
                        break
            if matched_via is not None:
                matches.append((rec, matched_via))

        if not matches:
            return {
                "query": token,
                "provider_id": provider_id,
                "as_of": as_of,
                "status": "not_found",
                "match": None,
                "candidates": [],
            }
        if len(matches) > 1:
            return {
                "query": token,
                "provider_id": provider_id,
                "as_of": as_of,
                "status": "ambiguous",
                "match": None,
                "candidates": [
                    {**rec.to_dict(), "matched_via": via}
                    for rec, via in sorted(matches, key=lambda pair: pair[0].canonical_id)
                ],
            }

        rec, via = matches[0]
        active_at_as_of = True
        as_of_name = rec.primary_name
        if as_of:
            if rec.list_date and as_of < rec.list_date:
                active_at_as_of = False
            if rec.delist_date and as_of > rec.delist_date:
                active_at_as_of = False
            for entry in rec.history:
                vf = entry.get("valid_from")
                vt = entry.get("valid_to")
                if vf and as_of >= vf and (vt is None or as_of <= vt):
                    as_of_name = str(entry.get("name") or rec.primary_name)
        return {
            "query": token,
            "provider_id": provider_id,
            "as_of": as_of,
            "status": "matched",
            "matched_via": via,
            "active_at_as_of": active_at_as_of,
            "name_at_as_of": as_of_name,
            "match": rec.to_dict(),
            "candidates": [],
        }


# ===========================================================================
# 2. Cross-Provider Semantic Mapping Registry (Reversible Conversions)
# ===========================================================================


@dataclass(frozen=True)
class SemanticFieldMapping:
    """Explicit reversible cross-provider semantic mapping specification."""

    provider_id: str
    source_field: str
    canonical_field_code: str
    equivalence_kind: EquivalenceKind
    unit_from: str
    unit_to: str
    scale_factor: str = "1"
    currency_from: str | None = None
    currency_to: str | None = None
    adjustment_from: str = "none"
    adjustment_to: str = "none"
    rule_version: str = "1.0.0"
    condition: str | None = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


DEFAULT_SEMANTIC_MAPPINGS: tuple[SemanticFieldMapping, ...] = (
    SemanticFieldMapping(
        provider_id="tushare",
        source_field="vol",
        canonical_field_code="equities.volume",
        equivalence_kind="convertible",
        unit_from="lots_100_shares",
        unit_to="shares",
        scale_factor="100",
        notes="Tushare 日线 vol 单位为手（100 股/手），乘以 100 换算为标准股数。",
    ),
    SemanticFieldMapping(
        provider_id="tushare",
        source_field="amount",
        canonical_field_code="equities.amount",
        equivalence_kind="convertible",
        unit_from="thousand_CNY",
        unit_to="CNY",
        scale_factor="1000",
        currency_from="CNY",
        currency_to="CNY",
        notes="Tushare 日线 amount 单位为千元，乘以 1000 换算为标准元。",
    ),
    SemanticFieldMapping(
        provider_id="wind",
        source_field="OPER_REV_WAN",
        canonical_field_code="financials.revenue",
        equivalence_kind="convertible",
        unit_from="ten_thousand_CNY",
        unit_to="CNY",
        scale_factor="10000",
        currency_from="CNY",
        currency_to="CNY",
        notes="万元口径营业收入乘以 10000 换算为元。",
    ),
    SemanticFieldMapping(
        provider_id="wind",
        source_field="NET_PROFIT_PARENT",
        canonical_field_code="financials.net_profit_parent",
        equivalence_kind="exact",
        unit_from="CNY",
        unit_to="CNY",
        scale_factor="1",
        currency_from="CNY",
        currency_to="CNY",
        notes="归母净利润精确等价映射。",
    ),
    SemanticFieldMapping(
        provider_id="akshare",
        source_field="pct_chg",
        canonical_field_code="equities.turnover_rate",
        equivalence_kind="convertible",
        unit_from="percent",
        unit_to="ratio",
        scale_factor="0.01",
        notes="百分数转小数比率，可逆系数 0.01。",
    ),
    SemanticFieldMapping(
        provider_id="openbb",
        source_field="revenue_usd",
        canonical_field_code="financials.revenue",
        equivalence_kind="conditional",
        unit_from="USD",
        unit_to="CNY",
        scale_factor="1",
        currency_from="USD",
        currency_to="CNY",
        condition="requires_explicit_fx_rate",
        notes="跨币种营业收入换算必须显式提供汇率 fx_rate 并保留原始币种血缘。",
    ),
    SemanticFieldMapping(
        provider_id="vendor_alt",
        source_field="net_profit_incl_minority",
        canonical_field_code="financials.net_profit_parent",
        equivalence_kind="similar_not_equivalent",
        unit_from="CNY",
        unit_to="CNY",
        scale_factor="1",
        notes="含少数股东损益的净利润与归母净利润语义不等价，禁止自动替换（R15）。",
    ),
)


class SemanticMappingRegistry:
    """Registry executing reversible cross-provider semantic conversions with provenance."""

    def __init__(
        self,
        seed_mappings: Sequence[SemanticFieldMapping] = DEFAULT_SEMANTIC_MAPPINGS,
    ) -> None:
        self._mappings: dict[tuple[str, str], SemanticFieldMapping] = {
            (m.provider_id, m.source_field): m for m in seed_mappings
        }

    def list_mappings(self, *, provider_id: str | None = None) -> list[SemanticFieldMapping]:
        items = list(self._mappings.values())
        if provider_id:
            items = [m for m in items if m.provider_id == provider_id.strip()]
        return sorted(items, key=lambda m: (m.provider_id, m.source_field))

    def get_mapping(self, provider_id: str, source_field: str) -> SemanticFieldMapping | None:
        return self._mappings.get((provider_id.strip(), source_field.strip()))

    def convert(
        self,
        *,
        provider_id: str,
        source_field: str,
        raw_value: str | float | Decimal,
        fx_rate: str | float | Decimal | None = None,
        adjustment_override: str | None = None,
    ) -> dict[str, Any]:
        """Convert one provider value into canonical units with exact reversible provenance."""
        mapping = self.get_mapping(provider_id, source_field)
        if mapping is None:
            raise SemanticGovernanceError(
                "semantic_mapping_not_found",
                f"未登记供应商语义映射: {provider_id}.{source_field}",
            )
        if mapping.equivalence_kind in {"similar_not_equivalent", "unverified"}:
            raise SemanticGovernanceError(
                "semantic_mapping_not_equivalent",
                f"字段 {provider_id}.{source_field} 与 {mapping.canonical_field_code} 属于 "
                f"{mapping.equivalence_kind}，禁止自动等价换算",
            )

        raw_dec = _to_decimal(raw_value)
        scale = _to_decimal(mapping.scale_factor)
        if scale <= 0:
            raise SemanticGovernanceError("invalid_scale_factor", "换算系数必须为正数")

        effective_multiplier = scale
        fx_used: str | None = None
        if (
            mapping.currency_from
            and mapping.currency_to
            and mapping.currency_from != mapping.currency_to
        ):
            if fx_rate is None:
                raise SemanticGovernanceError(
                    "fx_rate_required",
                    f"跨币种换算 {mapping.currency_from}->{mapping.currency_to} 必须显式提供 fx_rate",
                )
            fx_dec = _to_decimal(fx_rate)
            if fx_dec <= 0:
                raise SemanticGovernanceError("invalid_fx_rate", "汇率必须为正数")
            effective_multiplier = scale * fx_dec
            fx_used = str(fx_dec)

        standard_dec = raw_dec * effective_multiplier
        reconstructed_raw = standard_dec / effective_multiplier

        return {
            "provider_id": mapping.provider_id,
            "source_field": mapping.source_field,
            "canonical_field_code": mapping.canonical_field_code,
            "equivalence_kind": mapping.equivalence_kind,
            "raw_value": str(raw_dec),
            "standard_value": str(standard_dec.normalize()),
            "unit_from": mapping.unit_from,
            "unit_to": mapping.unit_to,
            "currency_from": mapping.currency_from,
            "currency_to": mapping.currency_to,
            "scale_factor": str(scale),
            "fx_rate": fx_used,
            "adjustment_from": adjustment_override or mapping.adjustment_from,
            "adjustment_to": mapping.adjustment_to,
            "reversible": True,
            "inverse_check_value": str(reconstructed_raw.normalize()),
            "reversible_formula": (
                f"standard = raw * {effective_multiplier}; raw = standard / {effective_multiplier}"
            ),
            "rule_version": mapping.rule_version,
            "provenance": {
                "provider_id": mapping.provider_id,
                "source_field": mapping.source_field,
                "rule_version": mapping.rule_version,
                "notes": mapping.notes,
            },
        }


# ===========================================================================
# 3. Multi-Market Trading Calendar Verifier
# ===========================================================================

_TZ_SHANGHAI = ZoneInfo("Asia/Shanghai")
_TZ_HONG_KONG = ZoneInfo("Asia/Hong_Kong")
_TZ_NEW_YORK = ZoneInfo("America/New_York")

# Representative statutory holiday & special-session fixtures (extensible per call).
_DEFAULT_HOLIDAYS: dict[str, frozenset[str]] = {
    "CN_A": frozenset(
        {
            "2026-01-01",
            "2026-01-02",
            "2026-02-17",
            "2026-02-18",
            "2026-02-19",
            "2026-05-01",
            "2026-10-01",
            "2026-10-02",
            "2026-10-05",
            "2026-10-06",
            "2026-10-07",
        }
    ),
    "CN_BSE": frozenset(
        {
            "2026-01-01",
            "2026-01-02",
            "2026-02-17",
            "2026-02-18",
            "2026-02-19",
            "2026-05-01",
            "2026-10-01",
            "2026-10-02",
            "2026-10-05",
            "2026-10-06",
            "2026-10-07",
        }
    ),
    "CN_FUTURES": frozenset(
        {
            "2026-01-01",
            "2026-01-02",
            "2026-02-17",
            "2026-02-18",
            "2026-02-19",
            "2026-05-01",
            "2026-10-01",
            "2026-10-02",
            "2026-10-05",
            "2026-10-06",
            "2026-10-07",
        }
    ),
    "HKEX": frozenset(
        {
            "2026-01-01",
            "2026-02-17",
            "2026-02-18",
            "2026-02-19",
            "2026-04-03",
            "2026-05-01",
            "2026-10-01",
            "2026-12-25",
        }
    ),
    "US_NYSE": frozenset(
        {
            "2026-01-01",
            "2026-01-19",
            "2026-02-16",
            "2026-04-03",
            "2026-05-25",
            "2026-06-19",
            "2026-07-03",
            "2026-09-07",
            "2026-11-26",
            "2026-12-25",
        }
    ),
    "US_NASDAQ": frozenset(
        {
            "2026-01-01",
            "2026-01-19",
            "2026-02-16",
            "2026-04-03",
            "2026-05-25",
            "2026-06-19",
            "2026-07-03",
            "2026-09-07",
            "2026-11-26",
            "2026-12-25",
        }
    ),
}

_DEFAULT_HALF_DAYS: dict[str, frozenset[str]] = {
    "HKEX": frozenset({"2026-02-16", "2026-12-24", "2026-12-31"}),
    "US_NYSE": frozenset({"2026-11-27", "2026-12-24"}),
    "US_NASDAQ": frozenset({"2026-11-27", "2026-12-24"}),
}


class TradingCalendarVerifier:
    """Deterministic multi-market calendar verifier (CN A/BSE, HK half-day/typhoon, US DST, CN futures night T+1)."""

    def _tz_for_market(self, market: MarketCode) -> ZoneInfo:
        if market in {"CN_A", "CN_BSE", "CN_FUTURES"}:
            return _TZ_SHANGHAI
        if market == "HKEX":
            return _TZ_HONG_KONG
        if market in {"US_NYSE", "US_NASDAQ"}:
            return _TZ_NEW_YORK
        raise SemanticGovernanceError("unsupported_market", f"不支持的市场代码: {market}")

    def _holidays(self, market: MarketCode, extra_holidays: Sequence[str] = ()) -> set[str]:
        return set(_DEFAULT_HOLIDAYS.get(market, frozenset())) | {
            str(d).strip() for d in extra_holidays if str(d).strip()
        }

    def _half_days(self, market: MarketCode, extra_half_days: Sequence[str] = ()) -> set[str]:
        return set(_DEFAULT_HALF_DAYS.get(market, frozenset())) | {
            str(d).strip() for d in extra_half_days if str(d).strip()
        }

    def is_trading_day(
        self,
        market: MarketCode,
        day: date,
        *,
        extra_holidays: Sequence[str] = (),
        typhoon_closures: Sequence[str] = (),
    ) -> bool:
        if day.weekday() >= 5:
            return False
        iso = day.isoformat()
        if iso in self._holidays(market, extra_holidays):
            return False
        return not (market == "HKEX" and iso in {str(d).strip() for d in typhoon_closures})

    def next_trading_day(
        self,
        market: MarketCode,
        after_day: date,
        *,
        extra_holidays: Sequence[str] = (),
        typhoon_closures: Sequence[str] = (),
    ) -> date:
        cursor = after_day + timedelta(days=1)
        for _ in range(30):
            if self.is_trading_day(
                market,
                cursor,
                extra_holidays=extra_holidays,
                typhoon_closures=typhoon_closures,
            ):
                return cursor
            cursor += timedelta(days=1)
        raise SemanticGovernanceError("calendar_horizon_exceeded", "无法在 30 天内定位下一交易日")

    def expected_trading_dates(
        self,
        market: MarketCode,
        start_date: date,
        end_date: date,
        *,
        extra_holidays: Sequence[str] = (),
        typhoon_closures: Sequence[str] = (),
    ) -> list[str]:
        if end_date < start_date:
            raise SemanticGovernanceError("invalid_date_range", "结束日期不能早于开始日期")
        result: list[str] = []
        cursor = start_date
        while cursor <= end_date:
            if self.is_trading_day(
                market,
                cursor,
                extra_holidays=extra_holidays,
                typhoon_closures=typhoon_closures,
            ):
                result.append(cursor.isoformat())
            cursor += timedelta(days=1)
        return result

    def verify_timestamp(
        self,
        *,
        market: MarketCode,
        timestamp: datetime,
        extra_holidays: Sequence[str] = (),
        extra_half_days: Sequence[str] = (),
        typhoon_closures: Sequence[str] = (),
        typhoon_morning_delayed_dates: Sequence[str] = (),
        night_session_close_hour: int = 2,
    ) -> dict[str, Any]:
        """Verify timezone-aware timestamp against market session rules & trading-day attribution."""
        if not isinstance(timestamp, datetime) or timestamp.utcoffset() is None:
            raise SemanticGovernanceError(
                "timezone_aware_timestamp_required",
                "交易日历核验要求带明确时区的 ISO 8601 时间戳",
            )
        tz = self._tz_for_market(market)
        local_dt = timestamp.astimezone(tz)
        utc_dt = timestamp.astimezone(UTC)
        local_day = local_dt.date()
        local_t = local_dt.time()
        iso_day = local_day.isoformat()
        dst_delta = local_dt.dst()
        is_dst = bool(dst_delta and dst_delta.total_seconds() > 0)
        offset_str = local_dt.strftime("%z")

        holidays = self._holidays(market, extra_holidays)
        half_days = self._half_days(market, extra_half_days)
        typhoon_closed = {str(d).strip() for d in typhoon_closures}
        typhoon_am_delay = {str(d).strip() for d in typhoon_morning_delayed_dates}

        # --- CN Commodity Futures: handle night session with T+1 trading day attribution ---
        if market == "CN_FUTURES":
            # Case A: Evening leg (21:00 - 23:59:59 CST) on a valid trading day -> attributed to T+1 trading day!
            if local_t >= time(21, 0):
                day_is_trading = self.is_trading_day(
                    market, local_day, extra_holidays=extra_holidays
                )
                # Standard CN futures rule: no night session on the evening before a statutory holiday
                next_cal_day = (local_day + timedelta(days=1)).isoformat()
                if not day_is_trading or next_cal_day in holidays:
                    return {
                        "market": market,
                        "local_time": local_dt.isoformat(),
                        "utc_time": utc_dt.isoformat(),
                        "tz_offset": offset_str,
                        "is_dst": is_dst,
                        "is_trading_day": day_is_trading,
                        "is_in_session": False,
                        "session_kind": "night_session_cancelled_pre_holiday",
                        "attributed_trading_date": None,
                        "notes": "节前或非交易日无商品期货夜盘。",
                    }
                attributed = self.next_trading_day(market, local_day, extra_holidays=extra_holidays)
                return {
                    "market": market,
                    "local_time": local_dt.isoformat(),
                    "utc_time": utc_dt.isoformat(),
                    "tz_offset": offset_str,
                    "is_dst": is_dst,
                    "is_trading_day": True,
                    "is_in_session": True,
                    "session_kind": "night_session",
                    "attributed_trading_date": attributed.isoformat(),
                    "notes": f"期货夜盘（21:00 后）按 T+1 规则归属下一交易日 {attributed.isoformat()}。",
                }

            # Case B: Post-midnight continuation leg (00:00 - night_session_close_hour:30 CST)
            if local_t <= time(night_session_close_hour, 30):
                prev_day = local_day - timedelta(days=1)
                prev_is_trading = self.is_trading_day(
                    market, prev_day, extra_holidays=extra_holidays
                )
                if prev_is_trading and iso_day not in holidays:
                    attributed = self.next_trading_day(
                        market, prev_day, extra_holidays=extra_holidays
                    )
                    return {
                        "market": market,
                        "local_time": local_dt.isoformat(),
                        "utc_time": utc_dt.isoformat(),
                        "tz_offset": offset_str,
                        "is_dst": is_dst,
                        "is_trading_day": True,
                        "is_in_session": True,
                        "session_kind": "night_session_after_midnight",
                        "attributed_trading_date": attributed.isoformat(),
                        "notes": f"期货夜盘跨零点延续段归属下一交易日 {attributed.isoformat()}。",
                    }

            # Case C: Day session
            is_td = self.is_trading_day(market, local_day, extra_holidays=extra_holidays)
            if not is_td:
                return {
                    "market": market,
                    "local_time": local_dt.isoformat(),
                    "utc_time": utc_dt.isoformat(),
                    "tz_offset": offset_str,
                    "is_dst": is_dst,
                    "is_trading_day": False,
                    "is_in_session": False,
                    "session_kind": "holiday" if iso_day in holidays else "weekend_closed",
                    "attributed_trading_date": None,
                    "notes": "非商品期货交易日。",
                }
            in_day = (time(9, 0) <= local_t <= time(11, 30)) or (
                time(13, 30) <= local_t <= time(15, 0)
            )
            return {
                "market": market,
                "local_time": local_dt.isoformat(),
                "utc_time": utc_dt.isoformat(),
                "tz_offset": offset_str,
                "is_dst": is_dst,
                "is_trading_day": True,
                "is_in_session": in_day,
                "session_kind": "day_session" if in_day else "closed",
                "attributed_trading_date": iso_day,
                "notes": "中国商品期货日盘交易时段。" if in_day else "交易日非开市时段。",
            }

        # --- HKEX: half-day & typhoon session handling ---
        if market == "HKEX":
            if iso_day in typhoon_closed:
                return {
                    "market": market,
                    "local_time": local_dt.isoformat(),
                    "utc_time": utc_dt.isoformat(),
                    "tz_offset": offset_str,
                    "is_dst": is_dst,
                    "is_trading_day": False,
                    "is_in_session": False,
                    "session_kind": "typhoon_suspended",
                    "attributed_trading_date": None,
                    "notes": "港交所因台风/黑色暴雨全天停市。",
                }
            is_td = self.is_trading_day(
                market, local_day, extra_holidays=extra_holidays, typhoon_closures=typhoon_closures
            )
            if not is_td:
                return {
                    "market": market,
                    "local_time": local_dt.isoformat(),
                    "utc_time": utc_dt.isoformat(),
                    "tz_offset": offset_str,
                    "is_dst": is_dst,
                    "is_trading_day": False,
                    "is_in_session": False,
                    "session_kind": "holiday" if iso_day in holidays else "weekend_closed",
                    "attributed_trading_date": None,
                    "notes": "港股休市。",
                }
            if iso_day in typhoon_am_delay:
                in_pm = time(13, 0) <= local_t <= time(16, 0)
                return {
                    "market": market,
                    "local_time": local_dt.isoformat(),
                    "utc_time": utc_dt.isoformat(),
                    "tz_offset": offset_str,
                    "is_dst": is_dst,
                    "is_trading_day": True,
                    "is_in_session": in_pm,
                    "session_kind": (
                        "typhoon_afternoon_only" if in_pm else "typhoon_morning_suspended"
                    ),
                    "attributed_trading_date": iso_day,
                    "notes": "八号风球上午暂停交易，下午 13:00 恢复开市。",
                }
            is_half = iso_day in half_days
            in_am = time(9, 30) <= local_t <= time(12, 0)
            in_pm = (not is_half) and (time(13, 0) <= local_t <= time(16, 0))
            if is_half:
                return {
                    "market": market,
                    "local_time": local_dt.isoformat(),
                    "utc_time": utc_dt.isoformat(),
                    "tz_offset": offset_str,
                    "is_dst": is_dst,
                    "is_trading_day": True,
                    "is_in_session": in_am,
                    "session_kind": "half_day" if in_am else "half_day_afternoon_closed",
                    "attributed_trading_date": iso_day,
                    "notes": "港股半日市（仅早盘 09:30-12:00，下午休市）。",
                }
            return {
                "market": market,
                "local_time": local_dt.isoformat(),
                "utc_time": utc_dt.isoformat(),
                "tz_offset": offset_str,
                "is_dst": is_dst,
                "is_trading_day": True,
                "is_in_session": in_am or in_pm,
                "session_kind": "morning" if in_am else ("afternoon" if in_pm else "closed"),
                "attributed_trading_date": iso_day,
                "notes": "港股正常交易日。",
            }

        # --- US Equities (NYSE / NASDAQ): DST-aware regular & half-day sessions ---
        if market in {"US_NYSE", "US_NASDAQ"}:
            is_td = self.is_trading_day(market, local_day, extra_holidays=extra_holidays)
            if not is_td:
                return {
                    "market": market,
                    "local_time": local_dt.isoformat(),
                    "utc_time": utc_dt.isoformat(),
                    "tz_offset": offset_str,
                    "is_dst": is_dst,
                    "is_trading_day": False,
                    "is_in_session": False,
                    "session_kind": "holiday" if iso_day in holidays else "weekend_closed",
                    "attributed_trading_date": None,
                    "notes": f"美股休市（{'夏令时 EDT' if is_dst else '冬令时 EST'}）。",
                }
            is_half = iso_day in half_days
            close_time = time(13, 0) if is_half else time(16, 0)
            in_session = time(9, 30) <= local_t <= close_time
            return {
                "market": market,
                "local_time": local_dt.isoformat(),
                "utc_time": utc_dt.isoformat(),
                "tz_offset": offset_str,
                "is_dst": is_dst,
                "is_trading_day": True,
                "is_in_session": in_session,
                "session_kind": (
                    ("half_day" if is_half else "regular") if in_session else "closed"
                ),
                "attributed_trading_date": iso_day,
                "notes": (
                    f"美股{'半日市 ' if is_half else ''}常规盘（{'夏令时 EDT UTC-4' if is_dst else '冬令时 EST UTC-5'}）。"
                ),
            }

        # --- CN A-Share / BSE ---
        is_td = self.is_trading_day(market, local_day, extra_holidays=extra_holidays)
        if not is_td:
            return {
                "market": market,
                "local_time": local_dt.isoformat(),
                "utc_time": utc_dt.isoformat(),
                "tz_offset": offset_str,
                "is_dst": is_dst,
                "is_trading_day": False,
                "is_in_session": False,
                "session_kind": "holiday" if iso_day in holidays else "weekend_closed",
                "attributed_trading_date": None,
                "notes": "中国 A 股/北交所休市。",
            }
        in_am = time(9, 30) <= local_t <= time(11, 30)
        in_pm = time(13, 0) <= local_t <= time(15, 0)
        return {
            "market": market,
            "local_time": local_dt.isoformat(),
            "utc_time": utc_dt.isoformat(),
            "tz_offset": offset_str,
            "is_dst": is_dst,
            "is_trading_day": True,
            "is_in_session": in_am or in_pm,
            "session_kind": "morning" if in_am else ("afternoon" if in_pm else "closed"),
            "attributed_trading_date": iso_day,
            "notes": "中国 A 股/北交所正常交易日。",
        }


# ===========================================================================
# 4. NL Ambiguity Resolver & Disclosed User Preference Memory (Lazy SQLite)
# ===========================================================================


@dataclass(frozen=True)
class AmbiguityDisclosure:
    """Explicit disclosure of how a financial NL ambiguity was resolved (never silent)."""

    dimension: str
    chosen_value: str
    resolution_source: Literal[
        "explicit",
        "locked_backtest",
        "user_preference",
        "scenario_default",
        "confirmation_required",
    ]
    alternatives: tuple[str, ...]
    impact_level: Literal["low", "medium", "high"]
    explanation: str
    disclosed_to_user: bool = True

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["alternatives"] = list(self.alternatives)
        return payload


_AMBIGUITY_RULES: tuple[dict[str, Any], ...] = (
    {
        "dimension": "price_adjustment",
        "triggers": ("股价", "价格", "K线", "走势", "涨幅", "收益", "收盘价", "复盘"),
        "explicit_tokens": {
            "qfq": ("前复权", "qfq"),
            "hfq": ("后复权", "hfq"),
            "none": ("不复权", "原始成交价", "真实成交价", "实际成交价", "未复权"),
        },
        "trade_review_tokens": ("复盘", "成交记录", "交割单"),
        "alternatives": ("前复权 (qfq)", "不复权 (none)", "后复权 (hfq)"),
        "scenario_defaults": {
            "general_research": "qfq",
            "backtest_pit": "none",
            "trade_review": "none",
        },
        "impact_level": "high",
        "explanation": "前复权适合观察连续走势，不复权保留历史真实成交价，后复权适合长期全收益对比。",
    },
    {
        "dimension": "profit_scope",
        "triggers": ("利润", "净利润", "盈利", "业绩"),
        "explicit_tokens": {
            "net_profit_deducted": ("扣非净利润", "扣非归母净利润", "扣非"),
            "net_profit_parent": ("归母净利润", "归属母公司"),
            "net_profit_total": ("含少数股东", "合并净利润总额", "总净利润"),
        },
        "alternatives": ("归母净利润", "扣非归母净利润", "净利润（含少数股东损益）"),
        "scenario_defaults": {
            "general_research": "net_profit_parent",
            "fundamental_model": "net_profit_deducted",
            "backtest_pit": "net_profit_parent",
        },
        "impact_level": "high",
        "explanation": "归母净利润衡量股东应占盈利，扣非归母净利润剔除非经常性损益，含少数股东损益净利润口径偏大。",
    },
    {
        "dimension": "statement_consolidation",
        "triggers": ("财报", "营收", "营业收入", "利润", "资产", "负债", "财务"),
        "explicit_tokens": {
            "consolidated": ("合并报表", "合并口径"),
            "parent": ("母公司报表", "母公司口径"),
        },
        "alternatives": ("合并报表 (consolidated)", "母公司报表 (parent)"),
        "scenario_defaults": {
            "general_research": "consolidated",
            "fundamental_model": "consolidated",
            "backtest_pit": "consolidated",
        },
        "impact_level": "medium",
        "explanation": "合并报表反映集团整体经营，母公司报表仅反映上市主体自身口径。",
    },
    {
        "dimension": "period_basis",
        "triggers": ("增长", "同比", "增速", "ROE", "利润", "营收"),
        "explicit_tokens": {
            "single_q": ("单季", "单季度"),
            "ttm": ("TTM", "滚动十二个月", "滚动12个月"),
            "ytd": ("累计", "年初至今", "年报"),
        },
        "alternatives": ("年度/累计 (ytd)", "单季度 (single_q)", "滚动十二个月 (ttm)"),
        "scenario_defaults": {
            "general_research": "ytd",
            "fundamental_model": "ttm",
            "backtest_pit": "ttm",
        },
        "impact_level": "medium",
        "explanation": "单季度反映边际变化，累计对应法定报告期，TTM 消除季节性便于横向比较。",
    },
)


class NLAmbiguityResolver:
    """Resolves financial NL query ambiguities with mandatory disclosure & lazy-SQLite user preferences."""

    def __init__(self, db_path: Path | None = None) -> None:
        # Strict lazy SQLite initialization: ZERO filesystem I/O in __init__.
        self._db_path = Path(db_path) if db_path is not None else None
        self._memory_prefs: dict[str, dict[str, str]] = {}

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_semantic_preferences (
                user_id TEXT NOT NULL,
                dimension TEXT NOT NULL,
                preferred_value TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, dimension)
            )
            """)

    def get_preferences(self, user_id: str) -> dict[str, str]:
        uid = str(user_id or "").strip()
        if not uid:
            return {}
        prefs: dict[str, str] = {}
        if self._db_path is not None and self._db_path.is_file():
            try:
                with closing(sqlite3.connect(self._db_path)) as conn:
                    exists = conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name='user_semantic_preferences'"
                    ).fetchone()
                    if exists is not None:
                        rows = conn.execute(
                            "SELECT dimension, preferred_value FROM user_semantic_preferences WHERE user_id = ?",
                            (uid,),
                        ).fetchall()
                        prefs.update({row[0]: row[1] for row in rows})
            except sqlite3.Error as exc:
                log.error("nl_preferences_db_read_failed", error_type=type(exc).__name__)
                raise SemanticGovernanceError(
                    "nl_pref_store_error", "无法读取用户语义偏好"
                ) from exc
        prefs.update(self._memory_prefs.get(uid, {}))
        return prefs

    def set_preference(self, user_id: str, dimension: str, preferred_value: str) -> dict[str, str]:
        uid = str(user_id or "").strip()
        dim = str(dimension or "").strip()
        val = str(preferred_value or "").strip()
        valid_dims = {rule["dimension"] for rule in _AMBIGUITY_RULES}
        if not uid:
            raise SemanticGovernanceError("invalid_user_id", "user_id 不能为空")
        if dim not in valid_dims:
            raise SemanticGovernanceError("invalid_semantic_dimension", f"不支持的语义维度: {dim}")
        if not val:
            raise SemanticGovernanceError("invalid_preferred_value", "偏好值不能为空")

        self._memory_prefs.setdefault(uid, {})[dim] = val
        if self._db_path is not None:
            try:
                self._db_path.parent.mkdir(parents=True, exist_ok=True)
                with closing(sqlite3.connect(self._db_path)) as conn, conn:
                    self._ensure_schema(conn)
                    conn.execute(
                        """
                        INSERT INTO user_semantic_preferences (user_id, dimension, preferred_value, updated_at)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(user_id, dimension) DO UPDATE SET
                            preferred_value=excluded.preferred_value,
                            updated_at=excluded.updated_at
                        """,
                        (uid, dim, val, datetime.now(UTC).isoformat()),
                    )
            except sqlite3.Error as exc:
                log.error("nl_preferences_db_write_failed", error_type=type(exc).__name__)
                raise SemanticGovernanceError(
                    "nl_pref_store_error", "无法保存用户语义偏好"
                ) from exc
        log.info("nl_semantic_preference_saved", user_id=uid, dimension=dim, value=val)
        return self.get_preferences(uid)

    def resolve(
        self,
        *,
        query: str,
        user_id: str | None = None,
        scenario: str = "general_research",
        locked_parameters: Mapping[str, str] | None = None,
        require_confirmation_on_high_impact: bool = False,
    ) -> dict[str, Any]:
        """Analyze query for financial ambiguities; always return explicit structured disclosures."""
        text = str(query or "").strip()
        if not text:
            raise SemanticGovernanceError("empty_nl_query", "自然语言查询不能为空")

        user_prefs = self.get_preferences(user_id) if user_id else {}
        locked = dict(locked_parameters or {})
        resolved_params: dict[str, str] = {}
        disclosures: list[AmbiguityDisclosure] = []
        requires_confirmation = False

        for rule in _AMBIGUITY_RULES:
            dim = rule["dimension"]
            if not any(trigger.casefold() in text.casefold() for trigger in rule["triggers"]):
                continue

            # 1. Locked backtest/strategy parameters take strict precedence (cannot be silently overwritten).
            if dim in locked:
                chosen = locked[dim]
                resolved_params[dim] = chosen
                disclosures.append(
                    AmbiguityDisclosure(
                        dimension=dim,
                        chosen_value=chosen,
                        resolution_source="locked_backtest",
                        alternatives=rule["alternatives"],
                        impact_level=rule["impact_level"],
                        explanation=f"严格沿用策略/回测锁定参数 {chosen}，禁止单次自然语言静默改写。",
                    )
                )
                continue

            # 2. Explicit instruction in query (never mutates saved long-term user preferences).
            explicit_match: str | None = None
            for val, tokens in rule["explicit_tokens"].items():
                if any(tok.casefold() in text.casefold() for tok in tokens):
                    explicit_match = val
                    break
            if explicit_match is not None:
                resolved_params[dim] = explicit_match
                disclosures.append(
                    AmbiguityDisclosure(
                        dimension=dim,
                        chosen_value=explicit_match,
                        resolution_source="explicit",
                        alternatives=rule["alternatives"],
                        impact_level=rule["impact_level"],
                        explanation=f"按本次明确指令采用 {explicit_match}（临时指令不修改长期偏好）。",
                    )
                )
                continue

            # Special R15 rule: trade execution review must use actual unadjusted price.
            if dim == "price_adjustment" and any(
                tok in text for tok in rule.get("trade_review_tokens", ())
            ):
                resolved_params[dim] = "none"
                disclosures.append(
                    AmbiguityDisclosure(
                        dimension=dim,
                        chosen_value="none",
                        resolution_source="scenario_default",
                        alternatives=rule["alternatives"],
                        impact_level="high",
                        explanation="交易复盘须使用历史实际成交价（不复权 none），复权走势不可替代成交价。",
                    )
                )
                continue

            # 3. Saved per-user preference (MUST be explicitly disclosed!).
            if dim in user_prefs:
                chosen = user_prefs[dim]
                resolved_params[dim] = chosen
                disclosures.append(
                    AmbiguityDisclosure(
                        dimension=dim,
                        chosen_value=chosen,
                        resolution_source="user_preference",
                        alternatives=rule["alternatives"],
                        impact_level=rule["impact_level"],
                        explanation=(
                            f"已沿用用户保存的长期偏好 {chosen}（显式披露；备选口径: "
                            + " / ".join(rule["alternatives"])
                            + "）。"
                        ),
                    )
                )
                continue

            # 4. High-impact confirmation gate vs disclosed scenario default.
            default_val = rule["scenario_defaults"].get(
                scenario, next(iter(rule["scenario_defaults"].values()))
            )
            if require_confirmation_on_high_impact and rule["impact_level"] == "high":
                requires_confirmation = True
                resolved_params[dim] = default_val
                disclosures.append(
                    AmbiguityDisclosure(
                        dimension=dim,
                        chosen_value=default_val,
                        resolution_source="confirmation_required",
                        alternatives=rule["alternatives"],
                        impact_level="high",
                        explanation=(
                            f"该口径对结论影响显著且未指定，建议确认（当前候选默认: {default_val}；"
                            + rule["explanation"]
                            + "）。"
                        ),
                    )
                )
            else:
                resolved_params[dim] = default_val
                disclosures.append(
                    AmbiguityDisclosure(
                        dimension=dim,
                        chosen_value=default_val,
                        resolution_source="scenario_default",
                        alternatives=rule["alternatives"],
                        impact_level=rule["impact_level"],
                        explanation=(
                            f"按场景 {scenario} 默认采用 {default_val} 并显式披露：{rule['explanation']}"
                        ),
                    )
                )

        return {
            "query": text,
            "user_id": user_id,
            "scenario": scenario,
            "resolved_parameters": resolved_params,
            "requires_confirmation": requires_confirmation,
            "silent_guessing_prevented": True,
            "disclosures": [item.to_dict() for item in disclosures],
        }
