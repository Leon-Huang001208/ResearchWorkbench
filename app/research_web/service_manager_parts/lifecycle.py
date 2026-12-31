"""Lifecycle lock, endpoint negotiation, foreign-ledger fencing, and start/stop/restart mixin."""

from __future__ import annotations

import json
import re
from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING, Any, cast

from ._facade import _facade

if TYPE_CHECKING:
    from ..process_spec import ProcessSpec as ManagedProcess


class LifecycleMixin:
    """Service lifecycle operations: lock ownership, fencing, start, stop, restart, status."""

    _fresh_root_identity: tuple[int, int] | None

    @contextmanager
    def _lifecycle_lock(self):
        """Map lock ownership failures to the stable lifecycle error contract."""
        sm = _facade()
        try:
            with (
                sm.LifecycleLock(
                    self.run_root / "lifecycle.lock",
                    self._pid_exists,
                    trusted_root=self.data_root.parent,
                ) as lease,
                ExitStack() as scope,
            ):
                self._lifecycle_lease = lease
                self._foreign_scope = scope
                self._foreign_scope_lease = lease
                try:
                    yield lease
                finally:
                    self._lifecycle_lease = None
                    self._foreign_scope = None
                    self._foreign_scope_lease = None
                    self._foreign_ledger = None
                    self._foreign_attempted = False
                    self._foreign_started.clear()
        except sm.LifecycleLockError as exc:
            messages = {
                "lifecycle_lock_ownership_lost": "服务生命周期锁归属已丢失",
                "lifecycle_lock_release_failed": "服务生命周期锁释放失败",
            }
            message = messages.get(exc.code, "另一项服务生命周期操作正在进行")
            raise sm.ServiceManagerError(f"{exc.code}: {message}", code=exc.code) from exc

    def _processes(self) -> tuple[ManagedProcess, ...]:
        sm = _facade()
        specs = sm.build_process_specs(
            python=self.python,
            project_root=self.project_root,
            web_host="127.0.0.1",
            web_port=self.web_port,
        )
        return (specs.web,)

    def _require_installation_ready(self) -> dict[str, Any]:
        """Run the read-only installation gate before any lifecycle mutation."""
        sm = _facade()
        if not sm.Path(self.python).exists() or not sm.Path(self.node).exists():
            raise sm.ServiceManagerError(
                "Python 或 Node.js 可执行文件不存在",
                code="runtime_executable_missing",
                role="web",
            )
        diagnosis = self._installation_diagnosis()
        if not diagnosis.get("ok"):
            issues = [issue for issue in diagnosis.get("issues", []) if isinstance(issue, str)] or [
                "unknown"
            ]
            sm.log.error("research_web_installation_not_ready", issues=issues)
            raise sm.ServiceManagerError(
                "Web 安装未就绪（"
                + ", ".join(issues)
                + "）；请先运行 ./setup-web.sh（Windows 使用 setup-web.cmd），"
                "再用 rwb web doctor --json 复核",
                code="installation_not_ready",
            )
        return diagnosis

    def _start_locked(
        self,
        *,
        diagnosis: dict[str, Any],
        open_browser: bool,
        owned_attempt: list[tuple[ManagedProcess, int]] | None = None,
    ) -> dict[str, Any]:
        sm = _facade()
        if not diagnosis.get("ok"):
            raise sm.ServiceManagerError("Web 安装未就绪", code="installation_not_ready")
        (web,) = self._processes()
        probe = self._probe_service(web)
        action = self._probe_action(probe)
        spawned: list[tuple[ManagedProcess, int]] = []
        try:
            if action == "owned_unhealthy":
                self._stop_owned_probe(web, probe)
                action = "missing"

            if action != "ready":
                self._normalize_absent_probe(web, probe)
                web_pid = self._spawn_and_wait(web)
                spawned.append((web, web_pid))
                if owned_attempt is not None and (web, web_pid) not in owned_attempt:
                    owned_attempt.append((web, web_pid))
        except Exception:
            for process, pid in reversed(spawned):
                try:
                    self._rollback_spawned(process, pid)
                except sm.ServiceManagerError:
                    sm.log.error("research_service_rollback_failed", role=process.role)
            raise
        status = self.status()
        for _attempt in range(10):
            if status.get("product_ready") is True:
                break
            sm.time.sleep(0.5)
            status = self.status()
        if status.get("product_ready") is not True:
            services = status.get("services")
            role = None
            code = "product_not_ready"
            if isinstance(services, dict):
                service = services.get("web")
                if isinstance(service, dict) and service.get("ready") is not True:
                    role = "web"
                    issues = service.get("issues")
                    if isinstance(issues, list) and issues and isinstance(issues[0], str):
                        code = issues[0]
                    else:
                        code = "web_health_failed"
            sm.log.error("research_web_final_readiness_failed", role=role, code=code)
            raise sm.ServiceManagerError(
                f"{code}: Research Web 最终就绪检查失败；运行 rwb web doctor --json 查看服务状态",
                code=code,
                role=role,
            )
        if open_browser:
            browser_failed = False
            try:
                browser_failed = sm.webbrowser.open(self.web_url) is not True
            except (sm.webbrowser.Error, OSError, sm.subprocess.SubprocessError):
                browser_failed = True
            if browser_failed:
                sm.log.warning("research_web_browser_open_failed")
                status = dict(status)
                warnings = status.get("warnings", [])
                status["warnings"] = list(warnings) if isinstance(warnings, list) else []
                status["warnings"] = list(
                    dict.fromkeys([*status["warnings"], "browser_open_failed"])
                )
        return status

    def start(self, *, open_browser: bool = True) -> dict[str, Any]:
        diagnosis = self._require_installation_ready()
        with self._lifecycle_lock():
            try:
                self._prepare_private_directories(track_creation=True)
                return self._start_with_endpoints(diagnosis=diagnosis, open_browser=open_browser)
            finally:
                self._fresh_root_identity = None
                self._fresh_recovery = None
                self._recovering_attempt = None
                self._active_spawn_attempt = None

    @contextmanager
    def _installation_start_scope(self):
        """Retain only this manager's actual mkdir witness through auto-install."""
        with self._lifecycle_lock() as lease:
            try:
                self._prepare_private_directories(track_creation=True)
                identity = self.data_root.lstat()
                self._installation_root_identity = identity.st_dev, identity.st_ino
                self._assert_installation_scope(lease)
                yield lease
            finally:
                self._fresh_root_identity = None
                self._fresh_recovery = None
                self._recovering_attempt = None
                self._active_spawn_attempt = None
                self._installation_root_identity = None

    def _installation_root_matches(self):
        sm = _facade()
        try:
            identity = self.data_root.lstat()
            return (
                self._installation_root_identity is not None
                and not sm._is_unsafe_private_directory(
                    self.data_root, identity, platform_name=sm.os.name
                )
                and (identity.st_dev, identity.st_ino) == self._installation_root_identity
            )
        except OSError:
            return False

    def _assert_installation_scope(self, lease):
        """Recheck the actual borrowed lease/root before each runtime write."""
        sm = _facade()
        if lease is not self._lifecycle_lease or lease is None:
            raise sm.ServiceManagerError(
                "lifecycle_lock_ownership_lost", code="lifecycle_lock_ownership_lost"
            )
        lease.assert_held()
        if not self._installation_root_matches():
            raise sm.ServiceManagerError(
                "runtime_ownership_unknown", code="runtime_ownership_unknown"
            )
        if not self._other_runtime_quiescent():
            raise sm.ServiceManagerError("runtime_other_running", code="runtime_other_running")
        if self._fresh_root_identity is not None:
            if not self._fresh_root_proven() or not self._native_quiescent():
                raise sm.ServiceManagerError(
                    "runtime_ownership_unknown", code="runtime_ownership_unknown"
                )
        else:
            probes = self._service_probes()
            if all(
                probe.process == "missing" and probe.state in {"missing", "stale"}
                for probe in probes
            ):
                if not self._native_quiescent():
                    raise sm.ServiceManagerError(
                        "runtime_ownership_unknown", code="runtime_ownership_unknown"
                    )
            else:
                for probe in probes:
                    self._probe_action(probe)

    def _start_installed(self, lease, *, open_browser=True):
        """Installer-only startup using the very same active lifecycle lease."""
        self._assert_installation_scope(lease)
        diagnosis = self._require_installation_ready()
        self._assert_installation_scope(lease)
        return self._start_with_endpoints(diagnosis=diagnosis, open_browser=open_browser)

    def _fresh_root_proven(self) -> bool:
        sm = _facade()
        if self._fresh_root_identity is None or self._lifecycle_lease is None:
            return False
        try:
            self._lifecycle_lease.assert_held()
            identity = self.data_root.lstat()
            return (
                not sm._is_unsafe_private_directory(
                    self.data_root, identity, platform_name=sm.os.name
                )
                and (identity.st_dev, identity.st_ino) == self._fresh_root_identity
            )
        except (OSError, sm.LifecycleLockError):
            sm.log.warning("research_fresh_root_identity_unverified")
            return False

    def _native_quiescent(self) -> bool:
        """Missing ledgers require fresh listener evidence before rebinding."""
        sm = _facade()
        if self._installation_root_identity is not None and not self._installation_root_matches():
            return False
        try:
            self._assert_foreign_observation()
        except sm.ServiceManagerError:
            return False
        for process in self._processes():
            state = self._probe_state(process)
            state, observed = self._probe_pid_and_ownership(process, state)
            if state.state not in {"missing", "stale"} or observed.process != "missing":
                return False
        if self._recovering_attempt is not None and self._fresh_recovery is not None:
            return self._fresh_recovery_proven()
        for process in self._processes():
            if not self._absent_listener_safe(process):
                return False
            if (
                self.endpoint_snapshot is None
                and sm.WEB_PORT != process.port
                and not self._absent_listener_safe(process, port=sm.WEB_PORT)
            ):
                return False
        if self._fresh_root_proven():
            return self._capture_fresh_recovery()
        return True

    def _listener_recovery_fact(self, port):
        sm = _facade()
        listener = sm.listener_pids(port)
        if listener.state == "closed" and not listener.issue:
            return listener, ()
        if listener.state != "listening" or listener.issue or not listener.pids:
            return None
        identities = []
        for pid in listener.pids:
            observed = sm.probe_process(pid)
            if (
                observed.state != "alive"
                or observed.issue
                or not observed.argv
                or observed.started_at is None
            ):
                return None
            checked = sm.probe_process(pid)
            if (
                checked.state != "alive"
                or checked.issue
                or checked.argv != observed.argv
                or checked.started_at != observed.started_at
            ):
                return None
            identities.append((pid, observed.argv, observed.started_at))
        return (listener, tuple(identities)) if sm.listener_pids(port) == listener else None

    def _capture_fresh_recovery(self):
        """RAM-only baseline; never refresh an existing observer identity."""
        sm = _facade()
        if self._fresh_recovery is None:
            self._fresh_recovery = (self._lifecycle_lease, self._fresh_root_identity, {})
        lease, root_identity, before = self._fresh_recovery
        if lease is not self._lifecycle_lease or root_identity != self._fresh_root_identity:
            return False
        ports = {process.port for process in self._processes()}
        if self.endpoint_snapshot is None:
            ports.add(sm.WEB_PORT)
        ports.update(before)
        for port in ports:
            fact = self._listener_recovery_fact(port)
            if fact is None or (port in before and before[port] != fact):
                return False
            before[port] = fact
        return True

    def _fresh_recovery_proven(self):
        sm = _facade()
        lease, root_identity, before = self._fresh_recovery
        if lease is not self._lifecycle_lease:
            return False
        try:
            lease.assert_held()
            identity = self.data_root.lstat()
            if (
                sm._is_unsafe_private_directory(self.data_root, identity, platform_name=sm.os.name)
                or (identity.st_dev, identity.st_ino) != root_identity
            ):
                return False
            if any(
                sm.probe_process(pid).state != "missing"
                for _process, pid in self._recovering_attempt
            ):
                return False
            return all(self._listener_recovery_fact(port) == fact for port, fact in before.items())
        except (OSError, sm.LifecycleLockError):
            sm.log.warning("research_fresh_recovery_unverified")
            return False

    def _absent_listener_safe(self, process, *, port=None) -> bool:
        sm = _facade()
        from research_workbench_entrypoint.web_bootstrap import _foreign_native_listener_safe

        selected_port = process.port if port is None else port
        listener = sm.listener_pids(selected_port)
        if self._foreign_attempted and (
            self._foreign_ledger is None or not self._foreign_ledger.current()
        ):
            return False
        if listener.state == "closed":
            return True
        if listener.state != "listening" or not listener.pids:
            return False
        for pid in listener.pids:
            observed = sm.probe_process(pid)
            if (
                observed.state != "alive"
                or observed.issue
                or not observed.argv
                or not sm.listener_argv_is_foreign(
                    observed.argv,
                    data_root=self.data_root,
                    project_root=self.project_root,
                    fresh_root=self._fresh_root_proven(),
                )
            ):
                return _foreign_native_listener_safe(
                    self.data_root,
                    selected_port,
                    listener,
                    owner=self if self._lifecycle_lease is not None else None,
                )
        return True

    def _assert_foreign_observation(self):
        sm = _facade()
        from research_workbench_entrypoint.web_bootstrap import _ForeignNativeLedger

        if not self._foreign_attempted:
            return
        proof = self._foreign_ledger
        if type(proof) is _ForeignNativeLedger:
            port, listener = next(iter(proof.before[3].items()))
            if proof.permits(self, self._foreign_scope, self._lifecycle_lease, port, listener):
                for process in self._processes():
                    state, fact = self._probe_pid_and_ownership(process, self._probe_state(process))
                    if state.state == "missing" and fact.process == "missing":
                        if any(
                            witness["process"].role == process.role
                            and witness["record"] is not None
                            and witness["phase"] != "stopped"
                            for witness in self._foreign_started.values()
                        ):
                            break
                        continue
                    witness = self._foreign_started.get((process.role, state.pid))
                    if witness is None or not self._foreign_spawn_current(witness, state):
                        break
                else:
                    return
            proof._invalidate()
        sm.log.warning("research_foreign_native_ledger_unverified")
        raise sm.ServiceManagerError("runtime_ownership_unknown", code="runtime_ownership_unknown")

    def _foreign_spawn_current(self, witness, state):
        """Pin this actual Popen/write; establish owned-listen facts once only."""
        sm = _facade()
        from research_workbench_entrypoint.runtime_mode import (
            RuntimeModeError,
            _validate_posix_private_file,
        )

        process = witness["process"]
        child = witness["child"]
        try:
            if (
                witness["invalid"]
                or witness["scope"] is not self._foreign_scope
                or witness["lease"] is not self._lifecycle_lease
                or witness["record"] is None
                or child.pid != state.pid
            ):
                raise ValueError("spawn unverified")
            descriptor, identity = witness["record"]
            _validate_posix_private_file(sm.os.fstat(descriptor))
            _validate_posix_private_file(self._state_path(process.role).lstat())
            if (
                self._foreign_ledger._identity(sm.os.fstat(descriptor), file=True) != identity
                or self._foreign_ledger._identity(self._state_path(process.role).lstat(), file=True)
                != identity
            ):
                raise ValueError("spawn unverified")
            observed = sm.probe_process(child.pid)
            listener = sm.listener_pids(process.port)
            exited = child.poll() is not None
            if observed.state == "missing" and exited:
                legitimate_exit = (
                    witness["phase"] in {"pending", "stopping", "failed"}
                    and listener.state in {"closed", "listening"}
                    and not listener.issue
                    and child.pid not in listener.pids
                )
                if not legitimate_exit:
                    raise ValueError("spawn unverified")
                return True
            if (
                exited
                or state.state != "valid"
                or observed.state != "alive"
                or observed.issue
                or not observed.argv
                or observed.started_at is None
                or state.started_at is None
                or abs(observed.started_at - state.started_at) > sm.PROCESS_START_TOLERANCE_SECONDS
                or listener.issue
                or listener.state not in {"closed", "listening"}
            ):
                raise ValueError("spawn unverified")
            if witness["started"] is None:
                witness["started"] = observed.started_at
            if witness["started"] != observed.started_at:
                raise ValueError("spawn unverified")
            facts = witness["facts"]
            if facts is not None:
                if observed != facts[0] or (
                    listener != facts[1]
                    and not (witness["phase"] == "stopping" and listener.state == "closed")
                ):
                    raise ValueError("spawn unverified")
                return True
            owned = sm.signature_matches_argv(process.signature, observed.argv)
            if not owned and not sm.signature_matches_argv(process.command[1:], observed.argv):
                raise ValueError("spawn unverified")
            if listener.state == "listening":
                if listener.pids != (child.pid,):
                    raise ValueError("spawn unverified")
                if owned:
                    if (
                        sm.probe_process(child.pid) != observed
                        or sm.listener_pids(process.port) != listener
                    ):
                        raise ValueError("spawn unverified")
                    witness["facts"] = observed, listener
                    witness["phase"] = "bound"
            return True
        except (OSError, ValueError, TypeError, RuntimeModeError):
            witness["invalid"] = True
            sm.log.warning("research_foreign_spawn_unverified", role=process.role)
            return False

    def _other_runtime_quiescent(self) -> bool:
        sm = _facade()
        from research_workbench_entrypoint.bootstrap import _running
        from research_workbench_entrypoint.docker_runtime import DockerRuntime
        from research_workbench_entrypoint.runtime_mode import RuntimeModeStore

        record = RuntimeModeStore(self.data_root.parent).read()
        if record.mode == "docker":
            raise sm.ServiceManagerError("runtime_other_selected", code="runtime_other_selected")
        if not record.installation_id:
            return True
        docker = DockerRuntime(self.project_root, self.data_root.parent)
        if (
            not docker.state_dir.exists()
            and not (self.data_root.parent / "install/docker-manifest.json").exists()
        ):
            return True
        report = docker.status()
        return report.get("ok") is True and not _running(report)

    def _start_with_endpoints(self, *, diagnosis, open_browser):
        sm = _facade()
        for attempt in range(3):
            try:
                return self._start_endpoint_attempt(diagnosis=diagnosis, open_browser=open_browser)
            except sm.ServiceManagerError as exc:
                if exc.code != "web_bind_race" or getattr(exc, "recovery_issues", ()):
                    raise
                if self.requested_web_port is not None:
                    raise sm.ServiceManagerError(
                        "endpoint_port_in_use", code="endpoint_port_in_use", role=exc.role
                    ) from exc
                if attempt == 2 or not self._native_quiescent():
                    raise
                sm.log.warning("research_endpoint_bind_retry", role=exc.role)

    def _start_endpoint_attempt(self, *, diagnosis, open_browser):
        """Allocate only after ownership checks, and publish only after readiness."""
        sm = _facade()
        if not self._other_runtime_quiescent():
            raise sm.ServiceManagerError("runtime_other_running", code="runtime_other_running")
        if self.requested_web_port is not None and (
            type(self.requested_web_port) is not int or not 1 <= self.requested_web_port <= 65535
        ):
            raise sm.ServiceManagerError("endpoint_invalid_port", code="endpoint_invalid_port")
        try:
            if self.endpoint_store.read("native") != self.endpoint_snapshot:
                raise sm.ServiceManagerError("endpoint_conflict", code="endpoint_conflict")
        except sm.EndpointError as exc:
            raise sm.ServiceManagerError(exc.code, code=exc.code) from exc
        probes = self._service_probes()
        if any(
            probe.process != "missing" or probe.state not in {"missing", "stale"}
            for probe in probes
        ):
            if self.requested_web_port is not None and self.requested_web_port != self.web_port:
                raise sm.ServiceManagerError(
                    "endpoint_running_conflict", code="endpoint_running_conflict"
                )
            return self._start_locked(diagnosis=diagnosis, open_browser=open_browser)
        if not self._native_quiescent():
            raise sm.ServiceManagerError(
                "runtime_ownership_unknown", code="runtime_ownership_unknown"
            )
        previous_web_port = self.web_port
        previous_endpoint = self.endpoint_snapshot
        published_endpoint = None
        transaction = None
        prepared = False
        completed = False
        owned_attempt = []
        original_error = None
        try:
            web = sm.select_port(
                self.requested_web_port or self.web_port,
                explicit=self.requested_web_port is not None,
            )
            # Remove only dead, exactly matching old records before changing specs.
            for process in self._processes():
                state = self._probe_state(process)
                if state.pid is not None:
                    self._remove_exact_state(process, expected_pid=state.pid)
            from ..datahub.security import load_control
            from ..mcp_runtime.control import ControlError as MCPControlError
            from ..mcp_runtime.control import load_control as load_mcp_control
            from ..store import StoreError

            try:
                from research_workbench_entrypoint.runtime_mode import RuntimeModeError, _read_bytes

                from ..control_origin import _decode

                existing = []
                for name in ("datahub.json", "mcp-runtime.json"):
                    try:
                        raw, _identity = _read_bytes(self.data_root / ".control" / name)
                    except FileNotFoundError:
                        continue
                    value = json.loads(raw)
                    origin = value.get("url") if isinstance(value, dict) else None
                    _decode(name, raw, origin)
                    existing.append(origin)
                previous_origin = existing[0] if existing else "http://127.0.0.1:8088"
                if any(origin != previous_origin for origin in existing):
                    raise sm.ControlOriginError("control_origin_unverified")
                if previous_origin not in {
                    "http://127.0.0.1:8088",
                    f"http://127.0.0.1:{previous_web_port}",
                }:
                    raise sm.ServiceManagerError(
                        "control_origin_unverified", code="control_origin_unverified"
                    )
                load_control(self.data_root, previous_origin)
                load_mcp_control(self.data_root, previous_origin)
            except (
                StoreError,
                MCPControlError,
                sm.ControlOriginError,
                RuntimeModeError,
                ValueError,
                OSError,
            ) as exc:
                sm.log.warning("research_control_prepare_failed")
                raise sm.ServiceManagerError(
                    "control_origin_prepare_failed", code="control_origin_prepare_failed"
                ) from exc
            self.web_port = web
            self.web_url = f"http://127.0.0.1:{web}/#/fingpt"
            transaction = sm.ControlOriginTransaction(
                self.data_root,
                previous_origin,
                f"http://127.0.0.1:{web}",
                quiescent=self._native_quiescent,
            )
            transaction.prepare()
            prepared = True
            self._fresh_root_identity = None
            self._active_spawn_attempt = owned_attempt
            try:
                report = self._start_locked(
                    diagnosis=diagnosis, open_browser=False, owned_attempt=owned_attempt
                )
            finally:
                self._active_spawn_attempt = None
            if report.get("product_ready") is not True:
                raise sm.ServiceManagerError("product_not_ready", code="product_not_ready")
            self.endpoint_snapshot = self.endpoint_store.publish(
                "native", web, expected=self.endpoint_snapshot
            )
            published_endpoint = self.endpoint_snapshot
            transaction.commit()
            completed = True
            if open_browser:
                try:
                    if not sm.webbrowser.open(self.web_url):
                        sm.log.warning("research_web_browser_open_failed")
                except (sm.webbrowser.Error, OSError, sm.subprocess.SubprocessError):
                    sm.log.warning("research_web_browser_open_failed")
            return report
        except (sm.EndpointError, sm.ControlOriginError) as exc:
            original_error = sm.ServiceManagerError(exc.code, code=exc.code)
            raise original_error from exc
        except Exception as exc:
            original_error = exc
            raise
        finally:
            if prepared and not completed:
                try:
                    cleanup_error = None
                    for process, pid in reversed(owned_attempt):
                        try:
                            if sm.probe_process(pid).state != "missing":
                                self._rollback_spawned(process, pid)
                        except Exception as exc:  # noqa: BLE001
                            # Finish all owned cleanup before reporting failure.
                            code = getattr(exc, "code", "control_origin_recovery_unverified")
                            if not isinstance(code, str) or not re.fullmatch(
                                r"[a-z][a-z0-9_]{0,95}", code
                            ):
                                code = "control_origin_recovery_unverified"
                            sm.log.error(
                                "research_endpoint_cleanup_failed", role=process.role, code=code
                            )
                            cleanup_error = exc
                    if cleanup_error is not None:
                        raise cleanup_error
                    self._recovering_attempt = owned_attempt
                    if published_endpoint is not None:
                        if not self._native_quiescent():
                            raise sm.ServiceManagerError(
                                "control_origin_recovery_unverified",
                                code="control_origin_recovery_unverified",
                            )
                        self.endpoint_snapshot = self.endpoint_store.restore(
                            "native", previous_endpoint, expected=published_endpoint
                        )
                    transaction.rollback()
                except Exception as exc:
                    recovery_code = getattr(exc, "code", "control_origin_recovery_unverified")
                    if not isinstance(recovery_code, str) or not re.fullmatch(
                        r"[a-z][a-z0-9_]{0,95}", recovery_code
                    ):
                        recovery_code = "control_origin_recovery_unverified"
                    sm.log.error("research_endpoint_recovery_failed", code=recovery_code)
                    if original_error is None:
                        raise sm.ServiceManagerError(recovery_code, code=recovery_code) from exc
                    if isinstance(original_error, sm.ServiceManagerError):
                        original_error.recovery_issues = (recovery_code,)
                    original_error.add_note(recovery_code)
                finally:
                    self._recovering_attempt = None
                    self._fresh_recovery = None
            else:
                self._fresh_recovery = None
            if not completed:
                self.web_port = previous_web_port
                self.web_url = f"http://127.0.0.1:{self.web_port}/#/fingpt"

    def _stop_one(self, process: ManagedProcess) -> bool:
        """Compatibility wrapper using the authoritative probe chain."""
        probe = self._probe_service(process)
        action = self._probe_action(probe)
        if action in {"ready", "owned_unhealthy"}:
            return self._stop_owned_probe(process, probe)
        self._normalize_absent_probe(process, probe)
        return False

    def _stop_locked(self) -> dict[str, Any]:
        (web,) = self._processes()
        probe = self._probe_service(web)
        action = self._probe_stop_action(probe)
        if action in {"ready", "owned_unhealthy"}:
            self._stop_owned_probe(web, probe)
        elif probe.state == "missing" and probe.process == "missing":
            pass
        elif action == "stale" and probe.port_state == "listening":
            state = self._probe_state(web)
            self._remove_exact_state(web, expected_pid=cast(int, state.pid))
        else:
            self._normalize_absent_probe(web, probe)
        return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lifecycle_lock():
            self._prepare_private_directories()
            return self._stop_locked()

    def restart(self, *, force: bool = False, open_browser: bool = True) -> dict[str, Any]:
        sm = _facade()
        diagnosis = self._require_installation_ready()
        with self._lifecycle_lock():
            self._prepare_private_directories()
            probes = self._service_probes()
            for probe in probes:
                self._probe_stop_action(probe)
            web_probe = next((probe for probe in probes if probe.role == "web"), None)
            if (
                web_probe is not None
                and self._is_owned_alive(web_probe)
                and not force
                and self._web_research_active_read_only(web_probe)
            ):
                raise sm.ServiceManagerError(
                    "存在活动研究任务，拒绝重启；确需中断时使用 --force",
                    code="active_research",
                    role="web",
                )
            self._stop_locked()
            return self._start_with_endpoints(diagnosis=diagnosis, open_browser=open_browser)

    def status(self) -> dict[str, Any]:
        """Return independent, read-only facts for the Research Web service."""
        probes = self._service_probes()
        return {
            "url": self.web_url,
            "product_ready": all(probe.ready for probe in probes),
            "warnings": [],
            "services": {
                probe.role: probe.public(log=str(self.log_root / f"{probe.role}.log"))
                for probe in probes
            },
        }
