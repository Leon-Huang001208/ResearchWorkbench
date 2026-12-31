"""Weekly legacy monitoring bridge and bounded private record helpers."""

from __future__ import annotations

import sys


def _facade():
    module = sys.modules.get(f"{__package__}.model_provider_upgrade")
    if module is not None:
        return module
    from . import model_provider_upgrade

    return model_provider_upgrade


def _weekly_digest(value):
    _m = _facade()
    return _m.hashlib.sha256(
        _m.json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def _weekly_private_json(path):
    """Bind a bounded private single-link file to its checked inode, without following links."""
    _m = _facade()
    from app.research_web.report_workflows.legacy_monitoring import validate_existing_path

    path = validate_existing_path(path, private=True)
    before = path.stat(follow_symlinks=False)
    if _m.stat.S_IMODE(before.st_mode) != 0o600 or before.st_size > 256 * 1024:
        raise _m.UpdateBlocked("weekly_monitoring_file_unsafe")
    descriptor = _m.os.open(path, _m.os.O_RDONLY | _m.os.O_NOFOLLOW)
    try:
        opened = _m.os.fstat(descriptor)
        raw = _m.os.read(descriptor, 256 * 1024 + 1)
        after = path.stat(follow_symlinks=False)
        identity = lambda item: (
            item.st_dev,
            item.st_ino,
            item.st_size,
            item.st_mtime_ns,
            item.st_ctime_ns,
            item.st_uid,
            item.st_mode,
            item.st_nlink,
        )
        if (
            identity(before) != identity(opened)
            or identity(opened) != identity(after)
            or len(raw) != before.st_size
        ):
            raise _m.UpdateBlocked("weekly_monitoring_file_changed")

        def unique(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError("duplicate JSON field")
                value[key] = item
            return value

        value = _m.json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        if not isinstance(value, dict):
            raise _m.UpdateBlocked("weekly_monitoring_file_invalid")
        return value
    finally:
        _m.os.close(descriptor)


def _weekly_publish(path, value):
    """Publish an immutable decision record under the operator lock, then fsync its directory."""
    _m = _facade()
    from app.research_web.report_workflows.legacy_monitoring import validate_existing_path

    validate_existing_path(path.parent, directory=True, private=True)
    raw = _m.json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    if len(raw) > 256 * 1024:
        raise _m.UpdateBlocked("weekly_monitoring_record_oversize")
    if path.exists() or path.is_symlink():
        if _m._weekly_private_json(path) != value:
            raise _m.UpdateBlocked("weekly_monitoring_record_changed")
        _m.c.sync_directory(path.parent)
        return
    temporary = path.with_name(path.name + "." + _m.uuid4().hex + ".tmp")
    descriptor = _m.os.open(
        temporary, _m.os.O_WRONLY | _m.os.O_CREAT | _m.os.O_EXCL | _m.os.O_NOFOLLOW, 0o600
    )
    try:
        with _m.os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
            stream.flush()
            _m.os.fsync(stream.fileno())
        # The original operator EX lock serializes publication in this private directory.
        if path.exists() or path.is_symlink():
            raise _m.UpdateBlocked("weekly_monitoring_record_changed")
        _m.os.replace(temporary, path)
        _m.c.sync_directory(path.parent)
        if _m._weekly_private_json(path) != value:
            raise _m.UpdateBlocked("weekly_monitoring_record_changed")
    finally:
        if temporary.exists() or temporary.is_symlink():
            temporary.unlink()


def _weekly_action(path):
    _m = _facade()
    from app.research_web.report_workflows.legacy_monitoring import LegacyMonitoringExpectation

    value = _m._weekly_private_json(path)
    keys = {
        "run_id",
        "session_id",
        "version",
        "owner_id",
        "run_sha256",
        "context_sha256",
        "snapshot_sha256",
        "contract_sha256",
    }
    expected = value.get("expected_identity")
    if (
        set(value) != {"schema_version", "profile", "operation_id", "expected_identity"}
        or type(value.get("schema_version")) is not int
        or value["schema_version"] != 1
        or value.get("profile") != "weekly-legacy-monitoring-v1"
        or value.get("operation_id") != _m.WEEKLY_OPERATION_ID
        or not isinstance(expected, dict)
        or set(expected) != keys
        or type(expected.get("version")) is not int
        or expected["version"] < 1
        or any(not isinstance(expected[key], str) for key in keys - {"version"})
        or not _m.re.fullmatch(r"[a-f0-9]{32}", expected["run_id"])
        or any(
            not _m.re.fullmatch(r"[a-f0-9]{64}", expected[key])
            for key in keys
            if key.endswith("sha256")
        )
    ):
        raise _m.UpdateBlocked("weekly_monitoring_action_invalid")
    try:
        if any(str(_m.UUID(expected[key])) != expected[key] for key in ("owner_id", "session_id")):
            raise ValueError("UUID")
    except ValueError as error:
        raise _m.UpdateBlocked("weekly_monitoring_action_invalid") from error
    if _m._weekly_digest(value) != _m.WEEKLY_ACTION_SHA256:
        raise _m.UpdateBlocked("weekly_monitoring_action_unreviewed")
    return value, LegacyMonitoringExpectation(**expected)


async def _weekly_native_catalog_idle(manager):
    """Read every Native parent and its catalog; reject missing, duplicate and orphan children."""
    _m = _facade()
    from app.research_web.client import ExternalHarnessRuntimeClient

    del manager
    async with ExternalHarnessRuntimeClient() as client:
        native = await client.rpc("session.list", {})
        items = native.get("items")
        if not isinstance(items, list):
            raise _m.UpdateBlocked("weekly_monitoring_native_unknown")
        rows = {}
        for row in items:
            if (
                not isinstance(row, dict)
                or not isinstance(row.get("sessionId"), str)
                or not row["sessionId"]
                or row["sessionId"] in rows
                or row.get("running") is not False
            ):
                raise _m.UpdateBlocked("weekly_monitoring_native_unknown")
            rows[row["sessionId"]] = row
        linked = set()
        for sid, row in rows.items():
            if row.get("origin") == "subagent":
                continue
            children = await client.rpc(
                "subagent.list", {"parentSessionId": sid, "activityOnly": True}
            )
            entries = children.get("entries")
            if not isinstance(entries, list):
                raise _m.UpdateBlocked("weekly_monitoring_native_unknown")
            for child in entries:
                if (
                    not isinstance(child, dict)
                    or child.get("kind") != "child"
                    or child.get("activity") != "inactive"
                    or child.get("mode") not in {"one-shot", "continuable", "unknown"}
                ):
                    raise _m.UpdateBlocked("weekly_monitoring_native_unknown")
                cid = child.get("id")
                live = rows.get(cid) if isinstance(cid, str) else None
                if (
                    cid in linked
                    or not live
                    or cid == sid
                    or live.get("parentSessionId") != sid
                    or live.get("origin") != "subagent"
                ):
                    raise _m.UpdateBlocked("weekly_monitoring_native_unknown")
                linked.add(cid)
        for sid, row in rows.items():
            if (row.get("origin") == "subagent" or row.get("parentSessionId")) and (
                sid not in linked
                or row.get("parentSessionId") not in rows
                or row.get("origin") != "subagent"
            ):
                raise _m.UpdateBlocked("weekly_monitoring_native_unknown")


def _weekly_native_idle(manager):
    _m = _facade()
    probes = [probe for probe in manager._service_probes() if probe.role == "runtime"]
    if len(probes) != 1 or manager._active_research_read_only(probes[0]) != []:
        raise _m.UpdateBlocked("weekly_monitoring_native_unknown")
    _m.asyncio.run(_m.asyncio.wait_for(_m._weekly_native_catalog_idle(manager), timeout=60))


def _weekly_record_presence(intent_path, receipt_path):
    """Reject linked or orphan records before any domain action or intent publication."""
    _m = _facade()
    intent_present = intent_path.exists() or intent_path.is_symlink()
    receipt_present = receipt_path.exists() or receipt_path.is_symlink()
    if intent_path.is_symlink() or receipt_path.is_symlink():
        raise _m.UpdateBlocked("weekly_monitoring_record_unsafe")
    if receipt_present and not intent_present:
        raise _m.UpdateBlocked("weekly_monitoring_intent_missing")
    return intent_present, receipt_present


def weekly_monitoring_bridge(home, state, manager, action_path=None, *, recovering=False):
    """End only the sealed legacy wait, retaining its unknown outcome across code rollback.

    Called under supervisor, admission and operator EX locks, before the original
    Operations.idle. Catalog locks are released before any Host GET.
    """
    _m = _facade()
    from app.research_web.report_workflows.catalog import ReportWorkflowService
    from app.research_web.report_workflows.owner import resolve_primary_owner

    root = home / "research-web"
    folder = home / "server/run"
    intent_path = folder / "weekly-monitoring-intent.json"
    receipt_path = folder / "weekly-monitoring-receipt.json"
    intent_present, receipt_present = _m._weekly_record_presence(intent_path, receipt_path)
    existing_receipt = _m._weekly_private_json(receipt_path) if receipt_present else None
    if recovering:
        intent = _m._weekly_private_json(intent_path)
        action_path = _m.Path(intent["action_path"])
    action, expected = _m._weekly_action(action_path)
    action_info = _m.Path(action_path).stat(follow_symlinks=False)
    identity = root.stat(follow_symlinks=False)
    binding = {
        "schema_version": 1,
        "profile": _m.ETF_WEEKLY_ADMISSION_MODE,
        "operation_id": _m.WEEKLY_OPERATION_ID,
        "action_sha256": _m.WEEKLY_ACTION_SHA256,
        "action_path": str(_m.Path(action_path).absolute()),
        "action_identity": [
            action_info.st_dev,
            action_info.st_ino,
            action_info.st_size,
            action_info.st_mtime_ns,
        ],
        "root": str(root),
        "root_identity": [identity.st_dev, identity.st_ino],
        "expected_identity": action["expected_identity"],
    }
    owner_service = _m.SimpleNamespace(
        store=_m.SimpleNamespace(root=root), report_primary_owner_root=home / "server"
    )
    owner_check = lambda owner: resolve_primary_owner(owner_service, owner)
    owner_check(expected.owner_id)
    if not _m.reserved_owners(home / "server", state["transaction"]):
        raise _m.UpdateBlocked("weekly_monitoring_owner_unknown")
    catalog = ReportWorkflowService.open_for_maintenance(root)
    with catalog._exclusive():
        row = _m.copy.deepcopy(catalog.data["runs"].get(expected.run_id))
    if existing_receipt is not None:
        # A receipt can only describe an already committed after-state. Validate
        # it before the before-state CAS; malformed records cannot authorize it.
        observed_receipt = {
            **binding,
            "before_sha256": expected.run_sha256,
            "after_sha256": _m._weekly_digest(row),
            "domain_receipt": row.get("monitoring_end_receipt") if isinstance(row, dict) else None,
            "preserve_unknown": True,
            "native_cancelled": False,
        }
        if (
            existing_receipt != observed_receipt
            or row.get("status") != "cancelled"
            or row.get("monitoring_disposition") != "ended_by_user"
            or row.get("research_submission_state") != "unknown"
        ):
            raise _m.UpdateBlocked("weekly_monitoring_receipt_changed")
    if intent_present:
        intent = _m._weekly_private_json(intent_path)
        if (
            set(intent) != set(binding) | {"before"}
            or any(intent.get(key) != value for key, value in binding.items())
            or _m._weekly_digest(intent["before"]) != expected.run_sha256
        ):
            raise _m.UpdateBlocked("weekly_monitoring_intent_changed")
        if not recovering:
            # A prior rename may have committed before its directory fsync
            # returned. Confirm durable intent before permitting the CAS.
            _m._weekly_publish(intent_path, intent)
    else:
        if recovering or receipt_present or _m._weekly_digest(row) != expected.run_sha256:
            raise _m.UpdateBlocked("weekly_monitoring_intent_missing")
        # Validate domain contract and Native before publishing any intent.
        catalog.end_legacy_monitoring(
            expected, operation_id=_m.WEEKLY_OPERATION_ID, owner_check=owner_check, apply=False
        )
        _m._weekly_native_idle(manager)
        intent = {**binding, "before": row}
        _m._weekly_publish(intent_path, intent)
    if recovering:
        if not receipt_present:
            raise _m.UpdateBlocked("weekly_monitoring_receipt_missing")
        domain_receipt = catalog.end_legacy_monitoring(
            expected, operation_id=_m.WEEKLY_OPERATION_ID, owner_check=owner_check, apply=False
        )
        if domain_receipt.get("status") == "dry_run":
            raise _m.UpdateBlocked("weekly_monitoring_recovery_before_action")
    else:
        _m._weekly_native_idle(manager)
        again, _ = _m._weekly_action(action_path)
        current_action = _m.Path(action_path).stat(follow_symlinks=False)
        current_root = root.stat(follow_symlinks=False)
        if (
            again != action
            or [
                current_action.st_dev,
                current_action.st_ino,
                current_action.st_size,
                current_action.st_mtime_ns,
            ]
            != binding["action_identity"]
            or [current_root.st_dev, current_root.st_ino] != binding["root_identity"]
        ):
            raise _m.UpdateBlocked("weekly_monitoring_identity_changed")
        domain_receipt = catalog.end_legacy_monitoring(
            expected,
            operation_id=_m.WEEKLY_OPERATION_ID,
            owner_check=owner_check,
            apply=_m._weekly_digest(row) == expected.run_sha256,
        )
        _m.c.sync_directory(catalog.root)
    with catalog._exclusive():
        after = _m.copy.deepcopy(catalog.data["runs"].get(expected.run_id))
    wanted = {
        **intent["before"],
        "status": "cancelled",
        "monitoring_disposition": "ended_by_user",
        "monitoring_end_receipt": domain_receipt,
    }
    if (
        after != wanted
        or after.get("research_submission_state") != "unknown"
        or domain_receipt.get("native_cancelled") is not False
    ):
        raise _m.UpdateBlocked("weekly_monitoring_after_changed")
    receipt = {
        **binding,
        "before_sha256": expected.run_sha256,
        "after_sha256": _m._weekly_digest(after),
        "domain_receipt": domain_receipt,
        "preserve_unknown": True,
        "native_cancelled": False,
    }
    if recovering:
        if _m._weekly_private_json(receipt_path) != receipt:
            raise _m.UpdateBlocked("weekly_monitoring_receipt_changed")
        # Recovery may own a deliberately stopped Host. Disk validation must
        # not require HTTP or replay the independently committed decision.
        return
    else:
        try:
            _m._weekly_publish(receipt_path, receipt)
        except OSError as error:
            raise _m.UpdateBlocked("weekly_monitoring_action_committed_receipt_pending") from error
    # The catalog lock is no longer held. GET refreshes the old Host's cached row.
    observed = _m.request_json(
        f"http://127.0.0.1:{state['config']['web_port']}/api/research/report-runs/{expected.run_id}"
    )
    from app.research_web.report_workflows.runtime import _public_metadata

    public_after = _public_metadata({key: value for key, value in after.items() if key != "path"})
    if observed != public_after:
        raise _m.UpdateBlocked("weekly_monitoring_host_refresh_unknown")
    _m.log.info("weekly_monitoring_bridge_verified preserve_unknown=true native_cancelled=false")
