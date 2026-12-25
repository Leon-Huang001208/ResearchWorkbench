"""Per-provider/endpoint storage license policy table and fail-closed write-back evaluator (R4.2)."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from core.observability import get_logger

log = get_logger(__name__)

StorageClass = Literal[
    "persist_allowed",
    "cache_ttl_only",
    "pass_through_only",
    "prohibited",
]
RedistributionScope = Literal["private", "team", "external_forbidden"]
WriteBackTarget = Literal["local_research_db", "short_term_cache", "session_ephemeral"]
WriteBackAction = Literal[
    "persist_to_research_db",
    "write_short_term_cache",
    "downgrade_to_cache_ttl",
    "ephemeral_only",
    "pass_through_only",
    "quarantine_or_reject",
    "reject",
]

_VALID_STORAGE_CLASSES = frozenset(
    {"persist_allowed", "cache_ttl_only", "pass_through_only", "prohibited"}
)
_VALID_SCOPES = frozenset({"private", "team", "external_forbidden"})
_VALID_TARGETS = frozenset({"local_research_db", "short_term_cache", "session_ephemeral"})


class StorageLicenseError(ValueError):
    """Raised when a storage license policy or write-back request is invalid."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _clean_key(value: str, field_name: str) -> str:
    cleaned = str(value or "").strip()
    if not cleaned or len(cleaned) > 120:
        raise StorageLicenseError(f"invalid_{field_name}", f"无效的 {field_name}")
    return cleaned


@dataclass(frozen=True)
class StorageLicensePolicy:
    """Canonical storage and redistribution contract for one provider endpoint."""

    provider_id: str
    endpoint_id: str
    storage_class: StorageClass
    redistribution_scope: RedistributionScope
    max_retention_days: int
    license_basis: str
    allow_backtest_archive: bool = False
    allow_export: bool = False
    notes: str = ""

    def __post_init__(self) -> None:
        _clean_key(self.provider_id, "provider_id")
        _clean_key(self.endpoint_id, "endpoint_id")
        if self.storage_class not in _VALID_STORAGE_CLASSES:
            raise StorageLicenseError("invalid_storage_class", "无效的存储许可分级")
        if self.redistribution_scope not in _VALID_SCOPES:
            raise StorageLicenseError("invalid_redistribution_scope", "无效的分发范围")
        if type(self.max_retention_days) is not int or self.max_retention_days < 0:
            raise StorageLicenseError("invalid_max_retention_days", "保留天数须为非负整数")
        if (
            self.storage_class in {"pass_through_only", "prohibited"}
            and self.max_retention_days != 0
        ):
            raise StorageLicenseError(
                "invalid_retention_for_non_persistent_class",
                "仅透传或禁止存储策略的保留天数必须为 0",
            )
        if not str(self.license_basis or "").strip():
            raise StorageLicenseError("missing_license_basis", "必须声明许可依据")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class WriteBackDecision:
    """Deterministic fail-closed classification for an incoming dataset write-back."""

    allowed: bool
    action: WriteBackAction
    provider_id: str
    endpoint_id: str
    intended_target: WriteBackTarget
    storage_class: str
    redistribution_scope: str | None
    effective_retention_days: int
    recommended_target: WriteBackTarget | None
    license_basis: str | None
    reason: str
    policy_matched: bool
    matched_endpoint: str | None = None
    allow_backtest_archive: bool = False
    allow_export: bool = False
    quality_issues: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["quality_issues"] = list(self.quality_issues)
        return data


# Canonical default policy table covering core RWB providers and endpoints.
DEFAULT_STORAGE_POLICIES: tuple[StorageLicensePolicy, ...] = (
    StorageLicensePolicy(
        provider_id="baostock",
        endpoint_id="*",
        storage_class="persist_allowed",
        redistribution_scope="team",
        max_retention_days=3650,
        license_basis="public_research_api_non_commercial_archive",
        allow_backtest_archive=True,
        allow_export=True,
        notes="历史日线/复权因子/财报允许长期落库与 PIT 回测归档。",
    ),
    StorageLicensePolicy(
        provider_id="akshare",
        endpoint_id="stock_daily",
        storage_class="persist_allowed",
        redistribution_scope="private",
        max_retention_days=1825,
        license_basis="open_source_public_market_data_personal_research",
        allow_backtest_archive=True,
        allow_export=True,
        notes="公开市场历史日线允许本地研究落库，须保留来源血缘。",
    ),
    StorageLicensePolicy(
        provider_id="akshare",
        endpoint_id="realtime_quote",
        storage_class="cache_ttl_only",
        redistribution_scope="private",
        max_retention_days=1,
        license_basis="public_realtime_quote_short_cache_only",
        allow_backtest_archive=False,
        allow_export=False,
        notes="盘中实时快照仅允许短期缓存，不进入长期历史表。",
    ),
    StorageLicensePolicy(
        provider_id="tushare",
        endpoint_id="*",
        storage_class="persist_allowed",
        redistribution_scope="private",
        max_retention_days=3650,
        license_basis="tushare_token_holder_personal_research_license",
        allow_backtest_archive=True,
        allow_export=False,
        notes="按账号积分授权落库，禁止对外再分发。",
    ),
    StorageLicensePolicy(
        provider_id="wind",
        endpoint_id="wsd",
        storage_class="persist_allowed",
        redistribution_scope="external_forbidden",
        max_retention_days=1825,
        license_basis="wind_terminal_seat_local_research_cache_clause",
        allow_backtest_archive=True,
        allow_export=False,
        notes="Wind 历史序列仅限授权席位内部研究缓存与回测，严禁外部再分发。",
    ),
    StorageLicensePolicy(
        provider_id="wind",
        endpoint_id="edb",
        storage_class="persist_allowed",
        redistribution_scope="external_forbidden",
        max_retention_days=1825,
        license_basis="wind_edb_internal_research_clause",
        allow_backtest_archive=True,
        allow_export=False,
        notes="Wind 宏观 EDB 仅限内部研究落库，禁止外发。",
    ),
    StorageLicensePolicy(
        provider_id="wind",
        endpoint_id="wsq",
        storage_class="pass_through_only",
        redistribution_scope="external_forbidden",
        max_retention_days=0,
        license_basis="wind_realtime_display_only_no_persistence",
        allow_backtest_archive=False,
        allow_export=False,
        notes="Wind 实时行情仅允许内存透传展示，禁止写盘或落库。",
    ),
    StorageLicensePolicy(
        provider_id="tinysoft",
        endpoint_id="kline",
        storage_class="persist_allowed",
        redistribution_scope="external_forbidden",
        max_retention_days=1825,
        license_basis="tinysoft_licensed_account_local_research",
        allow_backtest_archive=True,
        allow_export=False,
        notes="天软历史行情与复权因子限本席位内部存储与回测。",
    ),
    StorageLicensePolicy(
        provider_id="tinysoft",
        endpoint_id="realtime_quote",
        storage_class="cache_ttl_only",
        redistribution_scope="private",
        max_retention_days=1,
        license_basis="tinysoft_realtime_short_ttl_cache",
        allow_backtest_archive=False,
        allow_export=False,
        notes="天软实时报价仅短期缓存。",
    ),
    StorageLicensePolicy(
        provider_id="openbb",
        endpoint_id="*",
        storage_class="cache_ttl_only",
        redistribution_scope="private",
        max_retention_days=30,
        license_basis="openbb_aggregated_upstream_ttl_cache",
        allow_backtest_archive=False,
        allow_export=False,
        notes="OpenBB 上游聚合接口默认按 30 天 TTL 短期缓存。",
    ),
    StorageLicensePolicy(
        provider_id="ext_finance_mcp",
        endpoint_id="stock_kline",
        storage_class="cache_ttl_only",
        redistribution_scope="private",
        max_retention_days=7,
        license_basis="external_mcp_contract_ephemeral_cache",
        allow_backtest_archive=False,
        allow_export=False,
        notes="外部金融 MCP 日线仅短期缓存，不自动作为长期回测库。",
    ),
    StorageLicensePolicy(
        provider_id="gjresearch",
        endpoint_id="*",
        storage_class="persist_allowed",
        redistribution_scope="external_forbidden",
        max_retention_days=730,
        license_basis="broker_research_internal_archive_only",
        allow_backtest_archive=True,
        allow_export=False,
        notes="国金研究数据限内部归档，严禁对外再分发。",
    ),
    StorageLicensePolicy(
        provider_id="nyfed",
        endpoint_id="*",
        storage_class="persist_allowed",
        redistribution_scope="team",
        max_retention_days=3650,
        license_basis="official_public_central_bank_reference_data",
        allow_backtest_archive=True,
        allow_export=True,
        notes="纽约联储官方公开利率与参考数据。",
    ),
    StorageLicensePolicy(
        provider_id="bea",
        endpoint_id="*",
        storage_class="persist_allowed",
        redistribution_scope="team",
        max_retention_days=3650,
        license_basis="official_us_public_domain_macro_statistics",
        allow_backtest_archive=True,
        allow_export=True,
        notes="美国商务部 BEA 官方公开宏观统计数据。",
    ),
    StorageLicensePolicy(
        provider_id="kapsarc",
        endpoint_id="*",
        storage_class="persist_allowed",
        redistribution_scope="team",
        max_retention_days=3650,
        license_basis="official_public_energy_open_data",
        allow_backtest_archive=True,
        allow_export=True,
        notes="KAPSARC 官方公开能源数据集。",
    ),
    StorageLicensePolicy(
        provider_id="web_search",
        endpoint_id="*",
        storage_class="cache_ttl_only",
        redistribution_scope="private",
        max_retention_days=7,
        license_basis="transient_web_search_snippet_cache",
        allow_backtest_archive=False,
        allow_export=False,
        notes="网页检索结果仅作为 C 级临时缓存，到期自动清理。",
    ),
    StorageLicensePolicy(
        provider_id="proprietary_terminal",
        endpoint_id="restricted_feed",
        storage_class="prohibited",
        redistribution_scope="external_forbidden",
        max_retention_days=0,
        license_basis="vendor_contract_explicitly_prohibits_storage",
        allow_backtest_archive=False,
        allow_export=False,
        notes="明确禁止任何磁盘缓存与数据库落库。",
    ),
)


class StorageLicenseRegistry:
    """Lazy-SQLite backed per-provider/endpoint storage license policy registry."""

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        seed_policies: Sequence[StorageLicensePolicy] = DEFAULT_STORAGE_POLICIES,
    ) -> None:
        # Strict lazy SQLite initialization: ZERO filesystem I/O in __init__.
        self._db_path = Path(db_path) if db_path is not None else None
        self._seeds: dict[tuple[str, str], StorageLicensePolicy] = {
            (policy.provider_id, policy.endpoint_id): policy for policy in seed_policies
        }
        self._memory_overrides: dict[tuple[str, str], StorageLicensePolicy] = {}

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS storage_license_policies (
                provider_id TEXT NOT NULL,
                endpoint_id TEXT NOT NULL,
                storage_class TEXT NOT NULL,
                redistribution_scope TEXT NOT NULL,
                max_retention_days INTEGER NOT NULL,
                license_basis TEXT NOT NULL,
                allow_backtest_archive INTEGER NOT NULL,
                allow_export INTEGER NOT NULL,
                notes TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (provider_id, endpoint_id)
            )
            """)

    def _load_db_overrides(self) -> dict[tuple[str, str], StorageLicensePolicy]:
        if self._db_path is None or not self._db_path.is_file():
            return {}
        try:
            with closing(sqlite3.connect(self._db_path)) as conn:
                row = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='storage_license_policies'"
                ).fetchone()
                if row is None:
                    return {}
                rows = conn.execute("""
                    SELECT provider_id, endpoint_id, storage_class, redistribution_scope,
                           max_retention_days, license_basis, allow_backtest_archive,
                           allow_export, notes
                    FROM storage_license_policies
                    """).fetchall()
        except sqlite3.Error as exc:
            log.error("storage_license_db_read_failed", error_type=type(exc).__name__)
            raise StorageLicenseError(
                "storage_license_store_error", "无法读取存储许可策略库"
            ) from exc
        result: dict[tuple[str, str], StorageLicensePolicy] = {}
        for item in rows:
            policy = StorageLicensePolicy(
                provider_id=item[0],
                endpoint_id=item[1],
                storage_class=item[2],
                redistribution_scope=item[3],
                max_retention_days=int(item[4]),
                license_basis=item[5],
                allow_backtest_archive=bool(item[6]),
                allow_export=bool(item[7]),
                notes=item[8],
            )
            result[(policy.provider_id, policy.endpoint_id)] = policy
        return result

    def upsert_policy(self, policy: StorageLicensePolicy) -> StorageLicensePolicy:
        """Persist or register a reviewed per-provider/endpoint storage license policy."""
        key = (policy.provider_id, policy.endpoint_id)
        if self._db_path is not None:
            try:
                self._db_path.parent.mkdir(parents=True, exist_ok=True)
                with closing(sqlite3.connect(self._db_path)) as conn, conn:
                    self._ensure_schema(conn)
                    conn.execute(
                        """
                        INSERT INTO storage_license_policies (
                            provider_id, endpoint_id, storage_class, redistribution_scope,
                            max_retention_days, license_basis, allow_backtest_archive,
                            allow_export, notes, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(provider_id, endpoint_id) DO UPDATE SET
                            storage_class=excluded.storage_class,
                            redistribution_scope=excluded.redistribution_scope,
                            max_retention_days=excluded.max_retention_days,
                            license_basis=excluded.license_basis,
                            allow_backtest_archive=excluded.allow_backtest_archive,
                            allow_export=excluded.allow_export,
                            notes=excluded.notes,
                            updated_at=excluded.updated_at
                        """,
                        (
                            policy.provider_id,
                            policy.endpoint_id,
                            policy.storage_class,
                            policy.redistribution_scope,
                            policy.max_retention_days,
                            policy.license_basis,
                            int(policy.allow_backtest_archive),
                            int(policy.allow_export),
                            policy.notes,
                            datetime.now(UTC).isoformat(),
                        ),
                    )
            except sqlite3.Error as exc:
                log.error("storage_license_db_write_failed", error_type=type(exc).__name__)
                raise StorageLicenseError(
                    "storage_license_store_error", "无法写入存储许可策略库"
                ) from exc
        self._memory_overrides[key] = policy
        log.info(
            "storage_license_policy_upserted",
            provider_id=policy.provider_id,
            endpoint_id=policy.endpoint_id,
            storage_class=policy.storage_class,
        )
        return policy

    def _effective_policies(self) -> dict[tuple[str, str], StorageLicensePolicy]:
        merged = dict(self._seeds)
        merged.update(self._load_db_overrides())
        merged.update(self._memory_overrides)
        return merged

    def list_policies(self, *, provider_id: str | None = None) -> list[StorageLicensePolicy]:
        merged = self._effective_policies()
        items = list(merged.values())
        if provider_id is not None:
            target = _clean_key(provider_id, "provider_id")
            items = [item for item in items if item.provider_id == target]
        return sorted(items, key=lambda item: (item.provider_id, item.endpoint_id))

    def resolve_policy(self, provider_id: str, endpoint_id: str) -> StorageLicensePolicy | None:
        """Resolve exact (provider, endpoint) first, then provider wildcard '*', else None."""
        provider = _clean_key(provider_id, "provider_id")
        endpoint = _clean_key(endpoint_id, "endpoint_id")
        merged = self._effective_policies()
        exact = merged.get((provider, endpoint))
        if exact is not None:
            return exact
        return merged.get((provider, "*"))

    def evaluate_write_back(
        self,
        *,
        provider_id: str,
        endpoint_id: str,
        intended_target: WriteBackTarget = "local_research_db",
        requested_retention_days: int | None = None,
        requested_scope: RedistributionScope = "private",
        requested_external_export: bool = False,
        quality_passed: bool = True,
        long_term_research_value: bool = True,
        is_realtime: bool = False,
        quality_issues: Sequence[str] = (),
    ) -> WriteBackDecision:
        """Auto-classify incoming dataset write-back; FAIL CLOSED when prohibited or unknown."""
        provider = _clean_key(provider_id, "provider_id")
        endpoint = _clean_key(endpoint_id, "endpoint_id")
        if intended_target not in _VALID_TARGETS:
            raise StorageLicenseError("invalid_intended_target", "无效的写入目标")
        if requested_scope not in _VALID_SCOPES:
            raise StorageLicenseError("invalid_requested_scope", "无效的请求分发范围")
        if requested_retention_days is not None and (
            type(requested_retention_days) is not int or requested_retention_days < 0
        ):
            raise StorageLicenseError(
                "invalid_requested_retention_days", "请求保留天数须为非负整数"
            )

        issues_tuple = tuple(str(item).strip() for item in quality_issues if str(item).strip())
        policy = self.resolve_policy(provider, endpoint)

        # 1. Fail closed on unknown license — never default to allow persistence!
        if policy is None:
            log.warning(
                "storage_license_unknown_rejected",
                provider_id=provider,
                endpoint_id=endpoint,
                intended_target=intended_target,
            )
            return WriteBackDecision(
                allowed=False,
                action="reject",
                provider_id=provider,
                endpoint_id=endpoint,
                intended_target=intended_target,
                storage_class="unknown",
                redistribution_scope=None,
                effective_retention_days=0,
                recommended_target=None,
                license_basis=None,
                reason="unknown_storage_license_fail_closed",
                policy_matched=False,
                matched_endpoint=None,
                allow_backtest_archive=False,
                allow_export=False,
                quality_issues=issues_tuple,
            )

        # 2. Explicitly prohibited storage blocks ALL persistence and disk caching.
        if policy.storage_class == "prohibited":
            log.warning(
                "storage_license_prohibited_rejected",
                provider_id=provider,
                endpoint_id=endpoint,
                intended_target=intended_target,
            )
            return WriteBackDecision(
                allowed=False,
                action="reject",
                provider_id=provider,
                endpoint_id=endpoint,
                intended_target=intended_target,
                storage_class=policy.storage_class,
                redistribution_scope=policy.redistribution_scope,
                effective_retention_days=0,
                recommended_target=None,
                license_basis=policy.license_basis,
                reason="storage_prohibited_by_license",
                policy_matched=True,
                matched_endpoint=policy.endpoint_id,
                allow_backtest_archive=False,
                allow_export=False,
                quality_issues=issues_tuple,
            )

        # 3. Redistribution & external export checks (fail closed).
        if requested_external_export and (
            not policy.allow_export or policy.redistribution_scope == "external_forbidden"
        ):
            return WriteBackDecision(
                allowed=False,
                action="reject",
                provider_id=provider,
                endpoint_id=endpoint,
                intended_target=intended_target,
                storage_class=policy.storage_class,
                redistribution_scope=policy.redistribution_scope,
                effective_retention_days=0,
                recommended_target=None,
                license_basis=policy.license_basis,
                reason="external_redistribution_forbidden",
                policy_matched=True,
                matched_endpoint=policy.endpoint_id,
                allow_backtest_archive=policy.allow_backtest_archive,
                allow_export=policy.allow_export,
                quality_issues=issues_tuple,
            )

        if policy.redistribution_scope == "private" and requested_scope == "team":
            return WriteBackDecision(
                allowed=False,
                action="reject",
                provider_id=provider,
                endpoint_id=endpoint,
                intended_target=intended_target,
                storage_class=policy.storage_class,
                redistribution_scope=policy.redistribution_scope,
                effective_retention_days=0,
                recommended_target=None,
                license_basis=policy.license_basis,
                reason="redistribution_scope_exceeded",
                policy_matched=True,
                matched_endpoint=policy.endpoint_id,
                allow_backtest_archive=policy.allow_backtest_archive,
                allow_export=policy.allow_export,
                quality_issues=issues_tuple,
            )

        # 4. pass_through_only permits in-memory session use only, never disk/DB write-back.
        if policy.storage_class == "pass_through_only":
            if intended_target == "session_ephemeral":
                return WriteBackDecision(
                    allowed=True,
                    action="ephemeral_only",
                    provider_id=provider,
                    endpoint_id=endpoint,
                    intended_target=intended_target,
                    storage_class=policy.storage_class,
                    redistribution_scope=policy.redistribution_scope,
                    effective_retention_days=0,
                    recommended_target="session_ephemeral",
                    license_basis=policy.license_basis,
                    reason="pass_through_ephemeral_allowed",
                    policy_matched=True,
                    matched_endpoint=policy.endpoint_id,
                    allow_backtest_archive=False,
                    allow_export=False,
                    quality_issues=issues_tuple,
                )
            return WriteBackDecision(
                allowed=False,
                action="pass_through_only",
                provider_id=provider,
                endpoint_id=endpoint,
                intended_target=intended_target,
                storage_class=policy.storage_class,
                redistribution_scope=policy.redistribution_scope,
                effective_retention_days=0,
                recommended_target="session_ephemeral",
                license_basis=policy.license_basis,
                reason="pass_through_only_blocks_persistence",
                policy_matched=True,
                matched_endpoint=policy.endpoint_id,
                allow_backtest_archive=False,
                allow_export=False,
                quality_issues=issues_tuple,
            )

        # 5. Retention bound check (fail closed when requested exceeds policy maximum).
        if (
            requested_retention_days is not None
            and requested_retention_days > policy.max_retention_days
        ):
            return WriteBackDecision(
                allowed=False,
                action="reject",
                provider_id=provider,
                endpoint_id=endpoint,
                intended_target=intended_target,
                storage_class=policy.storage_class,
                redistribution_scope=policy.redistribution_scope,
                effective_retention_days=0,
                recommended_target=None,
                license_basis=policy.license_basis,
                reason="retention_exceeds_license_limit",
                policy_matched=True,
                matched_endpoint=policy.endpoint_id,
                allow_backtest_archive=policy.allow_backtest_archive,
                allow_export=policy.allow_export,
                quality_issues=issues_tuple,
            )

        effective_days = (
            requested_retention_days
            if requested_retention_days is not None
            else policy.max_retention_days
        )

        # 6. cache_ttl_only rejects permanent DB writes and restricts to TTL cache / ephemeral.
        if policy.storage_class == "cache_ttl_only":
            if intended_target == "local_research_db":
                return WriteBackDecision(
                    allowed=False,
                    action="downgrade_to_cache_ttl",
                    provider_id=provider,
                    endpoint_id=endpoint,
                    intended_target=intended_target,
                    storage_class=policy.storage_class,
                    redistribution_scope=policy.redistribution_scope,
                    effective_retention_days=effective_days,
                    recommended_target="short_term_cache",
                    license_basis=policy.license_basis,
                    reason="license_allows_short_term_cache_only",
                    policy_matched=True,
                    matched_endpoint=policy.endpoint_id,
                    allow_backtest_archive=False,
                    allow_export=policy.allow_export,
                    quality_issues=issues_tuple,
                )
            if intended_target == "session_ephemeral":
                return WriteBackDecision(
                    allowed=True,
                    action="ephemeral_only",
                    provider_id=provider,
                    endpoint_id=endpoint,
                    intended_target=intended_target,
                    storage_class=policy.storage_class,
                    redistribution_scope=policy.redistribution_scope,
                    effective_retention_days=0,
                    recommended_target="session_ephemeral",
                    license_basis=policy.license_basis,
                    reason="ephemeral_use_permitted",
                    policy_matched=True,
                    matched_endpoint=policy.endpoint_id,
                    allow_backtest_archive=False,
                    allow_export=policy.allow_export,
                    quality_issues=issues_tuple,
                )
            return WriteBackDecision(
                allowed=True,
                action="write_short_term_cache",
                provider_id=provider,
                endpoint_id=endpoint,
                intended_target=intended_target,
                storage_class=policy.storage_class,
                redistribution_scope=policy.redistribution_scope,
                effective_retention_days=effective_days,
                recommended_target="short_term_cache",
                license_basis=policy.license_basis,
                reason="short_term_cache_ttl_allowed",
                policy_matched=True,
                matched_endpoint=policy.endpoint_id,
                allow_backtest_archive=False,
                allow_export=policy.allow_export,
                quality_issues=issues_tuple,
            )

        # 7. persist_allowed: apply R4.2 quality gate & research value classification.
        if intended_target == "session_ephemeral":
            return WriteBackDecision(
                allowed=True,
                action="ephemeral_only",
                provider_id=provider,
                endpoint_id=endpoint,
                intended_target=intended_target,
                storage_class=policy.storage_class,
                redistribution_scope=policy.redistribution_scope,
                effective_retention_days=0,
                recommended_target="session_ephemeral",
                license_basis=policy.license_basis,
                reason="ephemeral_use_permitted",
                policy_matched=True,
                matched_endpoint=policy.endpoint_id,
                allow_backtest_archive=policy.allow_backtest_archive,
                allow_export=policy.allow_export,
                quality_issues=issues_tuple,
            )

        if intended_target == "local_research_db":
            if not quality_passed or issues_tuple:
                return WriteBackDecision(
                    allowed=False,
                    action="quarantine_or_reject",
                    provider_id=provider,
                    endpoint_id=endpoint,
                    intended_target=intended_target,
                    storage_class=policy.storage_class,
                    redistribution_scope=policy.redistribution_scope,
                    effective_retention_days=0,
                    recommended_target="session_ephemeral",
                    license_basis=policy.license_basis,
                    reason="quality_gate_failed_blocks_db_write_back",
                    policy_matched=True,
                    matched_endpoint=policy.endpoint_id,
                    allow_backtest_archive=policy.allow_backtest_archive,
                    allow_export=policy.allow_export,
                    quality_issues=issues_tuple,
                )
            if not long_term_research_value or is_realtime:
                ttl_days = min(effective_days, 7 if not is_realtime else 1)
                return WriteBackDecision(
                    allowed=False,
                    action="downgrade_to_cache_ttl",
                    provider_id=provider,
                    endpoint_id=endpoint,
                    intended_target=intended_target,
                    storage_class=policy.storage_class,
                    redistribution_scope=policy.redistribution_scope,
                    effective_retention_days=ttl_days,
                    recommended_target="short_term_cache",
                    license_basis=policy.license_basis,
                    reason=(
                        "realtime_payload_routed_to_cache"
                        if is_realtime
                        else "non_long_term_payload_routed_to_cache"
                    ),
                    policy_matched=True,
                    matched_endpoint=policy.endpoint_id,
                    allow_backtest_archive=policy.allow_backtest_archive,
                    allow_export=policy.allow_export,
                    quality_issues=issues_tuple,
                )
            return WriteBackDecision(
                allowed=True,
                action="persist_to_research_db",
                provider_id=provider,
                endpoint_id=endpoint,
                intended_target=intended_target,
                storage_class=policy.storage_class,
                redistribution_scope=policy.redistribution_scope,
                effective_retention_days=effective_days,
                recommended_target="local_research_db",
                license_basis=policy.license_basis,
                reason="persist_allowed_and_quality_verified",
                policy_matched=True,
                matched_endpoint=policy.endpoint_id,
                allow_backtest_archive=policy.allow_backtest_archive,
                allow_export=policy.allow_export,
                quality_issues=issues_tuple,
            )

        # short_term_cache under persist_allowed
        return WriteBackDecision(
            allowed=True,
            action="write_short_term_cache",
            provider_id=provider,
            endpoint_id=endpoint,
            intended_target=intended_target,
            storage_class=policy.storage_class,
            redistribution_scope=policy.redistribution_scope,
            effective_retention_days=min(effective_days, 30),
            recommended_target="short_term_cache",
            license_basis=policy.license_basis,
            reason="short_term_cache_allowed",
            policy_matched=True,
            matched_endpoint=policy.endpoint_id,
            allow_backtest_archive=policy.allow_backtest_archive,
            allow_export=policy.allow_export,
            quality_issues=issues_tuple,
        )
