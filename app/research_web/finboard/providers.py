"""DataHub snapshot and local CSV/JSON providers for topic dashboards."""

from __future__ import annotations

import csv
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)
MAX_LOCAL_ROWS = 5000


@dataclass(frozen=True)
class SnapshotPayload:
    source: str
    dataset: str
    rows: list[dict[str, Any]]
    snapshot_id: str | None = None
    as_of: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class RwbDataHubProvider:
    """Consume immutable DataHub snapshot files or call a DataHub executor."""

    def __init__(self, executor: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None):
        self._executor = executor

    def load_snapshot_dir(self, snapshot_dir: Path) -> SnapshotPayload:
        """Load immutable rows.json and manifest.json produced by RWB DataHub."""
        manifest_path = snapshot_dir / "manifest.json"
        rows_path = snapshot_dir / "rows.json"
        if not rows_path.is_file():
            raise FileNotFoundError(f"datahub_snapshot_rows_missing:{rows_path}")
        raw_rows = json.loads(rows_path.read_text(encoding="utf-8"))
        if not isinstance(raw_rows, list):
            raise TypeError("datahub_snapshot_rows_invalid")
        rows = [item for item in raw_rows[:MAX_LOCAL_ROWS] if isinstance(item, dict)]
        manifest: dict[str, Any] = {}
        if manifest_path.is_file():
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                manifest = loaded
        source = str(manifest.get("source") or manifest.get("provider_id") or "rwb_datahub")
        dataset = str(manifest.get("capability") or manifest.get("dataset") or snapshot_dir.name)
        log.info("finboard_datahub_snapshot_loaded", source=source, rows=len(rows))
        return SnapshotPayload(
            source=source,
            dataset=dataset,
            rows=rows,
            snapshot_id=manifest.get("snapshot_id") or manifest.get("id"),
            as_of=manifest.get("as_of") or manifest.get("fetched_at"),
            metadata=manifest,
        )

    def execute_tool(self, tool_name: str, arguments: dict[str, Any]) -> SnapshotPayload:
        """Invoke a configured DataHub tool executor and wrap rows into SnapshotPayload."""
        if self._executor is None:
            raise RuntimeError("datahub_executor_not_configured")
        response = self._executor(tool_name, arguments)
        if not isinstance(response, dict):
            raise TypeError("datahub_executor_response_invalid")
        rows_raw = response.get("rows") or response.get("sample_rows") or []
        rows = [item for item in rows_raw[:MAX_LOCAL_ROWS] if isinstance(item, dict)]
        log.info("finboard_datahub_tool_executed", tool=tool_name, rows=len(rows))
        return SnapshotPayload(
            source=str(response.get("source") or "rwb_datahub"),
            dataset=tool_name,
            rows=rows,
            snapshot_id=response.get("snapshot_id"),
            as_of=response.get("as_of"),
            metadata={k: v for k, v in response.items() if k not in {"rows", "sample_rows"}},
        )


class LocalDatasetProvider:
    """Read local CSV or JSON datasets for offline dashboard prototyping."""

    def load_file(self, path: Path) -> SnapshotPayload:
        if not path.is_file():
            raise FileNotFoundError(f"local_dataset_missing:{path}")
        suffix = path.suffix.lower()
        if suffix == ".csv":
            with path.open("r", encoding="utf-8", newline="") as handle:
                rows = [dict(row) for _, row in zip(range(MAX_LOCAL_ROWS), csv.DictReader(handle))]
        elif suffix == ".json":
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                rows = [item for item in loaded[:MAX_LOCAL_ROWS] if isinstance(item, dict)]
            elif isinstance(loaded, dict) and isinstance(loaded.get("rows"), list):
                rows = [item for item in loaded["rows"][:MAX_LOCAL_ROWS] if isinstance(item, dict)]
            else:
                raise ValueError("local_json_dataset_invalid")
        else:
            raise ValueError(f"unsupported_local_dataset_format:{suffix}")
        log.info("finboard_local_dataset_loaded", path=path.name, rows=len(rows))
        return SnapshotPayload(source="local_file", dataset=path.stem, rows=rows)


class UnifiedLakeProvider:
    """Read PIT-safe series directly from Option-A unified local SQLite lake."""

    def __init__(
        self,
        *,
        db_path: Path | str | None = None,
        wiki_root: Path | str | None = None,
        datahub_executor: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        from ..research_skills.unified_store_adapter import UnifiedStoreAdapter

        self._adapter = UnifiedStoreAdapter(
            db_path=db_path,
            wiki_root=wiki_root,
            datahub_executor=datahub_executor,
        )

    @property
    def adapter(self) -> Any:
        return self._adapter

    def load_stock_bars(
        self,
        symbol: str,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        adjust: str = "qfq",
        as_of: str | None = None,
        limit: int = 260,
    ) -> SnapshotPayload:
        rows = self._adapter.read_adjusted_bars(
            symbol,
            start_date=start_date,
            end_date=end_date,
            adjust=adjust,
            as_of=as_of,
            limit=limit,
        )[:MAX_LOCAL_ROWS]
        latest_date = str(rows[-1]["trade_date"]) if rows else as_of
        log.info("finboard_unified_lake_bars_loaded", symbol=symbol, rows=len(rows))
        return SnapshotPayload(
            source="option_a_unified_lake",
            dataset=f"bars_daily_raw:{symbol}:{adjust}",
            rows=rows,
            as_of=latest_date,
            metadata={"symbol": symbol, "adjust": adjust, "pit_verified": True},
        )

    def load_macro_series(
        self,
        series_id: str,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        as_of: str | None = None,
        limit: int = 500,
    ) -> SnapshotPayload:
        rows = self._adapter.read_macro_series(
            series_id,
            start_date=start_date,
            end_date=end_date,
            as_of=as_of,
            limit=limit,
        )[:MAX_LOCAL_ROWS]
        latest_date = str(rows[-1]["date"]) if rows else as_of
        log.info("finboard_unified_lake_macro_loaded", series_id=series_id, rows=len(rows))
        return SnapshotPayload(
            source="option_a_unified_lake",
            dataset=f"macro_series_pit:{series_id}",
            rows=rows,
            as_of=latest_date,
            metadata={"series_id": series_id, "pit_verified": True},
        )

    def load_market_regime(
        self,
        *,
        as_of: str | None = None,
        limit: int = 120,
    ) -> SnapshotPayload:
        rows = self._adapter.read_market_regime(as_of=as_of, limit=limit)[:MAX_LOCAL_ROWS]
        latest_date = str(rows[-1]["trade_date"]) if rows else as_of
        log.info("finboard_unified_lake_regime_loaded", rows=len(rows))
        return SnapshotPayload(
            source="option_a_unified_lake",
            dataset="market_regime_daily",
            rows=rows,
            as_of=latest_date,
            metadata={"pit_verified": True},
        )

    def load_lhb(
        self,
        symbol: str | None = None,
        *,
        as_of: str | None = None,
        limit: int = 200,
    ) -> SnapshotPayload:
        rows = self._adapter.read_lhb_rows(symbol=symbol, as_of=as_of, limit=limit)[:MAX_LOCAL_ROWS]
        latest_date = str(rows[0]["trade_date"]) if rows else as_of
        return SnapshotPayload(
            source="option_a_unified_lake",
            dataset=f"flow_margin_pit:{symbol or 'ALL'}",
            rows=rows,
            as_of=latest_date,
            metadata={"symbol": symbol or "ALL", "pit_verified": True},
        )
