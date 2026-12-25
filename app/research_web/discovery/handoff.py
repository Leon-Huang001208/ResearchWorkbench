"""Durable external-harness identity and immutable context for a manual discovery handoff."""

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

from core.observability import get_logger

from ..datahub.security import (
    _is_reparse_point,
    directory,
    json_bytes,
    read_file,
    sync_directory,
    write_new,
)
from ..store import StoreError
from .models import DiscoveryError
from .sources import SOURCE_POLICY

log = get_logger(__name__)
CONTEXT_FILE = "inputs/discovery-context.json"


def context_bytes(record):
    value = {
        "schema_version": "discovery-handoff-1",
        "handoff_id": record["handoff_id"],
        "session_id": record["session_id"],
        "target_mode": record["target_mode"],
        "dataset_id": record["dataset_id"],
        "dataset_manifest_sha256": record["dataset_manifest_sha256"],
        "selection_sha256": record["selection_sha256"],
        "cutoff": record["cutoff"],
        "retrieved_at": record["retrieved_at"],
        "question": record["question"],
        "horizon": record["horizon"],
        "materials": record["materials"],
        "source_policy": record.get("source_policy", SOURCE_POLICY),
    }
    if record.get("source_kind") == "news":
        value.update(
            schema_version="discovery-handoff-2",
            source_kind="news",
            associations=record.get("associations", []),
        )
    elif record.get("source_kind") == "registered_feed":
        value.update(
            source_kind="registered_feed",
            registered_feed=record["registered_feed"],
            attachment_ids=record["attachment_ids"],
            registered_feed_sources=record["registered_feed_sources"],
        )
    if "scenario_context" in record:
        value.update(
            schema_version="discovery-handoff-3", scenario_context=record["scenario_context"]
        )
    return json_bytes(value)


def write_context(research, record):
    raw = context_bytes(record)
    with directory(research.store.root, ("sessions", record["session_id"], "inputs")) as fd:
        if "discovery-context.json" in os.listdir(fd):
            if read_file(fd, "discovery-context.json") != raw:
                raise DiscoveryError("研究上下文已变化", "discovery_context_changed", 409)
        else:
            write_new(fd, "discovery-context.json", raw)
            sync_directory(fd)
    record["context_sha256"] = hashlib.sha256(raw).hexdigest()
    record["context_file"] = CONTEXT_FILE


async def ensure_session(research, record, *, mutate):
    """GETs only observe; bind discovery handoff directly to an external harness session."""
    await research.ensure_owned()
    async with research.lock:
        sid = record["session_id"]
        row = research.store.session(sid)
        expected = {
            "handoff_id": record["handoff_id"],
            "selection_sha256": record["selection_sha256"],
        }
        if row.get("purpose") != "discovery_research" or row.get("discovery_origin") != expected:
            raise DiscoveryError("研究会话归属不一致", "discovery_session_foreign", 409)
        is_external = (
            row.get("session_family") == "external_harness"
            or row.get("execution_engine") == "external_harness"
        )
        if (
            row.get("created") is True
            and row.get("discovery_creation_state") == "ready"
            and is_external
        ):
            record["state"] = "snapshot_ready"
            record.pop("code", None)
            return True
        if not mutate:
            if row.get("created") is True and not is_external:
                record["state"] = "session_configuration_required"
            return False
        destination = research.store.directory(sid) / "resources"
        if _is_reparse_point(destination) or (
            destination.exists()
            and any(
                _is_reparse_point(path) or (path.is_file() and path.stat().st_nlink != 1)
                for path in destination.rglob("*")
            )
        ):
            raise DiscoveryError("研究资源目录非法", "discovery_session_foreign", 409)
        resources_src = Path(__file__).parents[1] / "resources"
        if resources_src.is_dir():
            shutil.copytree(
                resources_src,
                destination,
                ignore=shutil.ignore_patterns("__pycache__"),
                dirs_exist_ok=True,
            )
        if row.get("model") is None and isinstance(getattr(research, "default_model", None), dict):
            selection = dict(research.default_model)
            provider = selection.get("provider")
            row.update(
                model=selection.get("model"),
                model_provider=provider,
                model_profile_id=(
                    research.model_profile_identity(provider)
                    if provider and callable(getattr(research, "model_profile_identity", None))
                    else None
                ),
            )
            if provider == "openai-compatible" and callable(
                getattr(research, "compatible_connection", None)
            ):
                connection = research.compatible_connection()
                if isinstance(connection, dict):
                    row["model_connection_binding"] = {
                        key: connection[key]
                        for key in ("base_url", "protocol", "credential_mode")
                        if key in connection
                    }
        row.update(
            session_family="external_harness",
            execution_engine="external_harness",
            fingpt_terminal=True,
            created=True,
            discovery_creation_state="ready",
            status="idle",
            updated_at=time.time(),
        )
        record["state"] = "snapshot_ready"
        record.pop("code", None)
        research.store.save()
        research.notify()
        log.info("discovery_session_ready", session_id=sid, engine="external_harness")
        return True


def trusted_context(research, record):
    """Only owned unchanged bytes can authorize the original research contract."""
    sid = record["session_id"]
    row = research.store.session(sid)
    expected = {"handoff_id": record["handoff_id"], "selection_sha256": record["selection_sha256"]}
    if row.get("purpose") != "discovery_research" or row.get("discovery_origin") != expected:
        raise DiscoveryError("研究会话归属不一致", "discovery_session_foreign", 409)
    try:
        manifest = research.datahub.snapshots.detail(sid, record["dataset_id"])
        if (
            manifest["manifest_sha256"] != record["dataset_manifest_sha256"]
            or manifest.get("discovery", {}).get("selection_sha256") != record["selection_sha256"]
        ):
            raise ValueError("snapshot_changed")
        with directory(
            research.store.root, (".control", "snapshots", sid, record["dataset_id"]), private=True
        ) as fd:
            for item in manifest["raw_files"]:
                bundle_raw = read_file(fd, item["name"], private=True)
                if hashlib.sha256(bundle_raw).hexdigest() != item["sha256"]:
                    raise ValueError("raw_changed")
        with directory(research.store.root, ("sessions", sid, "inputs")) as fd:
            raw = read_file(fd, "discovery-context.json")
        if (
            raw != context_bytes(record)
            or hashlib.sha256(raw).hexdigest() != record["context_sha256"]
        ):
            raise ValueError("context_changed")
        if record.get("source_kind") == "registered_feed":
            bundle = json.loads(bundle_raw)
            sources = bundle["registered_feed_sources"]
            if sources != record["registered_feed_sources"]:
                raise ValueError("registered_feed_sources_changed")
            for fid, source in sources.items():
                if source["id"] != "file:" + fid:
                    raise ValueError("registered_feed_reference_changed")
                stream, _ = research.store.open_file(sid, fid)
                with stream:
                    if hashlib.sha256(stream.read()).hexdigest() != source["sha256"]:
                        raise ValueError("registered_feed_input_changed")
    except (OSError, ValueError, KeyError, StoreError) as exc:
        log.warning("discovery_frozen_context_rejected", session_id=sid)
        raise DiscoveryError(
            "冻结研究资料或上下文校验失败", "discovery_context_changed", 409
        ) from exc
    return {
        "handoff_id": record["handoff_id"],
        "dataset_id": record["dataset_id"],
        "dataset_manifest_sha256": record["dataset_manifest_sha256"],
        "context_file": CONTEXT_FILE,
        "context_sha256": record["context_sha256"],
        "cutoff": record["cutoff"],
        "materials": record["materials"],
        "question": record["question"],
        "source_policy": record.get("source_policy", SOURCE_POLICY),
        **(
            {"source_kind": "registered_feed", "registered_feed_sources": sources}
            if record.get("source_kind") == "registered_feed"
            else {}
        ),
    }
