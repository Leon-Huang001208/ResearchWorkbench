"""Explicit L0 intake from the bound inbox. No upstream content or parsing calls."""

import asyncio
import os
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from core.observability import get_logger

from ..datahub.security import directory
from ..store import StoreError
from .storage import canonical, digest, fail
from .sync import EXTENSIONS, IDENTITY_KEYS, _temporary

log = get_logger(__name__)


async def _check_source(sync, config):
    client, binding = await sync._authorized()
    await sync._check_base(client, binding, config["knowledge_base_id"])
    if sync.store.config() != config:
        fail("knowledge_sync_configuration_changed")
    sync._claim(sync.default_root, config, create=False)


@contextmanager
def _exact_parent(root, parts):
    # Sync keys come from scandir. APFS may open a different spelling of the same entry.
    with directory(root) as root_fd:
        fd = root_fd
        try:
            for index, part in enumerate(parts):
                with os.scandir(fd) as entries:
                    if not any(entry.name == part for entry in entries):
                        fail("knowledge_intake_path_invalid", 422)
                if index == len(parts) - 1:
                    yield fd
                    return
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                if fd != root_fd:
                    os.close(fd)
                fd = child
        finally:
            if fd != root_fd:
                os.close(fd)


def _inspect(sync, paths):
    observations, errors = {}, {}
    for path in dict.fromkeys(paths):
        parts = path.split("/")
        if (
            len(path) > 1024
            or "\\" in path
            or not path.isprintable()
            or any(not part or _temporary(part) for part in parts)
        ):
            errors[path] = "knowledge_intake_path_invalid"
        elif Path(path).suffix.lower() not in EXTENSIONS:
            errors[path] = "knowledge_sync_extension_unsupported"
        else:
            try:
                with _exact_parent(sync.default_root, parts) as fd:
                    observations[path] = sync._read_at(fd, parts[-1])
            except StoreError as exc:
                errors[path] = exc.code
            except OSError:
                errors[path] = "knowledge_sync_source_unavailable"
    return observations, errors


async def intake(sync, body):
    """Caller holds both binding and sync locks through final authorization and commit."""
    config = sync.store.config()
    if not config or config["source_root"] != str(sync.default_root):
        fail("knowledge_intake_source_required", 409)
    await _check_source(sync, config)
    source_id = _source_id(sync, config)
    if body.mode in ("batch", "undo"):
        if body.source_id != source_id:
            fail("knowledge_intake_source_mismatch", 403)
        result = sync.store.intake_batch(config, source_id, body.batch_id, undo=body.mode == "undo")
        log.info(
            "knowledge_intake_batch",
            batch_id=body.batch_id,
            mode=body.mode,
            removed=len(result["removed"]),
        )
        return result
    observations, errors = await asyncio.to_thread(_inspect, sync, body.paths)
    await _check_source(sync, config)
    _recheck_files(sync, observations, errors)
    previous = {row["path"]: row for row in sync.store.rows(desired=True)}
    for path, value in observations.items():
        row = previous.get(path)
        value["expected"] = (row["version"], row["tombstone"]) if row else None
    seen = {}
    for path, row in previous.items():
        unchanged = path in observations and observations[path]["sha256"] == row["sha256"]
        if not row["tombstone"] and (path not in body.paths or unchanged):
            seen.setdefault(row["sha256"], path)
    items, types = [], Counter()
    for path in body.paths:
        if path in errors:
            items.append({"path": path, "status": "failed", "error": errors[path]})
            continue
        value = observations[path]
        sha = value["sha256"]
        old = previous.get(path)
        prior = old["version"] if old else 0
        unchanged = old and not old["tombstone"] and old["sha256"] == sha
        version = prior if unchanged else prior + 1
        match = seen.setdefault(sha, path)
        status = "unchanged" if unchanged else "revision" if old and not old["tombstone"] else "new"
        item = {
            "path": path,
            "title": Path(path).stem,
            "size": value["size"],
            "sha256": sha,
            "status": status,
            "version": version,
            "previous_version": version - 1 if version > 1 else None,
            "duplicate_of": match if unchanged or match != path else None,
        }
        items.append(item)
        types[Path(path).suffix.lower()] += 1
        previous[path] = {**item, "tombstone": False}
    counts = Counter(item["status"] for item in items)
    batch_id = uuid4().hex
    if body.mode == "register":
        batch = {
            "source_id": source_id,
            "batch_id": batch_id,
            "counts": dict(counts),
            "added": [],
            "removed": [],
            "undone": False,
        }
        sync.store.observe(observations, present=None, batch=batch, config=config)
    log.info("knowledge_intake_finished", batch_id=batch_id, mode=body.mode, counts=dict(counts))
    return {
        "batch_id": batch_id,
        "source_id": source_id,
        "knowledge_base_id": config["knowledge_base_id"],
        "mode": body.mode,
        "level": "L0",
        "custody": "reference",
        "historical_eligible": False,
        "counts": dict(counts),
        "types": dict(types),
        "total_bytes": sum(value["size"] for value in observations.values()),
        "duplicate_count": sum(item.get("duplicate_of") is not None for item in items),
        "items": items,
    }


def _recheck_files(sync, observations, errors):
    # A file may have been replaced during the second identity and grant check.
    for path, value in list(observations.items()):
        parts = path.split("/")
        try:
            with _exact_parent(sync.default_root, parts) as fd:
                info = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
                if sync._signature(info) == value["signature"]:
                    continue
        except (StoreError, OSError):
            errors[path] = "knowledge_sync_source_unavailable"
        errors.setdefault(path, "knowledge_sync_source_changing")
        del observations[path]


def _source_id(sync, config):
    scope = {key: config[key] for key in (*IDENTITY_KEYS, "knowledge_base_id", "source_root")}
    return digest(canonical({**scope, "owner": sync.store.owner}))
