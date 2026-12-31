"""Stdlib host controller; all diagnostic output is allowlisted and bounded.

The bootstrap configures stderr logging. No Docker stderr, environment values,
or unrestricted inspect output is ever included in a diagnostic report.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .docker_runtime_parts import (
    _CONTAINER_FORMAT,
    _ID,
    _IMAGE_FORMAT,
    _IMAGE_ID,
    _PREPARER_FORMAT,
    BUILD_MAX_OUTPUT,
    IMAGE,
    MAX_OUTPUT,
    ControlError,
    DockerControlOriginMixin,
    DockerInspectionMixin,
    DockerLifecycleMixin,
    DockerOwnershipMixin,
    _checked_cli_proxy,
    _checked_no_proxy,
    _docker_cli_proxies,
    _tmpfs_options,
    _WindowsProcessJob,
    minimal_environment,
    port_busy,
    result,
    safe_log_text,
)
from .runtime_endpoints import EndpointError, EndpointStore
from .runtime_mode import RuntimeModeStore

log = logging.getLogger(__name__)

__all__ = [
    "BUILD_MAX_OUTPUT",
    "IMAGE",
    "MAX_OUTPUT",
    "_CONTAINER_FORMAT",
    "_ID",
    "_IMAGE_FORMAT",
    "_IMAGE_ID",
    "_PREPARER_FORMAT",
    "ControlError",
    "DockerRuntime",
    "_WindowsProcessJob",
    "_checked_cli_proxy",
    "_checked_no_proxy",
    "_docker_cli_proxies",
    "_terminate_command_tree",
    "_tmpfs_options",
    "minimal_environment",
    "port_busy",
    "result",
    "run_bounded",
    "safe_log_text",
]


def _terminate_command_tree(process, job=None) -> None:
    """Gracefully stop only this launch's session/job, then escalate and reap."""

    def signal_group(value) -> bool:
        try:
            os.killpg(process.pid, value)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            if sys.platform == "darwin":
                try:
                    os.getpgid(process.pid)
                except ProcessLookupError:
                    return False
            raise

    if job is not None:
        try:
            process.send_signal(signal.CTRL_BREAK_EVENT)
        except OSError:
            pass
    else:
        if not signal_group(signal.SIGTERM):
            process.wait(timeout=5)
            return
    time.sleep(0.2)
    if job is not None:
        job.terminate()
    else:
        signal_group(signal.SIGKILL)
    process.wait(timeout=5)


def run_bounded(
    argv: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: float,
    max_output: int = MAX_OUTPUT,
    stream: bool = False,
) -> subprocess.CompletedProcess:
    """Drain both pipes with hard caps; kill and reap on timeout/overflow."""
    try:
        job = _WindowsProcessJob() if os.name == "nt" else None
    except (OSError, ImportError, AttributeError):
        raise ControlError("runtime_process_tree_unavailable") from None
    try:
        process = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            start_new_session=os.name != "nt",
            creationflags=(0x00000004 | subprocess.CREATE_NEW_PROCESS_GROUP) if job else 0,
        )
    except BaseException:
        if job is not None:
            job.close()
        raise
    if job is not None:
        try:
            job.attach_and_resume(process)
        except BaseException:
            job.close()
            process.kill()
            process.wait(timeout=5)
            for pipe in (process.stdout, process.stderr):
                if pipe is not None:
                    pipe.close()
            raise
    buffers = [bytearray(), bytearray()]
    overflow = threading.Event()

    def drain(index: int) -> None:
        pipe = process.stdout if index == 0 else process.stderr
        assert pipe is not None
        pending = bytearray()
        emitted = 0

        def display(chunk: bytes | bytearray) -> bool:
            nonlocal emitted
            destination = sys.stdout if index == 0 else sys.stderr
            encoded = safe_log_text(chunk.decode("utf-8", "replace")).encode("utf-8")
            available = max_output - emitted
            destination.write(encoded[:available].decode("utf-8", "ignore"))
            destination.flush()
            emitted += min(len(encoded), available)
            if len(encoded) > available:
                overflow.set()
                return False
            return True

        try:
            while chunk := pipe.read1(4096):
                available = max_output - len(buffers[index])
                buffers[index].extend(chunk[: max(0, available)])
                if len(chunk) > available:
                    overflow.set()
                    return
                if stream:
                    pending.extend(chunk)
                    boundary = pending.rfind(b"\n")
                    if boundary < 0:
                        continue
                    if not display(pending[: boundary + 1]):
                        return
                    del pending[: boundary + 1]
            if stream and pending:
                display(pending)
        except (OSError, ValueError):
            overflow.set()
        finally:
            pipe.close()

    threads = [threading.Thread(target=drain, args=(index,), daemon=True) for index in (0, 1)]
    started = []
    failure = None
    deadline = time.monotonic() + timeout
    cleanup_started = False
    try:
        for thread in threads:
            thread.start()
            started.append(thread)
        while True:
            if overflow.is_set():
                failure = "runtime_output_limit"
                break
            if not any(thread.is_alive() for thread in threads):
                if overflow.is_set():
                    continue
                if process.poll() is not None:
                    break
            if time.monotonic() >= deadline:
                failure = "runtime_command_timeout"
                break
            overflow.wait(min(0.02, max(0, deadline - time.monotonic())))
        if failure:
            cleanup_started = True
            try:
                _terminate_command_tree(process, job)
            except BaseException:  # noqa: BLE001
                log.error("runtime_command_cleanup code=runtime_process_tree_cleanup_failed")
                error = ControlError(failure)
                error.add_note("runtime_process_tree_cleanup_failed")
                raise error from None
    except BaseException as interrupted:
        if not cleanup_started:
            try:
                _terminate_command_tree(process, job)
            except BaseException:  # noqa: BLE001
                log.error("runtime_command_cleanup code=runtime_process_tree_cleanup_failed")
                interrupted.add_note("runtime_process_tree_cleanup_failed")
        raise
    finally:
        if job is not None:
            job.close()
        for thread in started:
            thread.join(timeout=1)
    if failure:
        raise ControlError(failure)
    if any(thread.is_alive() for thread in threads):
        raise ControlError("runtime_command_timeout")
    if overflow.is_set():
        raise ControlError("runtime_output_limit")
    return subprocess.CompletedProcess(
        argv, process.returncode, *(bytes(value).decode("utf-8", "replace") for value in buffers)
    )


class DockerRuntime(
    DockerLifecycleMixin,
    DockerControlOriginMixin,
    DockerOwnershipMixin,
    DockerInspectionMixin,
):
    """Only an installation's exact owned containers may be stopped or logged."""

    def __init__(
        self,
        project_root: Path,
        home: Path,
        *,
        runner=run_bounded,
        ports: tuple[int, int] | None = None,
    ):
        self.project_root = Path(project_root).resolve()
        self.home = Path(home).absolute()
        self.runner = runner
        self.requested_web_port = None
        self._legacy_ports_explicit = ports is not None
        self._allocating = False
        self.endpoint_store = EndpointStore(self.home)
        try:
            self.endpoint_snapshot = self.endpoint_store.read("docker")
        except EndpointError as error:
            raise ControlError(error.code) from error
        self.ports = (
            (self.endpoint_snapshot.web_port,)
            if self.endpoint_snapshot
            else (int(ports[0]),) if ports else (8088,)
        )
        self.store = RuntimeModeStore(self.home)
        self._created_container = None
        self._lifecycle_lease = None
        self._pending_start = None
        self._root_scope = None
        self._root_scope_lease = None
        self._root_scope_controller = None
        self._fresh_root = None
        self._fresh_recovering = False
        self._foreign_scope = None
        self._foreign_scope_lease = None
        self._foreign_ledger = None
        self._foreign_attempted = False

    def _clock(self) -> Any:
        return time

    def _is_port_busy(self, port: int) -> bool:
        return port_busy(port)

    def _ports_free(self) -> None:
        if self._is_port_busy(self.ports[0]):
            raise ControlError("docker_port_8088_occupied")

    @property
    def installation_id(self) -> str:
        return self.store.read().installation_id

    @property
    def project_name(self) -> str:
        identity = self.installation_id
        if not identity:
            raise ControlError("docker_installation_missing")
        return getattr(self, "_observed_project_name", "rwb-dev-" + identity[:12])

    @property
    def compose_prefix(self) -> tuple[str, ...]:
        return (
            "docker",
            "compose",
            "--project-name",
            self.project_name,
            "--project-directory",
            str(self.project_root),
            "-f",
            str(self.project_root / "compose.yaml"),
        )

    @property
    def data_dir(self) -> Path:
        return self.home / "research-web"

    @property
    def state_dir(self) -> Path:
        return self.home / "run" / "docker" / self.installation_id

    @property
    def credential_dir(self) -> Path:
        return self.home / "secrets" / "docker" / self.installation_id
