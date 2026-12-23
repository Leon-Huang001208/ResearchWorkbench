"""Read-only checks of legacy evidence and scoped aliases. No permissions are issued."""

import hashlib
import json
import os
import re
import stat
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, BinaryIO

from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger
from core.pit_time import validate_iso_date

from .data_migration import DataMigrationError, _is_allowed, _is_sensitive

log = get_logger(__name__)
Identifier = Annotated[str, Field(pattern=r"^\S(?:.*\S)?$", max_length=256)]


class _Row(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Scope(_Row):
    account: Identifier
    workspace: Identifier
    object_type: Identifier


class LegacyKey(Scope):
    source: Identifier
    legacy_id: Identifier


class Target(Scope):
    stable_id: Identifier


class Alias(_Row):
    key: LegacyKey
    target: Target


class Link(_Row):
    # Unstructured text has no identity. Keep it at its original row for review.
    key: LegacyKey | None = None
    original: str | None = None


class FileProof(_Row):
    path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Material(_Row):
    original: FileProof | None = None
    read_basis: FileProof | None = None
    author: Identifier | None = None
    written_on: str | None = None
    version: Identifier | None = None
    snapshot: FileProof | None = None
    available_at: str | None = None
    time_evidence: FileProof | None = None
    report_approval: FileProof | None = None


class AuditManifest(_Row):
    cutoff: str
    records: list[Material]
    mappings: list[Alias]
    links: list[Link]


class LegacyIndex:
    """Use only server-verified aliases for opening links. Never pick among collisions."""

    def __init__(self, mappings: list[Alias]) -> None:
        self._targets: dict[LegacyKey, set[Target]] = defaultdict(set)
        for item in mappings:
            self._targets[item.key].add(item.target)

    def status(self, key: LegacyKey | None) -> str:
        if key is None:
            return "incomplete"
        matches = self._targets.get(key)
        if not matches:
            return "unmapped"
        if len(matches) != 1:
            return "ambiguous"
        target = next(iter(matches))
        if (key.account, key.workspace, key.object_type) != (
            target.account,
            target.workspace,
            target.object_type,
        ):
            return "scope_mismatch"
        return "requires_authorization"

    def resolve(
        self, key: LegacyKey, *, authorize: Callable[[LegacyKey, Target], bool]
    ) -> Target | None:
        """The caller binds the live session to authorize. Exceptions propagate, never grant."""
        if self.status(key) != "requires_authorization":
            return None
        target = next(iter(self._targets[key]))
        return target if authorize(key, target) is True else None


def _instant(raw: str | None) -> datetime | None:
    if not raw or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?"
        r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
        raw,
    ):
        return None
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return value if value.tzinfo is not None else None


def _check(criteria: dict[str, bool]) -> dict:
    return {
        "evidence_complete": all(criteria.values()),
        "basis": [name for name, present in criteria.items() if present],
        "missing": [name for name, present in criteria.items() if not present],
    }


def _uses(record: Material, files: dict[str, str], cutoff: datetime) -> dict:
    def verified(proof: FileProof | None) -> bool:
        return proof is not None and files.get(proof.path) == proof.sha256

    try:
        validate_iso_date(record.written_on or "")
        dated = True
    except ValueError:
        dated = False
    available = _instant(record.available_at)
    readable = {"original": verified(record.original), "read_basis": verified(record.read_basis)}
    opinion = {**readable, "author": bool(record.author), "written_on": dated}
    historical = {
        **readable,
        "version": bool(record.version),
        "snapshot": verified(record.snapshot),
        "time_evidence": verified(record.time_evidence),
        "available_at": available is not None,
        "by_cutoff": available is not None and available <= cutoff,
    }
    return {
        "read": _check(readable),
        "opinion": _check(opinion),
        "historical": _check(historical),
        "formal": _check(
            {**opinion, **historical, "report_approval": verified(record.report_approval)}
        ),
    }


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise DataMigrationError("预检清单含重复字段")
    return fields


def supports_audit_reads() -> bool:
    return os.open in os.supports_dir_fd and all(
        getattr(os, name, 0) for name in ("O_NOFOLLOW", "O_DIRECTORY", "O_NONBLOCK")
    )


@contextmanager
def _directory(path: Path) -> Iterator[int]:
    path = path.absolute()
    if ".." in path.parts:
        raise DataMigrationError("预检路径无效")
    with ExitStack() as stack:
        parent = None
        for part in path.parts:
            parent = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=parent)
            stack.callback(os.close, parent)
        if parent is None:
            raise DataMigrationError("预检目录无效")
        yield parent


@contextmanager
def _regular_file(path: Path) -> Iterator[BinaryIO]:
    """Walk pinned directories without following links, then hash the opened file."""
    if not path.name or path.name == "..":
        raise DataMigrationError("预检路径无效")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    with _directory(path.parent) as parent, ExitStack() as stack:
        fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=parent)
        stack.callback(os.close, fd)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise DataMigrationError("预检只允许普通文件")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            yield stream


def _proof_digests(source: Path, records: list[Material]) -> dict[str, str]:
    paths = {
        proof.path
        for row in records
        for proof in (
            row.original,
            row.read_basis,
            row.snapshot,
            row.time_evidence,
            row.report_approval,
        )
        if proof is not None
    }
    digests = {}
    for name in sorted(paths):
        relative = Path(name)
        if (
            relative.is_absolute()
            or relative.as_posix() != name
            or ".." in relative.parts
            or "\\" in name
            or not _is_allowed(relative)
            or _is_sensitive(relative)
        ):
            continue
        try:
            with _regular_file(source / relative) as stream:
                if os.fstat(stream.fileno()).st_size:
                    digests[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        except FileNotFoundError:
            continue
    return digests


def audit_migration(source: Path, manifest: Path) -> dict:
    """Check an operator's local evidence inventory, never open a resource or grant access."""
    if not supports_audit_reads():
        raise DataMigrationError("本平台不支持安全逐级打开预检材料")
    try:
        with _regular_file(manifest) as stream:
            data = AuditManifest.model_validate(json.load(stream, object_pairs_hook=_unique_fields))
        cutoff = _instant(data.cutoff)
        if cutoff is None:
            raise DataMigrationError("截止时间须含合法时区，精度最多为微秒")
        with _directory(source):
            files = _proof_digests(source, data.records)
    except (ValueError, OSError, RecursionError) as exc:
        log.warning("migration_audit_invalid", error_type=type(exc).__name__)
        raise DataMigrationError("无法读取预检材料或清单格式无效") from exc
    index = LegacyIndex(data.mappings)
    links = [index.status(link.key) for link in data.links]
    records = [_uses(row, files, cutoff) for row in data.records]
    statuses = ("requires_authorization", "incomplete", "unmapped", "scope_mismatch", "ambiguous")
    summary = {
        "records": len(records),
        "complete_by_use": {
            use: sum(row[use]["evidence_complete"] for row in records)
            for use in ("read", "opinion", "historical", "formal")
        },
        "links_by_status": {state: links.count(state) for state in statuses},
    }
    log.info("migration_audit_checked", records=len(data.records), links=len(links))
    return {
        "status": "evidence_only",
        "cutoff": data.cutoff,
        "records": records,
        "summary": summary,
        "links": links,
        "review_rows": [n for n, state in enumerate(links, 1) if state != "requires_authorization"],
    }
