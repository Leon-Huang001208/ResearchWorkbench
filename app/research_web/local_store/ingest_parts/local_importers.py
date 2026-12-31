"""Strictly read-only local cache, SQLite state, and ZQ archive importers."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..models import LocalRecord, LocalStoreError, canonical_json_bytes, sha256_hex
from .common import (
    _open_ro_sqlite_external,
    _read_bytes_ro,
    _safe_date_str,
    _safe_utc_iso,
    _utc_now,
)
from .registry import (
    _SHANGHAI_TZ,
    DATASET_REGISTRY,
    DEFAULT_DATA_HOME,
    DEFAULT_ZQ_ARCHIVE_ROOT,
    IngestOutcome,
)

log = get_logger(__name__)


def import_local_market_cache(
    data_home: Path | None = None,
    *,
    ingested_at: datetime | None = None,
) -> IngestOutcome:
    """Read-only import of `<data_home>/market-cache/*.json` via O_RDONLY."""
    base = Path(data_home) if data_home is not None else DEFAULT_DATA_HOME
    cache_dir = base / "market-cache"
    if not cache_dir.exists() or cache_dir.is_symlink() or not cache_dir.is_dir():
        return IngestOutcome(
            status="skipped_unconfigured",
            scope_key="market-cache",
            error_code="local_source_missing",
            error_message="market-cache directory not found",
        )

    ingested_iso = _utc_now((lambda: ingested_at) if ingested_at else None).isoformat()
    spec = DATASET_REGISTRY["market_quotes_indices.market_overview"]
    records: list[LocalRecord] = []
    raw_payloads: dict[str, bytes] = {}
    seen_pks: set[tuple[str, ...]] = set()

    for json_path in sorted(cache_dir.glob("*.json")):
        if json_path.is_symlink() or not json_path.is_file():
            continue
        try:
            raw_bytes = _read_bytes_ro(json_path)
            payload = json.loads(raw_bytes.decode("utf-8"))
        except (OSError, ValueError, UnicodeError, LocalStoreError) as exc:
            log.warning(
                "local_market_cache_file_skipped", file=json_path.name, error=type(exc).__name__
            )
            continue
        if not isinstance(payload, dict):
            continue
        snapshot_key = str(payload.get("key") or json_path.stem)
        current = payload.get("current")
        if not isinstance(current, dict):
            continue

        raw_hash = sha256_hex(raw_bytes)
        raw_payloads[raw_hash] = raw_bytes
        snap_id = str(current.get("snapshot_id") or raw_hash[:16])
        default_date = _safe_date_str(
            (current.get("summary") or {}).get("quote_trade_date")
            or current.get("as_of")
            or current.get("retrieved_at"),
            fallback=ingested_iso[:10],
        )
        rows = current.get("rows")
        if not isinstance(rows, list) or not rows:
            rows = [{"summary": current.get("summary") or {}}]

        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            item_key = str(
                row.get("asset")
                or row.get("board_id")
                or row.get("index_id")
                or row.get("code")
                or ("summary" if "summary" in row else f"row_{idx}")
            )
            b_date = _safe_date_str(row.get("as_of"), fallback=default_date)
            rec = LocalRecord(
                dataset_id=spec.dataset_id,
                table_name="market_snapshots",
                source="local_cache",
                upstream_id=f"market-cache:{snapshot_key}",
                raw_hash=raw_hash,
                ingested_at=ingested_iso,
                units_json=spec.units_json,
                basis="first_observed",
                available_at=None,
                historical_pit_verified=0,
                fields={
                    "snapshot_key": snapshot_key,
                    "business_date": b_date,
                    "item_key": item_key,
                    "snapshot_id": snap_id,
                    "payload_json": row,
                },
            )
            pk = rec.primary_key_tuple()
            if pk not in seen_pks:
                seen_pks.add(pk)
                records.append(rec)

    return IngestOutcome(
        status="succeeded" if records else "unchanged",
        records=records,
        raw_payloads=raw_payloads,
        scope_key="market-cache",
    )


def import_local_asset_directory(
    data_home: Path | None = None,
    *,
    ingested_at: datetime | None = None,
) -> IngestOutcome:
    """Read-only import of `<data_home>/asset-directory/index.json` via O_RDONLY."""
    base = Path(data_home) if data_home is not None else DEFAULT_DATA_HOME
    index_path = base / "asset-directory" / "index.json"
    if not index_path.exists() or index_path.is_symlink() or not index_path.is_file():
        return IngestOutcome(
            status="skipped_unconfigured",
            scope_key="asset-directory",
            error_code="local_source_missing",
            error_message="asset-directory/index.json not found",
        )

    raw_bytes = _read_bytes_ro(index_path)
    payload = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(payload, dict):
        return IngestOutcome(
            status="degraded_unavailable",
            scope_key="asset-directory",
            error_code="invalid_asset_directory",
            error_message="asset-directory/index.json is not a JSON object",
        )

    items = payload.get("items") or []
    if not isinstance(items, list):
        items = []

    ingested_iso = _utc_now((lambda: ingested_at) if ingested_at else None).isoformat()
    spec = DATASET_REGISTRY["market_quotes_indices.market_overview"]
    raw_hash = sha256_hex(raw_bytes)
    b_date = _safe_date_str(
        payload.get("as_of") or payload.get("retrieved_at"), fallback=ingested_iso[:10]
    )
    snap_id = str(payload.get("fingerprint") or raw_hash)[:32]

    records: list[LocalRecord] = []
    seen_pks: set[tuple[str, ...]] = set()
    for idx, row in enumerate(items):
        if not isinstance(row, dict):
            continue
        item_key = str(row.get("asset") or row.get("code") or f"asset_{idx}")
        rec = LocalRecord(
            dataset_id=spec.dataset_id,
            table_name="market_snapshots",
            source="local_cache",
            upstream_id=f"asset-directory:{payload.get('provider', 'unknown')}",
            raw_hash=raw_hash,
            ingested_at=ingested_iso,
            units_json=spec.units_json,
            basis="first_observed",
            available_at=None,
            historical_pit_verified=0,
            fields={
                "snapshot_key": "asset_directory",
                "business_date": b_date,
                "item_key": item_key,
                "snapshot_id": snap_id,
                "payload_json": row,
            },
        )
        pk = rec.primary_key_tuple()
        if pk not in seen_pks:
            seen_pks.add(pk)
            records.append(rec)

    return IngestOutcome(
        status="succeeded" if records else "unchanged",
        records=records,
        raw_payloads={raw_hash: raw_bytes} if records else {},
        scope_key="asset-directory",
    )


def import_local_knowledge_sync(
    data_home: Path | None = None,
    *,
    ingested_at: datetime | None = None,
) -> IngestOutcome:
    """Read-only metadata & file-index import of `<data_home>/knowledge-sync/state.sqlite3`."""
    base = Path(data_home) if data_home is not None else DEFAULT_DATA_HOME
    db_path = base / "knowledge-sync" / "state.sqlite3"
    if not db_path.exists() or db_path.is_symlink() or not db_path.is_file():
        return IngestOutcome(
            status="skipped_unconfigured",
            scope_key="knowledge-sync",
            error_code="local_source_missing",
            error_message="knowledge-sync/state.sqlite3 not found",
        )

    ingested_iso = _utc_now((lambda: ingested_at) if ingested_at else None).isoformat()
    spec = DATASET_REGISTRY["news_text_kb.knowledge_archive"]
    records: list[LocalRecord] = []
    raw_payloads: dict[str, bytes] = {}

    conn = _open_ro_sqlite_external(db_path)
    try:
        files_rows = [
            dict(r) for r in conn.execute("SELECT * FROM files ORDER BY path ASC").fetchall()
        ]
        versions_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT path, version, sha256, md5, size, document_id, state, error "
                "FROM versions ORDER BY path ASC, version ASC"
            ).fetchall()
        ]
        snapshot_meta = [
            dict(r)
            for r in conn.execute(
                "SELECT sha256, length(content) AS content_bytes FROM snapshots ORDER BY sha256 ASC"
            ).fetchall()
        ]
    finally:
        conn.close()

    versions_by_path: dict[str, list[dict[str, Any]]] = {}
    for v in versions_rows:
        versions_by_path.setdefault(str(v["path"]), []).append(v)

    fallback_date = datetime.fromtimestamp(db_path.stat().st_mtime, UTC).date().isoformat()
    for f_row in files_rows:
        fpath = str(f_row["path"])
        f_versions = versions_by_path.get(fpath, [])
        meta = {
            "file": f_row,
            "versions": f_versions,
            "snapshot_count": len(snapshot_meta),
        }
        raw_bytes = canonical_json_bytes(meta)
        raw_hash = sha256_hex(raw_bytes)
        raw_payloads[raw_hash] = raw_bytes
        latest_ver = f_versions[-1] if f_versions else {}
        summary = (
            f"knowledge-sync file={fpath} desired_v={f_row.get('desired_version')} "
            f"current_v={f_row.get('current_version')} state={latest_ver.get('state', 'unknown')} "
            f"size={latest_ver.get('size', 0)}"
        )
        records.append(
            LocalRecord(
                dataset_id=spec.dataset_id,
                table_name="text_items",
                source="local_archive",
                upstream_id="knowledge-sync:state.sqlite3",
                raw_hash=raw_hash,
                ingested_at=ingested_iso,
                units_json="{}",
                basis="first_observed",
                available_at=None,
                historical_pit_verified=0,
                fields={
                    "item_id": f"knowledge_sync:{fpath}",
                    "category": "knowledge_sync",
                    "symbol": None,
                    "title": fpath,
                    "publisher": "knowledge-sync",
                    "url": None,
                    "business_date": fallback_date,
                    "published_at": None,
                    "summary": summary,
                    "body_text": summary,
                    "metadata_json": meta,
                },
            )
        )

    return IngestOutcome(
        status="succeeded" if records else "unchanged",
        records=records,
        raw_payloads=raw_payloads,
        scope_key="knowledge-sync",
    )


def import_local_event_timeline(
    data_home: Path | None = None,
    *,
    ingested_at: datetime | None = None,
) -> IngestOutcome:
    """Read-only import of `<data_home>/event_timeline/metadata.sqlite3` via ?mode=ro."""
    base = Path(data_home) if data_home is not None else DEFAULT_DATA_HOME
    db_path = base / "event_timeline" / "metadata.sqlite3"
    if not db_path.exists() or db_path.is_symlink() or not db_path.is_file():
        return IngestOutcome(
            status="skipped_unconfigured",
            scope_key="event_timeline",
            error_code="local_source_missing",
            error_message="event_timeline/metadata.sqlite3 not found",
        )

    ingested_iso = _utc_now((lambda: ingested_at) if ingested_at else None).isoformat()
    spec = DATASET_REGISTRY["news_text_kb.knowledge_archive"]
    records: list[LocalRecord] = []
    raw_payloads: dict[str, bytes] = {}

    conn = _open_ro_sqlite_external(db_path)
    try:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT kind, id, revision, payload, created_at FROM records "
                "ORDER BY created_at ASC, kind ASC, id ASC, revision ASC"
            ).fetchall()
        ]
    finally:
        conn.close()

    for row in rows:
        kind = str(row["kind"])
        rec_id = str(row["id"])
        rev = int(row["revision"])
        payload_str = str(row["payload"])
        raw_bytes = payload_str.encode("utf-8")
        raw_hash = sha256_hex(raw_bytes)
        raw_payloads[raw_hash] = raw_bytes

        try:
            parsed = json.loads(payload_str)
        except ValueError:
            parsed = {"raw_text": payload_str}
        if not isinstance(parsed, dict):
            parsed = {"value": parsed}

        raw_candidate = parsed.get("candidate")
        candidate: dict[str, Any] = raw_candidate if isinstance(raw_candidate, dict) else parsed
        title = (
            str(
                candidate.get("title")
                or candidate.get("description")
                or candidate.get("source")
                or f"{kind}:{rec_id}"
            ).strip()[:200]
            or f"{kind}:{rec_id}"
        )
        desc = str(candidate.get("description") or candidate.get("summary") or payload_str[:400])
        created_utc = _safe_utc_iso(row.get("created_at"), assume_tz=UTC)
        b_date = _safe_date_str(
            candidate.get("date") or candidate.get("event_date") or row.get("created_at"),
            fallback=ingested_iso[:10],
        )
        records.append(
            LocalRecord(
                dataset_id=spec.dataset_id,
                table_name="text_items",
                source="local_archive",
                upstream_id="event_timeline:metadata.sqlite3",
                raw_hash=raw_hash,
                ingested_at=ingested_iso,
                units_json="{}",
                basis="first_observed",
                available_at=None,
                historical_pit_verified=0,
                fields={
                    "item_id": f"event_timeline:{kind}:{rec_id}:r{rev}",
                    "category": f"event_timeline:{kind}",
                    "symbol": candidate.get("asset") or candidate.get("symbol"),
                    "title": title,
                    "publisher": "event_timeline",
                    "url": candidate.get("url"),
                    "business_date": b_date,
                    "published_at": created_utc,
                    "summary": desc[:400],
                    "body_text": payload_str,
                    "metadata_json": {
                        "kind": kind,
                        "id": rec_id,
                        "revision": rev,
                        "payload": parsed,
                    },
                },
            )
        )

    return IngestOutcome(
        status="succeeded" if records else "unchanged",
        records=records,
        raw_payloads=raw_payloads,
        scope_key="event_timeline",
    )


def import_zq_archive(
    archive_root: Path | None = None,
    *,
    ingested_at: datetime | None = None,
) -> IngestOutcome:
    """Read-only import of `{meeting,news,report}_*.json` metadata/text without copying `pdfs/`."""
    root = Path(archive_root) if archive_root is not None else DEFAULT_ZQ_ARCHIVE_ROOT
    if not root.exists() or root.is_symlink() or not root.is_dir():
        return IngestOutcome(
            status="skipped_unconfigured",
            scope_key="zq_archive",
            error_code="local_source_missing",
            error_message="zq archive root not found",
        )

    ingested_iso = _utc_now((lambda: ingested_at) if ingested_at else None).isoformat()
    spec = DATASET_REGISTRY["news_text_kb.knowledge_archive"]
    records: list[LocalRecord] = []
    raw_payloads: dict[str, bytes] = {}
    seen_pks: set[tuple[str, ...]] = set()

    json_files: list[tuple[str, Path]] = []
    for kind in ("meeting", "news", "report"):
        for p in sorted(root.glob(f"{kind}_*.json")):
            if not p.is_symlink() and p.is_file():
                json_files.append((kind, p))

    for kind, json_path in json_files:
        try:
            raw_bytes = _read_bytes_ro(json_path, max_bytes=64 * 1024 * 1024)
            rows = json.loads(raw_bytes.decode("utf-8"))
        except (OSError, ValueError, UnicodeError, LocalStoreError) as exc:
            log.warning("zq_archive_file_skipped", file=json_path.name, error=type(exc).__name__)
            continue
        if not isinstance(rows, list):
            continue

        raw_hash = sha256_hex(raw_bytes)
        raw_payloads[raw_hash] = raw_bytes
        file_date_match = re.search(r"(\d{4}-\d{2}-\d{2})", json_path.stem)
        fallback_date = file_date_match.group(1) if file_date_match else ingested_iso[:10]

        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            obj_id = str(row.get("OBJID") or row.get("DOCID") or f"{json_path.stem}-{idx}")
            item_id = f"zq:{kind}:{obj_id}"
            title = (
                " ".join(
                    str(row.get("title") or row.get("pdfNAME") or item_id).splitlines()
                ).strip()[:240]
                or item_id
            )
            pub_iso = _safe_utc_iso(row.get("date"), assume_tz=_SHANGHAI_TZ)
            b_date = _safe_date_str(row.get("date"), fallback=fallback_date)

            text_parts = []
            for field_name in (
                "summary",
                "qa",
                "argument",
                "content",
                "viewpoint",
                "coreViewpoint",
                "core",
            ):
                val = row.get(field_name)
                if val:
                    text_parts.append(
                        val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
                    )
            body_text = "\n\n".join(text_parts) if text_parts else title
            summary = body_text[:400]

            # Store metadata only (including pdfPath/pdfHash references); NEVER copy pdfs/.
            metadata = {k: v for k, v in row.items() if k not in {"qa", "content", "extraQa"}}
            rec = LocalRecord(
                dataset_id=spec.dataset_id,
                table_name="text_items",
                source="local_archive",
                upstream_id=f"zq_archive:{json_path.name}",
                raw_hash=raw_hash,
                ingested_at=ingested_iso,
                units_json="{}",
                basis="first_observed",
                available_at=None,
                historical_pit_verified=0,
                fields={
                    "item_id": item_id,
                    "category": f"zq_{kind}",
                    "symbol": str(row["stockCode"]).strip() if row.get("stockCode") else None,
                    "title": title,
                    "publisher": str(
                        row.get("brokerName")
                        or row.get("openName")
                        or row.get("docTypeName")
                        or "zq"
                    ),
                    "url": row.get("url") or row.get("externalUrl"),
                    "business_date": b_date,
                    "published_at": pub_iso,
                    "summary": summary,
                    "body_text": body_text,
                    "metadata_json": metadata,
                },
            )
            pk = rec.primary_key_tuple()
            if pk not in seen_pks:
                seen_pks.add(pk)
                records.append(rec)

    return IngestOutcome(
        status="succeeded" if records else "unchanged",
        records=records,
        raw_payloads=raw_payloads,
        scope_key="zq_archive",
    )


async def _ingest_knowledge_archive(
    *,
    items: Sequence[str],
    data_home: Path | None = None,
    zq_archive: Path | None = None,
    clock: Callable[[], datetime] | None = None,
) -> IngestOutcome:
    ingested_dt = _utc_now(clock)
    targets = list(items) if items else ["knowledge_sync", "event_timeline", "zq_archive"]
    records: list[LocalRecord] = []
    raw_payloads: dict[str, bytes] = {}
    statuses: list[str] = []
    seen_pks: set[tuple[str, ...]] = set()

    for target in targets:
        if target == "knowledge_sync":
            out = await asyncio.to_thread(
                import_local_knowledge_sync, data_home, ingested_at=ingested_dt
            )
        elif target == "event_timeline":
            out = await asyncio.to_thread(
                import_local_event_timeline, data_home, ingested_at=ingested_dt
            )
        elif target == "zq_archive":
            out = await asyncio.to_thread(import_zq_archive, zq_archive, ingested_at=ingested_dt)
        else:
            continue
        statuses.append(out.status)
        for rec in out.records:
            pk = rec.primary_key_tuple()
            if pk not in seen_pks:
                seen_pks.add(pk)
                records.append(rec)
        raw_payloads.update(out.raw_payloads)

    if not records and all(s == "skipped_unconfigured" for s in statuses):
        return IngestOutcome(
            status="skipped_unconfigured",
            scope_key="local_archive",
            error_code="local_source_missing",
            error_message="no local knowledge archive directories found",
        )
    return IngestOutcome(
        status="succeeded" if records else "unchanged",
        records=records,
        raw_payloads=raw_payloads,
        scope_key=targets[0] if len(targets) == 1 else "*",
    )
