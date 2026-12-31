"""Docker runtime install, start, stop, restart, readiness wait, and logs mixin."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
import tempfile
import webbrowser
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..runtime_endpoints import EndpointError, select_port
from .common import ControlError, _docker_cli_proxies, result

log = logging.getLogger("research_workbench_entrypoint.docker_runtime")


class DockerLifecycleMixin:
    """Install/build, transactional start, graceful stop, restart, and bounded logs."""

    endpoint_snapshot: Any
    ports: tuple[int, ...]
    _fresh_recovering: bool
    _pending_start: Any

    def install(self) -> dict:
        def build():
            _proxies, issues = _docker_cli_proxies()
            if issues:
                raise ControlError("docker_proxy_configuration_invalid", *issues)
            self._availability()
            self._manifest(allow_missing=True, check_contract=False)
            self._containers()
            if not self.installation_id:
                self.store.write(self.store.read().mode)
            self._safe_home()
            self._build_id = uuid4().hex
            try:
                revision = subprocess.run(
                    ["git", "rev-parse", "HEAD"],
                    cwd=self.project_root,
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                revision = None
            self._build_commit = (
                revision.stdout.strip()
                if revision is not None and revision.returncode == 0
                else "unknown"
            )
            if self._build_commit == "unknown":
                log.warning("docker_runtime code=docker_build_revision_unavailable")
            if self._build_commit != "unknown" and not re.fullmatch(
                r"[a-f0-9]{40}", self._build_commit
            ):
                raise ControlError("docker_build_revision_invalid")
            candidate = (
                "research-workbench:dev-" + self._build_commit[:12] + "-" + self._build_id[:12]
            )
            log.info("docker_runtime operation=build_candidate")
            self._call(
                [*self.compose_prefix, "build", "research-web"],
                "docker_build_failed",
                timeout=1800,
                image=candidate,
            )
            return result(mode="docker", image_id=self._image(candidate)["id"])

        return self._guard("install", build)

    def _wait_ready(self, image_id, *, wait_timeout=120) -> dict:
        clock = self._clock()
        deadline = clock.monotonic() + wait_timeout
        while True:
            containers = self._containers()
            self._match_image(containers, image_id)
            if not containers or not containers[0]["running"]:
                raise ControlError("docker_start_failed")
            report = self._status(containers)
            if all(service["healthy"] for service in report["services"].values()):
                return report
            if containers[0]["health"] != "starting" or containers[0]["state"] != "running":
                raise ControlError("docker_services_unhealthy")
            if clock.monotonic() >= deadline:
                raise ControlError("docker_ready_timeout")
            clock.sleep(0.25)

    def _start_image(
        self, image_id, *, open_browser=True, wait_timeout=120, candidate=False
    ) -> dict:
        from app.research_web.control_origin import ControlOriginError

        self._created_container = None
        self._started_container = None
        self._allocating = False
        transaction = None
        committed = False
        endpoint_before = self.endpoint_snapshot
        endpoint_published = None
        initial_ports = self.ports
        mode_snapshot = self.store.read()

        def start_owned():
            nonlocal transaction, committed, endpoint_published
            if self.store.read() != mode_snapshot:
                raise ControlError("runtime_mode_changed")
            if not candidate and mode_snapshot.mode != "docker":
                raise ControlError("runtime_other_selected")
            self._credential_mount_boundary()
            self._availability()
            if self._image(image_id)["id"] != image_id:
                raise ControlError("docker_image_mismatch")
            containers = self._containers()
            self._match_image(containers, image_id)
            from ..bootstrap import NativeRuntime, _running

            native_runtime = NativeRuntime(self.project_root, self.home)
            native = native_runtime.status()
            if not self._native_selection_safe(native_runtime, native, create=not containers):
                raise ControlError(
                    "runtime_other_running"
                    if native.get("ok") and _running(native)
                    else "runtime_ownership_unknown"
                )
            if containers and containers[0]["running"]:
                self._status(containers)
                if self.requested_web_port is not None and self.requested_web_port != self.ports[0]:
                    raise ControlError("endpoint_running_conflict")
                return self._wait_ready(image_id, wait_timeout=wait_timeout)
            if self.endpoint_store.read("docker") != self.endpoint_snapshot:
                raise ControlError("endpoint_conflict")
            selected = select_port(
                self.requested_web_port or self.ports[0],
                explicit=self.requested_web_port is not None,
            )
            if containers and selected != self.ports[0]:
                raise ControlError("docker_stopped_port_conflict")
            self.ports = (selected,)
            if self._fresh_root is not None:
                if not self._fresh_root["allocating"] or not self._fresh_root_proven():
                    raise ControlError("docker_fresh_root_unverified")
                if selected not in self._fresh_root["listeners"]:
                    fact = self._fresh_listener_fact(selected)
                    if fact is None or fact[0].state != "closed":
                        raise ControlError("docker_fresh_root_unverified")
                    self._fresh_root["listeners"][selected] = fact
            self._allocating = True
            if not self._foreign_safe(native_runtime):
                raise ControlError("runtime_ownership_unknown")
            self._ports_free()
            if not self.installation_id:
                raise ControlError("docker_installation_missing")
            for path in (
                self.data_dir,
                self.state_dir,
                self.state_dir / "logs",
                self.credential_dir,
            ):
                from app.research_web.runtime_state import (
                    RuntimeStateError,
                    runtime_state_directory,
                )

                try:
                    with runtime_state_directory(path, create=True):
                        pass
                except RuntimeStateError:
                    raise ControlError("docker_data_home_unsafe") from None
            self._safe_home()
            if self._fresh_root is not None and (
                not self._fresh_root_proven()
                or (self.data_dir / ".control").exists()
                or (self.data_dir / ".control").is_symlink()
            ):
                raise ControlError("docker_fresh_root_unverified")
            transaction = self._prepare_control_origin(image_id)
            before = self._containers()
            self._match_image(before, image_id)
            if before:
                if before[0]["running"]:
                    raise ControlError("docker_ownership_mismatch")
                self._started_container = (before[0]["id"], image_id, before[0].get("launch"))
            launch = uuid4().hex if not before else None
            with ExitStack() as cleanup:
                command = list(self.compose_prefix)
                if launch is not None:
                    scratch = cleanup.enter_context(
                        tempfile.TemporaryDirectory(prefix="rwb-launch-")
                    )
                    overlay = Path(scratch) / "launch.json"
                    overlay.write_text(
                        json.dumps(
                            {
                                "services": {
                                    "research-web": {
                                        "labels": {
                                            "io.research-workbench.launch": launch,
                                        }
                                    }
                                }
                            }
                        ),
                        encoding="utf-8",
                    )
                    command.extend(("-f", str(overlay)))
                try:
                    if not self._foreign_safe(native_runtime):
                        raise ControlError("runtime_ownership_unknown")
                    if self._fresh_root is not None:
                        if (
                            not self._fresh_root_proven()
                            or self._containers()
                            or (self.data_dir / ".control").exists()
                            or (self.data_dir / ".control").is_symlink()
                        ):
                            raise ControlError("docker_fresh_root_unverified")
                        self._fresh_root["allocating"] = False
                    self._call(
                        [
                            *command,
                            "up",
                            "--detach",
                            "--no-build",
                            "--pull",
                            "never",
                            "--no-recreate",
                            "research-web",
                        ],
                        "docker_start_failed",
                        timeout=60,
                        image=image_id,
                    )
                    if not before:
                        self._record_created(image_id, launch)
                    ready = self._wait_ready(image_id, wait_timeout=wait_timeout)
                    self.endpoint_snapshot = self.endpoint_store.publish(
                        "docker", self.ports[0], expected=self.endpoint_snapshot
                    )
                    endpoint_published = self.endpoint_snapshot
                    if candidate:
                        self._pending_start = (
                            transaction,
                            endpoint_before,
                            endpoint_published,
                            initial_ports,
                        )
                    elif transaction is not None:
                        transaction.commit()
                    committed = True
                    return ready
                except (ControlError, EndpointError, ControlOriginError, OSError) as error:
                    original = (
                        error.code
                        if isinstance(error, (ControlError, EndpointError, ControlOriginError))
                        else "docker_io"
                    )
                    log.warning("docker_runtime code=%s", original)
                    if not before and self._created_container is None:
                        try:
                            self._record_created(image_id, launch)
                        except (ControlError, OSError):
                            log.warning("docker_runtime code=docker_rollback_unverified")
                            raise ControlError(original, "docker_rollback_unverified") from error
                    if self._created_container is not None:
                        try:
                            self._rollback_created()
                        except (ControlError, OSError):
                            raise ControlError(original, "docker_rollback_failed") from error
                    if self._started_container is not None:
                        try:
                            self._rollback_started()
                        except (ControlError, OSError):
                            raise ControlError(original, "docker_rollback_unverified") from error
                    raise

        def transactional_start():
            nonlocal transaction, committed
            for attempt in range(3):
                transaction, committed = None, False
                try:
                    return start_owned()
                except Exception as error:
                    self._fresh_recovering = self._fresh_root is not None

                    def recover_controls(*, transaction=transaction, committed=committed):
                        if endpoint_published is not None and not committed:
                            if not self._control_quiescent():
                                raise ControlError("control_origin_recovery_unverified")
                            self.endpoint_snapshot = self.endpoint_store.restore(
                                "docker", endpoint_before, expected=endpoint_published
                            )
                        if transaction is not None and not committed:
                            transaction.rollback()

                    self._recover_fresh_failure(error, recover_controls)
                    retry = (
                        isinstance(error, ControlError)
                        and not error.related
                        and error.code in {"docker_bind_race", "docker_port_8088_occupied"}
                    )
                    if retry and self.requested_web_port is not None:
                        raise ControlError("endpoint_port_in_use") from error
                    if (
                        self._fresh_root is not None
                        or not retry
                        or attempt == 2
                        or not self._control_quiescent()
                        or self._containers()
                    ):
                        raise
                    log.warning("docker_runtime code=docker_bind_retry")

        report = self._locked_guard("start", transactional_start)
        if not report["ok"]:
            self.ports = initial_ports
        if report["ok"] and open_browser:
            try:
                if not webbrowser.open(report["url"]):
                    log.warning("docker_runtime code=browser_unavailable")
            except (OSError, webbrowser.Error):
                log.warning("docker_runtime code=browser_unavailable")
        return report

    def start(self, *, open_browser=True, wait_timeout=120) -> dict:
        def accepted_start():
            self._credential_mount_boundary()
            image = self._accepted_image()
            return self._start_image(
                image["id"], open_browser=open_browser, wait_timeout=wait_timeout
            )

        return self._guard("start", accepted_start)

    def stop(self, *, wait_timeout: float | None = None) -> dict:
        timeout = (
            (120 if sys.platform == "darwin" else 10) if wait_timeout is None else wait_timeout
        )

        def stop_owned():
            clock = self._clock()
            self._availability()
            containers = self._containers()
            initial = self._status(containers)
            if not containers:
                return initial
            accepted_ports = self.ports
            accepted_images = {container["id"]: container["image"] for container in containers}

            def verify_remaining(observed):
                if any(
                    accepted_images.get(container["id"]) != container["image"]
                    for container in observed
                ):
                    raise ControlError("docker_ownership_mismatch")
                self._status(observed)
                if self.ports != accepted_ports:
                    raise ControlError("docker_ports_mismatch")

            for container in containers:
                if container["running"]:
                    current = self._inspect(container["id"])
                    verify_remaining([current])
                    if not current["running"]:
                        continue
                    self._call(
                        ["docker", "stop", "--time", "35", container["id"]],
                        "docker_stop_failed",
                        timeout=45,
                    )
            deadline = clock.monotonic() + timeout
            remaining = self._containers()
            verify_remaining(remaining)
            while any(container["running"] for container in remaining) or self._is_port_busy(
                self.ports[0]
            ):
                if clock.monotonic() >= deadline:
                    raise ControlError("runtime_ports_not_released")
                clock.sleep(0.05)
                remaining = self._containers()
                verify_remaining(remaining)
            if any(container["running"] for container in remaining):
                raise ControlError("docker_stop_failed")
            return self._status(remaining)

        return self._locked_guard("stop", stop_owned)

    def restart(self, *, force=False, open_browser=True) -> dict:
        checked = self.preflight()
        if not checked["ok"]:
            return checked
        current = self.status()
        if not current["ok"]:
            return current
        if current["services"]["web"]["running"] and not force:
            return result("runtime_force_required", mode="docker")

        def restart_owned():
            from ..bootstrap import NativeRuntime

            native = NativeRuntime(self.project_root, self.home)
            report = native.status()
            if not self._native_selection_safe(native, report):
                raise ControlError("runtime_ownership_unknown")
            stopped = self.stop()
            return self.start(open_browser=open_browser) if stopped["ok"] else stopped

        return self._locked_guard("restart", restart_owned)

    def logs(self, follow=False, tail=100) -> int:
        def read_logs():
            if type(tail) is not int or not 0 <= tail <= 10000:
                raise ControlError("docker_logs_tail_invalid")
            self._availability()
            containers = self._containers()
            if not containers:
                return result()
            self._inspect(containers[0]["id"])
            argv = ["docker", "logs", "--tail", str(tail)]
            if follow:
                argv.append("--follow")
            argv.append(containers[0]["id"])
            completed = self._call(
                argv, "docker_logs_failed", timeout=300 if follow else 20, stream=True, check=False
            )
            return result(
                *(["docker_logs_failed"] if completed.returncode else []),
                exit_code=completed.returncode,
            )

        report = self._guard("logs", read_logs)
        return report.get("exit_code", 0 if report["ok"] else 1)
