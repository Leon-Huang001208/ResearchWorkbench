"""Product review, profile resolution, and business-index/schedule verification."""

from __future__ import annotations

import sys
from pathlib import Path


def _facade():
    module = sys.modules.get(f"{__package__}.model_provider_upgrade")
    if module is not None:
        return module
    from . import model_provider_upgrade

    return model_provider_upgrade


def previous_for(mode, previous=None):
    _m = _facade()
    if mode == _m.REVIEWED_MODE or (mode == _m.FINGPT_MODE and previous is not None):
        if not isinstance(previous, str) or not _m.g.SHA.fullmatch(previous):
            raise _m.UpdateBlocked("reviewed_upgrade_previous_invalid")
        return previous
    if mode in _m.TRIAL_MODES:
        return _m.TRIAL_PREVIOUS
    if mode == _m.MODE:
        return _m.PREVIOUS
    if mode == _m.ASSET_MODE:
        return _m.ASSET_PREVIOUS
    if mode == _m.ASSET_V2_MODE:
        return _m.ASSET_V2_PREVIOUS
    if mode == _m.ASSET_V3_MODE:
        return _m.ASSET_V3_PREVIOUS
    if mode == _m.ASSET_V4_MODE:
        return _m.ASSET_V4_PREVIOUS
    if mode == _m.ASSET_V5_MODE:
        return _m.ASSET_V5_PREVIOUS
    if mode == _m.ASSET_V6_MODE:
        return _m.ASSET_V6_PREVIOUS
    if mode == _m.ASSET_V7_MODE:
        return _m.ASSET_V7_PREVIOUS
    if mode == _m.ASSET_V9_MODE:
        return _m.ASSET_V9_PREVIOUS
    if mode == _m.ASSET_V8_MODE:
        return _m.ASSET_V8_PREVIOUS
    if mode == _m.MARKET_MODE:
        return _m.MARKET_PREVIOUS
    if mode == _m.MARKET_GAPS_MODE:
        return _m.MARKET_GAPS_PREVIOUS
    if mode == _m.MARKET_HISTORY_MODE:
        return _m.MARKET_HISTORY_PREVIOUS
    if mode == _m.MARKET_TERMINAL_MODE:
        return _m.MARKET_TERMINAL_PREVIOUS
    if mode == _m.MARKET_PREVIEW_MODE:
        return _m.MARKET_PREVIEW_PREVIOUS
    if mode == _m.UNIFIED_NAVIGATION_MODE:
        return _m.UNIFIED_NAVIGATION_PREVIOUS
    if mode == _m.MARKET_DAILY_MODE:
        return _m.MARKET_DAILY_PREVIOUS
    if mode == _m.RESEARCH_BOT_MODE:
        return _m.RESEARCH_BOT_PREVIOUS
    if mode == _m.RESEARCH_BOT_V2_MODE:
        return _m.RESEARCH_BOT_V2_PREVIOUS
    if mode == _m.STORAGE_IDENTITY_MODE:
        return _m.STORAGE_IDENTITY_PREVIOUS
    if mode == _m.STRATEGY_VALIDATION_MODE:
        return _m.STRATEGY_VALIDATION_PREVIOUS
    if mode == _m.LOCAL_KNOWLEDGE_MODE:
        return _m.LOCAL_KNOWLEDGE_PREVIOUS
    if mode == _m.MARKET_LIVE_V2_MODE:
        return _m.MARKET_LIVE_V2_PREVIOUS
    if mode == _m.MARKET_LIVE_MODE:
        return _m.MARKET_LIVE_PREVIOUS
    if mode == _m.EVENT_MODE:
        return _m.EVENT_PREVIOUS
    if mode == _m.MARKET_BREADTH_MODE:
        return _m.MARKET_BREADTH_PREVIOUS
    if mode == _m.DOSSIERS_MODE:
        return _m.DOSSIERS_PREVIOUS
    if mode == _m.ETF_WEEKLY_MODE:
        return _m.ETF_WEEKLY_PREVIOUS
    if mode == _m.DISCOVERY_MODE:
        return _m.DISCOVERY_PREVIOUS
    if mode == _m.FINGPT_MODE:
        return _m.FINGPT_PREVIOUS
    if mode == _m.ETF_WEEKLY_V2_MODE:
        return _m.ETF_WEEKLY_V2_PREVIOUS
    if mode == _m.ETF_WEEKLY_ADMISSION_MODE:
        return _m.ETF_WEEKLY_ADMISSION_PREVIOUS
    if mode == _m.ETF_WEEKLY_ADMISSION_V2_MODE:
        return _m.ETF_WEEKLY_ADMISSION_V2_PREVIOUS
    if mode == _m.ETF_HISTORICAL_MODE:
        return _m.ETF_HISTORICAL_PREVIOUS
    raise _m.UpdateBlocked("model_upgrade_profile_unknown")


def asset_queries_idle(index):
    """A Native-idle response does not prove pending DataHub work has finished."""
    observations, queries = index.get("asset_observations", {}), index.get("data_queries", {})
    if not isinstance(observations, dict) or not isinstance(queries, dict):
        return False
    history_jobs = index.get("asset_history_jobs", {})
    if not isinstance(history_jobs, dict):
        return False
    for job in history_jobs.values():
        if not isinstance(job, dict):
            return False
        state = job.get("state", job.get("status"))
        if state not in {"completed", "failed", "cancelled", "interrupted"}:
            return False
        if "state" in job and "status" in job and job["state"] != job["status"]:
            return False
    for row in observations.values():
        if not isinstance(row, dict) or row.get("status") not in {"complete", "partial", "failed"}:
            return False
        blocks = row.get("blocks", {})
        if not isinstance(blocks, dict) or any(
            not isinstance(block, dict)
            or block.get("status") not in {"complete", "partial", "empty", "unavailable", "error"}
            for block in blocks.values()
        ):
            return False
    return all(
        isinstance(row, dict) and row.get("status") in {"completed", "failed", "cancelled"}
        for row in queries.values()
    )


def read_business_index(path: Path):
    """Read bounded business data without relaxing deployment metadata limits."""
    _m = _facade()
    try:
        if path.resolve() != path.absolute():
            raise ValueError("index_path_unsafe")
        descriptor = _m.os.open(path, _m.os.O_RDONLY | _m.os.O_NOFOLLOW | _m.os.O_NONBLOCK)
        with _m.os.fdopen(descriptor, "rb") as stream:
            info = _m.os.fstat(stream.fileno())
            if not _m.stat.S_ISREG(info.st_mode) or info.st_size > _m.MAX_ASSET_INDEX_BYTES:
                raise ValueError("index_file_invalid")
            raw = stream.read(_m.MAX_ASSET_INDEX_BYTES + 1)
        if len(raw) > _m.MAX_ASSET_INDEX_BYTES:
            raise ValueError("index_size_invalid")
        index = _m.json.loads(raw)
        if not isinstance(index, dict):
            raise TypeError("index_object_required")
    except (OSError, ValueError, TypeError) as exc:
        _m.log.error("asset_upgrade_index_read_failed", extra={"error_type": type(exc).__name__})
        raise _m.UpdateBlocked("asset_upgrade_index_invalid") from exc
    return index


def discovery_background_idle(home):
    """Recheck persisted work without starting a backend or changing consent."""
    _m = _facade()
    try:
        users = home / "server/users"
        if users.is_symlink() or not users.is_dir():
            return False
        roots = [home / "research-web"]
        for folder in sorted(users.iterdir()):
            if folder.is_symlink() or not folder.is_dir():
                return False
            roots.append(folder / "research-web")
        for root in roots:
            if root.is_symlink():
                return False
            if not root.exists() and root != home / "research-web":
                # Registered primary/uninitialized accounts can have state only.
                continue
            if not root.is_dir():
                return False
            index_path = root / "index.json"
            index = (
                _m.read_business_index(index_path)
                if index_path.exists() or index_path.is_symlink()
                else {}
            )
            for name in ("automations", "automation_runs", "discovery_tracks"):
                table = index.get(name, {})
                if not isinstance(table, dict) or any(
                    not isinstance(row, dict) for row in table.values()
                ):
                    return False
            for row in index.get("automations", {}).values():
                if type(row.get("enabled")) is not bool or row["enabled"]:
                    return False
            if any(
                row.get("research_status")
                not in {
                    "completed",
                    "failed",
                    "cancelled",
                    "canceled",
                    "interrupted",
                    "skipped_overlap",
                    "blocked_version",
                }
                for row in index.get("automation_runs", {}).values()
            ):
                return False
            workflows = root / "report-workflows"
            if workflows.is_symlink() or (workflows.exists() and not workflows.is_dir()):
                return False
            catalog_path = workflows / "catalog.json"
            if not catalog_path.exists() and not catalog_path.is_symlink():
                # The existing runtime treats a missing catalog as no plans.
                continue
            catalog = _m.read_business_index(catalog_path)
            if any(not isinstance(catalog.get(name), dict) for name in ("workflows", "runs")):
                return False
            for row in catalog["workflows"].values():
                if not isinstance(row, dict):
                    return False
                schedule = row.get("schedule")
                if schedule is not None and (
                    not isinstance(schedule, dict)
                    or type(schedule.get("enabled", False)) is not bool
                    or schedule.get("enabled", False)
                ):
                    return False
            if any(
                not isinstance(row, dict)
                or row.get("status")
                not in {
                    "completed",
                    "failed",
                    "cancelled",
                    "canceled",
                    "blocked_data",
                    "delivery_incomplete",
                }
                for row in catalog["runs"].values()
            ):
                return False
        return True
    except (OSError, ValueError, TypeError, _m.UpdateBlocked) as exc:
        _m.log.warning(
            "discovery_deploy_background_unverified", extra={"error_type": type(exc).__name__}
        )
        return False


def initial_import_writer_drained(payload):
    """Accept only a terminal, fixed-source one-shot receipt, not old failures."""
    _m = _facade()
    source, state = payload.get("source"), payload.get("state")
    if not isinstance(source, str) or not isinstance(state, str):
        return False
    if payload.get("drain_receipt") != {"format": "initial-import-drain-v1", "state": state}:
        return False
    try:
        start, end = (_m.date.fromisoformat(payload[key]) for key in ("start", "end"))
        if start > end or (start.isoformat(), end.isoformat()) != (
            payload["start"],
            payload["end"],
        ):
            return False
    except (KeyError, ValueError, TypeError):
        return False
    if source == "initial_batch":
        items = payload.get("items")
        return (
            state in {"complete", "partial", "failed", "interrupted"}
            and isinstance(items, list)
            and len(items) <= 7
        )
    return state in {"failed", "interrupted"} and source in {
        "sse_trading_calendar",
        "nyse_trading_calendar",
        "hkex_securities_2026",
        "hkex_securities_calendar",
        "fed_fomc",
        "bls_cpi",
        "bls_jobs",
    }


def event_schedules_disabled(home: Path):
    """Prove every account's collectors disabled without opening its SQLite for writes.

    Missing event originals/markers are an explicit pre-initialization proof. For
    initialized stores the existing retention fence and preservation validator
    reject WAL, recovery journals, owner mismatch and orphan metadata; only its
    exact validated bytes are deserialized into an in-memory query-only database.
    """
    _m = _facade()
    from app.research_web.datahub.security import directory, read_file
    from app.research_web.dossiers.lock import retention_lock
    from app.research_web.event_preservation import MAX_FILE, snapshot_events
    from app.research_web.event_timeline.storage import RecordStore
    from app.research_web.store import StoreError

    def inspect(root):
        if root.is_symlink() or (root.exists() and not root.is_dir()):
            raise _m.UpdateBlocked("event_upgrade_schedule_unknown")
        records = RecordStore(root)
        markers = (records.marker, records.folder, records.qualification_marker)
        if not any(path.exists() or path.is_symlink() for path in markers):
            return None
        with retention_lock(root, create=False):
            frozen = snapshot_events(root, create_lock=False)
            if frozen is None:
                raise _m.UpdateBlocked("event_upgrade_schedule_unknown")
            with directory(records.folder, private=True) as fd:
                raw = read_file(fd, records.path.name, private=True, limit=MAX_FILE)
            if _m.hashlib.sha256(raw).hexdigest() != frozen["files"].get(
                "event_timeline/metadata.sqlite3"
            ):
                raise _m.UpdateBlocked("event_upgrade_schedule_changed")
            with _m.closing(_m.sqlite3.connect(":memory:")) as database:
                database.deserialize(raw)
                database.execute("PRAGMA query_only=ON")
                if database.execute("PRAGMA user_version").fetchone() != (1,):
                    raise _m.UpdateBlocked("event_upgrade_schedule_unknown")
                rows = database.execute(
                    "SELECT r.kind,r.payload FROM records r JOIN "
                    "(SELECT kind,id,MAX(revision) revision FROM records "
                    "WHERE kind IN ('source_schedule','source_job') GROUP BY kind,id) latest "
                    "ON r.kind=latest.kind AND r.id=latest.id AND r.revision=latest.revision"
                ).fetchall()
                for kind, payload_raw in rows:
                    payload = _m.json.loads(payload_raw)
                    if not isinstance(payload, dict):
                        raise _m.UpdateBlocked("event_upgrade_schedule_unknown")
                    if kind == "source_schedule":
                        if payload.get("enabled") is not False:
                            raise _m.UpdateBlocked("event_upgrade_schedule_enabled_or_unknown")
                        if "collection_claim" in payload:
                            claim = payload["collection_claim"]
                            if not isinstance(claim, dict) or claim.get("state") != "completed":
                                raise _m.UpdateBlocked("event_upgrade_collection_unresolved")
                    elif payload.get(
                        "state"
                    ) != "completed" and not _m.initial_import_writer_drained(payload):
                        raise _m.UpdateBlocked("event_upgrade_collection_unresolved")
            if snapshot_events(root, create_lock=False) != frozen:
                raise _m.UpdateBlocked("event_upgrade_schedule_changed")
            return frozen

    try:
        users = home / "server/users"
        if users.is_symlink() or not users.is_dir():
            raise _m.UpdateBlocked("event_upgrade_schedule_unknown")
        private = {}
        for folder in sorted(users.iterdir()):
            if folder.is_symlink() or not folder.is_dir():
                raise _m.UpdateBlocked("event_upgrade_schedule_unknown")
            private[folder.name] = inspect(folder / "research-web")
        result = {"primary": inspect(home / "research-web"), "private": private}
        _m.log.info("event_upgrade_schedules_disabled accounts=%s", len(private) + 1)
        return result
    except (OSError, ValueError, TypeError, _m.sqlite3.Error, RuntimeError, StoreError) as exc:
        _m.log.warning("event_upgrade_schedules_unverified error_type=%s", type(exc).__name__)
        raise _m.UpdateBlocked("event_upgrade_schedule_unknown") from exc


def verify_event_schedules(home, state):
    """The frozen absence/disabled proof is mandatory in forward and recovery paths."""
    _m = _facade()
    if "event_schedules_before" not in state:
        raise _m.UpdateBlocked("event_upgrade_schedule_proof_missing")
    if _m.event_schedules_disabled(home) != state["event_schedules_before"]:
        raise _m.UpdateBlocked("event_upgrade_schedule_changed")


def verify_primary(home, expected, mode):
    _m = _facade()
    if mode in {
        _m.MARKET_MODE,
        _m.MARKET_GAPS_MODE,
        _m.MARKET_HISTORY_MODE,
        _m.MARKET_TERMINAL_MODE,
        _m.MARKET_PREVIEW_MODE,
        _m.MARKET_BREADTH_MODE,
        _m.EVENT_MODE,
        _m.MARKET_LIVE_MODE,
        _m.MARKET_LIVE_V2_MODE,
        _m.MARKET_DAILY_MODE,
        *_m.ATTACHED_MCP_PRESERVATION_MODES,
        _m.UNIFIED_NAVIGATION_MODE,
        _m.ASSET_V5_MODE,
        _m.ASSET_V6_MODE,
        _m.ASSET_V7_MODE,
        _m.ASSET_V8_MODE,
        _m.ASSET_V9_MODE,
        _m.ETF_WEEKLY_MODE,
        _m.DOSSIERS_MODE,
        _m.DISCOVERY_MODE,
        _m.FINGPT_MODE,
        _m.REVIEWED_MODE,
        _m.ETF_WEEKLY_V2_MODE,
        _m.ETF_HISTORICAL_MODE,
        _m.ETF_WEEKLY_ADMISSION_MODE,
        _m.ETF_WEEKLY_ADMISSION_V2_MODE,
    }:
        result = _m.g.verify_primary(home, expected, index_reader=_m.read_business_index)
        if mode in {
            *_m.EVENT_PRESERVATION_MODES,
            *_m.ATTACHED_MCP_PRESERVATION_MODES,
            _m.FINGPT_MODE,
            _m.REVIEWED_MODE,
        }:
            observed = _m.weekly_primary_identity_precheck(home, expected)
            if observed.get("active") is not False:
                raise _m.MaintenanceBusy("research_active_or_unknown")
        if mode in _m.EVENT_PRESERVATION_MODES:
            _m.event_schedules_disabled(home)
        return result
    return _m.g.verify_primary(home, expected)


def weekly_primary_identity_precheck(home, expected):
    """V2 only: original primary identity, explicit activity observation, Native idle.

    Host active=True is observed, never certified idle. The sealed bridge may
    end its approved legacy control wait; the original full verifier must still
    pass afterwards. Keep every non-Host-activity check from g.verify_primary.
    """
    _m = _facade()
    from app.research_web.multiuser.resident_binding import LegacyBinding
    from app.research_web.service_manager import WebServiceManager

    _, config = _m.g.configured(home)
    _m.g.clean(_m.Path(config["project"]), expected)
    server = _m.read_json(home / "server/resident.json")
    binding = LegacyBinding.discover(home, server["binding"]["primary_user_id"])
    state = binding.verify()
    manager = WebServiceManager(
        project_root=binding.project,
        data_root=binding.data_root,
        python=str(binding.project / ".venv/bin/python"),
        node=config["node"],
        web_port=binding.web_port,
        runtime_port=binding.runtime_port,
    )
    probes = [probe for probe in manager._service_probes() if probe.role == "runtime"]
    native = manager._active_research_read_only(probes[0]) if len(probes) == 1 else None
    if type(state.get("active")) is not bool or type(native) is not list or native:
        raise _m.MaintenanceBusy("research_active_or_unknown")
    index = _m.read_business_index(binding.data_root / "index.json")
    rows = index.get("automation_runs", {})
    if not isinstance(rows, dict) or any(
        not isinstance(row, dict) or row.get("research_status") in {"queued", "running"}
        for row in rows.values()
    ):
        raise _m.MaintenanceBusy("research_active_or_unknown")
    _m.log.info(
        "weekly_primary_identity_verified host_active=%s idle_certified=false", state["active"]
    )
    return state


def asset_index_snapshot(home: Path):
    """Hash every business-index value, preserving scope and missing/empty distinctions."""

    _m = _facade()

    def snapshot(path):
        index = _m.read_business_index(path)
        from app.research_web.dossier_preservation import snapshot_dossiers

        try:
            dossier_state = snapshot_dossiers(path.parent)
        except RuntimeError as exc:
            raise _m.UpdateBlocked("dossier_preservation_failed") from exc
        if dossier_state is not None:
            if "@dossiers" in index:
                raise _m.UpdateBlocked("dossier_preservation_key_conflict")
            index = {**index, "@dossiers": dossier_state}
        from app.research_web.event_preservation import snapshot_events

        try:
            event_state = snapshot_events(path.parent)
        except RuntimeError as exc:
            raise _m.UpdateBlocked("event_preservation_failed") from exc
        if event_state is not None:
            if "@events" in index:
                raise _m.UpdateBlocked("event_preservation_key_conflict")
            index = {**index, "@events": event_state}
        return {
            key: _m.hashlib.sha256(
                _m.json.dumps(
                    value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
                ).encode()
            ).hexdigest()
            for key, value in index.items()
        }

    users = home / "server/users"
    if users.is_symlink() or not users.is_dir():
        raise _m.UpdateBlocked("asset_upgrade_index_scope_invalid")
    private = {}
    for folder in sorted(users.iterdir()):
        if folder.is_symlink() or (folder / "research-web").is_symlink():
            raise _m.UpdateBlocked("asset_upgrade_index_scope_invalid")
        path = folder / "research-web/index.json"
        if path.exists() or path.is_symlink():
            private[folder.name] = snapshot(path)
    return {"primary": snapshot(home / "research-web/index.json"), "private": private}


def validate_asset_snapshot(state):
    _m = _facade()
    if state.get("mode") not in _m.BUSINESS_INDEX_MODES:
        return
    value = state.get("asset_index_before")
    if (
        not isinstance(value, dict)
        or set(value) != {"primary", "private"}
        or not isinstance(value["private"], dict)
    ):
        raise _m.UpdateBlocked("asset_upgrade_index_snapshot_invalid")
    for scope in [value["primary"], *value["private"].values()]:
        if not isinstance(scope, dict) or any(
            not isinstance(digest, str) or not _m.re.fullmatch(r"[0-9a-f]{64}", digest)
            for digest in scope.values()
        ):
            raise _m.UpdateBlocked("asset_upgrade_index_snapshot_invalid")


def verify_asset_index(home: Path, state):
    _m = _facade()
    if state.get("mode") in _m.BUSINESS_INDEX_MODES:
        _m.validate_asset_snapshot(state)
        if _m.asset_index_snapshot(home) != state["asset_index_before"]:
            _m.log.error("asset_upgrade_business_index_changed")
            raise _m.UpdateBlocked("asset_upgrade_business_index_changed")


def dynamic_release(state):
    """An explicit FinGPT pair retains the reviewed source identity in its journal."""
    _m = _facade()
    return state.get("mode") == _m.REVIEWED_MODE or (
        state.get("mode") == _m.FINGPT_MODE and "source_repository" in state
    )


def review_assets(source: Path, target: str, mode="reviewed-asset-observation-v1", previous=None):
    """Freeze the selected reviewed product, including paths reverted from the diff."""
    _m = _facade()
    if mode not in _m.ASSET_MODES and mode != _m.REVIEWED_MODE:
        raise _m.UpdateBlocked("model_upgrade_profile_unknown")
    dynamic = mode == _m.REVIEWED_MODE or (mode == _m.FINGPT_MODE and previous is not None)
    previous = _m.previous_for(mode, previous)
    if dynamic:
        if not isinstance(target, str) or not _m.g.SHA.fullmatch(target) or target == previous:
            raise _m.UpdateBlocked("reviewed_upgrade_revisions_invalid")
        _m.c.clean(source, target)
        _m.c.git(source, "merge-base", "--is-ancestor", previous, target)
        for name in ("requirements/web.lock", "runtimes/research_web.json"):
            if _m.c.git(source, "rev-parse", f"{previous}:{name}") != _m.c.git(
                source, "rev-parse", f"{target}:{name}"
            ):
                raise _m.UpdateBlocked("reviewed_upgrade_dependencies_changed")
        result = {
            "previous": previous,
            "target": target,
            "previous_tree": _m.c.git(source, "rev-parse", f"{previous}^{{tree}}"),
            "product_tree": _m.c.git(source, "rev-parse", f"{target}^{{tree}}"),
        }
        _m.log.info("reviewed_upgrade_product_verified previous=%s target=%s", previous, target)
        return result
    payload = {
        _m.ASSET_MODE: _m.ASSET_PAYLOAD,
        _m.ASSET_V2_MODE: _m.ASSET_V2_PAYLOAD,
        _m.ASSET_V3_MODE: _m.ASSET_V3_PAYLOAD,
        _m.ASSET_V4_MODE: _m.ASSET_V4_PAYLOAD,
        _m.ASSET_V5_MODE: _m.ASSET_V5_PAYLOAD,
        _m.ASSET_V6_MODE: _m.ASSET_V6_PAYLOAD,
        _m.ASSET_V7_MODE: _m.ASSET_V7_PAYLOAD,
        _m.ASSET_V8_MODE: _m.ASSET_V8_PAYLOAD,
        _m.ASSET_V9_MODE: _m.ASSET_V9_PAYLOAD,
        _m.MARKET_MODE: _m.MARKET_PAYLOAD,
        _m.MARKET_GAPS_MODE: _m.MARKET_GAPS_PAYLOAD,
        _m.MARKET_HISTORY_MODE: _m.MARKET_HISTORY_PAYLOAD,
        _m.MARKET_TERMINAL_MODE: _m.MARKET_TERMINAL_PAYLOAD,
        _m.MARKET_PREVIEW_MODE: _m.MARKET_PREVIEW_PAYLOAD,
        _m.EVENT_MODE: _m.EVENT_PAYLOAD,
        _m.MARKET_LIVE_MODE: _m.MARKET_LIVE_PAYLOAD,
        _m.MARKET_LIVE_V2_MODE: _m.MARKET_LIVE_V2_PAYLOAD,
        _m.MARKET_DAILY_MODE: _m.MARKET_DAILY_PAYLOAD,
        _m.UNIFIED_NAVIGATION_MODE: _m.UNIFIED_NAVIGATION_PAYLOAD,
        _m.MARKET_BREADTH_MODE: _m.MARKET_BREADTH_PAYLOAD,
        _m.ETF_WEEKLY_MODE: _m.ETF_WEEKLY_PAYLOAD,
        _m.DOSSIERS_MODE: _m.DOSSIERS_PAYLOAD,
        _m.DISCOVERY_MODE: _m.DISCOVERY_PAYLOAD,
        _m.FINGPT_MODE: _m.FINGPT_PAYLOAD,
        _m.ETF_WEEKLY_V2_MODE: _m.ETF_WEEKLY_V2_PAYLOAD,
        _m.ETF_HISTORICAL_MODE: _m.ETF_HISTORICAL_PAYLOAD,
        _m.ETF_WEEKLY_ADMISSION_MODE: _m.ETF_WEEKLY_ADMISSION_PAYLOAD,
        _m.ETF_WEEKLY_ADMISSION_V2_MODE: _m.ETF_WEEKLY_ADMISSION_V2_PAYLOAD,
    }[mode]
    _m.c.clean(source, target)
    _m.c.git(source, "merge-base", "--is-ancestor", payload, target)
    if mode in {_m.MARKET_LIVE_MODE, _m.MARKET_LIVE_V2_MODE, _m.MARKET_DAILY_MODE, _m.FINGPT_MODE}:
        _m.c.git(source, "merge-base", "--is-ancestor", previous, payload)
    if mode == _m.EVENT_MODE:
        for ancestor, descendant in (
            (_m.EVENT_FEATURE, _m.EVENT_BASE),
            (_m.EVENT_BASE, _m.EVENT_MCP_BASE),
            (_m.EVENT_MCP_BASE, _m.EVENT_MAIN_BASE),
            (_m.EVENT_MAIN_BASE, payload),
        ):
            _m.c.git(source, "merge-base", "--is-ancestor", ancestor, descendant)
        if _m.c.git(source, "rev-parse", f"{_m.EVENT_FEATURE}:app") != _m.c.git(
            source, "rev-parse", f"{_m.EVENT_BASE}:app"
        ):
            raise _m.UpdateBlocked("event_upgrade_feature_changed")
    paths = {_m.MODULE, _m.TEST, _m.ASSET_EVIDENCE}
    if mode == _m.MARKET_MODE:
        paths.add(_m.MARKET_GATEWAY)
    for revision in (payload, target):
        paths.update(
            _m.c.git(source, "diff", "--no-renames", "--name-only", previous, revision).splitlines()
        )
    result = {}
    for name in sorted(paths):
        blob = _m.c.git(source, "rev-parse", f"{target}:{name}")
        actual_mode = _m.c.git(source, "ls-tree", target, "--", name).split()[0]
        if actual_mode not in {"100644", "100755"}:
            raise _m.UpdateBlocked("asset_upgrade_payload_changed")
        if name == _m.ASSET_EVIDENCE:
            if actual_mode != "100644" or _m.hashlib.sha256(
                _m.g.git_bytes(source, target, "evidence.py")
            ).hexdigest() != (
                {
                    _m.ASSET_V9_MODE: _m.ASSET_V9_EVIDENCE_SHA256,
                    _m.MARKET_PREVIEW_MODE: _m.MARKET_PREVIEW_EVIDENCE_SHA256,
                    _m.EVENT_MODE: _m.EVENT_EVIDENCE_SHA256,
                    _m.MARKET_LIVE_MODE: _m.MARKET_LIVE_EVIDENCE_SHA256,
                    _m.MARKET_LIVE_V2_MODE: _m.MARKET_LIVE_V2_EVIDENCE_SHA256,
                    _m.MARKET_DAILY_MODE: _m.MARKET_LIVE_V2_EVIDENCE_SHA256,
                    _m.UNIFIED_NAVIGATION_MODE: _m.UNIFIED_NAVIGATION_EVIDENCE_SHA256,
                    _m.MARKET_BREADTH_MODE: _m.MARKET_BREADTH_EVIDENCE_SHA256,
                    _m.ETF_WEEKLY_ADMISSION_MODE: _m.ETF_WEEKLY_ADMISSION_EVIDENCE_SHA256,
                    _m.ETF_WEEKLY_ADMISSION_V2_MODE: _m.ETF_WEEKLY_ADMISSION_V2_EVIDENCE_SHA256,
                    _m.FINGPT_MODE: _m.EVENT_EVIDENCE_SHA256,
                }[mode]
                if mode
                in {
                    _m.ASSET_V9_MODE,
                    _m.MARKET_PREVIEW_MODE,
                    _m.MARKET_BREADTH_MODE,
                    _m.EVENT_MODE,
                    _m.MARKET_LIVE_MODE,
                    _m.MARKET_LIVE_V2_MODE,
                    _m.MARKET_DAILY_MODE,
                    _m.UNIFIED_NAVIGATION_MODE,
                    _m.ETF_WEEKLY_ADMISSION_MODE,
                    _m.ETF_WEEKLY_ADMISSION_V2_MODE,
                    _m.FINGPT_MODE,
                }
                else (
                    _m.MARKET_TERMINAL_EVIDENCE_SHA256
                    if mode == _m.MARKET_TERMINAL_MODE
                    else (
                        (
                            _m.ASSET_V8_EVIDENCE_SHA256
                            if mode == _m.ASSET_V8_MODE
                            else _m.ASSET_V7_EVIDENCE_SHA256
                        )
                        if mode in {_m.ASSET_V7_MODE, _m.ASSET_V8_MODE}
                        else (
                            _m.ASSET_V6_EVIDENCE_SHA256
                            if mode
                            in {
                                _m.ASSET_V6_MODE,
                                _m.ETF_WEEKLY_MODE,
                                _m.DOSSIERS_MODE,
                                _m.DISCOVERY_MODE,
                                _m.ETF_WEEKLY_V2_MODE,
                                _m.ETF_HISTORICAL_MODE,
                                _m.ETF_WEEKLY_ADMISSION_MODE,
                                _m.ETF_WEEKLY_ADMISSION_V2_MODE,
                            }
                            else _m.ASSET_EVIDENCE_SHA256
                        )
                    )
                )
            ):
                raise _m.UpdateBlocked("asset_upgrade_evidence_changed")
        elif mode == _m.MARKET_MODE and name == _m.MARKET_GATEWAY:
            if (
                actual_mode != "100644"
                or _m.hashlib.sha256(
                    _m.g.git_bytes(source, target, "gateway_upgrade.py")
                ).hexdigest()
                != _m.MARKET_GATEWAY_SHA256
            ):
                raise _m.UpdateBlocked("market_upgrade_gateway_changed")
        elif mode in {_m.ETF_WEEKLY_ADMISSION_MODE, _m.ETF_WEEKLY_ADMISSION_V2_MODE} and name in {
            "outputs/research-web-architecture/index.html",
            "outputs/research-web-architecture/api-atlas.html",
        }:
            if actual_mode != "100644":
                raise _m.UpdateBlocked("asset_upgrade_payload_changed")
        elif (
            mode
            in {
                _m.ETF_WEEKLY_ADMISSION_MODE,
                _m.ETF_WEEKLY_ADMISSION_V2_MODE,
                _m.FINGPT_MODE,
                *_m.EVENT_PRESERVATION_MODES,
            }
            and name not in {_m.MODULE, _m.TEST}
            and not name.startswith(("docs/", ".ai/reports/"))
            and not (
                mode == _m.FINGPT_MODE and name == "outputs/research-web-architecture/index.html"
            )
        ):
            if (
                blob != _m.c.git(source, "rev-parse", f"{payload}:{name}")
                or actual_mode != _m.c.git(source, "ls-tree", payload, "--", name).split()[0]
            ):
                raise _m.UpdateBlocked("asset_upgrade_payload_changed")
        elif name.startswith(("docs/", "tests/", ".ai/reports/")) or name in {
            _m.MODULE,
            "README.md",
            "outputs/research-web-architecture/index.html",
            "outputs/research-web-architecture/api-atlas.html",
        }:
            pass
        elif (
            blob != _m.c.git(source, "rev-parse", f"{payload}:{name}")
            or actual_mode != _m.c.git(source, "ls-tree", payload, "--", name).split()[0]
        ):
            raise _m.UpdateBlocked("asset_upgrade_payload_changed")
        result[name] = blob
    _m.log.info("asset_upgrade_payload_reviewed profile=%s files=%s", mode, len(result))
    return result


def _review_fixed_product(
    source, target, previous, payload, *, code, operator_doc, setup_blobs=None
):
    """Bind the product tree and the reviewed additions needed to deploy it."""
    _m = _facade()
    _m.c.clean(source, target)
    _m.c.git(source, "merge-base", "--is-ancestor", previous, payload)
    _m.c.git(source, "merge-base", "--is-ancestor", payload, target)
    for name in (
        "requirements/web.in",
        "requirements/web.lock",
        "runtimes/research_web.json",
        "scripts/setup_web.py",
        "setup-web.sh",
        "setup-web.cmd",
    ):
        before = _m.c.git(source, "ls-tree", previous, "--", name)
        after = _m.c.git(source, "ls-tree", payload, "--", name)
        if name == "scripts/setup_web.py" and setup_blobs is not None:
            valid = (before, after) == tuple(f"100755 blob {blob}\t{name}" for blob in setup_blobs)
        else:
            valid = before == after
        if not valid:
            raise _m.UpdateBlocked(f"{code}_install_contract_changed")

    # Compare payload to executor directly so even a reversion to the previous
    # release remains visible. Raw NUL-delimited records preserve path and mode.
    raw = _m.c.git(
        source,
        "diff",
        "--raw",
        "-z",
        "--no-abbrev",
        "--no-renames",
        "--ignore-submodules=none",
        payload,
        target,
    )
    fields = raw[:-1].split("\0") if raw.endswith("\0") else []
    if not fields or len(fields) % 2:
        raise _m.UpdateBlocked(f"{code}_operator_missing")
    reviewed = {"product_tree": _m.c.git(source, "rev-parse", f"{payload}^{{tree}}")}
    for offset in range(0, len(fields), 2):
        metadata, name = fields[offset : offset + 2]
        match = _m.re.fullmatch(
            r":(000000|100644) 100644 [a-f0-9]{40} ([a-f0-9]{40}) [AM]", metadata
        )
        if (
            match is None
            or name in reviewed
            or (name not in {_m.MODULE, _m.TEST} and not operator_doc(name))
        ):
            _m.log.warning(f"{code}_payload_changed")
            raise _m.UpdateBlocked(f"{code}_payload_changed")
        reviewed[name] = match.group(2)
    if not {_m.MODULE, _m.TEST} <= reviewed.keys():
        raise _m.UpdateBlocked(f"{code}_operator_missing")
    _m.log.info("%s_payload_reviewed files=%s", code, len(reviewed) - 1)
    return reviewed


def review_research_bot(source: Path, target: str):
    _m = _facade()
    return _m._review_fixed_product(
        source,
        target,
        _m.RESEARCH_BOT_PREVIOUS,
        _m.RESEARCH_BOT_PAYLOAD,
        code="research_bot_upgrade",
        operator_doc=lambda name: name.startswith(("docs/", ".ai/reports/")),
    )


def review_research_bot_v2(source: Path, target: str):
    _m = _facade()
    if _m.RESEARCH_BOT_V2_PREVIOUS == _m.RESEARCH_BOT_V2_PAYLOAD:
        raise _m.UpdateBlocked("research_bot_upgrade_payload_unbound")
    return _m._review_fixed_product(
        source,
        target,
        _m.RESEARCH_BOT_V2_PREVIOUS,
        _m.RESEARCH_BOT_V2_PAYLOAD,
        code="research_bot_upgrade",
        operator_doc=lambda name: name.startswith(("docs/", ".ai/reports/")),
    )


def review_storage_identity(source: Path, target: str):
    _m = _facade()
    previous, payload = _m.STORAGE_IDENTITY_PREVIOUS, _m.STORAGE_IDENTITY_PAYLOAD
    if not all(_m.g.SHA.fullmatch(sha) for sha in (previous, payload)):
        raise _m.UpdateBlocked("storage_identity_upgrade_release_unbound")
    published = _m.STORAGE_IDENTITY_PUBLISHED_PRODUCT
    original_base = _m.c.git(source, "rev-parse", f"{published}^1")
    _m.c.git(source, "merge-base", "--is-ancestor", original_base, previous)
    _m.c.git(source, "merge-base", "--is-ancestor", published, payload)

    def changed_paths(base, head):
        raw = _m.c.git(
            source,
            "diff",
            "--name-only",
            "-z",
            "--no-renames",
            "--ignore-submodules=none",
            base,
            head,
        )
        return set(raw.removesuffix("\0").split("\0")) if raw else set()

    original_paths = changed_paths(original_base, published)
    if not original_paths or original_paths != changed_paths(previous, payload):
        raise _m.UpdateBlocked("storage_identity_upgrade_product_scope_changed")
    for name in sorted(original_paths):
        original_entry = _m.c.git(source, "ls-tree", published, "--", name)
        refreshed_entry = _m.c.git(source, "ls-tree", payload, "--", name)
        # The two PRs update some of the same documents. Their combined bytes
        # belong to the fixed refreshed payload and its independent review.
        if name.startswith(("docs/", ".ai/reports/")):
            original_entry = original_entry.partition(" ")[0]
            refreshed_entry = refreshed_entry.partition(" ")[0]
        if not original_entry or original_entry != refreshed_entry:
            raise _m.UpdateBlocked("storage_identity_upgrade_product_scope_changed")
    return _m._review_fixed_product(
        source,
        target,
        previous,
        payload,
        code="storage_identity_upgrade",
        operator_doc=_m.STORAGE_IDENTITY_OPERATOR_DOCS.__contains__,
    )


def review(source: Path, target: str, mode="reviewed-model-providers-v1", previous=None):
    """Only the reviewed model payload plus this operator, its test and documentation."""
    _m = _facade()
    _m.previous_for(mode, previous)
    if mode == _m.REVIEWED_MODE or (mode == _m.FINGPT_MODE and previous is not None):
        return _m.review_assets(source, target, mode, previous)
    if mode in _m.TRIAL_MODES:
        if target != _m.TRIAL_PAYLOAD:
            raise _m.UpdateBlocked("trial_retirement_product_changed")
        _m.c.clean(source, target)
        return {"product_tree": _m.c.git(source, "rev-parse", f"{target}^{{tree}}")}
    if mode == _m.RESEARCH_BOT_MODE:
        return _m.review_research_bot(source, target)
    if mode == _m.RESEARCH_BOT_V2_MODE:
        return _m.review_research_bot_v2(source, target)
    if mode == _m.STORAGE_IDENTITY_MODE:
        return _m.review_storage_identity(source, target)
    if mode == _m.STRATEGY_VALIDATION_MODE:
        return _m._review_fixed_product(
            source,
            target,
            _m.STRATEGY_VALIDATION_PREVIOUS,
            _m.STRATEGY_VALIDATION_PAYLOAD,
            code="strategy_validation_upgrade",
            operator_doc=_m.STRATEGY_VALIDATION_OPERATOR_DOCS.__contains__,
        )
    if mode == _m.LOCAL_KNOWLEDGE_MODE:
        if not _m.g.SHA.fullmatch(_m.LOCAL_KNOWLEDGE_PAYLOAD):
            raise _m.UpdateBlocked("local_knowledge_upgrade_release_unbound")
        return _m._review_fixed_product(
            source,
            target,
            _m.LOCAL_KNOWLEDGE_PREVIOUS,
            _m.LOCAL_KNOWLEDGE_PAYLOAD,
            code="local_knowledge_upgrade",
            operator_doc=_m.LOCAL_KNOWLEDGE_OPERATOR_DOCS.__contains__,
            setup_blobs=_m.LOCAL_KNOWLEDGE_SETUP_BLOBS,
        )
    if mode in _m.ASSET_MODES:
        return _m.review_assets(source, target, mode)
    _m.c.clean(source, target)
    _m.c.git(source, "merge-base", "--is-ancestor", _m.PAYLOAD, target)
    _m.c.git(source, "merge-base", "--is-ancestor", _m.NAVIGATION_PAYLOAD, target)
    paths = _m.c.git(
        source, "diff", "--no-renames", "--name-only", _m.PREVIOUS, target
    ).splitlines()
    # A reverted file disappears from PREVIOUS..target; still require every
    # reviewed navigation file so the deployed product cannot silently regress.
    paths = sorted(set(paths) | _m.NAVIGATION_FILES)
    result = {}
    for name in paths:
        blob = _m.c.git(source, "rev-parse", f"{target}:{name}")
        if name.startswith(("docs/", "tests/", ".ai/reports/")) or name in {
            _m.MODULE,
            "README.md",
            "outputs/research-web-architecture/index.html",
            "outputs/research-web-architecture/api-atlas.html",
        }:
            pass
        elif name in (_m.WORKFLOW, _m.CONSTRAINTS):
            original = _m.c.git(source, "show", f"{_m.PAYLOAD}:{name}")
            expected = original
            if name == _m.WORKFLOW and _m.TEST not in original:
                expected = original.replace(
                    "tests/research_web/test_gateway_upgrade.py",
                    "tests/research_web/test_gateway_upgrade.py " + _m.TEST,
                    1,
                )
            expected = expected.replace("timeout-minutes: 20", "timeout-minutes: 30", 1)
            if _m.c.git(source, "show", f"{target}:{name}") != expected:
                raise _m.UpdateBlocked("model_upgrade_workflow_scope_changed")
        else:
            expected = _m.NAVIGATION_PAYLOAD if name in _m.NAVIGATION_FILES else _m.PAYLOAD
            expected_blob = _m.c.git(source, "rev-parse", f"{expected}:{name}")
            expected_mode = _m.c.git(source, "ls-tree", expected, "--", name).split()[0]
            actual_mode = _m.c.git(source, "ls-tree", target, "--", name).split()[0]
            if blob != expected_blob or expected_mode != actual_mode:
                raise _m.UpdateBlocked("model_upgrade_payload_changed")
        result[name] = blob
    if _m.MODULE not in result or _m.TEST not in result:
        raise _m.UpdateBlocked("model_upgrade_operator_missing")
    _m.log.info(
        "model_upgrade_payload_reviewed files=%s navigation_files=%s",
        len(result),
        len(_m.NAVIGATION_FILES.intersection(result)),
    )
    return result
