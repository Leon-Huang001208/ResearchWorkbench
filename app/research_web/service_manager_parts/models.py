"""Core exceptions, immutable fact models, and standalone diagnostic helpers."""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ._facade import _facade


class ServiceManagerError(RuntimeError):
    """Safe CLI-facing service lifecycle failure."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "service_manager_error",
        role: str | None = None,
    ) -> None:
        self.code = code if re.fullmatch(r"[a-z][a-z0-9_]{0,95}", code) else "service_manager_error"
        self.role = role if role in {None, "web"} else None
        self.safe_message = message
        super().__init__(self.safe_message)


def _is_unsafe_private_directory(
    path: Path,
    identity: os.stat_result,
    *,
    platform_name: str,
) -> bool:
    """Validate directory structure without treating Windows mode bits as ACLs."""
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    is_reparse_point = bool(getattr(identity, "st_file_attributes", 0) & reparse_flag)
    return (
        not stat.S_ISDIR(identity.st_mode)
        or path.is_symlink()
        or is_reparse_point
        or (platform_name != "nt" and bool(identity.st_mode & 0o077))
    )


@dataclass(frozen=True)
class _StateFact:
    """Validated state-file facts private to the service manager."""

    state: str
    pid: int | None
    signature: tuple[str, ...]
    issues: tuple[str, ...]
    started_at: float | None = None


@dataclass(frozen=True)
class _ProcessFact:
    """Process ownership facts without commands or operating-system errors."""

    process: str
    ownership: str
    pid: int | None
    issues: tuple[str, ...]


@dataclass(frozen=True)
class _GracefulStopIdentity:
    """Private identity for a future fully fenced maintenance transaction."""

    role: str
    port: int
    pid: int
    started_at: float
    argv: tuple[str, ...]


@dataclass(frozen=True)
class _WebReadiness:
    """Complete, allowlisted Research Web protocol readiness."""

    ready: bool
    issues: tuple[str, ...]

    def __bool__(self) -> bool:
        return self.ready


def openbb_diagnostic(data_root: Path) -> dict[str, Any]:
    """Path-free optional external OpenBB interpreter readiness check."""
    sm = _facade()
    raw_env = sm.os.environ.get("RWB_OPENBB_PYTHON", "")
    source = "none"
    raw = ""
    if raw_env and raw_env.strip():
        raw = raw_env
        source = "env"
    else:
        fact = sm.read_private_json(
            data_root.parent / "resident" / "service.json",
            trusted_root=data_root.parent,
            max_bytes=sm.STATE_LIMIT_BYTES,
        )
        if (
            fact.state == "valid"
            and isinstance(fact.value, dict)
            and fact.value.get("schema_version") == 1
        ):
            candidate = fact.value.get("openbb_python")
            if isinstance(candidate, str) and candidate.strip():
                raw = candidate
                source = "resident_config"
    ready = False
    if raw and not any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        try:
            path = sm.Path(raw.strip()).expanduser()
            ready = path.is_absolute() and path.is_file() and sm.os.access(path, sm.os.X_OK)
        except (OSError, RuntimeError, ValueError):
            ready = False
    return {
        "configured": bool(raw),
        "ready": ready,
        "source": source,
    }
