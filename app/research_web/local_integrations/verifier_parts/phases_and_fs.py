"""Phase tracking, run-directory storage safety, and Office sandbox helpers."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import stat
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from ._facade import _facade

log = get_logger(__name__)
VERIFICATION_TIMEOUT_SECONDS = 180.0
# The report workbook worker may need up to about seven seconds to terminate
# its process group and the exact Excel PID it reported. Keep that cleanup
# inside the outer verifier lifetime so a provider timeout cannot orphan Excel.
PROCESS_COORDINATION_GRACE_SECONDS = 10.0
MAX_VERIFICATION_RUNS = 16
MAX_VERIFICATION_STORAGE_BYTES = 512 * 1024 * 1024
VERIFICATION_RUN_RETENTION_SECONDS = 24 * 60 * 60
SAFE_RUN_NAME = re.compile(r"^[0-9a-f]{32}$")
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)


def _same_owner(metadata: os.stat_result) -> bool:
    os_mod = _facade().os
    return True if os_mod.name == "nt" else metadata.st_uid == os_mod.getuid()


OFFICE_PHASES = frozenset(
    {
        "prepared",
        "application_response",
        "created",
        "opened",
        "read",
        "written",
        "saved",
        "closed",
        "reopened",
        "read_back",
        "document_closed",
        "cleanup",
    }
)


def _record_office_phase(target: str, run_root: Path, stage: str, phase: str) -> None:
    fac = _facade()
    os_mod = fac.os
    time_mod = fac.time
    if (
        target not in {"word", "excel", "powerpoint"}
        or stage not in fac.OFFICE_PHASES
        or phase not in {"started", "completed"}
    ):
        raise ValueError("invalid Office phase")
    phase_path = run_root / f"{target}-phases.jsonl"
    if phase_path.is_symlink():
        raise OSError("unsafe Office phase record")
    descriptor = os_mod.open(
        phase_path,
        os_mod.O_WRONLY | os_mod.O_CREAT | os_mod.O_APPEND | _O_NOFOLLOW | _O_NONBLOCK,
        0o600,
    )
    with os_mod.fdopen(descriptor, "a", encoding="utf-8") as stream:
        metadata = os_mod.fstat(stream.fileno())
        if (
            not stat.S_ISREG(metadata.st_mode)
            or not fac._same_owner(metadata)
            or metadata.st_nlink != 1
            or metadata.st_size > 16384
        ):
            raise OSError("unsafe Office phase record")
        stream.write(
            json.dumps({"stage": stage, "phase": phase, "at": int(time_mod.time())}) + "\n"
        )


def _read_office_phases(target: str, run_root: Path) -> list[dict]:
    fac = _facade()
    os_mod = fac.os
    time_mod = fac.time
    observations: list[dict] = []
    phase_path = run_root / f"{target}-phases.jsonl"
    try:
        if phase_path.is_symlink():
            return []
        descriptor = os_mod.open(phase_path, os_mod.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK)
        with os_mod.fdopen(descriptor, encoding="utf-8") as stream:
            metadata = os_mod.fstat(stream.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode)
                or not fac._same_owner(metadata)
                or metadata.st_nlink != 1
                or metadata.st_size > 16384
            ):
                return []
            records = stream.read(16385).splitlines()
        if len(records) > 64:
            return []
        for text in records:
            value = json.loads(text)
            if not isinstance(value, dict) or set(value) != {"stage", "phase", "at"}:
                return []
            stage, phase, stamp = value["stage"], value["phase"], value["at"]
            if (
                not isinstance(stage, str)
                or stage not in fac.OFFICE_PHASES
                or not isinstance(phase, str)
                or phase not in {"started", "completed"}
                or type(stamp) not in {int, float}
                or not 0 <= stamp <= time_mod.time() + 5
                or not math.isfinite(stamp)
            ):
                return []
            if phase == "started":
                observations.append(
                    {
                        "stage": stage,
                        "status": "started",
                        "started_at": stamp,
                        "completed_at": None,
                        "elapsed_seconds": None,
                    }
                )
            else:
                current = next(
                    (
                        item
                        for item in reversed(observations)
                        if item["stage"] == stage and item["status"] == "started"
                    ),
                    None,
                )
                if current is None or stamp < current["started_at"]:
                    return []
                current.update(
                    status="completed",
                    completed_at=stamp,
                    elapsed_seconds=round(stamp - current["started_at"], 3),
                )
        return observations
    except (OSError, ValueError, TypeError):
        return []


def _office_phase_timeout(target: str, run_root: Path, began: float) -> str | None:
    fac = _facade()
    time_mod = fac.time
    phases = fac._read_office_phases(target, run_root)
    if not phases:
        return "prepared" if time_mod.time() - began >= 10 else None
    current = phases[-1]
    if current["status"] != "started":
        return None
    limit = 10 if current["stage"] == "prepared" else 30
    return current["stage"] if time_mod.time() - current["started_at"] >= limit else None


def _instrument_office_script(script: str, target: str) -> str:
    """Add finite metadata to reviewed static scripts; never record content."""
    if target not in {"word", "powerpoint"}:
        raise ValueError("unsupported Office script target")
    application = "Microsoft Word" if target == "word" else "Microsoft PowerPoint"
    starts = {
        "set smokeDocument to make new document": "created",
        "set smokePresentation to make new presentation": "created",
        'set content of text object of smokeDocument to "Research Workbench verification"': "written",
        "set smokeSlide to make new slide at end of smokePresentation with properties {layout:slide layout title slide}": "written",
        "save as smokeDocument file name (targetFile as text) file format format document default": "saved",
        "save smokePresentation in targetFile": "saved",
        "close smokeDocument saving no": "closed",
        "close smokePresentation": "closed",
        "open targetFile": "reopened",
        "set verifiedText to content of text object of reopenedDocument": "read_back",
        "set verifiedText to content of text range of text frame of shape 1 of slide 1 of reopenedPresentation": "read_back",
        "close reopenedDocument saving no": "document_closed",
        "close reopenedPresentation": "document_closed",
    }
    lines = []
    for line in script.splitlines():
        if line in starts:
            lines.append(f'my recordStage("{starts[line]}", "started", rwbPhaseFile)')
        lines.append(line)
        if line.startswith('do shell script "/usr/bin/printf %s '):
            lines.append('my recordStage(stepName, "completed", rwbPhaseFile)')
        if line == "on run argv":
            lines.append("set rwbPhaseFile to item 4 of argv")
        if line == f'tell application "{application}"':
            lines.extend(
                ["get version", 'my recordStage("application_response", "completed", rwbPhaseFile)']
            )
        if line == "on error errorMessage number errorNumber":
            lines.append('my recordStage("document_closed", "started", rwbPhaseFile)')
    helpers = r"""
on recordStage(stageName, phaseName, phasePath)
set stamp to do shell script "/bin/date +%s"
set entry to "{\"stage\":\"" & stageName & "\",\"phase\":\"" & phaseName & "\",\"at\":" & stamp & "}"
do shell script "/usr/bin/printf '%s\n' " & quoted form of entry & " >> " & quoted form of phasePath
end recordStage
"""
    return 'property rwbPhaseFile : ""\n' + "\n".join(lines) + "\n" + helpers


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _office_error_number(stderr: str) -> int | None:
    match = re.search(r"(?:\((-?\d{1,6})\)|number\s+(-?\d{1,6}))\s*$", stderr.strip())
    return int(match.group(1) or match.group(2)) if match else None


def _permission_outcome(stderr: str) -> dict[str, Any]:
    number = _facade()._office_error_number(stderr)
    if number == -1743:
        return {"outcome": "authorization_required", "code": "automation_permission_required"}
    if number in {-54, -61}:
        return {"outcome": "failed", "code": "office_file_access_denied"}
    if number == -1712:
        return {"outcome": "timeout", "code": "office_event_timed_out"}
    if number == -600:
        return {"outcome": "failed", "code": "office_application_not_running"}
    if number == -128:
        return {"outcome": "failed", "code": "office_user_cancelled"}
    return {"outcome": "failed", "code": "office_verification_failed"}


def _remove_run_directory(path: Path) -> bool:
    try:
        path.lstat()
        if path.is_symlink() or not path.is_dir() or not SAFE_RUN_NAME.fullmatch(path.name):
            log.warning("local_verification_run_cleanup_refused")
            return False
        shutil.rmtree(path)
        return True
    except FileNotFoundError:
        return True
    except OSError as exc:
        log.warning(
            "local_verification_run_cleanup_failed",
            error_type=type(exc).__name__,
        )
        return False


def _run_directory_size(path: Path) -> int:
    os_mod = _facade().os
    total = 0
    for root, directories, files in os_mod.walk(path, followlinks=False):
        root_path = Path(root)
        for name in (*directories, *files):
            metadata = (root_path / name).lstat()
            if stat.S_ISLNK(metadata.st_mode):
                raise OSError("unsafe verification run entry")
            if stat.S_ISREG(metadata.st_mode):
                total += metadata.st_size
            elif not stat.S_ISDIR(metadata.st_mode):
                raise OSError("unsafe verification run entry")
    return total


def _prepare_run_directory(state_root: Path) -> tuple[Path | None, str | None]:
    fac = _facade()
    runs = state_root / "verification-runs"
    try:
        if runs.exists() or runs.is_symlink():
            runs.lstat()
            if runs.is_symlink() or not runs.is_dir():
                return None, "verification_storage_unsafe"
        else:
            runs.mkdir(parents=True, exist_ok=False, mode=0o700)
        candidates: list[tuple[int, int, Path]] = []
        for entry in runs.iterdir():
            metadata = entry.lstat()
            if entry.is_symlink() or not entry.is_dir() or not SAFE_RUN_NAME.fullmatch(entry.name):
                return None, "verification_storage_unsafe"
            candidates.append((metadata.st_mtime_ns, fac._run_directory_size(entry), entry))
        candidates.sort(key=lambda pair: pair[0])
        cutoff_ns = fac.time.time_ns() - fac.VERIFICATION_RUN_RETENTION_SECONDS * 1_000_000_000
        retained: list[tuple[int, int, Path]] = []
        retained_bytes = 0
        for modified_ns, size, entry in candidates:
            if modified_ns < cutoff_ns and not any(
                (entry / f"{target}-step.txt").exists()
                for target in ("word", "excel", "powerpoint")
            ):
                if not fac._remove_run_directory(entry):
                    return None, "verification_cleanup_failed"
            else:
                retained.append((modified_ns, size, entry))
                retained_bytes += size
        while len(retained) >= fac.MAX_VERIFICATION_RUNS or (
            retained and retained_bytes > fac.MAX_VERIFICATION_STORAGE_BYTES
        ):
            disposable = next(
                (
                    index
                    for index, (_, _, entry) in enumerate(retained)
                    if not any(
                        (entry / f"{target}-step.txt").exists()
                        for target in ("word", "excel", "powerpoint")
                    )
                ),
                None,
            )
            if disposable is None:
                log.warning("local_word_verification_cleanup_pending")
                return None, "verification_cleanup_pending"
            _, size, oldest = retained.pop(disposable)
            if not fac._remove_run_directory(oldest):
                return None, "verification_cleanup_failed"
            retained_bytes -= size
        return runs / uuid4().hex, None
    except OSError as exc:
        log.warning(
            "local_verification_storage_prepare_failed",
            error_type=type(exc).__name__,
        )
        return None, "verification_storage_unsafe"


def _run_osascript(script: str, *arguments: str) -> dict[str, Any]:
    fac = _facade()
    try:
        completed = fac.subprocess.run(
            ["/usr/bin/osascript", "-e", script, *arguments],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        log.warning("local_office_verification_start_failed", error_type=type(exc).__name__)
        return {"outcome": "failed", "code": "office_verification_failed"}
    if completed.returncode:
        result: dict[str, Any] = fac._permission_outcome(completed.stderr)
        number = fac._office_error_number(completed.stderr)
        if number is not None:
            result["native_error_number"] = number
        log.warning("local_office_command_failed", error_number=number, code=result["code"])
        return result
    return {"outcome": "available", "code": None}


def _office_documents_root(target: str) -> Path:
    bundle = {
        "excel": "com.microsoft.Excel",
        "word": "com.microsoft.Word",
        "powerpoint": "com.microsoft.Powerpoint",
    }[target]
    return Path(_facade().Path.home()) / "Library/Containers" / bundle / "Data/Documents"


def _office_artifact_path(target: str, run_root: Path) -> Path:
    documents_root: Path = _facade()._office_documents_root(target)
    metadata = documents_root.lstat()
    if documents_root.is_symlink() or not stat.S_ISDIR(metadata.st_mode):
        raise OSError("unsafe Office documents root")
    if not SAFE_RUN_NAME.fullmatch(run_root.name):
        raise OSError("unsafe verification run identifier")
    token = run_root.name
    suffix = {"excel": ".xlsx", "word": ".docx", "powerpoint": ".pptx"}[target]
    return documents_root / f"research-workbench-{token}{suffix}"


def _remove_office_artifact(target: str, run_root: Path) -> bool:
    fac = _facade()
    os_mod = fac.os
    try:
        path: Path = fac._office_artifact_path(target, run_root)
        try:
            metadata = path.lstat()
        except FileNotFoundError:
            return True
        if path.is_symlink() or not stat.S_ISREG(metadata.st_mode):
            log.warning("local_office_verification_cleanup_refused", target=target)
            return False
        root_metadata = run_root.lstat()
        if (
            run_root.is_symlink()
            or not stat.S_ISDIR(root_metadata.st_mode)
            or not fac._same_owner(root_metadata)
            or not fac._same_owner(metadata)
            or metadata.st_nlink != 1
            or metadata.st_size > 30 * 1024 * 1024
        ):
            raise OSError("unsafe registered Office artifact")
        # Preserve only the closed, registered synthetic document in the existing
        # private run store before cleaning its sandbox copy.
        with ExitStack() as stack:
            root_fd: int | None = None
            archive_path = run_root / path.name
            if os_mod.name != "nt":
                root_fd = os_mod.open(
                    run_root, os_mod.O_RDONLY | os_mod.O_DIRECTORY | os_mod.O_NOFOLLOW
                )
                stack.callback(os_mod.close, root_fd)
                opened_root = os_mod.fstat(root_fd)
                if (opened_root.st_dev, opened_root.st_ino) != (
                    root_metadata.st_dev,
                    root_metadata.st_ino,
                ):
                    raise OSError("archive directory changed before open")
            source = os_mod.open(path, os_mod.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_BINARY)
            with os_mod.fdopen(source, "rb") as reader:
                identity = os_mod.fstat(reader.fileno())
                if (identity.st_dev, identity.st_ino) != (metadata.st_dev, metadata.st_ino):
                    raise OSError("Office artifact changed before archive")
                if root_fd is not None:
                    destination = os_mod.open(
                        path.name,
                        os_mod.O_WRONLY | os_mod.O_CREAT | os_mod.O_EXCL | os_mod.O_NOFOLLOW,
                        0o600,
                        dir_fd=root_fd,
                    )
                else:
                    if archive_path.is_symlink():
                        raise OSError("unsafe registered Office artifact")
                    destination = os_mod.open(
                        archive_path,
                        os_mod.O_WRONLY | os_mod.O_CREAT | os_mod.O_EXCL | _O_BINARY,
                        0o600,
                    )
                with os_mod.fdopen(destination, "wb") as writer:
                    remaining = metadata.st_size
                    while remaining:
                        chunk = reader.read(min(remaining, 1024 * 1024))
                        if not chunk:
                            raise OSError("Office artifact truncated during archive")
                        writer.write(chunk)
                        remaining -= len(chunk)
                    writer.flush()
                    os_mod.fsync(writer.fileno())
                    saved = os_mod.fstat(writer.fileno())
                    visible = (
                        os_mod.stat(path.name, dir_fd=root_fd, follow_symlinks=False)
                        if root_fd is not None
                        else archive_path.lstat()
                    )
                    if (
                        not stat.S_ISREG(saved.st_mode)
                        or not fac._same_owner(saved)
                        or saved.st_nlink != 1
                        or saved.st_size != metadata.st_size
                        or (saved.st_dev, saved.st_ino) != (visible.st_dev, visible.st_ino)
                    ):
                        raise OSError("archive identity unavailable")
                current = path.lstat()
                if (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns) != (
                    metadata.st_dev,
                    metadata.st_ino,
                    metadata.st_size,
                    metadata.st_mtime_ns,
                ):
                    raise OSError("Office artifact changed during archive")
            visible_root = run_root.lstat()
            if run_root.is_symlink() or (visible_root.st_dev, visible_root.st_ino) != (
                root_metadata.st_dev,
                root_metadata.st_ino,
            ):
                raise OSError("archive directory changed before source cleanup")
        path.unlink()
        log.info("local_office_verification_artifact_archived", target=target)
        return True
    except OSError as exc:
        log.warning(
            "local_office_verification_cleanup_failed",
            target=target,
            error_type=type(exc).__name__,
        )
        return False


def _office_diagnostics(
    target: str, run_root: Path, function: str, cleanup: str
) -> dict[str, str | int | list[dict]]:
    fac = _facade()
    os_mod = fac.os
    step = "none"
    progress = run_root / f"{target}-step.txt"
    try:
        metadata = progress.lstat()
        if (
            not progress.is_symlink()
            and stat.S_ISREG(metadata.st_mode)
            and fac._same_owner(metadata)
            and metadata.st_size <= 64
        ):
            descriptor = os_mod.open(progress, os_mod.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK)
            with os_mod.fdopen(descriptor, "r", encoding="utf-8") as stream:
                opened = os_mod.fstat(stream.fileno())
                if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (
                    metadata.st_dev,
                    metadata.st_ino,
                ):
                    raise OSError("Office progress identity changed")
                candidate = stream.read(65).strip()
            if candidate in {
                "prepared",
                "created",
                "written",
                "saved",
                "closed",
                "reopened",
                "read_back",
                "document_closed",
            }:
                step = candidate
    except OSError:
        log.warning("local_word_verification_progress_unavailable")
    result: dict[str, str | int | list[dict]] = {
        "run_id": run_root.name,
        "artifact_name": f"research-workbench-{run_root.name}"
        + {"word": ".docx", "excel": ".xlsx", "powerpoint": ".pptx"}[target],
        "last_completed_step": step,
        "function_outcome": function,
        "cleanup_outcome": cleanup,
    }
    phases = fac._read_office_phases(target, run_root)
    if phases:
        result["phases"] = phases
    return result
