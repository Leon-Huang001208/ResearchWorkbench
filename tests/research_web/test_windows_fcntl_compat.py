"""Regression tests for Windows compatibility of modules that previously imported `fcntl` unconditionally."""

from __future__ import annotations

import errno
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.research_web import pit_cockpit_routes
from app.research_web.local_store import workdisk
from app.research_web.local_store.models import LocalStoreError
from app.research_web.multiuser import runtime as multiuser_runtime

_REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeMsvcrt:
    LK_NBLCK = 2
    LK_UNLCK = 0

    def __init__(self, *, fail_times: int = 0, fail_errno: int = errno.EACCES) -> None:
        self.fail_times = fail_times
        self.fail_errno = fail_errno
        self.calls: list[tuple[int, int, int]] = []

    def locking(self, fd: int, mode: int, nbytes: int) -> None:
        self.calls.append((fd, mode, nbytes))
        if mode == self.LK_NBLCK and self.fail_times > 0:
            self.fail_times -= 1
            raise OSError(self.fail_errno, "locked")


def test_main_and_lock_modules_import_cleanly_without_fcntl() -> None:
    """Isolated subprocess verifying `app.research_web.main` and all 3 lock modules import with `fcntl` blocked."""
    snippet = (
        "import sys; sys.modules['fcntl'] = None; "
        "import app.research_web.main; "
        "from app.research_web.local_store import workdisk; "
        "from app.research_web import pit_cockpit_routes; "
        "from app.research_web.multiuser import runtime; "
        "assert workdisk.fcntl is None; "
        "assert pit_cockpit_routes.fcntl is None; "
        "assert runtime.fcntl is None"
    )
    proc = subprocess.run(
        [sys.executable, "-c", snippet],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_workdisk_lock_msvcrt_path_and_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_msvcrt = _FakeMsvcrt(fail_times=1)
    monkeypatch.setattr(workdisk, "fcntl", None)
    monkeypatch.setattr(workdisk, "msvcrt", fake_msvcrt)

    lock = workdisk.WorkDiskLock(tmp_path, timeout_seconds=1.0)
    with lock:
        assert (tmp_path / ".lock").stat().st_size >= 1
    modes = [mode for _, mode, _ in fake_msvcrt.calls]
    assert modes == [_FakeMsvcrt.LK_NBLCK, _FakeMsvcrt.LK_NBLCK, _FakeMsvcrt.LK_UNLCK]

    # Timeout path under msvcrt
    busy_msvcrt = _FakeMsvcrt(fail_times=999)
    monkeypatch.setattr(workdisk, "msvcrt", busy_msvcrt)
    with pytest.raises(LocalStoreError) as exc_info:
        workdisk.WorkDiskLock(tmp_path, timeout_seconds=0.01).acquire()
    assert exc_info.value.code == "aborted_workdisk"
    assert exc_info.value.message == "workdisk_lock_timeout"
    assert _FakeMsvcrt.LK_UNLCK not in [mode for _, mode, _ in busy_msvcrt.calls]

    # Non-contention EBADF fails immediately even with timeout_seconds=None
    ebadf_msvcrt = _FakeMsvcrt(fail_times=1, fail_errno=errno.EBADF)
    monkeypatch.setattr(workdisk, "msvcrt", ebadf_msvcrt)
    with pytest.raises(LocalStoreError) as exc_info:
        workdisk.WorkDiskLock(tmp_path, timeout_seconds=None).acquire()
    assert exc_info.value.code == "aborted_workdisk"
    assert "workdisk_lock_failed" in exc_info.value.message

    # Fail-closed when neither fcntl nor msvcrt is available
    monkeypatch.setattr(workdisk, "msvcrt", None)
    with pytest.raises(LocalStoreError) as exc_info:
        workdisk.WorkDiskLock(tmp_path, timeout_seconds=0.1).acquire()
    assert exc_info.value.code == "aborted_workdisk"
    assert exc_info.value.message == "file_lock_unavailable"


def test_workdisk_lock_rejects_symlink_lock_file(tmp_path: Path) -> None:
    target = tmp_path / "real.lock"
    target.write_text("x", encoding="utf-8")
    (tmp_path / ".lock").symlink_to(target)
    with pytest.raises(LocalStoreError) as exc_info:
        workdisk.WorkDiskLock(tmp_path, timeout_seconds=0.1).acquire()
    assert exc_info.value.code == "aborted_workdisk"
    assert "symlink_not_allowed" in exc_info.value.message


def test_pit_cockpit_lake_lock_msvcrt_timeout_symlink_and_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    fake_msvcrt = _FakeMsvcrt(fail_times=1)
    monkeypatch.setattr(pit_cockpit_routes, "fcntl", None)
    monkeypatch.setattr(pit_cockpit_routes, "msvcrt", fake_msvcrt)
    monkeypatch.setattr(pit_cockpit_routes.pit_lake, "check_private_path", lambda _p: None)

    with pit_cockpit_routes._lake_write_lock(tmp_path, db_path):
        assert (tmp_path / ".lake.lock").stat().st_size >= 1
    modes = [mode for _, mode, _ in fake_msvcrt.calls]
    assert modes == [_FakeMsvcrt.LK_NBLCK, _FakeMsvcrt.LK_NBLCK, _FakeMsvcrt.LK_UNLCK]

    # Timeout path under msvcrt (fast via monkeypatched monotonic) and verify LK_UNLCK not called
    busy_msvcrt = _FakeMsvcrt(fail_times=999)
    monkeypatch.setattr(pit_cockpit_routes, "msvcrt", busy_msvcrt)
    ticks = iter([0.0, 31.0])
    monkeypatch.setattr(pit_cockpit_routes.time, "monotonic", lambda: next(ticks))
    with (
        pytest.raises(HTTPException) as exc_info,
        pit_cockpit_routes._lake_write_lock(tmp_path, db_path),
    ):
        pass
    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "lake_lock_timeout"
    assert _FakeMsvcrt.LK_UNLCK not in [mode for _, mode, _ in busy_msvcrt.calls]

    # Fail-closed when neither fcntl nor msvcrt is available
    monkeypatch.setattr(pit_cockpit_routes, "msvcrt", None)
    with (
        pytest.raises(HTTPException) as exc_info,
        pit_cockpit_routes._lake_write_lock(tmp_path, db_path),
    ):
        pass
    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "lake_lock_unavailable"

    # Symlink lock file rejected even when check_private_path is a no-op
    (tmp_path / ".lake.lock").unlink()
    sym_target = tmp_path / "outside.lock"
    sym_target.write_text("x", encoding="utf-8")
    (tmp_path / ".lake.lock").symlink_to(sym_target)
    with (
        pytest.raises(HTTPException) as exc_info,
        pit_cockpit_routes._lake_write_lock(tmp_path, db_path),
    ):
        pass
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "pit_lake_forbidden"


def test_multiuser_runtime_pool_fail_closed_without_fcntl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(multiuser_runtime, "fcntl", None)
    pool_root = tmp_path / "pool"
    cfg = multiuser_runtime.RuntimeConfig(
        root=pool_root,
        project=tmp_path,
        source=None,
        python=sys.executable,
        node=None,
        service_only=True,
    )
    with pytest.raises(multiuser_runtime.RuntimeErrorSafe) as exc_info:
        multiuser_runtime.RuntimePool(cfg)
    assert exc_info.value.code == "runtime_platform_unsupported"
    assert not pool_root.exists()
